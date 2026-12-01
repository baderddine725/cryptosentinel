"""E-mail subscription: validation, SNS filter policy, rate limits, honeypot, API route."""
import json

import pytest

from web import subscribe as sub


class FakeSNS:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def subscribe(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise RuntimeError(self.error)
        return {"SubscriptionArn": "pending confirmation"}


@pytest.fixture(autouse=True)
def topic(monkeypatch):
    monkeypatch.setenv("SNS_TOPIC_ARN", "arn:aws:sns:eu-north-1:1:cs-alerts")
    sub._hits.clear()
    yield
    sub._hits.clear()


def test_filter_policy_and_sns_call():
    sns = FakeSNS()
    out = sub.subscribe({"email": " Ana@Example.com ", "risks": ["medium", "high"], "symbols": ["SOLUSDT", "BTCUSDT"]},
                        "1.2.3.4", sns)
    assert out["ok"] and "confirmation" in out["message"]
    call = sns.calls[0]
    assert call["Protocol"] == "email" and call["Endpoint"] == "Ana@Example.com"
    assert json.loads(call["Attributes"]["FilterPolicy"]) == {
        "risk": ["high", "medium"], "test": ["false"], "symbol": ["BTCUSDT", "SOLUSDT"]}
    assert call["Attributes"]["FilterPolicyScope"] == "MessageAttributes"


def test_all_assets_and_tests_option():
    sns = FakeSNS()
    sub.subscribe({"email": "a@b.co", "risks": ["low"], "symbols": "all", "tests": True}, "ip", sns)
    assert json.loads(sns.calls[0]["Attributes"]["FilterPolicy"]) == {"risk": ["low"]}


@pytest.mark.parametrize("body", [
    {"email": "not-an-email"}, {"email": "a@b.co", "risks": ["critical"]}, {"email": "a@b.co", "risks": []},
    {"email": "a@b.co", "symbols": ["EVILUSDT"]}, {"email": "a@b.co", "website": "http://spam"},
    {"email": "x" * 300 + "@b.co"}, ["not", "a", "dict"]])
def test_rejects_bad_input(body):
    sns = FakeSNS()
    with pytest.raises(sub.SubscribeError) as e:
        sub.subscribe(body, "ip", sns)
    assert e.value.status == 400 and not sns.calls


def test_rate_limits():
    sns = FakeSNS()
    for i in range(3):
        sub.subscribe({"email": f"u{i}@b.co"}, "9.9.9.9", sns)
    with pytest.raises(sub.SubscribeError) as e:
        sub.subscribe({"email": "u4@b.co"}, "9.9.9.9", sns)
    assert e.value.status == 429 and len(sns.calls) == 3
    sub.subscribe({"email": "other@b.co"}, "8.8.8.8", sns)          # another client is fine
    for k in range(sub.GLOBAL[0]):                                   # global cap
        sub._hits.setdefault("global", sub.deque()).append(sub.time.time())
    with pytest.raises(sub.SubscribeError):
        sub.subscribe({"email": "late@b.co"}, "7.7.7.7", sns)


def test_existing_subscription_same_answer_and_outage():
    out = sub.subscribe({"email": "a@b.co"}, "ip1", FakeSNS("Subscription already exists with different attributes"))
    assert out["ok"]                                                  # no address enumeration
    with pytest.raises(sub.SubscribeError) as e:
        sub.subscribe({"email": "a@b.co"}, "ip2", FakeSNS("AccessDenied"))
    assert e.value.status == 503


def test_api_route(monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from web.server import app
    sns = FakeSNS()
    real = sub.subscribe
    monkeypatch.setattr(sub, "subscribe", lambda body, client: real(body, client, sns))
    c = TestClient(app)
    r = c.post("/api/subscribe", json={"email": "a@b.co", "risks": ["high"]})
    assert r.status_code == 200 and sns.calls
    assert c.post("/api/subscribe", json={"email": "bad"}).status_code == 400
    assert c.post("/api/subscribe", content="{not json", headers={"Content-Type": "application/json"}).status_code == 400
