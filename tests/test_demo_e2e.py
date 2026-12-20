"""End-to-end test for the offline procedural demo pipeline."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pngtuber_studio.common import has_audio, media_duration, probe_wh
from pngtuber_studio.demo import run_demo


class TestDemoEndToEnd(unittest.TestCase):
    def test_run_demo_preview(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            frame = d / "frame.png"
            res = run_demo(d / "demo", preview=True, extract_frame=frame)
            self.assertTrue(res["spliced"].exists())
            self.assertTrue(res["final"].exists())
            self.assertTrue(res["ass"].exists())
            self.assertTrue(frame.exists())
            self.assertEqual(probe_wh(res["final"]), (960, 540))
            self.assertTrue(has_audio(res["final"]))
            self.assertAlmostEqual(media_duration(res["final"]), 6.0, delta=0.35)


if __name__ == "__main__":
    unittest.main()
