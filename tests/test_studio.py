import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from pngtuber_studio import storage
from pngtuber_studio.check import inspect_project
from pngtuber_studio.common import probe_wh, write_json
from pngtuber_studio.compose import compose_chunked
from pngtuber_studio.demo import run_demo
from pngtuber_studio.edl import render_edl, piece_graph
from pngtuber_studio.review import review


class Studio(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_digest_detects_corruption(self):
        file = self.root / "clip.mov"
        file.write_bytes(b"a" * 4096)
        storage.seal(file)
        self.assertTrue(storage.valid(file))
        file.write_bytes(b"b" * 4096)
        self.assertFalse(storage.valid(file))

    def test_atomic_failure(self):
        file = self.root / "final.mp4"
        file.write_bytes(b"original")
        with self.assertRaises(subprocess.CalledProcessError):
            storage.publish(["ffmpeg", "-v", "quiet", "-i", str(self.root / "missing"), str(file)], file)
        self.assertEqual(file.read_bytes(), b"original")

    def test_fractional_sample_boundaries(self):
        samples = 0
        for n in range(2900):
            audio = piece_graph({"image": "test", "dur": 1 / 29}, self.root, fps=29, start_frame=n)[2]
            samples += int(re.search("end_sample=([0-9]+)", audio)[1])
        self.assertEqual(samples, 4800000)

    def test_cache_settings_assets_and_safe_cleanup(self):
        edl = self.root / "test.json"
        image = self.root / "still.png"
        cache = self.root / "editor's cache"
        cache.mkdir()
        sentinel = cache / "unrelated"
        sentinel.touch()
        for width, color in [(320, "red"), (640, "red"), (640, "blue")]:
            Image.new("RGB", (320, 180), color).save(image)
            write_json(edl, dict(width=width, height=180, pieces=[dict(image=image.name, dur=1)]))
            output = render_edl(edl, cache_dir=cache, keep_parts=True)
            self.assertEqual(probe_wh(output), (width, 180))
        self.assertEqual(len(list(cache.glob("*.ts"))), 3)
        render_edl(edl, cache_dir=cache)
        self.assertTrue(sentinel.exists())

    def test_invalid_length(self):
        path = self.root / "bad.json"
        write_json(path, dict(pieces=[dict(image="nonexistent", dur=-1)]))
        with self.assertRaises(ValueError):
            render_edl(path)

    def test_resume_and_review(self):
        r = self.root
        run_demo(r, preview=True)
        args = [r / name for name in ("project.toml", "spliced.mp4", "timeline.json", "cues.json")]
        write_json(args[2], {"cues": [dict(cue_id="unknown", at=2)]})
        self.assertTrue(inspect_project(*args)["errors"])
        write_json(args[2], {"cues": [dict(cue_id="c2", at=3.35)]})
        out = r / "split.mp4"
        sentinel = r / "unrelated"
        sentinel.touch()
        opts = dict(out=out, preview=True, offset=0.1, chunk=2, tmp_dir=r, cards_path=r / "cards.json")
        from pngtuber_studio.compose import compose

        def interrupted(*a, **kw):
            if kw["t_start"] > 0:
                raise RuntimeError("interrupted")
            return compose(*a, **kw)

        with patch("pngtuber_studio.compose.compose", side_effect=interrupted):
            with self.assertRaises(RuntimeError):
                compose_chunked(*args, **opts)
        with patch("pngtuber_studio.compose.compose", wraps=compose) as render:
            compose_chunked(*args, **opts)
            self.assertEqual(render.call_count, 1)
            self.assertEqual(render.call_args.kwargs["offset"], 0.1)
        self.assertTrue(sentinel.exists())
        self.assertTrue(out.with_suffix(".ass").exists())
        streams = json.loads(
            subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)])
        )["streams"]
        self.assertEqual(len(streams), 2)
        for stream in streams:
            self.assertAlmostEqual(float(stream["duration"]), 6, delta=0.035)
        report = review(out, r / "edl.json", args[2], args[3], 0.1).read_text()
        self.assertIn("Resume", report)
        self.assertIn("3.45", report)
