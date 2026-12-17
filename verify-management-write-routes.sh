#!/bin/sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
projects_dir=$(CDPATH= cd -- "$script_dir/.." && pwd)
matrix="$script_dir/management-write-route-matrix.psv"

fail() {
  printf '%s\n' "management write route gate: $*" >&2
  exit 1
}

assert_source_count() {
  expected=$1
  pattern=$2
  source=$3
  actual=$(rg -o -e "$pattern" "$source" | wc -l | tr -d '[:space:]')
  [ "$actual" -eq "$expected" ] || fail "$source exposes $actual matching management mutations, want $expected"
}

assert_source_range_count() {
  expected=$1
  start=$2
  end=$3
  pattern=$4
  source=$5
  actual=$(sed -n "/^func $start/,/^func $end/p" "$source" | rg -o -e "$pattern" | wc -l | tr -d '[:space:]')
  [ "$actual" -eq "$expected" ] || fail "$source function $start exposes $actual matching management mutations, want $expected"
}

[ -f "$matrix" ] || fail "matrix is missing"

header=$(sed -n '1p' "$matrix")
[ "$header" = 'service|route_key|method|public_route|source_policy|tenant_scope|enforcement|source|source_anchor' ] || fail "matrix header is invalid"

awk -F '|' '
  NR == 1 { next }
  NF != 9 { printf "matrix line %d has %d fields, want 9\n", NR, NF > "/dev/stderr"; failed = 1; next }
  {
    for (column = 1; column <= 9; column++) {
      if ($column == "") {
        printf "matrix line %d has an empty field\n", NR > "/dev/stderr"
        failed = 1
      }
    }
    key = $1 "|" $3 "|" $4
    if (seen[key]++) {
      printf "matrix duplicates %s\n", key > "/dev/stderr"
      failed = 1
    }
    count[$1]++
  }
  END {
    expected["praxis-identity"] = 45
    expected["praxis-control"] = 17
    expected["praxis-llm-gateway"] = 8
    expected["praxis-secret"] = 10
    expected["praxis-llm-usage"] = 3
    expected["praxis-llm-guard"] = 9
    expected["praxis-monitoring"] = 4
    expected["praxis-node"] = 1
    expected["praxis-relay"] = 1
    for (service in expected) {
      if (count[service] != expected[service]) {
        printf "matrix service %s has %d rows, want %d\n", service, count[service], expected[service] > "/dev/stderr"
        failed = 1
      }
      delete count[service]
    }
    for (service in count) {
      printf "matrix has undeclared service %s\n", service > "/dev/stderr"
      failed = 1
    }
    exit failed
  }
' "$matrix" || fail "matrix structure is invalid"

assert_source_count 18 'mutationManagementPolicy\(' "$projects_dir/praxis-control/backend/internal/httpapi/runtimecontrol/management.go"
assert_source_count 8 'managementPolicy\("[^"]+", http\.MethodPost' "$projects_dir/praxis-llm-gateway/backend/internal/httpapi/modelgateway/policy.go"
assert_source_count 10 'managementPolicy\("[^"]+", http\.MethodPost' "$projects_dir/praxis-secret/backend/internal/httpapi/secretvault/policy.go"
assert_source_count 3 'managementPolicy\("[^"]+", http\.MethodPost' "$projects_dir/praxis-llm-usage/backend/internal/httpapi/usage/management_policy.go"
assert_source_count 5 'writePolicy\(' "$projects_dir/praxis-monitoring/backend/internal/httpapi/monitoring/policy.go"
assert_source_count 9 'kind: ManagementEndpointKind::(Write|Action)' "$projects_dir/praxis-llm-guard/crates/praxis-llm-guard/src/management.rs"
assert_source_count 2 'managementEndpointPolicy\([^\n]*http\.MethodPost' "$projects_dir/praxis-identity/backend/internal/httpapi/serviceidentity/management_policy.go"
assert_source_count 3 'managementWritePolicy\(' "$projects_dir/praxis-identity/backend/internal/httpapi/trusteddevice/policy.go"
assert_source_count 5 'managementWritePolicy\(' "$projects_dir/praxis-identity/backend/internal/httpapi/resourcedelegation/policy.go"

