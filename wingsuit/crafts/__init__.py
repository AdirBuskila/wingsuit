"""Apps from the ArtCraft suite, driven through their own commands instead of clicks.

Each app has one module that holds its phrases, its reviewed commands and its brakes.
channel.py is what they share. To add an app, copy photocraft.py and list it here.
"""
from __future__ import annotations

from . import photocraft

ADAPTERS = {photocraft.EXE: photocraft}


def parse(text: str, exe: str) -> list[dict] | None:
    """Steps for a sentence that belongs to the app in front, or None."""
    app = ADAPTERS.get(exe)
    return app.parse(text) if app else None
