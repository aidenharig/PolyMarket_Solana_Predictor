"""TASK_11: synthetic tests (no files in data/, no model, no LIWC) and data tests on the generated matrix."""
import builtins
import json
import subprocess

import numpy as np
import pandas as pd
import pytest
from dotenv import dotenv_values

from src.features import build_psychology_features as psy
from src.utils.polymarket import X_POST_HOC_COLS

H = pd.Timedelta(hours=1)
SEC = pd.Timedelta(seconds=1)
T = pd.Timestamp("2026-01-10T00:00:00Z")
SERIES_START = T - 200 * H


def tweet(i, at, author="a", anchor=False, reply=False, net=0.0, wc=10, **categories):
    row = {"tweet_id": str(1_000_000_000_000_000_000 + i), "created_at": at, "author_id": author,
           "is_seed_anchor": anchor, "is_reply": reply, "WC": wc, "cb_net": net}
    row.update({c: float(categories.get(c, 0.0)) for c in psy.LIWC_CATEGORIES})
    return row


def features(tweets, times):
    return psy.compute_features(pd.DataFrame(tweets), pd.DatetimeIndex(times), SERIES_START)


def random_tweets(n=600, seed=0, start=T - 60 * H, span_hours=90):
    rng = np.random.default_rng(seed)
    offsets = np.sort(rng.integers(0, span_hours * 3600, n))
    return [tweet(i, start + int(s) * SEC, author=f"u{rng.integers(0, 12)}", anchor=bool(rng.integers(0, 2)),
                  reply=bool(rng.integers(0, 2)), net=float(rng.uniform(-1, 1)), wc=int(rng.integers(0, 40)),
                  **{c: float(rng.uniform(0, 20)) for c in psy.LIWC_CATEGORIES})
            for i, s in enumerate(offsets)]


# ------------------------------------------------------------------ causal cutoff
@pytest.mark.synthetic
@pytest.mark.parametrize("late_by", [0 * SEC, 1 * SEC])
def test_tweet_at_or_after_event_start_only_enters_the_next_row(late_by):
    base = [tweet(0, T - 2 * H, author="a", net=0.2, emo_anx=1.0)]
    late = tweet(1, T + late_by, author="b", anchor=True, net=-0.9, wc=500, emo_anx=40.0, tone_pos=9.0)
    without, with_late = features(base, [T, T + H]), features(base + [late], [T, T + H])
    pd.testing.assert_frame_equal(without.iloc[[0]], with_late.iloc[[0]], check_exact=True)
    assert with_late.loc[1, "act_tweet_count_1h"] == np.log1p(1)
    assert with_late.loc[1, "cb_net_author_eq_1h"] == -0.9
    assert with_late.loc[1, "liwc_emo_anx_6h"] != without.loc[1, "liwc_emo_anx_6h"]


@pytest.mark.synthetic
def test_window_lower_bound_is_inclusive():
    out = features([tweet(0, T - H, net=0.5)], [T])
    assert out.loc[0, "cb_net_author_eq_1h"] == 0.5
    out = features([tweet(0, T - H - SEC, net=0.5)], [T])
    assert np.isnan(out.loc[0, "cb_net_author_eq_1h"]) and out.loc[0, "cb_net_author_eq_3h"] == 0.5


@pytest.mark.synthetic
def test_future_mutation_leaves_every_feature_bit_identical():
    tweets = random_tweets()
    grid = [T - H, T, T + 10 * H]
    before = features(tweets, grid)
    past = [t for t in tweets if t["created_at"] < T]
    future = [t for t in tweets if t["created_at"] >= T]
    assert past and future
    mutated = [dict(t, cb_net=-t["cb_net"], WC=999, author_id="zzz", is_reply=not t["is_reply"],
                    is_seed_anchor=not t["is_seed_anchor"], emo_anx=99.0, tone_pos=77.0) for t in future]
    for variant in (past + mutated, past, past + mutated[::3]):
        after = features(variant, grid)
        pd.testing.assert_frame_equal(before.iloc[:2], after.iloc[:2], check_exact=True)
    assert list(before.columns) == psy.FEATURE_COLS and len(psy.FEATURE_COLS) == 23


# ------------------------------------------------------------------ exactness
@pytest.mark.synthetic
def test_liwc_pooling_is_word_count_weighted():
    out = features([tweet(0, T - H, wc=2, emo_anx=50.0), tweet(1, T - 2 * H, wc=98, emo_anx=0.0)], [T])
    assert out.loc[0, "liwc_emo_anx_6h"] == 1.0


