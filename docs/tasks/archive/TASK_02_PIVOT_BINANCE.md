> ARCHIVED — Historical record from Phase 1A.

# TASK_02_PIVOT_BINANCE.md

## Objective
Finalize the financial baseline by pivoting the price data source from CoinGecko to Binance. The module must align true 1-hour OHLCV data with the cursor-paginated Polymarket resolutions to maintain strict academic accuracy.

## Implementation Requirements
The Lead Engineer must update `../../src/ingestion/fetch_financial_baseline.py` with the following:

1. **Binance API Integration (The Pivot):**
    * Remove all CoinGecko logic and endpoints.
    * Use the public Binance klines endpoint: `https://api.binance.com/api/v3/klines`
    * Parameters: `symbol='SOLUSDT'`, `interval='1h'`.
    * Fetch the last 90 days of 1-hour OHLCV data. 
    * Format the output into a DataFrame with columns: `['Timestamp', 'Open', 'High', 'Low', 'Close', 'Volume']`. Convert the Binance integer timestamps to standard UTC datetime.

2. **Polymarket Cursor Pagination (Retain Fixes):**
    * Ensure the Polymarket Gamma API extraction continues to use the time-based cursor pagination (`end_date_min`, `end_date_max`) to bypass the 100-market hard cap and traverse the full 90 days.

3. **Strict Alignment (No Look-Ahead):**
    * Use `pandas.merge_asof` to map the Polymarket `endDate` to the closest *backward* Binance `Timestamp`.
    * Use a strict `tolerance` of `pd.Timedelta(minutes=65)` (since markets resolve at :00 or :59).

4. **Final Output:**
    * Save the finalized DataFrame (containing the market metadata, 1/0 outcome, Binance OHLCV, and `time_gap`) to `../../data/processed/sol_financial_baseline.csv`.

## Acceptance Criteria
* The script successfully integrates Binance 1-hour OHLCV without requiring an API key.
* The Polymarket loop captures the full historical density of the 90-day window.
* The final CSV is saved to the `processed/` directory, ready for feature engineering.