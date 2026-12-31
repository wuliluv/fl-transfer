"""Windows WebView handoffs, with no real keyboard input or FL process launches."""
import inspect
import os
import sys
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import diagnostics, export, flp, live, model, native_drag, storage, webui
from test_transfer import channel, layered_source, note, project, target


class LocalDiagnostics(unittest.TestCase):
    def setUp(self):
        stack = self.context = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(storage, "directory", return_value=self.root))
        stack.enter_context(patch.object(storage, "persistent", side_effect=lambda n: self.root / n))
        stack.enter_context(patch.object(diagnostics, "_folder", None))
        stack.enter_context(patch.object(diagnostics, "_unsaved", diagnostics.deque(maxlen=300)))
        diagnostics.start()

    def test_rotation_reopen_and_bad_lines(self):
        with patch.object(diagnostics, "MAX_BYTES", 640):
            for n in range(40):
                diagnostics.write("发送", f"记录{n}")
            folder = self.root / "Logs"
            self.assertEqual(len(list(folder.glob("*.log"))), diagnostics.FILES)
            self.assertTrue(all(p.stat().st_size <= 640 for p in folder.glob("*.log")))
            with (folder / "FL-Transfer.log").open("ab") as log:
                log.write(b'\xff\n{}\n"not an event"\n')
            self.assertEqual([r["text"] for r in diagnostics.recent(2)["rows"]], ["记录39", "记录38"])
            diagnostics.start()
            self.assertEqual(diagnostics.recent(2)["rows"][1]["text"], "记录39")

    def test_read_only_storage_falls_back_to_a_bounded_history(self):
        file = self.root / "readonly"
        file.write_bytes(b"test")
        diagnostics.start(file)
        for i in range(320):
            diagnostics.write("操作", str(i))
        status = diagnostics.recent()
        self.assertTrue(status["volatile"])
        self.assertEqual(len(status["rows"]), 300)
        self.assertEqual(status["rows"][0]["text"], "319")
        self.assertEqual(file.read_bytes(), b"test")
        self.assertFalse(webui.Api().open_log_folder()["ok"])

    def test_export_respects_cancel_and_existing_files(self):
        api = webui.Api()
        choose = Mock(return_value=None)
        api._window = SimpleNamespace(create_file_dialog=choose)
        with patch.dict(sys.modules, {"webview": SimpleNamespace(SAVE_DIALOG=1)}):
            self.assertTrue(api.export_logs("操作记录")["cancelled"])
            choose.return_value = (str(self.root / "report"),)
            result = api.export_logs("操作记录")
            self.assertTrue(result["ok"])
            file = self.root / "report.txt"
            self.assertFalse(api.export_logs("第二次")["ok"])
            self.assertEqual(file.read_text(encoding="utf-8-sig"), "操作记录")

    def test_bridge_signatures_and_error_recording(self):
        api = webui.Api()
        self.assertEqual(inspect.getfullargspec(api.drag_begin).args, ["self", "key", "source_path", "token"])
        self.assertEqual(inspect.getfullargspec(api.drag_insert).args, ["self", "number", "source_path"])
        self.assertFalse(api.open(str(self.root / "gone.flp"))["ok"])
        latest = api.logs()["rows"]
        self.assertEqual(latest[0]["level"], "error")
        self.assertIn("gone.flp", latest[0]["text"])
        self.assertTrue(latest[0]["action"])
        self.assertEqual(latest[0]["action"], latest[2]["action"])
        self.assertFalse(latest[-1]["action"])
        api.log_ui_error("WebView2 error")
        self.assertEqual(api.logs()["rows"][0]["category"], "界面")


