#!/bin/sh
set -eu

repository=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
projects_root=${PRAXIS_PROJECTS_ROOT:-$(dirname "$repository")}
git_dependency_registry="$repository/release-git-dependencies.tsv"

fail() {
  echo "Praxis source dependency gate: $1" >&2
  exit 1
}

verify_no_local_dependency_sources() {
  name=$1
  root=$2

  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    \( -type f -name go.work -print \) -o \
    \( -type f -name .gitmodules -print \) -o \
    \( -type f \( -name '*.min.js' -o -name '*.min.css' \) -print \) -o \
    \( -type d -name vendor -print \) |
    while IFS= read -r forbidden; do
      fail "$name contains forbidden local dependency source at $forbidden"
    done

  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    \( -type f -name package.json -print \) |
    while IFS= read -r manifest; do
      if rg -n '"[^"]+"[[:space:]]*:[[:space:]]*"(file:|link:|portal:|patch:)' "$manifest" >/dev/null; then
        fail "$name contains a local Node dependency in $manifest"
      fi
      if rg -n '"[^"]+"[[:space:]]*:[[:space:]]*"workspace:(/|\.\.?/)' "$manifest" >/dev/null; then
        fail "$name contains a cross-repository Node workspace dependency in $manifest"
      fi
    done

  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    \( -type f \( -name pnpm-workspace.yaml -o -name pnpm-workspace.yml \) -print \) |
    while IFS= read -r workspace; do
      if rg -n "^[[:space:]]*-[[:space:]]*['\"]?(\.\./|/)" "$workspace" >/dev/null; then
        fail "$name contains a workspace package outside its repository in $workspace"
      fi
    done
}

verify_go_repository() {
  name=$1
  root="$projects_root/$name"

  test -d "$root" || fail "$name repository is missing"
  verify_no_local_dependency_sources "$name" "$root"
  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    -name go.mod -type f -print |
    while IFS= read -r manifest; do
      if grep -Eq '^[[:space:]]*replace[[:space:]]' "$manifest"; then
        fail "$name contains a replace directive in $manifest"
      fi
    done
}

verify_rust_repository() {
  name=$1
  root="$projects_root/$name"

  test -f "$root/Cargo.toml" || fail "$name must have a root Cargo.toml"
  verify_no_local_dependency_sources "$name" "$root"
  if rg -n 'git[[:space:]]*=[[:space:]]*"file:' "$root" -g Cargo.toml --glob '!**/.hermit/**' --glob '!**/target/**' >/dev/null; then
    fail "$name cannot use file Git dependencies"
  fi

  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    -name Cargo.toml -type f -print |
    while IFS= read -r manifest; do
      rg -n '^[^#]*git[[:space:]]*=[[:space:]]*"' "$manifest" |
        while IFS= read -r declaration; do
          if printf '%s\n' "$declaration" | grep -Eq '(^|[,[:space:]])(tag|branch)[[:space:]]*='; then
            fail "$name Git dependency must not use a tag or branch in $manifest"
          fi
          url=$(printf '%s\n' "$declaration" | sed -n 's/.*git[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p')
          revision=$(printf '%s\n' "$declaration" | sed -n 's/.*rev[[:space:]]*=[[:space:]]*"\([0-9a-f]*\)".*/\1/p')
          printf '%s\n' "$url" | grep -Eq '^https://github\.com/[^/]+/[^/]+$' ||
            fail "$name Git dependency must use a canonical HTTPS GitHub repository in $manifest"
          printf '%s\n' "$revision" | grep -Eq '^[0-9a-f]{40}$' ||
            fail "$name Git dependency must pin a full 40-character commit in $manifest"
          registry_entry=$(awk -F '\t' -v url="$url" -v revision="$revision" \
            '$1 == url && $2 == revision { print $3 "\t" $4 "\t" $5; found = 1 } END { if (!found) exit 1 }' \
            "$git_dependency_registry") ||
            fail "$name Git dependency $url@$revision has no reviewed registry entry"
          expiry=$(printf '%s\n' "$registry_entry" | awk -F '\t' '{ print $2 }')
          today=$(date -u +%F)
          test "$expiry" = "$today" || test "$expiry" \> "$today" ||
            fail "$name Git dependency $url@$revision review expired on $expiry"
        done
    done

  find "$root" \
    \( -type d \( -name .git -o -name .hermit -o -name node_modules -o -name target \) -prune \) -o \
    -name Cargo.toml -type f -print |
    while IFS= read -r manifest; do
      manifest_directory=${manifest%/*}
      sed -n 's/.*path[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$manifest" |
        while IFS= read -r relative_path; do
          relative_parent=${relative_path%/*}
          if test "$relative_parent" = "$relative_path"; then
            relative_parent=.
          fi
          resolved_parent=$(CDPATH= cd -- "$manifest_directory/$relative_parent" 2>/dev/null && pwd -P) ||
            fail "$name has an unresolved Cargo path $relative_path in $manifest"
          case "$resolved_parent/" in
            "$root/"*) ;;
            *) fail "$name Cargo path $relative_path escapes its repository in $manifest" ;;
          esac
        done
    done
}

for repository_name in \
  praxis-console praxis-control praxis-git-broker praxis-identity praxis-identity-sdk \
  praxis-llm-gateway praxis-llm-usage praxis-monitoring praxis-sdk praxis-secret; do
  verify_go_repository "$repository_name"
done

for repository_name in praxis-code praxis-llm-guard praxis-node praxis-protocol praxis-relay; do
  verify_rust_repository "$repository_name"
done

if rg -n 'AutoVisualiser|autovisualiser' \
  "$projects_root/praxis-code/crates/goose-mcp" \
  "$projects_root/praxis-code/crates/goose-cli" \
  --glob '!**/target/**' >/dev/null; then
  fail "praxis-code cannot restore the removed Auto Visualiser browser execution surface"
fi

if rg -n 'ComputerController|computercontroller|computer-controller' \
  "$projects_root/praxis-code/crates/goose-mcp" \
  "$projects_root/praxis-code/crates/goose-cli" \
  --glob '!**/target/**' >/dev/null; then
  fail "praxis-code cannot restore the removed Computer Controller execution surface"
fi

protocol_go="$projects_root/praxis-protocol/go/go.mod"
test -f "$protocol_go" || fail "praxis-protocol Go SDK module is missing"
test "$(sed -n '1p' "$protocol_go")" = "module github.com/domainry/praxis-protocol/go/v9" ||
  fail "praxis-protocol Go SDK module path is invalid"
if grep -Eq '^[[:space:]]*replace[[:space:]]' "$protocol_go"; then
  fail "praxis-protocol Go SDK cannot use replace directives"
fi
