"""Send an alert: printed in the logs (NOTIFY=log, laptop) or e-mailed via SNS (NOTIFY=sns, AWS)."""
import logging
import os

log = logging.getLogger("notify")


def notify(subject: str, message: str) -> None:
    if os.environ.get("NOTIFY", "log") == "sns" and os.environ.get("SNS_TOPIC_ARN"):
        import boto3
        boto3.client("sns").publish(TopicArn=os.environ["SNS_TOPIC_ARN"],
                                    Subject=subject[:100], Message=message)
        log.info("alert e-mailed: %s", subject)
    else:
        log.warning("\n%s\n%s\n%s\n%s", "=" * 70, subject, message, "=" * 70)
