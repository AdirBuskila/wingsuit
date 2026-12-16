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

from rapidfuzz import fuzz

from . import control, early, obsidian, reflex, routines
from .actions import Hands, Stopped
from .brain import Brain
from . import crafts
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
    "early": True,  # open apps and sites while the rest of the sentence is still being said
    "vault": "",  # the Obsidian vault for notes, by name; empty for the one that is open
    "notes_folder": "Wingsuit",  # where new notes go inside the vault
    "perch": None,  # where the flyer rests, as shares of the screen
}
CONFIRM_SECONDS = 30
# The only button a snap may press without asking, and only after the user agreed to the rule.
SEND = re.compile(r"send(?: (?:message|now|email|reply))?(?:\W*\(ctrl\W*enter\)\W*)?", re.I)
# Buttons that only open a draft in most apps. Saying their name is approval enough.
NAMED = re.compile(r"reply(?: all)?|forward|share", re.I)
PACE = {"faster": 1.8, "go faster": 1.8, "speed up": 1.8, "even faster": 1.8, "can you go faster": 1.8, "go even faster": 1.8,
        "slower": 0.55, "go slower": 0.55, "slow down": 0.55, "a bit slower": 0.55, "a little slower": 0.55}
LIVE_END = {"stop listening", "that's all", "that is all", "go to sleep", "we're done", "goodbye"}
TAKEN = {w for words in (reflex.STOP, reflex.YES, reflex.NO, LIVE_END, PACE) for w in words}  # can't be given another meaning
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
        self.hands.card = lambda title, text: self.ui("card", text, 0, title)
        self.hands.notes = obsidian.Notes(cfg.get("vault") or "", cfg.get("notes_folder", "Wingsuit") or "")
        self.hands.notes.card = self.hands.card
        for app in self.hands.crafts.values():
            app.tell = self._news
        reflex.notes = self.hands.notes
        self.live = False  # every sentence is for us, no key and no wake word
        self.on_live: Callable[[bool], None] = lambda on: None
        self.routines = routines.Routines(ROOT / "commands.json")  # the user's own commands
        self.rule = ""  # what a finger snap does; forgotten when the app closes
        self.brain = Brain(self.hands, cfg["model"], cfg["effort"])
        self.busy = threading.Event()
        self.asking = threading.Event()
        self._answer: queue.Queue[bool] = queue.Queue()
        self._jobs: queue.Queue = queue.Queue()
        self._snap: Snapshot | None = None
        self._snap_ready = threading.Event()
        self._peek = threading.Event()
        self.last: dict = {}
        self.sentence = early.Sentence()  # the one being said now
        self._parting = False  # what runs is an early part of a sentence
        self._asked = ("", -1e9)  # the last request to Claude, and when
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
        if self.sentence.started:
            self.sentence.stopped = True
        while not self._jobs.empty():  # nothing that is waiting may start after a stop
            try:
                self._jobs.get_nowait()
            except queue.Empty:
                break
        self.hush()
        self.brain.interrupt()
        if self.asking.is_set():
            self._answer.put(False)

    # ------------------------------------------------------------- confirm

    def _news(self, ok: bool, said: str) -> None:
        """Something finished long after it was asked for. It waits for the request that is running now."""
        def go():
            while self.busy.is_set():
                time.sleep(0.2)
            self.ui("done" if ok else "error", said, 6)
            self.speak(said)
        threading.Thread(target=go, name="news", daemon=True).start()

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

    @property
    def occupied(self) -> bool:
        """Busy with an earlier request, not just with the start of this sentence."""
        return self.busy.is_set() and not self._parting

    def begin_sentence(self) -> None:
        self.sentence = early.Sentence()

    def hear_part(self, text: str) -> None:
        """The words so far, while the user is still talking. A finished harmless part starts now."""
        if not self.cfg.get("early", True) or self.asking.is_set() or self.hands.gliding or self.occupied:
            return
        sentence = self.sentence
        try:
            step = sentence.hear(text, self.apps)
        except Exception as e:  # the microphone's thread must survive anything
            print(f"early: {type(e).__name__}: {e}", flush=True)
            return
        if step:
            self._jobs.put(("", {"part": (sentence, len(sentence.started) - 1, step)}, time.perf_counter()))

    def hear(self, text: str, info: dict | None = None, need_wake: bool = False) -> None:
        sentence, self.sentence = self.sentence, early.Sentence()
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
        if sentence.stopped:
            self.ui("done", "Stopped", 1.2)
            return
        said = reflex.normalize(text).lower()
        if self.live and said in LIVE_END:
            self.on_live(False)
            return
        if self.hands.gliding and said in PACE:
            self.hands.pace = max(0.2, min(self.hands.pace * PACE[said], 12))
            self.ui("acting", said.capitalize())
            return
        if self.hands.gliding and len(said.split()) == 1 and said not in ("up", "down"):
            said = "stop"  # one short word over a moving page; "stop" is often misheard
        if said in reflex.STOP:
            self.stop()
            self.ui("done", "Stopped", 1.2)
            return
        if lesson := self.routines.handle(text, self.apps, TAKEN):
            return self._learned(*lesson)
        if name := self.routines.match(text):
            text, info, sentence = self.routines.all[name], {**(info or {}), "routine": name}, early.Sentence()
        job = (text, {**(info or {}), **({"sentence": sentence} if sentence.started else {})}, time.perf_counter())
        if self.occupied:
            if self.last.get("path") == "claude":  # keep going, with the correction
                self.ui("thinking", text)
                self.brain.steer(text, lambda: self._jobs.put(job))
                return
            self.hands.nudge.set()
            self.stop()  # a new request replaces the one in progress
        self._jobs.put(job)

    def _learned(self, state: str, text: str, card: str) -> None:
        self.ui(state, text, 6)
        if card:
            self.hands.card("Your commands", card)
        self.speak(text.split(". ")[0])

    def snapped(self) -> None:
        """A finger snap was heard."""
        if not self.rule or self.busy.is_set():
            return
        if self.asking.is_set():
            return
        self.peek()
        self._jobs.put((self.rule, {"snap": True}, time.perf_counter()))

    def _set_rule(self, what: str) -> None:
        if what == "off":
            self.rule = ""
            self.ui("done", "Snaps do nothing now", 2)
            return
        known = re.fullmatch(r"(?:(?:hit|it|hid|press|click|tap)(?: on)? )?(?:the )?sen[dt](?: button| it)?", what, re.I)
        if not known and not reflex.parse(what, self.apps):
            # "Hit send" is easily misheard, and the question below catches a wrong guess.
            known = fuzz.ratio(what.lower().strip(" .,!?"), "hit send") >= 60
        what = "click send" if known else what
        if not known and not reflex.parse(what, self.apps):
            self.ui("error", f"A snap can only do simple commands. I can't do “{what}” on a snap.", 5)
            return
        if known and not self._confirm("Every finger snap will press Send, without asking"):
            self.ui("done", "Okay, no snap", 2)
            return
        self.rule = what
        self.ui("done", f"Snap your fingers to {'send' if known else what}", 3)
        self.speak("Ready. Snap away.")

    def _work(self) -> None:
        while True:
            text, info, t0 = self._jobs.get()
            part = info.get("part")
            try:
                self._run_part(*part) if part else self._run(text, info, t0)
            except Stopped:
                self.ui("done", "Stopped, you have the controls", 1.6)
            except Exception as e:
                print(f"failed: {type(e).__name__}: {e}", flush=True)
                self.ui("error", f"Something went wrong: {e}", 5)
            finally:
                self.busy.clear()
                self._parting = False
                if not part:
                    self.last["finished"] = True

    def _run_part(self, sentence: early.Sentence, index: int, step: dict) -> None:
        """One early part. They share the queue with whole sentences, so the order is always the spoken one."""
        if sentence.stopped or len(sentence.ran) != index:  # or the part before it failed
            return
        self._parting = True
        self.hands.abort.clear()
        self.busy.set()
        res = self.hands.run([step], None)
        self._snap = None  # what was read when the user started talking is out of date
        if res.ok:
            sentence.ran.append(res.done[-1])
        else:
            sentence.closed = True  # the whole sentence gets another try at the end

    def _run(self, text: str, info: dict, t0: float) -> None:
        sentence: early.Sentence | None = info.pop("sentence", None)
        done = "; ".join(sentence.ran) if sentence else ""
        rest, names = text, sentence.started[:len(sentence.ran)] if sentence else []
        self.last = {"text": text, **info, **({"early": done} if done else {})}
        self.hands.abort.clear()
        self.hands.typed = False
        for app in self.hands.crafts.values():
            app.begin()
        self.busy.set()
        # Most reflexes do not need the screen; only wait for it when a click might use it.
        if done:
            rest = early.left(text, names, self.apps)
            changed = rest is None  # the user corrected themselves, or the first words were misheard
            rest = text if changed else rest
            if not reflex.normalize(rest) or reflex.normalize(rest).lower() in reflex.STOP:
                self.last.update(path="early", ok=True, ms=round((time.perf_counter() - t0) * 1000))
                self.ui("done", _sentence(done), 1.3)
                return self._log()
        r = reflex.parse(rest, self.apps, exe=control.exe_of(control.foreground()))
        if r and r.steps and r.steps[0]["do"] == "craft" and not crafts.APPS[r.steps[0]["app"]].ready():
            r = reflex.parse(rest, self.apps) or r  # "undo" works as a key in any app
        snap = None
        if r is None:
            snap = self._screen()
            r = reflex.parse(rest, self.apps, snap)
        if r is None and info.get("snap"):
            self.ui("idle", "")  # nothing to send here
            return
        if r:
            self.last["path"] = "reflex"
            if done and changed and r.steps:  # never twice, whatever the words turned into
                r.steps = [s for s in r.steps if s not in sentence.steps[:len(sentence.ran)]]
                if not r.steps:
                    self.ui("done", _sentence(done), 1.3)
                    return self._log()
            if r.rule:
                return self._set_rule(r.rule)
            if r.say:
                self.last["ms"] = round((time.perf_counter() - t0) * 1000)
                self.ui("done", r.say, 4)
                self.speak(r.say)
                return self._log()
            self.last["start_ms"] = round((time.perf_counter() - t0) * 1000)
            self.hands.trusted = SEND if info.get("snap") and self.rule == "click send" else None
            self.hands.drafts = NAMED
            try:
                res = self.hands.run(r.steps, snap)
            finally:
                self.hands.trusted = self.hands.drafts = None
            self.last.update(ms=round((time.perf_counter() - t0) * 1000), ok=res.ok, error=res.error)
            game = r.steps[0]["do"] in ("sudoku", "snake")
            if res.ok or not game or self.hands.typed:
                self._log()
                if res.ok:
                    if done and changed:
                        res.done[-1] += f". Before that I {done}"
                    self.ui("done", _sentence(res.done[-1]), 4 if game or len(res.done[-1]) > 60 else 1.3)
                    if game:
                        self.speak(res.done[-1])
                else:
                    self.ui("error", _sentence(res.error.split("failed: ", 1)[-1]), 4)
                return
            snap = self.eyes.snapshot()  # no board found: Claude can scroll to it or start the game
        self.last["path"] = "claude"
        live = self.live and not info.get("held") and not info.get("routine")  # these are always meant for us
        self.ui("thinking", text)
        # Asking for a reply approves opening one. Sending it is a separate question.
        before, when = self._asked
        near = f"{before} {text}" if time.monotonic() - when < 45 else text  # "tell her six days" goes on from it
        self._asked = (text, time.monotonic())
        said = {w.lower() for w in re.findall(r"reply|forward|share", near, re.I)}
        self.hands.drafts = re.compile(f"(?:{'|'.join(said)})(?: all)?", re.I) if said else None
        try:
            reply = self.brain.ask(text, snap, live, *([done] if done else []))
            if live and not reply.calls and not_for_us(reply.text, live) and _COMMAND.match(reflex.normalize(text)):
                first, reply = reply, self.brain.ask(text, snap)  # plainly a command, so ask once more
                reply.cost += first.cost
        finally:
            self.hands.drafts = None
        self.last.update(ms=round((time.perf_counter() - t0) * 1000), first_action_ms=reply.first_action_ms,
                         calls=reply.calls, cost=round(reply.cost, 6), ok=not reply.error and not reply.stopped, error=reply.error, reply=reply.text)
        self._spend(reply.cost)
        self._log()
        if reply.stopped or self.hands.abort.is_set():
            raise Stopped()
        if reply.error:
            self.ui("error", _explain(reply.error), 7)
            self.speak("I couldn't do that.")
            return
        if not_for_us(reply.text, live and not reply.calls):
            self.ui("idle", "") if live else self.ui("done", "Say that again?", 3)
            return
        self.ui("done", reply.text or "Done", min(12, 2.5 + len(reply.text) / 22))
        self.speak(reply.text)

    def _spend(self, dollars: float) -> None:
        """Keeps this month's estimated total, shown in the menu."""
        month = time.strftime("%Y-%m")
        total = self.spent() + dollars
        (ROOT / "spend.json").write_text(json.dumps({"month": month, "dollars": round(total, 6)}), "utf-8")

    @staticmethod
    def spent() -> float:
        try:
            d = json.loads((ROOT / "spend.json").read_text("utf-8"))
            return float(d["dollars"]) if d["month"] == time.strftime("%Y-%m") else 0.0
        except (OSError, ValueError, KeyError):
            return 0.0

    def _log(self) -> None:
        if self.cfg["keep_log"]:
            row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **self.last}
            with open(ROOT / "wingsuit.log", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


# "Make a canvas of ideas": nobody says this in passing, so Claude's "ignore" is a slip. "Make sure you" is not here.
_COMMAND = re.compile(r"(?:make|create|write|draw|add|open|show|find|play|translate|summarize|explain)(?: me)? (?:an?|the|this|some|my)\b", re.I)


def _sentence(s: str) -> str:
    return s[:1].upper() + s[1:]  # capitalize() would change the names of files and notes


def not_for_us(reply: str, live: bool) -> bool:
    """Claude's "ignore", or it talking to itself about what it overheard."""
    words = reply.strip(" .!\"'*").lower()
    return words == "ignore" or live and bool(re.search(r"^ignore\b|\bignore$|\bthe user\b|\bthe assistant\b", words))


def _explain(error: str) -> str:
    low = error.lower()
    if "authentic" in low or "api_key" in low or "x-api-key" in low:
        return "That needs Claude. Right-click the flyer and choose “Claude API key…”. Simple commands work without it."
    if "ratelimit" in low or "credit balance" in low or "billing" in low:
        return "Claude says your account is out of credit or over its limit. Simple commands still work."
    if "connection" in low or "timeout" in low:
        return "Can't reach Claude. Simple commands still work offline."
    return error[:300]
