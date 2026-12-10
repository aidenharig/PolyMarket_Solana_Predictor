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
# APA 7: nothing but the plot goes in the image. The figure number, title and Note belong in the manuscript.
# Series are told apart by marker, line style or hatch as well as color, so they survive grayscale printing.
FIGURE_WIDTH = 6.3  # inches; exports stay within an APA page's 6.5 in text width, so font sizes are true in Word
FIGURE_DPI = 300
INK, BLUE, VERMILLION, REFERENCE_GRAY, GRID = "#000000", "#0072B2", "#D55E00", "#6e6e6e", "#e5e5e5"
APA_STYLE = {
    "font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 11,
    "text.color": INK, "axes.labelcolor": INK, "axes.labelsize": 12.5, "axes.labelpad": 8,
    "xtick.labelsize": 11, "ytick.labelsize": 11, "legend.fontsize": 10.5,
    "figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
    "axes.edgecolor": INK, "axes.linewidth": 1.0, "axes.spines.top": False, "axes.spines.right": False,
    "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "xtick.direction": "out", "ytick.direction": "out", "xtick.color": INK, "ytick.color": INK,
    "xtick.major.size": 4, "ytick.major.size": 4, "xtick.major.width": 1.0, "ytick.major.width": 1.0,
    "legend.frameon": True, "legend.framealpha": 1.0, "legend.edgecolor": "none", "legend.facecolor": "white",
    "hatch.linewidth": 0.8,
}
FIGURE_TRACK_LABELS = {"a": "Price Only (Control)", "b1": "Price + LIWC-22", "b2": "Price + CryptoBERT",
                       "b3": "Full Hybrid", "b0": "Tweet Psychology Only"}
BASE_RATE_NAME = "Constant Base Rate"
# namespace -> (legend label, fill, hatch, hatch color)
NAMESPACE_STYLES = {"fin": ("Price and Trading", BLUE, "", INK),
                    "act": ("Tweet Activity", "#E69F00", "////", INK),
                    "cb": ("CryptoBERT Sentiment", "#007A55", "xxxx", "#ffffff"),
                    "liwc": ("LIWC-22 Language", "#CC79A7", "....", INK)}
