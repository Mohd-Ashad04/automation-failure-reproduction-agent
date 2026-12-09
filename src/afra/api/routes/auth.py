"""Registration and login endpoints."""

from __future__ import annotations

from collections import deque
from datetime import datetime
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from afra.api.auth.dependencies import AuthSessionDep, auth_config
from afra.api.auth.security import AuthConfig, create_access_token, hash_password, verify_password
from afra.db.models import Organization, OrganizationMembership, OrganizationRole, User

router = APIRouter(prefix="/auth", tags=["authentication"])


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    organization_name: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().casefold()


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().casefold()


class RegistrationLimit:
    """Per-process rolling window, keyed by the direct TCP peer."""
    def __init__(self) -> None:
        self.attempts: dict[str, deque[float]] = {}

    def check(self, peer: str) -> None:
        now = monotonic()
        self.attempts = {k: v for k, v in self.attempts.items() if v[-1] > now - 60}
        if peer not in self.attempts and len(self.attempts) >= 4096:
            raise HTTPException(429, "Registration busy", headers={"Retry-After": "60"})
        attempts = self.attempts.setdefault(peer, deque())
        while attempts and attempts[0] <= now - 60:
            attempts.popleft()
        if len(attempts) >= 8:
            raise HTTPException(429, "Registration rate limit reached", headers={"Retry-After": "60"})
        attempts.append(now)


@router.post("/register", status_code=201)
async def register(request: Request, payload: RegisterRequest, session: AuthSessionDep, config: Annotated[AuthConfig, Depends(auth_config)]) -> dict[str, str]:
    request.app.state.registration_limit.check(request.client.host if request.client else "unknown")
    existing = await session.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(409, "Email is already registered")
    user = User(id=str(uuid4()), email=payload.email, password_hash=hash_password(payload.password))
    organization = Organization(id=str(uuid4()), name=payload.organization_name.strip())
    if not organization.name:
        raise HTTPException(422, "Organization name cannot be blank")
    if session.get_bind().dialect.name == "postgresql":
        # The bootstrap policy compares this timestamp to the database transaction.
        db_time = await session.scalar(select(func.clock_timestamp()))
        if not isinstance(db_time, datetime):
            raise RuntimeError("Database clock is unavailable")
        organization.created_at = db_time
    session.add_all([user, organization])
    try:
        await session.flush()
    except IntegrityError as exc:
        if "ix_users_email" in str(exc.orig) or "users.email" in str(exc.orig):
            raise HTTPException(409, "Email is already registered") from None
        raise
    session.add(OrganizationMembership(user_id=user.id, organization_id=organization.id, role=OrganizationRole.OWNER))
    await session.flush()
    return {"access_token": create_access_token(user.id, config), "token_type": "bearer", "organization_id": organization.id}


@router.post("/login")
async def login(payload: LoginRequest, session: AuthSessionDep, config: Annotated[AuthConfig, Depends(auth_config)]) -> dict[str, str]:
    user = await session.scalar(select(User).where(User.email == payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    membership = await session.scalar(select(OrganizationMembership).where(OrganizationMembership.user_id == user.id).order_by(OrganizationMembership.organization_id))
    if membership is None:
        raise HTTPException(403, "User has no organization membership")
    return {"access_token": create_access_token(user.id, config), "token_type": "bearer", "organization_id": membership.organization_id}
