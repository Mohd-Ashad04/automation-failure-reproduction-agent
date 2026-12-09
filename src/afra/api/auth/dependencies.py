"""Verified user and organization-membership request dependencies."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from afra.api.auth.security import AuthConfig, decode_access_token
from afra.db.models import OrganizationMembership, OrganizationRole, User
from afra.db.session import authorize_transaction, get_auth_session, get_session

bearer = HTTPBearer(auto_error=False)
SessionDep = Annotated[AsyncSession, Depends(get_session)]
AuthSessionDep = Annotated[AsyncSession, Depends(get_auth_session)]


def auth_config() -> AuthConfig:
    try:
        return AuthConfig.from_environment()
    except RuntimeError as exc:
        raise HTTPException(503, detail={"detail": "Authentication is not configured", "code": "AUTH_UNAVAILABLE", "status": 503}) from exc


async def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: AuthSessionDep,
    config: Annotated[AuthConfig, Depends(auth_config)],
) -> User:
    if credentials is None:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        user_id = str(UUID(decode_access_token(credentials.credentials, config)))
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"}) from exc
    user = await session.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    return user


async def current_membership(
    user: Annotated[User, Depends(current_user)],
    session: SessionDep,
    authority: AuthSessionDep,
    organization_id: Annotated[str, Header(alias="X-Organization-ID")],
) -> OrganizationMembership:
    try:
        org_id = str(UUID(organization_id))
    except ValueError as exc:
        raise HTTPException(403, "Organization membership required") from exc
    membership = await authority.scalar(select(OrganizationMembership).where(OrganizationMembership.user_id == user.id, OrganizationMembership.organization_id == org_id))
    if membership is None:
        raise HTTPException(403, "Organization membership required")
    await authorize_transaction(session, authority, user.id, membership.organization_id)
    return membership


def require_roles(*roles: OrganizationRole) -> Callable[..., object]:
    async def dependency(membership: Annotated[OrganizationMembership, Depends(current_membership)]) -> OrganizationMembership:
        if membership.role not in roles:
            raise HTTPException(403, "Insufficient organization role")
        return membership

    return dependency
