> ARCHIVED — Historical record from Phase 1A.

# TASK_03E_LOCK_FINANCIAL_BASELINE.md

## Objective
Finalize and lock Phase 1A by recording the Polymarket settlement oracle regime shift (`2026-11-18 00:00 UTC`) directly in the processed baseline CSVs, verifying 100.00% pre-migration Binance agreement, and tightening repository reproducibility.

## Requirements
1. **Oracle Regime Tagging (`../../src/features/build_financial_baseline.py`):**
   * Add a `settlement_oracle` column to both `sol_polymarket_1h_baseline.csv` and `sol_polymarket_24h_baseline.csv`, derived directly from each record's raw `resolutionSource` / `description` metadata (falling back to the `2026-11-18T00:00:00Z` cutoff only if metadata is ambiguous):
     * `binance` for contracts settled on Binance `SOLUSDT`
     * `chainlink_twap60` for contracts settled on Chainlink `SOL/USD` TWAP-60
   * Update the 1h oracle verification summary and unit tests in `../../tests/unit/test_financial_baseline.py` to report agreement segmented by `settlement_oracle`, asserting **100.00% agreement** on all `binance`-regime 1h contracts.
2. **Reproducibility:**
   * Add `pytest` to `../../requirements.txt`.
3. **Update `ARCHITECTURE.md`:**
   * Reflect the finalized Phase 1A architecture: 1-year history, exact series IDs (`10122` for 1h, `10086` for 24h), immutable raw files in `../../data/raw`, the three processed outputs (`sol_ohlcv_1h.csv`, `sol_polymarket_1h_baseline.csv`, `sol_polymarket_24h_baseline.csv`), `eventStartTime` decision-time cutoff, and the `2026-11-18 00:00 UTC` Binance-to-Chainlink oracle migration.
   * List the finalized Phase 1A modules (`fetch_raw_financial.py`, `build_financial_baseline.py`, `../../src/utils/http.py`, `src/utils/polymarket.py`, `tests/unit/test_financial_baseline.py`).

## Acceptance Criteria
* Stage 2 runs locally from `../../data/raw` with zero network calls.
* 100.00% of `binance`-regime 1h rows match Binance `SOLUSDT` (`close >= open`).
* All `pytest` unit tests pass.
* `ARCHITECTURE.md` and `../../requirements.txt` are updated and ready to commit.