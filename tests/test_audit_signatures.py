"""Adversarial audit tests for failure signature stability and correctness.

Tests the 14 audit scenarios from Task 003A, verifying that:
- Signatures are deterministic and reproducible.
- Test identity (provenance) is separated from failure mode (observable characteristics).
- Volatile fields (timestamps, durations, retries, worker indices) are excluded.
- Meaningful differences in evidence produce different signatures.
- Immutability of source reports is preserved.
- Insufficient evidence is explicitly rejected.
"""

from __future__ import annotations

import json
import pathlib

from afra.evidence.normalize import (
    compute_signature,
    normalize_error,
    normalize_path,
    normalize_report,
    normalize_result,
)
from afra.intake.report_loader import load_report
from afra.models import (
    ErrorLocation,
    ExecutionAttemptIdentity,
    ParsedReport,
    TestError,
    TestIdentity,
    TestInstance,
    TestResult,
    TestSpec,
    TestSuite,
)

FIXTURES_DIR = pathlib.Path(__file__).parent / "fixtures"
REAL_REPORT_PATH = FIXTURES_DIR / "real_playwright_report.json"


# ===================================================================
# Helper: build a minimal failing TestResult with configurable evidence
# ===================================================================


def _make_failing_result(
    *,
    message: str = "Error: expect(locator).toHaveText(expected) failed\n\n"
    "Locator:  locator('#status')\n"
    'Expected: "VALUE_A"\n'
    'Received: "VALUE_B"\n',
    stack: str | None = "Error: ...\n    at tests/verify.spec.js:17:5",
    snippet: str | None = "> 17 | await expect(status).toHaveText('VALUE_A');",
    file: str = "tests/verify.spec.js",
    line: int = 17,
    column: int = 5,
    duration_ms: float = 1500.0,
    retry: int = 0,
    worker_index: int = 0,
    start_time: str = "2025-10-27T14:00:00.000Z",
) -> tuple[TestResult, TestSpec, TestSuite]:
    """Create a minimal failing result with full evidence."""
    err = TestError(
        message=message,
        stack=stack,
        snippet=snippet,
        location=ErrorLocation(file=file, line=line, column=column),
    )
    result = TestResult(
        status="failed",
        duration_ms=duration_ms,
        retry=retry,
        worker_index=worker_index,
        start_time=start_time,
        errors=(err,),
    )
    spec = TestSpec(title="test status display", file=file, line=line - 3)
    suite = TestSuite(title="Status Suite", file=file)
    return result, spec, suite


# ===================================================================
# Audit Case 1: Identical evidence → identical signatures
# ===================================================================


class TestAudit01IdenticalEvidence:
    """Identical evidence must produce identical signatures every time."""

    def test_identical_compute_signature_calls(self) -> None:
        kwargs = {
            "category": "assertion_mismatch",
            "test_title": "test status",
            "file": "tests/verify.spec.js",
            "line": 17,
            "assertion": "toHaveText",
            "locator": "locator('#status')",
            "expected": "VALUE_A",
            "actual": "VALUE_B",
            "headline": "Error: expect(locator).toHaveText(expected) failed",
        }
        sig1 = compute_signature(**kwargs)  # type: ignore[arg-type]
        sig2 = compute_signature(**kwargs)  # type: ignore[arg-type]

        assert sig1.signature_hash == sig2.signature_hash
        assert sig1.canonical_text == sig2.canonical_text
        assert sig1.failure_mode_hash == sig2.failure_mode_hash
        assert sig1.failure_mode_text == sig2.failure_mode_text
        assert sig1.is_sufficient is True
        assert sig2.is_sufficient is True

    def test_identical_normalize_result_calls(self) -> None:
        result, spec, suite = _make_failing_result()
        ev1 = normalize_result(result, spec=spec, suite=suite)
        ev2 = normalize_result(result, spec=spec, suite=suite)

        assert ev1.signature is not None
        assert ev2.signature is not None
        assert ev1.signature.signature_hash == ev2.signature.signature_hash
        assert ev1.signature.failure_mode_hash == ev2.signature.failure_mode_hash


# ===================================================================
# Audit Case 2: Different absolute Windows paths → same signature
# ===================================================================


class TestAudit02PathNormalization:
    """Different absolute paths for the same project-relative file must match."""

    def test_different_windows_absolute_paths(self) -> None:
        """Different absolute paths with the same project-relative path must match
        when root_dir is used to strip the prefix."""
        sig_a = compute_signature(
            category="assertion_mismatch",
            file="C:\\Users\\alice\\project\\tests\\verify.spec.js",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            file="D:\\ci\\workspace\\tests\\verify.spec.js",
            headline="Error: assertion failed",
        )
        # Without root_dir, these are different relative paths after drive stripping
        assert sig_a.signature_hash != sig_b.signature_hash

    def test_same_relative_path_from_different_roots(self) -> None:
        """With root_dir stripping, same relative path produces same signature."""
        p1 = normalize_path(
            "C:\\Users\\alice\\project\\tests\\verify.spec.js",
            root_dir="C:\\Users\\alice\\project",
        )
        p2 = normalize_path(
            "D:\\ci\\workspace\\tests\\verify.spec.js",
            root_dir="D:\\ci\\workspace",
        )
        assert p1 == p2 == "tests/verify.spec.js"

        sig_a = compute_signature(
            category="assertion_mismatch",
            file=p1,
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            file=p2,
            headline="Error: assertion failed",
        )
        assert sig_a.signature_hash == sig_b.signature_hash

    def test_case_insensitive_drive_letter(self) -> None:
        """C: and c: must normalize identically."""
        p1 = normalize_path("C:/project/tests/spec.js")
        p2 = normalize_path("c:/project/tests/spec.js")
        assert p1 == p2

    def test_root_dir_strip_case_insensitive(self) -> None:
        """Root dir with different case drive letter still strips correctly."""
        p1 = normalize_path("C:/Users/dev/project/tests/spec.js", root_dir="c:/Users/dev/project")
        p2 = normalize_path("c:/Users/dev/project/tests/spec.js", root_dir="C:/Users/dev/project")
        assert p1 == "tests/spec.js"
        assert p2 == "tests/spec.js"

    def test_backslash_vs_forward_slash_root_strip(self) -> None:
        p1 = normalize_path(
            "C:\\Users\\dev\\project\\tests\\spec.js",
            root_dir="C:\\Users\\dev\\project",
        )
        p2 = normalize_path(
            "C:/Users/dev/project/tests/spec.js",
            root_dir="C:/Users/dev/project",
        )
        assert p1 == p2 == "tests/spec.js"


# ===================================================================
# Audit Case 3: Different timestamps do not affect signatures
# ===================================================================


class TestAudit03TimestampInvariance:
    """Timestamps are volatile and must not affect signatures."""

    def test_different_start_times(self) -> None:
        r1, spec, suite = _make_failing_result(start_time="2025-01-01T00:00:00Z")
        r2, _, _ = _make_failing_result(start_time="2025-12-31T23:59:59Z")

        ev1 = normalize_result(r1, spec=spec, suite=suite)
        ev2 = normalize_result(r2, spec=spec, suite=suite)

        assert ev1.signature is not None
        assert ev2.signature is not None
        assert ev1.signature.signature_hash == ev2.signature.signature_hash


# ===================================================================
# Audit Case 4: Different durations do not affect signatures
# ===================================================================


class TestAudit04DurationInvariance:
    """Runtime duration is volatile and must not affect signatures."""

    def test_different_durations(self) -> None:
        r1, spec, suite = _make_failing_result(duration_ms=100.0)
        r2, _, _ = _make_failing_result(duration_ms=99999.0)

        ev1 = normalize_result(r1, spec=spec, suite=suite)
        ev2 = normalize_result(r2, spec=spec, suite=suite)

        assert ev1.signature is not None
        assert ev2.signature is not None
        assert ev1.signature.signature_hash == ev2.signature.signature_hash


