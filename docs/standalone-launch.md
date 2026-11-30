# Standalone launch: a user signs in from your app

Use this flow when a patient (or clinician) opens your app and signs in to
their health system from it. The user is sent to the server's sign-in page,
comes back to your app with a code, and your app exchanges the code for a
token that names the patient.

Runnable version: [`examples/standalone_launch.py`](../examples/standalone_launch.py).

## 1. Register your app

On the FHIR server (or its developer portal), register a SMART app with:

- **no client secret** (a public client). PKCE, which aiofhir always uses,
  protects the code exchange. Secrets are for [backend services](backend-services.md);
- a **redirect URI** your app serves, for example `https://my.app/callback`
  (or `http://localhost:8765/callback` while developing);
- the **`authorization_code`** grant, plus **`refresh_token`** if users should
  stay signed in;
- the scopes the server offers. You don't list them in code: aiofhir works out
  the scope from the server (see [Servers and scopes](servers.md#scopes)).

## 2. Send the user to sign in

```python
from aiofhir.smart import SmartClient

smart = SmartClient(
    "https://fhir.example.org/r4",  # the server's FHIR base URL
    client_id="my-app",
    redirect_uri="https://my.app/callback",
)
request = await smart.authorization_request()

save_pending(request.state, request.code_verifier)  # your storage, server-side
redirect_user_to(request.url)
```

`authorization_request()` discovers the server's SMART endpoints, works out
the scope, and creates a random `state` and a PKCE verifier. Keep both on your
server, keyed by `state`. They must never live only in the browser.

## 3. Handle the callback

The server sends the user back to your redirect URI with `code` and `state`:

```python
from aiofhir.smart import verify_state

pending = pop_pending(params["state"])  # look it up and delete it: use once
verify_state(expected=pending.state, received=params["state"])  # raises StateMismatch
tokens = await smart.exchange_code(params["code"], pending.code_verifier)

tokens.patient  # the patient id, from the token response
```

- `verify_state` compares in constant time and raises `StateMismatch` on any
  difference. Drop the callback when it does.
- Delete the saved state and verifier as you use them, and expire unused ones
  (after about 10 minutes).
- The patient id comes only from the token response. Never take it from the
  request or a form.

## 4. Read the patient's data

```python
from aiofhir import FhirClient, PatientRecord
from aiofhir.smart import RefreshingToken, TokenSet


async def save(tokens: TokenSet) -> None:
    await my_store.put(user_id, encrypt(tokens.to_dict()))


await save(tokens)
holder = RefreshingToken(smart, tokens, on_refresh=save)
async with FhirClient(smart.base, holder, profile=smart.profile) as fhir:
    record = PatientRecord(fhir, patient_id=tokens.patient)
    meds = await record.search_raw("MedicationRequest", {"status": "active"})

for resource in meds.resources:
    print(resource["id"], resource.get("status"))
```

- `RefreshingToken` refreshes the access token a minute before it expires, and
  hands each new token set to `on_refresh`. Save it: servers may rotate the
  refresh token, and the old one stops working.
- `PatientRecord.search_raw` always scopes the search to `tokens.patient`. See
  [Reading data](reading-data.md) for searches, reads and paging.
- aiofhir never stores tokens. Where to keep them, and how to share them
  between web workers, is in [Managing tokens](tokens.md).

## The whole flow in one script

For a quick try in a terminal. Pasting the redirect URL by hand keeps it short:
the browser shows an error page at the redirect URI if nothing listens there,
but the address bar still holds `code` and `state`.

```python
import asyncio
from urllib.parse import parse_qsl, urlsplit

from aiofhir import FhirClient, PatientRecord
from aiofhir.smart import RefreshingToken, SmartClient, verify_state

BASE = "https://fhir.example.org/r4"


async def main() -> None:
    smart = SmartClient(BASE, client_id="my-app", redirect_uri="http://localhost:8765/callback")

    request = await smart.authorization_request()
    print("Sign in at:", request.url)
    callback = input("Paste the URL you were sent back to: ")
    params = dict(parse_qsl(urlsplit(callback).query))

    verify_state(expected=request.state, received=params["state"])
    tokens = await smart.exchange_code(params["code"], request.code_verifier)

    async with FhirClient(BASE, RefreshingToken(smart, tokens), profile=smart.profile) as fhir:
        record = PatientRecord(fhir, patient_id=tokens.patient)
        for resource in sorted(await record.searchable_types()):
            result = await record.search_raw(resource)
            print(f"{resource}: {len(result.resources)}")


asyncio.run(main())
```

[`examples/standalone_launch.py`](../examples/standalone_launch.py) catches the
redirect itself on localhost, and [`examples/saved_session.py`](../examples/saved_session.py)
resumes the session later without signing in again.

## Options

| `SmartClient(...)` argument | When to use it |
| --- | --- |
| `profile=EpicProfile()` and others | A server with quirks; see [Servers and scopes](servers.md) |
| `scope="..."` | Only when your registration allows less than the server advertises |
| `extra_scopes=[...]` | Scopes your app needs on top of the derived ones; added once, after them |
| `client_secret=` / `private_key=` | Only if the server registers your sign-in app as confidential |
| `timeout=10.0` | Seconds for discovery and token requests |

When the scope asks for `launch/patient`, a token response without a `patient`
raises `TokenError`. On some servers that means the user who signed in is not
a patient (an admin account, for example).

Next: [Reading data](reading-data.md) · [Managing tokens](tokens.md) ·
[Troubleshooting](troubleshooting.md)
