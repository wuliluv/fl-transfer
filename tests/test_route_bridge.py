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
        with patch.dict(sys.modules, mixer=self.m):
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
        result = self.poll()
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["first"], result["count"], result["links"], result["sidechains"]), (4, 3, 3, 1))
        self.assertEqual(self.cables, {(1, 2): 0.6, (2, 0): 0.8, (7, 0): 0.8, (4, 5): 0,
                                      (4, 6): 8006 / 16000, (5, 6): 13824 / 16000, (6, 0): 0.8})
        self.assertEqual(self.names, ["Master", "Lead", "Return", "", "Track 1", "Track 2", "Track 3", "Outside"])
        self.poll()
        self.assertEqual(self.m.setTrackName.call_count, 3)
        self.assertEqual(self.host_idle.call_count, 3)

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
        self.assertFalse(self.poll()["ok"])
        self.assertEqual(self.names[4:7], ["Track 1", "Track 2", "Track 3"])

    def test_unrelated_controller_not_overwritten(self):
        self.assertEqual(bridge.installed(), [self.folder])
        self.device.write_bytes(b"# name=Someone else")
        with self.assertRaises(TransferError):
            bridge.install()
        self.assertEqual(self.device.read_bytes(), b"# name=Someone else")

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
            with bridge.request(os.getpid(), token, self.tracks):
                path.write_text(json.dumps(self.job), "utf-8")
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
