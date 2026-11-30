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
```

Python 3.11 to 3.13.

### From GitHub

Install straight from the repository with uv. Pin a release tag for a
reproducible build; uv records the source under `[tool.uv.sources]` in your
`pyproject.toml`.

```bash
uv add git+https://github.com/dmorand17/aiofhir --tag v0.3.1                  # a release
uv add git+https://github.com/dmorand17/aiofhir --branch main                 # latest main
uv add git+https://github.com/dmorand17/aiofhir --tag v0.3.1 --extra jwt      # with an extra
```

Or as a requirement string, for example in `pyproject.toml` or with pip:

```bash
uv add "aiofhir[jwt] @ git+https://github.com/dmorand17/aiofhir@v0.3.1"
pip install "aiofhir[jwt] @ git+https://github.com/dmorand17/aiofhir@v0.3.1"
```

`git+ssh://git@github.com/dmorand17/aiofhir` works the same way with an SSH key.

## 📖 Usage

Pick the guide for how your app gets access ([all guides](https://github.com/dmorand17/aiofhir/blob/main/docs/README.md)):

| If… | Read |
| --- | --- |
| a patient or clinician signs in from your app | [Standalone launch](https://github.com/dmorand17/aiofhir/blob/main/docs/standalone-launch.md) |
| an EHR opens your app from a patient's chart | [EHR launch](https://github.com/dmorand17/aiofhir/blob/main/docs/ehr-launch.md) |
| your server needs data with no user (jobs, sync, exports) | [Backend services](https://github.com/dmorand17/aiofhir/blob/main/docs/backend-services.md) |

Then ...
- [Reading data](https://github.com/dmorand17/aiofhir/blob/main/docs/reading-data.md) (search, reads, paging)
- [Managing tokens](https://github.com/dmorand17/aiofhir/blob/main/docs/tokens.md) (storage, refresh, several workers)
- [Servers and scopes](https://github.com/dmorand17/aiofhir/blob/main/docs/servers.md)
- [Troubleshooting](https://github.com/dmorand17/aiofhir/blob/main/docs/troubleshooting.md)
- [Examples](https://github.com/dmorand17/aiofhir/tree/main/examples) (runnable scripts).

Epic and Oracle Health (Cerner) profiles are not yet verified against their
sandboxes. Haste Health is verified live; see [`haste/`](https://github.com/dmorand17/aiofhir/tree/main/haste)
for the seed and smoke scripts.

## 🔒 Security model

- The core library never stores tokens, and tokens never appear in `repr()`.
  Saving the `TokenSet` (and every refreshed one, through `on_refresh`) is the
  app's job; see [managing tokens](https://github.com/dmorand17/aiofhir/blob/main/docs/tokens.md).
- Its own log lines and `FhirError` messages are redacted: tokens, person
  references and person-identifying search values are replaced. The raw
  OperationOutcome is on `FhirError.outcome`; it can hold PHI, so do not log it.
- For your own handlers, add `aiofhir.log.RedactingFilter()` so messages and
  tracebacks are redacted too, and keep `httpx` at `WARNING` (it logs full URLs).
  Redaction is best effort: a bare id with no context cannot be recognized, so
  still treat logs as sensitive.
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
always uses S256 and refuses a server that does not support it.

## 🛠️ Development

You need [uv](https://docs.astral.sh/uv/) and [just](https://just.systems/).

```bash
git clone https://github.com/dmorand17/aiofhir && cd aiofhir
just sync       # install the project, all extras and the dev tools from uv.lock
cp .env.example .env   # settings for the demo, discover and the Haste tooling
just check      # what CI runs: sync, lint, format check, mypy strict, pytest
```

Run `just` with no arguments to list every recipe.

| Recipe | What it does |
| --- | --- |
| `just test [args]` | pytest; arguments pass through, for example `just test tests/test_capability.py -k scope` |
| `just lint` / `just fmt-check` | ruff lint / check formatting without writing files |
| `just fmt` / `just fix` | format with ruff / apply ruff autofixes and format |
| `just typecheck` | mypy strict over `src`, `tests`, `examples` and `haste` |
| `just lock` | refresh `uv.lock` after changing dependencies |
| `just discover` | print a server's SMART endpoints, its resource types and the scope aiofhir would request, for `FHIR_BASE` |
| `just demo` | a Streamlit app that signs in and searches each supported type; see [the examples](https://github.com/dmorand17/aiofhir/tree/main/examples#the-streamlit-demo) |

### Live tests

Unit tests use recorded fixtures and need no network. Two opt-in live suites run
against real servers.

**SMART Health IT launcher (the default).** [launch.smarthealthit.org](https://launch.smarthealthit.org)
is a public SMART sandbox: no account, no setup. It runs standalone launch, EHR
launch and backend services (with a private key the test makes) unattended,
because the launcher can skip its login and consent pages:

```bash
just test-launcher
```

**Haste Health (security).** A seeded Haste project checks what a public
sandbox can't: that a patient's access policy keeps them to their own record,
and token revocation. [`haste/README.md`](https://github.com/dmorand17/aiofhir/blob/main/haste/README.md)
covers setup.

| Recipe | What it does |
| --- | --- |
| `just seed` | load the provider bundles, the public smoke client, the test patient Walter White (`SEED_USER_ID` is his Haste User), and a second patient, Jesse Pinkman |
| `just smoke` | sign in as the patient in a browser and search each supported type; `SAVE_TOKENS=1` saves the token for the live tests |
| `AIOFHIR_LIVE=1 just test tests/live` | the Haste live checks, using the saved token |
| `just check-policy` | check Walter's access policy through `$evaluate-policy`, and that the seed client needs its secret |
| `just post-bundle PATH` | post a bundle file (for example from `haste/bundles/`) as it is, and check every entry succeeded |
| `just seed-cleanup` | delete the admin seed client |

### Releasing

1. Add the changes under a new version in `CHANGELOG.md`, and set the same
   version in `pyproject.toml` (the only place it is defined).
2. Merge to `main` and let CI pass.
3. Publish a GitHub release tagged `v<version>`. The release workflow checks that
   the tag matches `pyproject.toml`, reruns the checks, and uploads to PyPI with
   trusted publishing.

## 📄 License

MIT. See [LICENSE](https://github.com/dmorand17/aiofhir/blob/main/LICENSE).
