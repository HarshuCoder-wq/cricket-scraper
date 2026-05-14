"""
api/routes.py - Flask REST API endpoints.

Endpoints:
  GET  /api/health                    – liveness check
  GET  /api/schedule                  – full schedule list
  GET  /api/matches                   – all scraped match records
  GET  /api/matches/<match_id>        – single match (all sections)
  GET  /api/matches/<match_id>/live   – live section only
  GET  /api/matches/<match_id>/scorecard  – scorecard section only
  POST /api/matches/<match_id>/trigger    – manually kick off scrape
  GET  /api/store/summary             – data store stats
"""

import logging
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request, abort

from models.data_store import store
from tasks.match_tasks import scrape_match_static, scrape_match_live
from tasks.schedule_task import poll_schedule

logger = logging.getLogger(__name__)
bp = Blueprint("api", __name__, url_prefix="/api")


# ── Health ─────────────────────────────────────────────────────────────────


@bp.get("/health")
def health():
    return jsonify({
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "store": store.summary(),
    })


# ── Schedule ───────────────────────────────────────────────────────────────


@bp.get("/schedule")
def get_schedule():
    status_filter = request.args.get("status")   # ?status=live
    entries = store.get_schedule()
    if status_filter:
        entries = [e for e in entries if e.get("status") == status_filter]
    return jsonify({"count": len(entries), "data": entries})


@bp.post("/schedule/refresh")
def refresh_schedule():
    """Manually trigger a schedule poll outside of the beat schedule."""
    task = poll_schedule.delay()
    return jsonify({"task_id": task.id, "status": "queued"}), 202


# ── Matches ────────────────────────────────────────────────────────────────


@bp.get("/matches")
def get_all_matches():
    return jsonify({
        "count": len(store.get_all_matches()),
        "data": store.get_all_matches(),
    })


@bp.get("/matches/<match_id>")
def get_match(match_id: str):
    record = store.get_match(match_id)
    if not record:
        abort(404, description=f"Match '{match_id}' not found in store.")
    return jsonify(record)


@bp.get("/matches/<match_id>/live")
def get_match_live(match_id: str):
    record = store.get_match(match_id)
    if not record:
        abort(404, description=f"Match '{match_id}' not found.")
    return jsonify({
        "match_id": match_id,
        "live": record.get("live", {}),
        "last_updated": record.get("last_updated", {}).get("live"),
    })


@bp.get("/matches/<match_id>/scorecard")
def get_match_scorecard(match_id: str):
    record = store.get_match(match_id)
    if not record:
        abort(404, description=f"Match '{match_id}' not found.")
    return jsonify({
        "match_id": match_id,
        "scorecard": record.get("scorecard", {}),
        "last_updated": record.get("last_updated", {}).get("scorecard"),
    })


# ── Manual triggers ────────────────────────────────────────────────────────


@bp.post("/matches/<match_id>/trigger")
def trigger_match_scrape(match_id: str):
    """
    Manually kick off scraping for a match.
    Expects JSON body: { "detail_url": "...", "mode": "static|live|all" }
    """
    body = request.get_json(silent=True) or {}
    detail_url = body.get("detail_url")
    mode = body.get("mode", "all")

    if not detail_url:
        # Try to find detail_url from schedule store
        for entry in store.get_schedule():
            if entry.get("match_id") == match_id:
                detail_url = entry.get("detail_url")
                break

    if not detail_url:
        abort(400, description="'detail_url' is required and could not be inferred.")

    tasks_queued = []
    if mode in ("static", "all"):
        t = scrape_match_static.delay(match_id, detail_url)
        tasks_queued.append({"type": "static", "task_id": t.id})

    if mode in ("live", "all"):
        t = scrape_match_live.delay(match_id, detail_url)
        tasks_queued.append({"type": "live", "task_id": t.id})

    return jsonify({"match_id": match_id, "queued": tasks_queued}), 202


# ── Store stats ────────────────────────────────────────────────────────────


@bp.get("/store/summary")
def store_summary():
    return jsonify(store.summary())


# ── Error handlers ─────────────────────────────────────────────────────────


@bp.errorhandler(404)
def not_found(err):
    return jsonify({"error": "Not found", "detail": str(err)}), 404


@bp.errorhandler(400)
def bad_request(err):
    return jsonify({"error": "Bad request", "detail": str(err)}), 400
