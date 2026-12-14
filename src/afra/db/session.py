"""Async SQLAlchemy engine and session configuration."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from afra.config import PROJECT_ROOT, load_environment
from afra.deployment import DeploymentSettings

load_environment()
DeploymentSettings.from_environment()

DATABASE_URL = os.getenv("AFRA_DATABASE_URL") or f"sqlite+aiosqlite:///{PROJECT_ROOT / 'afra.db'}"
engine = create_async_engine(DATABASE_URL, pool_pre_ping=True, hide_parameters=True)
if engine.dialect.name == "sqlite":
    @event.listens_for(engine.sync_engine, "connect")
    def sqlite_integrity(connection: Any, _: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")


SessionFactory = async_sessionmaker(engine, expire_on_commit=False)
_auth_url = os.getenv("AFRA_AUTH_DATABASE_URL")
auth_engine = create_async_engine(_auth_url, pool_pre_ping=True, hide_parameters=True) if _auth_url else None


async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield a request-scoped session with explicit transaction ownership."""
    async with SessionFactory() as session, session.begin():
        if engine.dialect.name == "postgresql":
            if engine.url.username != "afra_runtime":
                raise RuntimeError("Configure the restricted AFRA runtime login")
            safe = await session.scalar(text("SELECT current_user=session_user AND current_user='afra_runtime' AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) FROM pg_roles WHERE rolname=current_user"))
            if not safe:
                raise RuntimeError("Unsafe database runtime privileges")
        yield session


async def get_auth_session(request: Request, session: Annotated[AsyncSession, Depends(get_session)]) -> AsyncIterator[AsyncSession]:
    """Trusted identity pool; PostgreSQL never falls back to the data credential."""
    if session.get_bind().dialect.name != "postgresql":
        yield session
        return
    authority = getattr(request.app.state, "auth_engine", auth_engine)
    if authority is None:
        raise HTTPException(503, "Authentication authority is not configured")
    if authority.url.username != "afra_auth":
        raise HTTPException(503, "Authentication authority requires its separate login")
    data_url = session.get_bind().engine.url
    if (authority.url.host, authority.url.port, authority.url.database) != (data_url.host, data_url.port, data_url.database):
        raise HTTPException(503, "Authentication authority target mismatch")
    factory = async_sessionmaker(authority, expire_on_commit=False)
    async with factory() as auth, auth.begin():
        safe = await auth.scalar(text("SELECT current_user=session_user AND current_user='afra_auth' AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb) FROM pg_roles WHERE rolname=current_user"))
        if not safe:
            raise HTTPException(503, "Unsafe authentication authority configuration")
        yield auth


async def authorize_transaction(session: AsyncSession, authority: AsyncSession, user: str, org: str) -> None:
    if session.get_bind().dialect.name != "postgresql":
        return
    pid, transaction_id = (await session.execute(text("SELECT pg_backend_pid(), pg_current_xact_id()::text"))).one()
    proof = await authority.scalar(text("SELECT afra_security.issue_proof(CAST(:user AS uuid),CAST(:org AS uuid),:pid,:tx)"), {"user": user, "org": org, "pid": pid, "tx": transaction_id})
    if not isinstance(proof, str):
        raise HTTPException(403, "Organization authorization failed")
    await session.execute(text("SELECT set_config('afra.proof',:proof,true)"), {"proof": proof})
