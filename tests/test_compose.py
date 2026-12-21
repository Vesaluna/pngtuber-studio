"""Unit tests for compose helpers and procedural UI generation."""
from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from pngtuber_studio.compose import audio_envelope, cut_cues, premix_voice, sprite_timeline
from pngtuber_studio.ui import make_ui, subtitle_chunks, wrap_cjk


def _make_tone(path: Path, freq: float, dur: float, amp: float = 0.25) -> None:
    sr = 48000
    t = np.arange(int(sr * dur)) / sr
    s = (np.sin(2 * np.pi * freq * t) * amp * 32767).astype(np.int16)
    st = np.column_stack([s, s])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(st.tobytes())


class TestCompose(unittest.TestCase):
    def test_premix_voice_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            _make_tone(d / "a.wav", 440.0, 1.0)
            _make_tone(d / "b.wav", 880.0, 1.0)
            audio_cues = [
                ({"at": -0.2}, {"audio": "a.wav", "dur": 1.0}),
                ({"at": 1.5}, {"audio": "b.wav", "dur": 0.5, "cut": True}),
            ]
            out = d / "mix.wav"
            premix_voice(d, audio_cues, total=3.0, out=out, block=1.0)
            self.assertTrue(out.exists())
            with wave.open(str(out), "rb") as w:
                self.assertEqual(w.getnchannels(), 2)
                self.assertEqual(w.getframerate(), 48000)
                self.assertGreater(w.getnframes(), 48000 * 3)

    def test_cut_cues_and_sprite_timeline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            sp = d / "sprites"
            sp.mkdir()
            for name in ("n0.png", "n1.png", "n2.png"):
                Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(sp / name)
            _make_tone(d / "v.wav", 440.0, 1.0)
            env = audio_envelope(d / "v.wav", hop=0.1)
            self.assertGreater(len(env), 5)
            self.assertAlmostEqual(max(env), 1.0, places=3)

            cues = {"c1": {"emotion": "neutral", "dur": 2.0, "audio": "v.wav"}}
            tl = cut_cues({"cues": [{"cue_id": "c1", "at": 0.2, "cut": 0.8}]}, cues)
            self.assertEqual(tl["cues"][0]["cue_id"], "c1#cut")
            self.assertAlmostEqual(cues["c1#cut"]["dur"], 0.8)

            emo_cfg = {
                "idle_emotion": "neutral",
                "emotions": {
                    "neutral": {"sprite": "n0.png", "sprite_half": "n1.png", "sprite_talk": "n2.png"},
                },
            }
            runs = sprite_timeline(d, sp, emo_cfg, tl, cues, total=2.0, linger=0.3)
            self.assertGreater(len(runs), 1)
            self.assertAlmostEqual(sum(dur for _, dur in runs), 2.1, delta=0.25)

    def test_wrap_cjk_and_make_ui(self) -> None:
        lines = wrap_cjk("Hello world this is a subtitle wrapping test.", 14)
        self.assertGreater(len(lines), 1)
        chunks = subtitle_chunks("First sentence. Second sentence is a bit longer, with a pause here.", 18)
        self.assertGreaterEqual(len(chunks), 2)
        with tempfile.TemporaryDirectory() as td:
            bg, fr, pn = make_ui(Path(td), width=960, height=540, badge_text="DEMO")
            for p in (bg, fr, pn):
                self.assertTrue(p.exists())
                with Image.open(p) as image:
                    self.assertEqual(image.size, (960, 540))


if __name__ == "__main__":
    unittest.main()
