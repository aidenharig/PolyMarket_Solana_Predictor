"""TASK_11 (Phase 2B): hybrid psychology features (LIWC-22 + local CryptoBERT) on the 1h market grid.

    python -m src.features.build_psychology_features                    # all stages; valid tweet caches are reused
    python -m src.features.build_psychology_features --stage liwc       # Stage 1A: LIWC-22 per-tweet scores
    python -m src.features.build_psychology_features --stage cryptobert # Stage 1B: CryptoBERT per-tweet scores
    python -m src.features.build_psychology_features --offline          # Stage 2 only, from the cached scores

A tweet enters the W-hour window of market hour T = eventStartTime iff T - W <= created_at < T.
Engagement counts are never read. Stage 2 is deterministic and imports no model, network or LIWC code.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from src.utils.polymarket import BANNED_FEATURE_COLS, X_CORPUS_WARMUP, X_POST_HOC_COLS

ROOT = Path(__file__).resolve().parents[2]

LIWC_CATEGORIES = ["tone_pos", "tone_neg", "emo_anx", "emo_anger", "certitude", "tentat", "cogproc", "risk", "reward",
                   "focusfuture"]
LIWC_CACHE_COLS = ["tweet_id", "WC", *LIWC_CATEGORIES]
CB_PROB_COLS = ["cb_p_bearish", "cb_p_neutral", "cb_p_bullish"]
CB_CACHE_COLS = ["tweet_id", *CB_PROB_COLS, "cb_net", "cb_polarity"]
CORPUS_META_COLS = ["tweet_id", "created_at", "author_id", "is_seed_anchor", "is_reply"]
KEY_COLS = ["eventStartTime", "regime", "split"]
SPLIT_NAMES = ("train", "val", "test", "chainlink")

LIWC_STATE_COLS = ["emo_anx", "emo_anger", "certitude", "tentat", "cogproc", "risk", "reward", "focusfuture"]
LIWC_FEATURES = ["liwc_tone_net_6h", *[f"liwc_{c}_6h" for c in LIWC_STATE_COLS], "liwc_tone_shock_6h_24h",
                 "liwc_anx_shock_6h_24h"]
CB_FEATURES = ["cb_net_author_eq_1h", "cb_net_author_eq_3h", "cb_net_author_eq_24h", "cb_net_shock_1h_24h",
               "cb_net_shock_3h_24h", "cb_disagreement_3h", "cb_orig_net_6h", "cb_anchor_minus_insider_6h"]
ACT_FEATURES = ["act_tweet_count_1h", "act_unique_authors_3h", "act_volume_zscore_1h_168h", "act_reply_share_3h"]
FEATURE_COLS = LIWC_FEATURES + CB_FEATURES + ACT_FEATURES

CB_MODEL_ID = "ElKulako/cryptobert"
CB_REVISION = "9e37c910fe87727cb842a9ac55c6388256fe0f15"  # pinned so a re-score uses the same weights
CB_MAX_LENGTH = 128
CB_DEFAULT_BATCH = 128
CB_PROGRESS_EVERY = 10_000

ZSCORE_HOURS = 168
ZSCORE_MIN_HOURS = 24
RELIABILITY_FLOOR_WORDS = 50
HOUR_NS = 3_600_000_000_000

LIWC_APP_PATHS = (Path("/Applications/LIWC-22.app/Contents/MacOS/LIWC-22-cli"),
                  Path.home() / "Applications/LIWC-22.app/Contents/MacOS/LIWC-22-cli")
_LINE_BREAKS = re.compile("[\r\n\t\x0b\x0c\x00\x85  ]+")
_HAS_WORD_CHAR = re.compile(r"[^\W_]")  # any Unicode letter or digit


@dataclass(frozen=True)
class Paths:
    corpus: Path = ROOT / "data" / "processed" / "x_smart_money_tweets.csv"
    grid: Path = ROOT / "data" / "processed" / "sol_1h_financial_features.csv"
    split: Path = ROOT / "configs" / "benchmark_split.json"
    liwc_input: Path = ROOT / "data" / "interim" / "x_tweets_for_liwc_input.csv"
    liwc_cache: Path = ROOT / "data" / "interim" / "x_tweets_liwc22.csv"
    liwc_meta: Path = ROOT / "data" / "interim" / "x_tweets_liwc22.meta.json"
    cb_cache: Path = ROOT / "data" / "interim" / "x_tweets_cryptobert.csv"
    cb_meta: Path = ROOT / "data" / "interim" / "x_tweets_cryptobert.meta.json"
    features: Path = ROOT / "data" / "processed" / "x_psychology_features.csv"
    report: Path = ROOT / "reports" / "x_psychology_features_audit.md"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_csv_atomic(path: Path, df: pd.DataFrame) -> None:
    write_atomic(path, df.to_csv(index=False, lineterminator="\n"))


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# ------------------------------------------------------------------ corpus loading (engagement never read)
def _check_unique_ids(ids: pd.Series, what: str) -> None:
    if ids.duplicated().any():
        raise ValueError(f"{what}: {int(ids.duplicated().sum())} duplicate tweet_id values")


def load_texts(path: Path) -> pd.DataFrame:
    """tweet_id, text sorted ascending by tweet_id. keep_default_na=False: "null" is a real tweet."""
    df = pd.read_csv(path, usecols=["tweet_id", "text"], dtype=str, keep_default_na=False)
    _check_unique_ids(df["tweet_id"], "corpus")
    return df.sort_values("tweet_id", key=lambda s: s.astype("int64"), kind="mergesort").reset_index(drop=True)


def load_tweet_meta(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, usecols=CORPUS_META_COLS, dtype=str, keep_default_na=False)
    _check_unique_ids(df["tweet_id"], "corpus")
    for col in ("is_seed_anchor", "is_reply"):
        flags = df[col].map({"True": True, "False": False})
        if flags.isna().any():
            raise ValueError(f"corpus column {col} has values other than True/False")
        df[col] = flags.astype(bool)
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True, format="ISO8601").dt.as_unit("ns")
    return df[CORPUS_META_COLS]


# ------------------------------------------------------------------ Stage 1A: LIWC-22
def sanitize_text(text: str) -> str:
    return _LINE_BREAKS.sub(" ", text)


def find_liwc_cli(explicit: str | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.is_file() else None
    found = shutil.which("LIWC-22-cli")
    if found:
        return Path(found)
    return next((p for p in LIWC_APP_PATHS if p.is_file()), None)


def _liwc_help(reason: str, input_path: Path) -> str:
    return (f"LIWC-22 scoring could not run: {reason}\nNo cache was written. Either:\n"
            "  (a) open the LIWC-22 desktop app (it serves the license) and re-run, or\n"
            f"  (b) run the LIWC-22 GUI on {input_path} (row ID = tweet_id, text = text) and re-run with "
            "--liwc-csv <exported.csv>")


def run_liwc_cli(cli: Path, input_path: Path, output_path: Path) -> None:
    # Absolute paths: LIWC-22-cli throws a NullPointerException on a bare relative file name.
    cmd = [str(cli), "--mode", "wc", "--input", str(input_path.resolve()), "--row-id-indices", "1",
           "--column-indices", "2", "--output", str(output_path.resolve())]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    except OSError as exc:
        raise SystemExit(_liwc_help(f"cannot execute {cli} ({exc})", input_path)) from exc
    if result.returncode != 0 or not output_path.exists() or output_path.stat().st_size == 0:
        tail = (result.stderr or result.stdout or "").strip()[-800:]
        raise SystemExit(_liwc_help(f"exit code {result.returncode}\n{tail}", input_path))


def canonicalize_liwc(raw: pd.DataFrame, texts: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Raw LIWC export -> one row per corpus tweet (sorted by tweet_id).

    LIWC-22 omits rows in which it finds no words (emoji-only, punctuation-only, blank). Those are restored with
    WC = 0, so they carry zero weight in pooling. An omitted tweet containing any letter or digit is an error.
    """
    id_col = "Row ID" if "Row ID" in raw.columns else "tweet_id"
    missing_cols = [c for c in [id_col, "WC", *LIWC_CATEGORIES] if c not in raw.columns]
    if missing_cols:
        raise ValueError(f"LIWC output lacks columns: {missing_cols}")
    ids = raw[id_col].astype(str)
    _check_unique_ids(ids, "LIWC output")
    unknown = ~ids.isin(texts["tweet_id"])
    if unknown.any():
        raise ValueError(f"LIWC output has {int(unknown.sum())} row IDs that are not corpus tweet_ids "
                         "(was tweet_id selected as the row ID column?)")
    omitted = texts[~texts["tweet_id"].isin(ids)]
    lost = omitted[omitted["text"].map(lambda t: bool(_HAS_WORD_CHAR.search(t))).astype(bool)]
    if len(lost):
        raise ValueError(f"LIWC output is missing {len(lost)} tweets that contain words, e.g. tweet_id "
                         f"{lost['tweet_id'].head(5).tolist()}")
    scored = raw[["WC", *LIWC_CATEGORIES]].apply(pd.to_numeric).set_axis(ids.to_numpy(), axis=0)
    full = scored.reindex(texts["tweet_id"].to_numpy())
    full.loc[omitted["tweet_id"].to_numpy()] = 0
    full.insert(0, "tweet_id", full.index)
    full = full.reset_index(drop=True)
    _validate_liwc(full, texts["tweet_id"])
    full["WC"] = full["WC"].astype("int64")
    return full[LIWC_CACHE_COLS], len(omitted)


