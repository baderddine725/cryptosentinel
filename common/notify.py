"""Send an alert: printed in the logs (NOTIFY=log, laptop) or e-mailed via SNS (NOTIFY=sns, AWS).

Every alert is published ONCE with message attributes (symbol, risk, test). Each subscriber's
SNS filter policy (set when they subscribe on the web app) decides whether they receive it;
a subscription without a filter policy (the owner's) receives everything.
"""
import logging
import os

log = logging.getLogger("notify")


def sns_attributes(attributes: dict | None) -> dict:
    return {k: {"DataType": "String", "StringValue": str(v)} for k, v in (attributes or {}).items()
            if v is not None and str(v) != ""}


def notify(subject: str, message: str, attributes: dict | None = None) -> None:
    """attributes: e.g. {"symbol": "BTCUSDT", "risk": "high", "test": "false"} (used by filters)."""
    if os.environ.get("NOTIFY", "log") == "sns" and os.environ.get("SNS_TOPIC_ARN"):
        import boto3
        boto3.client("sns").publish(TopicArn=os.environ["SNS_TOPIC_ARN"], Subject=subject[:100],
                                    Message=message, MessageAttributes=sns_attributes(attributes))
        log.info("alert e-mailed: %s", subject)
    else:
        log.warning("\n%s\n%s\n%s\n%s", "=" * 70, subject, message, "=" * 70)
