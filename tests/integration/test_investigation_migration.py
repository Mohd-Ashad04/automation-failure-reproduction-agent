"""Bidirectional SQLite migrations never touch a configured development database."""

import os
import sqlite3
import subprocess
import sys


def test_sqlite_migration_cycle(tmp_path):
    database = tmp_path / "disposable.sqlite"
    environment = os.environ.copy()
    environment["AFRA_DATABASE_URL"] = "sqlite+aiosqlite:///" + database.as_posix()
    environment["AFRA_MIGRATION_DATABASE_URL"] = environment["AFRA_DATABASE_URL"]
    for command, revision in (
        ("upgrade", "head"),
        ("downgrade", "0007_rate_limits"),
        ("upgrade", "head"),
    ):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", command, revision],
            env=environment,
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == 0, "Disposable SQLite migration failed"
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0008_investigations",
        )
        references = connection.execute("PRAGMA foreign_key_list(investigations)").fetchall()
        assert {(r[3], r[4]) for r in references} == {
            ("organization_id", "organization_id"),
            ("report_id", "report_id"),
            ("failure_id", "id"),
        }
