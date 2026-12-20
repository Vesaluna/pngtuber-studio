"""Unit and integration tests for pngtuber_studio.edl."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from pngtuber_studio.common import media_duration
from pngtuber_studio.edl import part_names, piece_graph, piece_len, render_edl


class TestEdl(unittest.TestCase):
    def test_piece_len_and_part_names(self) -> None:
        self.assertAlmostEqual(piece_len({"src": "a.mp4", "ss": 1.5, "to": 4.0}), 2.5)
        self.assertAlmostEqual(piece_len({"src": "a.mp4", "freeze": 1.0, "dur": 3.2}), 3.2)
        with tempfile.TemporaryDirectory() as td:
            p1 = {"src": "a.mp4", "ss": 0.0, "to": 1.0}
            p2 = {"src": "a.mp4", "ss": 0.0, "to": 2.0}
            names = part_names(Path(td), [p1, p2])
            self.assertEqual(len(names), 2)
            self.assertNotEqual(names[0], names[1])
            self.assertEqual(names[0], part_names(Path(td), [p1])[0])

    def test_piece_graph_variants(self) -> None:
        base = Path("/tmp")
        # Normal clip
        ins, v, a, n = piece_graph({"src": "clip.mp4", "ss": 1.0, "to": 3.0}, base, width=640, height=360, fps=30)
        self.assertEqual(n, 60)
        self.assertIn("[v]", v)
        self.assertIn("end_sample=96000", a)
        self.assertIn("-i", ins)

        # Freeze frame with looping bed wrapping multiple laps
        ins, v, a, n = piece_graph(
            {
                "src": "clip.mp4",
                "freeze": 2.0,
                "dur": 5.0,
                "bed": {"file": "bgm.wav", "ss": 1.5, "gain": 0.5, "loop": [0.0, 2.0]},
            },
            base, width=640, height=360, fps=30,
        )
        self.assertEqual(n, 150)
        self.assertIn("loop=loop=", v)
        self.assertIn("concat=n=", a)

        # Freeze with alen + mute
        _, _, a_alen, _ = piece_graph({"src": "clip.mp4", "freeze": 1.0, "dur": 2.0, "alen": 0.5}, base)
        self.assertIn("atrim=0:0.5000", a_alen)
        _, _, a_mute, _ = piece_graph({"src": "clip.mp4", "ss": 0.0, "to": 1.0, "mute": True}, base)
        self.assertIn("anullsrc=", a_mute)

        # Image with bed and video fades
        _, v_img, a_img, n_img = piece_graph(
            {"image": "slide.png", "dur": 1.0, "vfi": 0.2, "vfo": 0.2, "bed": {"file": "bgm.wav", "ss": 0.0, "gain": 0.4}},
            base, width=640, height=360, fps=30,
        )
        self.assertEqual(n_img, 30)
        self.assertIn("fade=t=in", v_img)
        self.assertIn("fade=t=out", v_img)
        self.assertIn("[bd]", a_img)

    def test_render_edl_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            src = d / "src.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=30:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k", str(src),
                ],
                check=True,
            )
            edl = d / "edl.json"
            edl.write_text(
                json.dumps(
                    {
                        "width": 320,
                        "height": 180,
                        "fps": 30,
                        "out": "out.mp4",
                        "pieces": [
                            {"src": "src.mp4", "ss": 0.0, "to": 1.0},
                            {"src": "src.mp4", "freeze": 1.0, "dur": 1.0, "mute": True},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            out = render_edl(edl, jobs=2)
            self.assertTrue(out.exists())
            self.assertAlmostEqual(media_duration(out), 2.0, delta=0.15)


if __name__ == "__main__":
    unittest.main()
