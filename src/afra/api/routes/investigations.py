"""Authorized synchronous investigations with explicit, idempotent approval."""

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field
from sqlalchemy import Text, func, select, update
from sqlalchemy.exc import IntegrityError

from afra.ai.contracts import Contract, FailureInput, InvestigationDocument, StageRecord
from afra.ai.workflow import analyze, evaluate, execute, mark, report
from afra.api.abuse import AbuseRoute, check_investigation
from afra.api.auth.dependencies import require_roles
from afra.api.routes.projects import MembershipDep, SessionDep
from afra.db.investigations import retrieve
from afra.db.models import Failure, Investigation, OrganizationMembership, OrganizationRole, Report
from afra.evidence.redaction import redact

router = APIRouter(tags=["investigations"], route_class=AbuseRoute)
AdminDep = Annotated[
    OrganizationMembership, Depends(require_roles(OrganizationRole.OWNER, OrganizationRole.ADMIN))
]


class Create(Contract):
    request_id: UUID
    failure_id: UUID


class Approval(Contract):
    approved: Literal[True]
    experiment_ids: tuple[str, ...] = Field(min_length=1, max_length=4)


async def _source(
    session: SessionDep, organization: str, report_id: str, failure_id: str
) -> tuple[Report, FailureInput]:
    parent = await session.scalar(
        select(Report).where(Report.id == report_id, Report.organization_id == organization)
    )
    # Bound materialization before fetching the JSON evidence body.
    size = await session.scalar(
        select(func.length(Failure.evidence.cast(Text))).where(
            Failure.id == failure_id,
            Failure.report_id == report_id,
            Failure.organization_id == organization,
        )
    )
    if parent is None or size is None:
        raise HTTPException(404, "Failure not found")
    if size > 131072:
        raise HTTPException(413, "Normalized evidence exceeds investigation limit")
    failure = await session.scalar(
        select(Failure).where(
            Failure.id == failure_id,
            Failure.report_id == report_id,
            Failure.organization_id == organization,
        )
    )
    assert failure is not None
    return parent, FailureInput.model_validate(
        {
            "failure_id": failure.id,
            "report_id": parent.id,
            "category": failure.category,
            "signature_hash": failure.signature_hash,
            "failure_mode_hash": failure.failure_mode_hash,
            "evidence": redact(failure.evidence),
        }
    )


async def _get(session: SessionDep, membership: MembershipDep, identity: UUID) -> Investigation:
    row = await session.scalar(
        select(Investigation)
        .where(
            Investigation.id == str(identity),
            Investigation.organization_id == membership.organization_id,
        )
        .with_for_update()
    )
    if row is None:
        raise HTTPException(404, "Investigation not found")
    return row


def _json(row: Investigation) -> dict[str, object]:
    return {
        "id": row.id,
        "report_id": row.report_id,
        "failure_id": row.failure_id,
        "status": row.status,
        "attempts": row.attempts,
        "version": row.version,
        "document": row.document,
    }


async def _save(
    session: SessionDep, row: Investigation, doc: InvestigationDocument, status: str
) -> None:
    version = row.version
    updated = await session.execute(
        update(Investigation)
        .where(
            Investigation.id == row.id,
            Investigation.organization_id == row.organization_id,
            Investigation.version == version,
        )
        .values(
            document=doc.model_dump(mode="json"),
            status=status,
            version=version + 1,
            attempts=row.attempts,
        )
        .returning(Investigation.id)
        .execution_options(synchronize_session=False)
    )
    if updated.scalar_one_or_none() is None:
        raise HTTPException(409, "Investigation changed; retrieve and retry")
    await session.refresh(row)


async def _analyze(request: Request, session: SessionDep, row: Investigation) -> None:
    parent, source = await _source(session, row.organization_id, row.report_id, row.failure_id)
    try:
        async with asyncio.timeout(20):
            history = await retrieve(session, row.organization_id, parent, source)
            doc = await analyze(source, history, request.app.state.investigation_provider)
    except TimeoutError:
        # Database cancellation can abort PostgreSQL transactions; leave rollback/retry to caller.
        raise HTTPException(
            503, "Investigation deadline exceeded; retry the same request ID"
        ) from None
    status = "failed" if any(s.status == "failed" for s in doc.stages) else "awaiting_approval"
    await _save(session, row, doc, status)


