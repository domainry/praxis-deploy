variable "VERSION" {
  default = "0.1.4"
}

variable "PRAXIS_REGISTRY" {
  default = "ghcr.io/domainry"
}

group "default" {
  targets = ["identity", "control", "guard", "model", "git-broker", "node", "console", "monitoring", "relay", "runtime", "secret", "usage", "prometheus"]
}

target "identity" {
  context = "../praxis-identity"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-identity:${VERSION}"]
}

target "guard" {
  context = "../praxis-llm-guard"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-llm-guard:${VERSION}"]
}

target "control" {
  context = "../praxis-control"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-control:${VERSION}"]
}

target "model" {
  context = "../praxis-llm-gateway"
  dockerfile = "Containerfile"
  tags = ["ghcr.io/domainry/praxis-llm-gateway:${VERSION}"]
}

target "git-broker" {
  context = "../praxis-git-broker"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-git-broker:${VERSION}"]
}

target "node" {
  context = "../praxis-node"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-node:${VERSION}"]
}

target "console" {
  context = "../praxis-console"
  dockerfile = "Containerfile"
  secret = ["id=github_token,env=GITHUB_TOKEN"]
  args = {
    PRAXIS_CONSOLE_VERSION = "${VERSION}"
  }
  tags = ["ghcr.io/domainry/praxis-console:${VERSION}"]
}

target "monitoring" {
  context = "../praxis-monitoring"
  dockerfile = "Containerfile"
  tags = ["ghcr.io/domainry/praxis-monitoring:${VERSION}"]
}

target "relay" {
  context = "../praxis-relay"
  dockerfile = "deploy/Containerfile"
  tags = ["ghcr.io/domainry/praxis-relay:${VERSION}"]
}

target "runtime" {
  contexts = { verdent-enterprise = "../verdent-private/verdent-deck/packages/agent-base/artifacts/bin" }
  context = "../praxis-code"
  dockerfile = "deploy/runtime/Containerfile"
  args = {
    PRAXIS_CODE_VERSION = "${VERSION}"
  }
  tags = ["ghcr.io/domainry/praxis-code-runtime:${VERSION}"]
}

target "secret" {
  context = "../praxis-secret"
  dockerfile = "Containerfile"
  tags = ["ghcr.io/domainry/praxis-secret:${VERSION}"]
}

target "usage" {
  context = "../praxis-llm-usage"
  dockerfile = "Containerfile"
  tags = ["ghcr.io/domainry/praxis-llm-usage:${VERSION}"]
}

target "prometheus" {
  context = "."
  dockerfile = "deploy/prometheus/Containerfile"
  tags = ["${PRAXIS_REGISTRY}/praxis-prometheus:${VERSION}"]
}
