"""Phase 3A/4A control benchmark: metrics, chronological split, leakage guards, determinism, and generated outputs."""
import json

import numpy as np
import pandas as pd
import pytest

from src.evaluation.metrics import (brier_score, brier_skill_score, diebold_mariano_test, evaluate_predictions,
                                    expected_calibration_error)
from src.features.build_financial_features import FINANCIAL_FEATURE_COLS, KEY_COLS
from src.models.train_financial_control import (PRED_PATH, REPORT_PATH, SPLIT_PATH, MODELS, prediction_table,
                                                run_benchmark, split_chronological)
from src.utils.polymarket import BANNED_FEATURE_COLS

SMALL_C = (0.1, 1.0)
SMALL_GRID = {"max_depth": (2,), "learning_rate": (0.03,), "min_samples_leaf": (20,), "n_estimators": (20, 50)}


def _frame(n=500, n_chainlink=40, seed=0):
    rng = np.random.default_rng(seed)
    total = n + n_chainlink
    t = pd.date_range("2026-01-01", periods=total, freq="h", tz="UTC")
    X = pd.DataFrame(rng.normal(size=(total, len(FINANCIAL_FEATURE_COLS))), columns=list(FINANCIAL_FEATURE_COLS))
    y = (X.iloc[:, 0] * 0.5 + rng.normal(size=total) > 0).astype(int)
    df = pd.DataFrame({"event_id": range(total), "market_id": range(1000, 1000 + total), "eventStartTime": t,
                       "settlement_oracle": ["binance"] * n + ["chainlink_twap60"] * n_chainlink, "outcome_up": y})
    return pd.concat([df, X], axis=1)[[*KEY_COLS, *FINANCIAL_FEATURE_COLS]]


def _vm(r):
    return pd.DataFrame(r["val_metrics"])  # NaN-safe comparison (base_rate ROC-AUC is NaN)


# ------------------------------------------------------------------------------------------ synthetic
@pytest.mark.synthetic
def test_chronological_split_exact_and_excludes_chainlink():
    df = _frame(1001, 50).sample(frac=1, random_state=1)  # shuffled input must still split chronologically
    sp = split_chronological(df)
    n = 1001
    n_train, n_val = int(0.6 * n), int(0.2 * n)
    assert (len(sp["train"]), len(sp["val"]), len(sp["test"])) == (n_train, n_val, n - n_train - n_val)
    assert len(sp["chainlink"]) == 50
    for k in ("train", "val", "test"):
        assert (sp[k]["settlement_oracle"] == "binance").all()
        assert sp[k]["eventStartTime"].is_monotonic_increasing and sp[k]["eventStartTime"].is_unique
    assert sp["train"]["eventStartTime"].max() < sp["val"]["eventStartTime"].min()
    assert sp["val"]["eventStartTime"].max() < sp["test"]["eventStartTime"].min()
    ids = [set(sp[k]["event_id"]) for k in ("train", "val", "test", "chainlink")]
    assert sum(map(len, ids)) == len(set().union(*ids)) == n + 50  # disjoint and complete


@pytest.mark.synthetic
@pytest.mark.parametrize("bad", sorted(BANNED_FEATURE_COLS) + ["settlement_oracle", "eventStartTime", "market_id"])
def test_banned_or_key_column_as_feature_raises(bad):
    df = _frame(300, 20)
    df["audit_lifetime_market_volume"] = 1.0
    df["endDate"] = 1.0
    with pytest.raises(ValueError, match="banned"):
        run_benchmark(df, feature_cols=[*FINANCIAL_FEATURE_COLS[:3], bad], backend="histgradientboosting")


@pytest.mark.synthetic
def test_brier_and_bss():
    y = np.array([0, 1, 0, 1])
    assert brier_score(y, y.astype(float)) == 0.0
    assert brier_score(y, np.full(4, 0.5)) == pytest.approx(0.25)
    assert brier_skill_score(y, np.full(4, 0.5), 0.5) == pytest.approx(0.0)
    assert brier_skill_score(y, y.astype(float), 0.5) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        brier_score(y, [0.5, 0.5, 0.5, 1.5])
    with pytest.raises(ValueError):
        brier_score([0, 2, 0, 1], np.full(4, 0.5))


@pytest.mark.synthetic
def test_ece():
    y = np.array([0, 1] * 50)
    assert expected_calibration_error(y, np.full(100, 0.5)) == pytest.approx(0.0)
    assert expected_calibration_error(y, np.full(100, 0.9)) == pytest.approx(0.4)  # |0.5 - 0.9|
    assert expected_calibration_error(y, y.astype(float)) == pytest.approx(0.0)


