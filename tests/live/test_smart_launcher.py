"""Opt-in checks of every flow against the public SMART Health IT launcher.

https://launch.smarthealthit.org simulates a SMART on FHIR server (R4, Synthea
data). It accepts any client id, and options encoded in the URL pick the launch
type, the patient and the client type, and skip its login and consent pages.
So each flow runs with no browser and no account:

    AIOFHIR_LAUNCHER=1 just test tests/live/test_smart_launcher.py   # just test-launcher

``LAUNCHER_PATIENT`` overrides the patient (a Synthea patient with a full chart).
Nothing is written to the server.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from aiofhir import FhirClient, PatientRecord
from aiofhir.errors import DiscoveryError
from aiofhir.smart import (
    ClientCredentialsToken,
    RefreshingToken,
    SmartClient,
    TokenSet,
    parse_ehr_launch,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("AIOFHIR_LAUNCHER") != "1",
    reason="Set AIOFHIR_LAUNCHER=1 to run the SMART Health IT launcher checks.",
)

LAUNCHER = "https://launch.smarthealthit.org/v/r4"
ISS = f"{LAUNCHER}/fhir"
REDIRECT_URI = "http://localhost/callback"  # never served: the code is read from the redirect
PATIENT = os.environ.get("LAUNCHER_PATIENT", "fa064acf-b7f1-4279-83d3-7a94686da7ba")
PRACTITIONER = "5032412"

# The launcher's option codes (smart-launcher-v2, src/isomorphic/codec.ts).
_LAUNCH_TYPES = ["provider-ehr", "patient-portal", "provider-standalone", "patient-standalone"]
_CLIENT_TYPES = ["public", "confidential-symmetric", "confidential-asymmetric"]


def _options(
    launch_type: str,
    *,
    patient: str = "",
    provider: str = "",
    scope: str = "",
    client_id: str = "",
    jwks: str = "",
    client_type: str = "public",
    backend: bool = False,
) -> str:
    """Launcher options as its base64url-encoded JSON array. Logins and consent are skipped."""
    fields: list[Any] = [
        4 if backend else _LAUNCH_TYPES.index(launch_type),
        patient,
        provider,
        "" if backend else "AUTO",  # encounter
        0 if backend else 1,  # skip_login
        0 if backend else 1,  # skip_auth
        0,  # sim_ehr
        scope,
        "",  # redirect_uris
        client_id,
        "",  # client_secret
        "",  # auth_error
        "",  # jwks_url
        jwks,
        _CLIENT_TYPES.index(client_type),
        1,  # pkce: auto
        "",  # fhir_server
    ]
    return base64.urlsafe_b64encode(json.dumps(fields).encode()).decode().rstrip("=")


async def _sign_in(smart: SmartClient, launch: str | None = None) -> TokenSet:
    """Run the authorization-code flow. The launcher redirects straight back with a code."""
    request = await smart.authorization_request(launch=launch)
    async with httpx.AsyncClient(timeout=30.0) as http:
        response = await http.get(request.url)
    assert response.status_code in (302, 303), response.text[:200]
    location = urlsplit(response.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT_URI
    params = parse_qs(location.query)
    assert params["state"] == [request.state]
    return await smart.exchange_code(params["code"][0], request.code_verifier)


def _names(resource: dict[str, Any], patient_id: str) -> bool:
    references = [resource.get(key, {}).get("reference") for key in ("subject", "patient")]
    return f"Patient/{patient_id}" in references


async def test_standalone_launch_reads_the_patients_record_and_refreshes() -> None:
    base = f"{LAUNCHER}/sim/{_options('patient-standalone', patient=PATIENT)}/fhir"
    smart = SmartClient(base, client_id="aiofhir-test", redirect_uri=REDIRECT_URI)
    tokens = await _sign_in(smart)
    assert tokens.patient == PATIENT
    assert "patient/*.read" in tokens.scope.split()  # derived from the launcher's patient/*.*
    assert tokens.refresh_token

    saved: list[TokenSet] = []

    async def save(refreshed: TokenSet) -> None:
        saved.append(refreshed)

    holder = RefreshingToken(smart, tokens, on_refresh=save)
    async with FhirClient(base, holder, profile=smart.profile) as fhir:
        record = PatientRecord(fhir, patient_id=PATIENT)
        assert {"Patient", "Observation", "Condition"} <= await record.searchable_types()
        conditions = await record.search_raw("Condition")
        assert conditions.resources
        assert all(_names(item, PATIENT) for item in conditions.resources)
        await holder.refresh()
    assert saved and saved[-1].patient == PATIENT


async def test_ehr_launch_gets_the_patient_in_context() -> None:
    launch = _options("provider-ehr", patient=PATIENT, provider=PRACTITIONER)
    ehr = parse_ehr_launch(urlencode({"iss": ISS, "launch": launch}))
    smart = SmartClient.for_ehr_launch(
        ehr.iss, allowed_issuers=[ISS], client_id="aiofhir-test", redirect_uri=REDIRECT_URI
    )
    tokens = await _sign_in(smart, launch=ehr.launch)
    assert tokens.patient == PATIENT
    assert "launch" in tokens.scope.split()
    async with FhirClient(ISS, RefreshingToken(smart, tokens), profile=smart.profile) as fhir:
        immunizations = await PatientRecord(fhir, patient_id=PATIENT).search_raw("Immunization")
    assert immunizations.resources
    assert all(_names(item, PATIENT) for item in immunizations.resources)


async def test_backend_services_with_a_private_key() -> None:
    jwt = pytest.importorskip("jwt")  # the aiofhir[jwt] extra
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    from aiofhir.smart import ClientAssertionKey

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    public.update({"kid": "aiofhir-test", "alg": "RS384", "use": "sig"})
    options = _options(
        "",
        backend=True,
        scope="system/*.read",
        client_id="aiofhir-job",
        jwks=json.dumps({"keys": [public]}),
        client_type="confidential-asymmetric",
    )
    base = f"{LAUNCHER}/sim/{options}/fhir"
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    smart = SmartClient(
        base,
        client_id="aiofhir-job",
        redirect_uri="",
        private_key=ClientAssertionKey(pem, key_id="aiofhir-test"),
    )
    provider = ClientCredentialsToken(smart, scope="system/*.read")
    async with FhirClient(base, provider) as fhir:
        page = await fhir.search("Patient", {"_count": "3"}, max_pages=1)
    assert page.resources
    assert provider.tokens is not None and provider.tokens.patient is None


async def test_the_launcher_has_no_revocation_endpoint() -> None:
    """revoke() reports a server without RFC 7009 support instead of guessing a URL."""
    smart = SmartClient(ISS, client_id="aiofhir-test", redirect_uri=REDIRECT_URI)
    with pytest.raises(DiscoveryError, match="revocation_endpoint"):
        await smart.revoke("not-a-real-token")
