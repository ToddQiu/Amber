from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
import venv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
POWERSHELL = shutil.which("powershell.exe")


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "Windows desktop launcher")
class DesktopLauncherTests(unittest.TestCase):
    def run_check(self, app_source: str, *, with_sources: bool = False) -> tuple[subprocess.CompletedProcess, str, str]:
        # A separate environment also exercises launch paths containing spaces.
        with tempfile.TemporaryDirectory(prefix="signal desk ") as directory:
            root = Path(directory)
            venv.EnvBuilder(with_pip=False).create(root / ".venv")
            shutil.copy2(ROOT / "start_desktop_app.ps1", root)
            (root / "app.py").write_text(app_source, encoding="utf-8")
            command = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                       str(root / "start_desktop_app.ps1"), "-CheckOnly", "-ServiceOnly"]
            if with_sources:
                modules = root / "src" / "quant_news_monitor"
                modules.mkdir(parents=True)
                (modules / "__init__.py").write_bytes(b"# fixture\n")
                (modules / "settings.json").write_bytes(b"{}\n")
                # Reproduce the missing optional command without disabling native cmdlets.
                script = str(root / "start_desktop_app.ps1").replace("'", "''")
                command = [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                           "function Get-FileHash { throw 'Get-FileHash is unavailable' }; "
                           f"& '{script}' -CheckOnly -ServiceOnly"]
            result = subprocess.run(
                command,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=45,
            )
            log = root / "data" / "desktop-launcher-error.log"
            return result, log.read_text(encoding="utf-8-sig") if log.exists() else "", str(root)

    def test_preflight_uses_local_environment_and_project_directory(self):
        result, error, root = self.run_check(
            "import sys\nfrom pathlib import Path\n"
            "assert Path.cwd() == Path(__file__).resolve().parent\n"
            "assert sys.argv[1:] == ['--help']\n"
            "assert Path(sys.prefix).name == '.venv'\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr or error)
        self.assertIn(str(Path(root) / ".venv" / "Scripts" / "python.exe"), result.stdout)
        self.assertEqual(error, "")

    def test_missing_dependency_returns_failure_with_diagnostic_log(self):
        result, error, _ = self.run_check("import quantify_deliberately_missing_dependency\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ModuleNotFoundError", result.stderr)
        self.assertIn("quantify_deliberately_missing_dependency", error)
        self.assertIn("pip install", error)

    def test_build_check_without_get_filehash(self):
        result, error, _ = self.run_check("pass\n", with_sources=True)
        self.assertEqual(result.returncode, 0, result.stderr or error)
        manifest = "".join(
            f"{name}:{hashlib.sha256(data).hexdigest().upper()}\n"
            for name, data in [("__init__.py", b"# fixture\n"), ("settings.json", b"{}\n")]
        )
        expected = hashlib.sha256(manifest.encode("utf-8")).hexdigest().upper()
        self.assertIn(expected, result.stdout)
        self.assertEqual(error, "")


if __name__ == "__main__":
    unittest.main()
