"""Keep each user's SMART tokens in your own store, and refresh them safely.

aiofhir never stores tokens. This example shows one way an app can:

- `TokenStore`: tokens per user id in SQLite (standard library). `encrypt` and
  `decrypt` mark where your real encryption goes (a KMS, or Fernet from the
  `cryptography` package): they do NOT encrypt anything here.
- `StoredToken`: a `TokenProvider` for one user that `FhirClient` can use. It
  loads the tokens from the store, refreshes them when they are due, and saves
  the new set. The refresh runs under the store's write lock and re-reads the
  row first, so two processes (two web workers, say) never spend the same
  refresh token: servers that rotate refresh tokens reject the second use, and
  the user would be signed out.
- When the refresh token is refused, the row is deleted and `AuthExpired` is
  raised: the user has to sign in again. Sign-out is `store.delete(user_id)`.

Try it with the tokens standalone_launch.py saved:

    TOKENS_FILE=tokens.json FHIR_BASE=... CLIENT_ID=my-app python examples/standalone_launch.py
    TOKENS_FILE=tokens.json FHIR_BASE=... CLIENT_ID=my-app python examples/token_store.py

Environment: FHIR_BASE, CLIENT_ID, TOKENS_DB (default tokens.db), USER_ID (default
demo-user), and TOKENS_FILE to import a saved token set for USER_ID first.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiofhir import AuthExpired, FhirClient, PatientRecord
from aiofhir.smart import SmartClient, TokenSet
from aiofhir.smart.tokens import RefreshExchanger


def encrypt(plain: str) -> str:
    """Placeholder: replace with real encryption before storing real tokens."""
    return plain


def decrypt(stored: str) -> str:
    """Placeholder: the inverse of `encrypt`."""
    return stored


class TokenStore:
    """Token sets by user id, in one SQLite file."""

    def __init__(self, path: str | Path) -> None:
        # isolation_level=None: transactions only where `locked()` opens one.
        self._db = sqlite3.connect(path, timeout=30.0, isolation_level=None)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS tokens (user_id TEXT PRIMARY KEY, data TEXT NOT NULL)"
        )

    def load(self, user_id: str) -> TokenSet | None:
        row = self._db.execute("SELECT data FROM tokens WHERE user_id = ?", (user_id,)).fetchone()
        return TokenSet.from_dict(json.loads(decrypt(row[0]))) if row else None

    def save(self, user_id: str, tokens: TokenSet) -> None:
        data = encrypt(json.dumps(tokens.to_dict()))
        self._db.execute(
            "INSERT INTO tokens (user_id, data) VALUES (?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET data = excluded.data",
            (user_id, data),
        )

    def delete(self, user_id: str) -> None:
        self._db.execute("DELETE FROM tokens WHERE user_id = ?", (user_id,))

    @contextmanager
    def locked(self) -> Iterator[None]:
        """A write transaction: other processes wait until it ends."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")


class StoredToken:
    """The access token for one user, from the store, refreshed when due."""

    def __init__(
        self,
        smart: RefreshExchanger,
        store: TokenStore,
        user_id: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._smart = smart
        self._store = store
        self._user_id = user_id
        self._clock = clock
        self._lock = asyncio.Lock()  # one refresh at a time inside this process

    async def get(self) -> str:
        tokens = self._store.load(self._user_id)
        if tokens is None:
            raise AuthExpired()
        if not self._due(tokens):
            return tokens.access_token
        return await self.refresh(tokens.access_token)

    async def refresh(self, stale: str | None = None) -> str:
        """Refresh, unless another caller already replaced the `stale` token."""
        async with self._lock:
            with self._store.locked():
                current = self._store.load(self._user_id)
                if current is None:
                    raise AuthExpired()
                if stale is not None and current.access_token != stale:
                    return current.access_token  # another worker refreshed first
                refreshed = None
                if current.refresh_token:
                    try:
                        refreshed = await self._smart.exchange_refresh(
                            current.refresh_token, current.scope, current
                        )
                    except AuthExpired:
                        pass
                if refreshed is None:
                    self._store.delete(self._user_id)  # committed with the transaction
                else:
                    self._store.save(self._user_id, refreshed)
            if refreshed is None:
                raise AuthExpired()
            return refreshed.access_token

    def _due(self, tokens: TokenSet) -> bool:
        return tokens.expires_at <= self._clock() + timedelta(seconds=60)


async def main() -> None:
    base, client_id = os.environ.get("FHIR_BASE", ""), os.environ.get("CLIENT_ID", "")
    if not base or not client_id:
        sys.exit("Set FHIR_BASE and CLIENT_ID.")
    store = TokenStore(os.environ.get("TOKENS_DB") or "tokens.db")
    user_id = os.environ.get("USER_ID") or "demo-user"
    if tokens_file := os.environ.get("TOKENS_FILE"):
        store.save(user_id, TokenSet.from_dict(json.loads(Path(tokens_file).read_text())))
    tokens = store.load(user_id)
    if tokens is None or tokens.patient is None:
        sys.exit(f"No patient tokens for {user_id}. Set TOKENS_FILE to import some.")

    smart = SmartClient(base, client_id=client_id, redirect_uri="")
    provider = StoredToken(smart, store, user_id)
    try:
        async with FhirClient(base, provider, profile=smart.profile) as fhir:
            found = await PatientRecord(fhir, patient_id=tokens.patient).search_raw("Patient")
    except AuthExpired as exc:
        sys.exit(f"{exc} (the stored tokens for {user_id} were deleted)")
    print(f"Read {len(found.resources)} Patient resource(s) for {user_id}.")
    saved = store.load(user_id)
    assert saved is not None
    print(f"Stored token valid until {saved.expires_at:%Y-%m-%d %H:%M} UTC.")


if __name__ == "__main__":
    asyncio.run(main())
