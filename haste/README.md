# Haste Health tooling

Scripts that set up a Haste Health project with a test patient, Walter White,
and check aiofhir against it. Nothing here ships in the `aiofhir` package. Run
them from the repo root.

The whole run, once you have done the one-time setup (steps 1 to 4):

```bash
just haste::seed                                       # step 4
just haste::check-policy                               # step 5
rm -f haste/.tokens.json && SAVE_TOKENS=1 just haste::smoke   # step 6: sign in as Walter
AIOFHIR_LIVE=1 just test tests/live             # step 7
```

| Path | Purpose |
|---|---|
| `seed.py`, `seeding.py` | `just haste::seed`: the provider bundles, the smoke client, and Walter's bundle |
| `check_policy.py`, `policy_check.py` | `just haste::check-policy`: Walter's access policy and the admin seed client |
| `smoke.py`, `login.py` | `just haste::smoke`: browser sign-in as Walter, a search of each type, one forced refresh |
| `post_bundle.py` | `just haste::post-bundle PATH`: posts a bundle file as it is and checks every entry succeeded |
| `policy_model.py` | Offline model of Haste's rule engine, used by `tests/haste/test_policy.py` |
| `bundles/` | Bundles you post: the admin seed client, Walter White, Jesse Pinkman, `client-app`, and an old cleanup batch |
| `synthea-data/` | Practitioner and hospital bundles the seed loads (`SYNTHEA_DIR`) |

Unit tests are in `tests/haste/`; the opt-in live tests are in `tests/live/`.

## Set up, once

Each step needs the one before it.

### 1. Configure `.env`

The scripts read the repo-root `.env` only. Start one from the example and set
`FHIR_BASE` to your Haste project's FHIR base,
`https://api.haste.health/w/<tenant>/<project>/api/v1/fhir`:

```bash
cp .env.example .env
```

Steps 2 and 3 add `SEED_CLIENT_SECRET` and `SEED_USER_ID`. `.env` is gitignored;
the scripts write it with mode 600.

### 2. Create the admin seed client

