"""Extract only recorded facts and explicitly label missing or unprocessed data."""

import hashlib
import json

from afra.ai.contracts import Evidence, EvidenceCollection, FailureInput
from afra.evidence.redaction import clean_text, redact

FIELDS = (
    "test_title",
    "suite_title",
    "file",
    "status",
    "category",
    "primary_error.message",
    "primary_error.normalized_message",
    "primary_error.category",
    "primary_error.stack",
    "primary_error.location",
    "primary_error.locator",
    "primary_error.expected",
    "primary_error.actual",
    "test_identity.project_name",
    "attempt_identity.retry",
    "attempt_identity.worker_index",
    "stdout",
    "stderr",
    "attachments",
)


def extract(source: FailureInput) -> EvidenceCollection:
    items: list[Evidence] = []
    missing = [
        "browser_version",
        "browser_runtime",
        "failure_duration_ms",
        "configured_timeout_ms",
        "passing_retry_history",
        "trace_contents",
        "screenshot_contents",
        "DOM_state",
    ]
    for field in FIELDS:
        value: object = source.evidence
        for part in field.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if value is None or value == "" or value == []:
            missing.append(field)
            continue
        # Attachment bodies were scrubbed during intake. Do not read paths or decode data.
        value = redact(value)
        rendered = clean_text(
            value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        )
        evidence_id = (
            "ev_" + hashlib.sha256((source.failure_id + ":" + field).encode()).hexdigest()[:16]
        )
        items.append(
            Evidence(
                id=evidence_id,
                source_failure_id=source.failure_id,
                source_path=f"failure:{source.failure_id}/evidence/{field}",
                field=field,
                value=rendered[:2000],
                truncated=len(rendered) > 2000,
                nature="metadata_only"
                if field == "attachments"
                else "derived"
                if "category" in field or "normalized" in field
                else "observed",
            )
        )
    return EvidenceCollection(
        items=tuple(items),
        missing=tuple(missing[:40]),
        limitations=(
            "Only persisted normalized failures are available; no original upload is reconstructed.",
            "Attachment metadata is not attachment inspection; paths are never opened.",
            "Missing fields are not evidence of absence; project labels do not establish browser runtime.",
        ),
    )
