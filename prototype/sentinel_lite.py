"""CryptoSentinel LITE - the simplest end-to-end prototype.

  Kafka (closed 1-min candles + news)
    -> features.py (the real feature code)
    -> rule detector (stand-in for the SageMaker model, milestone 2)
    -> explanation: LLM_PROVIDER=bedrock (Nova Lite, instance role) | groq (any
       OpenAI-compatible API, needs LLM_API_KEY) | none (rules)
    -> rule-based risk level
    -> alert: logs or SNS e-mail, + JSON record in the data lake (local folder or S3)

Run:  docker compose up -d sentinel-lite
Demo: docker compose run --rm sentinel-lite python prototype/sentinel_lite.py --test-alert BTCUSDT
      (forces one alert on the first processed minute, to see the whole chain at once)
"""
import argparse
import json
import logging
import math
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import requests

from common.config import BINANCE_REST, KAFKA, SYMBOLS, TOPIC_KLINES, TOPIC_NEWS
from common import serving
from common.notify import notify
from common.storage import put_bytes
from processing.features import BAR_COLS, compute_features, fill_gaps

log = logging.getLogger("sentinel-lite")

# ---------------------------------------------------------------- detection rule
RET_Z, VOL_Z, RET_Z_ALONE = 4.0, 2.0, 6.0      # |move| >= 4 sigma with volume, or >= 6 sigma alone
COOLDOWN_MS = 15 * 60_000
CAUSES = ("news-driven", "market-wide", "possible manipulation", "unexplained")


def _v(x) -> float:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 0.0
    return x if math.isfinite(x) else 0.0


class Models:
    """The two SageMaker endpoints (ml/train.py -> deploy.sh serve), one call each per minute
    with one CSV row per coin. Any failure (endpoint not deployed yet, cold start timeout...)
    -> None, and that endpoint is left alone for 10 minutes: the caller falls back to the rule."""

    def __init__(self):
        self.endpoints = {"anomaly": os.environ.get("ANOMALY_ENDPOINT", ""),
                          "volatility": os.environ.get("XGB_ENDPOINT", "")}
        self.paused_until = {}
        self._client = None

    @staticmethod
    def csv(rows: list[list]) -> str:
        """Missing / NaN / inf -> empty field (both containers read it as 'missing')."""
        def cell(v):
            try:
                v = float(v)
            except (TypeError, ValueError):
                return ""
            return repr(v) if math.isfinite(v) else ""
        return "\n".join(",".join(cell(v) for v in r) for r in rows)

    RETRY_DELAY_S = 2      # serverless endpoints recycle containers: the 1st call to a new one can fail
    PAUSE_S = 60           # after a failed retry: rule-based fallback until the next minute

    def _invoke(self, kind: str, rows: list[list]):
        name = self.endpoints[kind]
        if not name or time.time() < self.paused_until.get(kind, 0):
            return None
        body = self.csv(rows)
        for attempt in (1, 2):
            try:
                if self._client is None:
                    import boto3
                    from botocore.config import Config
                    self._client = boto3.client("sagemaker-runtime",
                                                config=Config(read_timeout=20, retries={"max_attempts": 1}))
                r = self._client.invoke_endpoint(EndpointName=name, ContentType="text/csv",
                                                 Accept="application/json", Body=body)
                if attempt == 2:
                    log.info("%s endpoint %s answered on retry", kind, name)
                return r["Body"].read().decode()
            except Exception as e:
                if attempt == 1:
                    time.sleep(self.RETRY_DELAY_S)
                    continue
                self.paused_until[kind] = time.time() + self.PAUSE_S
                log.warning("%s endpoint %s unavailable after retry (%s): rule-based fallback this minute",
                            kind, name, e)
                return None

    def anomaly(self, feats: dict) -> dict | None:
        from processing.features import RCF_FEATURES
        coins = list(feats)
        out = self._invoke("anomaly", [[feats[s].get(k) for k in RCF_FEATURES] for s in coins])
        return dict(zip(coins, json.loads(out))) if out else None

    def volatility(self, feats: dict) -> dict | None:
        """Forecast realized volatility of the next 60 min, in % (the model predicts its log)."""
        from processing.features import XGB_FEATURES
        coins = list(feats)
        out = self._invoke("volatility", [[feats[s].get(k) for k in XGB_FEATURES] for s in coins])
        if not out:
            return None
        try:   # JSON {"predictions": [{"score": x}, ...]} or plain text, one number per line
            preds = json.loads(out)
            preds = preds.get("predictions", preds) if isinstance(preds, dict) else preds
            vals = [p["score"] if isinstance(p, dict) else p for p in preds]
        except ValueError:
            vals = [v for v in out.replace(",", "\n").split() if v]
        try:
            return {s: round(100 * math.exp(float(v)), 3) for s, v in zip(coins, vals)}
        except (TypeError, ValueError) as e:
            log.warning("volatility endpoint: unreadable answer %r (%s)", out[:200], e)
            return None


