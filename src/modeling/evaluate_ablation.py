"""TASK_12 (Phase 3): locked ablation of price-only vs. price + psychology on the 1h SOL contracts.

    python -m src.modeling.evaluate_ablation

Same protocol as the Track A control: every candidate is fitted on `train` only and selected on `val` Brier; the
`test` split is scored by the one selected model per track. The chainlink regime is a separate diagnostic, never
pooled. Offline and deterministic (seed 42).
"""
from __future__ import annotations

import io
import itertools
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.evaluation.metrics import brier_score, evaluate_predictions
from src.features.build_financial_features import FINANCIAL_FEATURE_COLS
from src.features.build_psychology_features import (ACT_FEATURES, CB_FEATURES, KEY_COLS as PSYCH_KEY_COLS,
                                                    LIWC_FEATURES, assign_split, load_split_config, write_atomic)
from src.models.train_financial_control import (CALIB_TAIL_FRAC, GBDT_GRID, LOGISTIC_C_GRID, RANDOM_SEED,
                                                check_features, make_gbdt)

ROOT = Path(__file__).resolve().parents[2]

PRICE_FEATURES = list(FINANCIAL_FEATURE_COLS)
PSYCH_FEATURES = LIWC_FEATURES + CB_FEATURES + ACT_FEATURES
TRACK_FEATURES = {
    "a": PRICE_FEATURES,
    "b1": PRICE_FEATURES + LIWC_FEATURES + ACT_FEATURES,
    "b2": PRICE_FEATURES + CB_FEATURES + ACT_FEATURES,
    "b3": PRICE_FEATURES + PSYCH_FEATURES,
    "b0": list(PSYCH_FEATURES),
}
PRIMARY = ("b1", "b2", "b3")
B_TRACKS = ("b1", "b2", "b3", "b0")
TRACK_LABELS = {"a": "A: price only (locked control)", "b1": "B1: price + LIWC + activity",
                "b2": "B2: price + CryptoBERT + activity", "b3": "B3: full hybrid",
                "b0": "B0: psychology only (appendix)", "a_grid": "price only, refit on the Track B grid",
                "base": "constant base rate (reference)"}
EVAL_SPLITS = ("val", "test", "chainlink")

ELASTICNET_C_GRID = (0.01, 0.1, 0.5)
ELASTICNET_L1_GRID = (0.2, 0.5)
RIDGE_ALPHAS = (1.0, 10.0, 100.0, 1000.0)
BOOTSTRAP_RESAMPLES = 2000
BLOCK_HOURS = 24
ALPHA = 0.05
CONFIDENT_MARGIN = 0.05
CONTROL_MATCH_TOL = 1e-6
# Taker fees as quoted in the TASK_12 spec (not independently verified), as a fraction of the amount staked.
FEE_SCENARIOS = (("maker limit order", 0.0), ("taker, US (0.30%)", 0.003), ("taker, Global peak (1.8%)", 0.018))
HALF_SPREADS = (0.0, 0.005, 0.01)  # dollars per $1 share paid above the mid


@dataclass(frozen=True)
class Paths:
    financial: Path = ROOT / "data" / "processed" / "sol_1h_financial_features.csv"
    psychology: Path = ROOT / "data" / "processed" / "x_psychology_features.csv"
    split: Path = ROOT / "configs" / "benchmark_split.json"
    control: Path = ROOT / "data" / "processed" / "control_test_predictions.csv"
    ohlcv: Path = ROOT / "data" / "processed" / "sol_ohlcv_1h.csv"
    predictions: Path = ROOT / "data" / "processed" / "ablation_test_predictions.csv"
    report: Path = ROOT / "reports" / "final_showdown_report.md"
    figures: Path = ROOT / "reports" / "figures"


@dataclass(frozen=True)
class Locked:
    """Test Brier scores recorded by the Track A run (reports/control_benchmark_report.md)."""
    control_brier: float = 0.25118  # p_control: price-only logistic regression
    base_brier: float = 0.25012  # p_base_rate: constant train Up-rate
    tolerance: float = 1e-5


@dataclass(frozen=True)
class Grids:
    logistic_c: tuple = LOGISTIC_C_GRID
    elasticnet_c: tuple = ELASTICNET_C_GRID
    elasticnet_l1: tuple = ELASTICNET_L1_GRID
    gbdt: dict = field(default_factory=lambda: dict(GBDT_GRID))
    ridge_alpha: tuple = RIDGE_ALPHAS


FIGURE_NAMES = ("ablation_brier_comparison.png", "calibration_reliability.png", "cumulative_brier_diff.png",
                "top_feature_effects.png")


# ------------------------------------------------------------------ data
def load_data(paths: Paths) -> tuple[pd.DataFrame, dict]:
    """Financial and psychology tables joined 1:1 on eventStartTime, with the locked split checked."""
    import json

    config = json.loads(paths.split.read_text(encoding="utf-8"))
    fin = pd.read_csv(paths.financial)
    psych = pd.read_csv(paths.psychology)
    for df in (fin, psych):
        df["eventStartTime"] = pd.to_datetime(df["eventStartTime"], utc=True).dt.as_unit("ns")
    expected = sum(s["rows"] for s in config["splits"].values())
    data = fin.merge(psych, on="eventStartTime", how="inner", validate="one_to_one")
    if not len(data) == len(fin) == len(psych) == expected:
        raise ValueError(f"row counts differ: financial {len(fin)}, psychology {len(psych)}, joined {len(data)}, "
                         f"split config {expected}")
    data = data.sort_values("eventStartTime", kind="stable").reset_index(drop=True)
    if (data["settlement_oracle"] != data["regime"]).any():
        raise ValueError("regime in the psychology table disagrees with settlement_oracle")
    if (assign_split(data["eventStartTime"], load_split_config(paths.split)) != data["split"]).any():
        raise ValueError("split column disagrees with configs/benchmark_split.json")
    counts = data["split"].value_counts().to_dict()
    if counts != {name: s["rows"] for name, s in config["splits"].items()}:
        raise ValueError(f"split sizes {counts} differ from the config")
    wanted = np.where(data["split"] == "chainlink", "chainlink_twap60", "binance")
    if (data["regime"] != wanted).any():
        raise ValueError("oracle regimes are mixed across splits")
    train_rate = data.loc[data["split"] == "train", "outcome_up"].mean()
    if abs(train_rate - config["train_up_rate"]) > 1e-12:
        raise ValueError("train Up-rate differs from the config")
    return data, config


