# 🏏 Real-time Cricket Data Scraping System

A production-ready scraping system for CREX cricket data, built with **Python + Flask + Celery**.

---

## Architecture

```
cricket_scraper/
├── app.py               # Flask app factory
├── celery_app.py        # Celery app factory
├── config.py            # All configuration & env vars
├── requirements.txt
├── .env.example
│
├── scraper/
│   ├── base.py          # Shared HTTP client (retry, UA rotation, rate-limit)
│   ├── schedule.py      # CREX schedule/fixture list scraper
│   └── match.py         # Match detail scraper (info/squads/live/scorecard)
│
├── models/
│   └── data_store.py    # Thread-safe in-memory store (singleton)
│
├── tasks/
│   ├── schedule_task.py # Celery Beat task: polls schedule every N minutes
│   └── match_tasks.py   # Per-match tasks: static scrape + live polling loop
│
└── api/
    └── routes.py        # Flask REST API endpoints
```

---

## How It Works

```
Celery Beat (every 5 min)
    └─► poll_schedule task
            ├─► ScheduleScraper → fetch CREX fixture list
            ├─► DataStore.update_schedule()
            └─► For each match:
                    ├─► scrape_match_static (info + squads) — queued once
                    └─► scrape_match_live — ETA = match start time
                                └─► runs every 30s, re-queues itself
                                └─► stops when match status = completed
```

---

## Prerequisites

- Python 3.10+
- Redis (broker + result backend)

```bash
# macOS
brew install redis && brew services start redis

# Ubuntu
sudo apt install redis-server && sudo service redis start
```

---

## Setup

```bash
git clone <repo>
cd cricket_scraper

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

pip install -r requirements.txt

cp .env.example .env            # edit as needed
```

---

## Running

Open **four terminals**:

```bash
# 1. Flask API
python app.py

# 2. Celery Worker (processes tasks)
celery -A celery_app.celery worker --loglevel=info --concurrency=4

# 3. Celery Beat (fires schedule poll every 5 min)
celery -A celery_app.celery beat --loglevel=info

# 4. Flower (optional task monitoring UI at http://localhost:5555)
celery -A celery_app.celery flower
```

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Service liveness + store stats |
| GET | `/api/schedule` | All scheduled matches |
| GET | `/api/schedule?status=live` | Filter by status |
| POST | `/api/schedule/refresh` | Manually trigger schedule poll |
| GET | `/api/matches` | All scraped match records |
| GET | `/api/matches/<id>` | Single match (all tabs) |
| GET | `/api/matches/<id>/live` | Live tab data only |
| GET | `/api/matches/<id>/scorecard` | Scorecard tab only |
| POST | `/api/matches/<id>/trigger` | Manually trigger match scrape |
| GET | `/api/store/summary` | Store statistics |

### Trigger scrape manually

```bash
curl -X POST http://localhost:5000/api/matches/ind-vs-aus-1st-test/trigger \
  -H "Content-Type: application/json" \
  -d '{"detail_url": "https://crex.live/scorecard/...", "mode": "all"}'
```

---

## Configuration (`.env`)

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_URL` | `redis://localhost:6379/0` | Redis connection |
| `SCRAPE_INTERVAL_MINUTES` | `5` | Schedule poll frequency |
| `LIVE_SCRAPE_INTERVAL_SECONDS` | `30` | Live data refresh rate |
| `REQUEST_TIMEOUT` | `15` | HTTP request timeout |
| `MAX_RETRIES` | `3` | Retry attempts on failure |
| `LOG_LEVEL` | `INFO` | Logging verbosity |

---

## Design Decisions

### Why requests + BeautifulSoup over Selenium?
CREX serves most data in the initial HTML payload. `requests` is ~10x faster and uses far less memory than a headless browser. Selenium/Playwright is added as a fallback only if JS rendering is required.

### Why task re-queuing instead of `while True` in live scrape?
A blocking loop ties up a Celery worker indefinitely. Re-queuing with `countdown` keeps workers free between ticks, allows graceful shutdown, and enables Flower monitoring of each iteration.

### Why in-memory store instead of a database?
For the assignment scope, a thread-safe singleton avoids infrastructure overhead. Replacing `DataStore` with a Redis-backed or SQL store is a one-file change — the rest of the codebase is unaffected.

### How to further optimize?
- Replace in-memory store with Redis for multi-worker support
- Use CREX's internal API endpoints (if available) instead of HTML scraping
- Add response caching with ETags to skip unchanged pages
- Use async HTTP (httpx + asyncio) for parallel tab scraping

---

## Edge Cases Handled

- **Markup changes** — multiple CSS selector fallbacks per field
- **Missing/malformed dates** — graceful `None` with warning log
- **Task duplication** — idempotent `task_id` prevents re-queuing live tasks
- **Worker crashes** — `acks_late=True` + retry logic re-runs failed tasks
- **Match never starts** — ETA tasks expire naturally; no zombie workers
- **Completed matches** — live loop detects completion via 3 independent signals
- **Rate limiting** — randomised delay between requests + User-Agent rotation
