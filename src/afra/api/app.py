"""FastAPI application factory and common error contract."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from afra.ai.providers import configured_provider
from afra.api.abuse import build_limiter
from afra.api.limits import RequestLimit
from afra.api.operations import RequestLog, readiness
from afra.api.operations import router as operations_router
from afra.api.routes import auth, investigations, projects
from afra.db.models import Base
from afra.db.rate_limits import RateLimitStore, sqlite_metadata
from afra.db.session import auth_engine as default_auth_engine
from afra.db.session import engine as default_engine
from afra.deployment import DeploymentSettings


def create_app(db_engine: AsyncEngine = default_engine, *, create_schema: bool = False, rate_store: RateLimitStore | None = None) -> FastAPI:
    """Create an app; production schema changes are managed by Alembic."""
    deployment = DeploymentSettings.from_environment()
    if deployment.private and create_schema:
        raise ValueError("Private schema changes require separate migrations")
    limiter, limiter_engine = build_limiter(db_engine, rate_store)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if create_schema:
            async with db_engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                if db_engine.dialect.name == "sqlite":
                    await connection.run_sync(sqlite_metadata.create_all)
        try:
            if deployment.private and not await readiness(Request({"type": "http", "app": application})):
                raise RuntimeError("Private deployment readiness failed")
            logging.getLogger("afra.operations").info("startup")
            yield
        finally:
            logging.getLogger("afra.operations").info("shutdown")
            if limiter_engine is not None:
                await limiter_engine.dispose()
            if deployment.private and db_engine is default_engine:
                await db_engine.dispose()
                if default_auth_engine is not None:
                    await default_auth_engine.dispose()

    app = FastAPI(title="AFRA API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if deployment.private else "/docs",
                  redoc_url=None if deployment.private else "/redoc",
                  openapi_url=None if deployment.private else "/openapi.json")
    app.state.rate_limiter = limiter
    app.state.investigation_provider = configured_provider()
    app.state.data_engine = db_engine
    app.state.auth_engine = default_auth_engine
    app.add_middleware(RequestLimit, maximum=int(os.getenv("AFRA_MAX_REQUEST_BYTES", str(11 * 1024 * 1024))))
    app.include_router(projects.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(investigations.router, prefix="/api/v1")
    app.include_router(operations_router, prefix="/api/v1")
    if deployment.private:
        app.add_middleware(CORSMiddleware, allow_origins=list(deployment.origins),
                           allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type", "X-Organization-ID"],
                           expose_headers=["X-Request-ID", "Retry-After"], allow_credentials=False)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(deployment.hosts),
                           www_redirect=False)
    app.add_middleware(RequestLog)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        # Do not put uploaded evidence or exception messages into logs/responses.
        import logging

        logging.getLogger("afra.api").error("request_failed", extra={"error_type": type(exc).__name__})
        return JSONResponse(
            status_code=500,
            headers={"X-Request-ID": getattr(request.state, "request_id", "unavailable")},
            content={"detail": "An internal error occurred", "code": "INTERNAL_ERROR", "status": 500},
        )

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        code = "HTTP_ERROR"
        detail = exc.detail
        if isinstance(detail, dict):
            code = str(detail.get("code", code))
            message = str(detail.get("detail", "Request failed"))
        else:
            message = str(detail)
        return JSONResponse(status_code=exc.status_code, content={"detail": message, "code": code, "status": exc.status_code}, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "Request validation failed", "code": "VALIDATION_ERROR", "status": 422})

    return app


app = create_app()
