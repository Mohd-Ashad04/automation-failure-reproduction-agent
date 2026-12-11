"""Project, report ingestion, and failure retrieval endpoints."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, HttpUrl
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from afra.api.abuse import AbuseRoute, check_upload
from afra.api.auth.dependencies import current_membership, require_roles
from afra.db.models import Failure, OrganizationMembership, OrganizationRole, Project, Report
from afra.db.session import get_session
from afra.evidence.normalize import normalize_report
from afra.evidence.redaction import clean_text
from afra.evidence.redaction import redact as _redact
from afra.intake.report_loader import parse_report
from afra.models import ReportLoadError

router = APIRouter(tags=["projects"], route_class=AbuseRoute)
SessionDep = Annotated[AsyncSession, Depends(get_session)]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    repository_url: HttpUrl | None = None


MembershipDep = Annotated[OrganizationMembership, Depends(current_membership)]


@router.get("/projects")
async def list_projects(session: SessionDep, membership: MembershipDep) -> list[dict[str, object]]:
    rows = (await session.scalars(select(Project).where(Project.organization_id == membership.organization_id))).all()
    return [_project_json(row) for row in rows]


@router.post("/projects", status_code=201)
async def create_project(payload: ProjectCreate, session: SessionDep, membership: Annotated[OrganizationMembership, Depends(require_roles(OrganizationRole.OWNER, OrganizationRole.ADMIN))]) -> dict[str, object]:
    row = Project(organization_id=membership.organization_id, name=payload.name.strip(), repository_url=str(payload.repository_url) if payload.repository_url else None)
    if not row.name:
        raise HTTPException(422, "Project name cannot be blank")
    session.add(row)
    await session.flush()
    return _project_json(row)


@router.post("/projects/{project_id}/reports", status_code=201)
async def ingest_report(
    request: Request,
    project_id: UUID,
    session: SessionDep,
    membership: MembershipDep,
    file: Annotated[UploadFile, File()],
    run_id: Annotated[str | None, Form(max_length=255)] = None,
) -> dict[str, object]:
    organization_id = membership.organization_id
    project = await session.scalar(select(Project).where(Project.id == str(project_id), Project.organization_id == organization_id))
    if project is None:
        raise HTTPException(404, detail={"detail": "Project not found", "code": "PROJECT_NOT_FOUND", "status": 404})
    await check_upload(request, organization_id, membership.user_id)
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, detail={"detail": "Report exceeds 10 MiB limit", "code": "UPLOAD_TOO_LARGE", "status": 413})
    source_name = clean_text(Path(file.filename or "playwright-report.json").name)[:255]
    try:
        data = _redact(json.loads(raw.decode("utf-8")))
        parsed = parse_report(data, Path("upload.json"), run_id=clean_text(run_id) if run_id else None)
    except (ValueError, RecursionError, ReportLoadError) as exc:
        raise HTTPException(400, detail={"detail": "Invalid Playwright report", "code": "INVALID_REPORT", "status": 400}) from exc
    normalized = normalize_report(parsed)
    stats = dataclasses.asdict(parsed.stats) if parsed.stats else {}
    total_tests = len(normalized.tests)
    report = Report(organization_id=organization_id, project_id=project.id, run_id=normalized.run_id, source_file=source_name, total_tests=total_tests, total_failures=len(normalized.failures), stats=_redact(stats))
    failure_rows: list[Failure] = []
    for failure in normalized.failures:
        signature = failure.signature
        evidence = _redact(dataclasses.asdict(failure))
        failure_rows.append(Failure(organization_id=organization_id, report_id="", test_title=str(_redact(failure.test_title)), test_key=str(_redact(failure.test_identity.test_key)) if failure.test_identity else None, file=str(_redact(failure.file)) if failure.file else None, category=failure.category, signature_hash=signature.signature_hash if signature else None, failure_mode_hash=signature.failure_mode_hash if signature else None, is_sufficient=signature.is_sufficient if signature else False, evidence=evidence))
    session.add(report)
    await session.flush()
    for failure_row in failure_rows:
        failure_row.report_id = report.id
    session.add_all(failure_rows)
    await session.flush()
    return _report_json(report, failure_rows)


@router.get("/projects/{project_id}/reports")
async def list_reports(project_id: UUID, session: SessionDep, membership: MembershipDep) -> list[dict[str, object]]:
    organization_id = membership.organization_id
    rows = (await session.scalars(select(Report).where(Report.project_id == str(project_id), Report.organization_id == organization_id).order_by(Report.created_at.desc()))).all()
    return [_report_json(row, []) for row in rows]


@router.get("/reports/{report_id}")
async def get_report(report_id: UUID, session: SessionDep, membership: MembershipDep) -> dict[str, object]:
    organization_id = membership.organization_id
    row = await session.scalar(select(Report).where(Report.id == str(report_id), Report.organization_id == organization_id))
    if row is None:
        raise HTTPException(404, detail={"detail": "Report not found", "code": "REPORT_NOT_FOUND", "status": 404})
    failures = (await session.scalars(select(Failure).where(Failure.report_id == row.id, Failure.organization_id == organization_id))).all()
    return _report_json(row, failures)


@router.get("/reports/{report_id}/failures")
async def list_failures(report_id: UUID, session: SessionDep, membership: MembershipDep) -> list[dict[str, object]]:
    organization_id = membership.organization_id
    rows = (await session.scalars(select(Failure).where(Failure.report_id == str(report_id), Failure.organization_id == organization_id))).all()
    return [_failure_json(row) for row in rows]


def _project_json(row: Project) -> dict[str, object]:
    return {"id": row.id, "organization_id": row.organization_id, "name": row.name, "repository_url": row.repository_url, "created_at": row.created_at.isoformat()}


def _failure_json(row: Failure) -> dict[str, object]:
    return {"id": row.id, "test_title": row.test_title, "file": row.file, "test_key": row.test_key, "signature_hash": row.signature_hash, "failure_mode_hash": row.failure_mode_hash, "category": row.category, "is_sufficient": row.is_sufficient, "evidence": row.evidence}


def _report_json(row: Report, failures: Sequence[Failure]) -> dict[str, object]:
    return {"id": row.id, "project_id": row.project_id, "run_id": row.run_id, "source_file": row.source_file, "total_tests": row.total_tests, "total_failures": row.total_failures, "stats": row.stats, "failures": [_failure_json(failure) for failure in failures], "created_at": row.created_at.isoformat()}
