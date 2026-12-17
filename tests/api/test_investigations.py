"""API workflow, tenant isolation, approval, retrieval and bounded retries."""

import json
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from afra.ai.providers import MockModelProvider, ProviderError, ProviderGateway
from afra.api.app import create_app
from afra.db.models import Base, Investigation, OrganizationMembership, OrganizationRole
from afra.db.rate_limits import sqlite_metadata
from afra.db.session import get_session


@pytest_asyncio.fixture
async def context(monkeypatch):
    monkeypatch.setenv("AFRA_LLM_PROVIDER", "mock")
    monkeypatch.setenv("AFRA_LLM_MODEL", "mock-v1")
    monkeypatch.setenv("AFRA_JWT_SECRET", "synthetic-signing-key-" * 3)
    monkeypatch.setenv("AFRA_JWT_ISSUER", "test")
    monkeypatch.setenv("AFRA_JWT_AUDIENCE", "test")
    for name in ("REGISTER", "LOGIN"):
        monkeypatch.setenv("AFRA_RATE_LIMIT_" + name, "1000,1000,1000")
    for name in ("UPLOAD", "INVESTIGATE"):
        monkeypatch.setenv("AFRA_RATE_LIMIT_" + name, "1000,1000,1000,1000")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")

    @event.listens_for(engine.sync_engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(sqlite_metadata.create_all)
    app = create_app(engine)

    async def sessions():
        async with factory() as session, session.begin():
            yield session

    app.dependency_overrides[get_session] = sessions
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, app, factory
    await engine.dispose()


async def account(client, name):
    credentials = {"email": name + "@example.com", "password": "synthetic-password-long"}
    assert (
        await client.post("/api/v1/auth/register", json={**credentials, "organization_name": name})
    ).status_code == 202
    token = (await client.post("/api/v1/auth/login", json=credentials)).json()
    return {
        "Authorization": "Bearer " + token["access_token"],
        "X-Organization-ID": token["organization_id"],
    }


async def upload(client, headers, project=None):
    if project is None:
        project = (
            await client.post("/api/v1/projects", headers=headers, json={"name": "synthetic"})
        ).json()["id"]
    response = await client.post(
        f"/api/v1/projects/{project}/reports",
        headers=headers,
        files={
            "file": ("report.json", Path("tests/fixtures/real_playwright_report.json").read_bytes())
        },
    )
    assert response.status_code == 201
    return project, response.json()


@pytest.mark.asyncio
async def test_full_api_workflow_history_idempotency_and_scope(context):
    client, _app, factory = context
    a, b = await account(client, "a"), await account(client, "b")
    project, historical = await upload(client, a)
    _, foreign_project = await upload(client, a)
    _, foreign_org = await upload(client, b)
    _, source = await upload(client, a, project)
    url = f"/api/v1/reports/{source['id']}/investigations"
    payload = {"request_id": str(uuid4()), "failure_id": source["failures"][0]["id"]}
    assert (
        await client.post(url, json=payload, headers={"X-Organization-ID": a["X-Organization-ID"]})
    ).status_code == 401
    assert (await client.post(url, json=payload, headers=b)).status_code == 404
    created = await client.post(url, json=payload, headers=a)
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["status"] == "awaiting_approval"
    assert run["document"]["diagnosis_status"] == "completed" and run["document"]["findings"]
    assert run["document"]["results"] == []
    matches = run["document"]["history"]["matches"]
    assert matches and all(m["report_id"] == historical["id"] for m in matches)
    assert not {foreign_project["id"], foreign_org["id"]} & {m["report_id"] for m in matches}
    assert (await client.post(url, json=payload, headers=a)).json()["id"] == run["id"]
    base = "/api/v1/investigations/" + run["id"]
    for suffix in ("", "/status", "/report", "/experiments"):
        assert (await client.get(base + suffix, headers=b)).status_code == 404
        assert (await client.get(base + suffix, headers=a)).status_code == 200
        assert (
            await client.get(
                base + suffix, headers={**b, "X-Organization-ID": a["X-Organization-ID"]}
            )
        ).status_code == 403
    approval = {"approved": True, "experiment_ids": [p["id"] for p in run["document"]["plans"]]}
    assert (
        await client.post(base + "/execute", headers=a, json={**approval, "approved": False})
    ).status_code == 422
    assert (
        await client.post(
            base + "/execute", headers=a, json={**approval, "experiment_ids": ["arbitrary-command"]}
        )
    ).status_code == 422
    assert (await client.post(base + "/execute", headers=b, json=approval)).status_code == 404
    executed = await client.post(base + "/execute", headers=a, json=approval)
    assert executed.status_code == 200, executed.text
    final = executed.json()
    assert final["status"] == "completed" and len(final["document"]["results"]) == 4
    assert final["document"]["evaluation"]["verdict"] == "INCONCLUSIVE"
    replay = (await client.post(base + "/execute", headers=a, json=approval)).json()
    assert replay["document"]["results"] == final["document"]["results"]
    assert (await client.post(base + "/cancel", headers=a)).status_code == 409
    async with factory() as session:
        assert len((await session.scalars(select(Investigation))).all()) == 1


@pytest.mark.asyncio
async def test_roles_cancellation_and_retry_budget(context):
    client, app, factory = context
    headers = await account(client, "owner")
    _, source = await upload(client, headers)

    class Unavailable:
        async def generate(self, payload):
            raise ProviderError("PROVIDER_UNAVAILABLE")

    app.state.investigation_provider = ProviderGateway(Unavailable())
    created = (
        await client.post(
            f"/api/v1/reports/{source['id']}/investigations",
            headers=headers,
            json={"request_id": str(uuid4()), "failure_id": source["failures"][0]["id"]},
        )
    ).json()
    assert (
        created["status"] == "failed"
        and created["document"]["stages"][2]["error_code"] == "PROVIDER_UNAVAILABLE"
    )
    base = "/api/v1/investigations/" + created["id"]
    async with factory() as s, s.begin():
        await s.execute(update(OrganizationMembership).values(role=OrganizationRole.MEMBER))
    for suffix, body in (
        ("/retry", None),
        ("/cancel", None),
        ("/execute", {"approved": True, "experiment_ids": ["bad"]}),
    ):
        assert (await client.post(base + suffix, headers=headers, json=body)).status_code == 403
    async with factory() as s, s.begin():
        await s.execute(update(OrganizationMembership).values(role=OrganizationRole.ADMIN))
    for attempt in (2, 3):
        retry = await client.post(base + "/retry", headers=headers)
        assert retry.status_code == 200 and retry.json()["attempts"] == attempt
    assert (await client.post(base + "/retry", headers=headers)).status_code == 409
    assert (await client.post(base + "/cancel", headers=headers)).json()["status"] == "cancelled"
    assert (await client.post(base + "/retry", headers=headers)).status_code == 409


@pytest.mark.asyncio
async def test_database_source_integrity_and_retry_recovery(context):
    client, app, factory = context
    a, b = await account(client, "a"), await account(client, "b")
    _, first = await upload(client, a)
    _, second = await upload(client, a)
    _, foreign = await upload(client, b)

    class FailsOnce:
        async def generate(self, payload):
            raise ProviderError("PROVIDER_UNAVAILABLE")

    app.state.investigation_provider = ProviderGateway(FailsOnce())
    request_id = str(uuid4())
    path = f"/api/v1/reports/{first['id']}/investigations"
    body = {"request_id": request_id, "failure_id": first["failures"][0]["id"]}
    run = (await client.post(path, headers=a, json=body)).json()
    assert run["status"] == "failed"
    assert run["document"]["diagnosis_status"] == "unavailable"
    assert run["document"]["report"]["deterministic_findings"] == run["document"]["findings"]
    app.state.investigation_provider = ProviderGateway(MockModelProvider())
    recovered = await client.post(f"/api/v1/investigations/{run['id']}/retry", headers=a)
    assert recovered.status_code == 200 and recovered.json()["status"] == "awaiting_approval"
    assert recovered.json()["document"]["diagnosis_status"] == "completed"
    assert recovered.json()["document"]["findings"] == run["document"]["findings"]
    async with factory() as session, session.begin():
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                await session.execute(
                    update(Investigation)
                    .where(Investigation.id == run["id"])
                    .values(report_id=foreign["id"], failure_id=foreign["failures"][0]["id"])
                )
        await session.execute(
            update(OrganizationMembership)
            .where(OrganizationMembership.organization_id == a["X-Organization-ID"])
            .values(role=OrganizationRole.MEMBER)
        )
    # Members can investigate but cannot approve. Owner role is not needed for analysis.
    member = await client.post(path, headers=a, json={**body, "request_id": str(uuid4())})
    assert member.status_code == 201 and member.json()["status"] == "awaiting_approval"
    assert (
        await client.post(
            f"/api/v1/reports/{second['id']}/investigations",
            headers=a,
            json={**body, "failure_id": second["failures"][0]["id"]},
        )
    ).status_code == 409


@pytest.mark.asyncio
async def test_investigation_shared_quota_precedes_provider_and_parsing(context):
    from dataclasses import replace

    client, app, _factory = context
    headers = await account(client, "limited")
    _, source = await upload(client, headers)
    limiter = app.state.rate_limiter
    limiter.settings = replace(
        limiter.settings, policies={**limiter.settings.policies, "investigate": (100, 1, 10, 10)}
    )
    path = f"/api/v1/reports/{source['id']}/investigations"
    body = {"request_id": str(uuid4()), "failure_id": source["failures"][0]["id"]}
    assert (await client.post(path, headers=headers, json=body)).status_code == 201
    denied = await client.post(path, headers=headers, content=b"not-json")
    assert denied.status_code == 429 and "Retry-After" in denied.headers


@pytest.mark.asyncio
async def test_existing_foreign_citation_rejected_and_findings_persist(context):
    client, app, _factory = context
    first = await account(client, "first")
    second = await account(client, "second")
    _, foreign = await upload(client, second)

    async def create(source, headers):
        return await client.post(
            f"/api/v1/reports/{source['id']}/investigations",
            headers=headers,
            json={"request_id": str(uuid4()), "failure_id": source["failures"][0]["id"]},
        )

    foreign_run = (await create(foreign, second)).json()
    foreign_id = foreign_run["document"]["evidence"]["items"][0]["id"]

    class ForeignCitationProvider:
        async def generate(self, payload):
            response = await MockModelProvider().generate(payload)
            content = json.loads(response.content)
            content["hypotheses"][0]["supporting"] = [foreign_id]
            return response.model_copy(update={"content": json.dumps(content)})

    app.state.investigation_provider = ProviderGateway(ForeignCitationProvider())
    _, local = await upload(client, first)
    run = (await create(local, first)).json()
    path = "/api/v1/investigations/" + run["id"]
    assert run["status"] == "failed"
    assert run["document"]["stages"][2]["error_code"] == "INVALID_EVIDENCE_REFERENCE"
    assert (await client.get(path + "/status", headers=first)).json()[
        "diagnosis_status"
    ] == "rejected"
    report_response = await client.get(path + "/report", headers=first)
    assert report_response.json()["report"]["deterministic_findings"] == run["document"]["findings"]
    assert foreign_id not in report_response.text
    assert (await client.get(path + "/report", headers=second)).status_code == 404
