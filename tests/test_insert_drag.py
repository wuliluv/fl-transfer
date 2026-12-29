"""The browser can only drag a preset from the exact project it displays."""
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
from fltransfer import export, flp, mixer, model, native_drag, webui
from tests.test_mixer import block, project


class DragInsertTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.path = str(self.root / "混音工程.zip")
        stack.enter_context(patch.object(export.tempfile, "gettempdir", return_value=str(self.root)))
        self.send = stack.enter_context(patch.object(webui.live, "send"))
        self.find = stack.enter_context(patch.object(webui.live, "find_target"))
        self.drag = stack.enter_context(patch.object(native_drag, "drag_file", return_value=True))
        self.api = webui.Api()
        self.api._window = Mock(spec=["native"])
        p = project([block("Master", [("Fruity Limiter", "")]),
                     block("鼓组", [("Fruity Delay 3", "Delay")]), block("鼓组", [("EQUO", "")])])
        source = model.Source.__new__(model.Source)
        source.path, source.project, source.mixer = self.path, p, mixer.read(p)
        self.api._source = source

    def tearDown(self):
        self.send.assert_not_called()
        self.find.assert_not_called()

    def test_one_press_writes_only_the_requested_insert_and_uses_system_drop(self):
        self.assertEqual(self.api.drag_insert(1, self.path), {"ok": True, "files": ["鼓组.fst"]})
        window, fst = self.drag.call_args.args
        self.assertIs(window, self.api._window)
        self.assertEqual(list(self.root.rglob("*.fst")), [fst])
        p = flp.Project.load(fst)
        self.assertEqual(p.format, 64)
        self.assertEqual([e.text() for e in p.events if e.id == 201], ["Fruity Delay 3"])
        self.api.drag_insert(2, self.path)
        other = self.drag.call_args.args[1]
        self.assertEqual(other.name, fst.name)
        self.assertNotEqual(fst, other)
        self.assertEqual([e.text() for e in flp.Project.load(other).events if e.id == 201], ["EQUO"])

    def test_invalid_refused_before_creating_files(self):
        for number in (-1, 3, True, 1.5, "1"):
            self.assertFalse(self.api.drag_insert(number, self.path)["ok"])
        self.assertFalse(self.api.drag_insert(0, "stale.flp")["ok"])
        self.assertFalse(webui.Api().drag_insert(0, "")["ok"])
        self.assertFalse(self.api.drag_begin("i1")["ok"])
        self.assertFalse(self.api.send(["i0"])["ok"])
        self.assertFalse(self.api.send(["p1", "i1"])["ok"])
        self.drag.assert_not_called()
        self.assertFalse(list(self.root.rglob("*.fst")))

    def test_failure_cancel_and_reentry_never_send_to_master(self):
        self.drag.side_effect = [RuntimeError("no OLE"), False, True]
        self.assertIn("no OLE", self.api.drag_insert(1, self.path)["error"])
        self.assertEqual(self.api.drag_insert(1, self.path), {"ok": False, "cancelled": True})
        with self.api._insert_lock:
            self.assertFalse(self.api.drag_insert(1, self.path)["ok"])
        self.assertTrue(self.api.drag_insert(1, self.path)["ok"])
        self.assertEqual(self.drag.call_count, 3)

    def test_reloading_while_exporting_cancels_the_old_drop(self):
        def switched(_):
            self.api._source = None
            return self.root / "stale.fst"

        self.api._source.drag_file = switched
        self.assertTrue(self.api.drag_insert(1, self.path)["cancelled"])
        self.drag.assert_not_called()


class NativeFileDropTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows FileDrop only")
    def test_real_winforms_payload_and_cancel_before_native_drag(self):
        try:
            import clr
            clr.AddReference("System.Windows.Forms")
            from System.Windows.Forms import DataFormats, DragDropEffects
        except (ImportError, RuntimeError):
            self.skipTest("optional pywebview Windows dependencies are unavailable")
        received = []

        class Host:
            def Invoke(self, action):
                action()

            def DoDragDrop(self, data, effects):
                self_effect = int(effects)
                received.append((list(data.GetData(DataFormats.FileDrop)), self_effect))
                return DragDropEffects.Copy

        window = SimpleNamespace(native=Host())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "轨道 01.fst"
            path.write_bytes(export.insert_preset(project([block("Master")]), 0))
            with patch.object(native_drag, "_held", side_effect=[False, True]):
                self.assertFalse(native_drag.drag_file(window, path))
                self.assertTrue(native_drag.drag_file(window, path))
            self.assertEqual(received, [([str(path.resolve())], int(DragDropEffects.Copy | DragDropEffects.Link))])
