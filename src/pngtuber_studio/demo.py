"""Self-contained offline demo generator using 100% synthetic assets."""
from __future__ import annotations

import math
import subprocess
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .common import info, write_json
from .compose import compose
from .edl import render_edl


def _draw_mascot(path: Path, emotion: str = "neutral", mouth: int = 0) -> None:
    """Draw a clean, original transparent PNGTuber mascot avatar (600x760)."""
    w, h = 600, 760
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    accent = (74, 214, 200, 255) if emotion == "neutral" else (255, 196, 92, 255)
    body_col = (34, 44, 62, 255)
    head_col = (242, 236, 232, 255)
    hair_col = (44, 56, 82, 255)
    cheek_col = (244, 152, 162, 110)

    # Shoulders / torso
    d.rounded_rectangle((115, 470, 485, 760), radius=120, fill=body_col, outline=accent, width=6)
    d.polygon([(250, 470), (300, 560), (350, 470)], fill=(235, 240, 248, 255))
    d.line([(300, 560), (300, 760)], fill=accent, width=6)

    # Hair back
    d.ellipse((110, 110, 490, 510), fill=hair_col)
    # Head
    d.ellipse((145, 155, 455, 485), fill=head_col)
    # Hair bangs
    d.pieslice((120, 100, 480, 390), start=180, end=360, fill=hair_col)
    d.polygon([(145, 240), (220, 190), (255, 255)], fill=hair_col)
    d.polygon([(245, 235), (300, 180), (355, 245)], fill=hair_col)
    d.polygon([(345, 250), (410, 190), (455, 245)], fill=hair_col)

    # Headphones
    d.arc((110, 105, 490, 450), start=185, end=355, fill=accent, width=18)
    d.rounded_rectangle((96, 275, 146, 395), radius=20, fill=(24, 30, 42, 255), outline=accent, width=5)
    d.rounded_rectangle((454, 275, 504, 395), radius=20, fill=(24, 30, 42, 255), outline=accent, width=5)

    # Eyes
    for ex in (235, 365):
        if emotion == "excited":
            d.ellipse((ex - 26, 300, ex + 26, 356), fill=(32, 38, 54, 255))
            d.ellipse((ex - 10, 310, ex + 6, 326), fill=(255, 255, 255, 255))
            d.ellipse((ex + 4, 332, ex + 14, 342), fill=accent)
        else:
            d.ellipse((ex - 23, 308, ex + 23, 354), fill=(36, 46, 66, 255))
            d.ellipse((ex - 9, 316, ex + 5, 330), fill=(255, 255, 255, 255))
        # Eyebrows
        by = 278 if emotion == "excited" else 286
        d.line([(ex - 26, by), (ex + 26, by - (4 if emotion == "excited" else 0))], fill=hair_col, width=7)

    # Cheeks
    d.ellipse((175, 360, 225, 386), fill=cheek_col)
    d.ellipse((375, 360, 425, 386), fill=cheek_col)

    # Mouth (0 = closed, 1 = half open, 2 = wide open)
    if mouth == 0:
        d.arc((272, 392, 328, 424), start=15, end=165, fill=(90, 56, 62, 255), width=6)
    elif mouth == 1:
        d.rounded_rectangle((276, 396, 324, 424), radius=12, fill=(192, 82, 96, 255), outline=(90, 56, 62, 255), width=4)
    else:
        d.ellipse((268, 388, 332, 444), fill=(192, 82, 96, 255), outline=(90, 56, 62, 255), width=5)
        d.pieslice((278, 412, 322, 442), start=0, end=180, fill=(242, 148, 158, 255))

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)


