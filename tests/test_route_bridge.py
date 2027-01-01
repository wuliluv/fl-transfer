"""Test the actual installed FL script against a mixer double. No MIDI port or FL needed."""
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import diagnostics, export, flp, live, model, native_drag, route_bridge as bridge
from fltransfer import routing, storage, webui
from fltransfer.transfer import TransferError
from test_routing_library import make_project


TOKEN = "cdef01234567"


class MidiRoutes(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(bridge, "hardware", return_value=root / "Hardware"))
        stack.enter_context(patch.object(storage, "directory", return_value=root / "Data"))
        stack.enter_context(patch.object(export, "_session_root", root / "Exports"))
        stack.enter_context(patch.object(diagnostics, "write"))
        self.path = root / "Group.flp"
        source = make_project([{2: 0, 3: 8006}, {3: 13824}, {0: None}])
        self.path.write_bytes(source.dump())
        self.raw = routing.Graph(source).build((1, 2, 3))[0].dump()
        self.preset, self.tracks = bridge.bundle(self.raw, TOKEN)
        self.device = bridge.install()
        self.folder = self.device.parent
        self.m = Mock()
        self.names = ["Master", "Lead", "Return", "", "", "", "", "Outside"]
        self.cables = {(1, 2): 0.6, (2, 0): 0.8, (5, 1): 0.5, (7, 0): 0.8}
        self.m.getTrackCount.return_value = 7
        self.m.getTrackName.side_effect = self.names.__getitem__
        self.m.setTrackName.side_effect = self.names.__setitem__
        self.m.getPluginMuteState.return_value = 1
        self.m.getRouteSendActive.side_effect = lambda i, j: (i, j) in self.cables
        self.m.getRouteToLevel.side_effect = lambda i, j: self.cables[i, j]
        self.m.setRouteToLevel.side_effect = lambda i, j, v: self.cables.__setitem__((i, j), v)

        def route(i, j, active, update):
            if active:
                self.cables[i, j] = 0.8
            else:
                self.cables.pop((i, j))

        self.m.setRouteTo.side_effect = route
        self.host_idle = Mock()
        self.device_code = {"OnIdle": self.host_idle}
        self.general = Mock()
        self.general.safeToEdit.return_value = 1
        with patch.dict(sys.modules, mixer=self.m, general=self.general):
            exec(compile(self.device.read_bytes(), str(self.device), "exec"), self.device_code)
        self.job = {"protocol": 1, "pid": os.getpid(), "expires": time.time() + 30,
                    "token": TOKEN, "tracks": self.tracks}

    def poll(self, **kwargs):
        self.device_code["_ft_next"] = 0
        (self.folder / "ft-request.json").write_text(json.dumps(self.job | kwargs), "utf-8")
        self.device_code["OnIdle"]()
        return bridge._read(self.folder / "ft-result.json")

    def mark(self, index=4, count=3):
        self.names[index:index + count] = [f"FT{TOKEN}-{i + 1}" for i in range(count)]

    def test_fst_contains_only_strips_and_one_local_tail(self):
        p = flp.Project.parse(self.preset)
        self.assertEqual(p.format, export.FORMAT_MIXER)
        self.assertEqual([e.text() for e in p.events if e.id == 204], [f"FT{TOKEN}-{i}" for i in (1, 2, 3)])
        self.assertEqual([e.data for e in p.events if e.id == 213], [b"fx state" + bytes([i]) for i in (1, 2, 3)])
        self.assertEqual([e.data for e in p.events if e.id == 235], [b"\0"] * 3)
        self.assertEqual(sum(e.id == 147 for e in p.events), 2)
        self.assertEqual([len(e.data) for e in p.events if e.id == 225], [32 * 12])
        self.assertEqual(self.tracks[0]["sends"], [[2, 0], [3, 8006]])

    def test_shifted_group_preserves_sidechains_master_and_outside_tracks(self):
        self.assertTrue(self.poll()["armed"])
        self.m.setRouteTo.assert_not_called()
        self.mark()
        self.assertTrue(self.poll()["armed"])
        result = self.poll()
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["first"], result["count"], result["links"], result["sidechains"]), (4, 3, 3, 1))
        self.assertEqual(self.cables, {(1, 2): 0.6, (2, 0): 0.8, (7, 0): 0.8, (4, 5): 0,
                                      (4, 6): 8006 / 16000, (5, 6): 13824 / 16000, (6, 0): 0.8})
        self.assertEqual(self.names, ["Master", "Lead", "Return", "", "Track 1", "Track 2", "Track 3", "Outside"])
        self.poll()
        self.assertEqual(self.m.setTrackName.call_count, 3)
        self.assertEqual(self.host_idle.call_count, 4)

    def test_no_fallback_to_selected_track_or_master(self):
        self.mark(3, 1)
        self.assertTrue(self.poll()["armed"])
        self.names[3] = ""
        self.mark(0)
        self.assertFalse(self.poll()["ok"])
        self.m.setRouteTo.assert_not_called()
        self.m.setTrackName.assert_not_called()

    def test_stale_wrong_process_or_split_markers_do_not_apply(self):
        self.mark()
        self.assertEqual(self.poll(pid=0), {})
        self.assertEqual(self.poll(expires=time.time() - 10), {})
        self.assertTrue(self.poll()["armed"])
        self.names[2], self.names[5] = self.names[5], self.names[2]
        self.assertFalse(self.poll()["ok"])
        self.m.setRouteTo.assert_not_called()

    def test_error_if_fl_refuses_a_cable(self):
        self.assertTrue(self.poll()["armed"])
        self.mark()
        self.m.getRouteToLevel.side_effect = lambda i, j: 0
        for _ in range(5):
            self.assertTrue(self.poll()["armed"])
        result = self.poll()
        self.assertFalse(result["ok"])
        self.assertIn("8006", result["error"])
        self.assertEqual(self.m.afterRoutingChanged.call_count, 5)
        self.assertEqual(self.names[4:7], ["Track 1", "Track 2", "Track 3"])

    def test_bus_can_be_visible_before_the_plugin_loader_allows_writes(self):
        self.assertTrue(self.poll()["armed"])
        self.mark()
        self.general.safeToEdit.return_value = 0
        for _ in range(10):
            self.assertTrue(self.poll()["armed"])
        self.m.setRouteTo.assert_not_called()
        self.m.setTrackName.assert_not_called()
        self.m.setTrackVolume.assert_not_called()
        self.general.safeToEdit.return_value = 1
        self.assertTrue(self.poll()["armed"])
        self.m.setTrackName.assert_not_called()
        # The loader overwrites the newly connected bus before the next idle tick.
        del self.cables[4, 6]
        self.cables[5, 6] = 0.0
        self.assertTrue(self.poll()["armed"])
        self.assertTrue(self.poll()["ok"])
        self.assertEqual(self.cables[4, 6], 8006 / 16000)
        self.assertEqual(self.cables[5, 6], 13824 / 16000)
        self.assertEqual(self.m.afterRoutingChanged.call_count, 2)
        self.assertEqual(self.m.setTrackName.call_count, 3)

    def test_changed_or_moved_group_stops_before_retry(self):
        for moved in (False, True):
            with self.subTest(moved=moved):
                token = "abcdef01234" + str(int(moved))
                self.names[1:] = [""] * 7
                self.assertTrue(self.poll(token=token)["armed"])
                self.names[4:7] = [f"FT{token}-{i}" for i in (1, 2, 3)]
                self.assertTrue(self.poll(token=token)["armed"])
                self.m.reset_mock()
                if moved:
                    self.names[1:4] = self.names[4:7]
                    self.names[4:7] = [""] * 3
                else:
                    self.names[5] = "Changed by user"
                self.assertFalse(self.poll(token=token)["ok"])
                self.m.setTrackName.assert_not_called()
                self.m.setRouteTo.assert_not_called()
                self.m.setTrackVolume.assert_not_called()

    def test_real_controller_is_only_given_the_group_after_the_drop_returns(self):
        api = webui.Api()
        api._source = model.Source(str(self.path))
        path = self.folder / "ft-request.json"
        original_wait = bridge.wait

        def pump(folder, pid, token, timeout, *, armed=False):
            for _ in range(8):
                self.device_code["_ft_poll"]()
                response = original_wait(folder, pid, token, 0, armed=armed)
                if response:
                    return response
            self.fail("controller did not return a result")

        def drop(window, file, *, allow_drop):
            self.assertTrue(allow_drop())
            data = bridge._read(path)
            self.assertTrue(data["probe"])
            self.assertIsNone(data["tracks"])
            self.names[4:7] = [e.text() for e in flp.Project.load(file).events if e.id == 204]
            for _ in range(10):
                self.device_code["_ft_poll"]()
            self.m.setRouteTo.assert_not_called()
            self.m.setTrackName.assert_not_called()
            return False  # FL loaded the strips but OLE returned DROPEFFECT_NONE.

        with patch.object(sys, "platform", "win32"), patch.object(live, "mark_unsure"), \
                patch.object(live, "pattern_window", return_value=(1, os.getpid(), "")), \
                patch.object(native_drag, "over_mixer", return_value=True), \
                patch.object(native_drag, "drag_file", side_effect=drop), patch.object(bridge, "wait", side_effect=pump):
            result = api.drag_routes(str(self.path), "r1", False)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["first"], 4)
        self.assertEqual(result["links"], 3)
        self.assertEqual(self.names[4:7], ["Track 1", "Track 2", "Track 3"])
        self.assertFalse(any(self.folder.glob("ft-*.json")))

    def test_mac_controller_only_rewires_recognized_strips_after_native_acceptance(self):
        from fltransfer import macos, route_session
        api = webui.Api()
        api._source = model.Source(self.path)
        host = api._window = Mock()
        host._fl_drag.press = 37
        session = api._routes = route_session.RouteSession()
        self.addCleanup(session.close)
        session.peer = self.folder
        session.pid = os.getpid()
        session.state = {"connected": True, "pid": session.pid, "stage": "ready"}
        wait = bridge.wait

        def pump(folder, pid, token, timeout, *, armed=False):
            for _ in range(8):
                self.device_code["_ft_poll"]()
                reply = wait(folder, pid, token, 0, armed=armed)
                if reply:
                    return reply
            self.fail("No controller reply")

        def drop(file, press):
            self.assertEqual(press, 37)
            self.assertTrue(bridge._read(self.folder / "ft-request.json")["probe"])
            self.names[4:7] = [e.text() for e in flp.Project.load(file).events if e.id == 204]
            self.m.setRouteTo.assert_not_called()
            return True

        with patch.object(sys, "platform", "darwin"), patch.object(macos, "accessibility", return_value=False), \
                patch.object(macos, "fl_windows", return_value=[(session.pid, session.pid, "FL Studio")]) as wins, \
                patch.object(bridge, "wait", side_effect=pump), patch.object(native_drag, "drag_file", side_effect=AssertionError), \
                patch.object(live, "send", side_effect=AssertionError):
            host._fl_drag.drag.return_value = False
            self.assertTrue(api.drag_routes(str(self.path), "r1", False)["cancelled"])
            self.m.setRouteTo.assert_not_called()
            host._fl_drag.drag.side_effect = drop
            result = api.drag_routes(str(self.path), "r1", False)
            self.assertTrue(result["ok"], result)
            self.assertEqual((result["first"], result["links"], result["sidechains"]), (4, 3, 1))
            self.assertEqual(self.cables[4, 5], 0)
            self.assertEqual(self.names[4:7], ["Track 1", "Track 2", "Track 3"])
            wins.return_value = [(12, 12, "Other FL")]
            self.assertFalse(api.drag_routes(str(self.path), "r1", False)["ok"])
            self.assertEqual(host._fl_drag.drag.call_count, 2)
            self.assertFalse(any(self.folder.glob("ft-*.json")))

    def test_unrelated_controller_not_overwritten(self):
        self.assertEqual(bridge.installed(), [self.folder])
        self.device.write_bytes(b"# name=Someone else")
        with self.assertRaises(TransferError):
            bridge.install()
        self.assertEqual(self.device.read_bytes(), b"# name=Someone else")

    def test_standalone_update_is_opt_in_and_keeps_a_backup(self):
        self.assertFalse(bridge.upgrade_available([self.folder]))
        previous = bridge.SIGNATURE + b"\n# old controller"
        self.device.write_bytes(previous)
        with patch.object(sys, "platform", "win32"):
            api = webui.Api()
            self.assertTrue(api.route_status()["upgrade"])
            self.assertEqual(self.device.read_bytes(), previous)
            self.assertTrue(api.install_route_helper()["ok"])
        self.assertEqual(self.device.with_suffix(".py.bak").read_bytes(), previous)
        self.assertFalse(bridge.upgrade_available(bridge.installed()))

    def test_probe_and_cancel_cleanup(self):
        with patch.object(bridge, "wait", return_value={"armed": True, "limit": 9}):
            with bridge.request(os.getpid(), TOKEN, self.tracks):
                self.assertTrue((self.folder / "ft-request.json").exists())
        self.assertFalse((self.folder / "ft-request.json").exists())
        with patch.object(bridge, "wait", return_value={}):
            with self.assertRaisesRegex(TransferError, "未连接"):
                bridge.connected(os.getpid())

    def test_partial_and_duplicate_drops_never_rewire_or_rename_strips(self):
        self.assertTrue(self.poll()["armed"])
        self.mark(6, 2)  # Only two inserts left for a three-track group.
        self.assertTrue(self.poll()["armed"])
        self.mark(2)
        self.assertFalse(self.poll()["ok"])
        self.m.setRouteTo.assert_not_called()
        self.m.setRouteToLevel.assert_not_called()
        self.m.setTrackVolume.assert_not_called()
        self.m.setTrackName.assert_not_called()

    def test_cancelled_markers_are_ignored_on_the_next_drop(self):
        self.assertTrue(self.poll()["armed"])
        self.mark(1)
        (self.folder / "ft-request.json").unlink()
        self.device_code["_ft_next"] = 0
        self.device_code["OnIdle"]()
        token = "0123456789ab"
        self.assertTrue(self.poll(token=token)["armed"])
        self.assertTrue(self.poll(token=token)["armed"])
        self.m.setRouteTo.assert_not_called()
        self.names[5:8] = [f"FT{token}-{i}" for i in (1, 2, 3)]
        self.assertTrue(self.poll(token=token)["armed"])
        result = self.poll(token=token)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["first"], 5)
        self.assertEqual(self.names[1:4], [f"FT{TOKEN}-{i}" for i in (1, 2, 3)])
        self.assertEqual(self.names[5:8], ["Track 1", "Track 2", "Track 3"])

    def test_missing_or_changed_fl_and_insufficient_capacity_block_the_drag(self):
        api = webui.Api()
        api._source = model.Source(str(self.path))
        window = (80, 60, "Target.flp - FL Studio")
        other = (81, 61, "Other.flp - FL Studio")
        ready = {"armed": True, "limit": 7}
        with patch.object(sys, "platform", "win32"), patch.object(live, "fl_windows") as windows, \
                patch.object(bridge, "wait") as wait, patch.object(native_drag, "drag_file") as drag:
            for before, after, response, message in (
                ([], [], ready, live.FL_NOT_RUNNING),
                ([window, other], [], ready, live.MULTIPLE_FL),
                ([window], [other], ready, "已切换"),
                ([window], [window], {"armed": True, "limit": 2}, "至少 3 条连续空轨"),
                ([window], [window], {}, "未连接"),
            ):
                with self.subTest(before=before, after=after, response=response):
                    windows.side_effect = [before, after]
                    wait.return_value = response
                    result = api.drag_routes(str(self.path), "r1", False)
                    self.assertFalse(result["ok"])
                    self.assertIn(message, result["error"])
                    self.assertFalse(any(self.folder.glob("ft-*.json")))
                    drag.assert_not_called()

    def test_busy_and_superseded_requests_are_preserved(self):
        path = self.folder / "ft-request.json"
        path.write_text(json.dumps(self.job), "utf-8")
        token = "0123456789ab"
        with self.assertRaisesRegex(TransferError, "另一次"):
            with bridge.request(os.getpid(), token, self.tracks):
                self.fail("a busy controller cannot accept another drag")
        self.assertEqual(bridge._read(path), self.job)
        path.unlink()
        with patch.object(bridge, "wait", return_value={"armed": True, "limit": 7}):
            with bridge.request(os.getpid(), token, self.tracks) as finish:
                path.write_text(json.dumps(self.job), "utf-8")
                with self.assertRaisesRegex(TransferError, "已变更"):
                    finish()
        self.assertEqual(bridge._read(path), self.job)

    def test_saved_count_excludes_master_and_current(self):
        self.path.write_bytes(self.raw)
        self.assertEqual(bridge.saved_count(self.path), 3)

    def test_web_both_sources_use_a_single_native_drop_without_saving_or_merging(self):
        api = webui.Api()
        api._source = model.Source(str(self.path))
        original = self.path.read_bytes()

        def drop(window, file, *, allow_drop):
            self.assertTrue(allow_drop())
            self.assertEqual(file.suffix, ".fst")
            self.assertEqual(flp.Project.load(file).format, 64)
            return True

        ready = {"armed": True, "limit": 7}
        ack = {"ok": True, "first": 4, "count": 3, "links": 3, "sidechains": 1}
        with patch.object(sys, "platform", "win32"), patch.object(live, "pattern_window", return_value=(1, 9, "")), \
                patch.object(native_drag, "over_mixer", return_value=True), patch.object(live, "mark_unsure"), \
                patch.object(live, "save_in_fl") as save, patch.object(api, "_choose_flp") as choose, \
                patch.object(webui.presets, "favorite_asset", return_value=self.path) as favorite, \
                patch.object(bridge, "wait", side_effect=[ready, ack, ready, ack, ready, {}]), \
                patch.object(native_drag, "drag_file", side_effect=drop) as drag:
            self.assertEqual(api.drag_routes(str(self.path), "r1", False), ack | {"route": True})
            self.assertTrue(api.drag_routes("deleted.flp", "r1", True)["ok"])
            favorite.assert_called_once_with("deleted.flp", "r1", "routes")
            drag.side_effect = None
            drag.return_value = False
            self.assertTrue(api.drag_routes(str(self.path), "r1", False)["cancelled"])
            self.assertEqual(drag.call_count, 3)
            self.assertFalse(any(self.folder.glob("ft-*.json")))
            self.assertFalse(any(self.path.parent.rglob("*.fst")))
            save.assert_not_called()
            choose.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
