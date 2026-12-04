"""TASK_09 (Phase 1D step 1): X smart-money follow graph + 3-season calibration probe.

    python -m src.ingestion.x_smart_money_map              # live pull (once) -> raw JSON, interim CSV, audit report
    python -m src.ingestion.x_smart_money_map --offline    # rebuild CSV + report from the raw JSON; no network, no key

Stage 1 (network) writes data/raw/x_discovery_raw.json atomically and never replaces it without --force. An incomplete
run (HTTP 402 -> exit 2, credit budget -> exit 3, other failure or Ctrl-C -> exit 1) writes
data/raw/x_discovery_raw.partial.json instead and leaves the canonical raw file and all derived outputs untouched.
Stage 2 is pure and deterministic. Every date comes from configs/benchmark_split.json; probes stay inside `train`.
Ranking uses only the follow graph, bios and account hygiene: never prices, returns or outcomes.
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from src.utils.twitterapi import (CREDITS_PER_TWEET, CREDITS_PER_USD, MAX_QUERY_CHARS, APIResponseError,
                                  BudgetExceededError, InsufficientCreditsError, TwitterAPIClient, load_api_key,
                                  normalize_user_record, parse_timestamp)

ROOT = Path(__file__).resolve().parents[2]
SPLIT_PATH = ROOT / "configs" / "benchmark_split.json"
RAW_PATH = ROOT / "data" / "raw" / "x_discovery_raw.json"
CSV_PATH = ROOT / "data" / "interim" / "x_smart_money_accounts.csv"
REPORT_PATH = ROOT / "reports" / "x_discovery_audit.md"

SOLANA_ANCHOR_HANDLES = {
    "core_protocol": ("toly", "rajgokal", "calilyliu", "vibhu"),
    "defi_mev": ("0xMert_", "weremeow", "cindyleowtt", "buffalu__", "armaniferrante", "metaproph3t"),
    "research_funds": ("0xIchigo", "tarunchitra", "KyleSamani", "Austin_Federa", "SolanaLegend"),
}

MEGA_FOLLOWERS = 500_000
LOW_ACTIVITY_STATUSES = 100
MEGA_SCORE_FACTOR = 0.25
PROBE_WINDOW = timedelta(hours=48)
WIDE_WINDOW = timedelta(hours=1)
PROBE_ACCOUNTS = 30
PROBE_BATCH = 15
PROBE_MAX_PAGES = 10
WIDE_MAX_PAGES = 5
WARMUP = timedelta(hours=48)
COHORT_SIZES = (100, 150, 250)
WIDE_STRATIFIED_PER_HOUR = 20
MIN_INSIDERS_FOR_GO = 100
MIN_FOLLOWING_COVERAGE = 0.95
APP_ERROR_RETRIES = 2
DRIFT_MIN_PAGE = 5  # a page this large with no parseable user means the schema changed

SPAM_BIO_RE = re.compile(r"giveaways?|dms?\s+(?:me\s+)?for\s+promos?|100\s*x\s+calls?|paid\s+promo", re.I)
CRYPTO_BIO_RE = re.compile(
    r"\$sol\b|\bsol\b|solana|\bdefi\b|\bmev\b|\btrad(?:e|er|ers|ing)\b|\bquant(?:s|itative)?\b|\bperps?\b|crypto|"
    r"\bweb3\b|on-?chain|blockchain|validator|\bdex(?:es)?\b|\btokens?\b|stablecoin", re.I)
SPAM_TWEET_RE = re.compile(r"giveaway|airdrop|presale|dms?\s+for\s+promo|100\s*x|paid\s+promo|whitelist", re.I)
CASHTAG_RE = re.compile(r"\$[A-Za-z][A-Za-z0-9]{1,9}\b")

CSV_COLS = [
    "rank", "user_id", "username", "name", "followers", "following", "statuses_count", "is_blue_verified", "created_at",
    "anchor_overlap_count", "anchor_overlap_share", "pillar_overlap_count", "anchors_following", "pillars_following",
    "is_seed_anchor", "selectivity_ratio", "flag_mega_account", "flag_low_activity", "flag_spam_bio",
    "bio_solana_crypto_match", "smart_money_tier", "smart_money_score", "description",
]


def pillar_of() -> dict[str, str]:
    return {h: p for p, handles in SOLANA_ANCHOR_HANDLES.items() for h in handles}


def _utc(value: str) -> datetime:
    parsed = parse_timestamp(value)
    if parsed is None:
        raise ValueError(f"unparseable timestamp: {value!r}")
    return parsed


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ dates and queries
def load_split(path: Path = SPLIT_PATH) -> dict:
    splits = json.loads(Path(path).read_text())["splits"]
    return {name: {"start": _utc(s["eventStartTime_start"]), "end": _utc(s["eventStartTime_end"])}
            for name, s in splits.items()}


def derive_probe_slices(split: dict) -> list[dict]:
    """Three 48h slices (start, middle, end of train) strictly inside train; wide crowd uses each slice's first hour."""
    start, end = split["train"]["start"], split["train"]["end"]
    if end - start < PROBE_WINDOW:
        raise ValueError("train window is shorter than one probe slice")
    mid = start + (end - start) / 2
    mid = mid.replace(minute=0, second=0, microsecond=0)
    mid_start = min(max(mid - PROBE_WINDOW / 2, start), end - PROBE_WINDOW)
    slices = []
    for name, t0 in (("train_start", start), ("mid_train", mid_start), ("late_train", end - PROBE_WINDOW)):
        slices.append({"name": name, "start": _iso(t0), "end": _iso(t0 + PROBE_WINDOW),
                       "wide_start": _iso(t0), "wide_end": _iso(t0 + WIDE_WINDOW)})
    return slices


