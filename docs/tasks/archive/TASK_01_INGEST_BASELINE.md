> ARCHIVED — Historical record from Phase 1A.

# TASK_01_INGEST_BASELINE.md

## Objective
Build the foundational financial data ingestion module (`../../src/ingestion/fetch_financial_baseline.py`) from scratch. This module must fetch 90 days of hourly Solana (SOL) OHLCV data and align it with historical Polymarket SOL contract resolutions. 

## Implementation Requirements
The Lead Engineer must implement the following logic:
1. **CoinGecko Baseline:** Fetch 90 days of hourly SOL price and volume data using the `COINGECKO_API_KEY`. Standardize timestamps to UTC.
2. **Polymarket Extraction (Time-Based Pagination):** 
    * Query the Gamma API for `closed=true` markets. Filter for the string 'solana' or the standalone token 'sol' (using regex to avoid words like 'solid').
    * **CRITICAL:** Do not use `offset` pagination (it fails with a 422 error past 2000). Use time-based pagination (`end_date_min` and `end_date_max`) to slide the window backward. Allow up to 600 batches to capture the full 90-day window.
    * Extract binary outcomes: YES = 1, NO = 0. Discard voided/ambiguous markets (where the winning outcome price is < 0.99).
3. **Time-Series Alignment (No Tolerance Guardrail):** 
    * Use `pandas.merge_asof` to map the Polymarket `endDate` to the closest *backward* CoinGecko `Timestamp`.
    * **CRITICAL:** Do not include a `tolerance` parameter. Force the merge to complete regardless of the time gap.
4. **Diagnostic Metrics:** 
    * Create a new column: `time_gap = endDate - price_timestamp`.
    * Print a formatted table to the terminal containing the first 10 rows of `['market_id', 'endDate', 'price_timestamp', 'time_gap', 'Price']`.
5. **Output:** Save the DataFrame to `../../data/interim/sol_financial_baseline_debug.csv`.

## Acceptance Criteria
* The script handles API rate limits (HTTP 429) cleanly with exponential backoff.
* The script successfully traverses the Polymarket history without hitting a 422 offset error.
* The terminal outputs the 10-row diagnostic table showing the exact `time_gap` for the mappings.