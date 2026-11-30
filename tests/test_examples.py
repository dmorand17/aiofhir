"""The scripts in examples/, run against mocked servers."""

from __future__ import annotations

import asyncio
import importlib.util
import socket
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx

from aiofhir.smart import SmartClient, TokenSet
from tests.helpers import STATEMENT, bundle

EXAMPLES = Path(__file__).parents[1] / "examples"
FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://fhir.example/r4"
TOKEN = "https://auth.example/token"


def _example(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _smart_configuration(scopes: list[str]) -> dict[str, Any]:
    return {
        "authorization_endpoint": "https://auth.example/authorize",
        "token_endpoint": TOKEN,
        "capabilities": ["permission-patient", "permission-v2", "launch-standalone"],
        "scopes_supported": scopes,
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
    }


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def test_standalone_launch_signs_in_and_counts_each_type() -> None:
    example = _example("standalone_launch")
    redirect = f"http://127.0.0.1:{_free_port()}/callback"
    smart = SmartClient(BASE, "my-app", redirect, client_secret="s3cret")
    tasks: list[asyncio.Task[httpx.Response]] = []

    async def browser(url: str) -> httpx.Response:
        state = parse_qs(urlsplit(url).query)["state"][0]
        async with httpx.AsyncClient() as http:
            return await http.get(redirect, params={"code": "the-code", "state": state})

    with respx.mock:
        respx.route(host="127.0.0.1").pass_through()
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(
            200, json=_smart_configuration(["patient/*.rs", "launch/patient"])
        )
        token = respx.post(TOKEN).respond(
            200,
            json={"access_token": "at", "expires_in": 3600, "patient": "pt-1", "scope": "x"},
        )
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        observations = respx.get(f"{BASE}/Observation").respond(
            200, json=bundle({"resourceType": "Observation", "id": "o1"})
        )
        respx.get(f"{BASE}/Immunization").respond(403)  # denied by the server's policy
        respx.get(url__regex=rf"{BASE}/(?!metadata).*").respond(200, json=bundle())
        tokens = await example.sign_in(
            smart, lambda url: tasks.append(asyncio.create_task(browser(url)))
        )
        counts = await example.count_by_type(smart, tokens)
    assert (await tasks[0]).status_code == 200
    assert b"code=the-code" in token.calls.last.request.content
    assert counts["Observation"] == (1, False)
    assert counts["Appointment"] == (0, False)
    assert counts["Immunization"] is None
    assert "Medication" not in counts
    assert observations.calls.last.request.url.params["patient"] == "pt-1"


async def test_a_callback_with_the_wrong_state_is_refused() -> None:
    example = _example("standalone_launch")
    redirect = f"http://127.0.0.1:{_free_port()}/callback"
    smart = SmartClient(BASE, "my-app", redirect)
    tasks: list[asyncio.Task[httpx.Response]] = []

    async def browser(url: str) -> httpx.Response:
        async with httpx.AsyncClient() as http:
            return await http.get(redirect, params={"code": "c", "state": "forged"})

    with respx.mock:
        respx.route(host="127.0.0.1").pass_through()
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(
            200, json=_smart_configuration(["patient/*.rs", "launch/patient"])
        )
        token = respx.post(TOKEN).respond(200, json={})
        try:
            await example.sign_in(
                smart, lambda url: tasks.append(asyncio.create_task(browser(url)))
            )
        except Exception as exc:
            refused: Exception | None = exc
        else:
            refused = None
        await tasks[0]
    assert type(refused).__name__ == "StateMismatch"
    assert not token.called


async def test_a_stray_request_is_ignored_and_an_oauth_error_ends_sign_in() -> None:
    example = _example("standalone_launch")
    redirect = f"http://127.0.0.1:{_free_port()}/callback"
    smart = SmartClient(BASE, "my-app", redirect)
    tasks: list[asyncio.Task[tuple[int, int]]] = []

    async def browser(url: str) -> tuple[int, int]:
        origin = redirect.rsplit("/", 1)[0]
        async with httpx.AsyncClient() as http:
            stray = await http.get(f"{origin}/favicon.ico")  # browsers do this first
            denied = await http.get(redirect, params={"error": "access_denied"})
        return stray.status_code, denied.status_code

    with respx.mock:
        respx.route(host="127.0.0.1").pass_through()
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(
            200, json=_smart_configuration(["patient/*.rs", "launch/patient"])
        )
        token = respx.post(TOKEN).respond(200, json={})
        with pytest.raises(RuntimeError, match="access_denied"):
            await example.sign_in(
                smart, lambda url: tasks.append(asyncio.create_task(browser(url)))
            )
        assert await tasks[0] == (404, 200)
    assert not token.called


async def test_saved_session_refreshes_and_saves_the_rotated_tokens(tmp_path: Path) -> None:
    example = _example("saved_session")
    path = tmp_path / "tokens.json"
    expired = TokenSet(
        access_token="old",
        refresh_token="refresh-1",
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
        scope="patient/*.rs launch/patient offline_access",
        patient="pt-1",
        encounter=None,
        need_patient_banner=None,
        id_token=None,
        fhir_user=None,
    )
    example.save_tokens(path, expired)
    smart = SmartClient(BASE, "my-app", "", client_secret="s3cret")
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(
            200, json=_smart_configuration(["patient/*.rs"])
        )
        respx.post(TOKEN).respond(
            200, json={"access_token": "new", "refresh_token": "refresh-2", "expires_in": 3600}
        )
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        patient = respx.get(f"{BASE}/Patient").respond(
            200, json=bundle({"resourceType": "Patient", "id": "pt-1", "name": [{"text": "Pat"}]})
        )
        found = await example.read_patient(smart, path)
    assert example.display_name(found) == "Pat"
    assert patient.calls.last.request.headers["Authorization"] == "Bearer new"
    saved = example.load_tokens(path)
    assert saved.refresh_token == "refresh-2" and saved.patient == "pt-1"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_saved_tokens_round_trip_and_an_existing_file_becomes_owner_only(
    tmp_path: Path,
) -> None:
    example = _example("saved_session")
    path = tmp_path / "tokens.json"
    path.write_text("{}")
    path.chmod(0o644)
    tokens = TokenSet(
        access_token="access-1",
        refresh_token="refresh-1",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        scope="patient/*.rs",
        patient="pt-1",
        encounter=None,
        need_patient_banner=None,
        id_token=None,
        fhir_user=None,
    )
    example.save_tokens(path, tokens)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert example.load_tokens(path).refresh_token == "refresh-1"


async def test_backend_services_gets_a_system_token_and_searches() -> None:
    example = _example("backend_services")
    smart = SmartClient(BASE, "my-job", "", client_secret="s3cret")
    configuration = _smart_configuration(["system/*.rs"])
    configuration["capabilities"] = ["permission-v2", "client-confidential-symmetric"]
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=configuration)
        token = respx.post(TOKEN).respond(
            200, json={"access_token": "system-at", "expires_in": 300, "scope": "system/*.rs"}
        )
        search = respx.get(f"{BASE}/Patient").respond(
            200, json=bundle({"resourceType": "Patient", "id": "a"})
        )
        result, scope = await example.first_page(smart, "Patient")
    assert scope == "system/*.rs"
    assert b"grant_type=client_credentials" in token.calls.last.request.content
    assert search.calls.last.request.headers["Authorization"] == "Bearer system-at"
    assert search.calls.last.request.url.params["_count"] == "10"
    assert [r["id"] for r in result.resources] == ["a"]


