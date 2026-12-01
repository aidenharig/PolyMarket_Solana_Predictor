# ARCHITECTURE.md
## Polymarket Solana (SOL) Psycholinguistic Predictor

All paths in this document are relative to the repository root.

### 1. Project Objective
Build a quantitative trading indicator and academic research pipeline that predicts the binary resolution (`Up=1`, `Down=0`) of short-horizon Solana (`SOL`) directional contracts on Polymarket. The core thesis tests whether extracting psycholinguistic constructs (e.g., anxiety, certainty, cognitive processing, risk/reward focus) from high-leverage "smart money" network nodes (Farcaster, Telegram) provides statistically significant out-of-sample predictive power over a purely financial time-series baseline.

### 2. System Architecture & Data Flow
The system ingests two parallel streams that converge at the feature engineering layer before feeding comparative probability models.

#### A. Financial Data Stream (The Control) — Phase 1A, LOCKED (hardened at Checkpoint 01)
Two-stage pipeline: immutable raw ingestion, then deterministic local processing. Stage 2 reads only `data/raw/`, makes no network calls, and writes `data/processed/` only if every validation passes (otherwise it raises).

*   **Target Asset:** Solana (`SOL` / `SOLUSDT`), 1-year history (capped at 365 days before run time; current pull spans 2025-12-01 → 2026-12-01).
*   **Market Resolutions ($Y$):** Polymarket Gamma `/events/keyset` filtered server-side by `series_id`, closed events only:
    *   **Primary (1h):** `series_id=10122` — `Up`/`Down`, resolves on the hourly SOL candle.
    *   **Secondary (24h / daily):** `series_id=10086` — `Up`/`Down`, resolves on the noon-ET daily comparison.
    *   Retained only if the winning `outcomePrice >= 0.99`; 50/50 ties, unresolved/ambiguous markets and contracts whose window does not match the series horizon (24h contracts may span 23h/25h on DST days) are dropped and counted. Target: `outcome_up` (`Up=1`, `Down=0`).
    *   **Drop counts (current pull):** 1h — 8,739 markets in raw, 1 dropped (`invalid_window`: a nonexistent DST-gap hour with a zero-length window) → 8,738. 24h — 364 markets in raw, 3 dropped (`tie_50_50`) → 361. All other drop categories are 0.
