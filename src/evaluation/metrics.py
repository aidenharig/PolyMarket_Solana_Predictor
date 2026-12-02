"""Probabilistic-forecast metrics shared by the financial control (Phase 3A) and the later Alpha model (Phase 4)."""
from __future__ import annotations

import math

import numpy as np
from scipy import stats
from sklearn.metrics import accuracy_score, log_loss, roc_auc_score

LOG_CLIP = 1e-15


def _check(y_true, p_pred) -> tuple[np.ndarray, np.ndarray]:
    y = np.asarray(y_true, dtype=float)
    p = np.asarray(p_pred, dtype=float)
    if y.shape != p.shape or y.ndim != 1 or y.size == 0:
        raise ValueError("y_true and p_pred must be non-empty 1-D arrays of equal length")
    if not np.isfinite(p).all() or p.min() < 0.0 or p.max() > 1.0:
        raise ValueError("p_pred must be finite and within [0, 1]")
    if not np.isin(y, (0.0, 1.0)).all():
        raise ValueError("y_true must be in {0, 1}")
    return y, p


def brier_score(y_true, p_pred) -> float:
    y, p = _check(y_true, p_pred)
    return float(np.mean((p - y) ** 2))


def brier_skill_score(y_true, p_pred, ref_prob: float) -> float:
    """1 - BS(model) / BS(constant ref_prob). `ref_prob` must be the empirical Up-rate on Train, never Test."""
    y, p = _check(y_true, p_pred)
    ref = float(ref_prob)
    if not 0.0 <= ref <= 1.0:
        raise ValueError("ref_prob must be within [0, 1]")
    bs_ref = brier_score(y, np.full_like(y, ref))
    if bs_ref == 0.0:
        raise ValueError("reference Brier score is 0 (degenerate reference)")
    return float(1.0 - brier_score(y, p) / bs_ref)


def expected_calibration_error(y_true, p_pred, n_bins: int = 10) -> float:
    """Weighted mean |observed rate - mean predicted| over equal-width probability bins (p == 1 joins the last bin)."""
    y, p = _check(y_true, p_pred)
    idx = np.minimum((p * n_bins).astype(int), n_bins - 1)
    ece = 0.0
    for b in range(n_bins):
        m = idx == b
        if m.any():
            ece += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(ece)


def _loss(y: np.ndarray, p: np.ndarray, loss: str) -> np.ndarray:
    if loss == "brier":
        return (p - y) ** 2
    if loss == "log":
        pc = np.clip(p, LOG_CLIP, 1 - LOG_CLIP)
        return -(y * np.log(pc) + (1 - y) * np.log(1 - pc))
    raise ValueError(f"unknown loss {loss!r}")


def diebold_mariano_test(y_true, p_model_a, p_model_b, loss: str = "brier", max_lag: int = 4) -> dict:
    """DM test on d_t = L(y_t, p_a,t) - L(y_t, p_b,t); mean_diff < 0 means model A has the lower loss.

    Variance of the mean is the Newey-West (Bartlett, `max_lag`) long-run variance / n; the statistic is compared with a
    standard normal. A zero-variance differential gives dm_stat 0 / p 1 when mean_diff is 0, else +-inf / p 0.
    """
    y, pa = _check(y_true, p_model_a)
    _, pb = _check(y_true, p_model_b)
    d = _loss(y, pa, loss) - _loss(y, pb, loss)
    n = d.size
    mean = float(d.mean())
    dc = d - mean
    lags = min(max_lag, n - 1)
    lrv = float(dc @ dc) / n
    for k in range(1, lags + 1):
        lrv += 2.0 * (1.0 - k / (lags + 1.0)) * float(dc[k:] @ dc[:-k]) / n
    var_mean = lrv / n
    if not var_mean > 1e-30:
        stat = 0.0 if abs(mean) < 1e-15 else math.copysign(math.inf, mean)
    else:
        stat = mean / math.sqrt(var_mean)
    p_val = 1.0 if stat == 0.0 else float(2.0 * stats.norm.sf(abs(stat)))
    return {"mean_diff": mean, "dm_stat": float(stat), "p_value_two_sided": p_val, "n": int(n)}


def evaluate_predictions(y_true, p_pred, ref_prob: float) -> dict:
    y, p = _check(y_true, p_pred)
    both = len(np.unique(y)) == 2
    return {
        "brier": brier_score(y, p),
        "bss": brier_skill_score(y, p, ref_prob),
        "log_loss": float(log_loss(y, np.clip(p, LOG_CLIP, 1 - LOG_CLIP), labels=[0, 1])),
        "roc_auc": float(roc_auc_score(y, p)) if both and np.ptp(p) > 0 else float("nan"),
        "accuracy": float(accuracy_score(y, (p >= 0.5).astype(int))),
        "ece": expected_calibration_error(y, p),
        "mean_pred": float(p.mean()),
        "n": int(y.size),
    }
