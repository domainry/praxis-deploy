#!/usr/bin/env sh
set -eu

repository=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
document=$(mktemp)
rendered=$(mktemp -d)
rendered_kubernetes=$(mktemp -d)
trap 'rm -f "$document"; rm -rf "$rendered" "$rendered_kubernetes"' EXIT

docker compose --project-directory "$repository" --file "$repository/compose.yaml" \
  config --no-interpolate --format json > "$document"

jq -e '
  def command($service): (.services[$service].command // []) | join("\n");
  def targets($service): [.services[$service].volumes[]?.target] | join("\n");
  def environment($service): (.services[$service].environment // {});

  ((command("node") | test("usage|notification|code-event|conversation|secret-(endpoint|token)|domainry-secret|praxis-secret|guard-(token|endpoint|signing)"; "i")) | not)
  and ((targets("node") | test("usage|notification|code-event|conversation|domainry-secret|praxis-secret|/run/secrets/praxis-llm-guard"; "i")) | not)
  and (command("node") | contains("--runtime-bind-address\n127.0.0.1"))
  and (command("node") | contains("--development"))
  and (command("node") | contains("--runtime-admission-trust-bundle-file\n/run/config/praxis-llm-guard/admission-trust-bundle.json"))
  and (command("node") | contains("--control-command-trust-bundle-file\n/run/config/praxis-control/command-trust-bundle.json"))
  and (command("node") | contains("--runtime-development-gateway-container\npraxis-model-development"))
  and (command("node") | contains("--runtime-development-git-broker-container\npraxis-git-broker-development"))
  and (command("node") | contains("--runtime-egress-broker-image"))
  and (command("node") | contains("--runtime-egress-destination\napi.openai.com"))
  and (environment("node") | has("PRAXIS_RUNTIME_VOLUME_DRIVER"))
  and (environment("node") | has("PRAXIS_RUNTIME_VOLUME_QUOTA_OPTION"))
  and (environment("node") | has("PRAXIS_RUNTIME_VOLUME_OPTIONS"))
  and any(.services.node.volumes[]; .target == "/run/praxis-cgroups" and .source == "/sys/fs/cgroup" and .read_only)
  and (command("node") | contains("--database-dsn-file") | not)
  and (targets("node") | contains("/run/secrets/praxis-node-postgres/dsn") | not)
  and ((environment("node") | has("DATABASE_DSN")) | not)
  and ((environment("node") | with_entries(select(.key | startswith("PRAXIS_WORKSPACE_VOLUME_")))) == {})
  and (targets("node") | contains("/run/config/praxis-llm-guard/admission-trust-bundle.json"))
  and (targets("node") | contains("/run/config/praxis-control/command-trust-bundle.json"))
  and (command("node") | contains("--node-id\nnode-docker-local"))
  and ((.services.node.depends_on | keys) == ["control", "git-broker", "model"])
  and ((command("control") | test("runtime-conversation|relay-public|relay-node"; "i")) | not)
  and ((targets("control") | test("runtime-conversation"; "i")) | not)
  and ((.services.control.depends_on | keys) == ["guard", "identity"])
  and (environment("control") | .IDENTITY_AUDIENCE == "praxis-control")
  and (environment("control") | .IDENTITY_ENDPOINT == "http://identity:31810")
  and (environment("control") | .IDENTITY_ISSUER == "http://localhost:31810")
  and (environment("control") | .PRAXIS_CONTROL_DEVELOPMENT == "true")
  and (environment("control") | .PRAXIS_CONTROL_DEVELOPMENT_IDENTITY_HOST == "identity")
  and (environment("control") | .PRAXIS_CONTROL_DEVELOPMENT_GUARD_HOST == "guard")
  and (environment("control") | .PRAXIS_LLM_GUARD_ENDPOINT == "http://guard:31930")
  and (environment("control") | has("PRAXIS_RELAY_PUBLIC_ORIGIN"))
  and (environment("control") | has("PRAXIS_CONTROL_MANAGEMENT_ALLOWED_ORIGINS"))
  and ((targets("control") | test("context-key|model-token|usage-token|secret-token"; "i")) | not)
  and (targets("control") | contains("/run/secrets/praxis-control/workload.key"))
  and (environment("control") | .PRAXIS_IDENTITY_RUNTIME_ISSUER == "http://localhost:31810/runtime")
  and (environment("control") | .PRAXIS_IDENTITY_TRUST_BUNDLE_FILE == "/run/config/praxis-identity/identity-jwks.json")
  and (targets("control") | contains("/run/config/praxis-identity/identity-jwks.json"))
  and (environment("control") | has("PRAXIS_CONTROL_COMMAND_SIGNING_KEY_ID"))
  and (environment("control") | .PRAXIS_CONTROL_COMMAND_SIGNING_KEY_FILE == "/run/secrets/praxis-control/command-signing.key")
  and (targets("control") | contains("/run/secrets/praxis-control/command-signing.key"))
  and (targets("control") | contains("/run/secrets/praxis-control/node-enrollment.key"))
  and (environment("control") | .PRAXIS_CONTROL_NODE_CONNECTION_POLICY_FILE == "/run/config/praxis-control/node-connections.json")
  and (targets("control") | contains("/run/config/praxis-control/node-connections.json"))
  and (environment("control") | .PRAXIS_CONTROL_RUNTIME_CONFIG_FILE == "/run/config/praxis-control/runtime.json")
  and (environment("control") | .PRAXIS_CONTROL_ARTIFACT_DIR == "/var/lib/praxis-control/artifacts")
  and (targets("control") | contains("/run/config/praxis-control/runtime.json"))
  and (environment("identity") | .APP_ENV == "development")
  and (environment("identity") | .AUTH_DEFAULT_PASSWORD == "Domainry!123")
  and (environment("identity") | .AUTH_INITIAL_CREDENTIAL_ROTATION_REQUIRED == "false")
  and (environment("identity") | .PRAXIS_RUNTIME_SIGNING_KEY_FILE == "/run/secrets/praxis-identity/runtime-signing-key")
  and (environment("identity") | .PRAXIS_IDENTITY_RUNTIME_PUBLIC_ORIGIN == "http://praxis-identity:31810")
  and (environment("identity") | .PRAXIS_IDENTITY_RUNTIME_DEVELOPMENT_PUBLIC_HOST == "praxis-identity")
  and (environment("identity") | .PRAXIS_RUNTIME_AUDIENCE_TOKEN_TTL == "15m")
  and (environment("identity") | .PRAXIS_SERVICE_WORKLOADS_FILE == "/run/config/praxis-identity/service-workloads.json")
  and (environment("guard") | .DATABASE_DRIVER == "postgres")
  and (environment("guard") | has("DATABASE_DSN"))
  and ((environment("guard") | has("APP_DB_PATH")) | not)
  and (environment("model") | .DATABASE_DRIVER == "postgres")
  and (environment("model") | has("DATABASE_DSN"))
  and ((environment("model") | has("APP_DB_PATH")) | not)
  and ((environment("model") | has("PRAXIS_LLM_GATEWAY_DATABASE_DRIVER")) | not)
  and (environment("usage") | .DATABASE_DRIVER == "postgres")
  and (environment("usage") | has("DATABASE_DSN"))
  and ((environment("usage") | has("APP_DB_PATH")) | not)
  and ((environment("usage") | has("PRAXIS_LLM_USAGE_DATABASE_DRIVER")) | not)
  and (environment("secret") | .DATABASE_DRIVER == "postgres")
  and (environment("secret") | has("DATABASE_DSN"))
  and ((environment("secret") | has("APP_DB_PATH")) | not)
  and (environment("secret") | .PRAXIS_SECRET_DEVELOPMENT_CONTROL_HOST == "control")
  and (environment("secret") | .PRAXIS_CONTROL_SERVICE_ENDPOINT == "http://control:31900")
  and ((.services.secret.depends_on | keys) == ["control", "identity"])
  and (environment("control") | .DATABASE_DRIVER == "postgres")
  and (environment("control") | has("DATABASE_DSN"))
  and ((environment("control") | has("APP_DB_PATH")) | not)
  and (environment("identity") | .DATABASE_DRIVER == "postgres")
  and (environment("identity") | has("DATABASE_DSN"))
  and ((environment("identity") | has("APP_DB_PATH")) | not)
  and ((.services.identity | has("ports")) | not)
  and (command("relay") | contains("--identity-issuer"))
  and (command("relay") | contains("--identity-trust-bundle"))
  and (command("relay") | contains("--public-origin"))
  and (command("relay") | contains("--monitoring-token-file\n/run/secrets/praxis-relay/monitoring-token"))
  and (targets("relay") | contains("/run/secrets/praxis-relay/monitoring-token"))
  and ((environment("relay") | has("DOMAINRY_RELAY_SHARED_SECRET")) | not)
  and ((environment("console") | has("PRAXIS_CONTROL_ENDPOINT")) | not)
  and ((environment("console") | has("PRAXIS_CONTROL_CONTEXT_KEY_FILE")) | not)
  and ((environment("console") | has("DOMAINRY_CODE_CONTROL_ENDPOINT")) | not)
  and ((environment("console") | has("DOMAINRY_CODE_CONTEXT_KEY_FILE")) | not)
  and ((environment("console") | has("IDENTITY_TENANT_ID")) | not)
  and (environment("console") | .EXTERNAL_IDENTITY_INSTALLATION_TENANT_ID == "tenant-default")
  and ((environment("console") | has("IDENTITY_GLOBAL_APPLICATION_SERVICE_CREDENTIALS")) | not)
  and (environment("console") | .PRAXIS_IDENTITY_RUNTIME_ISSUER == "http://localhost:31810/runtime")
  and (environment("console") | .PRAXIS_CONSOLE_SERVICE_TRUST_BUNDLE_FILE == "/run/config/praxis-identity/identity-jwks.json")
  and (targets("console") | contains("/run/config/praxis-identity/identity-jwks.json"))
  and ((environment("console") | has("IDENTITY_SERVICE_ACCESS_TOKEN")) | not)
  and ((environment("console") | has("IDENTITY_APPLICATION_SERVICE_VERIFIER_ACCESS_TOKEN")) | not)
  and ((environment("console") | with_entries(select(.key | test("WORKLOAD_(PRIVATE_)?KEY")))) == {})
  and ((environment("console") | with_entries(select(.key | test("DOMAINRY_(MODEL|USAGE|SECRET|GUARD)_(TOKEN|ENDPOINT)")))) == {})
  and ((environment("model") | has("IDENTITY_SERVICE_ACCESS_TOKEN")) | not)
  and ((environment("usage") | has("IDENTITY_SERVICE_ACCESS_TOKEN")) | not)
  and ((environment("secret") | has("IDENTITY_SERVICE_ACCESS_TOKEN")) | not)
  and (environment("model") | has("PRAXIS_LLM_GATEWAY_WORKLOAD_KEY_ID"))
  and (environment("model") | .PRAXIS_LLM_GATEWAY_DEVELOPMENT_PUBLIC_HOST == "praxis-model")
  and (environment("model") | .PRAXIS_LLM_GATEWAY_PUBLIC_ORIGIN == "http://praxis-model:31940")
  and (environment("model") | .PRAXIS_LLM_GATEWAY_DEVELOPMENT_GUARD_HOST == "guard")
  and (environment("model") | .PRAXIS_LLM_GATEWAY_DEVELOPMENT_CONTROL_HOST == "control")
  and (environment("model") | .PRAXIS_CONTROL_SERVICE_ENDPOINT == "http://control:31900")
  and (environment("model") | .PRAXIS_LLM_GUARD_ENDPOINT == "http://guard:31930")
  and ((.services.model.depends_on | keys) == ["control", "guard", "identity", "secret", "usage"])
  and (environment("git-broker") | .DATABASE_DRIVER == "postgres")
  and (environment("git-broker") | has("DATABASE_DSN"))
  and ((environment("git-broker") | has("APP_DB_PATH")) | not)
  and (environment("git-broker") | .PRAXIS_GIT_BROKER_DEVELOPMENT == "true")
  and (environment("git-broker") | .PRAXIS_GIT_BROKER_DEVELOPMENT_PUBLIC_HOST == "praxis-git-broker")
  and (environment("git-broker") | .PRAXIS_GIT_BROKER_PUBLIC_ORIGIN == "http://praxis-git-broker:31950")
  and (environment("git-broker") | .PRAXIS_CONTROL_SERVICE_ENDPOINT == "http://control:31900")
  and (environment("git-broker") | .PRAXIS_SECRET_ENDPOINT == "http://secret:31942")
  and ((.services["git-broker"].depends_on | keys) == ["control", "identity", "secret"])
  and (environment("usage") | has("PRAXIS_LLM_USAGE_WORKLOAD_KEY_ID"))
  and (environment("secret") | has("PRAXIS_SECRET_WORKLOAD_KEY_ID"))
  and (environment("console") | .DATABASE_DRIVER == "postgres")
  and (environment("console") | has("DATABASE_DSN"))
  and ((environment("console") | has("APP_DB_PATH")) | not)
  and (environment("monitoring") | .DATABASE_DRIVER == "postgres")
  and (environment("monitoring") | has("DATABASE_DSN"))
  and ((environment("monitoring") | has("APP_DB_PATH")) | not)
  and (environment("monitoring") | .IDENTITY_ENDPOINT == "http://identity:31810")
  and (environment("monitoring") | .IDENTITY_ISSUER == "http://localhost:31810")
  and (environment("monitoring") | .PRAXIS_IDENTITY_RUNTIME_ISSUER == "http://localhost:31810/runtime")
  and (environment("monitoring") | .PRAXIS_MONITORING_DEVELOPMENT == "true")
  and (environment("monitoring") | .PRAXIS_MONITORING_DEVELOPMENT_IDENTITY_HOST == "identity")
  and (environment("monitoring") | has("PRAXIS_MONITORING_WORKLOAD_KEY_ID"))
  and (environment("monitoring") | .PRAXIS_MONITORING_WORKLOAD_PRIVATE_KEY_FILE == "/run/secrets/praxis-monitoring/workload.key")
  and (environment("monitoring") | .PRAXIS_MONITORING_SERVICE_TRUST_BUNDLE_FILE == "/run/config/praxis-identity/identity-jwks.json")
  and (environment("monitoring") | .PRAXIS_MONITORING_TARGETS_FILE == "/run/config/praxis-monitoring/targets.json")
  and (targets("monitoring") | contains("/run/secrets/praxis-monitoring/workload.key"))
  and (targets("monitoring") | contains("/run/config/praxis-identity/identity-jwks.json"))
  and (targets("monitoring") | contains("/run/config/praxis-monitoring/targets.json"))
  and ((environment("monitoring") | has("IDENTITY_SERVICE_ACCESS_TOKEN")) | not)
  and ((environment("monitoring") | with_entries(select(.key | test("TOKEN$|TOKEN_FILE$")))) == {})
  and ((.services.monitoring | has("ports")) | not)
  and ((.services.monitoring.depends_on | keys) == ["console", "control", "guard", "identity", "model", "secret", "usage"])
' "$document" >/dev/null

jq -e '
  def targets($service): [.services[$service].volumes[]?.target];
  (.services.prometheus.image == "${PRAXIS_PROMETHEUS_IMAGE:?set PRAXIS_PROMETHEUS_IMAGE}")
  and ((.services.prometheus.ports // []) | length == 0)
  and ((.services.prometheus.command | join("\n") | contains("--web.enable-lifecycle")) | not)
  and (targets("prometheus") | index("/run/secrets/praxis-prometheus-scrapes") != null)
  and ((targets("prometheus") | join("\n") | test("workload.key|private-key")) | not)
  and (targets("prometheus-scrape-credentials") | index("/run/secrets/praxis-prometheus-scraper/workload.key") != null)
  and (targets("prometheus-scrape-credentials") | index("/run/praxis-scrapes") != null)
  and ((targets("monitoring") | join("\n") | contains("praxis-prometheus-scraper")) | not)
  and (.services["prometheus-volume-init"].network_mode == "none")
' "$document" >/dev/null

if grep -Eq 'credentials:[[:space:]]+[^[:space:]]|bearer_token:' "$repository/observability/prometheus/prometheus.yml"; then
  echo "Prometheus configuration contains an inline credential" >&2
  exit 1
fi
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/console.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/control.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/identity.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/llm-gateway.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/secret.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/llm-usage.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'credentials_file: /run/secrets/praxis-prometheus-scrapes/llm-guard.token' "$repository/observability/prometheus/prometheus.yml"
grep -Fq 'praxis-identity' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-control", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-identity", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-llm-gateway", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-secret", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-llm-usage", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
grep -Fq 'Audience: "praxis-llm-guard", Grant: grant{Resource: "monitoring.metrics", Action: "read"}' "$repository/tools/generate-development-identity.go"
prometheus_image=$(jq -r '.images.prometheus' "$repository/release-manifest.json")
case "$prometheus_image" in
  *@sha256:????????????????????????????????????????????????????????????????) ;;
  *) echo "Release manifest Prometheus image is not immutable" >&2; exit 1 ;;
esac
grep -Fq 'image: ${PRAXIS_PROMETHEUS_IMAGE:?set PRAXIS_PROMETHEUS_IMAGE}' "$repository/compose.yaml"
grep -Fq "image: $prometheus_image" "$repository/helm/praxis-code/values.yaml"

if grep -Eiq -- 'IDENTITY_(SERVICE_ACCESS_TOKEN|APPLICATION_SERVICE_VERIFIER_ACCESS_TOKEN)|console-identity-service|identity-application-service-credentials|consoleIdentityServiceToken|domainry-(model|usage|secret)-(console|node|control)-token|caller_id[^[:cntrl:]]*(domainry-console|domainry-code-node|domainry-code-control)|PRAXIS_LLM_(GATEWAY|USAGE)_DATABASE_(DRIVER|DSN|SCHEMA|PATH)' \
	"$repository/compose.yaml" "$repository/helm/praxis-code/templates/source-owners.yaml" "$repository/tools/generate-development-identity.go"; then
  echo "retired static Source Owner credentials remain in deployment" >&2
  exit 1
fi

helm template praxis-code "$repository/helm/praxis-code" \
  --set networkPolicy.enabled=true \
  --set-json 'networkPolicy.prometheusHTTPSPeers=[{"ipBlock":{"cidr":"203.0.113.10/32"}}]' \
  --set edge.enabled=false \
  --set control.runtime.driver=remote_docker \
  --set control.commandSigningKey.keyID=control-command-key-1 \
  --set 'control.runtime.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
  --output-dir "$rendered" >/dev/null

helm template praxis-code "$repository/helm/praxis-code" \
  --set networkPolicy.enabled=true \
  --set-json 'networkPolicy.prometheusHTTPSPeers=[{"ipBlock":{"cidr":"203.0.113.10/32"}}]' \
  --set 'edge.image=caddy@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc' \
  --set-json 'edge.networkPolicyIngressPeers=[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"ingress-nginx"}}}]' \
  --set control.runtime.driver=kubernetes \
  --set control.commandSigningKey.keyID=control-command-key-1 \
  --set control.runtime.kubernetes.storageClass=encrypted-rwo \
  --set control.runtime.kubernetes.runtimeClass=gvisor \
  --set control.runtime.kubernetes.clusterIsolationProfile=gke-dataplane-v2-workload-identity \
  --set control.runtime.kubernetes.egressBrokerClusterIP=10.96.0.30 \
  --set control.runtime.kubernetes.nodeSelectorValue=dedicated \
  --set control.runtime.kubernetes.tolerationValue=dedicated \
  --set 'control.runtime.kubernetes.egressBrokerImage=ghcr.io/domainry/praxis-node@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' \
  --set 'control.runtime.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
  --output-dir "$rendered_kubernetes" >/dev/null

reject_kubernetes_isolation_contract() {
  profile=$1
  runtime_class=$2
  node_selector_key=${3:-praxis.io/runtime-isolation}
  if helm template praxis-code "$repository/helm/praxis-code" \
    --set networkPolicy.enabled=true \
    --set-json 'networkPolicy.prometheusHTTPSPeers=[{"ipBlock":{"cidr":"203.0.113.10/32"}}]' \
    --set 'edge.image=caddy@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc' \
    --set-json 'edge.networkPolicyIngressPeers=[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"ingress-nginx"}}}]' \
    --set control.runtime.driver=kubernetes \
    --set control.commandSigningKey.keyID=control-command-key-1 \
    --set control.runtime.kubernetes.storageClass=encrypted-rwo \
    --set-string control.runtime.kubernetes.runtimeClass="$runtime_class" \
    --set-string control.runtime.kubernetes.clusterIsolationProfile="$profile" \
    --set control.runtime.kubernetes.egressBrokerClusterIP=10.96.0.30 \
    --set-string control.runtime.kubernetes.nodeSelectorKey="$node_selector_key" \
    --set control.runtime.kubernetes.nodeSelectorValue=dedicated \
    --set control.runtime.kubernetes.tolerationValue=dedicated \
    --set 'control.runtime.kubernetes.egressBrokerImage=ghcr.io/domainry/praxis-node@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' \
    --set 'control.runtime.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
    >/dev/null 2>&1; then
    echo "invalid Kubernetes isolation contract was accepted: $profile / $runtime_class / $node_selector_key" >&2
    exit 1
  fi
}

reject_kubernetes_isolation_contract unsupported gvisor
reject_kubernetes_isolation_contract gke-dataplane-v2-workload-identity runc
reject_kubernetes_isolation_contract azure-aks-cilium-imds-restriction gvisor
reject_kubernetes_isolation_contract aws-eks-vpc-cni-imdsv2-hop1 runc
reject_kubernetes_isolation_contract gke-dataplane-v2-workload-identity gvisor praxis.io.node-restriction.kubernetes.io/cluster-isolation-profile

if helm template praxis-code "$repository/helm/praxis-code" \
  --set networkPolicy.enabled=true \
  --set-json 'networkPolicy.prometheusHTTPSPeers=[{"ipBlock":{"cidr":"203.0.113.10/32"}}]' \
  --set 'edge.image=caddy@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc' \
  --set-json 'edge.networkPolicyIngressPeers=[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"ingress-nginx"}}}]' \
  --set control.runtime.driver=kubernetes \
  --set control.commandSigningKey.keyID=control-command-key-1 \
  --set control.runtime.kubernetes.storageClass=encrypted-rwo \
  --set control.runtime.kubernetes.runtimeClass=gvisor \
  --set control.runtime.kubernetes.clusterIsolationProfile=gke-dataplane-v2-workload-identity \
  --set control.runtime.kubernetes.egressBrokerClusterIP=8.8.8.8 \
  --set control.runtime.kubernetes.nodeSelectorValue=dedicated \
  --set control.runtime.kubernetes.tolerationValue=dedicated \
  --set 'control.runtime.kubernetes.egressBrokerImage=ghcr.io/domainry/praxis-node@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' \
  --set 'control.runtime.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
  >/dev/null 2>&1; then
  echo "public Kubernetes Runtime egress proxy address was accepted" >&2
  exit 1
fi

if ! grep -Fq 'lookup "v1" "ConfigMap" $runtimeNamespace "praxis-runtime-egress-policy"' \
  "$repository/helm/praxis-code/templates/runtime-infrastructure.yaml"; then
  echo "Helm upgrades do not preserve the live Runtime egress policy" >&2
  exit 1
fi

rendered_file() {
  find "$rendered" -path "*/templates/$1" -type f -print -quit
}

kubernetes_rendered_file() {
  find "$rendered_kubernetes" -path "*/templates/$1" -type f -print -quit
}

render_monitoring_alertmanager() {
  helm template praxis-code "$repository/helm/praxis-code" \
    --set networkPolicy.enabled=true \
    --set-json 'networkPolicy.prometheusHTTPSPeers=[{"ipBlock":{"cidr":"203.0.113.10/32"}}]' \
    --set edge.enabled=false \
    --set control.runtime.driver=remote_docker \
    --set control.commandSigningKey.keyID=control-command-key-1 \
    --set 'control.runtime.imageDigest=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' \
    --show-only templates/monitoring.yaml "$@"
}

reject() {
  file=$1
  pattern=$2
  if grep -Eiq -- "$pattern" "$file"; then
    echo "forbidden deployment boundary matched in $file: $pattern" >&2
    exit 1
  fi
}

require() {
  file=$1
  pattern=$2
  if ! grep -Eiq -- "$pattern" "$file"; then
    echo "required deployment boundary missing from $file: $pattern" >&2
    exit 1
  fi
}

node=$(rendered_file node.yaml)
runtime_firewall=$(rendered_file runtime-firewall.yaml)
identity=$(rendered_file identity.yaml)
control=$(rendered_file control.yaml)
relay=$(rendered_file relay.yaml)
console=$(rendered_file console.yaml)
source_owners=$(rendered_file source-owners.yaml)
git_broker=$(rendered_file git-broker.yaml)
guard=$(rendered_file guard.yaml)
monitoring=$(rendered_file monitoring.yaml)
network_policy=$(rendered_file network-policy.yaml)
kubernetes_control=$(kubernetes_rendered_file control.yaml)
kubernetes_edge=$(kubernetes_rendered_file edge-ingress.yaml)
kubernetes_runtime=$(kubernetes_rendered_file runtime-infrastructure.yaml)
kubernetes_network_policy=$(kubernetes_rendered_file network-policy.yaml)

for file in "$node" "$runtime_firewall" "$identity" "$control" "$relay" "$console" "$source_owners" "$git_broker" "$guard" "$monitoring" "$network_policy"; do
  test -n "$file"
done
for file in "$kubernetes_control" "$kubernetes_edge" "$kubernetes_runtime" "$kubernetes_network_policy"; do
  test -n "$file"
done
if test -n "$(kubernetes_rendered_file node.yaml)"; then
  echo "Kubernetes Runtime mode still deploys the Docker Node" >&2
  exit 1
fi
if test -n "$(kubernetes_rendered_file runtime-firewall.yaml)"; then
  echo "Kubernetes Runtime mode still deploys the Docker host firewall" >&2
  exit 1
fi

reject "$node" 'usage|notification|code-event|conversation|secret-(endpoint|token)|domainry-secret|praxis-secret|guard-(token|endpoint|signing)|/run/secrets/praxis-llm-guard'
reject "$node" 'runAsUser:[[:space:]]*0'
require "$node" 'runAsNonRoot:[[:space:]]*true'
require "$node" 'readOnlyRootFilesystem:[[:space:]]*true'
reject "$guard" 'runAsUser:[[:space:]]*0'
require "$guard" 'runAsNonRoot:[[:space:]]*true'
require "$node" '--runtime-bind-address'
require "$node" '127\.0\.0\.1'
require "$node" '/run/secrets/praxis-node-enrollment-key'
require "$node" '--runtime-admission-trust-bundle-file'
require "$node" '--control-command-trust-bundle-file'
require "$node" '--runtime-egress-broker-image'
require "$node" '--runtime-egress-destination'
require "$node" '--runtime-host-firewall-attestation-file'
require "$node" '/run/praxis-runtime-firewall/attestation\.json'
require "$node" '/run/config/praxis-llm-guard/admission-trust-bundle\.json'
require "$node" '/run/config/praxis-control/command-trust-bundle\.json'
require "$node" '--node-id'
reject "$node" '--database-dsn-file'
reject "$node" '/run/secrets/praxis-node-postgres/'
reject "$node" 'name: DATABASE_DSN|name: DATABASE_URL'
require "$node" '--control-url'
require "$node" 'https://praxis-control:31900'
require "$node" '--control-ca-bundle-file'
require "$node" '/run/config/praxis-control/ca\.crt'
require "$node" 'praxis\.io/docker-runtime-host"?:[[:space:]]+"?dedicated"?'
require "$node" 'effect:[[:space:]]+NoSchedule'
reject "$node" '--development|http://praxis-control:31900|AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|GOOGLE_APPLICATION_CREDENTIALS'
reject "$node" 'hostNetwork:[[:space:]]+true|NET_ADMIN'
require "$runtime_firewall" 'name:[[:space:]]+praxis-runtime-firewall'
require "$runtime_firewall" 'hostNetwork:[[:space:]]+true'
require "$runtime_firewall" 'automountServiceAccountToken:[[:space:]]+false'
require "$runtime_firewall" 'type:[[:space:]]+RuntimeDefault'
require "$runtime_firewall" '/usr/local/libexec/praxis-runtime-firewall'
require "$runtime_firewall" 'readOnlyRootFilesystem:[[:space:]]+true'
require "$runtime_firewall" 'allowPrivilegeEscalation:[[:space:]]+false'
require "$runtime_firewall" 'drop:[[:space:]]+\["ALL"\]'
require "$runtime_firewall" 'add:[[:space:]]+\["NET_ADMIN"\]'
require "$runtime_firewall" 'path:[[:space:]]+/run/praxis-runtime-firewall'
require "$runtime_firewall" 'type:[[:space:]]+DirectoryOrCreate'
require "$runtime_firewall" 'praxis\.io/docker-runtime-host"?:[[:space:]]+"?dedicated"?'
require "$runtime_firewall" 'effect:[[:space:]]+NoSchedule'
reject "$runtime_firewall" 'docker\.sock|/run/secrets|--control-url|enrollment-key|admission-trust|workload[^[:cntrl:]]*key|private-key|access-token'
if ! awk '
  /name: praxis-node/ { node_policy = 1 }
  node_policy && /app: praxis-relay/ { relay_target = 1 }
  node_policy && /port: 31910/ { relay_port = 1 }
  node_policy && /^---$/ { exit !(relay_target && relay_port) }
  END { exit !(relay_target && relay_port) }
' "$network_policy"; then
  echo "Node NetworkPolicy does not allow the scoped Relay egress" >&2
  exit 1
fi
require "$identity" 'APP_ENV'
require "$identity" 'production'
require "$identity" 'AUTH_DEFAULT_PASSWORD_FILE'
require "$identity" 'AUTH_JWT_SECRET_FILE'
require "$identity" 'IDENTITY_DATA_SECRET_KEY_FILE'
require "$identity" 'IDENTITY_OPERATIONS_ACCESS_TOKEN_FILE'
require "$identity" 'PRAXIS_RUNTIME_SIGNING_KEY_FILE'
require "$identity" 'PRAXIS_IDENTITY_RUNTIME_PUBLIC_ORIGIN'
require "$identity" 'PRAXIS_RUNTIME_AUDIENCE_TOKEN_TTL'
require "$identity" 'PRAXIS_SERVICE_WORKLOADS_FILE'
require "$identity" 'medium:[[:space:]]+Memory'
require "$identity" 'runAsUser:[[:space:]]+10007'
require "$identity" 'readOnlyRootFilesystem:[[:space:]]+true'
reject "$identity" 'AUTH_DEFAULT_PASSWORD:[[:space:]]*$|AUTH_JWT_SECRET:[[:space:]]*$|IDENTITY_DATA_SECRET_KEY:[[:space:]]*$|IDENTITY_OPERATIONS_ACCESS_TOKEN:[[:space:]]*$'
reject "$control" 'runtime-conversation|relay-public|relay-node|DOMAINRY_RELAY_SHARED_SECRET'
reject "$control" 'model-token|model-endpoint|PRAXIS_MODEL_TOKEN_FILE'
require "$control" 'PRAXIS_CONTROL_COMMAND_SIGNING_KEY_ID'
require "$control" 'PRAXIS_CONTROL_COMMAND_SIGNING_KEY_FILE'
require "$control" '/run/secrets/praxis-control/command-signing\.key'
require "$control" 'IDENTITY_AUDIENCE'
require "$control" 'praxis-control'
require "$control" 'PRAXIS_CONTROL_MANAGEMENT_ALLOWED_ORIGINS'
require "$control" 'PRAXIS_LLM_GUARD_ENDPOINT'
require "$control" 'PRAXIS_RELAY_PUBLIC_ORIGIN'
reject "$control" 'PRAXIS_CONTROL_DEVELOPMENT_IDENTITY_HOST'
reject "$control" 'praxis-control-context-key|console-context-key'
require "$control" 'PRAXIS_CONTROL_WORKLOAD_PRIVATE_KEY_FILE'
require "$control" 'PRAXIS_IDENTITY_RUNTIME_ISSUER'
require "$control" 'PRAXIS_IDENTITY_TRUST_BUNDLE_FILE'
require "$control" '/run/config/praxis-identity/identity-jwks.json'
require "$control" 'PRAXIS_NODE_ENROLLMENT_KEY_FILE'
require "$control" 'PRAXIS_CONTROL_NODE_CONNECTION_POLICY_FILE'
require "$control" 'PRAXIS_CONTROL_ARTIFACT_DIR'
require "$control" '/var/lib/praxis-control/artifacts'
require "$control" 'PRAXIS_CONTROL_TLS_CERT_FILE'
require "$control" 'PRAXIS_CONTROL_TLS_KEY_FILE'
require "$control" '/run/secrets/praxis-control/tls\.crt'
require "$control" '/run/secrets/praxis-control/tls\.key'
require "$control" 'scheme:[[:space:]]+HTTPS'
require "$source_owners" 'PRAXIS_LLM_GUARD_ENDPOINT'
if ! awk '
  /name: praxis-control/ { control = 1 }
  control && /app: praxis-node/ { node = 1 }
  control && /app: praxis-monitoring/ { monitoring = 1 }
  control && /app: praxis-prometheus/ { prometheus = 1 }
  control && /^---$/ { exit !(node && monitoring && prometheus) }
  END { exit !(control && node && monitoring && prometheus) }
' "$network_policy"; then
  echo "Node, Monitoring, or Prometheus ingress is missing from the Control NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-llm-guard/ { guard = 1 }
  guard && /app: praxis-llm-gateway/ { gateway = 1 }
  guard && /app: praxis-monitoring/ { monitoring = 1 }
  guard && /app: praxis-prometheus/ { prometheus = 1 }
  guard && /^---$/ { exit !(gateway && monitoring && prometheus) }
  END { exit !(guard && gateway && monitoring && prometheus) }
' "$network_policy"; then
  echo "Gateway, Monitoring, or Prometheus ingress is missing from the Guard NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-secret/ { secret = 1 }
  secret && /app: praxis-monitoring/ { monitoring = 1 }
  secret && /app: praxis-prometheus/ { prometheus = 1 }
  secret && /^---$/ { exit !(monitoring && prometheus) }
  END { exit !(secret && monitoring && prometheus) }
' "$network_policy"; then
  echo "Monitoring or Prometheus ingress is missing from the Secret NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-llm-usage/ { usage = 1 }
  usage && /app: praxis-monitoring/ { monitoring = 1 }
  usage && /app: praxis-prometheus/ { prometheus = 1 }
  usage && /^---$/ { exit !(monitoring && prometheus) }
  END { exit !(usage && monitoring && prometheus) }
' "$network_policy"; then
  echo "Monitoring or Prometheus ingress is missing from the Usage NetworkPolicy" >&2
  exit 1
fi
require "$control" '/run/config/praxis-control/node-connections.json'
require "$relay" '--identity-issuer'
require "$relay" '--identity-trust-bundle'
require "$relay" '--public-origin'
require "$relay" '--monitoring-token-file'
require "$relay" '/run/secrets/praxis-relay/monitoring-token'
reject "$relay" 'DOMAINRY_RELAY_SHARED_SECRET|shared-secret'
reject "$console" 'PRAXIS_CONTROL_ENDPOINT|PRAXIS_CONTROL_CONTEXT_KEY_FILE|praxis-control-context-key'
reject "$console" 'DOMAINRY_CODE_CONTROL_ENDPOINT|DOMAINRY_CODE_CONTEXT_KEY_FILE|IDENTITY_GLOBAL_APPLICATION_SERVICE_CREDENTIALS|domainry-runtime-code-event'
reject "$console" 'IDENTITY_TENANT_ID'
reject "$console" 'DOMAINRY_(MODEL|USAGE|SECRET|GUARD)_(TOKEN|ENDPOINT)'
require "$console" 'PRAXIS_IDENTITY_RUNTIME_ISSUER'
require "$console" 'PRAXIS_CONSOLE_SERVICE_TRUST_BUNDLE_FILE'
require "$console" '/run/config/praxis-identity/identity-jwks\.json'
reject "$console" 'IDENTITY_(SERVICE_ACCESS_TOKEN|APPLICATION_SERVICE_VERIFIER_ACCESS_TOKEN)|WORKLOAD_(PRIVATE_)?KEY'
reject "$source_owners" 'IDENTITY_SERVICE_ACCESS_TOKEN|caller_id|console-token|node-token|control-token'
require "$monitoring" 'name:[[:space:]]+praxis-prometheus'
require "$monitoring" 'command:[[:space:]]*\["/usr/local/bin/praxis-prometheus-scraper"\]'
require "$monitoring" 'PRAXIS_PROMETHEUS_SCRAPER_WORKLOAD_PRIVATE_KEY_FILE'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/control.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/console.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/identity.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/llm-gateway.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/secret.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/llm-usage.token'
require "$monitoring" '/run/secrets/praxis-prometheus/scrapes/llm-guard.token'
require "$monitoring" 'medium:[[:space:]]+Memory'
require "$monitoring" 'automountServiceAccountToken:[[:space:]]+false'
require "$monitoring" 'readOnlyRootFilesystem:[[:space:]]+true'
require "$monitoring" 'drop:[[:space:]]+\["ALL"\]'
reject "$monitoring" 'bearer_token:|credentials:[[:space:]]+[^[:space:]]'
reject "$monitoring" 'alertmanagers:|alertmanager-token'
render_monitoring_alertmanager \
  --set monitoring.prometheus.alertmanager.endpoint=https://alertmanager.ops.example.com \
  --set monitoring.prometheus.alertmanager.existingSecret=ops-alertmanager-prometheus \
  --set monitoring.prometheus.alertmanager.caConfigMap=ops-alertmanager-ca > "$document"
require "$document" 'api_version:[[:space:]]+v2'
require "$document" 'job_name:[[:space:]]+alertmanager'
require "$document" 'credentials_file:[[:space:]]+/run/secrets/praxis-alertmanager/token'
require "$document" 'secretName:[[:space:]]+"ops-alertmanager-prometheus"'
require "$document" 'ca_file:[[:space:]]+/run/config/praxis-alertmanager/ca\.crt'
require "$document" 'checksum/prometheus-config:'
reject "$document" 'insecure_skip_verify:[[:space:]]+true|follow_redirects:[[:space:]]+true|proxy_from_environment:[[:space:]]+true|bearer_token:|credentials:[[:space:]]+[^[:space:]]'
for bad_origin in http://alertmanager.ops.example.com https://alertmanager.ops.example.com:9093 https://user@alertmanager.ops.example.com https://alertmanager.ops.example.com/api; do
  if render_monitoring_alertmanager \
    --set-string "monitoring.prometheus.alertmanager.endpoint=$bad_origin" \
    --set monitoring.prometheus.alertmanager.existingSecret=ops-alertmanager-prometheus > "$document" 2>&1; then
    echo "invalid Alertmanager origin was accepted" >&2
    exit 1
  fi
  require "$document" 'alertmanager.endpoint must be a bare HTTPS origin'
done
if render_monitoring_alertmanager \
  --set monitoring.prometheus.alertmanager.endpoint=https://alertmanager.ops.example.com > "$document" 2>&1; then
  echo "Alertmanager delivery was configured without credentials" >&2
  exit 1
fi
require "$document" 'alertmanager.existingSecret is required'
require "$network_policy" 'name:[[:space:]]+praxis-prometheus'
require "$network_policy" 'policyTypes:[[:space:]]*$'
require "$network_policy" 'Egress'
require "$network_policy" 'cidr:[[:space:]]+203\.0\.113\.10/32'
require "$network_policy" 'port:[[:space:]]+443'
reject "$network_policy" "cidr:[[:space:]]+[\"']?(0\\.0\\.0\\.0/0|::/0)"
require "$source_owners" 'PRAXIS_LLM_GATEWAY_WORKLOAD_PRIVATE_KEY_FILE'
require "$source_owners" 'IDENTITY_BROWSER_APPLICATION_CREDENTIAL_FILE'
require "$source_owners" '/run/secrets/praxis-llm-gateway/browser-credential'
require "$source_owners" 'PRAXIS_LLM_USAGE_WORKLOAD_PRIVATE_KEY_FILE'
require "$source_owners" 'PRAXIS_SECRET_WORKLOAD_PRIVATE_KEY_FILE'
require "$source_owners" 'PRAXIS_IDENTITY_TRUST_BUNDLE_FILE'
require "$source_owners" 'PRAXIS_CONTROL_SERVICE_ENDPOINT'
require "$source_owners" 'DATABASE_DRIVER'
require "$source_owners" 'DATABASE_DSN'
reject "$source_owners" 'APP_DB_PATH|/var/lib/praxis-(llm-gateway/gateway|llm-usage/usage|secret/secret)\.db'
reject "$source_owners" 'PRAXIS_LLM_(GATEWAY|USAGE)_DATABASE_(DRIVER|DSN|SCHEMA|PATH)'
require "$guard" 'PRAXIS_LLM_GUARD_BROWSER_APPLICATION_CREDENTIAL_FILE'
require "$guard" '/run/secrets/praxis-llm-guard/browser-credential'
require "$identity" 'praxis-llm-guard=.*/api/guard/v1/auth/callback'
require "$identity" 'https://praxis-control:31900'
require "$identity" 'PRAXIS_IDENTITY_CONTROL_WORKLOAD_PRIVATE_KEY_FILE'
require "$identity" 'PRAXIS_IDENTITY_CONTROL_CA_FILE'
require "$identity" 'name: "praxis-control-public-ca"'
reject "$identity" 'secretName: "praxis-control-tls"'
require "$repository/tools/generate-development-identity.go" 'Audience: "praxis-identity", Grant: grant\{Resource: "resource_delegation", Action: "introspect"\}'
require "$repository/tools/generate-development-identity.go" 'Audience: "praxis-control", Grant: grant\{Resource: "permission_usage", Action: "read"\}'
require "$repository/tools/generate-development-identity.go" 'Audience: "praxis-monitoring", Grant: grant\{Resource: "permission_usage", Action: "read"\}'
for edge_config in "$repository/edge/Caddyfile" "$kubernetes_edge"; do
  reject "$edge_config" '/internal/iam/v1/permission-usages'
  require "$edge_config" '@identityManagement path /api/identity-management/v1/\*([[:space:]]|$)'
  for route in identityManagement control monitoring; do
    for header in Forwarded X-Forwarded-For X-Forwarded-Host X-Forwarded-Proto; do
      if ! awk -v route="@$route" -v header="$header" '
        $1 == "handle" && $2 == route { owner = 1; next }
        owner && /header_up/ && $NF == "-" header { found = 1; exit }
        owner && /^[[:space:]]*}/ { exit }
        END { exit !found }
      ' "$edge_config"; then
        echo "$route edge must remove $header in $edge_config" >&2
        exit 1
      fi
    done
  done
  reject "$edge_config" '/praxis/management/\*'
done
require "$kubernetes_edge" '/praxis/modules/praxis-llm-gateway/\*'
require "$kubernetes_edge" '/api/model-management/v1/\*'
require "$kubernetes_edge" '/api/model/v1/auth/\*'
require "$kubernetes_edge" 'reverse_proxy praxis-llm-gateway:31940'
require "$kubernetes_edge" '/praxis/modules/praxis-llm-guard/\*'
require "$kubernetes_edge" '/api/guard-management/v1/\*'
require "$kubernetes_edge" '/api/guard/v1/auth/\*'
require "$kubernetes_edge" 'reverse_proxy praxis-llm-guard:31930'
reject "$kubernetes_edge" '@sourceModules|header[[:space:]]+@sourceModules[[:space:]]+Cache-Control'
if ! awk '
  /name: praxis-edge/ { edge = 1 }
  edge && /app: praxis-llm-guard/ { guard = 1 }
  edge && /^---$/ { exit !(edge && guard) }
  END { exit !(edge && guard) }
' "$kubernetes_network_policy"; then
  echo "Guard egress is missing from the Edge NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-identity/ { identity = 1 }
  identity && /app: praxis-llm-guard/ { guard = 1 }
  identity && /^---$/ { exit !(identity && guard) }
  END { exit !(identity && guard) }
' "$kubernetes_network_policy"; then
  echo "Guard ingress is missing from the Identity NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-llm-guard/ { guard = 1 }
  guard && /app: praxis-edge/ { edge = 1 }
  guard && /app: praxis-monitoring/ { monitoring = 1 }
  guard && /app: praxis-prometheus/ { prometheus = 1 }
  guard && /^---$/ { exit !(edge && monitoring && prometheus) }
  END { exit !(guard && edge && monitoring && prometheus) }
' "$kubernetes_network_policy"; then
  echo "Edge, Monitoring, or Prometheus ingress is missing from the Guard NetworkPolicy" >&2
  exit 1
fi
if ! awk '
  /name: praxis-llm-gateway/ { gateway = 1 }
  gateway && /app: praxis-edge/ { edge = 1 }
  gateway && /app: praxis-monitoring/ { monitoring = 1 }
  gateway && /app: praxis-prometheus/ { prometheus = 1 }
  gateway && /^---$/ { exit !(edge && monitoring && prometheus) }
  END { exit !(gateway && edge && monitoring && prometheus) }
' "$kubernetes_network_policy"; then
  echo "Edge, Monitoring, or Prometheus ingress is missing from the Gateway NetworkPolicy" >&2
  exit 1
fi
require "$git_broker" 'DATABASE_DRIVER'
require "$git_broker" 'DATABASE_DSN'
reject "$git_broker" 'APP_DB_PATH|/var/lib/praxis-git-broker/broker\.db'
require "$git_broker" 'PRAXIS_GIT_BROKER_WORKLOAD_KEY_ID'
require "$git_broker" 'PRAXIS_GIT_BROKER_WORKLOAD_PRIVATE_KEY_FILE'
require "$git_broker" 'PRAXIS_IDENTITY_RUNTIME_ISSUER'
require "$git_broker" 'PRAXIS_IDENTITY_TRUST_BUNDLE_FILE'
require "$git_broker" 'PRAXIS_CONTROL_SERVICE_ENDPOINT'
require "$git_broker" 'PRAXIS_SECRET_ENDPOINT'
require "$git_broker" 'PRAXIS_GIT_BROKER_PUBLIC_ORIGIN'
require "$git_broker" 'PRAXIS_GIT_BROKER_ALLOWED_PRIVATE_HOSTS'
require "$git_broker" 'automountServiceAccountToken:[[:space:]]+false'
require "$git_broker" 'readOnlyRootFilesystem:[[:space:]]+true'
require "$git_broker" 'drop:[[:space:]]+\["ALL"\]'
reject "$git_broker" 'PRAXIS_GIT_BROKER_DEVELOPMENT_PUBLIC_HOST|IDENTITY_SERVICE_ACCESS_TOKEN|serviceAccountName:'
require "$guard" 'DATABASE_DRIVER'
require "$guard" 'DATABASE_DSN'
reject "$guard" 'APP_DB_PATH'

if ! awk '
  /name: praxis-git-broker/ { broker = 1 }
  broker && /^---$/ { exit }
  broker { print }
' "$kubernetes_network_policy" | grep -Fq 'app: praxis-edge'; then
  echo "Git Broker ingress is not restricted to the HTTPS Edge" >&2
  exit 1
fi

if awk '
  /name: praxis-git-broker/ { broker = 1 }
  broker && /^---$/ { exit }
  broker { print }
' "$kubernetes_network_policy" | grep -Eq 'app: praxis-(node|runtime|control|secret|llm-gateway)'; then
  echo "Git Broker NetworkPolicy permits a direct service bypass" >&2
  exit 1
fi

if awk '
  /name: praxis-control/ { control = 1 }
  control && /^---$/ { exit }
  control { print }
' "$kubernetes_network_policy" | grep -Fq 'app: praxis-git-broker'; then
  echo "Git Broker bypasses the HTTPS Edge in the Control NetworkPolicy" >&2
  exit 1
fi

if awk '
  /name: praxis-secret/ { secret = 1 }
  secret && /^---$/ { exit }
  secret { print }
' "$kubernetes_network_policy" | grep -Fq 'app: praxis-git-broker'; then
  echo "Git Broker bypasses the HTTPS Edge in the Secret NetworkPolicy" >&2
  exit 1
fi

if awk '
  /name: praxis-control/ { control = 1 }
  control && /^---$/ { exit }
  control { print }
' "$network_policy" | grep -Fq 'app: praxis-llm-gateway'; then
  echo "Gateway bypasses the HTTPS Edge in the Control NetworkPolicy" >&2
  exit 1
fi

if ! grep -Fq 'Audience: "praxis-control", Grant: grant{Resource: "runtime_workspace", Action: "resolve"}' "$repository/tools/generate-development-identity.go"; then
  echo "Gateway Runtime Workspace permission is missing from generated workload identity" >&2
  exit 1
fi

if ! grep -Fq '{ApplicationKey: "praxis-secret", Permissions: append(catalogPermissions(),' "$repository/tools/generate-development-identity.go"; then
  echo "Secret Runtime Workspace permission is missing from generated workload identity" >&2
  exit 1
fi

require "$kubernetes_control" 'serviceAccountName:[[:space:]]+praxis-control-runtime-driver'
require "$kubernetes_control" 'expirationSeconds:[[:space:]]+600'
require "$kubernetes_control" 'audience:[[:space:]]+https://kubernetes.default.svc'
require "$kubernetes_control" 'PRAXIS_CONTROL_RUNTIME_ACCESS_KEY_FILE'
require "$kubernetes_control" 'PRAXIS_CONTROL_RUNTIME_IDENTITY_ENDPOINT'
require "$kubernetes_control" 'PRAXIS_CONTROL_KUBERNETES_GATEWAY_NAMESPACE'
require "$kubernetes_control" 'PRAXIS_CONTROL_KUBERNETES_CLUSTER_ISOLATION_PROFILE'
require "$kubernetes_control" 'gke-dataplane-v2-workload-identity'
require "$kubernetes_control" 'PRAXIS_CONTROL_KUBERNETES_EGRESS_PROXY_ADDRESS'
require "$kubernetes_control" '10.96.0.30'
require "$kubernetes_control" 'PRAXIS_CONTROL_KUBERNETES_RUNTIME_NODE_SELECTOR_KEY'
require "$kubernetes_control" 'PRAXIS_CONTROL_KUBERNETES_RUNTIME_TOLERATION_KEY'
require "$kubernetes_control" 'PRAXIS_RUNTIME_GATEWAY_PUBLIC_ORIGIN'
require "$kubernetes_edge" '@runtimeGateway path /api/runtime/v1/runtimes/\*'
require "$kubernetes_edge" 'praxis-runtime-gateway\.praxis-runtimes\.svc:32110'
require "$kubernetes_edge" 'header_up -Authorization'
require "$kubernetes_edge" 'header_up -Cookie'
require "$kubernetes_edge" '@controlService path /api/control-service/v1/\*'
require "$kubernetes_edge" 'reverse_proxy https://praxis-control:31900'
require "$kubernetes_edge" 'tls_trust_pool file /run/config/praxis-control/ca\.crt'
reject "$kubernetes_edge" '/internal/artifacts|/v1/nodes'
require "$kubernetes_edge" '@gitBroker path /api/git/v1/\*'
require "$kubernetes_edge" 'praxis-git-broker:31950'
require "$kubernetes_edge" 'header_up -X-Forwarded-For'
require "$kubernetes_runtime" 'pod-security.kubernetes.io/enforce:[[:space:]]+restricted'
require "$kubernetes_runtime" 'kind:[[:space:]]+ValidatingAdmissionPolicy'
require "$kubernetes_runtime" 'failurePolicy:[[:space:]]+Fail'
require "$kubernetes_runtime" 'validationActions:[[:space:]]+\[Deny\]'
require "$kubernetes_runtime" 'praxis.io/runtime-namespace:[[:space:]]+"true"'
require "$kubernetes_runtime" 'praxis.io/cluster-isolation-profile:[[:space:]]+"gke-dataplane-v2-workload-identity"'
require "$kubernetes_runtime" 'praxis.io.node-restriction.kubernetes.io/cluster-isolation-profile'
require "$kubernetes_runtime" 'Praxis Runtime must use the dedicated tainted node pool and attested cluster isolation profile'
require "$kubernetes_runtime" 'Praxis Runtime host, service identity, DNS, or RuntimeClass isolation is invalid'
require "$kubernetes_runtime" 'clusterIP:[[:space:]]+"10.96.0.30"'
require "$kubernetes_runtime" "dnsPolicy == 'None'"
require "$kubernetes_runtime" "nameservers\[0\] == '127.0.0.1'"
require "$kubernetes_runtime" 'automountServiceAccountToken:[[:space:]]+false'
require "$kubernetes_runtime" 'resources:[[:space:]]+\["pods/exec"\]'
require "$kubernetes_runtime" 'resourceNames:[[:space:]]+\["praxis-runtime-egress-policy"\]'
require "$kubernetes_runtime" 'verbs:[[:space:]]+\["get", "update"\]'
require "$kubernetes_runtime" 'ghcr.io/domainry/praxis-node@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
require "$kubernetes_runtime" '--public-policy-file'
require "$kubernetes_runtime" 'name:[[:space:]]+praxis-runtime-gateway'
require "$kubernetes_runtime" '--runtime-namespace'
require "$kubernetes_runtime" 'port:[[:space:]]+32110'
require "$kubernetes_runtime" 'port:[[:space:]]+3000'
require "$kubernetes_runtime" 'readOnlyRootFilesystem:[[:space:]]+true'
require "$kubernetes_runtime" 'drop:[[:space:]]+\["ALL"\]'
require "$kubernetes_runtime" '169\.254\.0\.0/16'
require "$kubernetes_runtime" '168\.63\.129\.16/32'
require "$kubernetes_runtime" '10\.0\.0\.0/8'
reject "$kubernetes_runtime" 'resources:[[:space:]]+\["secrets"\]|verbs:[[:space:]]+\["\*"\]|hostPath:|imagePullSecrets:'
reject "$kubernetes_network_policy" 'name:[[:space:]]+praxis-node'

echo "Praxis Runtime deployment boundaries verified"
