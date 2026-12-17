"""Local integration checks use only disposable directories and promtool."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from prepare_prometheus import RULE, inputs, publish


class PublicationTest(unittest.TestCase):
    def test_rejected_update_preserves_active_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            active = root / "prometheus"
            active.symlink_to("original")
            for filename, content in [("prometheus.yml", ""), (RULE, "groups: []"),
                                      ("rules/local.yaml", "groups:\n  - alert: [")]:
                with self.subTest(filename=filename):
                    with self.assertRaises((ValueError, subprocess.CalledProcessError)):
                        publish({**inputs(), filename: content}, root)
                    self.assertEqual(os.readlink(active), "original")
                    self.assertEqual(list(root.iterdir()), [active])

    def test_guard_rejects_truncation_and_nonempty_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            publish(inputs(), root)
            active = (root / "prometheus").resolve()
            for name, content in [("prometheus.yml", ""), (RULE, "groups: []")]:
                path = active / name
                original = path.read_bytes()
                path.chmod(0o644)
                path.write_text(content)
                result = subprocess.run([
                    "docker", "run", "--rm", "--network", "none",
                    "-v", f"{active}:/etc/prometheus:ro", "--entrypoint",
                    "/etc/prometheus/guard", "praxis-prometheus:local-clock", "health",
                ], text=True, capture_output=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("unexpected Prometheus file " + name, result.stderr)
                path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
