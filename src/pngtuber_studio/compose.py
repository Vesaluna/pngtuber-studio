"""Offline PNGTuber / commentary video compositor.

Combines a base video recording, PNG avatar sprites (with 2- or 3-state
RMS-driven mouth flaps), voice cues (block-streamed 48 kHz stereo premix),
optional smooth audio ducking, ASS subtitles, and optional cascading popup
windows into a final MP4.
"""
from __future__ import annotations

import array
import math
from . import storage
import subprocess
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from .common import (
    ass_time,
    ffmpeg_has_filter,
    has_audio,
    has_videotoolbox,
    info,
    media_duration,
    need,
    probe_wh,
    read_json,
    warn,
)
from .config import load_project


def audio_envelope(wav: Path, hop: float = 0.1) -> list[float]:
    """Compute normalized RMS amplitude per `hop` seconds (0..1) for mouth flaps."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True, check=True,
    ).stdout
    a = array.array("h", raw)
    n = max(1, int(8000 * hop))
    out = []
    for i in range(0, len(a), n):
        chunk = a[i: i + n]
        out.append((sum(x * x for x in chunk) / max(1, len(chunk))) ** 0.5)
    peak = max(out) if out else 1.0
    return [x / peak if peak else 0.0 for x in out]


def sprite_timeline(
    work_dir: Path,
    sprites_dir: Path,
    emotion_cfg: dict[str, Any],
    timeline: dict[str, Any],
    cues: dict[str, Any],
    total: float,
    linger: float,
    hop: float = 0.1,
) -> list[tuple[str, float]]:
    """Return run-length-encoded [(sprite_file, duration)] covering [0, total]."""
    emos = emotion_cfg.get("emotions", {})
    idle_key = emotion_cfg.get("idle_emotion", "neutral")
    if idle_key not in emos and emos:
        idle_key = next(iter(emos))
    idle = emos[idle_key]["sprite"]
    slots = [idle] * (int(total / hop) + 1)
    for ev in sorted(timeline.get("cues", []), key=lambda c: c["at"]):
        c = cues.get(ev["cue_id"])
        if not c:
            continue
        e = emos.get(c.get("emotion", idle_key)) or emos[idle_key]
        dur = float(c.get("dur") or 1.2)
        start, end = float(ev["at"]), float(ev["at"]) + dur + linger
        if end <= 0 or start >= total:
            continue
        env: list[float] = []
        talk = e.get("sprite_talk")
        half = e.get("sprite_half") if e.get("sprite_half") and (sprites_dir / e["sprite_half"]).exists() else None
        if talk and c.get("audio") and (sprites_dir / talk).exists():
            ap = Path(c["audio"]) if Path(c["audio"]).is_absolute() else work_dir / c["audio"]
            if ap.exists():
                env = audio_envelope(ap, hop=hop)
        s0 = max(0, int(start / hop))
        s1 = min(len(slots), int(end / hop) + 1)
        for k in range(s0, s1):
            rel = k - int(start / hop)
            v = env[rel] if 0 <= rel < len(env) else 0.0
            if half:
                if v > 0.55:
                    slots[k] = talk if rel % 3 else half
                elif v > 0.22:
                    slots[k] = half if rel % 2 == 0 else (talk if v > 0.4 else e["sprite"])
                else:
                    slots[k] = e["sprite"]
            elif talk and (sprites_dir / talk).exists():
                mouth_open = v > 0.28 and (rel % 2 == 0 or v > 0.6)
                slots[k] = talk if mouth_open else e["sprite"]
            else:
                slots[k] = e["sprite"]
    runs: list[tuple[str, float]] = []
    for s in slots:
        if runs and runs[-1][0] == s:
            runs[-1] = (s, runs[-1][1] + hop)
        else:
            runs.append((s, hop))
    return runs


def cut_cues(timeline: dict[str, Any], cues: dict[str, Any]) -> dict[str, Any]:
    """Create trimmed cue copies for interrupted lines without mutating the original timeline."""
    evs = []
    for ev in timeline.get("cues", []):
        ev = dict(ev)
        c0 = cues.get(ev["cue_id"])
        if ev.get("cut") and c0 and float(c0.get("dur") or 0.0) > float(ev["cut"]):
            cid = f"{ev['cue_id']}#cut"
            if cid in cues:
                cid += str(len(evs))
            cues[cid] = {**c0, "dur": float(ev["cut"]), "cut": True}
            ev["cue_id"] = cid
        evs.append(ev)
    return {**timeline, "cues": evs}


def premix_voice(
    work_dir: Path,
    audio_cues: list[tuple[dict[str, Any], dict[str, Any]]],
    total: float,
    out: Path,
    block: float = 300.0,
) -> Path:
    """Place every cue's audio at its timestamp in one 48 kHz stereo WAV, streaming block by block."""
    sr = 48000
    n_total = int((total + 5.0) * sr)
    nb = max(1, int(block * sr))
    cache: dict[str, np.ndarray] = {}

    def clip_key(c: dict[str, Any]) -> str:
        return c["audio"] + (f"#{float(c['dur']):.3f}" if c.get("cut") else "")

    def load_clip(c: dict[str, Any]) -> np.ndarray:
        key = clip_key(c)
        if key not in cache:
            ap = Path(c["audio"]) if Path(c["audio"]).is_absolute() else work_dir / c["audio"]
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(ap), "-ac", "2", "-ar", str(sr), "-f", "s16le", "-"],
                capture_output=True, check=True,
            ).stdout
            a = np.frombuffer(raw, dtype=np.int16).reshape(-1, 2).astype(np.float32)
            if c.get("cut"):
                a = a[: int(float(c["dur"]) * sr)].copy()
                f = min(len(a), int(0.06 * sr))
                if f:
                    a[-f:] *= np.linspace(1.0, 0.0, f)[:, None]
            cache[key] = a
        return cache[key]

    placed = sorted(((int(float(ev["at"]) * sr), c) for ev, c in audio_cues), key=lambda x: x[0])
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        for b0 in range(0, n_total, nb):
            b1 = min(n_total, b0 + nb)
            buf = np.zeros((b1 - b0, 2), dtype=np.float32)
            for s, c in placed:
                if s >= b1:
                    break
                if s + (float(c.get("dur") or 0.0) + 2.0) * sr <= b0:
                    continue
                a = load_clip(c)
                if s + len(a) <= b0:
                    continue
                lo, hi = max(s, b0), min(b1, s + len(a))
                buf[lo - b0: hi - b0] += a[lo - s: hi - s]
            for k in [k for k in cache if all(s + len(cache[k]) <= b1 for s, c in placed if clip_key(c) == k)]:
                del cache[k]
            np.clip(buf, -32768, 32767, out=buf)
            w.writeframes(buf.astype(np.int16).tobytes())
    return out


