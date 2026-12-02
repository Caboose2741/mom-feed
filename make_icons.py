"""Draws the app icons (navy square, gold star) into static/. Standard library only.
Run once: python make_icons.py
"""
import math
import struct
import zlib
from pathlib import Path

NAVY = (31, 58, 95)
GOLD = (232, 169, 59)
WHITE = (255, 255, 255)


def star(cx, cy, r_out, r_in):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = r_out if i % 2 == 0 else r_in
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def inside(x, y, poly):
    c = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            c = not c
        j = i
    return c


def draw(size, scale, rounded, transparent=False):
    """scale: star size relative to icon (smaller for maskable safe zone).
    transparent: only the star, no background (Android adaptive-icon foreground)."""
    poly = star(size / 2, size * 0.52, size * 0.36 * scale, size * 0.15 * scale)
    radius = size * 0.2 if rounded else 0
    ss = 3  # supersampling for smooth edges
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            star_hits = bg_hits = 0
            for sy in range(ss):
                for sx in range(ss):
                    px, py = x + (sx + .5) / ss, y + (sy + .5) / ss
                    dx = max(radius - px, 0, px - (size - radius))
                    dy = max(radius - py, 0, py - (size - radius))
                    if radius and dx * dx + dy * dy > radius * radius:
                        continue
                    bg_hits += 1
                    if inside(px, py, poly):
                        star_hits += 1
            n = ss * ss
            if transparent:
                row += bytes(list(GOLD) + [round(255 * star_hits / n)])
                continue
            a = bg_hits / n
            t = star_hits / max(bg_hits, 1)
            rgb = [round(NAVY[k] * (1 - t) + GOLD[k] * t) for k in range(3)]
            row += bytes(rgb + [round(255 * a)])
        rows.append(bytes(row))
    return png(size, size, b"".join(rows))


def png(w, h, raw):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


out = Path(__file__).parent / "static"
out.mkdir(exist_ok=True)
(out / "icon-192.png").write_bytes(draw(192, 1.0, True))
(out / "icon-512.png").write_bytes(draw(512, 1.0, True))
(out / "icon-maskable-512.png").write_bytes(draw(512, 0.75, False))
(out / "apple-touch-icon.png").write_bytes(draw(180, 1.0, False))
print("icons written to static/")

# Android launcher icons
res = Path(__file__).parent / "android" / "app" / "src" / "main" / "res"
for dpi, px in {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}.items():
    d = res / f"mipmap-{dpi}"
    d.mkdir(parents=True, exist_ok=True)
    (d / "ic_launcher.png").write_bytes(draw(px, 1.0, True))
    # Adaptive foreground is 108dp; the star must sit inside the middle 66dp.
    (d / "ic_launcher_foreground.png").write_bytes(draw(px * 108 // 48, 0.62, False, transparent=True))
any_dir = res / "mipmap-anydpi-v26"
any_dir.mkdir(parents=True, exist_ok=True)
(any_dir / "ic_launcher.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
    '    <background android:drawable="@color/ic_launcher_background" />\n'
    '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
    '</adaptive-icon>\n', encoding="utf-8")
values = res / "values"
values.mkdir(parents=True, exist_ok=True)
(values / "ic_launcher_background.xml").write_text(
    '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
    '    <color name="ic_launcher_background">#1F3A5F</color>\n</resources>\n', encoding="utf-8")
print("Android icons written to android/app/src/main/res/")