def _validate_liwc(df: pd.DataFrame, ids: pd.Series) -> None:
    if list(df.columns) != LIWC_CACHE_COLS:
        raise ValueError(f"LIWC cache columns must be {LIWC_CACHE_COLS}")
    if df["tweet_id"].tolist() != ids.tolist():
        raise ValueError("LIWC cache tweet_ids do not align 1:1 with the corpus")
    values = df[["WC", *LIWC_CATEGORIES]].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("LIWC cache has missing, infinite or negative values")
    if (df[LIWC_CATEGORIES].to_numpy(dtype=float) > 100).any():
        raise ValueError("LIWC category percentages exceed 100")


def load_liwc_cache(path: Path, ids: pd.Series) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"tweet_id": str})
    _validate_liwc(df, ids)
    return df


def run_liwc_stage(paths: Paths, cli_path: str | None = None, liwc_csv: str | None = None,
                   force: bool = False) -> None:
    texts = load_texts(paths.corpus)
    if not force and not liwc_csv and paths.liwc_cache.exists():
        try:
            load_liwc_cache(paths.liwc_cache, texts["tweet_id"])
            print(f"LIWC: valid cache at {paths.liwc_cache.name}; skipping (--force to recompute)")
            return
        except ValueError as exc:
            print(f"LIWC: existing cache is invalid ({exc}); recomputing")

    staging = texts.assign(text=texts["text"].map(sanitize_text))
    write_csv_atomic(paths.liwc_input, staging)
    read = dict(dtype={"Row ID": str, "tweet_id": str}, encoding="utf-8-sig")
    started = time.time()
    if liwc_csv:
        raw, source = pd.read_csv(liwc_csv, **read), "external_gui_csv"
    else:
        cli = find_liwc_cli(cli_path)
        if cli is None:
            raise SystemExit(_liwc_help("LIWC-22-cli was not found", paths.liwc_input))
        print(f"LIWC: scoring {len(texts):,} tweets with {cli}", flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "liwc_raw.csv"
            run_liwc_cli(cli, paths.liwc_input, out)
            raw, source = pd.read_csv(out, **read), "liwc22_cli"
    cache, restored = canonicalize_liwc(raw, texts)
    write_csv_atomic(paths.liwc_cache, cache)
    meta = {"source": source, "tweets": len(cache), "wordless_rows_restored": restored,
            "seconds": round(time.time() - started, 1)}
    write_atomic(paths.liwc_meta, json.dumps(meta, indent=2, sort_keys=True) + "\n")
    print(f"LIWC: {len(cache):,} tweets -> {paths.liwc_cache.name} ({restored} wordless rows restored as WC=0)")


# ------------------------------------------------------------------ Stage 1B: CryptoBERT
def label_indices(id2label: dict) -> list[int]:
    """Model output indices in (bearish, neutral, bullish) order, read from the model config."""
    by_name = {str(label).lower(): int(index) for index, label in id2label.items()}
    missing = [n for n in ("bearish", "neutral", "bullish") if n not in by_name]
    if missing:
        raise ValueError(f"model labels {sorted(by_name)} lack {missing}")
    return [by_name["bearish"], by_name["neutral"], by_name["bullish"]]


def build_cb_cache(ids: pd.Series, probs: np.ndarray) -> pd.DataFrame:
    """probs: (n, 3) in (bearish, neutral, bullish) order."""
    df = pd.DataFrame(probs, columns=CB_PROB_COLS)
    df.insert(0, "tweet_id", ids.to_numpy())
    df["cb_net"] = df["cb_p_bullish"] - df["cb_p_bearish"]
    df["cb_polarity"] = 1.0 - df["cb_p_neutral"]
    _validate_cb(df, ids)
    return df[CB_CACHE_COLS]


def _validate_cb(df: pd.DataFrame, ids: pd.Series) -> None:
    if list(df.columns) != CB_CACHE_COLS:
        raise ValueError(f"CryptoBERT cache columns must be {CB_CACHE_COLS}")
    if df["tweet_id"].tolist() != ids.tolist():
        raise ValueError("CryptoBERT cache tweet_ids do not align 1:1 with the corpus")
    if not np.isfinite(df[CB_CACHE_COLS[1:]].to_numpy(dtype=float)).all():
        raise ValueError("CryptoBERT cache has missing or infinite values")
    if (np.abs(df[CB_PROB_COLS].sum(axis=1) - 1.0) > 1e-4).any():
        raise ValueError("CryptoBERT probabilities do not sum to 1")
    if (df["cb_net"].abs() > 1.0).any():
        raise ValueError("cb_net outside [-1, 1]")


def load_cb_cache(path: Path, ids: pd.Series) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"tweet_id": str})
    _validate_cb(df, ids)
    return df


