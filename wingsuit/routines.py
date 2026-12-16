"""The user's own commands: "When I say good morning, open Gmail and set the volume to 40."

What is kept is the instruction in the user's words, not a list of clicks. It runs like any other
request, so everything that asks first still asks. Only the voice and "Type a command" can teach one:
Claude has no tool for it, so nothing on a web page can.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

from rapidfuzz import fuzz

from . import early, reflex

_HEAD = re.compile(r"^(?:from now on,? )?(?:when|whenever|every ?time|each time|if) i say(?: the words?)?,? ", re.I)
_VERB = re.compile(rf"(?:please |then |you (?:should |can )?)*(?=(?:{early._VERBS}|turn|crop|undo|save|copy|paste|summarize|translate|explain)\b)", re.I)
_LIST = re.compile(r"^(?:(?:what are|what're|show(?: me)?|list|open) (?:all )?(?:of )?my (?:own |custom |voice )?commands|what (?:have i|did i) t(?:aught|each) you)$", re.I)
_FORGET = re.compile(r"^(?:forget|delete|remove)(?: about)?(?: (?:the|my))?(?: (?:voice |custom )?command)?,? (.+)$", re.I)
HINT = "Try: “When I say good morning, open Gmail and open Spotify.”"
MAX = 60


def plain(words: str) -> str:
    """For comparing: how it was punctuated depends on the speech model's mood."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w' ]", " ", reflex.normalize(words).lower())).strip()


def lesson(text: str) -> tuple[str, str] | None:
    """(what will be said, what to do), both empty when it is a lesson that can't be followed. None when it isn't one."""
    t = reflex.normalize(text)
    head = _HEAD.match(t)
    if not head:
        return None
    rest = t[head.end():]
    # With a comma it is clear where the command begins. Without one, it begins at the first word that can start one.
    for gap in (r",\s*", r"[,\s]+"):
        for m in re.finditer(gap, rest):
            if v := _VERB.match(rest, m.end()):
                return plain(rest[:m.start()]), rest[v.end():].strip(" .")
    return "", ""


class Routines:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.all: dict[str, str] = {}
        try:
            self.all = {plain(k): v for k, v in json.loads(path.read_text("utf-8")).items() if plain(k) and isinstance(v, str)}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as e:
            print(f"could not read {path.name}: {e}", flush=True)
            try:
                os.replace(path, path.with_suffix(".broken.json"))  # edited by hand, so worth keeping
            except OSError:
                pass

    def _save(self) -> None:
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(self.all, ensure_ascii=False, indent=2), "utf-8")
        os.replace(new, self.path)

    def match(self, text: str) -> str:
        """The name of the command that was said, or ''."""
        said = plain(text)
        if said in self.all:
            return said
        best = max(self.all, key=lambda k: fuzz.ratio(k, said), default="")
        return best if best and fuzz.ratio(best, said) >= 90 and len(best.split()) == len(said.split()) else ""

    def handle(self, text: str, apps, taken: set[str]) -> tuple[str, str, str] | None:
        """Teach, list or forget. Returns (state, what to show, what to show on a card), or None when it's something else."""
        low = plain(text)
        if _LIST.match(low):
            if not self.all:
                return "done", "You haven't taught me any yet. " + HINT, ""
            return "done", "Here are your commands", "\n".join(f"“{k}”: {v}" for k, v in self.all.items())
        if (m := _FORGET.match(low)) and (name := self.match(m[1])):
            with self._lock:
                what = self.all.pop(name)
                self._save()
            return "done", f"Forgot “{name}”. It did: {what}", ""
        pair = lesson(text)
        if pair is None:
            return None
        name, what = pair
        if not name or not what:
            return "error", "I didn't catch what to do. " + HINT, ""
        if len(name.split()) < 2:
            return "error", f"“{name}” is too easy to say by accident. Use two words or more.", ""
        if len(name.split()) > 7:
            return "error", "That's long to say every time. Use seven words or fewer.", ""
        if name in taken or _LIST.match(name) or _HEAD.match(name + " ") or reflex.parse(name, apps):
            return "error", f"“{name}” already does something. Pick other words.", ""
        if name not in self.all and len(self.all) >= MAX:
            return "error", f"That's {MAX} commands already. Forget one first.", ""
        with self._lock:
            was = self.all.get(name)
            self.all[name] = what
            self._save()
        free = reflex.parse(what, apps)
        return "done", f"{'Changed' if was else 'Learned'}. Say “{name}” to {what}" + ("" if free else ". This one uses Claude"), ""
