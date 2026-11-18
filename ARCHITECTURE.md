# ARCHITECTURE.md
## Polymarket Solana (SOL) Psycholinguistic Predictor

### 1. Project Objective
Build a YC/Academic-grade trading indicator that predicts the binary resolution (Yes/No) of 1-hour and 24-hour Solana (SOL) contracts on Polymarket. The core thesis tests whether extracting psycholinguistic features (e.g., anxiety, certainty, cognitive processing) from high-leverage "smart money" network nodes (Farcaster, Telegram) provides statistically significant out-of-sample predictive power over a baseline financial time-series model.

### 2. System Architecture & Data Flow
The system is divided into two parallel data streams that converge at the feature engineering layer before being fed into comparative predictive models.

#### A. Financial Data Stream (The Control)
*   **Target Asset:** Solana (SOL).
*   **Predictive Horizon:** 1-hour and 24-hour binary intervals.
*   **Market Resolutions:** Polymarket Gamma API (Historical `closed=true` YES/NO resolutions).
*   **Time-Series Features:** CoinGecko API (90-day hourly OHLCV data).

#### B. Psycholinguistic Text Stream (The Alpha)
*   **Farcaster (The Open Graph):** Sourced via Neynar API. Used to map the top 500 high-reputation developers/quants (nodes) to discover the top 15 highest-density smart-money hubs (edges).
*   **Telegram (The Dark Forest):** Sourced via Telethon API. Used to cross-reference user overlaps across token-gated seed groups to discover hidden alpha channels.
*   **Extraction Method:** Mapping raw text to psychological constructs (LIWC, EmoSenticNet) focusing on emotional contagion, system-2 rationalization, and risk/reward focus.

### 3. Pipeline Modules
The Lead Engineer (Claude) will implement the following distinct pipeline phases:

*   **Phase 1: Ingestion & Traversal (`ingestion`)**
    *   Script 1: Financial baseline extraction and exact UTC timestamp alignment.
    *   Script 2: Farcaster algorithmic node traversal and hub mapping.
    *   Script 3: Telegram member-overlap cross-referencing.
*   **Phase 2: Psycholinguistic Feature Engineering (`features`)**
    *   Text cleaning, tokenization, and mapping to multi-dimensional psychological vectors.
    *   Time-series alignment of text sentiment arrays to the hourly financial baseline.
*   **Phase 3: Modeling (`models`)**
    *   **Baseline Model:** XGBoost or ARIMA trained strictly on lagged price/volume data.
    *   **Alpha Model:** LSTM or Gradient Boosting network trained on combined Financial + Psycholinguistic data.
*   **Phase 4: Statistical Validation (`evaluation`)**
    *   **Brier Score:** To measure probability calibration.
    *   **Diebold-Mariano Test:** To statistically prove the Alpha model's superiority over the Baseline model.

### 4. Engineering Standards & Constraints
*   **Environment:** Python virtual environments (`.venv`), `python-dotenv` for all secrets.
*   **Data Immutability:** Raw data must be strictly isolated from processed data.
*   **Rate Limiting:** All API ingestion modules must include exponential backoff, honoring 429 headers and provider limits.
*   **Look-Ahead Bias:** Strict enforcement of backward-only `merge_asof` joins for time-series alignment to prevent future data leakage into historical training rows.