def _window_ops(t0: str, t1: str) -> str:
    return f"since_time:{int(_utc(t0).timestamp())} until_time:{int(_utc(t1).timestamp())}"


def build_from_query(handles: list[str], t0: str, t1: str) -> str:
    froms = " OR ".join(f"from:{h}" for h in handles)
    query = f"({froms}) -is:retweet lang:en {_window_ops(t0, t1)}"
    if len(query) > MAX_QUERY_CHARS:
        raise ValueError(f"from: query is {len(query)} characters (limit {MAX_QUERY_CHARS})")
    return query


def build_wide_query(t0: str, t1: str) -> str:
    return f'("$SOL" OR "Solana") -is:retweet -airdrop -giveaway -presale lang:en {_window_ops(t0, t1)}'


# ------------------------------------------------------------------ Stage 1: live collection
def paginate(fetch_page, items_key: str, max_pages: int, record: dict) -> dict:
    """Cursor loop that stops only on has_next_page False / empty next_cursor, or at `max_pages`.

    Results accumulate inside `record` page by page, so whatever was paid for survives an exception.
    """
    record.update({"items": [], "pages": 0, "exhausted": False, "hit_page_cap": False})
    cursor = None
    while record["pages"] < max_pages:
        payload = fetch_page(cursor)
        record["pages"] += 1
        record["items"].extend(payload.get(items_key) or [])
        cursor = payload.get("next_cursor")
        if payload.get("has_next_page") is False or not cursor:
            record["exhausted"] = True
            return record
    record["hit_page_cap"] = True
    return record


def _retry_app_errors(call):
    """Retry the same cursor a couple of times when a 200 response carries status "error"."""
    def wrapped(cursor):
        for attempt in range(APP_ERROR_RETRIES + 1):
            try:
                return call(cursor)
            except APIResponseError:
                if attempt == APP_ERROR_RETRIES:
                    raise
    return wrapped


def collect_anchors(client, raw: dict) -> None:
    for handle, pillar in pillar_of().items():
        entry = {"handle": handle, "pillar": pillar, "verified": False, "error": None, "profile": None}
        raw["anchors"].append(entry)
        payload = client.get_user_info(handle)
        entry["response"] = payload
        data = payload.get("data") if isinstance(payload.get("data"), dict) else None
        if payload.get("status") == "error" or not data:
            entry["error"] = str(payload.get("msg") or payload.get("message") or "no data")
        elif data.get("unavailable"):
            entry["error"] = f"unavailable: {data.get('unavailableReason') or data.get('message')}"
        else:
            entry["profile"] = normalize_user_record(data)
            entry["verified"] = True
        print(f"  anchor @{handle}: " + (f"following={entry['profile']['following']:,}" if entry["verified"]
                                         else f"NOT VERIFIED ({entry['error']})"))
    if not any(a["verified"] for a in raw["anchors"]):
        raise RuntimeError("no anchor could be verified; aborting before spending on followings")


def _compact_followings(items: list[dict]) -> tuple[list[dict], int, int]:
    users: dict[str, dict] = {}
    duplicates = unparsed = 0
    for item in items:
        try:
            user = normalize_user_record(item)
        except ValueError:
            unparsed += 1
            continue
        if user["id"] in users:
            duplicates += 1
        else:
            users[user["id"]] = user
    return list(users.values()), duplicates, unparsed


def collect_followings(client, raw: dict, max_pages: int) -> None:
    for anchor in [a for a in raw["anchors"] if a["verified"]]:
        handle = anchor["handle"]
        entry = {"anchor_handle": handle, "error": None}
        raw["followings"].append(entry)
        record: dict = {}

        def fetch(cursor, handle=handle):
            page = client.get_user_followings_page(handle, cursor=cursor, page_size=200)
            if len(page["followings"]) >= DRIFT_MIN_PAGE and not _compact_followings(page["followings"])[0]:
                normalize_user_record(page["followings"][0])  # raises with the offending keys: schema drift
            return page

        try:
            paginate(_retry_app_errors(fetch), "followings", max_pages, record)
        except APIResponseError as exc:
            entry["error"] = str(exc)
        finally:
            users, duplicates, unparsed = _compact_followings(record.get("items", []))
            entry.update({"pages": record.get("pages", 0), "exhausted": record.get("exhausted", False),
                          "hit_page_cap": record.get("hit_page_cap", False), "duplicates": duplicates,
                          "unparsed": unparsed, "users": users})
        print(f"  followings @{handle}: {len(entry['users']):,} users in {entry['pages']} pages "
              f"(exhausted={entry['exhausted']}) | credits so far {client.credits_used:,}")