FEATURE_PLAIN_LABELS = {
    "fin_ret_1h": "Prior 1-Hour Price Change",
    "fin_ret_3h": "Prior 3-Hour Price Change",
    "fin_ret_6h": "Prior 6-Hour Price Change",
    "fin_ret_12h": "Prior 12-Hour Price Change",
    "fin_ret_24h": "Prior 24-Hour Price Change",
    "fin_ret_72h": "Prior 3-Day Price Change",
    "fin_ret_168h": "Prior 7-Day Price Change",
    "fin_prev_body_ratio": "Prior-Hour Net Move Within Range",
    "fin_prev_range_pct": "Prior-Hour Price Range (%)",
    "fin_prev_upper_wick_ratio": "Prior-Hour Pullback From High",
    "fin_prev_lower_wick_ratio": "Prior-Hour Rebound From Low",
    "fin_vol_6h": "6-Hour Price Volatility",
    "fin_vol_24h": "24-Hour Price Volatility",
    "fin_vol_168h": "7-Day Price Volatility",
    "fin_vol_ratio_6h_168h": "6-Hour vs. 7-Day Price Volatility",
    "fin_parkinson_vol_24h": "24-Hour High–Low Price Volatility",
    "fin_dist_sma_24h": "Price vs. Its 24-Hour Average",
    "fin_dist_sma_168h": "Price vs. Its 7-Day Average",
    "fin_rsi_14h": "14-Hour Price Momentum (RSI)",
    "fin_up_frac_6h": "Prior 6-Hour Up-Hour Share",
    "fin_up_frac_24h": "Prior 24-Hour Up-Hour Share",
    "fin_vol_zscore_24h": "1-Hour Trading Volume Spike (z-score)",
    "fin_vol_ratio_1h_24h": "1-Hour vs. 24-Hour Trading Volume",
    "fin_volume_ratio_6h_168h": "6-Hour vs. 7-Day Trading Volume",
    "fin_signed_vol_pressure_1h": "1-Hour Buying vs. Selling Pressure",
    "fin_hour_sin": "Time of Day (6 a.m. vs. 6 p.m. UTC)",
    "fin_hour_cos": "Time of Day (Midnight vs. Noon UTC)",
    "fin_dow_sin": "Day of Week (Tuesday vs. Saturday)",
    "fin_dow_cos": "Day of Week (Monday vs. Thursday)",
    "liwc_tone_net_6h": "6-Hour Net Emotional Tone (LIWC-22)",
    "liwc_emo_anx_6h": "6-Hour Anxiety Language (LIWC-22)",
    "liwc_emo_anger_6h": "6-Hour Anger Language (LIWC-22)",
    "liwc_certitude_6h": "6-Hour Certainty Language (LIWC-22)",
    "liwc_tentat_6h": "6-Hour Tentative Language (LIWC-22)",
    "liwc_cogproc_6h": "6-Hour Cognitive Processing (LIWC-22)",
    "liwc_risk_6h": "6-Hour Risk Language (LIWC-22)",
    "liwc_reward_6h": "6-Hour Reward Language (LIWC-22)",
    "liwc_focusfuture_6h": "6-Hour Future Focus (LIWC-22)",
    "liwc_tone_shock_6h_24h": "Recent Shift in Emotional Tone (LIWC-22)",
    "liwc_anx_shock_6h_24h": "Recent Shift in Anxiety (LIWC-22)",
    "cb_net_author_eq_1h": "1-Hour CryptoBERT Sentiment",
    "cb_net_author_eq_3h": "3-Hour CryptoBERT Sentiment",
    "cb_net_author_eq_24h": "24-Hour CryptoBERT Sentiment",
    "cb_net_shock_1h_24h": "1-Hour vs. 24-Hour Sentiment Shift",
    "cb_net_shock_3h_24h": "3-Hour vs. 24-Hour Sentiment Shift",
    "cb_disagreement_3h": "3-Hour Sentiment Disagreement",
    "cb_orig_net_6h": "6-Hour Original-Post CryptoBERT Sentiment",
    "cb_anchor_minus_insider_6h": "6-Hour Anchor–Insider Sentiment Gap",
    "act_tweet_count_1h": "1-Hour Insider Tweet Volume (log)",
    "act_unique_authors_3h": "3-Hour Number of Active Authors",
    "act_volume_zscore_1h_168h": "1-Hour Tweet Volume Spike (z-score)",
    "act_reply_share_3h": "3-Hour Share of Tweets That Are Replies",
}


def apa_number(value: float, digits: int) -> str:
    """APA 7 style for a statistic that cannot exceed 1 in size: no leading zero (.250, -.50)."""
    text = f"{value:.{digits}f}"
    sign, body = ("−", text[1:]) if text.startswith("-") else ("", text)
    return sign + (body[1:] if body.startswith("0.") else body)


def plot_brier_comparison(res: dict, plt):
    """Test Brier score of each model, with the CI of its difference from the price-only control."""
    from matplotlib.ticker import FuncFormatter, MultipleLocator

    test = res["metrics"]["test"]
    names = ("a", *PRIMARY)
    ys = np.arange(len(names))[::-1]
    a_brier, base_brier = test["a"]["brier"], test["base"]["brier"]
    top = len(names) - 0.5

    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 4.3), layout="constrained")
    # The reference lines stop below the headroom that holds the legend.
    base_line = ax.vlines(base_brier, -0.5, top, color=VERMILLION, linewidth=2, linestyle=(0, (5, 3)),
                          label=f"{BASE_RATE_NAME} ({apa_number(base_brier, 4)})")
    control_line = ax.vlines(a_brier, -0.5, top, color=INK, linewidth=1.2, linestyle=(0, (1, 2)),
                             label=f"Control Score ({apa_number(a_brier, 4)})")
    lows, highs, interval = [a_brier, base_brier], [a_brier, base_brier], None
    for y, name in zip(ys, names):
        brier = test[name]["brier"]
        lows.append(brier)
        highs.append(brier)
        if name == "a":
            ax.plot(brier, y, "s", color=INK, markersize=9, zorder=4)
        else:
            r = res["vs_control"][name]
            low, high = a_brier + r["ci_low"], a_brier + r["ci_high"]
            interval = ax.errorbar(brier, y, xerr=[[brier - low], [high - brier]], fmt="o", color=BLUE, markersize=9,
                                   elinewidth=2, capsize=5, capthick=2, zorder=4)
            lows.append(low)
            highs.append(high)
        ax.annotate(apa_number(brier, 4), (brier, y), xytext=(6, 7), textcoords="offset points", ha="left",
                    va="bottom", fontsize=11, zorder=5,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.8})
    pad = 0.08 * (max(highs) - min(lows))
    ax.set_xlim(min(lows) - pad, max(highs) + pad)
    ax.set_ylim(-0.5, len(names) + 0.45)
    ax.set_yticks(ys, [FIGURE_TRACK_LABELS[n] for n in names])
    span = ax.get_xlim()[1] - ax.get_xlim()[0]
    if 0.002 < span < 0.01:
        ax.xaxis.set_major_locator(MultipleLocator(0.001))
    else:
        ax.locator_params(axis="x", nbins=5)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: apa_number(v, 4)))
    ax.set_xlabel("Forecast Error (Brier Score; Lower = Better)")
    ax.grid(axis="x")
    ax.legend([base_line, control_line, interval], [base_line.get_label(), control_line.get_label(),
                                                    "95% CI vs. Control"],
              loc="upper left", ncols=2, columnspacing=1.5, handlelength=2.2, borderaxespad=0.3)
    return fig


