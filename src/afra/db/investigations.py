"""Tenant/project-scoped, bounded historical retrieval from existing normalized rows."""

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from afra.ai.contracts import FailureInput, HistoricalMatch, RetrievalResult
from afra.db.models import Failure, Investigation, Report


def _text(source: FailureInput, parent: str, key: str) -> str:
    value = source.evidence.get(parent)
    return str(value.get(key) or "")[:2000] if isinstance(value, dict) else ""


def similarity(left: str, right: str) -> float:
    """Bounded linear character-trigram Jaccard; no quadratic diff on untrusted text."""
    left, right = left[:2000].casefold(), right[:2000].casefold()
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    a = {left[i : i + 3] for i in range(max(1, len(left) - 2))}
    b = {right[i : i + 3] for i in range(max(1, len(right) - 2))}
    return len(a & b) / len(a | b)


async def retrieve(
    session: AsyncSession, organization: str, report: Report, source: FailureInput
) -> RetrievalResult:
    message = Failure.evidence["primary_error"]["normalized_message"].as_string()
    stack = Failure.evidence["primary_error"]["stack"].as_string()
    project = Failure.evidence["test_identity"]["project_name"].as_string()
    rows = (
        await session.execute(
            select(
                Failure.id,
                Failure.report_id,
                Failure.category,
                Failure.signature_hash,
                Failure.failure_mode_hash,
                func.substr(message, 1, 2000),
                func.substr(stack, 1, 2000),
                func.substr(project, 1, 200),
            )
            .join(
                Report,
                (Report.id == Failure.report_id)
                & (Report.organization_id == Failure.organization_id),
            )
            .where(
                Failure.organization_id == organization,
                Report.organization_id == organization,
                Report.project_id == report.project_id,
                Report.created_at < report.created_at,
                Report.id != report.id,
            )
            .order_by(
                case(
                    (Failure.signature_hash == source.signature_hash, 0),
                    (Failure.failure_mode_hash == source.failure_mode_hash, 1),
                    else_=2,
                ),
                Report.created_at.desc(),
                Failure.id,
            )
            .limit(100)
        )
    ).all()
    matches: list[HistoricalMatch] = []
    for row in rows:
        msg = similarity(_text(source, "primary_error", "normalized_message"), row[5] or "")
        stk = similarity(_text(source, "primary_error", "stack"), row[6] or "")
        exact = bool(source.signature_hash and row[3] == source.signature_hash)
        mode = bool(source.failure_mode_hash and row[4] == source.failure_mode_hash)
        score = (
            1.0
            if exact
            else 0.9
            if mode
            else 0.6 * msg + 0.2 * stk + 0.2 * (row[2] == source.category)
        )
        if score < 0.5:
            continue
        label = _text(source, "test_identity", "project_name")
        matches.append(
            HistoricalMatch(
                failure_id=row[0],
                report_id=row[1],
                method="signature" if exact else "failure_mode" if mode else "metadata",
                score=score,
                reasons=(
                    "Matching signature"
                    if exact
                    else "Matching failure mode"
                    if mode
                    else "Similar error metadata",
                ),
                message_similarity=msg,
                stack_similarity=stk,
                environment="unknown"
                if not label or not row[7]
                else "matching_project_label"
                if label == row[7]
                else "different_project_label",
            )
        )
    selected = sorted(matches, key=lambda m: (-m.score, m.failure_id))[:5]
    for index, match in enumerate(selected):
        verdict = await session.scalar(
            select(Investigation.document["evaluation"]["verdict"].as_string())
            .where(
                Investigation.organization_id == organization,
                Investigation.failure_id == match.failure_id,
                Investigation.report_id == match.report_id,
                Investigation.status == "completed",
            )
            .order_by(Investigation.created_at.desc())
            .limit(1)
        )
        if verdict in {"REPRODUCED", "NOT_REPRODUCED", "INCONCLUSIVE"}:
            selected[index] = HistoricalMatch.model_validate(
                {**match.model_dump(), "prior_verdict": verdict}
            )
    return RetrievalResult(matches=tuple(selected), considered=len(rows))
