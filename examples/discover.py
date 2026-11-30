"""Discover a SMART server: its endpoints, its resource types, and the scope sign-in asks for.

Environment:
- FHIR_BASE: the server's FHIR base URL.
- AIOFHIR_PROFILE (optional): generic, haste, epic or cerner (default generic).

    FHIR_BASE=https://launch.smarthealthit.org/v/r4/fhir python examples/discover.py

The scope is exactly what `SmartClient` requests at sign-in.
"""

from __future__ import annotations

import asyncio
import os
import sys

import httpx

from aiofhir.capability import fetch_capability_statement, patient_search_types, readable_types
from aiofhir.profiles import CernerProfile, EpicProfile, HasteProfile, ServerProfile
from aiofhir.smart import SmartClient
from aiofhir.smart.discovery import discover

PROFILES: dict[str, type[ServerProfile]] = {
    "generic": ServerProfile,
    "haste": HasteProfile,
    "epic": EpicProfile,
    "cerner": CernerProfile,
}


async def report(base: str, profile: ServerProfile) -> dict[str, str]:
    """What the server advertises, and the scope aiofhir would request."""
    smart = SmartClient(base, client_id="discover", profile=profile)
    async with httpx.AsyncClient(timeout=30.0) as http:
        configuration = await discover(base, profile, http)
        statement = await fetch_capability_statement(base, http)
    return {
        "base": base.rstrip("/"),
        "authorization_endpoint": configuration.authorization_endpoint or "(none)",
        "token_endpoint": configuration.token_endpoint,
        "revocation_endpoint": configuration.revocation_endpoint or "(none)",
        "readable types": ", ".join(readable_types(statement)),
        "patient-searchable types": ", ".join(sorted(patient_search_types(statement))),
        "scope": await smart.requested_scope(),
    }


async def main() -> None:
    base = os.environ.get("FHIR_BASE", "").strip()
    name = os.environ.get("AIOFHIR_PROFILE", "").strip() or "generic"
    if not base or name not in PROFILES:
        sys.exit(f"Set FHIR_BASE, and AIOFHIR_PROFILE to one of {', '.join(PROFILES)}.")
    for key, value in (await report(base, PROFILES[name]())).items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    asyncio.run(main())
