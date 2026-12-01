"""Self-service e-mail subscriptions to the alert topic (SNS), with per-subscriber filters.

Safety on a public page:
- double opt-in: SNS e-mails a confirmation link; nothing is sent before the person clicks it,
  and every alert e-mail carries an unsubscribe link (SNS adds it)
- validation of every field; a hidden "website" field catches bots
- rate limits: per client IP and global, so the form cannot be used to flood inboxes
- the same answer whether the address is new or already subscribed (no address enumeration)

Filtering is done by SNS itself (subscription filter policy on the message attributes that
sentinel-lite publishes: symbol, risk, test), so one alert = one publish, whatever the audience.
"""
import json
import logging
import os
import re
import threading
import time
from collections import deque

from common.config import SYMBOLS

log = logging.getLogger("subscribe")
RISKS = ("high", "medium", "low")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
PER_IP = (3, 3600)          # 3 requests per hour per client
GLOBAL = (40, 3600)         # 40 requests per hour in total

_hits: dict[str, deque] = {}
_lock = threading.Lock()


class SubscribeError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _allow(key: str, limit: tuple[int, int], now: float) -> bool:
    n, window = limit
    q = _hits.setdefault(key, deque())
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= n:
        return False
    q.append(now)
    return True


def rate_limit(client: str, now: float | None = None) -> None:
    now = now or time.time()
    with _lock:
        if not _allow(f"ip:{client}", PER_IP, now) or not _allow("global", GLOBAL, now):
            raise SubscribeError("Too many requests, please try again later.", 429)


def validate(body: dict) -> dict:
    if not isinstance(body, dict):
        raise SubscribeError("Invalid request.")
    if body.get("website"):                       # honeypot: invisible to people
        raise SubscribeError("Invalid request.")
    email = str(body.get("email", "")).strip()
    if len(email) > 254 or not EMAIL.match(email):
        raise SubscribeError("Please enter a valid e-mail address.")
    risks = body.get("risks", ["high", "medium"])     # default only if absent: [] is an error
    if not isinstance(risks, list) or not risks or any(r not in RISKS for r in risks):
        raise SubscribeError("Choose at least one severity: high, medium or low.")
    symbols = body.get("symbols") or "all"
    if symbols != "all":
        if not isinstance(symbols, list) or not symbols or any(s not in SYMBOLS for s in symbols):
            raise SubscribeError("Unknown asset in the selection.")
        if len(set(symbols)) == len(SYMBOLS):
            symbols = "all"
    return {"email": email, "risks": sorted(set(risks), key=RISKS.index),
            "symbols": symbols if symbols == "all" else sorted(set(symbols)),
            "tests": bool(body.get("tests", False))}


def filter_policy(sub: dict) -> dict:
    policy = {"risk": sub["risks"]}
    if not sub["tests"]:
        policy["test"] = ["false"]
    if sub["symbols"] != "all":
        policy["symbol"] = sub["symbols"]
    return policy


def subscribe(body: dict, client: str, sns=None) -> dict:
    sub = validate(body)
    rate_limit(client)
    topic = os.environ.get("SNS_TOPIC_ARN")
    if not topic:
        raise SubscribeError("Alert e-mails are not configured on this server.", 503)
    if sns is None:
        import boto3
        sns = boto3.client("sns")
    try:
        sns.subscribe(TopicArn=topic, Protocol="email", Endpoint=sub["email"], ReturnSubscriptionArn=False,
                      Attributes={"FilterPolicy": json.dumps(filter_policy(sub)),
                                  "FilterPolicyScope": "MessageAttributes"})
    except Exception as e:  # noqa: BLE001
        if "already exists" not in str(e):
            log.warning("subscribe failed: %s", type(e).__name__)
            raise SubscribeError("The subscription service is unavailable, please try again later.", 503)
        # already subscribed with other preferences: same answer (no address enumeration)
    log.info("subscription requested (%s, %s)", ",".join(sub["risks"]),
             "all assets" if sub["symbols"] == "all" else f"{len(sub['symbols'])} assets")
    return {"ok": True, "message": "Check your inbox: click the confirmation link sent by AWS Notifications "
                                   "to start receiving alerts. Every alert e-mail has an unsubscribe link."}
