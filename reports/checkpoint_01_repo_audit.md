# Checkpoint 01 — Repository Audit (Milestone 1, end of Phase 1A)

Audited: 2026-12-01 · Branch `main` @ `2d53b11` · Mode: strictly read-only (only this report was written)
Spec: `docs/tasks/CHECKPOINT_01_REPO_AUDIT.md` · Reference: `docs/ARCHITECTURE.md`

## Executive summary

Phase 1A is **functionally sound**: `pytest` 7/7 pass, Stage 2 reproduces all three processed CSVs **byte-for-byte** from `data/raw/` with sockets blocked, row counts/regime splits match ARCHITECTURE.md exactly, `.env` is ignored and has never been committed, and no CoinGecko/offset/strike code remains in `src/` or `tests/`.

The problems are (a) one real data-hygiene bug (a partial in-progress candle in the OHLCV ledger), (b) one undocumented leakage trap (`market_volume`), (c) weak validation/tests that go vacuous on a fresh clone, (d) the repo is not reproducible by a newcomer (1-line README, no `.env.example`, no raw-data manifest), and (e) a pile of completed task specs and a fully stale legacy report.

| Severity | Count |
|---|---|
| Critical (fix before Phase 1B / Phase 2) | 6 |
| Hygiene (clean up now) | 11 |
| Optional | 7 |

---

## 1. Directory & debris inventory

Tracked + on-disk tree (excluding `.venv/`, `.git/`; `[ign]` = on disk but git-ignored):

```
.
├── .env                         [ign] 3 keys (NEYNAR_API_KEY, TELEGRAM_API_ID, TELEGRAM_API_HASH); never in git history
├── .gitignore
├── .DS_Store                    [ign] debris
├── .Rhistory                    [ign] 0 bytes, R leftover — debris
├── .idea/                       [ign] IDE
├── .pytest_cache/               [ign]
├── README.md                    1 line (title only)
├── requirements.txt             4 unpinned packages
├── artifacts/models/.gitkeep
├── configs/.gitkeep             empty placeholder
├── notebooks/.gitkeep           empty placeholder
├── data/
│   ├── external/.gitkeep
│   ├── interim/.gitkeep         (empty — correct)
│   ├── processed/               [ign contents] sol_ohlcv_1h.csv, sol_polymarket_1h_baseline.csv, sol_polymarket_24h_baseline.csv
│   └── raw/                     [ign contents] binance_solusdt_1h_raw.json, polymarket_sol_1h_raw.json, polymarket_sol_24h_raw.json
├── docs/
│   ├── .gitkeep                 redundant (dir has content)
│   ├── ARCHITECTURE.md
│   └── tasks/                   10 files (see below)
├── reports/
│   ├── financial_baseline_audit.md   STALE (513 lines, about the superseded dataset)
│   └── figures/.gitkeep
├── src/
│   ├── __init__.py
│   ├── evaluation/__init__.py   empty stub
│   ├── models/__init__.py       empty stub
│   ├── features/{__init__,build_financial_baseline}.py
│   ├── ingestion/{__init__,fetch_raw_financial}.py   (+ .DS_Store [ign])
│   └── utils/{__init__,http,polymarket}.py
└── tests/{__init__}.py, integration/__init__.py (empty), unit/{__init__,test_financial_baseline}.py
    (+ __pycache__ dirs in src/ and tests/ [ign])
```

**Debris / stale items**

