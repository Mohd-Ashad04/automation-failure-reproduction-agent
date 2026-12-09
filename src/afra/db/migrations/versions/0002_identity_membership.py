"""Add user identity, organizations, and explicit memberships."""

import sqlalchemy as sa
from alembic import op

revision = "0002_identity_membership"
down_revision = "0001_backend_mvp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "organization_memberships",
        sa.Column("id", sa.Uuid(as_uuid=False), primary_key=True),
        sa.Column("user_id", sa.Uuid(as_uuid=False), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("organization_id", sa.Uuid(as_uuid=False), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("role", sa.String(6), nullable=False),
    )
    op.create_index("ix_memberships_user_org", "organization_memberships", ["user_id", "organization_id"], unique=True)
    op.create_index("ix_memberships_organization", "organization_memberships", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_memberships_organization", table_name="organization_memberships")
    op.drop_index("ix_memberships_user_org", table_name="organization_memberships")
    op.drop_table("organization_memberships")
    op.drop_table("organizations")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
