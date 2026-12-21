"""Small deterministic pixel-art scene for the offline example."""

import math
import random
import subprocess

from PIL import Image, ImageDraw


def frame(t):
    rng = random.Random(37)
    im = Image.new("RGB", (480, 270))
    d = ImageDraw.Draw(im)
    for start, end, a, b in [
        (0, 100, (24, 23, 68), (127, 92, 176)),
        (100, 175, (127, 92, 176), (255, 160, 113)),
        (175, 270, (74, 73, 138), (16, 20, 54)),
    ]:
        for y in range(start, end):
            color = tuple(int(i + (j - i) * (y - start) / (end - start)) for i, j in zip(a, b))
            d.line((0, y, 479, y), color)
    for i in range(120):
        x, y = rng.randrange(480), rng.randrange(112)
        if math.sin(i + t * 2) > 0.94:
            d.line((x, y - 2, x, y + 2), "#fbdaba")
            d.line((x - 1, y, x + 1, y), "#fbdaba")
        d.point((x, y), "white")
    d.ellipse((91, 49, 164, 122), "#ffdfaa")
    d.ellipse((96, 54, 159, 117), "#fff4cf")
    for i in range(22):
        x = int((rng.randrange(600) + t * 4) % 600) - 80
        y = rng.randrange(86, 150)
        d.rectangle((x, y, x + rng.randrange(12, 86), y + 1), "#fcb698")
    for layer, color in enumerate(["#80518b", "#503b77", "#322c61"]):
        for x in range(480):
            top = int(
                145 + layer * 10 + 7 * math.sin(x / 22 + layer) + 4 * math.sin(x / 9) + rng.random() * 2
            )
            d.line((x, top, x, 176), color)
    for i in range(78):
        x = rng.randrange(480)
        d.rectangle((x, 171, x + 1, 172), "#ffd19d")
    for i in range(640):
        y = rng.randrange(178, 270)
        x = int((rng.randrange(480) + math.sin(t * 3 + i) * 4) % 480)
        color = "#ffcb91" if abs(x - 127) < rng.randrange(5, 38) else "#6864a4"
        d.line((x, y, x + rng.randrange(1, 11), y), color)
    # The beacon sweeps across the bay.
    beam = Image.new("RGBA", im.size)
    y = int(115 + 21 * math.cos(t * 2))
    ImageDraw.Draw(beam).polygon([(333, 103), (30, y - 25), (30, y + 22)], (255, 230, 161, 49))
    im.paste(beam, mask=beam)
    d.polygon([(260, 202), (294, 188), (318, 168), (358, 165), (410, 198), (448, 207)], "#191735")
    d.polygon([(316, 174), (325, 113), (341, 113), (350, 174)], "#ffbf9b")
    d.polygon([(333, 113), (341, 113), (350, 174), (333, 174)], "#934967")
    for y in [124, 150]:
        d.rectangle((323 if y == 124 else 320, y, 343 if y == 124 else 346, y + 9), "#bc4258")
    d.rectangle((321, 110, 345, 115), "#302044")
    d.rectangle((325, 97, 341, 109), "#ffad54")
    d.rectangle((328, 98, 338, 108), "#fffcd1")
    d.polygon([(319, 97), (333, 86), (347, 97)], "#372040")
    d.line((333, 79, 333, 91), "#372040")
    d.rectangle((350, 158, 371, 180), "#a45669")
    d.polygon([(346, 158), (360, 145), (375, 158)], "#291933")
    d.rectangle((355, 163, 362, 168), "#ffe799")
    x, y = int(40 + 32 * t), int(222 + 2 * math.sin(4 * t))
    d.polygon([(x - 21, y), (x + 23, y), (x + 15, y + 7), (x - 14, y + 7)], "#110f2b")
    d.line((x, y, x, y - 40), "#242042")
    d.polygon([(x + 2, y - 39), (x + 2, y - 4), (x + 19, y - 4)], "#ffe1b9")
    d.polygon([(x - 2, y - 30), (x - 2, y - 4), (x - 16, y - 4)], "#e78479")
    return im


def render(path):
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "480x270",
        "-r",
        "15",
        "-i",
        "-",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=220:sample_rate=48000:duration=6",
        "-vf",
        "scale=1280:720:flags=neighbor,fps=30",
        "-af",
        "volume=0.06",
        "-ac",
        "2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(path),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as process:
        with process.stdin as pipe:
            for i in range(90):
                pipe.write(frame(i / 15).tobytes())
        if process.wait():
            raise subprocess.CalledProcessError(process.returncode, cmd)
