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


MONTHS = ("2026-01", "2026-02", "2026-03", "2026-04", "2026-05")
SPIKE = pd.Timestamp("2026-05-16 12:00", tz="UTC")          # AAAUSDT: -5 % with 20x volume


def fake_history(seed: int, spike_at=None) -> pd.DataFrame:
    """One continuous 5-month 1-minute series (the price must not restart at each month)."""
    rng = np.random.default_rng(seed)
    t = pd.date_range("2026-01-01", "2026-05-31 23:59", freq="min", tz="UTC")
    n = len(t)
    vol_regime = np.repeat(rng.uniform(0.5, 2.0, n // 60 + 1), 60)[:n]     # volatility clusters
    close = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, n) * vol_regime))
    volume = rng.uniform(5, 15, n) * vol_regime
    if spike_at is not None:
        k = t.get_loc(spike_at)
        close[k:] *= 0.95
        volume[k] *= 20
    return pd.DataFrame({"close": close, "volume": volume, "trades": rng.integers(20, 80, n)}, index=t)


def month_csv(df: pd.DataFrame) -> bytes:
    ms = (df.index.astype("int64") // 10**6).to_numpy()
    c, v = df["close"].to_numpy(), df["volume"].to_numpy()
    rows = np.column_stack([ms, c, c * 1.0005, c * 0.9995, c, v, ms + 59_999, v * c,
                            df["trades"].to_numpy(), v / 2, v * c / 2, np.zeros(len(df))])
    return "\n".join(",".join(f"{x:.10g}" for x in r) for r in rows).encode()


@pytest.fixture
def lake(tmp_path, monkeypatch):
    import common.storage as storage
    monkeypatch.setattr(storage, "BACKEND", "local")
    monkeypatch.setattr(storage, "LOCAL_ROOT", tmp_path)
    for i, s in enumerate(("AAAUSDT", "BBBUSDT")):
        h = fake_history(i, SPIKE if s == "AAAUSDT" else None)
        for m in MONTHS:
            storage.put_bytes(f"raw/history/klines/symbol={s}/{s}-1m-{m}.csv", month_csv(h.loc[m]))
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
    assert any(a["symbol"] == "AAAUSDT" and a["minute"] == str(SPIKE) for a in am["top_test_anomalies"])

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
    spike_row = anomaly_df[(anomaly_df.index == SPIKE) & (anomaly_df["symbol"] == "AAAUSDT")][RCF_FEATURES].iloc[0]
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
