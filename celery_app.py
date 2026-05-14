import sys, os
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from celery import Celery
from config import CELERY_CONFIG

def create_celery() -> Celery:
    app = Celery("cricket_scraper", include=["tasks.schedule_task", "tasks.match_tasks"])
    app.config_from_object(CELERY_CONFIG)
    return app

celery = create_celery()