"""Sequential, bounded analysis. Evidence recipes cannot establish reproduction."""

import asyncio
import hashlib
import json
import re
from datetime import UTC, datetime

from pydantic import ValidationError

from afra.ai.contracts import (
    DiagnosisStatus,
    Evaluation,
    EvidenceCollection,
    ExperimentPlan,
    ExperimentResult,
    FailureInput,
    HypothesisBatch,
    InvestigationDocument,
    ProviderInput,
    RecipeID,
    RetrievalResult,
    StageName,
    StageRecord,
)
from afra.ai.diagnostics import classify
from afra.ai.evidence import extract
from afra.ai.providers import ProviderError, ProviderGateway
from afra.evidence.redaction import redact

STAGES: tuple[StageName, ...] = (
    "evidence",
    "history",
    "hypotheses",
    "planning",
    "execution",
    "evaluation",
    "report",
)
RECIPES: tuple[RecipeID, ...] = (
    "review_timeout",
    "compare_retries",
    "compare_browsers",
    "inspect_locator",
)


def plan(evidence: EvidenceCollection, hypotheses: HypothesisBatch) -> tuple[ExperimentPlan, ...]:
    fields = {item.field for item in evidence.items}
    required = (
        "primary_error.message",
        "attempt_identity.retry",
        "test_identity.project_name",
        "dom_snapshot",
    )
    return tuple(
        ExperimentPlan(
            id="ex_" + hashlib.sha256(recipe.encode()).hexdigest()[:16],
            recipe=recipe,
            description=f"Inspect stored {field}; no test or browser is executed.",
            hypotheses=tuple(h.id for h in hypotheses.hypotheses),
            evidence_ids=tuple(e.id for e in evidence.items if e.field == field),
            required_inputs=(field,),
            preconditions=("Explicit owner/admin approval",),
            timeout_seconds=2,
            max_items=40,
            expected_observations="Recorded values only; missing data stays unknown.",
            available=recipe == "review_timeout" and field in fields,
            unavailable_reason=None
            if recipe == "review_timeout" and field in fields
            else "Complete retry/browser outcomes or DOM observations were not retained; isolated metadata cannot support comparison.",
        )
        for recipe, field in zip(RECIPES, required, strict=True)
    )


async def execute(
    plan: ExperimentPlan, evidence: EvidenceCollection, actor: str
) -> ExperimentResult:
    started = datetime.now(UTC)
    if plan.recipe not in RECIPES:
        raise ValueError("Unknown recipe")
    status = "completed"
    error = None
    observations: tuple[str, ...] = ()
    try:
        async with asyncio.timeout(plan.timeout_seconds):
            await asyncio.sleep(0)
            messages = [
                item.value
                for item in evidence.items[: plan.max_items]
                if item.id in plan.evidence_ids
            ]
            if plan.recipe == "review_timeout":
                intervals = sorted(
                    {
                        match
                        for message in messages
                        for match in re.findall(r"(?i)timeout\s+(\d{1,9})\s*ms", message)
                    }
                )
                observations = (
                    "Recorded timeout intervals (ms): "
                    + (", ".join(intervals) or "none explicitly stated"),
                    "The configured timeout, actual elapsed time and cause are unverified.",
                )
            if not plan.available:
                status = "unavailable"
                observations = (plan.unavailable_reason or "Evidence unavailable",)
    except TimeoutError:
        status, error = "failed", "EXPERIMENT_TIMEOUT"
    return ExperimentResult.model_validate(
        {
            "experiment_id": plan.id,
            "status": status,
            "started_at": started,
            "finished_at": datetime.now(UTC),
            "approved_by": actor,
            "observations": observations,
            "evidence_ids": plan.evidence_ids,
            "error_code": error,
        }
    )


def evaluate(
    results: tuple[ExperimentResult, ...], signature: str | None, test_key: str | None
) -> Evaluation:
    executed = [r for r in results if r.status == "completed" and r.executed_test]
    verdict = "INCONCLUSIVE"
    rationale = "Stored-evidence analysis is not a fresh test execution."
    if (
        signature
        and test_key
        and any(
            r.observed_signature == signature
            and r.observed_test_key == test_key
            and not r.test_passed
            for r in executed
        )
    ):
        verdict, rationale = (
            "REPRODUCED",
            "A fresh test matched both test identity and failure signature.",
        )
    elif executed and all(r.test_passed and r.observed_test_key == test_key for r in executed):
        verdict, rationale = (
            "NOT_REPRODUCED",
            "The same test completed without the original failure in these bounded runs.",
        )
    elif executed:
        rationale = (
            "A different failure or insufficient matching evidence cannot establish reproduction."
        )
    return Evaluation.model_validate(
        {
            "verdict": verdict,
            "rationale": rationale,
            "experiment_ids": tuple(r.experiment_id for r in results),
            "matching_criteria": "Fresh test execution, same test key and exact normalized failure signature.",
            "uncertainty": (
                "No inference of absence from missing observations.",
                "Evidence-only recipes do not reproduce failures.",
            ),
        }
    )


