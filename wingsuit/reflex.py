"""Reflexes: commands plain enough to run without asking Claude.

parse() only answers when the whole sentence fits. Anything else returns None and goes to
Claude, because a wrong instant action is worse than a right one a second later.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import quote_plus

from rapidfuzz import fuzz

from . import control, crafts, obsidian
from .screen import Snapshot


@dataclass
class Reflex:
    steps: list[dict] = field(default_factory=list)
    say: str = ""
    stop: bool = False
    rule: str = ""  # what to do from now on at every finger snap; "off" to forget it


_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}

_FILLER = re.compile(
    r"^(?:(?:hey|ok|okay|um+|uh+|so|please|now|and|then|wingsuit|"
    r"can you|could you|would you|will you|i want you to|i'd like you to|go ahead and|just)[\s,]+)+", re.I)
_TAIL = re.compile(r"[\s,]+(?:please|for me|now|thanks|thank you)$", re.I)

KEYS = {
    "copy": "ctrl+c", "copy that": "ctrl+c", "copy this": "ctrl+c", "paste": "ctrl+v", "paste it": "ctrl+v",
    "paste that": "ctrl+v", "cut": "ctrl+x", "cut that": "ctrl+x", "undo": "ctrl+z", "undo that": "ctrl+z",
    "redo": "ctrl+y", "select all": "ctrl+a", "select everything": "ctrl+a", "save": "ctrl+s",
    "save it": "ctrl+s", "save this": "ctrl+s", "new tab": "ctrl+t", "open a new tab": "ctrl+t",
    "open new tab": "ctrl+t", "close tab": "ctrl+w", "close this tab": "ctrl+w", "close the tab": "ctrl+w",
    "next tab": "ctrl+tab", "previous tab": "ctrl+shift+tab", "last tab": "ctrl+shift+tab",
    "reopen tab": "ctrl+shift+t", "reopen the last tab": "ctrl+shift+t", "reopen closed tab": "ctrl+shift+t",
    "refresh": "f5", "refresh the page": "f5", "reload": "f5", "reload the page": "f5",
    "go back": "alt+left", "back": "alt+left", "go forward": "alt+right", "zoom in": "ctrl+plus",
    "zoom out": "ctrl+minus", "reset zoom": "ctrl+0", "full screen": "f11", "fullscreen": "f11",
    "show desktop": "win+d", "show the desktop": "win+d", "show me the desktop": "win+d",
    "open start": "win", "start menu": "win",
    "scroll to the top": "ctrl+home", "scroll to top": "ctrl+home", "go to the top": "ctrl+home",
    "scroll to the bottom": "ctrl+end", "scroll to bottom": "ctrl+end", "go to the bottom": "ctrl+end",
    "page down": "pagedown", "page up": "pageup",
    "play": "playpause", "pause": "playpause", "resume": "playpause", "play music": "playpause",
    "pause music": "playpause", "pause the music": "playpause", "pause the video": "playpause",
    "play the video": "playpause", "next song": "nexttrack", "next track": "nexttrack", "skip": "nexttrack",
    "skip this song": "nexttrack", "previous song": "prevtrack", "previous track": "prevtrack",
}
_SPOKEN_KEYS = {"control": "ctrl", "windows": "win", "escape": "esc", "return": "enter", "page up": "pageup",
                "page down": "pagedown", "back space": "backspace", "space bar": "space", "spacebar": "space",
                "up arrow": "up", "down arrow": "down", "left arrow": "left", "right arrow": "right"}
STOP = {"stop", "cancel", "never mind", "nevermind", "abort", "stop it", "stop that", "forget it", "quiet"}
YES = {"yes", "yeah", "yep", "yup", "sure", "confirm", "do it", "go ahead", "ok", "okay", "yes please",
       "yes do it", "go for it", "confirmed", "yes go ahead"}
NO = {"no", "nope", "don't", "do not", "cancel", "stop", "no don't", "never mind", "no thanks", "nah", "abort"}
SITES = {"youtube": "youtube.com", "gmail": "mail.google.com", "github": "github.com", "reddit": "reddit.com",
         "google": "google.com", "twitter": "x.com"}
# Words that mean the user is describing something rather than naming it.
_VAGUE = re.compile(r"\b(my|latest|last|some|file|folder|email|message|document|video|song|"
                    r"page|link|tab|it|that|this|first|second|third|about|with|from|in|on|and|for|to)\b", re.I)


def normalize(text: str) -> str:
    t = re.sub(r"\s+", " ", text.replace("’", "'")).strip().strip(".!?, ")
    prev = None
    while prev != t:
        prev = t
        t = _TAIL.sub("", _FILLER.sub("", t)).strip(".!?, ")
    return t


def answer(text: str) -> bool | None:
    """Yes or no, or None when it was neither."""
    raw = re.sub(r"[^a-z' ]", "", text.lower().replace("’", "'")).strip()
    if raw in NO or raw.startswith("no "):
        return False
    return True if raw in YES else None


def number(s: str) -> int | None:
    s = s.lower().replace("%", "").replace("percent", "").replace("-", " ").strip()
    if s.isdigit():
        return int(s)
    if s in ("half", "max", "maximum", "full", "a hundred", "one hundred", "hundred"):
        return 50 if s == "half" else 100
    total = 0
    for w in s.split():
        if w not in _TENS and w not in _UNITS:
            return None
        total += _TENS.get(w, 0) + _UNITS.get(w, 0)
    return total if s else None


# Near misses of the speech model. Only commands that are harmless when wrong belong here.
_SOUNDS_LIKE = {"newt": "mute", "mut": "mute", "newta": "new tab", "newtown": "new tab", "undue": "undo", "undue that": "undo that"}
# App names it doesn't know, tried only when nothing is installed under the name as it was heard.
_NAMES = [(re.compile(a), b) for a, b in (
    (r"^(?:greed|grid|great) ?(?:crafts?|crash|crush|graft|grand)$", "gridcraft"), (r"^photo ?(?:crafts|crash|grafts?|graphs?)$", "photocraft"),
    (r"^(?:film|phil+m?) ?(?:crafts?|crash|grafts?)$", "filmcraft"), (r"^p\.? ?d\.? ?f\.? ?(?:crafts?|crash|graft)$", "pdfcraft"),
    (r"^(?:cloud|clod|claud)(?: code)?$", "claude"))]
_HARMLESS = ("new tab", "maximize", "minimize", "scroll down", "scroll up", "volume up", "volume down")


def parse(text: str, apps=None, snap: Snapshot | None = None, exe: str = "") -> Reflex | None:
    """exe is the program in front, for callers that have not read the screen yet."""
    t = re.sub(r"\bper cent\b", "percent", normalize(text))
    if not t:
        return None
    if steps := crafts.parse(text, exe or (snap.exe if snap else "")):
        return Reflex(steps)
    return _game(t.lower(), snap) or _parse(t, apps, snap) or _second_hearing(t.lower(), apps, snap)


def _game(low: str, snap: Snapshot | None) -> Reflex | None:
    """Games the app plays by itself. Claude takes over if the board can't be found."""
    if snap is None or len(low.split()) > 14:
        return None
    about = f"{low} {snap.title.lower()}"
    if re.search(r"s[eou]d[aou]ku", about) and re.search(r"\b(?:solve|finish|complete)\b", low) and \
            not re.search(r"^(?:did|have|has|how|what|why|who|is|was|when)\b|n't\b|\bnot\b|\bnew\b|\bopen\b|\bthen\b", low):
        return Reflex([{"do": "sudoku"}])
    if "snake" in about and re.match(r"^(?:(?:all right|alright|now),? )?(?:play|take control|take over)(?: (?:of )?(?:it|this|the|snake|game|for me|yourself))*$", low):
        return Reflex([{"do": "snake"}])
    return None


