"""Sign in with a browser as the seeded patient and print a patient-scoped search
of each type the server supports.

Reads FHIR_BASE from the environment or a .env file. The smoke client is the public
client haste/seed.py creates: SMOKE_CLIENT_ID (default aiofhir-smoke). It has no
secret; PKCE protects the code exchange. SEED_CLIENT_ID and SEED_CLIENT_SECRET are the admin
seed client and are not used.

Sign in as Walter White's User (SEED_USER_ID), not as the admin. Use a private
window, or set SMOKE_NO_BROWSER=1 to print the URL instead of opening it.
The redirect URI is http://localhost:8765/callback.

Set SAVE_TOKENS=1 to write the TokenSet to haste/.tokens.json (gitignored,
mode 600) for tests/live. The file is rewritten after the forced refresh.
"""

from __future__ import annotations

import asyncio
import os
import webbrowser

from aiofhir.errors import TokenError
from aiofhir.profiles import HasteProfile
from aiofhir.smart import SmartClient, TokenSet
from examples.saved_session import save_tokens
from examples.standalone_launch import sign_in
from haste.env import ROOT, required_env, start_script
from haste.login import NO_PATIENT_HINT, TOKENS_PATH, SignInError, run_smoke
from haste.seeding import CLIENT_ID as SMOKE_CLIENT_ID
from haste.seeding import REDIRECT_URI


def _open(url: str) -> None:
    print("Sign in as Walter White's User. Open this URL in a private window:")
    print(url)
    if os.environ.get("SMOKE_NO_BROWSER", "").strip() != "1":
        webbrowser.open(url)


async def _main() -> None:
    start_script()
    base = required_env("FHIR_BASE")
    client_id = os.environ.get("SMOKE_CLIENT_ID", "").strip() or SMOKE_CLIENT_ID
    smart = SmartClient(base, client_id, REDIRECT_URI, profile=HasteProfile())
    try:
        # The same localhost sign-in users copy from examples/standalone_launch.py.
        tokens = await sign_in(smart, _open)
    except TokenError as exc:
        raise SignInError(f"{exc}. {NO_PATIENT_HINT}") from exc
    on_tokens = None
    if os.environ.get("SAVE_TOKENS", "").strip() == "1":

        async def on_tokens(tokens: TokenSet) -> None:
            save_tokens(TOKENS_PATH, tokens)

    print(await run_smoke(smart, tokens, on_tokens=on_tokens))
    if on_tokens is not None:
        print(f"Saved tokens to {TOKENS_PATH.relative_to(ROOT)} for tests/live.")


if __name__ == "__main__":
    asyncio.run(_main())