def plot_cumulative_diff(res: dict, plt):
    """Running total of squared error saved by the best tweet model relative to each reference."""
    from matplotlib import dates as mdates
    from matplotlib.ticker import FuncFormatter

    rows = part(res["data"], "test")
    y = rows["outcome_up"].to_numpy(float)
    times = rows["eventStartTime"].dt.tz_localize(None)
    loss = lambda name: (y - res["preds"][name]["test"]) ** 2
    best = loss(res["best_b"])
    base_brier = res["metrics"]["test"]["base"]["brier"]
    series = ((np.cumsum(loss("a") - best), f"Compared With {FIGURE_TRACK_LABELS['a']}", INK, "-"),
              (np.cumsum(loss("base") - best),
               f"Compared With {BASE_RATE_NAME} ({apa_number(base_brier, 4)})", VERMILLION, (0, (5, 2))))

    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 4.4), layout="constrained")
    ax.axhline(0, color=REFERENCE_GRAY, linewidth=1.2)
    for values, label, color, style in series:
        ax.plot(times, values, color=color, linestyle=style, linewidth=1.8, label=label)
    low = min(0.0, *(v.min() for v, *_ in series))
    high = max(0.0, *(v.max() for v, *_ in series))
    height = high - low
    ceiling = high + 0.06 * height
    ax.set_ylim(low - 0.30 * height, ceiling)  # empty band at the bottom for the legend
    ax.set_yticks([t for t in ax.get_yticks() if low - 0.12 * height <= t <= ceiling])  # no gridline in that band
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=6))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{mdates.num2date(v):%b} {mdates.num2date(v).day}"))
    years = sorted({times.iloc[0].year, times.iloc[-1].year})
    ax.set_xlabel(f"Date ({'–'.join(map(str, years))})")
    ax.set_ylabel(f"Cumulative Forecast Error Saved by\n{FIGURE_TRACK_LABELS[res['best_b']]} (Above 0 = Better)")
    ax.grid(axis="y")
    ax.legend(loc="lower left", handlelength=2.8, borderaxespad=0.5)
    return fig


def plot_feature_effects(res: dict, plt):
    """The 15 largest effects in the best tweet model, in plain English."""
    from matplotlib.patches import Patch
    from matplotlib.ticker import MaxNLocator

    top = res["effects"].head(15).iloc[::-1]
    positions = np.arange(len(top))
    values = top.to_numpy()

    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 7.2), layout="constrained")
    for position, (feature, value) in zip(positions, top.items()):
        _, fill, hatch, hatch_color = NAMESPACE_STYLES[namespace(feature)]
        ax.barh(position, value, height=0.7, color=fill, hatch=hatch, edgecolor=hatch_color, linewidth=0)
        ax.barh(position, value, height=0.7, fill=False, edgecolor=INK, linewidth=0.8)
    ax.vlines(0, -0.6, len(top) - 0.4, color=INK, linewidth=1.0)  # stops above the legend
    ax.set_yticks(positions, [FEATURE_PLAIN_LABELS[f] for f in top.index], fontsize=10.5)
    present = [ns for ns in NAMESPACE_STYLES if any(namespace(f) == ns for f in top.index)]
    legend_rows = len(present)
    ax.set_ylim(-0.9 - 0.95 * legend_rows, len(top) - 0.4)  # empty rows below the bars hold the legend
    reach = float(np.abs(values).max()) or 1.0
    ax.set_xlim(min(values.min(), 0) - 0.08 * reach, max(values.max(), 0) + 0.08 * reach)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
    if res["effect_label"] == "standardized coefficient":
        ax.set_xlabel("Model Weight (Standardized Coefficient)\n← Predicts Decrease    Predicts Increase →",
                      fontsize=12, linespacing=1.5)
    else:
        ax.set_xlabel("Importance to the Model\n(Added Forecast Error When Shuffled)", fontsize=12)
    limits = ax.get_xlim()
    ticks = [t for t in ax.get_xticks() if limits[0] <= t <= limits[1]]
    ax.vlines(ticks, -0.6, len(top) - 0.4, color=GRID, linewidth=0.8, zorder=0)  # gridlines, also above the legend
    ax.set_xlim(limits)
    handles = [Patch(facecolor=fill, hatch=hatch, edgecolor=hatch_color, linewidth=0, label=label)
               for label, fill, hatch, hatch_color in (NAMESPACE_STYLES[ns] for ns in present)]
    ax.legend(handles=handles, loc="lower left", handlelength=2.2, handleheight=1.2, borderaxespad=0.4)
    return fig


