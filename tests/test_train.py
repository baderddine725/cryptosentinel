"""ml/train.py end to end on synthetic history: lake -> features -> 2 models -> SageMaker packages."""
import io
import json
import tarfile

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("sklearn")
pytest.importorskip("xgboost")
pytest.importorskip("joblib")


def fake_month_csv(symbol_seed: int, start: str, minutes: int, spike_at=None) -> bytes:
    rng = np.random.default_rng(symbol_seed)
    t = pd.date_range(start, periods=minutes, freq="min", tz="UTC")
    vol_regime = np.repeat(rng.uniform(0.5, 2.0, minutes // 60 + 1), 60)[:minutes]   # volatility clusters
    close = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, minutes) * vol_regime))
    volume = rng.uniform(5, 15, minutes) * vol_regime
    if spike_at is not None:
        close[spike_at:] *= 0.95
        volume[spike_at] *= 20
    ms = (t.astype("int64") // 10**6).to_numpy()
    rows = np.column_stack([ms, close, close * 1.0005, close * 0.9995, close, volume, ms + 59_999,
                            volume * close, rng.integers(20, 80, minutes), volume / 2, volume * close / 2,
                            np.zeros(minutes)])
    return "\n".join(",".join(f"{v:.10g}" for v in r) for r in rows).encode()


@pytest.fixture
def lake(tmp_path, monkeypatch):
    import common.storage as storage
    monkeypatch.setattr(storage, "BACKEND", "local")
    monkeypatch.setattr(storage, "LOCAL_ROOT", tmp_path)
    for i, s in enumerate(("AAAUSDT", "BBBUSDT")):
        for m, start in enumerate(("2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01", "2026-05-01")):
            minutes = int((pd.Timestamp(start) + pd.DateOffset(months=1) - pd.Timestamp(start)).total_seconds() // 60)
            spike = minutes // 2 if (s, m) == ("AAAUSDT", 4) else None
            storage.put_bytes(f"raw/history/klines/symbol={s}/{s}-1m-{start[:7]}.csv",
                              fake_month_csv(10 * i + m, start, minutes, spike))
    return tmp_path


def untar(data: bytes) -> dict:
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers()}


def test_train_package_and_serve(lake, tmp_path):
    from ml import train
    from ml.serving import inference
    from processing.features import RCF_FEATURES, XGB_FEATURES

    bars = train.load_bars(["AAAUSDT", "BBBUSDT"])
    anomaly_df, xgb_df = train.build_dataset(bars)
    assert set(anomaly_df["symbol"]) == {"AAAUSDT", "BBBUSDT"}
    assert anomaly_df[RCF_FEATURES].notna().all().all()

    model, threshold, am = train.train_anomaly(anomaly_df, quantile=0.999)
    assert am["test_rows"] > 0 and 0 < am["test_flag_rate"] < 0.05
    # the -5 % / 20x volume spike in the test months is among the flagged minutes
    assert any(a["symbol"] == "AAAUSDT" and a["ret_z"] < -10 for a in am["top_test_anomalies"])

    booster, xm = train.train_xgb(xgb_df)
    assert np.isfinite(xm["test_rmse"]) and xm["test_rows"] > 0

    # anomaly package -> the SageMaker scikit-learn handlers
    files = untar(train.package_anomaly(model, threshold))
    assert set(files) == {"model.joblib", "metadata.json", "code/inference.py"}
    model_dir = tmp_path / "model"
    for name, data in files.items():
        (model_dir / name).parent.mkdir(parents=True, exist_ok=True)
        (model_dir / name).write_bytes(data)
    m = inference.model_fn(str(model_dir))
    # by position: both coins share timestamps, so .loc[timestamp] would return 2 rows
    spike_row = anomaly_df[RCF_FEATURES].iloc[int(anomaly_df["ret_z"].to_numpy().argmin())]
    calm_row = anomaly_df[RCF_FEATURES].median()
    csv = "\n".join(",".join("" if pd.isna(v) else str(v) for v in row) for row in (spike_row, calm_row))
    out, ctype = inference.output_fn(inference.predict_fn(inference.input_fn(csv.encode(), "text/csv"), m), "")
    res = json.loads(out)
    assert ctype == "application/json" and res[0]["anomaly"] and not res[1]["anomaly"]
    assert inference.predict_fn(inference.input_fn(",,,,,,".encode(), "text/csv"), m)[0]["score"] > 0  # missing -> no crash

    # xgb package: one file named xgboost-model that plain XGBoost can load and score
    import xgboost as xgb
    xfiles = untar(train.package_xgb(booster))
    assert list(xfiles) == ["xgboost-model"]
    path = tmp_path / "xgboost-model"
    path.write_bytes(xfiles["xgboost-model"])
    loaded = xgb.Booster()
    loaded.load_model(str(path))
    pred = loaded.predict(xgb.DMatrix(xgb_df[XGB_FEATURES].to_numpy()[:5]))
    assert pred.shape == (5,) and np.isfinite(pred).all()
