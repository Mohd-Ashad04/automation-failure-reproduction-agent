"""Blind diagnostic arms. Inputs are report evidence only."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from afra.ai.contracts import DiagnosticFinding, FailureInput, Hypothesis, RetrievalResult, Usage
from afra.ai.diagnostics import classify
from afra.ai.evidence import extract
from afra.ai.providers import ProviderGateway
from afra.ai.workflow import analyze, evaluate, execute, mark, report
from afra.evidence.normalize import normalize_report
from afra.evidence.redaction import redact
from afra.intake.report_loader import parse_report


def source_from_report(case: str, raw: object) -> FailureInput:
    parsed = parse_report(redact(raw), Path("upload.json"), run_id="controlled-v1")
    (failure,) = normalize_report(parsed).failures
    sig = failure.signature
    return FailureInput.model_validate(
        {
            "failure_id": str(uuid5(NAMESPACE_URL, f"afra/v1/{case}/failure")),
            "report_id": str(uuid5(NAMESPACE_URL, f"afra/v1/{case}/report")),
            "category": failure.category,
            "signature_hash": sig.signature_hash if sig else None,
            "failure_mode_hash": sig.failure_mode_hash if sig else None,
            "evidence": redact(asdict(failure)),
        }
    )


@dataclass(frozen=True)
class Prediction:
    digest: str
    fields: dict[str, str]
    findings: tuple[DiagnosticFinding, ...]
    hypotheses: tuple[Hypothesis, ...]
    status: str
    completed: bool
    latency_ms: float
    usage: Usage


async def diagnose(source: FailureInput, gateway: ProviderGateway | None) -> Prediction:
    digest = sha256(source.model_dump_json().encode()).hexdigest()
    start = perf_counter()
    hypotheses: tuple[Hypothesis, ...] = ()
    status, completed, usage = "classifier_only", True, Usage()
    if gateway is None:
        evidence = extract(source)
        findings = classify(source.failure_id, evidence)
        completed = bool(findings)
    else:
        doc = await analyze(source, RetrievalResult(matches=(), considered=0), gateway)
        if doc.evidence is None:
            raise ValueError("Workflow did not return its evidence collection")
        evidence, findings, usage = doc.evidence, doc.findings, doc.usage
        status = doc.diagnosis_status or "not_attempted"
        if doc.hypotheses is not None:
            hypotheses = doc.hypotheses.hypotheses
            results = tuple(
                [await execute(p, evidence, "controlled-evidence-review") for p in doc.plans]
            )
            doc = mark(doc.model_copy(update={"results": results}), "execution")
            verdict = evaluate(results, source.signature_hash, None)
            doc = report(mark(doc.model_copy(update={"evaluation": verdict}), "evaluation"), source)
        completed = all(stage.status == "completed" for stage in doc.stages)
    return Prediction(
        digest,
        {e.id: e.field for e in evidence.items},
        findings,
        hypotheses,
        status,
        completed,
        (perf_counter() - start) * 1000,
        usage,
    )
