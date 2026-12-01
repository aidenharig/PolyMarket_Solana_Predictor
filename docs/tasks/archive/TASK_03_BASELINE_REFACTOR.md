> ARCHIVED — Historical record from Phase 1A.

# TASK_03_BASELINE_REFACTOR.md

## Objective
Implement surgical fixes to the financial baseline script to eliminate look-ahead bias and solve the deep-tie pagination failure.

## Implementation Requirements
The Lead Engineer must update `../../src/ingestion/fetch_financial_baseline.py`:

1. **Eliminate Look-Ahead Bias:**
    * When mapping the Polymarket `endDate` to the Binance OHLCV data, the Polymarket timestamp must map to a Binance candle that is *fully closed*. 
    * The Binance timestamp represents the *open* time of the candle. Therefore, a contract ending at `00:00` must map to the `23:00` Binance candle (not the `00:00` candle). Adjust the `merge_asof` logic or shift the Binance timestamps forward by 1 hour (representing candle close time) before the merge to enforce this strictly.

2. **Keyset Pagination (The Deep Tie Fix):**
    * Abandon the `/markets` endpoint. 
    * Switch the Polymarket ingestion logic to use the `/markets/keyset` endpoint for pure, offset-free deep pagination.
    * Use the keyset pagination tokens as directed by the API structure to traverse the full 90-day window. This will cleanly bypass the 2000-market dense tie crashes.

3. **Performance/Logging:**
    * Ensure the backoff logic remains intact for both Binance and Polymarket.
    * Print a progress batch update every 5,000 markets scanned so the user is not left blind during the long runtime.
    * Ensure the final output is saved to `../../data/processed/sol_financial_baseline.csv`.

## Acceptance Criteria
* The model maps exclusively to fully closed financial data.
* The script successfully traverses the entire 90-day history without stalling on timestamp ties.