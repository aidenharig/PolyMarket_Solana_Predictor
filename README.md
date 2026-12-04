# PolyMarket Solana Predictor

Research pipeline and trading indicator that predicts the resolution (`Up=1`, `Down=0`) of short-horizon Solana
(`SOL`) directional contracts on Polymarket. The thesis: psycholinguistic signals (anxiety, certainty, risk/reward
focus) extracted from "smart money" social text add statistically significant out-of-sample
predictive power over a purely financial time-series baseline. Evaluation uses Brier Skill Score and the
Diebold-Mariano test on strictly chronological splits.

**Status:** Phase 1A (financial baseline) is complete and locked. Phase 2A features and the Phase 3A financial control benchmark are done.
Farcaster (Phase 1B) and Telegram (Phase 1C) were audited and rejected as dead ends (see
[`reports/archive/`](reports/archive/)). The next active track is the X (TwitterAPI.io) text stream, dynamically
aligned to [`configs/benchmark_split.json`](configs/benchmark_split.json); it has no code yet.
Full design, data schemas and constraints live in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), the shared source of truth.

## Repository layout

```
src/ingestion/    Stage 1 raw pulls (fetch_raw_financial.py)
src/features/     Stage 2 cleaning, alignment, QA (build_financial_baseline.py);
                  Phase 2A lagged OHLCV features (build_financial_features.py)
src/utils/        http backoff, Polymarket constants/helpers
src/models/       Phase 3A financial control benchmark (train_financial_control.py)
src/evaluation/  Phase 4A metrics: Brier/BSS/ECE/Diebold-Mariano (metrics.py)
configs/          benchmark_split.json (locked chronological windows)
tests/unit/       synthetic logic tests + data-backed verification tests
data/raw/         immutable API pulls            (git-ignored)
data/processed/   model-ready CSVs               (git-ignored)
data/CHECKSUMS.sha256   SHA-256 of the 3 raw + 3 processed files (tracked)
docs/             ARCHITECTURE.md, active task specs (docs/tasks/); docs/tasks/archive/ = history
reports/          audit reports; reports/archive/ = superseded and rejected
```

## Setup

Python 3.13 (developed on 3.13.2).

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt     # runtime pins + pytest
cp .env.example .env                    # fill in keys; .env is git-ignored
```

`.env` keys (for the upcoming X text track; Binance and Polymarket public endpoints need no keys):
`TWITTERAPI_IO_KEY`.

## Reproduce Phase 1A

Always run from the repository root, as modules (`python -m ...`).

**Stage 2 from the preserved raw files (offline, ~2 s, the reproducible step):**

```bash
python -m src.features.build_financial_baseline
shasum -a 256 -c data/CHECKSUMS.sha256   # all 6 files must report OK
```

Stage 2 reads only `data/raw/`, makes no network calls, validates everything, and writes
`data/processed/` only if every assertion passes (it raises otherwise).

**Phase 2A features (offline, reads only `data/processed/`; not in `CHECKSUMS.sha256`):**

```bash
python -m src.features.build_financial_features   # -> data/processed/sol_1h_financial_features.csv
```

**Phase 3A/4A financial control benchmark (offline; not in `CHECKSUMS.sha256`):**

```bash
python -m src.models.train_financial_control   # -> configs/benchmark_split.json, data/processed/control_test_predictions.csv,
                                               #    reports/control_benchmark_report.md
```

If `lightgbm` cannot load (missing system `libomp`; `brew install libomp`), it falls back to sklearn's
`HistGradientBoostingClassifier` and records the backend in the report.

**Stage 1 (network; only for a fresh pull):**

```bash
python -m src.ingestion.fetch_raw_financial            # skips raw files that already exist
python -m src.ingestion.fetch_raw_financial --force    # re-fetch and replace (needs explicit approval)
```

Stage 1 windows are relative to the run time (365 days back), so a new pull produces a different dataset than the
locked one. `data/raw/` is git-ignored and immutable: back it up, and verify it with `data/CHECKSUMS.sha256`.
A raw file that already exists is never overwritten without `--force`.

## Tests

```bash
pytest                 # everything
pytest -m synthetic    # pure unit tests; need no files in data/ (work on a fresh clone)
pytest -m data         # verify the real CSVs; skipped automatically when data/ is absent
```

## Rules that keep the research valid

See [`CLAUDE.md`](CLAUDE.md) for the full list. In short: never pool the `binance` and `chainlink_twap60` settlement
regimes, split chronologically only, and never use `audit_lifetime_market_volume`, `endDate` or `outcome_up` as
model inputs.
