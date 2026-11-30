"""The hand-posted Haste bundles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import respx

from aiofhir import FhirClient, PatientRecord
from haste.policy_model import decide

BUNDLES = Path(__file__).parents[2] / "haste" / "bundles"


def test_the_client_app_bundle_is_a_public_client() -> None:
    bundle = json.loads((BUNDLES / "create-client-app.json").read_text())
    [entry] = bundle["entry"]
    client = entry["resource"]
    assert "secret" not in client
    assert entry["request"] == {"method": "PUT", "url": f"ClientApplication/{client['id']}"}
    assert client["id"] == "client-app"
    assert client["redirectUri"] == ["http://localhost:8000/callback"]
    assert "patient/*.rs" in client["scope"].split()


def test_only_the_client_credentials_seed_client_has_a_secret() -> None:
    from haste.seed import SEED_SCOPE

    for path in BUNDLES.glob("*.json"):
        if path.name.endswith(".local.json"):
            continue  # your filled-in, gitignored copies
        for entry in json.loads(path.read_text()).get("entry", []):
            resource = entry.get("resource", {})
            if resource.get("resourceType") != "ClientApplication":
                continue
            if "secret" in resource:
                assert resource["grantType"] == ["client_credentials"], path.name
                assert resource["secret"] == "REPLACE_WITH_A_NEW_SECRET", path.name
    seed = {
        e["resource"]["resourceType"]: e["resource"]
        for e in json.loads((BUNDLES / "create-seed-client.json").read_text())["entry"]
    }
    assert seed["ClientApplication"]["scope"] == SEED_SCOPE
    assert "redirectUri" not in seed["ClientApplication"]
    # Haste treats a client as a member: without a policy it is denied everything.
    assert seed["AccessPolicyV2"]["engine"] == "full-access"
    assignment = seed["AccessPolicyV2Assignment"]
    assert assignment["link"] == {"reference": "ClientApplication/aiofhir-seed"}
    assert assignment["accessPolicy"] == {
        "reference": f"AccessPolicyV2/{seed['AccessPolicyV2']['id']}"
    }


def _walter() -> dict[str, dict[str, Any]]:
    bundle = json.loads((BUNDLES / "walter-white.json").read_text())
    return {
        f"{e['resource']['resourceType']}/{e['resource']['id']}": e["resource"]
        for e in bundle["entry"]
    }


def test_the_walter_bundle_has_its_own_policy_and_a_user_placeholder() -> None:
    resources = _walter()
    membership = resources["Membership/walter-white-membership"]
    assert membership["user"] == {"reference": "User/REPLACE_WITH_USER_ID"}
    assert membership["link"] == {"reference": "Patient/walter-white"}
    assignment = resources["AccessPolicyV2Assignment/walter-white-read-assignment"]
    assert assignment["accessPolicy"] == {"reference": "AccessPolicyV2/walter-white-read"}
    assert assignment["link"] == {"reference": "Membership/walter-white-membership"}


def test_walters_policy_reads_only_walter() -> None:
    resources = _walter()
    policy = resources["AccessPolicyV2/walter-white-read"]
    store = {
        **resources,
        "Patient/someone-else": {"resourceType": "Patient", "id": "someone-else"},
        "MedicationRequest/theirs": {
            "resourceType": "MedicationRequest",
            "id": "theirs",
            "subject": {"reference": "Patient/someone-else"},
        },
    }
    assert decide(policy, "GET", "Patient/walter-white", store)
    assert decide(policy, "GET", "MedicationRequest/ww-mr-metformin", store)
    assert decide(policy, "GET", "Medication/ww-med-atorvastatin", store)
    assert not decide(policy, "GET", "Patient/someone-else", store)
    assert not decide(policy, "GET", "MedicationRequest/theirs", store)
    assert not decide(policy, "DELETE", "MedicationRequest/ww-mr-metformin", store)


async def test_walters_record_through_search_raw() -> None:
    resources = _walter()
    base = "https://fhir.example/r4"

    def bundle_of(kind: str) -> dict[str, object]:
        entries = [{"resource": r} for k, r in resources.items() if k.startswith(f"{kind}/")]
        return {"resourceType": "Bundle", "entry": entries}

    class Tokens:
        async def get(self) -> str:
            return "t"

        async def refresh(self, stale: str | None = None) -> str:
            return "t"

    statement = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "capability-statement.json").read_text()
    )
    with respx.mock:
        respx.get(f"{base}/metadata").respond(200, json=statement)
        respx.get(f"{base}/MedicationRequest").respond(200, json=bundle_of("MedicationRequest"))
        respx.get(f"{base}/Appointment").respond(200, json=bundle_of("Appointment"))
        async with FhirClient(base, Tokens()) as fhir:
            record = PatientRecord(fhir, patient_id="walter-white")
            meds = await record.search_raw("MedicationRequest")
            upcoming = await record.search_raw("Appointment")
    assert sorted(r["id"] for r in meds.resources) == sorted(
        k.split("/")[1] for k in resources if k.startswith("MedicationRequest/")
    )
    assert len(upcoming.resources) == sum(1 for k in resources if k.startswith("Appointment/"))


def test_jesse_is_data_only_and_every_record_is_his() -> None:
    bundle = json.loads((BUNDLES / "jesse-pinkman.json").read_text())
    assert bundle["type"] == "transaction"
    kinds = {e["resource"]["resourceType"] for e in bundle["entry"]}
    # No login: nobody signs in as Jesse, so no User, Membership or policy.
    assert not kinds & {"User", "Membership", "AccessPolicyV2", "AccessPolicyV2Assignment"}
    assert "REPLACE_WITH" not in json.dumps(bundle)
    for entry in bundle["entry"]:
        resource = entry["resource"]
        assert entry["request"] == {
            "method": "PUT",
            "url": f"{resource['resourceType']}/{resource['id']}",
        }
        if resource["resourceType"] in ("Patient", "Medication"):
            continue
        text = json.dumps(resource)
        assert "Patient/jesse-pinkman" in text and "walter-white" not in text, resource["id"]
