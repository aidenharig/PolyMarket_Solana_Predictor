"""Thin, budget-guarded TwitterAPI.io client. All HTTP goes through src.utils.http.get_with_backoff.

Credits are *estimated* from the published schedule ($1.00 = 100,000 credits). The API key lives only in the request
header: it is never printed, serialized, put in a URL, or included in an exception or repr.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import dotenv_values

from src.utils.http import get_with_backoff

BASE_URL = "https://api.twitterapi.io"
KEY_ENV = "TWITTERAPI_IO_KEY"
ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
CREDITS_PER_USD = 100_000

USER_INFO_PATH = "/twitter/user/info"
FOLLOWINGS_PATH = "/twitter/user/followings"
SEARCH_PATH = "/twitter/tweet/advanced_search"

USER_INFO_CREDITS = 18
MIN_CALL_CREDITS = 15
CREDITS_PER_TWEET = 15
SEARCH_PAGE_SIZE = 20
MAX_QUERY_CHARS = 512

MAX_RETRIES = 5
INITIAL_BACKOFF_SEC = 2.0


class TwitterAPIError(RuntimeError):
    """Transport or HTTP failure. Treated as fatal for the run."""


class APIResponseError(TwitterAPIError):
    """HTTP 200 whose body reports status == "error"."""


class InsufficientCreditsError(TwitterAPIError):
    """HTTP 402: the account is out of credits. No further calls may be made."""


class BudgetExceededError(TwitterAPIError):
    """The next call could push the estimated spend past the credit budget, so it was not issued."""


def followings_credits(count: int) -> int:
    rate = 1 if count >= 200 else 2 if count >= 100 else 3
    return max(MIN_CALL_CREDITS, count * rate)


def search_credits(n_tweets: int) -> int:
    return max(MIN_CALL_CREDITS, CREDITS_PER_TWEET * n_tweets)


# Most expensive possible response per endpoint, used by the pre-call budget guard.
WORST_CASE_CREDITS = {
    USER_INFO_PATH: USER_INFO_CREDITS,
    FOLLOWINGS_PATH: max(followings_credits(n) for n in range(201)),
    SEARCH_PATH: search_credits(SEARCH_PAGE_SIZE),
}


def load_api_key(env_path: Path = ENV_PATH) -> str:
    """Key from the environment, else from .env (read without mutating os.environ)."""
    key = os.environ.get(KEY_ENV) or (dotenv_values(env_path).get(KEY_ENV) if Path(env_path).exists() else None)
    key = (key or "").strip()
    if not key:
        raise RuntimeError(f"{KEY_ENV} is not set. Add it to .env (never commit it); --offline needs no key.")
    return key


# ------------------------------------------------------------------ user schema
def _first(raw: dict, *names: str):
    for name in names:
        value = raw.get(name)
        if value is not None and value != "":
            return value
    return None


def _int_or_none(raw: dict, *names: str) -> int | None:
    for name in names:
        value = raw.get(name)
        if isinstance(value, bool) or value is None or value == "":
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def parse_timestamp(value) -> datetime | None:
    """ISO 8601 or the classic X format ("Tue Dec 10 07:00:30 +0000 2024") -> aware UTC datetime."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y")
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_user_record(raw_user: dict) -> dict:
    """One canonical schema for camelCase (/user/info, tweet authors) and snake_case (/user/followings) payloads.

    Raises ValueError when a field the ranking depends on cannot be parsed, so schema drift never becomes silent zeros.
    """
    if not isinstance(raw_user, dict):
        raise ValueError("user payload is not an object")
    user_id = _first(raw_user, "id", "id_str", "user_id", "rest_id")
    username = _first(raw_user, "userName", "user_name", "screen_name", "username")
    bio = raw_user.get("profile_bio") if isinstance(raw_user.get("profile_bio"), dict) else {}
    followers = _int_or_none(raw_user, "followers_count", "followersCount", "followers")
    following = _int_or_none(raw_user, "following_count", "followingCount", "friends_count", "following")
    statuses = _int_or_none(raw_user, "statusesCount", "statuses_count")
    missing = [k for k, v in (("id", user_id), ("username", username), ("followers", followers),
                              ("following", following), ("statuses_count", statuses)) if v is None]
    if missing:
        raise ValueError(f"unparsed user fields {missing}; payload keys: {sorted(raw_user)}")
    created = parse_timestamp(_first(raw_user, "createdAt", "created_at"))
    blue = _first(raw_user, "isBlueVerified", "is_blue_verified")
    return {
        "id": str(user_id),
        "username": str(username),
        "name": str(raw_user.get("name") or ""),
        "description": str(raw_user.get("description") or bio.get("description") or ""),
        "followers": followers,
        "following": following,
        "statuses_count": statuses,
        "is_blue_verified": None if blue is None else bool(blue),  # the followings list omits it: unknown
        "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ") if created else None,
    }


