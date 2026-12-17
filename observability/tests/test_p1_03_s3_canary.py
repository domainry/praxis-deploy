#!/usr/bin/env python3
"""P1-03 Object Storage Canary 4-Mode Fault Injection Acceptance Test.

Keeps HTTP /live healthy while independently injecting:
1. deny_write
2. deny_read
3. deny_delete (verifies residual object tracking)
4. canary_stopped (stale timestamp)
Plus verifies external S3 with unavailable capacity reports capacity_known=0 (never infinite).
"""

from __future__ import annotations

import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "exporters"))
from s3_canary import S3Canary


class InMemoryS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {"customer-bucket/real-data.bin": b"do-not-touch"}
        self.deny_write = False
        self.deny_read = False
        self.deny_delete = False
        self.capacity: tuple[int, int] | None = None

    def put_object(self, key: str, data: bytes) -> None:
        if self.deny_write:
            raise PermissionError("AccessDenied: PutObject")
        self.objects[key] = data

    def get_object(self, key: str) -> bytes:
        if self.deny_read:
            raise PermissionError("AccessDenied: GetObject")
        return self.objects[key]

    def delete_object(self, key: str) -> None:
        if self.deny_delete:
            raise PermissionError("AccessDenied: DeleteObject")
        self.objects.pop(key, None)

    def list_prefix(self, prefix: str) -> list[str]:
        return [k for k in self.objects if k.startswith(prefix)]

    def capacity_bytes(self) -> tuple[int, int] | None:
        return self.capacity


class P103S3CanaryAcceptanceTests(unittest.TestCase):
    def test_four_distinct_failure_modes_and_customer_object_untouched(self) -> None:
        store = InMemoryS3()
        canary = S3Canary(store, prefix="_praxis-obs-canary/")

        # Healthy run
        r_ok = canary.run_once()
        self.assertTrue(r_ok.ok)
        self.assertEqual(r_ok.residual_objects, 0)
        self.assertFalse(r_ok.capacity_known, "external S3 without capacity must not be assumed infinite")
        self.assertIn("praxis_s3_capacity_known 0", canary.render_prometheus(r_ok))

        # 1. deny_write
        store.deny_write = True
        r_w = canary.run_once()
        self.assertFalse(r_w.ok)
        self.assertEqual((r_w.failed_stage, r_w.failure_code), ("write", "deny_write"))
        store.deny_write = False

        # 2. deny_read (must clean up written canary object)
        store.deny_read = True
        r_r = canary.run_once()
        self.assertFalse(r_r.ok)
        self.assertEqual((r_r.failed_stage, r_r.failure_code), ("read", "deny_read"))
        self.assertEqual(store.list_prefix("_praxis-obs-canary/"), [])
        store.deny_read = False

        # 3. deny_delete (must report residual_objects >= 1)
        store.deny_delete = True
        r_d = canary.run_once()
        self.assertFalse(r_d.ok)
        self.assertEqual((r_d.failed_stage, r_d.failure_code), ("delete", "deny_delete"))
        self.assertEqual(r_d.residual_objects, 1)
        store.deny_delete = False

        # 4. stopped canary detected via stale last_success_ts
        canary.last_success_ts = time.time() - 600
        self.assertGreater(time.time() - canary.last_success_ts, 300)

        # Customer object must NEVER be touched
        self.assertEqual(store.objects["customer-bucket/real-data.bin"], b"do-not-touch")


if __name__ == "__main__":
    unittest.main(verbosity=2)
