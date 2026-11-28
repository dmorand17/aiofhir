"""The seed's admin token: client_credentials for the seed client, never printed."""

from __future__ import annotations

import base64
from pathlib import Path
from urllib.parse import parse_qs

import pytest
import respx

from haste import seed
from haste.login import save_env_value
from haste.seeding import AdminTokenError

BASE = "http://fhir.example/r4"
TOKEN = "http://auth.example/token"


def _config() -> dict[str, object]:
    return {
        "authorization_endpoint": "http://auth.example/authorize",
        "token_endpoint": TOKEN,
        "code_challenge_methods_supported": ["S256"],
        "capabilities": ["permission-v2"],
        "scopes_supported": ["system/*.cruds"],
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
    }


def test_save_env_value_sets_haste_token_without_dropping_other_lines(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BASE=http://fhir.example/r4\nHASTE_TOKEN=old-token\n")
    save_env_value(env_file, "HASTE_TOKEN", "access-secret")
    text = env_file.read_text()
    assert "BASE=http://fhir.example/r4" in text
    assert "HASTE_TOKEN=access-secret" in text
    assert "old-token" not in text


def test_save_env_value_appends_when_the_key_is_missing(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("BASE=http://fhir.example/r4\n")
    save_env_value(env_file, "HASTE_TOKEN", "access-secret")
    assert env_file.read_text().splitlines() == [
        "BASE=http://fhir.example/r4",
        "HASTE_TOKEN=access-secret",
    ]


async def test_admin_token_uses_client_credentials_with_the_seed_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(seed, "load_env", lambda: None)
    monkeypatch.delenv("HASTE_TOKEN", raising=False)
    monkeypatch.delenv("SCOPE", raising=False)
    monkeypatch.delenv("SAVE_HASTE_TOKEN", raising=False)
    monkeypatch.setenv("FHIR_BASE", BASE)
    monkeypatch.delenv("SEED_CLIENT_ID", raising=False)  # defaults to aiofhir-seed
    monkeypatch.setenv("SEED_CLIENT_SECRET", "seed-secret")
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=_config())
        token = respx.post(TOKEN).respond(
            200, json={"access_token": "admin-token", "expires_in": 300, "token_type": "Bearer"}
        )
        assert await seed.admin_token() == "admin-token"
    form = parse_qs(token.calls.last.request.content.decode())
    assert form["grant_type"] == ["client_credentials"]
    assert form["scope"] == [seed.SEED_SCOPE] == ["system/*.cruds"]
    basic = token.calls.last.request.headers["Authorization"].removeprefix("Basic ")
    assert base64.b64decode(basic).startswith(b"aiofhir-seed:")


async def test_admin_token_needs_the_seed_secret(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(seed, "load_env", lambda: None)
    monkeypatch.delenv("HASTE_TOKEN", raising=False)
    monkeypatch.delenv("SEED_CLIENT_SECRET", raising=False)
    with pytest.raises(SystemExit):
        await seed.admin_token()
    assert "SEED_CLIENT_SECRET" in capsys.readouterr().err


async def test_a_refused_seed_secret_is_an_admin_token_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(seed, "load_env", lambda: None)
    monkeypatch.delenv("HASTE_TOKEN", raising=False)
    monkeypatch.setenv("FHIR_BASE", BASE)
    monkeypatch.setenv("SEED_CLIENT_ID", "aiofhir-seed")
    monkeypatch.setenv("SEED_CLIENT_SECRET", "wrong")
    with respx.mock:
        respx.get(f"{BASE}/.well-known/smart-configuration").respond(200, json=_config())
        respx.post(TOKEN).respond(401, json={"error": "invalid_client"})
        with pytest.raises(AdminTokenError, match="invalid_client") as exc:
            await seed.admin_token()
    assert "wrong" not in str(exc.value)
