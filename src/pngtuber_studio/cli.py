"""Command-line interface for pngtuber-studio."""
from __future__ import annotations

import argparse
from pathlib import Path

from .common import read_json
from .compose import compose, compose_chunked
from .demo import run_demo
from .edl import render_edl
from .windows import build_window_layers


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="pngtuber-studio",
        description="Offline declarative PNGTuber / commentary video compositor & drift-free EDL renderer.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_edl = sub.add_parser("edl", help="Render a JSON EDL into a drift-free MP4 or WAV.")
    p_edl.add_argument("--edl", type=Path, required=True, help="Path to edl.json")
    p_edl.add_argument("-o", "--out", type=Path, default=None, help="Output file path")
    p_edl.add_argument("--jobs", type=int, default=3, help="Parallel piece render workers")
    p_edl.add_argument("--audio-only", action="store_true", help="Render concatenated WAV only")
    p_edl.add_argument("--keep-parts", action="store_true", help="Keep incremental piece cache")

    p_cmp = sub.add_parser("compose", help="Composite base video + PNG avatar + voice + subtitles + popup windows.")
    p_cmp.add_argument("--project", type=Path, required=True, help="Path to project.toml")
    p_cmp.add_argument("--recording", type=Path, required=True, help="Base video file")
    p_cmp.add_argument("--timeline", type=Path, required=True, help="Path to timeline.json")
    p_cmp.add_argument("--cues", type=Path, required=True, help="Path to cues.json")
    p_cmp.add_argument("--cards", type=Path, default=None, help="Optional path to cards.json")
    p_cmp.add_argument("-o", "--out", type=Path, default=None, help="Output MP4 path")
    p_cmp.add_argument("--preview", action="store_true", help="Render fast 540p preview")
    p_cmp.add_argument("--offset", type=float, default=0.0, help="Shift all cue timestamps (seconds)")
    p_cmp.add_argument("--chunk", type=float, default=0.0, help="Optional chunk length (s) for resumable rendering")
    p_cmp.add_argument("--jobs", type=int, default=2, help="Parallel chunk workers when --chunk > 0")

    p_cards = sub.add_parser("cards", help="Pre-render popup window cards to PNGs.")
    p_cards.add_argument("--cards", type=Path, required=True, help="Path to cards.json")
    p_cards.add_argument("--timeline", type=Path, default=None, help="Optional timeline.json")
    p_cards.add_argument("--cues", type=Path, default=None, help="Optional cues.json")
    p_cards.add_argument("--out-dir", type=Path, default=Path("./cards_out"), help="Output directory")
    p_cards.add_argument("--scale", type=float, default=1.0, help="Canvas scale factor")
    p_cards.add_argument("--header", type=str, default="INFO / REFERENCE", help="Default panel header")
    p_cards.add_argument("--terminal-title", type=str, default="terminal", help="Default terminal title bar")

    p_demo = sub.add_parser("demo", help="Generate synthetic assets and run the full pipeline offline.")
    p_demo.add_argument("--out-dir", type=Path, default=Path("./demo_output"), help="Output directory")
    p_demo.add_argument("--full", action="store_true", help="Render 1080p instead of 540p preview")
    p_demo.add_argument("--frame", type=Path, default=None, help="Optional path to extract a preview PNG frame")

    args = ap.parse_args(argv)
    if args.cmd == "edl":
        render_edl(args.edl, out=args.out, jobs=args.jobs, audio_only=args.audio_only, keep_parts=args.keep_parts)
    elif args.cmd == "compose":
        if args.chunk and args.chunk > 0:
            out = args.out or args.cues.parent / ("preview.mp4" if args.preview else "final.mp4")
            compose_chunked(
                args.project, args.recording, args.timeline, args.cues,
                out=out, cards_path=args.cards, preview=args.preview,
                chunk=args.chunk, jobs=args.jobs,
            )
        else:
            compose(
                args.project, args.recording, args.timeline, args.cues,
                out=args.out, cards_path=args.cards, offset=args.offset, preview=args.preview,
            )
    elif args.cmd == "cards":
        tl = read_json(args.timeline) if args.timeline else None
        cs = {c["id"]: c for c in read_json(args.cues)} if args.cues else None
        layers = build_window_layers(
            args.out_dir, read_json(args.cards), timeline=tl, cues=cs,
            s=args.scale, header=args.header, terminal_title=args.terminal_title,
            img_dir=args.cards.resolve().parent,
        )
        print(f"Rendered {len(layers)} popup window layer(s) into {args.out_dir}")
    elif args.cmd == "demo":
        res = run_demo(args.out_dir, preview=not args.full, extract_frame=args.frame)
        print(f"Demo complete: {res['final']}")
