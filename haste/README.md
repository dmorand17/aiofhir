# Haste Health tooling

Scripts that seed a Haste Health project and sign in to it for the Phase 3 smoke
test. Nothing here ships in the `aiofhir` package. Run them from the repo root
with `just seed` and `just smoke`, or `uv run python -m haste.seed` and
`uv run python -m haste.smoke`.

| Path | Purpose |
|---|---|
| `seed.py`, `seeding.py` | Seed entry point and the idempotent seed resources |
| `smoke.py`, `login.py` | Browser sign-in, a search of each supported type, one forced refresh |
| `check_policy.py`, `policy_check.py` | Live check of the patient access policy and the admin seed client |
| `policy_model.py` | Offline model of Haste's rule engine, used by `tests/haste/test_policy.py` |
| `bundles/` | Bundles you post yourself (see *Posting a bundle*): the admin seed client, `client-app`, the Walter White patient, and a seed cleanup |
| `post_bundle.py` | `just post-bundle PATH`: posts a bundle file as it is and checks every entry succeeded |
| `synthea-data/` | Practitioner and hospital bundles the seed loads (`SYNTHEA_DIR`) |

The scripts read the repo-root `.env`; copy [`.env.example`](../.env.example) to
start one (`cp .env.example .env`). The seed writes new values there too. A
leftover `haste/.env` is ignored, with a warning.

Unit tests are in `tests/haste/`. The opt-in live check is `tests/live/test_haste.py`.

## Seeding

`haste/seed.py` (`just seed`) loads the Synthea provider bundles from
`synthea-data/`, makes the public `aiofhir-smoke` client, and posts the test
patient, Walter White (`bundles/walter-white.json`), linked to his Haste User:

```bash
SEED_USER_ID=<Walter's User id> just seed
```

It needs an admin access token. When `HASTE_TOKEN` is unset, it asks the token
endpoint for one with the `client_credentials` grant: no browser, no user. The
token stays in memory unless `SAVE_HASTE_TOKEN=1`. Every write is a PUT by a
fixed id or uses `ifNoneExist`, so running it again is safe.

### Clients and secrets

Only a `client_credentials` client has a secret. Every client a person signs in
through is public and relies on PKCE.

| Client | Grant | Secret | Used by |
|---|---|---|---|
| `aiofhir-seed` | `client_credentials`, `system/*.cruds` | yes, in `.env` as `SEED_CLIENT_SECRET` | `just seed`, `just seed-cleanup`, `just check-policy` |
| `aiofhir-smoke` | `authorization_code`, `refresh_token` | no | `just smoke`, `just demo`, the live tests |
| `client-app` | `authorization_code`, `refresh_token` | no | your app (see below) |

### Create the admin seed client

Do this once, before `just seed`. The seed cannot create the client it signs in
with, so you post `bundles/create-seed-client.json` yourself. It registers
`aiofhir-seed` for `client_credentials` only, with the scope `system/*.cruds`:
nobody can sign in to it in a browser. Haste treats a client as a `member`, and
access policies apply to every member, so the bundle also assigns the client a
`full-access` policy (`AccessPolicyV2/aiofhir-seed-full-access`). Without it,
every request but `/metadata` is denied with "No policy has granted access".

1. Make a secret and save it to `.env` first, so it cannot be lost:

   ```bash
   secret=$(openssl rand -hex 32)
   printf 'SEED_CLIENT_SECRET=%s\n' "$secret" >> .env
   ```

2. Copy the bundle and put the secret in the copy. Copies named `*.local.json`
   are gitignored, so the secret is never committed:

   ```bash
   sed "s/REPLACE_WITH_A_NEW_SECRET/$secret/" haste/bundles/create-seed-client.json \
     > haste/bundles/create-seed-client.local.json
   ```

