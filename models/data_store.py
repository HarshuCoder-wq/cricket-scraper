"""
models/data_store.py - Thread-safe in-memory data store.

Acts as the single source of truth for all scraped data.
Redis can replace this in production for multi-worker setups.
"""

import threading
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class DataStore:
    """
    Central in-memory store protected by a re-entrant lock.
    Structure:
        _matches : { match_id -> MatchRecord }
        _schedule: List[ScheduleEntry]
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._schedule: List[Dict] = []
        self._matches: Dict[str, Dict] = {}
        self._last_schedule_fetch: Optional[datetime] = None

    # ── Schedule ──────────────────────────────────────────────────────────

    def update_schedule(self, entries: List[Dict]) -> None:
        """Replace the entire schedule with freshly scraped data."""
        with self._lock:
            self._schedule = entries
            self._last_schedule_fetch = datetime.utcnow()
            logger.info("Schedule updated — %d matches stored.", len(entries))

    def get_schedule(self) -> List[Dict]:
        with self._lock:
            return list(self._schedule)

    def get_last_schedule_fetch(self) -> Optional[datetime]:
        with self._lock:
            return self._last_schedule_fetch

    # ── Individual match data ─────────────────────────────────────────────

    def upsert_match(self, match_id: str, section: str, data: Any) -> None:
        """
        Merge scraped section data into a match record.
        section: 'info' | 'squads' | 'live' | 'scorecard'
        """
        with self._lock:
            record = self._matches.setdefault(match_id, {
                "match_id": match_id,
                "info": {},
                "squads": {},
                "live": {},
                "scorecard": {},
                "last_updated": {},
            })
            record[section] = data
            record["last_updated"][section] = datetime.utcnow().isoformat()
            logger.debug("Match %s | section '%s' updated.", match_id, section)

    def get_match(self, match_id: str) -> Optional[Dict]:
        with self._lock:
            return self._matches.get(match_id)

    def get_all_matches(self) -> Dict[str, Dict]:
        with self._lock:
            return dict(self._matches)

    def match_exists(self, match_id: str) -> bool:
        with self._lock:
            return match_id in self._matches

    # ── Helpers ───────────────────────────────────────────────────────────

    def get_live_match_ids(self) -> List[str]:
        """Return IDs of matches currently marked as live."""
        with self._lock:
            return [
                mid for mid, rec in self._matches.items()
                if rec.get("info", {}).get("status") == "live"
            ]

    def summary(self) -> Dict:
        with self._lock:
            return {
                "total_matches": len(self._matches),
                "schedule_entries": len(self._schedule),
                "last_schedule_fetch": (
                    self._last_schedule_fetch.isoformat()
                    if self._last_schedule_fetch else None
                ),
                "live_matches": len(self.get_live_match_ids()),
            }


# Singleton — imported everywhere
store = DataStore()
