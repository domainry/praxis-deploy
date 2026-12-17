package main

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

var identifierPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

type grant struct {
	Resource string `json:"resource"`
	Action   string `json:"action"`
}

type permission struct {
	Audience string `json:"audience"`
	Grant    grant  `json:"grant"`
}

type workload struct {
	TenantID       string       `json:"tenant_id"`
	ApplicationKey string       `json:"application_key"`
	SubjectID      string       `json:"subject_id"`
	KeyID          string       `json:"key_id"`
	PublicKey      string       `json:"public_key"`
	Permissions    []permission `json:"permissions"`
}

type workloadDocument struct {
	Workloads []workload `json:"workloads"`
}

type monitoringTarget struct {
	TargetID       string `json:"target_id"`
	Endpoint       string `json:"endpoint"`
	Audience       string `json:"audience"`
	NetworkScope   string `json:"network_scope"`
	MetricsEnabled bool   `json:"metrics_enabled"`
}

type monitoringTargetDocument struct {
	Targets []monitoringTarget `json:"targets"`
}

type jwk struct {
	KeyType string `json:"kty"`
	Use     string `json:"use"`
	Alg     string `json:"alg"`
	KeyID   string `json:"kid"`
	Curve   string `json:"crv"`
	X       string `json:"x"`
}

type jwks struct {
	Keys []jwk `json:"keys"`
}

type admissionPublicKey struct {
	Algorithm string `json:"algorithm"`
	KeyID     string `json:"key_id"`
	PublicKey string `json:"public_key"`
}

type admissionTrustBundle struct {
	ContractVersion string               `json:"contract_version"`
	Issuer          string               `json:"issuer"`
	Audience        string               `json:"audience"`
	Keys            []admissionPublicKey `json:"keys"`
}

type controlCommandPublicKey struct {
	KeyID     string `json:"keyId"`
	Algorithm string `json:"algorithm"`
	PublicKey string `json:"publicKey"`
}

type controlCommandTrustBundle struct {
	ContractVersion string                    `json:"contractVersion"`
	Issuer          string                    `json:"issuer"`
	Audience        string                    `json:"audience"`
	Keys            []controlCommandPublicKey `json:"keys"`
}

type workloadSpec struct {
	ApplicationKey string
	Permissions    []permission
}

