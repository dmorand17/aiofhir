"""Seed the Haste test project: providers, the smoke client, and Walter White.

Reads FHIR_BASE from the environment or the repo-root .env, the only .env it loads
(a leftover haste/.env is ignored, with a warning). When HASTE_TOKEN is missing,
gets a client_credentials token (system/*.cruds, or SCOPE) for the admin seed
client, SEED_CLIENT_ID (default aiofhir-seed) with SEED_CLIENT_SECRET, and keeps
it in memory. No browser opens.
Set SAVE_HASTE_TOKEN=1 to also write it to .env (mode 600). If Haste answers 401,
the saved HASTE_TOKEN has most likely expired: remove it from .env and run again.

Then, every run:

1. SYNTHEA_DIR's practitioner and hospital bundles (ifNoneExist, so an existing
   index is left in place);
2. aiofhir-smoke as a public client (no secret; PKCE). An existing confidential
   aiofhir-smoke is made public. Only aiofhir-seed has a secret;
3. bundles/walter-white.json: Walter White, his chart, his read policy and the
   Membership for SEED_USER_ID, his Haste User (role member). Invite that User
   in the Haste admin console first.

`python -m haste.seed --cleanup-client` (`just seed-cleanup`) deletes the admin
seed client; post bundles/create-seed-client.json again to re-seed.

The admin token and the client secret are never printed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

import httpx

from aiofhir.errors import TokenError
from aiofhir.profiles import HasteProfile
from aiofhir.scrub import scrub
from aiofhir.smart import SmartClient
from aiofhir.smart.discovery import discover
from haste.env import ROOT, load_env, start_script
from haste.login import save_env_value
from haste.seeding import (
    CLIENT_ID,
    SEED_CLIENT_ID,
    AdminTokenError,
    apply_seed,
    delete_seed_client,
)

# What the admin seed client (bundles/create-seed-client.json) may request.
SEED_SCOPE = "system/*.cruds"

_ROOT = ROOT
_FHIR_ID = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")
logger = logging.getLogger("haste.seed")


def _env(name: str) -> str:
    load_env()
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Set {name}.", file=sys.stderr)
        raise SystemExit(1)
    return value


def _optional_bundle(directory: str, prefix: str) -> dict[str, Any] | None:
    if not directory:
        return None
    matches = sorted(Path(directory).glob(f"{prefix}*.json"))
    if not matches:
        print(f"No {prefix} file in {directory}.", file=sys.stderr)
        raise SystemExit(1)
    loaded = json.loads(matches[0].read_text())
    if not isinstance(loaded, dict):
        raise SystemExit(f"{matches[0]} was not a JSON object")
    return loaded


async def admin_token() -> str:
    """The admin token: HASTE_TOKEN, or a client_credentials token for the seed client."""
    load_env()
    token = os.environ.get("HASTE_TOKEN", "").strip()
    if token:
        return token
    client_id = os.environ.get("SEED_CLIENT_ID", "").strip() or SEED_CLIENT_ID
    secret = os.environ.get("SEED_CLIENT_SECRET", "").strip()
    if not secret:
        print(
            "Set HASTE_TOKEN, or SEED_CLIENT_SECRET for the admin seed client "
            "(haste/bundles/create-seed-client.json).",
            file=sys.stderr,
        )
        raise SystemExit(1)
    smart = SmartClient(
        _env("FHIR_BASE"), client_id, redirect_uri="", client_secret=secret, profile=HasteProfile()
    )
    scope = os.environ.get("SCOPE", "").strip() or SEED_SCOPE
    try:
        tokens = await smart.client_credentials(scope)
    except TokenError as exc:
        raise AdminTokenError(
            f"{exc}. Check SEED_CLIENT_ID and SEED_CLIENT_SECRET against the seed client."
        ) from exc
    if os.environ.get("SAVE_HASTE_TOKEN", "").strip() == "1":
        save_env_value(_ROOT / ".env", "HASTE_TOKEN", tokens.access_token)
        print("Saved HASTE_TOKEN to .env (mode 600). Remove it when you are done seeding.")
    return tokens.access_token


async def _cleanup_client() -> None:
    start_script()
    base = _env("FHIR_BASE")
    token = await admin_token()
    async with httpx.AsyncClient(timeout=30.0) as http:
        deleted = await delete_seed_client(http, base, token)
    if deleted:
        print(
            f"Deleted ClientApplication/{SEED_CLIENT_ID}. Remove SEED_CLIENT_SECRET from .env. "
            "To seed again, post haste/bundles/create-seed-client.json first."
        )
    else:
        print(f"ClientApplication/{SEED_CLIENT_ID} was already gone.")


def _seed_user_id() -> str:
    """Walter's Haste User. The seed links it to him; it never creates Users."""
    user_id = os.environ.get("SEED_USER_ID", "").strip()
    if not _FHIR_ID.match(user_id):
        print(
            "Set SEED_USER_ID to the id of Walter White's Haste User: invite a new User "
            "with the member role in the Haste admin console, accept the email, and use "
            "that User's id.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return user_id


async def _main() -> None:
    start_script()
    base = _env("FHIR_BASE")
    token = await admin_token()
    synthea = os.environ.get("SYNTHEA_DIR", "").strip()
    logger.info("seeding %s", base.rstrip("/"))
    async with httpx.AsyncClient(timeout=30.0) as http:
        configuration = await discover(base, HasteProfile(), http)
        result = await apply_seed(
            http,
            base,
            token,
            configuration=configuration,
            user_id=_seed_user_id(),
            practitioner_bundle=_optional_bundle(synthea, "practitionerInformation"),
            hospital_bundle=_optional_bundle(synthea, "hospitalInformation"),
        )
    lines = [
        f"providers: {'loaded' if result.loaded_information else 'skipped'}",
        f"client_id: {CLIENT_ID} ({result.client_status})",
        f"patient: Patient/{result.patient_id} (bundles/walter-white.json)",
    ]
    print(scrub("\n".join(lines)))


def main(argv: list[str]) -> None:
    if argv not in ([], ["--cleanup-client"]):
        raise SystemExit("usage: python -m haste.seed [--cleanup-client]")
    try:
        asyncio.run(_cleanup_client() if argv else _main())
    except AdminTokenError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main(sys.argv[1:])
