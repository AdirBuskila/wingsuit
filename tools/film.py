"""Records takes of the real app for the launch film, with sound events on the same clock.

Recognition, the flyer, Claude and every action are real. The spoken lines come from WAV files.
Recording stops if a window other than the staged pages comes to the front, or the mouse is moved.
Usage: python -m tools.film STAGE_FOLDER VOICE_FOLDER OUTPUT_FOLDER [take ...]
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

os.environ["WINGSUIT_SHOW_IN_CAPTURE"] = "1"

import av
import mss
import numpy as np

import wingsuit.audio
from bench.hearing import resample
from wingsuit import app as appmod
from wingsuit import control, core
from wingsuit.audio import BLOCK, RATE, Ears
from wingsuit.screen import Eyes

stage, voices, out = (Path(p).resolve() for p in sys.argv[1:4])
only = sys.argv[4:]
EDGE = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe"
                        for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())
TITLES = ("Mail", "Trail Guide", "2048", "Orb Studio")
FPS = 30


class SilentEars(Ears):
    def start(self):  # no microphone: the script feeds the audio
        self.run_threads()


def load(name: str) -> np.ndarray:
    with wave.open(str(voices / f"{name}.wav")) as w:
        pcm = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        return resample(pcm.reshape(-1, w.getnchannels())[:, 0], w.getframerate())


def snap_sound() -> np.ndarray:
    t = np.arange(int(RATE * .06)) / RATE
    return (.6 * np.exp(-t / .003) * np.sin(2 * np.pi * 2600 * t)).astype(np.float32)


class Film:
    def __init__(self) -> None:
        wingsuit.audio.Ears = SilentEars
        core.save_config = appmod.save_config = lambda c: None
        self.a = a = appmod.App()
        a.cfg.update(keep_log=False, hands_free=False)
        a.snaps.idle_ms = lambda: 10_000
        self.profile = tempfile.mkdtemp(prefix="wsedge")
        self.bad, self.rolling = "", False
        run = a.pilot.hands.run

        def logged(steps, snap=None):
            res = run(steps, snap)
            print("     ", steps if res.error else [s.get("do") for s in steps], "->", res.error or "ok", flush=True)
            return res
        a.pilot.hands.run = logged
        g = a.qt.primaryScreen().availableGeometry()
        a.pill.flyer.perch.setX(g.center().x()); a.pill.flyer.perch.setY(g.top() + 58)
        a.pill._place()
        self.noise = np.random.default_rng(1)

    # ------------------------------------------------------------ camera

    def camera(self, name: str) -> None:
        with mss.MSS() as s, av.open(str(out / f"{name}.mp4"), "w") as f:
            m = s.monitors[1]
            box = {"left": m["left"], "top": m["top"], "width": m["width"], "height": (m["height"] - 48) // 2 * 2}
            v = f.add_stream("libx264", rate=FPS, options={"preset": "ultrafast", "crf": "14"})
            c = v.codec_context
            c.width, c.height, c.pix_fmt = box["width"], box["height"], "yuv420p"
            n, self.t0 = 0, time.perf_counter()
            while self.rolling:
                front = control.title_of(control.foreground())
                if front and not front.startswith(TITLES) and control.exe_of(control.foreground()) not in ("python", "pythonw"):
                    self.bad = f"another window came to the front: {control.exe_of(control.foreground())}"
                frame = av.VideoFrame.from_ndarray(np.asarray(s.grab(box)), format="bgra")
                frame.pts = n
                f.mux(v.encode(frame))
                n = max(n + 1, round((time.perf_counter() - self.t0) * FPS))
                time.sleep(max(0.0, n / FPS - (time.perf_counter() - self.t0)))
            f.mux(v.encode(None))

    def take(self, name: str, scene) -> None:
        if only and name not in only:
            return
        for attempt in range(4):
            self.wait_still()
            self.events, self.bad, self.rolling = [], "", True
            scene_ok = False
            self.close()
            b = self.a.pilot.brain
            b._messages, b._results, b._recap, b._context = [], {}, [], 0  # every attempt starts fresh
            getattr(self, f"set_{name}")()
            cam = threading.Thread(target=self.camera, args=(name,))
            cam.start()
            time.sleep(.6)
            try:
                scene()
                scene_ok = True
            except Exception as e:
                self.bad = self.bad or f"{type(e).__name__}: {e}"
            self.rolling = False
            cam.join()
            if scene_ok and not self.bad:
                (out / f"{name}.json").write_text(json.dumps(self.events, indent=1), "utf-8")
                print(f"TAKE {name} ok on attempt {attempt + 1}", flush=True)
                return
            print(f"TAKE {name} attempt {attempt + 1} spoiled: {self.bad}", flush=True)
        print(f"TAKE {name} FAILED", flush=True)

    # ------------------------------------------------------------- stage

    def show(self, page: str) -> None:
        subprocess.Popen([str(EDGE), f"--app={(stage / (page + '.html')).as_uri()}", f"--user-data-dir={self.profile}",
                          "--no-first-run", "--force-renderer-accessibility", "--start-maximized"])
        time.sleep(2.6)

    def close(self) -> None:
        for w in control.windows():
            if w["exe"] == "msedge" and w["title"].split(" - ")[0] in TITLES:
                control.window_op("close", w["hwnd"])
        time.sleep(.6)

    def wait_still(self) -> None:
        last, since = None, time.time()
        while time.time() - since < 5:
            now = control.cursor()
            if now != last:
                last, since = now, time.time()
            time.sleep(.05)
        ctypes.windll.user32.SetCursorPos(1915, 560)  # out of the picture's way

    # ------------------------------------------------------------- sound

    def feed(self, pcm: np.ndarray) -> None:
        start = time.perf_counter()
        for k, i in enumerate(range(0, len(pcm), BLOCK)):
            b = pcm[i:i + BLOCK]
            self.a.ears.feed(np.pad(b, (0, BLOCK - len(b))))
            time.sleep(max(0.0, start + (k + 1) * BLOCK / RATE - time.perf_counter()))

    def quiet(self, seconds: float) -> None:
        self.feed(self.noise.standard_normal(int(RATE * seconds)).astype(np.float32) * .0008)

    def mark(self, kind: str, what: str) -> None:
        self.events.append({"t": round(time.perf_counter() - self.t0, 3), "kind": kind, "what": what})

    def say(self, name: str, wait: float = 40, path: str = "", need_ok: bool = True) -> dict:
        self.a.pilot.last = {}
        self.mark("voice", name)
        self.feed(load(name))
        self.mark("said", name)
        self.quiet(.5)
        end = time.perf_counter() + wait
        while wait and not self.a.pilot.last.get("finished") and time.perf_counter() < end and not self.bad:
            self.quiet(.05)
        last = dict(self.a.pilot.last)
        if wait:
            self.mark("done", f"{last.get('path')} {last.get('ms')} ms")
            print(f"   {name}: {last.get('text')!r} {last.get('path')} {last.get('ms')} ms ok={last.get('ok')} | {last.get('reply')}", flush=True)
            if need_ok and not last.get("ok"):
                raise RuntimeError(f"{name} did not work: {last.get('error') or last.get('reply')}")
        return last

    # ------------------------------------------------------------ scenes

    def set_mail(self): self.show("trail"); self.show("mail")
    def set_orb(self): self.show("orb")
    def set_game(self): self.show("game")

    def mail(self) -> None:
        a = self.a
        self.say("01inbox"); self.quiet(3.2)
        self.say("01close"); self.quiet(.6)
        self.say("02trail"); self.quiet(.5)
        self.say("03scroll", 0); self.quiet(1.8)
        self.say("04stop", 0); self.quiet(.7)
        self.say("05chart")
        names = [e.name for e in Eyes().snapshot(False).elements]
        if "Attached picture" not in names:
            raise RuntimeError("the chart is not in the reply")
        self.quiet(2.6)
        self.say("06snap", 0)
        end = time.perf_counter() + 4
        while not a.pilot.asking.is_set() and time.perf_counter() < end:
            self.quiet(.05)
        self.quiet(1.0)
        self.say("07yes", 0); self.quiet(2.2)
        if a.pilot.rule != "click send":
            raise RuntimeError("the snap rule was not set")
        self.mark("snap", "")
        self.feed(np.concatenate([snap_sound(), np.zeros(RATE // 5, np.float32)]))
        end = time.perf_counter() + 4
        while "sent" not in control.title_of(control.foreground()) and time.perf_counter() < end:
            self.quiet(.03)
        self.mark("sent", "")
        if "sent" not in control.title_of(control.foreground()):
            raise RuntimeError("the snap did not send it")
        self.quiet(2.2)

    def orb(self) -> None:
        self.quiet(.8)
        self.say("08orb"); self.quiet(2.6)
        self.say("09grid"); self.quiet(4)

    def game(self) -> None:
        self.quiet(.5)
        self.say("10game", 0)
        self.quiet(4.2)
        self.say("11faster")
        self.quiet(1.6)

    def run(self) -> None:
        a = self.a
        try:
            while a.ears is None or a.voice is None:
                time.sleep(.1)
            a.voice.enabled = False
            time.sleep(5)  # Claude connects and the flyer settles
            for name in ("mail", "orb", "game"):
                a._set_live(True)
                a.pilot.rule = ""
                a.bus.ui.emit("idle", "", 0.0, None)
                if a.card.isVisible():
                    a.bus.ui.emit("card", "", 0.0, "")
                self.take(name, getattr(self, name))
            self.close()
            print(f"Claude this month: ${a.pilot.spent():.4f}", flush=True)
        finally:
            time.sleep(1)
            shutil.rmtree(self.profile, ignore_errors=True)
            sys.stdout.flush()
            os._exit(0)


if __name__ == "__main__":
    out.mkdir(parents=True, exist_ok=True)
    film = Film()
    threading.Thread(target=film.run, daemon=True).start()
    film.a.qt.exec()
