"""Apps from the ArtCraft suite, driven through their own commands instead of clicks.

Each app is one module with one subclass of base.Craft: its phrases, its reviewed commands and its
brakes. channel.py talks to the app, base.py is what the apps share. A new app is a module and a
line in APPS; the rest of Wingsuit goes through APPS and knows no app by name.
"""
from __future__ import annotations

from .base import Craft
from .filmcraft import FilmCraft
from .gridcraft import GridCraft
from .pdfcraft import PDFCraft
from .photocraft import PhotoCraft

APPS: dict[str, type[Craft]] = {app.EXE: app for app in (PhotoCraft, PDFCraft, FilmCraft, GridCraft)}


def parse(text: str, exe: str) -> list[dict] | None:
    """Steps for a sentence that belongs to the app in front, or None."""
    app = APPS.get(exe)
    steps = app.parse(text) if app else None
    return [{**s, "app": exe} if s["do"] == "craft" else s for s in steps] if steps else None


def by_tool(name: str) -> type[Craft] | None:
    """The app whose tool Claude called."""
    return next((app for app in APPS.values() if app.TOOL["name"] == name), None)
