"""
tasks/schedule_task.py - Periodic Celery beat task.

Runs every N minutes (configured in config.py).
  1. Scrapes the CREX schedule page.
  2. Updates the data store.
  3. For every upcoming match whose start time is within the trigger window,
     schedules a one-off match scraping task with an ETA.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict

from celery_app import celery
from scraper.schedule import ScheduleScraper
from models.data_store import store
from config import MATCH_START_BUFFER_SECONDS

logger = logging.getLogger(__name__)


@celery.task(
    name="tasks.schedule_task.poll_schedule",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def poll_schedule(self):
    """
    Entry point called by Celery Beat.
    Scrapes schedule + triggers individual match tasks.
    """
    logger.info("⏰  poll_schedule fired.")
    try:
        with ScheduleScraper() as scraper:
            entries = scraper.scrape()

        if not entries:
            logger.warning("poll_schedule: no entries returned — skipping store update.")
            return {"status": "empty"}

        store.update_schedule(entries)
        triggered = _trigger_upcoming_matches(entries)

        return {
            "status": "ok",
            "entries": len(entries),
            "triggered": triggered,
        }

    except Exception as exc:
        logger.error("poll_schedule crashed: %s", exc, exc_info=True)
        raise self.retry(exc=exc)


# ── Private helpers ────────────────────────────────────────────────────────


def _trigger_upcoming_matches(entries) -> int:
    """
    For each upcoming match, dispatch scrape_match_static immediately
    and schedule scrape_match_live to fire when the match starts.
    """
    # Import here to avoid circular imports at module load
    from tasks.match_tasks import scrape_match_static, scrape_match_live

    now = datetime.now(timezone.utc)
    triggered = 0

    for entry in entries:
        match_id   = entry.get("match_id")
        detail_url = entry.get("detail_url")
        status     = entry.get("status", "upcoming")
        start_raw  = entry.get("start_time_utc")

        if not match_id or not detail_url:
            continue

        # ── Always scrape static tabs (info + squads) once per match ──
        if not store.match_exists(match_id):
            scrape_match_static.apply_async(
                args=[match_id, detail_url],
                task_id=f"static-{match_id}",   # deduplicate
            )
            logger.info("Queued static scrape for match %s", match_id)

        # ── Schedule live scraping at match start time ─────────────────
        if status == "upcoming" and start_raw:
            eta = _compute_eta(start_raw)
            if eta and eta > now:
                scrape_match_live.apply_async(
                    args=[match_id, detail_url],
                    eta=eta,
                    task_id=f"live-{match_id}",   # idempotent
                )
                logger.info(
                    "Live scrape for match %s scheduled at %s (UTC)",
                    match_id, eta.isoformat()
                )
                triggered += 1

        # ── If already live, trigger immediately ─────────────────────
        elif status == "live":
            scrape_match_live.apply_async(
                args=[match_id, detail_url],
                task_id=f"live-{match_id}",
            )
            triggered += 1

    return triggered


def _compute_eta(start_raw: str):
    """Parse start time and subtract buffer so we fire slightly early."""
    try:
        from dateutil import parser as dp
        start = dp.parse(start_raw)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        return start - timedelta(seconds=MATCH_START_BUFFER_SECONDS)
    except Exception as exc:
        logger.warning("Could not parse start time '%s': %s", start_raw, exc)
        return None
