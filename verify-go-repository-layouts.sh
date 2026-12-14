#!/bin/sh
set -eu

repository=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
projects_root=${PRAXIS_PROJECTS_ROOT:-$(dirname "$repository")}

fail() {
  echo "Praxis Go repository layout gate: $1" >&2
  exit 1
}

verify_service() {
  name=$1
  allowed_commands=$2
  root="$projects_root/$name"
  backend="$root/backend"

  test -d "$root" || fail "$name repository is missing"
  test -f "$backend/go.mod" || fail "$name must have backend/go.mod"
  test -f "$backend/cmd/runtime/main.go" || fail "$name must have backend/cmd/runtime/main.go"
  test ! -e "$root/go.mod" || fail "$name cannot keep a root go.mod"
  test ! -e "$root/go.sum" || fail "$name cannot keep a root go.sum"
  test ! -e "$root/cmd" || fail "$name cannot keep a root cmd directory"
  test ! -e "$root/internal" || fail "$name cannot keep a root internal directory"
  test ! -e "$root/go.work" || fail "$name cannot use go.work"
  test ! -d "$root/vendor" || fail "$name cannot vendor dependencies"
  test ! -e "$backend/go.work" || fail "$name backend cannot use go.work"
  test ! -d "$backend/vendor" || fail "$name backend cannot vendor dependencies"

  first_line=$(sed -n '1p' "$backend/go.mod")
  test "$first_line" = "module github.com/domainry/$name" || fail "$name module path is $first_line"
  if grep -Eq '^[[:space:]]*replace[[:space:]]' "$backend/go.mod"; then
    fail "$name cannot use replace directives"
  fi

  for entry in "$backend"/*; do
    test -e "$entry" || continue
    base=${entry##*/}
    case "$base" in
      cmd|internal|go.mod|go.sum|model.json) ;;
      *) fail "$name backend contains forbidden top-level entry $base" ;;
    esac
  done

  for command in "$backend/cmd"/*; do
    test -d "$command" || continue
    command_name=${command##*/}
    case " $allowed_commands " in
      *" $command_name "*) ;;
      *) fail "$name contains undeclared command $command_name" ;;
    esac
  done
}

verify_sdk() {
  name=$1
  root="$projects_root/$name"

  test -f "$root/go.mod" || fail "$name SDK must have a root go.mod"
  test ! -e "$root/backend/go.mod" || fail "$name SDK cannot contain a second backend module"
  test ! -e "$root/go.work" || fail "$name SDK cannot use go.work"
  test ! -d "$root/vendor" || fail "$name SDK cannot vendor dependencies"
  first_line=$(sed -n '1p' "$root/go.mod")
  test "$first_line" = "module github.com/domainry/$name" || fail "$name SDK module path is $first_line"
  if grep -Eq '^[[:space:]]*replace[[:space:]]' "$root/go.mod"; then
    fail "$name SDK cannot use replace directives"
  fi
}

verify_service praxis-console "runtime module-catalog-sign"
verify_service praxis-control "runtime"
verify_service praxis-git-broker "runtime"
verify_service praxis-identity "runtime"
verify_service praxis-llm-gateway "runtime"
verify_service praxis-llm-usage "runtime"
verify_service praxis-monitoring "runtime scrape-credentials"
verify_service praxis-secret "runtime"

verify_sdk praxis-identity-sdk
verify_sdk praxis-sdk
