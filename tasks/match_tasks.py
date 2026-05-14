"""
tasks/match_tasks.py - Individual match scraping Celery tasks.

Two tasks:
  scrape_match_static  – scrapes Match Info + Squads (runs once, or on demand)
  scrape_match_live    – scrapes Live + Scorecard repeatedly until match ends
"""

import logging
from datetime import datetime, timezone

from celery_app import celery
from scraper.match import MatchScraper
from models.data_store import store
from config import LIVE_SCRAPE_INTERVAL

logger = logging.getLogger(__name__)

# Max iterations for the live loop (safety valve — ~5 hours at 30s interval)
MAX_LIVE_ITERATIONS = 600


@celery.task(
    name="tasks.match_tasks.scrape_match_static",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    acks_late=True,
)
def scrape_match_static(self, match_id: str, detail_url: str):
    """
    Scrape Match Info and Squads tabs.
    Triggered once per match (idempotent via task_id deduplication).
    """
    logger.info("📋  Static scrape started for match %s", match_id)
    try:
        with MatchScraper(detail_url) as scraper:
            info   = scraper.scrape_info()
            squads = scraper.scrape_squads()

        store.upsert_match(match_id, "info",   info)
        store.upsert_match(match_id, "squads", squads)

        logger.info("✅  Static scrape done for match %s", match_id)
        return {"match_id": match_id, "status": "ok", "sections": ["info", "squads"]}

    except Exception as exc:
        logger.error("scrape_match_static failed (%s): %s", match_id, exc, exc_info=True)
        raise self.retry(exc=exc)


@celery.task(
    name="tasks.match_tasks.scrape_match_live",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def scrape_match_live(self, match_id: str, detail_url: str):
    """
    Repeatedly scrapes Live + Scorecard tabs until the match ends.

    Strategy:
      - Runs one iteration, stores data, then re-queues itself with a
        countdown delay.  This is safer than a blocking while-loop
        because the worker stays free between iterations.
    """
    logger.info("🏏  Live scrape tick for match %s", match_id)
    try:
        with MatchScraper(detail_url) as scraper:
            live      = scraper.scrape_live()
            scorecard = scraper.scrape_scorecard()

        store.upsert_match(match_id, "live",      live)
        store.upsert_match(match_id, "scorecard", scorecard)

        match_status = _resolve_status(live, scorecard, match_id)

        if match_status == "completed":
            logger.info("🏁  Match %s completed — stopping live scrape.", match_id)
            # Do one final static scrape to capture final scorecard
            scrape_match_static.apply_async(args=[match_id, detail_url])
            return {"match_id": match_id, "status": "completed"}

        # Re-queue self for next tick
        scrape_match_live.apply_async(
            args=[match_id, detail_url],
            countdown=LIVE_SCRAPE_INTERVAL,
            task_id=f"live-{match_id}",   # same ID → replaces previous pending task
        )
        logger.debug("🔄  Re-queued live scrape for %s in %ds", match_id, LIVE_SCRAPE_INTERVAL)
        return {"match_id": match_id, "status": "live", "next_in": LIVE_SCRAPE_INTERVAL}

    except Exception as exc:
        logger.error("scrape_match_live failed (%s): %s", match_id, exc, exc_info=True)
        raise self.retry(exc=exc)


# ── Helpers ───────────────────────────────────────────────────────────────


def _resolve_status(live: dict, scorecard: dict, match_id: str) -> str:
    """
    Determine whether a match is still in progress or completed.
    Checks multiple signals so we don't stop early due to a parse glitch.
    """
    # Signal 1: info status in store
    stored = store.get_match(match_id)
    if stored:
        info_status = stored.get("info", {}).get("status", "")
        if info_status in ("completed", "result", "finished"):
            return "completed"

    # Signal 2: live data has a result string
    live_text = str(live).lower()
    if any(k in live_text for k in ("won by", "match drawn", "abandoned", "no result")):
        return "completed"

    # Signal 3: scorecard has more than 2 completed innings (T20/ODI = 2, Test = 4)
    innings = scorecard.get("innings", [])
    complete_innings = [
        inn for inn in innings
        if "total" in str(inn.get("total", "")).lower() or inn.get("bowling")
    ]
    # For limited-overs: 2 complete innings = done; for Test we let status flag decide
    if len(complete_innings) >= 2 and "test" not in live_text:
        return "completed"

    return "live"
