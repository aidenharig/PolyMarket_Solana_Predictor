"""TASK_09 X discovery: synthetic tests use fake HTTP only; data tests verify the generated outputs."""
import json
import re
from datetime import timedelta

import pandas as pd
import pytest
import requests

from src.ingestion import x_smart_money_map as x
from src.utils import http
from src.utils import twitterapi as api

synthetic = pytest.mark.synthetic
data = pytest.mark.data

FAKE_KEY = "sk-test-SECRET-0123456789"


def response(status=200, body=None) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(body if body is not None else {}).encode()
    r.url = "https://api.twitterapi.io/x"
    return r


@pytest.fixture
def net(monkeypatch):
    """Replace requests.get with a scripted handler; records calls and backoff sleeps."""
    class Net:
        calls: list = []
        sleeps: list = []
        handler = staticmethod(lambda url, params: response())

    state = Net()
    state.calls, state.sleeps = [], []

    def fake_get(url, params=None, headers=None, timeout=None):
        state.calls.append((url, dict(params or {}), dict(headers or {})))
        return state.handler(url, params or {})

    monkeypatch.setattr(http.requests, "get", fake_get)
    monkeypatch.setattr(http.time, "sleep", state.sleeps.append)
    return state


def client(budget=10_000_000) -> api.TwitterAPIClient:
    return api.TwitterAPIClient(FAKE_KEY, min_interval_sec=0, credit_budget=budget)


def camel(uid, name, followers=1000, statuses=500, bio="Solana builder"):
    return {"id": str(uid), "userName": name, "name": name.title(), "description": bio, "followers": followers,
            "following": 10, "statusesCount": statuses, "isBlueVerified": True,
            "createdAt": "2020-01-02T03:04:05.000000Z"}


def snake(uid, name, followers=1000, statuses=500, bio="Solana builder"):
    return {"id": str(uid), "screen_name": name, "name": name.title(), "description": bio,
            "followers_count": followers, "following_count": 10, "statuses_count": statuses, "is_blue_verified": True,
            "created_at": "Thu Jan 02 03:04:05 +0000 2020", "following": False}


# ------------------------------------------------------------------ schema
@synthetic
def test_normalize_user_record_camel_and_snake_are_identical():
    a = api.normalize_user_record(camel(7, "alice"))
    b = api.normalize_user_record(snake(7, "alice"))
    assert a == b
    assert a == {"id": "7", "username": "alice", "name": "Alice", "description": "Solana builder", "followers": 1000,
                 "following": 10, "statuses_count": 500, "is_blue_verified": True,
                 "created_at": "2020-01-02T03:04:05Z"}
    alt = snake(7, "alice")
    alt["user_name"] = alt.pop("screen_name")
    assert api.normalize_user_record(alt) == a
    del alt["is_blue_verified"]
    assert api.normalize_user_record(alt)["is_blue_verified"] is None  # absent means unknown, not False


@synthetic
def test_normalize_user_record_rejects_unparsed_key_fields():
    broken = snake(7, "alice")
    del broken["followers_count"]
    with pytest.raises(ValueError, match="followers"):
        api.normalize_user_record(broken)


# ------------------------------------------------------------------ credits, budget, errors
@synthetic
@pytest.mark.parametrize("count,expected", [(0, 15), (4, 15), (6, 18), (20, 60), (99, 297), (100, 200), (199, 398),
                                            (200, 200)])
def test_followings_credit_tiers(count, expected):
    assert api.followings_credits(count) == expected


@synthetic
def test_search_credits_and_worst_case():
    assert [api.search_credits(n) for n in (0, 1, 4, 20)] == [15, 15, 60, 300]
    assert api.WORST_CASE_CREDITS[api.FOLLOWINGS_PATH] == 398


@synthetic
def test_budget_brake_blocks_the_call_before_it_is_issued(net):
    net.handler = lambda url, params: response(body={"status": "success", "data": camel(1, "a")})
    c = client(budget=40)
    c.get_user_info("a")
    c.get_user_info("a")
    with pytest.raises(api.BudgetExceededError):
        c.get_user_info("a")
    assert len(net.calls) == 2 and c.credits_used == 36 <= c.credit_budget


