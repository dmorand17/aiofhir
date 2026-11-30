# aiofhir

An async FHIR R4 and SMART on FHIR client for Python, built on httpx. It
discovers a server's SMART configuration and CapabilityStatement, signs a user in
with PKCE, keeps the access token fresh, and searches the signed-in patient's
record for any resource type the server supports.

## 🚀 Quick start

```python
from aiofhir import FhirClient, PatientRecord
from aiofhir.smart import RefreshingToken, SmartClient, verify_state

smart = SmartClient(FHIR_BASE, client_id="my-app", redirect_uri="https://my.app/callback")

request = await smart.authorization_request()  # store request.state and request.code_verifier
# ... send the user to request.url; on the callback:
verify_state(expected=saved.state, received=callback_state)
tokens = await smart.exchange_code(code, saved.code_verifier)

async with FhirClient(FHIR_BASE, RefreshingToken(smart, tokens), profile=smart.profile) as fhir:
    record = PatientRecord(fhir, patient_id=tokens.patient)
    print(sorted(await record.searchable_types()))  # from the CapabilityStatement
    meds = await record.search_raw("MedicationRequest", {"status": "active"})
    for resource in meds.resources:
        print(resource["id"])
```

The scope is built from the server's SMART configuration (and its
CapabilityStatement when no wildcard scope is offered), the resource types come
from the CapabilityStatement, and the patient id comes only from the token
response.

## 📦 Installation

```bash
pip install aiofhir                 # core: httpx only
pip install "aiofhir[jwt]"          # private_key_jwt client authentication (PyJWT)
uv add git+https://github.com/dmorand17/aiofhir --tag v0.3.1   # from GitHub, pinned
```

Python 3.13 to 3.15.

## 📖 Guides

Start from the [guides](https://github.com/dmorand17/aiofhir/blob/main/docs/README.md),
by how your app gets access: a user signs in
([standalone launch](https://github.com/dmorand17/aiofhir/blob/main/docs/standalone-launch.md)),
an EHR opens your app ([EHR launch](https://github.com/dmorand17/aiofhir/blob/main/docs/ehr-launch.md)),
or your server works alone ([backend services](https://github.com/dmorand17/aiofhir/blob/main/docs/backend-services.md)).
Runnable versions are in [`examples/`](https://github.com/dmorand17/aiofhir/tree/main/examples).

Epic and Oracle Health (Cerner) profiles are not yet verified against their
sandboxes. Every flow is tested live against the public SMART Health IT launcher,
and patient access policies against Haste Health.

## 🔒 Security model

- The core library never stores tokens, and tokens never appear in `repr()`.
  Saving the `TokenSet` (and every refreshed one, through `on_refresh`) is the
  app's job; see [managing tokens](https://github.com/dmorand17/aiofhir/blob/main/docs/tokens.md).
- aiofhir's log lines and `FhirError` messages are redacted (tokens, patient
  references, identifying search values). Add the same filter to your own
  handlers; see [troubleshooting](https://github.com/dmorand17/aiofhir/blob/main/docs/troubleshooting.md#keeping-your-own-logs-clean).
- `PatientRecord.search_raw` adds `patient=` from the token itself, refuses a
  caller-supplied patient, and searches only types the CapabilityStatement says
  can be searched by patient.
- Storing OAuth `state` and the PKCE verifier, and using them once, is the
  caller's job; `verify_state()` compares in constant time.

## 📚 References

aiofhir follows these specifications. Each link says where the library uses it.

**SMART App Launch** ([implementation guide](https://hl7.org/fhir/smart-app-launch/))

| Page | Used for |
| --- | --- |
| [App Launch](https://hl7.org/fhir/smart-app-launch/app-launch.html) | Standalone and EHR launch: the authorization-code flow, `state`, PKCE, `aud`, `launch` |
| [Backend Services](https://hl7.org/fhir/smart-app-launch/backend-services.html) | `client_credentials()` and `ClientCredentialsToken` |
| [Scopes and Launch Context](https://hl7.org/fhir/smart-app-launch/scopes-and-launch-context.html) | `patient/`, `user/` and `system/` scopes (v1 `.read` and v2 `.rs`), `launch/patient`, `offline_access`, and the `patient` in the token response |
| [Conformance](https://hl7.org/fhir/smart-app-launch/conformance.html) | Discovery: `.well-known/smart-configuration`, `capabilities` and `scopes_supported`, which aiofhir builds the scope from |
| [Asymmetric client authentication](https://hl7.org/fhir/smart-app-launch/client-confidential-asymmetric.html) | `private_key_jwt` with `ClientAssertionKey` |
| [Symmetric client authentication](https://hl7.org/fhir/smart-app-launch/client-confidential-symmetric.html) | A `client_secret` (backend services, or servers that register confidential apps) |
| [Best practices](https://hl7.org/fhir/smart-app-launch/best-practices.html) | Security guidance for SMART apps, behind the advice in the [guides](https://github.com/dmorand17/aiofhir/blob/main/docs/README.md) |

**FHIR R4** ([specification](https://hl7.org/fhir/R4/))

| Page | Used for |
| --- | --- |
| [RESTful API](https://hl7.org/fhir/R4/http.html) | `read`, `vread`, search over GET and `POST _search`, Bundles and `next` links |
| [Search](https://hl7.org/fhir/R4/search.html) | Search parameters, prefixes and modifiers in `search_raw` and `FhirClient.search` |
| [CapabilityStatement](https://hl7.org/fhir/R4/capabilitystatement.html) | `aiofhir.capability`: which types the server can read, and which it can search by `patient` |
| [Patient compartment](https://hl7.org/fhir/R4/compartmentdefinition-patient.html) | Which resources belong to a patient, the basis of patient-scoped search |

**OAuth**: [RFC 7636, PKCE](https://datatracker.ietf.org/doc/html/rfc7636). aiofhir
always uses S256 for sign-in and refuses a server that does not support it.

## 🛠️ Development

You need [uv](https://docs.astral.sh/uv/) and [just](https://just.systems/).

```bash
git clone https://github.com/dmorand17/aiofhir && cd aiofhir
just sync       # the project, all extras and the dev tools, from uv.lock
just check      # what CI runs: lint, format check, mypy strict, pytest
just            # list every recipe
```

Unit tests need no network. `just test-launcher` runs every flow live against
the public [SMART Health IT launcher](https://launch.smarthealthit.org), with no
account. The Haste Health suite checks patient access policies and revocation;
[`haste/README.md`](https://github.com/dmorand17/aiofhir/blob/main/haste/README.md)
covers its setup (`just haste::…`).

**Releasing:** add the version to `CHANGELOG.md` and `pyproject.toml`, merge to
`main`, then publish a GitHub release tagged `v<version>`. The release workflow
runs the CI checks, checks the tag matches, and uploads to PyPI with trusted
publishing.

## 📄 License

MIT. See [LICENSE](https://github.com/dmorand17/aiofhir/blob/main/LICENSE).
