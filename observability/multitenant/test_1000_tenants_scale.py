#!/usr/bin/env python3
"""1,000-Tenant Scale Readiness Validation Suite (PgBouncer, 3-way DB split, Redis HA, Partitioning, S3/DEK)."""

from __future__ import annotations

import pathlib
import unittest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


class ThousandTenantScaleTests(unittest.TestCase):
    def test_values_ha_declares_pgbouncer_3way_db_split_and_redis_ha(self) -> None:
        doc = yaml.safe_load((REPO_ROOT / "helm/praxis-code/values-ha.yaml").read_text(encoding="utf-8"))
        db = doc["databaseTopology"]
        self.assertTrue(db["pgbouncer"]["enabled"])
        self.assertEqual(db["pgbouncer"]["poolMode"], "transaction")
        self.assertGreaterEqual(db["pgbouncer"]["maxClientConn"], 2000)
        self.assertEqual(set(db["databases"].keys()), {"core", "ledgerAudit", "observability"})
        self.assertTrue(db["databases"]["ledgerAudit"]["monthlyPartitioningEnabled"])

        redis = doc["redisHA"]
        self.assertTrue(redis["enabled"])
        self.assertTrue(redis["tlsEnabled"])
        self.assertGreaterEqual(redis["replicas"], 3)
        self.assertIn("llm-gateway-tenant-ratelimit", redis["uses"])
        self.assertIn("control-relay-ws-pubsub", redis["uses"])

    def test_pgbouncer_helm_template_security_and_pooling(self) -> None:
        tpl = (REPO_ROOT / "helm/praxis-code/templates/pgbouncer.yaml").read_text(encoding="utf-8")
        self.assertIn("PGBOUNCER_POOL_MODE", tpl)
        self.assertIn("PGBOUNCER_CLIENT_TLS_SSLMODE", tpl)
        self.assertIn("readOnlyRootFilesystem: true", tpl)
        self.assertIn("kind: Service", tpl)

    def test_pg_partitioning_sql_and_s3_dek_crypto_shredding(self) -> None:
        sql = (REPO_ROOT / "observability/multitenant/pg-1000-tenants-partitioning.sql").read_text(encoding="utf-8")
        self.assertIn("PARTITION BY RANGE (created_at)", sql)
        self.assertIn("(tenant_id, created_at DESC)", sql)
        self.assertIn("FOR UPDATE SKIP LOCKED", sql)

        crypto = yaml.safe_load((REPO_ROOT / "observability/multitenant/tenant-storage-crypto.yaml").read_text(encoding="utf-8"))
        self.assertEqual(crypto["object_storage"]["bucket_prefix_template"], "tenants/{tenant_id}/")
        self.assertEqual(crypto["envelope_encryption"]["key_hierarchy"]["dek_scope"], "per_tenant")
        self.assertTrue(crypto["envelope_encryption"]["crypto_shredding"]["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
