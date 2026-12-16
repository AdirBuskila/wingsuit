"""GridCraft: not written yet. Nothing is on its list, so everything is refused."""
from __future__ import annotations

from .base import Craft


class GridCraft(Craft):
    EXE, NAME, TESTED = "gridcraft", "GridCraft", ""
    LABEL = "gridcraft-control-v1"
    THING = "a spreadsheet"
    INVITE = "Let Wingsuit edit spreadsheets in GridCraft?"
    TOOL = {"name": "sheet", "description": "Not ready yet.", "input_schema": {"type": "object", "properties": {}}}

    def describe(self) -> str:
        return "GridCraft is open, but Wingsuit can't edit in it yet."