# ------------------------------------------------------------------ client
class TwitterAPIClient:
    def __init__(self, api_key: str, min_interval_sec: float = 0.2, credit_budget: int = 500_000):
        api_key = (api_key or "").strip()
        if not api_key or not api_key.isascii() or not api_key.isprintable() or any(c.isspace() for c in api_key):
            # never echo the value: requests would otherwise quote a malformed header in its error message
            raise RuntimeError(f"{KEY_ENV} is empty or malformed")
        self._api_key = api_key
        self.min_interval_sec = min_interval_sec
        self.credit_budget = credit_budget
        self.credits_used = 0
        self.requests_made = 0
        self.ledger: list[dict] = []
        self._last_call = 0.0

    def __repr__(self) -> str:
        return (f"TwitterAPIClient(credits_used={self.credits_used}, requests_made={self.requests_made}, "
                f"credit_budget={self.credit_budget})")

    def redact(self, text: str) -> str:
        return text.replace(self._api_key, "[REDACTED]")

    def _get(self, path: str, params: dict) -> dict:
        worst = WORST_CASE_CREDITS[path]
        if self.credits_used + worst > self.credit_budget:
            raise BudgetExceededError(f"credit budget {self.credit_budget:,} would be exceeded: {self.credits_used:,} "
                                      f"used, next {path} call may cost up to {worst}")
        wait = self._last_call + self.min_interval_sec - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.requests_made += 1
        try:
            resp = get_with_backoff(BASE_URL + path, params,
                                    headers={"X-API-Key": self._api_key, "Accept": "application/json"},
                                    max_attempts=MAX_RETRIES + 1, initial_delay=INITIAL_BACKOFF_SEC)
            payload = resp.json()
        except requests.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            if status == 402:
                raise InsufficientCreditsError(f"HTTP 402 (insufficient credits) on {path}") from None
            body = (getattr(exc.response, "text", "") or "")[:200]
            raise TwitterAPIError(self.redact(f"HTTP {status} on {path}: {body}")) from None
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            raise TwitterAPIError(self.redact(f"{type(exc).__name__} on {path}: {exc}")) from None
        finally:
            self._last_call = time.monotonic()
        if not isinstance(payload, dict):
            raise TwitterAPIError(f"unexpected non-object JSON from {path}")
        return payload

    def _charge(self, path: str, items: int, credits: int) -> None:
        self.credits_used += credits
        self.ledger.append({"endpoint": path, "items": items, "credits": credits})

    def get_user_info(self, username: str) -> dict:
        """Full response body. A missing handle is HTTP 200 with status "error"; the caller decides."""
        payload = self._get(USER_INFO_PATH, {"userName": username})
        self._charge(USER_INFO_PATH, 1, USER_INFO_CREDITS)
        return payload

    def get_user_followings_page(self, username: str, cursor: str | None = None, page_size: int = 200) -> dict:
        params = {"userName": username, "pageSize": page_size}
        if cursor:
            params["cursor"] = cursor
        payload = self._get(FOLLOWINGS_PATH, params)
        items = payload.get("followings")
        count = len(items) if isinstance(items, list) else 0
        self._charge(FOLLOWINGS_PATH, count, followings_credits(count))
        if payload.get("status") == "error" or not isinstance(items, list):
            raise APIResponseError(self.redact(f"followings error: {payload.get('msg') or payload.get('message')}"))
        return payload

    def advanced_search_page(self, query: str, query_type: str = "Latest", cursor: str | None = None) -> dict:
        if len(query) > MAX_QUERY_CHARS:
            raise ValueError(f"query is {len(query)} characters; the API limit is {MAX_QUERY_CHARS}")
        params = {"query": query, "queryType": query_type}
        if cursor:
            params["cursor"] = cursor
        payload = self._get(SEARCH_PATH, params)
        tweets = payload.get("tweets")
        count = len(tweets) if isinstance(tweets, list) else 0
        self._charge(SEARCH_PATH, count, search_credits(count))
        if payload.get("status") == "error" or not isinstance(tweets, list):
            raise APIResponseError(self.redact(f"search error: {payload.get('msg') or payload.get('message')}"))
        return payload
