"""Persist bounded investigations under the existing signed tenant proof policy."""

import sqlalchemy as sa
from alembic import op

revision = "0008_investigations"
down_revision = "0007_rate_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("failures") as batch:
        batch.create_unique_constraint(
            "uq_failures_tenant_source", ["organization_id", "report_id", "id"]
        )
    op.create_table(
        "investigations",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("organization_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("report_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("failure_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("request_id", sa.Uuid(as_uuid=False), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("document", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "request_id", name="uq_investigations_request"),
        sa.ForeignKeyConstraint(
            ["organization_id", "report_id", "failure_id"],
            ["failures.organization_id", "failures.report_id", "failures.id"],
            name="fk_investigations_source",
        ),
        sa.CheckConstraint("attempts BETWEEN 1 AND 3", name="ck_investigations_attempts"),
        sa.CheckConstraint(
            "status IN ('awaiting_approval','completed','failed','cancelled')",
            name="ck_investigations_status",
        ),
    )
    op.create_index(
        "ix_investigations_source", "investigations", ["organization_id", "report_id", "failure_id"]
    )
    op.create_index("ix_investigations_status", "investigations", ["organization_id", "status"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE investigations ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE investigations FORCE ROW LEVEL SECURITY")
        op.execute(
            "CREATE POLICY tenant_isolation ON investigations USING (organization_id = afra_security.current_tenant()) WITH CHECK (organization_id = afra_security.current_tenant())"
        )
        op.execute(
            "REVOKE ALL ON investigations FROM PUBLIC, afra_auth, afra_limiter, afra_runtime"
        )
        op.execute("GRANT SELECT, INSERT, UPDATE ON investigations TO afra_runtime")


def downgrade() -> None:
    # Destructive rollback is for disposable test databases or an operator-approved backup plan.
    op.drop_table("investigations")
    with op.batch_alter_table("failures") as batch:
        batch.drop_constraint("uq_failures_tenant_source", type_="unique")
