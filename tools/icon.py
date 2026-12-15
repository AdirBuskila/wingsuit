"""Draws the Wingsuit icon: a flyer in a wingsuit whose wings are a sound wave.

The bars are the same ones that move in the flyer while you talk.
Usage: python -m tools.icon [--sheet]
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

OUT = Path(__file__).resolve().parent.parent / "assets"

# (x offset from centre, top, bottom) on a 512 grid: torso, legs, then wings swept back.
BODY = [(0, 168, 318), (44, 180, 432), (88, 208, 366), (132, 244, 344), (176, 284, 346), (218, 322, 352)]
TILT = 24  # degrees, nose toward the upper right
# At tray size thin gaps blur into mush, so use fewer, fatter bars.
BODY_SMALL = [(0, 170, 300), (68, 190, 440), (136, 250, 372), (202, 312, 376)]


def svg(style: str = "dusk", small: bool = False) -> str:
    sky = {
        "dusk": '<linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#0F2747"/>'
                '<stop offset=".58" stop-color="#2F6FA8"/><stop offset="1" stop-color="#FFB35C"/></linearGradient>',
        "ink": '<linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1A212C"/>'
               '<stop offset="1" stop-color="#0D1016"/></linearGradient>',
        "day": '<linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2E8FE6"/>'
               '<stop offset="1" stop-color="#9AD6FF"/></linearGradient>',
    }[style]
    flyer = {"dusk": "#FFF6E9", "ink": "#FFAA48", "day": "#FFFFFF"}[style]
    bars, w, r, cy = (BODY_SMALL, 46, 45, 98) if small else (BODY, 30, 35, 112)
    parts = []
    for dx, top, bottom in bars:
        for x in sorted({256 - dx, 256 + dx}):
            parts.append(f'<rect x="{x - w / 2}" y="{top}" width="{w}" height="{bottom - top}" rx="{w / 2}"/>')
    sun = '<circle cx="106" cy="560" r="150" fill="#FFE0A8" opacity=".75"/>' if style == "dusk" else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512"><defs>{sky}'
            f'<clipPath id="c"><rect width="512" height="512" rx="116"/></clipPath></defs>'
            f'<g clip-path="url(#c)"><rect width="512" height="512" fill="url(#s)"/>{sun}</g>'
            f'<g fill="{flyer}" transform="rotate({TILT} 256 262) translate(256 262) scale(.9) translate(-256 -268)">'
            f'<circle cx="256" cy="{cy}" r="{r}"/>{"".join(parts)}</g></svg>')


def render(source: str, size: int) -> Image.Image:
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(source.encode())).render(p)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    im = Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")
    # Qt ignores the SVG clip path, so round the corners here, drawn large for smooth edges.
    mask = Image.new("L", (size * 8, size * 8))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * 8 - 1, size * 8 - 1), radius=size * 8 * 116 // 512, fill=255)
    im.putalpha(mask.resize((size, size), Image.LANCZOS))
    return im


def main() -> None:
    QGuiApplication.instance() or QGuiApplication(sys.argv)
    OUT.mkdir(exist_ok=True)
    if "--sheet" in sys.argv:
        sheet = Image.new("RGB", (980, 900), "#777")
        for row, style in enumerate(("dusk", "ink", "day")):
            x = 20
            for size in (256, 128, 64, 48, 32, 24, 16):
                im = render(svg(style, size <= 48), size)
                sheet.paste(im, (x, 20 + row * 290), im)
                x += size + 24
            zoom = render(svg(style, True), 16).resize((128, 128), Image.NEAREST)
            sheet.paste(zoom, (x, 20 + row * 290), zoom)
        sheet.save(OUT / "sheet.png")
        return
    (OUT / "icon.svg").write_text(svg(), "utf-8")
    render(svg(), 512).save(OUT / "icon.png")
    sizes = (256, 128, 64, 48, 32, 24, 16)
    frames = [render(svg(small=s <= 48), s) for s in sizes]
    frames[0].save(OUT / "wingsuit.ico", sizes=[(s, s) for s in sizes], append_images=frames[1:])


if __name__ == "__main__":
    main()
