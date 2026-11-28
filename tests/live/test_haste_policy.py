"""Opt-in live checks for H1: Walter White reaches only his own record.

Skipped unless AIOFHIR_LIVE=1. Each test needs a little more set up:

* ``test_seed_client_requires_its_secret``: FHIR_BASE only. A token request for
  aiofhir-seed without a secret must fail with ``invalid_client``.
* ``test_policy_matrix_through_evaluate_policy``: SEED_USER_ID (Walter's
  User), and an admin token: HASTE_TOKEN or the seed client's
  SEED_CLIENT_SECRET. Runs every case through ``$evaluate-policy``; nothing is
  written.
* ``test_patient_scoped_token_reaches_only_the_patient``: ``haste/.tokens.json``
  from ``SAVE_TOKENS=1 just smoke`` signed in as Walter, as for
  tests/live/test_haste.py.

Only GET requests are sent with patient tokens.
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest
from dotenv import load_dotenv

from aiofhir.profiles import HasteProfile
from aiofhir.smart.discovery import discover
from haste.login import load_tokens
from haste.policy_check import (
    client_is_confidential,
    evaluate_cases,
    find_other_observation,
    format_results,
    policy_cases,
    policy_exists,
    probe_cases,
)
from haste.seed import admin_token
from haste.seeding import PATIENT_ID, SEED_CLIENT_ID

_ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    os.environ.get("AIOFHIR_LIVE") != "1",
    reason="Set AIOFHIR_LIVE=1 to run the live Haste checks.",
)


def _env(name: str, *, skip_hint: str | None = None) -> str:
    load_dotenv(_ROOT / ".env")
    value = os.environ.get(name, "").strip()
    if value:
        return value
    if skip_hint:
        pytest.skip(f"{name} is not set; {skip_hint}")
    pytest.fail(f"AIOFHIR_LIVE=1 requires {name}")


def _token_file(env_name: str, default: str, hint: str) -> Path:
    raw = os.environ.get(env_name, "").strip()
    path = Path(raw) if raw else _ROOT / "haste" / default
    if not path.exists():
        pytest.skip(f"{path} is missing; {hint}")
    return path


async def test_seed_client_requires_its_secret() -> None:
    base = _env("FHIR_BASE")
    async with httpx.AsyncClient(timeout=30.0) as http:
        configuration = await discover(base, HasteProfile(), http)
        confidential = await client_is_confidential(
            http, configuration.token_endpoint, SEED_CLIENT_ID
        )
    assert confidential, f"{SEED_CLIENT_ID} is public; post create-seed-client.json with a secret"


async def test_policy_matrix_through_evaluate_policy() -> None:
    base = _env("FHIR_BASE")
    user_id = _env("SEED_USER_ID", skip_hint="set it to Walter White's User id")
    token = await admin_token()  # HASTE_TOKEN, or the seed client's token
    async with httpx.AsyncClient(timeout=30.0) as http:
        assert await policy_exists(http, base, token), "Walter's policy is missing; run just seed"
        other = await find_other_observation(http, base, token, PATIENT_ID)
        cases = policy_cases(other_observation=other)
        results = await evaluate_cases(http, base, token, user_id=user_id, cases=cases)
    failed = [result for result in results if not result.passed]
    assert not failed, format_results(failed)


async def _probe(path: Path) -> None:
    base = _env("FHIR_BASE")
    tokens = load_tokens(path)
    async with httpx.AsyncClient(timeout=30.0) as http:
        results = await probe_cases(
            http,
            base,
            tokens.access_token,
            patient_id=PATIENT_ID,
            cases=policy_cases(),
        )
    failed = [result for result in results if not result.passed]
    assert not failed, format_results(failed)


async def test_patient_scoped_token_reaches_only_the_patient() -> None:
    await _probe(_token_file("AIOFHIR_LIVE_TOKENS", ".tokens.json", "run SAVE_TOKENS=1 just smoke"))
