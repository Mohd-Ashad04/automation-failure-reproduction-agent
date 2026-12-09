"""Initial project, report, and normalized failure tables."""

import sqlalchemy as sa
from alembic import op

revision = "0001_backend_mvp"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("projects",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("repository_url", sa.String(2048)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_projects_organization", "projects", ["organization_id"])
    op.create_table("reports",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=False), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("run_id", sa.String(255)),
        sa.Column("source_file", sa.String(255), nullable=False),
        sa.Column("total_tests", sa.Integer(), nullable=False),
        sa.Column("total_failures", sa.Integer(), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_reports_organization_project", "reports", ["organization_id", "project_id"])
    op.create_table("failures",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("report_id", sa.Uuid(as_uuid=False), sa.ForeignKey("reports.id"), nullable=False),
        sa.Column("test_title", sa.Text(), nullable=False),
        sa.Column("test_key", sa.Text()),
        sa.Column("file", sa.Text()),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("signature_hash", sa.String(64)),
        sa.Column("failure_mode_hash", sa.String(64)),
        sa.Column("is_sufficient", sa.Boolean(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
    )
    op.create_index("ix_failures_organization_report", "failures", ["organization_id", "report_id"])
    op.create_index("ix_failures_signature", "failures", ["signature_hash"])
    op.create_index("ix_failures_mode", "failures", ["failure_mode_hash"])


def downgrade() -> None:
    op.drop_index("ix_failures_mode", table_name="failures")
    op.drop_index("ix_failures_signature", table_name="failures")
    op.drop_index("ix_failures_organization_report", table_name="failures")
    op.drop_table("failures")
    op.drop_index("ix_reports_organization_project", table_name="reports")
    op.drop_table("reports")
    op.drop_index("ix_projects_organization", table_name="projects")
    op.drop_table("projects")