func main() {
	output := flag.String("output", ".local/identity", "new directory for development identity material")
	tenantID := flag.String("tenant-id", "tenant-default", "platform tenant that owns service workloads")
	flag.Parse()
	if err := generate(*output, strings.TrimSpace(*tenantID)); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func generate(output, tenantID string) error {
	if !identifierPattern.MatchString(tenantID) {
		return errors.New("tenant-id is invalid")
	}
	abs, err := filepath.Abs(strings.TrimSpace(output))
	if err != nil || strings.TrimSpace(output) == "" {
		return errors.New("output directory is invalid")
	}
	if _, err := os.Lstat(abs); err == nil {
		return errors.New("output directory already exists; refusing to overwrite identity material")
	} else if !errors.Is(err, os.ErrNotExist) {
		return errors.New("inspect output directory")
	}
	if err := os.MkdirAll(filepath.Dir(abs), 0o755); err != nil {
		return errors.New("create output parent")
	}
	if err := os.Mkdir(abs, 0o700); err != nil {
		return errors.New("create output directory")
	}

	runtimePublic, runtimePrivate, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return errors.New("generate runtime signing key")
	}
	if err := writeExclusive(filepath.Join(abs, "runtime-signing-key"), []byte(base64.RawURLEncoding.EncodeToString(runtimePrivate)+"\n"), 0o600); err != nil {
		return err
	}
	runtimeDigest := sha256.Sum256(runtimePublic)
	bundle := jwks{Keys: []jwk{{
		KeyType: "OKP", Use: "sig", Alg: "EdDSA", KeyID: hex.EncodeToString(runtimeDigest[:8]),
		Curve: "Ed25519", X: base64.RawURLEncoding.EncodeToString(runtimePublic),
	}}}
	if err := writeJSON(filepath.Join(abs, "identity-jwks.json"), bundle, 0o644); err != nil {
		return err
	}
	consoleCatalogPublic, consoleCatalogPrivate, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		return errors.New("generate Console module catalog signing key")
	}
	consoleCatalogPrivatePath := filepath.Join(abs, "console-module-catalog-signing.key")
	if err := writeExclusive(consoleCatalogPrivatePath, []byte(base64.RawURLEncoding.EncodeToString(consoleCatalogPrivate)+"\n"), 0o600); err != nil {
		return err
	}
	consoleCatalogPublicPath := filepath.Join(abs, "console-module-catalog-signing.pub")
	if err := writeExclusive(consoleCatalogPublicPath, []byte(base64.RawURLEncoding.EncodeToString(consoleCatalogPublic)+"\n"), 0o644); err != nil {
		return err
	}
	consoleCatalogDirectory := filepath.Join(abs, "console-module-catalog")
	guardAdmissionSeed := make([]byte, ed25519.SeedSize)
	if _, err := rand.Read(guardAdmissionSeed); err != nil {
		return errors.New("generate Guard Admission signing key")
	}
	guardAdmissionPrivate := ed25519.NewKeyFromSeed(guardAdmissionSeed)
	guardAdmissionPublic := guardAdmissionPrivate.Public().(ed25519.PublicKey)
	guardAdmissionDigest := sha256.Sum256(guardAdmissionPublic)
	guardAdmissionKeyID := hex.EncodeToString(guardAdmissionDigest[:16])
	guardAdmissionSigningKeyPath := filepath.Join(abs, "guard-admission-signing.key")
	if err := writeExclusive(guardAdmissionSigningKeyPath, []byte(base64.RawStdEncoding.EncodeToString(guardAdmissionSeed)+"\n"), 0o600); err != nil {
		return err
	}
	guardAdmissionTrustBundlePath := filepath.Join(abs, "guard-admission-trust-bundle.json")
	if err := writeJSON(guardAdmissionTrustBundlePath, admissionTrustBundle{
		ContractVersion: "praxis-llm-guard-admission-trust-bundle-v1",
		Issuer:          "praxis-llm-guard",
		Audience:        "praxis-code-runtime",
		Keys: []admissionPublicKey{{
			Algorithm: "Ed25519",
			KeyID:     guardAdmissionKeyID,
			PublicKey: base64.RawURLEncoding.EncodeToString(guardAdmissionPublic),
		}},
	}, 0o644); err != nil {
		return err
	}
	controlCommandSeed := make([]byte, ed25519.SeedSize)
	if _, err := rand.Read(controlCommandSeed); err != nil {
		return errors.New("generate Control command signing key")
	}
	controlCommandPrivate := ed25519.NewKeyFromSeed(controlCommandSeed)
	controlCommandPublic := controlCommandPrivate.Public().(ed25519.PublicKey)
	controlCommandDigest := sha256.Sum256(controlCommandPublic)
	controlCommandKeyID := "praxis-control-command-" + hex.EncodeToString(controlCommandDigest[:16])
	controlCommandSigningKeyPath := filepath.Join(abs, "control-command-signing.key")
	if err := writeExclusive(controlCommandSigningKeyPath, []byte(base64.RawURLEncoding.EncodeToString(controlCommandSeed)+"\n"), 0o600); err != nil {
		return err
	}
	controlCommandTrustBundlePath := filepath.Join(abs, "control-command-trust-bundle.json")
	if err := writeJSON(controlCommandTrustBundlePath, controlCommandTrustBundle{
		ContractVersion: "praxis-control-command-trust-bundle-v1",
		Issuer:          "praxis-control",
		Audience:        "praxis-node",
		Keys: []controlCommandPublicKey{{
			KeyID: controlCommandKeyID, Algorithm: "Ed25519",
			PublicKey: base64.RawURLEncoding.EncodeToString(controlCommandPublic),
		}},
	}, 0o644); err != nil {
		return err
	}
	relayMonitoringToken := make([]byte, 48)
	if _, err := rand.Read(relayMonitoringToken); err != nil {
		return errors.New("generate Relay monitoring token")
	}
	relayMonitoringTokenPath := filepath.Join(abs, "relay-monitoring-token")
	if err := writeExclusive(relayMonitoringTokenPath, []byte(base64.RawURLEncoding.EncodeToString(relayMonitoringToken)), 0o600); err != nil {
		return err
	}
	monitoringTargetsPath := filepath.Join(abs, "monitoring-targets.json")
	if err := writeJSON(monitoringTargetsPath, monitoringTargetDocument{Targets: []monitoringTarget{
		{TargetID: "control", Endpoint: "http://control:31900", Audience: "praxis-control", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "console", Endpoint: "http://console:31800/console", Audience: "praxis-console", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "identity", Endpoint: "http://identity:31810", Audience: "praxis-identity", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "llm-gateway", Endpoint: "http://model:31940", Audience: "praxis-llm-gateway", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "llm-guard", Endpoint: "http://guard:31930", Audience: "praxis-llm-guard", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "llm-usage", Endpoint: "http://usage:31941", Audience: "praxis-llm-usage", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "secret", Endpoint: "http://secret:31942", Audience: "praxis-secret", NetworkScope: "private_service_development", MetricsEnabled: true},
		{TargetID: "monitoring", Endpoint: "http://monitoring:31951", Audience: "praxis-monitoring", NetworkScope: "private_service_development", MetricsEnabled: true},
	}}, 0o600); err != nil {
		return err
	}

	specs := []workloadSpec{
		{ApplicationKey: "praxis-identity", Permissions: []permission{
			{Audience: "praxis-control", Grant: grant{Resource: "resource_delegation_workspace", Action: "verify"}},
			{Audience: "praxis-control", Grant: grant{Resource: "permission_usage", Action: "read"}},
			{Audience: "praxis-monitoring", Grant: grant{Resource: "permission_usage", Action: "read"}},
			{Audience: "praxis-secret", Grant: grant{Resource: "permission_usage", Action: "read"}},
			{Audience: "praxis-llm-usage", Grant: grant{Resource: "permission_usage", Action: "read"}},
			{Audience: "praxis-llm-gateway", Grant: grant{Resource: "permission_usage", Action: "read"}},
			{Audience: "praxis-llm-guard", Grant: grant{Resource: "permission_usage", Action: "read"}},
		}},
		{ApplicationKey: "praxis-control", Permissions: controlPermissions()},
		{ApplicationKey: "praxis-llm-gateway", Permissions: []permission{
			{Audience: "praxis-identity", Grant: grant{Resource: "permission_catalog", Action: "read"}},
			{Audience: "praxis-identity", Grant: grant{Resource: "permission_catalog", Action: "reconcile"}},
			{Audience: "praxis-control", Grant: grant{Resource: "runtime_workspace", Action: "resolve"}},
			{Audience: "praxis-secret", Grant: grant{Resource: "secret_value", Action: "use"}},
			{Audience: "praxis-llm-usage", Grant: grant{Resource: "usage", Action: "admit"}},
			{Audience: "praxis-llm-usage", Grant: grant{Resource: "usage", Action: "settle"}},
			{Audience: "praxis-llm-guard", Grant: grant{Resource: "guard_context", Action: "evaluate"}},
		}},
		{ApplicationKey: "praxis-git-broker", Permissions: []permission{
			{Audience: "praxis-control", Grant: grant{Resource: "repository", Action: "resolve"}},
			{Audience: "praxis-secret", Grant: grant{Resource: "secret_value", Action: "use"}},
		}},
		{ApplicationKey: "praxis-secret", Permissions: append(catalogPermissions(),
			permission{Audience: "praxis-control", Grant: grant{Resource: "runtime_workspace", Action: "resolve"}},
			permission{Audience: "praxis-control", Grant: grant{Resource: "repository", Action: "resolve"}},
		)},
		{ApplicationKey: "praxis-llm-usage", Permissions: catalogPermissions()},
		{ApplicationKey: "praxis-llm-guard", Permissions: catalogPermissions()},
		{ApplicationKey: "praxis-monitoring", Permissions: append(catalogPermissions(),
			permission{Audience: "praxis-control", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-console", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-identity", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-llm-gateway", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-secret", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-llm-usage", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
			permission{Audience: "praxis-llm-guard", Grant: grant{Resource: "monitoring.snapshot", Action: "read"}},
		)},
		{ApplicationKey: "praxis-prometheus-scraper", Permissions: []permission{
			{Audience: "praxis-control", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-console", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-identity", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-llm-gateway", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-secret", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-llm-usage", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-llm-guard", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
			{Audience: "praxis-monitoring", Grant: grant{Resource: "monitoring.metrics", Action: "read"}},
		}},
	}
	document := workloadDocument{Workloads: make([]workload, 0, len(specs))}
	environment := map[string]string{
		"PRAXIS_CONTROL_COMMAND_SIGNING_KEY_FILE":         controlCommandSigningKeyPath,
		"PRAXIS_CONTROL_COMMAND_SIGNING_KEY_ID":           controlCommandKeyID,
		"PRAXIS_CONTROL_COMMAND_TRUST_BUNDLE_FILE":        controlCommandTrustBundlePath,
		"PRAXIS_CONTROL_MANAGEMENT_ALLOWED_ORIGINS":       "http://localhost:31800,http://127.0.0.1:31800",
		"PRAXIS_IDENTITY_RUNTIME_ISSUER":                  "http://localhost:31810/runtime",
		"PRAXIS_IDENTITY_RUNTIME_PUBLIC_ORIGIN":           "http://praxis-identity:31810",
		"PRAXIS_IDENTITY_RUNTIME_DEVELOPMENT_PUBLIC_HOST": "praxis-identity",
		"PRAXIS_RUNTIME_AUDIENCE_TOKEN_TTL":               "15m",
		"PRAXIS_IDENTITY_SIGNING_KEY_FILE":                filepath.Join(abs, "runtime-signing-key"),
		"PRAXIS_IDENTITY_TRUST_BUNDLE_FILE":               filepath.Join(abs, "identity-jwks.json"),
		"PRAXIS_IDENTITY_SERVICE_WORKLOADS_FILE":          filepath.Join(abs, "service-workloads.json"),
		"PRAXIS_CONSOLE_MODULE_CATALOG_SIGNING_KEY_FILE":  consoleCatalogPrivatePath,
		"PRAXIS_CONSOLE_MODULE_CATALOG_PUBLIC_KEY_FILE":   consoleCatalogPublicPath,
		"PRAXIS_CONSOLE_MODULE_CATALOG_FILE":              filepath.Join(consoleCatalogDirectory, "catalog.json"),
		"PRAXIS_CONSOLE_MODULE_CATALOG_SIGNATURE_FILE":    filepath.Join(consoleCatalogDirectory, "catalog.sig"),
		"PRAXIS_RELAY_MONITORING_TOKEN_FILE":              relayMonitoringTokenPath,
		"PRAXIS_MONITORING_TARGETS_FILE":                  monitoringTargetsPath,
		"PRAXIS_LLM_GUARD_SIGNING_KEY_FILE":               guardAdmissionSigningKeyPath,
		"PRAXIS_NODE_ENROLLMENT_KEY_FILE":                 filepath.Join(abs, "node-enrollment-key"),
		"PRAXIS_RUNTIME_ADMISSION_TRUST_BUNDLE_FILE":      guardAdmissionTrustBundlePath,
	}
	for _, spec := range specs {
		publicKey, privateKey, err := ed25519.GenerateKey(rand.Reader)
		if err != nil {
			return errors.New("generate workload key")
		}
		digest := sha256.Sum256(publicKey)
		keyID := spec.ApplicationKey + "-" + hex.EncodeToString(digest[:8])
		privatePath := filepath.Join(abs, spec.ApplicationKey+".key")
		if err := writeExclusive(privatePath, []byte(base64.RawURLEncoding.EncodeToString(privateKey)+"\n"), 0o600); err != nil {
			return err
		}
		document.Workloads = append(document.Workloads, workload{
			TenantID: tenantID, ApplicationKey: spec.ApplicationKey,
			SubjectID: "deployment-" + spec.ApplicationKey, KeyID: keyID,
			PublicKey: base64.RawURLEncoding.EncodeToString(publicKey), Permissions: spec.Permissions,
		})
		prefix := workloadEnvironmentPrefix(spec.ApplicationKey)
		environment[prefix+"_WORKLOAD_KEY_ID"] = keyID
		environment[prefix+"_WORKLOAD_PRIVATE_KEY_FILE"] = privatePath
	}
	if err := writeJSON(filepath.Join(abs, "service-workloads.json"), document, 0o644); err != nil {
		return err
	}
	nodeEnrollment := make([]byte, 32)
	if _, err := rand.Read(nodeEnrollment); err != nil {
		return errors.New("generate node enrollment key")
	}
	if err := writeExclusive(filepath.Join(abs, "node-enrollment-key"), []byte(base64.RawURLEncoding.EncodeToString(nodeEnrollment)+"\n"), 0o600); err != nil {
		return err
	}
	if err := writeEnvironment(filepath.Join(abs, "development.env"), environment); err != nil {
		return err
	}
	fmt.Println(filepath.Join(abs, "development.env"))
	return nil
}

func catalogPermissions() []permission {
	return []permission{
		{Audience: "praxis-identity", Grant: grant{Resource: "permission_catalog", Action: "read"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "permission_catalog", Action: "reconcile"}},
	}
}

func guardAdapterPermissions() []permission {
	actions := []string{
		"evaluate_agent", "evaluate_api", "evaluate_automation", "evaluate_desktop",
		"evaluate_integration", "evaluate_mobile", "evaluate_web",
	}
	result := make([]permission, 0, len(actions)+1)
	for _, action := range actions {
		result = append(result, permission{
			Audience: "praxis-llm-guard",
			Grant:    grant{Resource: "guard_message", Action: action},
		})
	}
	result = append(result, permission{
		Audience: "praxis-llm-guard",
		Grant:    grant{Resource: "guard_admission", Action: "consume"},
	})
	return result
}

func controlPermissions() []permission {
	result := []permission{
		{Audience: "praxis-secret", Grant: grant{Resource: "secret_value", Action: "use"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "connection_ticket", Action: "create"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "runtime_identity_bootstrap", Action: "create"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "runtime_identity_principal", Action: "introspect"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "project_membership", Action: "resolve"}},
		{Audience: "praxis-identity", Grant: grant{Resource: "resource_delegation", Action: "introspect"}},
		{Audience: "praxis-llm-guard", Grant: grant{Resource: "guard_admission", Action: "trust_bundle_read"}},
	}
	return append(result, guardAdapterPermissions()...)
}

func workloadEnvironmentPrefix(applicationKey string) string {
	switch applicationKey {
	case "praxis-identity":
		return "PRAXIS_IDENTITY_CONTROL"
	case "praxis-control":
		return "PRAXIS_CONTROL"
	case "praxis-llm-gateway":
		return "PRAXIS_LLM_GATEWAY"
	case "praxis-git-broker":
		return "PRAXIS_GIT_BROKER"
	case "praxis-secret":
		return "PRAXIS_SECRET"
	case "praxis-llm-usage":
		return "PRAXIS_LLM_USAGE"
	case "praxis-llm-guard":
		return "PRAXIS_LLM_GUARD"
	case "praxis-monitoring":
		return "PRAXIS_MONITORING"
	case "praxis-prometheus-scraper":
		return "PRAXIS_PROMETHEUS_SCRAPER"
	default:
		panic("unsupported workload application")
	}
}

func writeJSON(path string, value any, mode os.FileMode) error {
	content, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		return errors.New("encode generated identity metadata")
	}
	content = append(content, '\n')
	return writeExclusive(path, content, mode)
}

func writeEnvironment(path string, values map[string]string) error {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	var content strings.Builder
	for _, key := range keys {
		content.WriteString(key)
		content.WriteByte('=')
		content.WriteString(values[key])
		content.WriteByte('\n')
	}
	return writeExclusive(path, []byte(content.String()), 0o600)
}

func writeExclusive(path string, content []byte, mode os.FileMode) error {
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, mode)
	if err != nil {
		return errors.New("create generated identity file")
	}
	if _, err := file.Write(content); err != nil {
		_ = file.Close()
		return errors.New("write generated identity file")
	}
	if err := file.Sync(); err != nil {
		_ = file.Close()
		return errors.New("sync generated identity file")
	}
	if err := file.Close(); err != nil {
		return errors.New("close generated identity file")
	}
	if err := os.Chmod(path, mode); err != nil {
		return errors.New("secure generated identity file")
	}
	return nil
}
