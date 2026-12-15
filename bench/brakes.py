"""Checks takeover, Esc Esc, confirmations and Claude's tools on a scratch Notepad window. No model needed."""
import asyncio, ctypes, threading, time
from wingsuit import control
from wingsuit.actions import Result, Stopped
from wingsuit.brain import Reply
from wingsuit.core import Pilot, load_config
from wingsuit.screen import Eyes, screenshot

say_yes, asked, states = [False], [], []
def ui(state, text="", hold=0.0, at=None):
    states.append((state, text))
    if state == "confirm": asked.append(text); threading.Timer(0.1, lambda: pilot.answer(say_yes[0])).start()
pilot = Pilot({**load_config(), "keep_log": False}, ui, lambda s: None); time.sleep(3)
eyes, b = Eyes(), pilot.brain
def check(name, ok, extra=""): print("PASS" if ok else "FAIL", name, extra, flush=True)
def note(): return next((e.value for e in eyes.snapshot(False).elements if e.kind in ("edit", "document")), None)

s = eyes.snapshot(); print("front:", s.exe, len(s.elements), "controls", s.took_ms, "ms", len(s.render()), "chars")
pilot.hands.run([{"do": "open", "app": "notepad"}]); check("notepad in front", eyes.snapshot(False).exe == "notepad")

def act(args):
    """Call the tool exactly as a reply from Claude does. Returns (content, finished, failed, reply)."""
    b._snap, rep = eyes.snapshot(), Reply()
    return *b._call(b._tool("act", args, rep)), rep
pilot.hands.abort.clear()
t = time.perf_counter(); out, done, failed, rep = act({"steps": [{"do": "type", "text": "line one\nline two"}], "finish": True, "say": "Written."})
check("finish releases at once", done and rep.text == "Written." and "line two" in note(), f"{(time.perf_counter()-t)*1000:.0f} ms")
out, done, failed, rep = act({"steps": [{"do": "click", "id": 999}], "finish": True, "say": "x"})
check("failed step ignores finish", not done and failed and "<screen>" in out)
out, *_ = act({"steps": [{"do": "powershell", "text": "Get-Date"}]})
check("powershell refused on no", "said no" in out and asked[-1].endswith("Get-Date"))
say_yes[0] = True; out, *_ = act({"steps": [{"do": "powershell", "text": "'it ' + 'ran'"}]})
check("powershell runs on yes", "it ran" in out); say_yes[0] = False
out, *_ = act({"steps": [{"do": "url", "url": "file:///C:/Windows"}]}); check("file address refused", "only http" in out)
img = b._call(b._look({})); check("look returns an image", len(img[0]["source"]["data"]) > 5000, f"{len(img[0]['source']['data'])//1024} KB")
b._view = (100, 50, 1.5); check("image pixels map to screen", b._to_screen({"do": "click", "img_x": 10, "img_y": 20}) == {"do": "click", "x": 115, "y": 80})

def during(action, steps):
    pilot.hands.abort.clear(); pilot.busy.set(); t = [0.0]
    def later(): time.sleep(0.5); t[0] = time.perf_counter(); action()
    threading.Thread(target=later).start()
    try: pilot.hands.run(steps); return None
    except Stopped: return (time.perf_counter() - t[0]) * 1000
    finally: pilot.busy.clear()
def shove():
    x, y = control.cursor(); ctypes.windll.user32.SetCursorPos(x + (200 if x < 900 else -200), y)
ms = during(shove, [{"do": "wait", "seconds": 3}]); check("moving the mouse stops it", ms is not None, f"{ms} ms")
ms = during(shove, [{"do": "type", "text": "abcdefghij " * 2000}]); n = len(note() or ""); check("mouse stops long typing", ms is not None, f"{ms} ms")
def esc2():
    for _ in range(2):
        ctypes.windll.user32.keybd_event(0x1B, 1, 0, 0); time.sleep(0.05); ctypes.windll.user32.keybd_event(0x1B, 1, 2, 0); time.sleep(0.1)
ms = during(esc2, [{"do": "wait", "seconds": 3}]); check("Esc Esc stops it", ms is not None, f"{ms} ms after first press")
pilot.hands.abort.clear()
pilot.hands.run([{"do": "key", "keys": "ctrl+a"}, {"do": "key", "keys": "delete"}, {"do": "window", "op": "close"}])
time.sleep(0.4); print("front at end:", eyes.snapshot(False).exe)
