"""The Haste seed: providers, the public smoke client, and Walter White's bundle."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from aiofhir.smart.discovery import SmartConfiguration
from haste import seed
from haste.seeding import (
    CLIENT_ID,
    PATIENT_ID,
    USER_PLACEHOLDER,
    apply_seed,
    build_client_application,
    walter_bundle,
)

BASE = "https://api.haste.health/w/acme/demo/api/v1/fhir"
PRACTITIONERS = {
    "resourceType": "Bundle",
    "type": "batch",
    "entry": [{"resource": {"resourceType": "Practitioner", "id": "pr-1"}}],
}
HOSPITALS = {"resourceType": "Bundle", "type": "batch", "entry": []}


def _config() -> SmartConfiguration:
    return SmartConfiguration(
        authorization_endpoint=f"{BASE}/authorize",
        token_endpoint=f"{BASE}/token",
        capabilities=(
            "permission-patient",
            "permission-v2",
            "launch-standalone",
            "sso-openid-connect",
            "permission-offline",
        ),
        scopes_supported=(
            "patient/*.rs",
            "openid",
            "fhirUser",
            "launch/patient",
            "offline_access",
            "system/*.cruds",
        ),
        code_challenge_methods_supported=("S256",),
        token_endpoint_auth_methods_supported=("none",),
    )


def _ok(*statuses: str) -> dict[str, object]:
    return {"resourceType": "Bundle", "entry": [{"response": {"status": s}} for s in statuses]}


def _mock_project(mock: respx.MockRouter, client: dict[str, Any] | None = None) -> Any:
    """A project with the smoke client already public. Returns the bundle-post route."""
    mock.get(f"{BASE}/ClientApplication/{CLIENT_ID}").respond(
        200, json=client or {"resourceType": "ClientApplication", "id": CLIENT_ID}
    )
    mock.get(f"{BASE}/Practitioner").respond(200, json={"resourceType": "Bundle", "total": 1})
    return mock.post(BASE).respond(200, json=_ok("201 Created"))


async def _seed(**kwargs: Any) -> Any:
    async with httpx.AsyncClient() as http:
        return await apply_seed(
            http,
            BASE,
            "admin-token",
            configuration=_config(),
            user_id=kwargs.pop("user_id", "user-42"),
            **kwargs,
        )


async def test_the_seed_posts_walters_bundle_for_his_user() -> None:
    with respx.mock as mock:
        posts = _mock_project(mock)
        result = await _seed()
    assert result.patient_id == PATIENT_ID
    assert result.client_status == "unchanged"
    sent = json.loads(posts.calls.last.request.content)
    assert sent == walter_bundle("user-42")
    membership = next(
        e["resource"] for e in sent["entry"] if e["resource"]["resourceType"] == "Membership"
    )
    assert membership["user"] == {"reference": "User/user-42"}
    assert membership["link"] == {"reference": f"Patient/{PATIENT_ID}"}
    assert "admin-token" not in repr(result)


def test_walters_bundle_refuses_a_user_id_that_is_not_a_fhir_id() -> None:
    for bad in ("", "a b", "x/../y", '"injected"', "a" * 65):
        with pytest.raises(ValueError, match="FHIR id"):
            walter_bundle(bad)
    assert USER_PLACEHOLDER in json.dumps(walter_bundle())


async def test_the_providers_are_posted_first_and_waited_for() -> None:
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    with respx.mock as mock:
        posts = _mock_project(mock)
        mock.get(f"{BASE}/Practitioner").mock(
            side_effect=[
                httpx.Response(200, json={"resourceType": "Bundle", "total": 0}),
                httpx.Response(200, json={"resourceType": "Bundle", "total": 0}),
                httpx.Response(200, json={"resourceType": "Bundle", "total": 1}),
            ]
        )
        result = await _seed(
            practitioner_bundle=PRACTITIONERS, hospital_bundle=HOSPITALS, sleep=sleep
        )
    assert result.loaded_information is True
    assert slept == [0.5, 1.0]
    sent = [json.loads(call.request.content) for call in posts.calls]
    assert sent[:2] == [HOSPITALS, PRACTITIONERS]
    assert sent[2]["type"] == "transaction"  # Walter last


async def test_a_failed_bundle_entry_stops_the_seed() -> None:
    with respx.mock as mock:
        _mock_project(mock)
        mock.post(BASE).respond(200, json=_ok("201 Created", "400 Bad Request"))
        with pytest.raises(RuntimeError, match="1 of 2 batch entries failed"):
            await _seed()


async def test_the_smoke_client_is_created_public() -> None:
    with respx.mock as mock:
        _mock_project(mock)
        mock.get(f"{BASE}/ClientApplication/{CLIENT_ID}").respond(404)
        created = mock.put(f"{BASE}/ClientApplication/{CLIENT_ID}").respond(201, json={})
        result = await _seed()
    assert result.client_status == "created"
    body = json.loads(created.calls.last.request.content)
    assert body == build_client_application(_config())
    assert "secret" not in body


async def test_a_confidential_smoke_client_is_made_public() -> None:
    with respx.mock as mock:
        _mock_project(mock)
        mock.get(f"{BASE}/ClientApplication/{CLIENT_ID}").respond(
            200, json={"resourceType": "ClientApplication", "id": CLIENT_ID, "secret": "old"}
        )
        written = mock.put(f"{BASE}/ClientApplication/{CLIENT_ID}").respond(200, json={})
        result = await _seed()
    assert result.client_status == "made public"
    assert "secret" not in json.loads(written.calls.last.request.content)


def test_client_application_uses_the_derived_scope_and_code_response() -> None:
    application = build_client_application(_config())
    assert application["id"] == CLIENT_ID
    assert application["responseTypes"] == "code"
    assert application["grantType"] == ["authorization_code", "refresh_token"]
    assert application["redirectUri"] == ["http://localhost:8765/callback"]
    assert application["scope"] == "patient/*.rs launch/patient openid fhirUser offline_access"
    assert "secret" not in application  # public: PKCE only
    assert "system/*.cruds" not in application["scope"]


def test_the_seed_needs_walters_user_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SEED_USER_ID", raising=False)
    with pytest.raises(SystemExit):
        seed._seed_user_id()
    assert "SEED_USER_ID" in capsys.readouterr().err
    monkeypatch.setenv("SEED_USER_ID", "user-42")
    assert seed._seed_user_id() == "user-42"


async def test_a_refused_bundle_says_why() -> None:
    with respx.mock as mock:
        _mock_project(mock)
        mock.post(BASE).respond(
            409,
            json={
                "resourceType": "OperationOutcome",
                "issue": [{"severity": "error", "code": "conflict", "diagnostics": "duplicate"}],
            },
        )
        with pytest.raises(RuntimeError, match=r"bundle post failed \(409\): duplicate"):
            await _seed()
