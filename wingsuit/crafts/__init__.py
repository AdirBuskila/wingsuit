"""Apps from the ArtCraft suite, driven through their own commands instead of clicks.

Each app is one module with one subclass of base.Craft: its phrases, its reviewed commands and its
brakes. channel.py talks to the app, base.py is what the apps share. A new app is a module and a
line in APPS; the rest of Wingsuit goes through APPS and knows no app by name.
"""
from __future__ import annotations

import re

from .base import Craft
from .filmcraft import FilmCraft
from .gridcraft import GridCraft
from .pdfcraft import PDFCraft
from .photocraft import PhotoCraft

APPS: dict[str, type[Craft]] = {app.EXE: app for app in (PhotoCraft, PDFCraft, FilmCraft, GridCraft)}


# What the speech model makes of some of these sentences. Tried only when a sentence means nothing as it was heard.
_MISHEARD = [(re.compile(a, re.I), b) for a, b in (
    (r"^(export|save)( it| this)? is ", r"\1\2 as "), (r"^at (an?|the) (title|caption|total|transition|column|page|blank|note)\b", r"add \1 \2"),
    (r"^(?:blit|splits?|spit|split it) here$", "split here"), (r"^undue( that| it)?$", r"undo\1"), (r"^rotate page is ", "rotate pages "),
    (r"^(put .+) and ([a-z] \w+|[a-z]\d+)$", r"\1 in \2"),
)]


def parse(text: str, exe: str) -> list[dict] | None:
    """Steps for a sentence that belongs to the app in front, or None."""
    app = APPS.get(exe)
    if not app:
        return None
    if exe == "gridcraft":
        text = re.sub(r"\b(only|the|all|hide|many) rose\b(?= where|$)", r"\1 rows", text, flags=re.I)
    steps = app.parse(text)
    if not steps:
        again = text.strip().rstrip(".!? ")
        for heard, meant in _MISHEARD:
            again = heard.sub(meant, again)
        steps = app.parse(again) if again != text.strip().rstrip(".!? ") else None
    return [{**s, "app": exe} if s["do"] == "craft" else s for s in steps] if steps else None


def by_tool(name: str) -> type[Craft] | None:
    """The app whose tool Claude called."""
    return next((app for app in APPS.values() if app.TOOL["name"] == name), None)
