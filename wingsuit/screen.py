"""Eyes: reads the front window as a numbered list of controls.

One cached UI Automation call fetches every property at once, which takes tens of
milliseconds where asking element by element takes seconds. Screenshots are the fallback.
"""
from __future__ import annotations

import base64
import io
import os
import re
import threading
import time
from dataclasses import dataclass, field

from . import control

P_RECT, P_TYPE, P_NAME, P_FOCUS, P_FOCUSABLE, P_ENABLED = 30001, 30003, 30005, 30008, 30009, 30010
P_PASSWORD, P_OFFSCREEN, P_VALUE, P_TOGGLE, P_SELECTED, P_EXPAND = 30019, 30022, 30045, 30086, 30079, 30070
P_AUTOID, P_CONTROL, P_ARIA = 30011, 30016, 30102
PROPS = (P_RECT, P_TYPE, P_NAME, P_FOCUS, P_FOCUSABLE, P_ENABLED, P_PASSWORD,
         P_VALUE, P_TOGGLE, P_SELECTED, P_EXPAND, P_AUTOID, P_ARIA)

KINDS = {50000: "button", 50002: "checkbox", 50003: "combo", 50004: "edit", 50005: "link",
         50007: "item", 50011: "menu", 50013: "radio", 50015: "slider", 50016: "spinner",
         50019: "tab", 50020: "text", 50024: "treeitem", 50029: "row", 50030: "document",
         50031: "splitbutton", 50035: "header", 50025: "custom", 50006: "image", 50026: "group"}
ACTIVE = {"button", "checkbox", "combo", "edit", "link", "item", "menu", "radio", "slider",
          "spinner", "tab", "treeitem", "row", "document", "splitbutton", "header"}


LONG_TEXT = 8000  # characters


@dataclass(slots=True)
class Element:
    id: int
    kind: str
    name: str
    rect: tuple[int, int, int, int]
    value: str = ""
    focused: bool = False
    enabled: bool = True
    password: bool = False
    state: str = ""
    autoid: str = ""
    multiline: bool = False  # a web text box that takes several lines

    @property
    def center(self) -> tuple[int, int]:
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2

    def line(self) -> str:
        x, y = self.center
        s = f'{self.id} {self.kind} "{self.name}"'
        if self.password:
            s += " [password]"
        elif self.value and self.value != self.name:
            s += f' ="{self.value}"'
        for flag, on in ((self.state, self.state), ("focused", self.focused), ("disabled", not self.enabled)):
            if on:
                s += f" {flag}"
        return f"{s} @{x},{y}"


@dataclass
class Snapshot:
    hwnd: int = 0
    title: str = ""
    exe: str = ""
    elements: list[Element] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    took_ms: int = 0
    truncated: bool = False
    writing: tuple[int, str] | None = None  # id and full text of a long field that has the cursor

    def get(self, i: int) -> Element | None:
        return self.elements[i] if 0 <= i < len(self.elements) else None

    def at(self, x: int, y: int) -> Element | None:
        hits = [e for e in self.elements if e.rect[0] <= x < e.rect[2] and e.rect[1] <= y < e.rect[3]]
        return min(hits, key=lambda e: (e.rect[2] - e.rect[0]) * (e.rect[3] - e.rect[1]), default=None)

    @property
    def focused(self) -> Element | None:
        return next((e for e in reversed(self.elements) if e.focused), None)

    def has_draft(self) -> bool:
        f = self.focused
        return bool(f and f.kind in ("edit", "document") and f.value.strip() and not re.match(r"[a-z-]+://", f.value))

    def signature(self) -> tuple:
        return (self.hwnd, self.title, len(self.elements),
                hash(tuple((e.name, e.value, e.rect) for e in self.elements)))

    def render(self) -> str:
        out = [f'Front window: "{self.title}" ({self.exe})']
        if self.others:
            out.append("Other windows: " + "; ".join(self.others[:12]))
        out += [e.line() for e in self.elements]
        if self.writing:
            i, text = self.writing
            cut = "\n(cut; the field holds more)" if len(text) >= LONG_TEXT else ""
            out.append(f"Full text of {i}:\n<field>\n{text}\n</field>{cut}")
        if self.truncated:
            out.append("(list cut short; scroll or use look for the rest)")
        if sum(e.kind in ACTIVE for e in self.elements) < 4:
            out.append("(few readable controls here; use look to see pixels)")
        return "\n".join(out)


