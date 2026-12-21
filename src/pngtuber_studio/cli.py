"""Command-line interface for pngtuber-studio."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from . import __version__
from .check import inspect_project
from .review import review
from pathlib import Path

from .common import read_json
from .compose import compose, compose_chunked
from .demo import run_demo
from .edl import render_edl
from .windows import build_window_layers


def run(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="pngtuber-studio",
        description="Offline declarative PNGTuber / commentary video compositor & drift-free EDL renderer.",
    )
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_edl = sub.add_parser("edl", help="Render a JSON EDL into a drift-free MP4 or WAV.")
    p_edl.add_argument("--edl", type=Path, required=True, help="Path to edl.json")
    p_edl.add_argument("-o", "--out", type=Path, default=None, help="Output file path")
    p_edl.add_argument("--jobs", type=int, default=3, help="Parallel piece render workers")
    p_edl.add_argument("--audio-only", action="store_true", help="Render concatenated WAV only")
    p_edl.add_argument("--keep-parts", action="store_true", help="Keep incremental piece cache")

    p_cmp = sub.add_parser(
        "compose", help="Composite base video + PNG avatar + voice + subtitles + popup windows."
    )
    p_check = sub.add_parser("check", help="Validate a project and report timing conflicts as JSON.")
    for parser in (p_cmp, p_check):
        parser.add_argument("--folder", type=Path, help="Use standard filenames in a project folder")
        for name in ("project", "recording", "timeline", "cues", "cards"):
            parser.add_argument("--" + name, type=Path)
        parser.add_argument("--offset", type=float, default=0.0, help="Shift voice cues in seconds")
    p_review = sub.add_parser("review", help="Build an offline HTML timeline next to a video.")
    p_review.add_argument("video", type=Path)
    for name in ("edl", "timeline", "cues"):
        p_review.add_argument("--" + name, type=Path)
    p_review.add_argument("--offset", type=float, default=0.0)
    p_cmp.add_argument("--start", type=float, default=0.0)
    p_cmp.add_argument("--duration", type=float)
    p_cmp.add_argument("-o", "--out", type=Path, default=None, help="Output MP4 path")
    p_cmp.add_argument("--preview", action="store_true", help="Render fast 540p preview")
    p_cmp.add_argument(
        "--chunk", type=float, default=0.0, help="Optional chunk length (s) for resumable rendering"
    )
    p_cmp.add_argument("--jobs", type=int, default=2, help="Parallel chunk workers when --chunk > 0")

    p_cards = sub.add_parser("cards", help="Pre-render popup window cards to PNGs.")
    p_cards.add_argument("--cards", type=Path, required=True, help="Path to cards.json")
    p_cards.add_argument("--timeline", type=Path, default=None, help="Optional timeline.json")
    p_cards.add_argument("--cues", type=Path, default=None, help="Optional cues.json")
    p_cards.add_argument("--out-dir", type=Path, default=Path("./cards_out"), help="Output directory")
    p_cards.add_argument("--scale", type=float, default=1.0, help="Canvas scale factor")
    p_cards.add_argument("--header", type=str, default="INFO / REFERENCE", help="Default panel header")
    p_cards.add_argument(
        "--terminal-title", type=str, default="terminal", help="Default terminal title bar"
    )

    p_demo = sub.add_parser("demo", help="Generate synthetic assets and run the full pipeline offline.")
    p_demo.add_argument("--out-dir", type=Path, default=Path("./demo_output"), help="Output directory")
    p_demo.add_argument("--full", action="store_true", help="Render 1080p instead of 540p preview")
    p_demo.add_argument(
        "--frame", type=Path, default=None, help="Optional path to extract a preview PNG frame"
    )

    args = ap.parse_args(argv)
    if args.cmd == "review":
        print(review(args.video, args.edl, args.timeline, args.cues, args.offset))
        return
    if args.cmd in ("compose", "check"):
        for field, filename in dict(
            project="project.toml",
            recording="spliced.mp4",
            timeline="timeline.json",
            cues="cues.json",
            cards="cards.json",
        ).items():
            if getattr(args, field) is None and args.folder:
                path = args.folder / filename
                if field != "cards" or path.is_file():
                    setattr(args, field, path)
            if field != "cards" and not getattr(args, field):
                ap.error("Supply --folder or --" + field)
        result = inspect_project(
            args.project, args.recording, args.timeline, args.cues, args.cards, args.offset
        )
        if args.cmd == "check":
            print(json.dumps(result, indent=2, ensure_ascii=False))
            if result["errors"]:
                raise SystemExit(1)
            return
        if result["errors"]:
            ap.error("\n".join(result["errors"]))
        for warning in result["warnings"]:
            print("[!] " + warning)
        if (
            not math.isfinite(args.chunk + args.start + (args.duration or 0) + args.offset)
            or min(args.chunk, args.start) < 0
            or (args.duration is not None and args.duration <= 0)
        ):
            ap.error("Invalid time range")
        if (args.start or args.duration) and not args.out:
            args.out = args.cues.parent / "range.mp4"
        if args.chunk and (args.start or args.duration):
            ap.error("Use --chunk or a preview range separately")
    if args.cmd == "edl":
        render_edl(
            args.edl, out=args.out, jobs=args.jobs, audio_only=args.audio_only, keep_parts=args.keep_parts
        )
    elif args.cmd == "compose":
        if args.chunk and args.chunk > 0:
            out = args.out or args.cues.parent / ("preview.mp4" if args.preview else "final.mp4")
            compose_chunked(
                args.project,
                args.recording,
                args.timeline,
                args.cues,
                out=out,
                cards_path=args.cards,
                preview=args.preview,
                chunk=args.chunk,
                jobs=args.jobs,
                offset=args.offset,
            )
        else:
            compose(
                args.project,
                args.recording,
                args.timeline,
                args.cues,
                out=args.out,
                cards_path=args.cards,
                offset=args.offset,
                preview=args.preview,
                t_start=args.start,
                t_dur=args.duration,
            )
    elif args.cmd == "cards":
        tl = read_json(args.timeline) if args.timeline else None
        cs = {c["id"]: c for c in read_json(args.cues)} if args.cues else None
        layers = build_window_layers(
            args.out_dir,
            read_json(args.cards),
            timeline=tl,
            cues=cs,
            s=args.scale,
            header=args.header,
            terminal_title=args.terminal_title,
            img_dir=args.cards.resolve().parent,
        )
        print(f"Rendered {len(layers)} popup window layer(s) into {args.out_dir}")
    elif args.cmd == "demo":
        res = run_demo(args.out_dir, preview=not args.full, extract_frame=args.frame)
        print(f"Demo complete: {res['final']}")


def main(argv: list[str] | None = None) -> None:
    try:
        run(argv)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"[x] {error}") from error
