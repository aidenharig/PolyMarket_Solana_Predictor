"""Pure synthetic unit tests: in-memory fixtures only, no files in data/ and no network."""
import json
import sys

import pandas as pd
import pytest
import requests

from src.features import build_financial_baseline as s2
from src.ingestion import fetch_raw_financial as s1
from src.utils import http
from src.utils.polymarket import BANNED_FEATURE_COLS, ORACLE_MIGRATION_UTC, SERIES, derive_event_start

pytestmark = pytest.mark.synthetic

HOUR = pd.Timedelta(hours=1)
KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
              "num_trades", "taker_base_vol", "taker_quote_vol", "ignore"]


def ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s).tz_convert("UTC") if pd.Timestamp(s).tzinfo else pd.Timestamp(s, tz="UTC")


# ------------------------------------------------------------------ fixtures / builders
def make_raw_klines(start: str, n: int, fetched_at: str, skip: tuple[int, ...] = (), dup: tuple[int, ...] = ()) -> dict:
    """n hourly klines opening at `start`; every candle is open=10, close=10.5 (an 'up' hour)."""
    t0 = int(ts(start).timestamp() * 1000)
    rows = []
    for i in range(n):
        if i in skip:
            continue
        o = t0 + i * s1.HOUR_MS
        row = [o, "10", "11", "9", "10.5", "100", o + s1.HOUR_MS - 1, "1000", 50, "0", "0", "0"]
        rows.append(row)
        if i in dup:
            rows.append(list(row))
    return {"fetched_at": fetched_at, "columns": KLINE_COLS, "klines": rows}


def make_candles(start="2026-03-01T00:00:00Z", n=300) -> pd.DataFrame:
    return s2.build_ohlcv(make_raw_klines(start, n, "2030-01-01T00:00:00Z"))[0]


def make_event(mid, start, end, prices=("1", "0"), description="Resolves per Binance SOLUSDT", event_start=True):
    market = {
        "id": str(mid), "closed": True, "slug": f"sol-{mid}", "question": "Solana Up or Down?",
        "outcomes": json.dumps(["Up", "Down"]), "outcomePrices": json.dumps(list(prices)),
        "clobTokenIds": json.dumps([f"up{mid}", f"down{mid}"]), "endDate": end, "startDate": start,
        "volume": "123.4", "description": description,
    }
    if event_start:
        market["eventStartTime"] = start
    return {"id": f"e{mid}", "endDate": end, "startDate": start, "closed": True, "markets": [market]}


# ------------------------------------------------------------------ classify_oracle
BEFORE = ts("2026-11-10T00:00:00Z")
AFTER = ts("2026-11-25T00:00:00Z")


def test_classify_binance_metadata_beats_date():
    assert s2.classify_oracle({}, {"description": "Resolved by the Binance SOLUSDT 1h candle"}, AFTER) == ("binance", False)


@pytest.mark.parametrize("text", ["Chainlink SOL/USD data stream TWAP", "uses Chain.link SOL/USD"])
def test_classify_chainlink_metadata_beats_date(text):
    assert s2.classify_oracle({}, {"resolutionSource": text}, BEFORE) == ("chainlink_twap60", False)


def test_classify_reads_event_level_text_too():
    assert s2.classify_oracle({"description": "settled on Chainlink"}, {}, BEFORE) == ("chainlink_twap60", False)


@pytest.mark.parametrize("ev,m", [({}, {}), ({}, {"description": "Binance and Chainlink are both mentioned"})])
def test_classify_cutoff_fallback_when_ambiguous(ev, m):
    assert s2.classify_oracle(ev, m, BEFORE) == ("binance", True)
    assert s2.classify_oracle(ev, m, AFTER) == ("chainlink_twap60", True)


def test_classify_cutoff_boundary_is_inclusive_of_migration_instant():
    assert s2.classify_oracle({}, {}, ORACLE_MIGRATION_UTC) == ("chainlink_twap60", True)
    assert s2.classify_oracle({}, {}, ORACLE_MIGRATION_UTC - pd.Timedelta(seconds=1)) == ("binance", True)


def test_migration_constant_is_shared_and_utc():
    assert ORACLE_MIGRATION_UTC == pd.Timestamp("2026-11-18T00:00:00Z")
    assert s2.ORACLE_MIGRATION_UTC is ORACLE_MIGRATION_UTC


