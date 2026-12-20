"""Unit tests for pngtuber_studio.windows."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from pngtuber_studio.windows import build_window_layers, image_window, render_card_image


class TestWindows(unittest.TestCase):
    def test_all_card_styles_render(self) -> None:
        cards = [
            {"style": "panel", "title": "Info Panel", "lines": ["Key   Value row", "Second line"], "source": "unit test"},
            {"style": "panel", "kind": "input", "title": "search query▌", "lines": ["result one"]},
            {"style": "browser", "title": "Web Page", "domain": "example.org", "lines": ["Body text."], "source": "example.org"},
            {"style": "spotlight", "title": "query▌", "lines": ["Top match", "Second match"]},
            {"style": "alert", "title": "Heads Up", "lines": ["Line 1", "Code 404"], "button": "Got it"},
            {"style": "terminal", "title": "echo ok", "lines": ["ok"]},
            {
                "style": "comment",
                "user": "Alice",
                "badge": "HOST",
                "text": "Spoiler ████ redacted",
                "translation": "Translated line",
                "translation_label": "EN",
                "mosaic": True,
                "mosaic_label": "SPOILER",
                "meta": "2026-12-20",
            },
        ]
        for card in cards:
            img = render_card_image(card, s=0.5)
            self.assertEqual(img.mode, "RGBA")
            self.assertGreater(img.width, 50)
            self.assertGreater(img.height, 50)

    def test_image_window_and_layer_caching(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            pic = d / "sample.png"
            Image.new("RGBA", (200, 120), (40, 120, 200, 255)).save(pic)
            win = image_window(pic, s=0.5, title="diagram.png")
            self.assertEqual(win.mode, "RGBA")
            self.assertGreater(win.width, 100)

            cards = [
                {"id": "k1", "style": "panel", "from": "c1", "title": "First", "lines": ["hello"], "image": "sample.png"},
                {"id": "k2", "style": "terminal", "at": 2.0, "end": 4.0, "title": "run", "lines": ["done"]},
            ]
            timeline = {"cues": [{"cue_id": "c1", "at": 1.0}]}
            cues = {"c1": {"dur": 2.0}}
            cache = d / "cache"
            layers1 = build_window_layers(cache, cards, timeline=timeline, cues=cues, s=0.5, img_dir=d)
            self.assertEqual(len(layers1), 3)  # panel + companion image + terminal
            for layer in layers1:
                self.assertTrue(Path(layer["png"]).exists())
            layers2 = build_window_layers(cache, cards, timeline=timeline, cues=cues, s=0.5, img_dir=d)
            self.assertEqual([x["png"] for x in layers1], [x["png"] for x in layers2])


if __name__ == "__main__":
    unittest.main()
