> ARCHIVED — Historical record from Phase 1A.

# TASK_02_FINALIZE_BASELINE.md

## Objective
Finalize the financial ingestion module by upgrading to true OHLC data and implementing pure cursor-based time pagination to bypass Polymarket's 100-market hard cap.

## Implementation Requirements
The Lead Engineer must update `../../src/ingestion/fetch_financial_baseline.py` with the following architectural changes:

1. **Upgrade to True OHLC Data (CoinGecko):**
    * Pivot from the `/market_chart` endpoint to the `/coins/solana/ohlc` endpoint (which returns `[timestamp, open, high, low, close]`). 
    * *Note:* CoinGecko's `/ohlc` endpoint for `days=90` natively returns 4-day rolling windows or similar depending on the exact tier, but pull the highest granularity possible for 90 days. If the demo tier forces daily OHLC for 90 days, dynamically chunk the requests (e.g., 30 days x 3 requests) to strictly maintain hourly OHLC resolution.

2. **Pure Cursor-Based Pagination (Polymarket):**
    * Abandon fixed time windows (e.g., 6-hour chunks). 
    * Set `limit=100`. 
    * If a batch returns exactly 100 markets, set the `end_date_max` of the *next* request to the exact `endDate` of the 100th (oldest) market in the current batch. 
    * Continue this loop until the `endDate` passes the 90-day threshold. This guarantees 100% data capture regardless of contract density.

3. **Re-Apply Strict Time Alignment:**
    * Reintroduce the `tolerance` parameter in `pandas.merge_asof`.
    * Set the tolerance strictly to `pd.Timedelta(minutes=65)`. We have proven the maximum time gap is 59 minutes (e.g., 23:59 mapping to 23:00).
    * Drop any rows that fail to map within this 65-minute window.

4. **Output:**
    * Save the cleaned, finalized DataFrame (containing OHLC, Volume, and the binary Y/N target) to `../../data/processed/sol_financial_baseline.csv`.

## Acceptance Criteria
* The Polymarket loop captures all historical data up to 90 days without skipping dense clusters.
* The final CSV contains `Open`, `High`, `Low`, `Close`, `Price` (if kept separately), and `Volume`.