# ------------------------------------------------------------------ partial candles / OHLCV
def test_partial_candle_is_dropped_and_counted():
    # fetched 05:40 -> candle opening 05:00 closes 06:00 (still in progress); 04:00 closed at 05:00.
    df, info = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 6, "2026-01-01T05:40:00+00:00"))
    assert info["partial_candles_dropped"] == 1
    assert len(df) == 5 and df["close_time"].max() == ts("2026-01-01T05:00:00Z")
    assert s2.validate_ohlcv(df, info["fetched_at"]) == []


def test_candle_closing_exactly_at_fetched_at_is_kept():
    df, info = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 6, "2026-01-01T06:00:00+00:00"))
    assert info["partial_candles_dropped"] == 0 and len(df) == 6


def test_validate_ohlcv_flags_partial_candle():
    df, _ = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 6, "2030-01-01T00:00:00Z"))
    assert any("partial" in m for m in s2.validate_ohlcv(df, ts("2026-01-01T05:40:00Z")))


def test_ohlcv_dedupe_and_gap_detection():
    df, info = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 10, "2030-01-01T00:00:00Z", skip=(4,), dup=(2,)))
    assert info["duplicates_dropped"] == 1
    assert info["missing_hours"] == [ts("2026-01-01T04:00:00Z")]
    assert any("non-1h" in m for m in s2.validate_ohlcv(df))  # hard assertion on continuity


def test_validate_ohlcv_flags_off_hour_timestamps():
    df, _ = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 4, "2030-01-01T00:00:00Z"))
    shifted = df.assign(open_time=df["open_time"] + pd.Timedelta(minutes=30),
                        close_time=df["close_time"] + pd.Timedelta(minutes=30))
    assert any("top-of-hour" in m for m in s2.validate_ohlcv(shifted))


def test_clean_ohlcv_passes_all_checks():
    df, info = s2.build_ohlcv(make_raw_klines("2026-01-01T00:00:00Z", 48, "2030-01-01T00:00:00Z"))
    assert info["missing_hours"] == [] and s2.validate_ohlcv(df, info["fetched_at"]) == []


# ------------------------------------------------------------------ windows / DST
@pytest.mark.parametrize("hours,ok", [(0, False), (1, True), (2, False)])
def test_1h_window_must_be_exactly_one_hour(hours, ok):
    start = ts("2026-03-08T07:00:00Z")
    assert s2.window_is_valid(start, start + pd.Timedelta(hours=hours), "1h") is ok


@pytest.mark.parametrize("hours,ok", [(22, False), (23, True), (24, True), (25, True), (26, False)])
def test_24h_window_allows_dst_23h_25h(hours, ok):
    start = ts("2026-03-07T17:00:00Z")
    assert s2.window_is_valid(start, start + pd.Timedelta(hours=hours), "24h") is ok


