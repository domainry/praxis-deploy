#!/usr/bin/env bash
# Praxis K8s HA Pre-Production Prerequisite Bootstrap (Namespaces, Secrets, PG 3-DB Partitioning)
# Usage:
#   DRY_RUN=true bash deploy/k8s/bootstrap-k8s-prereqs.sh
set -euo pipefail

DRY_RUN="${DRY_RUN:-false}"
PRAXIS_NS="${PRAXIS_NS:-praxis-system}"
OBS_NS="${OBS_NS:-praxis-monitoring}"
WATCHDOG_NS="${WATCHDOG_NS:-praxis-observability-watchdog}"

run_cmd() {
  if [ "$DRY_RUN" = "true" ]; then
    echo "[DRY-RUN] $*"
  else
    "$@"
  fi
}

echo "==> 1. Ensuring isolated Kubernetes Namespaces"
for ns in "$PRAXIS_NS" "$OBS_NS" "$WATCHDOG_NS"; do
  run_cmd kubectl create namespace "$ns" --dry-run=client -o yaml | ( [ "$DRY_RUN" = "true" ] && cat >/dev/null || kubectl apply -f - )
done

echo "==> 2. Verifying required Secret references (never hardcode plaintext credentials)"
REQUIRED_SECRETS=(
  "${PRAXIS_NS}:praxis-pg-core-dsn"
  "${PRAXIS_NS}:praxis-pg-ledger-audit-dsn"
  "${PRAXIS_NS}:praxis-pgbouncer-auth"
  "${PRAXIS_NS}:praxis-redis-ha-auth"
  "${OBS_NS}:praxis-pg-observability-dsn"
  "${OBS_NS}:praxis-grafana-postgres-dsn"
  "${OBS_NS}:praxis-observability-s3-credentials"
  "${OBS_NS}:praxis-alertmanager-enterprise-config"
  "${WATCHDOG_NS}:praxis-watchdog-external-webhook"
  "${WATCHDOG_NS}:praxis-external-deadmans-switch"
)
for item in "${REQUIRED_SECRETS[@]}"; do
  ns="${item%%:*}"
  sec="${item##*:}"
  if [ "$DRY_RUN" = "true" ]; then
    echo "[DRY-RUN] kubectl -n $ns get secret $sec"
  else
    kubectl -n "$ns" get secret "$sec" >/dev/null 2>&1 || {
      echo "MISSING SECRET: $ns/$sec (create via your KMS/ExternalSecrets/Vault before install-ha.sh)" >&2
      exit 1
    }
  fi
done

echo "==> 3. Applying PostgreSQL 1,000-tenant monthly partitioning DDL to ledgerAudit DB"
if [ -n "${PRAXIS_PG_LEDGER_ADMIN_DSN:-}" ]; then
  run_cmd psql "$PRAXIS_PG_LEDGER_ADMIN_DSN" -v ON_ERROR_STOP=1 -f observability/multitenant/pg-1000-tenants-partitioning.sql
else
  echo "[INFO] Set PRAXIS_PG_LEDGER_ADMIN_DSN to apply observability/multitenant/pg-1000-tenants-partitioning.sql automatically."
fi

echo "==> Bootstrap prerequisites verified."
