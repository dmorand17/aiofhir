"""Post a FHIR Bundle (a transaction or batch) to the Haste project, as it is.

    uv run python -m haste.post_bundle PATH          # just post-bundle PATH

The admin token is ``HASTE_TOKEN``, or a client_credentials token for the seed
client (``SEED_CLIENT_SECRET``), as for ``just seed``. Every entry of
the response must succeed; otherwise the script exits 1.

The file is sent unchanged. Fill in any ``REPLACE_WITH_...`` placeholder first,
in a copy you do not commit: a file that still has one is refused.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import httpx

from haste.env import start_script
from haste.seed import admin_token
from haste.seeding import AdminTokenError, _post_bundle

PLACEHOLDER = "REPLACE_WITH_"


async def post(path: Path) -> str:
    """Post the bundle and return a summary line. Raises SystemExit on failure."""
    text = path.read_text()
    if PLACEHOLDER in text:
        raise SystemExit(
            f"{path} still has a {PLACEHOLDER}... placeholder: fill it in a copy first."
        )
    bundle = json.loads(text)
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise SystemExit(f"{path} is not a FHIR Bundle.")
    base = os.environ.get("FHIR_BASE", "").strip()
    if not base:
        raise SystemExit("Set FHIR_BASE.")
    token = await admin_token()
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            await _post_bundle(http, base, token, bundle)
    except httpx.HTTPError as exc:
        raise SystemExit(f"Posting {path.name} got no response ({type(exc).__name__}).") from exc
    except (AdminTokenError, RuntimeError) as exc:
        reason = str(exc).rstrip(".")
        raise SystemExit(f"Haste refused {path.name}: {reason}.") from exc
    return f"posted {path.name} ({len(bundle.get('entry') or [])} entries)"


def main(argv: list[str]) -> None:
    if len(argv) != 1:
        raise SystemExit("usage: python -m haste.post_bundle PATH")
    start_script()
    print(asyncio.run(post(Path(argv[0]))))


if __name__ == "__main__":
    main(sys.argv[1:])
