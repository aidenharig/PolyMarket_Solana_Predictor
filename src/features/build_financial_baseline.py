"""Stage 2: deterministic local cleaning, alignment and QA. Reads ONLY data/raw/, makes no network calls.

Run from the repo root:  python -m src.features.build_financial_baseline

Outputs (data/processed/), written only if every validation passes:
  sol_ohlcv_1h.csv, sol_polymarket_1h_baseline.csv, sol_polymarket_24h_baseline.csv
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

from src.utils.polymarket import ORACLE_MIGRATION_UTC, SERIES, derive_event_start

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
OUT_DIR = ROOT / "data" / "processed"
BINANCE_RAW = RAW_DIR / "binance_solusdt_1h_raw.json"
HOUR = pd.Timedelta(hours=1)
WIN_THRESHOLD = 0.99

TS_COLS = ["startDate", "eventStartTime", "endDate"]
FEATURE_COLS = ["prev_candle_open_time", "prev_candle_close_time", "prev_open", "prev_high", "prev_low",
                "prev_close", "prev_volume", "time_gap_seconds"]
BASELINE_COLS = ["event_id", "market_id", "slug", "question", "clob_token_id_up", "clob_token_id_down",
                 "startDate", "eventStartTime", "event_start_source", "endDate", "audit_lifetime_market_volume",
                 "settlement_oracle", "outcome_up"] + FEATURE_COLS
FORBIDDEN_TARGET_COLS = {"open", "high", "low", "close", "volume", "quote_volume", "num_trades",
                         "open_time", "close_time", "target_open", "target_close", "target_high", "target_low"}


class ValidationError(AssertionError):
    """Raised when any hardened Stage 2 assertion fails; processed files are not written."""


def _utc_ns(s: pd.Series) -> pd.Series:
    return s.astype("datetime64[ns, UTC]")


def _as_utc(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


# ---------------------------------------------------------------- OHLCV
def drop_partial_candles(df: pd.DataFrame, fetched_at) -> tuple[pd.DataFrame, int]:
    """Remove candles still in progress when the raw pull was made (close_time strictly after fetched_at)."""
    partial = df["close_time"] > _as_utc(fetched_at)
    return df[~partial].reset_index(drop=True), int(partial.sum())


def build_ohlcv(raw: dict) -> tuple[pd.DataFrame, dict]:
    df = pd.DataFrame(raw["klines"], columns=raw["columns"])
    n_raw = len(df)
    df = df.rename(columns={"open_time": "open_ms"})
    df["open_time"] = pd.to_datetime(df["open_ms"], unit="ms", utc=True)
    for c in ["open", "high", "low", "close", "volume", "quote_volume"]:
        df[c] = df[c].astype(float)
    df["num_trades"] = df["num_trades"].astype(int)
    df = df.drop_duplicates("open_time", keep="last").sort_values("open_time").reset_index(drop=True)
    df["open_time"] = _utc_ns(df["open_time"])
    df["close_time"] = df["open_time"] + HOUR
    df = df[["open_time", "close_time", "open", "high", "low", "close", "volume", "quote_volume", "num_trades"]]
    n_dupes = n_raw - len(df)
    fetched_at = _as_utc(raw["fetched_at"])
    df, n_partial = drop_partial_candles(df, fetched_at)
    full = pd.date_range(df["open_time"].min(), df["open_time"].max(), freq="1h")
    missing = full.difference(pd.DatetimeIndex(df["open_time"]))
    info = {"raw_rows": n_raw, "duplicates_dropped": n_dupes, "partial_candles_dropped": n_partial,
            "fetched_at": fetched_at, "missing_hours": list(missing)}
    return df, info


# ---------------------------------------------------------------- Polymarket
def classify_oracle(ev: dict, m: dict, event_start: pd.Timestamp) -> tuple[str, bool]:
    """(settlement_oracle, used_cutoff_fallback) from raw resolutionSource/description text."""
    text = " ".join(str(x or "") for x in (m.get("resolutionSource"), ev.get("resolutionSource"),
                                           m.get("description"), ev.get("description")))
    chain = bool(re.search(r"chain\.?link", text, re.I))
    binance = bool(re.search(r"binance", text, re.I))
    if chain != binance:
        return ("chainlink_twap60" if chain else "binance"), False
    return ("chainlink_twap60" if event_start >= ORACLE_MIGRATION_UTC else "binance"), True


def oracle_agreement(df: pd.DataFrame, candles: pd.DataFrame) -> dict:
    """QA only: per settlement_oracle, agreement of outcome_up with target-hour Binance close >= open."""
    t = candles.set_index("open_time").reindex(df["eventStartTime"])
    have = t["close"].notna().to_numpy()
    match = ((t["close"] >= t["open"]).astype(int).to_numpy() == df["outcome_up"].to_numpy()) & have
    out = {}
    for reg in sorted(df["settlement_oracle"].unique()):
        mask = (df["settlement_oracle"] == reg).to_numpy()
        n, k = int((mask & have).sum()), int((mask & match).sum())
        out[reg] = {"rows": int(mask.sum()), "checked": n, "matches": k, "missing_target_candle": int((mask & ~have).sum()),
                    "rate": k / n if n else float("nan"),
                    "mismatch_slugs": df.loc[mask & have & ~match, "slug"].head(10).tolist()}
    return out


def _loads(v):
    return json.loads(v) if isinstance(v, str) else v


def window_is_valid(start: pd.Timestamp, end: pd.Timestamp, label: str) -> bool:
    """Contract window must equal the series horizon (24h contracts may span 23h/25h on DST days)."""
    slack = HOUR if label == "24h" else pd.Timedelta(0)
    return abs((end - start) - SERIES[label]["horizon"]) <= slack


def clean_series(label: str, candles: pd.DataFrame, raw: dict) -> tuple[pd.DataFrame, dict]:
    cfg = SERIES[label]
    drops = {"markets_in_raw": 0, "not_closed": 0, "malformed_or_non_updown": 0, "tie_50_50": 0,
             "unresolved_or_ambiguous": 0, "duplicate_market_id": 0, "invalid_window": 0, "unmatched_no_closed_candle": 0}
    diagnostics = {"oracle_cutoff_fallbacks": 0}
    rows, seen = [], set()
    for ev in raw["events"]:
        for m in ev.get("markets", []):
            drops["markets_in_raw"] += 1
            if not m.get("closed", ev.get("closed")):
                drops["not_closed"] += 1
                continue
            try:
                outcomes = [str(o).strip().lower() for o in _loads(m["outcomes"])]
                prices = [float(p) for p in _loads(m["outcomePrices"])]
                tokens = [str(t) for t in _loads(m["clobTokenIds"])]
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                drops["malformed_or_non_updown"] += 1
                continue
            if sorted(outcomes) != ["down", "up"] or len(prices) != 2 or len(tokens) != 2:
                drops["malformed_or_non_updown"] += 1
                continue
            win = max(range(2), key=lambda i: prices[i])
            if prices[win] < WIN_THRESHOLD:
                tie = abs(prices[0] - prices[1]) < 1e-9
                drops["tie_50_50" if tie else "unresolved_or_ambiguous"] += 1
                continue
            mid = str(m["id"])
            if mid in seen:
                drops["duplicate_market_id"] += 1
                continue
            seen.add(mid)
            start, src = derive_event_start(ev, m, cfg["horizon"])
            end = pd.Timestamp(m.get("endDate") or ev["endDate"]).tz_convert("UTC")
            if not window_is_valid(start, end, label):  # e.g. nonexistent DST-gap hour -> zero-length window
                drops["invalid_window"] += 1
                continue
            up_i = outcomes.index("up")
            oracle_tag, fallback = classify_oracle(ev, m, start)
            diagnostics["oracle_cutoff_fallbacks"] += int(fallback)
            rows.append({
                "event_id": str(ev["id"]), "market_id": mid, "slug": m.get("slug") or ev.get("slug"),
                "question": m.get("question"), "clob_token_id_up": tokens[up_i],
                "clob_token_id_down": tokens[1 - up_i],
                "startDate": pd.Timestamp(m.get("startDate") or ev["startDate"]).tz_convert("UTC"),
                "eventStartTime": start, "event_start_source": src,
                "endDate": end,
                # Lifetime volume of the closed market (includes the target window): audit-only, never a feature.
                "audit_lifetime_market_volume": float(m["volume"]) if m.get("volume") not in (None, "") else float("nan"),
                "settlement_oracle": oracle_tag, "outcome_up": int(outcomes[win] == "up"),
            })
    df = pd.DataFrame(rows)
    for c in TS_COLS:
        df[c] = _utc_ns(df[c])
    df = df.sort_values("eventStartTime").reset_index(drop=True)

    # Zero look-ahead: latest candle whose CLOSE time <= eventStartTime.
    c = candles.rename(columns={
        "open_time": "prev_candle_open_time", "close_time": "prev_candle_close_time", "open": "prev_open",
        "high": "prev_high", "low": "prev_low", "close": "prev_close", "volume": "prev_volume"})
    c = c[["prev_candle_open_time", "prev_candle_close_time", "prev_open", "prev_high", "prev_low",
           "prev_close", "prev_volume"]].sort_values("prev_candle_close_time").copy()
    for col in ("prev_candle_open_time", "prev_candle_close_time"):
        c[col] = _utc_ns(c[col])
    merged = pd.merge_asof(df, c, left_on="eventStartTime", right_on="prev_candle_close_time",
                           direction="backward", tolerance=HOUR)
    unmatched = merged["prev_candle_close_time"].isna()
    drops["unmatched_no_closed_candle"] = int(unmatched.sum())
    merged = merged[~unmatched].reset_index(drop=True)
    merged["time_gap_seconds"] = (merged["eventStartTime"] - merged["prev_candle_close_time"]).dt.total_seconds().astype(int)

    # QA only (never saved): oracle check against the target-hour candle.
    oracle = oracle_agreement(merged, candles) if label == "1h" else None
    return merged[BASELINE_COLS], {"drops": drops, "diagnostics": diagnostics, "oracle": oracle}


# ---------------------------------------------------------------- validation
def validate_baseline(df: pd.DataFrame, name: str) -> list[str]:
    """Returns a list of failure messages (empty == pass)."""
    f: list[str] = []
    if not df["market_id"].is_unique:
        f.append(f"{name}: duplicate market_id")
    if not df["eventStartTime"].is_unique:
        f.append(f"{name}: duplicate eventStartTime ({int(df['eventStartTime'].duplicated().sum())})")
    crit = ["market_id", "eventStartTime", "endDate", "outcome_up", "prev_candle_open_time",
            "prev_candle_close_time", "prev_open", "prev_high", "prev_low", "prev_close", "prev_volume"]
    nulls = df[crit].isna().sum()
    if nulls.any():
        f.append(f"{name}: nulls in {nulls[nulls > 0].to_dict()}")
    p = df[["prev_open", "prev_high", "prev_low", "prev_close"]]
    if not (p > 0).all().all():
        f.append(f"{name}: non-positive prices")
    if not (df["prev_high"] >= df[["prev_open", "prev_close"]].max(axis=1)).all():
        f.append(f"{name}: prev_high < max(open, close)")
    if not (df["prev_low"] <= df[["prev_open", "prev_close"]].min(axis=1)).all():
        f.append(f"{name}: prev_low > min(open, close)")
    if not (df["prev_candle_close_time"] <= df["eventStartTime"]).all():
        f.append(f"{name}: look-ahead, prev_candle_close_time > eventStartTime")
    if not (df["prev_candle_close_time"] < df["endDate"]).all():
        f.append(f"{name}: look-ahead, prev_candle_close_time >= endDate")
    if not (df["time_gap_seconds"] == 0).all():
        f.append(f"{name}: time_gap_seconds != 0 in {int((df['time_gap_seconds'] != 0).sum())} rows")
    if not set(df["settlement_oracle"].unique()) <= {"binance", "chainlink_twap60"} or df["settlement_oracle"].isna().any():
        f.append(f"{name}: invalid settlement_oracle")
    if not set(df["outcome_up"].unique()) <= {0, 1}:
        f.append(f"{name}: outcome_up not binary")
    leaked = FORBIDDEN_TARGET_COLS & set(df.columns)
    if leaked:
        f.append(f"{name}: target-hour OHLCV columns present: {sorted(leaked)}")
    if "market_volume" in df.columns or "audit_lifetime_market_volume" not in df.columns:
        f.append(f"{name}: lifetime volume must be named audit_lifetime_market_volume (found market_volume or neither)")
    return f


def validate_ohlcv(df: pd.DataFrame, fetched_at=None) -> list[str]:
    f = []
    if not df["open_time"].is_unique or not df["open_time"].is_monotonic_increasing:
        f.append("ohlcv: not unique/sorted")
    if df.drop(columns=["num_trades"]).isna().any().any():
        f.append("ohlcv: nulls")
    if not (df[["open", "high", "low", "close"]] > 0).all().all():
        f.append("ohlcv: non-positive prices")
    if not (df["high"] >= df[["open", "close"]].max(axis=1)).all() or not (df["low"] <= df[["open", "close"]].min(axis=1)).all():
        f.append("ohlcv: OHLC invariant violated")
    if not ((df["close_time"] - df["open_time"]) == HOUR).all():
        f.append("ohlcv: close_time != open_time + 1h")
    steps = df["open_time"].diff().dropna()
    if not (steps == HOUR).all():
        f.append(f"ohlcv: {int((steps != HOUR).sum())} non-1h steps (missing, duplicate or unsorted hours)")
    if not (df["open_time"] == df["open_time"].dt.floor("h")).all():
        f.append("ohlcv: open_time not on a top-of-hour boundary")
    if fetched_at is not None and not (df["close_time"] <= _as_utc(fetched_at)).all():
        f.append("ohlcv: partial candle present (close_time > fetched_at)")
    return f


def _write_csv_atomic(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(path)


def main() -> int:
    candles, cinfo = build_ohlcv(json.loads(BINANCE_RAW.read_text()))
    failures = validate_ohlcv(candles, cinfo["fetched_at"])

    results = {}
    for label, cfg in SERIES.items():
        df, info = clean_series(label, candles, json.loads((RAW_DIR / cfg["raw_file"]).read_text()))
        failures += validate_baseline(df, label)
        results[label] = (df, info)
        o = info["oracle"]
        if o:
            b = o.get("binance")
            if not b or b["matches"] != b["checked"] or b["missing_target_candle"]:
                failures.append("1h binance-regime Binance agreement is not 100.00%")

    # ------------------------------------------------ verification summary
    print("=" * 72 + "\nVERIFICATION SUMMARY\n" + "=" * 72)
    print(f"\n[sol_ohlcv_1h.csv] rows={len(candles):,} (raw {cinfo['raw_rows']:,}, dupes dropped {cinfo['duplicates_dropped']}, "
          f"partial candles dropped {cinfo['partial_candles_dropped']})")
    print(f"  raw fetched_at ceiling: {cinfo['fetched_at']}")
    print(f"  span: {candles['open_time'].min()} -> {candles['close_time'].max()}")
    miss = cinfo["missing_hours"]
    print(f"  missing hourly candles: {len(miss)}" + (f" -> {[str(m) for m in miss[:20]]}" if miss else ""))
    for label, (df, info) in results.items():
        d = info["drops"]
        up = int(df["outcome_up"].sum())
        print(f"\n[sol_polymarket_{label}_baseline.csv] series_id={SERIES[label]['series_id']} rows={len(df):,}")
        print(f"  eventStartTime span: {df['eventStartTime'].min()} -> {df['eventStartTime'].max()}")
        print(f"  endDate span:        {df['endDate'].min()} -> {df['endDate'].max()}")
        print(f"  markets in raw: {d['markets_in_raw']:,}")
        print("  drops: " + ", ".join(f"{k}={v}" for k, v in d.items() if k != "markets_in_raw"))
        print("  diagnostics: " + ", ".join(f"{k}={v}" for k, v in info["diagnostics"].items()))
        print(f"  class balance: Up={up} ({up / len(df):.1%}) Down={len(df) - up} ({(len(df) - up) / len(df):.1%})")
        print(f"  eventStartTime source: {df['event_start_source'].value_counts().to_dict()}")
        g = df["time_gap_seconds"]
        print(f"  time_gap_seconds: max={g.max()}, rows with gap != 0: {int((g != 0).sum())}")
        print(f"  audit_lifetime_market_volume nulls: {int(df['audit_lifetime_market_volume'].isna().sum())} (audit-only column)")
        print("  settlement_oracle regimes: " + ", ".join(
            f"{k}={v} (eventStartTime {df.loc[df.settlement_oracle == k, 'eventStartTime'].min()} -> "
            f"{df.loc[df.settlement_oracle == k, 'eventStartTime'].max()})" for k, v in df["settlement_oracle"].value_counts().items()))
        for reg, g in df.groupby("settlement_oracle"):
            u = int(g["outcome_up"].sum())
            print(f"    {reg}: Up={u} Down={len(g) - u}")
        for reg, r in (info["oracle"] or {}).items():
            print(f"  Binance oracle check [{reg}] (target-hour close>=open vs outcome_up): "
                  f"{r['matches']}/{r['checked']} = {r['rate']:.4%} (missing target candle: {r['missing_target_candle']})")
            if r["mismatch_slugs"]:
                print(f"    mismatch examples: {r['mismatch_slugs']}")

    print("\n[assertions] " + ("ALL PASSED (0 failures)" if not failures else f"{len(failures)} FAILURE(S)"))
    for m in failures:
        print("  FAIL:", m)
    if failures:
        raise ValidationError(f"{len(failures)} Stage 2 assertion(s) failed; processed files NOT written: " + "; ".join(failures))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_csv_atomic(candles, OUT_DIR / "sol_ohlcv_1h.csv")
    for label, (df, _) in results.items():
        _write_csv_atomic(df, OUT_DIR / f"sol_polymarket_{label}_baseline.csv")
    print(f"\nwrote 3 files to {OUT_DIR.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