@synthetic
def test_http_402_raises_immediately_without_retry(net):
    net.handler = lambda url, params: response(402, {"message": "no credits"})
    with pytest.raises(api.InsufficientCreditsError):
        client().get_user_info("a")
    assert len(net.calls) == 1 and net.sleeps == []


@synthetic
def test_429_backs_off_from_two_seconds_and_keeps_cursor(net):
    replies = [response(429), response(503),
               response(body={"followings": [], "has_next_page": False, "next_cursor": "", "status": "success"})]
    net.handler = lambda url, params: replies.pop(0)
    client().get_user_followings_page("a", cursor="CUR")
    assert net.sleeps == [2.0, 4.0]
    assert [c[1]["cursor"] for c in net.calls] == ["CUR"] * 3


@synthetic
def test_retries_are_capped_at_five(net):
    net.handler = lambda url, params: response(429)
    with pytest.raises(api.TwitterAPIError):
        client().get_user_info("a")
    assert len(net.calls) == 6


# ------------------------------------------------------------------ pagination
def _pages(pages):
    seen = []

    def fetch(cursor):
        seen.append(cursor)
        return pages[len(seen) - 1]

    return fetch, seen


@synthetic
def test_pagination_continues_past_short_pages_until_has_next_is_false():
    fetch, seen = _pages([{"u": [1], "has_next_page": True, "next_cursor": "a"},
                          {"u": [], "has_next_page": True, "next_cursor": "b"},
                          {"u": [2, 3], "has_next_page": False, "next_cursor": "c"}])
    rec = x.paginate(fetch, "u", 100, {})
    assert seen == [None, "a", "b"] and rec["items"] == [1, 2, 3]
    assert rec["exhausted"] and not rec["hit_page_cap"]


@synthetic
@pytest.mark.parametrize("cursor", ["", None])
def test_pagination_stops_on_empty_cursor(cursor):
    fetch, seen = _pages([{"u": [1], "has_next_page": True, "next_cursor": cursor}])
    assert x.paginate(fetch, "u", 100, {})["exhausted"] and len(seen) == 1


@synthetic
def test_pagination_respects_max_pages():
    fetch, seen = _pages([{"u": [i], "has_next_page": True, "next_cursor": str(i)} for i in range(5)])
    rec = x.paginate(fetch, "u", 3, {})
    assert len(seen) == 3 and rec["hit_page_cap"] and not rec["exhausted"]


# ------------------------------------------------------------------ fake API for end-to-end runs
SPLIT = x.load_split()


class FakeTwitter:
    """15 anchors; everyone follows a focused builder, a mega celebrity and a spammer according to `follows`."""

    def __init__(self, fail_after=None, status=402):
        self.handles = list(x.pillar_of())
        self.fail_after, self.status, self.n = fail_after, status, 0
        six = ["toly", "rajgokal", "0xMert_", "weremeow", "0xIchigo", "tarunchitra"]
        self.accounts = [(snake(100, "builder", followers=15_000), six),
                         (snake(101, "celebrity", followers=50_000_000), six),
                         (snake(102, "spammer", followers=15_000, bio="DM for promo, Solana giveaway"), six),
                         (snake(103, "newbie", followers=50, statuses=3), six),
                         (snake(104, "watcher", followers=2_000), ["toly", "vibhu"])]

    def __call__(self, url, params):
        self.n += 1
        if self.fail_after is not None and self.n > self.fail_after:
            return response(self.status)
        if url.endswith(api.USER_INFO_PATH):
            h = params["userName"]
            if h == "vibhu":
                return response(body={"status": "success",
                                      "data": {"unavailable": True, "unavailableReason": "Suspended"}})
            i = self.handles.index(h)
            return response(body={"status": "success", "data": camel(i + 1, h, followers=200_000)})
        if url.endswith(api.FOLLOWINGS_PATH):
            users = [u for u, who in self.accounts if params["userName"] in who]
            if not params.get("cursor"):
                return response(body={"status": "success", "followings": users[:1], "has_next_page": True,
                                      "next_cursor": "p2"})
            return response(body={"status": "success", "followings": users[1:] + users[:1], "has_next_page": False,
                                  "next_cursor": ""})
        since = int(re.search(r"since_time:(\d+)", params["query"]).group(1))
        when = pd.Timestamp(since + 600, unit="s", tz="UTC").strftime("%a %b %d %H:%M:%S +0000 %Y")
        tweet = {"id": str(self.n), "createdAt": when, "text": "$SOL looks strong", "lang": "en",
                 "author": {"userName": "builder"}}
        return response(body={"tweets": [tweet], "has_next_page": False, "next_cursor": ""})