def is_abnormal(f: dict) -> bool:
    rz, vz = abs(_v(f.get("ret_z"))), _v(f.get("volume_z"))
    return rz >= RET_Z_ALONE or (rz >= RET_Z and vz >= VOL_Z)


# ---------------------------------------------------------------- context + news
def pct(a: float, b: float) -> float:
    return round(float(100 * (a / b - 1)), 3) if b else 0.0


def build_context(symbol: str, frames: dict, feats: dict) -> dict:
    moves = {s: pct(f["close"].iloc[-1], f["close"].iloc[-16]) for s, f in frames.items() if len(f) > 16}
    f = frames[symbol]
    return {"symbol": symbol,
            "minute_utc": f.index[-1].strftime("%Y-%m-%d %H:%M"),
            "price": float(f["close"].iloc[-1]),
            "move_1m_pct": pct(f["close"].iloc[-1], f["close"].iloc[-2]),
            "move_15m_pct": moves.get(symbol, 0.0),
            "ret_z": round(_v(feats.get("ret_z")), 2),
            "volume_z": round(_v(feats.get("volume_z")), 2),
            "idio_z": round(_v(feats.get("idio_z")), 2),
            "market_moves_15m_pct": moves,
            "coins_up_over_1pct": int(sum(m > 1 for m in moves.values())),
            "coins_down_over_1pct": int(sum(m < -1 for m in moves.values()))}


def news_before(news: list, symbol: str, minute_ms: int, lookback_min=60) -> list:
    """Only news published BEFORE the end of the alert minute can explain it."""
    lo, hi = minute_ms - lookback_min * 60_000, minute_ms + 60_000
    hits = [n for n in news if lo <= n["published_ms"] <= hi and (symbol in n["coins"] or not n["coins"])]
    hits.sort(key=lambda n: n["published_ms"], reverse=True)
    return [{"title": n["title"], "url": n["url"], "source": n["source"],
             "minutes_before": round((hi - n["published_ms"]) / 60_000)} for n in hits[:8]]


# ---------------------------------------------------------------- explanation
SYSTEM = """You are a crypto market risk analyst. Explain why a coin just moved abnormally.
Use ONLY the facts and news given. Never invent news, numbers or links.
Causes: "news-driven" (a listed news item about this coin plausibly explains it),
"market-wide" (most coins moved the same way), "possible manipulation" (sharp coin-specific
move, volume spike, no relevant news), "unexplained" (none fits; an acceptable answer).
Reply with JSON only: {"cause": one of the four, "summary": "2-3 plain sentences, no trading
advice", "evidence_urls": [urls copied exactly from the news list], "confidence": "low|medium|high"}"""