def run_cryptobert_stage(paths: Paths, batch_size: int = CB_DEFAULT_BATCH, force: bool = False) -> None:
    texts = load_texts(paths.corpus)
    if not force and paths.cb_cache.exists():
        try:
            load_cb_cache(paths.cb_cache, texts["tweet_id"])
            print(f"CryptoBERT: valid cache at {paths.cb_cache.name}; skipping (--force to recompute)")
            return
        except ValueError as exc:
            print(f"CryptoBERT: existing cache is invalid ({exc}); recomputing")

    import torch
    import transformers
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(CB_MODEL_ID, revision=CB_REVISION, use_fast=True)
    model = AutoModelForSequenceClassification.from_pretrained(CB_MODEL_ID, revision=CB_REVISION,
                                                               use_safetensors=True)
    order = label_indices(model.config.id2label)
    model.eval().to(device)

    n = len(texts)
    probs = np.empty((n, 3), dtype=np.float64)
    all_texts = texts["text"].tolist()
    print(f"CryptoBERT: scoring {n:,} tweets on {device} (batch {batch_size})", flush=True)
    started, next_log = time.time(), CB_PROGRESS_EVERY
    with torch.inference_mode():
        for start in range(0, n, batch_size):
            batch = all_texts[start:start + batch_size]
            encoded = tokenizer(batch, max_length=CB_MAX_LENGTH, truncation=True, padding=True,
                                return_tensors="pt").to(device)
            output = torch.softmax(model(**encoded).logits, dim=-1).cpu().numpy()
            probs[start:start + len(batch)] = output[:, order]
            done = start + len(batch)
            if done >= next_log or done == n:
                rate = done / (time.time() - started)
                print(f"CryptoBERT: {done:,}/{n:,} ({rate:.0f} tweets/s, ~{(n - done) / rate / 60:.0f} min left)",
                      flush=True)
                next_log += CB_PROGRESS_EVERY
    seconds = time.time() - started
    write_csv_atomic(paths.cb_cache, build_cb_cache(texts["tweet_id"], probs))
    meta = {"model_id": CB_MODEL_ID, "revision": CB_REVISION, "device": device, "seconds": round(seconds, 1),
            "batch_size": batch_size, "max_length": CB_MAX_LENGTH, "tweets": n, "torch": torch.__version__,
            "transformers": transformers.__version__}
    write_atomic(paths.cb_meta, json.dumps(meta, indent=2, sort_keys=True) + "\n")
    print(f"CryptoBERT: {n:,} tweets -> {paths.cb_cache.name} in {seconds / 60:.1f} min")


