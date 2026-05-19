from __future__ import annotations

import json
from typing import List

from flask import Flask, Response, jsonify, request

from .exporters import render_html
from .filters import FilterSpec, apply_filters
from .models import LogEntry
from .summaries import bucket_counts, summarize


def create_app(entries: List[LogEntry]) -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def index() -> str:
        limit = int(request.args.get("limit", "500"))
        return render_html(entries[:limit])

    @app.get("/api/logs")
    def api_logs() -> Response:
        query = request.args.get("q")
        level = request.args.get("level")
        filtered = apply_filters(entries, FilterSpec(query=query.lower() if query else None, levels={level.upper()} if level else None))
        return jsonify([entry.to_dict() for entry in filtered[:1000]])

    @app.get("/api/summary")
    def api_summary() -> Response:
        summary = summarize(entries)
        payload = {
            key: (dict(value) if hasattr(value, "items") else value)
            for key, value in summary.items()
        }
        return jsonify(payload)

    @app.get("/api/buckets")
    def api_buckets() -> Response:
        every = request.args.get("every", "1m")
        return jsonify(bucket_counts(entries, every))

    @app.get("/download.jsonl")
    def download_jsonl() -> Response:
        body = "\n".join(json.dumps(entry.to_dict(), ensure_ascii=False) for entry in entries)
        return Response(body + "\n", mimetype="application/x-ndjson")

    return app

