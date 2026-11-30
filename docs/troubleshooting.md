# Troubleshooting

## Errors

Every aiofhir error subclasses `aiofhir.errors.AiofhirError`.

| Error | Raised when | What to do |
| --- | --- | --- |
| `DiscoveryError` | The SMART configuration or CapabilityStatement is missing or unusable, or the server does not support PKCE S256 | Check the FHIR base URL; try a [profile](servers.md) with extra discovery paths |
| `StateMismatch` | `verify_state()` got a different `state` | Drop the callback: it is stale, replayed or forged |
| `TokenError` | The token endpoint refused the request, or a `launch/patient` token came back without a patient | Read the message: it names the server's `error` and reason |
| `AuthExpired` | The refresh token was refused or is missing | Delete the stored tokens and sign the user in again; the message is safe to show |
| `TokenPersistError` | `on_refresh` failed to save a refreshed set | Save `exc.tokens` again and build a new `RefreshingToken` from it; see [Managing tokens](tokens.md#when-saving-a-refreshed-set-fails) |
| `FhirError` | A read or search failed after retries; `status` is the HTTP status | 403: the server's access policy said no. 404: missing, or hidden by the token's scope |
| `ValueError` (not an `AiofhirError`) | `search_raw` refused a type or parameter, or an id is not a valid FHIR id | See [Reading data](reading-data.md#patient-scoped-search) |

```python
from aiofhir import AuthExpired
from aiofhir.errors import FhirError

try:
    result = await record.search_raw("Observation", {"category": "laboratory"})
except AuthExpired:
    ...  # the refresh token is gone or revoked: send the user to sign in again
except FhirError as exc:
    print(exc.status, exc)  # the message is redacted; exc.outcome may hold PHI
```

`FhirClient` retries 429, 502, 503 and 504 responses, timeouts and dropped
connections twice (for reads and searches) before raising, and refreshes the
token once on a 401.

## Common problems

| Symptom | Cause |
| --- | --- |
| `TokenError: Token response did not include a patient` | The user who signed in is not a patient (an admin, say), or the server dropped the patient scopes for their role |
| Every `search_raw` raises 403 | The server's access policy does not allow this user to search; the CapabilityStatement only says what the server supports |
| One type raises 403, the others work | The same: catch `FhirError` with `status == 403` per type (see [Reading data](reading-data.md#check-what-the-server-supports)) |
| `DiscoveryError` for a server that works in a browser | The SMART configuration is at another path; use or write a [profile](servers.md#writing-a-profile) |
| The user is signed out after a refresh | A rotated refresh token was not saved, or two processes refreshed at once; see [Managing tokens](tokens.md) |

## Seeing aiofhir's logs

Set `AIOFHIR_LOG_LEVEL` to see what aiofhir does, with no logging code:

```bash
AIOFHIR_LOG_LEVEL=DEBUG python my_app.py
```

It is read on `import aiofhir` and changes only the `aiofhir` logger:

- In an app that configures logging, aiofhir's records go to the app's
  handlers, in its format, at that level.
- In a script with no logging set up, aiofhir prints them to stderr itself,
  redacted, with ISO 8601 timestamps (`LOG_UTC=1` for UTC), until the app
  configures logging of its own.
- Unset, nothing prints.

aiofhir never configures the root logger, other libraries' loggers, or your
handlers.

### Keeping your own logs clean

aiofhir's own log lines and `FhirError` messages never include tokens, and hide
patient ids and identifying search values. For your handlers, add the same
redaction filter, and keep `httpx` at `WARNING` (it logs full URLs):

```python
import logging

from aiofhir.log import RedactingFilter

handler = logging.StreamHandler()
handler.addFilter(RedactingFilter())
logging.getLogger().addHandler(handler)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
```

The filter redacts the message, the traceback and `stack_info`: bearer tokens,
token fields, `Patient/`, `User/` and `Membership/` ids, and identifying search
values in URLs. It is best effort (a bare id with no context cannot be
recognized), so keep treating logs as sensitive. The server's raw
OperationOutcome is on `FhirError.outcome`; it can hold PHI, so do not log it.

### Auditing requests

To record every request (an audit log or metrics), pass `on_request` to
`FhirClient`; see [Reading data](reading-data.md#audit-every-request).