identity_alias_dir="$projects_dir/praxis-identity/backend/internal/httpapi/identitymodule"
assert_source_count 2 'ActionAssuranceBasePath\+"/challenges(/verify)?"' "$identity_alias_dir/action_assurance.go"
assert_source_range_count 7 memberManagementTarget memberSearchQuery 'http\.Method(Post|Put|Patch|Delete)' "$identity_alias_dir/member_alias.go"
assert_source_count 1 'request\.URL\.Path == MemberManagementBasePath && request\.Method == http\.MethodPost' "$identity_alias_dir/member_alias.go"
assert_source_count 1 'kind == "roles" && request\.Method == http\.MethodPost' "$identity_alias_dir/member_alias.go"
assert_source_range_count 5 serviceAccountTarget serviceAccountSearchQuery 'http\.Method(Post|Put|Patch|Delete)' "$identity_alias_dir/service_account_alias.go"
assert_source_range_count 6 roleManagementTarget methodAllowed 'http\.Method(Post|Put|Patch|Delete)' "$identity_alias_dir/role_alias.go"
assert_source_count 1 'r\.Method != http\.MethodPost' "$identity_alias_dir/oidc_discovery.go"
assert_source_count 1 'r\.Method != http\.MethodPost' "$identity_alias_dir/saml_metadata.go"
assert_source_range_count 4 ssoManagementTarget validateSSOManagementRequest 'http\.Method(Post|Put|Patch|Delete)' "$identity_alias_dir/sso_alias.go"
assert_source_range_count 2 accessPolicyManagementTarget validateAccessPolicyRequest 'http\.Method(Post|Put|Patch|Delete)' "$identity_alias_dir/access_policy_alias.go"
organization_mutations=$(sed -n '/allowed :=/,/if !allowed/p' "$identity_alias_dir/organization_alias.go" | rg -o 'http\.Method(Post|Put|Patch|Delete)' | wc -l | tr -d '[:space:]')
[ "$organization_mutations" -eq 2 ] || fail "organization alias exposes $organization_mutations management mutations, want 2"
account_security_mutations=$(sed -n '/^func (value accountSecurityTOTPRequest) valid() bool {/,/^}/p' "$identity_alias_dir/account_security_alias.go" | rg -o 'case "(enroll|confirm|disable)"' | wc -l | tr -d '[:space:]')
[ "$account_security_mutations" -eq 3 ] || fail "account security alias exposes $account_security_mutations management mutations, want 3"
assert_source_count 3 'managementWritePolicy\(' "$projects_dir/praxis-identity/backend/internal/httpapi/accountsecurity/policy.go"

tail -n +2 "$matrix" | while IFS='|' read -r service route_key method public_route source_policy tenant_scope enforcement source source_anchor; do
  source_file="$projects_dir/$source"
  [ -f "$source_file" ] || fail "$service $route_key source file is missing: $source"
  rg -F -q -- "$source_anchor" "$source_file" || fail "$service $route_key source anchor is missing from $source"

  case "$service" in
    praxis-node|praxis-relay)
      [ "$method" = 'N/A' ] && [ "$public_route" = 'N/A' ] && [ "$source_policy" = 'none' ] && [ "$tenant_scope" = 'N/A' ] && [ "$enforcement" = 'not-applicable-no-human-management-route' ] ||
        fail "$service must be an explicit Human-management N/A row"
      ;;
    *)
      case "$method" in POST|PUT|PATCH|DELETE) ;; *) fail "$service $route_key has invalid management mutation method $method" ;; esac
      [ "$public_route" != 'N/A' ] && [ "$source_policy" != 'none' ] && [ "$tenant_scope" != 'N/A' ] || fail "$service $route_key has incomplete ownership"
      ;;
  esac
done

route_count=$(awk -F '|' 'NR > 1 && $3 != "N/A" { count++ } END { print count + 0 }' "$matrix")
[ "$route_count" -eq 96 ] || fail "covered Human management mutation count is $route_count, want 96"

printf '%s\n' 'management write route gate: 96 Human routes covered; Node and Relay are explicitly N/A'