def part(data: pd.DataFrame, split: str) -> pd.DataFrame:
    return data[data["split"] == split].reset_index(drop=True)


def reproduce_control(data: pd.DataFrame, config: dict, paths: Paths, locked: Locked) -> dict:
    """Check the locked Track A predictions, then refit the same model to get its val and chainlink predictions.

    Returns {"a": {split: p}, "base": {split: p}}. Raises if anything differs from the locked run.
    """
    control = pd.read_csv(paths.control)
    control["eventStartTime"] = pd.to_datetime(control["eventStartTime"], utc=True).dt.as_unit("ns")
    test = part(data, "test")
    if (len(control) != len(test) or (control["eventStartTime"].to_numpy() != test["eventStartTime"].to_numpy()).any()
            or (control["outcome_up"].to_numpy() != test["outcome_up"].to_numpy()).any()):
        raise ValueError("control predictions do not align 1:1 with the test split")
    for column, expected in (("p_control", locked.control_brier), ("p_base_rate", locked.base_brier)):
        score = brier_score(control["outcome_up"], control[column])
        if abs(score - expected) > locked.tolerance:
            raise ValueError(f"{column} test Brier {score:.6f} does not reproduce the locked {expected:.5f}")

    if config["winning_control_model"] != "logistic_l2":
        raise ValueError("only the logistic_l2 control can be refitted")
    train = part(data, "train")
    cols = TRACK_FEATURES["a"]
    model = Pipeline([("scale", StandardScaler()),
                      ("lr", LogisticRegression(C=config["logistic_C"], solver="lbfgs", max_iter=1000,
                                                random_state=RANDOM_SEED))])
    model.fit(train[cols].to_numpy(float), train["outcome_up"].to_numpy(int))
    preds = {s: model.predict_proba(part(data, s)[cols].to_numpy(float))[:, 1] for s in EVAL_SPLITS}
    gap = float(np.max(np.abs(preds["test"] - control["p_control"].to_numpy())))
    if gap > CONTROL_MATCH_TOL:
        raise ValueError(f"refitted control differs from the locked predictions by up to {gap:.2e}")
    preds["test"] = control["p_control"].to_numpy()
    base = {s: np.full(len(part(data, s)), config["train_up_rate"]) for s in EVAL_SPLITS}
    return {"a": preds, "base": base}


# ------------------------------------------------------------------ model selection (train + val only)
def _pipeline(estimator) -> Pipeline:
    return Pipeline([("impute", SimpleImputer(strategy="median", keep_empty_features=True)),
                     ("scale", StandardScaler()), ("model", estimator)])


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


@dataclass
class Fitted:
    pipeline: Pipeline
    calibrator: LogisticRegression | None = None

    def predict(self, X: np.ndarray) -> np.ndarray:
        p = self.pipeline.predict_proba(X)[:, 1]
        return p if self.calibrator is None else self.calibrator.predict_proba(_logit(p))[:, 1]


def fit_track(train: pd.DataFrame, val: pd.DataFrame, cols: list[str], backend: str, grids: Grids) -> dict:
    """Fit every candidate on train; pick the lowest val Brier (earlier = simpler candidate wins ties)."""
    cols = check_features(cols)
    if set(cols) & set(PSYCH_KEY_COLS):
        raise ValueError("join keys passed as model inputs")
    X, y = train[cols].to_numpy(float), train["outcome_up"].to_numpy(int)
    X_val, y_val = val[cols].to_numpy(float), val["outcome_up"].to_numpy(int)
    candidates = []

    def add(family: str, params: dict, model: Fitted) -> dict:
        entry = {"family": family, "params": params, "model": model,
                 "val_brier": brier_score(y_val, model.predict(X_val))}
        candidates.append(entry)
        return entry

    for C in grids.logistic_c:
        est = LogisticRegression(C=C, solver="lbfgs", max_iter=1000, random_state=RANDOM_SEED)
        add("logistic_l2", {"C": C}, Fitted(_pipeline(est).fit(X, y)))
    for C, l1 in itertools.product(grids.elasticnet_c, grids.elasticnet_l1):
        est = LogisticRegression(C=C, l1_ratio=l1, solver="saga", max_iter=10000, random_state=RANDOM_SEED)
        add("elasticnet", {"C": C, "l1_ratio": l1}, Fitted(_pipeline(est).fit(X, y)))
    trees = []
    for combo in itertools.product(*grids.gbdt.values()):
        params = dict(zip(grids.gbdt, combo))
        trees.append(add("gbdt_raw", params, Fitted(_pipeline(make_gbdt(backend, **params)).fit(X, y))))
    best_tree = min(trees, key=lambda c: c["val_brier"])
    # Platt, as in Track A: trees on the first 80% of train, calibrator on the chronological tail of train.
    cut = int((1 - CALIB_TAIL_FRAC) * len(train))
    head = _pipeline(make_gbdt(backend, **best_tree["params"])).fit(X[:cut], y[:cut])
    platt = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000, random_state=RANDOM_SEED)
    platt.fit(_logit(head.predict_proba(X[cut:])[:, 1]), y[cut:])
    add("gbdt_calibrated", best_tree["params"], Fitted(head, platt))

    best = min(candidates, key=lambda c: c["val_brier"])
    return {"cols": cols, "candidates": candidates, "best": best}


