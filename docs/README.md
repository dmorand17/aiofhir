# aiofhir guides

Start with the flow that matches how your app gets access to FHIR data.

| Your situation | Flow | Guide |
| --- | --- | --- |
| A patient or clinician signs in from your app or website | SMART standalone launch | [Standalone launch](standalone-launch.md) |
| An EHR opens your app from inside a patient's chart | SMART EHR launch | [EHR launch](ehr-launch.md) |
| Your server needs data with no user present (jobs, sync, exports) | SMART Backend Services | [Backend services](backend-services.md) |

Each flow ends with a token in a `FhirClient`. Then:

- [Reading data](reading-data.md): patient-scoped search, reads, references,
  paging, creating a resource, and errors from the server.
- [Managing tokens](tokens.md): keeping users signed in across requests,
  restarts and several workers.

Reference:

- [Servers and scopes](servers.md): profiles for Epic, Oracle Health (Cerner)
  and Haste Health, and how aiofhir picks the scope to ask for.
- [Troubleshooting](troubleshooting.md): what each error means, and how to see
  aiofhir's logs.

Runnable versions of every flow are in [`examples/`](../examples).
