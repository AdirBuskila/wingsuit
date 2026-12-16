"""PDFCraft: not written yet. Nothing is on its list, so everything is refused."""
from __future__ import annotations

from .base import Craft


class PDFCraft(Craft):
    EXE, NAME, TESTED = "pdfcraft", "PDFCraft", ""
    LABEL = "pdfcraft-control-v1"
    THING = "a PDF"
    INVITE = "Let Wingsuit work on PDFs in PDFCraft?"
    TOOL = {"name": "pdf", "description": "Not ready yet.", "input_schema": {"type": "object", "properties": {}}}

    def describe(self) -> str:
        return "PDFCraft is open, but Wingsuit can't edit in it yet."