| Item | Verdict |
|---|---|
| `.Rhistory`, `.DS_Store` (root and `src/ingestion/`), `__pycache__/`, `.pytest_cache/` | Local debris, all git-ignored → delete locally, no repo impact |
| `reports/financial_baseline_audit.md` | **Stale**: audits `data/processed/sol_financial_baseline.csv` (3,253 strike/bracket rows, "0 directional"), a file that no longer exists; says "`data/raw/` is empty" (false now) |
| `docs/tasks/TASK_01`, `TASK_02_FINALIZE`, `TASK_02_PIVOT_BINANCE`, `TASK_03`, `TASK_03B`, `TASK_03C`, `TASK_03D`, `TASK_03E` | Completed/superseded specs. 01/02/02P/03 reference the deleted `src/ingestion/fetch_financial_baseline.py`, `COINGECKO_API_KEY`, offset pagination, 90-day window |
| `docs/tasks/CHECKPOINT_01_REPO_AUDIT.md` | Untracked; contains mistakes (empty backticks "``" for a path, references nonexistent `.env.example`, `../../.venv`) |
| `docs/tasks/TASK_04_FARCASTER_NODE_MAP.md` | Current / pending — keep. Output path `data/interim/farcaster_target_hubs.csv` matches ARCHITECTURE |
| `docs/.gitkeep` | Redundant |
| Old debug scripts / CoinGecko code | **None** in `src/` or `tests/` |

**Data directories at end of Phase 1A:** `data/raw` = exactly the 3 expected JSONs; `data/processed` = exactly the 3 expected CSVs; `data/interim` and `data/external` = `.gitkeep` only. **Zero stale artifacts**; the 3 legacy CSVs are gone.

SHA-256 snapshot of the locked state (not currently recorded anywhere in the repo):

```
c296df0c5164ebce75a40e23887cbee65471ff627233528abc2de7ed5966adde  data/raw/binance_solusdt_1h_raw.json
bde37281708e8b621a70acc415f400ddd92caae28e1dcc3ce994ff80a8e227b7  data/raw/polymarket_sol_1h_raw.json
3316e776d2ad0f698b2930ac88a078809926e32d92112cbae317b60d10aab6d0  data/raw/polymarket_sol_24h_raw.json
c56ae60777daeaef287e112e47745af6c52394359022d814a9ceea5e33665618  data/processed/sol_ohlcv_1h.csv
39d9a3695f3d37f87d3676e67cae02802520f8cd78b978def64087827e01cf0f  data/processed/sol_polymarket_1h_baseline.csv
38dd83b6fb0cea21c356e5eee38c1cfe57e69d24f6b9b6221c3b5e9104e13343  data/processed/sol_polymarket_24h_baseline.csv
```

---

## 2. Documentation alignment & drift

**Verified accurate in ARCHITECTURE.md:** series IDs 10122/10086; 1-year span 2025-12-01 → 2026-12-01; 8,408 `binance` + 330 `chainlink_twap60` 1h rows (8,738 total); 100.00% Binance agreement (8408/8408); Chainlink regime 96.36% (318/330 ≈ "~96.4%"); 0 cutoff fallbacks; 1 DST-gap `invalid_window` drop; `event_start_source` all `market.eventStartTime`; file names/layout; module list; test description.

**Contradictions / drift**

| # | Where | Issue |
|---|---|---|
| D1 | ARCHITECTURE §2A "gap-checked" ledger; TASK_03D "explicit gap detection" | Gap check only **prints** in `main()`; `validate_ohlcv` neither asserts continuity nor is it tested |
| D2 | ARCHITECTURE Binance span "→ (latest endDate + 1h)" | Code is `min(latest endDate + 1h, now)` — the cap is undocumented and is what causes C1 below |
| D3 | TASK_03D acceptance: "`time_gap_seconds == 0`" | Validator only asserts `>= 0`. (Data is all 0 today, so the column is constant) |
| D4 | ARCHITECTURE | Does not document: `market_volume` semantics/leakage (C2), per-series drop counts (1h `invalid_window`=1; 24h `tie_50_50`=3), total row counts (8,738 / 361 / 9,098), 21-column schema, `reports/` dir, README |
| D5 | ARCHITECTURE path notation | Mixes `../src/...` (relative to `docs/`) and root-relative `data/raw/`, `data/interim/...` in the same document |
| D6 | `reports/financial_baseline_audit.md` | Entirely about a deleted dataset; "data/raw is empty", "stale interim artifacts" no longer true |
| D7 | `docs/tasks/TASK_01..03` | Reference `COINGECKO_API_KEY`, `fetch_financial_baseline.py`, 90-day window — all obsolete (TASK_02_PIVOT/03D/03E supersede them) |
| D8 | Checkpoint spec | References `.env.example` (does not exist), a blank `` path, `../../.venv` |
| D9 | `README.md` | One line: `# PolyMarket Solana Predictor`. Does **not** explain setup, `.env`, Python version, Stage 1/Stage 2 commands, or how to run tests |
| D10 | `.env.example` | **Does not exist** (`.gitignore` correctly un-ignores it, but it was never created). No `COINGECKO_API_KEY` anywhere (good) |

