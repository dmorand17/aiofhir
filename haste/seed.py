"""Create the aiofhir smoke client and seed appointments on a Haste project.

Reads BASE from the environment or the repo-root .env, the only .env it loads
(a leftover haste/.env is ignored, with a warning). When HASTE_TOKEN is missing,
gets a client_credentials token (system/*.cruds, or SCOPE) for the admin seed
client, CLIENT_ID and CLIENT_SECRET, and keeps it in memory. No browser opens.
Set SAVE_HASTE_TOKEN=1 to also write it to .env (mode 600). If Haste answers 401,
the saved HASTE_TOKEN has most likely expired: remove it from .env and run again.
PATIENT_ID is written after the seed patient is created or reused.

The patient login: set SEED_USER_EMAIL to an address you can read (for example
you+patient@example.com). The seed finds or invites that tenant User in the
system project, links its Membership to the seed Patient, and assigns a
read-only AccessPolicyV2: reads by id only. SEED_ALLOW_SEARCH=1 also allows
type searches, which the policy cannot pin to the patient (see
haste.seeding.build_read_policy). An invited user must accept the email before
signing in. If the admin token cannot write the system project, set SYSTEM_TOKEN, or
invite the user in the admin console and set SEED_USER_ID. SYSTEM_BASE
overrides the derived /w/{tenant}/system/api/v1/fhir.

The seed creates aiofhir-smoke as a public client (no secret; PKCE), and makes
an existing confidential aiofhir-smoke public. Only the admin seed client
(aiofhir-seed, client_credentials) has a secret. `python -m haste.seed
--cleanup-client` (`just seed-cleanup`) deletes the admin seed client; post
bundles/create-seed-client.json again to re-seed.
SYNTHEA_DIR loads that directory's information files on every run.
The bundle entries use ifNoneExist, so an existing index is left in place.

The admin token and the client secret are never printed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from datetime import UTC, datetime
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
    SeedUserError,
    apply_seed,
    delete_seed_client,
)

# What the admin seed client (bundles/create-seed-client.json) may request.
SEED_SCOPE = "system/*.cruds"

_ROOT = ROOT
logger = logging.getLogger("haste.seed")


def _env(name: str) -> str:
    load_env()
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Set {name}.", file=sys.stderr)
        raise SystemExit(1)
    return value


def _allow_search() -> bool:
    """SEED_ALLOW_SEARCH=1 opens type searches; see build_read_policy for the risk."""
    return os.environ.get("SEED_ALLOW_SEARCH", "").strip() == "1"


def _optional(name: str) -> str | None:
    return os.environ.get(name, "").strip() or None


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
    client_id = os.environ.get("CLIENT_ID", "").strip()
    secret = os.environ.get("CLIENT_SECRET", "").strip()
    if not client_id or not secret:
        print(
            "Set HASTE_TOKEN, or CLIENT_ID and CLIENT_SECRET for the admin seed client "
            "(haste/bundles/create-seed-client.json).",
            file=sys.stderr,
        )
        raise SystemExit(1)
    smart = SmartClient(
        _env("BASE"), client_id, redirect_uri="", client_secret=secret, profile=HasteProfile()
    )
    scope = os.environ.get("SCOPE", "").strip() or SEED_SCOPE
    try:
        tokens = await smart.client_credentials(scope)
    except TokenError as exc:
        raise AdminTokenError(
            f"{exc}. Check CLIENT_ID and CLIENT_SECRET against the seed client."
        ) from exc
    if os.environ.get("SAVE_HASTE_TOKEN", "").strip() == "1":
        save_env_value(_ROOT / ".env", "HASTE_TOKEN", tokens.access_token)
        print("Saved HASTE_TOKEN to .env (mode 600). Remove it when you are done seeding.")
    return tokens.access_token


async def _cleanup_client() -> None:
    start_script()
    base = _env("BASE")
    token = await admin_token()
    async with httpx.AsyncClient(timeout=30.0) as http:
        deleted = await delete_seed_client(http, base, token)
    if deleted:
        print(
            f"Deleted ClientApplication/{SEED_CLIENT_ID}. Remove CLIENT_SECRET from .env. "
            "To seed again, post haste/bundles/create-seed-client.json first."
        )
    else:
        print(f"ClientApplication/{SEED_CLIENT_ID} was already gone.")


async def _main() -> None:
    start_script()
    base = _env("BASE")
    token = await admin_token()
    synthea = os.environ.get("SYNTHEA_DIR", "").strip()
    logger.info("seeding %s", base.rstrip("/"))
    async with httpx.AsyncClient(timeout=30.0) as http:
        configuration = await discover(base, HasteProfile(), http)
        try:
            result = await apply_seed(
                http,
                base,
                token,
                now=datetime.now(UTC),
                patient_id=None,
                configuration=configuration,
                practitioner_bundle=_optional_bundle(synthea, "practitionerInformation"),
                hospital_bundle=_optional_bundle(synthea, "hospitalInformation"),
                seed_user_email=_optional("SEED_USER_EMAIL"),
                seed_user_id=_optional("SEED_USER_ID"),
                system_base=_optional("SYSTEM_BASE"),
                system_token=_optional("SYSTEM_TOKEN"),
                allow_search=_allow_search(),
            )
        except SeedUserError as exc:
            print(f"Patient user: {exc}", file=sys.stderr)
            raise SystemExit(1) from exc
    if result.patient_id:
        save_env_value(_ROOT / ".env", "PATIENT_ID", result.patient_id)
    lines = [f"patient_id: {result.patient_id}", f"client_id: {CLIENT_ID} ({result.client_status})"]
    lines.append(f"appointments_created: {result.appointments_created}")
    lines.append(f"chart: {'loaded' if result.chart_loaded else 'skipped'}")
    lines.append(f"patient_user: {result.user_status}")
    if result.user_status == "invited":
        lines.append("  accept the invitation email before running the smoke script")
    lines.append("membership: linked" if result.membership_linked else "membership: skipped")
    lines.append(f"read_policy: {'assigned' if result.policy_assigned else 'skipped'}")
    if result.policy_assigned:
        lines.append(
            "  searches: allowed by type (SEED_ALLOW_SEARCH=1; only a patient/ scope confines them)"
            if _allow_search()
            else "  searches: denied (reads by id only; SEED_ALLOW_SEARCH=1 allows them by type)"
        )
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