def _clean(s, limit: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip().replace('"', "'")
    return s if len(s) <= limit else s[: limit - 1] + "…"


class Eyes:
    """One instance per thread: COM objects are not shared between threads."""

    _local, _setup = threading.local(), threading.Lock()

    def __init__(self, max_elements: int = 260) -> None:
        self.max = max_elements

    def _uia(self):
        loc = self._local
        if getattr(loc, "uia", None) is None:
            with self._setup:  # Windows can fail one of two threads that do this at the same moment
                self._open(loc)
        return loc.uia, loc.req, loc.cond

    @staticmethod
    def _open(loc) -> None:
        import comtypes
        import comtypes.client
        control.com_init()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as A
        uia = comtypes.CoCreateInstance(A.CUIAutomation8._reg_clsid_, interface=A.IUIAutomation2,
                                        clsctx=comtypes.CLSCTX_INPROC_SERVER)
        uia.ConnectionTimeout = 800
        uia.TransactionTimeout = 1500
        req = uia.CreateCacheRequest()
        for p in PROPS:
            req.AddProperty(p)
        req.AutomationElementMode = 0  # properties only, no live references
        cond = uia.CreateAndCondition(uia.CreatePropertyCondition(P_OFFSCREEN, False),
                                      uia.CreatePropertyCondition(P_CONTROL, True))
        loc.uia, loc.req, loc.cond = uia, req, cond

    def _roots(self, hwnd: int) -> list[int]:
        """The front window plus its menus and pop-ups, topmost first."""
        pid, pops = control.pid_of(hwnd), []

        def cb(h, _):
            if h != hwnd and control.user32.IsWindowVisible(h) and control.pid_of(h) == pid:
                cls = control.class_of(h)
                if cls == "#32768" or control.user32.GetWindow(h, 4) == hwnd:
                    pops.append(h)
            return len(pops) < 4

        control.user32.EnumWindows(control._ENUM(cb), 0)
        return pops + [hwnd]

    def snapshot(self, with_windows: bool = True) -> Snapshot:
        t0 = time.perf_counter()
        hwnd = control.foreground()
        snap = Snapshot(hwnd=hwnd)
        if not hwnd or control.pid_of(hwnd) == os.getpid():
            wins = control.windows()
            hwnd = snap.hwnd = wins[0]["hwnd"] if wins else 0
            if not hwnd:
                return snap
        snap.title, snap.exe = _clean(control.title_of(hwnd), 120), control.exe_of(hwnd)
        if with_windows:
            snap.others = [_clean(w["title"], 60) + (" (minimized)" if w["min"] else "")
                           for w in control.windows() if w["hwnd"] != hwnd]
        for root in self._roots(hwnd):
            self._collect(root, snap)
        snap.took_ms = round((time.perf_counter() - t0) * 1000)
        return snap

    def _collect(self, hwnd: int, snap: Snapshot) -> None:
        import comtypes
        uia, req, cond = self._uia()
        try:
            found = uia.ElementFromHandle(hwnd).FindAllBuildCache(4, cond, req)
            count = found.Length
        except (comtypes.COMError, ValueError):
            return  # window closed or not answering; render() suggests a screenshot
        wl, wt, wr, wb = window_rect(hwnd)
        last: Element | None = None
        for i in range(count):
            if len(snap.elements) >= self.max:
                snap.truncated = True
                return
            try:
                g = found.GetElement(i).GetCachedPropertyValue
                kind = KINDS.get(g(P_TYPE))
                if kind is None:
                    continue
                focused, focusable = bool(g(P_FOCUS)), bool(g(P_FOCUSABLE))
                name = _clean(g(P_NAME), 90)
                if kind in ("custom", "image", "group") and not (focusable and name):
                    continue
                if not name and kind not in ("edit", "document", "combo") and not (kind == "button"):
                    continue
                x, y, w, h = (int(v) for v in g(P_RECT))
            except (comtypes.COMError, TypeError, ValueError):
                continue
            l, t, r, b = max(x, wl), max(y, wt), min(x + w, wr), min(y + h, wb)
            if r - l < 3 or b - t < 3:
                continue
            # A label repeated by the control that contains it adds tokens, not information.
            if kind == "text" and last and name in last.name and \
                    last.rect[0] - 2 <= l and r <= last.rect[2] + 2 and last.rect[1] - 2 <= t and b <= last.rect[3] + 2:
                continue
            password = bool(g(P_PASSWORD))
            e = Element(len(snap.elements), kind, name, (l, t, r, b), focused=focused,
                        enabled=bool(g(P_ENABLED)), password=password, autoid=str(g(P_AUTOID) or ""))
            if not name:
                e.name = _clean(e.autoid, 40)
            if kind in ("edit", "combo", "document", "slider", "spinner") and not password:
                v = g(P_VALUE)
                e.value = _clean(v, 160) if isinstance(v, str) else ""
                e.multiline = "multiline=true" in str(g(P_ARIA) or "")
                if focused and isinstance(v, str) and len(v) > 160:
                    snap.writing = (e.id, v[:LONG_TEXT])
            if kind in ("checkbox", "button") and g(P_TOGGLE) == 1:
                e.state = "on"
            elif kind in ("tab", "item", "radio", "treeitem", "row") and g(P_SELECTED) is True:
                e.state = "selected"
            elif kind in ("menu", "combo", "treeitem", "splitbutton") and g(P_EXPAND) == 1:
                e.state = "expanded"
            snap.elements.append(e)
            if kind != "text":
                last = e

    def settled(self, abort: threading.Event, quiet: float = 0.09, limit: float = 1.6) -> Snapshot:
        """Snapshot again until two in a row agree, so we never act on a half-drawn screen."""
        end, prev = time.monotonic() + limit, None
        while True:
            snap = self.snapshot()
            if abort.is_set() or (prev and prev.signature() == snap.signature()) or time.monotonic() > end:
                return snap
            prev = snap
            time.sleep(quiet)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = control.W.RECT()
    control.user32.GetWindowRect(control.W.HWND(hwnd), control.C.byref(r))
    return max(r.left, -32000), max(r.top, -32000), r.right, r.bottom


def screenshot(region: tuple[int, int, int, int] | None = None, max_side: int = 1280, mirror: bool = False):
    """Returns (base64 jpeg, left, top, scale); screen = left + image_x * scale."""
    import mss
    from PIL import Image
    with mss.MSS() as s, control.unseen():
        mon = s.monitors[1]
        box = mon if region is None else {"left": region[0], "top": region[1],
                                          "width": max(8, region[2] - region[0]),
                                          "height": max(8, region[3] - region[1])}
        raw = s.grab(box)
    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    scale = max(1.0, max(img.size) / max_side)
    if scale > 1:
        img = img.resize((round(img.width / scale), round(img.height / scale)), Image.BILINEAR)
    if mirror:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=78)
    return base64.b64encode(buf.getvalue()).decode(), box["left"], box["top"], scale