# ===================================================================
# Audit Case 5: Different retry and worker indices do not affect signatures
# ===================================================================


class TestAudit05RetryWorkerInvariance:
    """Retry and worker scheduling indices are volatile."""

    def test_different_retry_indices(self) -> None:
        r1, spec, suite = _make_failing_result(retry=0, worker_index=0)
        r2, _, _ = _make_failing_result(retry=3, worker_index=7)

        ev1 = normalize_result(r1, spec=spec, suite=suite)
        ev2 = normalize_result(r2, spec=spec, suite=suite)

        assert ev1.signature is not None
        assert ev2.signature is not None
        assert ev1.signature.signature_hash == ev2.signature.signature_hash


# ===================================================================
# Audit Case 6: Different expected values → different signatures
# ===================================================================


class TestAudit06DifferentExpectedValues:
    """Semantically different expected values must produce distinct signatures."""

    def test_different_expected_values(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            assertion="toHaveText",
            expected="ACTIVE",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        assert sig_a.signature_hash != sig_b.signature_hash
        assert sig_a.failure_mode_hash != sig_b.failure_mode_hash


# ===================================================================
# Audit Case 7: Different actual values → different signatures
# ===================================================================


class TestAudit07DifferentActualValues:
    """Semantically different actual values must produce distinct signatures."""

    def test_different_actual_values(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            assertion="toHaveText",
            expected="READY",
            actual="ERROR",
            headline="Error: assertion failed",
        )
        assert sig_a.signature_hash != sig_b.signature_hash
        assert sig_a.failure_mode_hash != sig_b.failure_mode_hash


# ===================================================================
# Audit Case 8: Harmless source-line change does NOT change signature
# ===================================================================


class TestAudit08SourceLineInvariance:
    """Line number is provenance metadata, not failure mode.

    A harmless edit (e.g. adding blank lines above the test) shifts the assertion
    from line 17 to line 25.  This must NOT change the failure signature.  The
    line number is preserved in TestIdentity for traceability.
    """

    def test_line_shift_does_not_change_signature_hash(self) -> None:
        sig17 = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/verify.spec.js",
            line=17,
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        sig25 = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/verify.spec.js",
            line=25,
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        assert sig17.signature_hash == sig25.signature_hash
        assert sig17.failure_mode_hash == sig25.failure_mode_hash

    def test_line_is_not_in_contributing_fields(self) -> None:
        sig = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            file="tests/spec.js",
            line=42,
            headline="Error: assertion failed",
        )
        assert "line" not in sig.contributing_fields
        assert "line" not in sig.failure_mode_fields

    def test_line_preserved_in_test_identity(self) -> None:
        result, spec, suite = _make_failing_result(line=17)
        ev = normalize_result(result, spec=spec, suite=suite)

        assert ev.test_identity is not None
        assert ev.test_identity.line == 17

    def test_line_shift_does_not_change_normalize_result_signature(self) -> None:
        """End-to-end: different line numbers in error location produce same sig."""
        r1, spec1, suite = _make_failing_result(line=17)
        r2, spec2, _ = _make_failing_result(line=42)

        ev1 = normalize_result(r1, spec=spec1, suite=suite)
        ev2 = normalize_result(r2, spec=spec2, suite=suite)

        assert ev1.signature is not None
        assert ev2.signature is not None
        assert ev1.signature.signature_hash == ev2.signature.signature_hash


# ===================================================================
# Audit Case 9: Test title changes do NOT change failure mode hash
# ===================================================================


class TestAudit09TestTitleInvariance:
    """Test title changes affect test identity but NOT failure mode."""

    def test_title_change_does_not_affect_failure_mode_hash(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="original title",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="renamed title",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        # Same failure mode
        assert sig_a.failure_mode_hash == sig_b.failure_mode_hash
        # Different test-scoped signature (title is part of test scope)
        assert sig_a.signature_hash != sig_b.signature_hash

    def test_file_change_does_not_affect_failure_mode_hash(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/old.spec.js",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/new.spec.js",
            assertion="toHaveText",
            expected="READY",
            actual="PENDING",
            headline="Error: assertion failed",
        )
        assert sig_a.failure_mode_hash == sig_b.failure_mode_hash
        assert sig_a.signature_hash != sig_b.signature_hash

    def test_test_identity_captures_title_and_file(self) -> None:
        result, spec, suite = _make_failing_result()
        ev = normalize_result(result, spec=spec, suite=suite)

        assert ev.test_identity is not None
        assert ev.test_identity.test_title == "test status display"
        assert ev.test_identity.suite_title == "Status Suite"
        assert ev.test_identity.file == "tests/verify.spec.js"

    def test_test_key_format(self) -> None:
        identity = TestIdentity(
            test_title="my test",
            suite_title="Suite A",
            file="tests/spec.js",
            line=10,
        )
        assert identity.test_key == "tests/spec.js::Suite A::my test"

    def test_test_key_without_file(self) -> None:
        identity = TestIdentity(test_title="my test", suite_title="Suite A")
        assert identity.test_key == "Suite A::my test"

    def test_test_key_without_suite(self) -> None:
        identity = TestIdentity(test_title="my test", file="tests/spec.js")
        assert identity.test_key == "tests/spec.js::my test"

    def test_test_key_title_only(self) -> None:
        identity = TestIdentity(test_title="my test")
        assert identity.test_key == "my test"


# ===================================================================
# Audit Case 10: Different failure categories → distinguishable
# ===================================================================


class TestAudit10CategoryDistinctiveness:
    """Different failure categories must produce different signatures."""

    def test_assertion_vs_timeout(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            headline="Error: assertion failed",
        )
        sig_t = compute_signature(
            category="timeout",
            test_title="test",
            headline="Error: assertion failed",
        )
        assert sig_a.signature_hash != sig_t.signature_hash
        assert sig_a.failure_mode_hash != sig_t.failure_mode_hash

    def test_all_categories_distinct(self) -> None:
        categories = [
            "assertion_mismatch",
            "timeout",
            "locator_failure",
            "navigation_failure",
            "unknown",
        ]
        hashes = set()
        for cat in categories:
            sig = compute_signature(
                category=cat,  # type: ignore[arg-type]
                test_title="test",
                headline="Some specific error message",
            )
            hashes.add(sig.failure_mode_hash)
        assert len(hashes) == len(categories)

    def test_different_locators_distinguishable(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            locator="locator('#save-btn')",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            locator="locator('#cancel-btn')",
            headline="Error: assertion failed",
        )
        assert sig_a.failure_mode_hash != sig_b.failure_mode_hash

    def test_different_assertions_distinguishable(self) -> None:
        sig_a = compute_signature(
            category="assertion_mismatch",
            assertion="toHaveText",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            assertion="toBeVisible",
            headline="Error: assertion failed",
        )
        assert sig_a.failure_mode_hash != sig_b.failure_mode_hash


# ===================================================================
# Audit Case 11: Generic or missing errors → is_sufficient=False
# ===================================================================


class TestAudit11InsufficientEvidence:
    """Missing or generic error messages must not produce misleading signatures."""

    def test_empty_message(self) -> None:
        sig = compute_signature(
            category="unknown",
            test_title="test",
            headline=None,
            normalized_message=None,
        )
        assert sig.is_sufficient is False
        assert sig.signature_hash == ""
        assert sig.failure_mode_hash == ""

    def test_generic_error_headline(self) -> None:
        for headline in ("Error", "Error:", "failed", "Exception"):
            sig = compute_signature(
                category="unknown",
                test_title="test",
                headline=headline,
            )
            assert sig.is_sufficient is False, f"'{headline}' should be insufficient"
            assert sig.signature_hash == ""

    def test_whitespace_only(self) -> None:
        sig = compute_signature(
            category="unknown",
            test_title="test",
            headline="   \n\t  ",
        )
        assert sig.is_sufficient is False

    def test_generic_headline_with_structured_evidence_is_sufficient(self) -> None:
        """Generic headline PLUS locator or assertion should be sufficient."""
        sig = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            headline="Error",
            assertion="toHaveText",
            locator="locator('#status')",
        )
        assert sig.is_sufficient is True

    def test_insufficient_signature_fields_are_empty(self) -> None:
        sig = compute_signature(category="unknown")
        assert sig.is_sufficient is False
        assert sig.contributing_fields == ()
        assert sig.failure_mode_fields == ()
        assert sig.canonical_text == ""
        assert sig.failure_mode_text == ""
        assert sig.reason is not None
        assert "insufficient" in sig.reason


