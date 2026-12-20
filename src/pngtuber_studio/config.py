"""Project configuration loader (TOML) with clean defaults."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .common import load_toml

DEFAULT_PROJECT: dict[str, Any] = {
    "name": "Studio Project",
    "speaker_name": "HOST",
    "spoken_language": "en",
    "subtitle_languages": ["en"],
    "live_badge": "LIVE",
    "badge_text": "HOST",
    "status_text": "STUDIO  ·  HOST  ·  ONLINE",
    "card_header": "INFO / REFERENCE",
    "terminal_title": "terminal",
}

DEFAULT_COMPOSE: dict[str, Any] = {
    "layout": "vtuber",           # "vtuber" | "side" | "overlay"
    "canvas": [1920, 1080],
    "game_width_ratio": 0.78,
    "background_color": "0x14161d",
    "anchor": "bottom-right",     # overlay mode: "bottom-right" | "bottom-left"
    "height_ratio": 0.62,
    "margin": 24,
    "vt_crop": None,              # optional [x, y, w, h] crop in sprite pixels
    "linger": 1.2,
    "subtitles": True,
    "font": "PingFang SC",
    "secondary_font": "Hiragino Sans",
    "font_size": 46,
    "vt_font_size": 58,
    "show_secondary": False,
    "voice_bars": True,
    "duck": "envelope",           # "envelope" | "sidechain" | "none"
    "duck_db": 10.0,
    "duck_attack": 0.15,
    "duck_release": 0.6,
    "voice_gain_db": 0.0,
    "game_gain_db": 0.0,
    "join_fade": 0.8,
    "talk_bgm_db": 8.0,
    "crf": 18,
    "final_codec": "x264",        # "x264" | "vt"
}

DEFAULT_SPRITES: dict[str, Any] = {
    "dir": "sprites",
    "idle_emotion": "neutral",
    "emotions": {},
}


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_project(toml_path: Path) -> dict[str, Any]:
    """Load a project.toml file and return normalized config with resolved `base_dir`."""
    toml_path = Path(toml_path).resolve()
    raw = load_toml(toml_path)
    base_dir = toml_path.parent
    cfg = {
        "base_dir": base_dir,
        "project": _merge(DEFAULT_PROJECT, raw.get("project", {})),
        "sprites": _merge(DEFAULT_SPRITES, raw.get("sprites", {})),
        "compose": _merge(DEFAULT_COMPOSE, raw.get("compose", {})),
    }
    sprites_dir = Path(cfg["sprites"]["dir"])
    if not sprites_dir.is_absolute():
        sprites_dir = (base_dir / sprites_dir).resolve()
    cfg["sprites"]["dir_path"] = sprites_dir
    return cfg