@pytest.mark.synthetic
def test_liwc_net_tone_and_shocks():
    tweets = [tweet(0, T - H, wc=10, tone_pos=8.0, tone_neg=2.0, emo_anx=4.0),
              tweet(1, T - 12 * H, wc=30, tone_pos=0.0, tone_neg=2.0, emo_anx=0.0)]
    out = features(tweets, [T]).iloc[0]
    assert out["liwc_tone_net_6h"] == 6.0
    assert out["liwc_tone_shock_6h_24h"] == 6.0 - (2.0 - 2.0)
    assert out["liwc_anx_shock_6h_24h"] == 4.0 - 1.0


@pytest.mark.synthetic
def test_cryptobert_is_author_equalized():
    spam = [tweet(i, T - (i + 1) * SEC, author="spammer", net=-1.0) for i in range(50)]
    out = features(spam + [tweet(99, T - 60 * SEC, author="quiet", net=1.0)], [T]).iloc[0]
    for col in ("cb_net_author_eq_1h", "cb_net_author_eq_3h", "cb_net_author_eq_24h"):
        assert out[col] == 0.0
    assert out["cb_disagreement_3h"] == pytest.approx(np.sqrt(2.0))
    assert out["act_unique_authors_3h"] == 2


@pytest.mark.synthetic
def test_subgroup_features_and_missing_groups():
    tweets = [tweet(0, T - H, author="anchor", anchor=True, reply=True, net=0.6),
              tweet(1, T - 2 * H, author="insider", reply=False, net=-0.2)]
    out = features(tweets, [T]).iloc[0]
    assert out["cb_anchor_minus_insider_6h"] == pytest.approx(0.8)
    assert out["cb_orig_net_6h"] == -0.2
    assert out["act_reply_share_3h"] == 0.5
    alone = features(tweets[:1], [T]).iloc[0]
    assert np.isnan(alone["cb_anchor_minus_insider_6h"]) and np.isnan(alone["cb_disagreement_3h"])
    assert np.isnan(alone["cb_orig_net_6h"])


@pytest.mark.synthetic
def test_empty_window_stays_nan_and_is_never_backfilled():
    out = features([tweet(0, T + 2 * H, net=0.5, emo_anx=3.0)], [T]).iloc[0]
    assert out["act_tweet_count_1h"] == 0.0 and out["act_unique_authors_3h"] == 0
    nan_cols = psy.LIWC_FEATURES + psy.CB_FEATURES + ["act_reply_share_3h"]
    assert out[nan_cols].isna().all()


# ------------------------------------------------------------------ rolling z-score
@pytest.mark.synthetic
def test_volume_zscore_uses_only_the_past_168_hours():
    def make(counts_by_hours_ago):
        tweets, i = [], 0
        for ago, count in counts_by_hours_ago.items():
            for k in range(count):
                tweets.append(tweet(i, T - ago * H + k * SEC))
                i += 1
        return tweets

    base = {ago: 1 + ago % 3 for ago in range(1, 169)}
    base[1] = 9
    window = np.array([base[ago] for ago in range(168, 0, -1)], dtype=float)
    expected = (window[-1] - window.mean()) / window.std(ddof=1)
    z = features(make(base), [T]).loc[0, "act_volume_zscore_1h_168h"]
    assert z == pytest.approx(expected)
    spiked = make({**base, 0: 500, -5: 500})  # at T and later
    assert features(spiked, [T]).loc[0, "act_volume_zscore_1h_168h"] == z
    older = make({**base, 169: 500, 190: 500})  # before T - 168h
    assert features(older, [T]).loc[0, "act_volume_zscore_1h_168h"] == z


@pytest.mark.synthetic
def test_volume_zscore_min_periods_and_zero_std():
    tweets = [tweet(0, SERIES_START + H)]
    grid = [SERIES_START + 23 * H, SERIES_START + 24 * H, T]
    z = features(tweets, grid)["act_volume_zscore_1h_168h"]
    assert np.isnan(z[0]) and not np.isnan(z[1])
    assert z[2] == 0.0  # 168 empty hours: zero variance


