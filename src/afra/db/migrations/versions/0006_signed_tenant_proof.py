"""Separate authentication authority from transaction-bound tenant access."""

from alembic import op

revision = "0006_signed_tenant_proof"
down_revision = "0005_membership_savepoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public")
    op.execute("""DO $$ BEGIN
        IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='afra_auth') THEN
            CREATE ROLE afra_auth LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION;
        END IF;
        IF EXISTS (SELECT FROM pg_roles r WHERE rolname IN ('afra_auth','afra_runtime')
            AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication
            OR EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid))) THEN
            RAISE EXCEPTION 'Unsafe AFRA role privileges';
        END IF;
    END $$""")
    op.execute("CREATE SCHEMA afra_security")
    op.execute("REVOKE ALL ON SCHEMA afra_security FROM PUBLIC, afra_runtime, afra_auth")
    op.execute("GRANT USAGE ON SCHEMA afra_security TO afra_auth, afra_runtime")
    op.execute("CREATE TABLE afra_security.signing_key (id boolean PRIMARY KEY CHECK (id), secret bytea NOT NULL)")
    op.execute("REVOKE ALL ON afra_security.signing_key FROM PUBLIC, afra_runtime, afra_auth")
    op.execute("INSERT INTO afra_security.signing_key VALUES (true, public.gen_random_bytes(32))")
    op.execute("""CREATE FUNCTION afra_security.issue_proof(actor uuid, tenant uuid, backend integer, transaction_id text)
        RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE payload text; key bytea;
        BEGIN
            IF NOT EXISTS (SELECT FROM public.organization_memberships WHERE user_id=actor AND organization_id=tenant)
                OR backend <= 0 OR transaction_id !~ '^[0-9]+$' THEN
                RAISE EXCEPTION 'Invalid proof request' USING ERRCODE='42501';
            END IF;
            payload := json_build_object('user',actor,'org',tenant,'pid',backend,'tx',transaction_id,
                'exp',extract(epoch FROM clock_timestamp())+60)::text;
            SELECT secret INTO STRICT key FROM afra_security.signing_key;
            RETURN json_build_object('payload',payload,'mac',encode(public.hmac(convert_to(payload,'UTF8'),key,'sha256'),'hex'))::text;
        END $$""")
    op.execute("""CREATE FUNCTION afra_security.current_tenant() RETURNS uuid
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE proof json; payload text; claims json; key bytea; tenant uuid; actor uuid;
        BEGIN
            IF session_user <> 'afra_runtime' THEN RETURN NULL; END IF;
            proof := nullif(current_setting('afra.proof',true),'')::json;
            payload := proof->>'payload';
            IF payload IS NULL OR length(payload)>1024 THEN RETURN NULL; END IF;
            SELECT secret INTO STRICT key FROM afra_security.signing_key;
            IF proof->>'mac' IS DISTINCT FROM encode(public.hmac(convert_to(payload,'UTF8'),key,'sha256'),'hex') THEN RETURN NULL; END IF;
            claims := payload::json;
            IF (claims->>'pid')::integer IS DISTINCT FROM pg_backend_pid()
                OR claims->>'tx' IS DISTINCT FROM pg_current_xact_id()::text
                OR (claims->>'exp')::numeric IS NULL
                OR (claims->>'exp')::numeric <= extract(epoch FROM clock_timestamp()) THEN RETURN NULL; END IF;
            tenant := (claims->>'org')::uuid; actor := (claims->>'user')::uuid;
            IF NOT EXISTS (SELECT FROM public.organization_memberships WHERE user_id=actor AND organization_id=tenant) THEN RETURN NULL; END IF;
            RETURN tenant;
        EXCEPTION WHEN invalid_text_representation OR numeric_value_out_of_range THEN RETURN NULL;
        END $$""")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA afra_security FROM PUBLIC, afra_runtime, afra_auth")
    op.execute("GRANT EXECUTE ON FUNCTION afra_security.issue_proof(uuid,uuid,integer,text) TO afra_auth")
    op.execute("GRANT EXECUTE ON FUNCTION afra_security.current_tenant() TO afra_runtime")
    op.execute("GRANT USAGE ON SCHEMA public TO afra_auth")
    op.execute("GRANT SELECT, INSERT ON users, organizations, organization_memberships TO afra_auth")
    op.execute("REVOKE ALL ON users, organization_memberships FROM afra_runtime")
    op.execute("REVOKE INSERT ON organizations FROM afra_runtime")
    op.execute("REVOKE EXECUTE ON FUNCTION public.afra_membership_bootstrap_allowed(uuid) FROM afra_runtime")
    for table in ("organizations", "organization_memberships"):
        op.execute(f"CREATE POLICY auth_authority ON {table} TO afra_auth USING (true) WITH CHECK (true)")
    for table in ("organizations", "projects", "reports", "failures"):
        column = "id" if table == "organizations" else "organization_id"
        op.execute(f"ALTER POLICY tenant_scope ON {table} USING ({column}=afra_security.current_tenant()) WITH CHECK ({column}=afra_security.current_tenant())")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in ("organizations", "projects", "reports", "failures"):
        column = "id" if table == "organizations" else "organization_id"
        condition = f"{column}=NULLIF(current_setting('afra.organization_id',true),'')::uuid"
        op.execute(f"ALTER POLICY tenant_scope ON {table} USING ({condition}) WITH CHECK ({condition})")
    for table in ("organizations", "organization_memberships"):
        op.execute(f"DROP POLICY auth_authority ON {table}")
    op.execute("REVOKE SELECT, INSERT ON users, organizations, organization_memberships FROM afra_auth")
    op.execute("REVOKE USAGE ON SCHEMA public FROM afra_auth")
    op.execute("GRANT SELECT, INSERT ON users, organizations, organization_memberships TO afra_runtime")
    op.execute("GRANT EXECUTE ON FUNCTION public.afra_membership_bootstrap_allowed(uuid) TO afra_runtime")
    op.execute("DROP FUNCTION afra_security.issue_proof(uuid,uuid,integer,text)")
    op.execute("DROP FUNCTION afra_security.current_tenant()")
    op.execute("DROP TABLE afra_security.signing_key")
    op.execute("DROP SCHEMA afra_security")
