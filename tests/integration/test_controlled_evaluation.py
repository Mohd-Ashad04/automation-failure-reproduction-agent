"""Regression boundaries for the offline controlled Playwright benchmark."""

import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

import pytest

from afra.ai.providers import MockModelProvider, ProviderError, ProviderGateway
from evaluation.controlled_v1.benchmark import (
    FIXTURES,
    FROZEN_REPORT_DIGEST,
    benchmark,
    read,
    score,
    verify_labels,
)
from evaluation.controlled_v1.diagnose import diagnose, source_from_report
from evaluation.controlled_v1.oracle import LABELS


def test_capture_matches_witnesses_and_hidden_error_control():
    reports, witnesses = read(FIXTURES / "reports.json"), read(FIXTURES / "witnesses.json")
    verify_labels(reports, witnesses)
    assert sha256(json.dumps(reports, sort_keys=True).encode()).hexdigest() == FROZEN_REPORT_DIGEST
    omitted = deepcopy(reports["P04"])
    omitted["suites"][0]["specs"][0]["tests"][0]["results"][0]["errors"] = []
    assert omitted == reports["P09"]
    witnesses["P03"]["fault"] = 1
    with pytest.raises(ValueError, match="P03: witness mismatch"):
        verify_labels(reports, witnesses)


@pytest.mark.asyncio
async def test_provider_boundary_and_independent_oracle():
    class Recorder(MockModelProvider):
        async def generate(self, payload):
            serialized = payload.model_dump_json()
            assert all(
                label.injection not in serialized and label.confirmed_cause not in serialized
                for label in LABELS.values()
            )
            assert not any(case in serialized for case in LABELS)
            assert not payload.history.matches
            assert all(i.field != "DOM_state" for i in payload.evidence.items)
            return await super().generate(payload)

    gateway = ProviderGateway(Recorder())
    reports = read(FIXTURES / "reports.json")
    rows = {k: await diagnose(source_from_report(k, v), gateway) for k, v in reports.items()}
    altered = dict(LABELS, P02=replace(LABELS["P02"], target="unknown"))
    assert (
        score(rows, LABELS, True)["target_agreement"]["n"]
        == score(rows, altered, True)["target_agreement"]["n"] + 1
    )
    # Reverse execution order with the same provider and compare predictions, excluding the clock.
    for case in reversed(rows):
        result = await diagnose(source_from_report(case, reports[case]), gateway)
        assert result == replace(rows[case], latency_ms=result.latency_ms)


@pytest.mark.asyncio
async def test_default_offline_replay_ignores_configured_provider(monkeypatch):
    monkeypatch.setenv("AFRA_LLM_PROVIDER", "gemini")
    monkeypatch.setattr(
        "evaluation.controlled_v1.benchmark.configured_provider",
        lambda: pytest.fail("Unapproved external provider"),
    )
    results = await benchmark()
    deterministic, mock = results.values()
    assert len(results) == 2
    for case in LABELS:
        assert deterministic["cases"][case]["input_sha256"] == mock["cases"][case]["input_sha256"]
    assert deterministic["target_agreement"]["rate"] is None
    assert mock["completion"]["n"] == mock["completion"]["d"] == 9
    assert mock["target_agreement"]["n"] < mock["completion"]["n"]
    assert mock["symptom_false_positive_rate"]["d"] == 67
    assert mock["usage"]["input"]["tokens"] is None


@pytest.mark.asyncio
async def test_provider_failure_is_neither_abstention_nor_success():
    class Unavailable:
        async def generate(self, payload):
            raise ProviderError("PROVIDER_UNAVAILABLE")

    source = source_from_report("P09", read(FIXTURES / "reports.json")["P09"])
    row = await diagnose(source, ProviderGateway(Unavailable()))
    metrics = score({"P09": row}, {"P09": LABELS["P09"]}, True)
    assert metrics["symptom_agreement"]["rate"] == 1
    assert metrics["unknown_handling"]["rate"] == metrics["completion"]["rate"] == 0
    assert metrics["provider_failure"]["rate"] == 1
    assert metrics["citation_precision"]["rate"] is None


@pytest.mark.asyncio
async def test_optional_gemini_refuses_unapproved_capture(tmp_path):
    (tmp_path / "reports.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="frozen AFRA cohort"):
        await benchmark(tmp_path, gemini_free=True)