def select_tracks(data: pd.DataFrame, backend: str, grids: Grids) -> dict:
    """Locks one model per track using only the train and val rows."""
    train, val = part(data, "train"), part(data, "val")
    specs = {**{t: TRACK_FEATURES[t] for t in B_TRACKS}, "a_grid": TRACK_FEATURES["a"]}
    return {name: fit_track(train, val, cols, backend, grids) for name, cols in specs.items()}


# ------------------------------------------------------------------ statistics
def hln_dm(diff: np.ndarray) -> dict:
    """Harvey-Leybourne-Newbold modified Diebold-Mariano test on loss differences (negative favours the new model).

    At horizon h = 1 the HLN-corrected statistic is exactly the one-sample t statistic with n - 1 df.
    One-sided alternative: mean difference < 0.
    """
    d = np.asarray(diff, dtype=float)
    n, mean = d.size, float(d.mean())
    sd = float(d.std(ddof=1))
    if np.all(d == 0):
        return {"mean_diff": 0.0, "stat": 0.0, "p_one": 1.0, "p_two": 1.0, "n": n}
    stat = mean / (sd / np.sqrt(n)) if sd > 0 else float(np.copysign(np.inf, mean))
    return {"mean_diff": mean, "stat": float(stat), "p_one": float(stats.t.cdf(stat, n - 1)),
            "p_two": float(2 * stats.t.sf(abs(stat), n - 1)), "n": n}


def clark_west(y, p_new, p_ref) -> dict:
    """Clark-West test for nested forecasts. Positive statistic favours the larger (new) model; one-sided."""
    y, p_new, p_ref = (np.asarray(a, dtype=float) for a in (y, p_new, p_ref))
    f = (y - p_ref) ** 2 - ((y - p_new) ** 2 - (p_ref - p_new) ** 2)
    if np.all(f == 0):
        return {"stat": 0.0, "p_one": 1.0}
    stat = float(f.mean() / (f.std(ddof=1) / np.sqrt(f.size)))
    return {"stat": stat, "p_one": float(stats.norm.sf(stat))}


def block_bootstrap_ci(diff: np.ndarray, block: int = BLOCK_HOURS, resamples: int = BOOTSTRAP_RESAMPLES,
                       seed: int = RANDOM_SEED) -> tuple[float, float]:
    """95% percentile interval of the mean from a moving-block bootstrap."""
    d = np.asarray(diff, dtype=float)
    n = d.size
    block = min(block, n)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n - block + 1, size=(resamples, int(np.ceil(n / block))))
    index = (starts[:, :, None] + np.arange(block)).reshape(resamples, -1)[:, :n]
    low, high = np.percentile(d[index].mean(axis=1), [2.5, 97.5])
    return float(low), float(high)


def holm(p_values: dict) -> dict:
    ordered = sorted(p_values, key=lambda k: (p_values[k], k))
    out, running = {}, 0.0
    for rank, key in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - rank) * p_values[key]))
        out[key] = running
    return out


def bonferroni(p_values: dict) -> dict:
    return {k: min(1.0, len(p_values) * p) for k, p in p_values.items()}


def compare(y: np.ndarray, p_new: dict, p_ref: np.ndarray) -> dict:
    """Each primary track against one reference forecast, with multiple-testing adjustment across the three."""
    out = {}
    for track, p in p_new.items():
        diff = (y - p) ** 2 - (y - p_ref) ** 2
        low, high = block_bootstrap_ci(diff)
        out[track] = {**hln_dm(diff), "ci_low": low, "ci_high": high, "cw": clark_west(y, p, p_ref)}
    for name, adjust in (("holm", holm), ("bonferroni", bonferroni)):
        for side in ("p_one", "p_two"):
            adjusted = adjust({t: r[side] for t, r in out.items()})
            for t in out:
                out[t][f"{name}_{side}"] = adjusted[t]
    return out


def beats(result: dict) -> bool:
    """Lower loss, one-sided Holm-adjusted p < 0.05 and the whole bootstrap interval below zero."""
    return result["mean_diff"] < 0 and result["holm_p_one"] < ALPHA and result["ci_high"] < 0


def verified_edges(vs_control: dict, vs_base: dict) -> list[str]:
    """Tracks that beat both the price-only control and the constant base rate."""
    return [t for t in PRIMARY if beats(vs_control[t]) and beats(vs_base[t])]


# ------------------------------------------------------------------ secondary: volatility
def volatility_target(data: pd.DataFrame, ohlcv_path: Path) -> np.ndarray:
    """|log(close at T+1h / close at T)| for each market hour T. A target only, never an input."""
    candles = pd.read_csv(ohlcv_path, usecols=["close_time", "close"])
    close = pd.Series(candles["close"].to_numpy(float),
                      index=pd.DatetimeIndex(pd.to_datetime(candles["close_time"], utc=True)).as_unit("ns"))
    start = pd.DatetimeIndex(data["eventStartTime"])
    hour = pd.Timedelta(hours=1)
    at_t, after, before = (close.reindex(start + offset).to_numpy() for offset in (0 * hour, hour, -hour))
    if np.isnan(np.concatenate([at_t, after, before])).any():
        raise ValueError("candle ledger does not cover every market hour")
    if not np.allclose(np.log(at_t / before), data["fin_ret_1h"].to_numpy(float), rtol=0, atol=1e-9):
        raise ValueError("candle ledger is misaligned with fin_ret_1h")
    return np.abs(np.log(after / at_t))


