"""CryptoSentinel dashboard (Streamlit). Reads the serving layer (DynamoDB) and the model
report (data lake), refreshes itself every minute.

Run:  docker compose up -d dashboard      ->  http://<instance public IP>:8501 (your IP only)
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import altair as alt
import pandas as pd
import streamlit as st

from common import serving
from common.config import SYMBOLS
from common.storage import get_bytes, list_keys

st.set_page_config(page_title="CryptoSentinel", page_icon="📡", layout="wide")
RISK_DOT = {"high": "🔴", "medium": "🟠", "low": "🟢"}


# ---------------------------------------------------------------- data (cached ~1 refresh)
@st.cache_data(ttl=55, show_spinner=False)
def live(hours: int) -> pd.DataFrame:
    since = int((time.time() - hours * 3600) * 1000)
    rows = [r for s in SYMBOLS for r in serving.read_live(s, since)]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for col in ("price", "move_1m_pct", "move_15m_pct", "ret_z", "volume_z", "idio_z", "anomaly_score",
                "forecast_vol_60m_pct", "vol_last_60m_pct"):
        df[col] = pd.to_numeric(df[col], errors="coerce") if col in df else float("nan")
    df["time"] = pd.to_datetime(df["minute"], unit="ms", utc=True)
    return df.sort_values(["symbol", "time"])


@st.cache_data(ttl=55, show_spinner=False)
def alerts() -> list[dict]:
    return serving.read_alerts(limit=100)


@st.cache_data(ttl=120, show_spinner=False)
def news() -> list[dict]:
    return serving.read_news(SYMBOLS + ["MARKET"], limit=30)


@st.cache_data(ttl=600, show_spinner=False)
def model_report() -> dict | None:
    keys = [k for k in list_keys("models/") if k.endswith("metrics.json")]
    return json.loads(get_bytes(keys[-1])) if keys else None


def ago(ts: pd.Timestamp) -> str:
    s = int((datetime.now(timezone.utc) - ts).total_seconds())
    return f"{s}s ago" if s < 120 else f"{s // 60} min ago" if s < 7200 else f"{s // 3600} h ago"


# ---------------------------------------------------------------- page
st.title("📡 CryptoSentinel")
st.caption("Real-time crypto risk monitoring: Binance + news → Kafka → features → SageMaker "
           "(Isolation Forest anomalies, XGBoost volatility) → LLM explanation → alerts")

with st.sidebar:
    hours = st.select_slider("History shown", options=[1, 3, 6, 12, 24, 48], value=6,
                             format_func=lambda h: f"{h} h")
    coin = st.selectbox("Coin", SYMBOLS)
    show_tests = st.toggle("Include [TEST] alerts", value=True)
    st.caption("Refreshes every minute. Data: DynamoDB cs-live / cs-alerts / cs-news, "
               "model report from s3 models/.")

report = model_report()
threshold = (report or {}).get("anomaly", {}).get("threshold")


@st.fragment(run_every=60)
def live_view():
    df = live(hours)
    all_alerts = [a for a in alerts() if show_tests or not a.get("test")]
    if df.empty:
        st.warning("No live data yet in cs-live: sentinel-lite writes one row per coin every minute.")
        return
    latest = df.groupby("symbol").tail(1).set_index("symbol")
    last_time = df["time"].max()
    day_ago = (time.time() - 86400) * 1000
    real_alerts_24h = [a for a in all_alerts if not a.get("test") and (a.get("minute_ms") or 0) >= day_ago]
    detector = latest["detector"].mode().iat[0] if "detector" in latest else "rule"

    k = st.columns(5)
    k[0].metric("Coins live", f"{len(latest)} / {len(SYMBOLS)}")
    k[1].metric("Last minute processed", last_time.strftime("%H:%M UTC"), ago(last_time), delta_color="off")
    k[2].metric("Detector", "SageMaker model" if detector == "model" else "Rule (fallback)")
    k[3].metric("Alerts, last 24 h", len(real_alerts_24h))
    fv = latest.get("forecast_vol_60m_pct")
    k[4].metric("Avg forecast vol, next 60 min", f"{fv.mean():.2f}%" if fv is not None and fv.notna().any() else "—")

    tab_live, tab_alerts, tab_news, tab_models = st.tabs(["Live market", "Alerts", "News", "Models"])

    with tab_live:
        table = latest.reindex(columns=["price", "move_1m_pct", "move_15m_pct", "ret_z", "volume_z",
                                        "anomaly_score", "anomaly", "forecast_vol_60m_pct",
                                        "vol_last_60m_pct"]).sort_values("anomaly_score", ascending=False)
        st.dataframe(table, use_container_width=True, column_config={
            "price": st.column_config.NumberColumn("Price", format="%.6g"),
            "move_1m_pct": st.column_config.NumberColumn("1 min %", format="%+.2f"),
            "move_15m_pct": st.column_config.NumberColumn("15 min %", format="%+.2f"),
            "ret_z": st.column_config.NumberColumn("Move (σ)", format="%+.1f"),
            "volume_z": st.column_config.NumberColumn("Volume (σ)", format="%+.1f"),
            "anomaly_score": st.column_config.ProgressColumn(
                "Anomaly score", min_value=0.3, max_value=0.85, format="%.3f",
                help=f"Isolation Forest; alert above {threshold:.3f}" if threshold else None),
            "anomaly": st.column_config.CheckboxColumn("Anomaly"),
            "forecast_vol_60m_pct": st.column_config.NumberColumn("Vol forecast next 60 min %", format="%.2f"),
            "vol_last_60m_pct": st.column_config.NumberColumn("Vol last 60 min %", format="%.2f"),
        })

        c = df[df["symbol"] == coin]
        coin_alerts = pd.DataFrame([{"time": pd.to_datetime(a["minute_ms"], unit="ms", utc=True),
                                     "risk": a.get("risk"), "cause": a.get("cause")}
                                    for a in all_alerts if a.get("symbol") == coin
                                    and (a.get("minute_ms") or 0) >= c["minute"].min()])
        st.subheader(f"{coin}: last {hours} h")
        x = alt.X("time:T", title=None)
        price = alt.Chart(c).mark_line().encode(x, alt.Y("price:Q", title="Price", scale=alt.Scale(zero=False)),
                                                tooltip=["time:T", "price:Q", "move_1m_pct:Q", "ret_z:Q"])
        if not coin_alerts.empty:
            marks = alt.Chart(coin_alerts).mark_rule(color="red", strokeDash=[4, 3]).encode(
                x, tooltip=["time:T", "risk:N", "cause:N"])
            price = price + marks
        st.altair_chart(price.properties(height=220), use_container_width=True)

        left, right = st.columns(2)
        with left:
            st.markdown("**Anomaly score** (Isolation Forest on SageMaker)")
            score = alt.Chart(c).mark_line(color="#7b61ff").encode(
                x, alt.Y("anomaly_score:Q", title="score", scale=alt.Scale(zero=False)),
                tooltip=["time:T", "anomaly_score:Q", "ret_z:Q", "volume_z:Q"])
            if threshold:
                score = score + alt.Chart(pd.DataFrame({"t": [threshold]})).mark_rule(
                    color="red", strokeDash=[6, 3]).encode(y="t:Q")
            st.altair_chart(score.properties(height=220), use_container_width=True)
            st.caption("Red line: alert threshold (1 minute in 2,000 in training).")
        with right:
            st.markdown("**Volatility, next 60 min: forecast vs what happened** (XGBoost on SageMaker)")
            fc = c[["time", "forecast_vol_60m_pct"]].dropna().assign(
                time=lambda d: d["time"] + pd.Timedelta(minutes=60), series="forecast (made 60 min earlier)"
            ).rename(columns={"forecast_vol_60m_pct": "vol"})
            real = c[["time", "vol_last_60m_pct"]].assign(series="realized").rename(columns={"vol_last_60m_pct": "vol"})
            vol = pd.concat([fc, real])
            st.altair_chart(alt.Chart(vol).mark_line().encode(
                x, alt.Y("vol:Q", title="% over 60 min"), alt.Color("series:N", legend=alt.Legend(orient="bottom")),
                tooltip=["time:T", "series:N", "vol:Q"]).properties(height=220), use_container_width=True)
            st.caption("Each forecast is drawn at the end of the hour it predicts, next to the realized value.")

    with tab_alerts:
        if not all_alerts:
            st.info("No alert yet. Force one on the instance: docker compose run --rm sentinel-lite "
                    "python prototype/sentinel_lite.py --test-alert BTCUSDT")
        for a in all_alerts[:30]:
            ctx = a.get("context") or {}
            title = (f"{RISK_DOT.get(a.get('risk'), '⚪')} {str(a.get('risk', '')).upper()} · {a.get('symbol')} · "
                     f"{a.get('minute_utc')} UTC · {a.get('cause')}" + ("  [TEST]" if a.get("test") else ""))
            with st.expander(title, expanded=a is all_alerts[0]):
                st.write(a.get("summary"))
                m = st.columns(4)
                m[0].metric("Move 1 min", f"{ctx.get('move_1m_pct', 0):+.2f}%", f"{ctx.get('ret_z', 0):+.1f} σ",
                            delta_color="off")
                m[1].metric("Move 15 min", f"{ctx.get('move_15m_pct', 0):+.2f}%")
                m[2].metric("Anomaly score", f"{ctx['anomaly_score']:.3f}" if ctx.get("anomaly_score") is not None else "rule")
                m[3].metric("Vol forecast 60 min", f"{ctx['forecast_vol_60m_pct']:.2f}%"
                            if ctx.get("forecast_vol_60m_pct") is not None else "—")
                st.caption(f"Detected by {ctx.get('detector', 'rule')} · explained by {a.get('by')} "
                           f"(confidence {a.get('confidence')}) · {a.get('latency_s')} s")
                if a.get("evidence_urls"):
                    st.markdown("**Sources cited:** " + " · ".join(f"[{i + 1}]({u})" for i, u in enumerate(a["evidence_urls"])))
                if a.get("news"):
                    st.markdown("**News seen before the move:**")
                    for n in a["news"][:5]:
                        st.markdown(f"- [{n['title']}]({n['url']}), {n['source']}, {n['minutes_before']} min before")

    with tab_news:
        items = news()
        if not items:
            st.info("No news yet in cs-news.")
        for n in items:
            when = pd.to_datetime(n.get("published_ms") or 0, unit="ms", utc=True)
            st.markdown(f"**[{n.get('title')}]({n.get('url')})**  \n{n.get('source')} · {ago(when)} · "
                        f"{n.get('coin')}")

    with tab_models:
        if not report:
            st.info("No model report yet: run ml/train.py.")
            return
        a, v = report["anomaly"], report["volatility"]
        st.caption(f"Run {report['run']} · history {report['history_from'][:10]} → {report['history_to'][:10]} · "
                   f"trained on the instance in {report['seconds']} s, served by SageMaker serverless endpoints")
        l, r = st.columns(2)
        with l:
            st.subheader("Volatility · XGBoost")
            cols = st.columns(3)
            cols[0].metric("Test R²", f"{v['test_r2']:.3f}", f"{v['test_r2'] - v['baseline_last_hour_r2']:+.3f} vs baseline")
            cols[1].metric("Test RMSE", f"{v['test_rmse']:.3f}", f"{-v['improvement_vs_baseline_pct']:.1f}%", delta_color="inverse")
            cols[2].metric("Trees", v["best_iteration"] + 1)
            st.caption(f"Baseline 'next hour = last hour': R² {v['baseline_last_hour_r2']:.3f}. "
                       f"Test = data after {v['train_until'][:10]}, never seen in training.")
            imp = pd.DataFrame(list(v["feature_importance_gain"].items()), columns=["feature", "gain"])
            st.altair_chart(alt.Chart(imp).mark_bar().encode(
                alt.X("gain:Q"), alt.Y("feature:N", sort="-x", title=None)).properties(height=280),
                use_container_width=True)
        with r:
            st.subheader("Anomalies · Isolation Forest")
            cols = st.columns(3)
            cols[0].metric("Alerts / day (test)", a["test_alerts_per_day_all_coins"])
            cols[1].metric("Threshold", f"{a['threshold']:.3f}")
            cols[2].metric("≥6σ moves flagged", f"{100 * a['share_of_6sigma_moves_flagged']:.0f}%"
                           if a.get("share_of_6sigma_moves_flagged") is not None else "—")
            st.caption("Top anomalies found in the test months:")
            st.dataframe(pd.DataFrame(a["top_test_anomalies"]), use_container_width=True, hide_index=True)


live_view()
