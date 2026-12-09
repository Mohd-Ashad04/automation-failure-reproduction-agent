"""Opt in with AFRA_TEST_POSTGRES=1. All synthetic rows are rolled back."""

import os
import subprocess
import sys
from uuid import uuid4

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from afra.config import PROJECT_ROOT

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(os.getenv("AFRA_TEST_POSTGRES") != "1", reason="requires local afra_dev"),
]


@pytest.mark.skipif(
    os.getenv("AFRA_TEST_PG_MIGRATIONS") != "1", reason="requires disposable database opt-in"
)
async def test_disposable_database_migration_cycle():
    """A pre-existing cluster role must not block another database's migrations."""
    source = dotenv_values(PROJECT_ROOT / ".env.migrations").get("AFRA_MIGRATION_DATABASE_URL")
    assert source
    url = make_url(source)
    assert (url.get_backend_name(), url.get_driver_name(), url.host, url.database, url.username) == (
        "postgresql", "asyncpg", "127.0.0.1", "afra_dev", "postgres"
    )
    name = "afra_task006_" + uuid4().hex
    maintenance = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")

    async def database(action: str) -> None:
        async with maintenance.connect() as connection:
            assert await connection.scalar(text("SELECT current_database()")) == "postgres"
            # Only a generated lowercase ASCII identifier reaches this DDL statement.
            await connection.execute(text(f"{action} DATABASE {name}"))

    await database("CREATE")
    try:
        target = url.set(database=name).render_as_string(hide_password=False)
        environment = os.environ.copy()
        environment["AFRA_DATABASE_URL"] = target
        environment["AFRA_MIGRATION_DATABASE_URL"] = target

        def migrate(command: str, revision: str) -> None:
            result = subprocess.run(
                [sys.executable, "-m", "alembic", command, revision],
                cwd=PROJECT_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=90,
                check=False,
            )
            assert result.returncode == 0, f"Disposable migration {command} {revision} failed"

        migrate("upgrade", "head")
        target_engine = create_async_engine(url.set(database=name))
        try:
            async with target_engine.connect() as connection:
                constraints = set(
                    (await connection.scalars(
                        text(
                            "SELECT conname FROM pg_constraint WHERE conname IN "
                            "('fk_projects_org','fk_reports_tenant_parent',"
                            "'fk_failures_tenant_parent','uq_projects_org_id',"
                            "'uq_reports_org_id','ck_membership_role')"
                        )
                    )).all()
                )
                assert len(constraints) == 6
                protected = (await connection.execute(
                    text(
                        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class "
                        "WHERE relname IN ('organizations','organization_memberships',"
                        "'projects','reports','failures')"
                    )
                )).all()
                assert len(protected) == 5 and all(all(row) for row in protected)
            org = uuid4()
            async with target_engine.begin() as connection:
                await connection.execute(
                    text("INSERT INTO organizations VALUES (:id,'synthetic',now())"), {"id": org}
                )
            for revision in ("0004_membership_bootstrap", "0002_identity_membership"):
                migrate("downgrade", revision)
                async with target_engine.connect() as connection:
                    assert await connection.scalar(text("SELECT count(*) FROM organizations")) == 1
                migrate("upgrade", "head")
                async with target_engine.connect() as connection:
                    assert await connection.scalar(text("SELECT count(*) FROM organizations")) == 1
                    assert await connection.scalar(
                        text("SELECT count(*) FROM pg_policies WHERE tablename = 'organizations'")
                    ) == 2
        finally:
            await target_engine.dispose()
    finally:
        await database("DROP")
        await maintenance.dispose()
