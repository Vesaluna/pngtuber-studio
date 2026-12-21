"""Procedural stream-overlay UI and ASS subtitle card generator for the `vtuber` layout."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .common import ass_time
from .windows import load_font

BASE_W, BASE_H = 1920, 1080
GAME_RECT = (40, 40, 1384, 796)
PANEL_RECT = (1408, 120, 1888, 796)
PANEL_BEZEL = 16
SUB_RECT = (40, 820, 1888, 1056)
ACCENT = (74, 214, 200)
ACCENT2 = (214, 82, 96)
BG_A, BG_B = (9, 12, 20), (20, 26, 40)
UI_VERSION = 1


def scale_rect(r: tuple[int, int, int, int], s: float) -> tuple[int, int, int, int]:
    return tuple(int(round(v * s)) for v in r)  # type: ignore[return-value]


def panel_inner(s: float = 1.0) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = PANEL_RECT
    b = PANEL_BEZEL
    return scale_rect((x0 + b, y0 + b + 22, x1 - b, y1 - b), s)


def _spaced(d: ImageDraw.ImageDraw, xy: tuple[float, float], text: str, font, fill, track: float) -> float:
    x, y = xy
    for ch in text:
        d.text((x, y), ch, font=font, fill=fill)
        x += d.textlength(ch, font=font) + track
    return x


def _spaced_w(d: ImageDraw.ImageDraw, text: str, font, track: float) -> float:
    if not text:
        return 0.0
    return sum(d.textlength(ch, font=font) for ch in text) + track * (len(text) - 1)


def _header_badges(width: int, s: float, live_badge: str, badge_text: str) -> Image.Image:
    K = 4
    Wd, Hd = width * K, max(1, int(48 * s) * K)
    u = s * K
    img = Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0))
    h = int(44 * u)
    top = (Hd - h) // 2
    rad = h // 2
    gap = int(12 * u)
    lw = int(150 * u)

    sh = Image.new("L", (Wd, Hd), 0)
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([0, top + int(3 * u), lw, top + h + int(3 * u)], rad, fill=120)
    sd.rounded_rectangle([lw + gap, top + int(3 * u), Wd, top + h + int(3 * u)], rad, fill=120)
    sh = sh.filter(ImageFilter.GaussianBlur(max(1, int(6 * u))))
    img = Image.composite(Image.new("RGBA", (Wd, Hd), (0, 0, 0, 140)), Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0)), sh)

    def pill(x0: int, x1: int, c_top, c_bot, line, glow=None) -> None:
        m = Image.new("L", (Wd, Hd), 0)
        ImageDraw.Draw(m).rounded_rectangle([x0, top, x1, top + h], rad, fill=255)
        grad = Image.new("RGBA", (Wd, Hd))
        gd = ImageDraw.Draw(grad)
        for y in range(top, top + h + 1):
            t = (y - top) / max(1, h)
            gd.line([(x0, y), (x1, y)], fill=tuple(int(c_top[i] + (c_bot[i] - c_top[i]) * t) for i in range(4)))
        img.alpha_composite(Image.composite(grad, Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0)), m))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([x0, top, x1, top + h], rad, outline=line, width=max(2, int(1.6 * u)))
        d.rounded_rectangle(
            [x0 + int(3 * u), top + int(3 * u), x1 - int(3 * u), top + h - int(3 * u)],
            max(1, rad - int(3 * u)),
            outline=(255, 255, 255, 18),
            width=max(1, int(1 * u)),
        )
        if glow:
            gl = Image.new("L", (Wd, Hd), 0)
            ImageDraw.Draw(gl).rounded_rectangle([x0, top, x1, top + h], rad, outline=255, width=max(1, int(3 * u)))
            gl = gl.filter(ImageFilter.GaussianBlur(max(1, int(5 * u))))
            img.alpha_composite(Image.composite(Image.new("RGBA", (Wd, Hd), (*glow, 90)), Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0)), gl))

    pill(0, lw, (58, 18, 28, 235), (30, 10, 18, 235), (*ACCENT2, 200), glow=ACCENT2)
    d = ImageDraw.Draw(img)
    cy = top + h // 2
    dx, dr = int(28 * u), max(2, int(7 * u))
    halo = Image.new("L", (Wd, Hd), 0)
    ImageDraw.Draw(halo).ellipse([dx - dr * 2, cy - dr * 2, dx + dr * 2, cy + dr * 2], fill=255)
    halo = halo.filter(ImageFilter.GaussianBlur(max(1, int(5 * u))))
    img.alpha_composite(Image.composite(Image.new("RGBA", (Wd, Hd), (255, 70, 90, 150)), Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0)), halo))
    d = ImageDraw.Draw(img)
    d.ellipse([dx - dr, cy - dr, dx + dr, cy + dr], fill=(255, 92, 108, 255))
    f = load_font("bold", int(21 * u))
    bb = d.textbbox((0, 0), live_badge, font=f)
    tw = _spaced_w(d, live_badge, f, int(4 * u))
    tx = dx + dr + int(14 * u) + ((lw - (dx + dr + int(14 * u)) - int(18 * u)) - tw) / 2
    _spaced(d, (tx, cy - (bb[3] + bb[1]) / 2), live_badge, f, (255, 236, 238, 255), int(4 * u))

    ax0 = lw + gap
    pill(ax0, Wd - 1, (16, 40, 46, 235), (8, 20, 28, 235), (*ACCENT, 210), glow=ACCENT)
    d = ImageDraw.Draw(img)
    gx, gr = ax0 + int(30 * u), int(10 * u)
    pts = [(gx + gr * math.cos(math.radians(60 * i + 30)), cy + gr * math.sin(math.radians(60 * i + 30))) for i in range(6)]
    d.polygon(pts, outline=(*ACCENT, 255), width=max(2, int(1.8 * u)))
    d.ellipse([gx - int(3.5 * u), cy - int(3.5 * u), gx + int(3.5 * u), cy + int(3.5 * u)], fill=(*ACCENT, 255))
    f2 = load_font("bold", int(22 * u))
    bb = d.textbbox((0, 0), badge_text, font=f2)
    tw = _spaced_w(d, badge_text, f2, int(6 * u))
    left, right = gx + gr + int(10 * u), Wd - int(34 * u)
    tx = left + (right - left - tw) / 2
    _spaced(d, (tx, cy - (bb[3] + bb[1]) / 2), badge_text, f2, (170, 246, 236, 255), int(6 * u))
    for i in range(3):
        x = Wd - int((22 - i * 6) * u)
        d.rounded_rectangle(
            [x, cy - int((3 + 2 * i) * u), x + int(3 * u), cy + int((3 + 2 * i) * u)],
            max(1, int(1.5 * u)),
            fill=(*ACCENT, 120 + 45 * i),
        )
    return img.resize((width, max(1, int(48 * s))), Image.LANCZOS)


def make_ui(
    cache_dir: Path,
    width: int = BASE_W,
    height: int = BASE_H,
    live_badge: str = "LIVE",
    badge_text: str = "HOST",
    status_text: str = "STUDIO  ·  HOST  ·  ONLINE",
    force: bool = False,
) -> tuple[Path, Path, Path]:
    """Generate cached (background, game_frame, monitor_overlay) PNGs for the `vtuber` layout."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(
        json.dumps([UI_VERSION, width, height, live_badge, badge_text, status_text]).encode()
    ).hexdigest()[:10]
    bg_p = cache_dir / f"ui_bg_{width}x{height}_{digest}.png"
    fr_p = cache_dir / f"ui_frame_{width}x{height}_{digest}.png"
    pn_p = cache_dir / f"ui_panel_{width}x{height}_{digest}.png"
    if bg_p.exists() and fr_p.exists() and pn_p.exists() and not force:
        return bg_p, fr_p, pn_p

    s = width / BASE_W
    gx0, gy0, gx1, gy1 = scale_rect(GAME_RECT, s)
    px0, py0, px1, py1 = scale_rect(PANEL_RECT, s)
    ix0, iy0, ix1, iy1 = panel_inner(s)
    r = int(18 * s)

    yy, xx = np.mgrid[0:height, 0:width]
    t = (xx / width) * 0.55 + (yy / height) * 0.45
    arr = np.stack([BG_A[i] + (BG_B[i] - BG_A[i]) * t for i in range(3)], -1).astype("uint8")
    bg = Image.fromarray(arr, "RGB")
    d = ImageDraw.Draw(bg, "RGBA")
    step = max(8, int(48 * s))
    for x in range(0, width, step):
        d.line([(x, 0), (x, height)], fill=(120, 160, 200, 10), width=1)
    for y in range(0, height, step):
        d.line([(0, y), (width, y)], fill=(120, 160, 200, 10), width=1)

    sh = Image.new("L", (width, height), 0)
    sd = ImageDraw.Draw(sh)
    sd.rounded_rectangle([gx0 + int(6 * s), gy0 + int(10 * s), gx1 + int(6 * s), gy1 + int(14 * s)], r, fill=150)
    sd.rounded_rectangle([px0 + int(6 * s), py0 + int(10 * s), px1 + int(6 * s), py1 + int(14 * s)], int(26 * s), fill=170)
    sh = sh.filter(ImageFilter.GaussianBlur(max(1, int(16 * s))))
    bg = Image.composite(Image.new("RGB", (width, height), (0, 0, 0)), bg, sh)

    sw, shh = ix1 - ix0, iy1 - iy0
    yy, xx = np.mgrid[0:shh, 0:sw]
    rr = np.sqrt(((xx - sw / 2) / (sw * 0.75)) ** 2 + ((yy - shh * 0.42) / (shh * 0.75)) ** 2)
    k = np.clip(1 - rr, 0, 1)[..., None]
    lo, hi = np.array([10, 16, 20]), np.array([46, 70, 74])
    scr = Image.fromarray((lo + (hi - lo) * k).astype("uint8"), "RGB")
    sdraw = ImageDraw.Draw(scr, "RGBA")
    gs = max(6, int(28 * s))
    for x in range(0, sw, gs):
        sdraw.line([(x, 0), (x, shh)], fill=(120, 220, 210, 12), width=1)
    for y in range(0, shh, gs):
        sdraw.line([(0, y), (sw, y)], fill=(120, 220, 210, 12), width=1)
    bg.paste(scr, (ix0, iy0))
    badges = _header_badges(px1 - px0, s, live_badge, badge_text)
    bg.paste(badges, (px0, int(48 * s)), badges)
    bg.save(bg_p)

    fr = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rectangle([gx0, gy0, gx1, gy1], fill=255)
    ImageDraw.Draw(mask).rounded_rectangle([gx0, gy0, gx1, gy1], r, fill=0)
    fr = Image.composite(bg.convert("RGBA"), fr, mask)
    d = ImageDraw.Draw(fr)
    d.rounded_rectangle([gx0, gy0, gx1, gy1], r, outline=(70, 88, 118, 255), width=max(1, int(2 * s)))
    L, w, o = int(34 * s), max(2, int(4 * s)), int(6 * s)
    for (x, y, dx, dy) in (
        (gx0 - o, gy0 - o, 1, 1),
        (gx1 + o, gy0 - o, -1, 1),
        (gx0 - o, gy1 + o, 1, -1),
        (gx1 + o, gy1 + o, -1, -1),
    ):
        d.line([(x, y), (x + dx * L, y)], fill=(*ACCENT, 230), width=w)
        d.line([(x, y), (x, y + dy * L)], fill=(*ACCENT, 230), width=w)
    fr.save(fr_p)

    pn = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    hole = Image.new("L", (width, height), 0)
    ir = int(14 * s)
    ImageDraw.Draw(hole).rounded_rectangle([ix0, iy0, ix1, iy1], ir, fill=255)
    body = Image.new("L", (width, height), 0)
    ImageDraw.Draw(body).rounded_rectangle([px0, py0, px1, py1], int(26 * s), fill=255)
    bez = Image.new("RGBA", (width, height), (28, 31, 36, 255))
    bd = ImageDraw.Draw(bez)
    steps = max(1, int(10 * s))
    for k2 in range(steps):
        a = int(60 * (1 - k2 / steps))
        bd.rounded_rectangle([px0 + k2, py0 + k2, px1 - k2, py1 - k2], int(26 * s), outline=(90, 96, 104, a))
    pn = Image.composite(bez, pn, ImageChops.subtract(body, hole))
    d = ImageDraw.Draw(pn, "RGBA")
    f16 = load_font("reg", int(15 * s))
    sy = py0 + int(PANEL_BEZEL * s) + int(3 * s)
    d.ellipse([ix0 + int(4 * s), sy + int(4 * s), ix0 + int(14 * s), sy + int(14 * s)], fill=(90, 230, 140, 255))
    d.text((ix0 + int(22 * s), sy), status_text, font=f16, fill=(150, 220, 210, 230))
    scan = Image.new("RGBA", (sw, shh), (0, 0, 0, 0))
    sdd = ImageDraw.Draw(scan)
    for y in range(0, shh, max(2, int(3 * s))):
        sdd.line([(0, y), (sw, y)], fill=(0, 0, 0, 34), width=1)
    vg = Image.new("L", scan.size, 0)
    ImageDraw.Draw(vg).rounded_rectangle([0, 0, sw - 1, shh - 1], ir, outline=255, width=max(1, int(40 * s)))
    vg = vg.filter(ImageFilter.GaussianBlur(max(1, int(26 * s)))).point(lambda v: int(v * 0.55))
    dark = Image.new("RGBA", scan.size, (0, 0, 0, 255))
    dark.putalpha(vg)
    scan = Image.alpha_composite(scan, dark)
    pn.alpha_composite(scan, (ix0, iy0))
    pn.save(pn_p)
    return bg_p, fr_p, pn_p


