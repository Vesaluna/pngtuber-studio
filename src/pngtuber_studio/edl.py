"""Drift-free JSON Edit Decision List (EDL) renderer backed by FFmpeg.

Each piece is encoded to a uniform format (default 1920x1080, 30 fps; audio as
48 kHz stereo PCM with an exact sample count per frame), then concatenated
without re-encoding the video stream so long timelines never drift.

Rendered pieces are cached by content and render settings: editing one piece only re-renders
that piece.

Piece kinds
  {"src": "...", "ss": 1.0, "to": 5.0}     play a stretch of a video file
  {"src": "...", "freeze": 5.0, "dur": 2}  hold one frame for `dur` seconds
  {"image": "...", "dur": 3, ...}          still image with `asrc`/`ass` or `bed`

Optional fields on every piece
  "bed": {"file": "...", "ss": 0.0, "gain": 0.3, "loop": [lo, hi]}
  "alen": 1.2                              keep first `alen` seconds of source audio
  "mute": true                             silence audio
  "afi" / "afo": float                     audio fade in / out (seconds)
  "vfi" / "vfo": float                     video fade from / to black (seconds)
"""

from __future__ import annotations

import hashlib
import json
import tempfile
import math
from . import storage
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .common import has_videotoolbox, info

STEREO = "aresample=48000,aformat=channel_layouts=stereo"
SAMPLE_RATE = 48000


def _venc() -> list[str]:
    if has_videotoolbox():
        return ["-c:v", "h264_videotoolbox", "-b:v", "2500k", "-maxrate", "5M", "-bufsize", "5M"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]


def _resolve(file_path: str, base_dir: Path) -> str:
    p = Path(file_path)
    return str(p) if p.is_absolute() else str((base_dir / p).resolve())


def piece_len(piece: dict[str, Any]) -> float:
    return float(piece["dur"]) if "dur" in piece else float(piece["to"]) - float(piece["ss"])


def _bed_filter(b: dict[str, Any], length: float, inp: str, tag: str) -> str:
    """Build FFmpeg filter text for `length` seconds of looping BGM."""
    ss, g = float(b.get("ss", 0.0)), float(b.get("gain", 1.0))
    lo, hi = b.get("loop") or (None, None)
    if hi is None or lo is None or hi <= lo:
        return (
            f"[{inp}]{STEREO},atrim={ss:.4f}:{ss + length + 0.05:.4f},asetpts=N/SR/TB,volume={g:.4f}[{tag}]"
        )
    if ss >= hi:
        ss = lo + (ss - lo) % (hi - lo)
    segs: list[tuple[float, float]] = []
    need, cur = length + 0.05, ss
    while need > 1e-3:  # avoid infinite loop on 1e-14 float leftovers
        end = min(hi, cur + need)
        segs.append((cur, end))
        need -= end - cur
        cur = lo
    if len(segs) == 1:
        a, b_ = segs[0]
        return f"[{inp}]{STEREO},atrim={a:.4f}:{b_:.4f},asetpts=N/SR/TB,volume={g:.4f}[{tag}]"
    labels = [f"{tag}s{i}" for i in range(len(segs))]
    out = f"[{inp}]{STEREO},asplit={len(segs)}" + "".join(f"[{x}i]" for x in labels) + ";"
    out += "".join(
        f"[{x}i]atrim={a:.4f}:{b_:.4f},asetpts=N/SR/TB[{x}];" for x, (a, b_) in zip(labels, segs)
    )
    return out + "".join(f"[{x}]" for x in labels) + f"concat=n={len(segs)}:v=0:a=1,volume={g:.4f}[{tag}]"


def _fades(piece: dict[str, Any], length: float, fi_default: float, fo_default: float) -> str:
    fi = float(piece.get("afi", fi_default))
    fo = float(piece.get("afo", fo_default))
    parts = []
    if fi > 0:
        parts.append(f"afade=t=in:d={min(fi, length):.4f}")
    if fo > 0:
        parts.append(f"afade=t=out:st={max(0.0, length - fo):.4f}:d={min(fo, length):.4f}")
    return ("," + ",".join(parts)) if parts else ""


