"""TASK_10 X smart-money corpus: synthetic tests use fake HTTP only; data tests verify the pulled corpus."""
import json
import re
import socket
import zlib
from datetime import timedelta

import pandas as pd
import pytest
import requests

from src.ingestion import x_smart_money_corpus as c
from src.ingestion.x_smart_money_map import CSV_COLS, SOLANA_ANCHOR_HANDLES
from src.utils import http
from src.utils import twitterapi as api

synthetic = pytest.mark.synthetic
data = pytest.mark.data

FAKE_KEY = "sk-test-SECRET-0123456789"
SPLIT = c.load_split()
TRAIN_START = SPLIT["train"]["start"]
OLD = "2020-01-01T00:00:00Z"
NEW = c._iso(TRAIN_START + timedelta(days=1))
MEGA_ANCHORS = ("toly", "rajgokal", "mert", "weremeow")


# ------------------------------------------------------------------ fixtures
def account(uid, username, score, followers=5_000, created=OLD, overlap=6, **flags):
    row = {col: "" for col in CSV_COLS}
    row.update({"rank": uid, "user_id": str(uid), "username": username, "name": username, "followers": followers,
                "following": 10, "statuses_count": 2_000, "created_at": created, "anchor_overlap_count": overlap,
                "pillar_overlap_count": 3, "smart_money_score": score, "flag_mega_account": followers > 500_000,
                "flag_low_activity": False, "flag_spam_bio": False, "is_seed_anchor": False})
    row.update(flags)
    return row


def make_inputs(n_insiders=160, handle=lambda i: f"insider{i:03d}"):
    listed = [h for hs in SOLANA_ANCHOR_HANDLES.values() for h in hs]
    anchors, rows = [], []
    for i, h in enumerate(listed):
        if h == "0xMert_":
            anchors.append({"handle": h, "verified": False, "profile": None})
            continue
        anchors.append({"handle": h, "verified": True, "profile": {"username": h}})
        rows.append(account(i + 1, h, 5.0, followers=2_000_000 if h in MEGA_ANCHORS else 50_000))
    rows.append(account(500, "mert", 5.0, followers=2_200_000))
    rows += [account(900, "megaoutsider", 99.0, followers=3_000_000),
             account(901, "spammy", 99.0, flag_spam_bio=True), account(902, "sleepy", 99.0, flag_low_activity=True),
             account(903, "toolate", 98.0, created=NEW), account(904, "nodate", 97.0, created=""),
             account(905, "TOLY", 96.0), account(1, "renamedtoly", 95.5)]
    rows += [account(1000 + i, handle(i), 90.0 - i * 0.1) for i in range(n_insiders)]
    discovery_raw = {"fetched_at": "2027-01-01T00:00:00Z", "anchors": anchors,
                     "probe": {"slices": [{"name": "train_start", "start": OLD, "end": NEW, "wide_start": OLD,
                                           "wide_end": NEW}],
                               "searches": [{"slice": "train_start", "stream": "smart_money", "handles": ["a"],
                                             "start": OLD, "end": NEW, "tweets": [{"id": "1", "createdAt": OLD}],
                                             "hit_page_cap": False, "pages": 1}]}}
    return discovery_raw, pd.DataFrame(rows, columns=CSV_COLS)


@pytest.fixture
def paths(tmp_path):
    discovery_raw, accounts = make_inputs()
    p = c.Paths(discovery_raw=tmp_path / "discovery.json", accounts=tmp_path / "accounts.csv",
                cohort=tmp_path / "cohort.csv", shards=tmp_path / "shards", manifest=tmp_path / "manifest.json",
                corpus=tmp_path / "tweets.csv", report=tmp_path / "audit.md")
    p.discovery_raw.write_text(json.dumps(discovery_raw))
    accounts.to_csv(p.accounts, index=False)
    return p


