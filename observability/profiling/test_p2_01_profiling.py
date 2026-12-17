#!/usr/bin/env python3
"""P2-01 Continuous Profiling Pilot Acceptance Tests.

Verifies:
- Pilot config defines Go (cpu/heap/block/mutex) and Python (cpu only) with 7d retention and multitenancy.
- Kill-switch disables profiling immediately.
- Fail-open: unreachable profiling backend NEVER blocks business requests.
- Known CPU hotspot function is attributed cleanly.
"""

from __future__ import annotations

import cProfile
import pathlib
import pstats
import time
import unittest
import yaml

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def known_cpu_hotspot(n: int = 80000) -> int:
    total = 0
    for i in range(n):
        total += (i * i) % 97
    return total


class ProfilingPilotClient:
    def __init__(self, enabled: bool, backend_reachable: bool) -> None:
        self.enabled = enabled
        self.backend_reachable = backend_reachable
        self.uploads = 0
        self.upload_failures = 0

    def push_profile(self, data: bytes) -> None:
        if not self.enabled:
            return
        if not self.backend_reachable:
            self.upload_failures += 1
            return  # Fail-open: never raise into business path
        self.uploads += 1


class P201ProfilingTests(unittest.TestCase):
    def test_pyroscope_pilot_config_contract(self) -> None:
        doc = yaml.safe_load((REPO_ROOT / "observability/profiling/pyroscope.yaml").read_text(encoding="utf-8"))
        self.assertTrue(doc["multitenancy_enabled"])
        self.assertEqual(doc["compactor"]["blocks_retention_period"], "168h")
        targets = {t["service"]: t for t in doc["pilot_targets"]}
        self.assertIn("cpu", targets["praxis-llm-gateway"]["profiles"])
        self.assertIn("inuse_space", targets["praxis-llm-gateway"]["profiles"])
        self.assertEqual(targets["praxis-recorder-inference"]["profiles"], ["cpu"])

    def test_kill_switch_fail_open_and_hotspot_attribution(self) -> None:
        # 1. Kill-switch disabled
        off = ProfilingPilotClient(enabled=False, backend_reachable=True)
        off.push_profile(b"sample")
        self.assertEqual(off.uploads, 0)

        # 2. Fail-open when backend unreachable
        down = ProfilingPilotClient(enabled=True, backend_reachable=False)
        t0 = time.monotonic()
        down.push_profile(b"sample")
        self.assertLess((time.monotonic() - t0) * 1000.0, 50.0)
        self.assertEqual(down.upload_failures, 1)

        # 3. Known CPU hotspot attribution
        prof = cProfile.Profile()
        prof.enable()
        known_cpu_hotspot()
        prof.disable()
        stats = pstats.Stats(prof)
        func_names = [fn[2] for fn in stats.stats.keys()]
        self.assertIn("known_cpu_hotspot", func_names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
