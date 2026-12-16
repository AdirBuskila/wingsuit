"""One real request to Claude in each ArtCraft app, on files made here. Costs a few cents.

  python bench/crafts_claude.py FOLDER [pdfcraft|filmcraft|gridcraft ...]      a new, empty folder

Opens the installed apps and closes them again. Uses no microphone. Take the desktop first (see .claude/CRAFT_APPS.md)."""
import base64
import ctypes
import os
import sys
import threading
import time
from pathlib import Path

HOME, ONLY = Path(sys.argv[1]).resolve(), sys.argv[2:]
HOME.mkdir(parents=True, exist_ok=True)
os.environ["WINGSUIT_HOME"] = str(HOME / "home")
sys.argv = sys.argv[:2]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")

from pdfcraft_live import PAGES, make  # noqa: E402
from wingsuit import control, crafts  # noqa: E402
from wingsuit.core import Pilot, load_config  # noqa: E402
from wingsuit.crafts import channel  # noqa: E402

asked = []


def ui(state, text="", *a, **k):
    if state == "confirm":
        asked.append(text)
        threading.Timer(0.2, lambda: pilot.answer(False)).start()


def sheet():
    path = HOME / "sales.csv"
    path.write_text("Item,Month,Price,Units\nLamp,May,100,3\nChair,May,250,1\nDesk,June,900,2\nRug,June,40,10\n")
    return path


CASES = {
    "gridcraft": (sheet, "Add a column with the revenue of every row, highlight the rows above 500, and tell me which item earned the most."),
    "pdfcraft": (lambda: make(HOME / "report.pdf", PAGES), "Highlight the total, stamp it as a draft, and tell me in one sentence what this document says."),
    "filmcraft": (lambda: "--demo", "Cut this down to the first six seconds and put a title on it that says Slow Mornings."),
}
pilot = Pilot({**load_config(), "keep_log": False}, ui, lambda s: None)
real, total = pilot.hands.run, 0.0


def spy(steps, *a):
    got = real(steps, *a)
    print("     ", [(s.get("command"), s.get("params")) for s in steps], "->", got.done, got.error or "", flush=True)
    return got


pilot.hands.run = spy
time.sleep(4)
print("connected:", pilot.brain.problem or "yes")
for exe, (file, words) in CASES.items():
    if ONLY and exe not in ONLY:
        continue
    app = pilot.hands.crafts[exe]
    print("==", exe, "|", words, flush=True)
    if channel.window_pid(exe):
        print("already open, and may be somebody's: skipped")
        continue
    app.connect(True)
    app.start(str(file()))
    pid = None
    try:
        end = time.monotonic() + 30
        while not app.ready() and time.monotonic() < end:
            time.sleep(0.2)
        pid = channel.window_pid(exe)
        time.sleep(3)
        print(app.describe(), flush=True)
        window = next(w["hwnd"] for w in control.windows() if w["exe"] == exe)
        control.focus(window)
        time.sleep(0.5)
        pilot.last = {}
        pilot.peek()
        pilot.hear(words)
        end = time.monotonic() + 90
        while not pilot.last.get("finished") and time.monotonic() < end:
            time.sleep(0.05)
        l = pilot.last
        total += l.get("cost") or 0
        print(f"=> {l.get('ms')} ms, {l.get('calls')} calls, ${l.get('cost') or 0:.4f} | {l.get('reply')} {l.get('error') or ''}")
        app.begin()
        print(app.describe(), flush=True)
        (HOME / f"{exe}.jpg").write_bytes(base64.b64decode(app.preview()))
    except Exception as e:  # noqa: BLE001 - the other apps still get their turn
        print("FAILED", repr(e))
    finally:
        if pid:
            h = ctypes.windll.kernel32.OpenProcess(1, False, pid)  # ours, started above; nothing in it is anybody's
            ctypes.windll.kernel32.TerminateProcess(h, 0)
            ctypes.windll.kernel32.CloseHandle(h)
            time.sleep(1.5)
print(f"${total:.4f}, asked: {asked}")
os._exit(0)
