#!/usr/bin/env bash
set -euo pipefail

release_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
manifest=${1:?usage: upgrade.sh <release-manifest.json> [compose|helm] [namespace]}
mode=${2:-compose}
namespace=${3:-default}
release_dir="${release_root}/.releases"

command -v jq >/dev/null
"${release_root}/verify-release-set.sh" "${manifest}"

version="$(jq -r '.version' "${manifest}")"
case "${version}" in
  *[!A-Za-z0-9._-]*|'') echo "Invalid release version" >&2; exit 1 ;;
esac
identity_image="$(jq -r '.images.identity' "${manifest}")"
control_image="$(jq -r '.images.control' "${manifest}")"
guard_image="$(jq -r '.images.guard' "${manifest}")"
model_image="$(jq -r '.images.model' "${manifest}")"
git_broker_image="$(jq -r '.images.gitBroker' "${manifest}")"
node_image="$(jq -r '.images.node' "${manifest}")"
console_image="$(jq -r '.images.console' "${manifest}")"
monitoring_image="$(jq -r '.images.monitoring' "${manifest}")"
relay_image="$(jq -r '.images.relay' "${manifest}")"
runtime_image="$(jq -r '.images.runtime' "${manifest}")"
secret_image="$(jq -r '.images.secret' "${manifest}")"
usage_image="$(jq -r '.images.usage' "${manifest}")"
prometheus_image="$(jq -r '.images.prometheus' "${manifest}")"

case "${mode}" in
  compose)
    command -v docker >/dev/null
    mkdir -p "${release_dir}"
    candidate="${release_dir}/${version}.env"
    temporary="${candidate}.tmp"
    "${release_root}/render-release-environment.sh" "${manifest}" > "${temporary}"
    mv "${temporary}" "${candidate}"
    docker pull "${identity_image}"
    docker pull "${control_image}"
    docker pull "${guard_image}"
    docker pull "${model_image}"
    docker pull "${git_broker_image}"
    docker pull "${node_image}"
    docker pull "${console_image}"
    docker pull "${monitoring_image}"
    docker pull "${relay_image}"
    docker pull "${runtime_image}"
    docker pull "${secret_image}"
    docker pull "${usage_image}"
    docker pull "${prometheus_image}"
    if [[ -f "${release_dir}/current.env" ]]; then
      cp "${release_dir}/current.env" "${release_dir}/previous.env.tmp"
      mv "${release_dir}/previous.env.tmp" "${release_dir}/previous.env"
    fi
    if ! docker compose --project-directory "${release_root}" --env-file "${candidate}" up -d --wait; then
      if [[ -f "${release_dir}/previous.env" ]]; then
        docker compose --project-directory "${release_root}" --env-file "${release_dir}/previous.env" up -d --wait
      fi
      exit 1
    fi
    cp "${candidate}" "${release_dir}/current.env.tmp"
    mv "${release_dir}/current.env.tmp" "${release_dir}/current.env"
    ;;
  helm)
    command -v helm >/dev/null
    helm upgrade --install praxis-code "${release_root}/helm/praxis-code" \
      --namespace "${namespace}" --create-namespace --atomic --wait \
      --set-string "version=${version}" \
      --set-string "identity.image=${identity_image}" \
      --set-string "control.image=${control_image}" \
      --set-string "guard.image=${guard_image}" \
      --set-string "model.image=${model_image}" \
      --set-string "gitBroker.image=${git_broker_image}" \
      --set-string "node.image=${node_image}" \
      --set-string "node.runtimeEgress.brokerImage=${node_image}" \
      --set-string "console.image=${console_image}" \
      --set-string "monitoring.image=${monitoring_image}" \
      --set-string "relay.image=${relay_image}" \
      --set-string "node.runtimeImage=${runtime_image}" \
      --set-string "control.runtime.imageReference=${runtime_image%@*}" \
      --set-string "control.runtime.imageDigest=${runtime_image##*@}" \
      --set-string "secret.image=${secret_image}" \
      --set-string "usage.image=${usage_image}" \
      --set-string "monitoring.prometheus.image=${prometheus_image}"
    ;;
  *)
    echo "Unsupported deployment mode: ${mode}" >&2
    exit 1
    ;;
esac

echo "Applied Praxis Code release ${version} with ${mode}"
