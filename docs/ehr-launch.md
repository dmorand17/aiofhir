# EHR launch: the EHR opens your app

Use this flow when a clinician (or patient portal) launches your app from
inside the EHR, already in the context of a patient or encounter. The EHR opens
your **launch URL** with two parameters, `iss` (its FHIR base) and `launch` (an
opaque context id). Your app then runs the same sign-in as a
[standalone launch](standalone-launch.md), passing `launch` along.

## 1. Register your app

Register as for a standalone launch (a public client with your redirect URI),
plus:

- your **launch URL**, for example `https://my.app/launch`;
- the **`launch`** scope. aiofhir asks for `launch` instead of `launch/patient`
  in this flow.

Write down the FHIR base URL of each EHR you are registered with. Only those
may launch your app.

## 2. Handle the launch URL

```python
from aiofhir.smart import SmartClient, parse_ehr_launch

ALLOWED_ISSUERS = ["https://ehr.example.org/fhir/r4"]


async def on_launch(query_string: str) -> str:
    launch = parse_ehr_launch(query_string)  # reads iss and launch
    smart = SmartClient.for_ehr_launch(
        launch.iss,
        allowed_issuers=ALLOWED_ISSUERS,
        client_id="my-app",
        redirect_uri="https://my.app/callback",
    )
    request = await smart.authorization_request(launch=launch.launch)
    save_pending(request.state, request.code_verifier, iss=launch.iss)  # server-side
    return request.url  # redirect the browser here
```

**Never skip the allowlist.** Anyone can open your launch URL with any `iss`.
Without the check, your app would send its client id and the code to a token
endpoint chosen by whoever built the link. `for_ehr_launch` raises
`ValueError` for an issuer that is not in `allowed_issuers`.

## 3. Handle the callback

```python
from aiofhir.smart import verify_state


async def on_callback(params: dict[str, str]) -> None:
    pending = pop_pending(params["state"])  # look it up and delete it: use once
    verify_state(expected=pending.state, received=params["state"])
    smart = SmartClient.for_ehr_launch(
        pending.iss,
        allowed_issuers=ALLOWED_ISSUERS,
        client_id="my-app",
        redirect_uri="https://my.app/callback",
    )
    tokens = await smart.exchange_code(params["code"], pending.code_verifier)

    tokens.patient  # the patient in context, if the EHR sent one
    tokens.encounter  # the encounter in context, if any
    tokens.need_patient_banner  # True: show the patient's name in your UI
```

The exchange keeps whatever context the EHR returns and does not require a
patient. Check `tokens.patient` before building a `PatientRecord`; without one,
use `FhirClient` directly within the token's scope.

## 4. Read data

From here it is the same as a standalone launch:

```python
from aiofhir import FhirClient, PatientRecord
from aiofhir.smart import RefreshingToken

async with FhirClient(smart.base, RefreshingToken(smart, tokens), profile=smart.profile) as fhir:
    if tokens.patient:
        record = PatientRecord(fhir, patient_id=tokens.patient)
        conditions = await record.search_raw("Condition")
```

See [Reading data](reading-data.md) and [Managing tokens](tokens.md).

Next: [Servers and scopes](servers.md) · [Troubleshooting](troubleshooting.md)
