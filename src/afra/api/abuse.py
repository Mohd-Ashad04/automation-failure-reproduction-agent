"""Rate policy, private identifiers, and admission before route body parsing."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Any, Literal

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from afra.db.rate_limits import Bucket, DatabaseRateLimitStore, RateLimitStore

Operation = Literal["register", "login", "ingest_report", "investigate"]
_OPERATIONS: dict[str, Operation] = {
    "register": "register",
    "login": "login",
    "ingest_report": "ingest_report",
    "investigate": "investigate",
    "create_investigation": "investigate",
    "retry_investigation": "investigate",
    "execute_investigation": "investigate",
}


def _positive(value: str, name: str, minimum: int = 1, maximum: int = 1_000_000) -> int:
    try:
        parsed = int(value)
    except ValueError:
        raise ValueError(f"Invalid {name}") from None
    if not minimum <= parsed <= maximum:
        raise ValueError(f"Invalid {name}")
    return parsed


@dataclass(frozen=True)
class RateLimitSettings:
    enabled: bool
    window: int
    cleanup_batch: int
    policies: dict[Operation, tuple[int, ...]]
    unavailable_retry: int

    @classmethod
    def from_environment(cls) -> RateLimitSettings:
        enabled = os.getenv("AFRA_RATE_LIMIT_ENABLED", "true").strip().lower()
        if enabled not in {"true", "false"}:
            raise ValueError("Invalid AFRA_RATE_LIMIT_ENABLED")
        policies: dict[Operation, tuple[int, ...]] = {}
        for operation, suffix, defaults in (
            ("register", "REGISTER", "200,8,4"),
            ("login", "LOGIN", "1200,40,12"),
            ("ingest_report", "UPLOAD", "600,40,30,10"),
            ("investigate", "INVESTIGATE", "120,30,20,10"),
        ):
            key = f"AFRA_RATE_LIMIT_{suffix}"
            parts = os.getenv(key, defaults).split(",")
            if len(parts) != len(defaults.split(",")):
                raise ValueError(f"Invalid {key}")
            policies[_OPERATIONS[operation]] = tuple(_positive(part, key) for part in parts)
        return cls(
            enabled == "true",
            _positive(
                os.getenv("AFRA_RATE_LIMIT_WINDOW_SECONDS", "60"),
                "AFRA_RATE_LIMIT_WINDOW_SECONDS",
                maximum=3600,
            ),
            _positive(
                os.getenv("AFRA_RATE_LIMIT_CLEANUP_BATCH", "32"),
                "AFRA_RATE_LIMIT_CLEANUP_BATCH",
                minimum=8,
                maximum=1024,
            ),
            policies,
            _positive(
                os.getenv("AFRA_RATE_LIMIT_UNAVAILABLE_RETRY_SECONDS", "5"),
                "AFRA_RATE_LIMIT_UNAVAILABLE_RETRY_SECONDS",
                maximum=3600,
            ),
        )


def bucket_key(secret: bytes, operation: Operation, scope: str, *identity: str) -> bytes:
    payload = json.dumps(("afra-rate-limit-v1", operation, scope, *identity), separators=(",", ":"))
    return hmac.digest(secret, payload.encode(), hashlib.sha256)


def _source(request: Request) -> str:
    try:
        address = ip_address(request.client.host) if request.client else None
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, IPv6Address):
        # Group privacy addresses from the same usual IPv6 subnet.
        return str(IPv6Address(int(address) >> 64 << 64)) + "/64"
    return str(address) if isinstance(address, IPv4Address) else "unknown"


class RateLimiter:
    def __init__(
        self, settings: RateLimitSettings, store: RateLimitStore | None, secret: bytes
    ) -> None:
        self.settings = settings
        self.store = store
        self.secret = secret

    async def check(
        self, operation: Operation, scopes: tuple[tuple[str, int, tuple[str, ...]], ...]
    ) -> None:
        if not self.settings.enabled:
            return
        unavailable = {
            "detail": "Abuse protection is temporarily unavailable",
            "code": "RATE_LIMIT_UNAVAILABLE",
            "status": 503,
        }
        unavailable_headers = {"Retry-After": str(self.settings.unavailable_retry)}
        if self.store is None or len(self.secret) < 32:
            raise HTTPException(503, unavailable, headers=unavailable_headers)
        buckets = tuple(
            Bucket(bucket_key(self.secret, operation, scope, *identity), limit)
            for scope, limit, identity in scopes
        )
        try:
            async with asyncio.timeout(5):
                decision = await self.store.consume(buckets, self.settings.window)
        except (SQLAlchemyError, RuntimeError, TimeoutError, OSError):
            logging.getLogger(__name__).warning("rate_limit_store_unavailable")
            raise HTTPException(503, unavailable, headers=unavailable_headers) from None
        if not decision.allowed:
            raise HTTPException(
                429,
                {"detail": "Too many requests", "code": "RATE_LIMIT_EXCEEDED", "status": 429},
                headers={"Retry-After": str(decision.retry_after), "X-RateLimit-Remaining": "0"},
            )


def build_limiter(
    data: AsyncEngine, store: RateLimitStore | None = None
) -> tuple[RateLimiter, AsyncEngine | None]:
    settings = RateLimitSettings.from_environment()
    secret = os.getenv("AFRA_RATE_LIMIT_SECRET", "").encode()
    if data.dialect.name == "sqlite" and not secret:
        jwt_secret = os.getenv("AFRA_JWT_SECRET", "").encode()
        if len(jwt_secret) >= 32:
            secret = hmac.digest(jwt_secret, b"afra-local-rate-limits-v1", "sha256")
    owned_engine = None
    if settings.enabled and store is None:
        if data.dialect.name == "sqlite":
            store = DatabaseRateLimitStore(data, settings.cleanup_batch)
        elif data.dialect.name == "postgresql" and (
            url := os.getenv("AFRA_RATE_LIMIT_DATABASE_URL")
        ):
            try:
                target = make_url(url)
            except (ArgumentError, ValueError):
                raise ValueError("Invalid AFRA_RATE_LIMIT_DATABASE_URL") from None
            same_target = (target.host, target.port or 5432, target.database) == (
                data.url.host,
                data.url.port or 5432,
                data.url.database,
            )
            if (
                target.drivername == "postgresql+asyncpg"
                and target.username == "afra_limiter"
                and same_target
                and set(target.query) <= {"ssl"}
            ):
                owned_engine = create_async_engine(
                    target,
                    pool_size=4,
                    max_overflow=0,
                    pool_timeout=2,
                    pool_pre_ping=True,
                    hide_parameters=True,
                )
                store = DatabaseRateLimitStore(owned_engine, settings.cleanup_batch)
    return RateLimiter(settings, store, secret), owned_engine


class AbuseRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()
        operation = _OPERATIONS.get(self.name)
        if operation is None:
            return handler

        async def admit(request: Request) -> Response:
            limiter: RateLimiter = request.app.state.rate_limiter
            global_limit, source_limit, *_ = limiter.settings.policies[operation]
            await limiter.check(
                operation,
                (("global", global_limit, ()), ("source", source_limit, (_source(request),))),
            )
            return await handler(request)

        return admit


async def check_email(
    request: Request, operation: Literal["register", "login"], email: str
) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    limit = limiter.settings.policies[operation][2]
    await limiter.check(operation, (("email", limit, (email,)),))


async def check_upload(request: Request, organization: str, user: str) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    _, _, org_limit, user_limit = limiter.settings.policies["ingest_report"]
    await limiter.check(
        "ingest_report",
        (("org", org_limit, (organization,)), ("user", user_limit, (organization, user))),
    )


async def check_investigation(request: Request, organization: str, user: str) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    _, _, org_limit, user_limit = limiter.settings.policies["investigate"]
    await limiter.check("investigate", (("org", org_limit, (organization,)),
                                      ("user", user_limit, (organization, user))))
