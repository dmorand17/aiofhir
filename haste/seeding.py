"""Idempotent resources for the Haste test project.

The seed loads the Synthea provider bundles, makes the public smoke client, and
posts ``bundles/jesse-pinkman.json`` (another patient, data only: the one
Walter must not reach) and ``bundles/walter-white.json``: the test patient
Walter White, his chart, his read-only access policy, and the Membership that
links his Haste User to him. Every entry is a PUT by a fixed id, or uses ``ifNoneExist``, so a rerun
updates instead of duplicating.

Haste keeps identity at the tenant level: the ``User`` lives in the tenant's
``system`` project, while the ``Membership``, the ``AccessPolicyV2`` and its
``AccessPolicyV2Assignment`` live in the project. Invite Walter's User in the
Haste admin console (role ``member``) and give its id as ``SEED_USER_ID``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from aiofhir.smart.discovery import SmartConfiguration
from aiofhir.smart.scopes import scopes_from_capabilities

SEED_SYSTEM = "https://aiofhir.dev/seed"
CLIENT_ID = "aiofhir-smoke"
REDIRECT_URI = "http://localhost:8765/callback"
# The admin client from bundles/create-seed-client.json: confidential, and
# client_credentials only, so nobody can sign in to it in a browser.
SEED_CLIENT_ID = "aiofhir-seed"
# The test patient and his read policy, from bundles/walter-white.json.
WALTER_BUNDLE = Path(__file__).parent / "bundles" / "walter-white.json"
PATIENT_ID = "walter-white"
READ_POLICY_ID = "walter-white-read"
USER_PLACEHOLDER = "REPLACE_WITH_USER_ID"
# Another patient, data only (no User or policy): the record Walter must not reach.
OTHER_BUNDLE = Path(__file__).parent / "bundles" / "jesse-pinkman.json"
OTHER_PATIENT_ID = "jesse-pinkman"
Json = dict[str, Any]
Sleep = Callable[[float], Awaitable[None]]
# FHIR R4 id syntax. The User id is written into the bundle as is, so anything
# else is refused rather than escaped.
_FHIR_ID = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")
# Patient-compartment types in Walter's chart, by the element that names the
# patient. His policy lets him read these by id and search them by type.
COMPARTMENT_TYPES: dict[str, tuple[str, ...]] = {
    "subject": (
        "Observation",
        "Condition",
        "MedicationRequest",
        "Encounter",
        "Procedure",
        "DocumentReference",
    ),
    "patient": ("AllergyIntolerance", "Immunization"),
    "participant.actor": ("Appointment",),
}
# Reference data outside any patient compartment, read by id
# (a MedicationRequest's medicationReference). Read only, never searched.
SHARED_READ_TYPES = ("Medication",)

logger = logging.getLogger(__name__)


class AdminTokenError(RuntimeError):
    """Haste rejected the admin token (HTTP 401)."""


ADMIN_TOKEN_REJECTED = (
    "Haste rejected the admin token (401) while trying to {action}. It is most likely an "
    "expired HASTE_TOKEN in the repo-root .env: remove that line and run again for a new token."
)


def raise_if_token_rejected(response: httpx.Response, action: str) -> None:
    """Turn a 401 on an admin-token request into a message that says what to do.

    The message never includes the token.
    """
    if response.status_code == 401:
        raise AdminTokenError(ADMIN_TOKEN_REJECTED.format(action=action))


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SeedResult:
    loaded_information: bool
    client_status: str
    patient_id: str = PATIENT_ID


def searchable_types() -> tuple[str, ...]:
    """The types Walter's policy opens to type-level search."""
    return ("Patient", *(kind for kinds in COMPARTMENT_TYPES.values() for kind in kinds))


def walter_bundle(user_id: str | None = None) -> Json:
    """``bundles/walter-white.json``, with ``user_id`` as his User when given."""
    text = WALTER_BUNDLE.read_text()
    if user_id is not None:
        if not _FHIR_ID.match(user_id):
            raise ValueError("the User id is not a FHIR id")
        text = text.replace(USER_PLACEHOLDER, user_id)
    bundle: Json = json.loads(text)
    return bundle


def walter_resources() -> dict[str, Json]:
    """Every resource in Walter's bundle, by ``Type/id``."""
    return {
        f"{entry['resource']['resourceType']}/{entry['resource']['id']}": entry["resource"]
        for entry in walter_bundle()["entry"]
    }


def other_bundle() -> Json:
    """``bundles/jesse-pinkman.json``, posted as it is."""
    bundle: Json = json.loads(OTHER_BUNDLE.read_text())
    return bundle


def other_resources() -> dict[str, Json]:
    """Every resource in Jesse Pinkman's bundle, by ``Type/id``."""
    return {
        f"{entry['resource']['resourceType']}/{entry['resource']['id']}": entry["resource"]
        for entry in other_bundle()["entry"]
    }


def read_policy() -> Json:
    """Walter's AccessPolicyV2, as the bundle writes it."""
    return walter_resources()[f"AccessPolicyV2/{READ_POLICY_ID}"]


def build_client_application(configuration: SmartConfiguration) -> Json:
    """The public smoke client (no secret; PKCE), allowed to request the derived scope."""
    application: Json = {
        "resourceType": "ClientApplication",
        "id": CLIENT_ID,
        "name": "aiofhir smoke",
        "grantType": ["authorization_code", "refresh_token"],
        "responseTypes": "code",
        "redirectUri": [REDIRECT_URI],
        "scope": scopes_from_capabilities(configuration),
    }
    return application


