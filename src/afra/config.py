"""Centralized local environment loading for application and tooling."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"

def load_environment() -> None:
    """Load the project .env without overriding values already in the process."""
    if os.getenv("AFRA_ENV", "development") == "development":
        load_dotenv(dotenv_path=ENV_FILE, override=False)


load_environment()