3. Post the copy. This first post needs an admin token that can write
   `ClientApplication`, for example one copied from the Haste admin console:

   ```bash
   HASTE_TOKEN=<admin token> just post-bundle haste/bundles/create-seed-client.local.json
   ```

   Or with curl (see *Posting a bundle* below to check the response):

   ```bash
   source .env                                   # FHIR_BASE
   curl -sS -X POST "$FHIR_BASE" \
     -H "Authorization: Bearer <admin token>" \
     -H "Content-Type: application/fhir+json" \
     --data-binary @haste/bundles/create-seed-client.local.json
   ```

4. Delete the copy: `rm haste/bundles/create-seed-client.local.json`.

From then on `just seed`, `just check-policy` and `just post-bundle` get their
admin token from this client (`SCOPE` overrides the requested scope).

To remove the client, run `just seed-cleanup` (it deletes
`ClientApplication/aiofhir-seed`), then delete `SEED_CLIENT_SECRET` from `.env`. To
seed again later, repeat the steps above with a new secret.

### Posting a bundle

The other files in `bundles/` are posted the same way. If a bundle has a
`REPLACE_WITH_...` placeholder, fill it in a `*.local.json` copy first and post
the copy.

With the helper. It uses `HASTE_TOKEN` when set, otherwise the seed client's
token, refuses a file that still has a placeholder, and fails unless every
entry succeeded:

```bash
just post-bundle haste/bundles/<file>.json
```

Or with curl, which needs an admin token in `HASTE_TOKEN`. Check the response
yourself: it is a `transaction-response` (or `batch-response`) Bundle, and every
`entry.response.status` should be `200 OK` or `201 Created`.

```bash
source .env                                     # FHIR_BASE and HASTE_TOKEN
curl -sS -X POST "$FHIR_BASE" \
  -H "Authorization: Bearer $HASTE_TOKEN" \
  -H "Content-Type: application/fhir+json" \
  --data-binary @haste/bundles/<file>.json
```

### A client for your app: `client-app`

Your own application (for example the backend of a voice or chat app) gets its
own client, `client-app`, instead of reusing `aiofhir-smoke`. It is a public
client: it has no secret, and PKCE (which aiofhir always uses) protects the
code exchange. `bundles/create-client-app.json` registers it with:

- the redirect URI `http://localhost:8000/callback`: the callback route of your
  app's backend. Edit the bundle to add your deployed URL;
- the `authorization_code` and `refresh_token` grants;
- the scope `patient/*.rs launch/patient openid fhirUser offline_access`.

It has no placeholders, so post it as it is (see *Posting a bundle*):

```bash
just post-bundle haste/bundles/create-client-app.json
```

Then give your app these settings:

| Setting | Value |
| --- | --- |
| FHIR base | `$FHIR_BASE` |
| Client id | `client-app` |
| Client secret | none: leave `client_secret` unset |
| Redirect URI | `http://localhost:8000/callback` |

