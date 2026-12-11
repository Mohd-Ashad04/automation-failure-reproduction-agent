"""Task 007: arbitrary runtime SQL on a uniquely named disposable database."""

import json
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

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(os.getenv("AFRA_TEST_SIGNED_PROOF", os.getenv("AFRA_TEST_POSTGRES")) != "1", reason="disposable PostgreSQL opt-in")]


async def test_runtime_credential_compromise(monkeypatch):
    source = dotenv_values(PROJECT_ROOT / ".env.migrations").get("AFRA_MIGRATION_DATABASE_URL")
    assert source
    admin_url = make_url(source)
    runtime_url = make_url(DATABASE_URL)
    assert (admin_url.host, admin_url.database, runtime_url.username) == ("127.0.0.1", "afra_dev", "afra_runtime")
    name = "afra_task007_" + uuid4().hex
    maintenance = create_async_engine(admin_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with maintenance.connect() as c:
        await c.execute(text(f"CREATE DATABASE {name}"))
    environment = os.environ.copy()
    environment["AFRA_DATABASE_URL"] = admin_url.set(database=name).render_as_string(hide_password=False)
    environment["AFRA_MIGRATION_DATABASE_URL"] = environment["AFRA_DATABASE_URL"]

    def migrate(command, revision):
        result = subprocess.run([sys.executable, "-m", "alembic", command, revision], env=environment, capture_output=True, timeout=90, check=False)
        assert result.returncode == 0, result.stderr.decode().splitlines()[-1:]

    engines = []
    try:
        migrate("upgrade", "head")
        data = create_async_engine(runtime_url.set(database=name), pool_size=1, max_overflow=0)
        auth_source = os.getenv("AFRA_AUTH_DATABASE_URL")
        assert auth_source, "Configure the separate authentication login for this opt-in test"
        auth_url = make_url(auth_source)
        assert auth_url.username == "afra_auth"
        auth = create_async_engine(auth_url.set(database=name))
        admin = create_async_engine(admin_url.set(database=name))
        engines.extend([data, auth, admin])

        monkeypatch.setenv("AFRA_JWT_SECRET", "synthetic-test-signing-key-" * 3)
        monkeypatch.setenv("AFRA_JWT_ISSUER", "test")
        monkeypatch.setenv("AFRA_JWT_AUDIENCE", "test")
        limiter_url = make_url(os.environ["AFRA_RATE_LIMIT_DATABASE_URL"])
        limiter = create_async_engine(limiter_url.set(database=name))
        engines.append(limiter)
        monkeypatch.setenv("AFRA_RATE_LIMIT_SECRET", "test-limiter-key" * 3)
        app = create_app(data, rate_store=DatabaseRateLimitStore(limiter, 32))
        app.state.auth_engine = auth
        factory = async_sessionmaker(data, expire_on_commit=False)
        authority = async_sessionmaker(auth, expire_on_commit=False)

        async def sessions():
            async with factory() as s, s.begin():
                assert await s.scalar(text("SELECT current_user")) == "afra_runtime"
                yield s

        app.dependency_overrides[get_session] = sessions
        accounts = []
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for label in ("a", "b"):
                credentials = {"email": label + "@example.com", "password": "synthetic-password-long"}
                registered = await client.post("/api/v1/auth/register", json={**credentials, "organization_name": label})
                assert registered.status_code == 202
                login = await client.post("/api/v1/auth/login", json=credentials)
                assert login.status_code == 200
                token = login.json()
                headers = {"Authorization": "Bearer " + token["access_token"], "X-Organization-ID": token["organization_id"]}
                project = await client.post("/api/v1/projects", headers=headers, json={"name": "literal' OR 1=1 --"})
                assert project.status_code == 201
                fixture = json.loads(Path("tests/fixtures/real_playwright_report.json").read_bytes())
                attempt = fixture["suites"][0]["suites"][0]["specs"][1]["tests"][0]["results"][0]
                attempt["stdout"] = [{"text": json.dumps({"apiKey": "synthetic-secret-marker", "detail": "keep-diagnostic"})}]
                uploaded = await client.post(f"/api/v1/projects/{project.json()['id']}/reports", headers=headers, files={"file": ("report.json", json.dumps(fixture).encode())})
                assert uploaded.status_code == 201
                retrieved = await client.get(f"/api/v1/reports/{uploaded.json()['id']}/failures", headers=headers)
                assert retrieved.status_code == 200
                assert "synthetic-secret-marker" not in retrieved.text and "keep-diagnostic" in retrieved.text
                accounts.append((decode_access_token(token["access_token"], AuthConfig.from_environment()), token["organization_id"], headers))
            assert (await client.get("/api/v1/projects", headers={**accounts[0][2], "X-Organization-ID": accounts[1][1]})).status_code == 403
            for role, status in (("MEMBER", 403), ("ADMIN", 201), ("OWNER", 201)):
                async with admin.begin() as c:
                    await c.execute(text("UPDATE organization_memberships SET role=:r WHERE user_id=CAST(:u AS uuid)"), {"r": role, "u": accounts[0][0]})
                assert (await client.post("/api/v1/projects", headers=accounts[0][2], json={"name": "role-check"})).status_code == status
            mismatch = create_async_engine(auth_url.set(database="wrong_database"))
            try:
                for invalid_authority in (None, mismatch, data):
                    app.state.auth_engine = invalid_authority
                    assert (await client.post("/api/v1/auth/login", json=credentials)).status_code == 503
            finally:
                app.state.auth_engine = auth
                await mismatch.dispose()
        async with admin.begin() as c:
            await c.execute(text("GRANT UPDATE, DELETE ON projects, reports, failures TO afra_runtime"))
        async with factory() as s, s.begin(), authority() as a, a.begin():
            backend = await s.scalar(text("SELECT pg_backend_pid()"))
            assert not await s.scalar(text("SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb FROM pg_roles WHERE rolname=current_user"))
            assert not await s.scalar(text("SELECT pg_has_role(current_user,'postgres','MEMBER') OR has_table_privilege(current_user,'alembic_version','UPDATE')"))
            for table in ("projects", "reports", "failures"):
                assert await s.scalar(text(f"SELECT count(*) FROM {table}")) == 0
            for sql in ("SELECT * FROM users", "SELECT * FROM organization_memberships", "SELECT secret FROM afra_security.signing_key", "SELECT afra_security.issue_proof(NULL,NULL,1,'1')", "SET ROLE afra_auth", "CREATE TABLE public.attack(id int)"):
                with pytest.raises(DBAPIError):
                    async with s.begin_nested():
                        await s.execute(text(sql))
            await s.execute(text("SELECT set_config('afra.organization_id',:o,true),set_config('afra.user_id',:u,true)"), {"o": accounts[1][1], "u": accounts[1][0]})
            assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
            await authorize_transaction(s, a, accounts[0][0], accounts[0][1])
            with pytest.raises(DBAPIError):
                async with a.begin_nested():
                    await authorize_transaction(s, a, accounts[0][0], accounts[1][1])
            proof = await s.scalar(text("SELECT current_setting('afra.proof')"))
            other_backend = create_async_engine(runtime_url.set(database=name))
            try:
                async with other_backend.begin() as c:
                    assert await c.scalar(text("SELECT pg_backend_pid()")) != backend
                    await c.execute(text("SELECT set_config('afra.proof',:p,true)"), {"p": proof})
                    assert await c.scalar(text("SELECT count(*) FROM projects")) == 0
            finally:
                await other_backend.dispose()
            for table in ("projects", "reports", "failures"):
                assert await s.scalar(text(f"SELECT count(*) FROM {table} WHERE organization_id=CAST(:o AS uuid)"), {"o": accounts[1][1]}) == 0
                assert (await s.execute(text(f"DELETE FROM {table} WHERE organization_id=CAST(:o AS uuid)"), {"o": accounts[1][1]})).rowcount == 0
            assert (await s.execute(text("UPDATE projects SET name='bad' WHERE organization_id=CAST(:o AS uuid)"), {"o": accounts[1][1]})).rowcount == 0
            assert await s.scalar(text("SELECT count(*) FROM projects")) > 0
            own_project = await s.scalar(text("SELECT id FROM projects LIMIT 1"))
            own_report = await s.scalar(text("SELECT id FROM reports LIMIT 1"))
            for sql, values, expected in (
                ("INSERT INTO projects(id,organization_id,name,created_at) VALUES (:id,CAST(:o AS uuid),'denied',now())", {"id": uuid4(), "o": accounts[1][1]}, "42501"),
            ):
                with pytest.raises(DBAPIError) as error:
                    async with s.begin_nested():
                        await s.execute(text(sql), values)
                assert error.value.orig.sqlstate == expected
            # Integrity constraints remain mandatory even when SQL is run by a trusted owner.
            async with admin.connect() as c:
                for sql, values in (
                    ("INSERT INTO reports(id,organization_id,project_id,source_file,total_tests,total_failures,stats,created_at) VALUES (:id,CAST(:o AS uuid),:p,'x',0,0,'{}',now())", {"id": uuid4(), "o": accounts[1][1], "p": own_project}),
                    ("INSERT INTO failures(id,organization_id,report_id,test_title,category,is_sufficient,evidence) VALUES (:id,CAST(:o AS uuid),:r,'x','x',false,'{}')", {"id": uuid4(), "o": accounts[1][1], "r": own_report}),
                ):
                    with pytest.raises(DBAPIError) as error:
                        async with c.begin_nested():
                            await c.execute(text(sql), values)
                    assert error.value.orig.sqlstate == "23503"
            forged = json.loads(proof)
            claims = json.loads(forged["payload"])
            claims["org"] = accounts[1][1]
            forged["payload"] = json.dumps(claims)
            for invalid in (json.dumps(forged), "{}", "malformed", "null"):
                await s.execute(text("SELECT set_config('afra.proof',:p,true)"), {"p": invalid})
                assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
            # Trusted test owner signs deliberately invalid claims to isolate verifier checks.
            original = json.loads(json.loads(proof)["payload"])
            for change in ({"exp": 0}, {"pid": 0}, {"tx": "0"}, {"org": accounts[1][1]}):
                payload = json.dumps({**original, **change})
                async with admin.connect() as c:
                    mac = await c.scalar(text("SELECT encode(public.hmac(convert_to(:p,'UTF8'),secret,'sha256'),'hex') FROM afra_security.signing_key"), {"p": payload})
                await s.execute(text("SELECT set_config('afra.proof',:p,true)"), {"p": json.dumps({"payload": payload, "mac": mac})})
                assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
            await s.rollback()
        async with factory() as s, s.begin():
            assert await s.scalar(text("SELECT pg_backend_pid()")) == backend
            assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
        async with factory() as s, s.begin(), authority() as a, a.begin():
            await authorize_transaction(s, a, accounts[0][0], accounts[0][1])
            committed_proof = await s.scalar(text("SELECT current_setting('afra.proof')"))
        async with factory() as s, s.begin():
            await s.execute(text("SELECT set_config('afra.proof',:p,true)"), {"p": committed_proof})
            assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
            await s.execute(text("SELECT set_config('afra.proof',:p,true)"), {"p": proof})
            assert await s.scalar(text("SELECT count(*) FROM projects")) == 0
        for e in engines:
            await e.dispose()
        migrate("downgrade", "0005_membership_savepoints")
        migrate("upgrade", "head")
        async with admin.connect() as c:
            assert await c.scalar(text("SELECT count(*) FROM users")) == 2
    finally:
        for e in engines:
            await e.dispose()
        async with maintenance.connect() as c:
            await c.execute(text(f"DROP DATABASE {name}"))
        await maintenance.dispose()
