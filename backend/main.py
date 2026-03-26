"""FastAPI application entry point."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.middleware.cors import CORSMiddleware

from backend.config import get_settings
from backend.database import check_db, init_db
from backend.logging import setup_logging
from backend.sandbox.events import event_queues, websocket_handler
from backend.sandbox.orchestrator import metrics, registry

log = structlog.get_logger()

_start_time: float = 0.0


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown lifecycle."""
    global _start_time
    settings = get_settings()
    setup_logging(settings.log_level)
    await init_db(settings.database_url)
    _start_time = time.time()
    log.info("app_started", port=settings.port, demo_mode=settings.demo_mode, test_mode=settings.test_mode)
    yield
    # Graceful shutdown: cancel active LLM tasks, close WebSocket connections
    cancelled = registry.cancel_all()
    if cancelled:
        log.info("shutdown_cancelled_sessions", count=cancelled)
    ws_closed = event_queues.close_everything()
    if ws_closed:
        log.info("shutdown_closed_ws", count=ws_closed)
    log.info("app_shutdown")


app = FastAPI(
    title="Switchboard",
    version="0.1.0",
    docs_url="/docs",
    lifespan=lifespan,
)

# CORS
_settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request ID middleware
@app.middleware("http")
async def request_id_middleware(request: Request, call_next: object) -> Response:
    """Bind a request_id to structlog context for every request."""
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    response: Response = await call_next(request)  # type: ignore[misc]
    response.headers["X-Request-ID"] = request_id
    return response


# -- Routes ------------------------------------------------------------------

from backend.agents.routes import router as agents_router  # noqa: E402
from backend.endpoints.routes import router as endpoints_router  # noqa: E402
from backend.sandbox.routes import router as sandbox_router  # noqa: E402

app.include_router(endpoints_router, prefix="/api/v1")
app.include_router(agents_router, prefix="/api/v1")
app.include_router(sandbox_router, prefix="/api/v1")


@app.websocket("/api/v1/sandbox/{session_id}/events")
async def sandbox_events(websocket: WebSocket, session_id: str) -> None:
    await websocket_handler(websocket, session_id)


@app.get("/api/v1/health")
async def health() -> dict[str, object]:
    db_ok = await check_db()
    uptime = time.time() - _start_time if _start_time else 0
    return {
        "status": "ok" if db_ok else "degraded",
        "db": "connected" if db_ok else "disconnected",
        "uptime_s": round(uptime, 1),
    }


@app.get("/api/v1/metrics")
async def get_metrics() -> dict[str, Any]:
    return metrics.to_dict()


@app.get("/api/v1/features")
async def get_features() -> dict[str, bool]:
    settings = get_settings()
    return {
        "enable_spontaneous": settings.features.enable_spontaneous,
        "enable_auto_mode": settings.features.enable_auto_mode,
        "enable_council_mode": settings.features.enable_council_mode,
        "enable_teams": settings.features.enable_teams,
    }
