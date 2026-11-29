"""Overall market risk: a transparent rule on REAL live data (no model of its own).

  critical  a high-risk alert in the last 60 min, or >= 2 coins flagged anomalous right now
  high      any alert in the last 60 min, or 1 coin flagged right now
  elevated  an anomaly score >= 90 % of the alert threshold, or the volatility model expects the
            next hour >= 1.5x the last one, or >= 3 coins moved >= 2 % in 15 min
  normal    none of the above

[TEST] alerts are ignored. Returns the level and the reasons, shown on the dashboard.
"""
import math

import pandas as pd

RULE_TEXT = ("Critical: high-risk alert in the last hour or ≥2 coins anomalous now · High: any alert in the "
             "last hour or 1 coin anomalous · Elevated: score ≥90 % of threshold, forecast vol ≥1.5× last hour, "
             "or ≥3 coins moved ≥2 % in 15 min")


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def market_risk(latest: pd.DataFrame, alerts: list[dict], threshold: float | None, now_ms: int):
    """latest: one row per coin (index = symbol) from cs-live. alerts: cs-alerts items."""
    hour_ago = now_ms - 3_600_000
    recent = [a for a in alerts if not a.get("test") and (a.get("minute_ms") or 0) >= hour_ago]
    flagged = [s for s, r in latest.iterrows() if bool(r.get("anomaly"))] if not latest.empty else []
    reasons = []

    high_recent = [a for a in recent if a.get("risk") == "high"]
    if high_recent or len(flagged) >= 2:
        if high_recent:
            reasons.append(f"{len(high_recent)} high-risk alert(s) in the last hour "
                           f"({', '.join(sorted({a.get('symbol', '?') for a in high_recent}))})")
        if len(flagged) >= 2:
            reasons.append(f"{len(flagged)} coins flagged anomalous this minute: {', '.join(flagged)}")
        return "critical", reasons
    if recent or flagged:
        if recent:
            reasons.append(f"{len(recent)} alert(s) in the last hour")
        if flagged:
            reasons.append(f"{flagged[0]} flagged anomalous this minute")
        return "high", reasons

    if not latest.empty:
        scores = latest["anomaly_score"].dropna() if "anomaly_score" in latest else pd.Series(dtype=float)
        if threshold and not scores.empty and scores.max() >= 0.9 * threshold:
            reasons.append(f"{scores.idxmax()} anomaly score {scores.max():.3f}, near the {threshold:.3f} threshold")
        fv = latest["forecast_vol_60m_pct"].dropna() if "forecast_vol_60m_pct" in latest else pd.Series(dtype=float)
        lv = latest["vol_last_60m_pct"].dropna() if "vol_last_60m_pct" in latest else pd.Series(dtype=float)
        if not fv.empty and not lv.empty and lv.mean() > 0 and fv.mean() >= 1.5 * lv.mean():
            reasons.append(f"volatility expected to rise: {fv.mean():.2f}% next hour vs {lv.mean():.2f}% last hour")
        movers = latest["move_15m_pct"].abs() >= 2 if "move_15m_pct" in latest else pd.Series(dtype=bool)
        if movers.sum() >= 3:
            reasons.append(f"{int(movers.sum())} coins moved ≥2 % in 15 min")
    if reasons:
        return "elevated", reasons
    return "normal", ["no alert in the last hour, no coin near the anomaly threshold, volatility steady"]