**Can a newcomer reproduce Phase 1A from the README?** No. Missing: Python version (venv is 3.13.2), `pip install -r requirements.txt`, the run commands (`python src/ingestion/fetch_raw_financial.py`, `python src/features/build_financial_baseline.py`, `pytest`), the `--force` semantics, and the fact that a fresh Stage 1 run yields a *different* window (it is relative to `now`), so exact numbers in ARCHITECTURE are only reproducible from the preserved raw files.

---

## 3. Codebase & architecture quality (`src/`, `tests/`)

Overall: small (≈515 LOC), readable, no dead functions, no unused imports (manual check of every import), no hardcoded absolute paths (`ROOT = Path(__file__).resolve().parents[2]`), UTC handled consistently (`tz_convert("UTC")`, `datetime64[ns, UTC]`), anti-leakage join is correct (`merge_asof` backward on `prev_candle_close_time <= eventStartTime`, `tolerance=1h`, unmatched counted).

**Findings**

| # | File | Finding |
|---|---|---|
| Q1 | `build_financial_baseline.py` `build_ohlcv` | Does not drop candles with `close_time > fetched_at`. See **C1** |
| Q2 | `build_financial_baseline.py` `validate_ohlcv` | No continuity (missing-hour) assertion, no hour-alignment assertion (D1) |
| Q3 | `build_financial_baseline.py` `clean_series` | `oracle_cutoff_fallbacks` lives inside the `drops` dict and prints as a "drop" (not a drop) |
| Q4 | same | `seen.discard(mid)` after `invalid_window` is a quirk: a later duplicate id would be accepted. Harmless today (0 duplicates), but inconsistent |
| Q5 | same, `main()` | Writes processed CSVs *before* validation and non-atomically; a failing run still leaves possibly-bad files on disk |
| Q6 | same | `LEGACY_FILES` + `test_legacy_removed` guard files that are already gone and tie code to historical task history |
| Q7 | `fetch_raw_financial.py` `main` | Raw files are written one-by-one; if Binance fails after the two Polymarket files are saved, a retry aborts ("exists, immutable") and the only recovery is `--force`, which overwrites **all** raw files with no backup (see **C5**) |
| Q8 | `fetch_raw_financial.py` | Full-history keyset scan (12,748 events scanned for 8,739 kept; no early stop) — fine functionally, wasteful. Events lacking `endDate` are silently dropped from the keep-set |
| Q9 | `src/utils/http.py` | Backoff is correct for 429/5xx/network errors and honors numeric `Retry-After`. Gaps: HTTP-date `Retry-After` ignored, no jitter, fixed 60 s timeout, `print` instead of `logging`; exhausting retries raises `RuntimeError` (loses status code) |
| Q10 | all 3 entry modules | `sys.path.insert(0, ROOT)` hack repeated in Stage 1, Stage 2 and tests; no `pyproject.toml`/pytest `pythonpath`; cannot `pip install -e .` |
| Q11 | CLI flexibility | Stage 1 has only `--force`; Stage 2 has no args at all (no `--raw-dir/--out-dir`), so my dry-run had to monkeypatch `OUT_DIR` |
| Q12 | tests | Cutoff `2026-11-18T00:00:00Z` hard-coded separately from `ORACLE_CUTOFF` in code |
| Q13 | `src/models`, `src/evaluation`, `tests/integration` | Empty stubs (fine as placeholders) |