def test_clean_series_drops_zero_length_dst_1h_contract():
    raw = {"events": [make_event(1, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z"),
                      make_event(2, "2026-03-02T12:00:00Z", "2026-03-02T12:00:00Z")]}  # nonexistent DST-gap hour
    df, info = s2.clean_series("1h", make_candles(), raw)
    assert info["drops"]["invalid_window"] == 1
    assert df["market_id"].tolist() == ["1"]


def test_clean_series_retains_23h_and_25h_daily_contracts():
    raw = {"events": [make_event(1, "2026-03-05T17:00:00Z", "2026-03-06T16:00:00Z"),   # 23h
                      make_event(2, "2026-03-07T17:00:00Z", "2026-03-08T18:00:00Z"),   # 25h
                      make_event(3, "2026-03-09T17:00:00Z", "2026-03-10T17:00:00Z"),   # 24h
                      make_event(4, "2026-03-11T17:00:00Z", "2026-03-13T17:00:00Z")]}  # 48h -> invalid
    df, info = s2.clean_series("24h", make_candles(), raw)
    assert sorted(df["market_id"]) == ["1", "2", "3"]
    assert info["drops"]["invalid_window"] == 1 and info["oracle"] is None


# ------------------------------------------------------------------ resolution filters / diagnostics / schema
def test_resolution_filters_and_drop_counts():
    raw = {"events": [
        make_event(1, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z"),
        make_event(2, "2026-03-02T11:00:00Z", "2026-03-02T12:00:00Z", prices=("0.5", "0.5")),   # tie
        make_event(3, "2026-03-02T12:00:00Z", "2026-03-02T13:00:00Z", prices=("0.7", "0.3")),   # unresolved
        make_event(1, "2026-03-02T13:00:00Z", "2026-03-02T14:00:00Z"),                          # duplicate market id
    ]}
    df, info = s2.clean_series("1h", make_candles(), raw)
    d = info["drops"]
    assert (d["tie_50_50"], d["unresolved_or_ambiguous"], d["duplicate_market_id"]) == (1, 1, 1)
    assert d["markets_in_raw"] == 4 and len(df) == 1


def test_fallback_counter_lives_in_diagnostics_not_drops():
    raw = {"events": [make_event(1, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z", description="")]}
    _, info = s2.clean_series("1h", make_candles(), raw)
    assert "oracle_cutoff_fallbacks" not in info["drops"]
    assert info["diagnostics"] == {"oracle_cutoff_fallbacks": 1}


def test_lifetime_volume_is_quarantined_in_output_schema():
    raw = {"events": [make_event(1, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z")]}
    df, _ = s2.clean_series("1h", make_candles(), raw)
    assert list(df.columns) == s2.BASELINE_COLS
    assert "market_volume" not in df.columns and df.loc[0, "audit_lifetime_market_volume"] == pytest.approx(123.4)
    assert BANNED_FEATURE_COLS <= set(df.columns)


def test_oracle_agreement_counts_mismatches():
    # every synthetic hour is "up" (close 10.5 >= open 10): a Down winner must register as a mismatch.
    raw = {"events": [make_event(1, "2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z"),
                      make_event(2, "2026-03-02T11:00:00Z", "2026-03-02T12:00:00Z", prices=("0", "1"))]}
    _, info = s2.clean_series("1h", make_candles(), raw)
    b = info["oracle"]["binance"]
    assert (b["checked"], b["matches"]) == (2, 1) and b["mismatch_slugs"] == ["sol-2"]


# ------------------------------------------------------------------ derive_event_start
def test_event_start_prefers_market_then_event_then_end_minus_horizon():
    h = SERIES["1h"]["horizon"]
    assert derive_event_start({"eventStartTime": "2026-01-01T09:00:00Z"}, {"eventStartTime": "2026-01-01T10:00:00Z"}, h) == \
        (ts("2026-01-01T10:00:00Z"), "market.eventStartTime")
    assert derive_event_start({"eventStartTime": "2026-01-01T09:00:00Z"}, {}, h) == \
        (ts("2026-01-01T09:00:00Z"), "event.eventStartTime")
    assert derive_event_start({"endDate": "2026-01-01T12:00:00Z"}, {"endDate": "2026-01-01T11:00:00Z"}, h) == \
        (ts("2026-01-01T10:00:00Z"), "endDate-horizon")
    assert derive_event_start({"endDate": "2026-01-02T12:00:00Z"}, {}, SERIES["24h"]["horizon"]) == \
        (ts("2026-01-01T12:00:00Z"), "endDate-horizon")


def test_event_start_normalizes_offsets_to_utc():
    start, _ = derive_event_start({}, {"eventStartTime": "2026-03-08T07:00:00-05:00"}, SERIES["1h"]["horizon"])
    assert start == ts("2026-03-08T12:00:00Z") and str(start.tz) == "UTC"


# ------------------------------------------------------------------ merge_asof / zero look-ahead
def _gap_case(start_s, end_s, candles=None):
    raw = {"events": [make_event(1, start_s, end_s)]}
    return s2.clean_series("1h", candles if candles is not None else make_candles(), raw)


def test_candle_closing_exactly_at_decision_time_is_used_with_zero_gap():
    df, _ = _gap_case("2026-03-02T10:00:00Z", "2026-03-02T11:00:00Z")
    r = df.iloc[0]
    assert r["prev_candle_open_time"] == ts("2026-03-02T09:00:00Z")
    assert r["prev_candle_close_time"] == ts("2026-03-02T10:00:00Z") and r["time_gap_seconds"] == 0


def test_candle_closing_after_decision_time_is_never_used():
    df, _ = _gap_case("2026-03-02T09:59:59Z", "2026-03-02T10:59:59Z")  # 1s before the 09:00 candle closes
    r = df.iloc[0]
    assert r["prev_candle_close_time"] == ts("2026-03-02T09:00:00Z") and r["time_gap_seconds"] == 3599
    assert r["prev_candle_close_time"] <= r["eventStartTime"]


def test_no_closed_candle_within_tolerance_drops_row_instead_of_leaking():
    candles = make_candles(n=6)  # candles end 06:00 on 2026-03-01
    raw = {"events": [make_event(1, "2026-03-01T05:00:00Z", "2026-03-01T06:00:00Z"),
                      make_event(2, "2026-03-01T09:00:00Z", "2026-03-01T10:00:00Z")]}  # last candle closed 3h earlier
    df, info = s2.clean_series("1h", candles, raw)
    assert info["drops"]["unmatched_no_closed_candle"] == 1 and df["market_id"].tolist() == ["1"]


def test_every_row_satisfies_anti_leakage_invariants():
    raw = {"events": [make_event(i, f"2026-03-02T{i:02d}:00:00Z", f"2026-03-02T{i + 1:02d}:00:00Z") for i in range(1, 20)]}
    df, _ = s2.clean_series("1h", make_candles(), raw)
    assert s2.validate_baseline(df, "synthetic") == []
    assert (df["prev_candle_close_time"] <= df["eventStartTime"]).all()
    assert (df["prev_candle_close_time"] < df["endDate"]).all()


def test_validate_baseline_requires_zero_time_gap():
    df, _ = _gap_case("2026-03-02T09:59:59Z", "2026-03-02T10:59:59Z")
    assert any("time_gap_seconds" in m for m in s2.validate_baseline(df, "x"))


# ------------------------------------------------------------------ http backoff (mocked)
class FakeResp:
    def __init__(self, status=200, headers=None):
        self.status_code, self.headers = status, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


@pytest.fixture
def net(monkeypatch):
    """Scripted requests.get responses; records calls and sleeps. No real network or waiting."""
    state = {"script": [], "calls": 0, "sleeps": []}

    def fake_get(url, params=None, headers=None, timeout=None):
        item = state["script"][min(state["calls"], len(state["script"]) - 1)]
        state["calls"] += 1
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(http.requests, "get", fake_get)
    monkeypatch.setattr(http.time, "sleep", state["sleeps"].append)
    return state


def test_backoff_success_first_try(net):
    net["script"] = [FakeResp(200)]
    assert http.get_with_backoff("http://x").status_code == 200
    assert net["calls"] == 1 and net["sleeps"] == []


def test_backoff_retries_5xx_with_exponential_delay(net):
    net["script"] = [FakeResp(500), FakeResp(503), FakeResp(200)]
    assert http.get_with_backoff("http://x").status_code == 200
    assert net["sleeps"] == [1.0, 2.0]


def test_backoff_honors_numeric_retry_after_on_429(net):
    net["script"] = [FakeResp(429, {"Retry-After": "7"}), FakeResp(200)]
    http.get_with_backoff("http://x")
    assert net["sleeps"] == [7.0]


def test_backoff_caps_huge_retry_after(net):
    net["script"] = [FakeResp(429, {"Retry-After": "99999"}), FakeResp(200)]
    http.get_with_backoff("http://x")
    assert net["sleeps"] == [http.BACKOFF_CAP]


def test_backoff_429_without_or_with_non_numeric_retry_after_uses_exponential(net):
    net["script"] = [FakeResp(429), FakeResp(429, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), FakeResp(200)]
    http.get_with_backoff("http://x")
    assert net["sleeps"] == [1.0, 2.0]


def test_backoff_retries_network_errors(net):
    net["script"] = [requests.ConnectionError("boom"), FakeResp(200)]
    assert http.get_with_backoff("http://x").status_code == 200
    assert net["sleeps"] == [1.0]


def test_backoff_gives_up_after_max_retries_with_capped_delays(net):
    net["script"] = [FakeResp(503)]
    with pytest.raises(RuntimeError, match="Exhausted"):
        http.get_with_backoff("http://x")
    assert net["calls"] == http.MAX_RETRIES
    assert net["sleeps"] == [min(http.BACKOFF_BASE ** i, http.BACKOFF_CAP) for i in range(http.MAX_RETRIES)]
    assert max(net["sleeps"]) == http.BACKOFF_CAP


@pytest.mark.parametrize("status", [400, 404, 451])
def test_backoff_non_429_4xx_raises_immediately_without_retry(net, status):
    net["script"] = [FakeResp(status)]
    with pytest.raises(requests.HTTPError) as exc:
        http.get_with_backoff("http://x")
    assert exc.value.response.status_code == status and net["calls"] == 1 and net["sleeps"] == []


# ------------------------------------------------------------------ Stage 1 (code-only, fully mocked)
def test_last_closed_hour_floors_to_utc_hour():
    assert s1.last_closed_hour(pd.Timestamp("2026-12-01T18:40:09.376Z")) == ts("2026-12-01T18:00:00Z")
    assert s1.last_closed_hour(pd.Timestamp("2026-12-01T18:00:00Z")) == ts("2026-12-01T18:00:00Z")


def test_write_raw_is_atomic_and_immutable(tmp_path):
    p = tmp_path / "raw.json"
    s1.write_raw(p, {"v": 1}, force=False)
    assert json.loads(p.read_text()) == {"v": 1}
    with pytest.raises(SystemExit):
        s1.write_raw(p, {"v": 2}, force=False)
    assert json.loads(p.read_text()) == {"v": 1}
    s1.write_raw(p, {"v": 3}, force=True)
    assert json.loads(p.read_text()) == {"v": 3}
    with pytest.raises(TypeError):  # failed serialization must not damage the existing file
        s1.write_raw(p, {"v": object()}, force=True)
    assert json.loads(p.read_text()) == {"v": 3}
    assert [f.name for f in tmp_path.iterdir()] == ["raw.json"]  # no leftover .tmp


class JsonResp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


def test_binance_fetch_excludes_open_candle_and_falls_back_on_451(monkeypatch):
    seen = []

    def fake_get(url, params=None, headers=None):
        seen.append((url, dict(params)))
        if url == s1.BINANCE_URL:
            raise requests.HTTPError("451", response=FakeResp(451))
        fallback_calls = sum(1 for u, _ in seen if u == s1.BINANCE_FALLBACK_URL)
        return JsonResp([[params["startTime"], "1"]] if fallback_calls == 1 else [])

    monkeypatch.setattr(s1, "get_with_backoff", fake_get)
    monkeypatch.setattr(s1.time, "sleep", lambda s: None)
    start, end = ts("2026-01-01T00:00:00Z"), ts("2026-01-01T06:00:00Z")
    rows, host = s1.fetch_binance_klines(start, end)
    assert host == s1.BINANCE_FALLBACK_URL and len(rows) == 1
    assert all(p["endTime"] == int(end.timestamp() * 1000) - 1 for _, p in seen)  # open candle never requested


def _write_min_raw(raw_dir, name, label):
    ev = make_event(1, "2099-01-01T10:00:00Z", "2099-01-01T11:00:00Z")
    (raw_dir / name).write_text(json.dumps({"fetched_at": "2026-01-01T00:00:00+00:00", "series_id": SERIES[label]["series_id"],
                                            "events": [ev]}))


def test_stage1_skips_existing_raw_files_and_never_fetches(tmp_path, monkeypatch):
    for label, cfg in SERIES.items():
        _write_min_raw(tmp_path, cfg["raw_file"], label)
    (tmp_path / s1.BINANCE_RAW_FILE).write_text("{}")
    before = {p.name: p.read_text() for p in tmp_path.iterdir()}
    monkeypatch.setattr(s1, "RAW_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["fetch_raw_financial"])
    monkeypatch.setattr(s1, "fetch_series_events", lambda *a, **k: pytest.fail("network fetch attempted"))
    monkeypatch.setattr(s1, "fetch_binance_klines", lambda *a, **k: pytest.fail("network fetch attempted"))
    s1.main()
    assert {p.name: p.read_text() for p in tmp_path.iterdir()} == before


def test_stage1_resumes_missing_binance_file_without_touching_polymarket_files(tmp_path, monkeypatch):
    for label, cfg in SERIES.items():
        _write_min_raw(tmp_path, cfg["raw_file"], label)
    before = {p.name: p.read_text() for p in tmp_path.iterdir()}
    captured = {}

    def fake_klines(start, end):
        captured.update(start=start, end=end)
        return [], "http://mock"

    monkeypatch.setattr(s1, "RAW_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["fetch_raw_financial"])
    monkeypatch.setattr(s1, "fetch_series_events", lambda *a, **k: pytest.fail("network fetch attempted"))
    monkeypatch.setattr(s1, "fetch_binance_klines", fake_klines)
    s1.main()
    assert {n: (tmp_path / n).read_text() for n in before} == before        # Polymarket raw untouched
    payload = json.loads((tmp_path / s1.BINANCE_RAW_FILE).read_text())
    fetched_at = pd.Timestamp(payload["fetched_at"])
    assert captured["end"] == s1.last_closed_hour(fetched_at)               # clamped: contracts end in 2099
    assert captured["end"] == captured["end"].floor("h") and captured["end"] <= fetched_at
