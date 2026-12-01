import pandas as pd

from web.risk import market_risk

NOW = 1_800_000_000_000


def latest(**over):
    base = {"anomaly": False, "anomaly_score": 0.45, "forecast_vol_60m_pct": 0.40,
            "vol_last_60m_pct": 0.40, "move_15m_pct": 0.3}
    rows = {s: dict(base) for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT")}
    for s, kv in over.items():
        rows[s].update(kv)
    return pd.DataFrame.from_dict(rows, orient="index")


def alert(risk, minutes_ago, test=False, symbol="BTCUSDT"):
    return {"risk": risk, "minute_ms": NOW - minutes_ago * 60_000, "test": test, "symbol": symbol}


def test_levels():
    assert market_risk(latest(), [], 0.738, NOW)[0] == "normal"
    assert market_risk(latest(BTCUSDT={"anomaly_score": 0.70}), [], 0.738, NOW)[0] == "elevated"
    assert market_risk(latest(BTCUSDT={"forecast_vol_60m_pct": 1.5}), [], 0.738, NOW)[0] == "elevated"
    assert market_risk(latest(BTCUSDT={"anomaly": True}), [], 0.738, NOW)[0] == "high"
    assert market_risk(latest(), [alert("low", 30)], 0.738, NOW)[0] == "high"
    assert market_risk(latest(), [alert("high", 30)], 0.738, NOW)[0] == "critical"
    two = latest(BTCUSDT={"anomaly": True}, ETHUSDT={"anomaly": True})
    level, reasons = market_risk(two, [], 0.738, NOW)
    assert level == "critical" and "BTCUSDT" in reasons[0]


def test_old_and_test_alerts_ignored():
    assert market_risk(latest(), [alert("high", 90), alert("high", 5, test=True)], 0.738, NOW)[0] == "normal"
