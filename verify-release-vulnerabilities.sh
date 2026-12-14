#!/bin/sh
set -eu

repository=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
projects_root=${PRAXIS_PROJECTS_ROOT:-$(dirname "$repository")}

fail() {
  echo "Praxis release vulnerability gate: $1" >&2
  exit 1
}

for tool in cargo-deny govulncheck npm; do
  command -v "$tool" >/dev/null 2>&1 || fail "required scanner $tool is not installed"
done

scan_rust_repository() {
  name=$1
  root="$projects_root/$name"

  test -f "$root/Cargo.lock" || fail "$name Cargo.lock is missing"
  test -f "$root/deny.toml" || fail "$name deny.toml is missing"
  echo "Scanning Rust lockfile: $name"
  python3 - "$root/deny.toml" <<'PY' || fail "$name deny.toml advisory exception metadata or expiry gate failed"
import datetime, re, sys, tomllib
data = tomllib.load(open(sys.argv[1], "rb"))
today = datetime.date.today()
for item in data.get("advisories", {}).get("ignore", []):
    reason = item.get("reason", "") if isinstance(item, dict) else ""
    m_owner = re.search(r"owner=([a-z0-9-]+)", reason)
    m_plan = re.search(r"plan=([a-z0-9-]+)", reason)
    m_exp = re.search(r"expires=(\d{4}-\d{2}-\d{2})", reason)
    if not (m_owner and m_plan and m_exp):
        sys.exit(f"Advisory ignore missing owner/plan/expires: {item}")
    exp_date = datetime.date.fromisoformat(m_exp.group(1))
    if exp_date < today:
        sys.exit(f"Advisory ignore expired on {exp_date}: {item}")
PY
  (CDPATH= cd -- "$root" && cargo deny check advisories)
}

scan_go_module() {
  module=$1
  echo "Scanning Go module: $module"
  (CDPATH= cd -- "$module" && GOWORK=off GOTOOLCHAIN=go1.27.5 govulncheck ./...)
}

scan_npm_lockfile() {
  lockfile=$1
  package_root=${lockfile%/*}

  test -f "$package_root/package.json" || fail "$lockfile has no package.json"
  echo "Scanning npm lockfile: $lockfile"
  (
    CDPATH= cd -- "$package_root"
    npm audit \
      --package-lock-only \
      --ignore-scripts \
      --audit-level=info \
      --registry=https://registry.npmjs.org ||
    (sleep 2 && npm audit \
      --package-lock-only \
      --ignore-scripts \
      --audit-level=info \
      --registry=https://registry.npmjs.org)
  )
}

for name in praxis-code praxis-llm-guard praxis-node praxis-protocol praxis-relay; do
  scan_rust_repository "$name"
done

for name in \
  praxis-console praxis-control praxis-git-broker praxis-identity praxis-identity-sdk \
  praxis-llm-gateway praxis-llm-usage praxis-monitoring praxis-protocol praxis-sdk praxis-secret; do
  root="$projects_root/$name"
  test -d "$root" || fail "$name repository is missing"
  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    -name go.mod -type f -print |
    while IFS= read -r manifest; do
      scan_go_module "${manifest%/*}"
    done
done

for name in \
  praxis-code praxis-console praxis-control praxis-identity praxis-llm-gateway \
  praxis-llm-guard praxis-llm-usage praxis-monitoring praxis-protocol praxis-secret; do
  root="$projects_root/$name"
  test -d "$root" || fail "$name repository is missing"
  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target -o -name documentation -o -name ui \) -prune \) -o \
    -name package-lock.json -type f -print |
    while IFS= read -r lockfile; do
      scan_npm_lockfile "$lockfile"
    done
done
