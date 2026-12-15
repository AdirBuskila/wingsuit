"""Desktop app: hotkey, microphone, overlay and tray around the Pilot."""
from __future__ import annotations

import ctypes
import os
import signal
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMenu, QSystemTrayIcon

from . import control
from .brain import save_key
from .core import MODELS, Pilot, _explain, load_config, save_config
from .overlay import Glow, Pill

TALK_KEY = 0xA3  # right Ctrl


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
        self.pill, self.glow = Pill(), Glow()
        self.pill.hands_free = self.cfg["hands_free"]
        self.ears = self.voice = None
        self.talking = False
        self.bus.ui.connect(self._ui)
        self.bus.level.connect(self.pill.set_level)
        self.pilot = Pilot(self.cfg, lambda s, t="", hold=0.0, at=None: self.bus.ui.emit(s, t, float(hold), at),
                           self._speak, self._hush)
        self.pill.answered.connect(self.pilot.answer)
        self.pill.clicked.connect(lambda: self._set_hands_free(not self.cfg["hands_free"]))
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
            ears.start()
            self.ears = ears
        except Exception as e:
            print(f"audio: {type(e).__name__}: {e}", flush=True)
            self.bus.ui.emit("error", f"Can't use the microphone: {e}", 10.0, None)
            return
        threading.Thread(target=self._hotkey, name="hotkey", daemon=True).start()
        self.bus.ui.emit("done", "Ready. Hold right Ctrl and talk.", 3.0, None)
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
        act_quit = QAction("Quit Wingsuit", self.menu)
        act_quit.triggered.connect(self.quit)
        self.menu.addActions([act_type, self.act_free, act_speak, act_key])
        self.menu.addSeparator()
        self.menu.addAction(act_quit)
        self.tray = QSystemTrayIcon(_icon())
        self.tray.setToolTip("Wingsuit: hold right Ctrl to talk")
        self.tray.setContextMenu(self.menu)
        self.tray.show()

    # ------------------------------------------------------------- display

    def _ui(self, state: str, text: str, hold: float, at) -> None:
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

    def _set_hands_free(self, on: bool) -> None:
        self.cfg["hands_free"] = self.pill.hands_free = on
        if self.ears:
            self.ears.hands_free = on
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

    def _type_command(self) -> None:
        target = next((w["hwnd"] for w in control.windows() if not w["min"]), 0)
        text, ok = QInputDialog.getText(None, "Wingsuit", "What should I do?", flags=Qt.WindowStaysOnTopHint)
        if target:
            control.focus(target)
        if ok and text.strip():
            self.pilot.peek()
            self.pilot.hear(text)

    # ------------------------------------------------------------- talking

    def _hotkey(self) -> None:
        """Polls one key, so nothing sits in the path of the user's own typing."""
        was = False
        while True:
            down = control.key_down(TALK_KEY)
            if down and not was:
                self._hush()
                self.ears.begin()
                self.talking = True
                self.pilot.peek()
                self.bus.ui.emit("listening", "", 0.0, None)
            elif was and not down and self.talking:
                self.talking = False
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
        elif self.ears.hands_free and not self.pilot.busy.is_set():
            from .core import WAKE
            if m := WAKE.match(text):
                if self.pill.state != "listening":
                    self.pilot.peek()
                self.bus.ui.emit("listening", text[m.end():], 0.0, None)

    def _final(self, text: str, info: dict) -> None:
        # In hands-free mode a sentence counts only after the wake word. Push-to-talk needs none.
        self.pilot.hear(text, info, need_wake=not info.get("held", True))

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
