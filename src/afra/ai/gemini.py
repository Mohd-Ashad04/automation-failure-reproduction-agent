"""Opt-in Gemini REST adapter. Transport errors carry only application error codes."""

import json
import re

import httpx
from pydantic import SecretStr

from afra.ai.contracts import HypothesisBatch, ProviderInput, ProviderResponse, Usage
from afra.ai.providers import SYSTEM_PROMPT, ProviderError
from afra.evidence.redaction import MASK, redact

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/"
MAX_RESPONSE_BYTES = 65536
INSTRUCTIONS = (
    SYSTEM_PROMPT
    + " Deterministic findings are symptom classifications. Historical similarity does not establish cause."
    + " Explain uncertainty and distinguish observations from hypotheses. Return this JSON structure: "
    + json.dumps(HypothesisBatch.model_json_schema(), separators=(",", ":"))
)


def _context(payload: ProviderInput) -> dict[str, object]:
    cited = {ref for finding in payload.findings for ref in finding.supporting}
    return {
        "evidence": [
            item.model_dump(include={"id", "field", "value", "nature", "truncated"})
            for item in payload.evidence.items
            if item.id in cited
            or item.field in {"primary_error.message", "primary_error.normalized_message"}
        ],
        "findings": [finding.model_dump() for finding in payload.findings],
        "history": [
            match.model_dump(exclude={"report_id", "failure_id"})
            for match in payload.history.matches
        ],
        "missing_evidence": payload.evidence.missing,
    }


class GeminiProvider:
    def __init__(
        self,
        model: str,
        api_key: str,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required when Gemini is selected")
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,512}", api_key):
            raise ValueError("Invalid GEMINI_API_KEY format")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", model) or api_key in model:
            raise ValueError("AFRA_LLM_MODEL must be a Gemini model ID")
        self.model = model
        self._api_key = SecretStr(api_key)
        self.timeout = timeout
        self.transport = transport

    async def generate(self, payload: ProviderInput) -> ProviderResponse:
        key = self._api_key.get_secret_value()
        context = json.dumps(redact(_context(payload)), ensure_ascii=False).replace(key, MASK)
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.timeout,
                    trust_env=False,
                    follow_redirects=False,
                    transport=self.transport,
                ) as client,
                client.stream(
                    "POST",
                    ENDPOINT + self.model + ":generateContent",
                    headers={"x-goog-api-key": key, "Accept-Encoding": "identity"},
                    json={
                        "systemInstruction": {"parts": [{"text": INSTRUCTIONS}]},
                        "contents": [{"role": "user", "parts": [{"text": context}]}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "maxOutputTokens": 2048,
                            "candidateCount": 1,
                        },
                    },
                ) as response,
            ):
                if response.status_code == 429:
                    raise ProviderError("PROVIDER_RATE_LIMITED")
                if response.status_code in {401, 403}:
                    raise ProviderError("PROVIDER_AUTH_FAILED")
                response.raise_for_status()
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise ProviderError("INVALID_PROVIDER_OUTPUT")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ProviderError("PROVIDER_OUTPUT_TOO_LARGE")
                    body.extend(chunk)
            return _decode(body, self.model, key)
        except httpx.TimeoutException:
            raise ProviderError("PROVIDER_TIMEOUT") from None
        except httpx.HTTPError:
            raise ProviderError("PROVIDER_UNAVAILABLE") from None
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ProviderError("INVALID_PROVIDER_OUTPUT") from None


def _decode(body: bytearray, model: str, key: str) -> ProviderResponse:
    response = json.loads(body)
    candidates = response["candidates"]
    if (
        not isinstance(candidates, list)
        or len(candidates) != 1
        or not isinstance(candidates[0], dict)
    ):
        raise ProviderError("INVALID_PROVIDER_OUTPUT")
    candidate = candidates[0]
    if candidate.get("finishReason") != "STOP":
        raise ProviderError("INVALID_PROVIDER_OUTPUT")
    parts = candidate["content"]["parts"]
    if (
        not isinstance(parts, list)
        or not parts
        or any(
            not isinstance(part, dict)
            or not isinstance(part.get("text"), str)
            or not part.keys() <= {"text", "thought", "thoughtSignature"}
            for part in parts
        )
    ):
        raise ProviderError("INVALID_PROVIDER_OUTPUT")
    content = "".join(part["text"] for part in parts if part.get("thought") is not True)
    # Check decoded JSON too, since a response may escape characters in a credential.
    if len(content) > 32000:
        raise ProviderError("PROVIDER_OUTPUT_TOO_LARGE")
    if key in json.dumps(json.loads(content), ensure_ascii=False):
        raise ProviderError("INVALID_PROVIDER_OUTPUT")
    usage = response.get("usageMetadata", {})
    if not isinstance(usage, dict):
        raise ProviderError("INVALID_PROVIDER_OUTPUT")
    return ProviderResponse(
        provider="gemini/" + model,
        content=content,
        usage=Usage(
            input_units=usage.get("promptTokenCount"),
            output_units=usage.get("candidatesTokenCount"),
            unit="tokens" if usage else "not_reported",
        ),
    )
