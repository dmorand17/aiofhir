# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, a minor version may
change the API.

## [Unreleased]

## [0.5.0] - 2026-12-07

### Added

- `FhirClient.create(resource)`: `POST [type]` with a FHIR JSON body, returning
  `Created` (`id`, `location`, `resource`). It is sent once: only a 401 is
  resent, after a token refresh, since a create that timed out or failed may
  already be saved.

## [0.4.1] - 2026-12-03

### Fixed

- With `client_secret_basic`, token, refresh, and revocation requests no longer
  also send `client_id` in the form body. Okta-based servers such as
  athenahealth reject two client credentials in one request ("Cannot supply
  multiple client credentials"), as RFC 6749 section 2.3 allows.

## [0.4.0] - 2026-11-30

### Added

- `SmartClient.requested_scope()`: the exact scope sign-in asks for, without
  signing in. `examples/discover.py` prints it, so it can't disagree with
  sign-in, and no longer loads `.env` itself.

### Changed

- `redirect_uri` is optional on `SmartClient`: backend services and refresh
  never send one. `authorization_request()` and `exchange_code()` raise
  `ValueError` when it is missing.

- `ServerProfile` is the generic profile, and is exported from
  `aiofhir.profiles`. `GenericProfile` is now the same class.

- `exchange_code()` takes the patient check and the `TokenSet.scope` from the
  scope the server granted. It works out the requested scope (which can read
  `/metadata`) only when the token response has none.

- `AuthExpired`'s message is written for logs, not users: "The SMART
  authorization expired or was revoked; sign in again."

### Fixed

- Backend services work with a server that lists no PKCE methods: S256 is now
  required only for sign-in, not by discovery. Likewise `authorization_endpoint`:
  a server that offers only backend services may omit it, so
  `SmartConfiguration.authorization_endpoint` is now `str | None`, and
  `authorization_request()` raises `DiscoveryError` when it is missing.
- The example scripts make an existing tokens file owner-only, not only a new one.

### Removed

- The profiles' unused `name` attribute, and `aiofhir.profiles.base.discovery_fallback`
  (its only caller, `HasteProfile`, builds the fallback itself).
- Internal names that looked public: `aiofhir.client.check_resource_type` and
  `aiofhir.smart.client.DEFAULT_EXPIRES_IN` are now private.

## [0.3.1] - 2026-11-29

### Changed

- aiofhir needs Python 3.13 or newer, and is tested on 3.13, 3.14 and 3.15.

### Fixed

- A server that lists a broader wildcard than read in `scopes_supported`, such
  as `patient/*.*` (the SMART Health IT launcher) or `system/*.cruds` (Haste),
  got no resource scope at all. aiofhir now counts any listed scope that
  includes read and search, and still asks only for read (`.read` or `.rs`).
  Per-resource scopes work the same way. The v1/v2 choice looks for any v2
  permission string, not only `.rs`.

### Added

- `just test-launcher`: opt-in live tests of standalone launch, EHR launch and
  backend services against the public SMART Health IT launcher.

## [0.3.0] - 2026-11-29

### Added

- `SmartClient.revoke(token, token_type_hint=None)`: RFC 7009 revocation at the
  server's `revocation_endpoint`, with the same client authentication as the
  token endpoint. `SmartConfiguration.revocation_endpoint` is read from
  discovery.
- `SmartClient(extra_scopes=[...])` (and `for_ehr_launch`): scopes the app adds
  on top of the derived scope, so it no longer needs to override `_scope`.
- `TokenPersistError`, raised when `on_refresh` fails; its `tokens` is the
  unsaved new set.

### Changed

- `RefreshingToken` calls `on_refresh` before it switches to the new token set,
  and switches only when the save succeeds. A failed save raises
  `TokenPersistError` instead of leaving the holder on a set nobody saved.

## [0.2.1] - 2026-11-29

Documentation only: no code changes.

### Changed

- The guides are organized by flow: [standalone launch](docs/standalone-launch.md),
  [EHR launch](docs/ehr-launch.md) and [backend services](docs/backend-services.md),
  then [reading data](docs/reading-data.md), [managing tokens](docs/tokens.md),
  [servers and scopes](docs/servers.md) and [troubleshooting](docs/troubleshooting.md),
  with an index at `docs/README.md`. `getting-started.md` and `sign-in.md` are
  folded into the flow guides; `search.md` and `profiles.md` are renamed.
- The README links the SMART App Launch and FHIR R4 pages aiofhir follows, and
  says which part of the library each one backs.

## [0.2.0] - 2026-11-29

aiofhir is now a general SMART on FHIR client. Resource types come from the
server's CapabilityStatement instead of a built-in list, and the
resource-specific record helpers are gone.

### Added

- `aiofhir.capability`: `readable_types`, `patient_search_types` and
  `fetch_capability_statement` read a server's CapabilityStatement.
- `PatientRecord.searchable_types()`: the types `search_raw` accepts.
- `aiofhir.smart.ClientCredentialsToken`: a token provider for SMART Backend
  Services that requests a new token before expiry and after a 401.
- `AIOFHIR_LOG_LEVEL`: set it to see aiofhir's logs with no logging code. It
  changes only the `aiofhir` logger. Records go to the app's handlers when it
  has any; while it has none, aiofhir prints them to stderr, redacted.
- Docs: `docs/tokens.md` (managing tokens in an app: per-user storage, several
  processes, sign-out), `docs/search.md` (search recipes), and a complete
  script and error handling in `docs/getting-started.md`.
- Examples: `standalone_launch.py` (command-line sign-in), `saved_session.py`
  (resume and refresh saved tokens), `token_store.py` (per-user tokens in your
  own store, refreshed safely across processes) and `backend_services.py`
  (`client_credentials`), with `examples/README.md`.
- `examples/streamlit_app.py` (`just demo`): a Streamlit app that signs a
  patient in, searches each type the server supports, and tries to open
  another patient to show aiofhir and the server each refusing. Streamlit
  comes from a `demo` dependency group.

### Changed

- `PatientRecord.search_raw` accepts the types the server's CapabilityStatement
  lists with a `patient` search parameter, plus `Patient`, instead of a fixed
  list of ten. `PatientRecord` no longer takes `clock`.
- When `scopes_supported` lists no wildcard scope, the scope asks for each type
  the CapabilityStatement can read or search (and `scopes_supported` lists),
  instead of a fixed list of eleven. `scopes_from_capabilities` and
  `system_scopes_from_capabilities` take the types as `resources`.
- `SmartClient` reads `/metadata` at most once per client, and only when the
  server offers no wildcard scope. Each sign-in, refresh or token call uses one
  connection.
- A failed sign-in says why. `TokenError` names the token endpoint's status,
  `error` and `error_description` (redacted), and the token endpoint's refusals
  are logged at INFO, including the `invalid_grant` behind `AuthExpired`.
- The docs recommend public clients (PKCE, no secret) for sign-in, and keep
  client secrets for `client_credentials`.

### Removed

- The ten record helpers (`upcoming_appointments`, `active_medications`,
  `allergies`, `conditions`, `recent_labs`, `immunizations`, `vital_signs`,
  `past_visits`, `procedures`, `documents`), `Summary`, `Item`, `Citation`,
  `aiofhir.display`, the `Record` protocol and `RECORD_HELPERS`. Use
  `PatientRecord.search_raw`.
- `RemoteRecord` and the `aiofhir[server]` extra.
- `ServerProfile.resolve_medication`, `code_text` and
  `medication_reference_id`, which only the medication helper used.
- `aiofhir.smart.scopes.READ_RESOURCES`.
- `aiofhir.log.configure_logging` and `configure_cli_logging`: aiofhir no
  longer configures the root logger. Set `AIOFHIR_LOG_LEVEL`, and add
  `RedactingFilter` to your own handlers.

## [0.1.1] - 2026-11-27

A hardening release: fixes from the code reviews of 0.1.0. No API is removed.

### Security

- `next` links with percent-encoded dot segments (`%2e%2e`, `..%2f`) are no
  longer followed out of the FHIR base, so a server cannot steer paging, with the
  patient's token, to another path on the same host.
- `upcoming_appointments` checks the date window itself and drops appointments
  that start outside it, for servers that ignore the `date` filter.
- `FhirError` messages are redacted: server diagnostics often echo patient ids,
  identifiers or names. The raw OperationOutcome is kept on `FhirError.outcome`
  (it can hold PHI; do not log it).
- `RedactingFilter` also redacts tracebacks (`logger.exception`, `exc_info=True`)
  and `stack_info`, not only the message.
- Wider redaction in `scrub()`, `redact_text()`, `redact_url()` and
  `redact_params()`: `actor`, `performer`, `requester`, `participant`, `author`,
  `beneficiary`, `general-practitioner`, `asserter`, `recorder`, `_text` and
  `_content` values; person references under any key, URL-encoded or inside
  absolute URLs; `patient=...`-style values inside free text; `bearer` in any
  case and `Authorization: Basic` credentials; `client_secret`, `code_verifier`,
  `client_assertion` and `password` fields; token values in form bodies, query
  strings and Python dict reprs.

### Changed

- The development tools are a dependency group instead of a `dev` extra, so PyPI
  no longer lists `aiofhir[dev]`. Contributors run `uv sync --all-extras`
  (`just sync`).
- The SMART discovery cache is keyed by base URL and profile, and entries expire
  after an hour.
- `active_medications` reads referenced Medications concurrently. A failed read
  keeps the item, without a medication name, and adds a warning instead of
  failing the whole summary.
- The README security model and the getting-started logging section say what
  is redacted, how to add `RedactingFilter` to an application's own handlers,
  and that redaction is best effort.

### Fixed

- Entering an already-open `FhirClient` raises `RuntimeError` instead of leaking
  the first HTTP client.
- Discovery and token requests have a timeout (`SmartClient(timeout=10.0)`), and
  a transport failure at the token endpoint raises `TokenError`.
- Resources that a server returns twice across pages (offset paging over
  changing data) are dropped, with a warning. Offset paging can still skip a
  record that moves between pages.
- `FhirClient` retries reads and searches (GET and `POST [type]/_search`) after
  a dropped connection or a timeout, twice, with the same backoff and jitter as
  for 429/502/503/504. Each attempt reaches `on_request`.
- A response body that is not JSON (say, an HTML page from a proxy) raises
  `FhirError` from `read`, `vread`, `capabilities` and `search`, instead of a raw
  `JSONDecodeError`. In SMART discovery it counts as a failed path, so the next
  discovery path is tried and `DiscoveryError` is raised if none works.

## [0.1.0] - 2026-11-25

The first usable release. Haste Health is verified live; the Epic and Oracle
Health (Cerner) profiles are not yet verified against their sandboxes.

### Added

- SMART on FHIR sign-in: discovery with S256 PKCE, the authorization-code flow,
  `verify_state()` in constant time, and scopes derived from the server's SMART
  `capabilities` and `scopes_supported`.
- `RefreshingToken`: refreshes 60 seconds early under one lock, hands rotated
  tokens to `on_refresh`, and raises `AuthExpired` with a fixed reconnect message.
- EHR launch: `parse_ehr_launch()` and `SmartClient.for_ehr_launch()` with an
  issuer allowlist.
- `private_key_jwt` client authentication (RS384, ES384) in the `aiofhir[jwt]`
  extra, and the `client_credentials` grant for backend services.
- `FhirClient`: retries with backoff, one refresh on 401, a concurrency cap,
  paging that stays inside the FHIR base, `vread`, a cached `/metadata`, POST
  `_search` for long queries, and redacted request hooks.
- `PatientRecord` with ten helpers: upcoming appointments, active medications,
  allergies, conditions, recent labs, immunizations, vital signs, past visits,
  procedures and documents (titles and dates only). Each returns a cited
  `Summary`.
- `Record` protocol shared by `PatientRecord` and `RemoteRecord`.
- Server profiles for generic servers, Haste Health (offset paging, discovery
  fallback), Epic and Oracle Health (Cerner).
- Server-side token mode: `RemoteRecord` and the `aiofhir[server]` reference
  backend, with single-use sign-in state, a helper allowlist, and a
  Fernet-encrypted token store keyed by subject.
- Redacting log helpers: tokens, person references and patient-identifying
  search values are removed from log lines.

[Unreleased]: https://github.com/dmorand17/aiofhir/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/dmorand17/aiofhir/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/dmorand17/aiofhir/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/dmorand17/aiofhir/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/dmorand17/aiofhir/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/dmorand17/aiofhir/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/dmorand17/aiofhir/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/dmorand17/aiofhir/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/dmorand17/aiofhir/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/dmorand17/aiofhir/releases/tag/v0.1.0
