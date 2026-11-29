"""CryptoSentinel dashboard (Streamlit). Reads the serving layer (DynamoDB) and the model report
(data lake). The page refreshes its data every minute; reads are cached ~1 min and shared by all
visitors, so the number of AWS calls does not grow with the audience.

Run:  docker compose up -d dashboard      ->  http://<Elastic IP>:8501
Layout: header · navigation (Overview, Market, Alerts, News, Models) · views.
Styling lives in dashboard/theme.py, HTML blocks in dashboard/components.py, the overall-risk
rule in dashboard/risk.py.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import altair as alt  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from common import serving  # noqa: E402
from common.config import SYMBOLS  # noqa: E402
from common.storage import get_bytes, list_keys  # noqa: E402
from dashboard import components as ui  # noqa: E402
from dashboard import theme  # noqa: E402
from dashboard.risk import RULE_TEXT, market_risk  # noqa: E402

st.set_page_config(page_title="CryptoSentinel · Risk Intelligence", page_icon="◆", layout="wide",
                   initial_sidebar_state="collapsed")
st.markdown(theme.CSS, unsafe_allow_html=True)
theme.register_altair()

VIEWS = ["Overview", "Market", "Alerts", "News", "Models"]
NUMERIC = ("price", "move_1m_pct", "move_15m_pct", "ret_z", "volume_z", "idio_z", "anomaly_score",
           "forecast_vol_60m_pct", "vol_last_60m_pct")
FEATURE_NAMES = {
    "rv_60m": "Volatility, last 60 min", "rv_1d": "Volatility, last 24 h", "rv_5m": "Volatility, last 5 min",
    "r_5m": "Return, 5 min", "r_15m": "Return, 15 min", "r_60m": "Return, 60 min",
    "volume_z": "Volume vs normal", "trades_z": "Trade count vs normal", "imbalance": "Buy/sell imbalance",
    "mkt_r_1m": "Market return, 1 min", "mkt_rv_60m": "Market volatility, 60 min",
    "hour_sin": "Time of day (sin)", "hour_cos": "Time of day (cos)", "weekend": "Weekend",
}


# ---------------------------------------------------------------- data (cached, shared by all visitors)
@st.cache_data(ttl=55, show_spinner=False)
def live(hours: int) -> pd.DataFrame:
    since = int((time.time() - hours * 3600) * 1000)
    rows = [r for s in SYMBOLS for r in serving.read_live(s, since)]
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for col in NUMERIC:
        df[col] = pd.to_numeric(df[col], errors="coerce") if col in df else float("nan")
    # naive UTC timestamps: the charts then show UTC wall-clock time for every visitor
    df["time"] = pd.to_datetime(df["minute"], unit="ms", utc=True).dt.tz_localize(None)
    return df.sort_values(["symbol", "time"])


@st.cache_data(ttl=55, show_spinner=False)
def alerts() -> list[dict]:
    return serving.read_alerts(limit=100)


@st.cache_data(ttl=120, show_spinner=False)
def news() -> list[dict]:
    return serving.read_news(SYMBOLS + ["MARKET"], limit=40)


@st.cache_data(ttl=600, show_spinner=False)
def model_report() -> dict | None:
    keys = [k for k in list_keys("models/") if k.endswith("metrics.json")]
    return json.loads(get_bytes(keys[-1])) if keys else None


def safe(fn, *args, default=None):
    """A failing backend shows an error state, never a crash."""
    try:
        return fn(*args), None
    except Exception as err:  # noqa: BLE001
        return default, f"{getattr(fn, '__name__', 'data')}: {err}"


def num(x, fmt=".3f") -> str:
    return "—" if x is None else format(x, fmt)


def ago_ms(ms) -> str:
    s = int(time.time() - (ms or 0) / 1000)
    return f"{s} s ago" if s < 90 else f"{s // 60} min ago" if s < 5400 else \
        f"{s // 3600} h ago" if s < 172800 else f"{s // 86400} d ago"


def short(sym: str) -> str:
    return sym.replace("USDT", "")


# ---------------------------------------------------------------- charts
def x_time():
    return alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M", tickCount=8))


def price_chart(c: pd.DataFrame, coin_alerts: pd.DataFrame):
    base = alt.Chart(c).encode(x_time())
    area = base.mark_area(color=theme.ACCENT, opacity=0.07).encode(
        alt.Y("price:Q", title=None, scale=alt.Scale(zero=False)), alt.Y2(datum=c["price"].min()))
    line = base.mark_line(color=theme.ACCENT).encode(
        alt.Y("price:Q", scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("time:T", title="UTC", format="%H:%M"), alt.Tooltip("price:Q", format=",.6g"),
                 alt.Tooltip("move_1m_pct:Q", title="1 min %", format="+.2f"),
                 alt.Tooltip("ret_z:Q", title="move σ", format="+.1f")])
    chart = area + line
    if not coin_alerts.empty:
        chart += alt.Chart(coin_alerts).mark_rule(color=theme.NEG, strokeDash=[3, 3], opacity=0.8).encode(
            x_time(), tooltip=[alt.Tooltip("time:T", title="alert (UTC)", format="%H:%M"), "risk:N", "cause:N"])
    return chart.properties(height=260)


def anomaly_chart(c: pd.DataFrame, threshold):
    scored = c.dropna(subset=["anomaly_score"])
    hi = max([scored["anomaly_score"].max() if not scored.empty else 0.5, (threshold or 0) + 0.03])
    lo = min([scored["anomaly_score"].min() if not scored.empty else 0.3, 0.3])
    y = alt.Y("anomaly_score:Q", title=None, scale=alt.Scale(domain=[lo, hi]))
    chart = alt.Chart(scored).mark_line(color=theme.ACCENT_2, point=alt.OverlayMarkDef(size=10)).encode(
        x_time(), y, tooltip=[alt.Tooltip("time:T", title="UTC", format="%H:%M"),
                              alt.Tooltip("anomaly_score:Q", title="score", format=".3f"),
                              alt.Tooltip("ret_z:Q", title="move σ", format="+.1f"),
                              alt.Tooltip("volume_z:Q", title="volume σ", format="+.1f")])
    if threshold:
        t = pd.DataFrame({"y": [threshold], "label": [f"alert threshold {threshold:.3f}"]})
        chart += alt.Chart(t).mark_rule(color=theme.NEG, strokeDash=[5, 4]).encode(y="y:Q")
        chart += alt.Chart(t).mark_text(color=theme.NEG, align="left", dx=4, dy=-7, fontSize=11).encode(
            y="y:Q", text="label:N", x=alt.value(0))
    fallback = c[c["anomaly_score"].isna()]
    if not fallback.empty:   # minutes scored by the rule (endpoint unavailable): shown, never hidden
        chart += alt.Chart(fallback.assign(y=lo)).mark_tick(color=theme.WARN, thickness=2, size=8).encode(
            x_time(), y=alt.Y("y:Q"), tooltip=[alt.Tooltip("time:T", title="rule fallback (UTC)", format="%H:%M")])
    return chart.properties(height=230)


def volatility_chart(c: pd.DataFrame):
    now = c["time"].max()
    fc = (c[["time", "forecast_vol_60m_pct"]].dropna()
          .assign(time=lambda d: d["time"] + pd.Timedelta(minutes=60), series="Forecast (for that hour)")
          .rename(columns={"forecast_vol_60m_pct": "vol"}))
    real = (c[["time", "vol_last_60m_pct"]].dropna().assign(series="Realized (last 60 min)")
            .rename(columns={"vol_last_60m_pct": "vol"}))
    data = pd.concat([real, fc])
    color = alt.Color("series:N", scale=alt.Scale(domain=["Realized (last 60 min)", "Forecast (for that hour)"],
                                                  range=[theme.MUTED, theme.ACCENT]))
    lines = alt.Chart(data).mark_line().encode(
        x_time(), alt.Y("vol:Q", title=None, axis=alt.Axis(format=".2f")), color,
        strokeDash=alt.condition(alt.datum.series == "Forecast (for that hour)", alt.value([5, 3]), alt.value([1, 0])),
        tooltip=[alt.Tooltip("time:T", title="UTC", format="%H:%M"), "series:N",
                 alt.Tooltip("vol:Q", title="% over 60 min", format=".3f")])
    horizon = alt.Chart(pd.DataFrame({"a": [now], "b": [now + pd.Timedelta(minutes=60)]})).mark_rect(
        color=theme.ACCENT, opacity=0.05).encode(x="a:T", x2="b:T")
    now_rule = alt.Chart(pd.DataFrame({"t": [now]})).mark_rule(color=theme.FAINT, strokeDash=[2, 2]).encode(x="t:T")
    return (horizon + lines + now_rule).properties(height=230)


# ---------------------------------------------------------------- views
def view_overview(df, latest, all_alerts, threshold, report):
    now_ms = int(time.time() * 1000)
    level, reasons = market_risk(latest, all_alerts, threshold, now_ms)
    real_24h = [a for a in all_alerts if not a.get("test") and (a.get("minute_ms") or 0) >= now_ms - 86_400_000]
    critical_24h = [a for a in real_24h if a.get("risk") == "high"]
    fv = latest["forecast_vol_60m_pct"].dropna()
    lv = latest["vol_last_60m_pct"].dropna()
    served = df.tail(len(SYMBOLS) * 60)
    model_share = (served["detector"] == "model").mean() if "detector" in served and len(served) else 0

    left, right = st.columns([1.15, 2], gap="medium")
    with left:
        st.markdown(ui.risk_hero(level, reasons, RULE_TEXT), unsafe_allow_html=True)
    with right:
        st.markdown(ui.kpi_grid([
            ui.kpi("Critical alerts · 24 h", str(len(critical_24h)), f"{len(real_24h)} alerts in total",
                   "neg" if critical_24h else ""),
            ui.kpi("Assets monitored", f"{len(latest)} / {len(SYMBOLS)}", "Binance spot · 1-min candles"),
            ui.kpi("Avg forecast volatility", ui.fmt_pct(fv.mean(), signed=False) if not fv.empty else "—",
                   f"next 60 min · last hour {ui.fmt_pct(lv.mean(), signed=False)}" if not lv.empty else "next 60 min"),
            ui.kpi("Anomaly detector", "SageMaker" if latest["detector"].eq("model").any() else "Rule fallback",
                   f"model served {model_share:.0%} of the last hour"),
            ui.kpi("Last minute processed", df["time"].max().strftime("%H:%M UTC"),
                   ago_ms(int(df["minute"].max()) + 60_000)),
            ui.kpi("Models", (report or {}).get("run", "—"), "XGBoost · Isolation Forest"),
        ]), unsafe_allow_html=True)

    st.markdown(ui.section("Market now", "sorted by anomaly score · trend = last 60 min"), unsafe_allow_html=True)
    market_table(df, latest, threshold)

    a_col, n_col = st.columns(2, gap="medium")
    with a_col:
        st.markdown(ui.section("Latest alerts", "explained by the LLM agent"), unsafe_allow_html=True)
        if not all_alerts:
            st.caption("No alert yet.")
        for a in all_alerts[:3]:
            with st.container(border=True):
                st.markdown(ui.alert_card(a, a.get("context") or {}), unsafe_allow_html=True)
    with n_col:
        st.markdown(ui.section("Latest intelligence", "news feed"), unsafe_allow_html=True)
        items, err = safe(news, default=[])
        with st.container(border=True):
            if err:
                st.caption("News feed unavailable right now.")
            elif not items:
                st.caption("No news yet.")
            st.markdown("".join(ui.news_item(n, ago_ms(n.get("published_ms"))) for n in (items or [])[:6]),
                        unsafe_allow_html=True)


def market_table(df, latest, threshold):
    trend = df.groupby("symbol")["price"].apply(lambda s: s.tail(60).round(8).tolist())
    t = latest.assign(trend=trend).reset_index()
    watch = (threshold or 1) * 0.9

    def status(r):
        if r["detector"] != "model" or pd.isna(r["anomaly_score"]):
            return "Rule" + (" · alert" if r.get("anomaly") else "")
        return "Anomaly" if r.get("anomaly") else "Watch" if r["anomaly_score"] >= watch else "Normal"

    t["status"] = t.apply(status, axis=1)
    t["asset"] = t["symbol"].map(short)
    t = t.sort_values("anomaly_score", ascending=False, na_position="last")
    cols = ["asset", "price", "move_1m_pct", "move_15m_pct", "ret_z", "volume_z", "anomaly_score", "status",
            "forecast_vol_60m_pct", "vol_last_60m_pct", "trend"]
    shown = t[cols]

    def color_move(v):
        return "" if pd.isna(v) or v == 0 else f"color: {theme.POS if v > 0 else theme.NEG}"

    def color_status(v):
        return {"Anomaly": f"color: {theme.NEG}; font-weight: 600", "Watch": f"color: {theme.WARN}",
                "Normal": f"color: {theme.MUTED}"}.get(v, f"color: {theme.FAINT}")

    styled = (shown.style
              .format({"price": "{:,.6g}", "move_1m_pct": "{:+.2f}%", "move_15m_pct": "{:+.2f}%",
                       "ret_z": "{:+.1f}", "volume_z": "{:+.1f}", "anomaly_score": "{:.3f}",
                       "forecast_vol_60m_pct": "{:.2f}%", "vol_last_60m_pct": "{:.2f}%"}, na_rep="—")
              .map(color_move, subset=["move_1m_pct", "move_15m_pct", "ret_z"])
              .map(color_status, subset=["status"]))
    st.dataframe(styled, use_container_width=True, hide_index=True, height=38 + 35 * len(shown), column_config={
        "asset": st.column_config.TextColumn("Asset", width="small"),
        "price": st.column_config.NumberColumn("Price (USDT)", format="%.6g"),
        "move_1m_pct": st.column_config.NumberColumn("1 min", format="%+.2f%%", help="Price change over the last minute"),
        "move_15m_pct": st.column_config.NumberColumn("15 min", format="%+.2f%%"),
        "ret_z": st.column_config.NumberColumn("Move σ", format="%+.1f",
                                               help="This minute's move in standard deviations of the last hour"),
        "volume_z": st.column_config.NumberColumn("Volume σ", format="%+.1f",
                                                  help="Volume vs the previous 24 h, in standard deviations"),
        "anomaly_score": st.column_config.ProgressColumn(
            "Anomaly score", min_value=0.3, max_value=0.85, format="%.3f",
            help=(f"Isolation Forest score; alert at {threshold:.3f}, watch from {watch:.3f}" if threshold
                  else "Isolation Forest score")),
        "status": st.column_config.TextColumn("Status", width="small"),
        "forecast_vol_60m_pct": st.column_config.NumberColumn("Vol forecast 60 min", format="%.2f%%",
                                                              help="XGBoost forecast of next hour's realized volatility"),
        "vol_last_60m_pct": st.column_config.NumberColumn("Vol last 60 min", format="%.2f%%"),
        "trend": st.column_config.LineChartColumn("Trend · 60 min", width="medium"),
    })


def view_market(df, all_alerts, threshold):
    c1, c2, _ = st.columns([1.2, 1.4, 3])
    coin = c1.selectbox("Asset", SYMBOLS, format_func=short, key="coin")
    hours = c2.select_slider("Window", options=[1, 3, 6, 12, 24, 48], value=st.session_state.get("hours", 6),
                             format_func=lambda h: f"{h} h")
    if hours != st.session_state.get("hours", 6):      # kept outside the widget: survives view changes
        st.session_state["hours"] = hours
        st.rerun(scope="fragment")
    c = df[df["symbol"] == coin]
    if c.empty:
        st.info(f"No data for {short(coin)} in this window yet.")
        return
    last = c.iloc[-1]
    st.markdown(ui.kpi_grid([
        ui.kpi("Price", f"{last['price']:,.6g}", "USDT"),
        ui.kpi("Move 15 min", ui.fmt_pct(last["move_15m_pct"]), f"1 min {ui.fmt_pct(last['move_1m_pct'])}",
               ui.tone(last["move_15m_pct"])),
        ui.kpi("Anomaly score", f"{last['anomaly_score']:.3f}" if pd.notna(last["anomaly_score"]) else "rule",
               f"threshold {threshold:.3f}" if threshold else ""),
        ui.kpi("Vol forecast 60 min", ui.fmt_pct(last["forecast_vol_60m_pct"], signed=False),
               f"last hour {ui.fmt_pct(last['vol_last_60m_pct'], signed=False)}"),
    ]), unsafe_allow_html=True)

    coin_alerts = pd.DataFrame([{"time": pd.to_datetime(a["minute_ms"], unit="ms"), "risk": a.get("risk"),
                                 "cause": a.get("cause")} for a in all_alerts
                                if a.get("symbol") == coin and (a.get("minute_ms") or 0) >= c["minute"].min()])
    st.markdown(ui.section(f"{short(coin)} price", "UTC · dashed red lines = alerts"), unsafe_allow_html=True)
    st.altair_chart(price_chart(c, coin_alerts), use_container_width=True, theme=None)

    left, right = st.columns(2, gap="medium")
    with left:
        st.markdown(ui.section("Anomaly score", "Isolation Forest · SageMaker cs-anomaly"), unsafe_allow_html=True)
        st.altair_chart(anomaly_chart(c, threshold), use_container_width=True, theme=None)
        st.caption("Above the red line = anomaly (1 minute in 2,000 during training). Amber ticks: minutes "
                   "scored by the fallback rule because the endpoint did not answer.")
    with right:
        st.markdown(ui.section("Volatility · forecast vs realized", "XGBoost · SageMaker cs-xgb"),
                    unsafe_allow_html=True)
        st.altair_chart(volatility_chart(c), use_container_width=True, theme=None)
        st.caption("Each forecast is drawn at the end of the hour it predicts, so it can be compared with the "
                   "realized value. Shaded band: the hour ahead, where only forecasts exist.")


def view_alerts(all_alerts):
    f1, f2, f3 = st.columns([2, 1.4, 1])
    sev = f1.pills("Severity", ["high", "medium", "low"], selection_mode="multi", default=["high", "medium", "low"],
                   format_func=str.title, key="sev")
    asset = f2.selectbox("Asset", ["All"] + SYMBOLS, format_func=lambda s: s if s == "All" else short(s), key="a_asset")
    tests = f3.toggle("Show [TEST] alerts", value=True, key="tests")
    shown = [a for a in all_alerts if (a.get("risk") in (sev or [])) and (asset == "All" or a.get("symbol") == asset)
             and (tests or not a.get("test"))]
    st.markdown(ui.section(f"{len(shown)} alert(s)", "most recent first · severity set by rules, explanation by the LLM"),
                unsafe_allow_html=True)
    if not shown:
        st.info("No alert matches these filters.")
    for a in shown[:40]:
        ctx = a.get("context") or {}
        with st.container(border=True):
            st.markdown(ui.alert_card(a, ctx), unsafe_allow_html=True)
            with st.expander("Evidence and context"):
                st.markdown(f"Detected by **{ctx.get('detector', 'rule')}** · explained by **{a.get('by')}** "
                            f"· confidence **{a.get('confidence')}**")
                if a.get("evidence_urls"):
                    st.markdown("Sources cited by the explanation: " + ui.link_list(a["evidence_urls"]),
                                unsafe_allow_html=True)
                else:
                    st.caption("No source cited: the explanation relies on market data only.")
                if a.get("news"):
                    st.markdown("".join(ui.news_item({**n, "coin": a.get("symbol")}, f"{n.get('minutes_before')} min before")
                                        for n in a["news"][:6]), unsafe_allow_html=True)
                facts = {k: ctx.get(k) for k in ("price", "ret_z", "volume_z", "idio_z", "coins_up_over_1pct",
                                                 "coins_down_over_1pct", "vol_last_60m_pct") if k in ctx}
                if facts:
                    st.dataframe(pd.DataFrame([facts]), hide_index=True, use_container_width=True)


def view_news():
    items, err = safe(news, default=[])
    coins = st.pills("Asset", ["All"] + [short(s) for s in SYMBOLS] + ["MARKET"], default="All", key="n_asset")
    if err:
        st.error("The news feed is unavailable right now.")
        return
    shown = [n for n in items if coins in (None, "All") or short(str(n.get("coin"))) == coins]
    st.markdown(ui.section(f"{len(shown)} recent items", "RSS + CryptoPanic, tagged by coin"), unsafe_allow_html=True)
    if not shown:
        st.info("No news for this asset yet.")
        return
    with st.container(border=True):
        st.markdown("".join(ui.news_item(n, ago_ms(n.get("published_ms"))) for n in shown), unsafe_allow_html=True)


def view_models(df, report, threshold):
    if not report:
        st.info("No model report yet: run ml/train.py on the instance.")
        return
    a, v = report["anomaly"], report["volatility"]
    st.markdown(ui.section("Model performance", f"offline evaluation · run {report['run']} · trained on "
                           f"{report['history_from'][:10]} → {v['train_until'][:10]}, tested on the months after"),
                unsafe_allow_html=True)
    left, right = st.columns(2, gap="medium")
    with left:
        with st.container(border=True):
            st.markdown("**Volatility forecast · XGBoost**")
            st.caption("Predicts how much the price will move over the next hour. Compared with a simple rule: "
                       "“the next hour will be like the last one”.")
            st.markdown(ui.kpi_grid([
                ui.kpi("Test R²", f"{v['test_r2']:.3f}", f"baseline {v['baseline_last_hour_r2']:.3f}"),
                ui.kpi("Error vs baseline", f"−{v['improvement_vs_baseline_pct']:.1f}%",
                       f"RMSE {num(v.get('test_rmse'))} vs {num(v.get('baseline_last_hour_rmse'))}", "pos"),
                ui.kpi("Trees", str(v["best_iteration"] + 1),
                       f"{v['test_rows']:,} test rows" if v.get("test_rows") else ""),
            ]), unsafe_allow_html=True)
            cmp = pd.DataFrame({"model": ["XGBoost", "Baseline: last hour"],
                                "R²": [v["test_r2"], v["baseline_last_hour_r2"]]})
            st.altair_chart(alt.Chart(cmp).mark_bar(cornerRadiusEnd=3, height=16).encode(
                alt.X("R²:Q", scale=alt.Scale(domain=[0, 1]), title="R² on unseen months (higher is better)"),
                alt.Y("model:N", title=None, sort=None),
                color=alt.Color("model:N", scale=alt.Scale(range=[theme.ACCENT, theme.FAINT]), legend=None),
                tooltip=["model:N", alt.Tooltip("R²:Q", format=".3f")]).properties(height=90),
                use_container_width=True, theme=None)
            imp = pd.DataFrame([(FEATURE_NAMES.get(k, k), g) for k, g in v["feature_importance_gain"].items()],
                               columns=["feature", "gain"])
            imp["share"] = imp["gain"] / imp["gain"].sum()
            st.markdown("**What the model looks at** · share of total gain")
            st.altair_chart(alt.Chart(imp).mark_bar(color=theme.ACCENT, cornerRadiusEnd=3).encode(
                alt.X("share:Q", title=None, axis=alt.Axis(format="%")), alt.Y("feature:N", sort="-x", title=None),
                tooltip=["feature:N", alt.Tooltip("share:Q", format=".1%")]).properties(height=26 * len(imp)),
                use_container_width=True, theme=None)
    with right:
        with st.container(border=True):
            st.markdown("**Anomaly detection · Isolation Forest**")
            st.caption("Learns what a normal minute looks like (move, range, volume, trades, buy/sell pressure, "
                       "coin-specific move) and scores how isolated each new minute is.")
            share = a.get("share_of_6sigma_moves_flagged")
            st.markdown(ui.kpi_grid([
                ui.kpi("Alert threshold", f"{a['threshold']:.3f}",
                       f"top {100 * (1 - a['quantile']):.2f}% of training minutes" if a.get("quantile") else ""),
                ui.kpi("Alerts / day", f"{a['test_alerts_per_day_all_coins']}", "all coins, test months"),
                ui.kpi("≥6σ moves flagged", f"{100 * share:.0f}%" if share is not None else "—",
                       "large moves with normal volume are not flagged"),
            ]), unsafe_allow_html=True)
            st.markdown("**Strongest anomalies in the test months**")
            top = pd.DataFrame(a["top_test_anomalies"])
            if not top.empty:
                top["asset"] = top["symbol"].map(short)
                st.dataframe(top[["minute", "asset", "score", "ret_z", "volume_z"]], hide_index=True,
                             use_container_width=True, column_config={
                                 "minute": st.column_config.TextColumn("Minute (UTC)"),
                                 "score": st.column_config.NumberColumn("Score", format="%.3f"),
                                 "ret_z": st.column_config.NumberColumn("Move σ", format="%+.1f"),
                                 "volume_z": st.column_config.NumberColumn("Volume σ", format="%+.1f")})

    st.markdown(ui.section("Operational health", "live serving · from cs-live over the selected window"),
                unsafe_allow_html=True)
    served = (df["detector"] == "model").mean() if not df.empty else 0
    lag = time.time() - (int(df["minute"].max()) + 60_000) / 1000 if not df.empty else None
    per_min = df.groupby("minute")["symbol"].nunique() if not df.empty else pd.Series(dtype=int)
    st.markdown(ui.kpi_grid([
        ui.kpi("Minutes scored by SageMaker", f"{served:.1%}", "rest: rule fallback (endpoint retry failed)",
               "pos" if served >= 0.95 else "warn"),
        ui.kpi("Pipeline lag", f"{lag:.0f} s" if lag is not None else "—", "since the last closed minute"),
        ui.kpi("Coins per minute", f"{per_min.mean():.1f}" if not per_min.empty else "—", f"of {len(SYMBOLS)}"),
        ui.kpi("Minutes recorded", f"{df['minute'].nunique():,}" if not df.empty else "0", "in the window"),
    ]), unsafe_allow_html=True)


# ---------------------------------------------------------------- page
st.session_state.setdefault("view", "Overview")


@st.fragment(run_every=60)
def page():
    df, err_live = safe(live, st.session_state.get("hours", 6), default=pd.DataFrame())
    all_alerts, err_alerts = safe(alerts, default=[])
    report, _ = safe(model_report)
    threshold = (report or {}).get("anomaly", {}).get("threshold")

    if df is None or df.empty:
        status, data_time, detector = ("Offline", "—", "—")
    else:
        lag = time.time() - (int(df["minute"].max()) + 60_000) / 1000
        status = "Live" if lag < 180 else "Delayed" if lag < 900 else "Offline"
        data_time = df["time"].max().strftime("%Y-%m-%d %H:%M UTC")
        latest_det = df.groupby("symbol").tail(1)["detector"]
        detector = "SageMaker" if (latest_det == "model").any() else "Rule fallback"
    st.markdown(ui.header(status, ui.status_color(status), data_time, detector), unsafe_allow_html=True)

    nav, refresh = st.columns([6, 1])
    with nav:
        view = st.segmented_control("View", VIEWS, key="view", label_visibility="collapsed") or "Overview"
    with refresh:
        if st.button("↻ Refresh", use_container_width=True, help="Reload now (otherwise every minute)"):
            last = st.session_state.get("last_refresh", 0)
            if time.time() - last > 15:            # public page: no hammering of the backend
                st.session_state["last_refresh"] = time.time()
                live.clear(), alerts.clear(), news.clear()
            st.rerun(scope="fragment")

    if err_live:
        st.error("Live data is unavailable right now (DynamoDB). The page will retry within a minute.")
    if df is None or df.empty:
        st.warning("No live data yet in cs-live: sentinel-lite writes one row per coin every minute.")
        if view != "Models":
            return
        df = pd.DataFrame(columns=["minute", "symbol", "detector", "time"])
    if err_alerts:
        st.warning("Alerts are unavailable right now.")

    latest = df.groupby("symbol").tail(1).set_index("symbol") if not df.empty else df
    if view == "Overview":
        view_overview(df, latest, all_alerts, threshold, report)
    elif view == "Market":
        view_market(df, all_alerts, threshold)
    elif view == "Alerts":
        view_alerts(all_alerts)
    elif view == "News":
        view_news()
    else:
        view_models(df, report, threshold)


page()