def volatility_ablation(data: pd.DataFrame, target: np.ndarray, grids: Grids) -> dict:
    """Ridge on price features vs. price + psychology; alpha chosen on val MSE, fitted on train."""
    masks = {s: (data["split"] == s).to_numpy() for s in ("train", "val", "test")}
    specs = {"vol_a": TRACK_FEATURES["a"], "vol_b": TRACK_FEATURES["b3"]}
    out = {"models": {}, "errors": {}}
    for name, cols in specs.items():
        X = data[check_features(cols)].to_numpy(float)
        fits = []
        for alpha in grids.ridge_alpha:
            model = _pipeline(Ridge(alpha=alpha)).fit(X[masks["train"]], target[masks["train"]])
            fits.append((mean_squared_error(target[masks["val"]], model.predict(X[masks["val"]])), alpha, model))
        _, alpha, model = min(fits, key=lambda f: f[0])
        row = {"alpha": alpha, "features": len(cols), "val_mse_by_alpha": {a: m for m, a, _ in fits}}
        for split in ("val", "test"):
            truth, pred = target[masks[split]], model.predict(X[masks[split]])
            row[split] = {"r2": float(r2_score(truth, pred)),
                          "rmse": float(np.sqrt(mean_squared_error(truth, pred))),
                          "mae": float(mean_absolute_error(truth, pred))}
            if split == "test":
                out["errors"][name] = (truth - pred) ** 2
        out["models"][name] = row
    diff = out["errors"]["vol_b"] - out["errors"]["vol_a"]
    low, high = block_bootstrap_ci(diff)
    out["comparison"] = {**hln_dm(diff), "ci_low": low, "ci_high": high}
    return out


# ------------------------------------------------------------------ economics and feature effects
def decile_table(y: np.ndarray, p: np.ndarray) -> list[dict]:
    rows = []
    for index in np.array_split(np.argsort(p, kind="stable"), 10):
        rows.append({"n": index.size, "p_min": float(p[index].min()), "p_max": float(p[index].max()),
                     "mean_p": float(p[index].mean()), "up_rate": float(y[index].mean()),
                     "hit_rate": float(((p[index] >= 0.5) == (y[index] == 1)).mean())})
    return rows


def confidence_split(y: np.ndarray, p: np.ndarray) -> list[dict]:
    hit = (p >= 0.5) == (y == 1)
    confident = np.abs(p - 0.5) > CONFIDENT_MARGIN
    rows = []
    for label, mask in (("all hours", np.ones(len(p), bool)), (f"abs(p - 0.5) > {CONFIDENT_MARGIN}", confident),
                        (f"abs(p - 0.5) <= {CONFIDENT_MARGIN}", ~confident)):
        n = int(mask.sum())
        accuracy = float(hit[mask].mean()) if n else float("nan")
        half = float(1.96 * np.sqrt(accuracy * (1 - accuracy) / n)) if n else float("nan")
        rows.append({"subset": label, "n": n, "hit_rate": accuracy, "half_width": half})
    return rows


def breakeven_accuracy(fee: float, half_spread: float) -> float:
    """Win probability needed to break even buying a $1 share quoted at a $0.50 mid."""
    return (0.5 + half_spread) * (1 + fee)


def namespace(feature: str) -> str:
    return feature.split("_", 1)[0]


def feature_effects(track: dict, val: pd.DataFrame) -> tuple[pd.Series, str]:
    """Standardized coefficients for a linear winner (ranked by size), else val permutation importance (ranked by
    value: a negative importance means the feature hurts, so it is not a top contributor)."""
    best, cols = track["best"], track["cols"]
    pipeline = best["model"].pipeline
    if best["family"] in ("logistic_l2", "elasticnet"):
        values = pd.Series(pipeline.named_steps["model"].coef_[0], index=cols)
        return values.iloc[np.argsort(-values.abs().to_numpy(), kind="stable")], "standardized coefficient"
    else:
        result = permutation_importance(pipeline, val[cols].to_numpy(float), val["outcome_up"].to_numpy(int),
                                        scoring="neg_brier_score", n_repeats=10, random_state=RANDOM_SEED, n_jobs=1)
        values = pd.Series(result.importances_mean, index=cols)
        label = "validation permutation importance (Brier increase)"
        return values.iloc[np.argsort(-values.to_numpy(), kind="stable")], label


