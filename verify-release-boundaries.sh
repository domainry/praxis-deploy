#!/bin/sh
set -eu

repository=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

fail() {
  echo "Praxis release boundary gate: $1" >&2
  exit 1
}

require() {
  file=$1
  pattern=$2
  message=$3
  grep -Eq -- "$pattern" "$file" || fail "$message"
}

reject() {
  file=$1
  pattern=$2
  message=$3
  if grep -Eq -- "$pattern" "$file"; then
    fail "$message"
  fi
}

for script in \
  release-images.sh render-release-environment.sh upgrade.sh \
  verify-release-set.sh verify-release-vulnerabilities.sh \
  offline/export.sh offline/import.sh; do
  test -x "$repository/$script" || fail "$script must be executable"
done

bash -n "$repository/release-images.sh" "$repository/upgrade.sh"
sh -n \
  "$repository/render-release-environment.sh" \
  "$repository/verify-release-set.sh" \
  "$repository/verify-release-vulnerabilities.sh" \
  "$repository/offline/export.sh" \
  "$repository/offline/import.sh"

vulnerability_gate="$repository/verify-release-vulnerabilities.sh"
release_script="$repository/release-images.sh"
release_set_gate="$repository/verify-release-set.sh"
offline_import="$repository/offline/import.sh"

require "$vulnerability_gate" '--audit-level=info' \
  "npm audit must fail from Info severity"
reject "$vulnerability_gate" '--audit-level=(low|moderate|high|critical)' \
  "npm audit cannot use a severity threshold above Info"

require "$release_script" 'scan_sbom_zero_vulnerabilities' \
  "release images must use the zero-vulnerability SBOM gate"
require "$release_script" 'length == 0' \
  "Grype output must contain zero matches"
reject "$release_script" '--fail-on[[:space:]]+(negligible|low|medium|high|critical)' \
  "severity-only Grype thresholds can miss vulnerabilities with unknown severity"
require "$release_script" 'docker pull "\$\{immutable_reference\}"' \
  "final SBOMs must be generated from immutable registry references"
require "$release_script" 'verify-release-set.sh.*temporary_manifest' \
  "the release set must be verified before publication"

require "$release_set_gate" '\$sboms\[\$key\]\.image == \$images\[\$key\]' \
  "every SBOM must bind the exact image digest"
require "$release_set_gate" 'unique \| length' \
  "release images and SBOM files must be unique"
require "$release_set_gate" 'workspacePath: "/workspaces"' \
  "runtime release invariants must be closed"

require "$offline_import" 'cmp -s.*expected-versions\.env.*versions\.env' \
  "offline versions.env must match the release manifest"
require "$offline_import" 'may contain only regular files' \
  "offline bundles must reject links and special files"
require "$offline_import" 'archive-sboms\.txt.*manifest-sboms\.txt' \
  "offline SBOM entries must exactly match the release manifest"
require "$offline_import" 'docker image inspect "\$image"' \
  "offline imports must bind loaded images to manifest digests"

echo "Praxis release boundary gate passed"
