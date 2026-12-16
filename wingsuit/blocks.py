"""Markdown blocks: checked, and where possible repaired, before they reach a note.

Nothing here needs Obsidian. When it is running, its own diagram and math engines
check as well, through the `engine` argument.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

# Blocks that only a community plugin can draw, and the plugins that do.
PLUGIN_BLOCKS = {
    "desmos-graph": {"desmos-three-d", "obsidian-desmos"}, "desmos-graph-3d": {"desmos-three-d"},
    "dataview": {"dataview"}, "dataviewjs": {"dataview"}, "chart": {"obsidian-charts"},
    "chartsview": {"obsidian-chartsview-plugin"}, "html-embed": {"local-html-embed"},
    "plantuml": {"obsidian-plantuml"}, "puml": {"obsidian-plantuml"}, "tasks": {"obsidian-tasks-plugin"},
    "tikz": {"obsidian-tikzjax"}, "leaflet": {"obsidian-leaflet-plugin"}, "excalidraw": {"obsidian-excalidraw-plugin"},
    "geogebra": {"obsidian-geogebra"}, "smiles": {"obsidian-chem"}, "abc": {"obsidian-plugin-abcjs"},
    "vega": set(), "vega-lite": set(), "stl": set(), "3d": set(), "model": set(),
}
# Takes [("mermaid" | "math", source)] and answers with an error for each, or "". None: it can't check now.
Engine = Callable[[list[tuple[str, str]]], "list[str] | None"]


@dataclass
class Problem:
    kind: str  # fence, plugin, mermaid, math, table
    why: str
    start: int = 0  # line numbers of the block, end not included
    end: int = 0


@dataclass
class Fence:
    lang: str
    body: str
    start: int
    end: int
    closed: bool


_OPEN = re.compile(r"^[ \t]*(?:>[ \t]?)*[ \t]*(`{3,}|~{3,})[ \t]*([^\s`{]*)")
_QUOTE = re.compile(r"^[ \t]*(?:>[ \t]?)+")


def fences(text: str) -> list[Fence]:
    out, mark, lang, start, body = [], "", "", 0, []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = _OPEN.match(line)
        if not mark:
            if m:
                mark, lang, start, body = m[1], m[2].lower(), i, []
        elif m and m[1][0] == mark[0] and len(m[1]) >= len(mark) and not m[2]:
            out.append(Fence(lang, "\n".join(body), start, i + 1, True))
            mark = ""
        else:
            body.append(_QUOTE.sub("", line) if _QUOTE.match(lines[start]) else line)
    if mark:
        out.append(Fence(lang, "\n".join(body), start, len(lines), False))
    return out


def _outside(text: str) -> str:
    """The text with code blanked out. Every character keeps its place."""
    lines = text.split("\n")
    for f in fences(text):
        for i in range(f.start, f.end):
            lines[i] = " " * len(lines[i])
    return re.sub(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)", lambda m: " " * len(m[0]), "\n".join(lines))


# ------------------------------------------------------------------- math

_DISPLAY = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.S)
# The same rule as Obsidian's, so "$5 and $10" stays money.
_INLINE = re.compile(r"(?<![\\$])\$(?![\s$])((?:\\.|[^$\\\n])*?(?:\\.|[^\s$\\]))\$(?![\d$])")
_LOST = {"\x07": "\\a", "\x08": "\\b", "\x0b": "\\v", "\x0c": "\\f", "\r": "\\r"}
_STRAY = re.compile(r"\\(?:frac|sqrt|sum|int|prod|lim|cdot|times|pm|leq?|geq?|neq|alpha|beta|gamma|delta|theta|lambda|"
                    r"pi|sigma|omega|infty|partial|nabla|text|mathbf|mathrm|xrightarrow|rightarrow|left|right|begin|end)\b")


def formulas(text: str) -> list[tuple[int, str]]:
    plain = _outside(text)
    shown = list(_DISPLAY.finditer(plain))
    rest = _DISPLAY.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), plain)
    return sorted([(m.start(), m[1]) for m in shown] + [(m.start(), m[1]) for m in _INLINE.finditer(rest)])


def _math_fault(tex: str) -> str:
    bare = re.sub(r"\\[\\{}]", "", tex)
    depth = 0
    for c in bare:
        depth += (c == "{") - (c == "}")
        if depth < 0:
            break
    if depth:
        return "the braces don't balance"
    if len(re.findall(r"\\left\b", tex)) != len(re.findall(r"\\right\b", tex)):
        return r"\left and \right don't balance"
    if sorted(re.findall(r"\\begin\{(\w+\*?)\}", tex)) != sorted(re.findall(r"\\end\{(\w+\*?)\}", tex)):
        return r"\begin and \end don't match"
    return ""


def _restore(tex: str) -> str:
    """A JSON slip turns \\theta into a tab and "heta". In math those characters mean nothing else."""
    tex = re.sub(r"[\x07\x08\x0b\x0c\r](?=[a-z])", lambda m: _LOST[m[0]], tex)
    tex = re.sub(r"\t(?=(?:heta|imes|ext|an|au|o|ilde|riangle|frac|op)\b)", r"\\t", tex)
    return re.sub(r"\n(?=(?:abla|eq|eg|otin|earrow)\b)", r"\\n", tex)


# ----------------------------------------------------------------- tables

_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")


def cells(row: str) -> list[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if re.search(r"(?<!\\)\|$", row) else row
    return [c.strip() for c in re.split(r"(?<!\\)\|", row)]


def _tables(text: str) -> list[tuple[int, int]]:
    """Line ranges of every run that looks like a table, also ones missing the line under the header."""
    out, start = [], None
    coded = {i for f in fences(text) for i in range(f.start, f.end)}
    lines = text.split("\n")
    for i, line in enumerate([*lines, ""]):
        row = i < len(lines) and i not in coded and (line.lstrip().startswith("|") or (
            start is not None and "|" in line) or ("|" in line and i + 1 < len(lines) and "|" in lines[i + 1] and bool(_RULE.match(lines[i + 1]))))
        if row and start is None:
            start = i
        elif not row and start is not None:
            if i - start > 1:
                out.append((start, i))
            start = None
    return out


def _table_fault(rows: list[str]) -> str:
    if not _RULE.match(rows[1]):
        return "the line under the header must be | --- | --- |"
    want = len(cells(rows[0]))
    for n, r in enumerate(rows[1:], 2):
        if len(cells(r)) != want:
            return (f"row {n} has {len(cells(r))} cells and the header has {want}. "
                    r"Write a | inside a cell as \|, and in math as \vert")
    return ""


# ---------------------------------------------------------------- mermaid

_ID = r"[A-Za-z][\w-]*?"
_SAFE = r"[^\[\](){}|\"<>;`]+"
_LABEL = rf"(?:\"[^\"`]+\"|{_SAFE})"
_NODE = rf"({_ID})(?:\(\[{_LABEL}\]\)|\(\({_LABEL}\)\)|\[{_LABEL}\]|\({_LABEL}\)|\{{{_LABEL}\}})?"
_EDGE = rf"\s*(?:(?:-->|---|-\.->|==>)(?:\|{_LABEL}\|)?|--\s+\"[^\"`]+\"\s+-->)\s*"
_FLOW = re.compile(r"^\s*(?:flowchart|graph)\s+(?:TD|TB|LR|RL|BT)\s*;?$")
_FLOW_LINE = re.compile(rf"^\s*{_NODE}(?:{_EDGE}{_NODE})*\s*;?$")
_RESERVED = {"end", "graph", "flowchart", "subgraph", "style", "class", "classdef", "click", "linkstyle", "default", "direction"}


def plain_flowchart(source: str) -> str:
    """The check for when Obsidian can't do it: only flowcharts simple enough to be sure about."""
    lines = [s for s in source.split("\n") if s.strip() and not s.strip().startswith("%%")]
    if not lines or not _FLOW.match(lines[0]):
        return "only simple flowcharts can be checked while Obsidian's command line is off"
    for s in lines[1:]:
        if not _FLOW_LINE.match(s):
            return f"can't be sure about this line: {s.strip()}"
        ids = re.findall(rf"(?:^|-->|---|-\.->|==>|\|)\s*([A-Za-z][\w-]*)", re.sub(r"\"[^\"]*\"", "", s))
        if bad := next((i for i in ids if i.lower() in _RESERVED), None):
            return f'"{bad}" can\'t be the name of a box'
    return ""


