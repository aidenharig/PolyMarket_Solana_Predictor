"""Phase 2A: leak-free lagged OHLCV feature table aligned to each contract's eventStartTime (offline).

Reads only `data/processed/sol_ohlcv_1h.csv` and `data/processed/sol_polymarket_1h_baseline.csv`, computes causal
rolling features per closed candle, joins each contract (backward `merge_asof`) to the candle whose
`close_time == eventStartTime`, and writes `data/processed/sol_1h_financial_features.csv` only if every
validation passes. No network, no new dependencies.

Run from the repo root:  python -m src.features.build_financial_features
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.polymarket import BANNED_FEATURE_COLS

ROOT = Path(__file__).resolve().parents[2]
PROC_DIR = ROOT / "data" / "processed"
OHLCV_PATH = PROC_DIR / "sol_ohlcv_1h.csv"
BASELINE_PATH = PROC_DIR / "sol_polymarket_1h_baseline.csv"
OUT_PATH = PROC_DIR / "sol_1h_financial_features.csv"

EPS = 1e-12
RSI_PERIOD = 14
MAX_LOOKBACK_H = 168
RET_HORIZONS = (1, 3, 6, 12, 24, 72, 168)

KEY_COLS = ["event_id", "market_id", "eventStartTime", "settlement_oracle", "outcome_up"]

# NOTE: the task spec names two different features `fin_vol_ratio_6h_168h` (volatility ratio and volume ratio).
# The volatility one keeps that name; the volume one is `fin_volume_ratio_6h_168h`. `fin_vol_*` = volatility
# (except `fin_vol_zscore_24h` / `fin_vol_ratio_1h_24h`, which are volume-based, as specified).
OHLCV_FEATURE_COLS = (
    *(f"fin_ret_{k}h" for k in RET_HORIZONS),
    "fin_prev_body_ratio", "fin_prev_range_pct", "fin_prev_upper_wick_ratio", "fin_prev_lower_wick_ratio",
    "fin_vol_6h", "fin_vol_24h", "fin_vol_168h", "fin_vol_ratio_6h_168h", "fin_parkinson_vol_24h",
    "fin_dist_sma_24h", "fin_dist_sma_168h", "fin_rsi_14h", "fin_up_frac_6h", "fin_up_frac_24h",
    "fin_vol_zscore_24h", "fin_vol_ratio_1h_24h", "fin_volume_ratio_6h_168h", "fin_signed_vol_pressure_1h",
)
TIME_FEATURE_COLS = ("fin_hour_sin", "fin_hour_cos", "fin_dow_sin", "fin_dow_cos")
FINANCIAL_FEATURE_COLS = (*OHLCV_FEATURE_COLS, *TIME_FEATURE_COLS)

assert set(FINANCIAL_FEATURE_COLS).isdisjoint(BANNED_FEATURE_COLS)
assert len(set(FINANCIAL_FEATURE_COLS)) == len(FINANCIAL_FEATURE_COLS)

# Locked Phase 1A counts (checked only by the CLI, not by the pure functions).
EXPECTED_ROWS = 8738
EXPECTED_REGIMES = {"binance": 8408, "chainlink_twap60": 330}


def _utc_ns(s: pd.Series) -> pd.Series:
    """tz-aware UTC, nanosecond resolution (merge_asof needs identical dtypes on both sides)."""
    return pd.to_datetime(s, utc=True).astype("datetime64[ns, UTC]")


def compute_ohlcv_features(ohlcv_df: pd.DataFrame) -> pd.DataFrame:
    """Causal per-candle features. Row i uses only candles <= i (closed candles ordered by close_time).

    Returns `candle_close_time`, `close` (kept for the join sanity check) and `OHLCV_FEATURE_COLS`.
    Early rows without a full lookback are NaN (callers must drop/avoid them; the table builder asserts none remain).
    """
    df = ohlcv_df.copy()
    df["close_time"] = _utc_ns(df["close_time"])
    df = df.sort_values("close_time", kind="stable").reset_index(drop=True)
    gaps = df["close_time"].diff().dropna()
    if df["close_time"].duplicated().any() or not (gaps == pd.Timedelta(hours=1)).all():
        raise ValueError("ohlcv must be a gap-free, duplicate-free hourly ledger (row-count windows assume it)")

    o, h, l, c, v = (df[k].astype(float) for k in ("open", "high", "low", "close", "volume"))
    out = pd.DataFrame({"candle_close_time": df["close_time"], "close": c})

    logc = np.log(c)
    for k in RET_HORIZONS:
        out[f"fin_ret_{k}h"] = logc - logc.shift(k)
    ret1 = out["fin_ret_1h"]

    rng = h - l
    out["fin_prev_body_ratio"] = (c - o) / (rng + EPS)
    out["fin_prev_range_pct"] = rng / (o + EPS)
    out["fin_prev_upper_wick_ratio"] = (h - np.maximum(o, c)) / (rng + EPS)
    out["fin_prev_lower_wick_ratio"] = (np.minimum(o, c) - l) / (rng + EPS)

    for w in (6, 24, 168):
        out[f"fin_vol_{w}h"] = ret1.rolling(w, min_periods=w).std(ddof=1)
    out["fin_vol_ratio_6h_168h"] = out["fin_vol_6h"] / (out["fin_vol_168h"] + EPS)
    hl2 = np.log(h / l) ** 2
    out["fin_parkinson_vol_24h"] = np.sqrt(hl2.rolling(24, min_periods=24).mean() / (4.0 * np.log(2.0)))

    for w in (24, 168):
        sma = c.rolling(w, min_periods=w).mean()
        out[f"fin_dist_sma_{w}h"] = (c - sma) / (sma + EPS)

    # Wilder RSI = 100 * avg_gain / (avg_gain + avg_loss); a window with no movement at all is neutral (50).
    delta = c.diff()
    alpha = 1.0 / RSI_PERIOD
    avg_gain = delta.clip(lower=0.0).where(delta.notna()).ewm(alpha=alpha, adjust=False, min_periods=RSI_PERIOD).mean()
    avg_loss = (-delta).clip(lower=0.0).where(delta.notna()).ewm(alpha=alpha, adjust=False, min_periods=RSI_PERIOD).mean()
    tot = avg_gain + avg_loss
    rsi = 100.0 * avg_gain / tot.where(tot > 0.0)
    out["fin_rsi_14h"] = rsi.where(tot != 0.0, 50.0).where(tot.notna())

    up = (c >= o).astype(float)
    for w in (6, 24):
        out[f"fin_up_frac_{w}h"] = up.rolling(w, min_periods=w).mean()

    lv = np.log1p(v)
    mu, sd = lv.rolling(24, min_periods=24).mean(), lv.rolling(24, min_periods=24).std(ddof=1)
    z = (lv - mu) / sd.where(sd > EPS)
    out["fin_vol_zscore_24h"] = z.where(~(sd <= EPS), 0.0)  # constant-volume window -> 0, not 0/0
    out["fin_vol_ratio_1h_24h"] = v / (v.rolling(24, min_periods=24).mean() + EPS)
    out["fin_volume_ratio_6h_168h"] = v.rolling(6, min_periods=6).mean() / (v.rolling(168, min_periods=168).mean() + EPS)
    out["fin_signed_vol_pressure_1h"] = np.sign(ret1) * out["fin_vol_ratio_1h_24h"]

    return out[["candle_close_time", "close", *OHLCV_FEATURE_COLS]]


def time_features(ts: pd.Series) -> pd.DataFrame:
    """Cyclical hour-of-day / day-of-week encodings of a UTC timestamp (known at decision time)."""
    ts = _utc_ns(ts)
    hour = ts.dt.hour + ts.dt.minute / 60.0
    dow = ts.dt.day_of_week + hour / 24.0
    return pd.DataFrame({
        "fin_hour_sin": np.sin(2 * np.pi * hour / 24.0), "fin_hour_cos": np.cos(2 * np.pi * hour / 24.0),
        "fin_dow_sin": np.sin(2 * np.pi * dow / 7.0), "fin_dow_cos": np.cos(2 * np.pi * dow / 7.0),
    })


def build_financial_feature_table(ohlcv_df: pd.DataFrame, baseline_df: pd.DataFrame) -> pd.DataFrame:
    """Join candle features to contracts at `eventStartTime`; raises ValueError on any violation."""
    base = baseline_df.copy()
    base["eventStartTime"] = _utc_ns(base["eventStartTime"])
    if not base["eventStartTime"].is_monotonic_increasing or base["eventStartTime"].duplicated().any():
        raise ValueError("baseline eventStartTime must be strictly ascending (sorted, unique)")

    feats = compute_ohlcv_features(ohlcv_df)
    left = base[[*KEY_COLS, "prev_close", "time_gap_seconds", "prev_candle_close_time"]].copy()
    left["prev_candle_close_time"] = _utc_ns(left["prev_candle_close_time"])
    m = pd.merge_asof(left, feats, left_on="eventStartTime", right_on="candle_close_time", direction="backward")

    problems = []
    if m["candle_close_time"].isna().any():
        problems.append("contracts with no candle at or before eventStartTime")
    else:
        if not (m["candle_close_time"] <= m["eventStartTime"]).all():
            problems.append("matched candle closes after eventStartTime (look-ahead)")
        if not (m["eventStartTime"] - m["candle_close_time"] == pd.Timedelta(0)).all():
            problems.append("time gap between eventStartTime and matched candle close is not 0 on every row")
        if not (m["candle_close_time"] == m["prev_candle_close_time"]).all():
            problems.append("matched candle differs from baseline prev_candle_close_time")
        if not ((m["close"] - m["prev_close"]).abs() <= 1e-9).all():
            problems.append("matched candle close != baseline prev_close (tol 1e-9)")
    if not (m["time_gap_seconds"] == 0).all():
        problems.append("baseline time_gap_seconds != 0 on some rows")

    out = pd.concat([m[KEY_COLS].reset_index(drop=True), time_features(m["eventStartTime"])], axis=1)
    out = pd.concat([out, m[list(OHLCV_FEATURE_COLS)].reset_index(drop=True)], axis=1)
    out = out[[*KEY_COLS, *FINANCIAL_FEATURE_COLS]]

    fm = out[list(FINANCIAL_FEATURE_COLS)].to_numpy(dtype=float)
    if np.isnan(fm).any():
        problems.append(f"{int(np.isnan(fm).sum())} NaN feature values (insufficient lookback)")
    if np.isinf(fm).any():
        problems.append(f"{int(np.isinf(fm).sum())} infinite feature values")
    if len(out) != len(base):
        problems.append("row count changed in join")
    if BANNED_FEATURE_COLS - {"outcome_up"} & set(out.columns):
        problems.append("banned column present in output")
    if problems:
        raise ValueError("financial feature table validation failed: " + "; ".join(problems))
    return out


def _write_csv_atomic(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(path)


def main() -> int:
    ohlcv = pd.read_csv(OHLCV_PATH)
    baseline = pd.read_csv(BASELINE_PATH)
    table = build_financial_feature_table(ohlcv, baseline)

    counts = table["settlement_oracle"].value_counts().to_dict()
    if len(table) != EXPECTED_ROWS or counts != EXPECTED_REGIMES:
        raise ValueError(f"locked counts violated: rows={len(table)} (want {EXPECTED_ROWS}), regimes={counts} "
                         f"(want {EXPECTED_REGIMES})")
    _write_csv_atomic(table, OUT_PATH)

    fm = table[list(FINANCIAL_FEATURE_COLS)].to_numpy(dtype=float)
    print(f"rows: {len(table):,}  " + "  ".join(f"{k}={v:,}" for k, v in sorted(counts.items())))
    print(f"features: {len(FINANCIAL_FEATURE_COLS)}  NaN: {int(np.isnan(fm).sum())}  Inf: {int(np.isinf(fm).sum())}")
    print(f"eventStartTime: {table['eventStartTime'].min()} -> {table['eventStartTime'].max()}")
    print(f"join: time_gap == 0 and close == prev_close on all {len(table):,} rows")
    print(f"wrote {OUT_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
