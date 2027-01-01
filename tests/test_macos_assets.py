"""Regression coverage for Mac drags, saved target numbering and route file actions."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import export, flp, live, macos, model, route_bridge, route_session, routing, storage, updates, webui
from test_routing_library import make_project
from test_transfer import channel, layered_source, note, project


class MacAssetsTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(sys, "platform", "darwin"))
        stack.enter_context(patch.object(export, "_session_root", self.root / "drag"))
        stack.enter_context(patch.object(storage, "directory", return_value=self.root / "application support"))
        self.dialog = Mock()
        stack.enter_context(patch.dict(sys.modules, {"fltransfer.macos_drag": SimpleNamespace(project_dialog=self.dialog)}))
        self.show = stack.enter_context(patch.object(macos, "reveal"))
        self.windows = stack.enter_context(patch.object(live, "fl_windows", return_value=[]))
        stack.enter_context(patch.object(macos, "running_fl", return_value={}))
        self.api = webui.Api()
        self.host = Mock(press=8)
        self.host.drag.return_value = True
        self.api._window = SimpleNamespace(_fl_drag=self.host)
        self.source = self.root / "来源 工程.flp"
        self.source.write_bytes(project([channel(0, "Keys", 2), channel(1, "Bass", 2), channel(2, "Volume", 5)],
            {1: ("Solo", [note(0, 1)]), 2: ("Both", [note(15, 1), note(768, 0)])}).dump())
        self.dest = self.root / "目标.flp"
        self.dest.write_bytes(make_project([{0: None}]).dump())
        self.assertTrue(self.api.open(str(self.source))["ok"])

    def dragged(self, key, target="", alternate=False):
        result = self.api.drag_asset(str(self.source), key, str(target), alternate)
        self.assertTrue(result["ok"], result)
        file, press = self.host.drag.call_args.args
        self.assertEqual(press, 8)
        self.assertTrue(file.is_file())
        return file

    def test_unlinked_drags_use_real_files_without_testing_mouse_position_or_sending(self):
        with patch.object(live, "find_target", side_effect=AssertionError), \
                patch.object(macos, "pointer_fl_pid", side_effect=AssertionError), \
                patch.object(live, "send", side_effect=AssertionError):
            for key in ("c0", "c2"):
                preset = flp.Project.load(self.dragged(key))
                self.assertEqual(preset.format, 32)
            score = flp.Project.load(self.dragged("p1"))
            self.assertEqual(score.format, 16)
            row = next(e for e in score.events if e.id == flp.PAT_NOTES)
            self.assertEqual(flp.NOTE_STRUCT.unpack(row.data)[2], 0)
            midi = self.dragged("p2").read_bytes()
            self.assertEqual(midi[:14], b"MThd\0\0\0\6\0\1\0\3\0\x60")
            self.assertEqual(midi.count(b"MTrk"), 3)
            self.assertIn(b"Keys", midi)
            self.assertIn(b"Bass", midi)
            self.assertFalse(self.api.drag_begin("p1")["ok"])

    def test_layer_native_drag_requires_fresh_link_and_carries_its_children(self):
        self.source.write_bytes(layered_source().dump())
        opened = self.api.open(str(self.source))
        layer = next(c for c in opened["clips"] if c["key"] == "c0")
        self.assertTrue(layer["enabled"])
        self.assertEqual(layer["layerChildren"], ["Child B", "Child A"])
        self.assertIn("关联目标", self.api.drag_asset(str(self.source), "c0")["error"])
        self.host.drag.assert_not_called()
        self.dialog.return_value = self.dest
        self.assertTrue(self.api.link_target()["ok"])
        preset = flp.Project.load(self.dragged("c0", self.dest))
        self.assertEqual(preset.channels()[-1]["children"], [2, 1])
        self.assertFalse(preset.patterns())
        self.assertIn("⌘S", self.api.drag_asset(str(self.source), "c0", str(self.dest))["error"])
        self.host.drag.assert_called_once()

    def test_manual_link_is_session_only_and_mapping_requires_a_new_save(self):
        self.dialog.return_value = self.dest
        self.assertTrue(self.api.link_target()["ok"])
        self.assertEqual(self.api.target()["patternPath"], str(self.dest))
        self.assertEqual(webui.Api()._mac_link, "")
        result = flp.Project.load(self.dragged("p2", self.dest))
        self.assertEqual(result.format, 32)
        notes = next(e.data for e in result.events if e.id == flp.PAT_NOTES)
        self.assertEqual({r[2] for r in flp.NOTE_STRUCT.iter_unpack(notes)}, {1, 2})
        self.assertEqual(next(e.value for e in result.events if e.id == flp.PAT_NEW), 2)
        self.assertTrue(self.api.target()["needsSave"])
        self.assertIn("⌘S", self.api.drag_asset(str(self.source), "p1", str(self.dest))["error"])
        self.assertEqual(self.dragged("p1", self.dest, True).suffix, ".fsc")
        later = self.dest.stat().st_mtime_ns + 5_000_000_000
        os.utime(self.dest, ns=(later, later))
        self.assertEqual(self.dragged("p1", self.dest).suffix, ".fst")
        self.assertTrue(self.api.link_target(clear=True)["ok"])
        self.assertFalse(self.api._mac_link)

    def test_changed_document_and_stale_source_cannot_receive_numbered_preset(self):
        self.api._mac_link = str(self.dest)
        self.windows.return_value = [(10, 10, "different.flp - FL Studio")]
        with patch.object(macos, "document_path", return_value=str(self.source)):
            self.assertIn("另一份", self.api.drag_asset(str(self.source), "p1", str(self.dest))["error"])
        self.assertFalse(self.api.drag_asset("old", "c0")["ok"])
        self.assertFalse(self.api.drag_asset(str(self.source), "i0")["ok"])
        self.host.drag.assert_not_called()

    def test_cancel_never_opens_a_file_or_attempts_another_send(self):
        self.host.drag.return_value = False
        with patch.object(live, "send") as send:
            self.assertTrue(self.api.drag_asset(str(self.source), "c0")["cancelled"])
            self.assertFalse(self.api._mac_used)
            send.assert_not_called()
        self.assertTrue(self.api._insert_lock.acquire(blocking=False))
        self.api._insert_lock.release()

    def test_channel_send_does_not_require_a_saved_project_or_accessibility(self):
        with patch.object(live, "find_target", side_effect=AssertionError), \
                patch.object(macos, "accessibility", side_effect=AssertionError), patch.object(live, "send") as send:
            self.assertTrue(self.api.send(["c1"])["ok"])
            self.assertEqual(send.call_args.args[0].suffix, ".fst")
        with patch.object(macos, "accessibility", return_value=False) as access:
            self.assertIn("辅助功能", self.api.send(["p1"])["error"])
            access.assert_called_once_with(prompt=True)

    def test_38_strips_include_dry_sends_two_groups_and_branches(self):
        links = [{0: None} for _ in range(36)]
        links[0], links[1], links[2] = {11: 0, 36: 6400}, {11: 8000}, {4: 4500}
        links[10] = {36: None}
        src = make_project(links)
        src.events[:] = [e for e in src.events if e.id not in (201, 212, 213)]
        self.source.write_bytes(src.dump())
        view = self.api.open(str(self.source))
        self.assertEqual(len(view["mixer"]), 38)
        self.assertEqual(len(view["routes"]), 2)
        self.assertEqual(view["mixer"][1]["routeKey"], "r1")
        self.assertFalse(view["mixer"][1]["slots"])
        self.assertEqual(view["routes"][0]["branches"]["1"], [1, 11, 36])
        drag = routing.Graph(flp.Project.load(self.dragged("b1")))
        self.assertEqual(drag.edges[1], {2: 0, 3: 6400})
        self.dialog.return_value = self.root / "鼓组 路由"
        saved = self.api.use_routes(str(self.source), "b1", False, False)
        self.assertTrue(saved["ok"], saved)
        self.assertEqual(Path(saved["path"]).suffix, ".flp")
        self.show.assert_called_once_with(Path(saved["path"]))
        self.assertFalse(self.api.use_routes(str(self.source), "b1", False, False)["ok"])
        self.dialog.return_value = self.dest
        before = self.dest.read_bytes()
        result = self.api.use_routes(str(self.source), "r1", False, True)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.dest.read_bytes(), before)
        self.assertEqual(routing.Graph(flp.Project.load(result["path"])).edges[2], {4: 0, 5: 6400})
        self.assertTrue(self.api.star("r1"))
        self.api._source = None
        self.assertTrue(self.api.drag_asset(str(self.source), "r1", "", False, True)["ok"])

    def test_interleaved_send_params_and_global_header_keep_links_and_faders(self):
        source = make_project([{2: 0, 3: 7800}, {3: None}, {0: None}])
        before = routing.Graph(source)
        tail = next(e for e in source.events if e.id == 225)
        rows = list(routing.PARAM.iter_unpack(tail.data))
        knob = rows.pop(1 + 2 * routing.LOCAL)
        rows.insert(1 + routing.LOCAL + 20, knob)
        rows.insert(1, (0, 1, 0x4000, 0))
        tail.data = b"".join(routing.PARAM.pack(*row) for row in rows)
        after = routing.Graph(source)
        self.assertEqual(after.params, before.params)
        self.assertEqual(after.edges, before.edges)
        out, _ = after.build((1, 2, 3))
        self.assertEqual(routing.Graph(out).edges[1], {2: 0, 3: 7800})

    def test_picker_cancel_errors_and_clip_merge(self):
        self.dialog.return_value = None
        self.assertTrue(self.api.merge(["c1"])["cancelled"])
        self.dialog.side_effect = RuntimeError("panel unavailable")
        self.assertIn("panel unavailable", self.api.merge(["c1"])["error"])
        self.dialog.side_effect = None
        self.dialog.return_value = self.dest
        original = self.dest.read_bytes()
        result = self.api.merge(["p2"])
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.dest.read_bytes(), original)
        self.assertEqual(flp.Project.load(result["path"]).n_channels, 3)

    def test_mac_release_filter_ignores_windows_only_versions_and_other_architectures(self):
        def release(version, arch, **flags):
            name = f"FL-Transfer-{version}-macos-{arch}.dmg"
            return {"tag_name": "v" + version, "assets": [{"name": name, "state": "uploaded"}], **flags}
        rows = [{"tag_name": "v10.1.0", "assets": [{"name": "setup.exe"}]},
                release("3.0.0", "x86_64"), release("2.8.0", "arm64", prerelease=True),
                release("2.3.0", "arm64", draft=True), release("1.5.9", "arm64"), release("1.5.10", "arm64")]
        with patch.object(updates, "__version__", "1.5.7"), patch("platform.machine", return_value="arm64"), \
                patch.object(updates, "urlopen", side_effect=[io.BytesIO(json.dumps(rows).encode()), io.BytesIO(b"[]")]):
            self.assertEqual(self.api.check_update(), {"current": "1.5.7", "available": "v1.5.10"})
            self.assertEqual(self.api.check_update(), {"current": "1.5.7"})

    def test_mac_log_export_uses_native_text_sheet_and_preserves_existing_files(self):
        self.dialog.return_value = self.root / "操作记录.txt"
        self.assertTrue(self.api.export_logs("Layer 测试")["ok"])
        self.assertTrue(self.dialog.call_args.kwargs["filename"].endswith(".txt"))
        self.assertFalse(self.api.export_logs("不要覆盖")["ok"])
        self.assertEqual(self.dialog.return_value.read_text("utf-8-sig"), "Layer 测试")

    def test_mac_session_waits_for_fl_uses_only_its_own_port_and_releases_it(self):
        session = route_session.RouteSession()
        self.addCleanup(session.close)
        port = session.port = Mock()
        with patch.object(route_bridge, "hardware", return_value=self.root / "Hardware"), \
                patch.object(live, "fl_blocked", return_value=False), patch.object(session, "_claim", return_value=True), \
                patch.object(route_session.route_port, "configure", side_effect=AssertionError):
            session._step()
            self.assertEqual(session.status()["stage"], "waiting")
            port.open.assert_not_called()
            self.windows.return_value = [(21, 21, "FL Studio")]
            session._step()
            port.open.assert_called_once()
            self.assertFalse(session.status()["connected"])
            (session.folder / "ft-online.json").write_text(json.dumps({"token": session.token, "pid": 21}))
            session._step()
            self.assertEqual(session.require(21), session.folder)
            self.windows.return_value = []
            session._step()
            port.close.assert_called_once()
            self.assertFalse(session.status()["connected"])
            self.assertFalse(list(session.folder.glob("ft-*.json")))

    def test_titles_keep_the_project_name(self):
        for title in ("工程 1.flp — FL Studio 2026", "FL Studio 2026 – 工程 1.flp", "*工程 1.flp"):
            self.assertEqual(live.title_project(macos._project_title(title)), "工程 1.flp")
