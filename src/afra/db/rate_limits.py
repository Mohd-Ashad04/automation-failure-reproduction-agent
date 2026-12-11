"""Atomic fixed windows with a storage interface independent of HTTP."""

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Integer,
    LargeBinary,
    MetaData,
    Table,
    text,
)
from sqlalchemy.ext.asyncio import AsyncEngine


@dataclass(frozen=True)
class Bucket:
    key: bytes
    limit: int


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: int
    retry_after: int


class RateLimitStore(Protocol):
    async def consume(self, buckets: tuple[Bucket, ...], window: int) -> Decision:
        """Consume every bucket atomically, or return the blocking window."""
        ...


_PG_ROLE_OK = text("""
    SELECT session_user='afra_limiter' AND current_user=session_user
      AND NOT (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication)
      AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid)
    FROM pg_roles r WHERE rolname=current_user
""")

sqlite_metadata = MetaData()
Table(
    "rate_limits",
    sqlite_metadata,
    Column("bucket", LargeBinary(32), primary_key=True),
    Column("expires_at", BigInteger, primary_key=True, index=True),
    Column("hits", Integer, nullable=False),
    CheckConstraint("hits > 0", name="ck_rate_limits_positive"),
)


class DatabaseRateLimitStore:
    def __init__(self, engine: AsyncEngine, cleanup_batch: int) -> None:
        self.engine = engine
        self.cleanup_batch = cleanup_batch
        self.postgres = engine.dialect.name == "postgresql"
        table = "afra_limits.rate_limits" if self.postgres else "rate_limits"
        self.clock = text(
            "SELECT floor(extract(epoch FROM clock_timestamp()))::bigint"
            if self.postgres
            else "SELECT unixepoch()"
        )
        self.upsert = text(f"""
            INSERT INTO {table} (bucket, expires_at, hits) VALUES (:key, :expiry, 1)
            ON CONFLICT (bucket, expires_at) DO UPDATE SET hits=rate_limits.hits+1
            WHERE rate_limits.hits < :limit RETURNING hits
        """)
        lock = "FOR UPDATE SKIP LOCKED" if self.postgres else ""
        self.prune = text(f"""
            DELETE FROM {table} WHERE (bucket, expires_at) IN (
                SELECT bucket, expires_at FROM {table} WHERE expires_at <= :now
                ORDER BY expires_at LIMIT :batch {lock}
            )
        """)

    async def consume(self, buckets: tuple[Bucket, ...], window: int) -> Decision:
        async with self.engine.begin() as connection:
            if self.postgres:
                await connection.execute(text("SET LOCAL lock_timeout = '2s'"))
                await connection.execute(text("SET LOCAL statement_timeout = '3s'"))
                if not await connection.scalar(_PG_ROLE_OK):
                    raise RuntimeError("Unsafe rate limiter role")
            else:
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
            now = int((await connection.execute(self.clock)).scalar_one())
            expiry = (now // window + 1) * window
            retry = expiry - now
            remaining = min(bucket.limit for bucket in buckets)
            allowed = True
            nested = await connection.begin_nested()
            for bucket in buckets:
                hits = await connection.scalar(
                    self.upsert, {"key": bucket.key, "expiry": expiry, "limit": bucket.limit}
                )
                if hits is None:
                    allowed = False
                    remaining = 0
                    break
                remaining = min(remaining, bucket.limit - hits)
            if allowed:
                await nested.commit()
            else:
                await nested.rollback()
            # Keep old buckets longer than the consume timeout. An in-flight
            # operation may have sampled the old window before waiting on a lock.
            await connection.execute(self.prune, {"now": now - 10, "batch": self.cleanup_batch})
            return Decision(allowed, remaining, retry)
