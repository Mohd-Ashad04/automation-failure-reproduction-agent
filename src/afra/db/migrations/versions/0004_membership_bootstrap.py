"""Limit runtime membership insertion to a newly created organization."""

from alembic import op

revision = "0004_membership_bootstrap"
down_revision = "0003_tenant_security"
branch_labels = None
depends_on = None

_actor = "NULLIF(current_setting('afra.user_id', true), '')::uuid"
_org = "NULLIF(current_setting('afra.organization_id', true), '')::uuid"


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        """
        CREATE FUNCTION public.afra_membership_bootstrap_allowed(target uuid)
        RETURNS boolean LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, public AS $$
            SELECT EXISTS (
                SELECT 1 FROM public.organizations AS o
                WHERE o.id = target
                  AND o.xmin::text = pg_current_xact_id()::text
            ) AND NOT EXISTS (
                SELECT 1 FROM public.organization_memberships AS m
                WHERE m.organization_id = target
            )
        $$
        """
    )
    op.execute("REVOKE ALL ON FUNCTION public.afra_membership_bootstrap_allowed(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.afra_membership_bootstrap_allowed(uuid) TO afra_runtime")
    op.execute("DROP POLICY new_membership ON organization_memberships")
    op.execute(
        "CREATE POLICY new_membership ON organization_memberships "
        f"FOR INSERT TO afra_runtime WITH CHECK (user_id = {_actor} "
        f"AND organization_id = {_org} "
        "AND public.afra_membership_bootstrap_allowed(organization_id))"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP POLICY new_membership ON organization_memberships")
    op.execute(
        "CREATE POLICY new_membership ON organization_memberships "
        f"FOR INSERT TO afra_runtime WITH CHECK (user_id = {_actor} AND organization_id = {_org})"
    )
    op.execute("REVOKE EXECUTE ON FUNCTION public.afra_membership_bootstrap_allowed(uuid) FROM afra_runtime")
    op.execute("DROP FUNCTION public.afra_membership_bootstrap_allowed(uuid)")