def mix_ducked(
    rec: Path,
    t_start: float,
    total: float,
    voice_wav: Path,
    spans: list[tuple[float, float]],
    out: Path,
    duck_db: float = 10.0,
    attack: float = 0.15,
    release: float = 0.6,
) -> Path:
    """Mix base audio (attenuated smoothly by `duck_db` during `spans`) with `voice_wav`."""
    sr = 48000
    seek = ["-ss", f"{t_start:.3f}"] if t_start else []
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", *seek, "-t", f"{total:.3f}", "-i", str(rec), "-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True,
    ).stdout
    game = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).copy() if raw else np.zeros((int(total * sr), 2), np.float32)
    n = len(game)
    fr = 100
    nf = n // (sr // fr) + 2
    target = np.ones(nf, dtype=np.float32)
    g = 10 ** (-abs(duck_db) / 20)
    for a, b in spans:
        target[max(0, int((a - attack) * fr)): max(0, int((b + 0.05) * fr))] = g
    env = np.empty_like(target)
    cur = 1.0
    ka, kr = 1.0 / max(1, attack * fr), 1.0 / max(1, release * fr)
    for i, tv in enumerate(target):
        cur = max(tv, cur - ka * (1 - g)) if tv < cur else min(tv, cur + kr * (1 - g))
        env[i] = cur
    gain = np.interp(np.arange(n) / sr * fr, np.arange(nf), env).astype(np.float32)
    mix = game * gain[:, None]
    with wave.open(str(voice_wav), "rb") as w:
        v = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
    m = min(n, len(v))
    mix[:m] += v[:m]
    np.clip(mix, -1.0, 1.0, out=mix)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((mix * 32767).astype(np.int16).tobytes())
    return out