def _quote_labels(source: str) -> str:
    """A[Light (sun)] is the most common slip: brackets inside a label need quotes."""
    if not re.match(r"\s*(?:flowchart|graph)\b", source):
        return source
    return re.sub(r"(\b\w+)\[(?![\[(/\\\"])([^\[\]\"\n]*[(){}|<>][^\[\]\"\n]*)\](?=\s*(?:$|-|=|;|&|:::))",
                  r'\1["\2"]', source, flags=re.M)


def steps_of(source: str) -> list[str]:
    """A diagram as plain sentences, for when it can't be drawn."""
    names: dict[str, str] = {}
    node = re.compile(r"(\w+)\s*(?:\(\[|\(\(|[\[({>])+\s*\"?([^\[\](){}\"]+?)\"?\s*(?:\]\)|\)\)|[\])}])+")
    for m in node.finditer(source):
        names.setdefault(m[1], m[2].strip())
    flat = node.sub(lambda m: m[1], source)
    flat = re.sub(r"--\s+\"?([^\"\n>|]+?)\"?\s+-->", r"-->|\1|", flat)
    out = []
    for line in flat.split("\n"):
        parts = re.split(r"\s*(?:--+>{0,2}|->>?|-\.+->?|==+>?)\s*(?:\|([^|]*)\|\s*)?", line.strip())
        for a, label, b in zip(parts[::2], parts[1::2], parts[2::2]):
            if a and b:
                out.append(f"{names.get(a, a)} → {names.get(b, b)}" + (f" ({label.strip()})" if label else ""))
    return out or [n for n in names.values()]


