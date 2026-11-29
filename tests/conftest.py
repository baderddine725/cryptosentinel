import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def no_dynamodb(monkeypatch):
    """Tests never touch DynamoDB: serving writes are recorded in memory instead."""
    from common import serving
    written = {"live": [], "news": [], "alerts": []}
    monkeypatch.setattr(serving, "write_live", lambda rows: written["live"].extend(rows) or True)
    monkeypatch.setattr(serving, "write_news", lambda item: written["news"].append(item) or True)
    monkeypatch.setattr(serving, "write_alert", lambda rec: written["alerts"].append(rec) or True)
    return written
