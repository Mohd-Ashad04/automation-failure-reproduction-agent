"""Windows private deployment operations. Never targets the development cluster."""

import argparse
import asyncio
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".afra_private"
PORT = 55432
DATABASE = "afra_private"


def run(command, *, env=None):
    # A Windows database child can inherit PIPE handles and keep communicate()
    # blocked after pg_ctl exits. Long-lived services must not inherit pipes.
    result = subprocess.run(
        command,
        env=env,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )
    if result.returncode:
        # Commands can include credential-bearing SQL; never forward stderr or argv.
        raise RuntimeError("Deployment command failed; diagnostic output withheld")


def config(name):
    values = dotenv_values(STATE / name)
    if not values or any(value is None for value in values.values()):
        raise RuntimeError("Missing deployment configuration")
    return values


def write_config(name, values):
    with (STATE / name).open("x", encoding="utf-8") as file:
        file.write("\n".join(key + "=" + value for key, value in values.items()) + "\n")


def target():
    url = make_url(config("admin.env")["AFRA_MIGRATION_DATABASE_URL"])
    if (url.host, url.port, url.database, url.username) != (
        "127.0.0.1",
        PORT,
        DATABASE,
        "postgres",
    ):
        raise RuntimeError("Unexpected private database target")
    return url


def pg_environment(url):
    return {
        **os.environ,
        "PGHOST": "127.0.0.1",
        "PGPORT": str(PORT),
        "PGDATABASE": url.database,
        "PGUSER": url.username,
        "PGPASSWORD": url.password,
        "PGCONNECT_TIMEOUT": "5",
    }


async def execute_admin(url, sql, parameters=None):
    engine = create_async_engine(url, isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(text(sql), parameters or {})
            return result.scalar() if result.returns_rows else None
    finally:
        await engine.dispose()


def initialize(args):
    if (STATE / "pgdata").exists() or (STATE / "runtime.env").exists():
        raise RuntimeError("Initialization never overwrites an existing deployment")
    admin_password = secrets.token_urlsafe(48)
    password_file = STATE / "init-password"
    password_file.write_text(admin_password, encoding="utf-8")
    try:
        run(
            [
                str(args.pg_bin / "initdb.exe"),
                "-D",
                str(STATE / "pgdata"),
                "-U",
                "postgres",
                "--auth=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
                "--pwfile",
                str(password_file),
            ]
        )
    finally:
        password_file.unlink(missing_ok=True)
    with (STATE / "pgdata" / "postgresql.conf").open("a") as file:
        file.write(
            "\nlisten_addresses='127.0.0.1'\nport=55432\nlog_statement='none'\nlog_min_error_statement=panic\n"
        )
    url = URL.create(
        "postgresql+asyncpg",
        username="postgres",
        password=admin_password,
        host="127.0.0.1",
        port=PORT,
        database=DATABASE,
    )
    write_config(
        "admin.env", {"AFRA_MIGRATION_DATABASE_URL": url.render_as_string(hide_password=False)}
    )
    run(
        [
            str(args.pg_bin / "pg_ctl.exe"),
            "-D",
            str(STATE / "pgdata"),
            "-l",
            str(STATE / "postgres.log"),
            "start",
            "-w",
        ]
    )
    asyncio.run(execute_admin(url.set(database="postgres"), "CREATE DATABASE afra_private"))
    # Explicit migration process; never inherited by the API.
    env = {
        **os.environ,
        "AFRA_ENV": "private",
        "AFRA_DATABASE_URL": url.render_as_string(hide_password=False),
        "AFRA_MIGRATION_DATABASE_URL": url.render_as_string(hide_password=False),
    }
    run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
    values = {
        "AFRA_ENV": "private",
        "AFRA_ALLOWED_HOSTS": "localhost,127.0.0.1",
        "AFRA_CORS_ORIGINS": "https://localhost:8443",
        "AFRA_JWT_SECRET": secrets.token_urlsafe(48),
        "AFRA_JWT_ISSUER": "afra-private",
        "AFRA_JWT_AUDIENCE": "afra-private-api",
        "AFRA_RATE_LIMIT_SECRET": secrets.token_urlsafe(48),
    }
    for role, key in (
        ("afra_runtime", "AFRA_DATABASE_URL"),
        ("afra_auth", "AFRA_AUTH_DATABASE_URL"),
        ("afra_limiter", "AFRA_RATE_LIMIT_DATABASE_URL"),
    ):
        password = secrets.token_urlsafe(48)
        # Role names are constants, password is generated URL-safe ASCII; no user SQL input.
        asyncio.run(execute_admin(url, f"ALTER ROLE {role} PASSWORD '{password}'"))
        values[key] = url.set(username=role, password=password).render_as_string(
            hide_password=False
        )
    write_config("runtime.env", values)
    openssl = shutil.which(args.openssl)
    if not openssl:
        raise RuntimeError("OpenSSL executable is required")
    run(
        [
            openssl,
            "req",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-days",
            "30",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout",
            str(STATE / "tls.key"),
            "-out",
            str(STATE / "tls.crt"),
        ]
    )
    print("Private cluster, independent credentials and 30-day TLS certificate initialized.")


def start():
    # Refuse inherited administrative credentials; do not silently replace caller configuration.
    if os.getenv("AFRA_MIGRATION_DATABASE_URL"):
        raise RuntimeError("Remove administrative credentials from the runtime environment")
    for key, value in config("runtime.env").items():
        os.environ.setdefault(key, value)
    if os.environ.get("AFRA_ENV") != "private":
        raise RuntimeError("Private profile required")
    from afra.deployment import DeploymentSettings

    DeploymentSettings.from_environment()
    from afra.api.operations import configure_logging

    configure_logging()
    import uvicorn

    server = uvicorn.Server(
        uvicorn.Config(
            "afra.api.app:app",
            host="127.0.0.1",
            port=8443,
            ssl_certfile=str(STATE / "tls.crt"),
            ssl_keyfile=str(STATE / "tls.key"),
            ssl_version=ssl.PROTOCOL_TLS_SERVER,
            proxy_headers=False,
            server_header=False,
            access_log=False,
            log_config=None,
            limit_concurrency=32,
            backlog=32,
            timeout_keep_alive=5,
            timeout_graceful_shutdown=15,
        )
    )
    marker = STATE / "stop-request"
    marker.unlink(missing_ok=True)

    async def serve():
        async def watch():
            while not server.should_exit:
                if marker.exists():
                    server.should_exit = True
                    marker.unlink()
                    return
                await asyncio.sleep(0.5)

        watcher = asyncio.create_task(watch())
        try:
            await server.serve()
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)

    asyncio.run(serve())


