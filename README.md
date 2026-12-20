**Language:** **English** · [简体中文](docs/README.zh-CN.md)

# pngtuber-studio

[![CI](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml)

Offline, declarative PNGTuber / commentary video compositor, drift-free JSON EDL renderer, and procedural popup-window renderer built with **Python**, **FFmpeg**, and **Pillow**.

Instead of dragging clips, mouth states, and overlay cards by hand in a GUI editor, you describe the timeline in plain JSON/TOML files and render reproducibly from the command line. No LLM APIs, no cloud services, and no bundled third-party art required.

![pngtuber-studio offline demo preview](docs/preview.png)

## Features

- **Drift-free JSON EDL renderer (`pngtuber-studio edl`)**
  - Encodes every clip, freeze-frame hold, or still image to a uniform frame rate and **sample-exact 48 kHz stereo PCM**, then concatenates video with `-c:v copy` so long timelines never drift.
  - Supports **seamless looping BGM beds** (`loop: [start, end]`) under held frames and `alen` crossfades from source audio into the bed.
  - Content-SHA1 incremental piece caching: editing one segment only re-renders that segment.
- **Offline PNGTuber compositor (`pngtuber-studio compose`)**
  - **2-state or 3-state mouth flaps** (`closed / half / open`) driven by each voice cue's RMS amplitude envelope (`hop = 0.1 s`), with emotion `linger` hold-over.
  - Constant-memory, block-by-block 48 kHz stereo voice premixing (`premix_voice`) suitable for multi-hour timelines.
  - Smooth **envelope audio ducking** (`duck_db`, `attack`, `release`), optional sidechain compression, and chunked resumable rendering (`--chunk`).
  - Three layouts: `vtuber` (procedural monitor bezel + rounded content frame + subtitle card + animated 5-bar ASS loudness meter), `side`, and `overlay`.
  - Gracefully writes a sidecar `.ass` subtitle file if your FFmpeg build lacks `libass`.
- **Procedural macOS-style popup windows (`pngtuber-studio cards`)**
  - Pure Pillow RGBA window renderer with soft drop shadows and cascading session layout: `panel`, `browser`, `spotlight`, `alert`, `terminal`, and `comment` (with optional `████` censor bars, mosaic spoiler stamp, badge, translation line, and embedded image).
  - Attach any user image as a companion framed window via `"image"`.

## Quick Start

Requires Python 3.10+ and `ffmpeg` / `ffprobe` on `PATH` (for burned-in subtitles on macOS, install `brew install ffmpeg-full`).

```bash
git clone https://github.com/Vesaluna/pngtuber-studio.git
cd pngtuber-studio
pip install -e .

# Generate 100% synthetic assets and render a complete 6-second demo
pngtuber-studio demo --out-dir ./demo_output --frame ./demo_output/frame.png
```

## CLI Commands

```bash
# 1. Render a JSON EDL into a drift-free MP4 (or --audio-only WAV)
pngtuber-studio edl --edl edl.json -o spliced.mp4 --jobs 3

# 2. Composite base video + avatar sprites + voice cues + subtitles + popup windows
pngtuber-studio compose \
  --project project.toml \
  --recording spliced.mp4 \
  --timeline timeline.json \
  --cues cues.json \
  --cards cards.json \
  -o final.mp4 \
  --preview  # fast 540p preview; omit for 1080p

# 3. Pre-render popup window cards to PNGs
pngtuber-studio cards --cards cards.json --timeline timeline.json --cues cues.json --out-dir ./cards_out
```

## Input Formats (Minimal Overview)

- **`project.toml`**: Speaker name, badges, status text, subtitle fonts/languages, sprite directory & emotion map (`sprite`, optional `sprite_half`, `sprite_talk`), layout (`vtuber | side | overlay`), and audio ducking settings.
- **`edl.json`**: `{ "width": 1920, "height": 1080, "fps": 30, "out": "spliced.mp4", "pieces": [ ... ] }`. Each piece uses `src`+`ss`+`to`, `src`+`freeze`+`dur`, or `image`+`dur`, with optional `bed`, `alen`, `mute`, `afi`/`afo`, `vfi`/`vfo`.
- **`cues.json`**: List of `{ "id": "c1", "emotion": "neutral", "text": "...", "audio": "cue1.wav", "dur": 1.8 }`.
- **`timeline.json`**: `{ "cues": [{ "cue_id": "c1", "at": 0.4 }], "joins": [2.5] }`.
- **`cards.json`**: List of cards with `style` (`panel | browser | spotlight | alert | terminal | comment`), timed by either `"from"`/`"to"` cue IDs or explicit `"at"`/`"end"` timestamps.

See `src/pngtuber_studio/demo.py` for a complete working example of every file.

## License

[MIT License](LICENSE)
