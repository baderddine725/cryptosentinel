"""Train the two CryptoSentinel models on the 12-month history, package them for SageMaker.

  anomaly    Isolation Forest on RCF_FEATURES  -> served by SageMaker's scikit-learn container
  volatility XGBoost on XGB_FEATURES, label = ln(realized vol of the NEXT 60 min)
                                               -> served by SageMaker's built-in XGBoost container

Why not train on SageMaker: the account's training-job quota is 0 (AWS Free plan), so training
runs here (EC2 or laptop) and SageMaker only SERVES the models. Random Cut Forest can only be
trained by SageMaker, so the anomaly model is an Isolation Forest (same idea: anomalies are the
points that random trees isolate in few splits).

Run (on the instance, after the history download):
  docker compose run --rm trainer python ml/train.py            # ~5-10 min
Writes to the lake: models/<run>/anomaly/model.tar.gz, models/<run>/xgb/model.tar.gz,
models/<run>/metrics.json, and prints the "deploy.sh serve" command for this run.

The library versions are pinned (requirements-train.txt) to the ones inside the serving
containers (scikit-learn 1.2, XGBoost 1.7): a model pickled by another version may not load.
"""
import argparse
import io
import json
import logging
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from common.config import SYMBOLS
from common.storage import get_bytes, list_keys, location, put_bytes
from processing.features import (RCF_FEATURES, XGB_FEATURES, compute_features, fill_gaps,
                                 future_log_rv, log_returns, market_returns, read_history_csv)

log = logging.getLogger("train")
HISTORY = "raw/history/klines"
SERVING_CODE = Path(__file__).parent / "serving" / "inference.py"


# ---------------------------------------------------------------- data
def load_bars(symbols=SYMBOLS) -> dict[str, pd.DataFrame]:
    bars = {}
    for s in symbols:
        keys = [k for k in list_keys(f"{HISTORY}/symbol={s}/") if k.endswith(".csv")]
        if not keys:
            log.warning("no history for %s, skipped", s)
            continue
        df = pd.concat([read_history_csv(io.BytesIO(get_bytes(k))) for k in keys])
        bars[s] = fill_gaps(df)
        log.info("%s: %d months, %s minutes (%s -> %s)", s, len(keys), f"{len(df):,}",
                 bars[s].index[0].date(), bars[s].index[-1].date())
    if not bars:
        raise SystemExit("no history in the lake: run history/download_history.py first")
    return bars


