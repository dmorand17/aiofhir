"""just haste::post-bundle: posts a bundle file unchanged and checks every entry."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx

from haste import post_bundle

BASE = "https://fhir.example/r4"
BUNDLES = Path(__file__).parents[2] / "haste" / "bundles"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FHIR_BASE", BASE)
    monkeypatch.setenv("HASTE_TOKEN", "admin-token")
    monkeypatch.setattr("haste.seed.load_env", lambda: None)


def _response(*statuses: str) -> dict[str, object]:
    return {
        "resourceType": "Bundle",
        "type": "transaction-response",
        "entry": [{"response": {"status": s}} for s in statuses],
    }


async def test_the_file_is_posted_unchanged() -> None:
    path = BUNDLES / "create-client-app.json"
    with respx.mock:
        route = respx.post(BASE).respond(200, json=_response("201 Created"))
        line = await post_bundle.post(path)
    assert json.loads(route.calls.last.request.content) == json.loads(path.read_text())
    assert route.calls.last.request.headers["Authorization"] == "Bearer admin-token"
    assert line == "posted create-client-app.json (1 entries)"


async def test_a_failed_entry_exits_with_the_status(tmp_path: Path) -> None:
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps({"resourceType": "Bundle", "type": "batch", "entry": [{}, {}]}))
    with respx.mock:
        respx.post(BASE).respond(200, json=_response("200 OK", "400 Bad Request"))
        with pytest.raises(SystemExit, match="refused bundle.json: 1 of 2"):
            await post_bundle.post(path)


@pytest.mark.parametrize("name", ["create-seed-client.json", "walter-white.json"])
async def test_a_bundle_with_a_placeholder_is_not_sent(name: str) -> None:
    with respx.mock:
        route = respx.post(BASE).respond(200, json=_response())
        with pytest.raises(SystemExit, match="placeholder"):
            await post_bundle.post(BUNDLES / name)
    assert not route.called


async def test_a_file_that_is_not_a_bundle_is_not_sent(tmp_path: Path) -> None:
    path = tmp_path / "patient.json"
    path.write_text(json.dumps({"resourceType": "Patient", "id": "p"}))
    with respx.mock:
        route = respx.post(BASE).respond(200, json=_response())
        with pytest.raises(SystemExit, match="not a FHIR Bundle"):
            await post_bundle.post(path)
    assert not route.called
