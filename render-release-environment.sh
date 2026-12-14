#!/bin/sh
set -eu

manifest=${1:?usage: render-release-environment.sh <release-manifest.json>}

command -v jq >/dev/null 2>&1

jq -r '
  "PRAXIS_CODE_VERSION=" + .version,
  "PRAXIS_IDENTITY_IMAGE=" + .images.identity,
  "PRAXIS_CONTROL_IMAGE=" + .images.control,
  "PRAXIS_LLM_GUARD_IMAGE=" + .images.guard,
  "PRAXIS_LLM_GATEWAY_IMAGE=" + .images.model,
  "PRAXIS_GIT_BROKER_IMAGE=" + .images.gitBroker,
  "PRAXIS_NODE_IMAGE=" + .images.node,
  "PRAXIS_CONSOLE_IMAGE=" + .images.console,
  "PRAXIS_MONITORING_IMAGE=" + .images.monitoring,
  "PRAXIS_RELAY_IMAGE=" + .images.relay,
  "PRAXIS_RUNTIME_IMAGE=" + .images.runtime,
  "PRAXIS_SECRET_IMAGE=" + .images.secret,
  "PRAXIS_LLM_USAGE_IMAGE=" + .images.usage,
  "PRAXIS_PROMETHEUS_IMAGE=" + .images.prometheus
' "$manifest"