def tweet(tid, when, author="toly", text="gm $SOL", **extra):
    stamp = pd.Timestamp(when).strftime("%a %b %d %H:%M:%S +0000 %Y")
    return {"id": str(tid), "createdAt": stamp, "text": text, "author": {"id": "1", "userName": author},
            "isReply": False, "isRetweet": False, "likeCount": 3, "viewCount": 10, "replyCount": 0,
            "retweetCount": 0, "lang": "en", **extra}


class FakeSearch:
    """Two tweets per (first handle, since_time), newest first, one per page; honours until_time like the real API."""

    def __init__(self, fail_after=None, failure=402):
        self.calls, self.queries, self.fail_after, self.failure = 0, [], fail_after, failure

    def __call__(self, url, params=None, headers=None, timeout=None):
        if self.fail_after is not None and self.calls >= self.fail_after:
            if self.failure == "interrupt":
                raise KeyboardInterrupt
            return self._response(self.failure, {})
        self.calls += 1
        query = params["query"]
        self.queries.append(query)
        since, until = map(int, re.findall(r"_time:(\d+)", query))
        author = re.search(r"from:(\w+)", query).group(1)
        found = [tweet(f"{since}{off}{zlib.crc32(author.encode())}", pd.Timestamp(since + off, unit="s", tz="UTC"), author,
                       isReply=off == 7200) for off in (7200, 3600) if since + off < until]
        page = int(params.get("cursor") or 0)
        more = page + 1 < len(found)
        return self._response(200, {"tweets": found[page:page + 1], "has_next_page": more,
                                    "next_cursor": str(page + 1) if more else ""})

    @staticmethod
    def _response(status, body):
        r = requests.Response()
        r.status_code, r._content, r.url = status, json.dumps(body).encode(), "https://api.twitterapi.io/x"
        return r


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setenv(api.KEY_ENV, FAKE_KEY)
    monkeypatch.setattr(http.time, "sleep", lambda s: None)

    def install(fake):
        monkeypatch.setattr(http.requests, "get", fake)
        return fake

    return install


