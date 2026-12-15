"""Plays on the real websites, in a separate Edge window. Uses the screen, the mouse and a little API credit.
Usage: python -m bench.real_games [sudoku] [snake]"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from wingsuit import capture, control, games
from wingsuit.core import Pilot, load_config

SITES = {"sudoku": ("https://sudoku.com/easy/", "Solve this Sudoku for me.", 60),
         "snake": ("https://www.google.com/fbx?fbx=snake_arcade", "Play this game for me.", 90)}
EDGE = next(p for p in (Path(os.environ[v]) / "Microsoft/Edge/Application/msedge.exe" for v in ("ProgramFiles(x86)", "ProgramFiles")) if p.exists())
pilot = Pilot({**load_config(), "keep_log": False}, lambda *a, **k: None, lambda s: None)
_run = pilot.hands.run


def spy(steps, snap=None, *a):
    t = time.perf_counter()
    res = _run(steps, snap, *a)
    print("   steps", steps, "->", res.error or res.done, f"{time.perf_counter() - t:.1f} s", flush=True)
    return res


pilot.hands.run = spy
pilot.hands.confirm = lambda what: print("   asked:", what) or False
prof = tempfile.mkdtemp(prefix="wsedge")
time.sleep(4)
for name in sys.argv[1:] or SITES:
    url, words, limit = SITES[name]
    subprocess.Popen([str(EDGE), f"--app={url}", f"--user-data-dir={prof}", "--no-first-run", "--force-renderer-accessibility", "--start-maximized"])
    time.sleep(8)
    hwnd = control.foreground()
    print("==", name, control.title_of(hwnd), control.exe_of(hwnd), flush=True)
    if control.exe_of(hwnd) != "msedge":
        print("SKIPPED: Edge is not in front")
        continue
    capture.shot(None)
    pilot.last = {}
    pilot.peek()
    pilot.hear(words)
    t = time.perf_counter()
    while not pilot.last.get("finished") and time.perf_counter() - t < limit:
        time.sleep(.05)
    if not pilot.last.get("finished"):
        pilot.stop()
    print({k: pilot.last.get(k) for k in ("ms", "calls", "cost", "ok", "reply", "error")}, flush=True)
    img = capture.grab()
    if name == "sudoku" and (b := games.find_board(img)):
        m = games.read_marks(img, b)
        print("empty", m.count("."), "wrong", m.count("!"))
    print("picture:", capture.shot(None))
    control.window_op("close", hwnd)
    time.sleep(1)
shutil.rmtree(prof, ignore_errors=True)
