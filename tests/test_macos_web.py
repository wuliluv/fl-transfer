"""Cross-platform tests for the Cocoa bridge. The real NSWindow is tested in the app ZIP."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import export, flp, macos, mixer, model, webui
from test_mixer import block, project


class MacWebTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "测试工程.flp"
        self.project = project([block("Master"), block("鼓组", [("Fruity Limiter", "")])])
        self.path.write_bytes(self.project.dump())
        self.api = webui.Api()
        self.api._source = model.Source(self.path)
        self.host = Mock(press=7)
        self.api._window = SimpleNamespace(_fl_drag=self.host)
        for replacement in (
            patch.object(sys, "platform", "darwin"),
            patch.object(Path, "home", return_value=self.root),
            patch.object(export.tempfile, "gettempdir", return_value=str(self.root)),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_file_drop_keeps_the_initiating_press_and_never_sends_to_master(self):
        original = self.api._source.drag_file

        def issue(key):
            self.host.press = 8  # mouse released while serializing the preset
            return original(key)

        self.host.drag.return_value = False
        with patch.object(self.api._source, "drag_file", side_effect=issue), \
                patch.object(webui.live, "send") as send, patch.object(webui.native_drag, "drag_file") as ole:
            result = self.api.drag_insert(1, str(self.path))
        self.assertTrue(result["cancelled"])
        file, press = self.host.drag.call_args.args
        self.assertEqual(press, 7)
        self.assertEqual(flp.Project.load(file).format, 64)
        self.assertEqual(mixer.read(self.project)[1].name, file.stem)
        send.assert_not_called()
        ole.assert_not_called()

    def test_saved_strip_uses_the_same_cocoa_host_as_a_project_card(self):
        with patch.object(webui.favorites, "_store", return_value=self.root / "favorites.json"), \
                patch.object(webui.native_drag, "drag_file") as ole:
            self.assertTrue(self.api.star("i1"))
            self.path.unlink()
            self.api._source = None
            self.host.drag.return_value = True
            self.assertTrue(self.api.drag_favorite(str(self.path), "i1")["ok"])
            file, press = self.host.drag.call_args.args
            self.assertEqual(press, 7)
            self.assertTrue(file.is_file())
            self.assertEqual(flp.Project.load(file).format, 64)
            ole.assert_not_called()

    def test_batch_and_finder_stay_outside_app(self):
        with patch.object(export, "app_dir", side_effect=AssertionError("must not write to app")):
            result = self.api.export_inserts()
        folder = self.root / "FLTransfer" / "混音台预设" / self.path.stem
        self.assertEqual(Path(result["folder"]), folder)
        self.assertEqual(len(list(folder.glob("*.fst"))), 2)
        with patch.object(webui.subprocess, "Popen") as process:
            self.assertTrue(self.api.reveal(str(folder))["ok"])
            process.assert_called_once_with(["/usr/bin/open", str(folder.resolve())], close_fds=True)
            self.assertFalse(self.api.reveal(str(self.path))["ok"])

    def test_find_fl_without_running_process_uses_launch_services(self):
        workspace = Mock()
        workspace.sharedWorkspace.return_value.URLForApplicationWithBundleIdentifier_.return_value = None
        with patch.object(macos, "running_fl", return_value={}), \
                patch.object(macos, "_pyobjc", return_value=(workspace,)), patch.object(Path, "glob", return_value=[]):
            self.assertIsNone(macos.find_fl(None, None))
        workspace.sharedWorkspace.return_value.URLForApplicationWithBundleIdentifier_.assert_called_once_with(
            macos.FL_BUNDLE_ID)

    def test_pointer_requires_travel_and_checks_fl_only_on_release(self):
        for distance, over, expected in [(2, True, (None, False)), (24, False, ((24, 0), False)),
                                         (24, True, ((24, 0), True))]:
            event = Mock()
            event.mouseLocation.side_effect = [SimpleNamespace(x=x, y=0) for x in (0, distance)]
            event.pressedMouseButtons.side_effect = [1, 0]
            with patch.object(macos, "_pyobjc", return_value=(event,)), \
                    patch.object(macos, "pointer_fl_pid", return_value=12 if over else None) as hit:
                self.assertEqual(webui._follow_pointer(threading.Event()), expected)
            self.assertEqual(hit.call_count, int(distance > webui.DRAG_THRESHOLD))
