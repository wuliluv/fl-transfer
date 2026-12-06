"""The mixer cards point at their exported .fst instead of trying to drag it."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fltransfer import export, webui  # noqa: E402

from tests.test_mixer import block, project  # noqa: E402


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
            self.assertEqual(calls[0][0], "explorer")
            self.assertEqual(calls[0][1], "/select,")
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
