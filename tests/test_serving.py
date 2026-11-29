import math
from decimal import Decimal

import numpy as np

from common.serving import from_ddb, to_ddb


def test_ddb_conversion_roundtrip():
    item = {"price": np.float32(60012.5), "n": np.int64(3), "flag": True, "none": None,
            "nan": float("nan"), "inf": math.inf, "list": [1.5, float("nan"), "x"], "s": "BTC",
            "nested": {"z": -4.25}}
    d = to_ddb(item)
    assert d["price"] == Decimal("60012.5") and d["n"] == 3 and d["flag"] is True
    assert "nan" not in d and "inf" not in d and "none" not in d
    assert d["list"] == [Decimal("1.5"), "x"] and d["nested"] == {"z": Decimal("-4.25")}
    back = from_ddb(d)
    assert back["price"] == 60012.5 and isinstance(back["n"], int) and back["nested"]["z"] == -4.25


def test_live_rows_written_each_minute(no_dynamodb, monkeypatch):
    import prototype.sentinel_lite as sl
    bot = sl.SentinelLite()
    monkeypatch.setattr(bot.models, "anomaly", lambda feats: {s: {"score": 0.5, "anomaly": False} for s in feats})
    monkeypatch.setattr(bot.models, "volatility", lambda feats: {s: 0.8 for s in feats})
    rng = np.random.default_rng(0)
    t0 = 1_763_600_000_000 // 60_000 * 60_000
    for s in ("BTCUSDT", "ETHUSDT"):
        price = 100.0
        for i in range(120):
            price *= float(np.exp(rng.normal(0, 1e-3)))
            bot.bars[s].append((t0 + i * 60_000, price, price, price, price, 10.0, 50.0, 5.0))
    bot.process(t0 + 119 * 60_000)
    rows = no_dynamodb["live"]
    assert {r["symbol"] for r in rows} == {"BTCUSDT", "ETHUSDT"}
    r = rows[0]
    assert r["minute"] == t0 + 119 * 60_000 and r["detector"] == "model" and r["anomaly_score"] == 0.5
    assert r["forecast_vol_60m_pct"] == 0.8 and r["price"] > 0 and r["anomaly"] is False
