"""Runs a list of steps quickly, with the safety gate in front of each one."""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import quote_plus, urlparse

from . import capture, control, safety
from .screen import Element, Eyes, Snapshot, window_rect

STEPS = ("click", "double_click", "right_click", "drag", "type", "key", "scroll", "open", "switch",
         "window", "url", "volume", "wait", "powershell", "repeat", "capture", "record", "card")


class Stopped(Exception):
    """The user took over or said stop."""


class StepError(Exception):
    """The step could not be done; the message tells Claude why."""


@dataclass
class Result:
    ok: bool = True
    done: list[str] = field(default_factory=list)
    error: str = ""
    output: str = ""


class Hands:
    def __init__(self, apps: control.Apps, eyes: Eyes, confirm: Callable[[str], bool],
                 show: Callable[[str, tuple[int, int] | None], None]) -> None:
        self.apps, self.eyes, self.confirm, self.show = apps, eyes, confirm, show
        self.card: Callable[[str, str], None] = lambda title, text: None
        self.abort = threading.Event()
        self.nudge = threading.Event()  # the user said something new: end open-ended steps
        self.gliding = False
        self.pace = 1.0  # of open-ended scrolling; "faster" and "slower" change it
        self.trusted: re.Pattern | None = None  # buttons the user approved by name, for one request
        self.drafts: re.Pattern | None = None  # the same, but only until something has been typed
        self.typed = False
        self.snap = Snapshot()

    def run(self, steps: list[dict], snap: Snapshot | None = None) -> Result:
        res = Result()
        self.snap = snap or self.eyes.snapshot(False)
        self.nudge.clear()
        control.pointer.arm()
        try:
            for i, step in enumerate(steps):
                self._alive()
                try:
                    do = step.get("do")
                    if do in ("open", "switch", "window") and not step.get("app"):
                        # Claude sometimes puts the name in a neighbouring field.
                        name = next((step[k] for k in ("title", "window", "name", "text", "search") if step.get(k)), "")
                        step = dict(step, app=str(name))
                    if do not in STEPS:
                        raise StepError(f"unknown action {do!r}")
                    res.done.append(getattr(self, f"_do_{do}")(step, res))
                except (StepError, ValueError, TypeError, control.InputBlocked, OSError) as e:
                    res.ok, res.error = False, f"step {i + 1} ({step.get('do')}) failed: {e}"
                    break
        finally:
            control.pointer.disarm()
        return res

    def _alive(self) -> None:
        if not self.abort.is_set() and control.pointer.user_moved():
            self.abort.set()
        if self.abort.is_set():
            raise Stopped()

    def _pause(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self.nudge.is_set():
            self._alive()
            time.sleep(0.01)

    def _refresh(self) -> None:
        self.snap = self.eyes.snapshot(False)

    # ------------------------------------------------------------- targets

    def _target(self, step: dict, res: Result, keys=("id", "x", "y")) -> tuple[int, int, Element | None]:
        eid, x, y = (step.get(k) for k in keys)
        if eid is not None:
            el = self.snap.get(int(eid))
            if el is None:
                raise StepError(f"there is no element {eid}")
            if res.done:
                el = self._again(el)  # an earlier step may have moved it
            elif control.foreground() != self.snap.hwnd:
                raise StepError("a different window is in front now")
            if not el.enabled:
                raise StepError(f'"{el.name}" is disabled')
            return *el.center, el
        if x is None or y is None:
            raise StepError("needs an id, or x and y")
        return int(x), int(y), self.snap.at(int(x), int(y))

    def _again(self, el: Element) -> Element:
        """Find the same control on the screen as it is now. Ids in self.snap stay valid."""
        same = [e for e in self.eyes.snapshot(False).elements if e.kind == el.kind and e.name == el.name]
        if not same:
            raise StepError(f'"{el.name}" is no longer on screen')
        cx, cy = el.center
        return min(same, key=lambda e: abs(e.center[0] - cx) + abs(e.center[1] - cy))

    def _gate(self, step: dict, target: Element | None, snap: Snapshot | None = None) -> bool:
        """Returns True if the user was asked, since the screen may have changed meanwhile."""
        v = safety.check(step, snap or self.snap, target)
        if v.kind == safety.ALLOW:
            return False
        if v.kind == safety.BLOCK:
            raise StepError(f"not allowed: {v.reason}")
        if self.trusted and step.get("do") == "click" and target and self.trusted.fullmatch(target.name.strip()):
            return False
        # "Reply" opens a draft, but on some sites it also posts one. Once there is text, ask.
        if self.drafts and not self.typed and step.get("do") == "click" and target and \
                self.drafts.fullmatch(target.name.strip()) and not (snap or self.snap).has_draft():
            return False
        before = control.foreground()
        control.pointer.disarm()  # the user may use the mouse to answer
        yes = self.confirm(v.reason)
        if self.abort.is_set():
            raise Stopped()
        if not yes:
            raise StepError("the user said no to this step; do not try another way")
        if before and control.foreground() != before and not control.focus(before):
            raise StepError("the window changed while waiting for the user's answer")
        control.pointer.arm()
        return True

    # --------------------------------------------------------------- steps

    def _do_click(self, step, res, button="left", count=1) -> str:
        x, y, el = self._target(step, res)
        if self._gate(step, el) and step.get("id") is not None:
            x, y = self._again(el).center
        self._alive()
        label = el.name if el and el.name else f"{x},{y}"
        self.show(f"Click {label}", (x, y))
        control.click(x, y, button, count)
        return f"clicked {label}"

    def _do_double_click(self, step, res) -> str:
        return self._do_click(step, res, count=2)

    def _do_right_click(self, step, res) -> str:
        return self._do_click(step, res, button="right")

    def _do_drag(self, step, res) -> str:
        x, y, el = self._target(step, res)
        x2, y2, _ = self._target(step, res, ("to_id", "to_x", "to_y"))
        self._gate(step, el)
        self._alive()
        self.show("Drag", (x, y))
        control.drag(x, y, x2, y2)
        return "dragged"

    def _do_type(self, step, res) -> str:
        text = str(step.get("text", ""))
        where, el = None, None
        if step.get("id") is not None or step.get("x") is not None:
            x, y, el = self._target(step, res)
            self._gate(step, el)
            self._alive()
            control.click(x, y)
            self._pause(0.06)
            where = (x, y)
        # Judge what really has focus now, not what we hoped the click would focus.
        now = self.eyes.snapshot(False)
        soft = safety.soft_breaks(now, el or now.focused)
        if now.focused is not None or where is None:
            check = dict(step, text=text.replace("\n", " ")) if where else step
            self._gate(check, None, now)
        self._alive()
        self.show(f"Type “{text[:40]}”", where)
        self.typed = True
        if step.get("replace"):
            control.press("ctrl+a")
        if step.get("paste"):
            with capture.borrowed_clipboard():
                capture.text_to_clipboard(text)
                control.press("ctrl+v")
                self._pause(0.1)
        else:
            control.type_text(text, self.abort, soft)
        self._alive()
        return f"typed {len(text)} characters"

    def _do_key(self, step, res) -> str:
        keys = str(step.get("keys", ""))
        control.parse_keys(keys)
        last = keys.lower().replace(" ", "").split("+")[-1]
        if last in ("enter", "return", "space", "delete", "del"):
            if res.done:
                self._pause(0.05)
            self._gate(step, None, self.eyes.snapshot(False))
        else:
            self._gate(step, None)
        self._alive()
        self.show(keys.replace("+", " + ").title(), None)
        control.press(keys, int(step.get("times") or 1))
        return f"pressed {keys}"

    def _do_scroll(self, step, res) -> str:
        d = step.get("direction") or "down"
        if d not in ("up", "down", "left", "right"):
            raise StepError("direction must be up, down, left or right")
        if step.get("id") is not None or step.get("x") is not None:
            x, y, _ = self._target(step, res)
            control.pointer.place(x, y)
        else:
            l, t, r, b = window_rect(control.foreground())
            x, y = control.cursor()
            if not (l <= x < r and t <= y < b):
                control.pointer.place((l + r) // 2, (t + b) // 2)
        if step.get("keep"):
            return self._glide(d)
        self.show(f"Scroll {d}", None)
        control.scroll(d, int(step.get("amount") or 5))
        return f"scrolled {d}"

    def _glide(self, d: str) -> str:
        """Scroll smoothly until the user says stop, moves the mouse or asks for something else."""
        self.show(f"Scrolling {d}. Say stop, faster or slower", None)
        self.gliding, self.pace = True, 1.0
        end = time.monotonic() + 180
        try:
            while time.monotonic() < end and not self.nudge.is_set():
                self._alive()
                control.glide(d, max(4, round(12 * self.pace)))
                time.sleep(0.03)
        finally:
            self.gliding = False
        return f"scrolled {d}"

    def _do_repeat(self, step, res) -> str:
        keys = [str(k) for k in step.get("sequence") or []]
        if not keys:
            raise StepError("needs sequence, a list of keys")
        for k in keys:
            control.parse_keys(k)
        self._gate(step, None)
        gap = max(0.02, min(float(step.get("seconds_between") or 0.12), 5))
        end = time.monotonic() + max(0.1, min(float(step.get("seconds") or 5), 60))
        self.show("Pressing " + ", ".join(keys)[:40], None)
        hwnd, n = control.foreground(), 0
        while time.monotonic() < end and not self.nudge.is_set():
            self._alive()
            if control.foreground() != hwnd:
                raise StepError("another window came to the front")
            control.press(keys[n % len(keys)])
            n += 1
            self._pause(gap)
        return f"pressed {n} keys"

    def _area(self, step: dict, res: Result):
        if step.get("id") is not None:
            el = self.snap.get(int(step["id"]))
            if el is None:
                raise StepError(f"there is no element {step['id']}")
            return (self._again(el) if res.done else el).rect
        if step.get("x") is not None and step.get("to_x") is not None:
            return int(step["x"]), int(step["y"]), int(step["to_x"]), int(step["to_y"])
        return None if step.get("whole_screen") else capture.front_window()

    def _do_capture(self, step, res) -> str:
        path = capture.shot(self._area(step, res))
        self.show("Screenshot copied", None)
        return f"screenshot copied, ready to paste; saved as {path}"

    def _do_record(self, step, res) -> str:
        s = max(1.0, min(float(step.get("seconds") or 3), 30))
        area = self._area(step, res)
        self.show(f"Recording {s:g} seconds", None)
        path = capture.record(area, s, self._alive)
        return f"recording copied, ready to paste; saved as {path}"

    def _do_card(self, step, res) -> str:
        title, text = str(step.get("title") or "").strip(), str(step.get("text") or "").strip()
        self.card(title, text)
        return "showed the card" if title or text else "closed the cards"

    def _do_open(self, step, res) -> str:
        name = str(step.get("app") or "").strip()
        if not name:
            raise StepError("needs the app name in app")
        if not step.get("new"):
            w = control.find_window(name, 88)
            if w and control.focus(w["hwnd"]):
                self.show(f"Switch to {w['title'][:40]}", None)
                self._refresh()
                return f"switched to its open window, {w['title']}"
        hit = self.apps.find(name)
        if not hit:
            raise StepError(f'no app called "{name}" in the Start menu')
        self.show(f"Open {hit[0].title()}", None)
        before = control.foreground()
        self.apps.launch(hit[1])
        came = control.wait_new_foreground(before, 6.0, self.abort)
        self._alive()
        self._refresh()
        if not came:
            raise StepError(f"started {hit[0]} but its window has not come to the front yet")
        return f"opened {hit[0]}"

    def _do_switch(self, step, res) -> str:
        w = control.find_window(str(step.get("app") or ""), 75)
        if not w:
            raise StepError(f'no open window matches "{step.get("app")}"')
        self.show(f"Switch to {w['title'][:40]}", None)
        if not control.focus(w["hwnd"]):
            raise StepError("Windows did not let me bring that window to the front")
        self._refresh()
        return f"switched to {w['title']}"

    def _do_window(self, step, res) -> str:
        op, hwnd = step.get("op"), None
        if op not in ("close", "minimize", "maximize", "restore"):
            raise StepError("op must be close, minimize, maximize or restore")
        if step.get("app"):
            w = control.find_window(step["app"], 82)
            if not w:
                raise StepError(f'no open window matches "{step["app"]}"')
            hwnd = w["hwnd"]
        self.show(f"{op.title()} window", None)
        control.window_op(op, hwnd)
        self._pause(0.12)
        self._refresh()
        return f"{op} window"

    def _do_url(self, step, res) -> str:
        url = str(step.get("url") or "").strip()
        if step.get("search"):
            url = "https://www.google.com/search?q=" + quote_plus(str(step["search"]))
        if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
            url = "https://" + url
        p = urlparse(url)
        if p.scheme.lower() not in ("http", "https") or not p.netloc:
            raise StepError("only http and https addresses can be opened")
        self.show(f"Go to {p.netloc}", None)
        before = control.title_of(control.foreground())
        os.startfile(url)
        end = time.monotonic() + 4
        while time.monotonic() < end and control.title_of(control.foreground()) == before:
            self._pause(0.03)
        self._refresh()
        return f"opened {url}"

    def _do_volume(self, step, res) -> str:
        if step.get("mute") is not None:
            control.set_mute(bool(step["mute"]))
            note = "muted" if step["mute"] else "unmuted"
        elif step.get("level") is not None:
            control.set_volume(int(step["level"]))
            note = f"volume {int(step['level'])}%"
        else:
            note = f"volume {control.change_volume(int(step.get('change') or 10))}%"
        self.show(note.capitalize(), None)
        return note

    def _do_wait(self, step, res) -> str:
        s = max(0.05, min(float(step.get("seconds") or 0.5), 10))
        self._pause(s)
        return f"waited {s:g}s"

    def _do_powershell(self, step, res) -> str:
        cmd = str(step.get("text") or "").strip()
        if not cmd:
            raise StepError("needs the command in text")
        self._gate(step, None)
        self.show("Running command", None)
        p = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + cmd],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            encoding="utf-8", errors="replace", creationflags=0x08000000)
        out: list[str] = []
        reader = threading.Thread(target=lambda: out.append(p.stdout.read()), daemon=True)
        reader.start()
        end = time.monotonic() + 60
        while p.poll() is None:
            if self.abort.is_set():
                p.kill()
                raise Stopped()
            if time.monotonic() > end:
                p.kill()
                raise StepError("the command took over 60 seconds and was stopped")
            time.sleep(0.02)
        reader.join(2)
        text = (out[0] if out else "").strip()
        res.output += text[:6000] + ("\n(cut)" if len(text) > 6000 else "")
        if p.returncode:
            raise StepError(f"exit code {p.returncode}: {text[-600:]}")
        return "ran command"
