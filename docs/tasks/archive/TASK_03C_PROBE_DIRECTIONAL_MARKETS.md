> ARCHIVED — Historical record from Phase 1A.

# TASK_03C_PROBE_DIRECTIONAL_MARKETS.md

## Objective
Run a fast, read-only diagnostic probe against the Polymarket Gamma API to determine whether short-horizon Solana directional (`Up`/`Down`) markets exist across our 90-day window (`2026-08-20` to `2026-11-18` UTC), inspect their exact metadata schema, and identify whether server-side filtering (tags, series, or events endpoints) can pull them without scanning 3+ million unrelated markets.

## Probe Requirements
The Lead Engineer must investigate and report on the following:

1. **Discover Directional Solana Markets (`Up`/`Down`):**
   * Probe Gamma's `/events`, `/series`, `/tags`, and `/markets` endpoints for closed Solana directional price markets (e.g., slugs or titles matching patterns like `solana-up-or-down`, `sol-updown`, "Solana Up or Down", etc.).
   * Check all available short horizons (e.g., 5m, 15m, 1h, 4h, 24h / daily).

2. **Volume & Date Coverage Estimate:**
   * For each discovered directional horizon (especially **1-hour** and **24-hour / daily**), estimate or count how many cleanly resolved closed contracts exist within our 90-day window (`2026-08-20` to `2026-11-18` UTC).
   * Check the `Up` vs. `Down` class balance on a representative sample (at least 50 markets per horizon, or all if fewer).

3. **Exact Metadata & Resolution Mechanics:**
   * Print 2–3 raw JSON records (key fields only) for each discovered horizon showing: `id`, `question`, `slug`, `outcomes`, `outcomePrices`, `startDate`, `endDate`, `eventStartTime` (if present), `resolutionSource`, and `description`.
   * Verify the exact resolution reference asset and exchange stated in the `description` (e.g., whether Polymarket settles 1h SOL Up/Down specifically on Binance `SOLUSDT` 1h candle Open vs. Close).

4. **Server-Side Filtering Feasibility:**
   * Test whether a specific `series_id`, `tag_id`, or `/events` query returns 100% of Solana price markets (both directional `Up`/`Down` and settle-on-date `Yes`/`No`) directly, comparing its speed and completeness against full `/markets/keyset` scanning.

## Deliverables & Acceptance Criteria
* **Fast & Read-Only:** Do not modify any files in `../../data`. Keep the probe lightweight (targeting under 2 minutes runtime).
* **Terminal Summary:** Output a structured summary answering items 1–4 clearly so the Architect can lock the exact target contract family and final re-ingestion specification (`TASK_03D`).