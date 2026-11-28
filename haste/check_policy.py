"""Check the seed patient's access policy and the admin seed client on a Haste project.

    uv run python -m haste.check_policy               # just check-policy

Nothing signs in as the patient and nothing is written:

1. the token endpoint must refuse ``aiofhir-seed`` without its secret
   (``invalid_client``);
2. every case in ``haste.policy_check.policy_cases`` goes through
   ``$evaluate-policy`` as ``SEED_USER_ID`` and must be granted or denied as
   listed. This needs an admin token: ``HASTE_TOKEN``, or a client_credentials
   token with ``CLIENT_ID``/``CLIENT_SECRET`` as for the seed.

To send the read cases for real with the patient's own token, run
``SAVE_TOKENS=1 just smoke``, then the live tests in
``tests/live/test_haste_policy.py``.

Reads BASE, PATIENT_ID and SEED_USER_ID from the environment or ``.env``.
Exits 1 when any check fails. Tokens are never printed.
"""

from __future__ import annotations

import asyncio
import os
import sys

import httpx

from aiofhir.profiles import HasteProfile
from aiofhir.smart.discovery import discover
from haste.env import start_script
from haste.policy_check import (
    client_is_confidential,
    describe_claims,
    evaluate_cases,
    fetch_policy_allows_search,
    find_appointment,
    find_other_observation,
    format_results,
    gap_count,
    policy_cases,
    token_claims,
)
from haste.seed import admin_token
from haste.seeding import READ_POLICY_ID, SEED_CLIENT_ID, AdminTokenError


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Set {name}.", file=sys.stderr)
        raise SystemExit(1)
    return value


async def _main() -> int:
    start_script()
    base = _env("BASE").rstrip("/")
    patient_id = _env("PATIENT_ID")
    user_id = _env("SEED_USER_ID")
    failed = False
    async with httpx.AsyncClient(timeout=30.0) as http:
        configuration = await discover(base, HasteProfile(), http)
        confidential = await client_is_confidential(
            http, configuration.token_endpoint, SEED_CLIENT_ID
        )
        status = (
            "requires its secret" if confidential else "is PUBLIC: repost its bundle with a secret"
        )
        print(f"{'ok  ' if confidential else 'FAIL'} {SEED_CLIENT_ID} {status}")
        failed |= not confidential

        token = await admin_token()
        print(f"admin token: {describe_claims(token_claims(token))}")
        allow_search = await fetch_policy_allows_search(http, base, token)
        if allow_search is None:
            print(f"FAIL AccessPolicyV2/{READ_POLICY_ID} is missing: run just seed")
            return 1
        print(
            "searches: allowed by type (SEED_ALLOW_SEARCH=1); GAP marks searches only a "
            "patient/ scope confines"
            if allow_search
            else "searches: denied (reads by id only)"
        )
        other = await find_other_observation(http, base, token, patient_id)
        appointment = await find_appointment(http, base, token, patient_id)
        cases = policy_cases(
            patient_id,
            other_observation=other,
            appointment_id=appointment,
            allow_search=allow_search,
        )
        if other is None:
            print("note: no other patient's Observation found; that read case is skipped")
        evaluated = await evaluate_cases(http, base, token, user_id=user_id, cases=cases)
        print(f"\n$evaluate-policy as User/{user_id}:")
        print(format_results(evaluated))
        failed |= not all(result.passed for result in evaluated)
        if gaps := gap_count(evaluated):
            print(
                f"note: {gaps} searches are allowed although they are not the patient's own. "
                "The policy cannot see search parameters; only a patient/ scope confines them."
            )

    print("\nFAILED" if failed else "\nall checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("usage: python -m haste.check_policy")
    try:
        raise SystemExit(asyncio.run(_main()))
    except AdminTokenError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc
