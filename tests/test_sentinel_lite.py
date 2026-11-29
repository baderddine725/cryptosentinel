from prototype.sentinel_lite import (is_abnormal, news_before, risk_level, rule_explanation,
                                     validate)

NEWS = [{"title": "Solana network halted", "url": "https://n/1", "source": "coindesk",
         "published_ms": 1_000_000 - 5 * 60_000, "coins": ["SOLUSDT"]},
        {"title": "Later news (after the move)", "url": "https://n/2", "source": "x",
         "published_ms": 1_000_000 + 10 * 60_000, "coins": ["SOLUSDT"]},
        {"title": "Fed decision", "url": "https://n/3", "source": "x",
         "published_ms": 1_000_000 - 20 * 60_000, "coins": []}]


def ctx(move15=-3.0, up=0, down=1, rz=-7.0, vz=4.0, idio=-6.0):
    return {"move_15m_pct": move15, "coins_up_over_1pct": up, "coins_down_over_1pct": down,
            "ret_z": rz, "volume_z": vz, "idio_z": idio,
            "market_moves_15m_pct": {f"C{i}": 0.0 for i in range(10)}}


def test_rule():
    assert is_abnormal({"ret_z": -6.5, "volume_z": 0})
    assert is_abnormal({"ret_z": 4.5, "volume_z": 2.5})
    assert not is_abnormal({"ret_z": 4.5, "volume_z": 0.5})
    assert not is_abnormal({"ret_z": float("nan"), "volume_z": None})


def test_only_news_before_the_move():
    hits = news_before(NEWS, "SOLUSDT", 1_000_000)
    assert [h["url"] for h in hits] == ["https://n/1", "https://n/3"]   # n/2 came after


def test_llm_output_is_checked():
    news = news_before(NEWS, "SOLUSDT", 1_000_000)
    bad = {"cause": "news-driven", "summary": "x", "evidence_urls": ["https://invented"], "confidence": "high"}
    out = validate(bad, news)
    assert out["evidence_urls"] == [] and out["cause"] == "unexplained"   # no evidence, no claim
    good = {"cause": "news-driven", "summary": "x", "evidence_urls": ["https://n/1"], "confidence": "high"}
    assert validate(good, news)["cause"] == "news-driven"
    assert validate({"cause": "aliens"}, news)["cause"] == "unexplained"


def test_rule_explanation_and_risk():
    assert rule_explanation(ctx(down=8), [])["cause"] == "market-wide"
    news = news_before(NEWS, "SOLUSDT", 1_000_000)
    assert rule_explanation(ctx(), news)["cause"] == "news-driven"
    assert rule_explanation(ctx(), [])["cause"] == "possible manipulation"
    assert risk_level(ctx(move15=-6), "news-driven") == "high"
    assert risk_level(ctx(move15=-3, rz=-5), "news-driven") == "medium"
    assert risk_level(ctx(move15=-0.5, rz=-4), "unexplained") == "low"


def test_bedrock_provider(monkeypatch):
    """LLM_PROVIDER=bedrock: Converse API, fenced JSON is parsed, output still validated."""
    import sys
    import types
    import prototype.sentinel_lite as sl

    calls = []

    class FakeBedrock:
        def converse(self, **kw):
            calls.append(kw)
            text = ('```json\n{"cause": "news-driven", "summary": "Halt news.", '
                    '"evidence_urls": ["https://n/1", "https://invented"], "confidence": "medium"}\n```')
            return {"output": {"message": {"content": [{"text": text}]}}}

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda name: FakeBedrock()))
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setenv("LLM_MODEL", "eu.amazon.nova-lite-v1:0")
    out = sl.llm_explanation(ctx(), news_before(NEWS, "SOLUSDT", 1_000_000))
    assert out["cause"] == "news-driven" and out["evidence_urls"] == ["https://n/1"]
    assert out["by"] == "eu.amazon.nova-lite-v1:0"
    assert calls[0]["modelId"] == "eu.amazon.nova-lite-v1:0" and calls[0]["system"][0]["text"] == sl.SYSTEM


def test_whole_chain_on_a_spike(monkeypatch):
    """Synthetic minutes -> features -> rule -> explanation -> risk -> notify + lake record."""
    import numpy as np
    import prototype.sentinel_lite as sl

    sent, saved = [], []
    monkeypatch.setattr(sl, "notify", lambda subject, body: sent.append((subject, body)))
    monkeypatch.setattr(sl, "put_bytes", lambda key, body: saved.append(key) or f"lake/{key}")
    monkeypatch.setenv("LLM_PROVIDER", "none")              # rule-based explanation, no network

    bot = sl.SentinelLite()
    rng = np.random.default_rng(0)
    t0 = 1_763_600_000_000 // 60_000 * 60_000
    for s in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        price = 100.0
        for i in range(1400):
            price *= float(np.exp(rng.normal(0, 1e-3)))
            spread = float(rng.uniform(2e-4, 1e-3))
            vol = float(rng.uniform(5, 15))
            if s == "BTCUSDT" and i == 1399:                 # last minute: BTC -4 % on 10x volume
                price *= 0.96
                vol *= 10
            bot.bars[s].append((t0 + i * 60_000, price, price * (1 + spread), price * (1 - spread),
                                price, vol, 50.0, vol / 2))
    bot.process(t0 + 1399 * 60_000)

    assert len(sent) == 1, sent
    subject, body = sent[0]
    assert "BTCUSDT" in subject and "possible manipulation" in subject   # coin-specific, no news
    assert "HIGH" in subject
    assert saved and saved[0].startswith("alerts/dt=")