# ------------------------------------------------------------------ files: engagement ban, determinism
def write_inputs(tmp_path, engagement=7):
    paths = psy.Paths(**{name: tmp_path / path.name for name, path in vars(psy.Paths()).items()})
    tweets = pd.DataFrame(random_tweets(n=900, start=T - 60 * H, span_hours=130))
    corpus = tweets[psy.CORPUS_META_COLS].assign(text="sol is up")
    corpus["created_at"] = corpus["created_at"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    for col in sorted(X_POST_HOC_COLS):
        corpus[col] = engagement
    corpus.to_csv(paths.corpus, index=False)

    liwc = tweets[psy.LIWC_CACHE_COLS]
    liwc.to_csv(paths.liwc_cache, index=False)
    bull = (tweets["cb_net"].to_numpy() + 1) / 2
    probs = np.column_stack([1 - bull, np.zeros(len(bull)), bull])
    psy.build_cb_cache(tweets["tweet_id"], probs).to_csv(paths.cb_cache, index=False)

    hours = pd.date_range(T, periods=60, freq="h")
    pd.DataFrame({"eventStartTime": hours, "settlement_oracle": ["binance"] * 50 + ["chainlink_twap60"] * 10,
                  "outcome_up": np.arange(60) % 2, "fin_ret_1h": np.sin(np.arange(60)) / 100}
                 ).to_csv(paths.grid, index=False)
    spans = {"train": (0, 29), "val": (30, 39), "test": (40, 49), "chainlink": (50, 59)}
    paths.split.write_text(json.dumps({"splits": {
        name: {"eventStartTime_start": hours[a].isoformat(), "eventStartTime_end": hours[b].isoformat()}
        for name, (a, b) in spans.items()}}))
    return paths


@pytest.mark.synthetic
def test_offline_rebuild_is_byte_identical_and_calls_no_model(tmp_path, monkeypatch):
    paths = write_inputs(tmp_path)
    real_import = builtins.__import__

    def no_model_imports(name, *args, **kwargs):
        if name.split(".")[0] in ("torch", "transformers"):
            pytest.fail(f"offline run imported {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_model_imports)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("offline run launched a subprocess"))
    psy.main(["--offline"], paths)
    first = paths.features.read_bytes(), paths.report.read_bytes()
    psy.main(["--offline"], paths)
    assert (paths.features.read_bytes(), paths.report.read_bytes()) == first
    matrix = pd.read_csv(paths.features)
    assert list(matrix.columns) == psy.KEY_COLS + psy.FEATURE_COLS
    assert matrix["split"].value_counts().to_dict() == {"train": 30, "val": 10, "test": 10, "chainlink": 10}


@pytest.mark.synthetic
def test_engagement_columns_cannot_affect_any_output(tmp_path):
    outputs = []
    for name, engagement in (("a", 7), ("b", 10**9), ("c", None)):
        (tmp_path / name).mkdir()
        paths = write_inputs(tmp_path / name, engagement)
        psy.main(["--offline"], paths)
        outputs.append((paths.features.read_bytes(), paths.report.read_bytes()))
        assert not X_POST_HOC_COLS & set(pd.read_csv(paths.features).columns)
        assert not X_POST_HOC_COLS & set(psy.join_tweet_scores(paths).columns)
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.synthetic
def test_diagnostics_ignore_non_train_targets(tmp_path):
    paths = write_inputs(tmp_path)
    psy.main(["--offline"], paths)
    matrix, grid = pd.read_csv(paths.features), psy.load_grid(paths.grid)
    before = psy.train_diagnostics(matrix, grid)
    mutated = grid.copy()
    outside = (matrix["split"] != "train").to_numpy()
    mutated.loc[outside, "outcome_up"] = 1 - mutated.loc[outside, "outcome_up"]
    mutated.loc[outside, "fin_ret_1h"] = 123.0
    assert repr(psy.train_diagnostics(matrix, mutated)) == repr(before)
    assert before["rows"] == 30 and before["vol_rows"] == 29  # last train hour's target return lies in val


@pytest.mark.synthetic
def test_offline_requires_caches_and_writes_nothing(tmp_path):
    paths = write_inputs(tmp_path)
    paths.cb_cache.unlink()
    with pytest.raises(SystemExit, match="missing tweet score cache"):
        psy.main(["--offline"], paths)
    assert not paths.features.exists() and not paths.report.exists()


# ------------------------------------------------------------------ scorer plumbing
def liwc_raw(ids, wc=3):
    return pd.DataFrame({"Row ID": ids, "Segment": 1, "WC": wc, **{c: 1.5 for c in psy.LIWC_CATEGORIES},
                         "Tone": 50.0})


@pytest.mark.synthetic
def test_liwc_wordless_rows_are_restored_with_zero_weight():
    texts = pd.DataFrame({"tweet_id": ["1", "2", "3"], "text": ["hello", "🚀🚀", "..."]})
    cache, restored = psy.canonicalize_liwc(liwc_raw(["1"]), texts)
    assert restored == 2 and cache["tweet_id"].tolist() == ["1", "2", "3"]
    assert cache["WC"].tolist() == [3, 0, 0] and cache["emo_anx"].tolist() == [1.5, 0.0, 0.0]
    assert list(cache.columns) == psy.LIWC_CACHE_COLS


@pytest.mark.synthetic
@pytest.mark.parametrize("raw_ids, message", [(["1"], "missing 1 tweets"), (["1", "1", "2"], "duplicate"),
                                              (["1", "2", "9"], "not corpus tweet_ids")])
def test_liwc_alignment_errors(raw_ids, message):
    texts = pd.DataFrame({"tweet_id": ["1", "2"], "text": ["hello", "world"]})
    with pytest.raises(ValueError, match=message):
        psy.canonicalize_liwc(liwc_raw(raw_ids), texts)


@pytest.mark.synthetic
def test_missing_liwc_cli_exits_without_writing_a_cache(tmp_path):
    paths = write_inputs(tmp_path)
    paths.liwc_cache.unlink()
    with pytest.raises(SystemExit, match="--liwc-csv"):
        psy.run_liwc_stage(paths, cli_path=str(tmp_path / "no-such-cli"))
    assert not paths.liwc_cache.exists()
    staged = pd.read_csv(paths.liwc_input, dtype=str)
    assert list(staged.columns) == ["tweet_id", "text"]


@pytest.mark.synthetic
def test_sanitize_text_removes_line_breaks_and_tabs():
    assert psy.sanitize_text("a\r\nb\tc d") == "a b c d"


@pytest.mark.synthetic
def test_label_indices_come_from_the_model_config():
    assert psy.label_indices({0: "Bearish", 1: "Neutral", 2: "Bullish"}) == [0, 1, 2]
    assert psy.label_indices({0: "BULLISH", 1: "bearish", 2: "Neutral"}) == [1, 2, 0]
    with pytest.raises(ValueError, match="bullish"):
        psy.label_indices({0: "Bearish", 1: "Neutral", 2: "LABEL_2"})


@pytest.mark.synthetic
def test_cryptobert_cache_rejects_bad_probabilities():
    with pytest.raises(ValueError, match="sum to 1"):
        psy.build_cb_cache(pd.Series(["1"]), np.array([[0.5, 0.5, 0.5]]))


# ------------------------------------------------------------------ generated data
PATHS = psy.Paths()


@pytest.fixture(scope="module")
def matrix():
    if not PATHS.features.exists():
        pytest.skip(f"{PATHS.features} missing; run `python -m src.features.build_psychology_features`")
    return pd.read_csv(PATHS.features)


@pytest.mark.data
def test_matrix_aligns_with_market_grid(matrix):
    grid = pd.read_csv(PATHS.grid, usecols=["eventStartTime", "settlement_oracle"])
    assert len(matrix) == len(grid)
    assert matrix["eventStartTime"].tolist() == grid["eventStartTime"].tolist()
    assert matrix["regime"].tolist() == grid["settlement_oracle"].tolist()
    splits = json.loads(PATHS.split.read_text())["splits"]
    assert matrix["split"].value_counts().to_dict() == {name: s["rows"] for name, s in splits.items()}


@pytest.mark.data
def test_matrix_columns_and_bounds(matrix):
    assert list(matrix.columns) == psy.KEY_COLS + psy.FEATURE_COLS
    values = matrix[psy.FEATURE_COLS].to_numpy(dtype=float)
    assert not np.isinf(values).any()
    for col in ("cb_net_author_eq_1h", "cb_net_author_eq_3h", "cb_net_author_eq_24h", "cb_orig_net_6h"):
        assert matrix[col].dropna().between(-1, 1).all()
    assert matrix["act_reply_share_3h"].dropna().between(0, 1).all()
    assert (matrix["act_tweet_count_1h"] >= 0).all() and (matrix["act_unique_authors_3h"] >= 0).all()
    assert matrix["act_volume_zscore_1h_168h"].notna().all()  # 48h warmup exceeds min_periods


@pytest.mark.data
def test_median_pooled_words_clear_reliability_floor(matrix):
    tweets = psy.join_tweet_scores(PATHS)
    words = psy.pooled_word_counts(tweets, psy.load_grid(PATHS.grid)["eventStartTime"], 6)
    assert np.median(words) >= psy.RELIABILITY_FLOOR_WORDS


@pytest.mark.data
def test_outputs_have_no_engagement_columns_or_api_key(matrix):
    assert not X_POST_HOC_COLS & set(matrix.columns)
    secret = dotenv_values(psy.ROOT / ".env").get("TWITTERAPI_IO_KEY")
    for path in (PATHS.features, PATHS.report, PATHS.liwc_cache, PATHS.cb_cache):
        content = path.read_text(encoding="utf-8")
        assert "TWITTERAPI_IO_KEY" not in content
        if secret and secret in content:
            pytest.fail(f"API key value found in {path.name}")
    for path in (PATHS.liwc_cache, PATHS.cb_cache):
        assert not X_POST_HOC_COLS & set(pd.read_csv(path, nrows=0).columns)