def _second_hearing(low: str, apps, snap: Snapshot | None) -> Reflex | None:
    """The sentence fits nothing as heard. Try what it probably was."""
    if low in _SOUNDS_LIKE:
        return _single(_SOUNDS_LIKE[low], apps, snap)
    for c in _HARMLESS:
        if fuzz.ratio(low, c) >= 85 and not low.startswith("un"):
            return _single(c, apps, snap)
    if m := re.match(r"^(?:flick|quick|lick) (?:on )?(.+)$", low):
        return _click(m[1], snap)
    if m := re.match(r"^(?:open|opened|launched|hope and|hope in|hoping) (?:up )?(?:the )?(.+)$", low):
        for name in (m[1], m[1].replace(" ", ""), *(app for heard, app in _NAMES if heard.match(m[1]))):
            if not _VAGUE.search(name) and apps and apps.find(name):
                return Reflex([{"do": "open", "app": name}])
    return None


def _parse(t: str, apps, snap: Snapshot | None) -> Reflex | None:
    if t.lower() in STOP:
        return Reflex(stop=True)
    whole = _single(t, apps, snap)
    if whole:
        return whole
    # "open notepad and type hello": every part must be a reflex, or none of it is.
    m = re.match(r"^(.+?)(?:,? and then |,? then |,? and |, )(.+)$", t, re.I)
    if m:
        a = _single(normalize(m[1]), apps, None)
        b = parse(m[2], apps, None) if a and a.steps else None
        if b and b.steps:
            return Reflex(a.steps + b.steps)
    return None


