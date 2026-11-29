"""Smoke test: the whole dashboard renders against fake serving-layer data, without errors."""
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")
NOW_MS = int(time.time() // 60 * 60_000)


def fake_live(symbol, since_ms):
    rows = []
    for i in range(90):
        t = NOW_MS - (89 - i) * 60_000
        rows.append({"symbol": symbol, "minute": t, "price": 100 + i * 0.1, "move_1m_pct": 0.1,
                     "move_15m_pct": 0.5, "ret_z": 1.0, "volume_z": 0.5, "idio_z": 0.2,
                     "vol_last_60m_pct": 0.6, "detector": "model", "anomaly_score": 0.5 + i / 1000,
                     "anomaly": False, "forecast_vol_60m_pct": None if i < 5 else 0.7})
    return rows


ALERT = {"alert_id": "BTCUSDT-1", "symbol": "BTCUSDT", "minute_ms": NOW_MS - 600_000,
         "minute_utc": "2026-11-29 17:00", "risk": "medium", "cause": "news-driven", "test": False,
         "summary": "A listed headline explains it.", "confidence": "medium", "by": "openai/gpt-oss-120b",
         "latency_s": 0.6, "evidence_urls": ["https://n/1"],
         "context": {"move_1m_pct": -1.2, "ret_z": -7.5, "move_15m_pct": -2.1, "anomaly_score": 0.77,
                     "forecast_vol_60m_pct": 1.4, "detector": "isolation-forest"},
         "news": [{"title": "Exchange hack", "url": "https://n/1", "source": "x", "minutes_before": 4}]}

REPORT = {"run": "20261129-1706", "history_from": "2025-11-02", "history_to": "2026-10-31", "seconds": 107,
          "anomaly": {"threshold": 0.738, "test_alerts_per_day_all_coins": 7.5,
                      "share_of_6sigma_moves_flagged": 0.344,
                      "top_test_anomalies": [{"minute": "2026-09-21", "symbol": "BTCUSDT", "score": 0.78,
                                              "ret_z": 9.8, "volume_z": 6.5}]},
          "volatility": {"test_r2": 0.80, "baseline_last_hour_r2": 0.73, "test_rmse": 0.28,
                         "improvement_vs_baseline_pct": 15.3, "best_iteration": 289,
                         "train_until": "2026-08-31", "feature_importance_gain": {"rv_60m": 325.8, "rv_1d": 62.1}}}


@pytest.fixture(autouse=True)
def fresh_cache():
    import streamlit as st
    st.cache_data.clear()       # the app caches reads for ~1 min: never share them between tests


@pytest.fixture
def fake_backend(monkeypatch):
    import common.serving as serving
    import common.storage as storage
    monkeypatch.setattr(serving, "read_live", fake_live)
    monkeypatch.setattr(serving, "read_alerts", lambda limit=100: [ALERT])
    monkeypatch.setattr(serving, "read_news", lambda coins, limit=30: [
        {"title": "Exchange hack", "url": "https://n/1", "source": "x", "coin": "BTCUSDT",
         "published_ms": NOW_MS - 900_000, "ts_id": "1"}])
    monkeypatch.setattr(storage, "list_keys", lambda prefix: ["models/20261129-1706/metrics.json"])
    monkeypatch.setattr(storage, "get_bytes", lambda key: json.dumps(REPORT).encode())


def test_dashboard_renders(fake_backend):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    labels = [m.label for m in at.metric]
    assert "Coins live" in labels and "Test R²" in labels and "Anomaly score" in labels
    assert at.metric[labels.index("Detector")].value == "SageMaker model"
    assert at.metric[labels.index("Alerts, last 24 h")].value == "1"
    assert any("BTCUSDT" in e.label and "MEDIUM" in e.label for e in at.expander)


def test_dashboard_without_data(monkeypatch):
    import common.serving as serving
    import common.storage as storage
    monkeypatch.setattr(serving, "read_live", lambda s, since: [])
    monkeypatch.setattr(serving, "read_alerts", lambda limit=100: [])
    monkeypatch.setattr(serving, "read_news", lambda coins, limit=30: [])
    monkeypatch.setattr(storage, "list_keys", lambda prefix: [])
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert any("No live data yet" in w.value for w in at.warning)
