"""Data access + shaping for the web front end. No presentation here: every function returns
plain JSON-ready dicts built from the REAL serving layer (DynamoDB) and the data lake (S3).

Reads are cached ~1 minute in-process and shared by every visitor, so the number of AWS calls
does not grow with the audience (the pipeline itself only produces one row per coin per minute).
"""
import json
import math
import threading
import time
from datetime import datetime, timezone

import pandas as pd

from common import serving
from common.config import SYMBOLS
from common.storage import get_bytes, list_keys
from web.risk import RULE_TEXT, market_risk

WINDOWS = (1, 3, 6, 12, 24, 48)                 # hours selectable in the UI
BUCKET_MIN = {1: 1, 3: 1, 6: 1, 12: 5, 24: 5, 48: 10}   # downsampling for long windows
NUMERIC = ("price", "move_1m_pct", "move_15m_pct", "ret_z", "volume_z", "idio_z", "anomaly_score",
           "forecast_vol_60m_pct", "vol_last_60m_pct")

_cache: dict = {}
_locks: dict = {}


def cached(ttl: float):
    """Tiny TTL cache shared by all requests (one AWS read per key per `ttl`)."""
    def deco(fn):
        def wrapper(*args):
            key = (fn.__name__, args)
            hit = _cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            with _locks.setdefault(key, threading.Lock()):
                hit = _cache.get(key)
                if hit and time.time() - hit[0] < ttl:
                    return hit[1]
                value = fn(*args)
                _cache[key] = (time.time(), value)
                return value
        wrapper.clear = lambda: _cache.clear()
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


