"""Exercise a running private deployment using only fresh synthetic accounts."""

import asyncio
import json
import socket
import ssl
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".afra_private"


async def main():
    context = ssl.create_default_context(cafile=str(STATE / "tls.crt"))
    async with httpx.AsyncClient(
        base_url="https://localhost:8443", verify=context, trust_env=False
    ) as client:
        for endpoint in ("health", "health/ready"):
            assert (await client.get("/api/v1/" + endpoint)).status_code == 200
        assert (await client.get("/docs")).status_code == 404
        assert (
            await client.get("/api/v1/projects", headers={"X-Organization-ID": str(uuid4())})
        ).status_code == 401
        assert (
            await client.get("/api/v1/health", headers={"Host": "external.invalid"})
        ).status_code == 400
        accounts = []
        for label in ("a", "b"):
            payload = {
                "email": uuid4().hex + "@example.com",
                "password": "synthetic-private-test-password",
                "organization_name": "private-smoke-" + label,
            }
            assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 202
            login = await client.post(
                "/api/v1/auth/login", json={k: payload[k] for k in ("email", "password")}
            )
            assert login.status_code == 200
            credentials = login.json()
            headers = {
                "Authorization": "Bearer " + credentials["access_token"],
                "X-Organization-ID": credentials["organization_id"],
            }
            project = await client.post(
                "/api/v1/projects", json={"name": "synthetic"}, headers=headers
            )
            assert project.status_code == 201
            accounts.append((headers, project.json()["id"]))
        first, second = accounts
        report = (ROOT / "tests/fixtures/real_playwright_report.json").read_bytes()
        uploaded = await client.post(
            "/api/v1/projects/" + first[1] + "/reports",
            headers=first[0],
            files={"file": ("synthetic.json", report)},
        )
        assert uploaded.status_code == 201
        report_id = uploaded.json()["id"]
        assert (
            await client.get("/api/v1/reports/" + report_id, headers=second[0])
        ).status_code == 404
        forged = {**second[0], "X-Organization-ID": first[0]["X-Organization-ID"]}
        assert (await client.get("/api/v1/projects", headers=forged)).status_code == 403
        investigation = await client.post(
            f"/api/v1/reports/{report_id}/investigations", headers=first[0],
            json={"request_id": str(uuid4()), "failure_id": uploaded.json()["failures"][0]["id"]},
        )
        assert investigation.status_code == 201
        run = investigation.json()
        assert run["status"] == "awaiting_approval" and run["document"]["results"] == []
        base = "/api/v1/investigations/" + run["id"]
        assert (await client.get(base, headers=second[0])).status_code == 404
        executed = await client.post(base + "/execute", headers=first[0], json={
            "approved": True, "experiment_ids": [p["id"] for p in run["document"]["plans"]],
        })
        assert executed.status_code == 200 and executed.json()["status"] == "completed"
        assert executed.json()["document"]["evaluation"]["verdict"] == "INCONCLUSIVE"
        assert (await client.get(base + "/report", headers=first[0])).json()["provisional"] is False
        # Login identity quota spans separate connections and does not depend on account existence.
        bad = {"email": uuid4().hex + "@example.com", "password": "synthetic-invalid"}
        for _ in range(12):
            assert (await client.post("/api/v1/auth/login", json=bad)).status_code == 401
        denied = await client.post("/api/v1/auth/login", json=bad)
        assert denied.status_code == 429 and int(denied.headers["Retry-After"]) > 0
        print(
            "HTTPS API verified: health/readiness, authentication, signed tenant access, isolation, ingestion, approved investigation workflow and throttling."
        )
    values = dotenv_values(STATE / "runtime.env")
    for key, role in (
        ("AFRA_DATABASE_URL", "afra_runtime"),
        ("AFRA_AUTH_DATABASE_URL", "afra_auth"),
        ("AFRA_RATE_LIMIT_DATABASE_URL", "afra_limiter"),
    ):
        url = make_url(values[key])
        assert (url.host, url.port, url.database) == ("127.0.0.1", 55432, "afra_private")
        engine = create_async_engine(url, hide_parameters=True)
        try:
            async with engine.connect() as c:
                assert await c.scalar(text("SELECT session_user")) == role
                with_error = False
                try:
                    async with c.begin_nested():
                        await c.execute(text("SELECT secret FROM afra_security.signing_key"))
                except DBAPIError as exc:
                    assert exc.orig.sqlstate == "42501"
                    with_error = True
                assert with_error
                if role == "afra_runtime":
                    await c.execute(
                        text("SELECT set_config('afra.organization_id',:org,true)"),
                        {"org": first[0]["X-Organization-ID"]},
                    )
                    assert await c.scalar(text("SELECT count(*) FROM projects")) == 0
        finally:
            await engine.dispose()
    # Check the machine's non-loopback interface cannot reach this deployment.
    interfaces = {
        entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(), 8443, socket.AF_INET)
    }
    checked = 0
    for address in interfaces:
        if address.startswith("127."):
            continue
        try:
            connection = socket.create_connection((address, 8443), timeout=2)
        except OSError:
            checked += 1
        else:
            connection.close()
            raise AssertionError("Non-loopback service exposure")
    assert checked, "No non-loopback interface available for exposure check"
    print(
        "Database role and arbitrary runtime GUC forgery checks passed; non-loopback connection attempts denied."
    )
    # Write only non-secret verification evidence.
    (STATE / "smoke-result.json").write_text(
        json.dumps(
            {"https": True, "isolation": True, "rate_limit": True, "non_loopback_denied": True}
        )
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception:  # noqa: BLE001 - keep sensitive HTTP/SQL state out of terminal output.
        raise SystemExit(
            "Private smoke verification failed; response/credential details withheld."
        ) from None