# ------------------------------------------------------------ all together

def tidy(text: str) -> str:
    """Harmless repairs that need no second opinion."""
    text = re.sub(r"\r\n", "\n", text).strip("\n")
    parts, at = [], 0
    for m in re.finditer(r"(?<!\\)\\\[(.+?)\\\]|(?<!\\)\\\((.+?)\\\)", _outside(text), re.S):
        body = text[m.start() + 2:m.end() - 2]
        if re.search(r"[\\^_=]", body):
            parts += [text[at:m.start()], f"$${body.strip()}$$" if m[1] else f"${body.strip()}$"]
            at = m.end()
    text = "".join(parts) + text[at:]
    for pat in (_DISPLAY, _INLINE):
        plain = _outside(text)
        for m in reversed(list(pat.finditer(plain))):
            text = text[:m.start(1)] + _restore(text[m.start(1):m.end(1)]) + text[m.end(1):]
    lines = text.split("\n")
    for f in reversed(fences(text)):
        if f.lang == "mermaid" and f.closed and not _QUOTE.match(lines[f.start]):
            lines[f.start + 1:f.end - 1] = _quote_labels(f.body).split("\n")
    for a, _ in reversed(_tables("\n".join(lines))):
        if a and lines[a - 1].strip():
            lines.insert(a, "")  # a table right under a paragraph is not drawn
    return "\n".join(lines)


def problems(text: str, plugins: set[str] = frozenset(), engine: Engine | None = None) -> list[Problem]:
    """Everything that would not render. Expects tidy text."""
    out: list[Problem] = []
    ask: list[tuple[str, str]] = []
    where: list[tuple[int, int]] = []
    for f in fences(text):
        if not f.closed:
            out.append(Problem("fence", f"the {f.lang or 'code'} block is never closed", f.start, f.end))
        elif f.lang in PLUGIN_BLOCKS and not PLUGIN_BLOCKS[f.lang] & plugins:
            out.append(Problem("plugin", f"no plugin that draws {f.lang} blocks is turned on, so it would show as raw code. "
                                         "Use a built-in format instead and say so", f.start, f.end))
        elif f.lang == "mermaid":
            ask.append(("mermaid", f.body))
            where.append((f.start, f.end))
    plain = _outside(text)
    if len(re.findall(r"(?<!\\)\$\$", plain)) % 2:
        out.append(Problem("math", "a $$ is never closed"))
    else:
        for at, tex in formulas(text):
            a = text.count("\n", 0, at)
            span = (a, a + tex.count("\n") + 1)
            if fault := _math_fault(tex):
                out.append(Problem("math", f"{fault} in {tex.strip()[:80]}", *span))
            else:
                ask.append(("math", tex))
                where.append(span)
        rest = _INLINE.sub("", _DISPLAY.sub("", plain))
        if m := _STRAY.search(rest):
            out.append(Problem("math", f"{m[0]} is outside of $…$"))
    for a, b in _tables(text):
        if fault := _table_fault(text.split("\n")[a:b]):
            out.append(Problem("table", fault, a, b))
    if m := re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        out.append(Problem("text", "a control character, probably a lost backslash", text.count("\n", 0, m.start())))
    said = (engine(ask) if engine and ask else None) or [
        plain_flowchart(src) if kind == "mermaid" else "" for kind, src in ask]
    for (kind, src), span, why in zip(ask, where, said):
        if why:
            out.append(Problem(kind, why if kind == "mermaid" else f"{why} in {src.strip()[:80]}", *span))
    return out


