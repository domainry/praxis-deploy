#!/usr/bin/env bash
# Praxis K8s HA Pre-Flight Gates, Helm Install & Rollout Verification
# Usage:
#   DRY_RUN=true bash deploy/k8s/install-ha.sh
set -euo pipefail

DRY_RUN="${DRY_RUN:-false}"
RELEASE_NAME="${RELEASE_NAME:-praxis-ha}"
PRAXIS_NS="${PRAXIS_NS:-praxis-system}"
WATCHDOG_NS="${WATCHDOG_NS:-praxis-observability-watchdog}"
EXTRA_VALUES="${EXTRA_VALUES:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

echo "==> 1. Running Pre-Flight Observability & HA Delivery Gates"
python3 -B observability/ha/validate_ha_delivery.py helm/praxis-code/values-ha.yaml
python3 -B observability/alerting/validate_alertmanager.py \
  --config observability/alerting/alertmanager.enterprise.yaml \
  --rules observability/local/local-rules.yaml \
  --rules observability/rules/p1-extended-rules.yaml \
  --profile ha
helm lint helm/praxis-code

HELM_ARGS=(
  helm upgrade --install "$RELEASE_NAME" helm/praxis-code
  --namespace "$PRAXIS_NS"
  --create-namespace
  -f helm/praxis-code/values-ha.yaml
  --atomic
  --timeout 10m
)
if [ -n "$EXTRA_VALUES" ]; then
  HELM_ARGS+=(-f "$EXTRA_VALUES")
fi

echo "==> 2. Installing / Upgrading Praxis HA Helm Release"
if [ "$DRY_RUN" = "true" ]; then
  echo "[DRY-RUN] ${HELM_ARGS[*]}"
else
  "${HELM_ARGS[@]}"
  echo "==> 3. Verifying critical HA Deployments rollout"
  kubectl -n "$PRAXIS_NS" rollout status deployment/praxis-pgbouncer --timeout=180s
  kubectl -n "$PRAXIS_NS" rollout status deployment/praxis-monitoring --timeout=180s
  kubectl -n "$WATCHDOG_NS" rollout status deployment/praxis-observability-watchdog --timeout=180s
fi

echo "==> Praxis HA install/verification complete."
echo "Rollback command if needed: helm rollback $RELEASE_NAME 0 -n $PRAXIS_NS"