def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network or key used")

    monkeypatch.setattr(http.requests, "get", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(c, "load_api_key", boom)
    monkeypatch.setattr(c, "TwitterAPIClient", boom)
    monkeypatch.delenv(api.KEY_ENV, raising=False)


LIVE = ["--min-interval-sec", "0", "--chunk-days", "120"]


def plan_size(paths, chunk_days=120):
    raw = json.loads(paths.discovery_raw.read_text())
    cohort, _ = c.select_smart_money_cohort(raw, c.load_accounts(paths.accounts), TRAIN_START)
    return len(c.build_shard_plan(cohort, SPLIT, chunk_days))


# ------------------------------------------------------------------ cohort
@synthetic
def test_cohort_keeps_all_anchors_and_filters_insiders():
    cohort, stats = c.select_smart_money_cohort(*make_inputs(), TRAIN_START)
    names = set(cohort["username"])
    assert len(cohort) == 150 and cohort["username"].is_unique and cohort["user_id"].is_unique
    assert cohort["cohort_rank"].tolist() == list(range(1, 151))
    assert cohort["is_seed_anchor"].sum() == 15 and cohort["is_seed_anchor"].head(15).all()
    assert {h.lower() for h in MEGA_ANCHORS} <= names and "0xmert_" not in names
    assert not {"megaoutsider", "spammy", "sleepy", "toolate", "nodate", "renamedtoly"} & names
    assert (cohort["username"] == cohort["username"].str.lower()).all()
    assert stats["excluded_created_pool"] == 2 and stats["excluded_created_above_cutoff"] == 2
    assert "insider134" in names and "insider135" not in names  # top 135 by score
    assert list(cohort.columns) == [col for col in c.COHORT_COLS]


@synthetic
def test_cohort_ties_break_on_overlap_then_username():
    discovery_raw, accounts = make_inputs(n_insiders=133)
    extra = pd.DataFrame([account(2001, "zeta", 1.0, overlap=9), account(2002, "beta", 1.0, overlap=3),
                          account(2003, "alpha", 1.0, overlap=3)], columns=CSV_COLS)
    cohort, _ = c.select_smart_money_cohort(discovery_raw, pd.concat([accounts, extra]), TRAIN_START)
    assert cohort["username"].tail(2).tolist() == ["zeta", "alpha"]


@synthetic
def test_anchor_without_created_at_is_kept_and_late_anchor_raises():
    discovery_raw, accounts = make_inputs()
    accounts.loc[accounts["username"] == "toly", "created_at"] = ""
    cohort, stats = c.select_smart_money_cohort(discovery_raw, accounts, TRAIN_START)
    assert stats["anchors_missing_created_at"] == ["toly"] and "toly" in set(cohort["username"])
    accounts.loc[accounts["username"] == "toly", "created_at"] = NEW
    with pytest.raises(ValueError, match="anti-survivorship"):
        c.select_smart_money_cohort(discovery_raw, accounts, TRAIN_START)


# ------------------------------------------------------------------ queries, window, plan
@synthetic
@pytest.mark.parametrize("width", [4, 15])
def test_every_query_fits_512_characters(width):
    discovery_raw, accounts = make_inputs(handle=lambda i: f"u{i:0{width - 1}d}")
    cohort, _ = c.select_smart_money_cohort(discovery_raw, accounts, TRAIN_START)
    plan = c.build_shard_plan(cohort, SPLIT)
    assert all(len(s["query"]) <= 512 and len(s["handles"]) <= 15 for s in plan)
    first = [s for s in plan if s["chunk_id"] == 0]
    assert sorted(h for s in first for h in s["handles"]) == sorted(cohort["username"])
    assert "-is:retweet lang:en since_time:" in plan[0]["query"] and "-filter:replies" not in plan[0]["query"]


@synthetic
def test_long_handles_split_into_extra_batches():
    start, end = c.corpus_window(SPLIT)
    batches = c.pack_batches([f"{i:015d}" for i in range(30)], start, end, max_handles=30)
    assert len(batches) > 1 and sum(map(len, batches)) == 30
    for batch in batches:
        assert len(c.build_from_query(batch, c._iso(start), c._iso(end))) <= 512


@synthetic
def test_window_and_chunks_come_from_config(tmp_path):
    start, end = c.corpus_window(SPLIT)
    assert start == SPLIT["train"]["start"] - timedelta(hours=48) and end == SPLIT["chainlink"]["end"]
    chunks = c.build_chunks(start, end, 7)
    assert chunks[0][0] == start and chunks[-1][1] == end
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:]))
    assert all(timedelta(0) < t1 - t0 <= timedelta(days=7) for t0, t1 in chunks)
    moved = json.loads(c.Paths().split.read_text())
    moved["splits"]["train"]["eventStartTime_start"] = "2031-01-03T00:00:00+00:00"
    moved["splits"]["chainlink"]["eventStartTime_end"] = "2031-02-01T00:00:00+00:00"
    path = tmp_path / "split.json"
    path.write_text(json.dumps(moved))
    assert [c._iso(t) for t in c.corpus_window(c.load_split(path))] == ["2031-01-01T00:00:00Z", "2031-02-01T00:00:00Z"]
    assert not re.search(r"20\d\d-\d\d-\d\d", (c.ROOT / "src/ingestion/x_smart_money_corpus.py").read_text())


@synthetic
def test_dry_run_uses_no_network_or_key_and_writes_only_the_cohort(paths, monkeypatch, capsys):
    no_network(monkeypatch)
    assert c.main(["--dry-run"], paths) == 0
    out = capsys.readouterr().out
    assert "150 accounts = 15 seed anchors + 135 insiders" in out and "max query" in out
    assert paths.cohort.exists()
    assert not (paths.shards.exists() or paths.manifest.exists() or paths.corpus.exists() or paths.report.exists())


