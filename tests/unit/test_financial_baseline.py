"""Data-backed checks on the real processed CSVs (run Stage 2 first). Skipped when data/ is absent."""
import json

import pandas as pd
import pytest

from src.features.build_financial_baseline import (BASELINE_COLS, BINANCE_RAW, OUT_DIR, TS_COLS, oracle_agreement,
                                                   validate_baseline, validate_ohlcv)
from src.utils.polymarket import BANNED_FEATURE_COLS, ORACLE_MIGRATION_UTC

pytestmark = pytest.mark.data


def _read(name, ts):
    p = OUT_DIR / name
    if not p.exists():
        pytest.skip(f"{p} missing; run Stage 2")
    return pd.read_csv(p, parse_dates=ts)


def _fetched_at():
    if not BINANCE_RAW.exists():
        pytest.skip(f"{BINANCE_RAW} missing")
    return pd.Timestamp(json.loads(BINANCE_RAW.read_text())["fetched_at"])


@pytest.mark.parametrize("label", ["1h", "24h"])
def test_baseline(label):
    df = _read(f"sol_polymarket_{label}_baseline.csv", TS_COLS + ["prev_candle_open_time", "prev_candle_close_time"])
    assert validate_baseline(df, label) == []


@pytest.mark.parametrize("label", ["1h", "24h"])
def test_baseline_schema_and_quarantined_volume(label):
    df = _read(f"sol_polymarket_{label}_baseline.csv", TS_COLS)
    assert list(df.columns) == BASELINE_COLS
    assert "market_volume" not in df.columns
    assert "audit_lifetime_market_volume" in df.columns
    assert BANNED_FEATURE_COLS <= set(df.columns)


@pytest.mark.parametrize("label", ["1h", "24h"])
def test_time_gap_is_zero_everywhere(label):
    df = _read(f"sol_polymarket_{label}_baseline.csv", TS_COLS)
    assert (df["time_gap_seconds"] == 0).all()


def test_ohlcv():
    df = _read("sol_ohlcv_1h.csv", ["open_time", "close_time"])
    assert validate_ohlcv(df, _fetched_at()) == []


def test_ohlcv_continuous_top_of_hour_and_fully_closed():
    df = _read("sol_ohlcv_1h.csv", ["open_time", "close_time"])
    assert (df["open_time"].diff().dropna() == pd.Timedelta(hours=1)).all()
    assert (df["open_time"] == df["open_time"].dt.floor("h")).all()
    assert df["close_time"].max() <= _fetched_at()


def test_binance_regime_agreement_is_100_percent():
    df = _read("sol_polymarket_1h_baseline.csv", TS_COLS)
    candles = _read("sol_ohlcv_1h.csv", ["open_time", "close_time"])
    res = oracle_agreement(df, candles)
    b = res["binance"]
    assert b["checked"] > 0 and b["missing_target_candle"] == 0
    assert b["matches"] == b["checked"], f"{b['checked'] - b['matches']} binance-regime mismatches: {b['mismatch_slugs']}"


@pytest.mark.parametrize("label", ["1h", "24h"])
def test_settlement_oracle_regimes(label):
    df = _read(f"sol_polymarket_{label}_baseline.csv", TS_COLS)
    assert set(df["settlement_oracle"]) <= {"binance", "chainlink_twap60"}
    assert (df.loc[df["settlement_oracle"] == "binance", "eventStartTime"] < ORACLE_MIGRATION_UTC).all()
    assert (df.loc[df["settlement_oracle"] == "chainlink_twap60", "eventStartTime"] >= ORACLE_MIGRATION_UTC).all()
