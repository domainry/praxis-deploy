#!/usr/bin/env python3
"""P1-02 Host, DataDir, Volume & Missing-Collector Acceptance Tests."""

from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "exporters"))
from host_storage_exporter import collect_path_metrics, render_prometheus


class P102HostStorageTests(unittest.TestCase):
    def test_distinguishes_macos_host_data_dir_and_missing_target(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host_sample = collect_path_metrics("/", source="macos_host", label_name="host_root")
            data_sample = collect_path_metrics(td, source="data_dir", label_name="praxis_data")
            missing_sample = collect_path_metrics(td + "/nonexistent", source="docker_volume", label_name="removed_collector")

            self.assertTrue(host_sample["available"])
            self.assertGreater(host_sample["size_bytes"], 0)
            self.assertTrue(data_sample["available"])
            self.assertFalse(missing_sample["available"])

            prom = render_prometheus([host_sample, data_sample, missing_sample])
            self.assertIn('praxis_storage_target_available{source="macos_host",target="host_root"} 1', prom)
            self.assertIn('praxis_storage_target_available{source="data_dir",target="praxis_data"} 1', prom)
            self.assertIn('praxis_storage_target_available{source="docker_volume",target="removed_collector"} 0', prom)
            self.assertIn('praxis_storage_inodes_free{source="data_dir",target="praxis_data"}', prom)


if __name__ == "__main__":
    unittest.main(verbosity=2)
