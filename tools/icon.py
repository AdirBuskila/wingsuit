"""Draws every picture of the Wingsuit logo from the same 3D model that flies in the app.

Usage: python -m tools.icon [--sheet]
"""
from __future__ import annotations

import io
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication

from wingsuit.flyer3d import Pose, Renderer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets"
CREAM = (255, 244, 230)


def pose(**more) -> Pose:
    """The logo's pose: climbing to the upper right, one wing nearer to you, a little light inside."""
    return Pose(**{"heading": math.radians(30), "roll": -0.24, "pitch": -0.20, "flap": 0.05, "cells": [0.12, 0.06, 0.0, 0.0, 0.0],
                   "puff": [0.3] * 5, "glow": (1.0, 0.90, 0.66), **more})


def picture(pen: Renderer, width: int, p: Pose, height: int = 0) -> Image.Image:
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    pen.draw(width, p, height).save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def icon(pen: Renderer, size: int) -> Image.Image:
    # In the tray and the taskbar the flyer fills more of the tile, so it stays readable.
    zoom, shift = (0.98, (-0.01, 0.04)) if size <= 32 else (0.90, (-0.005, 0.03)) if size <= 64 else (0.80, (0.0, 0.03))
    big = max(512, size * 4)
    im = picture(pen, big, pose(tile=True, zoom=zoom, shift=shift))
    mask = Image.new("L", (big * 2, big * 2))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big * 2 - 1, big * 2 - 1), radius=big * 2 * 116 // 512, fill=255)
    im.putalpha(mask.resize((big, big), Image.LANCZOS))
    return im.resize((size, size), Image.LANCZOS)


def mark(pen: Renderer) -> str:
    """The flat one-colour logo: the model's own outline, for places a 3D picture can't go."""
    size = 1024
    zoom, lean = 0.86, math.radians(30)
    im = picture(pen, size, pose(zoom=zoom, heading=lean, roll=0, pitch=0, flap=0, outline=0)).getchannel("A")
    # The helmet is its own circle, with a gap under it, so the head stays clear at any size.
    r, cx, cy = 0.205 * zoom * 512, 512 + 0.655 * zoom * 512 * math.sin(lean), 512 - 0.655 * zoom * 512 * math.cos(lean)
    ImageDraw.Draw(im).ellipse((cx - r - 30, cy - r - 30, cx + r + 30, cy + r + 30), fill=0)
    alpha = im.load()
    # The outline of the filled shape, walked as a closed loop (Moore neighbours).
    inside = lambda x, y: 0 <= x < size and 0 <= y < size and alpha[x, y] > 127
    start = next((x, y) for y in range(size) for x in range(size) if inside(x, y))
    ring = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
    at, way, loop = start, 0, []
    while not loop or at != start:
        loop.append(at)
        for turn in range(8):
            k = (way + 6 + turn) % 8
            if inside(at[0] + ring[k][0], at[1] + ring[k][1]):
                at, way = (at[0] + ring[k][0], at[1] + ring[k][1]), k
                break
    n, w = len(loop), 5
    smooth = [(sum(loop[(i + j) % n][0] for j in range(-w, w + 1)) / (2 * w + 1) / 2,
               sum(loop[(i + j) % n][1] for j in range(-w, w + 1)) / (2 * w + 1) / 2) for i in range(0, n, 9)]
    mid = lambda a, b: f"{(a[0] + b[0]) / 2:.1f} {(a[1] + b[1]) / 2:.1f}"
    m = len(smooth)
    path = f"M{mid(smooth[-1], smooth[0])}" + "".join(
        f"Q{a[0]:.1f} {a[1]:.1f} {mid(a, smooth[(i + 1) % m])}" for i, a in enumerate(smooth)) + "Z"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><title>Wingsuit</title>'
            f'<g fill="#FF7A1F"><circle cx="{cx / 2:.1f}" cy="{cy / 2:.1f}" r="{r / 2:.1f}"/><path d="{path}"/></g></svg>\n')


def social(pen: Renderer) -> Image.Image:
    im = picture(pen, 2560, pose(tile=True, zoom=0.78, shift=(-1.02, 0.06)), 1280)
    d = ImageDraw.Draw(im)
    bold, text = (ImageFont.truetype(f"C:/Windows/Fonts/{name}", size) for name, size in (("seguisb.ttf", 236), ("segoeui.ttf", 84)))
    d.text((1180, 360), "Wingsuit", CREAM, bold)
    d.text((1192, 662), "Control Windows with your voice.", CREAM, text)
    d.text((1192, 772), "Free and open source.", CREAM, text)
    return im.convert("RGB").resize((1280, 640), Image.LANCZOS)


def main() -> None:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # kept in a name, or Qt shuts down
    pen = Renderer()
    sizes = (256, 128, 64, 48, 32, 24, 16)
    frames = [icon(pen, s) for s in sizes]
    if "--sheet" in sys.argv:
        sheet, x = Image.new("RGB", (1120, 560), "#777"), 20
        for im in frames:
            sheet.paste(im, (x, 20), im)
            x += im.width + 20
        for i, im in enumerate(frames[3:]):
            zoomed = im.resize((240, 240), Image.NEAREST)
            sheet.paste(zoomed, (20 + i * 270, 300), zoomed)
        sheet.save(OUT / "sheet.png")
        return
    icon(pen, 1024).save(OUT / "icon.png", optimize=True)
    frames[0].save(OUT / "wingsuit.ico", sizes=[(s, s) for s in sizes], append_images=frames[1:])
    (OUT / "icon.svg").write_text(mark(pen), "utf-8")
    social(pen).save(OUT / "social.png", optimize=True)
    picture(pen, 396, pose(heading=0, zoom=0.85, flap=0)).save(ROOT / "wingsuit" / "flyer.png", optimize=True)
    app.processEvents()


if __name__ == "__main__":
    main()