notes = obsidian.Notes()  # the app puts its own here, with the vault from the settings


def _known_note(name: str) -> bool:
    try:
        return bool(notes.find(name))
    except obsidian.NoteError:
        return False


def _key(keys: str, times: int = 1) -> Reflex:
    return Reflex([{"do": "key", "keys": keys, "times": times}])


def _single(t: str, apps, snap: Snapshot | None) -> Reflex | None:
    low = t.lower()
    if low in KEYS:
        return _key(KEYS[low])
    if obsidian.available():
        if step := obsidian.parse(t, _known_note):
            return Reflex([step])
        if obsidian.FOR_CLAUDE.match(t):
            return None
    now = datetime.now()
    if low in ("what time is it", "what's the time", "what is the time"):
        return Reflex(say=f"It's {now.hour % 12 or 12}:{now:%M %p}")
    if low in ("what day is it", "what's the date", "what is the date", "what's today's date"):
        return Reflex(say=f"It's {now:%A, %B} {now.day}")

    if m := re.match(r"^(?:type|dictate)[:,]? (.+)$", t, re.I | re.S):
        return _type(m[1])
    if m := re.match(r"^(?:press|hit) (?:the )?(.+?)(?: key)?(?: (\w+) times)?$", low):
        return _press(m[1], m[2], snap)

    if m := re.match(r"^(?:(?:set|turn|change|put) )?(?:the )?volume (?:up |down )?(?:to |at )?(.+)$", low):
        n = number(m[1])
        if n is not None and 0 <= n <= 100:
            return Reflex([{"do": "volume", "level": n}])
    if re.match(r"^(?:(?:turn|put) (?:the |it )?(?:volume )?up|volume up|(?:make it )?louder|turn up the volume)$", low):
        return Reflex([{"do": "volume", "change": 10}])
    if re.match(r"^(?:(?:turn|put) (?:the |it )?(?:volume )?down|volume down|(?:make it )?quieter|"
                r"turn down the volume)$", low):
        return Reflex([{"do": "volume", "change": -10}])
    if m := re.match(r"^(un)?mute(?: it| the sound| the volume| my computer)?$", low):
        return Reflex([{"do": "volume", "mute": not m[1]}])

    if m := _SNAP.match(t):
        what = normalize(m[1])
        return Reflex(rule=what) if what else None
    if _SNAP_OFF.match(low):
        return Reflex(rule="off")
    if m := re.match(r"^(?:take|grab|get|make)?(?: ?an?)? ?(?:screen ?shot|screen ?grab)"
                     r"(?: of)?(?: (?:this|the|my))?(?: (window|screen|whole screen|page|app))?$", low):
        return Reflex([{"do": "capture", "whole_screen": "screen" in (m[1] or "")}])
    if r := _record(low):
        return r
    if m := re.match(r"^(?:take a note|make a note|note)(?: that|:|,)? (.+)$", t, re.I):
        return Reflex([{"do": "card", "title": "Note", "text": m[1][:1].upper() + m[1][1:]}])
    if m := re.match(r"^(?:make|start|create|write) (?:me )?(?:a |an )?((?:[\w'-]+ ){0,2}?)list[:,]? (?:with |of )?(.+)$", t, re.I):
        items = [normalize(re.sub(r"^(?:and|then) ", "", i.strip())) for i in re.split(r",\s*(?:and\s+)?|\s+and\s+", m[2])]
        if len(items) > 1 and all(items) and not _VAGUE_LIST.search(m[2]):
            return Reflex([{"do": "card", "title": (m[1].strip() + " list").strip().capitalize(),
                            "text": "\n".join("• " + i for i in items)}])
        return None
    if re.match(r"^(?:clear|close|hide|remove|dismiss) (?:the |this |that |all |my |all the )*(?:cards?|cars?|notes?|lists?)$", low):
        return Reflex([{"do": "card", "title": "", "text": ""}])

    if m := re.match(r"^(?:keep (?:on )?scrolling|scroll(?: (up|down))? (?:slowly|until i say stop|and don't stop))(?: (up|down))?$", low):
        return Reflex([{"do": "scroll", "direction": m[1] or m[2] or "down", "keep": True}])
    if m := re.match(r"^(?:keep )?scroll(?:ing)?(?: (up|down|left|right))?(?: (a lot|a little|a bit|more|again))?$", low):
        amount = {"a lot": 20, "a little": 2, "a bit": 2}.get(m[2] or "", 6)
        return Reflex([{"do": "scroll", "direction": m[1] or "down", "amount": amount}])

    if m := re.match(r"^(minimi[sz]e|maximi[sz]e|restore|close)(?: (?:this|the|it|that|current))*(?: window| app)?$", low):
        return Reflex([{"do": "window", "op": m[1].replace("ise", "ize")}])
    if m := re.match(r"^(minimi[sz]e|maximi[sz]e|close) (?:the )?(.+)$", low):
        if not _VAGUE.search(m[2]) and control.find_window(m[2], 88):
            return Reflex([{"do": "window", "op": m[1].replace("ise", "ize"), "app": m[2]}])
        return None

    if m := re.match(r"^(?:search|google|look up)(?: (google|the web|the internet|online|youtube))?(?: for)? (.+)$", t, re.I):
        return _search(m[2], (m[1] or "").lower() == "youtube")
    if m := re.match(r"^(open|launch|start|run|go to|switch to|bring up|show me|pull up|focus(?: on)?) "
                     r"(?:up )?(?:the )?(.+)$", low):
        return _open(m[1], m[2], apps)
    if m := re.match(r"^(?:click|tap|select|choose)(?: on)?(?: the)? (.+)$", low):
        return _click(m[1], snap)
    return None


