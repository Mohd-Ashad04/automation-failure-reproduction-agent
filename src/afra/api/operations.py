"""Minimal health probes and allowlisted operational logging."""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from afra.db.rate_limits import DatabaseRateLimitStore

router = APIRouter()


class SafeJSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Never format arbitrary message arguments, exception text or stack traces.
        value: dict[str, object] = {
            "time": datetime.now(UTC).isoformat(),
            "level": logging.getLevelName(record.levelno),
            "event": record.msg
            if isinstance(record.msg, str)
            and record.msg
            in {"request", "startup", "shutdown", "request_failed", "rate_limit_store_unavailable"}
            else "service_event",
        }
        request_id = getattr(record, "request_id", None)
        if (
            isinstance(request_id, str)
            and len(request_id) == 32
            and all(char in "0123456789abcdef" for char in request_id)
        ):
            value["request_id"] = request_id
        for key in ("status", "duration_ms"):
            item = getattr(record, key, None)
            if type(item) is int:
                value[key] = item
        return json.dumps(value)


def configure_logging() -> None:
    logging.raiseExceptions = False
    handler = logging.StreamHandler()
    handler.setFormatter(SafeJSONFormatter())
    logging.basicConfig(handlers=[handler], level=logging.INFO, force=True)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True


class RequestLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid4().hex  # Do not trust client-provided log identifiers.
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.monotonic()
        status = 500

        async def observed(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-request-id", request_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ]
            await send(message)

        try:
            await self.app(scope, receive, observed)
        finally:
            logging.getLogger("afra.operations").info(
                "request",
                extra={
                    "request_id": request_id,
                    "status": status,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                },
            )


async def probe(engine: AsyncEngine, role: str | None = None) -> None:
    async with engine.connect() as connection:
        if role:
            safe = await connection.scalar(
                text("""
                SELECT session_user=:role AND current_user=session_user
                  AND NOT (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication)
                  AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid)
                FROM pg_roles r WHERE rolname=current_user
            """),
                {"role": role},
            )
            if not safe:
                raise RuntimeError("Unsafe database role")
        else:
            await connection.execute(text("SELECT 1"))


async def readiness(request: Request) -> bool:
    app = request.app
    data: AsyncEngine = app.state.data_engine
    authority: AsyncEngine | None = app.state.auth_engine
    store = app.state.rate_limiter.store
    try:
        async with asyncio.timeout(3):
            await probe(data, "afra_runtime" if data.dialect.name == "postgresql" else None)
            if data.dialect.name == "postgresql":
                if authority is None or not isinstance(store, DatabaseRateLimitStore):
                    return False
                await probe(authority, "afra_auth")
                await probe(store.engine, "afra_limiter")
                async with data.connect() as c:
                    await c.execute(text("SELECT id FROM investigations LIMIT 0"))
                    for privilege in ("SELECT", "INSERT", "UPDATE"):
                        if not await c.scalar(text("SELECT has_table_privilege(current_user,'public.investigations',:privilege)"), {"privilege": privilege}):
                            return False
                    if not await c.scalar(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid='public.investigations'::regclass")):
                        return False
                # Harmless reads detect missing migrations and table permissions.
                async with authority.connect() as c:
                    await c.execute(text("SELECT id FROM users LIMIT 0"))
                    if not await c.scalar(
                        text(
                            "SELECT has_function_privilege(current_user,"
                            "'afra_security.issue_proof(uuid,uuid,integer,text)','EXECUTE')"
                        )
                    ):
                        return False
                    for table in ("users", "organizations", "organization_memberships"):
                        for privilege in ("SELECT", "INSERT"):
                            if not await c.scalar(
                                text("SELECT has_table_privilege(current_user,:table,:privilege)"),
                                {"table": table, "privilege": privilege},
                            ):
                                return False
                async with store.engine.connect() as c:
                    await c.execute(text("SELECT bucket FROM afra_limits.rate_limits LIMIT 0"))
                    for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                        if not await c.scalar(
                            text(
                                "SELECT has_table_privilege(current_user,"
                                "'afra_limits.rate_limits',:privilege)"
                            ),
                            {"privilege": privilege},
                        ):
                            return False
            return True
    except Exception:  # noqa: BLE001 - native driver connection failures must also return generic 503.
        return False


@router.get("/health")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request) -> JSONResponse:
    available = await readiness(request)
    return JSONResponse(
        {"status": "ready" if available else "unavailable"}, status_code=200 if available else 503
    )
