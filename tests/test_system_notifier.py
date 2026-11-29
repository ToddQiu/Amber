import base64
import io
import subprocess
import threading
import unittest
from unittest.mock import Mock, patch

from quant_news_monitor.system_notifier import WindowsSystemNotifier


class WindowsSystemNotifierTests(unittest.TestCase):
    def test_notification_uses_hidden_encoded_powershell(self) -> None:
        process = Mock(stdout=io.StringIO("STOCK_NOTIFICATION_SHOWN\n"))
        process.wait.return_value = 0
        with (
            patch("quant_news_monitor.system_notifier.os.name", "nt"),
            patch(
                "quant_news_monitor.system_notifier.shutil.which",
                return_value=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
            ),
            patch("quant_news_monitor.system_notifier.subprocess.Popen", return_value=process) as popen,
        ):
            notifier = WindowsSystemNotifier()
            sent, error = notifier.notify("黄金's alert\n$(exit 99)", "上涨 0.12%\r\n`quoted` 'body'")

        self.assertTrue(sent)
        self.assertIsNone(error)
        command = popen.call_args.args[0]
        encoded = command[command.index("-EncodedCommand") + 1]
        script = base64.b64decode(encoded).decode("utf-16le")
        self.assertIn("NotifyIcon", script)
        self.assertIn("$notice.Text = 'STock'", script)
        self.assertIn("黄金''s alert", script)
        self.assertIn("上涨 0.12%", script)
        self.assertIn("黄金''s alert $(exit 99)", script)
        self.assertIn("`quoted` ''body''", script)
        self.assertNotIn("黄金's alert", command)
        self.assertIn("$ErrorActionPreference = 'Stop'", script)
        self.assertIn("$notice.add_BalloonTipShown({\n        [Console]::Out.WriteLine('STOCK_NOTIFICATION_SHOWN')", script)
        self.assertIn("[Console]::Out.Flush()", script)
        self.assertIn("[System.Windows.Forms.Application]::Run($context)", script)
        self.assertIn("$timer.Interval = 16000", script)
        self.assertNotIn("Start-Sleep", script)
        self.assertNotIn("System.Windows.Forms.Form\n", script)
        self.assertEqual(popen.call_args.kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(popen.call_args.kwargs["stdout"], subprocess.PIPE)
        self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.STDOUT)

    def test_notification_confirmation_does_not_wait_for_balloon_lifetime(self) -> None:
        release = threading.Event()
        exited = threading.Event()

        def wait_for_exit():
            release.wait(1)
            exited.set()
            return 0

        process = Mock(stdout=io.StringIO("STOCK_NOTIFICATION_SHOWN\n"))
        process.wait.side_effect = wait_for_exit
        notifier = WindowsSystemNotifier()
        notifier._powershell = "powershell.exe"
        try:
            with patch("quant_news_monitor.system_notifier.subprocess.Popen", return_value=process):
                self.assertEqual(notifier.notify("title", "body"), (True, None))
            self.assertFalse(exited.is_set())
        finally:
            release.set()

    def test_notification_reports_script_error_and_closes_output(self) -> None:
        process = Mock(stdout=io.StringIO("NotifyIcon initialization failed\n"))
        process.wait.return_value = 1
        notifier = WindowsSystemNotifier()
        notifier._powershell = "powershell.exe"
        with patch("quant_news_monitor.system_notifier.subprocess.Popen", return_value=process):
            sent, error = notifier.notify("title", "body")
        self.assertFalse(sent)
        self.assertIn("NotifyIcon initialization failed", error)
        self.assertTrue(process.stdout.closed)
        process.wait.assert_called_once()

    def test_notification_rejects_exit_without_confirmation(self) -> None:
        process = Mock(stdout=io.StringIO(""))
        process.wait.return_value = 0
        notifier = WindowsSystemNotifier()
        notifier._powershell = "powershell.exe"
        with patch("quant_news_monitor.system_notifier.subprocess.Popen", return_value=process):
            sent, error = notifier.notify("title", "body")
        self.assertFalse(sent)
        self.assertIn("确认", error)

    def test_notification_timeout_terminates_its_process(self) -> None:
        stopped = threading.Event()
        closed = threading.Event()

        class WaitingOutput(io.StringIO):
            def __next__(self):
                stopped.wait(1)
                raise StopIteration

            def close(self):
                super().close()
                closed.set()

        process = Mock(stdout=WaitingOutput())
        process.kill.side_effect = stopped.set
        process.wait.return_value = 1
        notifier = WindowsSystemNotifier()
        notifier._powershell = "powershell.exe"
        with (
            patch("quant_news_monitor.system_notifier.subprocess.Popen", return_value=process),
            patch("quant_news_monitor.system_notifier.DISPLAY_TIMEOUT_SECONDS", 0.01),
        ):
            sent, error = notifier.notify("title", "body")
        self.assertFalse(sent)
        self.assertIn("超时", error)
        process.kill.assert_called_once()
        self.assertTrue(closed.wait(1))

    def test_notification_reports_process_start_failure(self) -> None:
        notifier = WindowsSystemNotifier()
        notifier._powershell = "powershell.exe"
        with patch("quant_news_monitor.system_notifier.subprocess.Popen", side_effect=OSError("denied")):
            sent, error = notifier.notify("title", "body")
        self.assertFalse(sent)
        self.assertIn("启动失败", error)

    def test_notification_reports_unavailable_outside_windows(self) -> None:
        with patch("quant_news_monitor.system_notifier.os.name", "posix"):
            notifier = WindowsSystemNotifier()

        sent, error = notifier.notify("test", "body")

        self.assertFalse(sent)
        self.assertIn("不可用", error)


if __name__ == "__main__":
    unittest.main()