# ------------------------------------------------------------------ resumability
@synthetic
@pytest.mark.parametrize("failure,code", [(402, 2), ("interrupt", 130), (401, 1)])
def test_stop_midway_preserves_shards_and_resume_skips_them(paths, online, failure, code):
    total = plan_size(paths)
    first = online(FakeSearch(fail_after=14, failure=failure))  # 4 calls per shard: initial 2 pages + 2 dry restarts
    assert c.main(LIVE, paths) == code
    saved = {p.name: p.read_bytes() for p in paths.shards.glob("*.json")}
    assert len(saved) == 3  # the 4th shard was half pulled and is not written
    manifest = c.read_manifest(paths.manifest)
    assert manifest["completed_count"] == 3 and manifest["remaining_count"] == total - 3
    assert manifest["credits_used_cumulative"] == 14 * 15 and manifest["status"] == "stopped"
    assert not paths.corpus.exists() and not paths.report.exists()

    second = online(FakeSearch())
    assert c.main(["--min-interval-sec", "0"], paths) == 0  # chunk size is picked up from the manifest
    assert second.calls == 4 * (total - 3)
    assert not set(second.queries) & set(first.queries[:12])
    assert all((paths.shards / name).read_bytes() == body for name, body in saved.items())
    manifest = c.read_manifest(paths.manifest)
    assert manifest["status"] == "complete" and manifest["credits_used_cumulative"] == (14 + 4 * (total - 3)) * 15

    third = online(FakeSearch())
    assert c.main(LIVE, paths) == 0 and third.calls == 0


@synthetic
def test_budget_is_cumulative_across_runs(paths, online):
    online(FakeSearch())
    args = LIVE + ["--credit-budget", "450"]
    assert c.main(args, paths) == 3
    spent = c.read_manifest(paths.manifest)["credits_used_cumulative"]
    assert 0 < spent <= 450 and list(paths.shards.glob("*.json"))
    again = online(FakeSearch())
    assert c.main(args, paths) == 3
    assert c.read_manifest(paths.manifest)["credits_used_cumulative"] <= 450 and again.calls <= 1


@synthetic
def test_changed_plan_refuses_to_mix_or_overwrite_shards(paths, online):
    online(FakeSearch(fail_after=4))
    assert c.main(LIVE, paths) == 2
    saved = {p.name: p.read_bytes() for p in paths.shards.glob("*.json")}
    fake = online(FakeSearch())
    with pytest.raises(c.PlanMismatch):
        c.main(["--min-interval-sec", "0", "--chunk-days", "100"], paths)
    assert fake.calls == 0 and {p.name: p.read_bytes() for p in paths.shards.glob("*.json")} == saved


@synthetic
def test_page_cap_and_cursor_loop_are_flagged(paths, online):
    class Endless(FakeSearch):
        cursor = staticmethod(lambda n: f"c{n}")

        def __call__(self, url, params=None, headers=None, timeout=None):
            self.calls += 1
            return self._response(200, {"tweets": [], "has_next_page": True, "next_cursor": self.cursor(self.calls)})

    raw = json.loads(paths.discovery_raw.read_text())
    cohort, _ = c.select_smart_money_cohort(raw, c.load_accounts(paths.accounts), TRAIN_START)
    shard = c.build_shard_plan(cohort, SPLIT)[0]
    online(Endless())
    record = c.pull_shard(api.TwitterAPIClient(FAKE_KEY, 0, 10**9), shard, 5)
    assert record["hit_page_cap"] and record["pages_fetched"] == 5 and record["credits_used"] == 75
    assert record["restarts_used"] == 0 and not record["hit_restart_cap"]
    looping = Endless()
    looping.cursor = lambda n: "same"
    online(looping)
    record = c.pull_shard(api.TwitterAPIClient(FAKE_KEY, 0, 10**9), shard, 50)
    assert record["cursor_loop"] and not record["hit_page_cap"]
    assert record["restarts_used"] == 2 and record["pages_fetched"] == 6  # a looping run is ended and restarted


