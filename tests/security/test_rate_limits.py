"""Deterministic tests for fixed windows, cleanup, and private dimensions."""

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from afra.api.abuse import RateLimiter, RateLimitSettings, bucket_key
from afra.db.rate_limits import Bucket, DatabaseRateLimitStore, Decision, sqlite_metadata


def test_bucket_keys_are_private_and_separate() -> None:
    secret = b"test-key" * 5
    email = "synthetic@example.com"
    first = bucket_key(secret, "login", "email", email)
    assert first == bucket_key(secret, "login", "email", email)
    assert len(first) == 32 and email.encode() not in first
    assert first != bucket_key(secret, "register", "email", email)
    assert first != bucket_key(b"other" * 10, "login", "email", email)
    assert bucket_key(secret, "ingest_report", "user", "org-a", "user") != bucket_key(
        secret, "ingest_report", "user", "org-b", "user"
    )


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("AFRA_RATE_LIMIT_ENABLED", "maybe"),
        ("AFRA_RATE_LIMIT_REGISTER", "1,2"),
        ("AFRA_RATE_LIMIT_LOGIN", "1,0,3"),
        ("AFRA_RATE_LIMIT_WINDOW_SECONDS", "0"),
        ("AFRA_RATE_LIMIT_CLEANUP_BATCH", "4"),
        ("AFRA_RATE_LIMIT_UNAVAILABLE_RETRY_SECONDS", "0"),
    ],
)
def test_invalid_configuration(variable, value, monkeypatch) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError, match=variable):
        RateLimitSettings.from_environment()


@pytest.mark.asyncio
async def test_configurable_outage_retry(monkeypatch) -> None:
    monkeypatch.setenv("AFRA_RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("AFRA_RATE_LIMIT_UNAVAILABLE_RETRY_SECONDS", "17")
    limiter = RateLimiter(RateLimitSettings.from_environment(), None, b"synthetic" * 4)
    with pytest.raises(HTTPException) as error:
        await limiter.check("login", (("global", 10, ()),))
    assert error.value.status_code == 503
    assert error.value.headers == {"Retry-After": "17"}


@pytest.mark.asyncio
async def test_fixed_window_cleanup_and_denied_batch_rollback() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(sqlite_metadata.create_all)
        store = DatabaseRateLimitStore(engine, 8)
        store.clock = text("SELECT 119")
        global_bucket = Bucket(b"global", 2)
        source = Bucket(b"source", 1)
        assert await store.consume((global_bucket, source), 60) == Decision(True, 0, 1)
        assert await store.consume((global_bucket, source), 60) == Decision(False, 0, 1)
        assert await store.consume((global_bucket, Bucket(b"other", 1)), 60) == Decision(True, 0, 1)
        assert await store.consume((global_bucket,), 60) == Decision(False, 0, 1)
        store.clock = text("SELECT 120")
        assert await store.consume((global_bucket, source), 60) == Decision(True, 0, 60)
        store.clock = text("SELECT 130")
        assert await store.consume((global_bucket,), 60) == Decision(True, 0, 50)
        async with engine.connect() as connection:
            assert (
                await connection.execute(text("SELECT DISTINCT expires_at FROM rate_limits"))
            ).scalars().all() == [180]
    finally:
        await engine.dispose()