def fall_back(text: str, found: list[Problem]) -> tuple[str, list[str]]:
    """The note without its broken blocks, and what to tell the user about each."""
    lines, said = text.split("\n"), []
    for p in sorted(found, key=lambda p: -p.start):
        block = lines[p.start:p.end]
        if p.kind == "table" and block:
            want = max(1, len(cells(block[0])))
            rows = [cells(r) for r in block if not _RULE.match(r)]
            rows = [r[:want - 1] + [r" \| ".join(r[want - 1:])] if len(r) > want else r + [""] * (want - len(r)) for r in rows]
            rows.insert(1, ["---"] * want)
            lines[p.start:p.end] = ["| " + " | ".join(r) + " |" for r in rows]
        elif p.kind == "mermaid":
            steps = steps_of("\n".join(block[1:-1]))
            lines[p.start:p.end] = [f"{i}. {s}" for i, s in enumerate(steps, 1)]
            said.append("I wrote the diagram as a list, because it couldn't be drawn." if steps else
                        "I left out a diagram that couldn't be drawn.")
        elif p.kind == "fence":
            if block and block[0].strip().lower() not in ("```mermaid", "~~~mermaid"):
                lines.insert(p.end, _OPEN.match(block[0])[1])
            else:
                del lines[p.start:p.end]
                said.append("I left out a diagram that was cut off.")
        elif p.kind == "plugin":
            del lines[p.start:p.end]
            said.append("I left out a block that needs a plugin you don't have.")
        elif p.kind == "math" and p.end:
            del lines[p.start:p.end]
            said.append("I left out a formula that wasn't valid.")
        else:
            return "", ["I couldn't write that correctly, so I left the note alone."]
    return "\n".join(lines).strip("\n"), list(dict.fromkeys(said))


# ----------------------------------------------------------------- canvas

def canvas(cards: list[dict], links: list[dict]) -> str:
    """JSON Canvas text. Claude names the cards and links; the layout is done here, so nothing overlaps."""
    if not cards:
        raise ValueError("a canvas needs at least one card")
    ids = [str(c.get("id") or "").strip() for c in cards]
    if not all(ids) or len(set(ids)) != len(ids):
        raise ValueError("every card needs its own id")
    if any(not str(c.get("text") or "").strip() for c in cards):
        raise ValueError("every card needs text")
    pairs = [(str(k.get("from")), str(k.get("to")), str(k.get("label") or "")) for k in links]
    for a, b, _ in pairs:
        for end in (a, b):
            if end not in ids:
                raise ValueError(f'a link names "{end}", which is not a card')
    level = dict.fromkeys(ids, 0)
    for _ in ids:  # one pass per card is enough, and it ends even when links go in a circle
        for a, b, _l in pairs:
            if a != b and level[b] <= level[a] < len(ids) - 1:
                level[b] = level[a] + 1
    if not pairs:
        side = max(1, round(len(ids) ** 0.5 + 0.4))
        level = {i: n % side for n, i in enumerate(ids)}
    column = {v: n for n, v in enumerate(sorted(set(level.values())))}
    nodes, below = [], {}
    for i, c in zip(ids, cards):
        text = str(c["text"]).strip()
        height = 50 + 26 * sum(1 + len(s) // 28 for s in text.split("\n"))
        x = column[level[i]]
        nodes.append({"id": i, "type": "text", "text": text, "x": x * 400, "y": below.get(x, 0), "width": 280, "height": height,
                      **({"color": str(c["color"])} if str(c.get("color")) in "123456" and c.get("color") else {})})
        below[x] = below.get(x, 0) + height + 50
    edges = [{"id": f"link{n}", "fromNode": a, "fromSide": "right", "toNode": b, "toSide": "left", **({"label": s} if s else {})}
             for n, (a, b, s) in enumerate(pairs)]
    return json.dumps({"nodes": nodes, "edges": edges}, ensure_ascii=False, indent=2)