# ===================================================================
# Audit Case 12: Dynamic identifiers handled conservatively
# ===================================================================


class TestAudit12DynamicIdentifiers:
    """Dynamic values must not be over-normalized into false matches."""

    def test_different_uuid_in_expected_produces_different_signature(self) -> None:
        """UUIDs in expected/actual values are meaningful and must be preserved."""
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected="user-abc123-def456",
            actual="N/A",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected="user-xyz789-ghi012",
            actual="N/A",
            headline="Error: assertion failed",
        )
        assert sig_a.signature_hash != sig_b.signature_hash

    def test_timestamp_in_expected_preserved(self) -> None:
        """Timestamps in expected values are meaningful and must not be stripped."""
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected="Last updated: 2025-01-01",
            actual="Last updated: 2025-06-15",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected="Last updated: 2025-12-31",
            actual="Last updated: 2025-06-15",
            headline="Error: assertion failed",
        )
        # Different expected dates → different signatures
        assert sig_a.signature_hash != sig_b.signature_hash

    def test_retry_count_in_call_log_is_normalized(self) -> None:
        """Retry iteration counts in Playwright call logs are volatile."""
        from afra.evidence.normalize import extract_error_details

        msg1 = "Call log:\n  19 × locator resolved to <p>READY</p>"
        msg2 = "Call log:\n  42 × locator resolved to <p>READY</p>"

        d1 = extract_error_details(msg1)
        d2 = extract_error_details(msg2)

        assert d1["normalized_message"] == d2["normalized_message"]

    def test_timeout_duration_is_normalized(self) -> None:
        """Configured timeout durations are volatile."""
        sig_a = compute_signature(
            category="timeout",
            test_title="test",
            headline="Timeout 2000ms exceeded",
        )
        sig_b = compute_signature(
            category="timeout",
            test_title="test",
            headline="Timeout 5000ms exceeded",
        )
        assert sig_a.signature_hash == sig_b.signature_hash


# ===================================================================
# Audit Case 13: Repeated normalization is deterministic
# ===================================================================


class TestAudit13RepeatedNormalization:
    """Normalizing the same data multiple times produces identical results."""

    def test_repeated_normalize_result(self) -> None:
        result, spec, suite = _make_failing_result()
        results = [normalize_result(result, spec=spec, suite=suite) for _ in range(10)]

        # All 10 results must be identical
        first = results[0]
        for i, r in enumerate(results[1:], 1):
            assert r.signature is not None, f"Iteration {i} has None signature"
            assert first.signature is not None
            assert r.signature.signature_hash == first.signature.signature_hash, (
                f"Iteration {i} hash differs"
            )
            assert r.signature.failure_mode_hash == first.signature.failure_mode_hash, (
                f"Iteration {i} failure_mode_hash differs"
            )

    def test_repeated_normalize_report(self) -> None:
        assert REAL_REPORT_PATH.exists()
        report = load_report(REAL_REPORT_PATH)

        norms = [normalize_report(report) for _ in range(5)]
        first = norms[0]
        for i, n in enumerate(norms[1:], 1):
            assert len(n.tests) == len(first.tests)
            assert len(n.failures) == len(first.failures)
            for j, (t1, t2) in enumerate(zip(first.failures, n.failures)):
                assert t1.signature is not None
                assert t2.signature is not None
                assert t1.signature.signature_hash == t2.signature.signature_hash, (
                    f"Iteration {i}, failure {j}: hash differs"
                )

    def test_canonical_text_deterministic_key_order(self) -> None:
        """Dict insertion order must not affect canonical serialization."""
        # compute_signature uses json.dumps(sort_keys=True), so order is deterministic
        sig1 = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            assertion="toHaveText",
            expected="A",
            actual="B",
            headline="Error: assertion failed",
        )
        sig2 = compute_signature(
            category="assertion_mismatch",
            actual="B",
            expected="A",
            headline="Error: assertion failed",
            assertion="toHaveText",
            test_title="test",
        )
        assert sig1.canonical_text == sig2.canonical_text
        assert sig1.signature_hash == sig2.signature_hash

        # Verify canonical text is valid JSON with sorted keys
        parsed = json.loads(sig1.canonical_text)
        keys = list(parsed.keys())
        assert keys == sorted(keys)


# ===================================================================
# Audit Case 14: Normalization does not mutate original parsed report
# ===================================================================


class TestAudit14Immutability:
    """Normalization must never mutate the input report or its nested objects."""

    def test_parsed_report_unchanged_after_normalization(self) -> None:
        assert REAL_REPORT_PATH.exists()
        report = load_report(REAL_REPORT_PATH)

        # Deep-capture state before normalization
        before_suites_len = len(report.suites)
        before_spec_title = report.suites[0].suites[0].specs[1].title
        before_spec_ok = report.suites[0].suites[0].specs[1].ok
        before_error_msg = (
            report.suites[0].suites[0].specs[1].tests[0].results[0].errors[0].message
        )
        before_error_line = (
            report.suites[0].suites[0].specs[1].tests[0].results[0].errors[0].location.line  # type: ignore[union-attr]
        )

        # Normalize
        norm = normalize_report(report)
        assert norm is not None

        # Verify nothing changed
        assert len(report.suites) == before_suites_len
        assert report.suites[0].suites[0].specs[1].title == before_spec_title
        assert report.suites[0].suites[0].specs[1].ok == before_spec_ok
        assert (
            report.suites[0].suites[0].specs[1].tests[0].results[0].errors[0].message
            == before_error_msg
        )
        assert (
            report.suites[0].suites[0].specs[1].tests[0].results[0].errors[0].location.line  # type: ignore[union-attr]
            == before_error_line
        )

    def test_synthetic_result_unchanged(self) -> None:
        result, spec, suite = _make_failing_result()
        original_msg = result.errors[0].message
        original_stack = result.errors[0].stack
        original_loc_line = result.errors[0].location.line  # type: ignore[union-attr]

        _ = normalize_result(result, spec=spec, suite=suite)

        assert result.errors[0].message == original_msg
        assert result.errors[0].stack == original_stack
        assert result.errors[0].location.line == original_loc_line  # type: ignore[union-attr]

    def test_normalize_error_does_not_mutate_input(self) -> None:
        err = TestError(
            message="\x1b[31mError: assertion failed\x1b[0m",
            stack="Error: ...\n    at spec.js:5:3",
            location=ErrorLocation(file="C:\\project\\spec.js", line=5),
        )
        original_msg = err.message
        original_stack = err.stack
        original_file = err.location.file  # type: ignore[union-attr]

        _ = normalize_error(err, root_dir="C:\\project")

        assert err.message == original_msg
        assert err.stack == original_stack
        assert err.location.file == original_file  # type: ignore[union-attr]


# ===================================================================
# Additional: TestIdentity and failure_identity composition
# ===================================================================