# ------------------------------------------------------------------ watermark-restart recovery
class TruncatingSearch:
    """Newest-first search over fixed tweets that claims "no next page" after `per_run` tweets of any cursor run."""

    def __init__(self, stamps, per_run, page=2, empty_calls=()):
        self.stamps, self.per_run, self.page, self.empty_calls = stamps, per_run, page, set(empty_calls)
        self.queries = []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.queries.append(params["query"])
        if len(self.queries) in self.empty_calls:
            return FakeSearch._response(200, {"tweets": [], "has_next_page": False, "next_cursor": ""})
        since, until = map(int, re.findall(r"_time:(\d+)", params["query"]))
        found = sorted(((ts, tid) for tid, ts in self.stamps.items() if since <= ts < until), reverse=True)
        found = found[:self.per_run]
        start = int(params.get("cursor") or 0)
        chunk = found[start:start + self.page]
        more = start + self.page < len(found)
        return FakeSearch._response(200, {
            "tweets": [tweet(tid, pd.Timestamp(ts, unit="s", tz="UTC")) for ts, tid in chunk],
            "has_next_page": more, "next_cursor": str(start + self.page) if more else ""})

    def windows(self):
        return [tuple(map(int, re.findall(r"_time:(\d+)", q))) for q in self.queries]


def one_shard():
    cohort, _ = c.select_smart_money_cohort(*make_inputs(), TRAIN_START)
    return c.build_shard_plan(cohort, SPLIT)[0]


def pull(shard, **kw):
    return c.pull_shard(api.TwitterAPIClient(FAKE_KEY, 0, 10**9), shard, 150, **kw)


@synthetic
def test_premature_end_is_recovered_by_watermark_restart(online):
    shard = one_shard()
    since, until = shard["since_time"], shard["until_time"]
    stamps = {str(100 + i): since + 1000 * (i + 1) for i in range(11)}
    fake = online(TruncatingSearch(stamps, per_run=4))
    record = pull(shard)
    ids = [t["id"] for t in record["tweets"]]
    assert sorted(ids) == sorted(stamps) and len(ids) == len(set(ids))
    assert record["tweets_recovered_via_restart"] == 7 and record["runs"][0]["new"] == 4
    assert record["restarts_used"] >= 4 and not (record["hit_restart_cap"] or record["hit_page_cap"])
    assert [r["new"] for r in record["runs"][-2:]] == [0, 0]
    windows = fake.windows()
    assert {w[0] for w in windows} == {since} and windows[0][1] == until
    assert windows[-1][1] == min(stamps.values()) + 1  # one-second overlap below the oldest saved tweet
    assert record["query"] == shard["query"]


@synthetic
def test_transient_empty_first_reply_is_recovered(online):
    shard = one_shard()
    stamps = {str(100 + i): shard["since_time"] + 500 * (i + 1) for i in range(6)}
    fake = online(TruncatingSearch(stamps, per_run=100, empty_calls={1}))
    record = pull(shard)
    assert len(record["tweets"]) == 6 and record["runs"][0]["new"] == 0
    assert record["tweets_recovered_via_restart"] == 6
    assert fake.windows()[1] == (shard["since_time"], shard["until_time"])  # unchanged while nothing is saved


@synthetic
def test_a_truly_empty_shard_needs_two_dry_restarts(online):
    online(TruncatingSearch({}, per_run=10))
    record = pull(one_shard())
    assert record["tweets"] == [] and record["restarts_used"] == 2 and record["credits_used"] == 45


