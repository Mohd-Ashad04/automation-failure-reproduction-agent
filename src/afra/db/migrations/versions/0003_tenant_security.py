"""Constrain tenant relationships and isolate runtime access."""

import sqlalchemy as sa
from alembic import op

revision = "0003_tenant_security"
down_revision = "0002_identity_membership"
branch_labels = None
depends_on = None

parents = (("reports", "projects", "project_id"), ("failures", "reports", "report_id"))
org = "NULLIF(current_setting('afra.organization_id', true), '')::uuid"
actor = "NULLIF(current_setting('afra.user_id', true), '')::uuid"
policies = {
    "organizations": f"id = {org}",
    "projects": f"organization_id = {org}",
    "reports": f"organization_id = {org}",
    "failures": f"organization_id = {org}",
}


def upgrade() -> None:
    conn = op.get_bind()
    pg = conn.dialect.name == "postgresql"
    if pg:
        op.execute("SET LOCAL lock_timeout = '5s'")
        op.execute(
            "LOCK TABLE projects, reports, failures, organizations, organization_memberships IN SHARE ROW EXCLUSIVE MODE"
        )
    for child, parent, key in (("projects", "organizations", "organization_id"), *parents):
        predicate = f"p.id=c.{key}"
        if child != "projects":
            predicate += " AND p.organization_id=c.organization_id"
        if conn.scalar(
            sa.text(
                f"SELECT EXISTS (SELECT 1 FROM {child} c WHERE NOT EXISTS (SELECT 1 FROM {parent} p WHERE {predicate}))"
            )
        ):
            raise RuntimeError(f"Inconsistent ownership in {child}; migration stopped")
    if conn.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM organization_memberships WHERE role NOT IN ('OWNER','ADMIN','MEMBER'))"
        )
    ):
        raise RuntimeError("Invalid membership role; migration stopped")
    with op.batch_alter_table("projects") as b:
        b.create_foreign_key("fk_projects_org", "organizations", ["organization_id"], ["id"])
        b.create_unique_constraint("uq_projects_org_id", ["organization_id", "id"])
    for child, parent, key in parents:
        with op.batch_alter_table(
            child, naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s"}
        ) as b:
            old = next(
                f
                for f in sa.inspect(conn).get_foreign_keys(child)
                if f["constrained_columns"] == [key]
            )
            b.drop_constraint(old["name"] or f"fk_{child}_{key}", type_="foreignkey")
            b.create_foreign_key(
                f"fk_{child}_tenant_parent",
                parent,
                ["organization_id", key],
                ["organization_id", "id"],
            )
            if child == "reports":
                b.create_unique_constraint("uq_reports_org_id", ["organization_id", "id"])
    with op.batch_alter_table("organization_memberships") as b:
        b.create_check_constraint("ck_membership_role", "role IN ('OWNER','ADMIN','MEMBER')")
    if not pg:
        return
    # Roles are cluster-wide; a second AFRA database may reuse this restricted login.
    op.execute(
        """DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'afra_runtime') THEN
                CREATE ROLE afra_runtime LOGIN NOSUPERUSER NOBYPASSRLS
                    NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION;
            END IF;
        END $$"""
    )
    if conn.scalar(
        sa.text(
            "SELECT NOT rolcanlogin OR rolsuper OR rolbypassrls OR rolcreatedb "
            "OR rolcreaterole OR rolreplication OR EXISTS "
            "(SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid) "
            "FROM pg_roles WHERE rolname = 'afra_runtime'"
        )
    ):
        raise RuntimeError("Existing AFRA runtime role has unsafe privileges; migration stopped")
    if conn.scalar(
        sa.text(
            "SELECT has_schema_privilege('afra_runtime','public','CREATE') OR has_database_privilege('afra_runtime',current_database(),'CREATE')"
        )
    ):
        raise RuntimeError("Runtime inherits schema creation privileges; migration stopped")
    op.execute("GRANT USAGE ON SCHEMA public TO afra_runtime")
    op.execute(
        "GRANT SELECT, INSERT ON organizations, organization_memberships, users, projects, reports, failures TO afra_runtime"
    )
    for table in (*policies, "organization_memberships"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    for table, condition in policies.items():
        op.execute(
            f"CREATE POLICY tenant_scope ON {table} TO afra_runtime USING ({condition}) WITH CHECK ({condition})"
        )
    op.execute(
        f"CREATE POLICY own_memberships ON organization_memberships FOR SELECT TO afra_runtime USING (user_id = {actor})"
    )
    op.execute(
        f"CREATE POLICY new_membership ON organization_memberships FOR INSERT TO afra_runtime WITH CHECK (user_id = {actor} AND organization_id = {org})"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table in (*policies, "organization_memberships"):
            for policy in (
                ("own_memberships", "new_membership")
                if table == "organization_memberships"
                else ("tenant_scope",)
            ):
                op.execute(f"DROP POLICY {policy} ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
        op.execute(
            "REVOKE SELECT, INSERT ON organizations, organization_memberships, users, projects, reports, failures FROM afra_runtime"
        )
        op.execute("REVOKE USAGE ON SCHEMA public FROM afra_runtime")
        # The login may be shared with another database in this PostgreSQL cluster.
        # Keep its lifecycle separate from this database's schema rollback.
    with op.batch_alter_table("organization_memberships") as b:
        b.drop_constraint("ck_membership_role", type_="check")
    for child, parent, key in reversed(parents):
        with op.batch_alter_table(child) as b:
            b.drop_constraint(f"fk_{child}_tenant_parent", type_="foreignkey")
            b.create_foreign_key(f"fk_{child}_{key}", parent, [key], ["id"])
            if child == "reports":
                b.drop_constraint("uq_reports_org_id", type_="unique")
    with op.batch_alter_table("projects") as b:
        b.drop_constraint("uq_projects_org_id", type_="unique")
        b.drop_constraint("fk_projects_org", type_="foreignkey")
