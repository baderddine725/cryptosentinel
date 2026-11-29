"""The serving layer: DynamoDB tables read by the dashboard, written by sentinel-lite.

  cs-live    symbol + minute (ms)   one row per coin per minute: price, move, anomaly score,
                                    volatility forecast. Expires after 48 h (TTL "expires").
  cs-news    coin + ts_id           news items by coin ("MARKET" if no coin). Expires after 7 days.
  cs-alerts  alert_id               explained alerts (kept).

Laptop: DynamoDB Local (AWS_ENDPOINT_URL_DYNAMODB in .env). EC2: Amazon DynamoDB via the
instance role. Writing never raises: a serving-layer outage must not stop the detection.
"""
import json
import logging
import time
from decimal import Decimal

log = logging.getLogger("serving")
LIVE, NEWS, ALERTS = "cs-live", "cs-news", "cs-alerts"
LIVE_TTL_S, NEWS_TTL_S = 48 * 3600, 7 * 86400

_db = None


def _table(name: str):
    global _db
    if _db is None:
        import boto3
        _db = boto3.resource("dynamodb")
    return _db.Table(name)


def to_ddb(value):
    """Python/NumPy values -> DynamoDB types (floats as Decimal, NaN/inf dropped)."""
    if isinstance(value, dict):
        return {k: to_ddb(v) for k, v in value.items() if to_ddb(v) is not None}
    if isinstance(value, (list, tuple)):
        return [x for x in (to_ddb(v) for v in value) if x is not None]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(f) if f.is_integer() and abs(f) < 2**53 else Decimal(repr(round(f, 8)))


def from_ddb(value):
    if isinstance(value, dict):
        return {k: from_ddb(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_ddb(v) for v in value]
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def _safe(what: str, fn):
    try:
        fn()
        return True
    except Exception as e:  # table missing, throttled, network...
        log.warning("serving layer: %s failed (%s)", what, e)
        return False


# ---------------------------------------------------------------- writes (sentinel-lite)
def write_live(rows: list[dict]) -> bool:
    """rows: one dict per coin, with at least symbol and minute (ms)."""
    expires = int(time.time()) + LIVE_TTL_S

    def go():
        with _table(LIVE).batch_writer(overwrite_by_pkeys=["symbol", "minute"]) as b:
            for r in rows:
                b.put_item(Item=to_ddb({**r, "expires": expires}))
    return _safe("write_live", go)


def write_news(item: dict) -> bool:
    coins = item.get("coins") or ["MARKET"]
    ts_id = f"{int(item.get('published_ms') or 0):013d}#{item.get('id') or item.get('url', '')[-40:]}"
    expires = int(time.time()) + NEWS_TTL_S
    fields = {k: item.get(k) for k in ("title", "url", "source", "published_ms", "sentiment")}

    def go():
        with _table(NEWS).batch_writer(overwrite_by_pkeys=["coin", "ts_id"]) as b:
            for c in coins:
                b.put_item(Item=to_ddb({"coin": c, "ts_id": ts_id, **fields, "expires": expires}))
    return _safe("write_news", go)


def write_alert(record: dict) -> bool:
    item = {k: record.get(k) for k in ("alert_id", "test", "risk", "cause", "summary", "confidence",
                                       "by", "evidence_urls", "latency_s")}
    ctx = record.get("context", {})
    item.update({"symbol": ctx.get("symbol"), "minute_utc": ctx.get("minute_utc"),
                 "minute_ms": int(str(record.get("alert_id", "-0")).rsplit("-", 1)[-1] or 0),
                 "context": json.dumps(ctx, default=float), "news": json.dumps(record.get("news", []))})
    return _safe("write_alert", lambda: _table(ALERTS).put_item(Item=to_ddb(item)))


# ---------------------------------------------------------------- reads (dashboard)
def read_live(symbol: str, since_ms: int) -> list[dict]:
    from boto3.dynamodb.conditions import Key
    items, kw = [], {"KeyConditionExpression": Key("symbol").eq(symbol) & Key("minute").gte(since_ms)}
    while True:
        page = _table(LIVE).query(**kw)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return [from_ddb(i) for i in items]
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def read_news(coins: list[str], limit=15) -> list[dict]:
    from boto3.dynamodb.conditions import Key
    out = []
    for c in coins:
        page = _table(NEWS).query(KeyConditionExpression=Key("coin").eq(c), ScanIndexForward=False, Limit=limit)
        out += [from_ddb(i) for i in page["Items"]]
    unique = {n.get("url") or n["ts_id"]: n for n in out}
    return sorted(unique.values(), key=lambda n: -int(n.get("published_ms") or 0))[:limit]


def read_alerts(limit=50) -> list[dict]:
    items, kw = [], {}
    while True:   # small table (a few alerts per day): a scan is fine
        page = _table(ALERTS).scan(**kw)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    alerts = [from_ddb(i) for i in items]
    for a in alerts:
        for k in ("context", "news"):
            try:
                a[k] = json.loads(a.get(k) or "null")
            except (TypeError, ValueError):
                a[k] = None
    return sorted(alerts, key=lambda a: -int(a.get("minute_ms") or 0))[:limit]
