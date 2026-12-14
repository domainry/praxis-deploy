#!/usr/bin/env bash
set -euo pipefail

release_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
release_version="$(tr -d '[:space:]' < "${release_root}/VERSION")"
release_registry="${PRAXIS_REGISTRY:-ghcr.io/domainry}"
release_output="${release_root}/dist"

command -v docker >/dev/null
command -v jq >/dev/null
protocol_version="$(tr -d '[:space:]' < "${release_root}/../praxis-protocol/VERSION")"
manifest_protocol_version="$(jq -r '.protocolVersion' "${release_root}/release-manifest.json")"
if [[ "${manifest_protocol_version}" != "${protocol_version}" ]]; then
  echo "release-manifest protocol ${manifest_protocol_version} does not match praxis-protocol ${protocol_version}" >&2
  exit 1
fi
command -v grype >/dev/null
command -v shasum >/dev/null
command -v syft >/dev/null
mkdir -p "${release_output}"

"${release_root}/verify-source-dependencies.sh"
"${release_root}/verify-release-boundaries.sh"
"${release_root}/verify-release-vulnerabilities.sh"

identity_ref="${release_registry}/praxis-identity:${release_version}"
control_ref="${release_registry}/praxis-control:${release_version}"
guard_ref="${release_registry}/praxis-llm-guard:${release_version}"
model_ref="${release_registry}/praxis-llm-gateway:${release_version}"
git_broker_ref="${release_registry}/praxis-git-broker:${release_version}"
node_ref="${release_registry}/praxis-node:${release_version}"
console_ref="${release_registry}/praxis-console:${release_version}"
monitoring_ref="${release_registry}/praxis-monitoring:${release_version}"
relay_ref="${release_registry}/praxis-relay:${release_version}"
runtime_ref="${release_registry}/praxis-code-runtime:${release_version}"
secret_ref="${release_registry}/praxis-secret:${release_version}"
usage_ref="${release_registry}/praxis-llm-usage:${release_version}"
prometheus_ref="${release_registry}/praxis-prometheus:${release_version}"

VERSION="${release_version}" docker buildx bake \
  --allow=fs.read=.. \
  --file "${release_root}/docker-bake.hcl" \
  --set "identity.tags=${identity_ref}" \
  --set "control.tags=${control_ref}" \
  --set "guard.tags=${guard_ref}" \
  --set "model.tags=${model_ref}" \
  --set "git-broker.tags=${git_broker_ref}" \
  --set "node.tags=${node_ref}" \
  --set "console.tags=${console_ref}" \
  --set "monitoring.tags=${monitoring_ref}" \
  --set "relay.tags=${relay_ref}" \
  --set "runtime.tags=${runtime_ref}" \
  --set "secret.tags=${secret_ref}" \
  --set "usage.tags=${usage_ref}" \
  --set "prometheus.tags=${prometheus_ref}" \
  --load

scan_sbom_zero_vulnerabilities() {
  local sbom="$1"
  local report="${sbom%.cdx.json}.grype.json"

  grype "sbom:${sbom}" --output json > "${report}"
  if ! jq -e '.matches | type == "array" and length == 0' "${report}" >/dev/null; then
    echo "Known vulnerabilities found in ${sbom}" >&2
    rm -f "${report}"
    return 1
  fi
  rm -f "${report}"
}

preflight_image() {
  local key="$1"
  local reference="$2"
  local sbom="${release_output}/.${key}-${release_version}.preflight.cdx.json"
  syft "docker:${reference}" --output "cyclonedx-json=${sbom}"
  scan_sbom_zero_vulnerabilities "${sbom}"
  rm -f "${sbom}"
}

preflight_image praxis-identity "${identity_ref}"
preflight_image praxis-control "${control_ref}"
preflight_image praxis-llm-guard "${guard_ref}"
preflight_image praxis-llm-gateway "${model_ref}"
preflight_image praxis-git-broker "${git_broker_ref}"
preflight_image praxis-node "${node_ref}"
preflight_image praxis-console "${console_ref}"
preflight_image praxis-monitoring "${monitoring_ref}"
preflight_image praxis-relay "${relay_ref}"
preflight_image praxis-code-runtime "${runtime_ref}"
preflight_image praxis-secret "${secret_ref}"
preflight_image praxis-llm-usage "${usage_ref}"
preflight_image prometheus "${prometheus_ref}"

docker push "${identity_ref}"
docker push "${control_ref}"
docker push "${guard_ref}"
docker push "${model_ref}"
docker push "${git_broker_ref}"
docker push "${node_ref}"
docker push "${console_ref}"
docker push "${monitoring_ref}"
docker push "${relay_ref}"
docker push "${runtime_ref}"
docker push "${secret_ref}"
docker push "${usage_ref}"
docker push "${prometheus_ref}"

