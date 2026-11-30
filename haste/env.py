"""The one .env the Haste scripts read: the repo root's.

``haste/.env`` used to be a fallback. It is ignored now, and a script that
finds one logs a warning so stale values (an expired ``HASTE_TOKEN``, say)
cannot hide there. The warning names the file only; its values are never read.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from aiofhir.log import IsoFormatter, RedactingFilter

ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = ROOT / ".env"
IGNORED_ENV_PATH = ROOT / "haste" / ".env"
logger = logging.getLogger("haste.env")
_warned: set[Path] = set()
_HANDLER_NAME = "haste-cli"


def load_env(path: Path = ENV_PATH) -> None:
    """Load the repo-root .env. Values already in the environment win."""
    load_dotenv(path)


def warn_ignored_env(path: Path = IGNORED_ENV_PATH) -> bool:
    """Log one warning per process when the old haste/.env still exists."""
    if path in _warned or not path.exists():
        return False
    _warned.add(path)
    logger.warning(
        "%s is ignored. Move any values you still need to the repo-root .env, then delete it.",
        _display(path),
    )
    return True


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
    """Load the root .env, set up logging (LOG_LEVEL may come from .env), then warn."""
    load_env()
    configure_logging()
    warn_ignored_env()


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)
