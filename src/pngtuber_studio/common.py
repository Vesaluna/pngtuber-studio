"""Shared helpers: FFmpeg discovery, JSON/TOML I/O, media probing, logging."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib  # type: ignore
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib  # type: ignore

# Prefer Homebrew's keg-only ffmpeg-full when installed (includes libass for subtitle burning).
for _d in ("/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin"):
    if os.path.isdir(_d) and _d not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")
        break


def load_toml(path: Path) -> dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def need(tool: str) -> str:
    p = shutil.which(tool)
    if not p:
        sys.exit(f"[x] Missing required tool '{tool}'. Please install it (e.g. brew install {tool} / apt install {tool}).")
    return p


_FILTERS: set[str] | None = None


def ffmpeg_has_filter(name: str) -> bool:
    global _FILTERS
    if _FILTERS is None:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        _FILTERS = {ln.split()[1] for ln in out.splitlines() if len(ln.split()) > 2 and ln.startswith(" ")}
    return name in _FILTERS


_VT: bool | None = None


def has_videotoolbox() -> bool:
    """Return True when macOS VideoToolbox H.264 encoder is usable."""
    global _VT
    if _VT is None:
        if sys.platform != "darwin":
            _VT = False
        else:
            enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
            if "h264_videotoolbox" not in enc:
                _VT = False
            else:
                probe = subprocess.run(
                    [
                        "ffmpeg", "-v", "error", "-f", "lavfi",
                        "-i", "color=c=black:s=64x64:r=1:d=1",
                        "-frames:v", "1", "-c:v", "h264_videotoolbox", "-f", "null", "-",
                    ],
                    capture_output=True,
                )
                _VT = probe.returncode == 0
    return _VT


def media_duration(path: Path) -> float:
    need("ffprobe")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out) if out and out != "N/A" else 0.0


def probe_wh(path: Path) -> tuple[int, int]:
    need("ffprobe")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    w, h = re.findall(r"\d+", out)[:2]  # MPEG-TS may append a program line
    return int(w), int(h)


def has_audio(path: Path) -> bool:
    need("ffprobe")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a",
         "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    ).stdout.strip()
    return bool(out)


def ass_time(t: float) -> str:
    h, r = divmod(max(0.0, t), 3600.0)
    m, s = divmod(r, 60.0)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def info(msg: str) -> None:
    print(f"[·] {msg}", flush=True)


def warn(msg: str) -> None:
    print(f"[!] {msg}", flush=True)
