import importlib.util
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("release_check", SOURCE / "legacy/scripts/check_wechat_release.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="signal-mini-test-")
        self.root = Path(self.temporary.name).resolve()
        self.old_root, self.old_mini = check.ROOT, check.MINI
        check.ROOT, check.MINI = self.root, self.root / "legacy/miniprogram"
        shutil.copytree(SOURCE / "legacy/miniprogram", check.MINI)
        project_path = check.MINI / "project.config.json"
        project = json.loads(project_path.read_text(encoding="utf-8"))
        project["appid"] = "touristappid"
        project_path.write_text(json.dumps(project), encoding="utf-8")
        destination = self.root / "docs/wechat-release"
        destination.mkdir(parents=True)
        (destination / "readiness.json").write_text(json.dumps({gate: {"confirmed": False, "evidence": ""}
            for gate in check.REQUIRED_GATES}), encoding="utf-8")

    def tearDown(self):
        check.ROOT, check.MINI = self.old_root, self.old_mini
        self.temporary.cleanup()

    def test_current_preparation_is_structurally_valid_but_not_release_ready(self):
        report, _ = check.inspect()
        self.assertEqual(report["structural_errors"], [])
        self.assertFalse(report["ready_for_release"])
        self.assertIn("Real Mini Program AppID is not configured", report["release_blockers"])
        self.assertTrue(any("Pending external acceptance" in item for item in report["release_blockers"]))

    def test_direct_mode_does_not_require_an_owner_server(self):
        path = check.MINI / "config.js"
        path.write_text("module.exports = {dataMode: 'direct', apiBase: ''};", encoding="utf-8")
        report, _ = check.inspect()
        self.assertNotIn("A real HTTPS API origin is not configured", report["release_blockers"])
        self.assertIn("Pending external acceptance: https_and_request_domain", report["release_blockers"])

    def test_gateway_mode_still_requires_a_real_public_origin(self):
        path = check.MINI / "config.js"
        path.write_text("module.exports = {dataMode: 'gateway', apiBase: ''};", encoding="utf-8")
        report, _ = check.inspect()
        self.assertIn("A real HTTPS API origin is not configured", report["release_blockers"])

    def test_packaging_blocked_without_prerequisites(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(check.main(["--package"]), 1)
        self.assertFalse((self.root / "dist").exists())

    def test_unexpected_json_user_data_cannot_enter_package(self):
        (check.MINI / "portfolio.json").write_text('{"positions":[]}', encoding="utf-8")
        report, files = check.inspect()
        self.assertTrue(report["structural_errors"])
        self.assertNotIn(check.MINI / "portfolio.json", files)

    def test_private_developer_config_is_omitted(self):
        private = check.MINI / "project.private.config.json"
        private.write_text('{"OPENAI_API_KEY":"test-only"}', encoding="utf-8")
        report, files = check.inspect()
        self.assertEqual(report["structural_errors"], [])
        self.assertNotIn(private, files)

    def test_disabling_domain_validation_is_an_error(self):
        path = check.MINI / "project.config.json"
        project = json.loads(path.read_text(encoding="utf-8"))
        project["setting"]["urlCheck"] = False
        path.write_text(json.dumps(project), encoding="utf-8")
        report, _ = check.inspect()
        self.assertIn("Domain/TLS validation must remain enabled", report["structural_errors"])


if __name__ == "__main__":
    unittest.main()
