"""Failed-login limiter and admin-key file permissions (P0 security fixes)."""
import importlib.util
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
import threading
import unittest

from quant_news_monitor.hosted_accounts import LoginRateLimiter, login_rate_key

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("stock_deploy_rate", ROOT / "deploy/manage.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LoginRateLimiterTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.limiter = LoginRateLimiter(limit=3, window=60.0, clock=self.clock)
        self.key = login_rate_key("Alice", "203.0.113.7")

    def fail(self, key=None, times=1):
        for _ in range(times):
            self.limiter.record_failure(key or self.key)

    def test_limit_triggers_and_refused_attempts_do_not_extend_it(self):
        self.fail(times=2)
        self.assertEqual(self.limiter.retry_after(self.key), 0.0)
        self.fail()
        self.assertGreater(self.limiter.retry_after(self.key), 0.0)
        # Attempts refused while limited must not push the window out.
        self.clock.now += 30
        self.fail(times=5)
        self.assertAlmostEqual(self.limiter.retry_after(self.key), 30.0)

    def test_window_expiry_restores_access(self):
        self.fail(times=3)
        self.clock.now += 59
        self.assertGreater(self.limiter.retry_after(self.key), 0.0)
        self.clock.now += 1
        self.assertEqual(self.limiter.retry_after(self.key), 0.0)
        # Sliding window: only the failures still inside it count.
        self.fail(times=2)
        self.clock.now += 30
        self.fail()
        self.assertGreater(self.limiter.retry_after(self.key), 0.0)
        self.clock.now += 31
        self.assertEqual(self.limiter.retry_after(self.key), 0.0)

    def test_success_clears_failures(self):
        self.fail(times=2)
        self.limiter.record_success(self.key)
        self.fail(times=2)
        self.assertEqual(self.limiter.retry_after(self.key), 0.0)

    def test_buckets_are_per_account_and_source_and_normalized(self):
        self.fail(times=3)
        self.assertGreater(self.limiter.retry_after(login_rate_key(" alice ", "203.0.113.7")), 0.0)
        self.assertEqual(self.limiter.retry_after(login_rate_key("Alice", "198.51.100.9")), 0.0)
        self.assertEqual(self.limiter.retry_after(login_rate_key("Bob", "203.0.113.7")), 0.0)
        # Unknown accounts get a bucket too: limiting reveals no existence.
        unknown = login_rate_key("no-such-user", "203.0.113.7")
        self.fail(unknown, times=3)
        self.assertGreater(self.limiter.retry_after(unknown), 0.0)

    def test_memory_is_bounded_and_expired_buckets_are_pruned(self):
        limiter = LoginRateLimiter(limit=3, window=60.0, max_keys=4, clock=self.clock)
        for index in range(20):
            limiter.record_failure(login_rate_key(f"user{index}", "203.0.113.7"))
        self.assertLessEqual(len(limiter._failures), 4)
        self.clock.now += 61
        limiter.record_failure(login_rate_key("fresh", "203.0.113.7"))
        self.assertEqual(len(limiter._failures), 1)

    def test_concurrent_failures_stay_capped(self):
        threads = [threading.Thread(target=self.fail) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(self.limiter._failures[self.key]), 3)
        self.assertGreater(self.limiter.retry_after(self.key), 0.0)

    def test_entry_points_share_the_limiter(self):
        # hosted.py cannot be imported without the full application modules,
        # so guard the wiring at source level; behaviour is covered above
        # and by the hosted route tests.
        hosted = (ROOT / "src/quant_news_monitor/hosted.py").read_text(encoding="utf-8")
        mini = (ROOT / "src/quant_news_monitor/hosted_mini.py").read_text(encoding="utf-8")
        for source in (hosted, mini):
            self.assertIn("login_limiter.retry_after", source)
            self.assertIn("login_limiter.record_failure", source)
            self.assertIn("login_limiter.record_success", source)
            self.assertIn("TOO_MANY_REQUESTS", source)
        self.assertIn("self.login_limiter = LoginRateLimiter()", hosted)


class AdminKeyPermissionTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "POSIX file permissions")
    def test_restrict_admin_key_sets_owner_only_mode(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "admin-key.txt"
            path.write_text("secret\n")
            os.chmod(path, 0o444)
            deploy.restrict_admin_key(path, uid=os.getuid())
            info = path.stat()
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.getuid())

    def test_app_uid_matches_dockerfile_and_no_world_readable_key_remains(self):
        dockerfile = (ROOT / "deploy/Dockerfile").read_text(encoding="utf-8")
        uid = int(re.search(r"useradd --uid (\d+)", dockerfile).group(1))
        self.assertEqual(deploy.APP_UID, uid)
        self.assertIn("USER stock", dockerfile)
        manage = (ROOT / "deploy/manage.py").read_text(encoding="utf-8")
        readme = (ROOT / "deploy/README.md").read_text(encoding="utf-8")
        self.assertNotIn("0o444", manage)
        self.assertNotIn("chmod 444", readme)
        self.assertIn("os.chmod(path, 0o600)", manage)
        self.assertIn("restrict_admin_key(admin_key)", manage)
        self.assertIn(f"chown {uid}:{uid}", readme)
        self.assertIn("chmod 600", readme)


if __name__ == "__main__":
    unittest.main()
