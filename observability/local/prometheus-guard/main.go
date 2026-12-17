// Local Prometheus runs in a shell-free image. Check its published files
// before exec and its actual discovery/rule state during health checks.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

func verify(dir string) error {
	raw, err := os.ReadFile(filepath.Join(dir, "checksums.json"))
	if err != nil {
		return err
	}
	var sums map[string]string
	if err = json.Unmarshal(raw, &sums); err != nil {
		return err
	}
	for _, name := range []string{"prometheus.yml", "rules/praxis-monitoring-rules.yaml", "rules/local.yaml"} {
		data, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			return err
		}
		if len(data) == 0 || fmt.Sprintf("%x", sha256.Sum256(data)) != sums[name] {
			return fmt.Errorf("unexpected Prometheus file %s; regenerate with prepare_prometheus.py", name)
		}
	}
	return nil
}

func healthy() error {
	client := http.Client{Timeout: 2 * time.Second}
	for _, check := range []struct{ path, key string }{{"targets?state=active", "activeTargets"}, {"rules", "groups"}, {"alertmanagers", "activeAlertmanagers"}} {
		res, err := client.Get("http://127.0.0.1:9090/api/v1/" + check.path)
		if err != nil {
			return err
		}
		var result struct{ Data map[string][]json.RawMessage }
		err = json.NewDecoder(res.Body).Decode(&result)
		res.Body.Close()
		if res.StatusCode != 200 || err != nil || len(result.Data[check.key]) == 0 {
			return fmt.Errorf("Prometheus API missing %s (HTTP %d, decode %v)", check.key, res.StatusCode, err)
		}
	}
	return nil
}

func run() error {
	if err := verify("/etc/prometheus"); err != nil {
		return err
	}
	if len(os.Args) == 2 && os.Args[1] == "health" {
		return healthy()
	}
	return syscall.Exec("/bin/prometheus", append([]string{"/bin/prometheus"}, os.Args[1:]...), os.Environ())
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
