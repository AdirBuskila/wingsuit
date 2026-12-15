"""Records the README demo from the real app, at real speed.

The spoken commands are synthesized so anyone can reproduce it; recognition, the overlay and
every action are the real thing. A plain backdrop covers the desktop, and recording stops if
any window other than Notepad, Calculator or the backdrop comes to the front.
Usage: python -m tools.demo OUTPUT_FOLDER [VOICE_FOLDER_NAME]
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

os.environ["WINGSUIT_SHOW_IN_CAPTURE"] = "1"

import mss
import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from bench.hearing import resample
from wingsuit import app as appmod
from wingsuit import control, core
from wingsuit.audio import BLOCK, RATE, Ears

SCRIPT = [("Open Notepad.", 1.2), ("Type this is my voice typing.", 1.3), ("Select all.", 0.5), ("Copy.", 0.5),
          ("Open calculator.", 1.6), ("Click seven.", 0.5), ("Press plus.", 0.4), ("Click eight.", 0.5),
          ("Press enter.", 1.4), ("Close this window.", 0.8), ("What time is it?", 1.8)]
ALLOWED = ("notepad", "applicationframehost", "calculator", "calculatorapp", "python", "pythonw")
FPS = 15


class Backdrop(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint)
        self.setWindowTitle("Backdrop")
        self.showFullScreen()

    def paintEvent(self, _):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        for at, c in ((0, "#0F2747"), (.62, "#2F6FA8"), (1, "#FFB35C")):
            g.setColorAt(at, QColor(c))
        p.fillRect(self.rect(), g)


class SilentEars(Ears):
    def start(self):  # no microphone: the script feeds the audio
        self.run_threads()


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    import wingsuit.audio
    wingsuit.audio.Ears = SilentEars
    core.save_config = appmod.save_config = lambda cfg: None
    a = appmod.App()
    a.cfg["keep_log"] = False
    if len(sys.argv) > 2:
        a.cfg["voice"] = sys.argv[2]
    a.cfg["hands_free"] = a.pill.hands_free = False
    back = Backdrop()
    frames, stop, state = [], threading.Event(), {"bad": ""}

    def record():
        with mss.MSS() as s:
            m = s.monitors[1]
            box = {"left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"] - 60}  # no taskbar
            t0 = time.perf_counter()
            while not stop.is_set():
                exe = control.exe_of(control.foreground())
                if exe and exe not in ALLOWED:
                    state["bad"] = exe
                    return
                im = s.grab(box)
                img = Image.frombytes("RGB", im.size, im.bgra, "raw", "BGRX").resize((960, round(480 * im.height / im.width) * 2), Image.BILINEAR)
                frames.append((time.perf_counter() - t0, img))
                time.sleep(max(0, len(frames) / FPS - (time.perf_counter() - t0)))

    def drive():
        try:
            end = time.monotonic() + 30
            while a.ears is None or a.voice is None:
                if time.monotonic() > end:
                    raise SystemExit("the app did not become ready")
                time.sleep(0.1)
            a.voice.enabled = False
            clips = []
            for text, pause in SCRIPT:
                s, r = a.voice.synth(text)
                quiet = np.zeros(RATE // 5, np.float32)
                clips.append((text, np.concatenate([quiet, resample(np.asarray(s), r), quiet]), pause))
            time.sleep(3.2)
            rec = threading.Thread(target=record)
            rec.start()
            time.sleep(0.8)
            for text, pcm, pause in clips:
                if state["bad"]:
                    break
                a.pilot.last = {}
                a.ears.begin()
                a.talking = True
                a.pilot.peek()
                a.bus.ui.emit("listening", "", 0.0, None)
                for i in range(0, len(pcm), BLOCK):
                    a.ears.feed(np.resize(pcm[i:i + BLOCK], BLOCK))
                    time.sleep(BLOCK / RATE)
                a.talking = False
                a.ears.end()
                end = time.monotonic() + 8
                while not a.pilot.last.get("finished") and time.monotonic() < end:
                    time.sleep(0.01)
                print(f'{text:24} heard {a.pilot.last.get("text")!r} {a.pilot.last.get("ms")} ms ok={a.pilot.last.get("ok")}', flush=True)
                time.sleep(pause)
            stop.set()
            rec.join()
            print("stopped early: " + state["bad"] if state["bad"] else f"{len(frames)} frames", flush=True)
            for i, (t, im) in enumerate(frames):
                im.save(out / f"f{i:04}.png")
            (out / "times.txt").write_text("".join(
                f"file 'f{i:04}.png'\nduration {(frames[i + 1][0] if i + 1 < len(frames) else t + 1.2) - t:.4f}\n"
                for i, (t, _) in enumerate(frames)))
        finally:
            sys.stdout.flush()
            os._exit(bool(state["bad"]))

    threading.Thread(target=drive, daemon=True).start()
    a.qt.exec()
    back.close()
    return bool(state["bad"])


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
