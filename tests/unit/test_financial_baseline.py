"""Validates the processed financial baseline CSVs (run Stage 2 first)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from src.features.build_financial_baseline import (LEGACY_FILES, OUT_DIR, TS_COLS, oracle_agreement,  # noqa: E402
                                                   validate_baseline, validate_ohlcv)


def _read(name, ts):
    p = OUT_DIR / name
    if not p.exists():
        pytest.skip(f"{p} missing; run Stage 2")
    return pd.read_csv(p, parse_dates=ts)


@pytest.mark.parametrize("label", ["1h", "24h"])
def test_baseline(label):
    df = _read(f"sol_polymarket_{label}_baseline.csv", TS_COLS + ["prev_candle_open_time", "prev_candle_close_time"])
    assert validate_baseline(df, label) == []


def test_ohlcv():
    df = _read("sol_ohlcv_1h.csv", ["open_time", "close_time"])
    assert validate_ohlcv(df) == []


def test_legacy_removed():
    assert not [p for p in LEGACY_FILES if (ROOT / p).exists()]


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
    cutoff = pd.Timestamp("2026-11-18T00:00:00Z")
    assert (df.loc[df["settlement_oracle"] == "binance", "eventStartTime"] < cutoff).all()
    assert (df.loc[df["settlement_oracle"] == "chainlink_twap60", "eventStartTime"] >= cutoff).all()
