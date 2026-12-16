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

from . import capture, control, games, obsidian, safety
from . import crafts
from .crafts.base import brief
from .crafts.channel import CraftError
from .screen import Element, Eyes, Snapshot, window_rect

STEPS = ("click", "double_click", "right_click", "drag", "type", "key", "scroll", "open", "switch",
         "window", "url", "volume", "wait", "powershell", "repeat", "capture", "record", "card",
         "sudoku", "snake")
_BY_HAND = {"click", "double_click", "right_click", "drag", "type", "key", "repeat", "sudoku", "snake"}
CRAFT = "craft"  # a command for a Craft app; Claude reaches it through its own tool, not through act
NOTE = "note"  # a step for Obsidian; Claude reaches it through its own tool, not through act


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
        self.crafts = {exe: app() for exe, app in crafts.APPS.items()}
        for app in self.crafts.values():
            app.alive = self._alive
        self.planned = False  # these steps are Claude's idea, not the user's own words
        self.notes = obsidian.Notes()
        self.notes.card = lambda title, text: self.card(title, text)

    def run(self, steps: list[dict], snap: Snapshot | None = None) -> Result:
        res = Result()
        # A Craft app's own commands don't need the screen, so don't wait for it.
        blind = snap is None and all(isinstance(s, dict) and s.get("do") == CRAFT for s in steps)
        self.snap = snap or (Snapshot() if blind else self.eyes.snapshot(False))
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
                    if do not in STEPS and do not in (CRAFT, NOTE):
                        raise StepError(f"unknown action {do!r}")
                    if self.planned and do in _BY_HAND and (app := crafts.APPS.get(control.exe_of(control.foreground()))):
                        raise StepError(f"{app.NAME} is never clicked or typed into, only edited with the {app.TOOL['name']} tool")
                    res.done.append(getattr(self, f"_do_{do}")(step, res))
                except (StepError, ValueError, TypeError, control.InputBlocked, OSError, CraftError, obsidian.NoteError) as e:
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

    def _do_sudoku(self, step, res) -> str:
        """Read the board, solve it, type the numbers and check them. Claude's reading is the backup."""
        hwnd = control.foreground()
        rows, end = step.get("rows"), time.monotonic() + 3
        while True:
            img = capture.grab()
            board = games.find_board(img)
            if rows is not None or board and len(games.solve(games.read_digits(img, board))) == 1 or time.monotonic() > end:
                break
            self._pause(0.3)  # a banner often covers part of a new board for a moment
            if self.nudge.is_set():
                break
        if board is None:
            raise StepError("no whole Sudoku board is visible; bring all of it into view, or close what covers it, such as a "
                            "cookie notice. Do not start a new game")
        marks = games.read_marks(img, board)
        grid = games.read_digits(img, board)  # red digits are mistakes: they count as empty and get replaced
        if rows is not None:
            # Claude reads digits well but miscounts empty squares, so only the digits are taken from it.
            rows = [re.sub(r"[^1-9]", "", str(r)) for r in rows] if isinstance(rows, list) else []
            want = [sum(m != "." for m in marks[r * 9:r * 9 + 9]) for r in range(9)]
            if [len(r) for r in rows] != want:
                raise StepError(f"rows must hold {', '.join(map(str, want))} digits from top to bottom, "
                                f"but yours hold {', '.join(str(len(r)) for r in rows)}. Look and read them again")
            digits = iter("".join(rows))
            grid = "".join("0" if m == "." else (d := next(digits)) if m == "#" else (next(digits), "0")[1] for m in marks)
        answers = games.solve(grid)
        if len(answers) != 1:
            bad = games.clash(grid)
            where = f": row {bad[0] // 9 + 1} column {bad[0] % 9 + 1} and row {bad[1] // 9 + 1} column {bad[1] % 9 + 1} clash" if bad else ""
            raise StepError(f"read as {' '.join(grid[r:r + 9] for r in range(0, 81, 9))}, which has "
                            f"{'no' if not answers else 'more than one'} solution{where}. Look, and pass the digits you see in rows; "
                            "if they are the same, a number entered earlier is wrong")
        todo = [i for i in range(81) if grid[i] == "0"]
        self.show(f"Solved. Filling in {len(todo)} numbers", None)
        pad: dict[str, tuple[int, int]] = {}

        def put(i: int) -> None:
            self._alive()
            if control.foreground() != hwnd:
                raise StepError("another window came to the front")
            control.click(*games.center(board, i))
            self._pause(0.015)
            if pad:
                control.click(*pad[answers[0][i]])
            else:
                control.press(answers[0][i])
            self._pause(0.015)

        def look() -> str:
            """Find the board again each time, since an advert can move it."""
            nonlocal board
            img = capture.grab()
            board = games.find_board(img)
            return games.read_marks(img, board) if board else ""

        def settled(i: int) -> str:
            end = time.monotonic() + 0.8
            while (m := look()) and m[i] != "#" and time.monotonic() < end:
                self._pause(0.05)
            return m

        self.typed = True
        put(todo[0])
        m = settled(todo[0])
        if m and m[todo[0]] == ".":  # this site wants its own number buttons
            l, t, r, b = board
            for e in self.eyes.snapshot(False).elements:
                x, y = e.center
                if e.name.strip() in set("123456789") and not (l <= x < r and t <= y < b):
                    pad.setdefault(e.name.strip(), (x, y))
            if len(pad) < 9:
                raise StepError("the first number did not appear on the board, so I stopped")
            put(todo[0])
            m = settled(todo[0])
        if not m or m[todo[0]] != "#":
            raise StepError("the first number was not accepted, so I stopped before making more mistakes")
        for _ in range(2):
            for r in range(9):
                row = [i for i in todo if i // 9 == r and m[i] != "#"]
                if not row:
                    continue
                for i in row:
                    put(i)
                last = r == max(i for i in todo) // 9
                m = settled(row[-1])
                if not m:
                    if last:
                        return "filled in every number, and then something covered the board, probably the win screen"
                    raise StepError("the board moved out of view or got covered, so I stopped")
                if red := [i for i in todo if m[i] == "!"]:
                    raise StepError(f"the site marked row {red[0] // 9 + 1} column {red[0] % 9 + 1} wrong, so I stopped")
            if all(m[i] == "#" for i in todo):
                return f"solved it: {len(todo)} numbers entered, all squares filled, none marked wrong"
        raise StepError(f"{sum(m[i] != '#' for i in todo)} squares are still empty")

    def _do_snake(self, step, res) -> str:
        self._pause(0.1)
        with capture.camera_roll() as grab:
            try:
                bot = games.Snake(grab(None))
            except ValueError as e:
                raise StepError(str(e)) from None
            self.show("Playing Snake. Move the mouse to stop", None)
            hwnd, end = control.foreground(), time.monotonic() + max(5, min(float(step.get("seconds") or 300), 600))
            self.typed = True
            control.press(bot.start())
            at, moved = bot.head, time.monotonic()
            while time.monotonic() < end and not self.nudge.is_set():
                self._alive()
                if control.foreground() != hwnd:
                    raise StepError("another window came to the front")
                if key := bot.feed(grab(bot.box)):
                    control.press(key)
                if bot.over:
                    break
                if bot.head != at:
                    at, moved = bot.head, time.monotonic()
                elif time.monotonic() - moved > 1.5:
                    bot.over = True
                    break
        if bot.over:
            return f"played until the game ended: {bot.apples} apples eaten"
        return f"stopped playing after {bot.apples} apples, the game is still running"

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
        part = any(step.get(k) is not None for k in ("id", "to_x"))
        of = ("part of " if part else "all of ") + f"“{control.title_of(control.foreground())[:60]}”"
        path = capture.shot(self._area(step, res))
        for app in self.crafts.values():
            app.shot, app.shot_of = path, of
        self.show("Screenshot copied", None)
        return f"screenshot of {of} copied, ready to paste; saved as {path}"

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

    def _do_note(self, step, res) -> str:
        self._gate(step, None)
        done, out = self.notes.do(step, self._alive, lambda text: self.show(text, None))
        res.output += out
        if step.get("op") not in ("read", "task"):
            self._refresh()  # Obsidian is in front now, and the next step is judged by what has the cursor
        return f"{done}. {self.notes.said}" if self.notes.said else done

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
        ours = next((app for app in crafts.APPS.values() if app.opens(name)), None)  # it only lets us in if we open it
        hit = (ours.NAME, "") if ours else self.apps.find(name)
        if not hit:
            raise StepError(f'no app called "{name}" in the Start menu')
        ours = ours or next((app for app in crafts.APPS.values() if app.opens(hit[0])), None)
        self.show(f"Open {hit[0].title()}", None)
        before, old = control.foreground(), {w["hwnd"] for w in control.windows()}
        ours.start() if ours else self.apps.launch(hit[1])
        came, end = False, time.monotonic() + 6
        while not came and time.monotonic() < end:
            if came := control.wait_new_foreground(before, 0.3, self.abort):
                break
            self._alive()
            w = control.find_window(name, 88)  # Windows sometimes leaves a new window behind the others
            if w and (w["hwnd"] not in old or time.monotonic() > end - 3):
                came = control.focus(w["hwnd"])
        self._alive()
        self._refresh()
        if not came:
            raise StepError(f"started {hit[0]} but its window has not come to the front yet")
        if theirs := next((app for exe, app in crafts.APPS.items() if hit[1].lower().endswith(f"\\{exe}.exe") and not app.connected()), None):
            self.card(f"Talk to {theirs.NAME}", f"{theirs.NAME} isn't connected yet. Right-click the flyer, choose Connect {theirs.NAME} and say yes. "
                                                f"Then close {theirs.NAME} and say “open {theirs.NAME}”.")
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

    def _do_craft(self, step, res) -> str:
        command, params = str(step.get("command") or ""), step.get("params") or {}
        if not isinstance(params, dict):
            raise StepError("params must be an object")
        app = self.crafts.get(step.get("app"))
        if not app:
            raise StepError(f"unknown app {step.get('app')!r}")
        params = app.clean(params)
        self._gate(step, None)
        self._alive()
        self._bring(app.EXE)
        self.show("Exporting" if command == "export" else app.label(command), self._over(app.EXE))
        said, out = app.run(command, params)
        if answer := brief(out):
            res.output += f"{command}: {answer}\n"
        return said

    @staticmethod
    def _bring(exe: str) -> None:
        """A Craft app's edits work from anywhere, but the user wants to see them happen."""
        if control.exe_of(control.foreground()) != exe:
            if w := next((w for w in control.windows() if w["exe"] == exe), None):
                control.focus(w["hwnd"])

    @staticmethod
    def _over(exe: str) -> tuple[int, int] | None:
        """Where the flyer hovers while a Craft app edits: high over the work, clear of most of it."""
        hwnd = control.foreground()
        if control.exe_of(hwnd) != exe:
            return None
        l, t, r, b = window_rect(hwnd)
        return (l + r) // 2, t + (b - t) // 5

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
