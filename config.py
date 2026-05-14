"""
config.py - Central configuration for the Cricket Scraper system.
All env vars, constants, and Celery beat schedule live here.
"""

import os
from dotenv import load_dotenv
from celery.schedules import crontab

load_dotenv()

# ─────────────────────────────────────────────
# Base URLs
# ─────────────────────────────────────────────
BASE_URL = "https://crex.live"
SCHEDULE_URL = f"{BASE_URL}/fixtures/match-list"
MATCH_DETAIL_URL = f"{BASE_URL}/scorecard"   # + /<match-slug>

# ─────────────────────────────────────────────
# Redis / Celery
# ─────────────────────────────────────────────
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

CELERY_CONFIG = {
    "broker_url": REDIS_URL,
    "result_backend": REDIS_URL,
    "task_serializer": "json",
    "result_serializer": "json",
    "accept_content": ["json"],
    "timezone": "Asia/Kolkata",
    "enable_utc": True,
    # Prevent duplicate tasks piling up
    "task_acks_late": True,
    "worker_prefetch_multiplier": 1,
    # Beat schedule - periodic tasks
    "beat_schedule": {
        # Poll match schedule every 5 minutes
        "poll-schedule-every-5-min": {
            "task": "tasks.schedule_task.poll_schedule",
            "schedule": float(os.getenv("SCRAPE_INTERVAL_MINUTES", 5)) * 60,
        },
    },
}

# ─────────────────────────────────────────────
# HTTP / Scraping
# ─────────────────────────────────────────────
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", 15))
MAX_RETRIES = int(os.getenv("MAX_RETRIES", 3))
RETRY_BACKOFF = 2          # seconds between retries (exponential)

# Rotate these headers to reduce bot-detection
DEFAULT_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "DNT": "1",
}

# ─────────────────────────────────────────────
# Live scraping
# ─────────────────────────────────────────────
LIVE_SCRAPE_INTERVAL = int(os.getenv("LIVE_SCRAPE_INTERVAL_SECONDS", 30))
MATCH_START_BUFFER_SECONDS = 120   # trigger live scrape 2 min before start

# ─────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