def rule_explanation(ctx: dict, news: list) -> dict:
    """No-LLM baseline (also used for evaluation: does the LLM beat it?)."""
    same_way = ctx["coins_up_over_1pct"] if ctx["move_15m_pct"] > 0 else ctx["coins_down_over_1pct"]
    coin_news = [n for n in news if n["title"]]
    if same_way >= 0.6 * len(ctx["market_moves_15m_pct"]):
        cause, text = "market-wide", f"{same_way} coins moved the same way over 15 minutes."
    elif coin_news:
        cause, text = "news-driven", f"Recent headline: {coin_news[0]['title']}"
    elif abs(ctx["idio_z"]) >= 4 and ctx["volume_z"] >= 3:
        cause, text = "possible manipulation", "Sharp coin-specific move with a volume spike and no news."
    else:
        cause, text = "unexplained", "No matching news and no market-wide move."
    return {"cause": cause, "summary": text, "confidence": "low",
            "evidence_urls": [coin_news[0]["url"]] if cause == "news-driven" else [], "by": "rules"}


def validate(x: dict, news: list) -> dict:
    """Never trust the LLM blindly: allowed cause, real links only, no claim without evidence."""
    allowed = {n["url"] for n in news}
    out = {"cause": x.get("cause") if x.get("cause") in CAUSES else "unexplained",
           "summary": str(x.get("summary", ""))[:600],
           "evidence_urls": [u for u in x.get("evidence_urls", []) if u in allowed],
           "confidence": x.get("confidence") if x.get("confidence") in ("low", "medium", "high") else "low"}
    if out["cause"] == "news-driven" and not out["evidence_urls"]:
        out["cause"], out["confidence"] = "unexplained", "low"
    return out


def _prompt(ctx: dict, news: list) -> str:
    return (f"FACTS:\n{json.dumps(ctx, indent=1, default=float)}\n\n"
            f"NEWS (most recent first):\n{json.dumps(news, indent=1)}")


def _json_from(text: str) -> dict:
    """Models without a JSON mode sometimes wrap the object in ```json fences or prose."""
    return json.loads(text[text.find("{"): text.rfind("}") + 1])


def bedrock_explanation(ctx: dict, news: list) -> dict:
    """Amazon Bedrock (Converse API). Credentials come from the instance role: no key."""
    import boto3
    model = os.environ.get("LLM_MODEL", "eu.amazon.nova-lite-v1:0")
    r = boto3.client("bedrock-runtime").converse(
        modelId=model, system=[{"text": SYSTEM}],
        messages=[{"role": "user", "content": [{"text": _prompt(ctx, news)}]}],
        inferenceConfig={"temperature": 0, "maxTokens": 600})
    out = validate(_json_from(r["output"]["message"]["content"][0]["text"]), news)
    out["by"] = model
    return out


def llm_explanation(ctx: dict, news: list) -> dict:
    provider = os.environ.get("LLM_PROVIDER", "none")
    if provider == "bedrock":
        return bedrock_explanation(ctx, news)
    key = os.environ.get("LLM_API_KEY", "")
    if provider == "none" or not key:
        return rule_explanation(ctx, news)
    r = requests.post(
        os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1") + "/chat/completions",
        headers={"Authorization": f"Bearer {key}"}, timeout=30,
        json={"model": os.environ.get("LLM_MODEL", "openai/gpt-oss-120b"), "temperature": 0,
              "response_format": {"type": "json_object"},
              "messages": [{"role": "system", "content": SYSTEM},
                           {"role": "user", "content": _prompt(ctx, news)}]})
    r.raise_for_status()
    out = validate(json.loads(r.json()["choices"][0]["message"]["content"]), news)
    out["by"] = os.environ.get("LLM_MODEL", "openai/gpt-oss-120b")
    return out


def risk_level(ctx: dict, cause: str) -> str:
    """Set by rules, not by the LLM: reproducible and auditable."""
    m, rz = abs(ctx["move_15m_pct"]), abs(ctx["ret_z"])
    if cause == "possible manipulation" or m >= 5 or rz >= 10:
        return "high"
    # the volatility model expects the next hour to be at least twice as agitated as the last one
    fv, lv = ctx.get("forecast_vol_60m_pct"), ctx.get("vol_last_60m_pct")
    turbulent = fv is not None and lv and fv >= 2 * lv and fv >= 1.0
    if m >= 2 or rz >= 6 or turbulent:
        return "medium"
    return "low"


