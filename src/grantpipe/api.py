"""Read-only FastAPI service for GrantPipe (SHOULD tier)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from grantpipe.report import build_quality_report
from grantpipe.storage import GrantStorage

DEFAULT_CORS_ORIGIN = "http://localhost:5173"


def create_app(db_path: str | Path | None = None) -> FastAPI:
    resolved_db = Path(db_path or os.getenv("GRANTPIPE_DB_PATH", "data/grants.db"))
    app = FastAPI(title="GrantPipe Read-Only API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[DEFAULT_CORS_ORIGIN],
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": "offline-fixtures"}

    @app.get("/api/grants")
    def get_grants(
        source: str | None = None,
        region: str | None = None,
        currency: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        with GrantStorage(resolved_db) as storage:
            items = storage.list_grants(
                source=source,
                region=region,
                currency=currency,
                limit=limit,
                offset=offset,
            )
        return {"count": len(items), "limit": limit, "offset": offset, "items": items}

    @app.get("/api/quality")
    def get_quality() -> dict[str, Any]:
        with GrantStorage(resolved_db) as storage:
            return build_quality_report(storage)

    @app.get("/api/runs")
    def get_runs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        with GrantStorage(resolved_db) as storage:
            runs = storage.list_runs(limit=limit)
        return {"count": len(runs), "items": runs}

    return app


app = create_app()
