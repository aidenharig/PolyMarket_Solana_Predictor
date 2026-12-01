# CHECKPOINT_01_HARDENING.md

## Objective
Resolve all Critical (C1–C6) and Hygiene (1–11) items from `../../../reports/checkpoint_01_repo_audit.md`, add root `CLAUDE.md` and `pyproject.toml`, and lock a fully reproducible, debris-free Milestone 1 repository—without making any network calls or modifying `data/raw/`.

## Scope & Implementation Requirements

### 1. Data Integrity & Leakage Fixes (Offline Only)
* **C1 — Drop Partial OHLCV Candle:**
  * In `../../../src/features/build_financial_baseline.py` (Stage 2): filter out any Binance candle whose `close_time` is strictly greater than the raw payload's `fetched_at` timestamp. Log the exact count of dropped partial candles.
  * In `../../../src/ingestion/fetch_raw_financial.py` (Stage 1, code update only—do NOT re-run): clamp the Binance fetch upper bound to the last fully closed UTC hour before `fetched_at`.
* **C2 — Quarantine Lifetime Volume:**
  * Rename `market_volume` to `audit_lifetime_market_volume` in both processed Polymarket baseline CSVs so downstream modeling scripts cannot confuse it with lagged `prev_*` decision-time features.
* **C4 — Hard Validation Assertions:**
  * Upgrade Stage 2 validation so it **asserts** (raises on failure, not just prints):
    1. Zero missing hourly candles (strict 1-hour continuity across `sol_ohlcv_1h.csv`).
    2. `time_gap_seconds == 0` for 100% of rows in both 1h and 24h baselines.
    3. Exact top-of-hour alignment on OHLCV timestamps and `close_time <= fetched_at`.
* **C5 — Crash-Safe Raw Immutability (Stage 1 code update only):**
  * Update `fetch_raw_financial.py` to write via atomic temp-file replace and check target raw files individually (skipping already-present raw files unless `--force` is passed) so a mid-run failure never requires overwriting previously saved raw pulls.
* **Code Hygiene (Items 9–11):**
  * Move `oracle_cutoff_fallbacks` out of the `drops` summary dictionary into its own metadata/diagnostic counter.
  * Remove the `seen.discard` quirk.
  * Export a single shared `ORACLE_MIGRATION_UTC` constant from `../../../src` and import it in both Stage 2 and tests.
  * Remove `LEGACY_FILES` cleanup logic and `test_legacy_removed` now that legacy files are permanently gone.

### 2. Packaging & Synthetic Unit Test Suite (C6 + `../../../pyproject.toml`)
* Add a minimal `../../../pyproject.toml` configuring `src` package discovery and `pytest` pythonpath so all three `sys.path.insert` hacks are removed cleanly.
* Expand `../../../tests/unit/test_financial_baseline.py` (or add `tests/unit/test_financial_logic.py`) with **pure synthetic unit tests** that run and pass on a fresh clone with zero files in `data/`:
  * `classify_oracle` (Binance metadata, Chainlink metadata, and cutoff fallback path).
  * Partial-candle exclusion (`close_time > fetched_at`).
  * DST zero-length 1h contract drop vs. 23h/25h 24h contract retention.
  * `derive_event_start` logic.
  * Backward `merge_asof` boundary behavior confirming zero look-ahead.
  * HTTP exponential backoff / `Retry-After` handling in `../../../src/utils/http.py` (mocked, no live calls).
* Keep existing data-verification tests intact alongside the new synthetic tests.

### 3. Reproducibility, Documentation & Repo Hygiene (C3 + Hygiene 1–8 + `../../../CLAUDE.md`)
* **Checksum Manifest:** After re-running Stage 2 locally from `../../../data/raw`, record the updated SHA-256 digests of all 3 `data/raw/*.json` and 3 `data/processed/*.csv` files in a tracked file `data/CHECKSUMS.sha256` (ensure `.gitignore` allows `data/CHECKSUMS.sha256` while continuing to ignore `data/raw/*` and `data/processed/*`).
* **`../../../README.md`:** Write a clear, concise project README covering thesis overview, repo structure, environment setup (`.venv`, `../../../requirements.txt`, `.env.example`), how to reproduce Stage 2 from `data/raw/`, and how to run `pytest`.
* **`../../../.env.example`:** Create with exact placeholder keys only (`NEYNAR_API_KEY=`, `TELEGRAM_API_ID=`, `TELEGRAM_API_HASH=`) and zero values.
* **Root `../../../CLAUDE.md` (strictly under 100 lines):** Encode permanent engineering guardrails:
  * `../../ARCHITECTURE.md` is the shared source of truth.
  * `../../../data/raw` is strictly immutable; never overwrite without explicit user approval.
  * Stage 2 (`build_financial_baseline.py`) must remain 100% offline.
  * Never pool `binance` and `chainlink_twap60` oracle regimes in training or evaluation.
  * Chronological splits only—never random splits.
  * `audit_lifetime_market_volume`, `endDate`, and `outcome_up` are strictly banned as input features.
  * Run `pytest` and verify `git status` before concluding any code task.
* **Archive Historical Specs & Reports:**
  * Move `TASK_01*`, `TASK_02*`, `TASK_03*`, and `CHECKPOINT_01_REPO_AUDIT.md` into `` (prepend a 1-line `> ARCHIVED — Historical record from Phase 1A.` note if appropriate, without altering history). Leave `TASK_04_FARCASTER_NODE_MAP.md` active in `docs/tasks/`.
  * Move `reports/financial_baseline_audit.md` into `../../../reports/archive` (keep `reports/checkpoint_01_repo_audit.md` in `reports/`).
* **Update `../../ARCHITECTURE.md`:** Sync exact post-hardening OHLCV row count (after partial-candle drop), `audit_lifetime_market_volume` column name and leakage ban, `fetched_at` ceiling, drop counts, `../../../data/CHECKSUMS.sha256`, and consistent relative paths.
* **Dependencies & `../../../.gitignore`:**
  * Pin runtime versions in `../../../requirements.txt` (`pandas`, `requests`, `python-dotenv`) and move `pytest` into a pinned `requirements-dev.txt`.
  * Anchor template ignore rules in `../../../.gitignore` (`/lib/`, `/downloads/`, `/build/`, `/dist/`, `/var/`, `/parts/`, `/env/`) so subdirectories like `src/lib/` are never silently ignored.
  * Delete local debris: `.Rhistory`, `.DS_Store` (root and subdirs), `docs/.gitkeep`, and stale `__pycache__` directories.

## Strict Constraints
* **Zero network calls** during execution. Do NOT modify or re-fetch anything inside `../../../data/raw`.
* **Do NOT commit**—leave changes staged or unstaged for user review.

## Acceptance Criteria
* Stage 2 runs offline from `../../../data/raw` in ~1–2s, drops the 1 partial OHLCV candle, renames `market_volume` to `audit_lifetime_market_volume`, and passes all hardened assertions.
* `pytest` passes 100% (both synthetic logic tests and data-verification tests), with zero skipped tests when `../../../data` is present and all synthetic tests passing even without `data/`.
* `../../../data/CHECKSUMS.sha256` matches `shasum -a 256` across all 6 data files.
* Print a concise completion summary showing updated row counts, test counts (synthetic vs. data-backed), and `git status` overview.