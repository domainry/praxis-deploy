#!/usr/bin/env python3
"""P2-02 Optional Dependencies & External Managed Modes Acceptance Tests."""

from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from external_profiles import ExternalDependencySpec, render_and_validate


class P202ExternalProfilesTests(unittest.TestCase):
    def test_three_modes_and_disabled_exclusion(self) -> None:
        specs = [
            ExternalDependencySpec(name="milvus", mode="disabled"),
            ExternalDependencySpec(name="redis", mode="blackbox_only", endpoint="rediss://redis.corp:6379", tls_enabled=True),
            ExternalDependencySpec(
                name="external_postgres",
                mode="metrics_scrape",
                endpoint="https://pg-exporter.corp:9187/metrics",
                tls_enabled=True,
                ca_cert_file="/etc/ssl/praxis/ca.crt",
                credentials_file="/run/secrets/pg-exporter-token",
                capabilities=["connections", "locks", "wal"],
            ),
            ExternalDependencySpec(
                name="external_telemetry",
                mode="managed_external",
                endpoint="https://otlp.managed.corp:4318",
                tls_enabled=True,
                credentials_file="/run/secrets/otlp-token",
                capabilities=["traces", "logs"],
            ),
        ]
        rendered, errors = render_and_validate(specs)
        self.assertEqual(errors, [])
        names = [r["name"] for r in rendered]
        self.assertNotIn("milvus", names, "disabled dependency must not introduce new services")
        by_name = {r["name"]: r for r in rendered}
        self.assertFalse(by_name["redis"]["data_completeness_verifiable"], "blackbox_only must not equate connectivity with data completeness")
        self.assertTrue(by_name["external_postgres"]["data_completeness_verifiable"])
        self.assertTrue(by_name["external_telemetry"]["data_completeness_verifiable"])

    def test_blocks_missing_tls_credentials_or_egress(self) -> None:
        bad = [
            ExternalDependencySpec(name="redis", mode="metrics_scrape", endpoint="http://redis:9121", tls_enabled=False, credentials_file="", egress_allowed=False),
        ]
        _, errors = render_and_validate(bad)
        self.assertGreaterEqual(len(errors), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