def clean(x):
    """NaN/inf -> None, numpy -> python, for JSON."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if hasattr(x, "item"):
        x = x.item()
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def ts(ms) -> str | None:
    """UTC wall-clock string: every visitor sees the same times, whatever their time zone."""
    return None if ms is None else datetime.fromtimestamp(int(ms) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- raw reads (cached)
@cached(55)
def live_frame(hours: int) -> pd.DataFrame:
    since = int((time.time() - hours * 3600) * 1000)
    rows = [r for s in SYMBOLS for r in serving.read_live(s, since)]
    if not rows:
        return pd.DataFrame(columns=["symbol", "minute", "detector", *NUMERIC, "anomaly"])
    df = pd.DataFrame(rows)
    for col in NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce") if col in df else float("nan")
    if "anomaly" not in df:
        df["anomaly"] = False
    df["anomaly"] = df["anomaly"].fillna(False).astype(bool)
    return df.sort_values(["symbol", "minute"]).reset_index(drop=True)


@cached(55)
def alerts_raw() -> list[dict]:
    return serving.read_alerts(limit=200)


@cached(120)
def news_raw() -> list[dict]:
    return serving.read_news(SYMBOLS + ["MARKET"], limit=60)


@cached(600)
def model_runs() -> list[dict]:
    keys = [k for k in list_keys("models/") if k.endswith("metrics.json")]
    runs = []
    for k in keys[-12:]:
        try:
            runs.append({**json.loads(get_bytes(k)), "key": k})
        except Exception:  # noqa: BLE001  (one bad report must not hide the others)
            continue
    return runs


@cached(300)
def lake_freshness() -> dict:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = {}
    for topic in ("prices.klines", "news.raw"):
        keys = list_keys(f"raw/{topic}/dt={today}/")
        last = keys[-1] if keys else None
        out[topic] = {"files_today": len(keys), "last_key": last,
                      "last_ms": int(last.rsplit("/", 1)[-1].split(".")[0]) * 1000 if last else None}
    return out


# ---------------------------------------------------------------- helpers
def threshold() -> float | None:
    runs = model_runs()
    return runs[-1]["anomaly"].get("threshold") if runs else None


def latest_rows(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby("symbol").tail(1).set_index("symbol") if not df.empty else df.set_index("symbol")


def status_of(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"state": "offline", "lag_s": None, "data_ms": None, "data_time": None,
                "engine": None, "model_share_1h": None}
    last_ms = int(df["minute"].max())
    lag = time.time() - (last_ms + 60_000) / 1000
    hour = df[df["minute"] >= last_ms - 3_600_000]
    latest = latest_rows(df)
    return {"state": "live" if lag < 180 else "delayed" if lag < 900 else "offline",
            "lag_s": round(lag), "data_ms": last_ms, "data_time": ts(last_ms),
            "engine": "sagemaker" if (latest["detector"] == "model").any() else "rule",
            "model_share_1h": round(float((hour["detector"] == "model").mean()), 4) if len(hour) else None}


def bucketed(c: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Downsample one coin: last price / forecast, MAX anomaly score (an event must stay visible)."""
    if minutes <= 1 or c.empty:
        return c
    g = c.assign(b=c["minute"] // (minutes * 60_000)).groupby("b")
    return pd.DataFrame({
        "minute": g["minute"].last(), "price": g["price"].last(), "anomaly_score": g["anomaly_score"].max(),
        "anomaly": g["anomaly"].max(), "ret_z": g["ret_z"].apply(lambda s: s.loc[s.abs().idxmax()] if s.notna().any() else None),
        "volume_z": g["volume_z"].max(), "forecast_vol_60m_pct": g["forecast_vol_60m_pct"].last(),
        "vol_last_60m_pct": g["vol_last_60m_pct"].last(),
        "detector": g["detector"].apply(lambda s: "model" if (s == "model").all() else "rule"),
    }).reset_index(drop=True)


def alert_view(a: dict) -> dict:
    ctx = a.get("context") or {}
    return clean({"id": a.get("alert_id"), "symbol": a.get("symbol"), "minute_ms": a.get("minute_ms"),
                  "time": ts(a.get("minute_ms")), "risk": a.get("risk"), "cause": a.get("cause"),
                  "summary": a.get("summary"), "confidence": a.get("confidence"), "by": a.get("by"),
                  "latency_s": a.get("latency_s"), "test": bool(a.get("test")),
                  "evidence_urls": a.get("evidence_urls") or [], "news": a.get("news") or [], "context": ctx})


# ---------------------------------------------------------------- endpoints' payloads
def summary(hours: int) -> dict:
    df = live_frame(hours)
    thr = threshold()
    now_ms = int(time.time() * 1000)
    alerts = alerts_raw()
    latest = latest_rows(df)
    level, reasons = market_risk(latest, alerts, thr, now_ms)

    stress = []
    if not df.empty and thr:
        per_min = df.groupby("minute").agg(max_score=("anomaly_score", "max"), anomalies=("anomaly", "sum"),
                                           coins=("symbol", "nunique"))
        step = BUCKET_MIN[hours]
        if step > 1:
            per_min = per_min.groupby(per_min.index // (step * 60_000) * (step * 60_000)).agg(
                max_score=("max_score", "max"), anomalies=("anomalies", "max"), coins=("coins", "max"))
        stress = [{"t": ts(m), "ratio": None if pd.isna(r.max_score) else round(r.max_score / thr, 4),
                   "anomalies": int(r.anomalies), "coins": int(r.coins)} for m, r in per_min.iterrows()]

    assets = []
    watch = (thr or 1) * 0.9
    for s in SYMBOLS:
        if s not in latest.index:
            continue
        r = latest.loc[s]
        hist = df[df["symbol"] == s].tail(60)
        score = r["anomaly_score"]
        status = ("rule" if r["detector"] != "model" or pd.isna(score)
                  else "anomaly" if r["anomaly"] else "watch" if score >= watch else "normal")
        assets.append({"symbol": s, "price": r["price"], "move_1m": r["move_1m_pct"], "move_15m": r["move_15m_pct"],
                       "ret_z": r["ret_z"], "volume_z": r["volume_z"], "idio_z": r["idio_z"], "score": score,
                       "anomaly": bool(r["anomaly"]), "status": status, "fvol": r["forecast_vol_60m_pct"],
                       "lvol": r["vol_last_60m_pct"], "spark": hist["price"].round(10).tolist()})

    real = [a for a in alerts if not a.get("test")]
    day = [a for a in real if (a.get("minute_ms") or 0) >= now_ms - 86_400_000]
    hour = [a for a in real if (a.get("minute_ms") or 0) >= now_ms - 3_600_000]
    fv, lv = latest.get("forecast_vol_60m_pct"), latest.get("vol_last_60m_pct")
    max_score = latest["anomaly_score"].max() if "anomaly_score" in latest and latest["anomaly_score"].notna().any() else None
    return clean({
        "status": status_of(df), "threshold": thr, "window_h": hours,
        "risk": {"level": level, "reasons": reasons, "rule": RULE_TEXT,
                 "stress": round(max_score / thr, 4) if thr and max_score is not None else None,
                 "stress_symbol": latest["anomaly_score"].idxmax() if max_score is not None else None},
        "stress_series": stress,
        "counts": {"assets_live": len(latest), "assets_total": len(SYMBOLS),
                   "anomalies_now": [a["symbol"] for a in assets if a["anomaly"]],
                   "alerts_24h": len(day), "alerts_high_24h": sum(a.get("risk") == "high" for a in day),
                   "alerts_1h": len(hour),
                   "breadth_up": sum((a["move_15m"] or 0) > 0 for a in assets),
                   "breadth_down": sum((a["move_15m"] or 0) < 0 for a in assets)},
        "vol": {"forecast_avg": fv.mean() if fv is not None and fv.notna().any() else None,
                "realized_avg": lv.mean() if lv is not None and lv.notna().any() else None},
        "assets": assets,
        "latest_alerts": [alert_view(a) for a in alerts[:4]],
        "model_run": (model_runs() or [{}])[-1].get("run"),
    })


def market(symbol: str, hours: int) -> dict:
    df = live_frame(hours)
    c = bucketed(df[df["symbol"] == symbol], BUCKET_MIN[hours])
    first = int(c["minute"].min()) if not c.empty else int(time.time() * 1000)
    coin_alerts = [alert_view(a) for a in alerts_raw() if a.get("symbol") == symbol and (a.get("minute_ms") or 0) >= first]
    return clean({
        "symbol": symbol, "window_h": hours, "bucket_min": BUCKET_MIN[hours], "threshold": threshold(),
        "t": [ts(m) for m in c["minute"]], "price": c["price"].tolist(), "score": c["anomaly_score"].tolist(),
        "anomaly": c["anomaly"].astype(bool).tolist(), "ret_z": c["ret_z"].tolist(), "volume_z": c["volume_z"].tolist(),
        "fvol": c["forecast_vol_60m_pct"].tolist(), "lvol": c["vol_last_60m_pct"].tolist(),
        "rule": (c["detector"] != "model").tolist(), "alerts": coin_alerts,
    })


def alerts() -> dict:
    return {"alerts": [alert_view(a) for a in alerts_raw()]}


def news() -> dict:
    linked: dict[str, list] = {}
    for a in alerts_raw():
        for n in a.get("news") or []:
            if n.get("url"):
                linked.setdefault(n["url"], []).append({"id": a.get("alert_id"), "symbol": a.get("symbol"),
                                                        "risk": a.get("risk"), "test": bool(a.get("test"))})
    items = [clean({"title": n.get("title"), "url": n.get("url"), "source": n.get("source"),
                    "coin": n.get("coin"), "published_ms": n.get("published_ms"), "time": ts(n.get("published_ms")),
                    "linked_alerts": linked.get(n.get("url"), [])}) for n in news_raw()]
    return {"news": items}


def models() -> dict:
    runs = model_runs()
    return clean({"runs": [{k: r.get(k) for k in ("run", "history_from", "history_to", "seconds", "symbols")}
                           | {"r2": r.get("volatility", {}).get("test_r2"),
                              "baseline_r2": r.get("volatility", {}).get("baseline_last_hour_r2"),
                              "alerts_per_day": r.get("anomaly", {}).get("test_alerts_per_day_all_coins"),
                              "threshold": r.get("anomaly", {}).get("threshold")} for r in runs],
                  "latest": runs[-1] if runs else None})


def health(hours: int) -> dict:
    df = live_frame(hours)
    st = status_of(df)
    per_coin = []
    if not df.empty:
        last = df.groupby("symbol")["minute"].max()
        for s in SYMBOLS:
            m = last.get(s)
            per_coin.append({"symbol": s, "last_ms": None if m is None else int(m), "last": ts(m),
                             "lag_s": None if m is None else round(time.time() - (int(m) + 60_000) / 1000)})
    timeline = []
    if not df.empty:
        step = max(5, BUCKET_MIN[hours]) * 60_000
        g = df.assign(b=df["minute"] // step * step).groupby("b")
        for b, part in g:
            timeline.append({"t": ts(b), "model": int((part["detector"] == "model").sum()),
                             "rule": int((part["detector"] != "model").sum()),
                             "minutes": int(part["minute"].nunique())})
    try:
        lake = lake_freshness()
    except Exception:  # noqa: BLE001
        lake = None
    news_items = news_raw()
    last_news = max((n.get("published_ms") or 0 for n in news_items), default=None)
    return clean({"status": st, "window_h": hours, "per_coin": per_coin, "engine_timeline": timeline,
                  "rows": len(df), "minutes": int(df["minute"].nunique()) if not df.empty else 0,
                  "model_share": round(float((df["detector"] == "model").mean()), 4) if len(df) else None,
                  "lake": lake, "news_last_ms": last_news, "news_last": ts(last_news) if last_news else None,
                  "alerts_total": len(alerts_raw())})