_SNAP = re.compile(r"^(?:from now on,? )?(?:every ?time|whenever|each time|when) i (?:snap|clap)"
                   r"(?: my (?:fingers?|hands?))?,? (.+)$", re.I)
_SNAP_OFF = re.compile(r"^(?:stop listening (?:for|to)|forget(?: about)?|ignore|turn off) (?:the |my )?(?:finger )?(?:snaps?|claps?|snapping)$")
_VAGUE_LIST = re.compile(r"\b(all|the|my|every|this|that|these|those|what|from)\b", re.I)


def _record(low: str) -> Reflex | None:
    n = r"(?P<n>\d+|[a-z]+(?:[ -](?:one|two|three|four|five))?)"
    m = (re.match(rf"^(?:(?:take|make|do|start|get) )?(?:an? )?{n}[ -]seconds?(?: long)? (?:screen )?(?:recording|video|clip)"
                  r"(?: of (?:this|the|my)(?: (?:window|screen|page|app))?)?$", low)
         or re.match(rf"^record (?:this|the|my|it)?(?: ?(?:window|screen|page|app))? ?for {n} seconds?$", low))
    s = number(m["n"]) if m else None
    return Reflex([{"do": "record", "seconds": s, "whole_screen": "screen" in low.replace("screen recording", "")}]) \
        if s and s <= 30 else None