Your app's backend runs the sign-in (`SmartClient.authorization_request()` and
`exchange_code()`) and saves each patient's `TokenSet`; aiofhir does not store
it. See [where tokens live](../docs/getting-started.md#where-tokens-live).

To try the client before your app exists, run the command-line example on the
same redirect URI (nothing else may be listening on port 8000):

```bash
source .env                                     # FHIR_BASE
FHIR_BASE="$FHIR_BASE" CLIENT_ID=client-app REDIRECT_URI=http://localhost:8000/callback \
  uv run python examples/standalone_launch.py
```

Sign in as Walter's User (below). His read policy is assigned to his
Membership, so it applies to tokens from this client too. To remove the client,
delete `ClientApplication/client-app` with an admin token.

### The test patient: Walter White

`bundles/walter-white.json` is the one test patient, a fictional Walter White.
It is one transaction, so it applies completely or not at all, and every entry
is a PUT by a fixed id:

- `Patient/walter-white`;
- his chart: medication requests in every shape (inline, contained, a referenced
  `Medication`; active, stopped and completed), appointments (booked, pending,
  cancelled, missed and past), conditions (one resolved), an allergy, labs,
  vitals, immunizations, encounters, procedures and a visit note. The dates are
  fixed, so the "upcoming" appointments eventually lie in the past;
- the read policy `AccessPolicyV2/walter-white-read`, the
  `Membership/walter-white-membership` that links his Haste User to him, and the
  assignment of the policy to that Membership. The Membership is what puts his
  patient id in his sign-in token.

To set him up:

1. In the Haste admin console, invite a **new** User for Walter with the
   **`member`** role, and accept the email. Do not reuse a User that already has
   a Membership in the project. Haste issues `patient/*` scopes and the patient
   launch context only to `member` users; for an `owner` it drops them silently.
2. Set `SEED_USER_ID` to that User's id (in `.env`), and run `just seed`. It puts
   the id in place of `REPLACE_WITH_USER_ID` and posts the bundle. To post it
   by hand instead, fill in a `walter-white.local.json` copy (see *Posting a
   bundle*).
3. Sign in as that User through any client: `client-app` (your app, or
   `examples/standalone_launch.py` as above), the Streamlit demo, or
   `just smoke`. The token's patient is `walter-white`.

To add data, add entries to the bundle and run `just seed` again. A resource
type outside his policy is denied to him until the policy lists it.

### Walter's access policy

Haste evaluates the policy on every request Walter makes, whatever the token's
SMART scope, so it does not rely on the client asking for `patient/` scopes. It
grants:

- `GET metadata`;
- `GET Patient/walter-white`;
- reads by id of his chart types (`Observation`, `Condition`,
  `MedicationRequest`, `Encounter`, `Procedure`, `DocumentReference`,
  `AllergyIntolerance`, `Immunization`, `Appointment`) whose stored `subject`,
  `patient` or `participant.actor` is `Patient/walter-white`;
- `GET Medication/{id}` (reference data a MedicationRequest points to);
- type searches of `Patient` and those chart types, whatever the parameters.

Everything else is denied: other patients' reads, every other type, every
`_history`, compartment URLs, operations, batch and transaction, and all writes.
`just check-policy` verifies it against the server (below).

**Searches cannot be pinned to Walter.** Haste's policy engine cannot see search
parameters: `%request.parameters` is always empty in a policy expression
(HasteHealth `fhir-client/src/url.rs`, `ParsedParameters::flatten`). A
compartment URL and `$everything` don't expose the patient id either. So the
policy can allow a search *type* or deny it, nothing finer, and only the token
confines a search:

- a `patient/` token (`aiofhir-smoke`, `client-app`) is safe. Haste filters every
  search to his compartment;
- a `user/` or `system/` token he obtains is not. One way to get one is signing
  in to Haste's built-in `admin-app` client. With such a token, he could search
  other patients' records of those types. Reads by id stay pinned.

`just check-policy` marks the searches it cannot confine as `GAP`.

## Smoke test

`haste/smoke.py` (`just smoke`) signs in with the public `aiofhir-smoke` client
the seed created (`SMOKE_CLIENT_ID`, no secret), not the admin seed client. The
seed makes an `aiofhir-smoke` left over from older runs public, too.
Sign in **as the patient user** in a private window; an admin session has no
patient and the token comes back without one. `SMOKE_NO_BROWSER=1` prints the
URL instead of opening it.

```bash
just smoke
```

## Live tests

`tests/live/test_haste.py` needs a token that is bound to Walter.
`SAVE_TOKENS=1 just smoke` writes that `TokenSet` to `haste/.tokens.json`. The
file is gitignored and mode 600, and it is rewritten after each refresh so the
rotated refresh token is kept. Then run:

```bash
AIOFHIR_LIVE=1 just test tests/live
```

The live tests check that:

- the token response names a patient;
- every patient-searchable type returns only Walter's resources, and his chart
  types are not denied;
- paging with `_count=1` follows `next` links and stops.

Delete `haste/.tokens.json` when you are done.

## Checking Walter's access policy

```bash
just check-policy             # no patient sign-in, nothing written
```

`just check-policy` needs `FHIR_BASE`, `SEED_USER_ID` (Walter's User) and an
admin token (`HASTE_TOKEN`, or the seed client's `SEED_CLIENT_SECRET`). It

1. asks the token endpoint for an `aiofhir-seed` token without a secret, which
   must fail with `invalid_client`;
2. runs about 80 requests through `AccessPolicyV2/walter-white-read/$evaluate-policy`
   as Walter's User: a read of every resource in his bundle, his own searches,
   and the requests he must not get. Haste only evaluates them, so the write
   cases are safe.

To send the read cases for real with Walter's own token, run
`SAVE_TOKENS=1 just smoke` as Walter, then
`AIOFHIR_LIVE=1 just test tests/live/test_haste_policy.py`. A denied case must
come back 401/403, or hold nothing but Walter's own data.

Access tokens carry the policy *version* they were issued with. After a seed
changes the policy, sign in again (delete `haste/.tokens.json` and rerun
`SAVE_TOKENS=1 just smoke`) before testing.

## Signing in and troubleshooting

### Which account

| Command | Sign in as |
|---|---|
| `just seed`, `just seed-cleanup`, `just check-policy` | Nobody: the seed client's `client_credentials` token |
| `just smoke`, `just demo`, `client-app` | Walter White's User (`SEED_USER_ID`) |

### Use a fresh browser profile for the patient

The scripts open your default browser through Python's `webbrowser`. If that
browser already has a Haste session, Haste reuses it without asking: the
callback arrives in under a second and you never see a sign-in page. If that
session is your admin login, the patient token comes back without a patient,
or as you.

**Incognito is not enough.** All Chrome incognito windows share one session
until every one of them is closed. Use a throwaway profile instead, which
`$(mktemp -d)` creates fresh for each command:

```bash
BROWSER="open -na 'Google Chrome' --args --user-data-dir=$(mktemp -d) %s" SAVE_TOKENS=1 just smoke
```

### Whose token is in `.env`?

This prints the token's claims, not the token itself (run from the repo root):

```bash
uv run python -c "import base64,json,os;from dotenv import dotenv_values as d;t=d('.env')['HASTE_TOKEN'].split('.')[1];c=json.loads(base64.urlsafe_b64decode(t+'=='));print({k.rsplit('/',1)[-1]:c.get(k) for k in ('sub','fhirUser','scope','https://haste.health/user_role','https://haste.health/patient')})"
```

If `fhirUser` is `Patient/...`, or `patient` is set, it came from a patient
session: remove it, and the seed gets a new admin token from its client.

### Errors

| Symptom | Cause | Fix |
|---|---|---|
| `Haste rejected the admin token (401)` | `HASTE_TOKEN` in `.env` has expired | Delete the `HASTE_TOKEN` line and run again |
| `Token request failed (401): invalid_client` | `SEED_CLIENT_SECRET` does not match `aiofhir-seed` | Post `create-seed-client.json` again with a new secret |
| `just smoke` says every search is denied | Signed in as a User without Walter's Membership, or the seed has not run | Run `just seed`, then sign in as Walter's User in a fresh browser profile |
| `bundle post failed (403)` | `HASTE_TOKEN` belongs to the wrong account (usually the patient), or the seed client's token cannot write that resource | Delete `HASTE_TOKEN` and run again; check the client's scope |
| `haste/.env is ignored` warning | Leftover from older versions | Move its values to the repo-root `.env`, then delete it |

Delete `HASTE_TOKEN` from `.env` when you are done seeding.

### A full live run, in order

```bash
just seed                                      # needs SEED_USER_ID (Walter's User)
just check-policy
rm -f haste/.tokens.json && SAVE_TOKENS=1 just smoke   # sign in as Walter
AIOFHIR_LIVE=1 just test tests/live
rm -f haste/.tokens.json                       # then remove HASTE_TOKEN from .env
```
