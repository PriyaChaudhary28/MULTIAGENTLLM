"""
api/main.py
FastAPI application entry point.

Lifecycle:
  startup  → load FAISS index, connect Redis, start Prometheus metrics server
  shutdown → save FAISS index

Middleware:
  - CORS (all origins allowed; restrict in production)
  - Request logging (method, path, status, latency)
  - Global exception handler (returns JSON errors, never leaks tracebacks)
"""

import logging
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from api.routes import router
from config.config import get_settings
from memory.faiss_memory import load_index, save_index
from monitoring.metrics import start_metrics_server

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan (replaces on_event deprecated in FastAPI 0.93+)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan — runs startup tasks, then cleanup on shutdown."""
    settings = get_settings()
    logger.info("Starting Multi-Agent LLM Orchestration System...")

    # Load long-term memory
    try:
        load_index()
        logger.info("FAISS index loaded.")
    except Exception as exc:
        logger.warning("FAISS index load failed (will create on first write): %s", exc)

    # Start Prometheus metrics HTTP server
    try:
        start_metrics_server()
        logger.info("Prometheus metrics server started on port %d.", settings.metrics_port)
    except Exception as exc:
        logger.warning("Prometheus metrics server failed to start: %s", exc)

    # Configure LangSmith tracing if enabled
    if settings.langchain_tracing_enabled:
        import os
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_API_KEY"] = settings.langchain_api_key or ""
        os.environ["LANGCHAIN_PROJECT"] = settings.langchain_project
        logger.info("LangSmith tracing enabled (project: %s).", settings.langchain_project)

    logger.info("Application ready on %s:%d", settings.api_host, settings.api_port)
    yield

    # Shutdown: persist FAISS index
    logger.info("Shutting down — saving FAISS index...")
    try:
        save_index()
        logger.info("FAISS index saved.")
    except Exception as exc:
        logger.error("Failed to save FAISS index on shutdown: %s", exc)


# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------


def create_app() -> FastAPI:
    settings = get_settings()

    application = FastAPI(
        title="Multi-Agent LLM Orchestration System",
        description=(
            "A pipeline of 4 AI agents (Planner → Researcher → Coder → Reviewer) "
            "with Redis short-term memory, FAISS long-term memory, "
            "Prometheus monitoring, and WebSocket streaming."
        ),
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS — restrict origins in production
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Request logging middleware
    @application.middleware("http")
    async def log_requests(request: Request, call_next):  # type: ignore[no-untyped-def]
        start = time.perf_counter()
        response: Response = await call_next(request)
        elapsed = time.perf_counter() - start
        logger.info(
            "%s %s → %d (%.3fs)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed,
        )
        return response

    # Global exception handler — never leak internal stack traces to clients
    @application.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception on %s: %s", request.url.path, exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred."},
        )

    # Include API routes
    application.include_router(router)

    return application


app = create_app()


# ---------------------------------------------------------------------------
# Entry point (used when running directly, not via Docker CMD)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    settings = get_settings()
    uvicorn.run(
        "api.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
        log_level="info",
    )
