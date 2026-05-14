"""
scraper/schedule.py - Scrapes the CREX fixtures / schedule page.

Returns a list of MatchScheduleEntry dicts:
  {
    match_id      : str   - unique slug used in detail URLs
    title         : str   - e.g. "India vs Australia, 1st Test"
    series        : str
    venue         : str
    start_time_utc: str   - ISO-8601
    status        : "upcoming" | "live" | "completed"
    detail_url    : str   - full URL to match detail page
  }
"""

import logging
import re
from datetime import datetime, timezone
from typing import List, Dict, Optional
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from .base import BaseScraper
from config import SCHEDULE_URL, BASE_URL

logger = logging.getLogger(__name__)


class ScheduleScraper(BaseScraper):

    def scrape(self) -> List[Dict]:
        """
        Main entry point.  Returns list of schedule entries.
        Falls back to an empty list on unrecoverable errors so the
        Celery beat task never crashes the worker.
        """
        try:
            response = self.get(SCHEDULE_URL)
            return self._parse(response.text)
        except Exception as exc:
            logger.error("ScheduleScraper failed: %s", exc, exc_info=True)
            return []

    # ── Parsing ───────────────────────────────────────────────────────────

    def _parse(self, html: str) -> List[Dict]:
        soup = BeautifulSoup(html, "lxml")
        entries: List[Dict] = []

        # CREX renders match cards in a list; selectors may need tuning
        # if CREX updates their markup.
        match_cards = (
            soup.select("div.match-card")          # primary selector
            or soup.select("div[class*='match']")  # fallback: any match div
            or soup.select("li[class*='match']")
        )

        if not match_cards:
            logger.warning(
                "No match cards found — CREX markup may have changed. "
                "HTML snippet: %s", html[:500]
            )
            return entries

        for card in match_cards:
            entry = self._parse_card(card)
            if entry:
                entries.append(entry)

        logger.info("Parsed %d schedule entries.", len(entries))
        return entries

    def _parse_card(self, card) -> Optional[Dict]:
        try:
            # ── Title / teams ───────────────────────────────────────
            title_el = (
                card.select_one(".match-title")
                or card.select_one("[class*='title']")
                or card.select_one("h3")
                or card.select_one("h2")
            )
            title = title_el.get_text(strip=True) if title_el else "Unknown Match"

            # ── Series ──────────────────────────────────────────────
            series_el = (
                card.select_one(".series-name")
                or card.select_one("[class*='series']")
            )
            series = series_el.get_text(strip=True) if series_el else ""

            # ── Venue ───────────────────────────────────────────────
            venue_el = (
                card.select_one(".venue")
                or card.select_one("[class*='venue']")
                or card.select_one("[class*='ground']")
            )
            venue = venue_el.get_text(strip=True) if venue_el else ""

            # ── Date/time ───────────────────────────────────────────
            time_el = (
                card.select_one("time")
                or card.select_one("[class*='date']")
                or card.select_one("[class*='time']")
            )
            start_time_utc = self._parse_datetime(time_el)

            # ── Status ──────────────────────────────────────────────
            status = self._derive_status(card, start_time_utc)

            # ── Detail URL / match ID ────────────────────────────────
            anchor = card.select_one("a[href]") or card.find_parent("a")
            href = anchor["href"] if anchor else ""
            detail_url = href if href.startswith("http") else f"{BASE_URL}{href}"
            match_id = self._slug_from_url(href) or self._slug_from_title(title)

            return {
                "match_id": match_id,
                "title": title,
                "series": series,
                "venue": venue,
                "start_time_utc": start_time_utc,
                "status": status,
                "detail_url": detail_url,
            }

        except Exception as exc:
            logger.warning("Skipping malformed match card: %s", exc)
            return None

    # ── Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _parse_datetime(el) -> Optional[str]:
        if el is None:
            return None
        # Prefer machine-readable datetime attribute
        raw = el.get("datetime") or el.get("data-utc") or el.get_text(strip=True)
        try:
            dt = dateparser.parse(raw)
            if dt and dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.isoformat() if dt else None
        except Exception:
            return None

    @staticmethod
    def _derive_status(card, start_time_utc: Optional[str]) -> str:
        text = card.get_text(" ", strip=True).lower()
        if any(k in text for k in ("live", "innings", "over")):
            return "live"
        if any(k in text for k in ("result", "won", "lost", "draw", "abandoned")):
            return "completed"
        # Fallback: compare start time to now
        if start_time_utc:
            try:
                start = dateparser.parse(start_time_utc)
                if start and start < datetime.now(timezone.utc):
                    return "completed"
            except Exception:
                pass
        return "upcoming"

    @staticmethod
    def _slug_from_url(href: str) -> Optional[str]:
        # Expect something like /scorecard/ind-vs-aus-1st-test/12345
        parts = [p for p in href.rstrip("/").split("/") if p]
        return parts[-1] if parts else None

    @staticmethod
    def _slug_from_title(title: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        return slug[:80]   # cap length
