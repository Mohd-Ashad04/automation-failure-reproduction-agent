"""Real PostgreSQL proof/RLS and composite integrity in a disposable database."""

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from afra.api.app import create_app
from afra.api.auth.security import AuthConfig, decode_access_token
from afra.config import PROJECT_ROOT
from afra.db.rate_limits import DatabaseRateLimitStore
from afra.db.session import DATABASE_URL, authorize_transaction, get_session

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(
        os.getenv("AFRA_TEST_POSTGRES") != "1", reason="requires disposable PostgreSQL opt-in"
    ),
]


async def test_investigation_postgres_security_and_migrations(monkeypatch):
    source = dotenv_values(PROJECT_ROOT / ".env.migrations").get("AFRA_MIGRATION_DATABASE_URL")
    assert source
    admin_url, runtime_url = make_url(source), make_url(DATABASE_URL)
    assert (admin_url.host, admin_url.database, runtime_url.username) == (
        "127.0.0.1",
        "afra_dev",
        "afra_runtime",
    )
    name = "afra_task010_" + uuid4().hex
    maintenance = create_async_engine(
        admin_url.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    async with maintenance.connect() as c:
        await c.execute(text(f"CREATE DATABASE {name}"))
    environment = os.environ.copy()
    environment["AFRA_MIGRATION_DATABASE_URL"] = admin_url.set(database=name).render_as_string(
        hide_password=False
    )
    environment["AFRA_DATABASE_URL"] = environment["AFRA_MIGRATION_DATABASE_URL"]

    def migrate(command, revision):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", command, revision],
            env=environment,
            capture_output=True,
            timeout=90,
            check=False,
        )
        assert result.returncode == 0, "Disposable investigation migration failed"

    engines = []
    try:
        migrate("upgrade", "head")
        migrate("downgrade", "0007_rate_limits")
        migrate("upgrade", "head")
        data = create_async_engine(runtime_url.set(database=name), pool_size=1, max_overflow=0)
        auth = create_async_engine(
            make_url(os.environ["AFRA_AUTH_DATABASE_URL"]).set(database=name)
        )
        limiter = create_async_engine(
            make_url(os.environ["AFRA_RATE_LIMIT_DATABASE_URL"]).set(database=name)
        )
        admin = create_async_engine(admin_url.set(database=name))
        engines.extend([data, auth, limiter, admin])
        factory, authority = (
            async_sessionmaker(data, expire_on_commit=False),
            async_sessionmaker(auth),
        )
        monkeypatch.setenv("AFRA_AI_PROVIDER", "mock")
        monkeypatch.setenv("AFRA_JWT_SECRET", "synthetic-signing-key-" * 3)
        monkeypatch.setenv("AFRA_JWT_ISSUER", "test")
        monkeypatch.setenv("AFRA_JWT_AUDIENCE", "test")
        app = create_app(data, rate_store=DatabaseRateLimitStore(limiter, 32))
        app.state.auth_engine = auth

        async def sessions():
            async with factory() as session, session.begin():
                assert await session.scalar(text("SELECT current_user")) == "afra_runtime"
                yield session

        app.dependency_overrides[get_session] = sessions
        peer_data = create_async_engine(runtime_url.set(database=name), pool_size=1, max_overflow=0)
        engines.append(peer_data)
        peer_factory = async_sessionmaker(peer_data, expire_on_commit=False)
        peer_app = create_app(peer_data, rate_store=DatabaseRateLimitStore(limiter, 32))
        peer_app.state.auth_engine = auth

        async def peer_sessions():
            async with peer_factory() as session, session.begin():
                yield session

        peer_app.dependency_overrides[get_session] = peer_sessions
        accounts, runs = [], []
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for label in ("a", "b"):
                credentials = {
                    "email": label + "@example.com",
                    "password": "synthetic-password-long",
                }
                assert (
                    await client.post(
                        "/api/v1/auth/register", json={**credentials, "organization_name": label}
                    )
                ).status_code == 202
                token = (await client.post("/api/v1/auth/login", json=credentials)).json()
                headers = {
                    "Authorization": "Bearer " + token["access_token"],
                    "X-Organization-ID": token["organization_id"],
                }
                project = (
                    await client.post("/api/v1/projects", headers=headers, json={"name": label})
                ).json()
                upload = await client.post(
                    f"/api/v1/projects/{project['id']}/reports",
                    headers=headers,
                    files={
                        "file": (
                            "report.json",
                            Path("tests/fixtures/real_playwright_report.json").read_bytes(),
                        )
                    },
                )
                assert upload.status_code == 201
                report = upload.json()
                request_body = {
                    "request_id": str(uuid4()),
                    "failure_id": report["failures"][0]["id"],
                }
                path = f"/api/v1/reports/{report['id']}/investigations"
                async with AsyncClient(
                    transport=ASGITransport(app=peer_app), base_url="http://test"
                ) as peer:
                    created, duplicate = await asyncio.gather(
                        client.post(path, headers=headers, json=request_body),
                        peer.post(path, headers=headers, json=request_body),
                    )
                assert (
                    duplicate.status_code == 201 and duplicate.json()["id"] == created.json()["id"]
                )
                assert created.status_code == 201
                run = created.json()
                assert run["status"] == "awaiting_approval"
                approval = {
                    "approved": True,
                    "experiment_ids": [p["id"] for p in run["document"]["plans"]],
                }
                completed = await client.post(
                    f"/api/v1/investigations/{run['id']}/execute", headers=headers, json=approval
                )
                assert completed.status_code == 200 and completed.json()["status"] == "completed"
                runs.append(run)
                accounts.append(
                    (
                        decode_access_token(token["access_token"], AuthConfig.from_environment()),
                        token["organization_id"],
                        headers,
                    )
                )
            assert (
                await client.get(f"/api/v1/investigations/{runs[0]['id']}", headers=accounts[1][2])
            ).status_code == 404
        async with admin.connect() as c:
            assert (
                await c.scalar(text("SELECT version_num FROM alembic_version"))
                == "0008_investigations"
            )
            assert (
                await c.execute(
                    text(
                        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE relname='investigations'"
                    )
                )
            ).one() == (True, True)
            assert (
                await c.scalar(
                    text(
                        "SELECT count(*) FROM pg_constraint WHERE conname IN ('fk_investigations_source','uq_failures_tenant_source','uq_investigations_request')"
                    )
                )
                == 3
            )
        async with factory() as s, s.begin():
            assert await s.scalar(text("SELECT count(*) FROM investigations")) == 0
            await s.execute(
                text("SELECT set_config('afra.organization_id',:org,true)"), {"org": accounts[0][1]}
            )
            assert await s.scalar(text("SELECT count(*) FROM investigations")) == 0
        async with factory() as s, s.begin(), authority() as a, a.begin():
            await authorize_transaction(s, a, accounts[0][0], accounts[0][1])
            proof = await s.scalar(text("SELECT current_setting('afra.proof')"))
            assert await s.scalar(text("SELECT count(*) FROM investigations")) == 1
            changed = await s.execute(
                text(
                    "UPDATE investigations SET status='cancelled' WHERE id=CAST(:id AS uuid) RETURNING id"
                ),
                {"id": runs[1]["id"]},
            )
            assert changed.first() is None
            # Own tenant with another tenant's failure must fail the composite FK.
            with pytest.raises(DBAPIError):
                async with s.begin_nested():
                    await s.execute(
                        text(
                            "UPDATE investigations SET report_id=CAST(:report AS uuid), failure_id=CAST(:failure AS uuid) WHERE id=CAST(:id AS uuid)"
                        ),
                        {
                            "report": runs[1]["report_id"],
                            "failure": runs[1]["failure_id"],
                            "id": runs[0]["id"],
                        },
                    )
            # A valid proof for A cannot write B or obtain privileges reserved for migration/auth.
            for sql in (
                "DELETE FROM investigations",
                "SELECT * FROM afra_security.signing_key",
                "SELECT * FROM users",
            ):
                with pytest.raises(DBAPIError):
                    async with s.begin_nested():
                        await s.execute(text(sql))
            with pytest.raises(DBAPIError):
                async with s.begin_nested():
                    await s.execute(
                        text("UPDATE investigations SET organization_id=CAST(:org AS uuid)"),
                        {"org": accounts[1][1]},
                    )
        async with factory() as s, s.begin():
            assert await s.scalar(text("SELECT count(*) FROM investigations")) == 0
            await s.execute(text("SELECT set_config('afra.proof',:proof,true)"), {"proof": proof})
            assert await s.scalar(text("SELECT count(*) FROM investigations")) == 0
    finally:
        for engine in engines:
            await engine.dispose()
        async with maintenance.connect() as c:
            await c.execute(text(f"DROP DATABASE {name}"))
        await maintenance.dispose()
