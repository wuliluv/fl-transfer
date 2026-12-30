"""Automation previews are read-only and must never make an old project fail to open."""
import json
import math
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from fltransfer import automation, flp, model, webui
from test_transfer import channel, project


def envelope(points, version=3):
    record = "<ddfHBB" if version >= 2 else "<fffHBB"
    return struct.pack("<IiBIII", 1, 64, 0, 4, version, len(points)) + b"".join(
        struct.pack(record, delta, value, tension, mode, 0, 2) for delta, value, tension, mode in points)


class EnvelopePreview(unittest.TestCase):
    def test_points_use_relative_beats_and_preserve_jumps(self):
        for version in (1, 2, 3):
            data = envelope([(0, .2, 0, 0), (3, .6, 0, 0), (0, 0, 0, 0), (1, .8, 0, 2)], version)
            count, line = automation.preview(data + b"trailing settings")
            self.assertEqual(count, 4)
            self.assertEqual(line, ((0, .2, True), (.75, .6, True), (.75, 0, True),
                                    (1., 0, False), (1., .8, True)))

    def test_flat_curve_and_tension(self):
        _, constant = automation.preview(envelope([(0, 1.01, 0, 0)]))
        self.assertEqual(constant, ((0., 1., True), (1., 1., False)))
        count, line = automation.preview(envelope([(0, 0, 0, 0), (4, 1, -.5, 0)]))
        self.assertEqual(count, 2)
        self.assertGreater(len(line), 3)
        self.assertLess(line[len(line) // 2][1], .5)
        self.assertEqual(sum(dot for _, _, dot in line), 2)

    def test_malformed_points_fall_back_to_text(self):
        for raw in (b"", envelope([]), envelope([(0, 0, 0, 0)])[:-1], envelope([(0, 0, 0, 0)], 9),
                    envelope([(-1, .1, 0, 0)]), envelope([(0, math.inf, 0, 0)]),
                    envelope([(0, math.nan, 0, 0)])):
            self.assertEqual(automation.preview(raw), (0, ()))

    def test_dense_envelope_has_bounded_payload_and_retains_a_peak(self):
        size = 20000
        count, line = automation.preview(envelope([(1, 1 if i == 1473 else .1, 0, 0) for i in range(size)]))
        self.assertEqual(count, size)
        self.assertLessEqual(len(line), 400)
        self.assertEqual(max(y for _, y, _ in line), 1)
        self.assertEqual(line[-1][:2], (1., .1))
        self.assertEqual(sorted(x for x, _, _ in line), [x for x, _, _ in line])

    def test_web_preview_is_per_channel_in_plain_and_zipped_projects(self):
        curve = envelope([(0, 0, 0, 0), (2, 1, 0, 0)])
        raw = project([channel(0, "Cutoff", kind=5, extra=[flp.Event(234, curve)]),
                       channel(1, "Unknown", kind=5), channel(2, "FX", kind=2)], {}).dump()
        with tempfile.TemporaryDirectory() as tmp:
            song = Path(tmp) / "test.flp"
            song.write_bytes(raw)
            package = song.with_suffix(".zip")
            with zipfile.ZipFile(package, "w") as arc:
                arc.writestr(song.name, raw)
            for filename in [song, package]:
                src = model.Source(filename)
                a, b, other = src.clips(web=True)
                self.assertEqual(a.point_count, 2)
                data = webui._clip(a, [], str(filename), True)
                self.assertEqual(json.loads(json.dumps(data))["curve"], [[0, 0, True], [1, 1, True]])
                self.assertFalse(b.curve or other.curve)
                self.assertTrue(b.enabled)
                self.assertEqual(src.project.dump(), raw)