def piece_graph(
    piece: dict[str, Any],
    base_dir: Path,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    start_frame: int = 0,
) -> tuple[list[str], str, str, int]:
    """Return (ffmpeg_inputs, video_filter_[v], audio_filter_[a], frame_count)."""
    n = max(1, round(piece_len(piece) * fps))
    length = n / fps
    samples = round((start_frame + n) * SAMPLE_RATE / fps) - round(start_frame * SAMPLE_RATE / fps)
    vf = (
        f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,format=yuv420p"
    )
    end = f"apad,atrim=end_sample={samples}[a]"
    ins: list[str] = []

    if "image" in piece:
        ins += [
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-t",
            f"{length + 0.5:.3f}",
            "-i",
            _resolve(piece["image"], base_dir),
        ]
        v = f"[0:v]{vf},trim=end_frame={n},setpts=N/{fps}/TB"
        if piece.get("bed"):
            ins += ["-i", _resolve(piece["bed"]["file"], base_dir)]
            a = (
                _bed_filter(piece["bed"], length, "1:a", "bd")
                + f";[bd]anull{_fades(piece, length, 0.0, 0.0)},{end}"
            )
        elif piece.get("asrc"):
            ins += [
                "-ss",
                f"{float(piece.get('ass', 0.0)):.3f}",
                "-t",
                f"{length + 0.5:.3f}",
                "-i",
                _resolve(piece["asrc"], base_dir),
            ]
            a = f"[1:a]{STEREO},atrim=0:{length:.4f},asetpts=N/SR/TB{_fades(piece, length, 0.4, 0.4)},{end}"
        else:
            a = f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=end_sample={samples}[a]"
    else:
        freeze = "freeze" in piece
        ss = float(piece["freeze"] if freeze else piece["ss"])
        ins += ["-ss", f"{ss:.3f}", "-t", f"{length + 0.5:.3f}", "-i", _resolve(piece["src"], base_dir)]
        if freeze:
            v = f"[0:v]trim=end_frame=1,{vf},loop=loop={n + 1}:size=1:start=0,setpts=N/{fps}/TB,trim=end_frame={n}"
        else:
            v = f"[0:v]{vf},trim=end_frame={n},setpts=N/{fps}/TB"
        fd = 0.08 if freeze else 0.12
        alen = float(piece["alen"]) if piece.get("alen") is not None else None
        if piece.get("bed"):
            ins += ["-i", _resolve(piece["bed"]["file"], base_dir)]
            bed = _bed_filter(piece["bed"], length, "1:a", "bd")
            if alen is None or alen <= 0.05:
                a = f"{bed};[bd]anull{_fades(piece, length, fd, fd)},{end}"
            else:
                al = min(length, alen)
                x = min(0.3, al)
                a = (
                    f"[0:a]{STEREO},atrim=0:{al:.4f},asetpts=N/SR/TB,afade=t=in:d=0.08[src];{bed};"
                    f"[bd]anull{_fades(piece, length, 0.0, fd)},atrim=start={max(0.0, al - x):.4f},asetpts=N/SR/TB[bt];"
                    f"[src][bt]acrossfade=d={x:.4f}:c1=tri:c2=tri,{end}"
                )
        elif alen is not None and freeze:
            al = max(0.05, min(length, alen))
            a = (
                f"[0:a]{STEREO},atrim=0:{al:.4f},asetpts=N/SR/TB,afade=t=in:d=0.08,"
                f"afade=t=out:st={max(0.0, al - 0.35):.4f}:d=0.35,{end}"
            )
        elif piece.get("mute"):
            a = f"anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=end_sample={samples}[a]"
        else:
            a = f"[0:a]{STEREO},atrim=0:{length:.4f},asetpts=N/SR/TB{_fades(piece, length, fd, fd)},{end}"

    if piece.get("vfi"):
        v += f",fade=t=in:st=0:d={float(piece['vfi']):.3f}"
    if piece.get("vfo"):
        v += f",fade=t=out:st={max(0.0, length - float(piece['vfo'])):.3f}:d={float(piece['vfo']):.3f}"
    return ins, v + "[v]", a, n


def part_names(cache_dir: Path, pieces: list[dict[str, Any]]) -> list[Path]:
    return [
        cache_dir / f"p{k:03d}_{hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()[:10]}"
        for k, p in enumerate(pieces)
    ]