@pytest.fixture
def paths(tmp_path):
    return {"raw_path": tmp_path / "raw" / "x_discovery_raw.json", "csv_path": tmp_path / "accounts.csv",
            "report_path": tmp_path / "audit.md"}


@pytest.fixture
def live_env(monkeypatch):
    monkeypatch.setenv(api.KEY_ENV, FAKE_KEY)


LIVE = ["--min-interval-sec", "0"]


@synthetic
def test_mutual_follow_and_selectivity_ranking(net, live_env, paths):
    net.handler = FakeTwitter()
    assert x.main(LIVE, **paths) == 0
    df = pd.read_csv(paths["csv_path"]).set_index("username")
    builder, celeb = df.loc["builder"], df.loc["celebrity"]
    assert builder["anchor_overlap_count"] == celeb["anchor_overlap_count"] == 6
    assert builder["pillar_overlap_count"] == 3
    assert builder["smart_money_tier"] == "tier_1_core_insider"
    assert celeb["smart_money_tier"] == "excluded_mega_or_noise" and celeb["flag_mega_account"]
    assert builder["selectivity_ratio"] > celeb["selectivity_ratio"]
    assert builder["smart_money_score"] > celeb["smart_money_score"]
    assert builder["rank"] == 1 < celeb["rank"] < df.loc["spammer", "rank"]
    assert df.loc["spammer", "smart_money_score"] == 0 and df.loc["newbie", "smart_money_score"] == 0
    assert df.loc["watcher", "anchor_overlap_count"] == 1  # the suspended anchor is not traversed
    assert df.loc["builder", "anchor_overlap_share"] == pytest.approx(6 / 14, abs=1e-4)
    assert df["is_seed_anchor"].sum() == 14

    raw = json.loads(paths["raw_path"].read_text())
    assert raw["complete"] and raw["probe"]["handles"][0] == "builder"
    assert not {"celebrity", "spammer", "newbie"} & set(raw["probe"]["handles"])
    assert raw["followings"][0]["pages"] == 2 and raw["followings"][0]["duplicates"] == 1
    vibhu = next(a for a in raw["anchors"] if a["handle"] == "vibhu")
    assert not vibhu["verified"] and "Suspended" in vibhu["error"]
    assert raw["ledger"]["credits_used"] == sum(c["credits"] for c in raw["ledger"]["calls"])


@synthetic
def test_offline_rebuild_is_deterministic_and_needs_no_key_or_network(net, live_env, paths, monkeypatch):
    net.handler = FakeTwitter()
    assert x.main(LIVE, **paths) == 0
    first = (paths["csv_path"].read_bytes(), paths["report_path"].read_bytes(), paths["raw_path"].read_bytes())
    calls = len(net.calls)
    monkeypatch.delenv(api.KEY_ENV)
    monkeypatch.setattr(x, "load_api_key", lambda: pytest.fail("offline must not load the key"))
    for _ in range(2):
        assert x.main(["--offline"], **paths) == 0
        assert (paths["csv_path"].read_bytes(), paths["report_path"].read_bytes(),
                paths["raw_path"].read_bytes()) == first
    assert x.main([], **paths) == 0  # existing raw file: never re-pulled without --force
    assert len(net.calls) == calls and paths["raw_path"].read_bytes() == first[2]


@synthetic
def test_key_never_reaches_outputs_logs_or_repr(net, live_env, paths, capsys):
    net.handler = FakeTwitter()
    assert x.main(LIVE, **paths) == 0
    assert all(h["X-API-Key"] == FAKE_KEY and FAKE_KEY not in url + json.dumps(p) for url, p, h in net.calls)
    text = capsys.readouterr().out + repr(client())
    for path in paths.values():
        text += path.read_text()
    assert FAKE_KEY not in text


