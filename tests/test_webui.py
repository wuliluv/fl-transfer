"""Tests for the web window's bridge."""

import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fltransfer import export, webui  # noqa: E402
from fltransfer.favorites import Favorite  # noqa: E402

from tests.test_mixer import block, project  # noqa: E402
from tests.test_transfer import channel, project as flp_project  # noqa: E402


class ApiProjectsTest(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        self.root = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.object(webui.live, "_settings_path", return_value=self.root / "settings.json"))
        contexts.enter_context(patch.object(webui.live, "_memo_path", return_value=self.root / "targets.json"))
        contexts.enter_context(patch.dict(sys.modules, webview=SimpleNamespace(OPEN_DIALOG=1)))
        self.stars = []
        contexts.enter_context(patch.object(webui, "load_favorites", return_value=self.stars))
        self.raw = flp_project([channel(0, "Kick")], {}).dump()
        self.flp = self.root / "First.flp"
        self.flp.write_bytes(self.raw)
        self.api = webui.Api()
        self.api._window = Mock()

    def test_desktop_theme_survives_restart_without_changing_history(self):
        self.assertEqual(self.api.appearance(), 0)
        self.assertTrue(self.api.open(str(self.flp))["ok"])
        self.assertEqual(self.api.appearance(2), 2)
        self.assertTrue(self.api.sidebar_compact(True))
        self.assertTrue(self.api.window_topmost(True))
        fresh = webui.Api()
        fresh._window = SimpleNamespace(on_top=webui.live.setting("topmost", False))
        self.assertEqual(fresh.appearance(), 2)
        self.assertEqual(fresh.appearance(99), 2)
        self.assertTrue(fresh.sidebar_compact())
        self.assertTrue(fresh.window_topmost())
        self.assertFalse(fresh.window_topmost(False))
        self.assertFalse(webui.live.setting("topmost"))
        self.assertTrue(fresh.sidebar_compact())
        self.assertEqual(fresh.appearance(), 2)
        self.assertEqual([p["name"] for p in fresh.projects()], ["First.flp"])

    def test_preferences_report_failed_writes_and_do_not_leave_window_pinned(self):
        self.api._window.on_top = False
        with patch.object(webui.live.storage, "atomic_write", side_effect=PermissionError()):
            for change in (lambda: self.api.window_topmost(True), lambda: self.api.appearance(1),
                           lambda: self.api.sidebar_compact(True)):
                with self.assertRaisesRegex(OSError, "settings.json"):
                    change()
        self.assertFalse(self.api._window.on_top)

    def test_native_incoming_drop_only_passes_a_single_project_path(self):
        window = self.api._window
        webui._enable_file_drop(window)
        dropped = window.dom.document.on.call_args.args[1]
        for paths in ([], ["C:/Preset.fst"], ["A.flp", "B.zip"]):
            dropped({"dataTransfer": {"files": [{"pywebviewFullPath": path} for path in paths]}})
        window.run_js.assert_not_called()
        dropped({"dataTransfer": {"files": [{"pywebviewFullPath": "C:/test project.ZIP"}]}})
        self.assertIn("C:/test project.ZIP", window.run_js.call_args.args[0])

    def test_opened_and_favorite_projects_remain_after_restarting(self):
        zipped = self.root / "Second.zip"
        with ZipFile(zipped, "w") as archive:
            archive.writestr("Second.flp", self.raw)
        favorite = self.root / "Favorite.flp"
        favorite.write_bytes(self.raw)
        self.stars.append(Favorite(str(favorite), "c0", "Kick", "channel", favorite.name))

        self.api._window.create_file_dialog.side_effect = [(str(self.flp),), str(zipped)]
        with patch.object(webui.model, "recent_projects", return_value=[str(self.root / "Other.flp")]) as recent:
            self.assertEqual([p["name"] for p in self.api.projects()], ["Favorite.flp"])
            self.assertTrue(self.api.open_file()["ok"])
            self.assertTrue(self.api.open_file()["ok"])
            recent.assert_not_called()

        alias = str(self.root / "unused" / ".." / self.flp.name)
        self.stars.append(Favorite(alias, "c0", "Kick", "channel", self.flp.name))
        entries = {p["name"]: p for p in self.api.projects()}
        self.assertEqual(set(entries), {"Favorite.flp", "First.flp", "Second.zip"})
        self.assertEqual(len(self.api.projects()), 3)
        self.assertEqual(entries["First.flp"]["stars"], 1)
        self.assertTrue(entries["Second.zip"]["open"])

        restarted = webui.Api()
        self.assertEqual({p["name"] for p in restarted.projects()}, set(entries))
        self.assertFalse(restarted.current()["ok"])

    def test_failed_and_cancelled_opens_keep_the_previous_project(self):
        broken = self.root / "Broken.flp"
        broken.write_bytes(b"not a project")
        self.assertTrue(self.api.open(str(self.flp))["ok"])
        self.api._window.create_file_dialog.side_effect = [(str(broken),), None]
        self.assertFalse(self.api.open_file()["ok"])
        self.assertEqual(self.api.open_file(), {"ok": False})
        self.assertEqual(self.api.current()["path"], str(self.flp))
        self.assertEqual([p["name"] for p in webui.Api().projects()], ["First.flp"])


class ApiRevealTest(unittest.TestCase):
    def api_for(self, folder: Path):
        path = folder / "song.flp"
        api = webui.Api()
        api._source = SimpleNamespace(project=project([block("Master", [("Fruity Soft Clipper", "")]),
                                                       block("Drums")]), path=str(path))
        return api

    def test_click_writes_the_presets_and_selects_the_matching_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = self.api_for(Path(tmp))
            calls = []
            with patch.object(export, "app_dir", return_value=Path(tmp) / "app"), \
                    patch.object(webui.subprocess, "Popen", side_effect=lambda args, **kw: calls.append(args)):
                result = api.reveal_insert(1)

            self.assertTrue(result["ok"], result)
            self.assertEqual(result["name"], "Drums.fst")
            self.assertEqual(len(calls), 1)
            expected = ["/usr/bin/open", "-R"] if sys.platform == "darwin" else ["explorer", "/select,"]
            self.assertEqual(calls[0][:2], expected)
            self.assertTrue(calls[0][2].endswith("Drums.fst"))
            self.assertTrue(Path(calls[0][2]).exists())

    def test_a_second_click_reuses_the_files_already_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = self.api_for(Path(tmp))
            calls = []
            with patch.object(export, "app_dir", return_value=Path(tmp) / "app"), \
                    patch.object(webui.subprocess, "Popen", side_effect=lambda args, **kw: calls.append(args)):
                api.reveal_insert(0)
                api.reveal_insert(0)

            self.assertEqual(len(calls), 2)
            self.assertTrue(calls[0][2].endswith("Master.fst"))

    def test_a_number_past_the_end_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = self.api_for(Path(tmp))
            with patch.object(export, "app_dir", return_value=Path(tmp) / "app"):
                self.assertFalse(api.reveal_insert(9)["ok"])

    def test_no_project_is_refused(self):
        self.assertFalse(webui.Api().reveal_insert(0)["ok"])


if __name__ == "__main__":
    unittest.main()
