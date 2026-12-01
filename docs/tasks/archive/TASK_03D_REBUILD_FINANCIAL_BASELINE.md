> ARCHIVED — Historical record from Phase 1A.

# TASK_03D_REBUILD_FINANCIAL_BASELINE.md

## Objective
Rebuild the financial data layer from scratch into a clean, immutable, two-stage pipeline targeting verified Solana directional contracts (`Up`/`Down`) and continuous Binance `SOLUSDT` 1-hour OHLCV data, with zero look-ahead bias and full workspace hygiene.

## Architectural Scope

### Stage 1: Immutable Raw Ingestion (`../../data/raw`)
Build a raw ingestion module (replacing the monolithic legacy script) that pulls and persists raw API data without lossy filtering:
1. **Polymarket Directional Series:**
   * Query Gamma `/events/keyset` filtered explicitly by `series_id`:
     * **Primary (1h):** `series_id=10122`
     * **Secondary (24h / Daily):** `series_id=10086`
   * Pull the **complete closed history** available for each series (capped at 365 days prior to run time if history extends further).
   * Persist the unmodified raw JSON payloads to `../../data/raw` (e.g., `polymarket_sol_1h_raw.json` and `polymarket_sol_24h_raw.json`).
   * Ensure all key metadata fields remain intact: `event_id`, `market_id`, `slug`, `question`, `outcomes`, `outcomePrices`, `clobTokenIds`, `startDate`, `eventStartTime`, `endDate`, `description`, `resolutionSource`, `volume`, and `liquidity`.
2. **Binance Continuous 1h OHLCV:**
   * Fetch continuous `SOLUSDT` `1h` klines via `api.binance.com` with automatic fallback to `data-api.binance.vision` on HTTP 451.
   * Span strictly from `(earliest eventStartTime - 14 days)` through `(latest endDate + 1 hour)` to guarantee full lead-in coverage for lagged rolling features and label verification.
   * Persist the raw klines payload to `../../data/raw` (e.g., `binance_solusdt_1h_raw.json`).
   * Enforce exponential backoff honoring HTTP 429 / `Retry-After` and transient 5xx errors across all requests.

### Stage 2: Deterministic Cleaning, Alignment & QA (`../../data/processed`)
Build a purely local transformation module reading **exclusively** from `../../data/raw` (no network calls) to produce three model-ready CSV artifacts in `data/processed/`:

1. **`../../data/processed/sol_ohlcv_1h.csv`** (Continuous Price Ledger)
   * Columns: `open_time`, `close_time` (`open_time + 1h`), `open`, `high`, `low`, `close`, `volume`, `quote_volume`, `num_trades`. All timestamps UTC.
   * Deduplicated, sorted ascending, with explicit gap detection (report any missing hourly candles in the terminal summary).

2. **`../../data/processed/sol_polymarket_1h_baseline.csv`** (Primary Target Dataset — `series_id=10122`)
   * Retain strictly closed, cleanly resolved `Up`/`Down` binary markets (winning `outcomePrice >= 0.99`; discard unresolved, voided, or ambiguous rows and log exact drop counts).
   * Encode binary target: `outcome_up = 1` (`Up`), `outcome_up = 0` (`Down`).
   * Retain metadata needed for downstream joins, auditing, and CLOB odds retrieval: `event_id`, `market_id`, `slug`, `question`, `clob_token_id_up`, `clob_token_id_down`, `startDate`, `eventStartTime`, `endDate`, `market_volume`.
   * **Zero Look-Ahead Alignment:** Align each contract strictly to the **latest fully closed Binance 1h candle at or before decision time (`eventStartTime`)** (`feature_candle_close_time <= eventStartTime`).
   * Rename joined OHLCV columns explicitly as lagged decision-time features (`prev_candle_open_time`, `prev_candle_close_time`, `prev_open`, `prev_high`, `prev_low`, `prev_close`, `prev_volume`, `time_gap_seconds`) so no downstream user can confuse them with the target hour.
   * **Automated Oracle Verification (QA Only):** Cross-check every row's `outcome_up` against the actual target-hour Binance candle (`open_time == eventStartTime`, testing `close >= open`). Log the exact match rate (expected ~100%) and **do not include** any target-hour OHLCV columns in the saved CSV.

3. **`../../data/processed/sol_polymarket_24h_baseline.csv`** (Secondary Target Dataset — `series_id=10086`)
   * Apply identical clean resolution filtering (automatically excluding 50/50 exact ties where max `outcomePrice < 0.99`), `outcome_up` encoding, metadata retention, and strict `feature_candle_close_time <= eventStartTime` alignment.

### Stage 3: Workspace Cleanup & Automated Assertions
* Delete stale legacy data artifacts:
  * `data/interim/sol_financial_baseline.csv`
  * `data/interim/sol_financial_baseline_debug.csv`
  * `data/processed/sol_financial_baseline.csv` (the superseded strike/bracket dataset)
* Add unit/validation checks (in `../../tests` or executed at the end of Stage 2) asserting:
  1. Unique `market_id` and unique `eventStartTime` within each baseline CSV (no duplicate timestamps).
  2. Zero nulls in critical timestamp, target, and OHLCV columns.
  3. Strict OHLC invariants (`high >= max(open, close)`, `low <= min(open, close)`, all prices > 0).
  4. Strict anti-leakage invariant: `prev_candle_close_time <= eventStartTime` and `prev_candle_close_time < endDate` for 100% of rows, with `time_gap_seconds == 0` (or explicit reporting if any non-zero gap exists).
  5. Complete absence of target-hour OHLCV columns in the saved baseline CSVs.

## Acceptance Criteria
* Raw pulls are persisted immutably in `../../data/raw`.
* Stage 2 runs locally in seconds from `../../data/raw` without making API calls.
* All automated assertions pass with 0 failures.
* Terminal summary reports:
  * Exact date span and row counts for `sol_ohlcv_1h.csv`, `sol_polymarket_1h_baseline.csv`, and `sol_polymarket_24h_baseline.csv`.
  * Exact drop counts (ties/unresolved/unmatched) and `Up`/`Down` class balance for both horizons.
  * 1h Binance oracle verification rate.
  * Confirmation that stale legacy CSVs are removed.