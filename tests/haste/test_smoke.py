"""The Haste smoke run: a search of each type, one forced refresh, no token in the report.

The browser sign-in is examples/standalone_launch.py's (tested in tests/test_examples.py).
"""

from __future__ import annotations

import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from aiofhir.profiles import HasteProfile
from aiofhir.smart import SmartClient, TokenSet
from haste.login import SignInError, load_tokens, run_smoke, save_tokens
from tests.helpers import STATEMENT

BASE = "http://fhir.example/r4"
TOKEN = "http://auth.example/token"
CHART = (
    "Patient",
    "Appointment",
    "MedicationRequest",
    "AllergyIntolerance",
    "Condition",
    "Observation",
    "Encounter",
    "Procedure",
    "DocumentReference",
)


def _config() -> dict[str, object]:
    return {
        "authorization_endpoint": "http://auth.example/authorize",
        "token_endpoint": TOKEN,
        "code_challenge_methods_supported": ["S256"],
        "capabilities": ["permission-patient", "permission-v2", "permission-offline"],
        "scopes_supported": ["patient/*.rs", "launch/patient", "offline_access"],
        "token_endpoint_auth_methods_supported": ["none"],
    }


def _smart() -> SmartClient:
    return SmartClient(
        BASE, "aiofhir-smoke", "http://localhost:8765/callback", profile=HasteProfile()
    )


def _tokens(patient: str | None = "pt-1") -> TokenSet:
    return TokenSet(
        access_token="access-secret",
        refresh_token="refresh-secret",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        scope="patient/*.rs launch/patient offline_access",
        patient=patient,
        encounter=None,
        need_patient_banner=None,
        id_token=None,
        fhir_user=None,
    )


def _refreshed() -> httpx.Response:
    return httpx.Response(
        200,
        json={"access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 3600},
    )


def _denied() -> dict[str, object]:
    return {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": "forbidden", "diagnostics": "No policy"}],
    }


async def test_run_smoke_searches_each_type_forces_refresh_and_hides_tokens() -> None:
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=_config())
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        refresh = respx.post(TOKEN).mock(return_value=_refreshed())
        for resource in CHART:
            respx.get(f"{BASE}/{resource}").respond(200, json={"resourceType": "Bundle"})
        # The server lists Immunization, but the patient's policy denies it.
        respx.get(f"{BASE}/Immunization").respond(403, json=_denied())
        report = await run_smoke(_smart(), _tokens())
    assert "patient: pt-1" in report
    assert "Appointment: 0" in report and "Observation: 0" in report
    assert "Immunization: denied (403)" in report
    assert "Medication:" not in report  # not searchable by patient
    assert "no search was allowed" not in report
    assert "access-secret" not in report and "refresh-secret" not in report
    assert refresh.call_count == 1
    assert "refresh: ok, patient kept" in report


async def test_run_smoke_explains_when_no_search_is_allowed() -> None:
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=_config())
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        respx.post(TOKEN).mock(return_value=_refreshed())
        respx.get(path__regex=r"^/r4/(?!metadata)[A-Za-z]+$").respond(403, json=_denied())
        report = await run_smoke(_smart(), _tokens())
    assert "Observation: denied (403)" in report
    assert "just haste::seed" in report


async def test_run_smoke_explains_a_token_without_a_patient() -> None:
    with pytest.raises(SignInError, match="Walter White.s User"):
        await run_smoke(_smart(), _tokens(patient=None))


async def test_run_smoke_hands_out_the_tokens_and_the_refreshed_set() -> None:
    seen: list[TokenSet] = []

    async def keep(tokens: TokenSet) -> None:
        seen.append(tokens)

    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=_config())
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        respx.post(TOKEN).mock(return_value=_refreshed())
        for resource in (*CHART, "Immunization"):
            respx.get(f"{BASE}/{resource}").respond(200, json={"resourceType": "Bundle"})
        await run_smoke(_smart(), _tokens(), on_tokens=keep)
    assert [t.refresh_token for t in seen] == ["refresh-secret", "refresh-2"]
    assert seen[-1].patient == "pt-1"


def test_saved_tokens_round_trip_and_are_owner_only(tmp_path: Path) -> None:
    path = tmp_path / ".tokens.json"
    path.write_text("{}")
    path.chmod(0o644)
    save_tokens(path, _tokens())
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    loaded = load_tokens(path)
    assert loaded.patient == "pt-1"
    assert loaded.refresh_token == "refresh-secret"