def plot_calibration(res: dict, plt):
    """Reliability by decile of predicted probability: price-only control vs. the best tweet model."""
    from matplotlib.ticker import FuncFormatter, MultipleLocator

    y = part(res["data"], "test")["outcome_up"].to_numpy(float)
    best_b = res["best_b"]
    curves = ((FIGURE_TRACK_LABELS["a"], res["preds"]["a"]["test"], INK, "s", INK, "-"),
              (FIGURE_TRACK_LABELS[best_b], res["preds"][best_b]["test"], BLUE, "o", "white", (0, (5, 2))))

    fig, ax = plt.subplots(figsize=(FIGURE_WIDTH, 6.2), layout="constrained")
    handles, lows, highs = [], [], []
    for label, p, color, marker, face, style in curves:
        rows = decile_table(y, p)
        x = np.array([r["mean_p"] for r in rows])
        observed = np.array([r["up_rate"] for r in rows])
        error = 1.96 * np.sqrt(observed * (1 - observed) / np.array([r["n"] for r in rows]))
        bars = ax.errorbar(x, observed, yerr=error, fmt="none", ecolor=color, elinewidth=1, capsize=3, alpha=0.55)
        bars[2][0].set_linestyle(style)
        handles += ax.plot(x, observed, color=color, linestyle=style, linewidth=1.8, marker=marker, markersize=7.5,
                           markerfacecolor=face, markeredgewidth=1.6, label=label, zorder=3)
        lows += [x.min(), (observed - error).min()]
        highs += [x.max(), (observed + error).max()]
    # Square axes on a .05 grid, with headroom above the data for the legend.
    low = max(0.0, np.floor((min(lows) - 0.005) * 20) / 20)
    high = min(1.0, np.ceil((max(highs) + 0.03) * 20) / 20)
    handles += ax.plot([low, high], [low, high], color=REFERENCE_GRAY, linewidth=1.6, linestyle=(0, (1, 1.5)),
                       label="Perfect Calibration", zorder=2)
    ax.set_xlim(low, high)
    ax.set_ylim(low, high)
    ax.set_aspect("equal")
    for axis in (ax.xaxis, ax.yaxis):
        if high - low <= 0.5:
            axis.set_major_locator(MultipleLocator(0.05))
        axis.set_major_formatter(FuncFormatter(lambda v, _: apa_number(v, 2)))
    ax.set_xlabel("Predicted Probability of Price Increase")
    ax.set_ylabel("Observed Proportion of Price Increases")
    ax.grid(True)
    ax.legend(handles=handles, loc="upper left", handlelength=2.8, borderaxespad=0.4)
    return fig


def _save(fig, path: Path) -> None:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=FIGURE_DPI, bbox_inches="tight", pad_inches=0.1,
                metadata={"Software": None})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(buffer.getvalue())
    tmp.replace(path)


def make_figures(res: dict, directory: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    plots = (plot_brier_comparison, plot_calibration, plot_cumulative_diff, plot_feature_effects)  # FIGURE_NAMES order
    with matplotlib.rc_context(APA_STYLE):
        for name, plot in zip(FIGURE_NAMES, plots, strict=True):
            fig = plot(res, plt)
            _save(fig, directory / name)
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