def _search_slice(client, raw: dict, meta: dict, max_pages: int) -> None:
    record: dict = {}
    raw["probe"]["searches"].append(meta)
    try:
        paginate(_retry_app_errors(lambda cursor: client.advanced_search_page(meta["query"], "Latest", cursor)),
                 "tweets", max_pages, record)
    except APIResponseError as exc:
        meta["error"] = str(exc)
    finally:
        meta.update({"tweets": record.get("items", []), "pages": record.get("pages", 0), "max_pages": max_pages,
                     "exhausted": record.get("exhausted", False), "hit_page_cap": record.get("hit_page_cap", False)})
    print(f"  {meta['stream']} {meta['slice']} batch {meta['batch']}: {len(meta['tweets'])} tweets in "
          f"{meta['pages']} pages (capped={meta['hit_page_cap']}) | credits so far {client.credits_used:,}")


def collect_probe(client, raw: dict, split: dict) -> None:
    slices = derive_probe_slices(split)
    handles = select_probe_handles(score_and_rank_accounts(raw), PROBE_ACCOUNTS)
    if not handles:
        raise RuntimeError("no eligible smart-money candidates to probe")
    raw["probe"] = {"slices": slices, "handles": handles, "searches": []}
    batches = [handles[i:i + PROBE_BATCH] for i in range(0, len(handles), PROBE_BATCH)]
    for s in slices:
        for i, batch in enumerate(batches, 1):
            _search_slice(client, raw, {"stream": "smart_money", "slice": s["name"], "batch": i, "handles": batch,
                                        "start": s["start"], "end": s["end"], "error": None,
                                        "query": build_from_query(batch, s["start"], s["end"])}, PROBE_MAX_PAGES)
        _search_slice(client, raw, {"stream": "wide_crowd", "slice": s["name"], "batch": 1, "handles": [],
                                    "start": s["wide_start"], "end": s["wide_end"], "error": None,
                                    "query": build_wide_query(s["wide_start"], s["wide_end"])}, WIDE_MAX_PAGES)


def new_raw(split: dict, params: dict) -> dict:
    return {"fetched_at": _iso(datetime.now(timezone.utc)), "source": "twitterapi.io", "params": params,
            "split_snapshot": {k: {"start": _iso(v["start"]), "end": _iso(v["end"])} for k, v in split.items()},
            "complete": False, "stop_reason": None, "anchors": [], "followings": [], "probe": {}, "ledger": {}}


def _attach_ledger(raw: dict, client) -> None:
    raw["ledger"] = {"credits_used": client.credits_used, "requests_made": client.requests_made,
                     "credit_budget": client.credit_budget, "calls": list(client.ledger)}


def run_live(client, split: dict, raw: dict, max_following_pages: int) -> dict:
    """Fill `raw` in place (so the caller can persist a partial pull if anything raises)."""
    try:
        print("== Step 1: anchor verification")
        collect_anchors(client, raw)
        print("== Step 2: complete followings traversal")
        collect_followings(client, raw, max_following_pages)
        print("== Step 3: multi-season probe")
        collect_probe(client, raw, split)
        raw["complete"] = True
    finally:
        _attach_ledger(raw, client)
    return raw


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def partial_path(raw_path: Path) -> Path:
    return raw_path.with_name(raw_path.stem + ".partial.json")


def save_partial(raw: dict, raw_path: Path, client) -> Path:
    """Write the incomplete pull; an earlier partial (paid data) is renamed aside rather than overwritten."""
    path = partial_path(raw_path)
    if path.exists():
        n = 1
        while (backup := path.with_name(f"{path.stem}.{n}.json")).exists():
            n += 1
        path.replace(backup)
    write_text_atomic(path, client.redact(json.dumps(raw, ensure_ascii=False)))
    return path


