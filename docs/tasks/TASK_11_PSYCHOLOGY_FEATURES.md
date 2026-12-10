# TASK 11 — Phase 2B: Hybrid Psychology Feature Engine (LIWC-22 + Local CryptoBERT)

## 1. Objective
Build a strictly causal, leak-free, deterministic psycholinguistic feature pipeline (`src/features/build_psychology_features.py`) that transforms our locked 1-year X smart-money corpus (`data/processed/x_smart_money_tweets.csv`, 167,614 tweets) into a compact, theory-driven **23-feature hourly matrix** (`data/processed/x_psychology_features.csv`) aligned 1-to-1 with the locked Polymarket hourly target grid (`data/processed/sol_financial_features.csv`).

Combine two orthogonal scoring engines—**LIWC-22** (peer-reviewed psychological dimensions) and **`ElKulako/cryptobert`** (contextual crypto sentiment)—cleanly separated into three feature namespaces (`liwc_*`, `cb_*`, `act_*`) so `TASK_12` can execute a rigorous 4-way ablation against the locked **0.25012** Track A control benchmark.

---

## 2. Non-Negotiable Anti-Leakage & Integrity Invariants
* **Do Not Touch Locked Artifacts:** Never modify Phase 1A `data/raw/*`, `data/CHECKSUMS.sha256`, `data/processed/sol_*`, `data/processed/control_test_predictions.csv`, `data/processed/x_smart_money_tweets.csv`, or `configs/benchmark_split.json`.
* **Hard Ban on Engagement Counts:** Immediately drop `like_count`, `reply_count`, `retweet_count`, and `view_count` when loading `x_smart_money_tweets.csv`. Engagement totals reflect pull-time popularity (future leakage) and MUST NOT enter any score, weight, filter, or output column.
* **Strict Causal Cutoff (`created_at < eventStartTime`):**
  * For every market hour with target start timestamp `T = eventStartTime`, a tweet is eligible for a `W`-hour lookback window **if and only if** `T - W <= created_at < T`.
  * A tweet posted at exact `created_at == T` or later MUST NEVER enter row `T`.
* **Zero Cross-Split Normalization Leakage:**
  * Never compute global means, standard deviations, or quantiles across the full dataset.
  * Rolling z-scores (`act_volume_zscore_1h_168h`) must use strictly past hours `[T - 168h, T)`.
  * Never backward-fill (`bfill`) missing windows; preserve genuine `NaN`s for `TASK_12` to handle strictly inside the `train` split.
* **Zero Peeking at Validation or Test Targets:**
  * Diagnostic target correlations in `reports/x_psychology_features_audit.md` MUST be computed strictly on the `train` split defined in `configs/benchmark_split.json`—never on `val`, `test`, or `chainlink`.
* **Two-Stage Caching & Offline Determinism:**
  * Expensive tweet-level scoring (Stage 1A: LIWC-22; Stage 1B: CryptoBERT) writes cached intermediate tables (`data/interim/x_tweets_liwc22.csv` and `data/interim/x_tweets_cryptobert.csv`) atomically.
  * Stage 2 (`--offline`) rebuilds `data/processed/x_psychology_features.csv` and `reports/x_psychology_features_audit.md` strictly from those cached tweet scores + `x_smart_money_tweets.csv` + `sol_financial_features.csv` + `configs/benchmark_split.json`, with **zero network/model calls** and **byte-identical output across repeat runs**.

---

## 3. Pre-Registered Architecture & Pipeline Stages

CLI entry point: `python -m src.features.build_psychology_features`
Flags:
* `--stage {all,liwc,cryptobert,aggregate}` (default `all`)
* `--offline`: Equivalent to `--stage aggregate`; requires cached `x_tweets_liwc22.csv` and `x_tweets_cryptobert.csv`, makes zero external/model calls.
* `--liwc-cli-path <path>`: Optional explicit path to `LIWC-22-cli` binary.
* `--liwc-csv <path>`: Optional path to an externally exported LIWC-22 GUI CSV (fallback if `LIWC-22-cli` binary is not installed).
* `--batch-size`: Default `128` for CryptoBERT inference.
* `--force`: Recompute cached tweet-level score files even if valid caches already exist.