# ------------------------------------------------------------------ Stage 2: causal aggregation (pure)
def _to_ns(times) -> np.ndarray:
    index = pd.DatetimeIndex(times)
    if index.tz is None:
        raise ValueError("timestamps must be timezone-aware UTC")
    return index.tz_convert("UTC").as_unit("ns").asi8


def window_bounds(sorted_ns: np.ndarray, grid_ns: np.ndarray, hours: int) -> tuple[np.ndarray, np.ndarray]:
    """Slice [lo, hi) of tweets with T - hours <= created_at < T, for every T."""
    lo = np.searchsorted(sorted_ns, grid_ns - hours * HOUR_NS, side="left")
    hi = np.searchsorted(sorted_ns, grid_ns, side="left")
    return lo, hi


def pooled_word_counts(tweets: pd.DataFrame, grid_times, hours: int) -> np.ndarray:
    """Total LIWC words in each row's lookback window."""
    ordered = tweets.sort_values("created_at", kind="mergesort")
    lo, hi = window_bounds(_to_ns(ordered["created_at"]), _to_ns(grid_times), hours)
    total = np.concatenate([[0], np.cumsum(ordered["WC"].to_numpy(dtype="int64"))])
    return total[hi] - total[lo]


def _author_means(authors: np.ndarray, values: np.ndarray) -> np.ndarray:
    _, inverse = np.unique(authors, return_inverse=True)
    return np.bincount(inverse, weights=values) / np.bincount(inverse)


