"""Shared Polymarket helpers and constants used by both pipeline stages and the tests."""
from __future__ import annotations

import pandas as pd

SERIES = {
    "1h": {"series_id": 10122, "horizon": pd.Timedelta(hours=1), "raw_file": "polymarket_sol_1h_raw.json"},
    "24h": {"series_id": 10086, "horizon": pd.Timedelta(hours=24), "raw_file": "polymarket_sol_24h_raw.json"},
}

# Polymarket moved SOL settlement from Binance SOLUSDT to Chainlink SOL/USD TWAP-60 at this instant.
# Used only as a fallback when a contract's resolutionSource/description text is ambiguous.
ORACLE_MIGRATION_UTC = pd.Timestamp("2026-11-18T00:00:00Z")

# Columns that must never be used as model inputs (post-resolution information or the target itself).
BANNED_FEATURE_COLS = frozenset({"audit_lifetime_market_volume", "endDate", "outcome_up"})

# X text corpus: tweets are collected from this long before `train` starts, so early rows have full lookbacks.
X_CORPUS_WARMUP = pd.Timedelta(hours=48)
# Engagement as of pull time, i.e. accumulated after the decision time: never a model input or feature weight.
X_POST_HOC_COLS = frozenset({"like_count", "reply_count", "retweet_count", "view_count"})


def derive_event_start(event: dict, market: dict, horizon: pd.Timedelta) -> tuple[pd.Timestamp, str]:
    """Decision time for a contract plus where it came from.

    Preference: market.eventStartTime -> event.eventStartTime -> endDate - horizon
    (older contracts omit eventStartTime; for these series the window opens exactly `horizon` before endDate).
    """
    for src, obj in (("market", market), ("event", event)):
        if obj.get("eventStartTime"):
            return pd.Timestamp(obj["eventStartTime"]).tz_convert("UTC"), f"{src}.eventStartTime"
    end = market.get("endDate") or event.get("endDate")
    return pd.Timestamp(end).tz_convert("UTC") - horizon, "endDate-horizon"
