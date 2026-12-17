"""Replay frozen AFRA Playwright evidence offline, then score the blinded predictions."""

import argparse
import asyncio
import json
import os
from hashlib import sha256
from pathlib import Path
from typing import get_args

from afra.ai.contracts import FindingCategory
from afra.ai.providers import MockModelProvider, ProviderGateway, configured_provider

from .diagnose import Prediction, diagnose, source_from_report
from .oracle import LABELS, Label

FIXTURES = Path(__file__).with_name("fixtures")
FROZEN_REPORT_DIGEST = "c61c5648e073a11af1195ec09e021dc502a68b8cb938fa2c4347cdbd769be40b"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_labels(reports: dict, witnesses: dict) -> None:
    if reports.keys() != LABELS.keys() or witnesses.keys() != LABELS.keys():
        raise ValueError("Unexpected case inventory")
    for case, label in LABELS.items():
        expected = {"control": label.control, "fault": label.fault}
        if json.dumps(expected, sort_keys=True) != json.dumps(witnesses[case], sort_keys=True):
            raise ValueError(f"{case}: witness mismatch")
        attempt = reports[case]["suites"][0]["specs"][0]["tests"][0]["results"][0]
        messages = [e["message"] for e in attempt["errors"]]
        if attempt["status"] != "failed" or bool(messages) != bool(label.observed_fragment):
            raise ValueError(f"{case}: unexpected attempt")
        if messages and label.observed_fragment not in messages[0]:
            raise ValueError(f"{case}: expected observation absent")


def fraction(numerator: int, denominator: int) -> dict:
    return {
        "n": numerator,
        "d": denominator,
        "rate": numerator / denominator if denominator else None,
    }


def score(rows: dict[str, Prediction], labels: dict[str, Label], provider: bool) -> dict:
    if not rows or rows.keys() != labels.keys():
        raise ValueError("Incomplete cohort")
    symptoms = targets = correct_refs = refs = unsupported = hypotheses = fp = negatives = 0
    abstained = insufficient = failures = completed = 0
    cases = {}
    for case, row in rows.items():
        label = labels[case]
        expected = set(label.symptoms)
        predicted = {f.category for f in row.findings}
        symptoms += predicted == expected
        fp += len(predicted - expected)
        negatives += len(get_args(FindingCategory)) - len(expected)
        target = row.hypotheses[0].category if row.hypotheses else None
        if provider:
            targets += target == label.target
            failures += row.status != "completed"
            if label.target == "unknown":
                insufficient += 1
                abstained += target == "unknown"
        completed += row.completed
        claims = row.hypotheses if provider else row.findings
        for claim in claims:
            matches = claim.category == label.target if provider else claim.category in expected
            valid = sum(
                matches and row.fields.get(ref) in label.required_fields for ref in claim.supporting
            )
            correct_refs += valid
            refs += len(claim.supporting)
            if provider:
                # v1 annotates positive evidence only; no gold contradiction references.
                refs += len(claim.contradicting)
                hypotheses += 1
                unsupported += claim.unsupported or valid == 0
        cases[case] = {
            "input_sha256": row.digest,
            "symptoms": sorted(predicted),
            "top_target": target,
            "status": row.status,
            "completed": row.completed,
        }
    count = len(rows)

    def usage(field: str) -> dict:
        values = [getattr(r.usage, field) for r in rows.values()]
        measured = [v for v in values if v is not None]
        return {"tokens": sum(measured) if measured else None, "reporting_cases": len(measured)}

    return {
        "cases": cases,
        "symptom_agreement": fraction(symptoms, count),
        "target_agreement": fraction(targets, count if provider else 0),
        "citation_precision": fraction(correct_refs, refs),
        "unsupported_hypotheses": fraction(unsupported, hypotheses),
        "symptom_false_positive_rate": fraction(fp, negatives),
        "unknown_handling": fraction(abstained, insufficient),
        "completion": fraction(completed, count),
        "provider_failure": fraction(failures, count if provider else 0),
        "mean_latency_ms": sum(r.latency_ms for r in rows.values()) / count,
        "usage": {"input": usage("input_units"), "output": usage("output_units")},
    }


async def benchmark(directory: Path = FIXTURES, gemini_free: bool = False) -> dict:
    reports = read(directory / "reports.json")
    arms = {"deterministic": None, "mock": ProviderGateway(MockModelProvider())}
    if gemini_free:
        digest = sha256(json.dumps(reports, sort_keys=True).encode()).hexdigest()
        if directory.resolve() != FIXTURES.resolve() or digest != FROZEN_REPORT_DIGEST:
            raise ValueError("Gemini accepts only the frozen AFRA cohort")
        from afra.config import load_environment

        load_environment()
        if os.environ.get("AFRA_LLM_PROVIDER") != "gemini":
            raise ValueError("Explicit Gemini configuration is required")
        arms["gemini"] = configured_provider()
    sources = {case: source_from_report(case, raw) for case, raw in reports.items()}
    predictions = {}
    for arm, gateway in arms.items():
        predictions[arm] = {
            case: await diagnose(source, gateway) for case, source in sources.items()
        }
    verify_labels(reports, read(directory / "witnesses.json"))
    return {arm: score(rows, LABELS, arm != "deterministic") for arm, rows in predictions.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, default=FIXTURES)
    parser.add_argument(
        "--confirm-free-gemini",
        action="store_true",
        help="Also call configured Gemini after verifying a free-only project and quota",
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(benchmark(args.capture, args.confirm_free_gemini)), indent=2))