@synthetic
def test_missing_or_malformed_key_raises_without_echoing_it(monkeypatch, tmp_path):
    monkeypatch.delenv(api.KEY_ENV, raising=False)
    with pytest.raises(RuntimeError, match=api.KEY_ENV):
        api.load_api_key(tmp_path / "absent.env")
    with pytest.raises(RuntimeError) as info:
        api.TwitterAPIClient("bad\nkey-SECRET")
    assert "SECRET" not in str(info.value)


@synthetic
def test_http_error_body_echoing_the_key_is_redacted(net):
    net.handler = lambda url, params: response(401, {"message": f"bad key {FAKE_KEY}"})
    with pytest.raises(api.TwitterAPIError) as info:
        client().get_user_info("a")
    assert FAKE_KEY not in str(info.value) and "[REDACTED]" in str(info.value)


@synthetic
def test_402_writes_partial_and_exits_2(net, live_env, paths):
    net.handler = FakeTwitter(fail_after=20)
    assert x.main(LIVE, **paths) == 2
    assert len(net.calls) == 21  # nothing issued after the 402
    assert not paths["raw_path"].exists() and not paths["csv_path"].exists()
    partial = json.loads(x.partial_path(paths["raw_path"]).read_text())
    assert not partial["complete"] and "402" in partial["stop_reason"]
    assert partial["followings"][0]["users"] and partial["ledger"]["credits_used"] > 0


@synthetic
def test_budget_stop_writes_partial_and_keeps_earlier_partial(net, live_env, paths):
    net.handler = FakeTwitter()
    args = LIVE + ["--credit-budget", "700"]
    assert x.main(args, **paths) == 3
    assert x.main(args, **paths) == 3
    partial = json.loads(x.partial_path(paths["raw_path"]).read_text())
    assert partial["ledger"]["credits_used"] <= 700 and not paths["raw_path"].exists()
    assert paths["raw_path"].with_name("x_discovery_raw.partial.1.json").exists()


@synthetic
def test_failed_force_run_leaves_canonical_raw_untouched(net, live_env, paths):
    net.handler = FakeTwitter()
    assert x.main(LIVE, **paths) == 0
    before = paths["raw_path"].read_bytes()
    net.handler = FakeTwitter(fail_after=3)
    assert x.main(LIVE + ["--force"], **paths) == 2
    assert paths["raw_path"].read_bytes() == before


# ------------------------------------------------------------------ dates, queries, rates, budget
@synthetic
def test_probe_slices_come_from_config_and_stay_inside_train(tmp_path):
    train, val = SPLIT["train"], SPLIT["val"]
    slices = x.derive_probe_slices(SPLIT)
    assert [s["name"] for s in slices] == ["train_start", "mid_train", "late_train"]
    for s in slices:
        t0, t1 = x._utc(s["start"]), x._utc(s["end"])
        assert train["start"] <= t0 < t1 <= train["end"] < val["start"]
        assert t1 - t0 == timedelta(hours=48)
        assert x._utc(s["wide_start"]) == t0 and x._utc(s["wide_end"]) - t0 == timedelta(hours=1)
    assert x._utc(slices[0]["start"]) == train["start"] and x._utc(slices[2]["end"]) == train["end"]
    # a different config moves every window: nothing is hardcoded
    moved = json.loads(x.SPLIT_PATH.read_text())
    moved["splits"]["train"] = {"eventStartTime_start": "2031-01-01T00:00:00+00:00",
                                "eventStartTime_end": "2031-02-01T00:00:00+00:00"}
    path = tmp_path / "split.json"
    path.write_text(json.dumps(moved))
    assert all(s["start"].startswith("2031-0") for s in x.derive_probe_slices(x.load_split(path)))
    assert not re.search(r"20\d\d-\d\d-\d\d", (x.ROOT / "src/ingestion/x_smart_money_map.py").read_text())


