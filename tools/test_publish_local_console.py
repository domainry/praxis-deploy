import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location("publisher", Path(__file__).with_name("publish-local-console.py"))
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)


class PublishTest(unittest.TestCase):
    def test_same_version_builds_get_different_urls(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root / "praxis-control/backend/internal/httpapi/frontendmodule/assets"
            assets.mkdir(parents=True)
            entries = []
            for index, content in enumerate([b"old", b"new"]):
                source = {"owner_service": "praxis-control", "version": "1.0.0",
                          "frontend_entry": "/praxis/modules/praxis-control/1.0.0/control.js",
                          "content_digest_sha256": hashlib.sha256(content).hexdigest()}
                (assets / "module.json").write_text(json.dumps(source))
                (assets / "control.js").write_bytes(content)
                stage = root / str(index)
                stage.mkdir()
                with patch.object(pub, "DEPLOY", root / "deploy"):
                    descriptor, script = pub.stage("praxis-control", stage)
                entries.append(json.loads(descriptor.read_text())["frontend_entry"])
                self.assertEqual(script.read_bytes(), content)
            self.assertNotEqual(*entries)

    def test_http_200_with_stale_bytes_is_rejected(self):
        digest = hashlib.sha256(b"new").hexdigest()
        path = f"/praxis/modules/praxis-control/1.0.0/sha256-{digest}.js"
        response = MagicMock(status=200, url=pub.ORIGIN + path)
        response.headers.get_content_type.return_value = "text/javascript"
        response.read.return_value = b"old"
        with patch.object(pub, "urlopen") as request:
            request.return_value.__enter__.return_value = response
            with self.assertRaisesRegex(ValueError, "gateway"):
                pub.verify([{"frontend_entry": path, "content_digest_sha256": digest}])

    def test_failed_deployment_restores_all_files_and_restarts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work = root / "work"
            release = work / "release"
            release.mkdir(parents=True)
            for name in pub.FILES:
                (root / name).write_text("previous")
                (release / name).write_text("new")
            with patch.object(pub, "BASE", root), patch.object(pub, "prepare", return_value=release), \
                    patch.object(pub, "restart") as restart, \
                    patch.object(pub, "verify_running", side_effect=RuntimeError("bad mount")):
                with self.assertRaisesRegex(RuntimeError, "bad mount"):
                    pub.publish(work, True)
            self.assertEqual(restart.call_count, 2)
            for name in pub.FILES:
                self.assertEqual((root / name).read_text(), "previous")