# ------------------------------------------------------------------ evaluation
def evaluate(paths: Paths = Paths(), grids: Grids = Grids(), locked: Locked = Locked()) -> dict:
    data, config = load_data(paths)
    preds = reproduce_control(data, config, paths, locked)
    print("control reproduced; selecting Track B models on train/val", flush=True)
    tracks = select_tracks(data, config["gbdt_backend"], grids)
    for name, track in tracks.items():
        print(f"  locked {name}: {track['best']['family']} {track['best']['params']} "
              f"(val Brier {track['best']['val_brier']:.5f})", flush=True)

    # Selection is final from here on: the held-out rows are scored once with the locked models.
    for name, track in tracks.items():
        preds[name] = {s: track["best"]["model"].predict(part(data, s)[track["cols"]].to_numpy(float))
                       for s in EVAL_SPLITS}
    metrics = {}
    for split in EVAL_SPLITS:
        y = part(data, split)["outcome_up"].to_numpy(int)
        metrics[split] = {name: {**evaluate_predictions(y, p[split], config["train_up_rate"]),
                                 "spread": float(np.std(p[split]))} for name, p in preds.items()}

    test = part(data, "test")
    y_test = test["outcome_up"].to_numpy(float)
    primary = {t: preds[t]["test"] for t in PRIMARY}
    vs_control = compare(y_test, primary, preds["a"]["test"])
    vs_base = compare(y_test, primary, preds["base"]["test"])
    best_b = min(PRIMARY, key=lambda t: tracks[t]["best"]["val_brier"])  # chosen on val, not test
    effects, effect_label = feature_effects(tracks[best_b], part(data, "val"))
    volatility = volatility_ablation(data, volatility_target(data, paths.ohlcv), grids)
    return {"data": data, "config": config, "tracks": tracks, "preds": preds, "metrics": metrics,
            "vs_control": vs_control, "vs_base": vs_base, "edges": verified_edges(vs_control, vs_base),
            "best_b": best_b, "effects": effects, "effect_label": effect_label, "volatility": volatility,
            "deciles": decile_table(y_test, preds[best_b]["test"]),
            "confidence": confidence_split(y_test, preds[best_b]["test"])}


def predictions_table(res: dict) -> pd.DataFrame:
    frames = []
    for split in ("test", "chainlink"):
        rows = part(res["data"], split)
        out = rows[["eventStartTime", "regime", "split", "outcome_up"]].copy()
        for name in ("a", *PRIMARY, "b0"):
            out[f"p_track_{name}"] = res["preds"][name][split]
        out["p_base_rate"] = res["preds"]["base"][split]
        frames.append(out)
    table = pd.concat(frames, ignore_index=True)
    values = table.filter(like="p_").to_numpy()
    if not (np.isfinite(values).all() and (values > 0).all() and (values < 1).all()):
        raise AssertionError("predicted probabilities must lie strictly between 0 and 1")
    return table


# ------------------------------------------------------------------ report
def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *["| " + " | ".join(r) + " |" for r in rows], ""]


def _f(value: float, digits: int = 5) -> str:
    return "n/a" if pd.isna(value) else f"{value:.{digits}f}"


def _signed(value: float, digits: int = 5) -> str:
    return f"{value:+.{digits}f}"


def _p(value: float) -> str:
    return "<0.0001" if value < 1e-4 else f"{value:.4f}"


def _model_name(track: dict) -> str:
    params = ", ".join(f"{k}={v}" for k, v in track["best"]["params"].items())
    return f"{track['best']['family']} ({params})"


def metric_table(res: dict, split: str, names: tuple) -> list[str]:
    rows = []
    for name in names:
        m = res["metrics"][split][name]
        if name == "a":
            model, count = f"logistic_l2 (C={res['config']['logistic_C']})", len(TRACK_FEATURES["a"])
        elif name == "base":
            model, count = "train Up-rate", 0
        else:
            model, count = _model_name(res["tracks"][name]), len(res["tracks"][name]["cols"])
        rows.append([TRACK_LABELS[name], model, str(count), _f(m["brier"]), _signed(m["bss"]), _f(m["log_loss"], 4),
                     _f(m["roc_auc"], 4), _f(m["accuracy"], 4), _f(m["ece"], 4), _f(m["spread"], 4)])
    return _table(["track", "locked model", "features", "Brier", "BSS", "log loss", "ROC-AUC", "accuracy", "ECE",
                   "std(p)"], rows)


def significance_table(comparison: dict) -> list[str]:
    rows = []
    for t in PRIMARY:
        r = comparison[t]
        rows.append([TRACK_LABELS[t].split(":")[0], _signed(r["mean_diff"]),
                     f"[{_signed(r['ci_low'])}, {_signed(r['ci_high'])}]", _f(r["stat"], 3), _p(r["p_one"]),
                     _p(r["p_two"]), _p(r["holm_p_one"]), _p(r["bonferroni_p_one"]), _p(r["holm_p_two"]),
                     _f(r["cw"]["stat"], 3), _p(r["cw"]["p_one"]), "yes" if beats(r) else "no"])
    return _table(["track", "ΔBrier", "95% block-bootstrap CI", "HLN-DM t", "p (1-sided)", "p (2-sided)",
                   "Holm p (1-sided)", "Bonferroni p (1-sided)", "Holm p (2-sided)", "Clark-West", "CW p (1-sided)",
                   "beats?"], rows)


def volatility_table(vol: dict) -> list[str]:
    rows = []
    for name, label in (("vol_a", "Vol-A: price features"), ("vol_b", "Vol-B: price + psychology/activity")):
        m = vol["models"][name]
        rows.append([label, str(m["features"]), f"{m['alpha']:g}", _f(m["val"]["r2"], 4), _f(m["test"]["r2"], 4),
                     _f(m["test"]["rmse"], 6), _f(m["test"]["mae"], 6)])
    return _table(["model", "features", "ridge alpha", "val R²", "test R²", "test RMSE", "test MAE"], rows)


def volatility_adds_power(vol: dict) -> bool:
    c = vol["comparison"]
    return c["mean_diff"] < 0 and c["p_one"] < ALPHA and c["ci_high"] < 0


