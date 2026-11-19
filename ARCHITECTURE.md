# ARCHITECTURE.md
## Polymarket Solana (SOL) Psycholinguistic Predictor

### 1. Project Objective
Build a quantitative trading indicator and academic research pipeline that predicts the binary resolution (`YES=1`, `NO=0`) of short-horizon Solana (`SOL`) contracts on Polymarket. The core thesis tests whether extracting psycholinguistic constructs (e.g., anxiety, certainty, cognitive processing, risk/reward focus) from high-leverage "smart money" network nodes (Farcaster, Telegram) provides statistically significant out-of-sample predictive power over a purely financial time-series baseline.

### 2. System Architecture & Data Flow
The system ingests two parallel streams that converge at the feature engineering layer before feeding comparative probability models.

#### A. Financial Data Stream (The Control)
*   **Target Asset:** Solana (`SOL` / `SOLUSDT`).
*   **Market Resolutions ($Y$):** Polymarket Gamma API via `/markets/keyset` cursor-based pagination (filtering `closed=true`, decisively resolved binary `YES`/`NO` markets with winning outcome price $\ge 0.99$).
*   **Time-Series Market Data ($X_{\text{fin}}$):** Binance REST API public `klines` endpoint (`SOLUSDT`, `1h` OHLCV, 90-day window, no API key required). Primary host `api.binance.com` with automatic fallback to `data-api.binance.vision` on HTTP 451 geo-blocks.
*   **Timestamp Alignment (Zero Look-Ahead):** Binance timestamps mark candle *open* times. All joins align Polymarket `endDate` backward onto `candle_close_time` (`open_time + 1h`) using `pandas.merge_asof` with a strict `65-minute` tolerance and an assertion that `time_gap >= 0`.

#### B. Psycholinguistic Text Stream (The Alpha)
*   **Farcaster (The Open Graph):** Sourced via Neynar V2 API. Identifies anti-sybil verified power users (`power_badge: true`) in Solana/DeFi/quant domains and maps their cast activity to rank the highest-density smart-money channels (`parent_url`).
*   **Telegram (The Dark Forest):** Sourced via Telethon API. Cross-references member overlaps across token-gated seed groups to identify hidden, high-signal trading channels.
*   **Psycholinguistic Extraction ($X_{\text{psych}}$):** Maps raw text to multi-dimensional psychological constructs using external lexicons (e.g., LIWC, EmoSenticNet) stored in `data/external/`.
*   **Sparsity Mitigation:** High-signal communities are low-volume by design. Text features are aggregated over rolling lookback windows (e.g., 4h–12h) using Exponentially Weighted Moving Averages (EWMA) terminating strictly before the prediction horizon so recent shifts carry maximum weight without zero-inflated vectors.

### 3. Pipeline Modules & Repository Map
*   **Phase 1: Ingestion & Traversal (`src/ingestion/`)**
    *   `fetch_financial_baseline.py` *(Complete)*: Pulls Binance 1h OHLCV + Polymarket keyset resolutions; outputs `data/processed/sol_financial_baseline.csv`.
    *   `farcaster_node_map.py` *(Next)*: Discovers Farcaster power users and ranks top target hubs (`data/interim/farcaster_target_hubs.csv`).
    *   Telegram traversal & historical text ingestion scripts *(Upcoming)*.
*   **Phase 2: Feature Engineering (`src/features/`)**
    *   Financial rolling features (returns, intrabar volatility, volume deltas).
    *   Text cleaning, psycholinguistic lexicon scoring, and rolling EWMA time-alignment to the financial baseline.
*   **Phase 3: Modeling (`src/models/`)**
    *   **Baseline Model:** Gradient Boosting (XGBoost/LightGBM) or time-series baseline trained strictly on financial features.
    *   **Alpha Model:** Combined Financial + Psycholinguistic probability model outputting calibrated $P(Y=1)$ for expected-value trade sizing.
*   **Phase 4: Statistical Validation (`src/evaluation/`)**
    *   **Brier Score & Brier Skill Score (BSS):** Measures probability calibration directly against the empirical base rate (critical given the ~76% `NO` class imbalance).
    *   **Diebold-Mariano Test:** Tests whether the Alpha model's out-of-sample forecast errors are statistically superior to the Baseline model.
*   **Shared Utilities (`src/utils/`):** API backoff/retry logic, configuration loading (`configs/`), and time-alignment helpers.

### 4. Engineering & Statistical Constraints
*   **Environment & Secrets:** Local `.venv` and `.env` (strictly ignored by Git). Required keys: `NEYNAR_API_KEY`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`. (Binance and Polymarket public endpoints require no keys.)
*   **Data Immutability:** Raw pulls belong in `data/raw/`, intermediate outputs in `data/interim/`, third-party lexicons in `data/external/`, and model-ready tables in `data/processed/`.
*   **No Random Splits:** Multiple Polymarket contracts resolve at the exact same hourly timestamp and share identical OHLCV candles. All validation must use strict **chronological train/validation/test splits** (or walk-forward cross-validation) to prevent same-candle leakage.
*   **Market Purity Check:** Prior to modeling, the resolved Polymarket corpus must be audited to exclude non-price Solana markets (e.g., ETF approvals, outage bets) and false-positive regex matches.
*   **API Resilience:** All network calls must implement exponential backoff, honoring HTTP `429` `Retry-After` headers and transient `5xx` errors.