### Stage 1A — LIWC-22 Tweet Scoring (`data/interim/x_tweets_liwc22.csv`)
1. Export a clean, engagement-free 2-column staging file `data/interim/x_tweets_for_liwc_input.csv` containing strictly `tweet_id,text` (UTF-8, sanitized embedded newlines/tabs replaced with single spaces so every tweet is one clean CSV row).
2. **CLI Execution & Fallback:**
   * Auto-detect `LIWC-22-cli` via `shutil.which("LIWC-22-cli")` or standard macOS app paths (or `--liwc-cli-path`).
   * If available, invoke via `subprocess.run`:
     `LIWC-22-cli --mode wc --input data/interim/x_tweets_for_liwc_input.csv --row-id-indices 1 --column-indices 2 --output <tmp_liwc_raw.csv>`
   * If `LIWC-22-cli` is not installed (or license server / desktop app is not open), print clear instructions telling the user either (a) open the LIWC-22 desktop app and re-run, or (b) run LIWC-22 GUI on `data/interim/x_tweets_for_liwc_input.csv` and pass `--liwc-csv <exported.csv>`, then exit cleanly without corrupting files.
3. **Validation & Canonical Cache (`data/interim/x_tweets_liwc22.csv`):**
   * Verify exact 1-to-1 `tweet_id` alignment across all 167,614 tweets (zero missing or duplicate IDs).
   * Retain strictly `tweet_id`, `WC` (word count), and the **10 pre-registered raw percentage categories**:
     `tone_pos`, `tone_neg`, `emo_anx`, `emo_anger`, `certitude`, `tentat`, `cogproc`, `risk`, `reward`, `focusfuture`.
   * *(Mathematical note: Intentionally use raw percentage categories `tone_pos` and `tone_neg` rather than the nonlinear `Tone` summary percentile so word-count-weighted pooling across multi-hour windows is mathematically identical to scoring the concatenated window as one long document.)*
   * Sort ascending by `tweet_id` and write atomically.

