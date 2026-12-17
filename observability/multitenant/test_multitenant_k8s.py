#!/usr/bin/env python3
"""K8s Multi-Tenant Observability & Watchdog Validation Tests."""

from __future__ import annotations

import pathlib
import sys
import unittest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "observability/logging"))
from structured_log import ALLOWED_LOKI_LABELS_NATIVE_MT, format_structured_log, tenant_scope_headers


class MultiTenantK8sTests(unittest.TestCase):
    def test_loki_and_tempo_native_multitenancy_configs(self) -> None:
        loki = yaml.safe_load((REPO_ROOT / "observability/multitenant/loki-multitenant.yaml").read_text(encoding="utf-8"))
        self.assertTrue(loki["auth_enabled"])
        self.assertEqual(loki["schema_config"]["configs"][0]["store"], "tsdb")
        self.assertEqual(loki["schema_config"]["configs"][0]["object_store"], "s3")
        self.assertEqual(loki["schema_config"]["configs"][0]["index"]["period"], "24h")
        self.assertEqual(loki["limits_config"]["retention_period"], "360h")
        self.assertLessEqual(loki["limits_config"]["max_streams_per_user"], 1000)
        self.assertEqual(loki["limits_config"]["max_query_length"], "24h")

        tempo = yaml.safe_load((REPO_ROOT / "observability/multitenant/tempo-multitenant.yaml").read_text(encoding="utf-8"))
        self.assertTrue(tempo["multitenancy_enabled"])
        self.assertEqual(tempo["storage"]["trace"]["backend"], "s3")

    def test_native_multitenant_logging_moves_tenant_id_out_of_stream_labels(self) -> None:
        labels, line = format_structured_log(
            {"service": "praxis-control", "env": "prod", "level": "ERROR", "tenant_id": "tenant-2048", "trace_id": "abc"},
            transport="otlp",
            native_multitenancy=True,
        )
        self.assertEqual(set(labels.keys()), ALLOWED_LOKI_LABELS_NATIVE_MT)
        self.assertNotIn("tenant_id", labels, "tenant_id must NOT be a Loki stream label in native multi-tenant mode")
        self.assertIn('"tenant_id":"tenant-2048"', line)
        self.assertEqual(tenant_scope_headers("tenant-2048"), {"X-Scope-OrgID": "tenant-2048"})

    def test_k8s_watchdog_helm_template_isolation(self) -> None:
        tpl = (REPO_ROOT / "helm/praxis-code/templates/observability-watchdog.yaml").read_text(encoding="utf-8")
        self.assertIn("kind: Deployment", tpl)
        self.assertIn("podAntiAffinity", tpl)
        self.assertIn("praxis-prometheus", tpl)
        self.assertIn("praxis-alertmanager", tpl)
        self.assertIn("readOnlyRootFilesystem: true", tpl)
        self.assertIn("WATCHDOG_WEBHOOK_URL_FILE", tpl)

    def test_alloy_k8s_daemonset_and_local_log_collector(self) -> None:
        k8s_alloy = (REPO_ROOT / "observability/logging/alloy-k8s.alloy").read_text(encoding="utf-8")
        self.assertIn("stage.multiline", k8s_alloy)
        self.assertIn("stage.replace", k8s_alloy)
        self.assertIn("stage.tenant", k8s_alloy)
        self.assertIn("loki.source.kubernetes", k8s_alloy)

        local_alloy = (REPO_ROOT / "observability/local/alloy-local.alloy").read_text(encoding="utf-8")
        self.assertIn("loki.source.docker", local_alloy)
        self.assertIn("[REDACTED]", local_alloy)

        ds = (REPO_ROOT / "helm/praxis-code/templates/observability-alloy.yaml").read_text(encoding="utf-8")
        self.assertIn("kind: DaemonSet", ds)
        self.assertIn("/var/log/pods", ds)


if __name__ == "__main__":
    unittest.main(verbosity=2)
