"""Native mixer data, persistent snapshots and restart behavior without using a real user profile."""
import os
import struct
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import export, favorites, flp, mixer, presets, routing, storage, webui
from fltransfer.transfer import Transfer, TransferError
from test_transfer import channel, note, project

E = flp.Event


def make_project(links, legacy=False):
    p = project([channel(0, "Instrument", kind=2)], {1: ("Keys", [note(0, 0)])})
    count = len(links) + 2
    p.events.extend([E(100, bytes(2)), E(29, b"\1"), E(39, b"\1")])
    if not legacy:
        p.events.append(E(103, struct.pack("<H", count)))
    packed = bytearray(routing.PARAM.pack(0, 0, 0x4000, 12800))
    for n, sends in enumerate([{}, *links, {}]):
        addr = (0x2000 if legacy else 0x7000) + 64 * (501 if not legacy and n == count - 1 else n)
        p.events.append(E(149, bytes([n, 44, 111, 0])))
        if not legacy:
            p.events.append(E(42, b"\1"))
        p.events.append(E(204, f"Track {n}\0".encode("utf-16-le")))
        p.events.append(E(236, bytes(12)))
        for slot in range(10):
            if slot == 4:
                p.events.extend([E(201, "Delay\0".encode("utf-16-le")),
                                 E(212, struct.pack("<ii", n, slot) + bytes(44)),
                                 E(213, b"fx state" + bytes([n]))])
            p.events.append(E(98, struct.pack("<H", slot)))
            packed.extend(routing.PARAM.pack(0, 0x1F00, addr + slot, 1))
            packed.extend(routing.PARAM.pack(0, 0x1F01, addr + slot, 12800))
        for kind in (192, 193, 194, 208, 209, 210, 216, 217, 218, 224, 225, 226):
            packed.extend(routing.PARAM.pack(0, 0x1F00 + kind, addr, n + kind))
        mask = bytearray(127 if legacy else max(sends, default=0) + 1)
        for target, value in sends.items():
            mask[target] = 1
            if value is not None:
                packed.extend(routing.PARAM.pack(0, (0x1F40 if legacy else 0x2000) + target, addr, value))
        if legacy:  # inactive send knob; must not create a cable
            packed.extend(routing.PARAM.pack(0, 0x1FBE, addr, 0))
        p.events += [E(235, bytes(mask)), E(154, b"\3\0\0\0"), E(147, b"\2\0\0\0")]
    p.events.extend([E(225, bytes(packed)), E(133, b"\0" * 4)])
    return p