def _write_wave(path: Path, samples: np.ndarray, sr: int = 48000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.clip(samples, -1.0, 1.0)
    st = np.column_stack([pcm, pcm])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


def _synth_voice(path: Path, dur: float, base_freq: float, sr: int = 48000) -> None:
    """Generate a gentle syllable-modulated tone so mouth flaps visibly animate."""
    t = np.arange(int(sr * dur)) / sr
    carrier = (
        0.55 * np.sin(2 * math.pi * base_freq * t)
        + 0.25 * np.sin(2 * math.pi * base_freq * 2.0 * t)
        + 0.12 * np.sin(2 * math.pi * base_freq * 3.0 * t)
    )
    syllables = np.maximum(0.0, np.sin(2 * math.pi * 2.6 * t)) ** 0.7
    fade = np.minimum(1.0, np.minimum(t / 0.05, (dur - t) / 0.08))
    _write_wave(path, 0.35 * carrier * syllables * fade, sr=sr)


def run_demo(out_dir: Path, preview: bool = True, extract_frame: Path | None = None) -> dict[str, Path]:
    """Generate synthetic assets, run render_edl + compose, and return output paths."""
    out_dir = Path(out_dir).resolve()
    sprites_dir = out_dir / "sprites"
    out_dir.mkdir(parents=True, exist_ok=True)

    info("Generating original synthetic avatar sprites...")
    for emo in ("neutral", "excited"):
        for m in (0, 1, 2):
            _draw_mascot(sprites_dir / f"{emo}_m{m}.png", emotion=emo, mouth=m)

    info("Generating synthetic base video, BGM loop, and voice cues...")
    source_mp4 = out_dir / "source.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=6",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=6",
            "-filter_complex", "[1:a]volume=0.06,aformat=channel_layouts=stereo[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            str(source_mp4),
        ],
        check=True,
    )

    sr = 48000
    tb = np.arange(int(sr * 3.0)) / sr
    bgm = 0.08 * (np.sin(2 * math.pi * 261.63 * tb) + 0.6 * np.sin(2 * math.pi * 329.63 * tb))
    bgm_wav = out_dir / "bgm.wav"
    _write_wave(bgm_wav, bgm, sr=sr)

    _synth_voice(out_dir / "cue1.wav", dur=1.8, base_freq=330.0)
    _synth_voice(out_dir / "cue2.wav", dur=2.2, base_freq=392.0)

    project_toml = out_dir / "project.toml"
    project_toml.write_text(
        """[project]
name = "Demo Studio"
speaker_name = "HOST"
spoken_language = "en"
subtitle_languages = ["en"]
live_badge = "LIVE"
badge_text = "HOST"
status_text = "PNGTUBER STUDIO  ·  DEMO  ·  ONLINE"
card_header = "INFO / REFERENCE"
terminal_title = "demo — zsh"

[sprites]
dir = "sprites"
idle_emotion = "neutral"

[sprites.emotions.neutral]
sprite = "neutral_m0.png"
sprite_half = "neutral_m1.png"
sprite_talk = "neutral_m2.png"

[sprites.emotions.excited]
sprite = "excited_m0.png"
sprite_half = "excited_m1.png"
sprite_talk = "excited_m2.png"

[compose]
layout = "vtuber"
linger = 0.6
subtitles = true
voice_bars = true
duck = "envelope"
duck_db = 10.0
""",
        encoding="utf-8",
    )

    edl_json = out_dir / "edl.json"
    write_json(
        edl_json,
        {
            "width": 1280,
            "height": 720,
            "fps": 30,
            "out": "spliced.mp4",
            "pieces": [
                {"src": "source.mp4", "ss": 0.0, "to": 2.5},
                {"src": "source.mp4", "freeze": 2.5, "dur": 2.5, "bed": {"file": "bgm.wav", "ss": 0.2, "gain": 0.8, "loop": [0.0, 2.8]}},
                {"src": "source.mp4", "ss": 2.5, "to": 3.5},
            ],
        },
    )

    cues_json = out_dir / "cues.json"
    write_json(
        cues_json,
        [
            {"id": "c1", "emotion": "neutral", "text": "Welcome! This frame is playing directly from the EDL.", "audio": "cue1.wav", "dur": 1.8},
            {"id": "c2", "emotion": "excited", "text": "Now holding the frame with looped BGM and a popup card!", "audio": "cue2.wav", "dur": 2.2},
        ],
    )

    timeline_json = out_dir / "timeline.json"
    write_json(
        timeline_json,
        {
            "cues": [
                {"cue_id": "c1", "at": 0.4},
                {"cue_id": "c2", "at": 2.8},
            ],
            "joins": [2.5],
        },
    )

    cards_json = out_dir / "cards.json"
    write_json(
        cards_json,
        [
            {
                "id": "card1",
                "style": "panel",
                "from": "c2",
                "title": "Drift-Free EDL Hold",
                "lines": [
                    "Audio   48 kHz sample-exact PCM",
                    "Mouth   RMS 3-state lip sync",
                    "Duck    Smooth attack/release",
                ],
                "source": "pngtuber-studio offline demo",
            },
            {
                "id": "card2",
                "style": "terminal",
                "at": 3.1,
                "end": 5.3,
                "title": "pngtuber-studio demo",
                "lines": [
                    "rendering 3 EDL pieces...",
                    "compositing vtuber layout -> final.mp4",
                ],
            },
        ],
    )

    spliced_mp4 = render_edl(edl_json, out=out_dir / "spliced.mp4", jobs=2)
    final_mp4 = compose(
        project_toml,
        recording=spliced_mp4,
        timeline_path=timeline_json,
        cues_path=cues_json,
        out=out_dir / ("preview.mp4" if preview else "final.mp4"),
        cards_path=cards_json,
        preview=preview,
    )

    result = {
        "out_dir": out_dir,
        "spliced": spliced_mp4,
        "final": final_mp4,
        "ass": final_mp4.with_suffix(".ass"),
    }
    if extract_frame:
        extract_frame = Path(extract_frame).resolve()
        extract_frame.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", "3.4", "-i", str(final_mp4), "-frames:v", "1", str(extract_frame)],
            check=True,
        )
        result["frame"] = extract_frame
        info(f"Extracted preview frame -> {extract_frame}")
    return result
