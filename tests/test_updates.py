"""No live network, browser or desktop needed."""
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import live, updates, webui


def release(tag):
    response = io.BytesIO()
    response.geturl = lambda: updates.RELEASES + "/tag/" + tag
    return response


class ReleaseTests(unittest.TestCase):
    def test_numeric_stable_versions(self):
        with patch.object(updates, "__version__", "1.5.9"):
            for tag, available in [("v1.5.10", True), ("2.0.0", True), ("v1.5.9", False),
                                   ("v1.5.8", False), ("v1.4.99", False)]:
                with self.subTest(tag=tag), patch.object(updates, "urlopen", return_value=release(tag)) as get:
                    result = webui.Api().check_update()
                    self.assertEqual(result.get("available"), tag if available else None)
                    self.assertEqual(result["current"], "1.5.9")
                    self.assertEqual(get.call_args.args[0].full_url, updates.RELEASES + "/latest")
                    self.assertLessEqual(get.call_args.kwargs["timeout"], 5)

    def test_fallback_and_non_windows_or_invalid_releases(self):
        for data, expected in [
            ({"tag_name": "v99.0.0"}, "v99.0.0"),
            ({"tag_name": "v99.0.0", "prerelease": True}, None),
            ({"tag_name": "v99.0.0", "draft": True}, None),
            ({"tag_name": "v99.0.0-macos.2"}, None),
            ({"tag_name": "../v99.0.0"}, None),
            ([], None),
        ]:
            with self.subTest(data=data), patch.object(updates, "urlopen", side_effect=[
                    TimeoutError(), io.BytesIO(json.dumps(data).encode())]):
                self.assertEqual(updates.check().get("available"), expected)

    def test_offline_and_untrusted_destination(self):
        fake = Mock()
        fake.__enter__ = lambda obj: obj
        fake.__exit__ = lambda *_: None
        fake.geturl.return_value = "https://other.example/releases/tag/v99.0.0"
        with patch.object(updates, "urlopen", side_effect=[fake, OSError()]):
            self.assertIn("error", updates.check())
        with patch.object(updates.webbrowser, "open", return_value=True) as browser:
            for tag in ("https://other.example", "v3.2.1/evil", "v3.2.1?query", "", None):
                self.assertFalse(webui.Api().open_release(tag))
            browser.assert_not_called()
            self.assertTrue(webui.Api().open_release("v3.2.1"))
            browser.assert_called_once_with(updates.RELEASES + "/tag/v3.2.1")

    def test_topmost_round_trip_and_persistence(self):
        api = webui.Api()
        api._window = SimpleNamespace(on_top=False)
        with patch.object(live, "set_setting") as save:
            self.assertFalse(api.window_topmost())
            save.assert_not_called()
            self.assertTrue(api.window_topmost(True))
            self.assertTrue(api._window.on_top)
            save.assert_called_once_with("topmost", True)
            self.assertTrue(api.window_topmost("false"))
            self.assertFalse(api.window_topmost(False))
            self.assertFalse(api._window.on_top)
            save.assert_called_with("topmost", False)
