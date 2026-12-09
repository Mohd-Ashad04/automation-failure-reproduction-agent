"""Password hashing and signed access-token handling."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from afra.config import load_environment

load_environment()

_hasher = PasswordHasher()


@dataclass(frozen=True)
class AuthConfig:
    secret: str
    issuer: str
    audience: str
    lifetime_minutes: int = 30

    @classmethod
    def from_environment(cls) -> AuthConfig:
        secret = os.getenv("AFRA_JWT_SECRET", "")
        issuer = os.getenv("AFRA_JWT_ISSUER", "")
        audience = os.getenv("AFRA_JWT_AUDIENCE", "")
        if len(secret) < 32 or not issuer or not audience:
            raise RuntimeError("JWT secret (32+ chars), issuer, and audience are required")
        return cls(secret, issuer, audience)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerificationError:
        return False


def create_access_token(user_id: str, config: AuthConfig) -> str:
    now = datetime.now(UTC)
    return jwt.encode({"sub": user_id, "iss": config.issuer, "aud": config.audience, "iat": now, "exp": now + timedelta(minutes=config.lifetime_minutes)}, config.secret, algorithm="HS256")


def decode_access_token(token: str, config: AuthConfig) -> str:
    claims = jwt.decode(token, config.secret, algorithms=["HS256"], issuer=config.issuer, audience=config.audience, options={"require": ["sub", "exp", "iat", "iss", "aud"]})
    subject = claims.get("sub")
    if not isinstance(subject, str):
        raise jwt.InvalidTokenError("Invalid subject")
    return subject
