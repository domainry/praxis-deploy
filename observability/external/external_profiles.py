#!/usr/bin/env python3
"""Optional Dependencies & External Managed Profiles Renderer/Validator (P2-02).

Supports 3 explicit modes per optional dependency (redis, milvus, external_postgres, external_telemetry):
- blackbox_only: TCP/HTTP reachability ONLY; explicitly marks data completeness as unknown.
- metrics_scrape: Authenticated metrics scrape with TLS & credential rotation support.
- managed_external: Managed cloud/external backend with explicit capability declaration & auth checks.

Unused dependencies are NOT rendered (zero extraneous services).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VALID_MODES = frozenset({"disabled", "blackbox_only", "metrics_scrape", "managed_external"})


@dataclass
class ExternalDependencySpec:
    name: str
    mode: str
    endpoint: str = ""
    tls_enabled: bool = True
    ca_cert_file: str = ""
    credentials_file: str = ""
    egress_allowed: bool = True
    capabilities: list[str] = field(default_factory=list)


def render_and_validate(specs: list[ExternalDependencySpec]) -> tuple[list[dict[str, Any]], list[str]]:
    rendered: list[dict[str, Any]] = []
    errors: list[str] = []

    for spec in specs:
        if spec.mode not in VALID_MODES:
            errors.append(f"{spec.name}: invalid mode {spec.mode!r}")
            continue
        if spec.mode == "disabled":
            continue  # Never introduce unused services
        if not spec.endpoint:
            errors.append(f"{spec.name}: endpoint is required for mode {spec.mode}")
            continue
        if not spec.tls_enabled:
            errors.append(f"{spec.name}: TLS must be enabled for external dependency")
        if not spec.egress_allowed:
            errors.append(f"{spec.name}: network egress policy not enabled")
        if spec.mode in ("metrics_scrape", "managed_external") and not spec.credentials_file:
            errors.append(f"{spec.name}: credentials_file required for {spec.mode} (supports secret rotation)")

        rendered.append({
            "name": spec.name,
            "mode": spec.mode,
            "endpoint": spec.endpoint,
            "tls": {"enabled": spec.tls_enabled, "ca_cert_file": spec.ca_cert_file},
            "credentials_file": spec.credentials_file,
            "data_completeness_verifiable": spec.mode != "blackbox_only",
            "capabilities": list(spec.capabilities),
        })

    return rendered, errors
