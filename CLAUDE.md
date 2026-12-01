# CLAUDE.md — permanent repo guardrails

Project: Polymarket Solana (SOL) Up/Down predictor. Financial baseline (Phase 1A) is locked; text pipeline is next.

## Source of truth
- `docs/ARCHITECTURE.md` is the shared source of truth. Read it before any task; update it in the same change
  whenever code, schemas, paths or row counts change. Never let code and docs drift.
- Active task specs live in `docs/tasks/`; finished ones are in `docs/tasks/archive/` (history, do not edit).

## Data invariants
- `data/raw/` is strictly immutable. Never overwrite, delete, re-fetch or `--force` it without explicit user approval.
- `data/CHECKSUMS.sha256` records SHA-256 of the 3 raw + 3 processed files. After any intentional Stage 2 change,
  regenerate it with `shasum -a 256 data/raw/*.json data/processed/*.csv > data/CHECKSUMS.sha256` and tell the user.
- Stage 2 (`src/features/build_financial_baseline.py`) must stay 100% offline: it reads only `data/raw/`, imports
  no HTTP client, and must raise (writing nothing) if any validation fails.
- Stage 1 (`src/ingestion/fetch_raw_financial.py`) is the only Phase 1A code allowed to touch the network; do not
  run it unless the user asks. Every network call goes through `src/utils/http.py::get_with_backoff`.
- Secrets live only in `.env` (git-ignored). Never print, log or commit key values; `.env.example` holds names only.

## Modeling invariants
- Never pool `settlement_oracle == "binance"` and `"chainlink_twap60"` rows in training or evaluation without the
  regime flag; report metrics per regime. The migration instant is `ORACLE_MIGRATION_UTC` (`src/utils/polymarket.py`).
- Chronological splits only (train < validation < test, or walk-forward). Never random splits: neighboring contracts
  share overlapping lagged candles.
- Decision time is `eventStartTime`. Only `prev_*` columns (latest candle with `close_time <= eventStartTime`) are
  features. Target-hour OHLCV must never be saved or used as input.
- `audit_lifetime_market_volume`, `endDate` and `outcome_up` are banned as input features
  (`BANNED_FEATURE_COLS` in `src/utils/polymarket.py`). Lifetime volume includes the target window.
- Text features must be aggregated over a lookback that ends strictly before `eventStartTime`.

## Code conventions
- Run everything from the repo root as modules (`python -m src.features.build_financial_baseline`); no
  `sys.path` hacks. Package discovery and pytest `pythonpath` are configured in `pyproject.toml`.
- All timestamps are timezone-aware UTC (`datetime64[ns, UTC]`). Never use naive timestamps.
- Shared constants (oracle cutoff, series IDs, banned columns) are defined once in `src/utils/polymarket.py`
  and imported everywhere, including tests.
- Pinned dependencies: `requirements.txt` (runtime) and `requirements-dev.txt` (adds pytest). Add new packages
  there with exact versions.
- New logic gets synthetic unit tests (no files in `data/`, no network) marked `synthetic`; tests that read the
  real CSVs are marked `data`.

## Definition of done for any code task
1. Run `pytest` and report exact pass/fail/skip counts. Do not conclude with failing tests.
2. If processed outputs changed, re-run Stage 2 and refresh `data/CHECKSUMS.sha256`.
3. Run `git status` and review the diff; confirm no unintended files changed and no secrets or data are staged.
4. Do not commit or push unless the user asks.
