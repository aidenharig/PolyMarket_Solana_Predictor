"""TASK_12: synthetic tests of the ablation harness (no files in data/) and data tests on its outputs."""
import json

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.evaluation.metrics import brier_score
from src.modeling import evaluate_ablation as ab
from src.utils.polymarket import BANNED_FEATURE_COLS

SIZES = {"train": 500, "val": 200, "test": 200, "chainlink": 60}
BACKEND = "histgradientboosting"
SMALL = ab.Grids(logistic_c=(0.01, 0.1), elasticnet_c=(0.1,), elasticnet_l1=(0.5,),
                 gbdt={"max_depth": (2,), "learning_rate": (0.03,), "min_samples_leaf": (50,),
                       "n_estimators": (10, 20)}, ridge_alpha=(1.0, 100.0))


def make_inputs(root, seed=0):
    """A small, self-consistent copy of every input file. Returns (paths, locked)."""
    paths = ab.Paths(financial=root / "fin.csv", psychology=root / "psych.csv", split=root / "split.json",
                     control=root / "control.csv", ohlcv=root / "ohlcv.csv", predictions=root / "pred.csv",
                     report=root / "report.md", figures=root / "figures")
    rng = np.random.default_rng(seed)
    total = sum(SIZES.values())
    hours = pd.date_range("2026-01-01", periods=total, freq="h", tz="UTC")
    closes = pd.date_range(hours[0] - pd.Timedelta(hours=1), periods=total + 2, freq="h")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, total + 2)))
    pd.DataFrame({"close_time": closes, "close": close}).to_csv(paths.ohlcv, index=False)

    split = np.repeat(list(SIZES), list(SIZES.values()))
    regime = np.where(split == "chainlink", "chainlink_twap60", "binance")
    fin = pd.DataFrame(rng.normal(size=(total, len(ab.PRICE_FEATURES))), columns=ab.PRICE_FEATURES)
    fin["fin_ret_1h"] = np.log(close[1:total + 1] / close[:total])
    fin.insert(0, "outcome_up", rng.integers(0, 2, total))
    fin.insert(0, "settlement_oracle", regime)
    fin.insert(0, "eventStartTime", hours)
    fin.to_csv(paths.financial, index=False)

    psych = pd.DataFrame(rng.normal(size=(total, len(ab.PSYCH_FEATURES))), columns=ab.PSYCH_FEATURES)
    psych.iloc[::17, psych.columns.get_loc("cb_net_author_eq_1h")] = np.nan
    psych.insert(0, "split", split)
    psych.insert(0, "regime", regime)
    psych.insert(0, "eventStartTime", hours)
    psych.to_csv(paths.psychology, index=False)

    train, test = split == "train", split == "test"
    config = {"train_up_rate": float(fin.loc[train, "outcome_up"].mean()), "winning_control_model": "logistic_l2",
              "logistic_C": 0.01, "gbdt_backend": BACKEND,
              "splits": {name: {"rows": n, "eventStartTime_start": hours[split == name][0].isoformat(),
                                "eventStartTime_end": hours[split == name][-1].isoformat()}
                         for name, n in SIZES.items()}}
    paths.split.write_text(json.dumps(config))

    cols = ab.PRICE_FEATURES
    reread = pd.read_csv(paths.financial)
    model = Pipeline([("scale", StandardScaler()),
                      ("lr", LogisticRegression(C=0.01, max_iter=1000, random_state=42))])
    model.fit(reread.loc[train, cols].to_numpy(float), reread.loc[train, "outcome_up"].to_numpy(int))
    control = fin.loc[test, ["eventStartTime", "settlement_oracle", "outcome_up"]].copy()
    control["p_base_rate"] = config["train_up_rate"]
    control["p_control"] = model.predict_proba(reread.loc[test, cols].to_numpy(float))[:, 1]
    control.to_csv(paths.control, index=False)
    locked = ab.Locked(control_brier=brier_score(control["outcome_up"], control["p_control"]),
                       base_brier=brier_score(control["outcome_up"], control["p_base_rate"]))
    return paths, locked