**Test adequacy.** All 7 tests validate the *produced CSVs*, none exercise logic with synthetic inputs:

| Edge case | Covered? |
|---|---|
| Schema invariants (unique ids/timestamps, nulls, OHLC, positive prices, close=open+1h) | Yes (on real CSV) |
| Anti-leakage (`prev_close <= eventStartTime`, `< endDate`, no target columns) | Yes (on real CSV) |
| Binance regime = 100% agreement; regime/cutoff consistency | Yes (on real CSV) |
| DST-gap contract dropped (`invalid_window`) / 24h ±1h slack | **No** (only visible in printed summary) |
| `classify_oracle` text branches + cutoff fallback | **No** |
| `derive_event_start` fallback (`endDate - horizon`) | **No** |
| Tie / <0.99 / malformed rows | **No** |
| `merge_asof` boundary (candle closes exactly at eventStartTime; gap > 1h) | **No** |
| `get_with_backoff` (429 + Retry-After, 5xx, exhaustion, 451 passthrough) | **No** |
| Raw immutability (`write_raw` refuses overwrite) | **No** |
| OHLCV continuity / partial last candle | **No** |
| Fresh clone (no data) | 6 of 7 tests `pytest.skip` → suite looks green while verifying nothing (by inspection of `_read`) |

---

## 4. Dependency & environment hygiene

Third-party imports in `src/` + `tests/`: `pandas`, `requests`, `pytest`. (`numpy` is transitive via pandas.)

| Package | In requirements.txt | Used | Note |
|---|---|---|---|
| pandas | yes | yes | **unpinned**; installed 3.1.1 (pandas 3 string/datetime semantics differ from 2.x) |
| requests | yes | yes | unpinned (2.34.2) |
| pytest | yes | yes (tests) | dev-only dependency in runtime file (9.2.0) |
| python-dotenv | yes | **no** — no `load_dotenv`/`os.environ` anywhere yet | Unused today; needed for Phase 1B (Neynar). Either keep with a comment or add when first used |
| numpy | no | transitive | fine |
| telethon / Neynar client | no | not yet | add with Phase 1B |

No lockfile, no recorded Python version (venv = 3.13.2).

**.gitignore verification** (via `git check-ignore`):
* `.env`, `.env.*` ignored; `.env.example` correctly un-ignored — OK. `.env` never appears in `git log --all`.
* `data/*` contents ignored except `.gitkeep` — OK (verified for `data/raw`, `data/interim`, `data/processed`).
* `artifacts/models/*` ignored except `.gitkeep` — OK.
* `.DS_Store`, `.idea/`, `.vscode/`, `__pycache__/`, `.pytest_cache/`, `.venv/`, `*.session` — OK.
* **Over-broad generic patterns** copied from a Python template that could silently hide future source: `lib/`, `lib64/`, `downloads/`, `parts/`, `var/`, `build/`, `dist/`, `env/`, `ENV/`, `develop-eggs/` match a directory of that name **at any depth** (confirmed: `src/lib/x.py` and `src/utils/downloads/x.py` are ignored). Plausible future names: `src/lib`, `src/ingestion/downloads`.
* No secret/data gap found. Nothing needed is hidden today.

---

## 5. Data & reproducibility verification

* **`pytest`**: `7 passed in 0.87s` (Python 3.13.2, pytest 9.2.0, run with `-p no:cacheprovider`).
* **Schemas / counts vs ARCHITECTURE:**

