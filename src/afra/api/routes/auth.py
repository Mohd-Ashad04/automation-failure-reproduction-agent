"""Registration and login endpoints."""

from __future__ import annotations

from secrets import token_hex
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from afra.api.abuse import AbuseRoute, check_email
from afra.api.auth.dependencies import AuthSessionDep, auth_config
from afra.api.auth.security import AuthConfig, create_access_token, hash_password, verify_password
from afra.db.models import Organization, OrganizationMembership, OrganizationRole, User

router = APIRouter(prefix="/auth", tags=["authentication"], route_class=AbuseRoute)
_dummy_hash = hash_password(token_hex(32))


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


@router.post("/register", status_code=202, dependencies=[Depends(auth_config)])
async def register(request: Request, payload: RegisterRequest, session: AuthSessionDep) -> dict[str, str]:
    await check_email(request, "register", payload.email)
    user = User(id=str(uuid4()), email=payload.email, password_hash=hash_password(payload.password))
    organization = Organization(id=str(uuid4()), name=payload.organization_name.strip())
    if not organization.name:
        raise HTTPException(422, "Organization name cannot be blank")
    try:
        async with session.begin_nested():
            session.add_all([user, organization])
            await session.flush()
            session.add(OrganizationMembership(user_id=user.id, organization_id=organization.id, role=OrganizationRole.OWNER))
            await session.flush()
    except IntegrityError as exc:
        if "ix_users_email" not in str(exc.orig) and "users.email" not in str(exc.orig):
            raise
    return {"detail": "Registration request accepted. Sign in using your credentials."}


@router.post("/login")
async def login(request: Request, payload: LoginRequest, session: AuthSessionDep, config: Annotated[AuthConfig, Depends(auth_config)]) -> dict[str, str]:
    await check_email(request, "login", payload.email)
    user = await session.scalar(select(User).where(User.email == payload.email))
    password_ok = verify_password(payload.password, user.password_hash if user else _dummy_hash)
    if user is None or not password_ok:
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    membership = await session.scalar(select(OrganizationMembership).where(OrganizationMembership.user_id == user.id).order_by(OrganizationMembership.organization_id))
    if membership is None:
        raise HTTPException(403, "User has no organization membership")
    return {"access_token": create_access_token(user.id, config), "token_type": "bearer", "organization_id": membership.organization_id}
