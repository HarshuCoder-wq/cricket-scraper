"""
scraper/base.py - Base HTTP client shared by all scrapers.

Features:
  • Persistent requests.Session with connection pooling
  • Exponential-backoff retry via tenacity
  • Rotating User-Agent headers
  • Polite rate-limiting (min delay between requests)
  • Context-manager support for clean teardown
"""

import time
import random
import logging
import requests
from typing import Optional
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)
from fake_useragent import UserAgent
from config import REQUEST_TIMEOUT, MAX_RETRIES, RETRY_BACKOFF, DEFAULT_HEADERS

logger = logging.getLogger(__name__)

# One UA instance shared across all scrapers (lazy-loads its DB once)
_ua = UserAgent()

# Minimum seconds between consecutive requests to the same domain
MIN_REQUEST_DELAY = 1.0
MAX_REQUEST_DELAY = 2.5


class BaseScraper:
    """
    Reusable HTTP client with automatic retry and polite crawling behaviour.
    Subclass this for every scraper; call `self.get(url)` to fetch pages.
    """

    def __init__(self):
        self._session = requests.Session()
        self._last_request_time: float = 0.0
        self._configure_session()

    # ── Session setup ─────────────────────────────────────────────────────

    def _configure_session(self) -> None:
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=4,
            pool_maxsize=10,
            max_retries=0,          # we handle retries via tenacity
        )
        self._session.mount("https://", adapter)
        self._session.mount("http://", adapter)
        self._rotate_headers()

    def _rotate_headers(self) -> None:
        headers = dict(DEFAULT_HEADERS)
        headers["User-Agent"] = _ua.random
        self._session.headers.update(headers)

    # ── Rate limiting ─────────────────────────────────────────────────────

    def _polite_delay(self) -> None:
        elapsed = time.monotonic() - self._last_request_time
        delay = random.uniform(MIN_REQUEST_DELAY, MAX_REQUEST_DELAY)
        if elapsed < delay:
            time.sleep(delay - elapsed)

    # ── Core fetch ────────────────────────────────────────────────────────

    @retry(
        retry=retry_if_exception_type(
            (requests.Timeout, requests.ConnectionError)
        ),
        stop=stop_after_attempt(MAX_RETRIES),
        wait=wait_exponential(multiplier=RETRY_BACKOFF, min=1, max=30),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def get(self, url: str, params: Optional[dict] = None) -> requests.Response:
        """
        Fetch a URL with rate-limiting, header rotation, and auto-retry.
        Raises requests.HTTPError for 4xx/5xx responses.
        """
        self._polite_delay()
        self._rotate_headers()

        logger.debug("GET %s", url)
        response = self._session.get(
            url,
            params=params,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
        )
        self._last_request_time = time.monotonic()
        response.raise_for_status()
        return response

    # ── Context manager ───────────────────────────────────────────────────

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self) -> None:
        self._session.close()
