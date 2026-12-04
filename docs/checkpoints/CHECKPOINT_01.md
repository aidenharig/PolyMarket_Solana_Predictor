# CHECKPOINT 01 — Milestone 1 Lock (End of Phase 1A)

**Date:** 2026-12-01  
**Status:** Phase 1A (Financial Control Data Layer) complete, hardened, and verified.  
**Workflow:** Spec-Driven Engineering — Gemini (Architect) authors specs in `docs/tasks/`; Claude Code (Lead Engineer) implements, tests, and enforces `CLAUDE.md` + `docs/ARCHITECTURE.md`.

---

## 1. Research Thesis & Scope
Predict the binary resolution (`Up=1`, `Down=0`) of short-horizon Solana (`SOL`) directional contracts on Polymarket (primary: **1h**, secondary: **24h**) and output calibrated probabilities $P(Y=1)$ for expected-value trade sizing. The central hypothesis tests whether psycholinguistic constructs (anxiety, certainty, cognitive processing, risk/reward focus) extracted from high-signal "smart money" communities (Farcaster, Telegram) deliver statistically significant out-of-sample alpha over a purely financial OHLCV control model.

---

## 2. Locked Phase 1A State (Verified)
* **Pipeline:** Two-stage architecture — `src/ingestion/fetch_raw_financial.py` (Stage 1, immutable pulls into `data/raw/`) and `src/features/build_financial_baseline.py` (Stage 2, 100% offline deterministic cleaning/alignment into `data/processed/`, ~1.6s runtime).
* **Processed Datasets (verified via `shasum -a 256 -c data/CHECKSUMS.sha256`):**
  * `data/processed/sol_ohlcv_1h.csv`: **9,097** complete UTC hourly candles (`2025-11-17 17:00Z` open to `2026-12-01 18:00Z` close; 14-day pre-window lead-in; 0 missing hours; 1 partial candle dropped against `fetched_at`).
  * `data/processed/sol_polymarket_1h_baseline.csv` (`series_id=10122`): **8,738** rows (`2025-12-01 18:00Z` to `2026-12-01 17:00Z`; Up 4,395 [50.3%] / Down 4,343 [49.7%]; 1 DST zero-length contract dropped).
    * `binance` regime: **8,408** rows (`100.0000%` verified agreement with Binance `close >= open`).
    * `chainlink_twap60` regime: **330** rows (`2026-11-18 00:00Z` onward; `96.36%` Binance agreement due to oracle switch).
  * `data/processed/sol_polymarket_24h_baseline.csv` (`series_id=10086`): **361** rows (348 `binance` / 13 `chainlink_twap60`; Up 185 / Down 176; 3 exact 50/50 ties dropped).
* **Test Suite & Guardrails:** `pytest` passes **61/61** (50 offline synthetic logic tests + 11 data-backed tests). `pyproject.toml`, `README.md`, `.env.example`, `CLAUDE.md`, pinned `requirements.txt`, and `requirements-dev.txt` are in place.

---

## 3. Non-Negotiable Engineering & Statistical Invariants
1. **Zero Look-Ahead:** Decision time is `eventStartTime`. All financial and text features must terminate at or before `eventStartTime` (`time_gap_seconds == 0` asserted).
2. **Banned Input Columns:** `audit_lifetime_market_volume`, `endDate`, and `outcome_up` (`BANNED_FEATURE_COLS`) are strictly forbidden as features.
3. **Oracle Regime Separation:** Never pool `binance` and `chainlink_twap60` rows without explicit separation; report all evaluation metrics per regime (`ORACLE_MIGRATION_UTC = 2026-11-18T00:00:00Z`).
4. **Chronological Validation Only:** No random train/test splits (adjacent contracts share overlapping rolling features).
5. **Sparsity Without Dilution:** Preserve low-volume, high-signal smart-money nodes; solve text sparsity with rolling lookback windows and Exponentially Weighted Moving Averages (EWMA), never by diluting with mainstream retail feeds.
6. **Immutability:** Never overwrite `data/raw/` without explicit user approval. Focus strictly on one track at a time.

---

## 4. Rejected Dead Ends (Do Not Revisit)
* **CoinGecko API:** Rejected (demo tier lacks true 1h OHLC and caps history at 90 days). Replaced by Binance public `klines` (`data-api.binance.vision` fallback on HTTP 451).
* **Full `/markets/keyset` catalog scan & `Yes`/`No` strike/touch ladders:** Rejected (85-minute crawl, 76% `NO` skew, path-dependent monthly touch contracts, 49x same-timestamp clusters). Replaced by server-side `/events/keyset` filtered on directional `Up`/`Down` series (`10122`, `10086`).
* **Chainlink-only short horizons (5m, 15m, 4h):** Excluded to avoid exchange basis mismatch against Binance `SOLUSDT`.
* **Settlement-time (`endDate`) alignment:** Rejected (leaked target-hour candle). Replaced by `eventStartTime` cutoff.

---

## 5. Remaining Roadmap & Next Decision
* **Track A — Financial Control Benchmark (End-to-End Beta):** Engineer lagged OHLCV features from `sol_ohlcv_1h.csv`, train chronological baseline probability models on the 8,408 `binance`-regime 1h rows, and lock an out-of-sample control **Brier Score** before touching social APIs.
* **Track B — Phase 1B (Farcaster Open Graph):** Execute `docs/tasks/TASK_04_FARCASTER_NODE_MAP.md` via Neynar V2 API (`power_badge: true` nodes, channel density ranking, and historical cast depth audit against the 1-year price span).
* **Upcoming:** Phase 1C (Telegram dark-forest member-overlap traversal via Telethon) → Phase 2 (LIWC/EmoSenticNet + rolling EWMA features) → Phase 3/4 (Alpha vs. Baseline modeling, Brier Skill Score, Diebold-Mariano test, optional CLOB implied-odds EV sizing using saved `clob_token_id_*` columns).