def build_dataset(bars: dict, every_xgb=15, seed=0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Features for every coin. Anomaly rows: every minute; XGB rows: one every `every_xgb`
    minutes (the 60-min labels overlap, so denser rows add little). float32 to save memory."""
    mkt = market_returns(bars)
    anomaly, xgb = [], []
    for s, b in bars.items():
        f = compute_features(b, mkt)
        f = f.iloc[1440:]                                   # first day: rolling baselines not ready
        a = f[RCF_FEATURES].dropna().astype("float32")
        a["symbol"] = s
        anomaly.append(a)
        x = f[XGB_FEATURES].astype("float32")
        x["label"] = future_log_rv(log_returns(b)).reindex(x.index).astype("float32")
        x["symbol"] = s
        xgb.append(x.iloc[::every_xgb].dropna(subset=["label", "rv_60m"]))
        log.info("features %s: %s anomaly rows, %s xgb rows", s, f"{len(a):,}", f"{len(xgb[-1]):,}")
    return pd.concat(anomaly).sort_index(), pd.concat(xgb).sort_index()


def time_split(df: pd.DataFrame, test_months=2):
    """Train on the past, test on the most recent months: no look-ahead."""
    cut = df.index.max() - pd.DateOffset(months=test_months)
    return df[df.index <= cut], df[df.index > cut], cut


# ---------------------------------------------------------------- anomaly model
def train_anomaly(df: pd.DataFrame, quantile: float, seed=0):
    from sklearn.ensemble import IsolationForest

    train, test, cut = time_split(df)
    fit_rows = train.sample(min(len(train), 400_000), random_state=seed)
    model = IsolationForest(n_estimators=200, max_samples=512, random_state=seed, n_jobs=-1)
    model.fit(fit_rows[RCF_FEATURES].to_numpy())
    # anomaly score: higher = more unusual. Threshold = the training-score quantile.
    calib = train.sample(min(len(train), 1_000_000), random_state=seed + 1)   # scoring is the slow part
    train_scores = -model.score_samples(calib[RCF_FEATURES].to_numpy())
    threshold = float(np.quantile(train_scores, quantile))
    test_scores = -model.score_samples(test[RCF_FEATURES].to_numpy())
    flagged = test.assign(score=test_scores)[test_scores >= threshold]
    days = max(1.0, (test.index.max() - test.index.min()).total_seconds() / 86400)
    big = test["ret_z"].abs() >= 6
    metrics = {
        "train_until": str(cut), "train_rows": len(train), "test_rows": len(test),
        "threshold": threshold, "quantile": quantile,
        "test_flag_rate": round(len(flagged) / len(test), 6),
        "test_alerts_per_day_all_coins": round(len(flagged) / days, 1),
        "share_of_6sigma_moves_flagged": round(float((test_scores[big.to_numpy()] >= threshold).mean()), 3)
        if big.any() else None,
        "top_test_anomalies": [
            {"minute": str(t), "symbol": r.symbol, "score": round(float(r.score), 3),
             "ret_z": round(float(r.ret_z), 1), "volume_z": round(float(r.volume_z), 1)}
            for t, r in flagged.sort_values("score", ascending=False).head(10).iterrows()],
    }
    return model, threshold, metrics


# ---------------------------------------------------------------- volatility model
def train_xgb(df: pd.DataFrame, seed=0):
    import xgboost as xgb

    train, test, cut = time_split(df)
    fit, val, _ = time_split(train, test_months=1)          # early stopping on the last train month
    d = lambda part: xgb.DMatrix(part[XGB_FEATURES].to_numpy(), label=part["label"].to_numpy(),
                                 feature_names=XGB_FEATURES)
    params = {"objective": "reg:squarederror", "eta": 0.05, "max_depth": 6, "subsample": 0.8,
              "colsample_bytree": 0.8, "min_child_weight": 20, "tree_method": "hist", "seed": seed}
    booster = xgb.train(params, d(fit), num_boost_round=2000, evals=[(d(val), "val")],
                        early_stopping_rounds=50, verbose_eval=200)
    pred = booster.predict(d(test), iteration_range=(0, booster.best_iteration + 1))
    y = test["label"].to_numpy()
    baseline = np.log(test["rv_60m"].to_numpy())             # "next hour = last hour"
    ok = np.isfinite(baseline)
    rmse = lambda p, m=slice(None): float(np.sqrt(np.mean((y[m] - p[m]) ** 2)))
    r2 = lambda p, m=slice(None): float(1 - np.mean((y[m] - p[m]) ** 2) / np.var(y[m]))
    metrics = {
        "train_until": str(cut), "train_rows": len(fit) + len(val), "test_rows": len(test),
        "best_iteration": int(booster.best_iteration),
        "test_rmse": round(rmse(pred), 4), "test_r2": round(r2(pred), 4),
        "baseline_last_hour_rmse": round(rmse(baseline, ok), 4),
        "baseline_last_hour_r2": round(r2(baseline, ok), 4),
        "improvement_vs_baseline_pct": round(100 * (1 - rmse(pred, ok) / rmse(baseline, ok)), 1),
        "feature_importance_gain": {k: round(v, 1) for k, v in sorted(
            booster.get_score(importance_type="gain").items(), key=lambda kv: -kv[1])},
    }
    # serve only the trees chosen by early stopping
    booster = booster[: booster.best_iteration + 1]
    return booster, metrics


# ---------------------------------------------------------------- packaging
def tar_gz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mtime = len(data), int(time.time())
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def package_anomaly(model, threshold: float) -> bytes:
    import joblib
    buf = io.BytesIO()
    joblib.dump(model, buf)
    meta = {"features": RCF_FEATURES, "threshold": threshold}
    return tar_gz({"model.joblib": buf.getvalue(), "metadata.json": json.dumps(meta).encode(),
                   "code/inference.py": SERVING_CODE.read_bytes()})


def package_xgb(booster) -> bytes:
    """The built-in container loads a file named 'xgboost-model' (XGBoost 1.7 binary format)."""
    booster.feature_names = None            # the container receives plain CSV rows, no names
    tmp = Path("/tmp/xgboost-model")
    booster.save_model(str(tmp))
    return tar_gz({"xgboost-model": tmp.read_bytes()})


def main(quantile: float):
    t0 = time.time()
    run = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    bars = load_bars()
    anomaly_df, xgb_df = build_dataset(bars)
    del bars
    a_model, threshold, a_metrics = train_anomaly(anomaly_df, quantile)
    log.info("anomaly: threshold %.3f, %s alerts/day on the test months", threshold,
             a_metrics["test_alerts_per_day_all_coins"])
    x_model, x_metrics = train_xgb(xgb_df)
    log.info("xgb: test RMSE %.4f vs baseline %.4f (%+.1f%%), R2 %.3f", x_metrics["test_rmse"],
             x_metrics["baseline_last_hour_rmse"], x_metrics["improvement_vs_baseline_pct"],
             x_metrics["test_r2"])
    anomaly_key = f"models/{run}/anomaly/model.tar.gz"
    xgb_key = f"models/{run}/xgb/model.tar.gz"
    put_bytes(anomaly_key, package_anomaly(a_model, threshold))
    put_bytes(xgb_key, package_xgb(x_model))
    report = {"run": run, "symbols": sorted(anomaly_df["symbol"].unique().tolist()),
              "history_from": str(anomaly_df.index.min()), "history_to": str(anomaly_df.index.max()),
              "seconds": round(time.time() - t0), "anomaly": a_metrics, "volatility": x_metrics}
    put_bytes(f"models/{run}/metrics.json", json.dumps(report, indent=1).encode())
    print(json.dumps({k: report[k] for k in ("run", "history_from", "history_to", "seconds")}, indent=1))
    print(json.dumps({"anomaly": {k: v for k, v in a_metrics.items() if k != "top_test_anomalies"},
                      "volatility": {k: v for k, v in x_metrics.items() if k != "feature_importance_gain"}},
                     indent=1))
    print("\nDeploy these models (from the laptop):\n  bash infra/cloudformation/deploy.sh serve "
          f"{location(xgb_key)} {location(anomaly_key)}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--quantile", type=float, default=0.9995,
                   help="anomaly threshold = this quantile of the training scores (0.9995 = 1 minute in 2000)")
    main(p.parse_args().quantile)