@unittest.skipUnless(sys.platform == "win32", "WebView2 on Windows")
class WindowsDelivery(unittest.TestCase):
    def setUp(self):
        LocalDiagnostics.setUp(self)
        ctx = self.context.enter_context
        self.home = self.root / "Image-Line"
        self.dest = self.home / "FL Studio" / "Projects" / "Test Mix" / "Test Mix.flp"
        self.dest.parent.mkdir(parents=True)
        self.dest.write_bytes(target().dump())
        self.windows = ctx(patch.object(live, "fl_windows", return_value=[(12, 55, "Test Mix.flp - FL Studio")]))
        ctx(patch.object(live, "fl_registry_paths", return_value=[("Shared data", str(self.home))]))
        ctx(patch.object(live, "fl_blocked", return_value=False))
        ctx(patch.object(live, "last_save_log", ""))
        ctx(patch.object(export, "_session_root", self.root / "drag"))
        ctx(patch.object(model, "recent_projects", return_value=[]))
        ctx(patch.object(live, "press_save", side_effect=AssertionError("never send real keys")))
        self.save = ctx(patch.object(live, "save_in_fl",
                        side_effect=lambda hwnd, path, **kw: live._read_target_project(path)))
        self.send = ctx(patch.object(live, "send"))
        self.ole = ctx(patch.object(native_drag, "drag_file", return_value=True))
        self.path = self.root / "Transfer Source.flp"
        self.curve = [flp.Event(234, b"automation points"), flp.Event(228, b"tracking"), flp.Event(218, b"envelope")]
        self.path.write_bytes(project([channel(0, "Keys"), channel(1, "Bass"),
                                       channel(2, "Pan", kind=model.AUTOMATION, extra=self.curve)],
                                      {2: ("Keys", [note(0, 0), note(48, 1)])}).dump())
        self.api = webui.Api()
        self.api._source = model.Source(str(self.path))

    def test_redirected_project_folder_with_empty_recent_list(self):
        result = self.api.target()
        self.assertEqual(result["target"]["channels"], 2)
        self.assertEqual(result["target"]["nextPattern"], 2)
        self.assertEqual(self.api.target(), result)
        self.assertEqual(sum(r["category"] == "目标" for r in self.api.logs()["rows"]), 1)
        self.save.assert_not_called()

    def test_ambiguous_name_requires_a_real_pinned_file_and_forgets_old_window(self):
        other = self.dest.parent.parent / self.dest.name
        other.write_bytes(target().dump())
        self.assertEqual(self.api.target()["needPath"], self.dest.name)
        self.assertFalse(self.api.pin_project(str(self.path))["ok"])
        self.assertTrue(self.api.pin_project(str(self.dest))["ok"])
        self.assertEqual(self.api._find_target().path, str(self.dest))
        self.windows.return_value = [(13, 66, "Test Mix.flp - FL Studio")]
        self.assertEqual(self.api.target()["needPath"], self.dest.name)

    def test_drag_layer_binds_to_the_drop_window_and_advances_only_channels(self):
        self.path.write_bytes(layered_source().dump())
        self.api._source = model.Source(self.path)
        with patch.object(webui, "_follow_pointer", return_value=((4, 9), 55)):
            result = self.api.drag_begin("c0", str(self.path), "layer")
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["nextChannel"], result["nextPattern"]), (5, 2))
        self.assertEqual((result["layerCount"], result["addedChannels"], result["patterns"]), (1, 3, 0))
        self.save.assert_called_once()
        self.assertEqual(self.save.call_args.args, (12, str(self.dest)))
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.kwargs["pattern_target"].pid, 55)
        preset = flp.Project.load(self.send.call_args.args[0])
        self.assertEqual([c["name"] for c in preset.channels()], ["Child A", "Child B", "Layer Lead"])
        self.assertEqual(preset.channels()[-1]["children"], [3, 2])
        self.assertFalse(preset.patterns())
        self.ole.assert_not_called()

    def test_layer_cannot_fall_back_to_plain_preset_when_target_is_unknown(self):
        self.path.write_bytes(layered_source().dump())
        self.api._source = model.Source(self.path)
        self.windows.return_value = [(12, 55, "Unknown project.flp - FL Studio")]
        with patch.object(webui, "_follow_pointer", return_value=((4, 9), 55)):
            result = self.api.drag_begin("c0", str(self.path), "layer")
        self.assertEqual(result["needPath"], "Unknown project.flp")
        self.save.assert_not_called()
        self.send.assert_not_called()
        self.ole.assert_not_called()

    def test_drag_pattern_saves_then_sends_new_indices_with_window_binding(self):
        with patch.object(webui, "_follow_pointer", return_value=((4, 9), 55)):
            result = self.api.drag_begin("p2", str(self.path), "a")
        self.assertTrue(result["ok"], result)
        self.save.assert_called_once()
        self.assertEqual(self.save.call_args.args, (12, str(self.dest)))
        self.send.assert_called_once()
        sent = self.send.call_args
        self.assertTrue(sent.kwargs["wait"])
        self.assertEqual(sent.kwargs["pattern_target"].pid, 55)
        preset = flp.Project.load(sent.args[0])
        self.assertEqual((preset.format, len(preset.channels())), (32, 2))
        notes = next(e.data for e in preset.events if e.id == flp.PAT_NOTES)
        self.assertEqual([n[2] for n in flp.NOTE_STRUCT.iter_unpack(notes)], [2, 3])
        self.assertEqual({e.value for e in preset.events if e.id == flp.PAT_NEW}, {2})
        rows = self.api.logs()["rows"]
        self.assertEqual(len({r["action"] for r in rows if r["action"]}), 1)
        self.assertTrue(any("目标通道数" in r["text"] for r in rows))
        self.assertTrue((self.root / "save.log").exists())

    def test_missing_target_logged_before_save_and_retry_after_pinning(self):
        self.windows.return_value = [(12, 55, "Unlisted Transfer File.flp - FL Studio")]
        with patch.object(webui, "_follow_pointer", return_value=((1, 1), 55)):
            result = self.api.drag_begin("p2", str(self.path), "a")
        self.assertEqual(result["needPath"], "Unlisted Transfer File.flp")
        logs = self.api.logs()["rows"]
        self.assertIn(result["needPath"], logs[0]["text"])
        self.assertEqual(logs[0]["level"], "error")
        self.assertTrue(any("落点" == e["category"] for e in logs))
        self.save.assert_not_called()
        self.send.assert_not_called()
        missing = self.root / result["needPath"]
        missing.write_bytes(target().dump())
        self.assertTrue(self.api.pin_project(str(missing))["ok"])
        self.assertTrue(self.api.send(["p2"])["ok"])
        self.assertEqual(self.save.call_args.args[1], str(missing))

    def test_cancelled_stale_or_wrong_window_never_sends(self):
        for release in [(None, None), ((0, 0), None), ((0, 0), 56)]:
            with patch.object(webui, "_follow_pointer", return_value=release):
                self.assertFalse(self.api.drag_begin("p2", str(self.path), "a")["ok"])
        def stop(event):
            self.api.drag_cancel("older")
            self.assertFalse(event.is_set())
            self.api.drag_cancel("active")
            return (0, 0), 55
        with patch.object(webui, "_follow_pointer", side_effect=stop):
            self.assertTrue(self.api.drag_begin("p2", str(self.path), "active")["cancelled"])
        self.assertFalse(self.api.drag_begin("p2", "stale", "a")["ok"])
        self.assertIsNone(self.api._drag)
        self.save.assert_not_called()
        self.send.assert_not_called()

    def test_automation_without_a_saved_target_preserves_curve_and_cancel_never_resends(self):
        self.windows.return_value = [(12, 55, "FL Studio")]
        with patch.object(live, "find_target", side_effect=AssertionError):
            self.assertFalse(self.api.drag_automation("c0", str(self.path))["ok"])
            self.assertFalse(self.api.drag_automation("c2", "stale")["ok"])
            self.assertTrue(self.api.drag_automation("c2", str(self.path))["native"])
            self.ole.assert_called_once()
            file = self.ole.call_args.args[1]
            preset = flp.Project.load(file)
            self.assertEqual((file.suffix, preset.format, preset.n_channels), (".fst", 32, 1))
            self.assertEqual([e.data for e in preset.events if e.id in (234, 228, 218)], [e.data for e in self.curve])
            self.ole.return_value = False
            self.assertTrue(self.api.drag_automation("c2", str(self.path))["cancelled"])
            self.send.assert_not_called()
            self.assertTrue(self.api.send(["c2"])["ok"])
            self.send.assert_called_once_with(file, wait=True)
        self.save.assert_not_called()

    def test_fast_release_detached_window_webview_child_and_escape(self):
        user = Mock()
        user.GetAsyncKeyState.return_value = 0
        user.GetCursorPos.return_value = True
        user.WindowFromPoint.return_value = 900
        user.GetAncestor.return_value = 901
        owners = {900: 55, 901: 55}
        user.GetWindowThreadProcessId.side_effect = lambda hwnd, ptr: setattr(ptr._obj, "value", owners[hwnd])
        stop = threading.Event()
        self.assertEqual(webui._windows_release(user, stop), ((0, 0), 55))
        owners.update({900: 70, 901: os.getpid()})
        self.assertEqual(webui._windows_release(user, stop), (None, None))
        owners[901] = 70
        self.assertEqual(webui._windows_release(user, stop), ((0, 0), None))
        user.GetAsyncKeyState.return_value = 0x8000
        self.assertEqual(webui._windows_release(user, stop), (None, None))
