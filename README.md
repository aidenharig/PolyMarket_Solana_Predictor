# PolyMarket Solana Predictor

Research pipeline and trading indicator that predicts the resolution (`Up=1`, `Down=0`) of short-horizon Solana
(`SOL`) directional contracts on Polymarket. The thesis: psycholinguistic signals (anxiety, certainty, risk/reward
focus) extracted from "smart money" social text add statistically significant out-of-sample
predictive power over a purely financial time-series baseline. Evaluation uses Brier Skill Score and the
Diebold-Mariano test on strictly chronological splits.

**Status:** Phase 1A (financial baseline) is complete and locked. Phase 2A features and the Phase 3A financial control benchmark are done.
Farcaster (Phase 1B) and Telegram (Phase 1C) were audited and rejected as dead ends (see
[`reports/archive/`](reports/archive/)). The active track is the X (TwitterAPI.io) text stream, dynamically aligned to
[`configs/benchmark_split.json`](configs/benchmark_split.json): discovery (`TASK_09`) is done
([audit](reports/x_discovery_audit.md)); the 150-account, 1-year tweet pull (`TASK_10`) is complete: 530/530 shards, 167,614 tweets, about $25.85, collected with
restart recovery against silent search truncation ([audit](reports/x_corpus_audit.md); one suspected-truncated shard
was accepted without a re-pull). The hourly psychology feature matrix (`TASK_11`, LIWC-22 + local CryptoBERT, 23
features) is built ([audit](reports/x_psychology_features_audit.md)).

**Draft 1 result (`TASK_12`, [full report](reports/final_showdown_report.md)): null.** On 1,683 held-out hours, no
price + psychology model beat both the price-only control and a constant base-rate guess. Test Brier (lower is better):

| model | test Brier |
|---|---|
| constant base rate | 0.25012 |
| price + LIWC-22 + activity | 0.25026 |
| price + all psychology features | 0.25028 |
| price only (locked control) | 0.25118 |
| price + CryptoBERT + activity | 0.25202 |

Psychology features also did not improve next-hour volatility forecasts (test R² 0.093 price only, 0.085 with them).
Full design, data schemas and constraints live in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), the shared source of truth.

## Repository layout

```
src/ingestion/    Stage 1 raw pulls (fetch_raw_financial.py)
src/features/     Stage 2 cleaning, alignment, QA (build_financial_baseline.py);
                  Phase 2A lagged OHLCV features (build_financial_features.py);
                  Phase 2B X psychology features (build_psychology_features.py)
src/ingestion/    ... also x_smart_money_map.py (Phase 1D X follow graph + probe), x_smart_money_corpus.py (tweet pull)
src/utils/        http backoff, Polymarket constants/helpers, twitterapi.py (TwitterAPI.io client)
src/models/       Phase 3A financial control benchmark (train_financial_control.py)
src/modeling/     Phase 3B final ablation and significance tests (evaluate_ablation.py)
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

`.env` keys (for the X text track; Binance and Polymarket public endpoints need no keys):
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

**Phase 3B final showdown (offline, deterministic, about 1 min; not in `CHECKSUMS.sha256`):**

```bash
python -m src.modeling.evaluate_ablation   # -> data/processed/ablation_test_predictions.csv,
                                           #    reports/final_showdown_report.md, reports/figures/*.png
```

The test set has been scored. Do not change features, models or hyperparameters in response to its results.

**Phase 1D X discovery (needs `TWITTERAPI_IO_KEY` in `.env` for the live pull only; paid API; not in `CHECKSUMS.sha256`):**

```bash
python -m src.ingestion.x_smart_money_map             # pulls raw once (skips if present), then builds CSV + audit
python -m src.ingestion.x_smart_money_map --offline   # rebuild CSV + audit from the raw JSON; no network, no key
python -m src.ingestion.x_smart_money_map --force     # re-pull (costs credits; needs explicit approval)
```

A full pull cost an estimated $0.71 (hard cap `--credit-budget`, default $5.00). Back up `data/raw/x_discovery_raw.json`.

**Phase 1D X corpus (150 accounts, 1 year; pull complete: 530/530 shards, 167,614 tweets, about $25.85 of the $45 hard cap; a fresh pull is paid):**

```bash
python -m src.ingestion.x_smart_money_corpus --dry-run   # cohort, shard plan, cost estimate; no network, no key
python -m src.ingestion.x_smart_money_corpus             # paid pull (needs approval); re-run to resume
python -m src.ingestion.x_smart_money_corpus --offline   # rebuild corpus CSV + audit from completed shards
```

The pull takes hours. Completed shards in `data/raw/x_smart_money_shards/` are never re-pulled without `--force`; back
them up.

**Phase 2B psychology features (local scoring; not in `CHECKSUMS.sha256`):**

```bash
python -m src.features.build_psychology_features --offline            # rebuild matrix + audit from cached scores
python -m src.features.build_psychology_features                      # score what is not cached, then aggregate
python -m src.features.build_psychology_features --stage liwc --force # re-score with LIWC-22 (about 10 min)
python -m src.features.build_psychology_features --stage cryptobert --force   # about 80 min on Apple Silicon (MPS)
```

Output: `data/processed/x_psychology_features.csv`. LIWC scoring needs a licensed LIWC-22 install with the desktop app
open (or pass a GUI export with `--liwc-csv`); the license is non-commercial academic. The first CryptoBERT run downloads
`ElKulako/cryptobert` (about 500 MB, pinned revision) from Hugging Face. `--offline` needs neither.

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
