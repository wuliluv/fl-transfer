import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fltransfer import favorites  # noqa: E402
from fltransfer.favorites import Favorite  # noqa: E402

WINDOWS_A = "D:/x/a.flp"
WINDOWS_B = "d:\\x\\a.flp"


class FavoritesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.file = self.root / "FLTransfer" / "favorites.json"
        original = favorites._store
        favorites._store = lambda: self.file
        self.addCleanup(setattr, favorites, "_store", original)

    # 1
    def test_load_without_a_file_returns_empty_list(self):
        self.assertFalse(self.file.exists())
        self.assertEqual(favorites.load(), [])

    # 2
    def test_add_then_load_reads_the_fields_back(self):
        item = favorites.add(WINDOWS_A, "c58", "Soul Lead - Filter frequency", "channel")
        self.assertEqual((item.project, item.is_pattern), ("a.flp", False))
        [stored] = favorites.load()
        self.assertEqual(stored, item)
        self.assertEqual((stored.path, stored.key, stored.kind), (WINDOWS_A, "c58", "channel"))
        self.assertEqual(stored.project, "a.flp")

    # 3
    def test_add_same_path_and_key_updates_instead_of_appending(self):
        favorites.add(WINDOWS_A, "c58", "Old name", "channel")
        favorites.add(WINDOWS_A, "c58", "New name", "pattern")
        items = favorites.load()
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0].name, items[0].kind), ("New name", "pattern"))

    # 4
    def test_add_same_path_other_key_appends(self):
        favorites.add(WINDOWS_A, "c58", "Lead", "channel")
        favorites.add(WINDOWS_A, "p3", "Drums", "pattern")
        self.assertEqual([f.key for f in favorites.load()], ["c58", "p3"])

    # 5
    def test_slash_direction_and_case_mean_the_same_project(self):
        favorites.add(WINDOWS_A, "c58", "Lead", "channel")
        self.assertTrue(favorites.has(WINDOWS_B, "c58"))
        self.assertTrue(favorites.has(WINDOWS_A, "C58"))
        self.assertFalse(favorites.toggle(WINDOWS_B, "c58", "Lead", "channel"))
        self.assertEqual(favorites.load(), [])
        self.assertTrue(favorites.toggle(WINDOWS_B, "c58", "Lead", "channel"))
        self.assertEqual(len(favorites.for_project(WINDOWS_A)), 1)

    # 6
    def test_toggle_adds_then_removes(self):
        self.assertTrue(favorites.toggle(WINDOWS_A, "p3", "Drums", "pattern"))
        self.assertTrue(self.file.exists())
        self.assertEqual(len(favorites.load()), 1)
        self.assertFalse(favorites.toggle(WINDOWS_A, "p3", "Drums", "pattern"))
        self.assertEqual(favorites.load(), [])

    # 7
    def test_for_project_keeps_order_and_skips_other_projects(self):
        favorites.add(WINDOWS_A, "p3", "Drums", "pattern")
        favorites.add("E:/y/b.flp", "c1", "Bass", "channel")
        favorites.add(WINDOWS_A, "c58", "Lead", "channel")
        favorites.add(WINDOWS_B, "c2", "Pad", "channel")             # 同 a.flp，只是写法不同
        favorites.add("D:/x/c.flp", "c3", "Pluck", "channel")
        self.assertEqual([f.name for f in favorites.for_project(WINDOWS_A)],
                         ["Drums", "Lead", "Pad"])
        self.assertEqual([f.project for f in favorites.for_project(WINDOWS_A)],
                         ["a.flp", "a.flp", "a.flp"])
        self.assertEqual(favorites.for_project("F:/nowhere.flp"), [])

    # 8
    def test_broken_json_reads_as_empty(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text("{oops", encoding="utf-8")
        self.assertEqual(favorites.load(), [])
        self.assertFalse(favorites.has(WINDOWS_A, "c58"))

    # 9
    def test_entries_missing_fields_are_skipped(self):
        favorites.add(WINDOWS_A, "c58", "Lead", "channel")
        good = favorites.load()[0]
        payload = [
            {"path": good.path, "key": "p3", "kind": "pattern"},        # 缺 name
            {"path": good.path, "key": good.key, "name": good.name,
             "kind": good.kind, "project": good.project},
            "not an object",
            {"path": good.path, "key": "p4", "name": "", "kind": "pattern"},
        ]
        self.file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(favorites.load(), [good])

    # 10
    def test_remove_missing_returns_false(self):
        self.assertFalse(favorites.remove(WINDOWS_A, "c58"))
        favorites.add(WINDOWS_A, "c58", "Lead", "channel")
        self.assertTrue(favorites.remove(WINDOWS_B, "c58"))
        self.assertEqual(favorites.load(), [])

    def test_save_writes_utf8_without_escapes_and_clear_empties_the_file(self):
        favorites.add(WINDOWS_A, "c58", "主音 · 滤波", "channel")
        text = self.file.read_text(encoding="utf-8")
        self.assertIn("主音 · 滤波", text)
        self.assertNotIn("\\u", text)
        favorites.clear()
        self.assertEqual(self.file.read_text(encoding="utf-8").strip(), "[]")

    def test_saved_file_survives_a_second_read(self):
        favorites.add(WINDOWS_A, "p3", "Drums", "pattern")
        before = self.file.read_bytes()
        self.assertEqual(len(favorites.load()), 1)
        self.assertEqual(self.file.read_bytes(), before)         # 读不写文件


class FavoriteTest(unittest.TestCase):
    def test_properties(self):
        channel = Favorite("D:/x/a.flp", "c58", "Soul Lead - Filter frequency", "channel", "a.flp")
        pattern = Favorite("D:/x/a.flp", "p3", "Drums", "pattern", "a.flp")
        self.assertFalse(channel.is_pattern)
        self.assertTrue(pattern.is_pattern)
        self.assertEqual(channel.label, "Soul Lead - Filter frequency · a.flp")
        self.assertEqual(pattern.label, "Drums · a.flp")


if __name__ == "__main__":
    unittest.main()
