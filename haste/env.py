"""Settings and logging for the Haste scripts: they read the repo-root .env only."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from aiofhir.log import IsoFormatter, RedactingFilter

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
logger = logging.getLogger("haste.env")
_HANDLER_NAME = "haste-cli"


def load_env(path: Path = ENV_PATH) -> None:
    """Load the repo-root .env. Values already in the environment win."""
    load_dotenv(path)


def configure_logging(level_name: str | None = None) -> None:
    """One redacting ISO 8601 stream handler on the root logger, for these scripts.

    ``LOG_LEVEL`` sets the level (default INFO); ``LOG_UTC=1`` prints UTC times.
    Calling it twice replaces the handler. httpx and httpcore stay at WARNING,
    because they log full URLs. An unknown level exits.
    """
    raw = level_name if level_name is not None else os.environ.get("LOG_LEVEL", "INFO")
    level = getattr(logging, raw.strip().upper(), None)
    if not isinstance(level, int):
        print(f"Set LOG_LEVEL to a logging level, not {raw}.", file=sys.stderr)
        raise SystemExit(1)
    root = logging.getLogger()
    root.setLevel(level)
    for existing in list(root.handlers):
        if existing.get_name() == _HANDLER_NAME:
            root.removeHandler(existing)
    handler = logging.StreamHandler()
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(IsoFormatter(utc=os.environ.get("LOG_UTC", "") == "1"))
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def required_env(name: str) -> str:
    """A setting from the environment or the root .env; exits with a hint when unset."""
    load_env()
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Set {name}.", file=sys.stderr)
        raise SystemExit(1)
    return value


def start_script() -> None:
    """Load the root .env, then set up logging (LOG_LEVEL may come from .env)."""
    load_env()
    configure_logging()
