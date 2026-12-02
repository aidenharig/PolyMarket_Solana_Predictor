"""Phase 3A/4A: financial-only control benchmark on the binance-regime 1h contracts (offline, deterministic).

Chronological 60/20/20 split; every fit/tuning decision uses Train (hyperparameters on Validation Brier only);
the Test split is scored exactly once. Writes `configs/benchmark_split.json`,
`data/processed/control_test_predictions.csv` and `reports/control_benchmark_report.md`.

Run from the repo root:  python -m src.models.train_financial_control
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.evaluation.metrics import brier_score, diebold_mariano_test, evaluate_predictions
from src.features.build_financial_features import FINANCIAL_FEATURE_COLS, KEY_COLS, OUT_PATH as FEATURES_PATH
from src.utils.polymarket import BANNED_FEATURE_COLS

ROOT = Path(__file__).resolve().parents[2]
SPLIT_PATH = ROOT / "configs" / "benchmark_split.json"
PRED_PATH = ROOT / "data" / "processed" / "control_test_predictions.csv"
REPORT_PATH = ROOT / "reports" / "control_benchmark_report.md"

RANDOM_SEED = 42
TRAIN_FRAC, VAL_FRAC = 0.60, 0.20
CALIB_TAIL_FRAC = 0.20  # chronological tail of Train used only to fit the Platt calibrator
LOGISTIC_C_GRID = (0.001, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0)
GBDT_GRID = {"max_depth": (2, 3), "learning_rate": (0.01, 0.03), "min_samples_leaf": (50, 100),
             "n_estimators": (50, 100, 200)}
MODELS = ("base_rate", "logistic_l2", "gbdt_raw", "gbdt_calibrated")
LEARNED = MODELS[1:]

assert set(FINANCIAL_FEATURE_COLS).isdisjoint(BANNED_FEATURE_COLS)


# ----------------------------------------------------------------------------------------------- backend
def _detect_backend() -> str:
    """'lightgbm' if it imports and fits (needs system libomp on macOS), else the sklearn HistGradientBoosting fallback."""
    try:
        import lightgbm as lgb
        lgb.LGBMClassifier(n_estimators=2, verbose=-1).fit(np.random.default_rng(0).normal(size=(40, 2)),
                                                           np.arange(40) % 2)
        return "lightgbm"
    except Exception:  # ImportError / OSError (missing libomp) / LightGBMError
        return "histgradientboosting"


def make_gbdt(backend: str, max_depth: int, learning_rate: float, min_samples_leaf: int, n_estimators: int):
    if backend == "lightgbm":
        from lightgbm import LGBMClassifier
        return LGBMClassifier(max_depth=max_depth, num_leaves=2 ** max_depth, learning_rate=learning_rate,
                              min_child_samples=min_samples_leaf, n_estimators=n_estimators, reg_lambda=1.0,
                              random_state=RANDOM_SEED, n_jobs=1, deterministic=True, force_row_wise=True,
                              verbose=-1)
    return HistGradientBoostingClassifier(max_depth=max_depth, learning_rate=learning_rate,
                                          min_samples_leaf=min_samples_leaf, max_iter=n_estimators,
                                          l2_regularization=1.0, early_stopping=False, random_state=RANDOM_SEED)


# ------------------------------------------------------------------------------------------------ splits
def check_features(feature_cols) -> list[str]:
    cols = list(feature_cols)
    bad = (set(cols) & BANNED_FEATURE_COLS) | (set(cols) & set(KEY_COLS))
    if bad:
        raise ValueError(f"banned / non-feature columns passed as model inputs: {sorted(bad)}")
    return cols


def split_chronological(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """binance rows only, ascending eventStartTime, 60/20/20 by index; the chainlink rows are returned separately."""
    d = df.sort_values("eventStartTime", kind="stable").reset_index(drop=True)
    bn = d[d["settlement_oracle"] == "binance"].reset_index(drop=True)
    cl = d[d["settlement_oracle"] == "chainlink_twap60"].reset_index(drop=True)
    if not bn["eventStartTime"].is_monotonic_increasing or bn["eventStartTime"].duplicated().any():
        raise ValueError("eventStartTime must be strictly ascending within the binance regime")
    n = len(bn)
    n_train, n_val = int(TRAIN_FRAC * n), int(VAL_FRAC * n)
    tr, va, te = bn.iloc[:n_train], bn.iloc[n_train:n_train + n_val], bn.iloc[n_train + n_val:]
    if min(len(tr), len(va), len(te)) == 0:
        raise ValueError("a split is empty")
    assert tr["eventStartTime"].max() < va["eventStartTime"].min()
    assert va["eventStartTime"].max() < te["eventStartTime"].min()
    return {"train": tr.reset_index(drop=True), "val": va.reset_index(drop=True), "test": te.reset_index(drop=True),
            "chainlink": cl}


# ------------------------------------------------------------------------------------------------ models
class ConstantModel:
    def __init__(self, p: float):
        self.p = float(p)

    def predict_proba1(self, X) -> np.ndarray:
        return np.full(len(X), self.p)


class SkModel:
    def __init__(self, est):
        self.est = est

    def predict_proba1(self, X) -> np.ndarray:
        return self.est.predict_proba(X)[:, 1]


class PlattModel:
    """GBDT head + 1-D logistic (Platt) calibrator on its logit."""

    def __init__(self, gbdt, platt):
        self.gbdt, self.platt = gbdt, platt

    def predict_proba1(self, X) -> np.ndarray:
        return self.platt.predict_proba(_logit(self.gbdt.predict_proba(X)[:, 1]))[:, 1]


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def fit_candidates(train, val, feature_cols, backend, c_grid=LOGISTIC_C_GRID, gbdt_grid=GBDT_GRID):
    """Fit all candidates on Train; choose hyperparameters by Validation Brier only. Returns (models, info)."""
    Xtr, ytr = train[feature_cols].to_numpy(float), train["outcome_up"].to_numpy(int)
    Xva, yva = val[feature_cols].to_numpy(float), val["outcome_up"].to_numpy(int)
    info: dict = {"backend": backend}
    models = {"base_rate": ConstantModel(ytr.mean())}

    best = None
    for C in c_grid:
        est = Pipeline([("scale", StandardScaler()),
                        ("lr", LogisticRegression(C=C, solver="lbfgs", max_iter=1000,  # L2 is the default; explicit penalty= is deprecated
                                                  random_state=RANDOM_SEED))]).fit(Xtr, ytr)
        b = brier_score(yva, est.predict_proba(Xva)[:, 1])
        if best is None or b < best[0]:
            best = (b, C, est)
    models["logistic_l2"] = SkModel(best[2])
    info["logistic_C"] = best[1]

    keys = list(gbdt_grid)
    best = None
    for combo in itertools.product(*(gbdt_grid[k] for k in keys)):
        params = dict(zip(keys, combo))
        est = make_gbdt(backend, **params).fit(Xtr, ytr)
        b = brier_score(yva, est.predict_proba(Xva)[:, 1])
        if best is None or b < best[0]:
            best = (b, params, est)
    models["gbdt_raw"] = SkModel(best[2])
    info["gbdt_params"] = best[1]

    # Platt: GBDT (best params) fit on the first 80% of Train, calibrator fit on the chronological Train tail.
    cut = int((1 - CALIB_TAIL_FRAC) * len(train))
    head = make_gbdt(backend, **best[1]).fit(Xtr[:cut], ytr[:cut])
    platt = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000, random_state=RANDOM_SEED)
    platt.fit(_logit(head.predict_proba(Xtr[cut:])[:, 1]), ytr[cut:])
    models["gbdt_calibrated"] = PlattModel(head, platt)
    return models, info


def predict_all(models, df, feature_cols) -> dict[str, np.ndarray]:
    X = df[feature_cols].to_numpy(float)
    return {name: m.predict_proba1(X) for name, m in models.items()}


def top_features(models, info, val, feature_cols, k=10):
    lr = models["logistic_l2"].est.named_steps["lr"]
    coef = pd.Series(lr.coef_[0], index=feature_cols)
    logit = coef.reindex(coef.abs().sort_values(ascending=False, kind="stable").index).head(k)
    est = models["gbdt_raw"].est
    if info["backend"] == "lightgbm":
        imp = pd.Series(est.booster_.feature_importance("gain"), index=feature_cols)
        label = "gain"
    else:  # HistGradientBoosting exposes no importances: permutation importance on Validation (Brier increase)
        r = permutation_importance(est, val[feature_cols].to_numpy(float), val["outcome_up"].to_numpy(int),
                                   scoring="neg_brier_score", n_repeats=5, random_state=RANDOM_SEED, n_jobs=1)
        imp = pd.Series(r.importances_mean, index=feature_cols)
        label = "validation permutation importance (Brier increase)"
    gb = imp.reindex(imp.sort_values(ascending=False, kind="stable").index).head(k)
    return logit, gb, label


# ------------------------------------------------------------------------------------------------ pipeline
def run_benchmark(df: pd.DataFrame, feature_cols=FINANCIAL_FEATURE_COLS, backend: str | None = None,
                  c_grid=LOGISTIC_C_GRID, gbdt_grid=GBDT_GRID) -> dict:
    feature_cols = check_features(feature_cols)
    backend = backend or _detect_backend()
    sp = split_chronological(df)
    train, val, test, cl = sp["train"], sp["val"], sp["test"], sp["chainlink"]
    models, info = fit_candidates(train, val, feature_cols, backend, c_grid, gbdt_grid)
    ref = float(train["outcome_up"].mean())

    preds = {"val": predict_all(models, val, feature_cols), "test": predict_all(models, test, feature_cols)}
    if len(cl):
        preds["chainlink"] = predict_all(models, cl, feature_cols)
    val_metrics = {m: evaluate_predictions(val["outcome_up"], preds["val"][m], ref) for m in MODELS}
    test_metrics = {m: evaluate_predictions(test["outcome_up"], preds["test"][m], ref) for m in MODELS}
    test_dm = {m: diebold_mariano_test(test["outcome_up"], preds["test"][m], preds["test"]["base_rate"])
               for m in LEARNED}

    # Selection uses Validation Brier only; strict '<' keeps the earlier (simpler) model on ties.
    winner = min(MODELS, key=lambda m: (val_metrics[m]["brier"], MODELS.index(m)))
    best_learned = min(LEARNED, key=lambda m: (val_metrics[m]["brier"], LEARNED.index(m)))

    cl_metrics, cl_dm = {}, {}
    if len(cl):
        cl_ref = {"best_learned": best_learned, "base_rate": "base_rate"}
        cl_metrics = {lbl: evaluate_predictions(cl["outcome_up"], preds["chainlink"][m], ref)
                      for lbl, m in cl_ref.items()}
        cl_dm = diebold_mariano_test(cl["outcome_up"], preds["chainlink"][best_learned], preds["chainlink"]["base_rate"])

    logit_top, gb_top, gb_label = top_features(models, info, val, feature_cols)
    return {"splits": sp, "models": models, "info": info, "ref": ref, "feature_cols": feature_cols,
            "preds": preds, "val_metrics": val_metrics, "test_metrics": test_metrics, "test_dm": test_dm,
            "winner": winner, "best_learned": best_learned, "cl_metrics": cl_metrics, "cl_dm": cl_dm,
            "top_logit": logit_top, "top_gbdt": gb_top, "gbdt_importance_label": gb_label}


def prediction_table(res: dict) -> pd.DataFrame:
    test = res["splits"]["test"]
    out = test[KEY_COLS].copy()
    for m in MODELS:
        out[f"p_{m}"] = res["preds"]["test"][m]
    out["p_control"] = res["preds"]["test"][res["winner"]]
    return out


def split_config(res: dict) -> dict:
    sp = res["splits"]
    ts = lambda s: s.isoformat()
    cfg = {"random_seed": RANDOM_SEED, "feature_count": len(res["feature_cols"]),
           "train_up_rate": res["ref"], "winning_control_model": res["winner"],
           "best_learned_model": res["best_learned"], "gbdt_backend": res["info"]["backend"],
           "logistic_C": res["info"]["logistic_C"], "gbdt_params": res["info"]["gbdt_params"],
           "split_fractions": {"train": TRAIN_FRAC, "val": VAL_FRAC, "test": 1 - TRAIN_FRAC - VAL_FRAC},
           "splits": {}}
    for name in ("train", "val", "test", "chainlink"):
        d = sp[name]
        cfg["splits"][name] = {
            "rows": int(len(d)),
            "eventStartTime_start": ts(d["eventStartTime"].min()) if len(d) else None,
            "eventStartTime_end": ts(d["eventStartTime"].max()) if len(d) else None,
            "up_rate": float(d["outcome_up"].mean()) if len(d) else None}
    return cfg


def _fmt(x, nd=4):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


def _metric_table(metrics: dict, dm: dict | None = None) -> list[str]:
    head = "| model | Brier | BSS | LogLoss | ROC-AUC | Acc@0.5 | ECE | mean p |"
    sep = "|---|---:|---:|---:|---:|---:|---:|---:|"
    if dm is not None:
        head += " DM stat vs base_rate | DM p (2-sided) |"
        sep += "---:|---:|"
    rows = [head, sep]
    for name, m in metrics.items():
        r = (f"| {name} | {_fmt(m['brier'], 5)} | {_fmt(m['bss'], 5)} | {_fmt(m['log_loss'])} | {_fmt(m['roc_auc'])} | "
             f"{_fmt(m['accuracy'])} | {_fmt(m['ece'])} | {_fmt(m['mean_pred'])} |")
        if dm is not None:
            d = dm.get(name)
            r += f" {_fmt(d['dm_stat'], 3)} | {_fmt(d['p_value_two_sided'], 4)} |" if d else " - | - |"
        rows.append(r)
    return rows


def render_report(res: dict) -> str:
    sp, ref, info = res["splits"], res["ref"], res["info"]
    L = ["# Financial Control Benchmark (Phase 3A/4A)", ""]
    L += [f"- GBDT backend: **{info['backend']}**" + (" (LightGBM unavailable at runtime, e.g. missing system `libomp`; "
          "fell back to `sklearn.ensemble.HistGradientBoostingClassifier`)" if info["backend"] != "lightgbm" else ""),
          f"- Random seed: {RANDOM_SEED}; features: {len(res['feature_cols'])} (`FINANCIAL_FEATURE_COLS`)",
          f"- Train Up-rate (reference probability for BSS): {_fmt(ref, 5)}",
          f"- Selected hyperparameters: logistic C={info['logistic_C']}; GBDT {info['gbdt_params']}",
          f"- **Winning control model (lowest Validation Brier): `{res['winner']}`**; best learned model: "
          f"`{res['best_learned']}`" + ("  \n  **`base_rate` won Validation: no learned model beats the constant "
          "predictor on Validation.**" if res["winner"] == "base_rate" else ""), "",
          "## Splits", "", "| split | rows | eventStartTime start | eventStartTime end | Up-rate |", "|---|---:|---|---|---:|"]
    for name, label in (("train", "Train (binance)"), ("val", "Validation (binance)"), ("test", "Test (binance)"),
                        ("chainlink", "Chainlink diagnostic (chainlink_twap60)")):
        d = sp[name]
        if len(d):
            L.append(f"| {label} | {len(d):,} | {d['eventStartTime'].min()} | {d['eventStartTime'].max()} | "
                     f"{_fmt(float(d['outcome_up'].mean()))} |")
    L += ["", "## Validation metrics (binance; used for model selection)", ""]
    L += _metric_table(res["val_metrics"])
    L += ["", "## Test metrics (binance; scored once)", "",
          "DM: model A = candidate, model B = `base_rate`, Brier loss, Newey-West (Bartlett, lag 4); negative = candidate better.", ""]
    L += _metric_table(res["test_metrics"], res["test_dm"])
    L += ["", "## Top 10 features", "", "### Logistic regression (standardized coefficients)", "",
          "| feature | coef |", "|---|---:|"]
    L += [f"| {k} | {_fmt(float(v), 5)} |" for k, v in res["top_logit"].items()]
    L += ["", f"### GBDT ({res['gbdt_importance_label']})", "", "| feature | importance |", "|---|---:|"]
    L += [f"| {k} | {_fmt(float(v), 6)} |" for k, v in res["top_gbdt"].items()]
    if res["cl_metrics"]:
        lab = res["best_learned"]
        L += ["", "## Regime-shift diagnostic: chainlink_twap60 (post-hoc, not pooled with binance)", "",
              f"`best_learned` = `{lab}` (trained on binance Train only). BSS reference = binance Train Up-rate. "
              "DM compares best learned vs `base_rate` on these rows.", ""]
        cl_table = _metric_table(res["cl_metrics"], {"best_learned": res["cl_dm"]})
        L += cl_table
        bl, br = res["cl_metrics"]["best_learned"], res["cl_metrics"]["base_rate"]
        L += ["", f"Interpretation: on the {bl['n']} chainlink rows the best learned model has Brier {_fmt(bl['brier'], 5)} "
              f"vs {_fmt(br['brier'], 5)} for `base_rate` (DM p={_fmt(res['cl_dm']['p_value_two_sided'], 3)}). "
              "With so few rows and a different settlement oracle, treat this as a sanity check on regime shift, not as "
              "evidence of skill; the binance-regime Test table above is the locked control."]
    return "\n".join(L) + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def main() -> int:
    df = pd.read_csv(FEATURES_PATH, parse_dates=["eventStartTime"])
    res = run_benchmark(df)
    preds = prediction_table(res)
    assert preds[[c for c in preds.columns if c.startswith("p_")]].apply(np.isfinite).all().all()
    cfg_text = json.dumps(split_config(res), indent=2, sort_keys=True) + "\n"
    _write_atomic(PRED_PATH, preds.to_csv(index=False))
    _write_atomic(SPLIT_PATH, cfg_text)
    report = render_report(res)
    _write_atomic(REPORT_PATH, report)
    print(report)
    print(f"wrote {SPLIT_PATH.relative_to(ROOT)}, {PRED_PATH.relative_to(ROOT)}, {REPORT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