@synthetic
def test_same_second_tweets_are_preserved_without_looping(online):
    shard = one_shard()
    t = shard["since_time"] + 5000
    stamps = {"900": t + 20, "899": t + 10, "505": t, "504": t, "503": t, "100": t - 10, "099": t - 20}
    fake = online(TruncatingSearch(stamps, per_run=4))  # the first run is cut inside the shared second
    record = pull(shard)
    assert sorted(x["id"] for x in record["tweets"]) == sorted(stamps)
    assert fake.windows()[2][1] == t + 1 and record["restarts_used"] <= 5 and not record["hit_restart_cap"]
    # even a second holding more tweets than one run returns must terminate
    stuck = online(TruncatingSearch({str(i): t for i in range(10)}, per_run=3))
    record = pull(shard)
    assert len(record["tweets"]) == 3 and record["restarts_used"] == 2 and len(stuck.queries) < 10


@synthetic
def test_restart_cap_is_flagged(online):
    shard = one_shard()
    online(TruncatingSearch({str(100 + i): shard["since_time"] + 100 * (i + 1) for i in range(40)}, per_run=2))
    record = pull(shard, max_restarts=3)
    assert record["hit_restart_cap"] and record["restarts_used"] == 3 and len(record["tweets"]) < 40
    diag = c.shard_diagnostics([shard], {shard["name"]: record})
    assert diag["restart_capped"] == [shard["name"]] and diag["recovered"] == record["tweets_recovered_via_restart"]


@synthetic
def test_shards_without_restart_recovery_are_refused(paths, online):
    online(FakeSearch(fail_after=4))
    assert c.main(LIVE, paths) == 2
    path = next(paths.shards.glob("*.json"))
    record = json.loads(path.read_text())
    del record["restarts_used"]
    path.write_text(json.dumps(record))
    fake = online(FakeSearch())
    with pytest.raises(c.PlanMismatch, match="watermark-restart"):
        c.main(LIVE, paths)
    assert fake.calls == 0


# ------------------------------------------------------------------ cleaning, audit, determinism
@synthetic
def test_cleaning_rules():
    cohort = pd.DataFrame([{"cohort_rank": 1, "username": "toly", "user_id": "1", "is_seed_anchor": True}])
    start, end = c.corpus_window(SPLIT)
    t = start + timedelta(days=3)
    tweets = [tweet(30, t + timedelta(hours=1), "Toly", "  later  ", isReply=True, quoted_tweet=True),
              tweet(20, t, text="null"), tweet(20, t, text="duplicate"),
              tweet(9, t, text="line\r\nbreak", likeCount=None),
              tweet(40, t, isRetweet=True), tweet(41, t, text="RT @x: hi"),
              tweet(42, start - timedelta(seconds=1)), tweet(43, end + timedelta(seconds=1)),
              tweet(44, t, author="stranger"), tweet(45, t, text="   "), tweet(46, end)]
    df, drops = c.compile_clean_corpus([{"chunk_id": 0, "batch_id": 0, "tweets": tweets}], cohort, start, end)
    assert df["tweet_id"].tolist() == ["9", "20", "30", "46"]
    assert drops == {"raw": 11, "missing_id_or_time": 0, "retweet": 2, "outside_window": 2, "author_not_in_cohort": 1,
                     "empty_text": 1, "duplicate_id": 1}
    assert df["text"].tolist() == ["line\nbreak", "null", "later", "gm $SOL"]
    assert df["is_reply"].tolist() == [False, False, True, False] and df["is_quote"].tolist()[2]
    assert pd.isna(df["like_count"].iloc[0]) and list(df.columns) == c.CORPUS_COLS
    assert set(df["author_username"]) == {"toly"}


@synthetic
def test_rolling_coverage_ends_strictly_before_the_decision_hour():
    start, _ = c.corpus_window(SPLIT)
    first = SPLIT["val"]["start"]
    stamps = [c._iso(first + timedelta(minutes=i)) for i in range(10)]  # all inside the first val hour
    df = pd.DataFrame({"created_at": stamps, "is_reply": [False] * 10})
    cov = {row["split"]: row for row in c.coverage_by_split(df, SPLIT)}
    val = cov["val"]
    assert val["tweets"] == 10 and val["hour_coverage"] == pytest.approx(1 / val["hours"])
    # decision hours 1..12 after the burst see it; the burst hour itself does not
    assert val["rolling_coverage"] == pytest.approx(c.ROLLING_HOURS / val["windows"])
    assert cov["train"]["rolling_coverage"] == 0
    assert cov["warmup"]["hours"] == 48 and cov["warmup"]["windows"] == 48 - c.ROLLING_HOURS
    assert cov["warmup"]["max_empty_gap"] == 48


