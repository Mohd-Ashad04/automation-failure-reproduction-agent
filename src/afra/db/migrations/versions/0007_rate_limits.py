"""Add shared abuse counters and a dedicated PostgreSQL login."""

import sqlalchemy as sa
from alembic import op

revision = "0007_rate_limits"
down_revision = "0006_signed_tenant_proof"
branch_labels = None
depends_on = None


def upgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    schema = "afra_limits" if postgres else None
    if postgres:
        op.execute("""DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='afra_limiter') THEN
                CREATE ROLE afra_limiter LOGIN NOSUPERUSER NOBYPASSRLS
                    NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION;
            END IF;
            IF EXISTS (SELECT FROM pg_roles r WHERE rolname='afra_limiter' AND (
                NOT rolcanlogin OR rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication
                OR EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid)
                OR has_database_privilege(r.oid,current_database(),'CREATE')
                OR has_schema_privilege(r.oid,'public','CREATE')
                OR has_table_privilege(r.oid,'public.users','SELECT')
                OR has_table_privilege(r.oid,'afra_security.signing_key','SELECT')
                OR has_function_privilege(r.oid,'afra_security.issue_proof(uuid,uuid,integer,text)','EXECUTE')
            )) THEN RAISE EXCEPTION 'Unsafe AFRA limiter role privileges'; END IF;
        END $$""")
        op.execute("CREATE SCHEMA afra_limits")
        op.execute(
            "REVOKE ALL ON SCHEMA afra_limits FROM PUBLIC, afra_runtime, afra_auth, afra_limiter"
        )
        op.execute("GRANT USAGE ON SCHEMA afra_limits TO afra_limiter")

    op.create_table(
        "rate_limits",
        sa.Column("bucket", sa.LargeBinary(32), primary_key=True),
        sa.Column("expires_at", sa.BigInteger, primary_key=True),
        sa.Column("hits", sa.Integer, nullable=False),
        sa.CheckConstraint("hits > 0", name="ck_rate_limits_positive"),
        schema=schema,
    )
    op.create_index("ix_rate_limits_expires_at", "rate_limits", ["expires_at"], schema=schema)
    if postgres:
        op.execute(
            "REVOKE ALL ON afra_limits.rate_limits FROM PUBLIC, afra_runtime, afra_auth, afra_limiter"
        )
        op.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON afra_limits.rate_limits TO afra_limiter"
        )


def downgrade() -> None:
    postgres = op.get_bind().dialect.name == "postgresql"
    op.drop_table("rate_limits", schema="afra_limits" if postgres else None)
    if postgres:
        op.execute("DROP SCHEMA afra_limits")