*   **Time-Series Market Data ($X_{\text{fin}}$):** Binance public `klines` (`SOLUSDT`, `1h`), spanning `(earliest eventStartTime - 14 days)` → `min(latest endDate + 1h, last fully closed UTC hour before the Binance fetch time)`. Host `api.binance.com` with automatic fallback to `data-api.binance.vision` on HTTP 451.
*   **`fetched_at` Ceiling (No Partial Candles):** The Binance raw payload records its `fetched_at` timestamp (taken before the first request). Stage 1 never requests the in-progress hour, and Stage 2 additionally drops any candle whose `close_time > fetched_at` and asserts none remain. In the current pull `fetched_at = 2026-12-01T18:40:09Z`, so exactly 1 partial candle (open 18:00Z) was dropped from the 9,098 raw klines.
*   **Decision-Time Cutoff (Zero Look-Ahead):** The decision time of every contract is its `eventStartTime` (market-level, falling back to `endDate - horizon` only if absent; `event_start_source` records which; currently 100% `market.eventStartTime`). Each contract is joined via `pandas.merge_asof` (backward) to the **latest fully closed Binance 1h candle with `candle_close_time <= eventStartTime`**; features are exposed only as `prev_*` columns plus `time_gap_seconds` (asserted `== 0` for every row in both baselines). Target-hour OHLCV is never written to the processed baselines; it is used in memory only for oracle QA.
*   **Settlement Oracle Regime Shift:** Polymarket settled these series on **Binance `SOLUSDT`** until **`2026-11-18 00:00 UTC`** (`ORACLE_MIGRATION_UTC` in `src/utils/polymarket.py`, imported by Stage 2 and the tests) and on **Chainlink `SOL/USD` TWAP-60** afterwards. Each row carries `settlement_oracle` (`binance` | `chainlink_twap60`), derived from the raw `resolutionSource`/`description` text (the cutoff is only a fallback for ambiguous metadata; the count is reported as the `oracle_cutoff_fallbacks` diagnostic, currently 0). All 8,408 pre-cutoff 1h `binance` contracts agree 100.00% with Binance `close >= open`; the 330 `chainlink_twap60` contracts agree only ~96.4% (318/330; they are not settled on Binance). 24h split: 348 `binance` / 13 `chainlink_twap60`. **Models must treat the two regimes separately or include the regime as a covariate / evaluate on each regime independently.**
*   **Quarantined Lifetime Volume:** The Gamma `volume` of a closed market is its lifetime total, which includes the target window and settlement, so it is post-resolution information. It is stored as **`audit_lifetime_market_volume`** (519 nulls in the 1h baseline, 22 in the 24h) for auditing only. **`audit_lifetime_market_volume`, `endDate` and `outcome_up` are banned as model input features** (`BANNED_FEATURE_COLS` in `src/utils/polymarket.py`).
*   **Data Layout:**
    *   `data/raw/` (immutable, never overwritten without `--force`; each file is checked and written individually via atomic temp-file replace, so a mid-run failure never forces overwriting earlier pulls): `polymarket_sol_1h_raw.json`, `polymarket_sol_24h_raw.json`, `binance_solusdt_1h_raw.json`.
    *   `data/processed/` (21-column baselines share one schema, see `BASELINE_COLS` in Stage 2):
        *   `sol_ohlcv_1h.csv` — 9,097 rows, 9 columns; continuous UTC hourly ledger, open 2025-11-17 17:00Z → close 2026-12-01 18:00Z; asserted gap-free, top-of-hour aligned, `close_time <= fetched_at`.
        *   `sol_polymarket_1h_baseline.csv` — 8,738 rows (Up 4,395 / Down 4,343); `eventStartTime` 2025-12-01 18:00Z → 2026-12-01 17:00Z.
        *   `sol_polymarket_24h_baseline.csv` — 361 rows (Up 185 / Down 176); `eventStartTime` 2025-12-01 17:00Z → 2026-11-30 17:00Z.
    *   `data/CHECKSUMS.sha256` (tracked): SHA-256 of the 3 raw and 3 processed files. Verify with `shasum -a 256 -c data/CHECKSUMS.sha256` from the repo root. `data/raw/*` and `data/processed/*` themselves remain git-ignored; back up `data/raw/` off-machine.

#### B. Psycholinguistic Text Stream (The Alpha)
*   **Farcaster (The Open Graph):** Sourced via Neynar V2 API. Identifies anti-sybil verified power users (`power_badge: true`) in Solana/DeFi/quant domains and maps their cast activity to rank the highest-density smart-money channels (`parent_url`).
*   **Telegram (The Dark Forest):** Sourced via Telethon API. Cross-references member overlaps across token-gated seed groups to identify hidden, high-signal trading channels.
*   **Psycholinguistic Extraction ($X_{\text{psych}}$):** Maps raw text to multi-dimensional psychological constructs using external lexicons (e.g., LIWC, EmoSenticNet) stored in `data/external/`.
*   **Sparsity Mitigation:** High-signal communities are low-volume by design. Text features are aggregated over rolling lookback windows (e.g., 4h–12h) using Exponentially Weighted Moving Averages (EWMA) terminating strictly before the prediction horizon so recent shifts carry maximum weight without zero-inflated vectors.

### 3. Pipeline Modules & Repository Map
Run all entry points from the repository root as modules (`python -m ...`); package discovery and the pytest `pythonpath` are configured in `pyproject.toml`.

