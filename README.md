**Language:** **English** · [简体中文](docs/README.zh-CN.md)

# pngtuber-studio

[![CI](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Vesaluna/pngtuber-studio/actions/workflows/ci.yml)

Offline, declarative PNGTuber / commentary video compositor, drift-free JSON EDL renderer, and procedural popup-window renderer built with **Python**, **FFmpeg**, and **Pillow**.

Instead of dragging clips, mouth states, and overlay cards by hand in a GUI editor, you describe the timeline in plain JSON/TOML files and render reproducibly from the command line. No LLM APIs, no cloud services, and no bundled third-party art required.

![pngtuber-studio offline demo preview](docs/preview.png)

## Features

- **Drift-free JSON EDL renderer (`pngtuber-studio edl`)**
  - Encodes every clip, freeze-frame hold, or still image to a uniform frame rate and **sample-exact 48 kHz stereo PCM**, then concatenates video with `-c:v copy` to reduce cumulative timing error.
  - Supports **seamless looping BGM beds** (`loop: [start, end]`) under held frames and `alen` crossfades from source audio into the bed.
  - Use `--keep-parts` to reuse verified pieces across runs. Repeated pieces are rendered once per job.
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

## Review your first edit

Run the demo in a fresh folder. The harbor scene and synthetic cue tones are generated locally. Replace the WAVs and update the cue durations for real narration.

```bash
cd demo_output
pngtuber-studio check --folder .
pngtuber-studio compose --folder . --start 2.5 --duration 2 --preview -o detail.mp4
pngtuber-studio review preview.mp4 --edl edl.json --timeline timeline.json --cues cues.json
```

Open `preview.review.html` beside its MP4. Click a marker for 1.5 seconds of pre-roll, seek on the waveform or loop a transition. Press Enter to add a note. Export notes as JSON before closing the tab. Reports include cue text.

- **Preflight** reads project.toml, spliced.mp4, timeline.json, cues.json and optional cards.json. Explicit paths override folder defaults. Missing references fail the check. Timing overlaps and overhangs produce warnings.
- **Review** flags holds, same-source jumps, overlapping speech cues, stream duration differences above 50 ms and about 10 seconds below −45 dBFS. Analysis uses 8 kHz stereo. Quiet audio is a listening prompt only. No edits are applied.
- **Resume** with `compose --folder . --chunk 300 --jobs 2 -o final.mp4`. Rerun after interruption. Checksums read referenced media in full. Allow about 691 MB per hour for intermediate PCM in addition to video. Avoid simultaneous identical jobs in one directory.
- **Cards** accept x and y for panel and terminal placement in 1920-wide reference coordinates, with vertical safe-area limits. Cue anchors follow `--offset`, absolute timings stay fixed. Pass the same offset to review.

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
