"""Fail-closed configuration for the deliberately loopback-only private profile."""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


@dataclass(frozen=True)
class DeploymentSettings:
    private: bool
    hosts: tuple[str, ...]
    origins: tuple[str, ...]

    @classmethod
    def from_environment(cls) -> "DeploymentSettings":
        mode = os.getenv("AFRA_ENV", "development")
        if mode not in {"development", "private"}:
            raise ValueError("Unsupported AFRA_ENV")
        if mode == "development":
            return cls(False, (), ())
        hosts = tuple(os.getenv("AFRA_ALLOWED_HOSTS", "").split(","))
        origins = tuple(filter(None, os.getenv("AFRA_CORS_ORIGINS", "").split(",")))
        if not hosts or any(h not in {"localhost", "127.0.0.1"} for h in hosts):
            raise ValueError("Private deployment requires explicit loopback allowed hosts")
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme != "https"
                or parsed.hostname not in hosts
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
            ):
                raise ValueError("Invalid private CORS origin")
        targets = []
        passwords = []
        for key, role in (
            ("AFRA_DATABASE_URL", "afra_runtime"),
            ("AFRA_AUTH_DATABASE_URL", "afra_auth"),
            ("AFRA_RATE_LIMIT_DATABASE_URL", "afra_limiter"),
        ):
            try:
                url = make_url(os.environ.get(key, ""))
            except (ValueError, ArgumentError):
                raise ValueError(f"Missing or invalid {key}") from None
            if (
                url.drivername != "postgresql+asyncpg"
                or url.username != role
                or (url.host, url.port, url.database) != ("127.0.0.1", 55432, "afra_private")
                or url.query
                or not url.password
                or len(url.password) < 32
            ):
                raise ValueError(f"Unsafe private {key}")
            targets.append((url.host, url.port or 5432, url.database))
            passwords.append(url.password)
        if len(set(targets)) != 1 or len(set(passwords)) != 3:
            raise ValueError("Database targets must match and credentials must be independent")
        secrets = [os.getenv(key, "") for key in ("AFRA_JWT_SECRET", "AFRA_RATE_LIMIT_SECRET")]
        if any(len(value) < 32 for value in secrets) or len(set(secrets + passwords)) != 5:
            raise ValueError("Independent strong deployment secrets are required")
        if not os.getenv("AFRA_JWT_ISSUER") or not os.getenv("AFRA_JWT_AUDIENCE"):
            raise ValueError("Explicit JWT issuer and audience are required")
        if os.getenv("AFRA_RATE_LIMIT_ENABLED", "true").lower() != "true":
            raise ValueError("Private deployment requires rate limiting")
        if os.getenv("AFRA_MIGRATION_DATABASE_URL"):
            raise ValueError("Migration credentials must not be present in the API process")
        return cls(True, hosts, origins)