# ------------------------------------------------------------------ Stage 2: ranking (pure)
def score_and_rank_accounts(raw: dict) -> pd.DataFrame:
    """One row per account (every followed account plus every verified anchor), best smart money first.

    score = (overlap + (pillars - 1) + 2 * selectivity + crypto_bio) * (0.25 if mega) * (0 if spam bio / low activity)
    Order: eligible non-mega accounts, then mega accounts, then spam / low-activity noise; by score inside each group.
    """
    pillars = pillar_of()
    verified = {a["handle"]: a for a in raw["anchors"] if a["verified"]}
    # an anchor counts toward the denominator if it returned users, or was fully traversed and follows nobody
    traversed = [f for f in raw["followings"] if f["users"] or (f.get("exhausted") and not f.get("error"))]
    n_valid = len(traversed)
    profiles: dict[str, dict] = {a["profile"]["id"]: a["profile"] for a in verified.values()}
    followed_by: dict[str, set[str]] = {}
    for entry in traversed:
        anchor = entry["anchor_handle"]
        own_id = verified[anchor]["profile"]["id"]
        for user in entry["users"]:
            if user["id"] == own_id:
                continue
            profiles.setdefault(user["id"], user)
            followed_by.setdefault(user["id"], set()).add(anchor)

    seed_ids = {a["profile"]["id"] for a in verified.values()}
    order = list(pillars)
    rows = []
    for user_id, p in profiles.items():
        anchors = sorted(followed_by.get(user_id, ()), key=order.index)
        in_pillars = [name for name in SOLANA_ANCHOR_HANDLES if any(pillars[a] == name for a in anchors)]
        overlap, n_pillars = len(anchors), len(in_pillars)
        selectivity = overlap / math.log10(max(p["followers"], 100))
        mega = p["followers"] > MEGA_FOLLOWERS
        low = p["statuses_count"] < LOW_ACTIVITY_STATUSES
        spam = bool(SPAM_BIO_RE.search(p["description"]))
        crypto = bool(CRYPTO_BIO_RE.search(f"{p['description']} {p['name']}"))
        if mega or low or spam:
            tier = "excluded_mega_or_noise"
        elif overlap >= 5 and n_pillars >= 2:
            tier = "tier_1_core_insider"
        elif overlap >= 3:
            tier = "tier_2_strong_insider"
        else:
            tier = "tier_3_watch"
        score = overlap + max(n_pillars - 1, 0) + 2.0 * selectivity + (1.0 if crypto else 0.0)
        score *= (MEGA_SCORE_FACTOR if mega else 1.0) * (0.0 if (low or spam) else 1.0)
        rows.append({
            "user_id": user_id, "username": p["username"], "name": p["name"], "followers": p["followers"],
            "following": p["following"], "statuses_count": p["statuses_count"],
            "is_blue_verified": p["is_blue_verified"], "created_at": p["created_at"],
            "anchor_overlap_count": overlap, "anchor_overlap_share": round(overlap / n_valid, 4) if n_valid else 0.0,
            "pillar_overlap_count": n_pillars, "anchors_following": ",".join(anchors),
            "pillars_following": ",".join(in_pillars), "is_seed_anchor": user_id in seed_ids,
            "selectivity_ratio": round(selectivity, 6), "flag_mega_account": mega, "flag_low_activity": low,
            "flag_spam_bio": spam, "bio_solana_crypto_match": crypto, "smart_money_tier": tier,
            "smart_money_score": round(score, 6), "description": " ".join(p["description"].split()),
            "_group": 2 if (low or spam) else 1 if mega else 0, "_handle": p["username"].lower(),
        })
    if not rows:
        return pd.DataFrame(columns=CSV_COLS)
    df = pd.DataFrame(rows).sort_values(
        ["_group", "smart_money_score", "anchor_overlap_count", "followers", "_handle", "user_id"],
        ascending=[True, False, False, True, True, True], kind="mergesort")
    df = df.drop_duplicates("_handle", keep="first").reset_index(drop=True)  # renamed/recycled handle mid-pull
    df.insert(0, "rank", range(1, len(df) + 1))
    return df[CSV_COLS]


def eligible_accounts(df: pd.DataFrame) -> pd.DataFrame:
    """Followed by at least one anchor and not mega / spam / low-activity, in rank order."""
    return df[(df["smart_money_tier"] != "excluded_mega_or_noise") & (df["anchor_overlap_count"] > 0)]


def select_probe_handles(df: pd.DataFrame, n: int = PROBE_ACCOUNTS) -> list[str]:
    return eligible_accounts(df)["username"].head(n).tolist()


# ------------------------------------------------------------------ Stage 2: probe analysis and budget (pure)
def _is_retweet(tweet: dict) -> bool:
    return bool(tweet.get("isRetweet") or tweet.get("retweeted_tweet")) or str(tweet.get("text", "")).startswith("RT @")


def analyze_search(meta: dict) -> dict:
    """Stats for one query window. A page-capped (newest-first) pull only covers [oldest tweet, window end]."""
    t0, t1 = _utc(meta["start"]), _utc(meta["end"])
    unique = {str(t.get("id")): t for t in meta["tweets"]}
    inside, times, unparsed = [], [], 0
    for tweet in unique.values():
        when = parse_timestamp(tweet.get("createdAt"))
        if when is None:
            unparsed += 1
        elif t0 <= when <= t1:
            inside.append(tweet)
            times.append(when)
    window_h = (t1 - t0).total_seconds() / 3600
    observed_h = window_h
    if meta["hit_page_cap"] and times:
        observed_h = max((t1 - min(times)).total_seconds() / 3600, 1 / 60)
    return {"tweets": inside, "n": len(inside), "outside_window": len(unique) - len(inside) - unparsed,
            "unparsed_time": unparsed, "min_ts": min(times) if times else None, "max_ts": max(times) if times else None,
            "window_hours": window_h, "observed_hours": observed_h, "per_hour": len(inside) / observed_h,
            "capped": meta["hit_page_cap"], "pages": meta["pages"], "error": meta.get("error")}


