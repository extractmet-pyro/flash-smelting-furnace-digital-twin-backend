import pathlib

import numpy as np
import pandas as pd
import pytest

from app.ml.features import build, leakage_check, FORBIDDEN
from app.ml.train import train_target
from app.ml.registry import Registry
from app.ml.inference import predict

DATA = pathlib.Path(__file__).resolve().parents[2] / "app" / "data" / "demo_ml_dataset_SYNTHETIC.csv"


@pytest.fixture(scope="module")
def df():
    return pd.read_csv(DATA)


@pytest.fixture(scope="module")
def trained(df):
    return train_target(df, "slag_Fe3O4_lab", seed=0)


def test_no_forbidden_features(df):
    X, *_ = build(df, "matte_Cu_lab")
    assert not set(X.columns) & FORBIDDEN


def test_leakage_check_passes(df):
    assert leakage_check(df, "matte_Cu_lab")["passed"]


def test_time_ordered_splits_with_gap(trained):
    s = trained["splits"]
    assert s["train"][1] < s["validation"][0]
    assert s["validation"][0] - s["train"][1] >= 24


def test_baselines_reported(trained):
    m = trained["metrics"]["test_holdout_campaign"]
    assert {"physics_only", "persistence", "ridge_residual", "hgb_residual"} <= set(m)


def test_reproducible(df):
    a = train_target(df, "slag_Cu_lab", seed=0)["metrics"]["validation"]["hgb_residual"]["RMSE"]
    b = train_target(df, "slag_Cu_lab", seed=0)["metrics"]["validation"]["hgb_residual"]["RMSE"]
    assert a == b


def test_registry_hash_and_gate(trained, tmp_path, df):
    reg = Registry(str(tmp_path))
    meta = reg.save(trained, "hash123")
    b = reg.load(meta["model_id"])
    X, *_ = build(df, "slag_Fe3O4_lab")
    row = X.iloc[600].to_dict()
    ok = predict(b, row, row["phys_pred"])
    assert ok["source"].startswith("hybrid")
    row_ood = dict(row, oxygen_Nm3h=90000.0)
    bad = predict(b, row_ood, row["phys_pred"])
    assert bad["source"].startswith("physics-only") and bad["value"] == row["phys_pred"]
    # tampering is detected
    f = tmp_path / meta["file"]
    f.write_bytes(f.read_bytes() + b"x")
    with pytest.raises(PermissionError):
        reg.load(meta["model_id"])


def test_promotion_requires_role(trained, tmp_path):
    reg = Registry(str(tmp_path))
    meta = reg.save(trained, "h")
    with pytest.raises(PermissionError):
        reg.set_status(meta["model_id"], "approved", "bob", "operator")
    assert reg.set_status(meta["model_id"], "approved", "eve", "engineer")["status"] == "approved"
