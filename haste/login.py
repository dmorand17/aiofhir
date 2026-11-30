"""Browser sign-in and a patient-scoped search report for the Haste smoke script."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from aiofhir import FhirClient, PatientRecord
from aiofhir.errors import FhirError
from aiofhir.scrub import scrub
from aiofhir.smart import RefreshingToken, SmartClient, TokenSet
from haste.env import ROOT

# Where `SAVE_TOKENS=1 just haste::smoke` keeps the token for the live tests (gitignored).
TOKENS_PATH = ROOT / "haste" / ".tokens.json"
logger = logging.getLogger(__name__)


NO_PATIENT_HINT = (
    "Sign in as Walter White's User (SEED_USER_ID), whose Membership links to "
    "Patient/walter-white, not as the admin. That user needs the `member` role: Haste "
    "drops patient scopes for an `owner`. Use a private window so the admin session is not reused."
)


class SignInError(RuntimeError):
    """The browser sign-in did not return a usable code."""


async def run_smoke(
    smart: SmartClient,
    tokens: TokenSet,
    on_tokens: Callable[[TokenSet], Awaitable[None]] | None = None,
) -> str:
    """Search each patient-searchable type with signed-in tokens, and force one refresh.

    ``on_tokens`` receives the tokens and each rotated set after a refresh.
    """
    if not tokens.patient:
        raise SignInError(f"Token response did not include a patient. {NO_PATIENT_HINT}")
    if on_tokens is not None:
        await on_tokens(tokens)
    holder = RefreshingToken(smart, tokens, on_refresh=on_tokens)
    async with FhirClient(smart.base, holder, profile=smart.profile) as fhir:
        record = PatientRecord(fhir, patient_id=tokens.patient)
        sections = [f"patient: {tokens.patient}"]
        allowed = 0
        for resource in sorted(await record.searchable_types()):
            # The CapabilityStatement lists what the server supports; the patient's
            # access policy may still deny a type. That is reported, not fatal.
            try:
                result = await record.search_raw(resource)
            except FhirError as exc:
                if exc.status != 403:
                    raise
                sections.append(f"{resource}: denied (403)")
                continue
            allowed += 1
            line = f"{resource}: {len(result.resources)}"
            if result.truncated or result.warnings:
                line += f" (truncated={result.truncated}, warnings={len(result.warnings)})"
            sections.append(line)
        if not allowed:
            sections.append(
                "no search was allowed: run just haste::seed, "
                "and sign in as Walter's User (SEED_USER_ID)"
            )
        logger.info("forcing one token refresh")
        await holder.refresh()
        if holder.tokens.patient != tokens.patient:
            raise SignInError("the refreshed token lost the patient context")
        sections.append("refresh: ok, patient kept")
    report = scrub("\n\n".join(sections))
    logger.info("search report printed")
    _reject_token(report, tokens.access_token)
    if tokens.refresh_token:
        _reject_token(report, tokens.refresh_token)
    return report


def save_env_value(path: Path, name: str, value: str) -> None:
    """Set one env assignment. The value is written to the file and not logged."""
    lines = path.read_text().splitlines() if path.exists() else []
    prefix = f"{name}="
    rewritten = [prefix + value if line.startswith(prefix) else line for line in lines]
    if not any(line.startswith(prefix) for line in lines):
        rewritten.append(prefix + value)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write("\n".join(rewritten) + "\n")


def save_tokens(path: Path, tokens: TokenSet) -> None:
    """Write a TokenSet for the live tests. The file is owner-only and never logged."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(tokens.to_dict(), handle)


def load_tokens(path: Path) -> TokenSet:
    return TokenSet.from_dict(json.loads(path.read_text()))


def _reject_token(report: str, token: str) -> None:
    if token and token in report:
        raise RuntimeError("smoke report included a token")