def spam_stats(tweets: list[dict]) -> dict:
    n = len(tweets)
    if not n:
        return {"spam_share": 0.0, "cashtag_stuffed_share": 0.0, "duplicate_text_share": 0.0, "retweet_share": 0.0,
                "non_en_share": 0.0, "reply_share": 0.0, "unique_authors": 0, "top_author_share": 0.0}
    texts = [str(t.get("text", "")) for t in tweets]
    authors = Counter(str((t.get("author") or {}).get("userName", "")).lower() for t in tweets)
    normalized = Counter(" ".join(re.sub(r"https?://\S+", "", x).lower().split()) for x in texts)
    return {
        "spam_share": sum(bool(SPAM_TWEET_RE.search(x)) for x in texts) / n,
        "cashtag_stuffed_share": sum(len(CASHTAG_RE.findall(x)) >= 4 for x in texts) / n,
        "duplicate_text_share": sum(c for k, c in normalized.items() if k and c > 1) / n,
        "retweet_share": sum(map(_is_retweet, tweets)) / n,
        "reply_share": sum(bool(t.get("isReply")) for t in tweets) / n,
        "non_en_share": sum((t.get("lang") or "en") != "en" for t in tweets) / n,
        "unique_authors": len(authors),
        "top_author_share": max(authors.values()) / n,
    }


def analyze_probe(raw: dict) -> list[dict]:
    """Per slice, combine the smart-money batches and the wide-crowd query."""
    results = []
    for s in raw["probe"].get("slices", []):
        mine = [m for m in raw["probe"]["searches"] if m["slice"] == s["name"]]
        smart = [analyze_search(m) for m in mine if m["stream"] == "smart_money"]
        wide = [analyze_search(m) for m in mine if m["stream"] == "wide_crowd"]
        n_accounts = sum(len(m["handles"]) for m in mine if m["stream"] == "smart_money")
        tweets = [t for r in smart for t in r["tweets"]]
        wide_tweets = [t for r in wide for t in r["tweets"]]
        mins = [r["min_ts"] for r in smart if r["min_ts"]]
        maxs = [r["max_ts"] for r in smart if r["max_ts"]]
        errors = [r["error"] for r in smart + wide if r["error"]]
        rate = sum(r["per_hour"] for r in smart) / n_accounts if n_accounts else 0.0
        results.append({
            "name": s["name"], "start": s["start"], "end": s["end"], "wide_start": s["wide_start"],
            "wide_end": s["wide_end"], "n_accounts": n_accounts, "n": len(tweets),
            "min_ts": min(mins) if mins else None, "max_ts": max(maxs) if maxs else None,
            "capped_batches": sum(r["capped"] for r in smart), "n_batches": len(smart),
            "outside_window": sum(r["outside_window"] for r in smart + wide),
            "per_account_hour": rate, "per_account_day": rate * 24, "spam": spam_stats(tweets),
            "wide_n": len(wide_tweets), "wide_per_hour": sum(r["per_hour"] for r in wide),
            "wide_capped": any(r["capped"] for r in wide),
            "wide_min_ts": min((r["min_ts"] for r in wide if r["min_ts"]), default=None),
            "wide_max_ts": max((r["max_ts"] for r in wide if r["max_ts"]), default=None),
            "wide_spam": spam_stats(wide_tweets), "errors": errors,
        })
    return results


def estimate_task10_budget(df: pd.DataFrame, probe: list[dict], split: dict) -> pd.DataFrame:
    """Projected tweets / credits / USD per cohort, span and rate scenario (min / mean / max of the 3 slices)."""
    usable = [p for p in probe if not p["errors"]]
    if not usable:
        return pd.DataFrame()
    rates = [p["per_account_hour"] for p in usable]
    wide = [p["wide_per_hour"] for p in usable]
    scenarios = lambda xs: (("min", min(xs)), ("mean", sum(xs) / len(xs)), ("max", max(xs)))  # noqa: E731
    start = split["train"]["start"] - WARMUP
    spans = (("binance (train-48h -> test end)", split["test"]["end"]),
             ("full (train-48h -> chainlink end)", split["chainlink"]["end"]))
    ranked = eligible_accounts(df)
    cohorts = [(f"Top {n}", min(n, len(ranked))) for n in COHORT_SIZES]
    cohorts.append(("All tier_1_core_insider", int((df["smart_money_tier"] == "tier_1_core_insider").sum())))
    rows = []

    def add(span, hours, cohort, accounts, scenario, per_hour):
        tweets = per_hour * hours
        credits = tweets * CREDITS_PER_TWEET
        rows.append({"span": span, "hours": int(round(hours)), "cohort": cohort, "accounts": accounts,
                     "scenario": scenario, "tweets_per_hour": per_hour, "tweets": int(round(tweets)),
                     "credits": int(round(credits)), "usd": credits / CREDITS_PER_USD})

    for span, end in spans:
        hours = (end - start).total_seconds() / 3600
        for cohort, accounts in cohorts:
            for scenario, rate in scenarios(rates):
                add(span, hours, cohort, accounts, scenario, rate * accounts)
        add(span, hours, f"Wide crowd stratified ({WIDE_STRATIFIED_PER_HOUR}/h, optional)", 0, "fixed",
            float(WIDE_STRATIFIED_PER_HOUR))
        for scenario, rate in scenarios(wide):
            add(span, hours, "Wide crowd uncensored (reference)", 0, scenario, rate)
    return pd.DataFrame(rows)