def _rrect_path(x0: int, y0: int, x1: int, y1: int, r: int) -> str:
    return (
        f"m {x0 + r} {y0} l {x1 - r} {y0} b {x1} {y0} {x1} {y0} {x1} {y0 + r} "
        f"l {x1} {y1 - r} b {x1} {y1} {x1} {y1} {x1 - r} {y1} "
        f"l {x0 + r} {y1} b {x0} {y1} {x0} {y1} {x0} {y1 - r} "
        f"l {x0} {y0 + r} b {x0} {y0} {x0} {y0} {x0 + r} {y0}"
    )


def wrap_cjk(text: str, max_units: float) -> list[str]:
    """Break text into lines of at most `max_units` (CJK char = 1.0, Latin/digit = 0.55)."""
    w = lambda ch: 0.55 if ord(ch) < 0x2E80 else 1.0
    lines, cur, cw, last_p = [], "", 0.0, -1
    for ch in text:
        cur += ch
        cw += w(ch)
        if ch in "，。、！？…；：,.!?—）」』" or ch == " ":
            last_p = len(cur)
        if cw > max_units:
            cut = last_p if last_p > len(cur) * 0.45 else len(cur) - 1
            lines.append(cur[:cut].strip())
            cur = cur[cut:]
            cw = sum(w(c) for c in cur)
            last_p = -1
    if cur.strip():
        lines.append(cur.strip())
    if len(lines) > 1 and len(lines[-1]) <= 2:
        tail = lines.pop()
        lines[-1] += tail
    return lines


