"""FastAPI application entry point for Nexus (Phase 1 local workspace)."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.auth_middleware import AuthMiddleware
from app.api.routers import (
    conversations,
    definitions,
    evaluations,
    mcp,
    memory,
    runs,
    schedules,
    security,
    system,
    webhooks,
    ws,
)
from app.core.errors import install_error_handlers
from app.core.utils import utcnow
from app.platform import Platform, set_platform
from app.services import bootstrap_services

logger = logging.getLogger("nexus")
_project_root = Path(__file__).resolve().parents[2]


def create_app(
    *,
    platform: Platform | None = None,
    seeded: bool = True,
    start_scheduler: bool = True,
) -> FastAPI:
    """Build an application with a fresh (or supplied) Platform instance."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        current = platform or Platform()
        app.state.platform = current
        set_platform(current)
        logging.basicConfig(
            level=str(current.config.get("app.log_level", "INFO")).upper(),
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        bootstrap_services(current, seed=seeded)
        queue_enabled = current.queue is not None
        if not queue_enabled:
            try:
                recovered = await current.run_manager.recover_after_restart()
                if any(recovered.values()):
                    logger.info("Restart recovery: %s", recovered)
            except Exception:  # noqa: BLE001 - a recovery bug must not take down the API
                logger.exception("Run recovery after restart failed")
        else:
            # With the durable queue enabled, an interrupted run is repaired by
            # the worker that re-claims its lease-expired job.  Recovering every
            # active run here would steal work from other live workers.
            if current.queue_worker is not None and current.config.get("runtime.queue.embedded_worker", True):
                try:
                    await current.queue_worker.start()
                except Exception:  # noqa: BLE001
                    logger.exception("Embedded queue worker failed to start; the API will keep running")
        current.started_at = utcnow().isoformat()
        if start_scheduler and current.scheduler is not None:
            try:
                if current.config.get("scheduler.enabled", True):
                    await current.scheduler.start()
            except Exception as exc:  # noqa: BLE001
                logger.exception("Scheduler failed to start; the API will keep running")
                try:
                    current.scheduler.last_error = str(exc)
                except Exception:  # noqa: BLE001
                    pass
        try:
            yield
        finally:
            try:
                await current.shutdown()
            finally:
                if app.state.platform is current:
                    set_platform(None)

    app = FastAPI(
        title="Crewvane — Virtual Team OS",
        description="Local-first AI virtual team platform. Plan a team, run it, inspect every step.",
        version="0.1.0",
        lifespan=lifespan,
    )
    install_error_handlers(app)

    probe = platform or Platform()
    origins = list(probe.config.get("app.cors_origins", ["http://127.0.0.1:5173", "http://localhost:5173"]))
    prefix = str(probe.config.get("app.api_prefix", "/api/v1")).rstrip("/")
    # The bearer middleware is added first so that the later CORS layer wraps
    # it.  That keeps CORS headers on 401/403 responses browsers must read.
    app.add_middleware(AuthMiddleware, prefix=prefix)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    for module in (system, definitions, runs, conversations, schedules, webhooks, mcp, memory, evaluations, ws):
        app.include_router(module.router, prefix=prefix)
    app.include_router(security.auth_router, prefix=prefix)
    app.include_router(security.router, prefix=prefix)

    @app.get("/api", include_in_schema=False)
    def api_info() -> dict[str, str]:
        return {"name": "Crewvane API", "docs": "/docs", "api_prefix": prefix}

    # Optional single-origin serving of the production frontend build. During
    # development Vite serves the UI on :5173 and proxies /api + /ws here.
    dist = _project_root / "frontend" / "dist"
    assets = dist / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str, request: Request) -> Any:
        if full_path.startswith("api/") or full_path == "api" or full_path.startswith("ws/") or full_path == "ws":
            raise HTTPException(status_code=404, detail="Not found")
        index = dist / "index.html"
        if index.is_file():
            candidate = (dist / full_path).resolve()
            try:
                candidate.relative_to(dist.resolve())
                if full_path and candidate.is_file():
                    return FileResponse(candidate)
            except ValueError:
                pass
            return FileResponse(index)
        return {
            "name": "Crewvane — Virtual Team OS",
            "api": prefix,
            "docs": "/docs",
            "message": "Frontend build not found. Run `npm run dev` in frontend/ for the development UI.",
        }

    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    host = os.environ.get("AVT_HOST", "127.0.0.1")
    port = int(os.environ.get("AVT_PORT", "8000"))
    uvicorn.run("app.main:app", host=host, port=port, reload=False)