@synthetic
def test_offline_rebuild_is_byte_identical_without_network(paths, online, monkeypatch, capsys):
    online(FakeSearch())
    assert c.main(LIVE, paths) == 0
    out = capsys.readouterr().out
    outputs = (paths.cohort, paths.corpus, paths.report, paths.manifest)
    first = [p.read_bytes() for p in outputs]
    assert all(FAKE_KEY not in text for text in [out, *(p.read_text() for p in outputs),
                                                 *(p.read_text() for p in paths.shards.glob("*.json"))])
    no_network(monkeypatch)
    for _ in range(2):
        assert c.main(["--offline"], paths) == 0
        assert [p.read_bytes() for p in outputs] == first
    df = c.load_corpus(paths.corpus)
    assert len(df) == 2 * plan_size(paths) and df["tweet_id"].is_unique and df["is_reply"].mean() == 0.5
    report = paths.report.read_text()
    assert "Watermark-restart recovery" in report and "Restart-capped shards: none" in report
    for heading in ("Pull status", "Cohort", "Per-split coverage", "Replies vs. original", "Author concentration",
                    "TASK_11 readiness"):
        assert heading in report
    assert "**YES**" not in report  # ten fake authors at exactly 10% each: the flag is for strictly more
    shard = sorted(paths.shards.glob("batch_00_*.json"))[0]
    record = json.loads(shard.read_text())
    record["tweets"] += [tweet(i, c.corpus_window(SPLIT)[0] + timedelta(hours=5), "toly") for i in range(1, 6)]
    shard.write_text(json.dumps(record))
    assert c.main(["--offline"], paths) == 0
    assert "**YES**" in paths.report.read_text()


@synthetic
def test_offline_without_shards_refuses(paths, monkeypatch):
    no_network(monkeypatch)
    with pytest.raises(SystemExit, match="no completed shards"):
        c.main(["--offline"], paths)


# ------------------------------------------------------------------ generated corpus
@pytest.fixture(scope="module")
def corpus():
    p = c.Paths()
    if not p.corpus.exists():
        pytest.skip("TASK_10 corpus not pulled yet")
    return p, c.load_corpus(p.corpus)


@data
def test_cohort_file_has_150_unique_accounts(corpus):
    cohort = pd.read_csv(corpus[0].cohort, dtype={"user_id": str, "username": str}, keep_default_na=False)
    assert len(cohort) == 150 and cohort["username"].is_unique and cohort["user_id"].is_unique
    assert cohort["is_seed_anchor"].sum() == 15


@data
def test_corpus_invariants(corpus):
    paths, df = corpus
    start, end = c.corpus_window(c.load_split(paths.split))
    assert list(df.columns) == c.CORPUS_COLS and df["tweet_id"].is_unique
    assert not df["text"].str.startswith("RT @").any()
    times = pd.to_datetime(df["created_at"], utc=True)
    assert times.is_monotonic_increasing and times.min() >= start and times.max() <= end
    cohort = pd.read_csv(paths.cohort, dtype={"username": str}, keep_default_na=False)
    assert set(df["author_username"]) <= set(cohort["username"])


@data
def test_corpus_outputs_do_not_contain_the_api_key(corpus):
    paths, _ = corpus
    try:
        key = api.load_api_key()
    except RuntimeError:
        pytest.skip("no key available to compare against")
    files = [paths.corpus, paths.cohort, paths.report, paths.manifest, *paths.shards.glob("*.json")]
    assert not [f.name for f in files if f.exists() and key in f.read_text(encoding="utf-8")]
