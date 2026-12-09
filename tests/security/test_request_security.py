import json
import time
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from starlette.requests import Request
from starlette.responses import Response

from afra.api.auth.security import AuthConfig, decode_access_token
from afra.api.limits import RequestLimit
from afra.evidence.normalize import normalize_report
from afra.evidence.redaction import redact
from afra.intake.report_loader import parse_report


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("length", "consumed", "status"),
    [(b"100", 0, 413), (None, 2, 413), (b"1", 2, 413), (b"6", 2, 200)],
)
async def test_stream_limit(length, consumed, status):
    chunks = iter([b"abc", b"def"])
    reads = 0
    messages = []
    delivered = []

    async def receive():
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": next(chunks), "more_body": reads == 1}

    async def send(message):
        messages.append(message)

    async def downstream(scope, receive, send):
        async for chunk in Request(scope, receive).stream():
            delivered.append(chunk)
        await Response()(scope, receive, send)

    limit = 6 if status == 200 else 5
    await RequestLimit(downstream, limit)(
        {"type": "http", "headers": [(b"content-length", length)] if length else []}, receive, send
    )
    assert reads == consumed
    assert messages[0]["status"] == status
    if status == 413:
        assert b"def" not in delivered


@pytest.mark.parametrize(
    "invalid", ["expired", "signature", "issuer", "audience", "missing_exp", "missing_sub"]
)
def test_invalid_claims(invalid):
    config = AuthConfig("x" * 48, "afra", "api")
    claims = {
        "sub": str(uuid4()),
        "iat": int(time.time()) - 90,
        "exp": int(time.time()) + 90,
        "iss": "afra",
        "aud": "api",
    }
    if invalid == "expired":
        claims["exp"] = int(time.time()) - 60
    if invalid == "issuer":
        claims["iss"] = "other"
    if invalid == "audience":
        claims["aud"] = "other"
    if invalid.startswith("missing_"):
        del claims[invalid.removeprefix("missing_")]
    token = jwt.encode(
        claims, "z" * 48 if invalid == "signature" else config.secret, algorithm="HS256"
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token, config)


def test_nested_report_secrets():
    from dataclasses import asdict

    path = Path("tests/fixtures/real_playwright_report.json")
    report = json.loads(path.read_bytes())
    failure = next(
        result
        for suite in report["suites"][0]["suites"]
        for spec in suite["specs"]
        for test in spec["tests"]
        for result in test["results"]
        if result["status"] == "failed"
    )
    failure["stdout"] = [
        {
            "text": json.dumps(
                {
                    "diagnostic": "locator timed out",
                    "headers": [{"name": "Authorization", "value": "private-one"}],
                    "payload": {"refreshToken": "private-two", "cookies": ["private-three"]},
                }
            )
        }
    ]
    failure["attachments"] = [{"name": "trace", "body": "private-four"}]
    normalized = normalize_report(parse_report(redact(report), path))
    data = json.dumps(asdict(normalized))
    assert "private-" not in data
    assert "locator timed out" in data
    assert (
        normalized.failures[0].signature
        == normalize_report(parse_report(report, path)).failures[0].signature
    )


def test_adversarial_secret_key_spellings():
    values = {
        "AWS_SECRET_ACCESS_KEY": "synthetic-one",
        "serviceAccountKey": "synthetic-two",
        "database_url": "synthetic-three",
        "credential": "synthetic-four",
        "secretValue": "synthetic-five",
        "nested": [{"name": "X-API-Key", "value": "synthetic-six"}],
        "diagnostic": "locator timed out",
        "stdout": "AWS_SECRET_ACCESS_KEY=synthetic-seven",
    }
    result = redact(values)
    assert "synthetic-" not in json.dumps(result)
    assert result["diagnostic"] == "locator timed out"


def test_embedded_credentials_in_diagnostic_text():
    values = {
        "diagnostic": (
            "connect to postgresql://demo:synthetic-password@db.example.invalid/afra "
            "using AKIAABCDEFGHIJKLMNOP failed"
        )
    }
    result = redact(values)
    assert "synthetic-password" not in str(result)
    assert "AKIAABCDEFGHIJKLMNOP" not in str(result)
    assert "db.example.invalid/afra" in str(result)
