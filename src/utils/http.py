"""HTTP helper with exponential backoff (honors 429 Retry-After and retries 5xx / network errors)."""
from __future__ import annotations

import time

import requests

MAX_RETRIES = 8
BACKOFF_BASE = 2.0
BACKOFF_CAP = 120.0


def get_with_backoff(url: str, params: dict | None = None, headers: dict | None = None) -> requests.Response:
    """GET with exponential backoff. 4xx other than 429 raise immediately (e.g. 451 for caller fallback)."""
    for attempt in range(MAX_RETRIES):
        delay = min(BACKOFF_BASE ** attempt, BACKOFF_CAP)
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=60)
        except requests.RequestException as exc:
            print(f"  [retry {attempt + 1}/{MAX_RETRIES}] network error: {exc}; sleeping {delay:.0f}s")
            time.sleep(delay)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            retry_after = resp.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = min(float(retry_after), BACKOFF_CAP)
            print(f"  [retry {attempt + 1}/{MAX_RETRIES}] HTTP {resp.status_code}; sleeping {delay:.0f}s")
            time.sleep(delay)
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError(f"Exhausted {MAX_RETRIES} retries for {url}")
