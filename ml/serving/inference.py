"""SageMaker scikit-learn container handlers for the CryptoSentinel anomaly model.

Packaged inside model.tar.gz as code/inference.py (ml/train.py does it). Request: text/csv,
one row per coin, columns = metadata["features"] in order (empty field = missing).
Response: application/json, [{"score": float, "anomaly": bool}, ...] in the same order.
"""
import io
import json
import os

import joblib
import numpy as np


def model_fn(model_dir):
    with open(os.path.join(model_dir, "metadata.json")) as f:
        meta = json.load(f)
    return {"model": joblib.load(os.path.join(model_dir, "model.joblib")), **meta}


def input_fn(body, content_type):
    if content_type == "application/json":
        rows = json.loads(body)
        rows = rows.get("instances", rows) if isinstance(rows, dict) else rows
        return np.array(rows, dtype=float)
    if content_type == "text/csv":
        text = body.decode() if isinstance(body, bytes) else body
        return np.genfromtxt(io.StringIO(text), delimiter=",", ndmin=2)
    raise ValueError(f"unsupported content type {content_type}")


def predict_fn(x, m):
    if x.shape[1] != len(m["features"]):
        raise ValueError(f"expected {len(m['features'])} columns {m['features']}, got {x.shape[1]}")
    x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)   # missing feature = "nothing unusual"
    scores = -m["model"].score_samples(x)
    return [{"score": round(float(s), 4), "anomaly": bool(s >= m["threshold"])} for s in scores]


def output_fn(prediction, accept):
    return json.dumps(prediction), "application/json"
