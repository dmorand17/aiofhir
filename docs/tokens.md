# Managing tokens

aiofhir gets tokens, refreshes them and uses them, but never stores them: not on
disk, not in a cache, not between runs. Your app decides where they live. This
guide covers what that means for an app that signs users in
([standalone](standalone-launch.md) or [EHR launch](ehr-launch.md)).

## What a token set holds

`exchange_code()` returns a `TokenSet`: the access token, the refresh token,
the expiry, the granted scope, and the launch context (`patient`,
`encounter`, `need_patient_banner`, `fhir_user`, `id_token`).

- `fhir_user` is read from the id_token **without checking its signature**. Use
  it for display, never to decide what a user may see.
- `repr(tokens)` shows only the patient and expiry.

## The lifecycle

| Step | aiofhir | Your app |
| --- | --- | --- |
| Sign-in | `authorization_request()` makes `state` and the PKCE verifier | store both server-side, keyed by `state`, and use them once |
| Callback | `verify_state()`, then `exchange_code()` returns a `TokenSet` | save the `TokenSet` for the signed-in user |
| Requests | `FhirClient` asks a token provider for the access token | give it a provider (below) |
| Refresh | the provider refreshes before expiry, and once after a 401 | save every new `TokenSet` |
| Expiry | `AuthExpired` when the refresh token is refused or missing | delete the stored tokens; ask the user to sign in again |
| Sign-out | `smart.revoke()` tells the server, if it supports revocation | revoke, then delete the stored tokens |

## Where to keep them

- **On your server**, never in the browser: not in local storage, not in a
  cookie the page can read. The browser holds your own session id; your server
  maps it to the user's tokens.
- **Keyed by your user id.** The patient id is in the token set
  (`tokens.patient`); do not use it as the key, and never take it from the
  request.
- **Encrypted at rest.** `tokens.to_dict()` holds the real access and refresh
  tokens. `TokenSet.from_dict()` restores them.
- **Deleted** on sign-out and on `AuthExpired`.

aiofhir's logs, errors and request hooks never include a token, and a
`TokenSet`'s `repr()` hides them, so logging one by accident leaks nothing. Your
own storage code is the place to be careful.

## Refreshing

`RefreshingToken(smart, tokens, on_refresh=save)` is the provider for one
process:

- it refreshes a minute before expiry, under a lock, so concurrent requests
  share one refresh; `FhirClient` also asks it for a new token once after a 401;
- `on_refresh` receives every new `TokenSet` **before** the holder uses it.
  Save it there: servers may rotate the refresh token, and the old one stops
  working. If `on_refresh` raises, the holder keeps its old set and raises
  `TokenPersistError`, whose `tokens` is the new set: save that again, then
  build a new `RefreshingToken` from it (see below);
- a refresh keeps the launch context (refresh responses often omit it), and
  refuses a response that names a different patient;
- a refused or missing refresh token raises `AuthExpired`.

## A token provider backed by your store

`FhirClient` takes any object with two methods (the `TokenProvider` protocol):

```python
class TokenProvider(Protocol):
    async def get(self) -> str: ...  # the access token to send
    async def refresh(self, stale: str | None = None) -> str: ...  # after a 401
```

For one process holding the tokens in memory, `RefreshingToken` is enough:

```python
from aiofhir.smart import RefreshingToken, TokenSet


async def save(tokens: TokenSet) -> None:
    await my_store.put(user_id, encrypt(tokens.to_dict()))


holder = RefreshingToken(smart, tokens, on_refresh=save)
async with FhirClient(base, holder, profile=smart.profile) as fhir:
    ...
```

When requests for the same user can come from several processes (web workers,
background jobs), load from the store instead, and refresh under a lock the
processes share:

```python
class StoredToken:
    def __init__(self, smart: SmartClient, store: MyStore, user_id: str) -> None:
        self.smart, self.store, self.user_id = smart, store, user_id

    async def get(self) -> str:
        tokens = await self.store.load(self.user_id)
        if tokens is None:
            raise AuthExpired()
        if tokens.expires_at > datetime.now(UTC) + timedelta(seconds=60):
            return tokens.access_token
        return await self.refresh(tokens.access_token)

    async def refresh(self, stale: str | None = None) -> str:
        async with self.store.lock(self.user_id):  # shared by every process
            current = await self.store.load(self.user_id)
            if current is None:
                raise AuthExpired()
            if stale is not None and current.access_token != stale:
                return current.access_token  # someone else already refreshed
            try:
                refreshed = await self.smart.exchange_refresh(
                    current.refresh_token, current.scope, current
                )
            except AuthExpired:
                await self.store.delete(self.user_id)
                raise
            await self.store.save(self.user_id, refreshed)
            return refreshed.access_token
```

Why the shared lock matters: many servers **rotate** refresh tokens. The first
refresh returns a new refresh token and retires the old one. If two processes
refresh with the same old token, the second gets `invalid_grant`, aiofhir raises
`AuthExpired`, and the user is signed out for no reason. `RefreshingToken`'s
lock covers one process only.

[`examples/token_store.py`](../examples/token_store.py) is a runnable version:
SQLite (standard library) as the store, its write transaction as the lock, and
marked places for your encryption.

## Handling `AuthExpired`

`AuthExpired` means the user must sign in again; retrying will not help. Its
message is fixed and holds no token or patient id, but it is written for logs:
show users your own wording. Catch it where you call aiofhir, delete the stored
tokens (the example store does this itself), and send the user back through
sign-in.

```python
from aiofhir import AuthExpired

try:
    result = await record.search_raw("Observation", {"category": "laboratory"})
except AuthExpired:
    await store.delete(user_id)
    return redirect_to_sign_in()
```

## When saving a refreshed set fails

The server has already issued the new set, and may have retired the old
refresh token, so the new set must not be lost. `TokenPersistError` carries it
(never in its message or `repr()`; the save's own error is its `__cause__`):

```python
from aiofhir import TokenPersistError

try:
    result = await record.search_raw("Condition")
except TokenPersistError as exc:
    await save_with_retries(exc.tokens)  # your storage
    holder = RefreshingToken(smart, exc.tokens, on_refresh=save)
```

Don't keep using the holder that raised: its refresh token may already be
retired, so its next refresh would end in `AuthExpired`.

## Signing out

Tell the server the tokens are no longer needed, then delete them. RFC 7009
revocation uses the same client authentication as the token endpoint:

```python
from aiofhir.errors import AiofhirError

try:
    await smart.revoke(tokens.refresh_token, token_type_hint="refresh_token")
except AiofhirError:
    pass  # best effort: the server may not support revocation (DiscoveryError)
await store.delete(user_id)
```

Revoking the refresh token usually ends the access token too; revoke
`tokens.access_token` with `token_type_hint="access_token"` as well if your
server needs it.

Backend-services tokens are different: they belong to your app, have no
refresh token, and need no storage. See [Backend services](backend-services.md).
