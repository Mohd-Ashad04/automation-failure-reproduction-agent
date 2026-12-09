"""Allow organization bootstrap inside SQLAlchemy savepoints."""

from alembic import op

revision = "0005_membership_savepoints"
down_revision = "0004_membership_bootstrap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.afra_membership_bootstrap_allowed(target uuid)
        RETURNS boolean LANGUAGE sql SECURITY DEFINER
        SET search_path = pg_catalog, public AS $$
            SELECT EXISTS (
                SELECT 1 FROM public.organizations AS o
                WHERE o.id = target
                  AND o.created_at >= transaction_timestamp()
                  AND o.created_at <= clock_timestamp()
            ) AND NOT EXISTS (
                SELECT 1 FROM public.organization_memberships AS m
                WHERE m.organization_id = target
            )
        $$
        """
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.afra_membership_bootstrap_allowed(target uuid)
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
