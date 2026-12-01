# ARCHITECTURE.md
## Polymarket Solana (SOL) Psycholinguistic Predictor

### 1. Project Objective
Build a quantitative trading indicator and academic research pipeline that predicts the binary resolution (`Up=1`, `Down=0`) of short-horizon Solana (`SOL`) directional contracts on Polymarket. The core thesis tests whether extracting psycholinguistic constructs (e.g., anxiety, certainty, cognitive processing, risk/reward focus) from high-leverage "smart money" network nodes (Farcaster, Telegram) provides statistically significant out-of-sample predictive power over a purely financial time-series baseline.

### 2. System Architecture & Data Flow
The system ingests two parallel streams that converge at the feature engineering layer before feeding comparative probability models.

#### A. Financial Data Stream (The Control) — Phase 1A, LOCKED
Two-stage pipeline: immutable raw ingestion, then deterministic local processing. Stage 2 reads only `data/raw/` and makes no network calls.

*   **Target Asset:** Solana (`SOL` / `SOLUSDT`), 1-year history (capped at 365 days before run time; current pull spans 2025-12-01 → 2026-12-01).
*   **Market Resolutions ($Y$):** Polymarket Gamma `/events/keyset` filtered server-side by `series_id`, closed events only:
    *   **Primary (1h):** `series_id=10122` — `Up`/`Down`, resolves on the hourly SOL candle.
    *   **Secondary (24h / daily):** `series_id=10086` — `Up`/`Down`, resolves on the noon-ET daily comparison.
    *   Retained only if the winning `outcomePrice >= 0.99`; 50/50 ties, unresolved/ambiguous markets and contracts whose window does not match the series horizon (e.g. a nonexistent DST-gap hour) are dropped and counted. Target: `outcome_up` (`Up=1`, `Down=0`).
*   **Time-Series Market Data ($X_{\text{fin}}$):** Binance public `klines` (`SOLUSDT`, `1h`), spanning `(earliest eventStartTime - 14 days)` → `(latest endDate + 1h)`. Host `api.binance.com` with automatic fallback to `data-api.binance.vision` on HTTP 451.
*   **Decision-Time Cutoff (Zero Look-Ahead):** The decision time of every contract is its `eventStartTime` (market-level, falling back to `endDate - horizon` only if absent; `event_start_source` records which). Each contract is joined via `pandas.merge_asof` (backward) to the **latest fully closed Binance 1h candle with `candle_close_time <= eventStartTime`**; features are exposed only as `prev_*` columns plus `time_gap_seconds`. Target-hour OHLCV is never written to the processed baselines; it is used in memory only for oracle QA.
*   **Settlement Oracle Regime Shift:** Polymarket settled these series on **Binance `SOLUSDT`** until **`2026-11-18 00:00 UTC`** and on **Chainlink `SOL/USD` TWAP-60** afterwards. Each row carries `settlement_oracle` (`binance` | `chainlink_twap60`), derived from the raw `resolutionSource`/`description` text (the cutoff is only a fallback for ambiguous metadata; 0 fallbacks used). All 8,408 pre-cutoff 1h `binance` contracts agree 100.00% with Binance `close >= open`; the 330 `chainlink_twap60` contracts agree only ~96.4% (they are not settled on Binance) and **models must treat the two regimes separately or include the regime as a covariate / evaluate on each regime independently.**
*   **Data Layout:**
    *   `data/raw/` (immutable, never overwritten without `--force`): `polymarket_sol_1h_raw.json`, `polymarket_sol_24h_raw.json`, `binance_solusdt_1h_raw.json`.
    *   `data/processed/`: `sol_ohlcv_1h.csv` (continuous UTC ledger, gap-checked), `sol_polymarket_1h_baseline.csv`, `sol_polymarket_24h_baseline.csv`.

