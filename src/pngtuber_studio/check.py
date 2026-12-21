"""Non-rendering project checks, with all diagnostics collected in one pass."""

from pathlib import Path
import math

from .common import read_json, media_duration
from .config import load_project


def inspect_project(project, recording, timeline, cues, cards=None, offset=0):
    config = load_project(project)
    errors, warnings = [], []

    def require(path):
        if not path.is_file():
            errors.append(f"Missing file: {path}")

    require(Path(recording))
    length = media_duration(recording) if Path(recording).is_file() else 0
    sprites = config["sprites"]
    if not sprites["emotions"]:
        errors.append("Define at least one sprite emotion")
    for name, entry in sprites["emotions"].items():
        if not entry.get("sprite"):
            errors.append(f"{name}: missing closed mouth sprite")
        for field in ("sprite", "sprite_half", "sprite_talk"):
            if entry.get(field):
                require(sprites["dir_path"] / entry[field])
    by_id = {}
    for c in read_json(cues):
        cid = c["id"]
        if cid in by_id:
            errors.append(f"Duplicate cue: {cid}")
        by_id[cid] = c
        if c.get("audio"):
            require(Path(cues).resolve().parent / c["audio"])
        if c.get("emotion") and c["emotion"] not in sprites["emotions"]:
            warnings.append(f"{cid}: unknown emotion, using idle")
    end = 0
    events = read_json(timeline).get("cues", [])
    ids = set()
    for e in sorted(events, key=lambda x: float(x["at"])):
        cid = e["cue_id"]
        ids.update((cid, cid.split("/")[-1]))
        if cid not in by_id:
            errors.append(f"Unknown cue: {cid}")
            continue
        c = by_id[cid]
        start = float(e["at"]) + offset
        duration = float(e.get("cut", c.get("dur") or c.get("silent_dur") or 0))
        if not math.isfinite(start + duration) or duration <= 0:
            errors.append(f"{cid}: invalid timing")
        if start < end - 0.001:
            warnings.append(f"{cid}: overlaps prior cue or begins before zero")
        end = max(end, start + duration)
        if start + duration > length + 0.01:
            warnings.append(f"{cid}: extends beyond recording")
    if cards:
        for card in read_json(cards):
            for field in ("from", "to"):
                if field in card and card[field] not in ids:
                    errors.append(f"Unknown card anchor: {card[field]}")
            for field in ("img", "image"):
                if card.get(field):
                    require(Path(cards).resolve().parent / card[field])
    return dict(seconds=length, cues=len(events), errors=errors, warnings=warnings)
