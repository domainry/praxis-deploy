#!/usr/bin/env sh
set -eu

manifest=${1:?usage: export.sh <release-manifest.json> [bundle.tar]}
output=${2:-praxis-code-offline-bundle.tar}
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
manifest_directory=$(cd "$(dirname "$manifest")" && pwd)
repository=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

"$repository/verify-release-set.sh" "$manifest"

cp "$manifest" "$temporary/release-manifest.json"
sbom_files=""
for sbom in $(jq -r '.sboms[] | .file' "$manifest"); do
  case "$sbom" in
    *[!A-Za-z0-9._-]*|'') echo "Invalid SBOM file name: $sbom" >&2; exit 1 ;;
  esac
  cp "$manifest_directory/$sbom" "$temporary/$sbom"
  sbom_files="$sbom_files $sbom"
done
"$repository/render-release-environment.sh" "$manifest" > "$temporary/versions.env"

set --
for image in $(jq -r '.images.identity, .images.control, .images.guard, .images.model, .images.gitBroker, .images.node, .images.console, .images.monitoring, .images.relay, .images.runtime, .images.secret, .images.usage, .images.prometheus' "$manifest"); do
  docker pull "$image"
  set -- "$@" "$image"
done
docker save --output "$temporary/images.tar" "$@"
tar -cf "$output" -C "$temporary" release-manifest.json versions.env images.tar $sbom_files
echo "Offline bundle created: $output"