image_digest() {
  local reference="$1"
  local digest
  digest="$(docker buildx imagetools inspect "${reference}" | awk '$1 == "Digest:" { print $2; exit }')"
  if [[ ! "${digest}" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo "Cannot resolve immutable digest for ${reference}" >&2
    return 1
  fi
  printf '%s' "${digest}"
}

identity_digest="$(image_digest "${identity_ref}")"
control_digest="$(image_digest "${control_ref}")"
guard_digest="$(image_digest "${guard_ref}")"
model_digest="$(image_digest "${model_ref}")"
git_broker_digest="$(image_digest "${git_broker_ref}")"
node_digest="$(image_digest "${node_ref}")"
console_digest="$(image_digest "${console_ref}")"
monitoring_digest="$(image_digest "${monitoring_ref}")"
relay_digest="$(image_digest "${relay_ref}")"
runtime_digest="$(image_digest "${runtime_ref}")"
secret_digest="$(image_digest "${secret_ref}")"
usage_digest="$(image_digest "${usage_ref}")"
prometheus_digest="$(image_digest "${prometheus_ref}")"

identity_image="${identity_ref}@${identity_digest}"
control_image="${control_ref}@${control_digest}"
guard_image="${guard_ref}@${guard_digest}"
model_image="${model_ref}@${model_digest}"
git_broker_image="${git_broker_ref}@${git_broker_digest}"
node_image="${node_ref}@${node_digest}"
console_image="${console_ref}@${console_digest}"
monitoring_image="${monitoring_ref}@${monitoring_digest}"
relay_image="${relay_ref}@${relay_digest}"
runtime_image="${runtime_ref}@${runtime_digest}"
secret_image="${secret_ref}@${secret_digest}"
usage_image="${usage_ref}@${usage_digest}"
prometheus_image="${prometheus_ref}@${prometheus_digest}"

scan_release_image() {
  local key="$1"
  local immutable_reference="$2"
  local sbom="${release_output}/${key}-${release_version}.cdx.json"
  docker pull "${immutable_reference}"
  syft "docker:${immutable_reference}" --output "cyclonedx-json=${sbom}"
  jq -e '
    .bomFormat == "CycloneDX"
    and (.specVersion | type == "string" and length > 0)
    and (.components | type == "array" and length > 0)
  ' "${sbom}" >/dev/null
  scan_sbom_zero_vulnerabilities "${sbom}"
}

scan_release_image praxis-identity "${identity_image}"
scan_release_image praxis-control "${control_image}"
scan_release_image praxis-llm-guard "${guard_image}"
scan_release_image praxis-llm-gateway "${model_image}"
scan_release_image praxis-git-broker "${git_broker_image}"
scan_release_image praxis-node "${node_image}"
scan_release_image praxis-console "${console_image}"
scan_release_image praxis-monitoring "${monitoring_image}"
scan_release_image praxis-relay "${relay_image}"
scan_release_image praxis-code-runtime "${runtime_image}"
scan_release_image praxis-secret "${secret_image}"
scan_release_image praxis-llm-usage "${usage_image}"
scan_release_image prometheus "${prometheus_image}"

identity_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-identity-${release_version}.cdx.json" | awk '{print $1}')"
control_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-control-${release_version}.cdx.json" | awk '{print $1}')"
guard_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-llm-guard-${release_version}.cdx.json" | awk '{print $1}')"
model_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-llm-gateway-${release_version}.cdx.json" | awk '{print $1}')"
git_broker_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-git-broker-${release_version}.cdx.json" | awk '{print $1}')"
node_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-node-${release_version}.cdx.json" | awk '{print $1}')"
console_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-console-${release_version}.cdx.json" | awk '{print $1}')"
monitoring_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-monitoring-${release_version}.cdx.json" | awk '{print $1}')"
relay_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-relay-${release_version}.cdx.json" | awk '{print $1}')"
runtime_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-code-runtime-${release_version}.cdx.json" | awk '{print $1}')"
secret_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-secret-${release_version}.cdx.json" | awk '{print $1}')"
usage_sbom_sha256="$(shasum -a 256 "${release_output}/praxis-llm-usage-${release_version}.cdx.json" | awk '{print $1}')"
prometheus_sbom_sha256="$(shasum -a 256 "${release_output}/prometheus-${release_version}.cdx.json" | awk '{print $1}')"
manifest="${release_output}/release-manifest-${release_version}.json"
temporary_manifest="${manifest}.tmp"

jq -n \
  --arg version "${release_version}" \
  --arg protocolVersion "${protocol_version}" \
  --arg identity "${identity_image}" \
  --arg control "${control_image}" \
  --arg guard "${guard_image}" \
  --arg model "${model_image}" \
  --arg gitBroker "${git_broker_image}" \
  --arg node "${node_image}" \
  --arg console "${console_image}" \
  --arg monitoring "${monitoring_image}" \
  --arg relay "${relay_image}" \
  --arg runtime "${runtime_image}" \
  --arg secret "${secret_image}" \
  --arg usage "${usage_image}" \
  --arg prometheus "${prometheus_image}" \
  --arg identitySbom "praxis-identity-${release_version}.cdx.json" \
  --arg identitySbomSha256 "${identity_sbom_sha256}" \
  --arg controlSbom "praxis-control-${release_version}.cdx.json" \
  --arg controlSbomSha256 "${control_sbom_sha256}" \
  --arg guardSbom "praxis-llm-guard-${release_version}.cdx.json" \
  --arg guardSbomSha256 "${guard_sbom_sha256}" \
  --arg modelSbom "praxis-llm-gateway-${release_version}.cdx.json" \
  --arg modelSbomSha256 "${model_sbom_sha256}" \
  --arg gitBrokerSbom "praxis-git-broker-${release_version}.cdx.json" \
  --arg gitBrokerSbomSha256 "${git_broker_sbom_sha256}" \
  --arg nodeSbom "praxis-node-${release_version}.cdx.json" \
  --arg nodeSbomSha256 "${node_sbom_sha256}" \
  --arg consoleSbom "praxis-console-${release_version}.cdx.json" \
  --arg consoleSbomSha256 "${console_sbom_sha256}" \
  --arg monitoringSbom "praxis-monitoring-${release_version}.cdx.json" \
  --arg monitoringSbomSha256 "${monitoring_sbom_sha256}" \
  --arg relaySbom "praxis-relay-${release_version}.cdx.json" \
  --arg relaySbomSha256 "${relay_sbom_sha256}" \
  --arg runtimeSbom "praxis-code-runtime-${release_version}.cdx.json" \
  --arg runtimeSbomSha256 "${runtime_sbom_sha256}" \
  --arg secretSbom "praxis-secret-${release_version}.cdx.json" \
  --arg secretSbomSha256 "${secret_sbom_sha256}" \
  --arg usageSbom "praxis-llm-usage-${release_version}.cdx.json" \
  --arg usageSbomSha256 "${usage_sbom_sha256}" \
  --arg prometheusSbom "prometheus-${release_version}.cdx.json" \
  --arg prometheusSbomSha256 "${prometheus_sbom_sha256}" \
  '{
    version: $version,
    protocolVersion: $protocolVersion,
    images: {identity: $identity, control: $control, guard: $guard, model: $model, gitBroker: $gitBroker, node: $node, console: $console, monitoring: $monitoring, relay: $relay, runtime: $runtime, secret: $secret, usage: $usage, prometheus: $prometheus},
    sboms: {
      identity: {image: $identity, file: $identitySbom, sha256: $identitySbomSha256},
      control: {image: $control, file: $controlSbom, sha256: $controlSbomSha256},
      guard: {image: $guard, file: $guardSbom, sha256: $guardSbomSha256},
      model: {image: $model, file: $modelSbom, sha256: $modelSbomSha256},
      gitBroker: {image: $gitBroker, file: $gitBrokerSbom, sha256: $gitBrokerSbomSha256},
      node: {image: $node, file: $nodeSbom, sha256: $nodeSbomSha256},
      console: {image: $console, file: $consoleSbom, sha256: $consoleSbomSha256},
      monitoring: {image: $monitoring, file: $monitoringSbom, sha256: $monitoringSbomSha256},
      relay: {image: $relay, file: $relaySbom, sha256: $relaySbomSha256},
      runtime: {image: $runtime, file: $runtimeSbom, sha256: $runtimeSbomSha256},
      secret: {image: $secret, file: $secretSbom, sha256: $secretSbomSha256},
      usage: {image: $usage, file: $usageSbom, sha256: $usageSbomSha256},
      prometheus: {image: $prometheus, file: $prometheusSbom, sha256: $prometheusSbomSha256}
    },
    runtime: {workspacePath: "/workspaces", servicePort: 3000, uid: 10001, gid: 10001}
  }' > "${temporary_manifest}"
"${release_root}/verify-release-set.sh" "${temporary_manifest}"
mv "${temporary_manifest}" "${manifest}"
echo "Published one release set: ${manifest}"