def mark(
    doc: InvestigationDocument,
    name: StageName,
    error: str | None = None,
    started: datetime | None = None,
) -> InvestigationDocument:
    now = datetime.now(UTC)
    refs = tuple(e.id for e in doc.evidence.items) if doc.evidence else ()
    return doc.model_copy(
        update={
            "stages": tuple(
                StageRecord(
                    name=s.name,
                    status="failed" if error else "completed",
                    started_at=started,
                    finished_at=now,
                    evidence_ids=refs,
                    error_code=error,
                )
                if s.name == name
                else s
                for s in doc.stages
            )
        }
    )


def report(doc: InvestigationDocument, source: FailureInput) -> InvestigationDocument:
    started = datetime.now(UTC)
    content = {
        "summary": "Provisional investigation; root cause is unverified.",
        "original_failure": {
            "failure_id": source.failure_id,
            "report_id": source.report_id,
            "category": source.category,
        },
        "observed_evidence": doc.evidence.model_dump(mode="json") if doc.evidence else None,
        "deterministic_findings": [finding.model_dump(mode="json") for finding in doc.findings],
        "diagnosis_status": doc.diagnosis_status,
        "deterministic_history": doc.history.model_dump(mode="json") if doc.history else None,
        "model_hypotheses": doc.hypotheses.model_dump(mode="json") if doc.hypotheses else None,
        "proposed_experiments": [p.model_dump(mode="json") for p in doc.plans],
        "verified_experiment_outputs": [r.model_dump(mode="json") for r in doc.results],
        "reproduction": doc.evaluation.model_dump(mode="json") if doc.evaluation else None,
        "limitations": "Confidence is uncalibrated; metadata is not attachment inspection; no browser rerun occurred.",
        "next_action": "Review competing explanations and collect missing evidence in an isolated approved runner.",
    }
    return mark(
        InvestigationDocument.model_validate({**doc.model_dump(), "report": redact(content)}),
        "report",
        started=started,
    )


async def analyze(
    source: FailureInput, history: RetrievalResult, gateway: ProviderGateway
) -> InvestigationDocument:
    doc = InvestigationDocument(
        stages=tuple(StageRecord(name=n) for n in STAGES), diagnosis_status="not_attempted"
    )
    stage: StageName = "evidence"
    started = datetime.now(UTC)
    try:
        evidence = extract(source)
        findings = classify(source.failure_id, evidence)
        doc = mark(
            doc.model_copy(update={"evidence": evidence, "findings": findings}),
            stage,
            started=started,
        )
        stage = "history"
        doc = mark(doc.model_copy(update={"history": history}), stage)
        stage = "hypotheses"
        started = datetime.now(UTC)
        response = await gateway.generate(
            ProviderInput(
                evidence=evidence,
                history=history,
                source_category=source.category,
                findings=findings,
            )
        )
        hypotheses = HypothesisBatch.model_validate(redact(json.loads(response.content)))
        valid = {e.id for e in evidence.items}
        if len({h.id for h in hypotheses.hypotheses}) != len(hypotheses.hypotheses) or any(
            not set(h.supporting + h.contradicting) <= valid for h in hypotheses.hypotheses
        ):
            raise ProviderError("INVALID_EVIDENCE_REFERENCE")
        hypotheses = hypotheses.model_copy(
            update={"hypotheses": tuple(sorted(hypotheses.hypotheses, key=lambda h: -h.confidence))}
        )
        doc = mark(
            doc.model_copy(
                update={
                    "hypotheses": hypotheses,
                    "diagnosis_status": "completed",
                    "provider": str(redact(response.provider)),
                    "usage": response.usage,
                }
            ),
            stage,
            started=started,
        )
        stage = "planning"
        started = datetime.now(UTC)
        doc = mark(
            doc.model_copy(update={"plans": plan(evidence, hypotheses)}), stage, started=started
        )
        started = datetime.now(UTC)
        doc = mark(
            doc.model_copy(update={"evaluation": evaluate((), source.signature_hash, None)}),
            "evaluation",
            started=started,
        )
        return report(doc, source)
    except ProviderError as exc:
        failure_code = exc.code
        state: DiagnosisStatus = (
            "rejected"
            if exc.code
            in {
                "INVALID_PROVIDER_OUTPUT",
                "INVALID_EVIDENCE_REFERENCE",
                "PROVIDER_OUTPUT_TOO_LARGE",
            }
            else "unavailable"
        )
    except (ValidationError, ValueError, TypeError, RecursionError):
        failure_code = "INVALID_STAGE_OUTPUT"
        state = "rejected"
    doc = mark(doc, stage, failure_code, started)
    if stage == "hypotheses":
        return report(doc.model_copy(update={"diagnosis_status": state}), source)
    return doc