| File | Rows | Columns | Span |
|---|---|---|---|
| `sol_ohlcv_1h.csv` | 9,098 | 9 | open 2025-11-17 17:00Z → close 2026-12-01 19:00Z, 0 missing hours |
| `sol_polymarket_1h_baseline.csv` | 8,738 (8,739 raw markets − 1 invalid window) | 21 | eventStart 2025-12-01 18:00Z → 2026-12-01 17:00Z; Up 4,395 / Down 4,343 |
| `sol_polymarket_24h_baseline.csv` | 361 (364 − 3 ties) | 21 | 2025-12-01 17:00Z → 2026-11-30 17:00Z; Up 185 / Down 176 |

  Regimes: 1h `binance` 8,408 / `chainlink_twap60` 330; 24h 348 / 13. `time_gap_seconds` = 0 for every row. All match ARCHITECTURE. Baselines share an identical 21-column schema (no target-hour OHLCV columns).
* **Stage 2 determinism:** ran `build_financial_baseline.main()` with `OUT_DIR` redirected to the session scratchpad and `socket.connect` patched to raise. Result: exit 0, `[assertions] ALL PASSED (0 failures)`, no network attempt (module imports only `json, re, sys, pathlib, pandas`), and all three CSVs **byte-identical** (`cmp`) to `data/processed/`. Repo files untouched (`git status` unchanged).
* **Other data observations:** `market_volume` has 519 NaNs (5.9%) in the 1h baseline; Chainlink-regime 1h agreement with Binance is 318/330 (expected, different oracle).

---

## 6. Findings & prioritized cleanup plan

### CRITICAL — fix before the next phase

| ID | Finding | Evidence | Fix |
|---|---|---|---|
| C1 | **Partial (in-progress) final candle in `sol_ohlcv_1h.csv`.** The ledger's last row (open 18:00Z, close_time 19:00Z) was fetched at 18:40Z (`fetched_at 2026-12-01T18:40:09Z`): 11,644 trades vs a 28.8k median. Baselines are unaffected (latest contract starts 17:00Z), but Phase 2 rolling features over the ledger would consume an unfinished bar, contradicting the "latest fully closed candle" principle | `tail data/processed/sol_ohlcv_1h.csv`; `b_end = min(..., now)` in `fetch_raw_financial.py` | In Stage 2 drop rows with `close_time > raw["fetched_at"]`; add a validator/test; clamp Stage 1 `b_end` to `now.floor("h")`; document in ARCHITECTURE (D2) |
| C2 | **`market_volume` is a look-ahead trap.** Raw Gamma `volume` for closed events is lifetime volume including the target hour and settlement; it's in the baseline next to the `prev_*` features with no warning (and 5.9% NaN) | `BASELINE_COLS` in `build_financial_baseline.py` | Document as audit/metadata-only in ARCHITECTURE; add `market_volume` (and `endDate`, `outcome_up`) to a "never a feature" list enforced in Phase 2 feature code/tests |
| C3 | **Not reproducible by a newcomer / raw data unverifiable.** README is 1 line; no `.env.example`; raw JSON (68 MB, git-ignored) has no checksum manifest, and Stage 1 windows are relative to `now`, so re-running yields a different "locked" dataset | §2 D8–D10; hashes above | Write README (setup, Python version, Stage 1/2/test commands, immutability/`--force`, "raw data is not in git — back it up"); create `.env.example` (3 key names, no values); commit a SHA-256 manifest (e.g. `docs/data_manifest.md`) and back up `data/raw/` off-machine |
| C4 | **Validation gaps vs documented guarantees:** continuity ("gap-checked") only printed; `time_gap_seconds == 0` and hour-alignment not asserted | D1, D3, Q2 | Add to `validate_ohlcv`/`validate_baseline` + tests |
| C5 | **Raw immutability is not crash-safe.** Partial Stage 1 failure leaves a half-written raw set; retry is blocked, and `--force` replaces everything with no backup | Q7 | Stage all three payloads in memory/tmp and move into place together (or write to a timestamped staging dir); make `--force` back up existing raw files |
| C6 | **Tests are vacuous on a fresh clone and don't test logic.** 6/7 skip without data; no synthetic tests for oracle tagging, DST drops, `derive_event_start`, `merge_asof` boundaries, backoff | §3 table | Add `tests/unit` with small synthetic fixtures (and a `conftest.py`); make data-dependent tests fail (not skip) in CI via a marker/env flag |

