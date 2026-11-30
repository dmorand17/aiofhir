# Backend services: your server, no user

Use this flow for server-to-server access with no person signing in: nightly
jobs, data sync, exports, seeding a test server. Your app authenticates as
itself with the `client_credentials` grant (SMART Backend Services) and gets a
`system/` token.

Never use this flow behind a patient-facing app: the token is not tied to any
patient, so it can read whatever the client is allowed to read.

Runnable version: [`examples/backend_services.py`](../examples/backend_services.py).

## 1. Register your client

Register a **confidential** client with the `client_credentials` grant and the
`system/` scopes it needs. It authenticates with one of:

- a **client secret**; or
- a **key pair** (`private_key_jwt`): you register the public key, and keep the
  private key. Epic production expects this. Install the extra:
  `pip install "aiofhir[jwt]"`.

This is the only kind of client that should have a secret. Keep it (or the
private key) in your secret manager, never in the repo.

## 2. Get a token and read data

```python
from aiofhir import FhirClient
from aiofhir.smart import ClientCredentialsToken, SmartClient

smart = SmartClient(
    "https://fhir.example.org/r4",
    client_id="my-job",
    redirect_uri="",  # not used in this flow
    client_secret=load_secret("my-job"),
)
async with FhirClient(smart.base, ClientCredentialsToken(smart), profile=smart.profile) as fhir:
    page = await fhir.search("Patient", {"_count": "50"}, max_pages=1)
    patient = await fhir.read("Patient", "123")
```

`ClientCredentialsToken` requests a token on first use and a new one a minute
before it expires, or after a 401. Concurrent requests share one token
request. A backend token has no refresh token, so there is nothing to store.

There is no `PatientRecord` here: with no patient in the token, nothing scopes
searches to one patient. Use `FhirClient` and pass the parameters yourself (see
[Reading data](reading-data.md#the-fhir-client)).

## With a private key

```python
from aiofhir.smart import ClientAssertionKey, SmartClient

key = ClientAssertionKey(
    private_key_pem,  # bytes or str, from your secret manager
    key_id="my-key-1",  # the kid you registered with the public key
    algorithm="RS384",  # or ES384
)
smart = SmartClient(base, client_id="my-job", redirect_uri="", private_key=key)
```

Each token request carries a fresh signed assertion (`iss` and `sub` are your
client id, `aud` is the token endpoint, a unique `jti`, five-minute expiry). A
server that does not list `private_key_jwt` raises `TokenError`, and no
assertion is sent.

## Scopes

By default the token asks for the `system/` read scopes the server
advertises: the wildcard (for example `system/*.rs`) when listed, otherwise one
scope per readable type in its CapabilityStatement. Ask for something else,
such as write access, with `scope=`:

```python
ClientCredentialsToken(smart, scope="system/Patient.rs system/Observation.cruds")
```

A broader listed scope such as `system/*.cruds` still gets you read-only
`system/*.rs`. If the server refuses the derived scope, pass one your
registration allows. See [Servers and scopes](servers.md#scopes).

## Without `FhirClient`

To get the token set yourself, for another HTTP library:

```python
tokens = await smart.client_credentials()  # default scope
tokens = await smart.client_credentials("system/*.rs")
tokens.access_token, tokens.expires_at, tokens.scope
```

A client with neither `client_secret` nor `private_key` raises `TokenError`.

Next: [Reading data](reading-data.md) · [Troubleshooting](troubleshooting.md)