def subtitle_chunks(text: str, line_units: float) -> list[str]:
    """Split a long subtitle into natural sentence/clause chunks."""
    w = lambda t: sum(0.55 if ord(ch) < 0x2E80 else 1.0 for ch in t)
    if w(text) <= line_units * 1.05:
        return [text]
    sents = [p for p in re.split(r"(?<=[。！？!?])(?![。！？!?」』”）)])|(?<=……)(?=[^。！？!?…，、])", text) if p.strip()]
    pieces: list[str] = []
    for st in sents:
        while w(st) > line_units * 1.15:
            cands = [m.end() for m in re.finditer(r"[，、；：,]", st)]
            cands = [c for c in cands if 0.3 * len(st) <= c <= 0.75 * len(st)]
            if not cands:
                break
            mid = min(cands, key=lambda c: abs(c - len(st) / 2))
            pieces.append(st[:mid])
            st = st[mid:]
        pieces.append(st)
    out, pre = [], ""
    for k, pc in enumerate(pieces):
        if w(pc) < 3 and k < len(pieces) - 1:
            pre += pc
            continue
        out.append(pre + pc)
        pre = ""
    if pre:
        out.append(pre)
    if len(out) > 1 and w(out[-1]) < 3:
        out[-2] += out.pop()
    return [o.strip() for o in out if o.strip()] or [text]