def backup(args):
    url = target()
    destination = STATE / "backups"
    destination.mkdir(exist_ok=True)
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "_" + uuid4().hex + ".dump"
    archive = destination / name
    run(
        [str(args.pg_bin / "pg_dump.exe"), "--format=custom", "--file", str(archive)],
        env=pg_environment(url),
    )
    print("Protected backup created:", name)
    return archive


def restore_check(args):
    url = target()
    archive = backup(args)
    name = "afra_restore_" + uuid4().hex
    asyncio.run(execute_admin(url.set(database="postgres"), "CREATE DATABASE " + name))
    restored = url.set(database=name)
    try:
        run(
            [
                str(args.pg_bin / "pg_restore.exe"),
                "--exit-on-error",
                "--single-transaction",
                "--dbname",
                name,
                str(archive),
            ],
            env=pg_environment(restored),
        )
        for query in (
            "SELECT version_num FROM alembic_version",
            "SELECT count(*) FROM users",
            "SELECT count(*) FROM organizations",
            "SELECT count(*) FROM projects",
            "SELECT count(*) FROM reports",
            "SELECT count(*) FROM failures",
            "SELECT count(*) FROM investigations",
            "SELECT encode(secret,'hex') FROM afra_security.signing_key",
        ):
            # Compare signing material in memory, never output it.
            assert asyncio.run(execute_admin(url, query)) == asyncio.run(
                execute_admin(restored, query)
            )
        assert (
            asyncio.run(
                execute_admin(
                    restored,
                    "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relname IN ('organizations','organization_memberships','projects','reports','failures','investigations')",
                )
            )
            == 6
        )
        print(
            "Restore verified: application counts, revision, signing material and forced RLS preserved."
        )
    finally:
        # Only the generated disposable name is ever removed; active database is never overwritten.
        asyncio.run(execute_admin(url.set(database="postgres"), "DROP DATABASE " + name))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action", choices=["init", "start", "stop", "backup", "restore-check", "status"]
    )
    parser.add_argument("--pg-bin", type=Path, required=True)
    parser.add_argument("--openssl", default="openssl")
    args = parser.parse_args()
    if not STATE.is_dir() or STATE.is_symlink():
        raise RuntimeError("Use private-deploy.ps1 to establish protected state first")
    if args.action == "init":
        initialize(args)
    elif args.action == "start":
        start()
    elif args.action == "stop":
        (STATE / "stop-request").touch()
    elif args.action == "backup":
        backup(args)
    elif args.action == "restore-check":
        restore_check(args)
    else:
        import httpx

        with httpx.Client(
            verify=ssl.create_default_context(cafile=str(STATE / "tls.crt")), trust_env=False
        ) as client:
            response = client.get("https://localhost:8443/api/v1/health/ready")
            response.raise_for_status()
            print(json.dumps(response.json()))


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - CLI must never expose secret-bearing errors.
        # Safe operator error; captured child output may contain secrets.
        print("Private deployment action failed; no credentials displayed.", file=sys.stderr)
        sys.exit(1)