def _author_eq(authors: np.ndarray, values: np.ndarray) -> float:
    return float(_author_means(authors, values).mean()) if len(values) else np.nan


def hourly_volume_zscore(sorted_ns: np.ndarray, grid_ns: np.ndarray, series_start_ns: int) -> np.ndarray:
    """z-score of the [T-1h, T) tweet count against the hourly bins in [T-168h, T), from the series start on."""
    offsets = grid_ns - series_start_ns
    if (offsets % HOUR_NS).any() or (offsets < 0).any():
        raise ValueError("grid hours must be whole hours at or after the start of the tweet series")
    n_bins = int(offsets.max() // HOUR_NS)
    bins = (sorted_ns - series_start_ns) // HOUR_NS
    counts = np.bincount(bins[(bins >= 0) & (bins < n_bins)], minlength=n_bins)
    out = np.full(len(grid_ns), np.nan)
    for i, end in enumerate(offsets // HOUR_NS):
        window = counts[max(0, end - ZSCORE_HOURS):end]
        if len(window) < ZSCORE_MIN_HOURS:
            continue
        std = window.std(ddof=1)
        out[i] = 0.0 if std == 0 else (window[-1] - window.mean()) / std
    return out


def compute_features(tweets: pd.DataFrame, grid_times, series_start: pd.Timestamp) -> pd.DataFrame:
    """The 23 features for every market hour T, each using only tweets with created_at < T.

    tweets: created_at (UTC), tweet_id, author_id, is_seed_anchor, is_reply, WC, LIWC categories, cb_net.
    """
    ordered = tweets.sort_values(["created_at", "tweet_id"], kind="mergesort")
    times, grid = _to_ns(ordered["created_at"]), _to_ns(grid_times)
    authors = pd.factorize(ordered["author_id"])[0]
    anchor = ordered["is_seed_anchor"].to_numpy(dtype=bool)
    reply = ordered["is_reply"].to_numpy(dtype=bool)
    net = ordered["cb_net"].to_numpy(dtype=float)
    words = ordered["WC"].to_numpy(dtype=float)
    weighted = {c: words * ordered[c].to_numpy(dtype=float) for c in LIWC_CATEGORIES}
    bounds = {w: window_bounds(times, grid, w) for w in (1, 3, 6, 24)}

    rows = []
    for i in range(len(grid)):
        win = {w: slice(lo[i], hi[i]) for w, (lo, hi) in bounds.items()}
        for s in win.values():
            if s.stop > s.start and times[s.stop - 1] >= grid[i]:
                raise AssertionError("causal cutoff violated: a tweet at or after eventStartTime entered a window")

        def pooled(category: str, hours: int) -> float:
            total = words[win[hours]].sum()
            return float(weighted[category][win[hours]].sum() / total) if total > 0 else np.nan

        row = {f"liwc_{c}_6h": pooled(c, 6) for c in LIWC_STATE_COLS}
        row["liwc_tone_net_6h"] = pooled("tone_pos", 6) - pooled("tone_neg", 6)
        row["liwc_tone_shock_6h_24h"] = row["liwc_tone_net_6h"] - (pooled("tone_pos", 24) - pooled("tone_neg", 24))
        row["liwc_anx_shock_6h_24h"] = row["liwc_emo_anx_6h"] - pooled("emo_anx", 24)

        for hours in (1, 3, 24):
            row[f"cb_net_author_eq_{hours}h"] = _author_eq(authors[win[hours]], net[win[hours]])
        row["cb_net_shock_1h_24h"] = row["cb_net_author_eq_1h"] - row["cb_net_author_eq_24h"]
        row["cb_net_shock_3h_24h"] = row["cb_net_author_eq_3h"] - row["cb_net_author_eq_24h"]
        s3, s6 = win[3], win[6]
        means_3h = _author_means(authors[s3], net[s3]) if s3.stop > s3.start else np.array([])
        row["cb_disagreement_3h"] = float(means_3h.std(ddof=1)) if len(means_3h) >= 2 else np.nan
        original = ~reply[s6]
        row["cb_orig_net_6h"] = _author_eq(authors[s6][original], net[s6][original])
        is_anchor = anchor[s6]
        row["cb_anchor_minus_insider_6h"] = (_author_eq(authors[s6][is_anchor], net[s6][is_anchor])
                                             - _author_eq(authors[s6][~is_anchor], net[s6][~is_anchor]))

        s1 = win[1]
        row["act_tweet_count_1h"] = float(np.log1p(s1.stop - s1.start))
        row["act_unique_authors_3h"] = len(means_3h)
        row["act_reply_share_3h"] = float(reply[s3].mean()) if s3.stop > s3.start else np.nan
        rows.append(row)

    out = pd.DataFrame(rows)
    out["act_volume_zscore_1h_168h"] = hourly_volume_zscore(times, grid, _to_ns([series_start])[0])
    return out[FEATURE_COLS]


def load_split_config(path: Path) -> dict:
    splits = _read_json(path)["splits"]
    return {name: (pd.Timestamp(splits[name]["eventStartTime_start"]),
                   pd.Timestamp(splits[name]["eventStartTime_end"])) for name in SPLIT_NAMES}


def assign_split(times: pd.Series, splits: dict) -> pd.Series:
    out = pd.Series(None, index=times.index, dtype=object)
    for name, (start, end) in splits.items():
        mask = (times >= start) & (times <= end)
        if out[mask].notna().any():
            raise ValueError(f"split {name} overlaps another split")
        out[mask] = name
    if out.isna().any():
        raise ValueError(f"{int(out.isna().sum())} market hours fall outside every split")
    return out


def load_grid(path: Path) -> pd.DataFrame:
    """Market hours in file order. outcome_up and fin_ret_1h are used only by the train-only diagnostics."""
    df = pd.read_csv(path, usecols=["eventStartTime", "settlement_oracle", "outcome_up", "fin_ret_1h"])
    df["eventStartTime"] = pd.to_datetime(df["eventStartTime"], utc=True).dt.as_unit("ns")
    if df["eventStartTime"].duplicated().any():
        raise ValueError("market grid has duplicate eventStartTime values")
    return df


def join_tweet_scores(paths: Paths) -> pd.DataFrame:
    meta = load_tweet_meta(paths.corpus)
    ids = load_texts(paths.corpus)["tweet_id"]
    for cache in (paths.liwc_cache, paths.cb_cache):
        if not cache.exists():
            raise SystemExit(f"missing tweet score cache {cache}; run --stage liwc / --stage cryptobert first")
    liwc = load_liwc_cache(paths.liwc_cache, ids)
    cb = load_cb_cache(paths.cb_cache, ids)
    joined = (meta.merge(liwc, on="tweet_id", validate="one_to_one")
              .merge(cb[["tweet_id", "cb_p_bearish", "cb_p_neutral", "cb_p_bullish", "cb_net"]], on="tweet_id",
                     validate="one_to_one"))
    if len(joined) != len(meta):
        raise ValueError("tweet score join lost rows")
    return joined


# ------------------------------------------------------------------ audit report (pure)
def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *["| " + " | ".join(r) + " |" for r in rows], ""]


def _num(value: float, digits: int = 4) -> str:
    return "n/a" if pd.isna(value) else f"{value:.{digits}f}"


def train_diagnostics(matrix: pd.DataFrame, grid: pd.DataFrame) -> dict:
    """Correlations computed from train rows only; val/test/chainlink targets are discarded first.

    Realized 1h volatility of row T is |fin_ret_1h| of row T+1h (the target hour's close-to-close log return),
    looked up inside train only, so the last train hour has no value.
    """
    is_train = (matrix["split"] == "train").to_numpy()
    features = matrix.loc[is_train, FEATURE_COLS].astype(float).reset_index(drop=True)
    train = grid.loc[is_train].reset_index(drop=True)
    returns = train.set_index("eventStartTime")["fin_ret_1h"]
    volatility = pd.Series(returns.reindex(train["eventStartTime"] + pd.Timedelta(hours=1)).abs().to_numpy())
    outcome = train["outcome_up"].astype(float)

    targets = [{"feature": f, "n": int(features[f].notna().sum()),
                "pearson_up": features[f].corr(outcome), "spearman_up": features[f].corr(outcome, method="spearman"),
                "pearson_vol": features[f].corr(volatility),
                "spearman_vol": features[f].corr(volatility, method="spearman")} for f in FEATURE_COLS]
    corr = features.corr()
    pairs = [(a, b, corr.loc[a, b]) for i, a in enumerate(FEATURE_COLS) for b in FEATURE_COLS[i + 1:]
             if not pd.isna(corr.loc[a, b])]
    pairs.sort(key=lambda p: (-abs(p[2]), p[0], p[1]))
    cross = [p for p in pairs if p[0].startswith("liwc_") and p[1].startswith("cb_")]
    return {"rows": int(is_train.sum()), "vol_rows": int(volatility.notna().sum()), "targets": targets,
            "pairs": pairs[:10], "cross": cross[:5]}


def build_report(matrix: pd.DataFrame, grid: pd.DataFrame, tweets: pd.DataFrame, liwc_meta: dict,
                 cb_meta: dict) -> str:
    n = len(tweets)
    lines = ["# X Psychology Features Audit (TASK_11, Phase 2B)", "",
             f"- Output: `data/processed/x_psychology_features.csv`, **{len(matrix):,} market hours x "
             f"{len(FEATURE_COLS)} features** (keys `{'`, `'.join(KEY_COLS)}`).",
             f"- Rows per split: " + ", ".join(f"{s} {int((matrix['split'] == s).sum()):,}" for s in SPLIT_NAMES)
             + ".", ""]

    words = {w: pooled_word_counts(tweets, grid["eventStartTime"], w) for w in (6, 24)}
    lines += ["## LIWC-22 psychometric audit", "",
              f"- Matched tweets: **{n:,}** (1:1 with the corpus). Scoring source: "
              f"`{liwc_meta.get('source', 'not recorded')}`.",
              f"- Wordless tweets omitted by LIWC-22 and restored as `WC=0`: "
              f"{liwc_meta.get('wordless_rows_restored', 'not recorded')}. Tweets with `WC=0` in the cache: "
              f"{int((tweets['WC'] == 0).sum()):,}.",
              f"- Words per tweet: mean {tweets['WC'].mean():.2f}, median {tweets['WC'].median():.0f}.", ""]
    rows = []
    for w, counts in words.items():
        rows.append([f"{w}h", f"{np.median(counts):,.0f}", f"{np.percentile(counts, 5):,.0f}", f"{counts.min():,}",
                     f"{(counts < RELIABILITY_FLOOR_WORDS).mean():.2%}",
                     "yes" if np.percentile(counts, 5) >= RELIABILITY_FLOOR_WORDS else "**no**"])
    lines += _table(["window", "median pooled words", "5th percentile", "min",
                     f"rows < {RELIABILITY_FLOOR_WORDS} words",
                     f"5th pct clears {RELIABILITY_FLOOR_WORDS}-word floor"], rows)

    seconds = cb_meta.get("seconds")
    probs = tweets[CB_PROB_COLS].to_numpy()
    share = np.bincount(probs.argmax(axis=1), minlength=3) / n
    lines += ["## CryptoBERT audit", "",
              f"- Model: `{cb_meta.get('model_id', 'not recorded')}` at revision "
              f"`{cb_meta.get('revision', 'not recorded')}`.",
              f"- Device: `{cb_meta.get('device', 'not recorded')}`; inference time: "
              + (f"{seconds / 60:.1f} min" if seconds is not None else "not recorded")
              + f"; batch {cb_meta.get('batch_size', 'n/a')}, max length {cb_meta.get('max_length', 'n/a')}.", ""]
    lines += _table(["class (argmax)", "share of tweets", "mean probability"],
                    [[name, f"{share[i]:.2%}", f"{probs[:, i].mean():.4f}"]
                     for i, name in enumerate(("Bearish", "Neutral", "Bullish"))])
    quantiles = [0, 0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99, 1]
    lines += _table(["`cb_net` quantile", *[f"{q:.0%}" for q in quantiles]],
                    [["value", *[_num(v, 3) for v in tweets["cb_net"].quantile(quantiles)]]])

    lines += ["## Feature completeness and distribution", "", "### NaN % by split", ""]
    lines += _table(["feature", *SPLIT_NAMES],
                    [[f"`{f}`", *[f"{matrix.loc[matrix['split'] == s, f].isna().mean():.2%}" for s in SPLIT_NAMES]]
                     for f in FEATURE_COLS])
    for s in SPLIT_NAMES:
        part = matrix.loc[matrix["split"] == s, FEATURE_COLS].astype(float)
        lines += [f"### {s} ({len(part):,} rows)", ""]
        lines += _table(["feature", "NaN %", "mean", "std", "min", "max"],
                        [[f"`{f}`", f"{part[f].isna().mean():.2%}", _num(part[f].mean()), _num(part[f].std()),
                          _num(part[f].min()), _num(part[f].max())] for f in FEATURE_COLS])

    diag = train_diagnostics(matrix, grid)
    lines += ["## Train-only sanity diagnostics", "",
              f"Strictly the `train` split ({diag['rows']:,} rows); no val, test or chainlink target is read. Realized "
              f"1h volatility is the absolute log return of the target hour ({diag['vol_rows']:,} rows with the next "
              "hour also in train). These are univariate descriptions, not significance tests, and must not be used "
              "to drop or add pre-registered features.", ""]
    lines += _table(["feature", "n", "Pearson `outcome_up`", "Spearman `outcome_up`", "Pearson vol", "Spearman vol"],
                    [[f"`{t['feature']}`", f"{t['n']:,}", _num(t["pearson_up"]), _num(t["spearman_up"]),
                      _num(t["pearson_vol"]), _num(t["spearman_vol"])] for t in diag["targets"]])
    lines += ["### Top 10 inter-feature correlations (train, Pearson)", ""]
    lines += _table(["feature A", "feature B", "r"], [[f"`{a}`", f"`{b}`", _num(r, 3)] for a, b, r in diag["pairs"]])
    lines += ["### Strongest LIWC-22 vs. CryptoBERT correlations (train, Pearson)", ""]
    lines += _table(["LIWC feature", "CryptoBERT feature", "r"],
                    [[f"`{a}`", f"`{b}`", _num(r, 3)] for a, b, r in diag["cross"]])

    lines += ["## Anti-leakage checklist", "",
              f"- [x] Engagement columns ({', '.join(f'`{c}`' for c in sorted(X_POST_HOC_COLS))}) are never read.",
              "- [x] Strict cutoff `T - W <= created_at < eventStartTime`, asserted on every window of every row.",
              "- [x] No full-dataset normalization; the volume z-score uses only hourly bins in `[T - 168h, T)`.",
              "- [x] No backfill or imputation: empty windows stay `NaN`.",
              "- [x] Target diagnostics use the `train` split only.", "",
              "## Methodological disclosures", "",
              "- **Selection look-ahead:** the 150-account cohort comes from a follow graph and follower counts "
              "captured after every split window.",
              "- **Survivorship in text:** deleted or suspended tweets are absent; edited tweets show their latest text.",
              "- **Known corpus gap:** shard `batch_09_chunk_013` (15 accounts) has no tweet from 2026-02-28T18:00Z "
              "to 2026-03-03T17:52Z, inside `train`; accepted without a re-pull (see `reports/x_corpus_audit.md`).",
              "- **LIWC-22 license:** used under its non-commercial academic license; any commercial use of the "
              "`liwc_*` features needs a separate license.",
              "- The two oracle regimes are kept apart by the `regime` and `split` columns; never pool them without "
              "the flag.", ""]
    return "\n".join(lines)


def run_aggregate_stage(paths: Paths) -> None:
    tweets = join_tweet_scores(paths)
    grid = load_grid(paths.grid)
    splits = load_split_config(paths.split)
    series_start = splits["train"][0] - X_CORPUS_WARMUP
    features = compute_features(tweets, grid["eventStartTime"], series_start)
    keys = pd.DataFrame({"eventStartTime": grid["eventStartTime"], "regime": grid["settlement_oracle"],
                         "split": assign_split(grid["eventStartTime"], splits)})
    matrix = pd.concat([keys, features], axis=1)
    if list(matrix.columns) != KEY_COLS + FEATURE_COLS or len(matrix) != len(grid):
        raise AssertionError("feature matrix shape does not match the market grid")
    if set(matrix.columns) & (BANNED_FEATURE_COLS | X_POST_HOC_COLS):
        raise AssertionError("banned column in feature matrix")
    if np.isinf(features.to_numpy(dtype=float)).any():
        raise AssertionError("infinite feature value")
    report = build_report(matrix, grid, tweets, _read_json(paths.liwc_meta), _read_json(paths.cb_meta))
    write_csv_atomic(paths.features, matrix)
    write_atomic(paths.report, report)
    print(f"aggregate: {len(matrix):,} rows x {len(FEATURE_COLS)} features -> {paths.features.name}; "
          f"audit -> {paths.report.name}")


def main(argv: list[str] | None = None, paths: Paths = Paths()) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stage", choices=["all", "liwc", "cryptobert", "aggregate"], default="all")
    parser.add_argument("--offline", action="store_true", help="same as --stage aggregate: cached scores only")
    parser.add_argument("--liwc-cli-path")
    parser.add_argument("--liwc-csv", help="LIWC-22 GUI export to use instead of the CLI")
    parser.add_argument("--batch-size", type=int, default=CB_DEFAULT_BATCH)
    parser.add_argument("--force", action="store_true", help="recompute tweet score caches")
    args = parser.parse_args(argv)
    if args.offline:
        if args.stage not in ("all", "aggregate"):
            parser.error("--offline only runs the aggregate stage")
        args.stage = "aggregate"

    if args.stage in ("all", "liwc"):
        run_liwc_stage(paths, args.liwc_cli_path, args.liwc_csv, args.force)
    if args.stage in ("all", "cryptobert"):
        run_cryptobert_stage(paths, args.batch_size, args.force)
    if args.stage in ("all", "aggregate"):
        run_aggregate_stage(paths)


if __name__ == "__main__":
    main()
