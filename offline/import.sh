#!/usr/bin/env sh
set -eu

archive=${1:?usage: import.sh <praxis-code-offline-bundle.tar> [output-directory]}
output=${2:-praxis-code-offline}
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
repository=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

entries=$(tar -tf "$archive")
duplicates=$(printf '%s\n' "$entries" | LC_ALL=C sort | uniq -d)
if [ -n "$duplicates" ]; then
  echo "Offline bundle contains duplicate entries" >&2
  exit 1
fi
if tar -tvf "$archive" | awk 'substr($1, 1, 1) != "-" { unsafe = 1 } END { exit !unsafe }'; then
  echo "Offline bundle may contain only regular files" >&2
  exit 1
fi
printf '%s\n' "$entries" | while IFS= read -r entry; do
  case "$entry" in
    release-manifest.json|versions.env|images.tar) ;;
    *.cdx.json)
      case "$entry" in
        *[!A-Za-z0-9._-]*|'') echo "Offline bundle contains an unsafe SBOM name: $entry" >&2; exit 1 ;;
      esac
      ;;
    *) echo "Offline bundle contains an unsafe or unknown entry: $entry" >&2; exit 1 ;;
  esac
done
tar -xf "$archive" -C "$temporary"
for required in release-manifest.json versions.env images.tar; do
  test -f "$temporary/$required"
  test ! -L "$temporary/$required"
done
"$repository/verify-release-set.sh" "$temporary/release-manifest.json"
printf '%s\n' "$entries" | sed -n '/[.]cdx[.]json$/p' | LC_ALL=C sort > "$temporary/archive-sboms.txt"
jq -r '.sboms[] | .file' "$temporary/release-manifest.json" | LC_ALL=C sort > "$temporary/manifest-sboms.txt"
if ! cmp -s "$temporary/archive-sboms.txt" "$temporary/manifest-sboms.txt"; then
  echo "Offline bundle SBOM entries do not exactly match its release manifest" >&2
  exit 1
fi
"$repository/render-release-environment.sh" "$temporary/release-manifest.json" > "$temporary/expected-versions.env"
if ! cmp -s "$temporary/expected-versions.env" "$temporary/versions.env"; then
  echo "Offline bundle versions.env does not match its release manifest" >&2
  exit 1
fi
docker load --input "$temporary/images.tar"
for image in $(jq -r '.images[]' "$temporary/release-manifest.json"); do
  if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "Offline image archive does not contain the manifest-bound image: $image" >&2
    exit 1
  fi
done
mkdir -p "$output"
cp "$temporary/release-manifest.json" "$output/release-manifest.json"
cp "$temporary/expected-versions.env" "$output/versions.env"
for sbom in $(jq -r '.sboms[] | .file' "$temporary/release-manifest.json"); do
  cp "$temporary/$sbom" "$output/$sbom"
done
echo "Images and immutable release metadata imported into: $output"
