#!/usr/bin/env python3
"""P2-03 Enterprise HA & Delivery Gate Validator."""

from __future__ import annotations

import pathlib
import re
import sys
import yaml

DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


def validate_ha_values(path: pathlib.Path) -> list[str]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    ha = doc.get("observabilityHA") or {}
    errors: list[str] = []

    if not ha.get("enabled"):
        errors.append("observabilityHA.enabled must be true")
    if not ha.get("rpoSeconds") or not ha.get("rtoSeconds"):
        errors.append("observabilityHA must declare rpoSeconds and rtoSeconds")
    if not ha.get("multiTenantIsolation"):
        errors.append("observabilityHA.multiTenantIsolation must be true")
    netpol = ha.get("networkPolicies") or {}
    if not (netpol.get("enabled") and netpol.get("restrictScrapeEgress") and netpol.get("restrictQueryIngress") and netpol.get("restrictNotificationEgress")):
        errors.append("observabilityHA.networkPolicies must restrict scrape, query, and notification")

    prom = ha.get("prometheus") or {}
    if int(prom.get("replicas") or 0) < 2:
        errors.append("prometheus.replicas must be >= 2 for HA")
    if not DIGEST_RE.search(str(prom.get("image") or "")):
        errors.append("prometheus.image must be pinned by @sha256 digest")
    if not ((prom.get("tls") or {}).get("enabled")):
        errors.append("prometheus.tls.enabled must be true")

    am = ha.get("alertmanager") or {}
    if int(am.get("replicas") or 0) < 3 or not am.get("clusterEnabled"):
        errors.append("alertmanager must run >= 3 replicas with clusterEnabled: true")
    if not DIGEST_RE.search(str(am.get("image") or "")):
        errors.append("alertmanager.image must be pinned by @sha256 digest")
    if not am.get("configSecret"):
        errors.append("alertmanager.configSecret is required")

    graf = ha.get("grafana") or {}
    if int(graf.get("replicas") or 0) < 2 or not graf.get("sharedDatabaseSecret"):
        errors.append("grafana must run >= 2 replicas with sharedDatabaseSecret")
    if not graf.get("disableLocalSingleTenantViewer"):
        errors.append("grafana must disable local single-tenant viewer in HA mode")
    if not DIGEST_RE.search(str(graf.get("image") or "")):
        errors.append("grafana.image must be pinned by @sha256 digest")

    for comp in ("loki", "tempo"):
        c = ha.get(comp) or {}
        if int(c.get("replicas") or 0) < 2 or not c.get("objectStorageSecret") or not c.get("retentionPeriod"):
            errors.append(f"{comp} must run >= 2 replicas with objectStorageSecret and retentionPeriod")
    loki_cfg = ha.get("loki") or {}
    if not loki_cfg.get("authEnabled"):
        errors.append("loki.authEnabled must be true for native X-Scope-OrgID multi-tenancy")
    if loki_cfg.get("partitionPeriod") != "24h":
        errors.append("loki.partitionPeriod must be '24h' (daily partitioning)")
    default_days = int(loki_cfg.get("defaultRetentionDays") or 0)
    max_days = int(loki_cfg.get("maxRetentionDays") or 0)
    if default_days < 1 or default_days > 15 or max_days < 1 or max_days > 15 or default_days > max_days:
        errors.append("loki retention days must be configurable within 1..15d (default 15d, max 15d)")
    if not (ha.get("tempo") or {}).get("multitenancyEnabled"):
        errors.append("tempo.multitenancyEnabled must be true for native X-Scope-OrgID multi-tenancy")

    wd = ha.get("watchdog") or {}
    if not wd.get("enabled") or int(wd.get("replicas") or 0) < 2:
        errors.append("watchdog must be enabled with >= 2 replicas in HA mode")
    if not DIGEST_RE.search(str(wd.get("image") or "")):
        errors.append("watchdog.image must be pinned by @sha256 digest")
    if not wd.get("webhookSecret") or not wd.get("externalDeadMansSwitchSecret"):
        errors.append("watchdog requires webhookSecret and externalDeadMansSwitchSecret")

    return errors


if __name__ == "__main__":
    p = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "helm/praxis-code/values-ha.yaml")
    errs = validate_ha_values(p)
    if errs:
        for e in errs:
            print(f"FAIL: {e}", file=sys.stderr)
        raise SystemExit(1)
    print(f"OK: {p} passed all P2-03 HA delivery gates")
