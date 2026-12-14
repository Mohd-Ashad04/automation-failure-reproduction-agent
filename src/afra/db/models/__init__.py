"""SQLAlchemy persistence models."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import Enum as PyEnum

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base shared by application tables and Alembic."""


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class OrganizationRole(str, PyEnum):
    """Explicit organization permissions."""

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("ix_users_email", "email", unique=True),)

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    memberships: Mapped[list[OrganizationMembership]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    memberships: Mapped[list[OrganizationMembership]] = relationship(back_populates="organization", cascade="all, delete-orphan")


class OrganizationMembership(Base):
    __tablename__ = "organization_memberships"
    __table_args__ = (
        Index("ix_memberships_user_org", "user_id", "organization_id", unique=True),
        Index("ix_memberships_organization", "organization_id"),
        CheckConstraint("role IN ('OWNER','ADMIN','MEMBER')", name="ck_membership_role"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), ForeignKey("users.id"), nullable=False)
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), ForeignKey("organizations.id"), nullable=False)
    role: Mapped[OrganizationRole] = mapped_column(SAEnum(OrganizationRole, native_enum=False), nullable=False)
    user: Mapped[User] = relationship(back_populates="memberships")
    organization: Mapped[Organization] = relationship(back_populates="memberships")


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_organization", "organization_id"), UniqueConstraint("organization_id","id",name="uq_projects_org_id"))

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), ForeignKey("organizations.id", name="fk_projects_org"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    repository_url: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    reports: Mapped[list[Report]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_organization_project", "organization_id", "project_id"), UniqueConstraint("organization_id","id",name="uq_reports_org_id"), ForeignKeyConstraint(["organization_id","project_id"],["projects.organization_id","projects.id"],name="fk_reports_tenant_parent"))

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    project_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    run_id: Mapped[str | None] = mapped_column(String(255))
    source_file: Mapped[str] = mapped_column(String(255), nullable=False)
    total_tests: Mapped[int] = mapped_column(Integer, default=0)
    total_failures: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    project: Mapped[Project] = relationship(back_populates="reports")
    failures: Mapped[list[Failure]] = relationship(back_populates="report", cascade="all, delete-orphan")


class Failure(Base):
    __tablename__ = "failures"
    __table_args__ = (
        UniqueConstraint("organization_id", "report_id", "id", name="uq_failures_tenant_source"),
        Index("ix_failures_organization_report", "organization_id", "report_id"),
        Index("ix_failures_signature", "signature_hash"),
        Index("ix_failures_mode", "failure_mode_hash"),
        ForeignKeyConstraint(["organization_id","report_id"],["reports.organization_id","reports.id"],name="fk_failures_tenant_parent"),
    )

    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    report_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    test_title: Mapped[str] = mapped_column(Text, nullable=False)
    test_key: Mapped[str | None] = mapped_column(Text)
    file: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_hash: Mapped[str | None] = mapped_column(String(64))
    failure_mode_hash: Mapped[str | None] = mapped_column(String(64))
    is_sufficient: Mapped[bool] = mapped_column(default=False)
    evidence: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    report: Mapped[Report] = relationship(back_populates="failures")


class Investigation(Base):
    __tablename__ = "investigations"
    __table_args__ = (
        UniqueConstraint("organization_id", "request_id", name="uq_investigations_request"),
        ForeignKeyConstraint(["organization_id", "report_id", "failure_id"],
            ["failures.organization_id", "failures.report_id", "failures.id"], name="fk_investigations_source"),
        Index("ix_investigations_source", "organization_id", "report_id", "failure_id"),
        Index("ix_investigations_status", "organization_id", "status"),
        CheckConstraint("attempts BETWEEN 1 AND 3", name="ck_investigations_attempts"),
        CheckConstraint("status IN ('awaiting_approval','completed','failed','cancelled')", name="ck_investigations_status"),
    )
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=_uuid)
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    report_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    failure_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    request_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    version: Mapped[int] = mapped_column(Integer, default=1)
    document: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
