"""Rate limiting integration using real restricted logins and a disposable database."""

import asyncio
import os
import subprocess
import sys
from contextlib import AsyncExitStack
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from afra.api.app import create_app
from afra.config import PROJECT_ROOT
from afra.db.rate_limits import Bucket, DatabaseRateLimitStore
from afra.db.session import DATABASE_URL

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("AFRA_TEST_POSTGRES") != "1", reason="disposable PostgreSQL opt-in"
    ),
]


async def test_shared_rate_limits_and_permissions(monkeypatch):
    source = dotenv_values(PROJECT_ROOT / ".env.migrations")["AFRA_MIGRATION_DATABASE_URL"]
    admin_url = make_url(source)
    assert (admin_url.host, admin_url.database, admin_url.username) == (
        "127.0.0.1",
        "afra_dev",
        "postgres",
    )
    name = "afra_task008_" + uuid4().hex
    maintenance = create_async_engine(
        admin_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    disposable = admin_url.set(database=name)
    target = disposable.render_as_string(hide_password=False)
    environment = {**os.environ, "AFRA_MIGRATION_DATABASE_URL": target, "AFRA_DATABASE_URL": target}

    def migrate(command, revision):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", command, revision],
            env=environment,
            capture_output=True,
            timeout=90,
            check=False,
        )
        assert result.returncode == 0, f"Disposable migration {command} {revision} failed"

    async with maintenance.connect() as connection:
        assert await connection.scalar(text("SELECT current_database()")) == "postgres"
        await connection.execute(text(f"CREATE DATABASE {name}"))
    engines = []
    try:
        migrate("upgrade", "0006_signed_tenant_proof")
        admin = create_async_engine(disposable)
        engines.append(admin)
        org = uuid4()
        async with admin.begin() as connection:
            await connection.execute(
                text("INSERT INTO organizations VALUES (:id,'synthetic',now())"), {"id": org}
            )
        migrate("upgrade", "head")
        limiter_url = make_url(os.environ["AFRA_RATE_LIMIT_DATABASE_URL"]).set(database=name)
        assert limiter_url.username == "afra_limiter"
        one = create_async_engine(limiter_url, pool_size=8, max_overflow=0, hide_parameters=True)
        two = create_async_engine(limiter_url, pool_size=8, max_overflow=0, hide_parameters=True)
        runtime = create_async_engine(make_url(DATABASE_URL).set(database=name))
        auth = create_async_engine(
            make_url(os.environ["AFRA_AUTH_DATABASE_URL"]).set(database=name)
        )
        engines.extend([one, two, runtime, auth])
        stores = (DatabaseRateLimitStore(one, 32), DatabaseRateLimitStore(two, 32))
        bucket = Bucket(b"concurrent-synthetic", 7)
        async with one.begin() as connection:
            assert await connection.scalar(text("SELECT session_user")) == "afra_limiter"
            now = await connection.scalar(
                text("SELECT floor(extract(epoch FROM clock_timestamp()))::bigint")
            )
            window = next(size for size in (600, 599, 593, 587) if size - now % size > 30)
            await connection.execute(
                text("INSERT INTO afra_limits.rate_limits VALUES (:key, :expiry, 7)"),
                {"key": bucket.key, "expiry": now - 11},
            )
            for statement in (
                "SELECT * FROM public.users",
                "SELECT * FROM public.projects",
                "SELECT secret FROM afra_security.signing_key",
                "SELECT afra_security.issue_proof(NULL,NULL,1,'1')",
            ):
                with pytest.raises(DBAPIError) as error:
                    async with connection.begin_nested():
                        await connection.execute(text(statement))
                assert error.value.orig.sqlstate == "42501"
        decisions = await asyncio.gather(
            *(stores[i % 2].consume((bucket,), window) for i in range(28))
        )
        assert sorted(d.remaining for d in decisions if d.allowed) == list(range(7))
        assert [d.allowed for d in decisions].count(False) == 21
        assert all(0 < d.retry_after <= window for d in decisions)
        async with two.connect() as connection:
            assert (
                await connection.execute(
                    text("SELECT hits, expires_at FROM afra_limits.rate_limits WHERE bucket=:key"),
                    {"key": bucket.key},
                )
            ).one() == (7, (now // window + 1) * window)

        for engine, role in ((runtime, "afra_runtime"), (auth, "afra_auth")):
            async with engine.connect() as connection:
                assert await connection.scalar(text("SELECT session_user")) == role
                for statement in (
                    "SELECT * FROM afra_limits.rate_limits",
                    "DELETE FROM afra_limits.rate_limits",
                    "INSERT INTO afra_limits.rate_limits VALUES ('synthetic', 1, 1)",
                ):
                    with pytest.raises(DBAPIError) as error:
                        async with connection.begin_nested():
                            await connection.execute(text(statement))
                    assert error.value.orig.sqlstate == "42501"

        monkeypatch.setenv("AFRA_RATE_LIMIT_SECRET", "synthetic-api-key" * 3)
        monkeypatch.setenv("AFRA_RATE_LIMIT_LOGIN", "2,20,20")
        monkeypatch.setenv("AFRA_RATE_LIMIT_WINDOW_SECONDS", str(window))
        monkeypatch.setenv(
            "AFRA_RATE_LIMIT_DATABASE_URL", limiter_url.render_as_string(hide_password=False)
        )
        apps = [create_app(runtime), create_app(runtime)]
        async with AsyncExitStack() as stack:
            for app in apps:
                await stack.enter_async_context(app.router.lifespan_context(app))
            first, second = [
                await stack.enter_async_context(
                    AsyncClient(
                        transport=ASGITransport(app=app, client=(f"192.0.2.{i}", 1)),
                        base_url="http://test",
                    )
                )
                for i, app in enumerate(apps, 1)
            ]
            # Malformed requests exercise the gate without touching either auth pool.
            for client in (first, second):
                assert (
                    await client.post(
                        "/api/v1/auth/login",
                        content=b"{",
                        headers={"Content-Type": "application/json"},
                    )
                ).status_code == 422
            denied = await second.post(
                "/api/v1/auth/login",
                content=b"not-json",
                headers={"Content-Type": "application/json"},
            )
            assert denied.status_code == 429 and int(denied.headers["Retry-After"]) > 0

        unavailable = create_async_engine(
            limiter_url.set(database=name + "x"), hide_parameters=True
        )
        engines.append(unavailable)
        offline_app = create_app(runtime, rate_store=DatabaseRateLimitStore(unavailable, 32))

        async def unread_body():
            pytest.fail("Storage failure should reject the upload before reading its body")
            yield b""

        async with AsyncClient(
            transport=ASGITransport(app=offline_app), base_url="http://test"
        ) as client:
            for path in (
                "/api/v1/auth/register",
                "/api/v1/auth/login",
                f"/api/v1/projects/{uuid4()}/reports",
            ):
                response = await client.post(
                    path,
                    content=unread_body(),
                    headers={"Content-Type": "multipart/form-data; boundary=synthetic"},
                )
                assert response.status_code == 503 and response.headers["Retry-After"] == "5"
                assert response.json()["code"] == "RATE_LIMIT_UNAVAILABLE"
        await one.dispose()
        await two.dispose()
        migrate("downgrade", "0006_signed_tenant_proof")
        migrate("upgrade", "head")
        async with admin.connect() as connection:
            assert await connection.scalar(text("SELECT id FROM organizations")) == org
    finally:
        for engine in engines:
            await engine.dispose()
        async with maintenance.connect() as connection:
            await connection.execute(text(f"DROP DATABASE {name}"))
        await maintenance.dispose()