def anchor_coverage(raw: dict) -> list[dict]:
    by_handle = {f["anchor_handle"]: f for f in raw["followings"]}
    out = []
    for a in raw["anchors"]:
        f = by_handle.get(a["handle"], {})
        reported = a["profile"]["following"] if a["verified"] else None
        fetched = len(f.get("users", []))
        coverage = fetched / reported if reported else None
        full = bool(a["verified"] and f.get("exhausted") and not f.get("error")
                    and (coverage is None or coverage >= MIN_FOLLOWING_COVERAGE))
        out.append({"handle": a["handle"], "pillar": a["pillar"], "verified": a["verified"],
                    "reported": reported, "fetched": fetched, "coverage": coverage, "pages": f.get("pages", 0),
                    "exhausted": f.get("exhausted", False), "duplicates": f.get("duplicates", 0),
                    "unparsed": f.get("unparsed", 0), "full": full, "error": a.get("error") or f.get("error")})
    return out


def verdict(coverage: list[dict], probe: list[dict], df: pd.DataFrame) -> tuple[str, list[str]]:
    """NO-GO if train-start depth is unproven; GO if every check passes; otherwise CONDITIONAL."""
    first = next((p for p in probe if p["name"] == "train_start"), None)
    depth = bool(first and first["n"] > 0 and first["wide_n"] > 0)
    insiders = int(df["smart_money_tier"].isin(["tier_1_core_insider", "tier_2_strong_insider"]).sum())
    verified = [c for c in coverage if c["verified"]]
    checks = [
        (depth, "both streams return tweets inside the train-start slice"),
        (len(probe) == 3 and all(p["n"] > 0 and p["wide_n"] > 0 and not p["errors"] for p in probe),
         "all 3 seasonal slices returned data without query errors"),
        (len(verified) == len(coverage), f"anchors verified: {len(verified)}/{len(coverage)}"),
        (bool(verified) and all(c["full"] for c in verified),
         f"verified anchors with cursor exhausted and >= {MIN_FOLLOWING_COVERAGE:.0%} of reported followings: "
         f"{sum(c['full'] for c in verified)}/{len(verified)}"),
        (insiders >= MIN_INSIDERS_FOR_GO, f"tier_1 + tier_2 insiders: {insiders} (need >= {MIN_INSIDERS_FOR_GO})"),
    ]
    lines = [f"- [{'x' if ok else ' '}] {text}" for ok, text in checks]
    label = "NO-GO" if not depth else "GO" if all(ok for ok, _ in checks) else "CONDITIONAL"
    return label, lines


# ------------------------------------------------------------------ Stage 2: report (pure)
def _cell(text: str, limit: int = 90) -> str:
    text = " ".join(str(text).split()).replace("|", "/")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _table(header: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
            *("| " + " | ".join(str(c) for c in row) + " |" for row in rows)]


def _ts(value) -> str:
    return _iso(value) if value else "n/a"


