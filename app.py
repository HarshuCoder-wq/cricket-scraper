"""
app.py - Flask application factory.

Run development server:
    python app.py

Production (gunicorn):
    gunicorn -w 4 "app:create_app()" -b 0.0.0.0:5000
"""

import logging
from flask import Flask
from config import LOG_LEVEL, LOG_FORMAT


def create_app() -> Flask:
    # ── Logging ───────────────────────────────────────────────────────────
    logging.basicConfig(level=getattr(logging, LOG_LEVEL), format=LOG_FORMAT)

    app = Flask(__name__)

    # ── Register blueprints ───────────────────────────────────────────────
    from api.routes import bp
    app.register_blueprint(bp)

    # ── Root redirect ─────────────────────────────────────────────────────
    @app.get("/")
    def index():
        return {
            "service": "Cricket Scraper API",
            "docs": "/api/health",
            "endpoints": [
                "/api/health",
                "/api/schedule",
                "/api/schedule/refresh  [POST]",
                "/api/matches",
                "/api/matches/<id>",
                "/api/matches/<id>/live",
                "/api/matches/<id>/scorecard",
                "/api/matches/<id>/trigger  [POST]",
                "/api/store/summary",
            ],
        }

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True, host="0.0.0.0", port=5000)
