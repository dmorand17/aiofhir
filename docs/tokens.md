# Managing tokens

aiofhir gets tokens, refreshes them and uses them, but never stores them: not on
disk, not in a cache, not between runs. Your app decides where they live. This
guide covers what that means for an app that signs users in.

## The lifecycle

| Step | aiofhir | Your app |
| --- | --- | --- |
| Sign-in | `authorization_request()` makes `state` and the PKCE verifier | store both server-side, keyed by `state`, and use them once |
| Callback | `verify_state()`, then `exchange_code()` returns a `TokenSet` | save the `TokenSet` for the signed-in user |
| Requests | `FhirClient` asks a token provider for the access token | give it a provider (below) |
| Refresh | the provider refreshes before expiry, and once after a 401 | save every new `TokenSet` |
| Expiry | `AuthExpired` when the refresh token is refused or missing | delete the stored tokens; ask the user to sign in again |
| Sign-out | (nothing to call) | delete the stored tokens |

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

`repr(tokens)` shows only the patient and expiry, and aiofhir's logs, errors
and request hooks never include a token, so logging a `TokenSet` by accident
leaks nothing. Your own storage code is the place to be careful.

## A token provider backed by your store

`FhirClient` takes any object with two methods (the `TokenProvider` protocol):

```python
class TokenProvider(Protocol):
    async def get(self) -> str: ...  # the access token to send
    async def refresh(self, stale: str | None = None) -> str: ...  # after a 401
```

For one process holding the tokens in memory, `RefreshingToken` is enough:

```python
from aiofhir.smart import RefreshingToken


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
message is fixed and safe to show ("Your health record connection expired.
Please reconnect to continue."). Catch it where you call aiofhir, delete the
stored tokens (the example store does this itself), and send the user back
through sign-in.

```python
from aiofhir import AuthExpired

try:
    result = await record.search_raw("Observation", {"category": "laboratory"})
except AuthExpired:
    await store.delete(user_id)
    return redirect_to_sign_in()
```

## Backend services

A `client_credentials` token belongs to your app, not to a user, and has no
refresh token. `ClientCredentialsToken` requests one on first use and a new one
before it expires; nothing needs storing:

```python
from aiofhir.smart import ClientCredentialsToken, SmartClient

smart = SmartClient(base, "my-job", redirect_uri="", client_secret=secret)
async with FhirClient(base, ClientCredentialsToken(smart), profile=smart.profile) as fhir:
    ...
```

The client secret (or private key) is the credential to protect here: load it
from your secret manager, and register only backend clients with one. Apps that
people sign in to should be public clients that rely on PKCE.