### HYGIENE — clean up now

1. Rewrite `README.md` (see C3) and create `.env.example`.
2. Move `docs/tasks/TASK_01`, `02_FINALIZE`, `02_PIVOT_BINANCE`, `03`, `03B`, `03C`, `03D`, `03E` → `docs/tasks/archive/`; prepend a one-line "historical — superseded" banner (their `../../` relative paths break one level deeper). Fix and commit (or archive) `CHECKPOINT_01_REPO_AUDIT.md`. Keep `TASK_04` active.
3. Archive `reports/financial_baseline_audit.md` to `reports/archive/` (or delete; git history keeps it) with a "superseded dataset" banner.
4. Update ARCHITECTURE.md: Binance `now` cap (D2), `market_volume` caveat (C2), row counts/drop counts/schema, normalize path notation (D5), mention `reports/`.
5. Pin `requirements.txt` (`pandas==3.1.1`, `requests==2.34.2`, `python-dotenv==1.2.4`) and move `pytest==9.2.0` to `requirements-dev.txt`; record Python 3.13 in README. Decide on `python-dotenv` (keep for Phase 1B or remove until used).
6. `.gitignore`: anchor or remove the generic `lib/ lib64/ downloads/ parts/ var/ build/ dist/ env/ ENV/ develop-eggs/` patterns (e.g. `/build/`, `/dist/`).
7. Delete local debris: `.Rhistory`, `.DS_Store` (root, `src/ingestion/`), `__pycache__/`; remove redundant `docs/.gitkeep`.
8. Move `oracle_cutoff_fallbacks` out of the `drops` dict (Q3); resolve the `seen.discard` quirk (Q4).
9. Share the oracle cutoff constant between code and tests (Q12).
10. Remove `LEGACY_FILES` guard once task specs are archived (Q6) — or keep deliberately and document it.
11. Add a `.gitignore`-safe `data/MANIFEST` pointer in README explaining which files are intentionally untracked.

### OPTIONAL / NICE-TO-HAVE

1. Root `CLAUDE.md` (<100 lines) with hard invariants: `data/raw/` immutable (no `--force` without asking), run `pytest` + Stage 2 before committing, never pool `binance`/`chainlink_twap60` without the flag, chronological splits only, `market_volume`/`endDate`/`outcome_up` never features, no network in Stage 2, secrets only in `.env`.
2. `pyproject.toml` with pytest `pythonpath = ["."]` and editable install to drop the three `sys.path.insert` hacks; run entry points as `python -m src...`.
3. Stage 2: `--raw-dir/--out-dir/--check-only` flags; atomic write-then-validate-then-replace (Q5, Q11).
4. `http.py`: jitter, HTTP-date `Retry-After`, `logging`, configurable timeout, preserve status on exhaustion (Q9).
5. Stage 1: early-stop pagination or incremental append mode (Q8); `--history-days`.
6. Phase 2 note: 24h contracts currently carry only the single preceding 1h candle; richer lookback features must be built from `sol_ohlcv_1h.csv` using only candles with `close_time <= eventStartTime`. `time_gap_seconds` is constant 0 (can be dropped or kept purely as an assertion).
7. Consider an `integration` smoke test (marked, network-gated) for Stage 1 against a 1-day window.

---

### Audit side effects (full disclosure)
No tracked or untracked repo file was modified; the only new file is this report. Running `pytest` and importing the modules may have refreshed git-ignored `.pyc` files under `src/__pycache__`/`tests/__pycache__`. The Stage 2 dry-run wrote its outputs to the session scratchpad, not the repo. `.env` values were never printed (key names only).
