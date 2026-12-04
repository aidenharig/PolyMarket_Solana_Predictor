"""HTTP helper with exponential backoff (honors 429 Retry-After and retries 5xx / network errors)."""
from __future__ import annotations

import time

import requests

MAX_RETRIES = 8
BACKOFF_BASE = 2.0
BACKOFF_CAP = 120.0


def get_with_backoff(url: str, params: dict | None = None, headers: dict | None = None,
                     max_attempts: int | None = None, initial_delay: float = 1.0) -> requests.Response:
    """GET with exponential backoff. 4xx other than 429 raise immediately (e.g. 451 for caller fallback).

    `max_attempts` (default MAX_RETRIES) counts the first try; delays are initial_delay * BACKOFF_BASE ** attempt.
    """
    attempts = MAX_RETRIES if max_attempts is None else max_attempts
    for attempt in range(attempts):
        delay = min(initial_delay * BACKOFF_BASE ** attempt, BACKOFF_CAP)
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=60)
        except requests.RequestException as exc:
            print(f"  [retry {attempt + 1}/{attempts}] network error: {exc}; sleeping {delay:.0f}s")
            time.sleep(delay)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            retry_after = resp.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = min(float(retry_after), BACKOFF_CAP)
            print(f"  [retry {attempt + 1}/{attempts}] HTTP {resp.status_code}; sleeping {delay:.0f}s")
            time.sleep(delay)
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError(f"Exhausted {attempts} retries for {url}")
