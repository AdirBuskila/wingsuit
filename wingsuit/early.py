"""Starts the first part of a sentence while the rest is still being said.

"Open Chrome and play some jazz": Chrome starts as soon as "and play" is heard. Only actions that
do no harm when wrong may start early: opening or switching to an app, a known site, the volume.
Everything else waits for the end of the sentence, as it always has.
"""
from __future__ import annotations

import re

from . import control, reflex

# What follows a finished part is another command, not more of the same name ("salt and pepper").
_VERBS = ("open|launch|start|run|go|switch|bring|show|pull|focus|play|search|google|look|find|type|dictate|write|press|hit|"
          "click|tap|select|choose|scroll|take|grab|get|make|create|add|set|turn|put|volume|mute|unmute|close|minimi[sz]e|"
          "maximi[sz]e|send|reply|tell|message|email|record|draw|solve|read|check|ask|give|pause|resume|crop|export")
_SPLIT = r"(?:,? and then|,? then|,? and|,)\s+"
_NEXT = re.compile(rf"{_SPLIT}(?=(?:please |also |can you )*(?:{_VERBS})\b)", re.I)
_ANY = re.compile(_SPLIT, re.I)
_HALF = re.compile(r"[\s,]+(?:and|then|and then)$", re.I)  # "open Chrome and", with the next word still to come
# Apps that can change the PC, and Office, which offers safe mode when Ctrl is down as it starts.
_NEVER = re.compile(r"powershell|terminal|command prompt|\bcmd\b|registry|regedit|uninstall|^run$|administrat")
_OFFICE = re.compile(r"^(?:microsoft )?(?:word|excel|powerpoint|outlook|access|publisher|visio|project|onenote)\b")


def action(part: str, apps) -> tuple[tuple, dict] | None:
    """What this part does, as (a name to compare by, the step), or None when it has to wait.

    The name leaves out what is open right now, so it stays the same after the step has run."""
    r = reflex._single(reflex.normalize(part), apps, None)
    if not r or len(r.steps) != 1:
        return None
    step = r.steps[0]
    if step["do"] == "volume":
        return tuple(sorted(step.items())), step
    if step["do"] == "url":
        return (("site", step["url"]), step) if step.get("url") in reflex.SITES.values() else None
    if step["do"] not in ("open", "switch"):
        return None
    said = step["app"].removesuffix(" app").strip()
    if apps and (app := apps.ALIASES.get(said, said)) in apps.apps:  # exact names only: find() also guesses
        return ("app", app, bool(step.get("new"))), step
    if said in reflex.SITES:
        return ("site", reflex.SITES[said]), step
    return None


def allowed(name: tuple) -> bool:
    if name[0] != "app":
        return True
    return not _NEVER.search(name[1]) and (not _OFFICE.match(name[1]) or bool(control.find_window(name[1], 88)))


def left(text: str, done: list[tuple], apps) -> str | None:
    """The words after the parts in done, or None when the sentence no longer starts with them."""
    for name in done:
        for m in _ANY.finditer(text):
            if (a := action(text[:m.start()], apps)) and a[0] == name:
                text = text[m.end():]
                break
        else:
            if not (a := action(text, apps)) or a[0] != name:
                return None
            text = ""
    return text


class Sentence:
    """One sentence, from its first sound to its last."""

    def __init__(self) -> None:
        self.started: list[tuple] = []  # names of the parts handed over to run, in order
        self.steps: list[dict] = []
        self.ran: list[str] = []  # what the ones that worked did
        self.stopped = False  # the user hit the brakes: the rest of the sentence doesn't count either
        self.closed = False  # nothing more may start early
        self._before: tuple | None = None

    def hear(self, text: str, apps) -> dict | None:
        """Takes the words so far. Returns a step once it is certain and another command follows it."""
        if self.closed or self.stopped:
            return None
        rest = left(text, self.started, apps)
        if rest is None:
            self.closed = True  # heard differently now, so wait for the final words
            return None
        m = _NEXT.search(rest)
        a = action(rest[:m.start()] if m else _HALF.sub("", rest), apps)
        name, before = a[0] if a else None, self._before
        self._before = name
        if not m or name is None or name != before or not allowed(name):
            return None
        self.started.append(name)
        self.steps.append(a[1])
        self._before = None
        return a[1]
