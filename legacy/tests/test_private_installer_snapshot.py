import gzip
import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path

from legacy.scripts.build_private_installer import snapshot
from quant_news_monitor.short_term_research import MinuteResearch


class PrivateInstallerSnapshotTests(unittest.TestCase):
    def test_encrypted_openai_credentials_are_not_migrated_or_shared(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "config.json").write_text('{"portfolio":{"positions":[]},"storage":{},"sources":{}}', encoding="utf-8")
            secret = root / ".credentials" / "openai.dpapi"
            secret.parent.mkdir()
            secret.write_bytes(b"synthetic-encrypted-secret")
            with redirect_stdout(io.StringIO()):
                manifest = snapshot(root, root / "bundle")
            paths = [entry["path"] for entry in manifest["files"]]
            self.assertFalse(any(".credentials" in path or ".dpapi" in path for path in paths))

    def test_committed_minute_wal_restores_with_history_and_refuses_overwrite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is required to exercise the shipped private-profile restore")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = {"storage": {"database": "old/monitor.db", "alerts": "old/alerts.jsonl"},
                      "sources": {"inbox": "old/inbox.jsonl"},
                      "portfolios": [{"name": "fixture", "positions": []}],
                      "fixture_private_value": "synthetic-credential-not-for-output"}
            (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
            database = root / "data/minute-research.db"
            MinuteResearch(database, None)
            bundle, profile = root / "bundle", root / "restored"
            with closing(sqlite3.connect(database)) as writer:
                self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("INSERT INTO targets(market,symbol) VALUES('US','TEST')")
                writer.execute("INSERT INTO bars VALUES('US','TEST',1,'2026-11-02','{\"close\":100}')")
                writer.execute("INSERT INTO selections VALUES('US','TEST',30,'trend20',0,0)")
                writer.execute("INSERT INTO iterations VALUES('iteration','US','TEST',1,1,'{}')")
                writer.execute("INSERT INTO forecasts VALUES('forecast','US','TEST',1,2,'manual',NULL,'{}')")
                writer.execute("INSERT INTO outcomes VALUES('forecast','evaluated','{}')")
                writer.execute("INSERT INTO changes VALUES('change','US','TEST',30,1,'trend20','flat',1,'fixture','iteration')")
                writer.commit()
                self.assertGreater(database.with_name(database.name + "-wal").stat().st_size, 0)
                output = io.StringIO()
                with redirect_stdout(output):
                    manifest = snapshot(root, bundle)
                self.assertNotIn(config["fixture_private_value"], output.getvalue())
                self.assertEqual(manifest["minute_research_counts"],
                                 {name: 1 for name in ("targets", "bars", "settings", "selections", "iterations", "forecasts", "outcomes", "changes")})
                self.assertIsNone(manifest["credentials_included"])
                self.assertEqual(manifest["credentials_check"], "not_checked")
                entry = next(file for file in manifest["files"] if file["path"] == "data/minute-research.db")
                raw = gzip.decompress((bundle / entry["archive"]).read_bytes())
                self.assertEqual(hashlib.sha256(raw).hexdigest(), entry["sha256"])
                self.assertEqual(len(raw), entry["bytes"])
                restore = Path(__file__).resolve().parents[1] / "desktop/restore-private-profile.cjs"
                command = [node, str(restore), str(bundle), str(profile)]
                restored = subprocess.run(command, capture_output=True, text=True, timeout=30)
                self.assertEqual(restored.returncode, 0, restored.stderr)
                self.assertEqual((profile / "data/minute-research.db").read_bytes(), raw)
                with closing(sqlite3.connect(profile / "data/minute-research.db")) as db:
                    self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0], "ok")
                    self.assertEqual(db.execute("SELECT payload FROM bars").fetchone()[0], '{"close":100}')
                    self.assertEqual(db.execute("SELECT status FROM outcomes").fetchone()[0], "evaluated")
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                        db.execute("DELETE FROM forecasts")
                repeated = subprocess.run(command, capture_output=True, text=True, timeout=30)
                self.assertNotEqual(repeated.returncode, 0)
                self.assertIn("Existing STock profile was preserved", repeated.stderr)
                self.assertEqual((profile / "data/minute-research.db").read_bytes(), raw)
                restored_config = json.loads((profile / "config.json").read_text(encoding="utf-8"))
                self.assertEqual(restored_config["storage"]["database"], "data/monitor.db")
                self.assertEqual(restored_config["fixture_private_value"], config["fixture_private_value"])


if __name__ == "__main__":
    unittest.main()
