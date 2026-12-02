"""Phase 2A feature table: synthetic anti-leakage/stability tests and data-backed checks on the real CSV."""
import numpy as np
import pandas as pd
import pytest

from src.features.build_financial_features import (EXPECTED_REGIMES, EXPECTED_ROWS, FINANCIAL_FEATURE_COLS, KEY_COLS,
                                                   OUT_PATH, BASELINE_PATH, build_financial_feature_table,
                                                   compute_ohlcv_features)
from src.utils.polymarket import BANNED_FEATURE_COLS

N_HOURS = 250
T = 220  # index of the candle that closes at the contract's eventStartTime


def _ohlcv(n=N_HOURS, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    open_ = np.concatenate([[100.0], close[:-1]]) * np.exp(rng.normal(0, 0.002, n))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.005, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.005, n))
    t0 = pd.Timestamp("2026-01-01T00:00:00Z")
    close_time = t0 + pd.to_timedelta(np.arange(1, n + 1), unit="h")
    return pd.DataFrame({"open_time": close_time - pd.Timedelta(hours=1), "close_time": close_time, "open": open_,
                         "high": high, "low": low, "close": close, "volume": rng.uniform(100, 1000, n)})


def _baseline(ohlcv, idxs):
    rows = ohlcv.iloc[idxs]
    return pd.DataFrame({
        "event_id": range(len(idxs)), "market_id": range(100, 100 + len(idxs)),
        "eventStartTime": rows["close_time"].to_numpy(), "settlement_oracle": "binance",
        "outcome_up": [i % 2 for i in range(len(idxs))], "audit_lifetime_market_volume": 1.0,
        "endDate": rows["close_time"].to_numpy() + pd.Timedelta(hours=1),
        "prev_close": rows["close"].to_numpy(), "time_gap_seconds": 0,
        "prev_candle_close_time": rows["close_time"].to_numpy(),
    })


@pytest.mark.synthetic
def test_future_perturbation_does_not_change_features_at_T():
    a = _ohlcv()
    b = a.copy()
    fut = b.index > T
    b.loc[fut, ["open", "high", "low", "close"]] *= 10
    b.loc[fut, "volume"] *= 10
    fa, fb = compute_ohlcv_features(a), compute_ohlcv_features(b)
    cols = [c for c in fa.columns if c != "candle_close_time"]
    assert fa.loc[:T, cols].equals(fb.loc[:T, cols])  # bit-for-bit, every candle up to T
    assert not fa.loc[T + 1:, cols].equals(fb.loc[T + 1:, cols])  # sanity: the perturbation does bite later

    ta = build_financial_feature_table(a, _baseline(a, [T]))
    tb = build_financial_feature_table(b, _baseline(b, [T]))
    assert ta[list(FINANCIAL_FEATURE_COLS)].equals(tb[list(FINANCIAL_FEATURE_COLS)])


@pytest.mark.synthetic
def test_banned_columns_excluded():
    assert set(FINANCIAL_FEATURE_COLS).isdisjoint(BANNED_FEATURE_COLS)
    assert all(c.startswith("fin_") for c in FINANCIAL_FEATURE_COLS)
    a = _ohlcv()
    out = build_financial_feature_table(a, _baseline(a, [T, T + 1]))
    assert list(out.columns) == [*KEY_COLS, *FINANCIAL_FEATURE_COLS]
    assert (BANNED_FEATURE_COLS & set(out.columns)) == {"outcome_up"}
    assert "outcome_up" not in FINANCIAL_FEATURE_COLS


@pytest.mark.synthetic
def test_flat_candles_and_zero_volume_are_finite():
    a = _ohlcv()
    a[["open", "high", "low", "close"]] = 123.45
    a["volume"] = 0.0
    out = build_financial_feature_table(a, _baseline(a, [T, T + 5]))
    vals = out[list(FINANCIAL_FEATURE_COLS)].to_numpy(dtype=float)
    assert np.isfinite(vals).all()
    assert (out["fin_rsi_14h"] == 50.0).all()
    assert (out["fin_vol_zscore_24h"] == 0.0).all()


@pytest.mark.synthetic
def test_deterministic():
    a = _ohlcv()
    bl = _baseline(a, [200, 210, T])
    pd.testing.assert_frame_equal(build_financial_feature_table(a, bl), build_financial_feature_table(a.copy(), bl.copy()))