# ------------------------------------------------------------------ leakage
@pytest.mark.synthetic
def test_mutating_test_and_chainlink_rows_changes_nothing_that_is_fitted_or_selected(tmp_path):
    paths, _ = make_inputs(tmp_path)
    data, _ = ab.load_data(paths)
    held_out = data["split"].isin(["test", "chainlink"])
    mutated = data.copy()
    features = ab.TRACK_FEATURES["b3"]
    mutated.loc[held_out, features] = mutated.loc[held_out, features] * 1000 + 7
    mutated.loc[held_out, "outcome_up"] = 1 - mutated.loc[held_out, "outcome_up"]

    before, after = ab.select_tracks(data, BACKEND, SMALL), ab.select_tracks(mutated, BACKEND, SMALL)
    assert set(before) == {"b0", "b1", "b2", "b3", "a_grid"}
    for name, track in before.items():
        other = after[name]
        assert [c["val_brier"] for c in track["candidates"]] == [c["val_brier"] for c in other["candidates"]]
        assert (track["best"]["family"], track["best"]["params"]) == (other["best"]["family"], other["best"]["params"])
        for mine, theirs in zip(track["candidates"], other["candidates"]):
            a, b = mine["model"].pipeline, theirs["model"].pipeline
            np.testing.assert_array_equal(a["impute"].statistics_, b["impute"].statistics_)
            np.testing.assert_array_equal(a["scale"].mean_, b["scale"].mean_)
            np.testing.assert_array_equal(a["scale"].scale_, b["scale"].scale_)

    target = ab.volatility_target(data, paths.ohlcv)
    changed = np.where(held_out, target * 50, target)
    vol, vol_changed = ab.volatility_ablation(data, target, SMALL), ab.volatility_ablation(mutated, changed, SMALL)
    for name in ("vol_a", "vol_b"):
        for key in ("alpha", "val_mse_by_alpha", "val"):
            assert vol["models"][name][key] == vol_changed["models"][name][key]


@pytest.mark.synthetic
def test_imputer_and_scaler_are_fitted_on_train_only(tmp_path):
    paths, _ = make_inputs(tmp_path)
    data, _ = ab.load_data(paths)
    train, val = ab.part(data, "train"), ab.part(data, "val")
    track = ab.fit_track(train, val, ab.TRACK_FEATURES["b0"], BACKEND, SMALL)
    pipeline = track["candidates"][0]["model"].pipeline
    expected = np.nanmedian(train[ab.TRACK_FEATURES["b0"]].to_numpy(float), axis=0)
    np.testing.assert_allclose(pipeline["impute"].statistics_, expected)
    assert pipeline["scale"].n_samples_seen_ == SIZES["train"]
    assert track["best"]["val_brier"] == min(c["val_brier"] for c in track["candidates"])


@pytest.mark.synthetic
def test_track_feature_sets():
    sizes = {name: len(cols) for name, cols in ab.TRACK_FEATURES.items()}
    assert sizes == {"a": 29, "b1": 44, "b2": 41, "b3": 52, "b0": 23}
    for cols in ab.TRACK_FEATURES.values():
        assert not set(cols) & (BANNED_FEATURE_COLS | {"eventStartTime", "regime", "split", "settlement_oracle"})
    assert not any(c.startswith("cb_") for c in ab.TRACK_FEATURES["b1"])
    assert not any(c.startswith("liwc_") for c in ab.TRACK_FEATURES["b2"])


# ------------------------------------------------------------------ statistics
def forecasts(n=1000, seed=1):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 2, n).astype(float)
    worse = np.full(n, 0.5)
    better = 0.5 + 0.1 * (2 * y - 1) + rng.normal(0, 0.02, n)
    return y, better, worse


@pytest.mark.synthetic
def test_hln_dm_detects_a_strictly_better_model():
    y, better, worse = forecasts()
    diff = (y - better) ** 2 - (y - worse) ** 2
    result = ab.hln_dm(diff)
    assert result["mean_diff"] < 0 and result["p_one"] < 0.01 and result["p_two"] < 0.01
    reference = stats.ttest_1samp(diff, 0.0)
    assert result["stat"] == pytest.approx(reference.statistic)
    assert result["p_two"] == pytest.approx(reference.pvalue)
    assert ab.hln_dm(-diff)["p_one"] > 0.99


@pytest.mark.synthetic
def test_identical_predictions_give_zero_difference_and_p_one():
    y, better, _ = forecasts()
    result = ab.compare(y, {t: better for t in ab.PRIMARY}, better)
    for r in result.values():
        assert r["mean_diff"] == 0.0 and r["p_one"] == 1.0 and r["p_two"] == 1.0
        assert r["holm_p_one"] == 1.0 and (r["ci_low"], r["ci_high"]) == (0.0, 0.0)
        assert r["cw"] == {"stat": 0.0, "p_one": 1.0}
        assert not ab.beats(r)


@pytest.mark.synthetic
def test_clark_west_sign_and_exact_value():
    y, better, worse = forecasts()
    result = ab.clark_west(y, better, worse)
    f = (y - worse) ** 2 - ((y - better) ** 2 - (worse - better) ** 2)
    assert result["stat"] == pytest.approx(f.mean() / (f.std(ddof=1) / np.sqrt(len(f))))
    assert result["stat"] > 0 and result["p_one"] < 0.01


@pytest.mark.synthetic
def test_block_bootstrap_is_reproducible_and_brackets_the_mean():
    y, better, worse = forecasts()
    diff = (y - better) ** 2 - (y - worse) ** 2
    first = ab.block_bootstrap_ci(diff)
    assert first == ab.block_bootstrap_ci(diff)
    assert first != ab.block_bootstrap_ci(diff, seed=7)
    assert first[0] < diff.mean() < first[1] < 0


@pytest.mark.synthetic
def test_holm_and_bonferroni():
    p = {"b1": 0.01, "b2": 0.04, "b3": 0.03}
    assert ab.holm(p) == pytest.approx({"b1": 0.03, "b3": 0.06, "b2": 0.06})
    assert ab.bonferroni(p) == pytest.approx({"b1": 0.03, "b2": 0.12, "b3": 0.09})


@pytest.mark.synthetic
def test_verdict_requires_beating_both_control_and_base_rate():
    win = {"mean_diff": -0.001, "holm_p_one": 0.01, "ci_high": -0.0001}
    for failing in ({**win, "mean_diff": 0.001}, {**win, "holm_p_one": 0.2}, {**win, "ci_high": 0.0001}):
        assert ab.verified_edges({t: win for t in ab.PRIMARY}, {t: failing for t in ab.PRIMARY}) == []
        assert ab.verified_edges({t: failing for t in ab.PRIMARY}, {t: win for t in ab.PRIMARY}) == []
    assert ab.verified_edges({t: win for t in ab.PRIMARY}, {t: win for t in ab.PRIMARY}) == list(ab.PRIMARY)


@pytest.mark.synthetic
def test_breakeven_accuracy():
    assert ab.breakeven_accuracy(0.0, 0.0) == 0.5
    assert ab.breakeven_accuracy(0.018, 0.0) == pytest.approx(0.509)
    assert ab.breakeven_accuracy(0.0, 0.01) == pytest.approx(0.51)


# ------------------------------------------------------------------ figure labels
@pytest.mark.synthetic
def test_every_feature_has_a_unique_plain_english_label():
    assert set(ab.FEATURE_PLAIN_LABELS) == set(ab.PRICE_FEATURES + ab.PSYCH_FEATURES)
    labels = list(ab.FEATURE_PLAIN_LABELS.values())
    assert len(set(labels)) == len(labels)
    assert not any("_" in label for label in labels)
    assert {ab.namespace(f) for f in ab.FEATURE_PLAIN_LABELS} <= set(ab.NAMESPACE_STYLES)


@pytest.mark.synthetic
def test_apa_number_drops_the_leading_zero():
    assert ab.apa_number(0.250124, 4) == ".2501"
    assert ab.apa_number(0.5, 2) == ".50"
    assert ab.apa_number(-0.5, 2) == "\u2212.50"
    assert ab.apa_number(1.0, 2) == "1.00"


# ------------------------------------------------------------------ inputs
@pytest.mark.synthetic
def test_volatility_target_is_the_next_hour_absolute_log_return(tmp_path):
    paths, _ = make_inputs(tmp_path)
    data, _ = ab.load_data(paths)
    target = ab.volatility_target(data, paths.ohlcv)
    np.testing.assert_allclose(target[:-1], np.abs(data["fin_ret_1h"].to_numpy()[1:]), atol=1e-12)
    with pytest.raises(ValueError, match="misaligned"):
        ab.volatility_target(data.assign(fin_ret_1h=data["fin_ret_1h"] + 0.01), paths.ohlcv)