def render_edl(
    edl_path: Path,
    out: Path | None = None,
    jobs: int = 3,
    audio_only: bool = False,
    first: int = 0,
    last: int | None = None,
    keep_parts: bool = False,
    cache_dir: Path | None = None,
) -> Path:
    """Render pieces [first, last] of an EDL JSON file into a single MP4 (or WAV if audio_only)."""
    edl_path = Path(edl_path).resolve()
    base_dir = edl_path.parent
    edl = json.loads(edl_path.read_text(encoding="utf-8"))
    pieces: list[dict[str, Any]] = edl["pieces"]
    width = int(edl.get("width", 1920))
    height = int(edl.get("height", 1080))
    fps = int(edl.get("fps", 30))
    last = len(pieces) - 1 if last is None else last
    idx = list(range(first, last + 1))

    if not 0 <= first <= last < len(pieces):
        raise ValueError("Invalid or empty EDL range")
    if min(width, height, fps, jobs) <= 0 or width % 2 or height % 2:
        raise ValueError("Use positive fps/jobs and positive even dimensions")
    root = Path(cache_dir or base_dir / ".edl_parts").resolve()
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        tmp = Path(folder)
        venc = _venc()
        settings = [storage.signature(), width, height, fps, venc, audio_only]
        hashes, parts, starts = {}, {}, {}
        cursor = 0
        for k in idx:
            piece = pieces[k]
            length = piece_len(piece)
            if not math.isfinite(length) or length <= 0:
                raise ValueError(f"Piece {k}: duration must be positive")
            refs = [piece.get(x) for x in ("src", "image", "asrc")]
            refs.append((piece.get("bed") or {}).get("file"))
            assets = []
            for ref in filter(None, refs):
                path = (base_dir / ref).resolve()
                if path not in hashes:
                    hashes[path] = storage.digest(path)
                assets.append(hashes[path])
            starts[k] = cursor
            n = max(1, round(length * fps))
            samples = round((cursor + n) * SAMPLE_RATE / fps) - round(cursor * SAMPLE_RATE / fps)
            cursor += n
            token = storage.key(settings, piece, assets, samples)
            parts[k] = (root if keep_parts else tmp) / f"piece_{token}"

        destination = Path(
            out or (base_dir / "spliced_audio.wav" if audio_only else edl.get("out") or "spliced.mp4")
        )
        if not audio_only and not destination.is_absolute():
            destination = base_dir / destination
        if destination.resolve() in hashes or destination.resolve() == edl_path:
            raise ValueError("Output would overwrite an EDL input")

        def render_one(k: int) -> None:
            p, base = pieces[k], parts[k]
            vts, wav = base.with_suffix(".ts"), base.with_suffix(".wav")
            if keep_parts and storage.valid(wav) and (audio_only or storage.valid(vts)):
                info(f"Reusing piece {k + 1}")
                return
            ins, v, a, _ = piece_graph(
                p, base_dir, width=width, height=height, fps=fps, start_frame=starts[k]
            )
            cmd = ["ffmpeg", "-y", "-v", "error", *ins]
            if audio_only:
                cmd += [
                    "-filter_complex",
                    a,
                    "-map",
                    "[a]",
                    "-c:a",
                    "pcm_s16le",
                    "-f",
                    "wav",
                    str(tmp / wav.name) + ".partial",
                ]
            else:
                cmd += [
                    "-filter_complex",
                    f"{v};{a}",
                    "-map",
                    "[v]",
                    "-an",
                    *venc,
                    "-f",
                    "mpegts",
                    str(tmp / vts.name) + ".partial",
                    "-map",
                    "[a]",
                    "-vn",
                    "-c:a",
                    "pcm_s16le",
                    "-f",
                    "wav",
                    str(tmp / wav.name) + ".partial",
                ]
            what = (
                "image"
                if "image" in p
                else f"freeze {p['dur']}s"
                if "freeze" in p
                else f"{p['ss']:.1f}-{p['to']:.1f}s"
            )
            info(f"[{k + 1}/{len(pieces)}] {Path(p.get('src', p.get('image', ''))).name} ({what})")
            subprocess.run(cmd, check=True)
            Path(str(tmp / wav.name) + ".partial").replace(wav)
            if not audio_only:
                Path(str(tmp / vts.name) + ".partial").replace(vts)

            if keep_parts:
                storage.seal(wav)
                if not audio_only:
                    storage.seal(vts)

        with ThreadPoolExecutor(max(1, jobs)) as ex:
            unique = {parts[k]: k for k in idx}
            list(ex.map(render_one, sorted(unique.values(), key=lambda k: -piece_len(pieces[k]))))

        la = tmp / f"audio_{first}_{last}.ffconcat"
        la.write_text(
            "ffconcat version 1.0\n"
            + "".join(f"file '{storage.concat_path(parts[k].with_suffix('.wav'))}'\n" for k in idx),
            encoding="utf-8",
        )
        info("Concatenating pieces...")
        if audio_only:
            out_path = destination
            out_path.parent.mkdir(parents=True, exist_ok=True)
            storage.publish(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(la),
                    "-c:a",
                    "pcm_s16le",
                    str(out_path),
                ],
                out_path,
            )
        else:
            out_path = destination
            out_path.parent.mkdir(parents=True, exist_ok=True)
            lv = tmp / f"video_{first}_{last}.ffconcat"
            lv.write_text(
                "ffconcat version 1.0\n"
                + "".join(f"file '{storage.concat_path(parts[k].with_suffix('.ts'))}'\n" for k in idx),
                encoding="utf-8",
            )
            storage.publish(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(lv),
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(la),
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(out_path),
                ],
                out_path,
            )
    info(f"Done -> {out_path}")
    return out_path