class TestTestIdentityComposition:
    """Verify TestIdentity is correctly built and failure_identity composed."""

    def test_passing_result_has_test_identity(self) -> None:
        """Even passing results get a TestIdentity."""
        result = TestResult(status="passed", duration_ms=50.0)
        spec = TestSpec(title="should pass", file="tests/spec.js", line=5)
        suite = TestSuite(title="My Suite", file="tests/spec.js")

        ev = normalize_result(result, spec=spec, suite=suite)
        assert ev.test_identity is not None
        assert ev.test_identity.test_title == "should pass"
        assert ev.test_identity.suite_title == "My Suite"
        assert ev.test_identity.file == "tests/spec.js"
        assert ev.test_identity.line == 5
        # Passing result has no failure_identity
        assert ev.failure_identity is None

    def test_failing_result_has_failure_identity(self) -> None:
        result, spec, suite = _make_failing_result()
        ev = normalize_result(result, spec=spec, suite=suite)

        assert ev.test_identity is not None
        assert ev.failure_identity is not None
        assert ev.signature is not None
        # failure_identity format: test_key#[signature_hash]
        expected_key = ev.test_identity.test_key
        expected_identity = f"{expected_key}#[{ev.signature.signature_hash}]"
        assert ev.failure_identity == expected_identity

    def test_insufficient_signature_has_no_failure_identity(self) -> None:
        err = TestError(message=None)
        result = TestResult(status="failed", errors=(err,))
        spec = TestSpec(title="vague test")

        ev = normalize_result(result, spec=spec)
        assert ev.test_identity is not None
        assert ev.signature is not None
        assert ev.signature.is_sufficient is False
        assert ev.failure_identity is None

    def test_failure_mode_hash_excludes_identity_fields(self) -> None:
        """failure_mode_hash must not contain test_title or test_file."""
        sig = compute_signature(
            category="assertion_mismatch",
            test_title="my test",
            file="tests/spec.js",
            assertion="toHaveText",
            expected="A",
            actual="B",
            headline="Error: assertion failed",
        )
        assert "test_title" not in sig.failure_mode_fields
        assert "test_file" not in sig.failure_mode_fields
        assert "test_title" in sig.contributing_fields
        assert "test_file" in sig.contributing_fields

    def test_real_report_test_identity(self) -> None:
        """Real report normalization populates test_identity correctly."""
        assert REAL_REPORT_PATH.exists()
        report = load_report(REAL_REPORT_PATH)
        norm = normalize_report(report)

        failing = norm.failures[0]
        assert failing.test_identity is not None
        assert failing.test_identity.test_title == "failing test: status has expected text"
        assert failing.test_identity.suite_title is not None
        assert failing.test_identity.file == "verify.spec.js"
        assert failing.test_identity.line == 17  # from error location
        assert failing.failure_identity is not None
        assert failing.test_identity.test_key in failing.failure_identity
        assert failing.attempt_identity is not None
        assert failing.attempt_identity.retry == 0


# ===================================================================
# Task 003A.1 — Test Identity Collision and Signature Semantics Audit
# ===================================================================