@router.post("/reports/{report_id}/investigations", status_code=201)
async def create_investigation(
    report_id: UUID,
    payload: Create,
    request: Request,
    session: SessionDep,
    membership: MembershipDep,
) -> dict[str, object]:
    await check_investigation(request, membership.organization_id, membership.user_id)
    await _source(session, membership.organization_id, str(report_id), str(payload.failure_id))
    query = select(Investigation).where(
        Investigation.organization_id == membership.organization_id,
        Investigation.request_id == str(payload.request_id),
    )
    row = await session.scalar(query)
    if row is None:
        try:
            async with session.begin_nested():
                row = Investigation(
                    organization_id=membership.organization_id,
                    report_id=str(report_id),
                    failure_id=str(payload.failure_id),
                    request_id=str(payload.request_id),
                    status="failed",
                )
                session.add(row)
                await session.flush()
                await _analyze(request, session, row)
        except IntegrityError:
            row = await session.scalar(query)
            if row is None:
                raise HTTPException(409, "Investigation conflict") from None
    if row.report_id != str(report_id) or row.failure_id != str(payload.failure_id):
        raise HTTPException(409, "Request ID belongs to a different source")
    return _json(row)


@router.get("/investigations/{investigation_id}")
async def get_investigation(
    investigation_id: UUID, session: SessionDep, membership: MembershipDep
) -> dict[str, object]:
    return _json(await _get(session, membership, investigation_id))


@router.get("/investigations/{investigation_id}/status")
async def get_status(
    investigation_id: UUID, session: SessionDep, membership: MembershipDep
) -> dict[str, object]:
    row = await _get(session, membership, investigation_id)
    return {
        "id": row.id,
        "status": row.status,
        "attempts": row.attempts,
        "stages": row.document.get("stages", []),
        "diagnosis_status": row.document.get("diagnosis_status"),
    }


@router.get("/investigations/{investigation_id}/report")
async def get_investigation_report(
    investigation_id: UUID, session: SessionDep, membership: MembershipDep
) -> dict[str, object]:
    row = await _get(session, membership, investigation_id)
    return {
        "status": row.status,
        "provisional": row.status != "completed",
        "report": row.document.get("report"),
    }


@router.get("/investigations/{investigation_id}/experiments")
async def get_experiments(
    investigation_id: UUID, session: SessionDep, membership: MembershipDep
) -> dict[str, object]:
    row = await _get(session, membership, investigation_id)
    return {"plans": row.document.get("plans", []), "results": row.document.get("results", [])}


@router.post("/investigations/{investigation_id}/execute")
async def execute_investigation(
    investigation_id: UUID,
    payload: Approval,
    request: Request,
    session: SessionDep,
    membership: AdminDep,
) -> dict[str, object]:
    await check_investigation(request, membership.organization_id, membership.user_id)
    row = await _get(session, membership, investigation_id)
    if row.status not in {"awaiting_approval", "completed"}:
        raise HTTPException(409, "Investigation is not awaiting approval")
    doc = InvestigationDocument.model_validate(row.document)
    selected = set(payload.experiment_ids)
    if not selected <= {p.id for p in doc.plans} or len(selected) != len(payload.experiment_ids):
        raise HTTPException(422, "Unknown or duplicate experiment")
    assert doc.evidence is not None
    results = list(doc.results)
    started = datetime.now(UTC)
    for item in doc.plans:
        if item.id in selected and item.id not in {r.experiment_id for r in results}:
            results.append(await execute(item, doc.evidence, membership.user_id))
    _, source = await _source(session, row.organization_id, row.report_id, row.failure_id)
    doc = mark(doc.model_copy(update={"results": tuple(results)}), "execution", started=started)
    started = datetime.now(UTC)
    doc = mark(
        doc.model_copy(update={"evaluation": evaluate(doc.results, source.signature_hash, None)}),
        "evaluation",
        started=started,
    )
    await _save(
        session,
        row,
        report(doc, source),
        "completed" if len(results) == len(doc.plans) else "awaiting_approval",
    )
    return _json(row)


@router.post("/investigations/{investigation_id}/retry")
async def retry_investigation(
    investigation_id: UUID, request: Request, session: SessionDep, membership: AdminDep
) -> dict[str, object]:
    await check_investigation(request, membership.organization_id, membership.user_id)
    row = await _get(session, membership, investigation_id)
    if row.status != "failed" or row.attempts >= 3:
        raise HTTPException(409, "Investigation cannot be retried")
    row.attempts += 1
    await _analyze(request, session, row)
    return _json(row)


@router.post("/investigations/{investigation_id}/cancel")
async def cancel_investigation(
    investigation_id: UUID, session: SessionDep, membership: AdminDep
) -> dict[str, object]:
    row = await _get(session, membership, investigation_id)
    if row.status == "completed":
        raise HTTPException(409, "Completed investigation cannot be cancelled")
    doc = InvestigationDocument.model_validate(row.document)
    doc = doc.model_copy(
        update={
            "stages": tuple(
                StageRecord(name=s.name, status="cancelled") if s.status == "pending" else s
                for s in doc.stages
            )
        }
    )
    await _save(session, row, doc, "cancelled")
    return _json(row)