def game_chain(
    cfg: dict[str, Any],
    joins: list[float],
    spans: list[tuple[float, float]],
    audio_cues: list[tuple[dict[str, Any], dict[str, Any]]],
    total: float,
) -> str:
    fd = float(cfg.get("join_fade", 0.8))
    game = "aresample=48000"
    fac = [f"clip(abs(t-{j:.3f})/{fd},0,1)" for j in joins if -fd < j < total + fd]
    tg = 10 ** (-abs(float(cfg.get("talk_bgm_db", 8.0))) / 20)
    fac += [f"if(between(t,{a:.3f},{b:.3f}),{tg:.3f},1)" for a, b in spans if b > 0 and a < total]
    if fac:
        game += ",volume='" + "*".join(fac) + "':eval=frame"
    if cfg.get("duck_db"):
        g = 10 ** (-abs(float(cfg["duck_db"])) / 20)
        conds = "+".join(
            f"between(t,{float(ev['at']):.2f},{float(ev['at']) + float(c.get('dur') or 0.0):.2f})"
            for ev, c in audio_cues
        )
        if conds:
            game += f",volume='if({conds},{g:.3f},1)':eval=frame"
    if cfg.get("game_gain_db"):
        game += f",volume={float(cfg['game_gain_db']):.1f}dB"
    return game


