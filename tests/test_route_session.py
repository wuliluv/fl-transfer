"""Session lifecycle with the real controller source, without a user registry or a live DAW."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import diagnostics, live, route_bridge, route_port, route_session, webui
from fltransfer.transfer import TransferError


class MidiSettings(unittest.TestCase):
    def test_assigns_a_nonzero_free_port_without_touching_other_devices(self):
        db = {("input", "keys"): {"Port": "237"}, ("output", "knobs"): {"Port": "236"}}
        settings = route_port.assignment(db)
        self.assertEqual(settings["Port"], "235")
        self.assertEqual(settings["ScriptFolder"], "FL Transfer Routes")
        self.assertEqual(settings["Type"], "-3")
        self.assertEqual(settings["Enabled"], "1")
        self.assertEqual(len(db), 2)

    def test_preserve_custom_port_fix_unassigned_and_refuse_foreign_script(self):
        own = {"ScriptFolder": route_port.SCRIPT, "Type": "-3", "Port": "25", "Enabled": "1"}
        db = {("input", "fl transfer"): own}
        self.assertEqual(route_port.assignment(db)["Port"], "25")
        own["Port"] = "-1"
        self.assertEqual(route_port.assignment(db)["Port"], "237")
        own.update({"ScriptFolder": "Keys", "Type": "-3"})
        with self.assertRaises(TransferError):
            route_port.assignment(db)
        own.update({"ScriptFolder": "", "Port": "42", "Type": "0"})
        with self.assertRaises(TransferError):
            route_port.assignment(db)
        self.assertEqual(route_port.assignment(db, "42")["ScriptFolder"], route_port.SCRIPT)

    def test_no_install_or_launch_if_not_needed(self):
        ports = route_port.MidiPort()
        with patch.object(route_port, "inputs", return_value=["FL Transfer"]), \
                patch.object(route_port, "loop_path") as lookup, patch.object(route_port, "prepare_loop") as prepare:
            self.assertEqual(ports.open(), "available")
            lookup.assert_not_called()
            prepare.assert_not_called()
        with patch.object(route_port, "inputs", return_value=["Keyboard"]), \
                patch.object(route_port, "loop_path", return_value=None), \
                patch.object(route_port, "install_loop") as install:
            self.assertEqual(ports.open(), "missing")
            install.assert_not_called()

    def test_first_launch_adds_only_the_dedicated_port_and_preserves_shared_ports(self):
        registry = MagicMock()
        key = registry.CreateKey.return_value.__enter__.return_value
        for existing in [{}, {"Other": "Keys"}, {"FL Transfer": "FL Transfer"}]:
            with self.subTest(existing=existing), patch.dict(sys.modules, winreg=registry), \
                    patch.object(route_port, "_loop_ports", return_value=existing):
                registry.reset_mock()
                self.assertEqual(route_port.prepare_loop(), "Other" not in existing)
                if route_port.PORT in existing:
                    registry.SetValueEx.assert_not_called()
                else:
                    registry.SetValueEx.assert_called_once_with(
                        key, route_port.PORT, 0, registry.REG_SZ, route_port.PORT)

    def test_cold_launch_once_and_reopen_despite_stale_winmm_entry(self):
        ports = route_port.MidiPort()
        visible = ["Keyboard"]
        exe = Path("test") / "loopMIDI.exe"
        with patch.object(route_port, "inputs", return_value=visible), \
                patch.object(route_port, "loop_path", return_value=exe), \
                patch.object(route_port, "loop_running", return_value=False) as running, \
                patch.object(route_port, "_loop_ports", return_value={route_port.PORT: route_port.PORT}), \
                patch.object(route_port, "prepare_loop", return_value=True) as prepare, \
                patch.object(route_port.subprocess, "STARTUPINFO", create=True) as info, \
                patch.object(route_port.subprocess, "STARTF_USESHOWWINDOW", 1, create=True), \
                patch.object(route_port.subprocess, "Popen") as spawn:
            info.return_value.dwFlags = 0
            child = spawn.return_value
            child.poll.return_value = None
            self.assertEqual(ports.open(), "opening")
            running.return_value = True
            self.assertEqual(ports.open(), "opening")
            visible.append(route_port.PORT)
            self.assertEqual(ports.open(), "available")
            self.assertEqual(spawn.call_count, 1)
            self.assertEqual(spawn.call_args.args[0], [str(exe)])
            self.assertEqual(info.return_value.wShowWindow, 0)
            ports.close()
            child.terminate.assert_called_once()
            running.return_value = False
            self.assertEqual(ports.open(), "opening")
            self.assertEqual(prepare.call_count, 2)
            self.assertEqual(spawn.call_count, 2)
            ports.close()

    def test_existing_loop_is_not_restarted_or_reassigned(self):
        ports = route_port.MidiPort()
        with patch.object(route_port, "inputs", return_value=["Keyboard"]), \
                patch.object(route_port, "loop_path", return_value=Path("test.exe")), \
                patch.object(route_port, "loop_running", return_value=True), \
                patch.object(route_port, "_loop_ports", return_value={"Keys": "Keys"}), \
                patch.object(route_port, "prepare_loop") as provision, \
                patch.object(route_port.subprocess, "Popen") as spawn:
            self.assertEqual(ports.open(), "shared")
            ports.close()
            provision.assert_not_called()
            spawn.assert_not_called()

    def test_owned_process_release_never_terminates_a_shared_instance(self):
        for now, saved, exclusive in [
            (["Keys", "FL Transfer"], {"FL Transfer": "FL Transfer"}, True),
            (["Keys", "FL Transfer", "New"], {"FL Transfer": "FL Transfer"}, False),
            (["Keys", "FL Transfer"], {"FL Transfer": "FL Transfer", "Aux": "Aux"}, False),
        ]:
            with self.subTest(now=now, saved=saved):
                port = route_port.MidiPort()
                proc = port.process = Mock()
                proc.poll.return_value = None
                port.other_inputs = {"Keys"}
                with patch.object(route_port, "_loop_ports", return_value=saved), \
                        patch.object(route_port, "inputs", return_value=now):
                    port.close()
                    port.close()
                self.assertEqual(proc.terminate.call_count, int(exclusive))

    def test_no_untrusted_installer_can_be_launched(self):
        with self.assertRaisesRegex(TransferError, "校验"):
            route_port.setup_binary(b"invalid")
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as bundle:
            bundle.writestr("loopMIDISetup.exe", b"fixture")
            bundle.writestr("../unexpected", b"unsafe")
        import hashlib
        with patch.object(route_port, "LOOP_SHA256", hashlib.sha256(data.getvalue()).hexdigest()):
            self.assertEqual(route_port.setup_binary(data.getvalue()), b"fixture")


class RouteSessionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.folder = root / "FLTransfer"
        stack.enter_context(patch.object(route_bridge, "hardware", return_value=root))
        stack.enter_context(patch.object(diagnostics, "write"))
        self.windows = stack.enter_context(patch.object(live, "fl_windows", return_value=[]))
        self.blocked = stack.enter_context(patch.object(live, "fl_blocked", return_value=False))
        self.legacy = stack.enter_context(patch.object(route_bridge, "connected", side_effect=TransferError(route_bridge.OFFLINE)))
        self.configure = stack.enter_context(patch.object(route_port, "configure", return_value="237"))
        self.s = route_session.RouteSession()
        self.s.port = Mock()
        self.s.port.open.return_value = "available"
        self.addCleanup(self.s.close)
        self.pid = os.getpid()

    def code(self):
        source = (self.folder / route_bridge.DEVICE).read_bytes()
        controller = {}
        with patch.dict(sys.modules, general=Mock(), mixer=Mock()):
            exec(compile(source, "device_test", "exec"), controller)
        return controller

    def ready(self):
        self.windows.return_value = [(70, self.pid, "Test.flp")]
        self.s._step()
        controller = self.code()
        controller["OnIdle"]()
        self.s._step()
        self.assertTrue(self.s.status()["connected"])
        return controller

    def test_wait_detect_real_script_without_mcp_and_release_on_exit(self):
        self.s._step()
        self.assertEqual(self.s.status()["stage"], "waiting")
        self.s.port.open.assert_not_called()
        self.configure.assert_not_called()
        self.assertTrue((self.folder / route_bridge.DEVICE).is_file())
        controller = self.ready()
        self.assertEqual(self.s.require(self.pid), self.folder)
        with self.assertRaises(TransferError):
            self.s.require(self.pid + 1)
        self.windows.return_value = []
        self.s._step()
        self.assertEqual(self.s.status()["stage"], "waiting")
        self.s.port.close.assert_called_once()
        self.assertFalse(list(self.folder.glob("ft-*.json")))
        # Simulate a late job from a closed client. FL must not touch the mixer.
        controller["_ft_next"] = 0
        controller["_ft_poll"] = Mock()
        controller["OnIdle"]()
        controller["_ft_poll"].assert_not_called()
        self.assertFalse(controller["_ft_pending"])
        self.windows.return_value = [(71, self.pid + 1, "Other.flp")]
        self.s._step()
        self.assertFalse(self.s.status()["connected"])
        self.assertEqual(self.s.pid, self.pid + 1)

    def test_status_poll_is_side_effect_free_and_stale_receipts_expire(self):
        self.ready()
        api = webui.Api()
        api._routes = self.s
        old = self.s.token
        for _ in range(10):
            self.assertTrue(api.route_status()["connected"])
        self.assertEqual(self.s.token, old)
        self.assertFalse((self.folder / "ft-request.json").exists())
        self.s.next_ping = self.s.acked = time.monotonic() - 15
        self.s._step()
        self.assertNotEqual(old, self.s.token)
        self.assertFalse(self.s.status()["connected"])

    def test_multiple_windows_and_modal_dialog_never_provision_midi(self):
        self.windows.return_value = [(1, 7, "One"), (2, 8, "Two")]
        self.s._step()
        self.assertEqual(self.s.status()["stage"], "multiple")
        self.windows.return_value = [(1, 7, "One")]
        self.blocked.return_value = True
        self.s._step()
        self.assertEqual(self.s.status()["stage"], "blocked")
        self.configure.assert_not_called()
        self.s.port.open.assert_not_called()

    def test_existing_integrated_controller_needs_no_new_driver_or_port(self):
        self.windows.return_value = [(1, 7, "One")]
        self.legacy.side_effect = None
        self.legacy.return_value = True
        host = self.folder.parent / "FLStudioMCP"
        with patch.object(route_bridge, "installed", return_value=[host, self.folder]):
            self.s._step()
            self.s._step()
            self.assertEqual(self.s.require(7), host)
        self.configure.assert_not_called()
        self.s.port.open.assert_not_called()

    def test_driver_and_controller_failures_are_distinguished(self):
        self.windows.return_value = [(1, 7, "One")]
        for mode in ["missing", "shared", "available"]:
            self.s.port.open.return_value = mode
            self.s._step()
            self.assertEqual(self.s.status()["stage"], "connecting" if mode == "available" else mode)
        self.s.began -= 8
        self.s._step()
        self.assertEqual(self.s.status()["stage"], "rescan")
        self.assertIn("237", self.s.status()["error"])
        self.assertFalse(self.s.install_driver()["ok"])

    def test_unrelated_session_receipt_is_not_deleted(self):
        self.ready()
        path = self.folder / "ft-online.json"
        other = {"pid": self.pid, "token": "another"}
        path.write_text(json.dumps(other), encoding="ascii")
        self.s.close()
        self.assertEqual(route_bridge._read(path), other)

    def test_worker_exits_and_does_not_require_opening_the_route_page(self):
        self.s.start()
        for _ in range(100):
            if self.s.status()["stage"] == "waiting":
                break
            time.sleep(.01)
        self.assertEqual(self.s.status()["stage"], "waiting")
        self.s.close()
        self.assertFalse(self.s.worker.is_alive())
        self.assertEqual(self.s.status()["stage"], "stopped")