async def apply_seed(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    *,
    configuration: SmartConfiguration,
    user_id: str,
    practitioner_bundle: Mapping[str, Any] | None = None,
    hospital_bundle: Mapping[str, Any] | None = None,
    sleep: Sleep = asyncio.sleep,
) -> SeedResult:
    """Load the providers, make the smoke client public, then post Jesse's and Walter's bundles."""
    root = base.rstrip("/")
    loaded = False
    if practitioner_bundle is not None:
        loaded = await _ensure_information(
            http, root, token, practitioner_bundle, hospital_bundle, sleep
        )
    client_status = await _ensure_client(http, root, token, configuration)
    await _post_bundle(http, root, token, other_bundle())
    await _post_bundle(http, root, token, walter_bundle(user_id))
    return SeedResult(loaded_information=loaded, client_status=client_status)


async def _ensure_information(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    practitioner_bundle: Mapping[str, Any],
    hospital_bundle: Mapping[str, Any] | None,
    sleep: Sleep = asyncio.sleep,
) -> bool:
    if hospital_bundle is not None:
        await _post_bundle(http, base, token, hospital_bundle)
    await _post_bundle(http, base, token, practitioner_bundle)
    queries = _practitioner_queries(practitioner_bundle)
    for attempt in range(10):
        if attempt:
            await sleep(min(0.5 * attempt, 3.0))
        indexed = True
        for query in queries:
            if await _total(http, base, token, "Practitioner", query) < 1:
                indexed = False
                break
        if indexed:
            return True
    raise RuntimeError("practitioners were not indexed")


def _practitioner_queries(bundle: Mapping[str, Any]) -> list[dict[str, str]]:
    """Search params that find each Practitioner after an idempotent post."""
    queries: list[dict[str, str]] = []
    for entry in bundle.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        resource = entry.get("resource")
        if not isinstance(resource, dict) or resource.get("resourceType") != "Practitioner":
            continue
        identifiers = resource.get("identifier") or []
        if identifiers and isinstance(identifiers[0], dict):
            system = identifiers[0].get("system")
            value = identifiers[0].get("value")
            if system and value:
                queries.append({"identifier": f"{system}|{value}"})
                continue
        resource_id = resource.get("id")
        if resource_id:
            queries.append({"_id": str(resource_id)})
    return queries


async def delete_seed_client(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    *,
    client_id: str = SEED_CLIENT_ID,
) -> bool:
    """Delete the admin seed client. Returns False when it was already gone."""
    response = await http.delete(
        f"{base.rstrip('/')}/ClientApplication/{client_id}", headers=_headers(token)
    )
    raise_if_token_rejected(response, "delete the seed client")
    if response.status_code == 404:
        return False
    if response.status_code >= 400:
        raise RuntimeError(f"seed client delete failed ({response.status_code})")
    return True


async def _ensure_client(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    configuration: SmartConfiguration,
) -> str:
    """Create the public smoke client, or make an existing confidential one public.

    Returns ``"created"``, ``"made public"`` or ``"unchanged"``.
    """
    url = f"{base}/ClientApplication/{CLIENT_ID}"
    response = await http.get(url, headers=_headers(token))
    raise_if_token_rejected(response, "look up the smoke client")
    if response.status_code == 200:
        current = response.json()
        if not isinstance(current, dict) or not str(current.get("secret") or "").strip():
            return "unchanged"
        status = "made public"
    elif response.status_code == 404:
        status = "created"
    else:
        raise RuntimeError(f"client lookup failed ({response.status_code})")
    written = await http.put(
        url, json=build_client_application(configuration), headers=_headers(token)
    )
    raise_if_token_rejected(written, "write the smoke client")
    if written.status_code >= 400:
        raise RuntimeError(f"client write failed ({written.status_code})")
    return status


async def _total(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    resource_type: str,
    params: Mapping[str, str] | None = None,
) -> int:
    query = {"_count": "0", **dict(params or {})}
    response = await http.get(
        f"{base}/{resource_type}",
        params=query,
        headers=_headers(token),
    )
    raise_if_token_rejected(response, f"search {resource_type}")
    if response.status_code >= 400:
        raise RuntimeError(f"{resource_type} search failed ({response.status_code})")
    body = response.json()
    total = body.get("total") if isinstance(body, dict) else None
    return total if isinstance(total, int) else 0


async def _post_bundle(
    http: httpx.AsyncClient,
    base: str,
    token: str,
    bundle: Mapping[str, Any],
) -> None:
    logger.info("posting bundle (%s entries)", len(bundle.get("entry") or []))
    response = await http.post(base, json=dict(bundle), headers=_headers(token))
    logger.debug("POST bundle status=%s", response.status_code)
    raise_if_token_rejected(response, "post a bundle")
    if response.status_code >= 400:
        reason = _diagnostics(response)
        raise RuntimeError(
            f"bundle post failed ({response.status_code})" + (f": {reason}" if reason else "")
        )
    body = response.json()
    entries = body.get("entry") if isinstance(body, dict) else None
    statuses = [
        str((entry.get("response") or {}).get("status", ""))
        for entry in entries or []
        if isinstance(entry, dict)
    ]
    failed = [status for status in statuses if status[:1] in ("4", "5")]
    if failed:
        raise RuntimeError(
            f"{len(failed)} of {len(statuses)} batch entries failed: {', '.join(failed)}"
        )


def _diagnostics(response: httpx.Response) -> str:
    """The OperationOutcome's messages, shortened: why Haste refused a request."""
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict) or body.get("resourceType") != "OperationOutcome":
        return ""
    texts = [
        str(issue.get("diagnostics") or (issue.get("details") or {}).get("text") or "")
        for issue in body.get("issue") or []
        if isinstance(issue, dict)
    ]
    return "; ".join(text for text in texts if text)[:300]


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/fhir+json",
        "Content-Type": "application/fhir+json",
    }
