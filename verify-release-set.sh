#!/bin/sh
set -eu

manifest=${1:?usage: verify-release-set.sh <release-manifest.json>}
manifest_directory=$(CDPATH= cd -- "$(dirname -- "$manifest")" && pwd)

command -v jq >/dev/null 2>&1
command -v shasum >/dev/null 2>&1

test -f "$manifest"
test ! -L "$manifest"
manifest_size=$(wc -c < "$manifest" | tr -d '[:space:]')
test "$manifest_size" -le 1048576

jq -e '
  .images as $images
  | .sboms as $sboms
  | ["identity", "control", "guard", "model", "gitBroker", "node", "console", "monitoring", "relay", "runtime", "secret", "usage", "prometheus"] as $keys
  | ((keys | sort) == (["images", "protocolVersion", "runtime", "sboms", "version"] | sort))
    and (($images | keys | sort) == ($keys | sort))
    and (($sboms | keys | sort) == ($keys | sort))
    and (($images | [.[]] | unique | length) == ($keys | length))
    and (($sboms | [.[] .file] | unique | length) == ($keys | length))
    and (($sboms | [.[] .sha256] | unique | length) == ($keys | length))
    and all($keys[]; . as $key
      | ($images[$key] | type == "string" and test("^[a-z0-9]+([._-][a-z0-9]+)*(:[0-9]+)?(/[a-z0-9]+([._-][a-z0-9]+)*)+(:[A-Za-z0-9_][A-Za-z0-9._-]{0,127})?@sha256:[0-9a-f]{64}$"))
      and (($sboms[$key] | keys | sort) == (["file", "image", "sha256"] | sort))
      and ($sboms[$key].image == $images[$key])
      and ($sboms[$key].file | type == "string" and test("^[A-Za-z0-9][A-Za-z0-9._-]*[.]cdx[.]json$"))
      and ($sboms[$key].sha256 | type == "string" and test("^[0-9a-f]{64}$")))
    and (.version | type == "string" and test("^[A-Za-z0-9._-]+$"))
    and (.protocolVersion | type == "string" and test("^[0-9]+[.][0-9]+[.][0-9]+$"))
    and (.runtime == {workspacePath: "/workspaces", servicePort: 3000, uid: 10001, gid: 10001})
' "$manifest" >/dev/null

tab=$(printf '\t')
while IFS="$tab" read -r sbom_image sbom_file expected_sha256; do
  case "$sbom_file" in
    *[!A-Za-z0-9._-]*|'') echo "Invalid SBOM file name: $sbom_file" >&2; exit 1 ;;
  esac
  sbom_path="$manifest_directory/$sbom_file"
  test -f "$sbom_path"
  test ! -L "$sbom_path"
  sbom_size=$(wc -c < "$sbom_path" | tr -d '[:space:]')
  test "$sbom_size" -le 134217728
  actual_sha256=$(shasum -a 256 "$sbom_path" | awk '{print $1}')
  if test "$actual_sha256" != "$expected_sha256"; then
    echo "SBOM checksum mismatch: $sbom_file" >&2
    exit 1
  fi
  jq -e --arg image "$sbom_image" '
    .bomFormat == "CycloneDX"
    and (.specVersion | type == "string" and length > 0)
    and (.components | type == "array" and length > 0)
    and (.metadata.component.name | type == "string" and length > 0)
    and ($image | test("@sha256:[0-9a-f]{64}$"))
  ' "$sbom_path" >/dev/null
done <<EOF
$(jq -r '.sboms[] | [.image, .file, .sha256] | @tsv' "$manifest")
EOF
