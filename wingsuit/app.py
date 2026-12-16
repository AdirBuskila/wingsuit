"""Desktop app: hotkey, microphone, overlay and tray around the Pilot."""
from __future__ import annotations

import ctypes
import os
import signal
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMenu, QMessageBox, QSystemTrayIcon

from . import control
from .brain import save_key
from . import crafts
from .crafts.channel import CraftError
from .core import MODELS, Pilot, _explain, load_config, save_config
from .control import TALK_KEY
from .overlay import Card, Glow, Pill, Veil
from .snaps import Snaps

CONNECT_SECONDS = 40  # then say so, and let simple commands work without Claude
LIVE_SILENCE = 120  # seconds without a word before live mode ends by itself


class Bus(QObject):
    """Carries updates from worker threads to the Qt thread."""
    ui = Signal(str, str, float, object)
    level = Signal(float)
    ready = Signal()


def _icon() -> QIcon:
    return QIcon(str(Path(__file__).resolve().parent.parent / "assets" / "wingsuit.ico"))


class App:
    def __init__(self) -> None:
        self.qt = QApplication(sys.argv)
        self.qt.setQuitOnLastWindowClosed(False)
        self.cfg = load_config()
        self.bus = Bus()
        self.pill, self.glow, self.card = Pill(), Glow(), Card()
        control.ghost.windows = [int(w.winId()) for w in (self.pill, self.pill.flyer, self.card)]  # the glow never takes clicks
        control.veil = Veil((self.pill, self.pill.flyer, self.glow, self.card))
        self.last_word = 0.0
        self.pill.hands_free = self.cfg["hands_free"]
        self.ears = self.voice = None
        self.talking = False
        self.bus.ui.connect(self._ui)
        self.bus.level.connect(self.pill.set_level)
        self.pilot = Pilot(self.cfg, lambda s, t="", hold=0.0, at=None: self.bus.ui.emit(s, t, float(hold), at),
                           self._speak, self._hush)
        self.pilot.on_live = self._set_live
        self.snaps = Snaps(self.pilot.snapped)
        self.pill.answered.connect(self.pilot.answer)
        self.pill.clicked.connect(lambda: self.ears and self._set_live(not self.pilot.live))
        self._perch()
        self.pill.menu_wanted.connect(lambda pos: self.menu.popup(pos))
        self._tray()
        self.pill.show()
        self.pill.set("thinking", "Getting ready")
        threading.Thread(target=self._load, name="load", daemon=True).start()

    # ------------------------------------------------------------- startup

    def _load(self) -> None:
        from .audio import Ears, Recognizer, Voice
        try:
            self.voice = Voice(MODELS / self.cfg["voice"], self._speaking)
            self.voice.enabled = self.cfg["speak"]
        except Exception as e:  # silent, but still useful
            print(f"voice: {type(e).__name__}: {e}", flush=True)
        try:
            large = MODELS / "speech"
            rec = Recognizer(large if (large / "tokens.txt").exists() else MODELS / "speech-small")
            ears = Ears(rec, MODELS / "silero_vad.onnx", self._partial, self._final, self.bus.level.emit)
            ears.hands_free = self.cfg["hands_free"]
            ears.on_begin = self.pilot.begin_sentence
            ears.on_block = lambda b: self.snaps.feed(b) if self.pilot.rule else None
            ears.start()
            self.ears = ears
        except Exception as e:
            print(f"audio: {type(e).__name__}: {e}", flush=True)
            self.bus.ui.emit("error", f"Can't use the microphone: {e}", 10.0, None)
            return
        threading.Thread(target=self._hotkey, name="hotkey", daemon=True).start()
        # The first start after a while reads Claude's library from a cold disk, which can take many seconds.
        brain = self.pilot.brain
        if not brain.connected.wait(1):
            self.bus.ui.emit("thinking", "Almost ready, connecting to Claude", 0.0, None)
            brain.connected.wait(CONNECT_SECONDS)
        if not self.pilot.busy.is_set():  # a simple command given early keeps its own message
            late = "" if brain.connected.is_set() else " Claude is still connecting."
            self.bus.ui.emit("done", f"Ready. Hold right Ctrl and talk, or tap it twice to go live.{late}", 4.0, None)
        print("ready", flush=True)

    def _tray(self) -> None:
        self.menu = QMenu()
        self.act_free = QAction("Hands-free (say “Wingsuit…”)", checkable=True, checked=self.cfg["hands_free"])
        self.act_free.toggled.connect(self._set_hands_free)
        act_speak = QAction("Speak replies", self.menu, checkable=True, checked=self.cfg["speak"])
        act_speak.toggled.connect(self._set_speak)
        act_type = QAction("Type a command…", self.menu)
        act_type.triggered.connect(self._type_command)
        act_key = QAction("Claude API key…", self.menu)
        act_key.triggered.connect(self._set_key)
        self.act_crafts = {exe: QAction("", self.menu) for exe in crafts.APPS}
        for exe, act in self.act_crafts.items():
            act.triggered.connect(lambda _=False, exe=exe: self._connect_craft(exe))
        self.act_cost = QAction("", self.menu, enabled=False)
        self.menu.aboutToShow.connect(lambda: self.act_cost.setText(f"Claude this month: about ${self.pilot.spent():.2f}"))
        self.menu.aboutToShow.connect(self._list_crafts)
        act_quit = QAction("Quit Wingsuit", self.menu)
        act_quit.triggered.connect(self.quit)
        self.menu.addActions([act_type, self.act_free, act_speak, act_key, *self.act_crafts.values(), self.act_cost])
        self.menu.addSeparator()
        self.menu.addAction(act_quit)
        self.tray = QSystemTrayIcon(_icon())
        self.tray.setToolTip("Wingsuit: hold right Ctrl to talk")
        self.tray.setContextMenu(self.menu)
        self.tray.show()

    # ------------------------------------------------------------- display

    def _ui(self, state: str, text: str, hold: float, at) -> None:
        if state == "card":
            self.card.show_note(at or "", text)
            return
        if self.talking and state != "listening":
            return  # the user is mid-sentence; their words stay on screen
        self.pill.set(state, text, hold)
        driving = state in ("acting", "confirm")
        if driving != self.glow.isVisible():
            self.glow.setVisible(driving)
            if driving:
                self.pill.raise_()
        if at:
            self.glow.point(*at)
            r = self.glow.devicePixelRatioF()
            self.pill.flyer.fly_to(at[0] / r, at[1] / r)

    def _speak(self, text: str) -> None:
        if self.voice:
            self.voice.say(text)

    def _hush(self) -> None:
        if self.voice:
            self.voice.hush()

    def _speaking(self, on: bool) -> None:
        if self.ears:
            self.ears.muted = on  # do not listen to ourselves

    # ------------------------------------------------------------ settings

    def _perch(self) -> None:
        """Put the flyer where the user last left it, kept as a share of the screen."""
        g, flyer = self.qt.primaryScreen().availableGeometry(), self.pill.flyer
        if spot := self.cfg["perch"]:
            x, y = (max(0.02, min(0.98, float(v))) for v in spot)
            flyer.perch.setX(g.left() + x * g.width())
            flyer.perch.setY(g.top() + y * g.height())
            self.pill._place()
        save = QTimer(self.qt, singleShot=True, interval=800, timeout=lambda: save_config(self.cfg))

        def moved():
            self.cfg["perch"] = [round((flyer.perch.x() - g.left()) / g.width(), 4),
                                 round((flyer.perch.y() - g.top()) / g.height(), 4)]
            save.start()
        flyer.moved.connect(moved)

    def _set_hands_free(self, on: bool) -> None:
        self.cfg["hands_free"] = self.pill.hands_free = on
        if self.ears:
            self.ears.hands_free = on or self.pilot.live
        self.act_free.setChecked(on)
        self.pill.set("done", "Hands-free on. Start with “Wingsuit”." if on else "Hands-free off", 2)
        save_config(self.cfg)

    def _set_speak(self, on: bool) -> None:
        self.cfg["speak"] = on
        if self.voice:
            self.voice.enabled = on
            self.voice.hush()
        save_config(self.cfg)

    def _set_key(self) -> None:
        key, ok = QInputDialog.getText(
            None, "Wingsuit", "Claude API key, from platform.claude.com. Kept in Windows Credential Manager.\n"
            "Leave empty to remove the saved key.", QLineEdit.Password, flags=Qt.WindowStaysOnTopHint)
        if not ok:
            return
        save_key(key.strip())

        def connect():
            self.bus.ui.emit("thinking", "Connecting to Claude", 0.0, None)
            self.pilot.brain.start()
            bad = self.pilot.brain.problem
            self.bus.ui.emit("error" if bad else "done", _explain(bad) if bad else "Claude is connected", 6.0, None)
        threading.Thread(target=connect, daemon=True).start()

    def _list_crafts(self) -> None:
        """Offer only the Craft apps this PC has."""
        for exe, act in self.act_crafts.items():
            app = crafts.APPS[exe]
            act.setVisible(app.present())
            act.setText(f"Disconnect {app.NAME}" if app.connected() else f"Connect {app.NAME}…")

    def _connect_craft(self, exe: str) -> None:
        app = crafts.APPS[exe]
        on = not app.connected()
        if on:
            box = QMessageBox(QMessageBox.Question, "Wingsuit", app.INVITE, QMessageBox.Yes | QMessageBox.No,
                              flags=Qt.WindowStaysOnTopHint)
            box.setInformativeText(
                f"This changes one setting in {app.NAME} (connectAgents) and keeps a backup of its settings file.\n\n"
                f"While {app.NAME} is open, programs running under your Windows account will then be able to control it. "
                "You can undo this from the same menu.")
            if box.exec() != QMessageBox.Yes:
                return
        try:
            self.pill.set("done", app.connect(on), 6)
        except CraftError as e:
            self.pill.set("error", str(e), 7)

    def _type_command(self) -> None:
        target = next((w["hwnd"] for w in control.windows() if not w["min"]), 0)
        text, ok = QInputDialog.getText(None, "Wingsuit", "What should I do?", flags=Qt.WindowStaysOnTopHint)
        if target:
            control.focus(target)
        if ok and text.strip():
            self.pilot.peek()
            self.pilot.hear(text)

    # ------------------------------------------------------------- talking

    def _set_live(self, on: bool) -> None:
        """Live mode: the microphone stays open and every sentence counts. Safe from any thread."""
        self.pilot.live = self.pill.live = on
        self.last_word = time.monotonic()
        self.ears.hands_free = on or self.cfg["hands_free"]
        self.bus.ui.emit("done", "Live. Just talk. Tap right Ctrl twice to end." if on else "Live ended", 3.0, None)

    def _hotkey(self) -> None:
        """Polls one key, so nothing sits in the path of the user's own typing."""
        was, pressed, tapped = False, 0.0, 0.0
        while True:
            down, now = control.key_down(TALK_KEY), time.monotonic()
            if self.pilot.live and now - self.last_word > LIVE_SILENCE and not self.pilot.busy.is_set():
                self._set_live(False)
            if down and not was and now - tapped < 0.35:
                tapped = 0.0
                self._set_live(not self.pilot.live)
            elif down and not was:
                pressed = now
                self._hush()
                self.ears.begin()
                self.talking = True
                self.pilot.peek()
                self.bus.ui.emit("listening", "", 0.0, None)
            elif was and not down and self.talking:
                self.talking = False
                if now - pressed < 0.25:  # too short for a word: maybe the first of two taps
                    tapped = now
                    self.ears.cancel()
                    self.bus.ui.emit("idle", "", 0.0, None)
                else:
                    self.ears.end()
            elif down and self.talking and self._combo():
                self.talking = False  # right Ctrl used as a normal shortcut
                self.ears.cancel()
                self.bus.ui.emit("idle", "", 0.0, None)
            was = down
            time.sleep(0.008)

    @staticmethod
    def _combo() -> bool:
        return any(control.key_down(v) for v in (*range(0x30, 0x5B), *range(0x70, 0x7C), 0x09, 0x0D, 0x20, 0x25, 0x26, 0x27, 0x28, 0x2E))

    def _partial(self, text: str) -> None:
        if self.talking:
            self.bus.ui.emit("listening", text, 0.0, None)
            self.pilot.hear_part(text)
        elif self.pilot.live:
            self.last_word = time.monotonic()
            if self.pill.state not in ("listening", "confirm"):
                self.pilot.peek()
            if self.pill.state != "confirm":
                self.bus.ui.emit("listening", text, 0.0, None)
                self.pilot.hear_part(text)
        elif self.ears.hands_free and not self.pilot.occupied:
            from .core import WAKE
            if m := WAKE.match(text):
                if self.pill.state != "listening":
                    self.pilot.peek()
                self.bus.ui.emit("listening", text[m.end():], 0.0, None)
                self.pilot.hear_part(text[m.end():])

    def _final(self, text: str, info: dict) -> None:
        # In hands-free mode a sentence counts only after the wake word. Push-to-talk needs none.
        self.pilot.hear(text, info, need_wake=not info.get("held", True) and not self.pilot.live)

    def quit(self) -> None:
        self.pilot.stop()
        self.tray.hide()
        self.qt.quit()


def main() -> int:
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\WingsuitVoiceControl")
    if ctypes.windll.kernel32.GetLastError() == 183:
        ctypes.windll.user32.MessageBoxW(0, "Wingsuit is already running. Look for it next to the clock.", "Wingsuit", 0x40)
        return 1
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = App()
    code = app.qt.exec()
    sys.stdout and sys.stdout.flush()
    os._exit(code)  # audio and speech threads can keep a normal exit waiting forever


if __name__ == "__main__":
    raise SystemExit(main())
