"""API integration tests using an isolated in-memory SQLite database."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from afra.api.app import create_app
from afra.api.routes.projects import _redact
from afra.db.models import Base
from afra.db.rate_limits import DatabaseRateLimitStore, sqlite_metadata
from afra.db.session import get_session

AUTH_ENV = {"AFRA_JWT_SECRET": "test-secret-that-is-at-least-thirty-two-bytes-long", "AFRA_JWT_ISSUER": "afra-tests", "AFRA_JWT_AUDIENCE": "afra-api"}


def test_credential_redaction_covers_common_secret_fields() -> None:
    scrubbed = _redact("Authorization: Bearer bearer-secret api_key=key-secret password='pw-secret'")
    assert isinstance(scrubbed, str)
    assert "[REDACTED]" in scrubbed
    assert "bearer-secret" not in scrubbed
    assert "key-secret" not in scrubbed
    assert "pw-secret" not in scrubbed


@pytest_asyncio.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncClient]:
    for name, value in AUTH_ENV.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AFRA_RATE_LIMIT_REGISTER", "200,8,4")
    monkeypatch.setenv("AFRA_RATE_LIMIT_LOGIN", "200,40,3")
    monkeypatch.setenv("AFRA_RATE_LIMIT_UPLOAD", "200,40,4,2")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(sqlite_metadata.create_all)
    store = DatabaseRateLimitStore(engine, 32)
    store.clock = text("SELECT 120")
    app = create_app(engine, rate_store=store)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session, session.begin():
            yield session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        test_client.rate_store = store
        yield test_client
    await engine.dispose()


async def _register_and_login(client: AsyncClient, payload: dict[str, str]):
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 202
    response = await client.post(
        "/api/v1/auth/login", json={key: payload[key] for key in ("email", "password")}
    )
    assert response.status_code == 200
    return response

@pytest.mark.asyncio
async def test_projects_are_scoped_by_organization(client: AsyncClient) -> None:
    owner = await _register_and_login(client, {"email": "Owner@Example.com", "password": "correct-horse-battery", "organization_name": "Team A"})
    auth = {"Authorization": f"Bearer {owner.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]}
    created = await client.post("/api/v1/projects", headers=auth, json={"name": "checkout"})
    assert created.status_code == 201
    assert created.json()["organization_id"] == owner.json()["organization_id"]
    injection = "checkout' OR 1=1 --"
    literal = await client.post("/api/v1/projects", headers=auth, json={"name": injection})
    assert literal.status_code == 201
    listed = await client.get("/api/v1/projects", headers=auth)
    assert {project["name"] for project in listed.json()} == {"checkout", injection}
    assert (await client.get(
        "/api/v1/projects", headers={**auth, "X-Organization-ID": injection}
    )).status_code == 403
    outsider = await _register_and_login(client, {"email": "Other@example.com", "password": "another-secure-password", "organization_name": "Team B"})
    other = await client.get("/api/v1/projects", headers={"Authorization": f"Bearer {outsider.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]})
    assert other.status_code == 403


@pytest.mark.asyncio
async def test_upload_normalizes_persists_and_redacts_report(client: AsyncClient) -> None:
    owner = await _register_and_login(client, {"email": "uploader@example.com", "password": "correct-horse-battery", "organization_name": "Uploads"})
    auth = {"Authorization": f"Bearer {owner.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]}
    project = await client.post("/api/v1/projects", headers=auth, json={"name": "checkout"})
    fixture = Path(__file__).parents[1] / "fixtures" / "real_playwright_report.json"
    payload = fixture.read_bytes()
    response = await client.post(
        f"/api/v1/projects/{project.json()['id']}/reports",
        headers=auth,
        files={"file": ("report.json", payload, "application/json")},
        data={"run_id": "api-test-run"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["run_id"] == "api-test-run"
    assert body["total_tests"] > 0
    assert body["total_failures"] > 0
    report_id = body["id"]
    failure_response = await client.get(f"/api/v1/reports/{report_id}/failures", headers=auth)
    assert failure_response.status_code == 200
    assert failure_response.json()[0]["signature_hash"]
    outsider = await _register_and_login(client, {"email": "outsider@example.com", "password": "another-secure-password", "organization_name": "Other"})
    outsider_headers = {"Authorization": f"Bearer {outsider.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]}
    isolated = await client.get(f"/api/v1/reports/{report_id}", headers=outsider_headers)
    assert isolated.status_code == 403
    denied_failures = await client.get(f"/api/v1/reports/{report_id}/failures", headers=outsider_headers)
    assert denied_failures.status_code == 403


@pytest.mark.asyncio
async def test_upload_rejects_malformed_json_with_structured_error(client: AsyncClient) -> None:
    owner = await _register_and_login(client, {"email": "invalidreport@example.com", "password": "correct-horse-battery", "organization_name": "Uploads"})
    auth = {"Authorization": f"Bearer {owner.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]}
    project = await client.post("/api/v1/projects", headers=auth, json={"name": "checkout"})
    response = await client.post(
        f"/api/v1/projects/{project.json()['id']}/reports",
        headers=auth,
        files={"file": ("bad.json", b"{", "application/json")},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REPORT"


@pytest.mark.asyncio
async def test_missing_or_invalid_bearer_token_is_rejected(client: AsyncClient) -> None:
    org_id = "00000000-0000-0000-0000-000000000001"
    missing = await client.get("/api/v1/projects", headers={"X-Organization-ID": org_id})
    invalid = await client.get("/api/v1/projects", headers={"X-Organization-ID": org_id, "Authorization": "Bearer invalid"})
    assert missing.status_code == 401
    assert invalid.status_code == 401


@pytest.mark.asyncio
async def test_login_and_bad_credentials(client: AsyncClient) -> None:
    await client.post("/api/v1/auth/register", json={"email": "Login@Example.com", "password": "correct-horse-battery", "organization_name": "Login"})
    good = await client.post("/api/v1/auth/login", json={"email": "login@example.com", "password": "correct-horse-battery"})
    bad = await client.post("/api/v1/auth/login", json={"email": "login@example.com", "password": "incorrect-password"})
    assert good.status_code == 200
    assert bad.status_code == 401


@pytest.mark.asyncio
async def test_missing_jwt_configuration_fails_closed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AFRA_JWT_SECRET")
    response = await client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "x"})
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_duplicate_and_registration_limit(client: AsyncClient) -> None:
    payload = {"email": "limit@example.com", "password": "synthetic-test-password", "organization_name": "test"}

    first = await client.post("/api/v1/auth/register", json=payload)
    assert first.status_code == 202
    payload["email"] = "LIMIT@EXAMPLE.COM"
    for _ in range(3):
        duplicate = await client.post("/api/v1/auth/register", json=payload)
        assert duplicate.status_code == first.status_code
        assert duplicate.json() == first.json()
    denied = await client.post("/api/v1/auth/register", json=payload)
    assert denied.status_code == 429
    assert 0 < int(denied.headers["Retry-After"]) <= 60
    assert denied.headers["X-RateLimit-Remaining"] == "0"


@pytest.mark.asyncio
async def test_login_limit_and_recovery(client: AsyncClient) -> None:
    payload = {"email": "limit@example.com", "password": "synthetic-test-password", "organization_name": "test"}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 202
    bad_password = "synthetic-bad-password"
    unknown = await client.post("/api/v1/auth/login", json={"email": "unknown@example.com", "password": bad_password})
    for _ in range(3):
        bad = await client.post("/api/v1/auth/login", json={"email": payload["email"], "password": bad_password})
        assert bad.status_code == unknown.status_code == 401
        assert bad.json() == unknown.json()
    credentials = {k: payload[k] for k in ("email", "password")}
    response = await client.post("/api/v1/auth/login", json=credentials)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    client.rate_store.clock = text("SELECT 180")
    assert (await client.post("/api/v1/auth/login", json=credentials)).status_code == 200


@pytest.mark.asyncio
async def test_upload_quota_isolated_by_membership(client: AsyncClient) -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / "real_playwright_report.json"
    accounts = []
    for label in ("one", "two"):
        account = (await _register_and_login(client, {"email": f"{label}@example.com", "password": "synthetic-test-password", "organization_name": label})).json()
        headers = {"Authorization": "Bearer " + account["access_token"], "X-Organization-ID": account["organization_id"]}
        project = await client.post("/api/v1/projects", headers=headers, json={"name": label})
        accounts.append((headers, f"/api/v1/projects/{project.json()['id']}/reports"))

    async def upload(headers, url):
        return await client.post(url, headers=headers, files={"file": ("report.json", fixture.read_bytes())})

    first, second = accounts
    forged = {**first[0], "X-Organization-ID": second[0]["X-Organization-ID"]}
    assert (await upload(forged, second[1])).status_code == 403
    for _ in range(2):
        assert (await upload(*first)).status_code == 201
    response = await upload(*first)
    assert response.status_code == 429 and response.headers["Retry-After"] == "60"
    for _ in range(2):
        assert (await upload(*second)).status_code == 201


@pytest.mark.asyncio
async def test_large_upload_rejected_before_limiter(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/projects/00000000-0000-0000-0000-000000000001/reports",
        headers={"Content-Length": str(12 * 1024 * 1024)},
    )
    assert response.status_code == 413


@pytest.mark.asyncio
async def test_source_uses_asgi_peer_not_forwarded_header(client: AsyncClient) -> None:
    for attempt in range(9):
        response = await client.post(
            "/api/v1/auth/register", content=b"{",
            headers={"Content-Type": "application/json", "X-Forwarded-For": f"192.0.2.{attempt + 1}"},
        )
        assert response.status_code == (422 if attempt < 8 else 429)