@pytest.mark.synthetic
def test_diebold_mariano():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 1000)
    good = np.clip(y * 0.8 + (1 - y) * 0.2 + rng.normal(0, 0.05, 1000), 0, 1)
    bad = np.full(1000, 0.5)
    r = diebold_mariano_test(y, good, bad)
    assert r["mean_diff"] < 0 and r["dm_stat"] < 0 and r["p_value_two_sided"] < 0.05 and r["n"] == 1000
    assert diebold_mariano_test(y, bad, good)["dm_stat"] > 0
    same = diebold_mariano_test(y, good, good)
    assert same["mean_diff"] == 0.0 and same["dm_stat"] == 0.0 and same["p_value_two_sided"] == 1.0
    assert diebold_mariano_test(y, good, bad, loss="log")["dm_stat"] < 0


@pytest.mark.synthetic
def test_evaluate_predictions_keys():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 200)
    m = evaluate_predictions(y, rng.uniform(0.3, 0.7, 200), 0.5)
    assert set(m) >= {"brier", "bss", "log_loss", "roc_auc", "accuracy", "ece", "mean_pred", "n"}


@pytest.mark.synthetic
def test_pipeline_deterministic_and_selection_uses_validation_only():
    df = _frame()
    kw = dict(backend="histgradientboosting", c_grid=SMALL_C, gbdt_grid=SMALL_GRID)
    r1, r2 = run_benchmark(df, **kw), run_benchmark(df.copy(), **kw)
    pd.testing.assert_frame_equal(prediction_table(r1), prediction_table(r2))
    assert _vm(r1).equals(_vm(r2)) and r1["winner"] == r2["winner"]
    assert r1["winner"] == min(MODELS, key=lambda m: r1["val_metrics"][m]["brier"])
    pt = prediction_table(r1)
    assert len(pt) == len(r1["splits"]["test"]) and (pt["settlement_oracle"] == "binance").all()
    assert np.allclose(pt["p_control"], pt[f"p_{r1['winner']}"])

    # Changing Test labels/features must not change anything fit or selected before Test.
    df2 = df.copy()
    test_ids = set(r1["splits"]["test"]["event_id"])
    m = df2["event_id"].isin(test_ids)
    df2.loc[m, "outcome_up"] = 1 - df2.loc[m, "outcome_up"]
    r3 = run_benchmark(df2, **kw)
    assert r3["winner"] == r1["winner"] and _vm(r3).equals(_vm(r1)) and r3["info"] == r1["info"]
    assert r3["ref"] == r1["ref"]


# ------------------------------------------------------------------------------------------ generated outputs
@pytest.mark.data
def test_generated_outputs():
    for p in (SPLIT_PATH, PRED_PATH, REPORT_PATH):
        if not p.exists():
            pytest.skip(f"{p} missing; run `python -m src.models.train_financial_control`")
    cfg = json.loads(SPLIT_PATH.read_text())
    n = 8408
    n_train, n_val = int(0.6 * n), int(0.2 * n)
    assert cfg["random_seed"] == 42 and cfg["feature_count"] == len(FINANCIAL_FEATURE_COLS)
    assert cfg["splits"]["train"]["rows"] == n_train and cfg["splits"]["val"]["rows"] == n_val
    assert cfg["splits"]["test"]["rows"] == n - n_train - n_val
    assert cfg["splits"]["chainlink"]["rows"] == 330
    assert cfg["splits"]["train"]["eventStartTime_end"] < cfg["splits"]["val"]["eventStartTime_start"]
    assert cfg["splits"]["val"]["eventStartTime_end"] < cfg["splits"]["test"]["eventStartTime_start"]
    assert cfg["winning_control_model"] in MODELS

    df = pd.read_csv(PRED_PATH, parse_dates=["eventStartTime"])
    assert len(df) == n - n_train - n_val
    assert (df["settlement_oracle"] == "binance").all()
    pcols = [f"p_{m}" for m in MODELS] + ["p_control"]
    assert list(df.columns) == [*KEY_COLS, *pcols]
    assert not df.isna().any().any() and np.isfinite(df[pcols].to_numpy()).all()
    assert df[pcols].ge(0).all().all() and df[pcols].le(1).all().all()
    assert df["eventStartTime"].is_monotonic_increasing and df["eventStartTime"].is_unique
    assert np.allclose(df["p_control"], df[f"p_{cfg['winning_control_model']}"])
    assert "Test metrics" in REPORT_PATH.read_text()
