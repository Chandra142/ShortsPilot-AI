"""ShortsPilot AI FastAPI application entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.api import admin_routes, assistant_routes, auth_routes, demo_routes, onboarding_routes, plans_routes, workspace_routes
from backend.config import get_backend_settings
from backend.database import SessionLocal, init_schema
from backend.security import redact_text
from backend.seed_demo import seed_demo_workspace


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_backend_settings()
    settings.media_root.mkdir(parents=True, exist_ok=True)
    settings.data_root.mkdir(parents=True, exist_ok=True)
    if not settings.database_url.startswith("postgresql"):
        init_schema()
    db = SessionLocal()
    try:
        if settings.demo_mode_enabled:
            seed_demo_workspace(db)
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_backend_settings()
    app = FastAPI(
        title="ShortsPilot AI API",
        version="2.0.0",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return resp

    @app.exception_handler(Exception)
    async def _safe_exception_handler(_request: Request, exc: Exception):
        # Never expose stack traces or secret values to browser clients
        _ = redact_text(str(exc))
        return JSONResponse(status_code=500, content={"detail": "An unexpected server error occurred. Please retry."})

    @app.get("/api/health")
    def health():
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            return {"status": "ok", "service": "shortspilot-api", "database": "connected"}
        finally:
            db.close()

    app.include_router(auth_routes.router)
    app.include_router(onboarding_routes.router)
    app.include_router(workspace_routes.router)
    app.include_router(demo_routes.router)
    app.include_router(admin_routes.router)
    app.include_router(assistant_routes.router)
    app.include_router(plans_routes.router)
    return app


app = create_app()