def build_report(res: dict) -> str:
    test, config = res["metrics"]["test"], res["config"]
    best_b = res["best_b"]
    n_test = len(part(res["data"], "test"))
    lines = ["# Final Showdown: does smart-money psychology improve 1h SOL Up/Down forecasts? (TASK_12)", ""]
    if res["edges"]:
        names = ", ".join(TRACK_LABELS[t].split(":")[0] for t in res["edges"])
        lines += [f"> ## Verdict: VERIFIED DIRECTIONAL EDGE ({names})",
                  "> Beats both the price-only control and the constant base rate on the held-out test set "
                  "(one-sided Holm-adjusted p < 0.05 and a 95% block-bootstrap CI below zero).", ""]
    else:
        lines += ["> ## Verdict: NULL / UNVERIFIED DIRECTIONAL RESULT",
                  "> No price + psychology track beat both the price-only control and the constant base rate on the "
                  "held-out test set with one-sided Holm-adjusted p < 0.05 and a 95% block-bootstrap CI below zero.",
                  ""]
    summary = ", ".join(f"{TRACK_LABELS[t].split(':')[0]} {_f(test[t]['brier'])}" for t in PRIMARY)
    lines += [f"- Held-out test: {n_test:,} binance-settled hours. Brier (lower is better): price-only control "
              f"**{_f(test['a']['brier'])}**, constant base rate **{_f(test['base']['brier'])}**; {summary}.",
              f"- Volatility (secondary): adding psychology "
              + ("**improved**" if volatility_adds_power(res["volatility"]) else "**did not verifiably improve**")
              + f" next-hour volatility forecasts (test R² {_f(res['volatility']['models']['vol_a']['test']['r2'], 4)}"
              f" -> {_f(res['volatility']['models']['vol_b']['test']['r2'], 4)}, one-sided p "
              f"{_p(res['volatility']['comparison']['p_one'])}).", ""]

    lines += ["## Protocol", "",
              "- Split locked in `configs/benchmark_split.json`: train / val / test are chronological and "
              "binance-settled; the chainlink rows are a separate diagnostic and are never pooled.",
              "- Every candidate is fitted on **`train` only**, including the median imputer and scaler; the model is "
              "chosen by **`val` Brier**. Test predictions come from the train-fitted model (no refit on train + val), "
              "which is Track A's protocol.",
              "- Candidates per track: L2 logistic, ElasticNet logistic, shallow gradient boosting "
              f"(`{config['gbdt_backend']}`), and its Platt-calibrated version. The constant base rate is a reference, "
              "not a Track B candidate, so every Track B model uses its features.",
              "- Track A is the locked `p_control` column of `control_test_predictions.csv` and was not re-selected.",
              "- **Which control:** the TASK_12 spec quotes 0.25012 as the Track A test Brier. In the locked run "
              "0.25012 is the constant base rate and the price-only model scored 0.25118. An edge therefore has to "
              "beat both, a rule the Architect chose before any Track B model was scored on test.", ""]

    lines += ["## Primary results", "", f"### Test (held out, {n_test:,} hours)", ""]
    lines += metric_table(res, "test", ("a", *PRIMARY, "base"))
    lines += ["### Validation (used for selection, so optimistic)", ""]
    lines += metric_table(res, "val", ("a", *PRIMARY, "base"))
    lines += [f"### Chainlink regime (exploratory, {len(part(res['data'], 'chainlink'))} hours)", ""]
    lines += metric_table(res, "chainlink", ("a", *PRIMARY, "base"))
    lines += ["![Test Brier by track](figures/ablation_brier_comparison.png)", ""]

    lines += ["## Statistical significance (test)", "",
              "ΔBrier = track minus reference; negative favours the track. HLN-modified Diebold-Mariano (h = 1, "
              f"Student t, {n_test - 1} df); moving-block bootstrap ({BOOTSTRAP_RESAMPLES:,} resamples, "
              f"{BLOCK_HOURS}h blocks, seed {RANDOM_SEED}); Holm and Bonferroni across B1-B3. Clark-West is positive "
              "when the larger model helps; its nesting assumption is only approximate here (regularized, and the "
              "families can differ), and it is not part of the decision rule.", "",
              "### Against Track A (price-only control)", ""]
    lines += significance_table(res["vs_control"])
    lines += ["### Against the constant base rate", ""]
    lines += significance_table(res["vs_base"])
    lines += ["![Cumulative Brier difference](figures/cumulative_brier_diff.png)", ""]

    effects = res["effects"]
    lines += [f"## What the best Track B uses: {TRACK_LABELS[best_b]}", "",
              f"Best Track B by **val** Brier: `{_model_name(res['tracks'][best_b])}`. Values are the "
              f"{res['effect_label']}. They describe the fitted model and are not evidence that a feature predicts "
              "anything out of sample; collinear features share weight.", "", "### Top 15 overall", ""]
    lines += _table(["feature", "namespace", "value"],
                    [[f"`{f}`", namespace(f), _signed(v)] for f, v in effects.head(15).items()])
    rows = []
    for ns in ("liwc", "cb", "act"):
        own = effects[[namespace(f) == ns for f in effects.index]].head(3)
        rows += [[ns, f"`{f}`", _signed(v)] for f, v in own.items()]
    lines += ["### Top 3 per psychology namespace", ""] + _table(["namespace", "feature", "value"], rows)
    lines += ["![Top feature effects](figures/top_feature_effects.png)", ""]

    vol = res["volatility"]
    c = vol["comparison"]
    lines += ["## Secondary: next-hour realized volatility", "",
              "Target: `abs(log(close at T+1h / close at T))`. Ridge, alpha chosen on val MSE, fitted on train.", ""]
    lines += volatility_table(vol)
    lines += _table(["comparison", "ΔMSE (B - A)", "95% block-bootstrap CI", "HLN-DM t", "p (1-sided)",
                     "p (2-sided)"],
                    [["Vol-B vs Vol-A", f"{c['mean_diff']:+.3e}", f"[{c['ci_low']:+.3e}, {c['ci_high']:+.3e}]",
                      _f(c["stat"], 3), _p(c["p_one"]), _p(c["p_two"])]])
    lines += [("Psychology/activity features **add** predictive power for volatility beyond price features "
               "(lower test MSE, one-sided p < 0.05, CI below zero)." if volatility_adds_power(vol) else
               "Psychology/activity features **do not verifiably add** predictive power for volatility beyond price "
               "features (needs lower test MSE, one-sided p < 0.05 and a CI below zero)."), ""]

    lines += ["## Calibration and Polymarket execution economics", "",
              f"Test probabilities of {TRACK_LABELS[best_b]}.", "",
              "![Reliability curves](figures/calibration_reliability.png)", "", "### Deciles of predicted P(Up)", ""]
    lines += _table(["decile", "n", "p range", "mean p", "observed Up rate", "hit rate"],
                    [[str(i + 1), str(r["n"]), f"{r['p_min']:.3f}-{r['p_max']:.3f}", _f(r["mean_p"], 4),
                      _f(r["up_rate"], 4), _f(r["hit_rate"], 4)] for i, r in enumerate(res["deciles"])])
    lines += ["### Does confidence help?", ""]
    lines += _table(["subset", "hours", "hit rate", "approx. 95% half-width"],
                    [[r["subset"], f"{r['n']:,}", _f(r["hit_rate"], 4), _f(r["half_width"], 4)]
                     for r in res["confidence"]])
    accuracy = res["confidence"][0]["hit_rate"]
    rows = []
    for label, fee in FEE_SCENARIOS:
        for spread in HALF_SPREADS:
            need = breakeven_accuracy(fee, spread)
            rows.append([label, f"{spread * 100:.1f}¢", f"{need:.2%}", f"{(accuracy - need) * 100:+.2f} pts"])
    lines += ["### Break-even hit rate at a $0.50 price", "",
              "Fee levels are the ones quoted in the task spec (not independently verified), treated as a fraction of "
              "the stake. A maker order pays no fee but may not fill, and fills are likelier when the price is moving "
              "against it.", ""]
    lines += _table(["execution", "half-spread paid", "break-even hit rate", f"observed {accuracy:.2%} minus break-even"],
                    rows)
    lines += [f"The hit rate carries about ±{res['confidence'][0]['half_width'] * 100:.1f} points of sampling noise, "
              "which is larger than most of these cost differences. This is **not** a trading backtest: it assumes "
              "every hour could be bought at a $0.50 mid, uses no Polymarket price history and simulates no "
              "order-book fills.", ""]

    lines += ["## Disclosures", "",
              "- **Selection look-ahead:** the 150-account cohort comes from a follow graph and follower counts "
              "captured in December 2026, after every split window. Any positive text result would be biased upward.",
              "- **Corpus gap:** shard `batch_09_chunk_013` (15 accounts) is empty for about 4 days "
              "(2026-02-28 to 2026-03-03), inside `train`.",
              "- **CryptoBERT bullish prior:** the model was trained on social-media trading text and scores only "
              "about 4% of this corpus as bearish; read `cb_*` as relative movements, not sentiment levels.",
              "- **LIWC-22** is used under its non-commercial academic license.",
              "- **No live CLOB order-book simulation**, slippage, or capital constraints.",
              f"- One test window ({n_test:,} hours, about 10 weeks) in one market regime; a null result does not "
              "show that no effect exists, only that none was verified here.", ""]

    lines += ["## Appendix", "", "### Diagnostic tracks (not part of the decision)", "", "Test:", ""]
    lines += metric_table(res, "test", ("b0", "a_grid"))
    lines += ["Validation:", ""] + metric_table(res, "val", ("b0", "a_grid"))
    lines += ["Chainlink:", ""] + metric_table(res, "chainlink", ("b0", "a_grid"))
    lines += ["### Every validation candidate (val Brier; * = locked)", ""]
    order = (*PRIMARY, "b0", "a_grid")
    first = res["tracks"][order[0]]["candidates"]
    rows = []
    for i, cand in enumerate(first):
        label = cand["family"] if cand["family"] == "gbdt_calibrated" else (
            cand["family"] + " " + ", ".join(f"{k}={v}" for k, v in cand["params"].items()))
        cells = []
        for name in order:
            c_i = res["tracks"][name]["candidates"][i]
            cells.append(_f(c_i["val_brier"]) + (" *" if c_i is res["tracks"][name]["best"] else ""))
        rows.append([label, *cells])
    lines += _table(["candidate", "B1", "B2", "B3", "B0", "price only"], rows)
    lines += ["`gbdt_calibrated` reuses each track's best raw tree parameters.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ figures
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"
NAMESPACE_COLORS = {"fin": BLUE, "liwc": ORANGE, "cb": AQUA, "act": YELLOW}
NAMESPACE_LABELS = {"fin": "price", "liwc": "LIWC-22", "cb": "CryptoBERT", "act": "activity"}


def _style(ax, title: str, note: str, grid_axis: str = "y") -> None:
    ax.set_title(title, loc="left", color=INK, fontsize=11, pad=24)
    ax.text(0, 1.02, note, transform=ax.transAxes, color=MUTED, fontsize=8, va="bottom")
    ax.grid(axis=grid_axis, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#c2c2c2")


def _save(fig, path: Path) -> None:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=200, bbox_inches="tight", metadata={"Software": None})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(buffer.getvalue())
    tmp.replace(path)


def make_figures(res: dict, directory: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    test, best_b = res["metrics"]["test"], res["best_b"]
    short = TRACK_LABELS[best_b].split(":")[0]

    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    names = ("a", *PRIMARY)
    ys = np.arange(len(names))[::-1]
    a_brier, base_brier = test["a"]["brier"], test["base"]["brier"]
    ax.axvline(a_brier, color=ORANGE, linewidth=1.5, label=f"Track A, price only ({a_brier:.5f})")
    ax.axvline(base_brier, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)),
               label=f"constant base rate ({base_brier:.5f})")
    for y, name in zip(ys, names):
        brier = test[name]["brier"]
        if name == "a":
            ax.plot(brier, y, "o", color=ORANGE, markersize=8)
        else:
            r = res["vs_control"][name]
            ax.hlines(y, a_brier + r["ci_low"], a_brier + r["ci_high"], color=BLUE, linewidth=2)
            ax.plot(brier, y, "o", color=BLUE, markersize=8)
        ax.annotate(f"{brier:.5f}", (brier, y), xytext=(0, 9), textcoords="offset points", ha="center", fontsize=8,
                    color=INK, zorder=5, bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.0})
    ax.set_yticks(ys, [TRACK_LABELS[n].replace(" (locked control)", "") for n in names])
    ax.set_ylim(-0.6, len(names) - 0.4)
    ax.set_xlabel("test Brier score (lower is better)", color=MUTED, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=MUTED, loc="upper center", bbox_to_anchor=(0.4, -0.18), ncol=2)
    _style(ax, "Held-out test Brier score by track", "Bars: 95% block-bootstrap CI of the difference from Track A",
           grid_axis="x")
    _save(fig, directory / FIGURE_NAMES[0])
    plt.close(fig)

    y_test = part(res["data"], "test")["outcome_up"].to_numpy(float)
    fig, ax = plt.subplots(figsize=(5.4, 5.0))
    curves = (("Track A, price only", res["preds"]["a"]["test"], ORANGE, "s"),
              (f"{short} (best Track B on val)", res["preds"][best_b]["test"], BLUE, "o"))
    lows, highs = [], []
    for label, p, color, marker in curves:
        rows = decile_table(y_test, p)
        x = np.array([r["mean_p"] for r in rows])
        obs = np.array([r["up_rate"] for r in rows])
        err = 1.96 * np.sqrt(obs * (1 - obs) / np.array([r["n"] for r in rows]))
        ax.vlines(x, obs - err, obs + err, color=color, linewidth=1, alpha=0.45)
        ax.plot(x, obs, color=color, marker=marker, markersize=6, linewidth=1.5, label=label)
        lows += [x.min(), (obs - err).min()]
        highs += [x.max(), (obs + err).max()]
    low, high = min(lows) - 0.01, max(highs) + 0.01
    ax.plot([low, high], [low, high], color=MUTED, linewidth=1, linestyle=(0, (4, 3)), label="perfect calibration")
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_xlabel("mean predicted P(Up) in decile", color=MUTED, fontsize=8)
    ax.set_ylabel("observed Up rate", color=MUTED, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=MUTED, loc="upper center", bbox_to_anchor=(0.45, -0.12), ncol=2)
    _style(ax, "Reliability on the test set", "Deciles of predicted probability; bars: ±1.96 binomial SE")
    _save(fig, directory / FIGURE_NAMES[1])
    plt.close(fig)

    times = part(res["data"], "test")["eventStartTime"].dt.tz_localize(None)
    loss = lambda name: (y_test - res["preds"][name]["test"]) ** 2
    fig, ax = plt.subplots(figsize=(7.2, 3.6))
    ax.axhline(0, color="#c2c2c2", linewidth=1)
    ax.plot(times, np.cumsum(loss("a") - loss(best_b)), color=ORANGE, linewidth=2, label="vs. Track A (price only)")
    ax.plot(times, np.cumsum(loss("base") - loss(best_b)), color=BLUE, linewidth=2, label="vs. constant base rate")
    ax.set_ylabel("cumulative Brier loss saved", color=MUTED, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=MUTED)
    fig.autofmt_xdate()
    _style(ax, f"Cumulative advantage of {short} over each reference (test)",
           f"Reference loss minus {short} loss, summed over time; above zero = {short} ahead")
    _save(fig, directory / FIGURE_NAMES[2])
    plt.close(fig)

    top = res["effects"].head(15).iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.2, 5.0))
    ax.barh(np.arange(len(top)), top.to_numpy(), height=0.65, color=[NAMESPACE_COLORS[namespace(f)] for f in top.index])
    ax.axvline(0, color="#c2c2c2", linewidth=1)
    ax.set_yticks(np.arange(len(top)), list(top.index))
    ax.set_xlabel(res["effect_label"], color=MUTED, fontsize=8)
    present = [ns for ns in NAMESPACE_COLORS if any(namespace(f) == ns for f in top.index)]
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=NAMESPACE_COLORS[ns]) for ns in present],
              labels=[NAMESPACE_LABELS[ns] for ns in present], frameon=False, fontsize=8, labelcolor=MUTED,
              loc="upper center", bbox_to_anchor=(0.4, -0.1), ncol=4)
    _style(ax, f"Top 15 feature effects in {short}",
           "Describes the fitted model; not evidence of out-of-sample predictive value", grid_axis="x")
    _save(fig, directory / FIGURE_NAMES[3])
    plt.close(fig)


def main(paths: Paths = Paths(), grids: Grids = Grids(), locked: Locked = Locked()) -> dict:
    res = evaluate(paths, grids, locked)
    table = predictions_table(res)
    report = build_report(res)
    make_figures(res, paths.figures)
    write_atomic(paths.predictions, table.to_csv(index=False, lineterminator="\n"))
    write_atomic(paths.report, report)
    print(f"wrote {paths.predictions.name}, {paths.report.name} and {len(FIGURE_NAMES)} figures")
    print("verdict:", f"verified edge {res['edges']}" if res["edges"] else "null / unverified directional result")
    return res


if __name__ == "__main__":
    main()