* **Phase 1: Ingestion & Traversal (`src/ingestion`)**
    * **Phase 1A (Complete, locked):**
        * `src/ingestion/fetch_raw_financial.py` — Stage 1: raw Polymarket series + Binance klines → `data/raw/` (`python -m src.ingestion.fetch_raw_financial`).
        * `src/features/build_financial_baseline.py` — Stage 2: cleaning, `eventStartTime` alignment, oracle tagging, partial-candle removal, QA and hard assertions → `data/processed/` (`python -m src.features.build_financial_baseline`).
        * `src/utils/http.py` — `get_with_backoff` (exponential backoff, numeric `Retry-After`, 5xx and network errors).
        * `src/utils/polymarket.py` — series config, `derive_event_start`, `ORACLE_MIGRATION_UTC`, `BANNED_FEATURE_COLS`.
        * `tests/unit/test_financial_logic.py` — synthetic tests (marker `synthetic`, no files in `data/`, no network): oracle classification and cutoff fallback, partial-candle exclusion, DST window handling, `derive_event_start`, backward `merge_asof` zero look-ahead, HTTP backoff, Stage 1 skip/resume and atomic writes.
        * `tests/unit/test_financial_baseline.py` — data-backed verification of the real CSVs (marker `data`; skipped when `data/` is absent): uniqueness, nulls, OHLC invariants, anti-leakage, schema and quarantined volume column, gap-free ledger, `time_gap_seconds == 0`, 100% Binance agreement in the `binance` regime.
    *   `src/ingestion/farcaster_node_map.py` *(Next, spec: `docs/tasks/TASK_04_FARCASTER_NODE_MAP.md`)*: Discovers Farcaster power users and ranks top target hubs (`data/interim/farcaster_target_hubs.csv`).
    *   Telegram traversal & historical text ingestion scripts *(Upcoming)*.
* **Phase 2: Feature Engineering (`src/features`)**
    *   Financial rolling features (returns, intrabar volatility, volume deltas) built from `data/processed/sol_ohlcv_1h.csv` using only candles with `close_time <= eventStartTime`. (The baselines carry just the single preceding 1h candle.)
    *   Text cleaning, psycholinguistic lexicon scoring, and rolling EWMA time-alignment to the financial baseline.
* **Phase 3: Modeling (`src/models`)**
    *   **Baseline Model:** Gradient Boosting (XGBoost/LightGBM) or time-series baseline trained strictly on financial features.
    *   **Alpha Model:** Combined Financial + Psycholinguistic probability model outputting calibrated $P(Y=1)$ for expected-value trade sizing.
* **Phase 4: Statistical Validation (`src/evaluation`)**
    *   **Brier Score & Brier Skill Score (BSS):** Measures probability calibration directly against the empirical base rate (classes are near-balanced, ~50/50 Up/Down, so the base rate is the key reference).
    *   **Diebold-Mariano Test:** Tests whether the Alpha model's out-of-sample forecast errors are statistically superior to the Baseline model.
* **Shared Utilities (`src/utils`):** API backoff/retry logic, shared constants, and time-alignment helpers. Configuration files go in `configs/`.
* **Repository housekeeping:** `README.md` (setup and reproduction), `CLAUDE.md` (permanent guardrails), `.env.example` (key names only), `requirements.txt` (pinned runtime) and `requirements-dev.txt` (adds pinned pytest), `docs/tasks/` (active specs) and `docs/tasks/archive/` (completed Phase 1A specs), `reports/checkpoint_01_repo_audit.md` (Milestone 1 audit) and `reports/archive/` (superseded reports).

### 4. Engineering & Statistical Constraints
* **Environment & Secrets:** Local `.venv` (Python 3.13) and `.env` (strictly ignored by Git; template in `.env.example`). Required keys: `NEYNAR_API_KEY`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`. (Binance and Polymarket public endpoints require no keys.)
* **Data Immutability:** Raw pulls belong in `data/raw/` (immutable), intermediate outputs in `data/interim/`, third-party lexicons in `data/external/`, and model-ready tables in `data/processed/`. Integrity is recorded in `data/CHECKSUMS.sha256`.
*   **No Random Splits:** Neighboring contracts share overlapping lagged OHLCV features, so random splits leak information. All validation must use strict **chronological train/validation/test splits** (or walk-forward cross-validation) to prevent same-candle leakage.
*   **Banned Input Features:** `audit_lifetime_market_volume`, `endDate` and `outcome_up` must never be model inputs; only `prev_*` columns (and later text features aggregated strictly before `eventStartTime`) are legitimate inputs.
*   **Market Purity Check:** Series-ID filtering yields only SOL directional price contracts; no regex matching is used.
*   **API Resilience:** All network calls must implement exponential backoff, honoring HTTP `429` `Retry-After` headers and transient `5xx` errors.
*   **Oracle Regimes:** Never pool `binance` and `chainlink_twap60` rows without the `settlement_oracle` flag; report metrics per regime.
*   **Reproducibility:** Stage 2 is deterministic from `data/raw/` (re-running it reproduces byte-identical CSVs). Stage 1 windows are relative to run time, so a fresh pull yields a different dataset than the locked one.
