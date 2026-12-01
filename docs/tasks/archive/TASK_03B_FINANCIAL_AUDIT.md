> ARCHIVED — Historical record from Phase 1A.

# TASK_03B_FINANCIAL_AUDIT.md

## Objective
Perform a comprehensive, read-only data quality and taxonomy audit of `data/processed/sol_financial_baseline.csv` (3,253 rows). The output must give the Architect complete visibility into the contract structures, regex noise, timestamp clusters, and OHLCV integrity so exact purification and parsing rules can be finalized in the next task.

## Audit Requirements
The Lead Engineer must inspect the dataset and produce a structured report covering five areas:

1. **Schema & Data Integrity:**
   * Report exact columns, data types, null counts, and `market_id` uniqueness.
   * Verify OHLCV mathematical sanity: confirm no missing/zero/negative prices, `High >= max(Open, Close)`, `Low <= min(Open, Close)`, and check for zero-volume candles.
   * Summarize `time_gap` distribution (min, median, p95, max) and date coverage.

2. **Contract Taxonomy & Question Templates:**
   * Normalize the `question` text (e.g., abstracting specific dollar figures, dates, and times into placeholders) to group all 3,253 markets into distinct templates.
   * Categorize every row into one of the following buckets with row counts, percentage of total, `YES`/`NO` class balance, and 2–3 representative raw examples per bucket:
     * **Directional Up/Down:** Price direction over a fixed window (e.g., 15m, 1h, 4h, 24h).
     * **Price Strike / Threshold:** Single target price (e.g., "above $X", "reach $X", "dip to $X").
     * **Price Range / Bracket:** Bounded price interval (e.g., "between $X and $Y").
     * **Non-Price Solana Events:** Ecosystem/macro bets (e.g., ETF approvals, outages, TVL, memecoins, SOL vs. ETH).
     * **Regex False Positives:** Unrelated markets accidentally matched by the `sol` pattern.

3. **Duplicate `endDate` Cluster Analysis:**
   * Report how many unique `endDate` timestamps exist across the 3,253 rows and the distribution of markets-per-timestamp.
   * Print the full set of market questions and outcomes for 2 representative crowded timestamps (e.g., timestamps with 5+ simultaneous contracts) to verify whether they represent multi-rung strike ladders.

4. **Contract Horizon Visibility:**
   * Determine whether the contract timeframe (e.g., 15m, 1h, 4h, 24h, weekly, monthly) can be cleanly parsed from the existing CSV columns (such as `question` or slug/start-date metadata), or if key metadata fields were dropped during ingestion.

5. **Workspace Inventory (Read-Only):**
   * List all files currently in `../../data/raw`, `data/interim/`, and `data/processed/` along with row counts and timestamps so we can plan cleanup in the next step.

## Deliverables & Acceptance Criteria
* **Read-Only Execution:** Do not modify or delete any existing CSV files during this task.
* **Saved Report:** Save the complete diagnostic breakdown to `../../reports/financial_baseline_audit.md`.
* **Terminal Summary:** Print the high-level taxonomy table, integrity pass/fail checks, and crowded-timestamp examples directly to the terminal for Architect review.
* **100% Accounting:** Every one of the 3,253 rows must be accounted for in the taxonomy breakdown.