class RoutingTest(unittest.TestCase):
    def test_independent_groups_shared_return_sidechain_and_master(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                p = make_project([{0: None}, {4: 8100, 5: 0}, {4: None}, {5: 1200},
                                  {0: None}, {7: 0}, {0: 0}], legacy)
                graph = routing.Graph(p)
                groups = graph.groups(mixer.read(p))
                self.assertEqual([g.numbers for g in groups], [(2, 3, 4, 5), (6, 7)])
                clean, _ = graph.build(groups[0].numbers)
                new = routing.Graph(clean)
                self.assertEqual(new.edges[1:5], [{3: 8100, 4: 0}, {3: None}, {4: 1200}, {0: None}])
                self.assertEqual(new.count, 6)
                self.assertFalse(clean.patterns())
                self.assertEqual([c["name"] for c in clean.channels()], ["Sampler"])
                self.assertEqual(next(e.data for e in new.blocks[1] if e.id == 154), b"\xff" * 4)
                self.assertEqual(next(e.data for e in new.blocks[1] if e.id == 147), b"\xff" * 4)

    def test_destination_rebased_without_touching_its_existing_tracks_current_or_song(self):
        src = make_project([{2: 0, 3: 8500}, {3: None}, {0: None}])
        dst = make_project([{2: 6000}, {0: None}])
        original = dst.dump()
        merged, mapping = routing.Graph(src).build((1, 2, 3), dst)
        self.assertEqual(dst.dump(), original)
        self.assertEqual(mapping, {1: 3, 2: 4, 3: 5})
        g = routing.Graph(merged)
        self.assertEqual(g.edges, [{}, {2: 6000}, {0: None}, {4: 0, 5: 8500}, {5: None}, {0: None}, {}])
        self.assertEqual(g.params[-1], routing.Graph(dst).params[-1])
        self.assertEqual(g.blocks[-1], routing.Graph(dst).blocks[-1])
        self.assertEqual(g.params[3][0][2], 0x70C0)
        self.assertEqual(g.params[3][-2:], [(0, 0x2004, 0x70C0, 0), (0, 0x2005, 0x70C0, 8500)])
        self.assertEqual(struct.unpack_from("<ii", next(e.data for e in g.blocks[3] if e.id == 212)), (3, 4))
        self.assertEqual(merged.channels(), dst.channels())
        self.assertEqual(merged.patterns(), dst.patterns())
        self.assertEqual([e.data for e in merged.events if e.id == 133], [bytes(4)])

    def test_selected_strip_follows_sends_without_other_bus_inputs(self):
        src = make_project([{3: 0, 4: 5000}, {3: 4000}, {4: None}, {0: None}])
        dst = make_project([{0: None}])
        t = Transfer(src, dst)
        self.assertEqual(t.add_insert(1), 2)
        t.verify()
        result = routing.Graph(dst)
        self.assertEqual(result.edges[2:-1], [{3: 0, 4: 5000}, {4: None}, {0: None}])
        self.assertNotIn("Track 2", [i.label for i in mixer.read(dst)[2:-1]])

    def test_unknown_layout_dangling_cable_truncated_parameters_and_conflicts_are_refused(self):
        p = make_project([{2: 0}, {0: None}])
        graph = routing.Graph(p)
        for nums in [(0,), (1,), (3,), (1, 1)]:
            with self.assertRaises(TransferError):
                graph.build(nums)
        with self.assertRaises(TransferError):
            graph.build((1, 2), make_project([{0: None}], legacy=True))
        next(e for e in p.events if e.id == 225).data = b"x"
        with self.assertRaises(TransferError):
            routing.Graph(p)
        invalid = make_project([{2: 1}])
        with self.assertRaises(TransferError):
            routing.Graph(invalid)


class LibraryTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.data = self.root / "Data"
        stack.enter_context(patch.object(storage, "directory", return_value=self.data))
        stack.enter_context(patch.dict(os.environ, APPDATA=str(self.root / "old")))
        stack.enter_context(patch.dict(sys.modules, webview=SimpleNamespace(OPEN_DIALOG=1, SAVE_DIALOG=2)))
        self.path = self.root / "录音.flp"
        self.path.write_bytes(make_project([{0: 0, 2: 4040}, {0: None}]).dump())
        stack.enter_context(patch.object(webui.macos, "reveal"))
        self.api = webui.Api()
        self.api._window = Mock()

    def test_drop_prepares_cards_and_groups_but_never_persists_the_project(self):
        first = self.api.open(str(self.path))
        self.assertEqual(len(first["routes"]), 1)
        self.assertEqual(first["mixer"][1]["routeKey"], "r1")
        ready = self.api._source._prepared
        self.assertEqual(ready.singles[1], export.insert_preset(self.api._source.project, 1))
        self.assertEqual(routing.Graph(flp.Project.parse(ready.groups["r1"].raw)).edges[1], {0: 0, 2: 4040})
        self.api.open(str(self.path))
        self.assertIs(ready, self.api._source._prepared)
        self.assertEqual(len(webui.Api().projects()), 1)
        self.assertEqual(list(self.data.rglob("*.flp")), [])
        self.assertEqual(list(self.data.rglob("*.fst")), [])
        self.path.write_bytes(make_project([{0: None}]).dump())
        self.assertFalse(self.api.open(str(self.path))["routes"])
        self.assertEqual(len(self.api.projects()), 1)
        self.path.unlink()
        self.assertFalse(self.api.open(str(self.path))["ok"])
        self.assertTrue(self.api.projects()[0]["missing"])

    def test_favorites_work_from_disk_after_source_removal_and_restart(self):
        self.api.open(str(self.path))
        for key in ("i1", "r1", "p1", "c0"):
            self.assertTrue(self.api.star(key))
        self.path.unlink()
        api = webui.Api()
        api._window = Mock(spec=["native", "create_file_dialog"])
        refs = {item["key"]: item for item in api.favorites()}
        self.assertTrue(all(f["saved"] and f["exists"] for f in refs.values()))
        self.assertEqual(len(list((self.data / "收藏").iterdir())), 4)
        with patch.object(webui.native_drag, "drag_file", return_value=True) as drag:
            self.assertTrue(api.drag_favorite(str(self.path), "i1")["ok"])
            self.assertEqual(flp.Project.load(drag.call_args.args[1]).format, 64)
        out = self.root / "group.flp"
        with patch.object(api, "_choose_flp", return_value=out):
            self.assertTrue(api.use_routes(str(self.path), "r1", True, False)["ok"])
            self.assertFalse(api.use_routes(str(self.path), "r1", True, False)["ok"])
        self.assertEqual(routing.Graph(flp.Project.load(out)).edges[1], {0: 0, 2: 4040})
        for key in ("p1", "c0"):
            result = api.open_favorite(str(self.path), key)
            self.assertIn(result["focusKey"], [c["key"] for c in result["clips"]])
        self.assertEqual(len(api.projects()), 1)
        self.assertTrue(api.unstar(str(self.path), "i1"))
        self.assertFalse(list(self.data.rglob("*.fst")))

    def test_apply_twice_writes_distinct_files_and_never_overwrites(self):
        zipped = self.root / "Project.zip"
        with ZipFile(zipped, "w") as archive:
            archive.write(self.path, self.path.name)
        self.assertTrue(self.api.open(str(zipped))["routes"])
        self.api._choose_flp = Mock(return_value=self.path)
        original = self.path.read_bytes()
        for i in range(2):
            result = self.api.use_routes(str(zipped), "r1", False, True)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["first"], 3)
            self.assertEqual(routing.Graph(flp.Project.load(result["path"])).edges[3], {0: 0, 4: 4040})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(list(self.root.glob("*(transfer*.flp"))), 2)

    def test_prepared_branch_saves_independently_of_other_bus_inputs(self):
        self.path.write_bytes(make_project([{3: 5000}, {3: 7000}, {0: None}]).dump())
        view = self.api.open(str(self.path))
        self.assertEqual(view["routes"][0]["branches"]["2"], [2, 3])
        self.assertTrue(self.api.star("b2"))
        graph = routing.Graph(flp.Project.load(presets.favorite_asset(str(self.path), "b2", "routes")))
        self.assertEqual(graph.edges, [{}, {2: 7000}, {0: None}, {}])

    def test_identical_saved_assets_share_bytes_and_removing_a_star_keeps_edits(self):
        self.api.open(str(self.path))
        self.api.star("i1")
        copy = self.root / "Other.flp"
        copy.write_bytes(self.path.read_bytes())
        self.api.open(str(copy))
        self.api.star("i1")
        self.assertEqual(len(list(self.data.rglob("*.fst"))), 1)
        asset = presets.favorite_asset(str(copy), "i1", "mixer")
        self.api.unstar(str(self.path), "i1")
        self.assertTrue(asset.exists())
        asset.write_bytes(b"changed")
        self.api.unstar(str(copy), "i1")
        self.assertEqual(asset.read_bytes(), b"changed")