# token_store.py


def _tokens(access: str, refresh: str | None, minutes: int) -> TokenSet:
    return TokenSet(
        access_token=access,
        refresh_token=refresh,
        expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
        scope="patient/*.rs offline_access",
        patient="pt-1",
        encounter=None,
        need_patient_banner=None,
        id_token=None,
        fhir_user=None,
    )


class _Refresher:
    def __init__(self, fail: bool = False) -> None:
        self.used: list[str] = []
        self.fail = fail

    async def exchange_refresh(
        self, refresh_token: str, scope: str, previous: TokenSet | None = None
    ) -> TokenSet:
        self.used.append(refresh_token)
        if self.fail:
            from aiofhir import AuthExpired

            raise AuthExpired()
        n = len(self.used) + 1
        return _tokens(f"access-{n}", f"refresh-{n}", 60)


async def test_token_store_refreshes_a_due_token_and_saves_the_rotated_set(
    tmp_path: Path,
) -> None:
    example = _example("token_store")
    store = example.TokenStore(tmp_path / "tokens.db")
    store.save("alice", _tokens("access-1", "refresh-1", 0))
    smart = _Refresher()
    assert await example.StoredToken(smart, store, "alice").get() == "access-2"
    assert smart.used == ["refresh-1"]
    assert store.load("alice").refresh_token == "refresh-2"
    assert await example.StoredToken(smart, store, "alice").get() == "access-2"  # not due now
    assert smart.used == ["refresh-1"]


async def test_token_store_reuses_a_refresh_another_process_made(tmp_path: Path) -> None:
    example = _example("token_store")
    path = tmp_path / "tokens.db"
    store = example.TokenStore(path)
    store.save("alice", _tokens("access-1", "refresh-1", 0))
    # Another worker, with its own connection, refreshed first.
    example.TokenStore(path).save("alice", _tokens("access-9", "refresh-9", 60))
    smart = _Refresher()
    assert await example.StoredToken(smart, store, "alice").refresh("access-1") == "access-9"
    assert smart.used == []


async def test_token_store_deletes_tokens_the_server_no_longer_accepts(tmp_path: Path) -> None:
    from aiofhir import AuthExpired

    example = _example("token_store")
    store = example.TokenStore(tmp_path / "tokens.db")
    store.save("alice", _tokens("access-1", "refresh-1", 0))
    provider = example.StoredToken(_Refresher(fail=True), store, "alice")
    for _ in range(2):  # the second call finds nothing stored
        try:
            await provider.get()
        except AuthExpired:
            pass
        else:
            raise AssertionError("expected AuthExpired")
    assert store.load("alice") is None


def test_token_store_keeps_users_apart_and_signs_out(tmp_path: Path) -> None:
    example = _example("token_store")
    store = example.TokenStore(tmp_path / "tokens.db")
    store.save("alice", _tokens("a", "ra", 60))
    store.save("bob", _tokens("b", "rb", 60))
    store.delete("alice")
    assert store.load("alice") is None
    assert store.load("bob").access_token == "b"


async def test_discover_reports_the_scope_sign_in_requests() -> None:
    example = _example("discover")
    config = _smart_configuration(["patient/*.*", "launch/patient"])
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=config)
        respx.get(f"{BASE}/metadata").respond(200, json=STATEMENT)
        report = await example.report(BASE, example.PROFILES["generic"]())
        sign_in = await SmartClient(BASE, "discover", "https://x/cb").authorization_request()
    assert report["scope"] == httpx.URL(sign_in.url).params["scope"]
    assert report["scope"].startswith("patient/*.read")
    assert "Observation" in report["patient-searchable types"]
