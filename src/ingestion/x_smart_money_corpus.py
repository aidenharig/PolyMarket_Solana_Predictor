"""TASK_10 (Phase 1D step 2): resumable 1-year tweet corpus for the 150-account Solana smart-money cohort.

    python -m src.ingestion.x_smart_money_corpus --dry-run    # cohort + shard plan + cost estimate; no network, no key
    python -m src.ingestion.x_smart_money_corpus              # paid pull; resumes at the first unfinished shard
    python -m src.ingestion.x_smart_money_corpus --offline    # rebuild corpus CSV + audit from completed shards

Stage 1 writes one immutable shard per (handle batch, time chunk) to data/raw/x_smart_money_shards/, only after its
collection ends, plus a progress manifest. The search API can end early (or return nothing) while older tweets exist,
so each shard is restarted below its oldest saved tweet until two restarts in a row add nothing. Completed shards are never re-pulled or overwritten without --force. The
credit budget is cumulative across runs. Exit codes: 0 done, 2 HTTP 402, 3 budget cap, 130 Ctrl-C, 1 other failure.
Stage 2 is pure and deterministic. Every date comes from configs/benchmark_split.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.ingestion import x_smart_money_map as discovery
from src.ingestion.x_smart_money_map import SOLANA_ANCHOR_HANDLES, build_from_query, load_split, write_text_atomic
from src.utils.polymarket import X_CORPUS_WARMUP, X_POST_HOC_COLS
from src.utils.twitterapi import (CREDITS_PER_TWEET, CREDITS_PER_USD, MAX_QUERY_CHARS, SEARCH_PAGE_SIZE,
                                  BudgetExceededError, InsufficientCreditsError, TwitterAPIClient, load_api_key,
                                  parse_timestamp)

ROOT = Path(__file__).resolve().parents[2]

COHORT_SIZE = 150
ANCHOR_REPLACEMENTS = {"0xMert_": "mert"}  # TASK_09: the listed handle no longer resolves
WARMUP = X_CORPUS_WARMUP.to_pytimedelta()
MAX_HANDLES_PER_BATCH = 15
DEFAULT_CHUNK_DAYS = 7
DEFAULT_MAX_PAGES = 150
DEFAULT_MAX_RESTARTS = 25
DRY_RESTARTS_TO_STOP = 2
RESTART_PAUSE_SEC = 2.0
DEFAULT_BUDGET = 4_500_000
PROGRESS_EVERY = 10

ROLLING_HOURS = 12
ROLLING_MIN_TWEETS = 10
GO_ROLLING_COVERAGE = 0.95
NOGO_ROLLING_COVERAGE = 0.50
MAX_AUTHOR_SHARE = 0.10
TRUNCATION_GAP = timedelta(hours=24)  # a multi-account shard silent this long after t0 may have stopped early

COHORT_COLS = ["cohort_rank", "batch_id", "user_id", "username", "name", "is_seed_anchor", "anchor_overlap_count",
               "pillar_overlap_count", "followers", "created_at", "score"]
CORPUS_COLS = ["tweet_id", "created_at", "author_username", "author_id", "is_seed_anchor", "cohort_rank", "is_reply",
               "is_quote", "like_count", "reply_count", "retweet_count", "view_count", "text"]
KEY_COLS = ["tweet_id", "created_at", "author_username", "text"]
COUNT_COLS = ["like_count", "reply_count", "retweet_count", "view_count"]
POST_HOC_COLS = X_POST_HOC_COLS  # pull-time engagement: never a model input or feature weight


@dataclass(frozen=True)
class Paths:
    split: Path = ROOT / "configs" / "benchmark_split.json"
    discovery_raw: Path = ROOT / "data" / "raw" / "x_discovery_raw.json"
    accounts: Path = ROOT / "data" / "interim" / "x_smart_money_accounts.csv"
    cohort: Path = ROOT / "data" / "interim" / "x_smart_money_cohort_150.csv"
    shards: Path = ROOT / "data" / "raw" / "x_smart_money_shards"
    manifest: Path = ROOT / "data" / "raw" / "x_smart_money_manifest.json"
    corpus: Path = ROOT / "data" / "processed" / "x_smart_money_tweets.csv"
    report: Path = ROOT / "reports" / "x_corpus_audit.md"


class PlanMismatch(SystemExit):
    """Existing shards do not belong to the current plan; spending or compiling would mix two different pulls."""


def _utc(value: str) -> datetime:
    parsed = parse_timestamp(value)
    if parsed is None:
        raise ValueError(f"unparseable timestamp: {value!r}")
    return parsed


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ cohort
def load_accounts(path: Path) -> pd.DataFrame:
    # keep_default_na=False: handles such as "null" or "nan" are real usernames
    return pd.read_csv(path, dtype={"user_id": str, "username": str, "name": str, "created_at": str,
                                    "description": str}, keep_default_na=False)


def anchor_handles(discovery_raw: dict) -> list[str]:
    """The 15 anchors in pillar order: verified TASK_09 anchors, plus documented replacements for missing ones."""
    verified = {a["handle"]: a["profile"]["username"] for a in discovery_raw["anchors"] if a["verified"]}
    out = []
    for handles in SOLANA_ANCHOR_HANDLES.values():
        for h in handles:
            if h in verified:
                out.append(verified[h])
            elif h in ANCHOR_REPLACEMENTS:
                out.append(ANCHOR_REPLACEMENTS[h])
            else:
                raise ValueError(f"anchor @{h} was not verified and has no replacement")
    return out


def select_smart_money_cohort(discovery_raw: dict, accounts: pd.DataFrame, train_start: datetime,
                              size: int = COHORT_SIZE) -> tuple[pd.DataFrame, dict]:
    """All anchors (mega or not) followed by the top-scoring eligible insiders that existed by `train_start`."""
    df = accounts.assign(_key=accounts["username"].str.lower(),
                         _created=[parse_timestamp(v) for v in accounts["created_at"]])
    by_key = df.drop_duplicates("_key").set_index("_key", drop=False)

    anchors = []
    for handle in anchor_handles(discovery_raw):
        if handle.lower() not in by_key.index:
            raise ValueError(f"anchor @{handle} is missing from the TASK_09 account directory")
        anchors.append(by_key.loc[handle.lower()])
    missing = [r["username"] for r in anchors if pd.isna(r["_created"])]
    late = [r["username"] for r in anchors if not pd.isna(r["_created"]) and r["_created"] > train_start]
    if late:
        raise ValueError(f"anchors created after train start (anti-survivorship invariant): {late}")

    taken_names = {r["_key"] for r in anchors}
    taken_ids = {r["user_id"] for r in anchors}
    pool = df[~df["_key"].isin(taken_names) & ~df["user_id"].isin(taken_ids) & ~df["flag_mega_account"]
              & ~df["flag_spam_bio"] & ~df["flag_low_activity"]]
    pool = pool.sort_values(["smart_money_score", "anchor_overlap_count", "_key", "user_id"],
                            ascending=[False, False, True, True], kind="mergesort")
    existed = pool["_created"].map(lambda c: not pd.isna(c) and c <= train_start).astype(bool)

    insiders, excluded_above_cutoff = [], 0
    needed = size - len(anchors)
    for (_, row), ok in zip(pool.iterrows(), existed):
        if len(insiders) == needed:
            break
        if row["_key"] in taken_names or row["user_id"] in taken_ids:
            continue
        if not ok:
            excluded_above_cutoff += 1
            continue
        insiders.append(row)
        taken_names.add(row["_key"])
        taken_ids.add(row["user_id"])
    if len(insiders) < needed:
        raise ValueError(f"only {len(insiders)} eligible insiders; need {needed}")

    rows = []
    for rank, (row, seed) in enumerate([(r, True) for r in anchors] + [(r, False) for r in insiders], 1):
        rows.append({"cohort_rank": rank, "batch_id": -1, "user_id": row["user_id"], "username": row["_key"],
                     "name": row["name"], "is_seed_anchor": seed,
                     "anchor_overlap_count": int(row["anchor_overlap_count"]),
                     "pillar_overlap_count": int(row["pillar_overlap_count"]), "followers": int(row["followers"]),
                     "created_at": row["created_at"], "score": float(row["smart_money_score"])})
    stats = {"anchors": len(anchors), "insiders": len(insiders), "anchors_missing_created_at": missing,
             "excluded_created_pool": int((~existed).sum()), "excluded_created_above_cutoff": excluded_above_cutoff,
             "pool": len(pool)}
    return pd.DataFrame(rows)[COHORT_COLS], stats


# ------------------------------------------------------------------ window, batches, shard plan
def corpus_window(split: dict) -> tuple[datetime, datetime]:
    return split["train"]["start"] - WARMUP, split["chainlink"]["end"]


def build_chunks(start: datetime, end: datetime, chunk_days: int) -> list[tuple[datetime, datetime]]:
    """Contiguous half-open [t0, t1) windows covering [start, end]."""
    if chunk_days < 1 or end <= start:
        raise ValueError("need chunk_days >= 1 and end > start")
    chunks, t0 = [], start
    while t0 < end:
        t1 = min(t0 + timedelta(days=chunk_days), end)
        chunks.append((t0, t1))
        t0 = t1
    return chunks


def pack_batches(handles: list[str], start: datetime, end: datetime,
                 max_handles: int = MAX_HANDLES_PER_BATCH) -> list[list[str]]:
    """Greedy packing in cohort order: up to `max_handles` per batch and never a query over the API limit."""
    batches: list[list[str]] = []
    for handle in handles:
        if batches and len(batches[-1]) < max_handles:
            try:
                build_from_query(batches[-1] + [handle], _iso(start), _iso(end))
                batches[-1].append(handle)
                continue
            except ValueError:
                pass
        build_from_query([handle], _iso(start), _iso(end))  # a single handle must always fit
        batches.append([handle])
    return batches


def assign_batches(cohort: pd.DataFrame, split: dict) -> tuple[pd.DataFrame, list[list[str]]]:
    batches = pack_batches(cohort["username"].tolist(), *corpus_window(split))
    lookup = {h: i for i, batch in enumerate(batches) for h in batch}
    return cohort.assign(batch_id=cohort["username"].map(lookup).astype(int)), batches


def build_shard_plan(cohort: pd.DataFrame, split: dict, chunk_days: int = DEFAULT_CHUNK_DAYS) -> list[dict]:
    """Deterministic (chunk, batch) shards in pull order: oldest chunk first, every batch within it."""
    _, batches = assign_batches(cohort, split)
    plan = []
    for chunk_id, (t0, t1) in enumerate(build_chunks(*corpus_window(split), chunk_days)):
        for batch_id, handles in enumerate(batches):
            query = build_from_query(handles, _iso(t0), _iso(t1))
            if len(query) > MAX_QUERY_CHARS:
                raise ValueError(f"query for batch {batch_id} chunk {chunk_id} exceeds {MAX_QUERY_CHARS} characters")
            plan.append({"name": f"batch_{batch_id:02d}_chunk_{chunk_id:03d}", "batch_id": batch_id,
                         "chunk_id": chunk_id, "handles": handles, "since_time": int(t0.timestamp()),
                         "until_time": int(t1.timestamp()), "query": query})
    return plan


# ------------------------------------------------------------------ shards and manifest
def shard_path(directory: Path, shard: dict) -> Path:
    return directory / f"{shard['name']}.json"


def load_completed_shards(directory: Path, plan: list[dict]) -> dict[str, dict]:
    """Completed shards on disk, keyed by name. Anything that does not match the plan aborts before any spend."""
    planned = {s["name"]: s for s in plan}
    done = {}
    for path in sorted(directory.glob("batch_*.json")) if directory.exists() else []:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raise PlanMismatch(f"{path} is not valid JSON; move it aside before continuing") from None
        if record.get("status") != "complete":
            continue
        shard = planned.get(path.stem)
        if "restarts_used" not in record:
            raise PlanMismatch(f"{path.name} was collected without watermark-restart recovery and may be truncated; "
                               "move it aside before continuing")
        if shard is None or record.get("query") != shard["query"]:
            raise PlanMismatch(f"{path.name} does not match the current plan (cohort, window or --chunk-days changed). "
                               "Completed shards are never overwritten without --force.")
        done[path.stem] = record
    return done


def read_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_manifest(paths: Paths, plan: list[dict], done: dict[str, dict], params: dict, credits: int, requests: int,
                   status: str, stop_reason: str | None = None) -> None:
    manifest = {
        "updated_at": _iso(datetime.now(timezone.utc)), "status": status, "stop_reason": stop_reason, "params": params,
        "total_shards": len(plan), "completed_count": len(done), "remaining_count": len(plan) - len(done),
        "total_raw_tweets": sum(len(r["tweets"]) for r in done.values()),
        "credits_used_cumulative": credits, "usd_cumulative": round(credits / CREDITS_PER_USD, 4),
        "requests_cumulative": requests,
        "completed_shards": [s["name"] for s in plan if s["name"] in done],
        "remaining_shards": [s["name"] for s in plan if s["name"] not in done],
    }
    write_text_atomic(paths.manifest, json.dumps(manifest, indent=1))


# ------------------------------------------------------------------ Stage 1: live pull
def compact_tweet(tweet: dict) -> dict:
    author = tweet.get("author") or {}
    return {"id": tweet.get("id"), "createdAt": tweet.get("createdAt"), "text": tweet.get("text"),
            "author": {"id": author.get("id"), "userName": author.get("userName")},
            "isReply": bool(tweet.get("isReply")),
            "isRetweet": bool(tweet.get("isRetweet") or tweet.get("retweeted_tweet")),
            "isQuote": bool(tweet.get("isQuote")), "quoted_tweet": bool(tweet.get("quoted_tweet")),
            "likeCount": tweet.get("likeCount"), "replyCount": tweet.get("replyCount"),
            "retweetCount": tweet.get("retweetCount"), "viewCount": tweet.get("viewCount"),
            "lang": tweet.get("lang")}


def _cursor_run(search, page_budget: int, tweets: dict[str, dict]) -> dict:
    """One fresh cursor pagination. New tweet_ids are added to `tweets`; the run ends wherever the API says it does."""
    seen, cursor = set(), None
    run = {"pages": 0, "returned": 0, "new": 0, "cursor_loop": False, "hit_page_cap": False}
    while True:
        payload = search(cursor)
        run["pages"] += 1
        run["returned"] += len(payload["tweets"])
        for raw in payload["tweets"]:
            tweet_id = str(raw.get("id") or "")
            if tweet_id and tweet_id not in tweets:
                tweets[tweet_id] = compact_tweet(raw)
                run["new"] += 1
        cursor = payload.get("next_cursor")
        if payload.get("has_next_page") is False or not cursor:
            return run
        if cursor in seen:
            run["cursor_loop"] = True
            return run
        if run["pages"] >= page_budget:
            run["hit_page_cap"] = True
            return run
        seen.add(cursor)


def _watermark(tweets: dict[str, dict], since: int, until: int) -> int | None:
    """Second of the oldest saved tweet inside [since, until), or None if there is none."""
    times = (parse_timestamp(t.get("createdAt")) for t in tweets.values())
    inside = [int(t.timestamp()) for t in times if t and since <= t.timestamp() < until]
    return min(inside, default=None)


def pull_shard(client, shard: dict, max_pages: int, max_restarts: int = DEFAULT_MAX_RESTARTS,
               pause_sec: float = RESTART_PAUSE_SEC) -> dict:
    """Collect one shard with watermark-restart recovery. Returns a complete record; any exception saves nothing.

    "No next page" (or an empty reply) is not trusted. After every cursor run a fresh search starts over the same
    since_time with until_time = oldest saved second + 1 (unchanged while nothing is saved), until two consecutive
    restarts add no new tweet_id. `max_pages` bounds the pages of all runs together.
    """
    before = client.credits_used
    since, until = shard["since_time"], shard["until_time"]
    tweets: dict[str, dict] = {}
    runs: list[dict] = []
    pages = restarts = dry = recovered = 0
    hit_page_cap = hit_restart_cap = False
    while True:
        mark = _watermark(tweets, since, until)
        run_until = until if mark is None else min(mark + 1, until)
        query = build_from_query(shard["handles"], _iso(datetime.fromtimestamp(since, timezone.utc)),
                                 _iso(datetime.fromtimestamp(run_until, timezone.utc)))
        search = discovery._retry_app_errors(lambda cursor: client.advanced_search_page(query, "Latest", cursor))
        run = _cursor_run(search, max_pages - pages, tweets)
        pages += run["pages"]
        runs.append({"until_time": run_until, **run})
        if len(runs) > 1:
            recovered += run["new"]
            dry = 0 if run["new"] else dry + 1
        if run["hit_page_cap"]:
            hit_page_cap = True
        elif dry >= DRY_RESTARTS_TO_STOP:
            break
        elif restarts >= max_restarts:
            hit_restart_cap = True
        elif pages >= max_pages:
            hit_page_cap = True
        if hit_page_cap or hit_restart_cap:
            break
        time.sleep(pause_sec)
        restarts += 1
    return {"status": "complete", "batch_id": shard["batch_id"], "chunk_id": shard["chunk_id"],
            "query": shard["query"], "since_time": since, "until_time": until, "pages_fetched": pages,
            "hit_page_cap": hit_page_cap, "cursor_loop": any(r["cursor_loop"] for r in runs),
            "restarts_used": restarts, "tweets_recovered_via_restart": recovered, "hit_restart_cap": hit_restart_cap,
            "runs": runs, "credits_used": client.credits_used - before,
            "fetched_at": _iso(datetime.now(timezone.utc)), "tweets": list(tweets.values())}


def run_pull(paths: Paths, plan: list[dict], params: dict, force: bool, min_interval_sec: float) -> int:
    done = {} if force else load_completed_shards(paths.shards, plan)
    if force and paths.shards.exists():
        orphans = sorted({p.stem for p in paths.shards.glob("batch_*.json")} - {s["name"] for s in plan})
        if orphans:  # --force overwrites planned shards; leftovers from another plan would poison the rebuild
            raise PlanMismatch(f"{len(orphans)} shard files are not in this plan (e.g. {orphans[0]}); move the old "
                               "shard directory aside before a --force pull with a different plan")
    manifest = read_manifest(paths.manifest)
    # the budget is cumulative: past runs count, including credits spent on shards that never completed
    prior = max(manifest.get("credits_used_cumulative", 0), sum(r["credits_used"] for r in done.values()))
    prior_requests = manifest.get("requests_cumulative", 0)
    todo = [s for s in plan if s["name"] not in done]
    print(f"{len(done)}/{len(plan)} shards already complete; {len(todo)} to pull; "
          f"{prior:,} credits (${prior / CREDITS_PER_USD:.2f}) spent so far")
    if not todo:
        write_manifest(paths, plan, done, params, prior, prior_requests, "complete")
        return 0

    client = TwitterAPIClient(load_api_key(), min_interval_sec, max(params["credit_budget"] - prior, 0))

    def checkpoint(status: str, reason: str | None = None) -> None:
        write_manifest(paths, plan, done, params, prior + client.credits_used, prior_requests + client.requests_made,
                       status, reason)

    checkpoint("running")
    try:
        for shard in todo:
            record = pull_shard(client, shard, params["max_pages_per_shard"], params["max_restarts"])
            write_text_atomic(shard_path(paths.shards, shard), client.redact(json.dumps(record, ensure_ascii=False)))
            done[shard["name"]] = record
            checkpoint("running")
            if record["hit_page_cap"] or record["hit_restart_cap"]:
                print(f"  WARNING {shard['name']}: hit_page_cap={record['hit_page_cap']} "
                      f"hit_restart_cap={record['hit_restart_cap']} (shard may be truncated)")
            if len(done) % PROGRESS_EVERY == 0 or len(done) == len(plan):
                total = sum(len(r["tweets"]) for r in done.values())
                print(f"  shards {len(done)}/{len(plan)} | tweets {total:,} | "
                      f"est. ${(prior + client.credits_used) / CREDITS_PER_USD:.2f}", flush=True)
    except (Exception, KeyboardInterrupt) as exc:
        code = (2 if isinstance(exc, InsufficientCreditsError) else 3 if isinstance(exc, BudgetExceededError)
                else 130 if isinstance(exc, KeyboardInterrupt) else 1)
        reason = client.redact(f"{type(exc).__name__}: {exc}")
        checkpoint("stopped", reason)
        print(f"STOPPED: {reason}\n{len(done)}/{len(plan)} shards complete and preserved; re-run to resume.")
        return code
    checkpoint("complete")
    return 0


# ------------------------------------------------------------------ Stage 2: cleaning (pure)
def _count(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return pd.NA


def compile_clean_corpus(shards: list[dict], cohort: pd.DataFrame, window_start: datetime,
                         window_end: datetime) -> tuple[pd.DataFrame, dict]:
    members = {r.username.lower(): r for r in cohort.itertuples(index=False)}
    drops = Counter()
    rows: dict[str, dict] = {}
    for shard in sorted(shards, key=lambda s: (s["chunk_id"], s["batch_id"])):
        for tweet in shard["tweets"]:
            drops["raw"] += 1
            author = tweet.get("author") or {}
            member = members.get(str(author.get("userName") or "").lower())
            when = parse_timestamp(tweet.get("createdAt"))
            text = str(tweet.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()
            tweet_id = str(tweet.get("id") or "")
            if not tweet_id or when is None:
                drops["missing_id_or_time"] += 1
            elif tweet.get("isRetweet") or text.startswith("RT @"):
                drops["retweet"] += 1
            elif not window_start <= when <= window_end:
                drops["outside_window"] += 1
            elif member is None:
                drops["author_not_in_cohort"] += 1
            elif not text:
                drops["empty_text"] += 1
            elif tweet_id in rows:
                drops["duplicate_id"] += 1
            else:
                rows[tweet_id] = {
                    "tweet_id": tweet_id, "created_at": _iso(when), "author_username": member.username,
                    "author_id": str(author.get("id") or member.user_id), "is_seed_anchor": bool(member.is_seed_anchor),
                    "cohort_rank": int(member.cohort_rank), "is_reply": bool(tweet.get("isReply")),
                    "is_quote": bool(tweet.get("isQuote") or tweet.get("quoted_tweet")),
                    "like_count": _count(tweet.get("likeCount")), "reply_count": _count(tweet.get("replyCount")),
                    "retweet_count": _count(tweet.get("retweetCount")), "view_count": _count(tweet.get("viewCount")),
                    "text": text,
                }
    ordered = sorted(rows.values(), key=lambda r: (r["created_at"], len(r["tweet_id"]), r["tweet_id"]))
    df = pd.DataFrame(ordered, columns=CORPUS_COLS).astype({c: "Int64" for c in COUNT_COLS})
    validate_corpus(df, window_start, window_end)
    return df, {k: drops[k] for k in ("raw", "missing_id_or_time", "retweet", "outside_window", "author_not_in_cohort",
                                      "empty_text", "duplicate_id")}


def validate_corpus(df: pd.DataFrame, window_start: datetime, window_end: datetime) -> None:
    if not df["tweet_id"].is_unique:
        raise ValueError("duplicate tweet_id in corpus")
    if df[KEY_COLS].isna().any().any() or (df[KEY_COLS] == "").any().any():
        raise ValueError("null in a key column")
    if len(df):
        times = pd.to_datetime(df["created_at"], utc=True)
        if times.min() < window_start or times.max() > window_end:
            raise ValueError("tweet outside the corpus window")
        if not times.is_monotonic_increasing:
            raise ValueError("corpus is not sorted by created_at")


def load_corpus(path: Path) -> pd.DataFrame:
    """Read the corpus without turning tweets such as "null" or "NaN" into missing values."""
    return pd.read_csv(path, dtype={"tweet_id": str, "author_id": str, "author_username": str, "created_at": str,
                                    "text": str, **{c: "Int64" for c in COUNT_COLS}},
                       keep_default_na=False, na_values={c: [""] for c in COUNT_COLS})


# ------------------------------------------------------------------ Stage 2: audit (pure)
def coverage_by_split(df: pd.DataFrame, split: dict) -> list[dict]:
    """Hourly coverage per split. Rolling windows are [h - 12h, h) for each decision hour h: strictly pre-decision."""
    start, end = corpus_window(split)
    hour = pd.Timedelta(hours=1)
    grid = pd.date_range(start, end, freq="h")
    times = pd.to_datetime(df["created_at"], utc=True)
    counts = times.dt.floor("h").value_counts().reindex(grid, fill_value=0)
    originals = times[~df["is_reply"].astype(bool)].dt.floor("h").value_counts().reindex(grid, fill_value=0)
    trailing = counts.rolling(ROLLING_HOURS).sum().shift(1)  # NaN until a full lookback exists
    bounds = {"warmup": (start, split["train"]["start"]), "train": (split["train"]["start"], split["val"]["start"]),
              "val": (split["val"]["start"], split["test"]["start"]),
              "test": (split["test"]["start"], split["chainlink"]["start"]),
              "chainlink": (split["chainlink"]["start"], end)}
    out = []
    for name, (lo, hi) in bounds.items():
        bins = counts[(grid >= lo) & (grid < hi)]
        last = split[name]["end"] if name in split else hi - hour
        windows = trailing[(grid >= lo) & (grid <= last)].dropna()
        gap = longest = 0
        for n in bins:
            gap = gap + 1 if n == 0 else 0
            longest = max(longest, gap)
        total, own = int(bins.sum()), int(originals[bins.index].sum())
        hours = len(bins)
        out.append({"split": name, "start": _iso(lo), "end": _iso(hi), "hours": hours, "tweets": total,
                    "per_hour": total / hours if hours else 0.0, "original": own,
                    "original_per_hour": own / hours if hours else 0.0,
                    "reply_share": 1 - own / total if total else 0.0,
                    "hour_coverage": float((bins > 0).mean()) if hours else 0.0, "windows": len(windows),
                    "rolling_coverage": float((windows >= ROLLING_MIN_TWEETS).mean()) if len(windows) else 0.0,
                    "max_empty_gap": longest})
    return out


def shard_diagnostics(plan: list[dict], done: dict[str, dict]) -> dict:
    capped, restart_capped, loops, suspects, empty = [], [], [], [], 0
    restarts = recovered = recovered_shards = raw = 0
    for shard in plan:
        record = done.get(shard["name"])
        if record is None:
            continue
        if record["hit_page_cap"]:
            capped.append(shard["name"])
        if record["hit_restart_cap"]:
            restart_capped.append(shard["name"])
        if record.get("cursor_loop"):
            loops.append(shard["name"])
        restarts += record["restarts_used"]
        recovered += record["tweets_recovered_via_restart"]
        recovered_shards += record["tweets_recovered_via_restart"] > 0
        raw += len(record["tweets"])
        times = [t for t in (parse_timestamp(x.get("createdAt")) for x in record["tweets"]) if t]
        if not times:
            empty += 1
        long_enough = shard["until_time"] - shard["since_time"] > TRUNCATION_GAP.total_seconds()
        if long_enough and len(shard["handles"]) > 1:
            first = min(times).timestamp() if times else shard["until_time"]
            if first - shard["since_time"] > TRUNCATION_GAP.total_seconds():
                suspects.append(shard["name"])
    return {"completed": sum(s["name"] in done for s in plan), "total": len(plan), "capped": capped, "loops": loops,
            "suspect_truncated": suspects, "empty": empty, "restart_capped": restart_capped, "restarts": restarts,
            "recovered": recovered, "recovered_shards": recovered_shards, "raw_tweets": raw}


def verdict(diag: dict, coverage: list[dict], top_share: float) -> tuple[str, list[str]]:
    core = [c for c in coverage if c["split"] in ("train", "val", "test")]
    complete = diag["completed"] == diag["total"]
    floor = min(c["rolling_coverage"] for c in core)
    checks = [
        (complete, f"all shards complete: {diag['completed']}/{diag['total']}"),
        (not (diag["capped"] or diag["restart_capped"] or diag["suspect_truncated"]),
         f"no page-capped, restart-capped or suspected-truncated shards: {len(diag['capped'])} / "
         f"{len(diag['restart_capped'])} / {len(diag['suspect_truncated'])}"),
        (floor >= GO_ROLLING_COVERAGE, f"train/val/test {ROLLING_HOURS}h windows with >= {ROLLING_MIN_TWEETS} tweets: "
                                       f"worst split {floor:.1%} (need >= {GO_ROLLING_COVERAGE:.0%})"),
        (top_share <= MAX_AUTHOR_SHARE,
         f"largest single-account share {top_share:.1%} (limit {MAX_AUTHOR_SHARE:.0%})"),
    ]
    label = ("NO-GO" if not complete or floor < NOGO_ROLLING_COVERAGE
             else "GO" if all(ok for ok, _ in checks) else "CONDITIONAL")
    return label, [f"- [{'x' if ok else ' '}] {text}" for ok, text in checks]


def build_corpus_audit_report(df: pd.DataFrame, drops: dict, cohort: pd.DataFrame, stats: dict, plan: list[dict],
                              done: dict[str, dict], split: dict, manifest: dict) -> str:
    table, cell = discovery._table, discovery._cell
    start, end = corpus_window(split)
    diag = shard_diagnostics(plan, done)
    coverage = coverage_by_split(df, split)
    authors = sorted(Counter(df["author_username"]).items(), key=lambda kv: (-kv[1], kv[0]))
    top_share = authors[0][1] / len(df) if authors else 0.0
    label, checks = verdict(diag, coverage, top_share)
    shard_credits = sum(r["credits_used"] for r in done.values())
    credits = max(manifest.get("credits_used_cumulative", 0), shard_credits)
    fetched = sorted(r["fetched_at"] for r in done.values())
    replies = float(df["is_reply"].mean()) if len(df) else 0.0
    silent = sorted(set(cohort["username"]) - {a for a, _ in authors})
    seeds = dict(zip(cohort["username"], cohort["is_seed_anchor"]))

    L = ["# X Smart-Money Corpus Audit (TASK_10, Phase 1D step 2)", "",
         f"- Window (from `configs/benchmark_split.json`): {_iso(start)} -> {_iso(end)}.",
         f"- Corpus: `data/processed/x_smart_money_tweets.csv`, **{len(df):,} tweets** from {len(authors)} accounts.", "",
         "## Pull status", "",
         f"- Shards complete: **{diag['completed']}/{diag['total']}**; empty shards: {diag['empty']}.",
         f"- Fetched between {fetched[0] if fetched else 'n/a'} and {fetched[-1] if fetched else 'n/a'}.",
         f"- Estimated cumulative spend: **{credits:,} credits = ${credits / CREDITS_PER_USD:.2f}** "
         f"({shard_credits:,} in the completed shards). Estimates from the published schedule, not the account balance.",
         f"- Page-capped shards: {', '.join(diag['capped']) or 'none'}.",
         f"- Repeated-cursor shards (the run was ended and restarted): {', '.join(diag['loops']) or 'none'}.",
         f"- Watermark-restart recovery: {diag['restarts']:,} restarts; **{diag['recovered']:,} tweets** "
         f"({diag['recovered'] / diag['raw_tweets'] if diag['raw_tweets'] else 0.0:.1%} of {diag['raw_tweets']:,} "
         f"stored) were returned only after a restart, in {diag['recovered_shards']} shards.",
         f"- Restart-capped shards: {', '.join(diag['restart_capped']) or 'none'}.",
         f"- Suspected truncation (no tweet in the first {TRUNCATION_GAP.total_seconds() / 3600:.0f}h of a multi-account "
         f"shard): {', '.join(diag['suspect_truncated']) or 'none'}.", ""]
    L += table(["cleaning step", "tweets"], [[k, f"{v:,}"] for k, v in drops.items()] + [["kept", f"{len(df):,}"]])

    queries = [len(s["query"]) for s in plan]
    L += ["", "## Cohort", "",
          f"- {len(cohort)} accounts: {int(cohort['is_seed_anchor'].sum())} seed anchors + "
          f"{int((~cohort['is_seed_anchor'].astype(bool)).sum())} discovered insiders "
          f"(`data/interim/x_smart_money_cohort_150.csv`). `0xMert_` is replaced by `mert`.",
          f"- Anti-survivorship filter (`created_at` missing or after `train` start): {stats['excluded_created_pool']:,} "
          f"of {stats['pool']:,} eligible candidates excluded; {stats['excluded_created_above_cutoff']} of them ranked "
          "high enough to have made the cohort.",
          f"- Anchors lacking `created_at` (kept): {', '.join(stats['anchors_missing_created_at']) or 'none'}.",
          f"- Handle batches: {cohort['batch_id'].nunique()}; longest query {max(queries)} of {MAX_QUERY_CHARS} characters.",
          f"- Accounts with no tweet in the corpus: {len(silent)}" + (f" ({cell(', '.join(silent), 600)})" if silent else "")
          + ".", "",
          "## Per-split coverage", "",
          f"Hour bins are [h, h+1h). A {ROLLING_HOURS}h window is [h - {ROLLING_HOURS}h, h) for decision hour h, so it "
          "ends strictly before the decision; warm-up hours without a full lookback are skipped.", ""]
    L += table(["split", "from", "to", "hours", "tweets", "tweets/hour", "hours with >= 1",
                f"{ROLLING_HOURS}h windows >= {ROLLING_MIN_TWEETS}", "max empty-hour gap"],
               [[c["split"], c["start"], c["end"], f"{c['hours']:,}", f"{c['tweets']:,}", f"{c['per_hour']:.2f}",
                 f"{c['hour_coverage']:.1%}", f"{c['rolling_coverage']:.1%}", c["max_empty_gap"]] for c in coverage])
    L += ["", "## Replies vs. original posts", "",
          f"Replies are {replies:.1%} of the corpus (`is_reply`); quotes {df['is_quote'].mean() if len(df) else 0:.1%}.", ""]
    L += table(["split", "reply share", "all tweets/hour", "original-only tweets/hour"],
               [[c["split"], f"{c['reply_share']:.1%}", f"{c['per_hour']:.2f}", f"{c['original_per_hour']:.2f}"]
                for c in coverage])
    L += ["", "## Author concentration (top 15)", ""]
    L += table(["#", "account", "seed anchor", "tweets", "share", "over 10%?"],
               [[i, f"`{a}`", "Y" if seeds.get(a) else "N", f"{n:,}", f"{n / len(df):.1%}",
                 "**YES**" if n / len(df) > MAX_AUTHOR_SHARE else "no"] for i, (a, n) in enumerate(authors[:15], 1)])
    L += ["", "## Caveats for TASK_11", "",
          "- **Selection look-ahead:** the cohort comes from a follow graph and follower counts captured after every split "
          "window. The `created_at` filter removes accounts that did not exist yet, not this bias.",
          f"- **Post-decision columns:** {', '.join(f'`{c}`' for c in COUNT_COLS)} are totals as of pull time. Never use "
          "them as features or weights.",
          "- **Survivorship in text:** deleted or suspended tweets are absent; edited tweets show their latest text.",
          "- Only `lang:en` non-retweets were requested.",
          "- Text features must be aggregated over lookbacks ending strictly before `eventStartTime`.",
          "", "## TASK_11 readiness", "", f"**{label}.**", "", *checks, "",
          f"GO if every check passes; NO-GO if shards are missing or any core split is below {NOGO_ROLLING_COVERAGE:.0%} "
          "rolling coverage; otherwise CONDITIONAL. The Architect makes the final call.", ""]
    return "\n".join(L)


def write_corpus_outputs(paths: Paths, cohort: pd.DataFrame, stats: dict, plan: list[dict], split: dict) -> pd.DataFrame:
    done = load_completed_shards(paths.shards, plan)
    if not done:
        raise SystemExit(f"no completed shards in {paths.shards}; run the live pull first")
    df, drops = compile_clean_corpus(list(done.values()), cohort, *corpus_window(split))
    report = build_corpus_audit_report(df, drops, cohort, stats, plan, done, split, read_manifest(paths.manifest))
    write_text_atomic(paths.corpus, df.to_csv(index=False, lineterminator="\n"))
    write_text_atomic(paths.report, report)
    return df


# ------------------------------------------------------------------ dry run
def estimate_cost(cohort: pd.DataFrame, accounts: pd.DataFrame, discovery_raw: dict, split: dict,
                  plan: list[dict]) -> dict:
    """Two offline projections. Probe basis: TASK_09 per-account rate (top-30 insiders, no anchors) x cohort size.
    Lifetime basis: each member's own lifetime posts/day (includes retweets and all languages)."""
    start, end = corpus_window(split)
    hours = (end - start).total_seconds() / 3600
    rates = [p["per_account_hour"] for p in discovery.analyze_probe(discovery_raw) if not p["errors"]]
    probe = {k: v * len(cohort) * hours for k, v in
             (("min", min(rates)), ("mean", sum(rates) / len(rates)), ("max", max(rates)))} if rates else {}
    seen_at = _utc(discovery_raw["fetched_at"])
    info = accounts.drop_duplicates("user_id").set_index("user_id")
    per_day = {}
    for row in cohort.itertuples(index=False):
        created = parse_timestamp(row.created_at)
        if created:
            age = max((seen_at - created).total_seconds() / 86400, 1.0)
            per_day[row.username] = float(info.loc[row.user_id, "statuses_count"]) / age
    lifetime = sum(per_day.values()) * hours / 24
    shard_days = max(s["until_time"] - s["since_time"] for s in plan) / 86400
    busiest = max((sum(per_day.get(h, 0.0) for h in s["handles"]) * shard_days for s in plan), default=0.0)
    return {"hours": hours, "probe": probe, "lifetime": lifetime, "busiest_shard_tweets": busiest}