def build_x_discovery_audit(raw: dict, df: pd.DataFrame, split: dict) -> str:
    ledger = raw["ledger"]
    coverage = anchor_coverage(raw)
    probe = analyze_probe(raw)
    budget = estimate_task10_budget(df, probe, split)
    label, checks = verdict(coverage, probe, df)
    used, cap = ledger["credits_used"], ledger["credit_budget"]
    by_endpoint: dict[str, list[int]] = {}
    for call in ledger["calls"]:
        agg = by_endpoint.setdefault(call["endpoint"], [0, 0, 0])
        agg[0] += 1
        agg[1] += call["items"]
        agg[2] += call["credits"]

    L = ["# X Smart-Money Discovery Audit (TASK_09, Phase 1D step 1)", "",
         f"- Raw pull: `data/raw/x_discovery_raw.json`, fetched_at {raw['fetched_at']}.",
         f"- All dates derive from `configs/benchmark_split.json`; probe slices lie inside `train` "
         f"({_iso(split['train']['start'])} -> {_iso(split['train']['end'])}).", "",
         "## Credit and request summary", "",
         f"- Estimated spend: **{used:,} credits = ${used / CREDITS_PER_USD:.2f}** of a {cap:,}-credit "
         f"(${cap / CREDITS_PER_USD:.2f}) budget; {ledger['requests_made']:,} requests.",
         f"- Stop reason: {raw.get('stop_reason') or 'none (completed)'}.",
         "- Credits are estimated from the published schedule, not read from the account balance.", ""]
    L += _table(["endpoint", "calls", "items returned", "credits"],
                [[f"`{k}`", v[0], f"{v[1]:,}", f"{v[2]:,}"] for k, v in sorted(by_endpoint.items())])

    L += ["", "## Anchors and follow-graph traversal", ""]
    L += _table(["anchor", "pillar", "verified", "reported following", "fetched", "coverage", "pages",
                 "cursor exhausted", "full", "note"],
                [[f"`{c['handle']}`", c["pillar"], "Y" if c["verified"] else "N",
                  "n/a" if c["reported"] is None else f"{c['reported']:,}", f"{c['fetched']:,}",
                  "n/a" if c["coverage"] is None else f"{c['coverage']:.1%}", c["pages"],
                  "Y" if c["exhausted"] else "N", "Y" if c["full"] else "N",
                  _cell(c["error"] or "", 60) or "-"] for c in coverage])
    total = sum(c["fetched"] for c in coverage)
    reported = sum(c["reported"] or 0 for c in coverage)
    L += ["", f"Followings fetched: {total:,} of {reported:,} reported; {len(df):,} unique accounts in the graph; "
          f"duplicates dropped: {sum(c['duplicates'] for c in coverage):,}; unparsed records: "
          f"{sum(c['unparsed'] for c in coverage):,}. Gaps between reported and fetched can come from deactivated or "
          "suspended accounts that the list endpoint omits; this pull cannot distinguish that from API truncation."]

    L += ["", "## Overlap distribution and tiers", ""]
    L += _table(["followed by at least", "accounts", "of which eligible (not mega / spam / low-activity)"],
                [[f"{k} anchors", f"{int((df['anchor_overlap_count'] >= k).sum()):,}",
                  f"{int((eligible_accounts(df)['anchor_overlap_count'] >= k).sum()):,}"] for k in (2, 3, 4, 5, 7, 10)])
    tiers = ["tier_1_core_insider", "tier_2_strong_insider", "tier_3_watch", "excluded_mega_or_noise"]
    L += [""] + _table(["tier", "accounts"], [[f"`{t}`", f"{int((df['smart_money_tier'] == t).sum()):,}"]
                                              for t in tiers])
    L += ["", f"Flags (overlapping): mega (> {MEGA_FOLLOWERS:,} followers) {int(df['flag_mega_account'].sum()):,}; "
          f"low activity (< {LOW_ACTIVITY_STATUSES} posts) {int(df['flag_low_activity'].sum()):,}; "
          f"spam bio {int(df['flag_spam_bio'].sum()):,}."]

    L += ["", "## Top 40 discovered smart-money insiders (seed anchors excluded)", "",
          "score = (overlap + (pillars - 1) + 2 x selectivity + crypto-bio) x 0.25 if mega x 0 if spam / low-activity; "
          "selectivity = overlap / log10(max(followers, 100)). Mega accounts always rank below eligible accounts.", ""]
    top = eligible_accounts(df)
    top = top[~top["is_seed_anchor"]].head(40)
    L += _table(["#", "handle", "name", "followers", "overlap", "pillars", "tier", "bio", "score"],
                [[i, f"`{r.username}`", _cell(r.name, 30), f"{r.followers:,}", r.anchor_overlap_count,
                  r.pillar_overlap_count, "_".join(r.smart_money_tier.split("_")[:2]),
                  _cell(r.description) or "-", f"{r.smart_money_score:.2f}"]
                 for i, r in enumerate(top.itertuples(index=False), 1)])

    L += ["", "## 3-season historical depth and volume probe", "",
          f"Stream 1: top {len(raw['probe'].get('handles', []))} eligible accounts "
          f"({int(df[df['username'].isin(raw['probe'].get('handles', []))]['is_seed_anchor'].sum())} of them seed "
          f"anchors), {PROBE_BATCH} per `from:` query, 48h per slice, max {PROBE_MAX_PAGES} pages per batch. "
          "Page-capped batches use a censoring-corrected rate (tweets / hours from oldest tweet to window end).", ""]
    L += _table(["slice", "window (UTC)", "tweets", "oldest tweet", "newest tweet", "capped batches",
                 "tweets/account/day", "spam share", "retweet share", "reply share", "authors"],
                [[p["name"], f"{p['start']} -> {p['end']}", p["n"], _ts(p["min_ts"]), _ts(p["max_ts"]),
                  f"{p['capped_batches']}/{p['n_batches']}", f"{p['per_account_day']:.2f}",
                  f"{p['spam']['spam_share']:.1%}", f"{p['spam']['retweet_share']:.1%}", f"{p['spam']['reply_share']:.1%}",
                  p["spam"]["unique_authors"]]
                 for p in probe])
    L += ["", f"Stream 2: wide `$SOL` crowd, first hour of each slice, max {WIDE_MAX_PAGES} pages.", ""]
    L += _table(["slice", "hour start", "tweets", "oldest tweet", "newest tweet", "page cap hit", "est. tweets/hour",
                 "spam share", "4+ cashtags", "duplicate text", "retweet share", "authors", "top author"],
                [[p["name"], p["wide_start"], p["wide_n"], _ts(p["wide_min_ts"]), _ts(p["wide_max_ts"]),
                  "Y" if p["wide_capped"] else "N", f"{p['wide_per_hour']:,.0f}",
                  f"{p['wide_spam']['spam_share']:.1%}", f"{p['wide_spam']['cashtag_stuffed_share']:.1%}",
                  f"{p['wide_spam']['duplicate_text_share']:.1%}", f"{p['wide_spam']['retweet_share']:.1%}",
                  p["wide_spam"]["unique_authors"], f"{p['wide_spam']['top_author_share']:.1%}"] for p in probe])
    first = next((p for p in probe if p["name"] == "train_start"), None)
    if first and first["min_ts"]:
        lag = (first["min_ts"] - _utc(first["start"])).total_seconds() / 60
        L += ["", f"Train-start depth: the oldest Stream 1 tweet is {lag:,.0f} minutes after `train` start "
              f"({_ts(first['min_ts'])}). Tweets returned outside a requested window across all slices: "
              f"{sum(p['outside_window'] for p in probe)}."]
    errors = [f"- {p['name']}: {_cell(e, 150)}" for p in probe for e in p["errors"]]
    if errors:
        L += ["", "Query errors (affected slices are left out of the budget):", *errors]

    L += ["", "## Projected 1-year TASK_10 budget", ""]
    if budget.empty:
        L += ["No usable probe slice, so no projection."]
    else:
        L += ["`tweets = rate x hours`; 15 credits per tweet; $1 = 100,000 credits. Account cohorts take the top-N "
              "eligible accounts and apply the probe cohort's per-account rate (min / mean / max across the slices). "
              "Excludes 15-credit minimum charges on empty pages and any retries.", ""]
        for span, group in budget.groupby("span", sort=False):
            L += [f"### {span}: {group['hours'].iloc[0]:,} hours", ""]
            L += _table(["cohort", "accounts", "scenario", "tweets/hour", "tweets", "credits", "USD"],
                        [[r.cohort, r.accounts or "-", r.scenario, f"{r.tweets_per_hour:,.1f}", f"{r.tweets:,}",
                          f"{r.credits:,}", f"${r.usd:,.2f}"] for r in group.itertuples(index=False)])
            L.append("")

    L += ["## Caveats", "",
          "- The follow graph and profile fields are a snapshot taken at `fetched_at`, after every split window. "
          "Applying it to historical tweets is a selection look-ahead (who anchors follow, and follower counts, were "
          "not knowable at `train` time), even though no price or outcome enters the ranking.",
          "- Per-account rates come from the highest-ranked accounts and are likely not representative of lower ranks.",
          "- Historical search only returns tweets that still exist; deletions and suspensions bias older slices.",
          "- Three 48h slices (and three 1h crowd slices) are a calibration sample, not a seasonal census.",
          "", "## Go / no-go", "", f"**{label}.**", "", *checks, "",
          "GO if every check passes; NO-GO if train-start depth is unproven; otherwise CONDITIONAL. "
          "Cost is not part of the verdict; the Architect makes the final call.", ""]
    return "\n".join(L)