@pytest.mark.synthetic
def test_load_data_rejects_mixed_regimes(tmp_path):
    paths, _ = make_inputs(tmp_path)
    for path, column in ((paths.financial, "settlement_oracle"), (paths.psychology, "regime")):
        df = pd.read_csv(path)
        df.loc[0, column] = "chainlink_twap60"
        df.to_csv(path, index=False)
    with pytest.raises(ValueError, match="regimes are mixed"):
        ab.load_data(paths)


@pytest.mark.synthetic
@pytest.mark.parametrize("column, message", [("p_control", "does not reproduce"), ("outcome_up", "do not align")])
def test_control_mismatch_stops_before_anything_is_written(tmp_path, column, message):
    paths, locked = make_inputs(tmp_path)
    control = pd.read_csv(paths.control)
    control[column] = 1 - control[column] if column == "outcome_up" else 0.9
    control.to_csv(paths.control, index=False)
    with pytest.raises(ValueError, match=message):
        ab.main(paths, SMALL, locked)
    assert not paths.predictions.exists() and not paths.report.exists() and not paths.figures.exists()


# ------------------------------------------------------------------ end to end
@pytest.mark.synthetic
def test_two_runs_are_byte_identical(tmp_path):
    paths, locked = make_inputs(tmp_path)

    def outputs():
        ab.main(paths, SMALL, locked)
        files = [paths.predictions, paths.report] + [paths.figures / n for n in ab.FIGURE_NAMES]
        return [f.read_bytes() for f in files]

    first = outputs()
    assert all(first) and outputs() == first
    table = pd.read_csv(paths.predictions)
    assert len(table) == SIZES["test"] + SIZES["chainlink"]
    assert set(table["split"]) == {"test", "chainlink"}
    assert {"p_track_a", "p_track_b1", "p_track_b2", "p_track_b3", "p_track_b0"} <= set(table.columns)
    report = paths.report.read_text()
    for heading in ("Verdict", "Primary results", "Statistical significance", "volatility", "economics",
                    "Disclosures", "Every validation candidate"):
        assert heading in report


# ------------------------------------------------------------------ real outputs
PATHS = ab.Paths()


@pytest.fixture(scope="module")
def predictions():
    if not PATHS.predictions.exists():
        pytest.skip(f"{PATHS.predictions} missing; run `python -m src.modeling.evaluate_ablation`")
    return pd.read_csv(PATHS.predictions)


@pytest.mark.data
def test_predictions_align_with_locked_control(predictions):
    test = predictions[predictions["split"] == "test"].reset_index(drop=True)
    control = pd.read_csv(PATHS.control)
    assert len(test) == len(control) == 1683
    assert (test["regime"] == "binance").all()
    assert pd.to_datetime(test["eventStartTime"]).tolist() == pd.to_datetime(control["eventStartTime"]).tolist()
    assert test["outcome_up"].tolist() == control["outcome_up"].tolist()
    np.testing.assert_allclose(test["p_track_a"], control["p_control"], rtol=0, atol=1e-12)
    locked = ab.Locked()
    assert brier_score(test["outcome_up"], test["p_track_a"]) == pytest.approx(locked.control_brier, abs=1e-5)
    assert brier_score(test["outcome_up"], test["p_base_rate"]) == pytest.approx(locked.base_brier, abs=1e-5)
    chainlink = predictions[predictions["split"] == "chainlink"]
    assert len(chainlink) == 330 and (chainlink["regime"] == "chainlink_twap60").all()


@pytest.mark.data
def test_probabilities_are_finite_and_strictly_inside_unit_interval(predictions):
    values = predictions.filter(like="p_").to_numpy(float)
    assert np.isfinite(values).all() and (values > 0).all() and (values < 1).all()


@pytest.mark.data
def test_report_and_figures_exist(predictions):
    for path in [PATHS.report] + [PATHS.figures / n for n in ab.FIGURE_NAMES]:
        assert path.exists() and path.stat().st_size > 0, path