def _money(tweets: float) -> str:
    credits = tweets * CREDITS_PER_TWEET
    return f"{tweets:>9,.0f} tweets  {credits:>11,.0f} credits  ${credits / CREDITS_PER_USD:6.2f}"


def print_dry_run(paths: Paths, cohort: pd.DataFrame, stats: dict, plan: list[dict], split: dict, params: dict,
                  accounts: pd.DataFrame, discovery_raw: dict) -> None:
    start, end = corpus_window(split)
    done = load_completed_shards(paths.shards, plan)
    spent = max(read_manifest(paths.manifest).get("credits_used_cumulative", 0),
                sum(r["credits_used"] for r in done.values()))
    est = estimate_cost(cohort, accounts, discovery_raw, split, plan)
    sizes = cohort.groupby("batch_id").size().tolist()
    seeds = cohort[cohort["is_seed_anchor"].astype(bool)]
    chunks = len({s["chunk_id"] for s in plan})
    page_room = params["max_pages_per_shard"] * SEARCH_PAGE_SIZE
    print("== TASK_10 dry run (no network calls, nothing spent)")
    print(f"window        : {_iso(start)} -> {_iso(end)} ({est['hours']:,.0f} hours)")
    print(f"cohort        : {len(cohort)} accounts = {len(seeds)} seed anchors + {len(cohort) - len(seeds)} insiders; "
          f"unique usernames {cohort['username'].nunique()}, unique ids {cohort['user_id'].nunique()}")
    print(f"anchors       : {', '.join(seeds['username'])}")
    print(f"created_at    : latest in cohort {max(c for c in cohort['created_at'] if c)}; "
          f"train start {_iso(split['train']['start'])}")
    print(f"filter        : {stats['excluded_created_pool']:,} of {stats['pool']:,} eligible candidates excluded as "
          f"created after train start / unknown; {stats['excluded_created_above_cutoff']} ranked above the cohort cutoff")
    print(f"anchors w/o created_at: {', '.join(stats['anchors_missing_created_at']) or 'none'}")
    print(f"batches       : {len(sizes)} (handles per batch: {sizes})")
    print(f"shard plan    : {len(plan)} shards = {len(sizes)} batches x {chunks} chunks of {params['chunk_days']} days")
    print(f"max query     : {max(len(s['query']) for s in plan)} / {MAX_QUERY_CHARS} characters (all {len(plan)} checked)")
    print(f"resume state  : {len(done)} complete, {len(plan) - len(done)} remaining; {spent:,} credits spent so far")
    print("estimated cost for the full plan:")
    for name, tweets in est["probe"].items():
        print(f"  TASK_09 probe rate, {name:<4}   : {_money(tweets)}")
    print(f"  cohort lifetime post rate  : {_money(est['lifetime'])}")
    confirm = len(plan) * DRY_RESTARTS_TO_STOP * 30
    print(f"  not included: retries and restart confirmations (about {confirm:,} credits: {DRY_RESTARTS_TO_STOP} "
          "dry restarts of ~30 credits per shard)")
    print(f"budget cap    : {params['credit_budget']:,} credits (${params['credit_budget'] / CREDITS_PER_USD:.2f}), "
          "cumulative across resumed runs")
    print(f"page cap      : {params['max_pages_per_shard']} pages (~{page_room:,} tweets) per shard; busiest shard "
          f"expected ~{est['busiest_shard_tweets']:,.0f} tweets at lifetime rates")
    pages = max(est["lifetime"] / SEARCH_PAGE_SIZE, len(plan))
    print(f"requests      : at least ~{math.ceil(pages):,}")


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None, paths: Paths = Paths()) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="cohort, shard plan and cost estimate; no network")
    mode.add_argument("--offline", action="store_true", help="rebuild corpus and audit from completed shards")
    mode.add_argument("--force", action="store_true", help="ignore completed shards and re-pull (costs credits)")
    ap.add_argument("--credit-budget", type=int, default=DEFAULT_BUDGET)
    ap.add_argument("--min-interval-sec", type=float, default=0.15)
    ap.add_argument("--chunk-days", type=int, default=None, help=f"default: the manifest's, else {DEFAULT_CHUNK_DAYS}")
    ap.add_argument("--max-pages-per-shard", type=int, default=DEFAULT_MAX_PAGES)
    ap.add_argument("--max-restarts", type=int, default=DEFAULT_MAX_RESTARTS)
    args = ap.parse_args(argv)

    split = load_split(paths.split)
    for needed in (paths.discovery_raw, paths.accounts):
        if not needed.exists():
            raise SystemExit(f"{needed} is missing; run TASK_09 first")
    discovery_raw = json.loads(paths.discovery_raw.read_text(encoding="utf-8"))
    accounts = load_accounts(paths.accounts)
    cohort, stats = select_smart_money_cohort(discovery_raw, accounts, split["train"]["start"])
    cohort, _ = assign_batches(cohort, split)

    previous = read_manifest(paths.manifest).get("params", {})
    chunk_days = args.chunk_days if args.chunk_days is not None else previous.get("chunk_days", DEFAULT_CHUNK_DAYS)
    plan = build_shard_plan(cohort, split, chunk_days)
    start, end = corpus_window(split)
    params = {"chunk_days": chunk_days, "max_pages_per_shard": args.max_pages_per_shard,
              "max_restarts": args.max_restarts,
              "credit_budget": args.credit_budget, "window_start": _iso(start), "window_end": _iso(end),
              "cohort_sha256": hashlib.sha256(",".join(cohort["username"]).encode()).hexdigest()}
    if not args.force:
        load_completed_shards(paths.shards, plan)  # refuse a mismatched plan before writing anything
    write_text_atomic(paths.cohort, cohort.to_csv(index=False, lineterminator="\n"))

    if args.dry_run:
        print_dry_run(paths, cohort, stats, plan, split, params, accounts, discovery_raw)
        return 0
    if not args.offline:
        code = run_pull(paths, plan, params, args.force, args.min_interval_sec)
        if code:
            return code
    df = write_corpus_outputs(paths, cohort, stats, plan, split)
    print(f"{len(df):,} tweets -> {paths.corpus.name}; audit -> {paths.report.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
