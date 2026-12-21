"""Generate a portable, offline edit review next to a rendered video."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import quote

import numpy as np

from .common import read_json
from .edl import piece_len


def audio_scan(video, seconds):
    """Read stereo in 100 ms blocks, keeping one peak per display bucket."""
    peaks = np.zeros(min(1500, max(1, round(seconds * 10))))
    quiet = []
    start = None
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ar", "8000", "-ac", "2", "-f", "s16le", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        tick = 0
        while raw := proc.stdout.read(3200):
            samples = np.frombuffer(raw, dtype="<i2").astype(float) / 32768
            index = min(len(peaks) - 1, int(tick * len(peaks) / (10 * seconds)))
            peaks[index] = max(peaks[index], np.abs(samples).max())
            if np.mean(samples * samples) < 10 ** (-45 / 10):
                if start is None:
                    start = tick
            elif start is not None:
                if tick - start >= 100:
                    quiet.append((start / 10, tick / 10))
                start = None
            tick += 1
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)
        if start is not None and tick - start >= 100:
            quiet.append((start / 10, tick / 10))
    return peaks.round(4).tolist(), quiet


def review(video: Path, edl=None, timeline=None, cues=None, offset=0.0):
    video = video.resolve()
    probe = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)]
        )
    )
    streams = {s["codec_type"]: s for s in reversed(probe["streams"])}
    v = streams["video"]
    length = float(probe["format"]["duration"])
    rows = []

    def add(t, kind, label, flag=False):
        rows.append([round(t, 3), kind, label, flag])

    peaks = []
    if "audio" in streams:
        peaks, quiet = audio_scan(video, length)
        for a, b in quiet:
            add(a, "Audio", f"Quiet for {b - a:.1f}s · below −45 dBFS", True)
        if v.get("duration") and streams["audio"].get("duration"):
            delta = float(streams["audio"]["duration"]) - float(v["duration"])
            if abs(delta) > 0.05:
                add(0, "Sync", f"Audio minus video {delta:+.3f}s", True)
    else:
        add(0, "Audio", "No audio stream", True)
    if edl:
        data = read_json(edl)
        fps = data.get("fps", 30)
        frame = 0
        previous = None
        for p in data["pieces"]:
            n = max(1, round(piece_len(p) * fps))
            hold = "freeze" in p or "image" in p
            name = Path(p.get("src") or p["image"]).name
            add(frame / fps, "Hold" if hold else "Cut", f"{name} · {n / fps:.2f}s", hold)
            if previous and p.get("src") == previous.get("src") and "ss" in p and "to" in previous:
                gap = p["ss"] - previous["to"]
                if abs(gap) > 1 / fps:
                    add(frame / fps, "Source", f"Source jump {gap:+.2f}s · check dialogue", True)
            frame += n
            if hold:
                add(frame / fps, "Resume", "Check ambience and music continuity", True)
            previous = p
        if abs(frame / fps - length) > max(0.05, 1 / fps):
            add(0, "Sync", f"EDL minus file {frame / fps - length:+.3f}s", True)
    if timeline:
        events = read_json(timeline)
        lookup = {c["id"]: c for c in read_json(cues)} if cues else {}
        end = 0
        for event in sorted(events.get("cues", []), key=lambda e: e["at"]):
            cid = event["cue_id"]
            cue = lookup.get(cid, {})
            t = float(event["at"]) + offset
            stop = t + float(event.get("cut") or cue.get("dur") or cue.get("silent_dur") or 0)
            reasons = []
            if cues and not cue:
                reasons.append("unknown cue")
            if t < end - 0.001:
                reasons.append("overlap")
            if t < 0 or stop > length + 0.01:
                reasons.append("outside video")
            if event.get("cut"):
                reasons.append("trimmed")
            add(t, "Voice", " · ".join([cid, *reasons, str(cue.get("text", ""))]), bool(reasons))
            end = max(end, stop)
        for t in events.get("joins", []):
            add(float(t), "Join", "Listen across the transition", True)
    data = dict(
        file=quote(video.name),
        name=video.name,
        length=length,
        peaks=peaks,
        size=f"{v['width']} × {v['height']}",
        rows=sorted(rows),
    )
    html = Path(__file__).with_name("review.html").read_text(encoding="utf8")
    dest = video.with_suffix(".review.html")
    dest.write_text(html.replace("__REPORT__", json.dumps(data).replace("<", r"\u003c")), encoding="utf8")
    return dest