### Stage 1B — Local `CryptoBERT` Tweet Scoring (`data/interim/x_tweets_cryptobert.csv`)
1. Load `ElKulako/cryptobert` via Hugging Face `transformers` (`AutoTokenizer.from_pretrained("ElKulako/cryptobert", use_fast=True)` and `AutoModelForSequenceClassification.from_pretrained("ElKulako/cryptobert")`). Check and add `torch` / `transformers` to `.venv` and `requirements.txt` if needed.
2. **Label Mapping Verification:** Read `model.config.id2label` dynamically (never hardcode indices); assert that case-insensitive labels `bearish`, `neutral`, and `bullish` are all present.
3. **Apple Silicon Inference:**
   * Select device automatically: `mps` if `torch.backends.mps.is_available()`, else `cpu`.
   * Run in `model.eval()` and `torch.inference_mode()` with `max_length=128`, `truncation=True`, `padding=True` (128 is the model's trained sequence length ceiling).
   * Process tweets in deterministic order (sorted by `tweet_id`), logging progress every 10,000 tweets.
4. **Canonical Cache (`data/interim/x_tweets_cryptobert.csv`):**
   * Columns: `tweet_id`, `cb_p_bearish`, `cb_p_neutral`, `cb_p_bullish`, `cb_net` (`cb_p_bullish - cb_p_bearish`), `cb_polarity` (`1.0 - cb_p_neutral`).
   * Assert exact 167,614-row alignment, probabilities sum to `1.0 ± 1e-4`, and `cb_net` in `[-1.0, 1.0]`. Write atomically.

### Stage 2 — Strictly Causal Hourly Aggregation (`data/processed/x_psychology_features.csv`)
Join `x_smart_money_tweets.csv` (strictly `tweet_id`, `created_at`, `author_id`, `is_seed_anchor`, `is_reply` — engagement columns dropped), `x_tweets_liwc22.csv`, and `x_tweets_cryptobert.csv`.

Align to the exact market hour grid of `data/processed/sol_financial_features.csv` (preserving exact row count, `eventStartTime`, `regime`, and `split` join keys). Using fast vectorized `np.searchsorted` / prefix-sum or left-closed/right-open window slicing (`T - W <= created_at < T`), compute **exactly 23 pre-registered features**:

#### Namespace 1: `liwc_*` (11 Features — Word-Count-Weighted Validated Psychology)
For every causal window `W`, define exact word-count-weighted pooling over tweets `i` in `[T - W, T)`:
`pooled(c, W) = sum(WC_i * c_i) / sum(WC_i)` (yielding `NaN` only if `sum(WC_i) == 0`).
* **6-Hour Core Psychological State** (`[T - 6h, T)`, ~110 tweets, ~1,500+ words — safely above LIWC's reliability floor):
  1. `liwc_tone_net_6h`: `pooled(tone_pos, 6h) - pooled(tone_neg, 6h)`
  2. `liwc_emo_anx_6h`: `pooled(emo_anx, 6h)` (anxiety / fear)
  3. `liwc_emo_anger_6h`: `pooled(emo_anger, 6h)` (frustration / capitulation)
  4. `liwc_certitude_6h`: `pooled(certitude, 6h)` (conviction / overconfidence)
  5. `liwc_tentat_6h`: `pooled(tentat, 6h)` (hedging / epistemic uncertainty)
  6. `liwc_cogproc_6h`: `pooled(cogproc, 6h)` (cognitive load / analytical strain)
  7. `liwc_risk_6h`: `pooled(risk, 6h)` (risk orientation)
  8. `liwc_reward_6h`: `pooled(reward, 6h)` (reward orientation)
  9. `liwc_focusfuture_6h`: `pooled(focusfuture, 6h)` (forward-looking horizon)
* **Psychological Regime Shocks (6h minus 24h causal baseline):**
  10. `liwc_tone_shock_6h_24h`: `liwc_tone_net_6h - (pooled(tone_pos, 24h) - pooled(tone_neg, 24h))`
  11. `liwc_anx_shock_6h_24h`: `liwc_emo_anx_6h - pooled(emo_anx, 24h)`

#### Namespace 2: `cb_*` (8 Features — Author-Equalized CryptoBERT Sentiment)
Define **author-equalized mean** in `[T - W, T)`: first average `cb_net` per unique active `author_id`, then take the unweighted mean across active authors (`NaN` if 0 active authors).
  12. `cb_net_author_eq_1h`: author-equalized `cb_net` over `[T - 1h, T)`
  13. `cb_net_author_eq_3h`: author-equalized `cb_net` over `[T - 3h, T)`
  14. `cb_net_author_eq_24h`: author-equalized `cb_net` over `[T - 24h, T)`
  15. `cb_net_shock_1h_24h`: `cb_net_author_eq_1h - cb_net_author_eq_24h` (fast directional shift)
  16. `cb_net_shock_3h_24h`: `cb_net_author_eq_3h - cb_net_author_eq_24h` (medium directional shift)
  17. `cb_disagreement_3h`: sample std (`ddof=1`) of per-author mean `cb_net` across active authors in `[T - 3h, T)` (`NaN` if `< 2` active authors)
  18. `cb_orig_net_6h`: author-equalized `cb_net` restricted strictly to original posts (`is_reply == False`) in `[T - 6h, T)`
  19. `cb_anchor_minus_insider_6h`: author-equalized `cb_net` of `is_seed_anchor == True` minus author-equalized `cb_net` of `is_seed_anchor == False` over `[T - 6h, T)` (`NaN` if either group has 0 tweets)

#### Namespace 3: `act_*` (4 Features — Attention & Conversation Structure)
  20. `act_tweet_count_1h`: `log1p(count)` of insider tweets in `[T - 1h, T)` (`0.0` when 0 tweets)
  21. `act_unique_authors_3h`: count of distinct active insiders in `[T - 3h, T)` (`0` when 0 tweets)
  22. `act_volume_zscore_1h_168h`: causal rolling z-score of raw 1h tweet count vs. strictly prior 168 hourly bins `[T - 168h, T)` (`min_periods=24`, computed on the continuous hourly tweet count series including the 48h warmup before `train_start`; `0.0` if rolling std == 0, `NaN` only if `< 24` prior hours exist)
  23. `act_reply_share_3h`: fraction of tweets in `[T - 3h, T)` with `is_reply == True` (`NaN` if 0 tweets)

---

## 4. Artifacts Generated (Atomic Writes)
1. `data/interim/x_tweets_liwc22.csv` (cached per-tweet LIWC-22 scores)
2. `data/interim/x_tweets_cryptobert.csv` (cached per-tweet CryptoBERT scores)
3. `data/processed/x_psychology_features.csv` (aligned hourly matrix: join keys `eventStartTime`, `regime`, `split` + 23 features)
4. `reports/x_psychology_features_audit.md`:
   * **LIWC-22 Psychometric Audit:** matched tweets (`167,614`), mean/median `WC` per tweet, and median/5th-percentile pooled words in 6h and 24h windows (explicitly verifying we clear LIWC's 50-word reliability floor!).
   * **CryptoBERT Audit:** model ID, device (`mps`/`cpu`), inference time, class share (% Bearish / Neutral / Bullish), and summary quantiles of `cb_net`.
   * **Feature Completeness & Distribution Table:** `NaN %`, mean, std, min, max per feature broken down by split (`train`, `val`, `test`, `chainlink`).
   * **Train-Only Sanity Diagnostics (Strictly `train` Split Only — Zero Val/Test Peeking):** univariate Spearman/Pearson correlation of each of the 23 features with `outcome_up` and realized 1h volatility, plus top inter-feature correlations (verifying LIWC-22 and CryptoBERT are genuinely complementary rather than redundant).
   * **Anti-Leakage Checklist & Methodological Disclosures:** engagement columns dropped, strict `< eventStartTime` cutoff verified, static follow-graph selection look-ahead noted, LIWC-22 non-commercial academic license noted.

---

## 5. Unit Tests (`tests/unit/test_psychology_features.py`)
* **`@pytest.mark.synthetic` (100% offline, zero model downloads, zero LIWC binary calls):**
  * **Boundary Cutoff Test:** A tweet at `created_at == eventStartTime` or `eventStartTime + 1s` has ZERO effect on row `T` and enters row `T + 1h`.
  * **Future-Mutation Invariance Test:** Arbitrarily mutating or deleting all tweets with `created_at >= T` leaves every one of the 23 features on row `T` bit-for-bit identical.
  * **Word-Count Weighted LIWC Exactness Test:** Verifies a 2-word tweet (`emo_anx=50.0`) + a 98-word tweet (`emo_anx=0.0`) pools to exactly `1.0`, not `25.0`.
  * **Author-Equalization Exactness Test:** Verifies 1 author posting 50 tweets (`cb_net=-1.0`) + 1 author posting 1 tweet (`cb_net=+1.0`) yields `cb_net_author_eq == 0.0` (not `-0.96`).
  * **Engagement-Column Ban Test:** Mutating or nulling `like_count`/`reply_count`/`retweet_count`/`view_count` produces bit-identical features, and no engagement column appears in output.
  * **Causal Rolling Z-Score Test:** Confirms `act_volume_zscore_1h_168h` at hour `T` depends strictly on `[T - 168h, T)` and is unaffected by spikes at `T` or later.
  * **Offline Determinism Test:** Two `--offline` rebuilds produce byte-identical `x_psychology_features.csv` and audit report.
* **`@pytest.mark.data` (runs on generated files, skips cleanly if absent):**
  * Verifies exact row count and 1-to-1 `eventStartTime` alignment with `data/processed/sol_financial_features.csv`.
  * Verifies exact 23 feature columns, zero `inf`/`-inf`, valid numerical bounds (`cb_net` in `[-1, 1]`, `act_reply_share_3h` in `[0, 1]`), and median 6h pooled word count `>= 50`.
  * Verifies no engagement columns and zero `TWITTERAPI_IO_KEY` string leakage.

---

## 6. Verification Checklist (Must Pass Before Completion)
1. **Stage A (Environment & Code First):** Implement `src/features/build_psychology_features.py` and `tests/unit/test_psychology_features.py`, check `LIWC-22-cli` availability and `torch`/`transformers` (MPS support), and pass all synthetic tests before running full scoring.
2. **Stage B (Full Local Scoring & Aggregation):**
   * Run Stage 1A (LIWC-22 scoring via CLI—or report clearly if GUI export fallback is needed).
   * Run Stage 1B (local `ElKulako/cryptobert` inference on Apple Silicon MPS/CPU).
   * Run Stage 2 (`--offline` aggregation twice to verify byte-identical SHA-256 of `data/processed/x_psychology_features.csv` and `reports/x_psychology_features_audit.md`).
3. Run `pytest` — all 148 existing tests PLUS all new `test_psychology_features.py` tests pass with 0 failures and 0 skipped.
4. Run `shasum -a 256 -c data/CHECKSUMS.sha256` — all 6 Phase 1A files remain `OK`.
5. Update `docs/ARCHITECTURE.md` and `README.md` (and `requirements.txt` if `torch`/`transformers` were added), do **not** commit automatically, and paste the key audit tables (LIWC pooled word counts, CryptoBERT class shares, feature NaN %, and train-only correlation summary) for Architect review.