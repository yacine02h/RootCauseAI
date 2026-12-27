"""FastAPI entrypoint.

Run locally:  uvicorn app.main:app --reload --port 8000   (from backend/)
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes import router as api_router
from .core.config import get_settings
from .core.events import get_hub
from .services.runner import get_runner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(name)s · %(message)s",
)
logger = logging.getLogger("triagegraph")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    # Build the singleton runner eagerly so the first request is not the slowest.
    app.state.runner = get_runner()
    app.state.hub = get_hub()
    logger.info(
        "%s ready · llm=%s (%s) · github_write=%s · memory=%s · reports=%s",
        settings.app_name,
        "on" if settings.llm_enabled else "off (heuristics)",
        settings.llm_model,
        "on" if settings.github_write_enabled else "off (dry-run)",
        settings.memory_backend,
        settings.reports_dir,
    )
    try:
        yield
    finally:
        await app.state.runner.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.app_name} API",
        version="1.0.0",
        description=(
            "Multi-node LangGraph agent that turns a production stack trace into a reviewed "
            "Root Cause Analysis: it inspects recent GitHub commits, searches incident memory "
            "(RAG), plans a fix, pauses for human approval, then opens an issue."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix=settings.api_prefix)

    @app.get("/", tags=["ops"], include_in_schema=False)
    async def root() -> dict[str, str]:
        return {
            "name": settings.app_name,
            "docs": "/docs",
            "api": settings.api_prefix,
            "health": f"{settings.api_prefix}/health",
        }

    return app


app = create_app()
