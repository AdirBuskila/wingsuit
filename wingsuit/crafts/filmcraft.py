"""FilmCraft: not written yet. Nothing is on its list, so everything is refused."""
from __future__ import annotations

from .base import Craft


class FilmCraft(Craft):
    EXE, NAME, TESTED = "filmcraft", "FilmCraft", ""
    LABEL = "filmcraft-control-v1"
    THING = "a project"
    INVITE = "Let Wingsuit edit videos in FilmCraft?"
    TOOL = {"name": "film", "description": "Not ready yet.", "input_schema": {"type": "object", "properties": {}}}

    def describe(self) -> str:
        return "FilmCraft is open, but Wingsuit can't edit in it yet."
