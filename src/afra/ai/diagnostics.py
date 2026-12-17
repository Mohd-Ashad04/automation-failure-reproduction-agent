"""Interpret recorded symptoms independently of a hypothesis provider."""

import hashlib
import re

from afra.ai.contracts import (
    DiagnosticFinding,
    EvidenceCollection,
    FindingCategory,
    FindingCertainty,
)

# Match primary error text only. Test names, attachments and arbitrary logs are not signals.
RULES: tuple[tuple[FindingCategory, re.Pattern[str], str], ...] = (
    (
        "timeout",
        re.compile(r"\b(?:timeout(?:error)?|timed out)\b", re.IGNORECASE),
        "The primary error reports a timeout.",
    ),
    (
        "locator_resolution",
        re.compile(
            r"\b(?:resolved to (?:0|no) elements|element(?: is| was)? (?:detached|not found|not visible|not enabled|not stable)|waiting for locator)\b",
            re.IGNORECASE,
        ),
        "The primary error describes a locator resolution or actionability issue.",
    ),
    (
        "strict_mode",
        re.compile(
            r"\b(?:strict[- ]mode violation|resolved to (?:[2-9]|[1-9][0-9]+) elements)\b", re.IGNORECASE
        ),
        "The primary error indicates ambiguity under locator strictness.",
    ),
    (
        "assertion",
        re.compile(
            r"\b(?:assertionerror|assertion failed|expect(?:\.soft|\.poll)?\s*\()|\bexpected:[\s\S]*\breceived:",
            re.IGNORECASE,
        ),
        "The primary error reports a failed assertion or expectation.",
    ),
    (
        "navigation",
        re.compile(
            r"\b(?:page\.goto|frame\.goto|waitfornavigation|navigation (?:failed|interrupted|timeout|aborted))\b",
            re.IGNORECASE,
        ),
        "The primary error identifies a navigation operation or failure.",
    ),
    (
        "execution_interruption",
        re.compile(
            r"\b(?:target closed|(?:target page, context or browser|browser|context|page)(?: has been| was)? closed|browser disconnected|worker (?:exited|terminated|crashed)|executable (?:doesn.t exist|missing)|test (?:was )?interrupted)\b",
            re.IGNORECASE,
        ),
        "The primary error describes a browser, page or execution interruption.",
    ),
    (
        "network",
        re.compile(
            r"\b(?:net::err_[a-z0-9_]+|econnreset|econnrefused|enotfound|connection refused|network error|failed to fetch)\b",
            re.IGNORECASE,
        ),
        "The primary error contains a network error signal.",
    ),
)
NORMALIZED_CATEGORIES: dict[str, FindingCategory] = {
    "timeout": "timeout",
    "locator_failure": "locator_resolution",
    "assertion_mismatch": "assertion",
    "navigation_failure": "navigation",
}


def classify(failure_id: str, evidence: EvidenceCollection) -> tuple[DiagnosticFinding, ...]:
    by_field = {item.field: item for item in evidence.items}
    message = by_field.get("primary_error.message")
    findings: list[DiagnosticFinding] = []
    limitation = "A recorded symptom does not establish a root cause."

    def finding(
        category: FindingCategory,
        refs: tuple[str, ...],
        explanation: str,
        certainty: FindingCertainty,
        limits: tuple[str, ...],
    ) -> DiagnosticFinding:
        return DiagnosticFinding(
            id="df_" + hashlib.sha256(f"{failure_id}:{category}".encode()).hexdigest()[:16],
            category=category,
            supporting=refs,
            explanation=explanation,
            certainty=certainty,
            limitations=limits,
        )

    if message and message.value.strip():
        matches = [
            (category, explanation)
            for category, rule, explanation in RULES
            if rule.search(message.value)
        ]
        limits: tuple[str, ...] = (limitation,)
        if len(matches) > 1:
            limits += ("Multiple symptoms were recorded. Their causal order is unknown.",)
        findings.extend(
            finding(category, (message.id,), explanation, "explicit_signal", limits)
            for category, explanation in matches
        )

    if not findings:
        normalized = by_field.get("primary_error.category") or by_field.get("category")
        category = NORMALIZED_CATEGORIES.get(normalized.value) if normalized else None
        if category is not None and normalized is not None:
            findings.append(
                finding(
                    category,
                    (normalized.id,),
                    "The stored normalized category suggests this symptom.",
                    "normalized_label",
                    (limitation, "No explicit primary error signal was recognized."),
                )
            )
        elif message and message.value.strip():
            findings.append(
                finding(
                    "unknown",
                    (message.id,),
                    "No supported symptom rule matched the primary error.",
                    "insufficient",
                    (limitation,),
                )
            )

    if not message or not message.value.strip() or message.truncated:
        findings.append(
            finding(
                "insufficient_evidence",
                (message.id,) if message else (),
                "Primary error text is missing, empty or truncated.",
                "insufficient",
                (
                    "Available evidence cannot establish what happened outside the recorded excerpt.",
                ),
            )
        )
    return tuple(findings)