def write_outputs(raw: dict, split: dict, csv_path: Path = CSV_PATH, report_path: Path = REPORT_PATH) -> pd.DataFrame:
    df = score_and_rank_accounts(raw)
    report = build_x_discovery_audit(raw, df, split)
    write_text_atomic(csv_path, df.to_csv(index=False, lineterminator="\n"))
    write_text_atomic(report_path, report)
    return df


def main(argv: list[str] | None = None, raw_path: Path = RAW_PATH, csv_path: Path = CSV_PATH,
         report_path: Path = REPORT_PATH, split_path: Path = SPLIT_PATH) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true", help="rebuild CSV and report from the raw JSON; no network")
    ap.add_argument("--force", action="store_true", help="re-pull and replace an existing raw JSON (costs credits)")
    ap.add_argument("--max-following-pages", type=int, default=100)
    ap.add_argument("--credit-budget", type=int, default=500_000)
    ap.add_argument("--min-interval-sec", type=float, default=0.2)
    args = ap.parse_args(argv)
    if args.offline and args.force:
        ap.error("--offline and --force are mutually exclusive")
    split = load_split(split_path)

    if args.offline and not raw_path.exists():
        raise SystemExit(f"--offline needs {raw_path}")
    if args.offline or (raw_path.exists() and not args.force):
        if not args.offline:
            print(f"{raw_path.name} exists (immutable); no network calls. Use --force to re-pull.")
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
    else:
        client = TwitterAPIClient(load_api_key(), args.min_interval_sec, args.credit_budget)
        raw = new_raw(split, {"max_following_pages": args.max_following_pages, "credit_budget": args.credit_budget,
                              "min_interval_sec": args.min_interval_sec})
        try:
            run_live(client, split, raw, args.max_following_pages)
        except (Exception, KeyboardInterrupt) as exc:
            code = 2 if isinstance(exc, InsufficientCreditsError) else 3 if isinstance(exc, BudgetExceededError) else 1
            raw["stop_reason"] = client.redact(f"{type(exc).__name__}: {exc}")
            path = save_partial(raw, raw_path, client)
            print(f"STOPPED: {raw['stop_reason']}\npartial results -> {path} "
                  f"({client.credits_used:,} credits used)")
            return code
        write_text_atomic(raw_path, client.redact(json.dumps(raw, ensure_ascii=False)))
        print(f"saved {raw_path.name} | {client.credits_used:,} credits (${client.credits_used / CREDITS_PER_USD:.2f})")

    df = write_outputs(raw, split, csv_path, report_path)
    print(f"{len(df):,} accounts -> {csv_path.name}; audit -> {report_path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
