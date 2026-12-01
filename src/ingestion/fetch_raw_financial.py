"""Stage 1: immutable raw ingestion -> data/raw/.   Run from the repo root:  python -m src.ingestion.fetch_raw_financial

- Polymarket Gamma /events/keyset by series_id (1h: 10122, 24h: 10086), full closed history (<= 365 days).
- Binance SOLUSDT 1h klines spanning (earliest eventStartTime - 14d) .. min(latest endDate + 1h, last fully closed UTC
  hour before the Binance fetch time), so an in-progress candle is never requested.
Payloads are stored unmodified; no filtering beyond the 365-day cap.

Immutability: each raw file is checked individually. An existing file is skipped (and reused to derive the Binance range)
unless --force is passed, so a mid-run failure never forces previously saved pulls to be overwritten. Every write goes
through a temp file and an atomic replace.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

from src.utils.http import get_with_backoff
from src.utils.polymarket import SERIES, derive_event_start

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
GAMMA_EVENTS_URL = "https://gamma-api.polymarket.com/events/keyset"
BINANCE_URL = "https://api.binance.com/api/v3/klines"
BINANCE_FALLBACK_URL = "https://data-api.binance.vision/api/v3/klines"
BINANCE_RAW_FILE = "binance_solusdt_1h_raw.json"
HISTORY_DAYS = 365
LEAD_IN = timedelta(days=14)
HOUR_MS = 3_600_000


def last_closed_hour(fetched_at: datetime | pd.Timestamp) -> pd.Timestamp:
    """Start of the current UTC hour: every candle opening before it is fully closed at `fetched_at`."""
    ts = pd.Timestamp(fetched_at)
    ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
    return ts.floor("h")


def fetch_series_events(series_id: int, min_end: datetime) -> tuple[list[dict], int]:
    """Cursor-paginate every closed event of a series; keep events with endDate >= min_end."""
    params = {"series_id": series_id, "closed": "true", "limit": 100}
    events: dict[str, dict] = {}
    scanned = requests_made = 0
    while True:
        payload = get_with_backoff(GAMMA_EVENTS_URL, params).json()
        requests_made += 1
        batch = payload.get("events", [])
        scanned += len(batch)
        for ev in batch:
            if ev.get("endDate") and pd.Timestamp(ev["endDate"]) >= pd.Timestamp(min_end):
                events[str(ev["id"])] = ev
        if requests_made % 20 == 0:
            print(f"  series {series_id}: {requests_made} requests, {scanned:,} scanned, {len(events):,} kept")
        cursor = payload.get("next_cursor")
        if not batch or not cursor:
            break
        params["after_cursor"] = cursor
        time.sleep(0.05)
    print(f"series {series_id}: {requests_made} requests, {scanned:,} events scanned, {len(events):,} kept")
    return list(events.values()), scanned


def fetch_binance_klines(start: pd.Timestamp, end: pd.Timestamp) -> tuple[list[list], str]:
    """Klines with open_time in [start, end). `end` must be a closed-hour boundary (see last_closed_hour)."""
    url = BINANCE_URL
    cursor_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    rows: list[list] = []
    while cursor_ms < end_ms:
        params = {"symbol": "SOLUSDT", "interval": "1h", "startTime": cursor_ms, "endTime": end_ms - 1, "limit": 1000}
        try:
            batch = get_with_backoff(url, params).json()
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code != 451 or url == BINANCE_FALLBACK_URL:
                raise
            print("  api.binance.com returned 451 (geo-restricted); falling back to data-api.binance.vision")
            url = BINANCE_FALLBACK_URL
            continue
        if not batch:
            break
        rows.extend(batch)
        cursor_ms = batch[-1][0] + HOUR_MS
        time.sleep(0.05)
    return rows, url


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def write_raw(path: Path, obj: dict, force: bool) -> None:
    """Atomic write (temp file + replace). Refuses to replace an existing file unless force is set."""
    if path.exists() and not force:
        raise SystemExit(f"{path} already exists (raw data is immutable). Re-run with --force to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(obj, ensure_ascii=False))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"saved {_display(path)} ({path.stat().st_size / 1e6:.1f} MB)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="re-fetch and replace raw files that already exist")
    args = ap.parse_args()

    now = datetime.now(timezone.utc)
    min_end = now - timedelta(days=HISTORY_DAYS)

    starts, ends = [], []
    for label, cfg in SERIES.items():
        path = RAW_DIR / cfg["raw_file"]
        print(f"== Polymarket {label} (series_id={cfg['series_id']}) ==")
        if path.exists() and not args.force:
            print(f"  {_display(path)} exists (immutable); skipping fetch, reusing it for the Binance range")
            events = json.loads(path.read_text())["events"]
        else:
            events, scanned = fetch_series_events(cfg["series_id"], min_end)
            if not events:
                raise SystemExit(f"no events returned for series {cfg['series_id']}")
            write_raw(path, {
                "fetched_at": now.isoformat(), "endpoint": GAMMA_EVENTS_URL, "series_id": cfg["series_id"],
                "history_cap_days": HISTORY_DAYS, "events_scanned": scanned, "events": events,
            }, args.force)
        for ev in events:
            for m in ev.get("markets", []):
                starts.append(derive_event_start(ev, m, cfg["horizon"])[0])
                ends.append(pd.Timestamp(m.get("endDate") or ev["endDate"]).tz_convert("UTC"))

    bpath = RAW_DIR / BINANCE_RAW_FILE
    if bpath.exists() and not args.force:
        print(f"== Binance == {_display(bpath)} exists (immutable); skipping fetch")
        return
    fetched_at = datetime.now(timezone.utc)  # taken before the first request; Stage 2 drops candles closing after it
    b_start = min(starts) - LEAD_IN
    b_end = min(max(ends) + pd.Timedelta(hours=1), last_closed_hour(fetched_at))
    print(f"== Binance SOLUSDT 1h {b_start} -> {b_end} (exclusive) ==")
    klines, host = fetch_binance_klines(b_start, b_end)
    print(f"binance: {len(klines):,} klines via {host}")
    write_raw(bpath, {
        "fetched_at": fetched_at.isoformat(), "host": host, "symbol": "SOLUSDT", "interval": "1h",
        "requested_start": b_start.isoformat(), "requested_end": b_end.isoformat(),
        "columns": ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
                    "num_trades", "taker_base_vol", "taker_quote_vol", "ignore"],
        "klines": klines,
    }, args.force)


if __name__ == "__main__":
    main()
