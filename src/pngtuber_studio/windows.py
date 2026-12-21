"""Procedural macOS-style popup windows and comment cards rendered with Pillow.

Supported styles (via `card["style"]`, defaulting to `"panel"`):
  - "panel"     dark info/alert panel with accent bar, hanging-indent label rows, source footer
  - "browser"   browser window with traffic lights and address bar
  - "spotlight" dark search bar with highlighted result rows
  - "alert"     warning dialog with triangle icon and button
  - "terminal"  dark terminal window with command prompt and output lines
  - "comment"   viewer comment card with avatar, optional badge, censor bars (████),
                mosaic spoiler stamp, secondary translation, and optional image

Any card may also attach an `"image"` field to open a companion framed image window.
"""
from __future__ import annotations

import hashlib
from . import storage
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SHADOW = 44  # transparent margin around each window for drop shadow (px at 1920 wide)
GAME_RECT = (40, 40, 1384, 796)
SAFE_BOTTOM = 600

TEAL, RED = (74, 214, 200, 255), (240, 90, 90, 255)
WHITE, GRAY = (235, 240, 248, 255), (136, 144, 154, 255)
PANEL = (9, 12, 20, 250)

_FONT_CANDIDATES = {
    "reg": [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    "bold": [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "mono": [
        "/System/Library/Fonts/SFNSMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    ],
}
_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def load_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a portable font for `"reg"`, `"bold"`, or `"mono"` with safe fallback."""
    size = max(1, int(size))
    key = (kind, size)
    if key in _font_cache:
        return _font_cache[key]
    for path in _FONT_CANDIDATES.get(kind, _FONT_CANDIDATES["reg"]):
        if not Path(path).exists():
            continue
        best = None
        for idx in range(0, 12):
            try:
                f = ImageFont.truetype(path, size, index=idx)
            except OSError:
                break
            fam, style = f.getname()
            if kind == "mono" or "PingFang" not in path:
                best = best or f
                if kind != "bold" or "Bold" in style or "W6" in style:
                    best = f
                    break
                continue
            if "SC" in fam and ((kind == "bold" and style in ("Semibold", "Medium")) or (kind == "reg" and style == "Regular")):
                best = f
                break
        if best is not None:
            _font_cache[key] = best
            return best
    f = ImageFont.load_default()
    _font_cache[key] = f
    return f


def wrap_text(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, width: float) -> list[str]:
    """Wrap text by pixel width; Latin words stay whole, CJK can break anywhere."""
    tokens = re.findall(r"\[[^\]]{1,12}\]|[A-Za-z0-9.,:;'’()/+\-–—≈≤%*#]+\s*|\s+|.", text)
    out, cur = [], ""
    for tk in tokens:
        if font.getlength(cur + tk.rstrip()) > width and cur.strip():
            out.append(cur.rstrip())
            cur = tk.lstrip()
            while font.getlength(cur) > width:
                k = len(cur) - 1
                while k > 1 and font.getlength(cur[:k]) > width:
                    k -= 1
                out.append(cur[:k])
                cur = cur[k:]
        else:
            cur += tk
    if cur.strip():
        out.append(cur.rstrip())
    return out or [""]


class Win:
    """Rounded RGBA window builder with soft drop shadow and hairline border."""

    def __init__(self, w: int, h: int, s: float, dark: bool = False, radius: int = 14):
        self.s, self.dark = s, dark
        self.w, self.h = max(1, int(w * s)), max(1, int(h * s))
        self.r = int(radius * s)
        self.m = int(SHADOW * s)
        self.img = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def px(self, v: float) -> int:
        return int(round(v * self.s))

    def font(self, kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        return load_font(kind, self.px(size))

    def text(self, x: float, y: float, t: str, kind: str = "reg", size: int = 20, fill=(30, 30, 30, 255), anchor: str = "la") -> None:
        self.d.text((self.px(x), self.px(y)), t, font=self.font(kind, size), fill=fill, anchor=anchor)

    def finish(self) -> Image.Image:
        s, m = self.s, self.m
        mask = Image.new("L", (self.w, self.h), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, self.w - 1, self.h - 1), self.r, fill=255)
        body = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        body.paste(self.img, (0, 0), mask)
        out = Image.new("RGBA", (self.w + 2 * m, self.h + 2 * m), (0, 0, 0, 0))
        sh = Image.new("L", out.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle(
            (m, m + int(10 * s), m + self.w, m + self.h + int(10 * s)),
            self.r,
            fill=120,
        )
        sh = sh.filter(ImageFilter.GaussianBlur(max(1, int(18 * s))))
        out.paste((0, 0, 0, 255), (0, 0), sh)
        out.alpha_composite(body, (m, m))
        ImageDraw.Draw(out).rounded_rectangle(
            (m, m, m + self.w - 1, m + self.h - 1),
            self.r,
            outline=(255, 255, 255, 40) if self.dark else (0, 0, 0, 46),
            width=max(1, int(1 * s)),
        )
        return out


def _traffic(win: Win, y: float, x: float = 20) -> None:
    for k, col in enumerate([(255, 95, 87), (254, 188, 46), (40, 200, 64)]):
        cx, cy, r = win.px(x + k * 20), win.px(y), max(2, win.px(6.5))
        win.d.ellipse(
            (cx - r, cy - r, cx + r, cy + r),
            fill=col + (255,),
            outline=tuple(int(c * 0.82) for c in col) + (255,),
        )


def _cjk_or_mono(t: str) -> str:
    return "mono" if all(ord(ch) < 0x2E80 for ch in t) else "reg"


def panel_card(card: dict[str, Any], s: float, header: str = "INFO / REFERENCE") -> Image.Image:
    W, pad = 552, 26
    tmp = Win(W, 10, s)
    kind = card.get("kind", "info")
    title = card.get("title", "")
    title_l = [] if kind == "input" else wrap_text(title, tmp.font("bold", 38), tmp.px(W - 2 * pad))
    body: list[tuple] = []
    fam = lambda t: _cjk_or_mono(t) if kind != "info" else "reg"
    rows = [re.match(r"^(\S+)\s{2,}(.+)$", ln) for ln in card.get("lines", [])]
    lab_w = max([tmp.font(fam(m[1]), 27).getlength(m[1]) / s for m in rows if m] + [0]) + (16 if any(rows) else 0)
    for ln, m in zip(card.get("lines", []), rows):
        if m:
            wrapped = wrap_text(m[2], tmp.font(fam(m[2]), 27), tmp.px(W - 2 * pad - lab_w))
            body.append((0, m[1], lab_w, wrapped[0]))
            body += [(lab_w, t) for t in wrapped[1:]]
        else:
            body += [(0, t) for t in wrap_text(ln, tmp.font(fam(ln), 27), tmp.px(W - 2 * pad))]
    src = wrap_text("SOURCE: " + card["source"], tmp.font("reg", 19), tmp.px(W - 2 * pad)) if card.get("source") else []
    H = 58 + (86 if kind == "input" else len(title_l) * 52 + 10) + len(body) * 40 + (14 + len(src) * 26 if src else 0) + pad
    H = max(H, 150)
    win = Win(W, H, s, dark=True, radius=14)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=PANEL)
    hi = RED if kind == "alert" else TEAL
    d.rectangle((0, 0, win.w, win.px(6)), fill=hi)
    win.text(pad, 20, card.get("header", header), "reg", 18, GRAY)
    y = 58
    if kind == "input":
        d.rounded_rectangle((win.px(pad), win.px(y), win.w - win.px(pad), win.px(y + 64)), win.px(8), fill=(38, 46, 58, 255))
        q = title.replace("▌", "")
        win.text(pad + 18, y + 32, "› " + q, "reg", 32, WHITE, anchor="lm")
        if "▌" in title:
            f = win.font("reg", 32)
            x = win.px(pad + 18) + f.getlength("› " + q) + win.px(4)
            d.rectangle((x, win.px(y + 14), x + win.px(3), win.px(y + 50)), fill=TEAL)
        y += 86
    else:
        for t in title_l:
            win.text(pad, y, t, "bold", 38, hi)
            y += 52
        y += 10
    for row in body:
        if len(row) == 4:
            win.text(pad, y, row[1], fam(row[1]), 27, WHITE)
            win.text(pad + row[2], y, row[3], fam(row[3]), 27, WHITE)
        else:
            win.text(pad + row[0], y, row[1], fam(row[1]), 27, WHITE)
        y += 40
    if src:
        y += 14
        for t in src:
            win.text(pad, y, t, "reg", 19, GRAY)
            y += 26
    return win.finish()


def browser_window(card: dict[str, Any], s: float) -> Image.Image:
    W = 660
    fb, fr, fs = 30, 21, 15
    tmp = Win(W, 100, s)
    title_l = wrap_text(card.get("title", ""), tmp.font("bold", fb), tmp.px(W - 64))
    body_l: list[str] = []
    for ln in card.get("lines", []):
        body_l += wrap_text(ln, tmp.font("reg", fr), tmp.px(W - 84))
    src_l = wrap_text(card.get("source", ""), tmp.font("reg", fs), tmp.px(W - 64)) if card.get("source") else []
    H = 52 + 26 + len(title_l) * 40 + 14 + len(body_l) * 33 + (20 + len(src_l) * 22 if src_l else 0) + 30
    win = Win(W, H, s)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=(255, 255, 255, 255))
    d.rectangle((0, 0, win.w, win.px(52)), fill=(236, 236, 236, 255))
    d.line((0, win.px(52), win.w, win.px(52)), fill=(210, 210, 210, 255), width=max(1, win.px(1)))
    _traffic(win, 26)
    ax0, ax1 = win.px(150), win.w - win.px(110)
    d.rounded_rectangle((ax0, win.px(12), ax1, win.px(40)), win.px(8), fill=(222, 222, 224, 255))
    dom = card.get("domain", "reference.local")
    f = win.font("reg", 15)
    tw = f.getlength(dom)
    d.text(((ax0 + ax1) / 2 - tw / 2, win.px(26)), dom, font=f, fill=(70, 70, 70, 255), anchor="lm")
    y = 52 + 26
    for t in title_l:
        win.text(32, y, t, "bold", fb, (20, 20, 20, 255))
        y += 40
    y += 14
    for t in body_l:
        win.text(42, y, t, "reg", fr, (45, 45, 48, 255))
        y += 33
    if src_l:
        y += 12
        d.line((win.px(32), win.px(y), win.w - win.px(32), win.px(y)), fill=(225, 225, 225, 255), width=max(1, win.px(1)))
        y += 8
        for t in src_l:
            win.text(32, y, t, "reg", fs, (130, 130, 135, 255))
            y += 22
    return win.finish()


def spotlight_window(card: dict[str, Any], s: float) -> Image.Image:
    W = 640
    rows = card.get("lines", [])
    H = 64 + (len(rows) * 42 + 16 if rows else 0)
    win = Win(W, H, s, dark=True, radius=16)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=(38, 38, 40, 238))
    cx, cy, r = win.px(34), win.px(31), win.px(10)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(200, 200, 205, 255), width=max(1, win.px(2.6)))
    d.line((cx + r * 0.7, cy + r * 0.7, cx + r * 1.6, cy + r * 1.6), fill=(200, 200, 205, 255), width=max(1, win.px(2.6)))
    q = card.get("title", "")
    caret = "▌" in q
    q = q.replace("▌", "")
    win.text(62, 32, q, "reg", 28, (245, 245, 247, 255), anchor="lm")
    if caret:
        f = win.font("reg", 28)
        x = win.px(62) + f.getlength(q) + win.px(3)
        d.rectangle((x, win.px(16), x + win.px(2.5), win.px(48)), fill=(10, 132, 255, 255))
    if rows:
        d.line((0, win.px(64), win.w, win.px(64)), fill=(70, 70, 74, 255), width=max(1, win.px(1)))
        y = 72
        for k, t in enumerate(rows):
            if k == 0 and not t.startswith("(") and not t.startswith("（"):
                d.rounded_rectangle(
                    (win.px(8), win.px(y), win.w - win.px(8), win.px(y + 38)),
                    win.px(7),
                    fill=(10, 100, 220, 255),
                )
            win.text(26, y + 19, t, "reg", 20, (235, 235, 240, 255), anchor="lm")
            y += 42
    return win.finish()


def alert_window(card: dict[str, Any], s: float) -> Image.Image:
    W = 440
    tmp = Win(W, 10, s)
    title_l = wrap_text(card.get("title", "").replace("⚠", "").strip(), tmp.font("bold", 22), tmp.px(W - 60))
    rows = card.get("lines", [])
    H = 30 + 64 + 16 + len(title_l) * 32 + 10 + len(rows) * 30 + 24 + 44 + 20
    win = Win(W, H, s, radius=18)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=(246, 246, 246, 250))
    cx, top = win.px(W / 2), win.px(30)
    sz = win.px(64)
    d.polygon([(cx, top), (cx + sz * 0.56, top + sz * 0.92), (cx - sz * 0.56, top + sz * 0.92)], fill=(255, 196, 0, 255))
    d.text((cx, top + sz * 0.6), "!", font=win.font("bold", 34), fill=(40, 40, 40, 255), anchor="mm")
    y = 30 + 64 + 16
    for t in title_l:
        win.text(W / 2, y, t, "bold", 22, (25, 25, 25, 255), anchor="ma")
        y += 32
    y += 10
    for t in rows:
        win.text(W / 2, y, t, "mono" if any(c.isdigit() for c in t) else "reg", 17, (70, 70, 74, 255), anchor="ma")
        y += 30
    y += 24
    d.rounded_rectangle((win.px(24), win.px(y), win.w - win.px(24), win.px(y + 40)), win.px(9), fill=(10, 122, 255, 255))
    win.text(W / 2, y + 20, card.get("button", "OK"), "bold", 18, (255, 255, 255, 255), anchor="mm")
    return win.finish()


def terminal_window(card: dict[str, Any], s: float, title: str = "terminal") -> Image.Image:
    W = 560
    rows = [card.get("title", "")] + card.get("lines", [])
    H = 34 + 18 + len(rows) * 30 + 24
    win = Win(W, H, s, dark=True, radius=12)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=(24, 24, 26, 242))
    d.rectangle((0, 0, win.w, win.px(34)), fill=(52, 52, 56, 255))
    _traffic(win, 17, 18)
    win.text(W / 2, 17, card.get("window_title", title), "reg", 14, (190, 190, 196, 255), anchor="mm")
    y = 34 + 18
    for k, t in enumerate(rows):
        col = (120, 230, 160, 255) if k == 0 else (220, 220, 225, 255)
        win.text(20, y, ("$ " if k == 0 else "  ") + t, "mono", 18, col)
        y += 30
    return win.finish()


def _draw_rich(win: Win, x: float, y: float, text: str, size: int, color, width: float) -> float:
    """Draw text where runs of `█` become solid censor bars; returns new unscaled y."""
    f = win.font("reg", size)
    lh = size * 1.42
    for para in text.split("\n"):
        lines = wrap_text(para, f, win.px(width)) if para else [""]
        for ln in lines:
            cx = win.px(x)
            for part in re.split(r"(█+)", ln):
                if not part:
                    continue
                if part.startswith("█"):
                    w = f.getlength("M" * len(part)) * 0.85
                    win.d.rounded_rectangle(
                        (cx, win.px(y + size * 0.18), cx + w, win.px(y + size * 1.12)),
                        win.px(4),
                        fill=(58, 62, 72, 255),
                    )
                    cx += w
                else:
                    win.d.text((cx, win.px(y)), part, font=f, fill=color)
                    cx += f.getlength(part)
            y += lh
    return y


def comment_card(card: dict[str, Any], s: float, header: str = "COMMENTS", img_dir: Path | None = None) -> Image.Image:
    W, pad = 920, 28
    tmp = Win(W, 10, s)
    f26, f20 = tmp.font("reg", 26), tmp.font("reg", 20)
    n_main = sum(len(wrap_text(p, f26, tmp.px(W - 2 * pad))) if p else 1 for p in card.get("text", "").split("\n"))
    trans = card.get("translation", "")
    n_tr = len(wrap_text(trans, f20, tmp.px(W - 2 * pad - 80))) if trans else 0
    img = None
    if card.get("img") and img_dir and (img_dir / card["img"]).exists():
        img = Image.open(img_dir / card["img"]).convert("RGBA")
        mh, mw = int(280 * s), int((W - 2 * pad) * s)
        ratio = min(mh / img.height, mw / img.width)
        img = img.resize((max(1, int(img.width * ratio)), max(1, int(img.height * ratio))), Image.LANCZOS)
    H = (
        52 + 44 + (24 if card.get("reply_to") else 0)
        + int(n_main * 26 * 1.42)
        + (14 + int(n_tr * 20 * 1.42) if n_tr else 0)
        + ((img.height / s + 16) if img is not None else 0)
        + (34 if card.get("meta") else 0)
        + pad
    )
    win = Win(W, int(H), s, dark=True, radius=14)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=PANEL)
    d.rectangle((0, 0, win.w, win.px(6)), fill=TEAL)
    win.text(pad, 18, card.get("header", header), "reg", 18, GRAY)
    user = card.get("user", "Viewer")
    cx, cy, r = win.px(pad + 18), win.px(52 + 16), win.px(18)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(38, 70, 78, 255))
    d.text((cx, cy), user[0], font=win.font("bold", 18), fill=WHITE, anchor="mm")
    win.text(pad + 46, 52 + 16, user, "bold", 24, TEAL, anchor="lm")
    if card.get("badge"):
        bx = win.px(pad + 46) + win.font("bold", 24).getlength(user) + win.px(10)
        badge_txt = str(card["badge"])
        bw = max(win.px(38), int(win.font("bold", 14).getlength(badge_txt) + win.px(16)))
        d.rounded_rectangle((bx, win.px(56), bx + bw, win.px(80)), win.px(5), fill=(251, 114, 153, 255))
        d.text((bx + bw / 2, win.px(68)), badge_txt, font=win.font("bold", 14), fill=WHITE, anchor="mm")
    y0 = 52 + 44
    y = y0
    if card.get("reply_to"):
        win.text(pad, y - 4, f"@{card['reply_to']}", "reg", 18, GRAY)
        y += 24
    y = _draw_rich(win, pad, y, card.get("text", ""), 26, WHITE, W - 2 * pad)
    if card.get("mosaic"):
        box = (win.px(pad - 6), win.px(y0 - 4), win.w - win.px(pad - 6), win.px(y + 2))
        reg = win.img.crop(box)
        bs = max(4, win.px(14))
        small = reg.resize((max(1, reg.width // bs), max(1, reg.height // bs)), Image.BILINEAR)
        win.img.paste(small.resize(reg.size, Image.NEAREST), box[:2])
        win.d = d = ImageDraw.Draw(win.img)
        label = card.get("mosaic_label", "SPOILER")
        lf = win.font("bold", 22)
        lw = lf.getlength(label)
        mx, my = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        d.rounded_rectangle(
            (mx - lw / 2 - win.px(14), my - win.px(20), mx + lw / 2 + win.px(14), my + win.px(20)),
            win.px(6),
            fill=(20, 10, 12, 235),
            outline=RED,
            width=max(1, win.px(2)),
        )
        d.text((mx, my), label, font=lf, fill=RED, anchor="mm")
    if trans:
        y += 14
        tl = card.get("translation_label", "TL")
        d.rounded_rectangle(
            (win.px(pad), win.px(y + 2), win.px(pad + 64), win.px(y + 26)),
            win.px(5),
            outline=(110, 118, 130, 255),
            width=max(1, int(1.2 * s)),
        )
        win.text(pad + 32, y + 14, tl, "reg", 13, GRAY, anchor="mm")
        y = _draw_rich(win, pad + 80, y, trans, 20, (190, 198, 210, 255), W - 2 * pad - 80)
    if img is not None:
        y += 16
        win.img.alpha_composite(img, (win.px(pad), win.px(y)))
        y += img.height / s
    if card.get("meta"):
        y += 12
        win.text(pad, y, str(card["meta"]), "reg", 18, GRAY)
    return win.finish()


def image_window(image_path: Path, s: float, title: str | None = None) -> Image.Image:
    """Wrap any user-supplied PNG/JPG in a dark framed popup window."""
    src = Image.open(image_path).convert("RGBA")
    max_w, max_h = 480, 340
    ratio = min(max_w / max(1, src.width), max_h / max(1, src.height), 1.0)
    rw, rh = max(1, int(src.width * ratio)), max(1, int(src.height * ratio))
    W, H = max(260, rw + 28), rh + 54
    win = Win(W, H, s, dark=True, radius=14)
    d = win.d
    d.rectangle((0, 0, win.w, win.h), fill=PANEL)
    d.rectangle((0, 0, win.w, win.px(6)), fill=TEAL)
    win.text(16, 16, f"IMAGE / {title or image_path.name}", "reg", 14, GRAY)
    scaled = src.resize((win.px(rw), win.px(rh)), Image.LANCZOS)
    win.img.alpha_composite(scaled, (win.px((W - rw) / 2), win.px(40)))
    return win.finish()


def render_card_image(
    card: dict[str, Any],
    s: float = 1.0,
    header: str = "INFO / REFERENCE",
    terminal_title: str = "terminal",
    img_dir: Path | None = None,
) -> Image.Image:
    """Render a card dictionary to a PIL RGBA image based on `card['style']`."""
    style = card.get("style", "panel")
    if style == "browser":
        return browser_window(card, s)
    if style == "spotlight":
        return spotlight_window(card, s)
    if style == "alert":
        return alert_window(card, s)
    if style == "terminal":
        return terminal_window(card, s, title=terminal_title)
    if style == "comment":
        return comment_card(card, s, header=header, img_dir=img_dir)
    return panel_card(card, s, header=header)


def _cached_card(
    card: dict[str, Any],
    s: float,
    out_dir: Path,
    header: str,
    terminal_title: str,
    img_dir: Path | None,
) -> Path:
    source = (img_dir or Path.cwd()) / card["img"] if card.get("img") else None
    content = storage.digest(source) if source and source.is_file() else None
    key = hashlib.sha1(
        json.dumps([card, s, header, terminal_title, content], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:14]
    p = out_dir / f"win_{key}.png"
    if not p.exists():
        img = render_card_image(card, s, header=header, terminal_title=terminal_title, img_dir=img_dir)
        tmp = storage.temporary(p)
        img.save(tmp)
        tmp.replace(p)
    return p


def build_window_layers(
    cache_dir: Path,
    cards: list[dict[str, Any]],
    timeline: dict[str, Any] | None = None,
    cues: dict[str, Any] | None = None,
    s: float = 1.0,
    gap: float = 25.0,
    header: str = "INFO / REFERENCE",
    terminal_title: str = "terminal",
    img_dir: Path | None = None,
    t_shift: float = 0.0,
) -> list[dict[str, Any]]:
    """Resolve card timings and render cascading overlay PNG layers.

    Each card accepts either:
      - cue-anchored timing: `"from": "<cue_id>"` (optional `"to": "<cue_id>"`)
      - explicit timestamps: `"at": 1.0, "end": 4.0` (or `"a"` / `"b"`)
    """
    out_dir = Path(cache_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    at_map: dict[str, tuple[float, float]] = {}
    if timeline and cues:
        for e in timeline.get("cues", []):
            base = e["cue_id"].split("#")[0]
            c = cues.get(base) or cues.get(e["cue_id"]) or {}
            span = (float(e["at"]), float(e["at"]) + float(c.get("dur") or c.get("silent_dur") or 2.0))
            at_map[base] = span
            at_map[base.split("/")[-1]] = span

    timed: list[tuple[float, float, dict[str, Any]]] = []
    for k in cards:
        if "a" in k and "b" in k:
            timed.append((float(k["a"]) - t_shift, float(k["b"]) - t_shift, k))
        elif "at" in k and "end" in k:
            timed.append((float(k["at"]) - t_shift, float(k["end"]) - t_shift, k))
        elif k.get("from") in at_map:
            f = at_map[k["from"]]
            t = at_map.get(k.get("to") or k["from"]) or f
            timed.append((f[0] - t_shift, t[1] + 0.3 - t_shift, k))

    timed.sort(key=lambda x: x[0])
    sessions: list[list[tuple[float, float, dict[str, Any]]]] = []
    cur: list[tuple[float, float, dict[str, Any]]] = []
    for item in timed:
        if cur and (item[0] - max(x[1] for x in cur) > gap or cur[-1][2].get("close_session")):
            sessions.append(cur)
            cur = []
        cur.append(item)
    if cur:
        sessions.append(cur)

    res: list[dict[str, Any]] = []
    for sess in sessions:
        end = max(b for _, b, _ in sess) + 0.6
        n = 0
        for i, (a, b, k) in enumerate(sess):
            style = k.get("style", "panel")
            p = _cached_card(k, s, out_dir, header, terminal_title, img_dir)
            with Image.open(p) as image:
                w, h = image.size
            m = int(SHADOW * s)
            last = i == len(sess) - 1
            if style in ("spotlight", "alert") or k.get("kind") in ("input", "alert"):
                x = int((760 - (n % 5) * 44 - 30) * s) - m
                y = int((72 + (n % 5) * 38 + 40) * s) - m
                nb = sess[i + 1][0] if not last else b
                res.append({"png": str(p), "x": x, "y": y, "a": a, "b": max(b, nb) if style == "spotlight" else b, "z": 60 + i})
                continue
            bx = float(k.get("x", 800 - (n % 5) * 44)) * s
            by = float(k.get("y", 72 + (n % 5) * 38)) * s
            n += 1
            x, y = int(bx) - m, int(by) - m
            ymax = int(SAFE_BOTTOM * s) - h + m
            y = max(int(52 * s) - m, min(y, ymax))
            stay = end if style != "terminal" or not last else b
            if k.get("stay") == "until_next":
                nxt = [
                    a2 for a2, _, k2 in sess[i + 1:]
                    if k2.get("style", "panel") not in ("spotlight", "alert") and k2.get("stay") == "until_next"
                ]
                stay = min(end, nxt[0] + 0.3) if nxt else stay
            res.append({"png": str(p), "x": x, "y": y, "a": a, "b": stay, "z": 10 + i})
            if k.get("image"):
                img_path = Path(k["image"])
                if not img_path.is_absolute() and img_dir:
                    img_path = img_dir / img_path
                if img_path.exists():
                    ik = hashlib.sha1(json.dumps([str(img_path), storage.digest(img_path), s, k.get("image_title")], sort_keys=True).encode()).hexdigest()[:14]
                    ip = out_dir / f"img_{ik}.png"
                    if not ip.exists():
                        tmp = storage.temporary(ip)
                        image_window(img_path, s, title=k.get("image_title")).save(tmp)
                        tmp.replace(ip)
                    with Image.open(ip) as image:
                        iw, ih = image.size
                    ix = max(int((GAME_RECT[0] + 20) * s) - m, x - iw + int(16 * s) + 2 * m)
                    iy = min(y + int(60 * s), int(SAFE_BOTTOM * s) - ih + m)
                    res.append({"png": str(ip), "x": ix, "y": iy, "a": a + 0.4, "b": stay, "z": 11 + i})

    res.sort(key=lambda r: (r["z"], r["a"]))
    return res
