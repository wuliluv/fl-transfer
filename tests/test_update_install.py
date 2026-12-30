"""No installer, network connection or real user data is needed for these checks."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import updates, webui  # noqa: E402


class Response(io.BytesIO):
    def __init__(self, body: bytes, host="release-assets.githubusercontent.com"):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body))}
        self.host = host

    def geturl(self):
        return f"https://{self.host}/asset"


class InstallTests(unittest.TestCase):
    def setUp(self):
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        self.root = Path(ctx.enter_context(tempfile.TemporaryDirectory())) / "应用 with spaces"
        self.root.mkdir()
        self.stage = self.root / "temporary"
        self.tag = "v1.5.10"
        self.filename = "FL-Transfer-Setup-1.5.10-x64.exe"
        self.body = b"test fixture only" * 20000
        self.digest = hashlib.sha256(self.body).hexdigest()
        self.sums = f"{self.digest}  {self.filename}\n".encode()
        self.api = webui.Api()
        self.api._window = Mock()
        ctx.enter_context(patch.object(sys, "platform", "win32"))
        ctx.enter_context(patch.object(sys, "executable", str(self.root / "FL Transfer.exe")))
        ctx.enter_context(patch.object(sys, "frozen", True, create=True))
        ctx.enter_context(patch.object(updates, "__version__", "1.5.9"))
        ctx.enter_context(patch.object(updates, "_stage", return_value=self.stage))
        self.fetch = ctx.enter_context(patch.object(updates, "_fetch_tag", return_value=self.tag))
        self.get = ctx.enter_context(patch.object(updates, "urlopen"))
        self.launch = ctx.enter_context(patch.object(updates.subprocess, "Popen"))
        self.get.side_effect = [Response(self.sums), Response(self.body)]

    def ready(self, argv, cwd):
        self.assertEqual(cwd, self.stage)
        self.assertEqual(Path(argv[0]).read_bytes(), self.body)
        self.assertEqual(self.api.update_progress()["phase"], "installing")
        self.assertFalse(self.api.cancel_update())
        self.api._window.destroy.assert_not_called()
        (cwd / "ready").write_text("1")

    def test_installed_handoff_and_resume(self):
        for suffix in ("exe", "dat"):
            (self.root / ("unins000." + suffix)).touch()
        project = self.root / "before.zip"
        project.touch()
        self.api._source = Mock(path=str(project), _opened_favorite=None)
        self.launch.side_effect = self.ready
        self.assertTrue(self.api.install_update(self.tag)["ok"])
        self.assertEqual([c.args[0].full_url for c in self.get.call_args_list],
                         [f"{updates.RELEASES}/download/{self.tag}/{s}" for s in ("SHA256SUMS.txt", self.filename)])
        argv = self.launch.call_args.args[0]
        # GitHub's Windows runners use an 8.3 alias for the temp folder.
        target = next(a[5:] for a in argv if a.startswith("/DIR="))
        self.assertTrue(Path(target).samefile(self.root))
        self.assertIn("/NORESTART", argv)
        self.assertIn("/NOCLOSEAPPLICATIONS", argv)
        self.assertNotIn("/FLPORTABLE=1", argv)
        token = next(a.split("=")[1] for a in argv if a.startswith("/FLTOKEN="))
        self.api._window.destroy.assert_called_once()
        self.assertFalse(self.api.install_update(self.tag)["ok"])
        self.launch.assert_called_once()
        with patch.object(updates, "__version__", "1.5.10"), patch.object(updates.threading, "Thread"):
            self.assertEqual(updates.resume(token), (str(project), "ok"))
        project.unlink()
        with patch.object(updates.threading, "Thread"):
            self.assertEqual(updates.resume(token), ("", "failed"))
        self.assertEqual(updates.resume("../../file"), ("", ""))

    def test_portable_update_stays_portable_and_does_not_reopen_a_saved_snapshot(self):
        self.api._source = Mock(path="saved.flp", _opened_favorite=object())
        self.launch.side_effect = self.ready
        self.assertTrue(self.api.install_update(self.tag)["ok"])
        self.assertIn("/FLPORTABLE=1", self.launch.call_args.args[0])
        self.assertEqual(json.loads((self.stage / "resume.json").read_text("utf8"))["source"], "")

    def test_invalid_or_stale_requests_never_download(self):
        for tag in (None, 1, "", "1.5.8", "v1.5.9", "../v1.5.10", "v2.0.0-rc", "v1.5.11", "v1.5.10?x"):
            self.assertFalse(self.api.install_update(tag)["ok"])
        with patch.object(sys, "frozen", False):
            self.assertFalse(self.api.install_update(self.tag)["ok"])
        with self.api._send_lock:
            self.assertFalse(self.api.install_update(self.tag)["ok"])
        self.get.assert_not_called()
        self.launch.assert_not_called()
        self.api._window.destroy.assert_not_called()

    def test_invalid_downloads_do_not_close_the_application(self):
        truncated = Response(self.body)
        truncated.headers["Content-Length"] = str(len(self.body) + 1)
        for downloads in ([TimeoutError()], [Response(b"not a manifest")], [Response(self.sums * 2)],
                          [Response(self.sums.upper())], [Response(self.sums, "github.com.example.org")],
                          [Response(self.sums), Response(self.body, "untrusted.example")],
                          [Response(self.sums), Response(b"truncated")], [Response(self.sums), truncated],
                          [Response(self.sums), TimeoutError()]):
            with self.subTest(downloads=downloads):
                self.get.side_effect = downloads
                self.assertIn("error", self.api.install_update(self.tag))
                self.assertEqual(self.api.update_progress()["phase"], "idle")
                self.assertFalse(self.stage.exists())
        self.launch.assert_not_called()
        self.api._window.destroy.assert_not_called()

    def test_cancellation_and_retry(self):
        payload = Response(self.body)
        read = payload.read

        def cancel_after_first_chunk(size):
            if payload.tell():
                progress = self.api.update_progress()
                self.assertEqual(progress["phase"], "downloading")
                self.assertGreater(progress["received"], 0)
                self.assertFalse(self.api.install_update(self.tag)["ok"])
                self.assertTrue(self.api.cancel_update())
            return read(size)

        payload.read = cancel_after_first_chunk
        self.get.side_effect = [Response(self.sums), payload]
        self.assertTrue(self.api.install_update(self.tag)["cancelled"])
        self.assertFalse(self.stage.exists())
        self.launch.assert_not_called()
        self.api._window.destroy.assert_not_called()
        self.get.side_effect = [Response(self.sums), Response(self.body)]
        self.launch.side_effect = self.ready
        self.assertTrue(self.api.install_update(self.tag)["ok"])

    def test_setup_must_be_ready_before_exiting(self):
        self.launch.return_value.poll.return_value = 5
        self.assertIn("error", self.api.install_update(self.tag))
        self.assertFalse(self.stage.exists())
        self.api._window.destroy.assert_not_called()