def live_row(s: str, minute_ms: int, frame: pd.DataFrame, f: dict, scores, vols) -> dict:
    """What the dashboard shows for one coin and one minute (DynamoDB cs-live)."""
    close = frame["close"]
    return {"symbol": s, "minute": int(minute_ms), "price": float(close.iloc[-1]),
            "move_1m_pct": pct(close.iloc[-1], close.iloc[-2]) if len(close) > 1 else 0.0,
            "move_15m_pct": pct(close.iloc[-1], close.iloc[-16]) if len(close) > 16 else 0.0,
            "ret_z": _v(f.get("ret_z")), "volume_z": _v(f.get("volume_z")), "idio_z": _v(f.get("idio_z")),
            "vol_last_60m_pct": round(100 * _v(f.get("rv_60m")), 4),
            "detector": "model" if scores else "rule",
            "anomaly_score": scores[s]["score"] if scores else None,
            "anomaly": bool(scores[s]["anomaly"]) if scores else is_abnormal(f),
            "forecast_vol_60m_pct": vols.get(s) if vols else None}


# ---------------------------------------------------------------- the service
class SentinelLite:
    def __init__(self, test_alert: str | None = None):
        self.bars = {s: deque(maxlen=1500) for s in SYMBOLS}
        self.pending = defaultdict(set)
        self.news = deque(maxlen=1000)
        self.last_alert: dict[str, int] = {}
        self.test_alert = test_alert.upper() if test_alert else None
        self.models = Models()

    def warm_up(self):
        end = int(time.time() // 60 * 60_000)
        for s in SYMBOLS:
            for start in (end - 1500 * 60_000, end - 500 * 60_000):
                rows = requests.get(f"{BINANCE_REST}/api/v3/klines", timeout=15, params={
                    "symbol": s, "interval": "1m", "startTime": start, "limit": 1000}).json()
                for k in rows:
                    if k[0] < end and (not self.bars[s] or k[0] > self.bars[s][-1][0]):
                        self.bars[s].append((k[0], *map(float, (k[1], k[2], k[3], k[4], k[5], k[8], k[9]))))
        log.info("warm-up done: %s", {s: len(b) for s, b in self.bars.items()})

    def frame(self, s: str) -> pd.DataFrame:
        df = pd.DataFrame(list(self.bars[s]), columns=["t"] + BAR_COLS)
        df.index = pd.to_datetime(df.pop("t"), unit="ms", utc=True)
        return fill_gaps(df)

    def process(self, minute_ms: int):
        frames = {s: self.frame(s) for s in SYMBOLS if len(self.bars[s]) > 60}
        mkt = pd.DataFrame({s: np.log(f["close"]).diff() for s, f in frames.items()}).mean(axis=1)
        feats = {s: compute_features(f, mkt).iloc[-1].to_dict() for s, f in frames.items()}
        scores = self.models.anomaly(feats)          # None -> rule-based detection this minute
        vols = self.models.volatility(feats)
        top = max(feats, key=lambda s: abs(_v(feats[s].get("ret_z"))))
        log.info("minute %s | biggest move %s ret_z=%.1f | detector=%s%s", pd.Timestamp(minute_ms, unit="ms"),
                 top, _v(feats[top].get("ret_z")), "model" if scores else "rule",
                 f" top score {max(scores.items(), key=lambda kv: kv[1]['score'])}" if scores else "")
        serving.write_live([live_row(s, minute_ms, frames[s], f, scores, vols) for s, f in feats.items()])
        for s, f in feats.items():
            forced = self.test_alert == s
            abnormal = scores[s]["anomaly"] if scores else is_abnormal(f)
            if (forced or abnormal) and minute_ms - self.last_alert.get(s, 0) >= COOLDOWN_MS:
                self.last_alert[s] = minute_ms
                self.test_alert = None if forced else self.test_alert
                model = {"detector": "isolation-forest (SageMaker cs-anomaly)" if scores else "rule",
                         "anomaly_score": scores[s]["score"] if scores else None,
                         "forecast_vol_60m_pct": vols.get(s) if vols else None,
                         "vol_last_60m_pct": round(100 * _v(f.get("rv_60m")), 3)}
                self.alert(s, minute_ms, frames, f, forced, model)

    def alert(self, s, minute_ms, frames, feats, forced, model=None):
        t0 = time.time()
        ctx = {**build_context(s, frames, feats), **(model or {})}
        news = news_before(list(self.news), s, minute_ms)
        try:
            x = llm_explanation(ctx, news)
        except Exception as e:  # LLM down / bad key / bad JSON -> never lose the alert
            log.warning("LLM failed (%s), using rules", e)
            x = rule_explanation(ctx, news)
        risk = risk_level(ctx, x["cause"])
        record = {"alert_id": f"{s}-{minute_ms}", "test": forced, "risk": risk, **x,
                  "context": ctx, "news": news, "latency_s": round(time.time() - t0, 2)}
        now = datetime.now(timezone.utc)
        where = put_bytes(f"alerts/dt={now:%Y-%m-%d}/{record['alert_id']}.json",
                          json.dumps(record, indent=1, default=float).encode())
        serving.write_alert(record)
        body = (f"{ctx['minute_utc']} UTC  {s}  {ctx['move_1m_pct']:+.2f}% in 1 min "
                f"({ctx['ret_z']:+.1f} sigma), {ctx['move_15m_pct']:+.2f}% in 15 min\n"
                f"Detected by: {ctx.get('detector', 'rule')}"
                + (f" (score {ctx['anomaly_score']})" if ctx.get("anomaly_score") is not None else "") + "\n"
                + (f"Volatility next 60 min (forecast): {ctx['forecast_vol_60m_pct']:.2f}% "
                   f"vs {ctx['vol_last_60m_pct']:.2f}% over the last 60 min\n"
                   if ctx.get("forecast_vol_60m_pct") is not None else "")
                + f"Cause: {x['cause']} (confidence {x['confidence']}, by {x['by']})\n\n{x['summary']}\n\n"
                "Sources:\n" + ("\n".join(x["evidence_urls"]) or "none") + f"\n\nRecord: {where}")
        if os.environ.get("DASHBOARD_URL"):
            body += f"\nOpen in CryptoSentinel: {os.environ['DASHBOARD_URL'].rstrip('/')}/#/risk"
        tag = "[TEST] " if forced else ""
        # attributes drive each subscriber's SNS filter policy (severity / assets / test alerts)
        notify(f"{tag}CryptoSentinel: {s} {risk.upper()} risk - {x['cause']}", body,
               {"symbol": s, "risk": risk, "test": "true" if forced else "false"})

    def run(self):
        from confluent_kafka import Consumer
        self.warm_up()
        c = Consumer({"bootstrap.servers": KAFKA, "group.id": "sentinel-lite",
                      "auto.offset.reset": "latest"})
        c.subscribe([TOPIC_KLINES, TOPIC_NEWS])
        log.info("listening to %s and %s", TOPIC_KLINES, TOPIC_NEWS)
        while True:
            msg = c.poll(0.5)
            if msg is not None and not msg.error():
                d = json.loads(msg.value())
                if msg.topic() == TOPIC_NEWS:
                    self.news.append(d)
                    serving.write_news(d)
                else:
                    s, t = d["symbol"], d["open_time_ms"]
                    if s in self.bars and (not self.bars[s] or t > self.bars[s][-1][0]):
                        self.bars[s].append((t, *(float(d[k]) for k in BAR_COLS)))
                        self.pending[t].add(s)
            now_ms = time.time() * 1000
            for t in sorted(self.pending):
                if len(self.pending[t]) == len(SYMBOLS) or now_ms > t + 65_000:
                    self.process(t)
                    del self.pending[t]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--test-alert", metavar="SYMBOL", help="force one alert on this coin, to demo the chain")
    SentinelLite(p.parse_args().test_alert).run()
