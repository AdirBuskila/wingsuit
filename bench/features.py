"""Live check of the newer features on two staged pages, with synthesized speech and the real app.
Usage: python -m bench.features FOLDER_WITH_trail.html_AND_mail.html"""
import os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
import numpy as np
from bench.hearing import resample
from wingsuit import app as appmod, control, core
import wingsuit.audio
from wingsuit.audio import BLOCK, RATE, Ears
from wingsuit.screen import Eyes

stage = Path(sys.argv[1]).resolve()
EDGE = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())

class SilentEars(Ears):
    def start(self): self.run_threads()

def check(name, ok, extra=""): print("PASS" if ok else "FAIL", name, extra, flush=True)

def snap_sound():
    t = np.arange(int(RATE * .06)) / RATE
    return (.6 * np.exp(-t / .003) * np.sin(2 * np.pi * 2600 * t)).astype(np.float32)

def main():
    wingsuit.audio.Ears = SilentEars
    core.save_config = appmod.save_config = lambda c: None
    a = appmod.App(); a.cfg["keep_log"] = False; a.cfg["hands_free"] = False
    a.snaps.idle_ms = lambda: 10_000
    prof = tempfile.mkdtemp(prefix="wsedge")
    def feed(pcm):
        for i in range(0, len(pcm), BLOCK):
            b = pcm[i:i + BLOCK]; a.ears.feed(np.pad(b, (0, BLOCK - len(b)))); time.sleep(BLOCK / RATE)
    quiet = lambda s: feed(np.random.default_rng(1).standard_normal(int(RATE * s)).astype(np.float32) * .0008)
    def say(text, wait=8):
        s, r = a.voice.synth(text); a.pilot.last = {}
        feed(resample(np.asarray(s), r)); t = time.perf_counter(); quiet(.6)
        while wait and not a.pilot.last.get("finished") and time.perf_counter() - t < wait: quiet(.05)
        l = a.pilot.last; print(f"   said {text!r}: heard {l.get('text')!r} ok={l.get('ok')} {l.get('ms')} ms {l.get('error') or ''}", flush=True)
    def drive():
        pages = []
        try:
            while a.ears is None: time.sleep(.1)
            a.voice.enabled = False; a.voice.synth("warm up")
            for page in ("mail", "trail"):
                pages.append(subprocess.Popen([str(EDGE), f"--app={(stage / (page + '.html')).as_uri()}", f"--user-data-dir={prof}", "--no-first-run", "--force-renderer-accessibility", "--start-maximized"]))
                time.sleep(3)
            a._set_live(True); check("live mode on", a.pilot.live and a.ears.hands_free)
            say("Switch to trail guide."); check("trail page in front", "Trail" in control.title_of(control.foreground()))
            top = lambda: next((e.rect[1] for e in Eyes().snapshot(False).elements if "Start at the river" in e.name), None)
            y0 = top(); say("Keep scrolling.", 0); quiet(.8); check("keeps scrolling", a.pilot.hands.gliding); y1 = top(); check("page moved", y1 != y0, f"{y0} -> {y1}")
            say("Faster.", 0); check("faster", a.pilot.hands.pace > 1.5, f"pace {a.pilot.hands.pace}")
            say("Stop.", 0); quiet(.3); check("stop ends it", not a.pilot.hands.gliding)
            say("Take a screenshot."); check("screenshot ok", a.pilot.last.get("ok"))
            say("Make a three second screen recording."); check("recording ok", a.pilot.last.get("ok"), str(a.pilot.last.get("error")))
            say("Switch to mail."); say("Click reply."); say("Take a screenshot."); say("Paste."); time.sleep(.5)
            names = [e.name for e in Eyes().snapshot(False).elements]; check("picture attached", "Attached picture" in names)
            say("From now on, every time I snap my fingers, hit send.", 0); quiet(1.2)
            check("rule is confirmed first", a.pilot.asking.is_set()); say("Yes.", 0); quiet(.5); check("rule set", a.pilot.rule == "click send", a.pilot.rule)
            a.pilot.last = {}; quiet(.5); t = time.perf_counter(); feed(np.concatenate([snap_sound(), np.zeros(RATE // 4, np.float32)]))
            while control.title_of(control.foreground()).find("sent") < 0 and time.perf_counter() - t < 4: quiet(.03)
            check("snap sent the mail", "sent" in control.title_of(control.foreground()), f"{(time.perf_counter() - t) * 1000:.0f} ms after the snap")
            say("Make a packing list, boots, rain jacket and snacks."); time.sleep(.4); check("card shown", a.card.isVisible(), str(a.card.rows))
            say("Close the card."); time.sleep(.3); check("card closed", not a.card.isVisible())
            say("That's all.", 0); quiet(.4); check("live mode off", not a.pilot.live)
        finally:
            for w in control.windows():
                if w["title"].startswith(("Mail", "Trail Guide")) and w["exe"] == "msedge": control.window_op("close", w["hwnd"])
            time.sleep(1); shutil.rmtree(prof, ignore_errors=True); sys.stdout.flush(); os._exit(0)
    threading.Thread(target=drive, daemon=True).start(); a.qt.exec()

if __name__ == "__main__": main()