def speech_pauses(work_dir: Path, cues: dict[str, Any], cache_path: Path | None = None) -> dict[str, list[float]]:
    """Detect silences (>= 0.15s) inside longer audio cues using ffmpeg silencedetect."""
    from . import storage
    cache_p = Path(cache_path or work_dir / ".pauses.json")
    inputs = [(c["audio"], c["dur"], storage.digest(work_dir / c["audio"]))
              for c in cues.values() if c.get("audio") and float(c.get("dur") or 0) > 3.5
              and (work_dir / c["audio"]).is_file()]
    cache_p = cache_p.with_name("pauses-" + storage.key(inputs) + ".json")
    try:
        cache: dict[str, list[float]] = json.loads(cache_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    changed = False
    for c in cues.values():
        a = c.get("audio")
        if not a or a in cache or float(c.get("dur") or 0.0) <= 3.5:
            continue
        f = Path(a) if Path(a).is_absolute() else work_dir / a
        if not f.exists():
            continue
        o = subprocess.run(
            ["ffmpeg", "-nostats", "-i", str(f), "-af", "silencedetect=n=-38dB:d=0.15", "-f", "null", "-"],
            capture_output=True, text=True,
        ).stderr
        st = [float(x) for x in re.findall(r"silence_start: ([0-9.]+)", o)]
        en = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", o)]
        cache[a] = [round((x + y) / 2, 3) for x, y in zip(st, en) if 0.4 < x and y < float(c["dur"]) - 0.3]
        changed = True
    if changed:
        try:
            cache_p.parent.mkdir(parents=True, exist_ok=True)
            tmp = storage.temporary(cache_p)
            tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            tmp.replace(cache_p)
        except OSError:
            pass
    return cache


_ENV_CACHE: dict[str, np.ndarray | None] = {}


def _voice_env(audio_path: str, step: float = 0.08) -> np.ndarray | None:
    if audio_path in _ENV_CACHE:
        return _ENV_CACHE[audio_path]
    env = None
    try:
        with wave.open(audio_path) as w:
            sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
            x = np.frombuffer(w.readframes(w.getnframes()), dtype={2: np.int16, 4: np.int32}[sw]).astype(np.float32)
        x = x.reshape(-1, ch).mean(1) / (32768.0 if sw == 2 else 2 ** 31)
        n = int(sr * step)
        k = len(x) // n
        if k:
            r = np.sqrt((x[: k * n].reshape(k, n) ** 2).mean(1))
            db = 20 * np.log10(r + 1e-6)
            env = np.clip((db + 46) / 30, 0, 1)
    except Exception:
        env = None
    _ENV_CACHE[audio_path] = env
    return env


def voice_bars(c: dict[str, Any], at: float, x: int, y: int, s: float, step: float = 0.08) -> list[str]:
    """Generate 5 animated ASS vector loudness bars next to the speaker tag."""
    ap = c.get("_audio_abs")
    env = _voice_env(ap, step=step) if ap else None
    if env is None or not len(env):
        return []
    out, bw, gap, hmax = [], max(2, int(4 * s)), max(2, int(4 * s)), max(6, int(20 * s))
    weights = (0.55, 0.85, 1.0, 0.8, 0.6)
    chunk = 25
    for k0 in range(0, len(env), chunk):
        seg = env[k0: k0 + chunk]
        a = at + k0 * step
        b = a + len(seg) * step
        if b <= 0:
            continue
        for i, wgt in enumerate(weights):
            bx = x + i * (bw + gap)
            hs = [max(0.12, min(1.0, float(v) * wgt * (0.85 + 0.3 * ((k0 + j + i * 3) % 4) / 3))) for j, v in enumerate(seg)]
            tf = "".join(f"\\t({int(j * step * 1000)},{int((j + 1) * step * 1000)},\\fscy{int(h * 100)})" for j, h in enumerate(hs))
            out.append(
                f"Dialogue: 2,{ass_time(max(0.0, a))},{ass_time(b)},Panel,,0,0,0,,"
                f"{{\\an2\\pos({bx},{y})\\1c&HC8D64A&\\1a&H10&\\fscy{int(hs[0] * 100)}{tf}\\p1}}"
                f"m 0 0 l {bw} 0 {bw} {-hmax} 0 {-hmax}{{\\p0}}"
            )
    return out


def write_ass_vtuber(
    path: Path,
    timeline: dict[str, Any],
    cues: dict[str, Any],
    width: int,
    height: int,
    cfg: dict[str, Any],
    spoken: str,
    subs: list[str],
    speaker_name: str = "HOST",
    pauses: dict[str, list[float]] | None = None,
) -> None:
    """Write an ASS subtitle file with rounded dark card, speaker tag, and animated voice bars."""
    s = width / BASE_W
    x0, y0, x1, y1 = scale_rect(SUB_RECT, s)
    fs = int(cfg.get("vt_font_size", 58) * s)
    font = cfg.get("font", "PingFang SC")
    head = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Panel,{font},20,&H30140C09,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
        f"Style: Tag,{font},{int(fs * 0.42)},&H00C8D64A,&H000000FF,&H00000000,&H00000000,1,0,0,0,100,100,2,0,1,0,0,7,0,0,0,1",
        f"Style: Sub,{font},{fs},&H00F8F0EB,&H000000FF,&H00201410,&H96000000,1,0,0,0,100,100,1,0,1,{max(1, int(3 * s))},1,5,"
        f"{int(60 * s)},{int(60 * s)},0,1",
        f"Style: SubSmall,{font},{int(fs * 0.6)},&H00C8C0B8,&H000000FF,&H00201410,&H96000000,0,0,0,0,100,100,0,0,1,"
        f"{max(1, int(2 * s))},0,5,{int(60 * s)},{int(60 * s)},0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    ev: list[str] = []
    r = int(18 * s)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2 + int(12 * s)
    tag_x = x0 + int(28 * s)
    bars_x = tag_x + max(int(120 * s), int(len(speaker_name) * fs * 0.34 + 32 * s))
    for e in sorted(timeline.get("cues", []), key=lambda c: c["at"]):
        c = cues.get(e["cue_id"])
        if not c or not c.get("text"):
            continue
        a, b = max(0.0, float(e["at"])), float(e["at"]) + float(c.get("dur") or 2.0) + 0.35
        if b <= 0:
            continue
        t0, t1 = ass_time(a), ass_time(b)
        fad = r"{\fad(120,180)}"
        ev.append(f"Dialogue: 0,{t0},{t1},Panel,,0,0,0,,{fad}{{\\pos(0,0)\\p1}}{_rrect_path(x0, y0, x1, y1, r)}{{\\p0}}")
        ev.append(
            f"Dialogue: 1,{t0},{t1},Panel,,0,0,0,,{fad}{{\\pos(0,0)\\1c&HC8D64A&\\1a&H00&\\p1}}"
            f"{_rrect_path(x0, y0 + r, x0 + int(7 * s), y1 - r, int(3 * s))}{{\\p0}}"
        )
        ev.append(f"Dialogue: 2,{t0},{t1},Tag,,0,0,0,,{fad}{{\\pos({tag_x},{y0 + int(14 * s)})}}{speaker_name}")
        if cfg.get("voice_bars", True):
            ev += voice_bars(c, float(e["at"]), bars_x, y0 + int(32 * s), s)
        avail = (x1 - x0) - int(140 * s)
        sec_on = bool(cfg.get("show_secondary", False) and len(subs) == 1 and subs[0] != spoken and c.get("text"))
        top, bot = y0 + int(46 * s), y1 - int(12 * s)
        if sec_on:
            sec_font = cfg.get("secondary_font", "Hiragino Sans")
            fj = fs * 0.40
            sl = wrap_cjk(c["text"], avail / fj)
            if len(sl) > 2:
                fj = fs * 0.34
                sl = wrap_cjk(c["text"], avail / fj)
            if len(sl) > 4:
                sl = sl[:4]
                sl[-1] = sl[-1].rstrip("。、！？…") + "……"
            ev.append(
                f"Dialogue: 3,{t0},{t1},Sub,,0,0,0,,{fad}{{\\an2\\pos({cx},{bot})\\fn{sec_font}\\fs{int(fj)}"
                f"\\b0\\1c&HC8C0B8&\\alpha&H20&\\bord{max(1, int(2 * s))}\\shad0}}" + r"\N".join(sl)
            )
            bot = int(bot - len(sl) * fj * 1.22 - 10 * s)
        zcy = (top + bot) // 2 if sec_on else cy

        def main_block(t: str):
            if not sec_on:
                return fs, wrap_cjk(t, avail / fs)
            f_cur = fs
            parts = [t]
            for k in (1.0, 0.85, 0.72, 0.62):
                f_cur = fs * k
                parts = wrap_cjk(t, avail / f_cur)
                if len(parts) * f_cur * 1.18 <= bot - top:
                    break
            return f_cur, parts

        if len(subs) == 1:
            t = c["text"] if subs[0] == spoken else c.get(subs[0])
            groups = subtitle_chunks(t, avail / fs) if t else []
            if len(groups) > 1:
                e0 = float(e["at"])
                span = float(c.get("dur") or 2.0)
                ps = sorted((pauses or {}).get(c.get("audio"), []))
                total_len = sum(len(g) for g in groups)
                bounds, acc, prev = [], 0, 0.0
                for g in groups[:-1]:
                    acc += len(g)
                    est = span * acc / total_len
                    near = [p for p in ps if p > prev + 0.6 and abs(p - est) <= max(1.2, 0.18 * span)]
                    x = min(near, key=lambda p: abs(p - est)) if near else est
                    x = max(x, prev + 0.6)
                    bounds.append(x)
                    prev = x
                edges = [0.0] + bounds + [None]
                for k, g in enumerate(groups):
                    ga = e0 + edges[k]
                    gb = (e0 + edges[k + 1]) if edges[k + 1] is not None else b
                    if gb <= 0:
                        continue
                    f_cur, parts = main_block(g)
                    ev.append(
                        f"Dialogue: 3,{ass_time(max(0.0, ga))},{ass_time(gb)},Sub,,0,0,0,,"
                        f"{{\\pos({cx},{zcy})\\fs{int(f_cur)}}}" + r"\N".join(parts)
                    )
                continue
        if sec_on:
            t = c.get(subs[0]) or ""
            if t:
                f_cur, parts = main_block(t)
                ev.append(f"Dialogue: 3,{t0},{t1},Sub,,0,0,0,,{fad}{{\\pos({cx},{zcy})\\fs{int(f_cur)}}}" + r"\N".join(parts))
            continue
        lines = []
        for lang in subs:
            t = c["text"] if lang == spoken else c.get(lang)
            if not t:
                continue
            small = len(subs) > 1 and lang == spoken
            f_cur = fs * (0.6 if small else 1.0)
            parts = wrap_cjk(t, avail / f_cur)
            if not small and len(parts) > 2:
                f_cur = fs * 0.8
                parts = wrap_cjk(t, avail / f_cur)
                lines.append("{\\fs%d}" % int(f_cur) + r"\N".join(parts) + "{\\r}")
                continue
            lines.append((r"{\rSubSmall}" if small else "") + r"\N".join(parts))
        if lines:
            ev.append(f"Dialogue: 3,{t0},{t1},Sub,,0,0,0,,{fad}{{\\pos({cx},{cy})}}" + r"\N".join(lines))
    path.write_text("\n".join(head + ev) + "\n", encoding="utf-8")