#### B. Psycholinguistic Text Stream (The Alpha)
*   **Farcaster (The Open Graph):** Sourced via Neynar V2 API. Identifies anti-sybil verified power users (`power_badge: true`) in Solana/DeFi/quant domains and maps their cast activity to rank the highest-density smart-money channels (`parent_url`).
*   **Telegram (The Dark Forest):** Sourced via Telethon API. Cross-references member overlaps across token-gated seed groups to identify hidden, high-signal trading channels.
* **Psycholinguistic Extraction ($X_{\text{psych}}$):** Maps raw text to multi-dimensional psychological constructs using external lexicons (e.g., LIWC, EmoSenticNet) stored in `../data/external`.
*   **Sparsity Mitigation:** High-signal communities are low-volume by design. Text features are aggregated over rolling lookback windows (e.g., 4h–12h) using Exponentially Weighted Moving Averages (EWMA) terminating strictly before the prediction horizon so recent shifts carry maximum weight without zero-inflated vectors.

### 3. Pipeline Modules & Repository Map
* **Phase 1: Ingestion & Traversal (`../src/ingestion`)**
    * **Phase 1A (Complete, locked):**
        * `fetch_raw_financial.py` — Stage 1: raw Polymarket series + Binance klines → `data/raw/`.
        * `../src/features/build_financial_baseline.py` — Stage 2: cleaning, `eventStartTime` alignment, oracle tagging, QA and assertions → `data/processed/`.
        * `../src/utils/http.py` — `get_with_backoff` (exponential backoff, `Retry-After`, 5xx).
        * `../src/utils/polymarket.py` — series config and `derive_event_start`.
        * `../tests/unit/test_financial_baseline.py` — pytest checks on the processed CSVs (uniqueness, nulls, OHLC invariants, anti-leakage, no target-hour columns, 100% Binance agreement in the `binance` regime).
    *   `farcaster_node_map.py` *(Next)*: Discovers Farcaster power users and ranks top target hubs (`data/interim/farcaster_target_hubs.csv`).
    *   Telegram traversal & historical text ingestion scripts *(Upcoming)*.
* **Phase 2: Feature Engineering (`../src/features`)**
    *   Financial rolling features (returns, intrabar volatility, volume deltas).
    *   Text cleaning, psycholinguistic lexicon scoring, and rolling EWMA time-alignment to the financial baseline.
* **Phase 3: Modeling (`../src/models`)**
    *   **Baseline Model:** Gradient Boosting (XGBoost/LightGBM) or time-series baseline trained strictly on financial features.
    *   **Alpha Model:** Combined Financial + Psycholinguistic probability model outputting calibrated $P(Y=1)$ for expected-value trade sizing.
* **Phase 4: Statistical Validation (`../src/evaluation`)**
    *   **Brier Score & Brier Skill Score (BSS):** Measures probability calibration directly against the empirical base rate (classes are near-balanced, ~50/50 Up/Down, so the base rate is the key reference).
    *   **Diebold-Mariano Test:** Tests whether the Alpha model's out-of-sample forecast errors are statistically superior to the Baseline model.
* **Shared Utilities (`../src/utils`):** API backoff/retry logic, configuration loading (`../configs`), and time-alignment helpers.

### 4. Engineering & Statistical Constraints
* **Environment & Secrets:** Local `.venv` and `../.env` (strictly ignored by Git). Required keys: `NEYNAR_API_KEY`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`. (Binance and Polymarket public endpoints require no keys.)
* **Data Immutability:** Raw pulls belong in `../data/raw` (immutable), intermediate outputs in `data/interim/`, third-party lexicons in `data/external/`, and model-ready tables in `data/processed/`.
*   **No Random Splits:** Neighboring contracts share overlapping lagged OHLCV features, so random splits leak information. All validation must use strict **chronological train/validation/test splits** (or walk-forward cross-validation) to prevent same-candle leakage.
*   **Market Purity Check:** Series-ID filtering yields only SOL directional price contracts; no regex matching is used.
*   **API Resilience:** All network calls must implement exponential backoff, honoring HTTP `429` `Retry-After` headers and transient `5xx` errors.
*   **Oracle Regimes:** Never pool `binance` and `chainlink_twap60` rows without the `settlement_oracle` flag; report metrics per regime.
