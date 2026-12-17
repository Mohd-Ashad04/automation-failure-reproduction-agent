"""Classifications describe recorded symptoms, with stable owned citations."""

import pytest

from afra.ai.contracts import FailureInput, InvestigationDocument
from afra.ai.diagnostics import classify
from afra.ai.evidence import extract


def findings(message, category="unknown"):
    source = FailureInput(
        failure_id="synthetic-failure",
        report_id="synthetic-report",
        category=category,
        signature_hash=None,
        failure_mode_hash=None,
        evidence={"primary_error": {"message": message, "category": category}},
    )
    evidence = extract(source)
    result = classify(source.failure_id, evidence)
    assert result == classify(source.failure_id, evidence)
    assert all(
        ref in {item.id for item in evidence.items} for item in result for ref in item.supporting
    )
    return result


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("TimeoutError: locator.click: Timeout 3000ms exceeded", {"timeout"}),
        ("locator resolved to 0 elements", {"locator_resolution"}),
        ("strict mode violation: resolved to 12 elements", {"strict_mode"}),
        ("Expected: 200\nReceived: 503", {"assertion"}),
        ("page.goto: navigation interrupted", {"navigation"}),
        ("Target page, context or browser has been closed", {"execution_interruption"}),
        ("net::ERR_CONNECTION_REFUSED", {"network"}),
        ("page.goto: net::ERR_CONNECTION_RESET", {"navigation", "network"}),
        ("expect(locator).toBeVisible: Timeout 2000ms exceeded", {"assertion", "timeout"}),
    ],
)
def test_explicit_signals(message, expected):
    result = findings(message)
    assert {item.category for item in result} == expected
    assert all(item.certainty == "explicit_signal" and item.supporting for item in result)
    if len(result) > 1:
        assert all(
            any("order is unknown" in limit for limit in item.limitations) for item in result
        )


def test_missing_unknown_truncated_and_normalized_label():
    no_message = findings(None)
    assert no_message[0].category == "insufficient_evidence" and no_message[0].supporting == ()
    assert findings("  ")[0].category == "insufficient_evidence"
    assert findings("unexpected diagnostic")[0].category == "unknown"
    fallback = findings(None, "navigation_failure")
    assert [(item.category, item.certainty) for item in fallback] == [
        ("navigation", "normalized_label"),
        ("insufficient_evidence", "insufficient"),
    ]
    assert {item.category for item in findings("Timeout " + "x" * 2001)} == {
        "timeout",
        "insufficient_evidence",
    }


def test_task010_document_loads_with_no_invented_diagnosis_state():
    legacy = InvestigationDocument.model_validate(
        {"stages": [{"name": "hypotheses", "status": "completed"}]}
    )
    assert legacy.findings == () and legacy.diagnosis_status is None


def test_google_api_key_pattern_is_redacted_before_classifying():
    key_shaped_canary = "AIza" + "0_" * 17 + "-"
    source = FailureInput(
        failure_id="synthetic",
        report_id="synthetic",
        category="unknown",
        signature_hash=None,
        failure_mode_hash=None,
        evidence={"primary_error": {"message": f"Timeout using {key_shaped_canary}"}},
    )
    evidence = extract(source)
    assert key_shaped_canary not in evidence.model_dump_json()
    assert classify(source.failure_id, evidence)[0].category == "timeout"
