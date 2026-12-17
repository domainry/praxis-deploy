# Praxis Human Management Write Route Matrix

This inventory is the release-set source of truth for browser-originated Human management mutations and write-like actions. The machine-readable companion is `management-write-route-matrix.psv`; `verify-management-write-routes.sh` validates it against the checked-out source repositories.

## Coverage

| Service | Covered write/action routes | Enforcement owner |
| --- | ---: | --- |
| `praxis-identity` | 45 | Praxis management policies, Domainry action aliases, and two browser assurance routes backed by the embedded Identity SDK |
| `praxis-control` | 17 | Praxis Protocol Go `managementhttp` registry |
| `praxis-llm-gateway` | 8 | Praxis Protocol Go `managementhttp` registry |
| `praxis-secret` | 10 | Praxis Protocol Go `managementhttp` registry; User-private and Tenant-owned scopes stay distinct |
| `praxis-llm-usage` | 3 | Praxis Protocol Go `managementhttp` registry |
| `praxis-llm-guard` | 9 | Praxis Protocol Rust/Axum management registry |
| `praxis-monitoring` | 4 | Praxis Protocol Go `managementhttp` registry |
| `praxis-node` | N/A | No Human management route; Node is a Control-managed infrastructure data plane |
| `praxis-relay` | N/A | No Human management route; Relay accepts purpose-bound ticket data-plane traffic only |

The total is 96 Human management mutation/action routes. The inventory includes `POST` simulations, impact previews, and the assurance challenge and verification endpoints.

## Identity two-layer ownership

Identity has two deliberate route forms:

1. Workload Key, Trusted Device, Resource Delegation, and administrator Member Security endpoints are Praxis-owned and register complete endpoint policies; only their write policies appear in this mutation inventory.
2. Member, Service Account, Role, SSO, Access Review, Organization Unit, and current-user Account Security endpoints expose a narrower `/api/identity-management/v1/*` browser contract. The alias validates the public path, query, body shape, content limits, and response projection, then rewrites to one exact in-process Domainry Identity route. `identitymodule.Mount` validates the framework adapter inventory and applies the source-owned Domainry Action authorization before dispatch. Principal Tenant, exact permission, data scope, idempotency/approval declarations, domain transaction checks, and audit remain owned by that Action; the alias does not invent a second authorization fact. Long-lived Service Account credential create/rotate/revoke routes are intentionally absent; Workload Key exchange is the only product service-authentication path.

This distinction is important: an alias row is not evidence of a second policy implementation, and a Domainry Action is not a reason to omit the public Praxis route from the release inventory.

## Gate semantics

The gate fails when:

- the source registries/alias target functions expose a different number of write/action routes than the frozen release inventory;
- a Service + Method + public route is duplicated;
- a row has missing ownership, scope, enforcement, source, or source anchor;
- a referenced source file or exact source anchor is absent;
- Node or Relay is represented as a fake Human route instead of the explicit N/A row.

The matrix is a structural Stage A gate. Stage B still executes the positive and negative request fixtures against the real handlers; this file does not substitute for authentication, cross-Tenant, Origin, CSRF, XSS, idempotency, version-conflict, or audit tests.

Directory synchronization uses a dedicated SCIM audience and provisioning grant. The SSO token endpoint checks setup permission and delegates lifecycle operations for this scope alone. The edge routes /scim/v2/* to Identity.
