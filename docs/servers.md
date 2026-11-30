# Servers and scopes

## Profiles

A `ServerProfile` holds one server's discovery, search and paging differences,
so calling code has no vendor branches. Switching servers is one argument:

```python
from aiofhir.profiles import CernerProfile, EpicProfile, HasteProfile, ServerProfile

smart = SmartClient(base, client_id, redirect_uri, profile=HasteProfile())
fhir = FhirClient(base, holder, profile=smart.profile)
```

Without `profile=`, aiofhir uses `ServerProfile()`, the generic behavior for
any R4 server (`GenericProfile` is the same class). Profiles never choose scopes.

### What each profile changes

| | Generic | Haste Health | Epic | Oracle Health (Cerner) |
| --- | --- | --- | --- | --- |
| Status | default | verified live | **unverified** | **unverified** |
| Discovery | `{base}/.well-known/smart-configuration` | also `/w/{tenant}/{project}/api/v1/.well-known/smart-configuration` | standard | standard |
| Search | as given | as given | drops `_sort` | adds a far `lt` bound to an Appointment search that has only `ge` |
| Paging | `next` links | `_offset`, default page 50 (Haste sends no `next` links) | `next` links | `next` links |

Epic and Oracle Health profiles reflect their published documentation and have
not been run against their sandboxes yet. Expect changes in a later release.

Haste notes, from the live run:

- Patient context goes only to a user with the `member` role whose `Membership`
  links to a Patient. For an `owner`, Haste silently drops `patient/*` scopes.
- A rule-engine access policy fails closed ("No policy has granted access") when
  a rule has both `combineBehavior` and a `condition`.

## Scopes

`scopes_from_capabilities(cfg, resources=...)` builds the authorize scope from the
server's SMART configuration, the same way for every server. `resources` is the
CapabilityStatement's readable types (`aiofhir.capability.readable_types`);
`SmartClient` fetches `/metadata` for them only when `scopes_supported` lists no
wildcard scope.

| Piece | Rule |
| --- | --- |
| Context | `patient` when `permission-patient` is present; `user` only when it is absent and `permission-user` is present |
| Permission | `.rs` when `permission-v2` is present and `scopes_supported` lists a `.rs` scope (or is absent); `.read` otherwise |
| Resources | `{context}/*{permission}` when `scopes_supported` is absent or lists a wildcard that includes read and search: v1 `.read` or `.*`, or a v2 string with `r` and `s` such as `.rs` or `.cruds`. Otherwise a per-resource scope for each type the CapabilityStatement can read or search, when `scopes_supported` lists one for it that includes read. aiofhir asks only for read, never for the broader permission |
| Launch | `launch/patient` when listed, or when `launch-standalone` is present in patient context; `launch` for an EHR launch |
| Identity | `openid` and `fhirUser` when `sso-openid-connect` is present and they are listed (or `scopes_supported` is absent) |
| Refresh | `offline_access` when `permission-offline` is present or it is listed; otherwise `online_access` when listed |

Pass `scope=` to `SmartClient` (or `client_credentials()`) only when your app
registration allows less than the server advertises. To ask for more on top of
the derived scope, pass `extra_scopes=[...]` to `SmartClient` (or
`SmartClient.for_ehr_launch`): each is added once, after the derived scopes,
for sign-in. Which extra scopes to ask for is your app's decision.

`await smart.requested_scope()` returns the exact scope sign-in will ask for,
without signing in; `examples/discover.py` (`just discover`) prints it.

A server with neither `permission-patient` nor `permission-user` raises
`DiscoveryError`. `client_credentials()` uses the same permission and resource
rules in the `system` context.

### Writing a profile

Subclass `ServerProfile` and override what differs:

- `discovery_paths(base)`: the SMART configuration URLs to try, in order.
- `adapt_search(resource, params)`: rewrite search parameters on the way out.
- `next_page(params, received)`: parameters for the next page when a response
  has no `next` link, or `None` to stop.

A profile never lists resource types; those come from the server's
CapabilityStatement. For example, a server that rejects `_sort` and serves its
SMART configuration from a second path:

```python
from collections.abc import Mapping, Sequence

from aiofhir.profiles import ServerProfile


class MyServerProfile(ServerProfile):
    def discovery_paths(self, base: str) -> list[str]:
        return [*super().discovery_paths(base), f"{base.rstrip('/')}/smart/configuration"]

    def adapt_search(
        self, resource: str, params: Mapping[str, Sequence[str]]
    ) -> dict[str, list[str]]:
        adapted = super().adapt_search(resource, params)
        adapted.pop("_sort", None)
        return adapted


smart = SmartClient(base, client_id, redirect_uri, profile=MyServerProfile())
fhir = FhirClient(base, holder, profile=smart.profile)
```

Discovery results are cached per base URL and profile class, so a new profile
class does not reuse another profile's cached configuration.
