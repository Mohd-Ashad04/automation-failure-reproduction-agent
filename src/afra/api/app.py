"""FastAPI application factory and common error contract."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncEngine

from afra.api.abuse import build_limiter
from afra.api.limits import RequestLimit
from afra.api.routes import auth, projects
from afra.db.models import Base
from afra.db.rate_limits import RateLimitStore, sqlite_metadata
from afra.db.session import engine as default_engine


def create_app(db_engine: AsyncEngine = default_engine, *, create_schema: bool = False, rate_store: RateLimitStore | None = None) -> FastAPI:
    """Create an app; production schema changes are managed by Alembic."""
    limiter, limiter_engine = build_limiter(db_engine, rate_store)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if create_schema:
            async with db_engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                if db_engine.dialect.name == "sqlite":
                    await connection.run_sync(sqlite_metadata.create_all)
        try:
            yield
        finally:
            if limiter_engine is not None:
                await limiter_engine.dispose()

    app = FastAPI(title="AFRA API", version="0.1.0", lifespan=lifespan)
    app.state.rate_limiter = limiter
    app.add_middleware(RequestLimit, maximum=int(os.getenv("AFRA_MAX_REQUEST_BYTES", str(11 * 1024 * 1024))))
    app.include_router(projects.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")

    @app.exception_handler(Exception)
    async def internal_error(_: Request, exc: Exception) -> JSONResponse:
        # Do not put uploaded evidence or exception messages into logs/responses.
        import logging

        logging.getLogger("afra.api").error("request_failed", extra={"error_type": type(exc).__name__})
        return JSONResponse(
            status_code=500,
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
