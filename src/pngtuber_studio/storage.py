"""Content-addressed renders. Never remove a caller-owned directory."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from uuid import uuid4


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def key(*settings) -> str:
    return hashlib.sha256(json.dumps(settings, sort_keys=True, default=str).encode()).hexdigest()[:32]


def signature():
    return ["studio-0.2", subprocess.check_output(["ffmpeg", "-version"]).splitlines()[0].decode()]


def temporary(path: Path) -> Path:
    return path.with_name(f".{uuid4().hex}.partial{path.suffix}")


def publish(cmd, output: Path):
    """FFmpeg's last argument is the output. Only replace after a clean exit."""
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = temporary(output)
    try:
        subprocess.run([*cmd[:-1], str(stage)], check=True)
        stage.replace(output)
    finally:
        stage.unlink(missing_ok=True)


def concat_path(path: Path) -> str:
    value = path.resolve().as_posix()
    if "\n" in value or "\r" in value:
        raise ValueError("Newlines are not supported in media paths")
    return value.replace("'", "'\\''")


def valid(path: Path) -> bool:
    stamp = path.with_suffix(path.suffix + ".sha256")
    return stamp.is_file() and path.is_file() and stamp.read_text() == digest(path)


def seal(path: Path):
    stamp = path.with_suffix(path.suffix + ".sha256")
    stage = temporary(stamp)
    stage.write_text(digest(path))
    stage.replace(stamp)
