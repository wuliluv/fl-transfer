"""Web audio lookup, preview isolation and the byte requests made by media elements."""
import io
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fltransfer import model, peaks, samples, webui  # noqa: E402
from tests.test_peaks import wav  # noqa: E402
from tests.test_transfer import channel, project  # noqa: E402


class SamplePreviewsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.api = webui.Api()
        self.pcm = wav(b"\0\x20\0\x40" * 800)
        self.flp = self.root / "Preview.flp"
        self.zip = self.root / "Preview.zip"
        self.raw = "/var/folders/abc/T/Image-Line/Kit/Kick.wav"
        self.data = project([channel(0, "Kick", sample=self.raw),
                             channel(1, "Clip", kind=4, sample=r"C:\Old\Source\声效.wav")], {}).dump()
        self.flp.write_bytes(self.data)
        for mock in (patch.object(webui, "load_favorites", return_value=[]),
                     patch.object(webui.live, "_settings_path", return_value=self.root / "settings.json")):
            mock.start()
            self.addCleanup(mock.stop)

    def archive(self, *names):
        with ZipFile(self.zip, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("session.flp", self.data)
            for name in names:
                z.writestr(name, self.pcm)

    def test_packed_audio_beats_unrelated_disk_file_and_preserves_original_paths(self):
        self.archive("Samples/Other/Kick.wav", "Samples/Kit/KICK.WAV", "声效.wav")
        (self.root / "Kick.wav").write_bytes(b"not audio")
        before = set(self.root.iterdir())
        self.api._source = model.Source(self.zip)
        kick, clip = self.api.current()["clips"]
        self.assertEqual(self.api._audio(kick["sample"]).member.filename, "Samples/Kit/KICK.WAV")
        self.assertEqual(self.api._audio(clip["sample"]).member.filename, "声效.wav")
        self.assertEqual(kick["sampleReason"], "")
        self.assertEqual(clip["detail"], "音频片段")
        for c in (kick, clip):
            self.assertTrue(c["sample"].startswith(samples.PREFIX))
            self.assertEqual(len(self.api.wave(c["sample"])["columns"]), 640)
        self.assertEqual(self.api._source.channels[0]["sample"], self.raw)
        self.assertEqual(before, set(self.root.iterdir()))

    def test_unflagged_utf8_and_unicode_normalization(self):
        name = "声效.wav"
        self.archive(name)
        blob = self.zip.read_bytes()
        # Simulate an archive whose names are UTF-8 but whose UTF-8 flags are absent.
        for marker, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            pos = blob.rindex(marker) + offset
            blob = blob[:pos] + b"\0\0" + blob[pos + 2:]
        self.zip.write_bytes(blob)
        index = samples.Previews(str(self.zip))
        url, reason = index.resolve("c1", name)
        self.assertFalse(reason)
        self.assertIsNotNone(index.urls[url].waveform())
        self.archive("Cafe\u0301.wav")
        self.assertTrue(samples.Previews(str(self.zip)).resolve("c1", "CAFÉ.wav")[0])

    def test_expired_path_and_ambiguous_zip_are_distinct_and_still_selectable(self):
        self.archive("A/Kick.wav", "B/Kick.wav")
        self.api._source = model.Source(self.zip)
        kick, clip = self.api.current()["clips"]
        self.assertTrue(kick["enabled"])
        self.assertEqual(kick["sample"], "")
        self.assertIn("同名", kick["sampleReason"])
        self.assertIn("ZIP", clip["sampleReason"])
        self.assertEqual(clip["sampleOriginal"], r"C:\Old\Source\声效.wav")
        self.api._source = model.Source(self.flp)
        missing = self.api.current()["clips"][0]
        self.assertIn("临时路径", missing["sampleReason"])
        self.assertEqual(missing["sampleOriginal"], self.raw)
        self.assertNotIn("ZIP", missing["sampleReason"])

    def test_reopen_recovers_new_subfolder_and_detects_duplicate_local_files(self):
        first = self.api.open(str(self.flp))["clips"][0]
        self.assertFalse(first["sample"])
        for dirname in ("one", "two"):
            folder = self.root / dirname
            folder.mkdir()
            (folder / "Kick.wav").write_bytes(self.pcm)
            clip = self.api.open(str(self.flp))["clips"][0]
            if dirname == "one":
                self.assertTrue(clip["sample"])
                self.assertIsNotNone(self.api.wave(clip["sample"]))
            else:
                self.assertFalse(clip["sample"])
                self.assertIn("同名", clip["sampleReason"])

    def test_byte_ranges_and_stale_or_forged_urls(self):
        self.archive("Kick.wav")
        self.api._source = model.Source(self.zip)
        url = self.api.current()["clips"][0]["sample"]
        server, _ = webui.serve(self.root, self.api)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(path=url, region=None, method="GET"):
            conn = HTTPConnection(*server.server_address, timeout=3)
            try:
                conn.request(method, path, headers={"Range": region} if region else {})
                response = conn.getresponse()
                return response.status, response.headers, response.read()
            finally:
                conn.close()

        code, headers, body = request(method="HEAD")
        self.assertEqual((code, headers["Content-Type"], int(headers["Content-Length"]), body),
                         (200, "audio/wav", len(self.pcm), b""))
        self.assertEqual(request()[2], self.pcm)
        for region, expected in [("0-1", self.pcm[:2]), ("48-", self.pcm[48:]),
                                 ("-7", self.pcm[-7:]), ("19-29", self.pcm[19:30])]:
            status, headers, body = request(region="bytes=" + region)
            self.assertEqual((status, body), (206, expected))
            self.assertEqual(int(headers["Content-Length"]), len(body))
            self.assertIn("Content-Range", headers)
        for region in ("99-3", "0-1,4-5", "999999-", "-", "-0"):
            self.assertEqual(request(region="bytes=" + region)[0], 416)
        self.assertEqual(request(samples.PREFIX + "Preview.flp")[0], 404)
        self.assertIsNone(self.api.wave(str(self.flp)))
        self.api._source = model.Source(self.flp)
        self.assertEqual(request()[0], 404)

    def test_oversized_or_non_audio_path_is_not_a_preview(self):
        self.assertIsNone(samples._range("bytes=" + "1" * 5000 + "-", 100))
        self.assertFalse(samples.Previews(str(self.flp)).resolve("c0", str(self.flp))[0])

    def test_peaks_from_a_zip_like_stream_do_not_buffer_the_entire_clip(self):
        class Bounded(io.BytesIO):
            def read(self, n=-1):
                if n < 0 or n > 128:
                    raise AssertionError("read too much")
                return super().read(n)

        with Bounded(self.pcm) as f:
            wave = peaks.read(f, 320, file_size=len(self.pcm))
            self.assertEqual(len(wave.columns), 320)
            self.assertFalse(f.closed)


if __name__ == "__main__":
    unittest.main()
