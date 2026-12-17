"""Gemini REST compatibility and safe outcomes using mocked HTTP only."""

import json

import httpx
import pytest

from afra.ai.contracts import FailureInput, HistoricalMatch, ProviderInput, RetrievalResult
from afra.ai.evidence import extract
from afra.ai.gemini import GeminiProvider
from afra.ai.providers import MockModelProvider, ProviderGateway, configured_provider
from afra.ai.workflow import analyze

KEY = "synthetic-adapter-key"
MODEL = "configured-gemini-model"
HISTORY = RetrievalResult(
    matches=(
        HistoricalMatch(
            failure_id="internal-history-failure",
            report_id="internal-history-report",
            method="signature",
            score=1,
            reasons=("Matching signature",),
            message_similarity=1,
            stack_similarity=0,
            environment="unknown",
        ),
    ),
    considered=1,
)
SOURCE = FailureInput(
    failure_id="internal-failure-id",
    report_id="internal-report-id",
    category="timeout",
    signature_hash=None,
    failure_mode_hash=None,
    evidence={
        "primary_error": {"message": "Timeout 3000ms exceeded"},
        "file": "internal-path",
        "stderr": "unrelated-stderr",
        "attachments": [{"path": "unrelated-attachment"}],
    },
)


def adapter(handler):
    return ProviderGateway(GeminiProvider(MODEL, KEY, 1, httpx.MockTransport(handler)))


def completion(content, finish="STOP"):
    return httpx.Response(
        200,
        json={
            "candidates": [{"finishReason": finish, "content": {"parts": [{"text": content}]}}],
            "usageMetadata": {"promptTokenCount": 20, "candidatesTokenCount": 50},
        },
    )


def test_provider_configuration(monkeypatch):
    for name in ("AFRA_LLM_PROVIDER", "AFRA_LLM_MODEL", "AFRA_AI_PROVIDER", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert isinstance(configured_provider().provider, MockModelProvider)
    monkeypatch.setenv("AFRA_AI_PROVIDER", "mock")
    monkeypatch.setenv("AFRA_LLM_PROVIDER", "gemini")
    monkeypatch.setenv("AFRA_LLM_MODEL", MODEL)
    with pytest.raises(ValueError, match="GEMINI_API_KEY is required"):
        configured_provider()
    monkeypatch.setenv("GEMINI_API_KEY", KEY)
    assert isinstance(configured_provider().provider, GeminiProvider)
    monkeypatch.setenv("AFRA_LLM_MODEL", "https://outside.invalid/model")
    with pytest.raises(ValueError, match="AFRA_LLM_MODEL"):
        configured_provider()


@pytest.mark.asyncio
async def test_request_minimizes_evidence_and_returns_validated_diagnosis(caplog):
    source = SOURCE.model_copy(
        update={
            "evidence": {
                **SOURCE.evidence,
                "primary_error": {
                    "message": f"Timeout 3000ms exceeded {KEY}; Authorization: Bearer synthetic-bearer"
                },
            }
        }
    )
    mock = await MockModelProvider().generate(
        ProviderInput(evidence=extract(source), history=HISTORY, source_category="timeout")
    )

    def response(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.url.path.endswith(f"/{MODEL}:generateContent") and not request.url.query
        assert request.headers["x-goog-api-key"] == KEY
        body = json.loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        assert "tools" not in body
        assert "Timeout 3000ms exceeded" not in str(body["systemInstruction"])
        context = json.loads(body["contents"][0]["parts"][0]["text"])
        assert context["findings"][0]["category"] == "timeout"
        assert len(context["history"]) == 1 and context["history"][0]["method"] == "signature"
        assert all(
            value.encode() not in request.content
            for value in (KEY, "synthetic-bearer", "internal-", "unrelated-")
        )
        return completion(mock.content)

    doc = await analyze(source, HISTORY, adapter(response))
    assert doc.diagnosis_status == "completed" and doc.provider == "gemini/" + MODEL
    assert doc.usage.output_units == 50 and doc.hypotheses is not None
    assert KEY not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "code", "state"),
    [
        ("timeout", "PROVIDER_TIMEOUT", "unavailable"),
        ("connection", "PROVIDER_UNAVAILABLE", "unavailable"),
        ("429", "PROVIDER_RATE_LIMITED", "unavailable"),
        ("403", "PROVIDER_AUTH_FAILED", "unavailable"),
        ("302", "PROVIDER_UNAVAILABLE", "unavailable"),
        ("broken-envelope", "INVALID_PROVIDER_OUTPUT", "rejected"),
        ("broken-json", "INVALID_PROVIDER_OUTPUT", "rejected"),
        ("wrong-schema", "INVALID_STAGE_OUTPUT", "rejected"),
        ("incomplete", "INVALID_PROVIDER_OUTPUT", "rejected"),
        ("oversized", "PROVIDER_OUTPUT_TOO_LARGE", "rejected"),
        ("echoed-secret", "INVALID_PROVIDER_OUTPUT", "rejected"),
        ("tool-call", "INVALID_PROVIDER_OUTPUT", "rejected"),
    ],
)
async def test_failure_preserves_findings_without_mock_fallback(failure, code, state, caplog):
    calls = 0

    def response(request):
        nonlocal calls
        calls += 1
        if failure == "timeout":
            raise httpx.ReadTimeout(KEY, request=request)
        if failure == "connection":
            raise httpx.ConnectError(KEY, request=request)
        if failure.isnumeric():
            return httpx.Response(
                int(failure), text=KEY, headers={"Location": "https://outside.invalid/"}
            )
        if failure == "broken-envelope":
            return httpx.Response(200, json={"candidates": [None]})
        if failure == "tool-call":
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"functionCall": {"name": "synthetic"}}]},
                        }
                    ]
                },
            )
        if failure == "oversized":
            return httpx.Response(200, content=b"x" * 65537)
        if failure == "incomplete":
            return completion("{}", finish="MAX_TOKENS")
        if failure == "echoed-secret":
            return completion(json.dumps({"message": KEY}).replace("s", r"\u0073"))
        return completion("not-json" if failure == "broken-json" else '{"hypotheses": []}')

    doc = await analyze(SOURCE, HISTORY, adapter(response))
    assert calls == 1 and doc.diagnosis_status == state
    assert doc.stages[2].error_code == code and doc.stages[2].status == "failed"
    assert doc.findings[0].category == "timeout" and doc.report["diagnosis_status"] == state
    assert doc.hypotheses is None and doc.plans == ()
    assert KEY not in doc.model_dump_json() and KEY not in caplog.text