@pytest.mark.synthetic
def test_known_values_and_bounds():
    a = _ohlcv()
    f = compute_ohlcv_features(a)
    c = a["close"]
    assert f["fin_ret_3h"].iloc[T] == pytest.approx(np.log(c[T] / c[T - 3]))
    r = np.log(c).diff()
    assert f["fin_vol_24h"].iloc[T] == pytest.approx(r.iloc[T - 23:T + 1].std(ddof=1))
    assert f["fin_dist_sma_24h"].iloc[T] == pytest.approx(c[T] / c[T - 23:T + 1].mean() - 1)
    assert 0 <= f["fin_rsi_14h"].iloc[T] <= 100
    assert f["fin_ret_168h"].iloc[:168].isna().all() and f["fin_ret_168h"].iloc[168:].notna().all()


@pytest.mark.synthetic
def test_join_fails_on_misaligned_baseline():
    a = _ohlcv()
    bl = _baseline(a, [T])
    bl["prev_close"] += 1.0
    with pytest.raises(ValueError, match="prev_close"):
        build_financial_feature_table(a, bl)
    bl = _baseline(a, [T])
    bl["eventStartTime"] += pd.Timedelta(minutes=30)  # mid-candle: gap != 0
    with pytest.raises(ValueError, match="gap"):
        build_financial_feature_table(a, bl)
    with pytest.raises(ValueError, match="NaN"):  # not enough lookback
        build_financial_feature_table(a, _baseline(a, [50]))


@pytest.mark.synthetic
def test_gappy_ohlcv_rejected():
    a = _ohlcv().drop(index=100).reset_index(drop=True)
    with pytest.raises(ValueError, match="gap-free"):
        compute_ohlcv_features(a)


# ---------------------------------------------------------------- real data
@pytest.fixture(scope="module")
def real():
    if not OUT_PATH.exists() or not BASELINE_PATH.exists():
        pytest.skip(f"{OUT_PATH} missing; run `python -m src.features.build_financial_features`")
    return (pd.read_csv(OUT_PATH, parse_dates=["eventStartTime"]),
            pd.read_csv(BASELINE_PATH, parse_dates=["eventStartTime"]))


@pytest.mark.data
def test_real_counts_and_regimes(real):
    df, _ = real
    assert len(df) == EXPECTED_ROWS == 8738
    assert df["settlement_oracle"].value_counts().to_dict() == EXPECTED_REGIMES == {"binance": 8408,
                                                                                    "chainlink_twap60": 330}


@pytest.mark.data
def test_real_no_nan_or_inf(real):
    df, _ = real
    assert not df.isna().any().any()
    assert np.isfinite(df[list(FINANCIAL_FEATURE_COLS)].to_numpy(dtype=float)).all()


@pytest.mark.data
def test_real_order_and_one_to_one_with_baseline(real):
    df, base = real
    assert df["eventStartTime"].is_monotonic_increasing and df["eventStartTime"].is_unique
    for k in ("event_id", "market_id", "eventStartTime", "settlement_oracle", "outcome_up"):
        assert df[k].tolist() == base[k].tolist()
    assert df["market_id"].is_unique


@pytest.mark.data
def test_real_banned_columns_absent(real):
    df, _ = real
    assert "audit_lifetime_market_volume" not in df.columns and "endDate" not in df.columns
    assert (BANNED_FEATURE_COLS & set(df.columns)) == {"outcome_up"}
    assert list(df.columns) == [*KEY_COLS, *FINANCIAL_FEATURE_COLS]


@pytest.mark.data
def test_real_sanity_bounds(real):
    df, _ = real
    assert df["fin_rsi_14h"].between(0, 100).all()
    assert df["fin_prev_body_ratio"].between(-1, 1).all()
    for c in ("fin_prev_upper_wick_ratio", "fin_prev_lower_wick_ratio", "fin_up_frac_6h", "fin_up_frac_24h"):
        assert df[c].between(0, 1).all(), c
    for c in ("fin_hour_sin", "fin_hour_cos", "fin_dow_sin", "fin_dow_cos"):
        assert df[c].between(-1, 1).all(), c
    for c in ("fin_vol_6h", "fin_vol_24h", "fin_vol_168h", "fin_parkinson_vol_24h", "fin_prev_range_pct",
              "fin_vol_ratio_1h_24h", "fin_volume_ratio_6h_168h"):
        assert (df[c] >= 0).all(), c
