# Examples

Each script is one of the flows in the [guides](../docs/README.md), as code you can run.

Small scripts that use aiofhir against a real SMART on FHIR server. Each one
reads its settings from environment variables and prints what it did. Tokens
are never printed.

| Script | Shows |
| --- | --- |
| [`discover.py`](discover.py) | Discovery: the SMART endpoints, the CapabilityStatement's resource types, and the scope aiofhir would request |
| [`standalone_launch.py`](standalone_launch.py) | A standalone patient sign-in from the command line (PKCE, `state`, a localhost callback), then a count of the patient's resources by type |
| [`saved_session.py`](saved_session.py) | Resuming a saved session: refresh, saving rotated tokens, and `AuthExpired` |
| [`token_store.py`](token_store.py) | Per-user tokens in your own store (SQLite here): a `TokenProvider` that refreshes safely across processes, sign-out, and `AuthExpired` |
| [`backend_services.py`](backend_services.py) | SMART Backend Services: `ClientCredentialsToken` with a client secret or `private_key_jwt`, and a system-level search |
| [`streamlit_app.py`](streamlit_app.py) | A browser app with sign-in, every patient-searchable type, and an attempt to open another patient |

Run them from the repo root after `just sync`, or anywhere `aiofhir` is installed.

## Register a client first

Register a SMART app on the server:

- For `standalone_launch.py` and `saved_session.py`: a **public** patient-facing
  app (no secret; PKCE protects the code exchange) with the
  `authorization_code` grant (and `refresh_token` for `saved_session.py`) and
  the redirect URI `http://localhost:8765/callback`, or set `REDIRECT_URI` to
  another localhost URL you registered.
- For `backend_services.py`: a confidential backend client with the
  `client_credentials` grant, and a client secret or a registered public key.
  This is the only kind of client that should have a secret.

## Sign in, then resume

```bash
export FHIR_BASE=https://fhir.example.org/r4 CLIENT_ID=my-app
TOKENS_FILE=tokens.json python examples/standalone_launch.py
TOKENS_FILE=tokens.json python examples/saved_session.py
```

`standalone_launch.py` opens your browser and waits up to five minutes for the
redirect. Sign in as a patient user: it needs a token with a `patient`. With
`TOKENS_FILE` set, it saves the tokens to that file, readable only by you.
`saved_session.py` reuses them, refreshing when the access token is due and
writing each new token set back to the file. Delete the file when you are done.

## Backend services

```bash
FHIR_BASE=https://fhir.example.org/r4 CLIENT_ID=my-job CLIENT_SECRET=... \
  python examples/backend_services.py

FHIR_BASE=... CLIENT_ID=my-job PRIVATE_KEY_FILE=key.pem KEY_ID=my-key-1 \
  python examples/backend_services.py              # needs aiofhir[jwt]
```

By default the scope is the `system/` read scopes the server advertises. If the
server lists only broader ones (Haste lists `system/*.cruds`), set `SCOPE` to
one it allows. `RESOURCE` picks the type to search (default `Patient`).

## The Streamlit demo

```bash
just demo        # http://localhost:8765, local only
```

It reads `FHIR_BASE` (and `SMOKE_CLIENT_ID`, default `aiofhir-smoke`) from the
repo-root `.env`, and needs a public SMART client whose redirect URIs include
`http://localhost:8765/callback` (on Haste, `just seed` creates it). Set
`DEMO_REDIRECT_URI` for another redirect, and `AIOFHIR_PROFILE` to pick a
profile. Streamlit comes from the `demo` dependency group, which `just demo`
installs.

The app keeps `state` and the verifier in a server-side store keyed by `state`,
because the browser comes back from sign-in in a new Streamlit session. Tokens
stay in that session's memory and are never shown. It is a local demo; in
production, keep tokens in your backend (see [Managing tokens](../docs/tokens.md)).

## Logging

The scripts set up no logging. Set `AIOFHIR_LOG_LEVEL=DEBUG` to see each request
aiofhir makes, redacted, on stderr.
