"""Private configuration, ingress boundaries and operational disclosure checks."""

import json
import logging
import os

import asyncpg
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine

from afra.api.app import create_app
from afra.api.operations import SafeJSONFormatter
from afra.deployment import DeploymentSettings


@pytest.fixture
def private_environment(monkeypatch):
    values = {
        "AFRA_ENV": "private",
        "AFRA_ALLOWED_HOSTS": "localhost,127.0.0.1",
        "AFRA_CORS_ORIGINS": "https://localhost:8443",
        "AFRA_JWT_SECRET": "synthetic-jwt-" * 4,
        "AFRA_RATE_LIMIT_SECRET": "synthetic-limiter-" * 4,
        "AFRA_JWT_ISSUER": "private-test",
        "AFRA_JWT_AUDIENCE": "private-test",
        "AFRA_RATE_LIMIT_ENABLED": "true",
    }
    for key, role in [
        ("AFRA_DATABASE_URL", "afra_runtime"),
        ("AFRA_AUTH_DATABASE_URL", "afra_auth"),
        ("AFRA_RATE_LIMIT_DATABASE_URL", "afra_limiter"),
    ]:
        values[key] = f"postgresql+asyncpg://{role}:{role * 4}@127.0.0.1:55432/afra_private"
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("AFRA_MIGRATION_DATABASE_URL", raising=False)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("AFRA_DATABASE_URL", ""),
        ("AFRA_DATABASE_URL", "sqlite+aiosqlite:///:memory:"),
        ("AFRA_AUTH_DATABASE_URL", "invalid-secret-marker"),
        ("AFRA_ALLOWED_HOSTS", "*"),
        ("AFRA_CORS_ORIGINS", "*"),
        ("AFRA_CORS_ORIGINS", "https://evil.example"),
        ("AFRA_JWT_SECRET", "short"),
        ("AFRA_RATE_LIMIT_ENABLED", "false"),
        ("AFRA_MIGRATION_DATABASE_URL", "secret-marker"),
        ("AFRA_JWT_ISSUER", ""),
        (
            "AFRA_DATABASE_URL",
            "postgresql+asyncpg://afra_runtime:synthetic-password-only-for-testing@127.0.0.1:5432/afra_dev",
        ),
    ],
)
def test_private_configuration_fails_closed(private_environment, monkeypatch, key, value):
    if value.endswith("/afra_dev"):
        # Keep all three targets consistent, reproducing the inherited-target bypass.
        for variable in (
            "AFRA_DATABASE_URL",
            "AFRA_AUTH_DATABASE_URL",
            "AFRA_RATE_LIMIT_DATABASE_URL",
        ):
            monkeypatch.setenv(
                variable, os.environ[variable].replace(":55432/afra_private", ":5432/afra_dev")
            )
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError) as error:
        DeploymentSettings.from_environment()
    assert "secret-marker" not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OSError, asyncpg.InvalidPasswordError])
async def test_private_hosts_cors_docs_and_correlation(private_environment, monkeypatch, failure):
    from afra.api import operations

    async def offline(*args, **kwargs):
        raise failure("synthetic secret connection error")

    monkeypatch.setattr(operations, "probe", offline)
    engine = create_async_engine(os.environ["AFRA_DATABASE_URL"])
    app = create_app(engine)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://localhost:8443"
        ) as client:
            response = await client.get(
                "/api/v1/health?token=never-log", headers={"X-Request-ID": "untrusted"}
            )
            assert response.json() == {"status": "ok"}
            assert len(response.headers["X-Request-ID"]) == 32
            assert response.headers["X-Request-ID"] != "untrusted"
            for path in ("/docs", "/redoc", "/openapi.json"):
                assert (await client.get(path)).status_code == 404
            assert (
                await client.get("/api/v1/health", headers={"Host": "evil.example"})
            ).status_code == 400
            headers = {
                "Origin": "https://localhost:8443",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type,X-Organization-ID",
            }
            allowed = await client.options("/api/v1/projects", headers=headers)
            assert allowed.status_code == 200
            assert allowed.headers["Access-Control-Allow-Origin"] == "https://localhost:8443"
            assert (
                await client.options(
                    "/api/v1/projects", headers={**headers, "Origin": "https://evil.example"}
                )
            ).status_code == 400
            assert (
                await client.options(
                    "/api/v1/projects",
                    headers={**headers, "Access-Control-Request-Method": "DELETE"},
                )
            ).status_code == 400
            failed = await client.get("/api/v1/health/ready")
            assert failed.status_code == 503 and failed.json() == {"status": "unavailable"}
    finally:
        await engine.dispose()
        await app.state.rate_limiter.store.engine.dispose()


def test_logs_never_format_secret_payloads():
    record = logging.LogRecord(
        "uvicorn.error", logging.ERROR, "", 0, "password=%s", ("never-log",), None
    )
    record.exc_text = "secret exception content"
    rendered = SafeJSONFormatter().format(record)
    assert "never-log" not in rendered and "secret exception" not in rendered
    assert json.loads(rendered)["event"] == "service_event"
    record.msg = {"password": "dict-secret"}
    record.request_id = "untrusted-secret"
    record.status = object()
    rendered = SafeJSONFormatter().format(record)
    assert "secret" not in rendered and "status" not in json.loads(rendered)


def test_private_does_not_load_development_dotenv(monkeypatch):
    from afra import config

    monkeypatch.setenv("AFRA_ENV", "private")

    def forbidden(*args, **kwargs):
        pytest.fail("Development environment loaded")

    monkeypatch.setattr(config, "load_dotenv", forbidden)
    config.load_environment()