class TestAudit003A1TestIdentityCollisions:
    """Evaluates collisions and identity semantics for parameterized tests,

    duplicate titles, nested suites, multiple projects, retries, and runs.
    """

    def test_parameterized_tests_distinct_keys(self) -> None:
        """Same title, different parameter values produce distinct logical test keys."""
        id_en = TestIdentity(
            test_title="login flow",
            file="tests/login.spec.js",
            project_name="chromium",
            parameter="user=alice",
        )
        id_fr = TestIdentity(
            test_title="login flow",
            file="tests/login.spec.js",
            project_name="chromium",
            parameter="user=bob",
        )
        assert id_en.test_key != id_fr.test_key
        assert "[user=alice]" in id_en.test_key
        assert "[user=bob]" in id_fr.test_key

    def test_parameter_extracted_from_annotations(self) -> None:
        """Playwright parameter annotations are extracted by normalize_report."""
        raw_report = ParsedReport(
            suites=(
                TestSuite(
                    title="auth.spec.js",
                    file="auth.spec.js",
                    specs=(
                        TestSpec(
                            title="login test",
                            tests=(
                                TestInstance(
                                    project_name="chromium",
                                    annotations=({"type": "param", "description": "role=admin"},),
                                    results=(
                                        TestResult(
                                            status="failed",
                                            errors=(TestError(message="Error: failed"),),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            source_file="auth.json",
        )
        norm = normalize_report(raw_report)
        assert len(norm.failures) == 1
        ev = norm.failures[0]
        assert ev.test_identity is not None
        assert ev.test_identity.parameter == "role=admin"
        assert "[role=admin]" in ev.test_identity.test_key

    def test_duplicate_titles_in_same_suite_demonstrated(self) -> None:
        """Demonstrates that identical titles without parameters share test_key,

        highlighting the requirement for unique titles or parameter annotations.
        """
        id1 = TestIdentity(test_title="renders button", file="spec.js")
        id2 = TestIdentity(test_title="renders button", file="spec.js")
        # Without parameter or disambiguator, identical spec definitions collide
        assert id1.test_key == id2.test_key

        # Disambiguating via parameter separates them
        id1_param = TestIdentity(test_title="renders button", file="spec.js", parameter="variant=primary")
        id2_param = TestIdentity(test_title="renders button", file="spec.js", parameter="variant=secondary")
        assert id1_param.test_key != id2_param.test_key

    def test_different_describe_suites_distinct_keys(self) -> None:
        """Same title in different describe suites produce distinct test keys."""
        id_admin = TestIdentity(
            test_title="loads settings",
            suite_title="Admin Suite",
            file="tests/settings.spec.js",
        )
        id_user = TestIdentity(
            test_title="loads settings",
            suite_title="User Suite",
            file="tests/settings.spec.js",
        )
        assert id_admin.test_key != id_user.test_key
        assert "Admin Suite" in id_admin.test_key
        assert "User Suite" in id_user.test_key

    def test_nested_describe_suites_distinct_keys(self) -> None:
        """Nested suites produce hierarchical paths avoiding collisions."""
        raw_report = ParsedReport(
            suites=(
                TestSuite(
                    title="settings.spec.js",
                    file="settings.spec.js",
                    suites=(
                        TestSuite(
                            title="Org A",
                            suites=(
                                TestSuite(
                                    title="Preferences",
                                    specs=(
                                        TestSpec(
                                            title="save",
                                            tests=(
                                                TestInstance(
                                                    results=(
                                                        TestResult(
                                                            status="failed",
                                                            errors=(TestError(message="Error: failed"),),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                        TestSuite(
                            title="Org B",
                            suites=(
                                TestSuite(
                                    title="Preferences",
                                    specs=(
                                        TestSpec(
                                            title="save",
                                            tests=(
                                                TestInstance(
                                                    results=(
                                                        TestResult(
                                                            status="failed",
                                                            errors=(TestError(message="Error: failed"),),
                                                        ),
                                                    ),
                                                ),
                                            ),
                                        ),
                                    ),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            source_file="settings.json",
        )
        norm = normalize_report(raw_report)
        assert len(norm.failures) == 2
        f1, f2 = norm.failures
        assert f1.test_identity is not None
        assert f2.test_identity is not None
        # Suite hierarchy is captured preventing collision
        assert "Org A > Preferences" in f1.test_identity.suite_title  # type: ignore[operator]
        assert "Org B > Preferences" in f2.test_identity.suite_title  # type: ignore[operator]
        assert f1.test_identity.test_key != f2.test_identity.test_key

    def test_different_projects_distinct_keys(self) -> None:
        """Same spec across different browser projects produces distinct logical test keys."""
        id_chrome = TestIdentity(
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project_name="chromium",
        )
        id_firefox = TestIdentity(
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project_name="firefox",
        )
        assert id_chrome.test_key != id_firefox.test_key
        assert "[chromium]" in id_chrome.test_key
        assert "[firefox]" in id_firefox.test_key

    def test_logical_test_identity_invariant_across_retries(self) -> None:
        """Logical test identity is identical across retry attempts."""
        r0, spec, suite = _make_failing_result(retry=0)
        r1, _, _ = _make_failing_result(retry=1)
        r2, _, _ = _make_failing_result(retry=2)

        ev0 = normalize_result(r0, spec=spec, suite=suite, project_name="chromium")
        ev1 = normalize_result(r1, spec=spec, suite=suite, project_name="chromium")
        ev2 = normalize_result(r2, spec=spec, suite=suite, project_name="chromium")

        assert ev0.test_identity is not None
        assert ev1.test_identity is not None
        assert ev2.test_identity is not None
        # Logical identity is invariant across retries
        assert ev0.test_identity.test_key == ev1.test_identity.test_key == ev2.test_identity.test_key

    def test_execution_attempt_identity_differentiates_retries(self) -> None:
        """Execution attempt identity distinguishes individual retries."""
        r0, spec, suite = _make_failing_result(retry=0, worker_index=0)
        r1, _, _ = _make_failing_result(retry=1, worker_index=1)

        ev0 = normalize_result(r0, spec=spec, suite=suite)
        ev1 = normalize_result(r1, spec=spec, suite=suite)

        assert ev0.attempt_identity is not None
        assert ev1.attempt_identity is not None
        assert ev0.attempt_identity.retry == 0
        assert ev1.attempt_identity.retry == 1
        assert ev0.attempt_identity.attempt_key != ev1.attempt_identity.attempt_key
        assert "@retry:0" in ev0.attempt_identity.attempt_key
        assert "@retry:1" in ev1.attempt_identity.attempt_key

    def test_logical_test_identity_identical_across_separate_runs(self) -> None:
        """Same logical test across two distinct test runs shares identical test_key."""
        # Run 1 execution
        r_run1, spec1, suite1 = _make_failing_result(
            start_time="2026-10-27T10:00:00Z",
            duration_ms=500.0,
        )
        # Run 2 execution (different time, duration, worker)
        r_run2, spec2, suite2 = _make_failing_result(
            start_time="2026-10-27T12:00:00Z",
            duration_ms=1200.0,
            worker_index=3,
        )

        ev1 = normalize_result(r_run1, spec=spec1, suite=suite1, project_name="chromium")
        ev2 = normalize_result(r_run2, spec=spec2, suite=suite2, project_name="chromium")

        assert ev1.test_identity is not None
        assert ev2.test_identity is not None
        assert ev1.test_identity.test_key == ev2.test_identity.test_key

    def test_three_identities_distinct_concepts(self) -> None:
        """Verifies clear separation between logical identity, attempt identity,

        and failure evidence identity.
        """
        r, spec, suite = _make_failing_result(retry=1)
        ev = normalize_result(r, spec=spec, suite=suite, project_name="chromium")

        assert ev.test_identity is not None
        assert ev.attempt_identity is not None
        assert isinstance(ev.attempt_identity, ExecutionAttemptIdentity)
        assert ev.signature is not None
        assert ev.failure_identity is not None

        # 1. Logical test identity: represents the spec definition
        logical_key = ev.test_identity.test_key
        assert "@retry" not in logical_key
        assert "#[" not in logical_key

        # 2. Attempt identity: represents this specific execution attempt
        attempt_key = ev.attempt_identity.attempt_key
        assert logical_key in attempt_key
        assert "@retry:1" in attempt_key
        assert "#[" not in attempt_key

        # 3. Failure evidence identity: binds the test and observable failure signature
        failure_id = ev.failure_identity
        assert logical_key in failure_id
        assert ev.signature.signature_hash in failure_id


class TestAudit003A1SignatureSemantics:
    """Verifies suite scoping in signatures, failure-mode independence,

    and consistency in expected/actual, locator, and insufficiency handling.
    """

    def test_suite_identity_in_signature_hash_distinguishes_suites(self) -> None:
        """When suite is provided to compute_signature, signature_hash distinguishes suites."""
        sig_a = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/verify.spec.js",
            suite="Suite A",
            assertion="toHaveText",
            expected="READY",
            actual="FAILED",
            headline="Error: assertion failed",
        )
        sig_b = compute_signature(
            category="assertion_mismatch",
            test_title="test status",
            file="tests/verify.spec.js",
            suite="Suite B",
            assertion="toHaveText",
            expected="READY",
            actual="FAILED",
            headline="Error: assertion failed",
        )
        # Test-scoped signature differs because suites differ
        assert sig_a.signature_hash != sig_b.signature_hash
        assert "test_suite" in sig_a.contributing_fields
        assert "test_suite" in sig_b.contributing_fields

        # Failure mode hash is IDENTICAL because failure characteristics are identical
        assert sig_a.failure_mode_hash == sig_b.failure_mode_hash
        assert "test_suite" not in sig_a.failure_mode_fields

    def test_suite_identity_omitted_when_none(self) -> None:
        """When suite is None, test_suite is omitted preserving backward compatibility."""
        sig = compute_signature(
            category="timeout",
            test_title="test",
            file="spec.js",
            suite=None,
            headline="Timeout 3000ms exceeded",
        )
        assert "test_suite" not in sig.contributing_fields
        assert "test_suite" not in sig.failure_mode_fields

    def test_failure_mode_hash_independent_of_test_identity(self) -> None:
        """failure_mode_hash never contains test_title, test_file, test_suite, or line."""
        sig = compute_signature(
            category="assertion_mismatch",
            test_title="unique test title",
            file="some/deep/path.spec.js",
            line=999,
            suite="Some Deep Suite",
            assertion="toHaveText",
            locator="locator('.badge')",
            expected="ACTIVE",
            actual="INACTIVE",
            headline="Error: assertion failed",
        )
        parsed = json.loads(sig.failure_mode_text)
        for identity_field in ("test_title", "test_file", "test_suite", "line"):
            assert identity_field not in sig.failure_mode_fields
            assert identity_field not in parsed

    def test_empty_string_expected_actual_preserved_consistently(self) -> None:
        """Empty string expected/actual values are preserved and contribute to hash."""
        sig_empty = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected="",
            actual="some text",
            headline="Error: assertion failed",
        )
        sig_none = compute_signature(
            category="assertion_mismatch",
            test_title="test",
            expected=None,
            actual="some text",
            headline="Error: assertion failed",
        )
        # Empty string is semantically meaningful and differs from None
        assert sig_empty.signature_hash != sig_none.signature_hash
        assert "expected" in sig_empty.contributing_fields
        assert "expected" not in sig_none.contributing_fields

    def test_locator_handled_consistently(self) -> None:
        """Locator is whitespace-stripped and contributes consistently to both hashes."""
        sig = compute_signature(
            category="assertion_mismatch",
            locator="  locator('#btn')  ",
            headline="Error: failed",
        )
        assert "locator('#btn')" in sig.canonical_text
        assert "locator('#btn')" in sig.failure_mode_text
        assert "locator" in sig.contributing_fields
        assert "locator" in sig.failure_mode_fields

    def test_conservative_normalization_preserves_assertion_identifiers(self) -> None:
        """Assertions with dynamic tokens/UUIDs in expectations are preserved."""
        sig1 = compute_signature(
            category="assertion_mismatch",
            expected="order-uuid-12345",
            actual="order-uuid-99999",
            headline="Error: assertion failed",
        )
        sig2 = compute_signature(
            category="assertion_mismatch",
            expected="order-uuid-67890",
            actual="order-uuid-99999",
            headline="Error: assertion failed",
        )
        assert sig1.failure_mode_hash != sig2.failure_mode_hash

    def test_insufficient_evidence_always_produces_empty_hashes(self) -> None:
        """Insufficient evidence guarantees empty hashes and empty contributing fields."""
        for generic in (None, "", "   ", "Error", "Error:", "failed", "Exception"):
            sig = compute_signature(category="unknown", headline=generic)
            assert sig.is_sufficient is False
            assert sig.signature_hash == ""
            assert sig.failure_mode_hash == ""
            assert sig.canonical_text == ""
            assert sig.failure_mode_text == ""
            assert sig.contributing_fields == ()
            assert sig.failure_mode_fields == ()
            assert sig.reason is not None


# ===================================================================
# Task 003A.2 — Execution Run Identity and Cross-Project Signatures
# ===================================================================


class TestAudit003A2RunIdentityAndCrossProject:
    """Tests for run_id execution attempt isolation and project-scoped signatures."""

    def test_same_test_same_retry_different_run_ids(self) -> None:
        """Requirement 1: Same test, same retry, different run IDs produce different attempt identities."""
        r, spec, suite = _make_failing_result(retry=0)
        ev_run1 = normalize_result(r, spec=spec, suite=suite, run_id="run-2026-10-27-001")
        ev_run2 = normalize_result(r, spec=spec, suite=suite, run_id="run-2026-10-27-002")

        assert ev_run1.attempt_identity is not None
        assert ev_run2.attempt_identity is not None
        assert ev_run1.attempt_identity.has_run_id is True
        assert ev_run2.attempt_identity.has_run_id is True
        assert ev_run1.attempt_identity.run_id == "run-2026-10-27-001"
        assert ev_run2.attempt_identity.run_id == "run-2026-10-27-002"

        # Attempt keys are strictly distinct across separate runs
        assert ev_run1.attempt_identity.attempt_key != ev_run2.attempt_identity.attempt_key
        assert "run:run-2026-10-27-001::" in ev_run1.attempt_identity.attempt_key
        assert "run:run-2026-10-27-002::" in ev_run2.attempt_identity.attempt_key

        # Failure attempt keys are also distinct
        assert ev_run1.signature is not None
        assert ev_run2.signature is not None
        f_key1 = ev_run1.attempt_identity.failure_attempt_key(ev_run1.signature.signature_hash)
        f_key2 = ev_run2.attempt_identity.failure_attempt_key(ev_run2.signature.signature_hash)
        assert f_key1 != f_key2

    def test_same_test_different_retry_same_run_id(self) -> None:
        """Requirement 2: Same test, different retry, same run ID produce different attempt identities."""
        r0, spec, suite = _make_failing_result(retry=0)
        r1, _, _ = _make_failing_result(retry=1)

        ev0 = normalize_result(r0, spec=spec, suite=suite, run_id="run-alpha")
        ev1 = normalize_result(r1, spec=spec, suite=suite, run_id="run-alpha")

        assert ev0.attempt_identity is not None
        assert ev1.attempt_identity is not None
        assert ev0.attempt_identity.attempt_key != ev1.attempt_identity.attempt_key
        assert "run:run-alpha::" in ev0.attempt_identity.attempt_key
        assert "run:run-alpha::" in ev1.attempt_identity.attempt_key
        assert "@retry:0" in ev0.attempt_identity.attempt_key
        assert "@retry:1" in ev1.attempt_identity.attempt_key

    def test_same_logical_test_across_runs_stable_key(self) -> None:
        """Requirement 3: Same logical test across runs shares identical logical test key."""
        r1, spec1, suite1 = _make_failing_result()
        r2, spec2, suite2 = _make_failing_result()

        ev1 = normalize_result(r1, spec=spec1, suite=suite1, run_id="run-A", project_name="chromium")
        ev2 = normalize_result(r2, spec=spec2, suite=suite2, run_id="run-B", project_name="chromium")

        assert ev1.test_identity is not None
        assert ev2.test_identity is not None
        # Logical test identity is invariant across separate execution runs
        assert ev1.test_identity.test_key == ev2.test_identity.test_key
        assert "run:" not in ev1.test_identity.test_key

    def test_missing_run_id_unavailable_state(self) -> None:
        """Requirement 4: Missing run ID explicitly represents unavailable state; no fabricated ID."""
        r, spec, suite = _make_failing_result(retry=0)
        ev = normalize_result(r, spec=spec, suite=suite, run_id=None)

        assert ev.attempt_identity is not None
        assert ev.attempt_identity.run_id is None
        assert ev.attempt_identity.has_run_id is False
        assert ev.run_id is None

        # Format falls back cleanly without inventing synthetic timestamps or random IDs
        expected_fallback = f"{ev.test_identity.test_key}@retry:0"
        assert ev.attempt_identity.attempt_key == expected_fallback
        assert "run:" not in ev.attempt_identity.attempt_key

    def test_same_test_and_failure_different_projects_distinct_test_scoped_signatures(self) -> None:
        """Requirement 5: Same test and failure in different projects produce distinct signatures if project included."""
        sig_chrome = compute_signature(
            category="assertion_mismatch",
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project="chromium",
            assertion="toHaveText",
            expected="TOTAL: $10.00",
            actual="TOTAL: $0.00",
            headline="Error: expect(locator).toHaveText(expected) failed",
        )
        sig_firefox = compute_signature(
            category="assertion_mismatch",
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project="firefox",
            assertion="toHaveText",
            expected="TOTAL: $10.00",
            actual="TOTAL: $0.00",
            headline="Error: expect(locator).toHaveText(expected) failed",
        )

        assert sig_chrome.signature_hash != sig_firefox.signature_hash
        assert "project" in sig_chrome.contributing_fields
        assert "project" in sig_firefox.contributing_fields
        assert '"project":"chromium"' in sig_chrome.canonical_text
        assert '"project":"firefox"' in sig_firefox.canonical_text

    def test_same_failure_mode_across_projects_identical_failure_mode_hash(self) -> None:
        """Requirement 6: Same failure mode across projects produces identical failure-mode hash."""
        sig_chrome = compute_signature(
            category="assertion_mismatch",
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project="chromium",
            assertion="toHaveText",
            expected="TOTAL: $10.00",
            actual="TOTAL: $0.00",
            headline="Error: expect(locator).toHaveText(expected) failed",
        )
        sig_firefox = compute_signature(
            category="assertion_mismatch",
            test_title="verify checkout",
            file="tests/checkout.spec.js",
            project="firefox",
            assertion="toHaveText",
            expected="TOTAL: $10.00",
            actual="TOTAL: $0.00",
            headline="Error: expect(locator).toHaveText(expected) failed",
        )

        # Failure mode is identical despite project differences
        assert sig_chrome.failure_mode_hash == sig_firefox.failure_mode_hash
        assert sig_chrome.failure_mode_text == sig_firefox.failure_mode_text
        assert "project" not in sig_chrome.failure_mode_fields
        assert "project" not in sig_firefox.failure_mode_fields

    def test_normalize_report_propagates_run_id(self) -> None:
        """normalize_report assigns run_id to report and each test attempt."""
        assert REAL_REPORT_PATH.exists()
        parsed = load_report(REAL_REPORT_PATH)
        norm = normalize_report(parsed, run_id="run-nightly-001")

        assert norm.run_id == "run-nightly-001"
        assert len(norm.failures) == 1
        failing = norm.failures[0]
        assert failing.run_id == "run-nightly-001"
        assert failing.attempt_identity is not None
        assert failing.attempt_identity.run_id == "run-nightly-001"
        assert failing.attempt_identity.has_run_id is True
        assert "run:run-nightly-001::" in failing.attempt_identity.attempt_key

    def test_load_report_accepts_and_preserves_run_id(self) -> None:
        """load_report accepts run_id and attaches it to ParsedReport."""
        assert REAL_REPORT_PATH.exists()
        parsed = load_report(REAL_REPORT_PATH, run_id="ci-run-456")

        assert parsed.run_id == "ci-run-456"
        norm = normalize_report(parsed)
        assert norm.run_id == "ci-run-456"
        assert norm.failures[0].run_id == "ci-run-456"


# ===================================================================
# Task 003A.3 — Project-Scoped Signature Defaults & Opt-Out
# ===================================================================


class TestAudit003A3ProjectScopedSignatureDefaults:
    """Verifies default project-scoped failure signatures and explicit opt-out behavior."""

    def test_different_projects_produce_different_signatures_by_default(self) -> None:
        """Different projects produce distinct test-scoped signatures by default."""
        r, spec, suite = _make_failing_result()
        ev_chrome = normalize_result(r, spec=spec, suite=suite, project_name="chromium")
        ev_firefox = normalize_result(r, spec=spec, suite=suite, project_name="firefox")

        assert ev_chrome.signature is not None
        assert ev_firefox.signature is not None
        # Distinct test-scoped signatures by default
        assert ev_chrome.signature.signature_hash != ev_firefox.signature.signature_hash
        assert "project" in ev_chrome.signature.contributing_fields
        assert "project" in ev_firefox.signature.contributing_fields
        assert '"project":"chromium"' in ev_chrome.signature.canonical_text
        assert '"project":"firefox"' in ev_firefox.signature.canonical_text

    def test_missing_project_identity_does_not_fabricate_project(self) -> None:
        """When project is missing or empty, project identity is omitted, never fabricated."""
        r, spec, suite = _make_failing_result()
        ev_none = normalize_result(r, spec=spec, suite=suite, project_name=None)
        ev_empty = normalize_result(r, spec=spec, suite=suite, project_name="   ")

        assert ev_none.signature is not None
        assert ev_empty.signature is not None
        assert "project" not in ev_none.signature.contributing_fields
        assert "project" not in ev_empty.signature.contributing_fields
        assert "project" not in ev_none.signature.canonical_text
        assert "project" not in ev_empty.signature.canonical_text
        assert ev_none.signature.signature_hash == ev_empty.signature.signature_hash

    def test_explicit_opt_out_restores_project_independent_signatures(self) -> None:
        """Explicit opt-out (include_project_in_signature=False) produces identical signatures."""
        r, spec, suite = _make_failing_result()
        ev_chrome = normalize_result(
            r, spec=spec, suite=suite, project_name="chromium", include_project_in_signature=False
        )
        ev_firefox = normalize_result(
            r, spec=spec, suite=suite, project_name="firefox", include_project_in_signature=False
        )

        assert ev_chrome.signature is not None
        assert ev_firefox.signature is not None
        # Opt-out restores project-independent matching
        assert ev_chrome.signature.signature_hash == ev_firefox.signature.signature_hash
        assert "project" not in ev_chrome.signature.contributing_fields
        assert "project" not in ev_firefox.signature.contributing_fields

    def test_failure_mode_hash_identical_across_projects(self) -> None:
        """Failure mode hash is strictly independent of project and matches across projects."""
        r, spec, suite = _make_failing_result()
        ev_chrome = normalize_result(r, spec=spec, suite=suite, project_name="chromium")
        ev_firefox = normalize_result(r, spec=spec, suite=suite, project_name="firefox")

        assert ev_chrome.signature is not None
        assert ev_firefox.signature is not None
        assert ev_chrome.signature.failure_mode_hash == ev_firefox.signature.failure_mode_hash
        assert "project" not in ev_chrome.signature.failure_mode_fields
        assert "project" not in ev_firefox.signature.failure_mode_fields

    def test_normalize_report_default_and_opt_out(self) -> None:
        """normalize_report includes project by default and supports opt-out."""
        assert REAL_REPORT_PATH.exists()
        parsed = load_report(REAL_REPORT_PATH)

        # Default includes project
        norm_default = normalize_report(parsed)
        assert norm_default.failures[0].signature is not None
        assert "project" in norm_default.failures[0].signature.contributing_fields

        # Explicit opt-out excludes project
        norm_opt_out = normalize_report(parsed, include_project_in_signature=False)
        assert norm_opt_out.failures[0].signature is not None
        assert "project" not in norm_opt_out.failures[0].signature.contributing_fields

        # Hashes differ between default (project-scoped) and opt-out (unscoped)
        assert (
            norm_default.failures[0].signature.signature_hash
            != norm_opt_out.failures[0].signature.signature_hash
        )


# ===================================================================
# Task 003A.5 — Regression Tests for Pipeline Corrections
# ===================================================================


class TestAudit003A5PipelineCorrections:
    """End-to-end and unit regression tests for Task 003A.5 fixes."""

    def test_a_suite_scoping_pipeline(self) -> None:
        """Test A: normalize_report distinguishes identical tests in different suites."""
        error = TestError(
            message="Error: expect(locator).toHaveText(expected) failed\n\n"
            "Locator: locator('#status')\n"
            'Expected: "READY"\n'
            'Received: "FAILED"\n'
        )
        report = ParsedReport(
            suites=(
                TestSuite(
                    title="Suite A",
                    file="tests/verify.spec.js",
                    specs=(
                        TestSpec(
                            title="save",
                            file="tests/verify.spec.js",
                            tests=(
                                TestInstance(
                                    project_name="chromium",
                                    results=(TestResult(status="failed", errors=(error,)),),
                                ),
                            ),
                        ),
                    ),
                ),
                TestSuite(
                    title="Suite B",
                    file="tests/verify.spec.js",
                    specs=(
                        TestSpec(
                            title="save",
                            file="tests/verify.spec.js",
                            tests=(
                                TestInstance(
                                    project_name="chromium",
                                    results=(TestResult(status="failed", errors=(error,)),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            source_file="verify.json",
        )
        norm = normalize_report(report)
        assert len(norm.failures) == 2
        f1, f2 = norm.failures

        assert f1.test_identity is not None and f2.test_identity is not None
        assert f1.signature is not None and f2.signature is not None

        # Different test_key values
        assert f1.test_identity.test_key != f2.test_identity.test_key
        assert "Suite A" in f1.test_identity.test_key
        assert "Suite B" in f2.test_identity.test_key

        # Different test-scoped signature_hash values
        assert f1.signature.signature_hash != f2.signature.signature_hash
        assert "test_suite" in f1.signature.contributing_fields
        assert "test_suite" in f2.signature.contributing_fields

        # Identical failure_mode_hash values
        assert f1.signature.failure_mode_hash == f2.signature.failure_mode_hash
        assert "test_suite" not in f1.signature.failure_mode_fields

    def test_b_parameter_scoping_pipeline(self) -> None:
        """Test B: normalize_report distinguishes parameterized variants in signature."""
        error = TestError(
            message="Error: expect(locator).toHaveText(expected) failed\n\n"
            "Locator: locator('#status')\n"
            'Expected: "READY"\n'
            'Received: "FAILED"\n'
        )
        report = ParsedReport(
            suites=(
                TestSuite(
                    title="tests/login.spec.js",
                    file="tests/login.spec.js",
                    specs=(
                        TestSpec(
                            title="login flow",
                            file="tests/login.spec.js",
                            tests=(
                                TestInstance(
                                    project_name="chromium",
                                    annotations=({"type": "param", "description": "user=alice"},),
                                    results=(TestResult(status="failed", errors=(error,)),),
                                ),
                                TestInstance(
                                    project_name="chromium",
                                    annotations=({"type": "param", "description": "user=bob"},),
                                    results=(TestResult(status="failed", errors=(error,)),),
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            source_file="login.json",
        )
        norm = normalize_report(report)
        assert len(norm.failures) == 2
        f1, f2 = norm.failures

        assert f1.test_identity is not None and f2.test_identity is not None
        assert f1.signature is not None and f2.signature is not None

        # Different parameter identities
        assert f1.test_identity.parameter == "user=alice"
        assert f2.test_identity.parameter == "user=bob"
        assert f1.test_identity.test_key != f2.test_identity.test_key

        # Different test-scoped signature_hash values
        assert f1.signature.signature_hash != f2.signature.signature_hash
        assert "parameter" in f1.signature.contributing_fields
        assert "parameter" in f2.signature.contributing_fields
        assert '"parameter":"user=alice"' in f1.signature.canonical_text
        assert '"parameter":"user=bob"' in f2.signature.canonical_text

        # Identical failure_mode_hash values
        assert f1.signature.failure_mode_hash == f2.signature.failure_mode_hash
        assert "parameter" not in f1.signature.failure_mode_fields

    def test_c_headline_less_meaningful_message(self) -> None:
        """Test C: compute_signature with headline=None and meaningful normalized_message."""
        sig = compute_signature(
            category="unknown",
            test_title="my test",
            file="tests/spec.js",
            headline=None,
            normalized_message="Custom failure detail\nCall log:\n  - step 1",
        )
        assert sig.is_sufficient is True
        assert sig.signature_hash != ""
        assert sig.failure_mode_hash != ""
        assert "error_headline" in sig.contributing_fields
        assert "error_headline" in sig.failure_mode_fields
        assert '"error_headline":"Custom failure detail"' in sig.canonical_text
        assert '"error_headline":"Custom failure detail"' in sig.failure_mode_text

    def test_d_different_headline_less_messages(self) -> None:
        """Test D: Different meaningful headline-less messages produce different hashes."""
        sig1 = compute_signature(
            category="unknown",
            headline=None,
            normalized_message="Custom failure detail A",
        )
        sig2 = compute_signature(
            category="unknown",
            headline=None,
            normalized_message="Custom failure detail B",
        )
        assert sig1.is_sufficient is True
        assert sig2.is_sufficient is True
        assert sig1.failure_mode_hash != sig2.failure_mode_hash
        assert sig1.signature_hash != sig2.signature_hash

    def test_e_generic_messages_remain_insufficient(self) -> None:
        """Test E: Generic or empty messages without structured evidence are insufficient."""
        for generic in (
            None,
            "",
            "   ",
            "\n\t\n",
            "Error",
            "Error:",
            "failed",
            "Exception",
        ):
            sig_no_headline = compute_signature(
                category="unknown",
                headline=None,
                normalized_message=generic,
            )
            assert sig_no_headline.is_sufficient is False
            assert sig_no_headline.signature_hash == ""
            assert sig_no_headline.failure_mode_hash == ""
            assert sig_no_headline.contributing_fields == ()
            assert sig_no_headline.failure_mode_fields == ()
            assert sig_no_headline.reason is not None
            assert "insufficient" in sig_no_headline.reason

    def test_f_project_scoping_regression(self) -> None:
        """Test F: Project scoping default and explicit opt-out verified across pipeline."""
        r, spec, suite = _make_failing_result()

        # Default includes project
        ev_chrome = normalize_result(r, spec=spec, suite=suite, project_name="chromium")
        ev_firefox = normalize_result(r, spec=spec, suite=suite, project_name="firefox")
        assert ev_chrome.signature is not None and ev_firefox.signature is not None
        assert ev_chrome.signature.signature_hash != ev_firefox.signature.signature_hash
        assert "project" in ev_chrome.signature.contributing_fields
        assert "project" in ev_firefox.signature.contributing_fields

        # Explicit opt-out produces matching signature_hash
        ev_opt_chrome = normalize_result(
            r, spec=spec, suite=suite, project_name="chromium", include_project_in_signature=False
        )
        ev_opt_firefox = normalize_result(
            r, spec=spec, suite=suite, project_name="firefox", include_project_in_signature=False
        )
        assert ev_opt_chrome.signature is not None and ev_opt_firefox.signature is not None
        assert ev_opt_chrome.signature.signature_hash == ev_opt_firefox.signature.signature_hash
        assert "project" not in ev_opt_chrome.signature.contributing_fields
        assert "project" not in ev_opt_firefox.signature.contributing_fields

    def test_g_identity_free_failure_mode(self) -> None:
        """Test G: project, suite, title, file, parameter do not affect failure_mode_hash."""
        sig1 = compute_signature(
            category="assertion_mismatch",
            test_title="test A",
            file="tests/a.spec.js",
            suite="Suite A",
            project="chromium",
            parameter="variant=1",
            assertion="toHaveText",
            locator="locator('#btn')",
            expected="OK",
            actual="ERROR",
            headline="Error: failed",
        )
        sig2 = compute_signature(
            category="assertion_mismatch",
            test_title="test B",
            file="tests/b.spec.js",
            suite="Suite B",
            project="firefox",
            parameter="variant=2",
            assertion="toHaveText",
            locator="locator('#btn')",
            expected="OK",
            actual="ERROR",
            headline="Error: failed",
        )

        # Test-scoped signatures differ completely
        assert sig1.signature_hash != sig2.signature_hash

        # Pure failure mode is identical
        assert sig1.failure_mode_hash == sig2.failure_mode_hash
        assert sig1.failure_mode_text == sig2.failure_mode_text

        # All identity fields are strictly excluded from failure mode
        for identity_key in (
            "project",
            "test_suite",
            "test_title",
            "test_file",
            "parameter",
            "line",
        ):
            assert identity_key not in sig1.failure_mode_fields
            assert identity_key not in sig2.failure_mode_fields


class TestAudit003A8DiagnosticHeadlineFallback:
    """Task 003A.8: Verify non-generic diagnostic headline fallback in compute_signature()."""

    def test_case_a_generic_first_line_followed_by_diagnostic_line(self) -> None:
        """Case A: When headline is missing and line 1 is generic, select first diagnostic line."""
        sig = compute_signature(
            category="assertion_mismatch",
            test_title="test generic first line",
            file="tests/login.spec.ts",
            headline=None,
            normalized_message="Error\nExpected: button to be visible\nReceived: hidden",
        )
        assert sig.is_sufficient is True
        assert sig.signature_hash != ""
        assert sig.failure_mode_hash != ""
        assert "error_headline" in sig.contributing_fields
        assert "error_headline" in sig.failure_mode_fields
        assert '"error_headline":"Expected: button to be visible"' in sig.canonical_text
        assert '"error_headline":"Expected: button to be visible"' in sig.failure_mode_text

    def test_case_b_generic_headline_with_multiline_message(self) -> None:
        """Case B: When headline is generic, fallback scans normalized_message."""
        sig = compute_signature(
            category="target_closed",
            test_title="test generic headline",
            file="tests/click.spec.ts",
            headline="Error",
            normalized_message="Error\nlocator.click: Target closed\n=========================== logs ===========================",
        )
        assert sig.is_sufficient is True
        assert sig.signature_hash != ""
        assert sig.failure_mode_hash != ""
        assert "error_headline" in sig.contributing_fields
        assert "error_headline" in sig.failure_mode_fields
        assert '"error_headline":"locator.click: Target closed"' in sig.canonical_text
        assert '"error_headline":"locator.click: Target closed"' in sig.failure_mode_text

    def test_case_c_multiple_generic_lines_before_diagnostic_line(self) -> None:
        """Case C: Multiple generic lines skipped and volatile timeout duration sanitized."""
        sig = compute_signature(
            category="timeout",
            test_title="test multiple generic lines",
            file="tests/wait.spec.ts",
            headline=None,
            normalized_message="Error:\nException\npage.waitForSelector: Timeout 5000ms exceeded",
        )
        assert sig.is_sufficient is True
        assert sig.signature_hash != ""
        assert sig.failure_mode_hash != ""
        assert "error_headline" in sig.contributing_fields
        assert "error_headline" in sig.failure_mode_fields
        assert '"error_headline":"page.waitForSelector: Timeout <TIMEOUT>"' in sig.canonical_text
        assert '"error_headline":"page.waitForSelector: Timeout <TIMEOUT>"' in sig.failure_mode_text

    def test_case_d_generic_only_message_without_structured_evidence(self) -> None:
        """Case D: When all lines are generic and no structured evidence exists, signature is insufficient."""
        sig = compute_signature(
            category="unknown",
            test_title="test generic only",
            file="tests/generic.spec.ts",
            headline=None,
            normalized_message="Error\nException\nfailed",
        )
        assert sig.is_sufficient is False
        assert sig.signature_hash == ""
        assert sig.failure_mode_hash == ""
        assert sig.contributing_fields == ()
        assert sig.failure_mode_fields == ()
        assert sig.canonical_text == ""
        assert sig.failure_mode_text == ""
        assert sig.reason is not None
        assert "insufficient" in sig.reason

    def test_case_d_generic_headline_with_generic_only_message(self) -> None:
        """Case D variant: Generic headline + generic-only message remains insufficient."""
        sig = compute_signature(
            category="unknown",
            test_title="test generic only",
            file="tests/generic.spec.ts",
            headline="Error",
            normalized_message="Error\nException\nfailed",
        )
        assert sig.is_sufficient is False
        assert sig.signature_hash == ""
        assert sig.failure_mode_hash == ""
        assert sig.contributing_fields == ()
        assert sig.failure_mode_fields == ()
