"""
main.py — PolyAlpha Center API v2

Refactored entry point:
  - Supabase singleton via database.get_db()
  - Auth, User, Node Report, Leaderboard, Admin routers
  - CORS, lifespan, global error handler

Start:
  uvicorn main:app --host 0.0.0.0 --port 8000 --reload

Cloudflare Tunnel (separate terminal):
  cloudflared tunnel --hostname api.polyalpha.cn --url http://127.0.0.1:8000
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# Load .env before any module uses os.environ
load_dotenv()

# ─────────────────────────────────────────────
# Logging
# ─────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("center")

# ─────────────────────────────────────────────
# Routers (import after load_dotenv)
# ─────────────────────────────────────────────

from database import get_db  # noqa: E402  (must be after load_dotenv)
from routers import auth, keys, report, leaderboard, admin  # noqa: E402


# ─────────────────────────────────────────────
# Lifespan
# ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Warm up DB connection on startup; log shutdown on exit."""
    try:
        db = get_db()
        logger.info("[Supabase] DB singleton warmed up successfully")
    except Exception as e:
        logger.error(f"[Supabase] DB warm-up failed: {e}")
        # Allow the server to start anyway; individual endpoints will 503

    yield

    logger.info("[Center] Server shutting down")


# ─────────────────────────────────────────────
# Application
# ─────────────────────────────────────────────

app = FastAPI(
    title="PolyAlpha Center API",
    description=(
        "Backend for PolyAlpha: node report ingestion, user auth, "
        "leaderboard, and strategy hub."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

# CORS — allow all origins (Cloudflare WAF can restrict in production)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Include routers ───────────────────────────────────────────────────────────

app.include_router(auth.router)
app.include_router(keys.router)
app.include_router(report.router)
app.include_router(leaderboard.router)
app.include_router(admin.router)


# ─────────────────────────────────────────────
# Health check
# ─────────────────────────────────────────────

@app.get("/health", tags=["System"], summary="健康检查")
def health_check():
    """
    Lightweight health probe for Cloudflare / monitoring.
    Returns 200 with db status even when DB is misconfigured.
    """
    try:
        get_db()
        db_status = "connected"
    except Exception:
        db_status = "error"

    return {
        "status":  "ok" if db_status == "connected" else "degraded",
        "db":      db_status,
        "version": app.version,
    }


# ─────────────────────────────────────────────
# Global exception handler
# ─────────────────────────────────────────────

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(
        f"[uncaught] {request.method} {request.url.path} → "
        f"{type(exc).__name__}: {exc}",
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )
