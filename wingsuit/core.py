"""Pilot: takes a sentence, picks reflex or brain, reports progress. Has no UI of its own."""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

from . import control, reflex
from .actions import Hands, Stopped
from .brain import Brain
from .screen import Eyes, Snapshot

ROOT = Path(os.environ.get("WINGSUIT_HOME") or Path.home() / ".wingsuit")  # short path: many libraries break past 260 characters
MODELS = ROOT / "models"
DEFAULTS = {
    "model": "claude-haiku-5-5",
    "effort": "low",
    "speak": True,
    "voice": "vits-piper-en_US-ljspeech-medium",
    "hands_free": False,
    "keep_log": True,
}
CONFIRM_SECONDS = 30
WAKE = re.compile(r"^\W*(?:(?:hey|ok|okay|hi)\W+)?(?:wing\s?suits?|wing\s?soot|computer)\b\W*", re.I)


def load_config() -> dict:
    path = ROOT / "config.json"
    cfg = dict(DEFAULTS)
    if path.exists():
        try:
            cfg.update({k: v for k, v in json.loads(path.read_text("utf-8")).items() if k in DEFAULTS})
        except (ValueError, AttributeError):
            print("config.json is not valid JSON, using the defaults", flush=True)
    return cfg


def save_config(cfg: dict) -> None:
    (ROOT / "config.json").write_text(json.dumps(cfg, indent=2), "utf-8")


class Pilot:
    def __init__(self, cfg: dict, ui: Callable[..., None], speak: Callable[[str], None],
                 hush: Callable[[], None] = lambda: None) -> None:
        """ui(state, text, hold_seconds=0, at=None) must be safe to call from any thread."""
        self.cfg, self.ui, self.speak, self.hush = cfg, ui, speak, hush
        self.apps = control.Apps(ROOT / "apps.json")
        self.eyes = Eyes()
        self.hands = Hands(self.apps, self.eyes, self._confirm, self._show)
        self.brain = Brain(self.hands, cfg["model"], cfg["effort"])
        self.busy = threading.Event()
        self.asking = threading.Event()
        self._answer: queue.Queue[bool] = queue.Queue()
        self._jobs: queue.Queue = queue.Queue()
        self._snap: Snapshot | None = None
        self._snap_ready = threading.Event()
        self._peek = threading.Event()
        self.last: dict = {}
        for fn in (self._work, self._peeker, self._brakes, self.brain.start, self._index_apps):
            threading.Thread(target=fn, name=fn.__name__, daemon=True).start()

    def _index_apps(self) -> None:
        try:
            self.apps.refresh()
        except Exception as e:
            print(f"could not list apps: {e}", flush=True)

    # ------------------------------------------------- screen, read early

    def peek(self) -> None:
        """Read the screen while the user is still talking."""
        self._snap_ready.clear()
        self._peek.set()
        self.brain.warm()

    def _peeker(self) -> None:
        while True:
            self._peek.wait()
            self._peek.clear()
            try:
                self._snap = self.eyes.snapshot()
            except Exception as e:
                print(f"screen: {e}", flush=True)
                self._snap = None
            self._snap_ready.set()

    def _screen(self) -> Snapshot:
        self._snap_ready.wait(1.5)
        snap = self._snap
        if snap is None or snap.hwnd != control.foreground() or control.title_of(snap.hwnd)[:60] != snap.title[:60]:
            snap = self.eyes.snapshot()
        end = time.monotonic() + 0.7
        while not snap.elements and time.monotonic() < end:  # a window can appear before its controls do
            time.sleep(0.04)
            snap = self.eyes.snapshot()
        return snap

    # -------------------------------------------------------------- brakes

    def _brakes(self) -> None:
        """Esc twice, or moving the mouse, stops everything. Polling avoids system-wide hooks."""
        last_esc, was = 0.0, False
        while True:
            if not self.busy.is_set():
                self.busy.wait()
                was, last_esc = control.key_down(0x1B), 0.0
            now, down = time.monotonic(), control.key_down(0x1B)
            if down and not was and now - control.pointer.last_injected_esc > 0.15:
                if now - last_esc < 0.6:
                    self.stop()
                last_esc = now
            was = down
            if control.pointer.user_moved():
                self.stop()
            time.sleep(0.008)

    def stop(self) -> None:
        self.hush()
        self.brain.interrupt()
        if self.asking.is_set():
            self._answer.put(False)

    # ------------------------------------------------------------- confirm

    def _confirm(self, what: str) -> bool:
        while not self._answer.empty():
            self._answer.get_nowait()
        self.asking.set()
        self.ui("confirm", what)
        self.speak(what.split("\n")[0].rstrip(":") + ". Okay?")
        try:
            yes = self._answer.get(timeout=CONFIRM_SECONDS)
        except queue.Empty:
            yes = False
        finally:
            self.asking.clear()
        self.hush()
        self.ui("acting", "")
        return yes

    def answer(self, yes: bool) -> None:
        if self.asking.is_set():
            self._answer.put(yes)

    def _show(self, text: str, at: tuple[int, int] | None) -> None:
        self.ui("acting", text, 0, at)

    # ----------------------------------------------------------- sentences

    def hear(self, text: str, info: dict | None = None, need_wake: bool = False) -> None:
        if self.asking.is_set():
            yes = reflex.answer(text)
            if yes is not None:
                self.answer(yes)
            return
        if need_wake:
            m = WAKE.match(text)
            if not m:
                self.ui("idle", "")
                return
            text = text[m.end():]
        if not text.strip():
            self.ui("idle", "")
            return
        if reflex.normalize(text).lower() in reflex.STOP:
            self.stop()
            self.ui("done", "Stopped", 1.2)
            return
        if self.busy.is_set():
            self.stop()  # a new request replaces the one in progress
        self._jobs.put((text, info or {}, time.perf_counter()))

    def _work(self) -> None:
        while True:
            text, info, t0 = self._jobs.get()
            try:
                self._run(text, info, t0)
            except Stopped:
                self.ui("done", "Stopped, you have the controls", 1.6)
            except Exception as e:
                print(f"failed: {type(e).__name__}: {e}", flush=True)
                self.ui("error", f"Something went wrong: {e}", 5)
            finally:
                self.busy.clear()
                self.last["finished"] = True

    def _run(self, text: str, info: dict, t0: float) -> None:
        self.last = {"text": text, **info}
        self.hands.abort.clear()
        self.busy.set()
        # Most reflexes do not need the screen; only wait for it when a click might use it.
        r = reflex.parse(text, self.apps)
        snap = None
        if r is None:
            snap = self._screen()
            r = reflex.parse(text, self.apps, snap)
        if r:
            self.last["path"] = "reflex"
            if r.say:
                self.last["ms"] = round((time.perf_counter() - t0) * 1000)
                self.ui("done", r.say, 4)
                self.speak(r.say)
                return self._log()
            self.last["start_ms"] = round((time.perf_counter() - t0) * 1000)
            res = self.hands.run(r.steps, snap)
            self.last.update(ms=round((time.perf_counter() - t0) * 1000), ok=res.ok, error=res.error)
            self._log()
            if res.ok:
                self.ui("done", res.done[-1].capitalize(), 1.3)
            else:
                self.ui("error", res.error.split("failed: ", 1)[-1].capitalize(), 4)
            return
        self.last["path"] = "claude"
        self.ui("thinking", text)
        reply = self.brain.ask(text, snap)
        self.last.update(ms=round((time.perf_counter() - t0) * 1000), first_action_ms=reply.first_action_ms,
                         calls=reply.calls, ok=not reply.error and not reply.stopped, error=reply.error, reply=reply.text)
        self._log()
        if reply.stopped or self.hands.abort.is_set():
            raise Stopped()
        if reply.error:
            self.ui("error", _explain(reply.error), 7)
            self.speak("I couldn't do that.")
            return
        self.ui("done", reply.text or "Done", min(12, 2.5 + len(reply.text) / 22))
        self.speak(reply.text)

    def _log(self) -> None:
        if self.cfg["keep_log"]:
            row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **self.last}
            with open(ROOT / "wingsuit.log", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _explain(error: str) -> str:
    low = error.lower()
    if "authentic" in low or "api_key" in low or "x-api-key" in low:
        return "That needs Claude. Right-click this pill and choose “Claude API key…”. Simple commands work without it."
    if "ratelimit" in low or "credit balance" in low or "billing" in low:
        return "Claude says your account is out of credit or over its limit. Simple commands still work."
    if "connection" in low or "timeout" in low:
        return "Can't reach Claude. Simple commands still work offline."
    return error[:300]
