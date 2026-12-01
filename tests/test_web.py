"""The web API on a fake serving layer: every route, validation, outage handling, static files."""
import json
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

NOW_MS = int(time.time() // 60 * 60_000)
REPORT = {"run": "20261129-1706", "history_from": "2025-11-02", "history_to": "2026-10-31", "seconds": 107,
          "symbols": ["BTCUSDT", "ETHUSDT"],
          "anomaly": {"threshold": 0.738, "quantile": 0.9995, "test_alerts_per_day_all_coins": 7.5,
                      "share_of_6sigma_moves_flagged": 0.344, "train_rows": 4352269, "top_test_anomalies": []},
          "volatility": {"test_r2": 0.80, "baseline_last_hour_r2": 0.73, "test_rmse": 0.28,
                         "baseline_last_hour_rmse": 0.33, "improvement_vs_baseline_pct": 15.3, "best_iteration": 289,
                         "train_until": "2026-08-31", "test_rows": 58560, "feature_importance_gain": {"rv_60m": 3.0}}}


def live_rows(symbol, since_ms):
    rows = []
    for i in range(120):
        t = NOW_MS - (119 - i) * 60_000 - 60_000
        rows.append({"symbol": symbol, "minute": t, "price": 100 + i, "move_1m_pct": 0.1, "move_15m_pct": -0.4 if symbol == "ETHUSDT" else 0.5,
                     "ret_z": 1.0, "volume_z": 0.5, "idio_z": 0.1, "vol_last_60m_pct": 0.5,
                     "detector": "rule" if i == 50 else "model", "anomaly_score": None if i == 50 else 0.5,
                     "anomaly": symbol == "BTCUSDT" and i == 119, "forecast_vol_60m_pct": 0.6})
    return [r for r in rows if r["minute"] >= since_ms]


ALERT = {"alert_id": "BTCUSDT-1", "symbol": "BTCUSDT", "minute_ms": NOW_MS - 600_000, "minute_utc": "x",
         "risk": "high", "cause": "news-driven", "test": False, "summary": "<b>hack</b>", "confidence": "high",
         "by": "llm", "latency_s": 0.6, "evidence_urls": ["https://n/1"],
         "context": {"anomaly_score": 0.8}, "news": [{"title": "Hack", "url": "https://n/1", "source": "x", "minutes_before": 4}]}


@pytest.fixture
def client(monkeypatch):
    import common.serving as serving
    import common.storage as storage
    from web import data
    data._cache.clear()
    monkeypatch.setattr(serving, "read_live", live_rows)
    monkeypatch.setattr(serving, "read_alerts", lambda limit=200: [ALERT])
    monkeypatch.setattr(serving, "read_news", lambda coins, limit=60: [
        {"title": "Hack", "url": "https://n/1", "source": "x", "coin": "BTCUSDT", "published_ms": NOW_MS - 900_000},
        {"title": "Other", "url": "https://n/2", "source": "y", "coin": "MARKET", "published_ms": NOW_MS - 1_900_000}])
    monkeypatch.setattr(data, "list_keys", lambda prefix: ["models/20261129-1706/metrics.json"] if prefix == "models/"
                        else [f"{prefix}hour=10/{NOW_MS // 1000 - 120}.json"])
    monkeypatch.setattr(data, "get_bytes", lambda key: json.dumps(REPORT).encode())
    from web.server import app
    yield TestClient(app)
    data._cache.clear()


def test_summary(client):
    d = client.get("/api/summary?hours=6").json()
    assert d["status"]["state"] == "live" and d["status"]["engine"] == "sagemaker"
    assert d["risk"]["level"] == "critical"                       # high alert 10 min ago
    assert d["counts"]["anomalies_now"] == ["BTCUSDT"] and d["counts"]["alerts_1h"] == 1
    assert d["counts"]["breadth_down"] >= 1 and d["threshold"] == 0.738
    btc = next(a for a in d["assets"] if a["symbol"] == "BTCUSDT")
    assert btc["status"] == "anomaly" and len(btc["spark"]) == 60
    assert d["stress_series"] and abs(d["stress_series"][-1]["ratio"] - 0.5 / 0.738) < 1e-3


def test_market_and_downsampling(client):
    d = client.get("/api/market?symbol=BTCUSDT&hours=6").json()
    assert d["bucket_min"] == 1 and len(d["t"]) == len(d["price"]) == len(d["score"])
    assert d["rule"].count(True) == 1 and d["alerts"][0]["id"] == "BTCUSDT-1"
    d24 = client.get("/api/market?symbol=BTCUSDT&hours=24").json()
    assert d24["bucket_min"] == 5 and len(d24["t"]) < len(d["t"])
    assert any(d24["anomaly"])                                   # the event survives downsampling


def test_other_routes(client):
    assert client.get("/api/alerts").json()["alerts"][0]["summary"] == "<b>hack</b>"   # escaped by the UI, raw in JSON
    news = client.get("/api/news").json()["news"]
    assert news[0]["linked_alerts"][0]["id"] == "BTCUSDT-1" and news[1]["linked_alerts"] == []
    m = client.get("/api/models").json()
    assert m["latest"]["run"] == "20261129-1706" and m["runs"][0]["r2"] == 0.80
    h = client.get("/api/health?hours=6").json()
    assert h["model_share"] < 1 and h["engine_timeline"] and h["lake"]["prices.klines"]["files_today"] == 1
    assert client.get("/api/config").json()["windows"] == [1, 3, 6, 12, 24, 48]


def test_validation(client):
    assert client.get("/api/summary?hours=5").status_code == 400
    assert client.get("/api/market?symbol=EVIL&hours=6").status_code == 400
    assert client.post("/api/summary").status_code == 405


def test_outage_returns_503(client, monkeypatch):
    import common.serving as serving
    from web import data
    data._cache.clear()
    monkeypatch.setattr(serving, "read_live", lambda *a: (_ for _ in ()).throw(RuntimeError("DynamoDB down")))
    r = client.get("/api/summary?hours=6")
    assert r.status_code == 503 and "backend unavailable" in r.json()["detail"]


def test_static_and_headers(client):
    r = client.get("/")
    assert r.status_code == 200 and "CryptoSentinel" in r.text and "/static/js/app.js" in r.text
    assert r.headers["x-content-type-options"] == "nosniff"
    for path in ("/static/css/app.css", "/static/js/app.js", "/static/js/views.js", "/static/js/charts.js", "/static/js/ui.js"):
        assert client.get(path).status_code == 200, path
