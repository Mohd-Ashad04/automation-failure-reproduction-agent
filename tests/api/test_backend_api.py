"""API integration tests using an isolated in-memory SQLite database."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from afra.api.app import create_app
from afra.api.routes.projects import _redact
from afra.db.models import Base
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
async def client() -> AsyncIterator[AsyncClient]:
    import os

    os.environ.update(AUTH_ENV)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    app = create_app(engine)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session, session.begin():
            yield session

    app.dependency_overrides[get_session] = override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as test_client:
        yield test_client
    await engine.dispose()


@pytest.mark.asyncio
async def test_projects_are_scoped_by_organization(client: AsyncClient) -> None:
    owner = await client.post("/api/v1/auth/register", json={"email": "Owner@Example.com", "password": "correct-horse-battery", "organization_name": "Team A"})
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
    outsider = await client.post("/api/v1/auth/register", json={"email": "Other@example.com", "password": "another-secure-password", "organization_name": "Team B"})
    other = await client.get("/api/v1/projects", headers={"Authorization": f"Bearer {outsider.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]})
    assert other.status_code == 403


@pytest.mark.asyncio
async def test_upload_normalizes_persists_and_redacts_report(client: AsyncClient) -> None:
    owner = await client.post("/api/v1/auth/register", json={"email": "uploader@example.com", "password": "correct-horse-battery", "organization_name": "Uploads"})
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
    outsider = await client.post("/api/v1/auth/register", json={"email": "outsider@example.com", "password": "another-secure-password", "organization_name": "Other"})
    outsider_headers = {"Authorization": f"Bearer {outsider.json()['access_token']}", "X-Organization-ID": owner.json()["organization_id"]}
    isolated = await client.get(f"/api/v1/reports/{report_id}", headers=outsider_headers)
    assert isolated.status_code == 403
    denied_failures = await client.get(f"/api/v1/reports/{report_id}/failures", headers=outsider_headers)
    assert denied_failures.status_code == 403


@pytest.mark.asyncio
async def test_upload_rejects_malformed_json_with_structured_error(client: AsyncClient) -> None:
    owner = await client.post("/api/v1/auth/register", json={"email": "invalidreport@example.com", "password": "correct-horse-battery", "organization_name": "Uploads"})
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
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    for _ in range(7):
        assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 409
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 429