The seed cannot create the client it signs in with, so you post
`bundles/create-seed-client.json` yourself. It registers `aiofhir-seed` for
`client_credentials` only, with the scope `system/*.cruds`:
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
   HASTE_TOKEN=<admin token> just haste::post-bundle haste/bundles/create-seed-client.local.json
   ```

   Or with curl (see *Posting a bundle* to check the response):

   ```bash
   source .env                                   # FHIR_BASE
   curl -sS -X POST "$FHIR_BASE" \
     -H "Authorization: Bearer <admin token>" \
     -H "Content-Type: application/fhir+json" \
     --data-binary @haste/bundles/create-seed-client.local.json
   ```

4. Delete the copy: `rm haste/bundles/create-seed-client.local.json`.

From then on `just haste::seed`, `just haste::check-policy` and `just haste::post-bundle` get their
admin token from this client (`SCOPE` overrides the requested scope).

### 3. Create Walter White's User

Walter needs a Haste login of his own: a `User` with an email address and a
password. The seed never creates Users; it links an existing one to him.

1. In the Haste admin console, invite a **new** User with the **`member`** role,
   at an email address you can read (for example a `+walter` alias of your own).
   - Use **`member`**: Haste puts the patient in the sign-in token, and grants
     `patient/*` scopes, only for `member` Users. For an `owner` or `admin` it
     drops them without an error, and the token comes back without a patient.
   - Use a **new** User: Haste allows one Membership per User in a project, so
     a User that is already linked to someone (your admin login, say) cannot be
     linked to Walter. The seed then fails with "already has a membership in this
     project".
2. Open the invitation email, verify the address, and set the password. Haste
   does not let an invited User sign in before that.
3. Copy the new User's id from the admin console into `.env`:

   ```bash
   SEED_USER_ID=<Walter's User id>
   ```

Sign in with this email and password whenever a script asks you to sign in as
Walter. Keep the password out of the repo; nothing here stores it.

### 4. Run the seed

```bash
just haste::seed
```

`haste/seed.py` gets an admin token, then:

1. posts the Synthea practitioner and hospital bundles from `synthea-data/`;
2. creates the public `aiofhir-smoke` client (or makes an existing one public);
3. posts `bundles/jesse-pinkman.json`, the other patient (see *The other
   patient: Jesse Pinkman*);
4. posts `bundles/walter-white.json` with `SEED_USER_ID` in place of
   `REPLACE_WITH_USER_ID`, so his Membership links that User to him.

The admin token is `HASTE_TOKEN` when set, otherwise a `client_credentials`
token for the seed client from step 2: no browser, no user. It stays in memory
unless `SAVE_HASTE_TOKEN=1`. Every write is a PUT by a fixed id or uses
`ifNoneExist`, so running the seed again is safe, for example after adding data
to Walter's bundle.

## Check it works

Run these after every seed, in order.

### 5. Check Walter's access policy

```bash
just haste::check-policy             # no patient sign-in, nothing written
```

`just haste::check-policy` needs `FHIR_BASE`, `SEED_USER_ID` (Walter's User) and an
admin token (`HASTE_TOKEN`, or the seed client's `SEED_CLIENT_SECRET`). It

1. asks the token endpoint for an `aiofhir-seed` token without a secret, which
   must fail with `invalid_client`;
2. runs about 100 requests through `AccessPolicyV2/walter-white-read/$evaluate-policy`
   as Walter's User: a read of every resource in his bundle, his own searches,
   and the requests he must not get, including a read of every record of
   Jesse Pinkman's. Haste only evaluates them, so the write
   cases are safe.

Step 7 sends the read cases for real with Walter's own token: a denied case
must come back 401/403, or hold nothing but his own data.

Access tokens carry the policy *version* they were issued with. After a seed
changes the policy, sign in again (step 6) before testing with a token.

### 6. Sign in as Walter: the smoke test

`haste/smoke.py` (`just haste::smoke`) signs in with the public `aiofhir-smoke` client
the seed created (`SMOKE_CLIENT_ID`, no secret), not the admin seed client. The
seed makes an `aiofhir-smoke` left over from older runs public, too.
Sign in **as Walter**, with his User's email and password, in a fresh browser
profile (below): an admin session has no patient, and the token comes back
without one. `SAVE_TOKENS=1` keeps the token in `haste/.tokens.json` for the live
tests. `SMOKE_NO_BROWSER=1` prints the URL instead of opening it.

```bash
rm -f haste/.tokens.json
BROWSER="open -na 'Google Chrome' --args --user-data-dir=$(mktemp -d) %s" SAVE_TOKENS=1 just haste::smoke
```

It prints a count for each type Walter may search (his chart types) and
`denied (403)` for the rest, then forces one token refresh.

#### Use a fresh browser profile

The scripts open your default browser through Python's `webbrowser`. If that
browser already has a Haste session, Haste reuses it without asking: the
callback arrives in under a second and you never see a sign-in page. If that
session is your admin login, the patient token comes back without a patient,
or as you.

**Incognito is not enough.** All Chrome incognito windows share one session
until every one of them is closed. Use a throwaway profile instead, which
`$(mktemp -d)` creates fresh for each command:

```bash
BROWSER="open -na 'Google Chrome' --args --user-data-dir=$(mktemp -d) %s" SAVE_TOKENS=1 just haste::smoke
```

### 7. Run the live tests

The live tests use the token step 6 saved in `haste/.tokens.json` (gitignored,
mode 600, rewritten after each refresh so a rotated refresh token is kept):

```bash
AIOFHIR_LIVE=1 just test tests/live
```

The live tests check that:

- the token response names a patient;
- every patient-searchable type returns only Walter's resources, and his chart
  types are not denied;
- paging with `_count=1` follows `next` links and stops;
- Walter's token reaches only his own data on every read case of the policy
  check (`tests/live/test_haste_policy.py`), and the policy check itself passes.

Delete `haste/.tokens.json` when you are done.

## Connect your app: `client-app`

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
just haste::post-bundle haste/bundles/create-client-app.json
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
it. See [Managing tokens](../docs/tokens.md).

To try the client before your app exists, run the command-line example on the
same redirect URI (nothing else may be listening on port 8000):

```bash
source .env                                     # FHIR_BASE
FHIR_BASE="$FHIR_BASE" CLIENT_ID=client-app REDIRECT_URI=http://localhost:8000/callback \
  uv run python examples/standalone_launch.py
```

Sign in as Walter's User (step 3). His read policy is assigned to his
Membership, so it applies to tokens from this client too.

## Reference

### Clients and secrets

Only a `client_credentials` client has a secret. Every client a person signs in
through is public and relies on PKCE.

| Client | Grant | Secret | Used by |
|---|---|---|---|
| `aiofhir-seed` | `client_credentials`, `system/*.cruds` | yes, in `.env` as `SEED_CLIENT_SECRET` | `just haste::seed`, `just haste::seed-cleanup`, `just haste::check-policy` |
| `aiofhir-smoke` | `authorization_code`, `refresh_token` | no | `just haste::smoke`, `just demo`, the live tests |
| `client-app` | `authorization_code`, `refresh_token` | no | your app (see *Connect your app*) |

### Which account each command uses

| Command | Sign in as |
|---|---|
| `just haste::seed`, `just haste::seed-cleanup`, `just haste::check-policy` | Nobody: the seed client's `client_credentials` token |
| `just haste::smoke`, `just demo`, `client-app` | Walter White's User (`SEED_USER_ID`) |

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

Steps 3 and 4 set him up. To post his bundle by hand instead of with the
seed, fill in a `walter-white.local.json` copy (see *Posting a bundle*). Then
sign in with his User's email and password through any client: `client-app`
(your app, or `examples/standalone_launch.py`; see *Connect your app*), the Streamlit demo, or
`just haste::smoke`. The token's patient is `walter-white`.

To add data, add entries to the bundle and run `just haste::seed` again. A resource
type outside his policy is denied to him until the policy lists it.

### The other patient: Jesse Pinkman

`bundles/jesse-pinkman.json` is a second, fictional patient, Jesse Pinkman, with
a chart of his own: medication requests (a referenced `Medication`, a contained
one, a completed course), appointments, conditions (one resolved), an allergy,
labs, vitals, an immunization, encounters, a procedure and a visit note. Every
entry is a PUT by a fixed id, and `just haste::seed` posts it on every run.

He is data only: no User, no Membership, no access policy, so nobody signs in as
him. He is the record Walter must not reach. `just haste::check-policy` asks Haste
whether Walter may read each of Jesse's records (it must say no), and the live
tests check that Walter's searches return none of Jesse's data. His
`Medication` is the exception: medications are shared reference data, and
Walter's policy lets him read any of them.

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
`just haste::check-policy` verifies it against the server (step 5).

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

`just haste::check-policy` marks the searches it cannot confine as `GAP`.

### Posting a bundle

The files in `bundles/` are posted by hand, the way step 2 posts the seed
client. If a bundle has a
`REPLACE_WITH_...` placeholder, fill it in a `*.local.json` copy first and post
the copy.

With the helper. It uses `HASTE_TOKEN` when set, otherwise the seed client's
token, refuses a file that still has a placeholder, and fails unless every
entry succeeded:

```bash
just haste::post-bundle haste/bundles/<file>.json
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

### Errors

| Symptom | Cause | Fix |
|---|---|---|
| `Haste rejected the admin token (401)` | `HASTE_TOKEN` in `.env` has expired | Delete the `HASTE_TOKEN` line and run again |
| `Token request failed (401): invalid_client` | `SEED_CLIENT_SECRET` does not match `aiofhir-seed` | Repeat step 2 with a new secret |
| `bundle post failed (409): User '…' already has a membership in this project` | `SEED_USER_ID` is a User already linked to someone else (often an old seed patient), or a value exported in your shell overrides `.env` | Set `SEED_USER_ID` to Walter's own User (step 3); `unset SEED_USER_ID` if your shell exports it |
| `just haste::smoke` says every search is denied | Signed in as a User without Walter's Membership, or the seed has not run | Run `just haste::seed`, then sign in as Walter's User in a fresh browser profile |
| `bundle post failed (403)` | `HASTE_TOKEN` belongs to the wrong account (usually the patient), or the seed client's token cannot write that resource | Delete `HASTE_TOKEN` and run again; check the client's scope |

### Whose token is in `.env`?

This prints the token's claims, not the token itself (run from the repo root):

```bash
uv run python -c "import base64,json,os;from dotenv import dotenv_values as d;t=d('.env')['HASTE_TOKEN'].split('.')[1];c=json.loads(base64.urlsafe_b64decode(t+'=='));print({k.rsplit('/',1)[-1]:c.get(k) for k in ('sub','fhirUser','scope','https://haste.health/user_role','https://haste.health/patient')})"
```

If `fhirUser` is `Patient/...`, or `patient` is set, it came from a patient
session: remove it, and the seed gets a new admin token from its client.

### Cleaning up

- Delete `haste/.tokens.json` when you are done with the live tests, and
  `HASTE_TOKEN` from `.env` if you saved one.
- `just haste::seed-cleanup` deletes the admin seed client
  (`ClientApplication/aiofhir-seed`); then delete `SEED_CLIENT_SECRET` from
  `.env`. Its full-access policy and assignment stay behind, unused. To seed
  again, repeat step 2 with a new secret.
- To remove `client-app`, delete `ClientApplication/client-app` with an admin
  token.