def _type(body: str) -> Reflex | None:
    steps: list[dict] = []
    if e := re.match(r"^(.+?),? (?:and |then |and then )(?:press|hit) enter$", body, re.I | re.S):
        body, steps = e[1], [{"do": "key", "keys": "enter"}]
    if re.match(r"^(?:my|the|it|that|this|an?|in|into)\b", body, re.I) and len(body.split()) <= 4:
        return None  # "type my address" describes the text, it is not the text
    return Reflex([{"do": "type", "text": body}] + steps)


def _press(combo: str, times: str | None, snap) -> Reflex | None:
    spoken = combo
    for said, key in _SPOKEN_KEYS.items():
        combo = re.sub(rf"\b{said}\b", key, combo)
    combo = "+".join(p for p in re.split(r"\s*(?:\+|\bplus\b|\band\b|\s)\s*", combo.strip()) if p)
    try:
        control.parse_keys(combo)
    except ValueError:
        return _click(spoken, snap)
    n = number(times) if times else 1
    return _key(combo, n) if n else None


def _search(what: str, youtube: bool) -> Reflex | None:
    if m := re.match(r"^(.+?) on youtube$", what, re.I):
        what, youtube = m[1], True
    if youtube:
        return Reflex([{"do": "url", "url": "https://www.youtube.com/results?search_query=" + quote_plus(what)}])
    if re.search(r"\b(my|this|here|file|folder|emails?|page|spotify|amazon|discord|steam)\b", what, re.I):
        return None  # probably a search inside some app
    return Reflex([{"do": "url", "search": re.sub(r" on google$", "", what, flags=re.I)}])


def _open(verb: str, what: str, apps) -> Reflex | None:
    what = re.sub(r"\s+dot\s+(?=(?:com|org|net|io|ai|dev|co|gov|edu|tv|gg)\b)", ".", what).strip()
    if re.match(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?$", what):
        return Reflex([{"do": "url", "url": what}])
    new = bool(re.match(r"^(?:a )?(?:new|another) ", what))
    what = re.sub(r"^(?:a )?(?:new|another) (?:window of )?", "", what)
    if _VAGUE.search(what):
        return None
    if verb not in ("open", "launch", "start", "run") and control.find_window(what, 88):
        return Reflex([{"do": "switch", "app": what}])
    if apps and apps.find(what):
        return Reflex([{"do": "open", "app": what, **({"new": True} if new else {})}])
    return Reflex([{"do": "url", "url": SITES[what]}]) if what in SITES else None


_SHORTCUT = re.compile(r"\W*\((?:ctrl|alt|shift|⌘)[^)]*\)\W*$", re.I)  # Gmail's button is "Send (Ctrl-Enter)"


def _click(what: str, snap: Snapshot | None) -> Reflex | None:
    if snap is None:
        return None
    q = re.sub(r"\s+(?:button|link|tab|icon|menu|checkbox|option|item)$", "", what).strip().lower()
    n = number(q)
    same = {q} if n is None or n > 20 else {q, str(n), *(w for w, i in _UNITS.items() if i == n)}
    if len(q) < 2 and len(same) == 1:
        return None
    plain = {e.id: _SHORTCUT.sub("", e.name).strip().lower() for e in snap.elements if e.kind != "text" and e.name}
    hits = [e for e in snap.elements if plain.get(e.id) in same] or [
        e for e in snap.elements if e.id in plain and fuzz.ratio(q, plain[e.id]) >= 90]
    # Two separate matches means we would be guessing; nested ones are the same target.
    if hits and all(_overlap(hits[0].rect, e.rect) for e in hits[1:]):
        return Reflex([{"do": "click", "id": hits[-1].id}])
    return None


def _overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])