def write_ass(
    path: Path,
    timeline: dict[str, Any],
    cues: dict[str, Any],
    width: int,
    height: int,
    cfg: dict[str, Any],
    spoken: str,
    subs: list[str],
    align: int = 8,
    ml: int = 40,
    mr: int = 40,
    mv: int = 40,
) -> None:
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Speaker,{cfg['font']},{cfg['font_size']},&H00FFFFFF,&H000000FF,&H00502A2A,&H96000000,1,0,0,0,100,100,0,0,1,3,1,{align},{ml},{mr},{mv},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for ev in sorted(timeline.get("cues", []), key=lambda c: c["at"]):
        c = cues.get(ev["cue_id"])
        if not c or not c.get("text"):
            continue
        parts = []
        for lang in subs:
            t = c["text"] if lang == spoken else c.get(lang)
            if not t:
                continue
            small = len(subs) > 1 and lang == spoken
            parts.append(("{\\fs%d}" % int(cfg["font_size"] * 0.72) + t + "{\\r}") if small else t)
        if not parts:
            continue
        t_end = float(ev["at"]) + float(c.get("dur") or 2.0) + 0.3
        if t_end <= 0:
            continue
        lines.append(f"Dialogue: 0,{ass_time(max(0.0, float(ev['at'])))},{ass_time(t_end)},Speaker,,0,0,0,," + "\\N".join(parts))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compose(
    project_path: Path,
    recording: Path,
    timeline_path: Path,
    cues_path: Path,
    out: Path | None = None,
    cards_path: Path | None = None,
    offset: float = 0.0,
    preview: bool = False,
    t_start: float = 0.0,
    t_dur: float | None = None,
    log_override: dict[str, Any] | None = None,
    keep_temp: bool = False,
    pcm: bool = False,
) -> Path:
    """Compose recording + PNG avatar + voice cues + subtitles + popup windows."""
    need("ffmpeg")
    proj_cfg = load_project(Path(project_path))
    proj = proj_cfg["project"]
    cfg = dict(proj_cfg["compose"])
    sprites_cfg = proj_cfg["sprites"]
    sprites_dir: Path = sprites_cfg["dir_path"]

    rec = Path(recording).resolve()
    if not rec.exists():
        raise SystemExit(f"[x] Recording not found: {rec}")
    work_dir = Path(cues_path).resolve().parent
    timeline = log_override if log_override is not None else read_json(Path(timeline_path))
    cues = {c["id"]: c for c in read_json(Path(cues_path))}
    timeline = cut_cues(timeline, cues)
    if offset:
        timeline = {**timeline, "cues": [{**c, "at": round(float(c["at"]) + offset, 3)} for c in timeline.get("cues", [])]}
    card_timeline = timeline
    if t_start or t_dur:
        timeline = {**timeline, "cues": [{**c, "at": round(float(c["at"]) - t_start, 3)} for c in timeline.get("cues", [])]}

    fd = float(cfg.get("join_fade", 0.8))
    joins = [float(j) - t_start for j in timeline.get("joins", [])]
    spans = [(float(a) - t_start, float(b) - t_start) for a, b in timeline.get("talk_spans", [])]
    w_src, h_src = probe_wh(rec)
    total = media_duration(rec) - t_start
    if t_dur:
        total = min(total, t_dur)

    if total <= 0 or t_start < 0:
        raise ValueError("Selected interval is outside the recording")
    layout = cfg.get("layout", "vtuber")
    if preview and layout in ("side", "vtuber"):
        cfg["canvas"] = [960, 540]
        cfg["font_size"] = max(12, int(cfg["font_size"] * 0.5))
        cfg["margin"] = max(4, int(cfg["margin"] * 0.5))

    out_path = Path(out or work_dir / ("preview.mp4" if preview else "final.mp4")).resolve()
    if out_path in {Path(p).resolve() for p in (project_path, recording, cues_path, timeline_path, cards_path) if p}:
        raise ValueError("Output would overwrite a project input")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cache_dir = out_path.parent / ".studio_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    runs = sprite_timeline(work_dir, sprites_dir, sprites_cfg, timeline, cues, total, float(cfg["linger"]))
    missing = {s for s, _ in runs if not (sprites_dir / s).exists()}
    if missing:
        raise SystemExit(f"[x] Missing sprite files in {sprites_dir}: {sorted(missing)}")

    lst = storage.temporary(out_path.with_suffix(".ffconcat"))
    with open(lst, "w", encoding="utf-8") as f:
        f.write("ffconcat version 1.0\n")
        for s, dur in runs:
            while dur > 2.05:  # split long holds for macOS encoder stability
                f.write(f"file '{storage.concat_path(sprites_dir / s)}'\nduration 2.000\n")
                dur -= 2.0
            f.write(f"file '{storage.concat_path(sprites_dir / s)}'\nduration {dur:.3f}\n")
        f.write(f"file '{storage.concat_path(sprites_dir / runs[-1][0])}'\n")

    m = int(cfg["margin"])
    vt = layout == "vtuber"
    side = layout == "side"
    if vt:
        from .ui import GAME_RECT, make_ui, panel_inner, scale_rect
        cw, ch = (960, 540) if preview else tuple(cfg.get("canvas", [1920, 1080]))
        sc = cw / 1920
        gx0, gy0, gx1, gy1 = scale_rect(GAME_RECT, sc)
        gw, gh = (gx1 - gx0) // 2 * 2, (gy1 - gy0) // 2 * 2
        ix0, iy0, ix1, iy1 = panel_inner(sc)
        iw, ih = (ix1 - ix0) // 2 * 2, (iy1 - iy0) // 2 * 2
        x, y = str(ix0), str(iy0)
        ui_bg, ui_fr, ui_pn = make_ui(
            cache_dir, width=cw, height=ch,
            live_badge=proj["live_badge"], badge_text=proj["badge_text"], status_text=proj["status_text"],
        )
    elif side:
        cw, ch = cfg.get("canvas", [1920, 1080])
        gw = int(cw * float(cfg.get("game_width_ratio", 0.78))) // 2 * 2
        gh = max(2, int(gw * h_src / max(1, w_src)) // 2 * 2)
        sh = int(ch * float(cfg["height_ratio"])) // 2 * 2
        x, y = f"{gw}+({cw - gw}-w)/2", "H-h"
        bg = cfg.get("background_color", "0x14161d")
    else:
        cw, ch = w_src, h_src
        sh = int(h_src * float(cfg["height_ratio"])) // 2 * 2
        x = f"W-w-{m}" if cfg.get("anchor", "bottom-right") == "bottom-right" else f"{m}"
        y = "H-h"

    audio_cues = [
        (ev, cues[ev["cue_id"]])
        for ev in sorted(timeline.get("cues", []), key=lambda c: c["at"])
        if ev["cue_id"] in cues and cues[ev["cue_id"]].get("audio")
    ]
    seek = (["-ss", f"{t_start:.3f}"] if t_start else []) + (["-t", f"{total:.3f}"] if t_dur else [])
    inputs: list[str] = [*seek, "-i", str(rec), "-f", "concat", "-safe", "0", "-i", str(lst)]
    voice: Path | None = None
    if audio_cues:
        voice = premix_voice(work_dir, audio_cues, total, out_path.with_suffix(".voice.wav"))
        inputs += ["-i", str(voice)]

    n_bg = 2 + (1 if voice else 0)
    if vt:
        inputs += [
            "-loop", "1", "-framerate", "1", "-t", f"{total + 1:.3f}", "-i", str(ui_bg),
            "-loop", "1", "-framerate", "1", "-t", f"{total + 1:.3f}", "-i", str(ui_fr),
            "-loop", "1", "-framerate", "1", "-t", f"{total + 1:.3f}", "-i", str(ui_pn),
        ]

    win_layers: list[dict[str, Any]] = []
    if vt and cards_path and Path(cards_path).exists():
        from .windows import build_window_layers
        cards_dir = Path(cards_path).resolve().parent
        cand = build_window_layers(
            cache_dir, read_json(Path(cards_path)), card_timeline, cues, s=cw / 1920, t_shift=t_start,
            header=proj["card_header"], terminal_title=proj["terminal_title"],
            img_dir=cards_dir,
        )
        for L in cand:
            if L["b"] > 0 and L["a"] < total:
                win_layers.append(L)
                inputs += ["-loop", "1", "-framerate", "1", "-t", f"{total + 1:.3f}", "-i", L["png"]]
    n_win0 = len([tok for tok in inputs if tok == "-i"]) - len(win_layers)

    if vt:
        vt_crop = cfg.get("vt_crop")
        if vt_crop and len(vt_crop) == 4:
            cx_, cy_, cw_, ch_ = vt_crop
            ch_ = int(cw_ * ih / iw)
            fc = [f"[1:v]fps=30,format=rgba,crop={cw_}:{ch_}:{cx_}:{cy_},scale={iw}:{ih}[amd]"]
        else:
            fc = [f"[1:v]fps=30,format=rgba,scale={iw}:{ih}:force_original_aspect_ratio=increase,crop={iw}:{ih}:(iw-ow)/2:0[amd]"]
        fc.append(f"[0:v]fps=30,scale={gw}:{gh}:force_original_aspect_ratio=decrease,pad={gw}:{gh}:(ow-iw)/2:(oh-ih)/2[g0]")
        glab = "g0"
        for k, j in enumerate(jj for jj in joins if -fd < jj < total + fd):
            fc.append(
                f"color=c=black:s={gw}x{gh}:r=30:d={total + 1:.3f},format=yuva420p,"
                f"fade=t=in:st={max(0.0, j - fd):.3f}:d={max(0.05, min(fd, j)):.3f}:alpha=1,"
                f"fade=t=out:st={max(0.0, j):.3f}:d={max(0.05, min(fd, j + fd)):.3f}:alpha=1[dk{k}]"
            )
            fc.append(f"[{glab}][dk{k}]overlay=0:0:shortest=0:eof_action=pass[gj{k}]")
            glab = f"gj{k}"
        fc.append(f"[{glab}]null[g]")
        fc.append(f"[{n_bg}:v]fps=30,format=rgb24[bgi]")
        fc.append(f"[{n_bg + 1}:v]fps=30,format=rgba[fri]")
        fc.append(f"[bgi][g]overlay={gx0}:{gy0}:shortest=1[b1]")
        fc.append("[b1][fri]overlay=0:0:shortest=1[b1b]")
        wl = "b1b"
        for i, L in enumerate(win_layers):
            a, b = L["a"], L["b"]
            fin = f",fade=t=in:st={a:.3f}:d=0.18:alpha=1" if a > 0 else ""
            fout = f",fade=t=out:st={max(0.0, b - 0.22):.3f}:d=0.22:alpha=1" if b < total else ""
            fc.append(f"[{n_win0 + i}:v]fps=30,format=rgba{fin}{fout}[wi{i}]")
            dy = 14 * cw / 1920
            fc.append(
                f"[{wl}][wi{i}]overlay=x={L['x']}:y='{L['y']}+{dy:.1f}*max(0,1-(t-{a:.3f})/0.18)':"
                f"enable='between(t,{max(0.0, a):.3f},{b:.3f})':shortest=1[bw{i}]"
            )
            wl = f"bw{i}"
        fc.append(f"[{wl}][amd]overlay=x={x}:y={y}:shortest=0:eof_action=repeat[b1c]")
        fc.append(f"[{n_bg + 2}:v]fps=30,format=rgba[pni]")
        fc.append("[b1c][pni]overlay=0:0:shortest=1[b2]")
        fc.append("@@VT_SUBS@@")
        fc.append("[b3]null[v0]")
    elif side:
        fc = [
            f"[1:v]fps=30,format=rgba,scale=-2:{sh}[amd]",
            f"color=c={bg}:s={cw}x{ch}:r=30[bgc]",
            f"[0:v]scale={gw}:{gh}[g]",
            "[bgc][g]overlay=0:0:shortest=1[base]",
            f"[base][amd]overlay=x={x}:y={y}:shortest=0:eof_action=repeat[v0]",
        ]
    else:
        fc = [
            f"[1:v]fps=30,format=rgba,scale=-2:{sh}[amd]",
            f"[0:v][amd]overlay=x={x}:y={y}:shortest=0:eof_action=repeat[v0]",
        ]

    vlabel = "v0"
    burn = bool(cfg.get("subtitles"))
    ass = out_path.with_suffix(".ass")
    if burn and not ffmpeg_has_filter("subtitles"):
        warn(f"FFmpeg lacks libass; skipping subtitle burn-in and writing sidecar {ass.name}.")
        burn = False
    if cfg.get("subtitles"):
        spoken = proj["spoken_language"]
        subs = proj.get("subtitle_languages") or [spoken]
        if vt:
            from .ui import speech_pauses, write_ass_vtuber
            for c in cues.values():
                if c.get("audio"):
                    ap = Path(c["audio"]) if Path(c["audio"]).is_absolute() else work_dir / c["audio"]
                    c["_audio_abs"] = str(ap.resolve())
            write_ass_vtuber(
                ass, timeline, cues, cw, ch, cfg, spoken, subs,
                speaker_name=proj["speaker_name"],
                pauses=speech_pauses(work_dir, cues, cache_path=cache_dir / "pauses.json"),
            )
        elif side:
            write_ass(ass, timeline, cues, cw, ch, cfg, spoken, subs, align=2, ml=m, mr=cw - gw + m, mv=max(20, (ch - gh) // 2 - cfg["font_size"]))
        else:
            write_ass(ass, timeline, cues, w_src, h_src, cfg, spoken, subs)

    esc = ass.as_posix().replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    if vt:
        fc[fc.index("@@VT_SUBS@@")] = f"[b2]subtitles=filename={esc}[b3]" if burn else "[b2]null[b3]"
    elif burn:
        fc.append(f"[v0]subtitles=filename={esc}[v1]")
        vlabel = "v1"

    if preview and not (side or vt):
        fc.append(f"[{vlabel}]scale=-2:540[vp]")
        vlabel = "vp"

    mix: list[str] = []
    duck_mode = cfg.get("duck", "envelope")
    rec_has_audio = has_audio(rec)
    ducked: Path | None = None
    if rec_has_audio and not (voice and duck_mode == "envelope"):
        fc.append("[0:a]" + game_chain(cfg, sorted(set(joins)), spans, audio_cues, total) + "[ga]")
        mix.append("[ga]")
    if voice and rec_has_audio and duck_mode == "envelope":
        vspans = [(float(ev["at"]), float(ev["at"]) + float(c.get("dur") or 0.0)) for ev, c in audio_cues]
        ducked = mix_ducked(
            rec, t_start, total, voice, vspans, out_path.with_suffix(".mix.wav"),
            duck_db=float(cfg.get("duck_db", 10.0)),
            attack=float(cfg.get("duck_attack", 0.15)),
            release=float(cfg.get("duck_release", 0.6)),
        )
        inputs += ["-i", str(ducked)]
        mix_idx = len([tok for tok in inputs if tok == "-i"]) - 1
        fc.append(f"[{mix_idx}:a]anull[aout]")
        mix = []
    elif voice and mix and duck_mode == "sidechain":
        fc.append("[2:a]aresample=48000,asplit=2[vo][vsc]")
        fc.append(
            f"[ga][vsc]sidechaincompress=threshold={cfg.get('duck_threshold', 0.01)}:"
            f"ratio={cfg.get('duck_ratio', 8)}:attack={cfg.get('duck_attack', 60)}:"
            f"release={cfg.get('duck_release', 600)}:knee=3[gd]"
        )
        mix = ["[gd]", "[vo]"]
    elif voice:
        fc.append(f"[2:a]aresample=48000,volume={float(cfg.get('voice_gain_db', 0.0)):.1f}dB[vo]")
        mix.append("[vo]")
    if mix:
        fc.append(
            f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,"
            "alimiter=limit=0.89:attack=5:release=80:level=false[aout]"
        )
    has_aout = bool(mix) or ducked is not None

    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fc), "-map", f"[{vlabel}]"]
    if has_aout:
        cmd += ["-map", "[aout]"]
        cmd += ["-c:a", "pcm_s16le", "-ar", "48000"] if pcm else ["-c:a", "aac", "-b:a", "192k"]
    if preview and has_videotoolbox():
        cmd += ["-c:v", "h264_videotoolbox", "-b:v", "1200k", "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", str(out_path)]
    elif cfg.get("final_codec") == "vt" and has_videotoolbox():
        cmd += ["-c:v", "h264_videotoolbox", "-g", "240", "-b:v", "5M", "-maxrate", "10M", "-bufsize", "16M", "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", str(out_path)]
    else:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast" if preview else "medium", "-crf", str(28 if preview else cfg["crf"]), "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", str(out_path)]

    info(f"Compositing {len(audio_cues)} cues, {len(runs)} sprite runs, {len(win_layers)} popup windows -> {out_path}")
    try:
        storage.publish(cmd, out_path)
    finally:
        if not keep_temp:
            lst.unlink(missing_ok=True)
            if voice:
                voice.unlink(missing_ok=True)
            if ducked:
                ducked.unlink(missing_ok=True)
    info(f"Done -> {out_path}")
    return out_path


def compose_chunked(
    project_path: Path,
    recording: Path,
    timeline_path: Path,
    cues_path: Path,
    out: Path,
    cards_path: Path | None = None,
    preview: bool = False,
    chunk: float = 300.0,
    jobs: int = 2,
    tmp_dir: Path | None = None,
    offset: float = 0.0,
) -> Path:
    """Render compose() in parallel silence-aligned chunks and concatenate losslessly."""
    out = Path(out).resolve()
    if not math.isfinite(chunk) or chunk < 0.05 or jobs < 1:
        raise ValueError("Chunk must be at least 0.05s and jobs must be positive")
    timeline = read_json(Path(timeline_path))
    cmap = {c["id"]: c for c in read_json(Path(cues_path))}
    total = media_duration(Path(recording))
    if total <= 0:
        raise ValueError("Empty recording")
    config = load_project(project_path)
    sprites = config["sprites"]
    files = {Path(p).resolve() for p in (project_path, recording, timeline_path, cues_path)}
    for emotion in sprites["emotions"].values():
        for field in ("sprite", "sprite_half", "sprite_talk"):
            if emotion.get(field):
                files.add((sprites["dir_path"] / emotion[field]).resolve())
    for cue in cmap.values():
        if cue.get("audio"):
            files.add((Path(cues_path).resolve().parent / cue["audio"]).resolve())
    if cards_path:
        files.add(Path(cards_path).resolve())
        for card in read_json(Path(cards_path)):
            for field in ("img", "image"):
                if card.get(field):
                    files.add((Path(cards_path).resolve().parent / card[field]).resolve())
    if out in files:
        raise ValueError("Output would overwrite a project input")
    job = storage.key(storage.signature(), preview, chunk, offset,
                      [(str(path), storage.digest(path)) for path in sorted(files)])
    tmp = Path(tmp_dir or out.parent / ".compose_parts").resolve() / job
    tmp.mkdir(parents=True, exist_ok=True)
    busy = sorted(
        [(float(e["at"]) + offset - 0.5, float(e["at"]) + offset + float(cmap.get(e["cue_id"].split("#")[0], {}).get("dur") or 6.0) + 2.0) for e in timeline.get("cues", [])]
        + [(float(j) - 2.0, float(j) + 2.0) for j in timeline.get("joins", [])]
    )
    todo, t, k = [], 0.0, 0
    while t < total:
        b = min(t + chunk, total)
        moved = True
        while moved and b < total:
            moved = False
            for x0, x1 in busy:
                if x0 < b < x1:
                    b, moved = x1, True
        b = total if total - b < 0.05 else math.ceil(b * 30 - 1e-8) / 30
        todo.append((k, t, b - t, tmp / f"{'pv' if preview else 'hq'}_{k:03d}.mov"))
        t = b
        k += 1

    def one(item) -> None:
        idx, start, dur, part = item
        if storage.valid(part) and (idx != 0 or not config["compose"]["subtitles"]
                                    or part.with_suffix(".partial.ass").exists()):
            info(f"Resuming chunk {idx + 1}")
            return
        tmp_part = part.with_name(part.stem + ".partial.mov")
        compose(
            project_path, recording, timeline_path, cues_path,
            out=tmp_part, cards_path=cards_path, preview=preview,
            t_start=start, t_dur=dur, log_override=timeline, offset=offset, pcm=True,
        )
        tmp_part.replace(part)
        storage.seal(part)
        info(f"Chunk {idx + 1}/{len(todo)} finished")

    one(todo[0])
    if len(todo) > 1:
        with ThreadPoolExecutor(max(1, jobs)) as ex:
            list(ex.map(one, todo[1:]))
    lst = tmp / "parts.ffconcat"
    lst.write_text("ffconcat version 1.0\n" + "".join(f"file '{storage.concat_path(x[3])}'\n" for x in todo), encoding="utf-8")
    storage.publish(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", str(total), "-movflags", "+faststart", str(out)],
        out,
    )
    # The first chunk starts at zero and writes the full timeline.
    first_ass = todo[0][3].with_suffix(".partial.ass")
    if config["compose"]["subtitles"] and first_ass.is_file():
        first_ass.replace(out.with_suffix(".ass"))
    lst.unlink(missing_ok=True)
    for _, _, _, part in todo:
        for path in (part, part.with_suffix(".mov.sha256"), part.with_suffix(".partial.ass")):
            path.unlink(missing_ok=True)
    info(f"Done -> {out}")
    return out