@synthetic
def test_queries_fit_the_length_limit_with_longest_handles():
    s = x.derive_probe_slices(SPLIT)[0]
    q = x.build_from_query(["h" * 15] * x.PROBE_BATCH, s["start"], s["end"])
    assert len(q) <= api.MAX_QUERY_CHARS and "-is:retweet lang:en since_time:" in q
    wide = x.build_wide_query(s["wide_start"], s["wide_end"])
    since, until = map(int, re.findall(r"_time:(\d+)", wide))
    assert until - since == 3600 and wide.startswith('("$SOL" OR "Solana") -is:retweet -airdrop')


@synthetic
def test_capped_window_uses_censoring_corrected_rate():
    tweets = [{"id": str(i), "createdAt": f"2026-01-01T{h:02d}:00:00Z"} for i, h in enumerate((18, 20, 23))]
    meta = {"start": "2026-01-01T00:00:00Z", "end": "2026-01-02T00:00:00Z", "tweets": tweets + tweets[:1],
            "hit_page_cap": True, "pages": 1}
    r = x.analyze_search(meta)
    assert r["n"] == 3 and r["observed_hours"] == 6 and r["per_hour"] == 0.5
    assert x.analyze_search({**meta, "hit_page_cap": False})["per_hour"] == pytest.approx(3 / 24)


@synthetic
def test_task10_budget_spans_and_math():
    probe = [{"errors": [], "per_account_hour": r, "wide_per_hour": 1000.0} for r in (0.1, 0.2, 0.3)]
    df = pd.DataFrame({"smart_money_tier": ["tier_1_core_insider"] * 120, "anchor_overlap_count": [5] * 120})
    b = x.estimate_task10_budget(df, probe, SPLIT)
    start = SPLIT["train"]["start"] - timedelta(hours=48)
    hours = (SPLIT["test"]["end"] - start).total_seconds() / 3600
    row = b[b["span"].str.startswith("binance") & (b["cohort"] == "Top 100") & (b["scenario"] == "mean")].iloc[0]
    assert row["tweets"] == round(0.2 * 100 * hours)
    assert row["usd"] == pytest.approx(0.2 * 100 * hours * 15 / 100_000)
    assert b[b["cohort"] == "Top 250"]["accounts"].unique().tolist() == [120]
    full = b[b["span"].str.startswith("full")]["hours"].iloc[0]
    assert full == round((SPLIT["chainlink"]["end"] - start).total_seconds() / 3600) > round(hours)
    wide = b[b["cohort"].str.startswith("Wide crowd stratified") & b["span"].str.startswith("binance")].iloc[0]
    assert wide["tweets"] == round(20 * hours)


# ------------------------------------------------------------------ generated outputs
@pytest.fixture(scope="module")
def outputs():
    files = (x.RAW_PATH, x.CSV_PATH, x.REPORT_PATH)
    if not all(p.exists() for p in files):
        pytest.skip("TASK_09 outputs not present")
    return files


@data
def test_outputs_exist_and_are_non_empty(outputs):
    assert all(p.stat().st_size > 0 for p in outputs)


@data
def test_accounts_csv_is_unique_and_overlaps_are_valid(outputs):
    df = pd.read_csv(x.CSV_PATH, dtype={"user_id": str})
    assert list(df.columns) == x.CSV_COLS
    assert df["user_id"].is_unique and df["username"].str.lower().is_unique
    assert df["anchor_overlap_count"].between(0, len(x.pillar_of())).all()
    assert df["pillar_overlap_count"].between(0, 3).all()
    assert df["anchor_overlap_share"].between(0, 1).all()


@data
def test_outputs_match_an_offline_rebuild(outputs):
    raw = json.loads(x.RAW_PATH.read_text(encoding="utf-8"))
    split = x.load_split()
    df = x.score_and_rank_accounts(raw)
    assert df.to_csv(index=False, lineterminator="\n") == x.CSV_PATH.read_text(encoding="utf-8")
    assert x.build_x_discovery_audit(raw, df, split) == x.REPORT_PATH.read_text(encoding="utf-8")
    assert raw["probe"]["handles"] == x.select_probe_handles(df)


@data
def test_no_api_key_in_any_generated_file(outputs):
    try:
        key = api.load_api_key()
    except RuntimeError:
        pytest.skip("no key available to compare against")
    leaked = [p.name for p in outputs if key in p.read_text(encoding="utf-8")]
    assert not leaked, f"API key found in {leaked}"
