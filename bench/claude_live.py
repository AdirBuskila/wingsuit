"""Real Claude on the staged pages: every step really happens on screen. Costs about a cent.
Usage: python -m bench.claude_live STAGE_FOLDER [case ...]"""
import base64, io, shutil, subprocess, sys, tempfile, threading, time
from bench.features import EDGE
from pathlib import Path
from wingsuit import brain as B, control
from wingsuit.core import Pilot, load_config
from wingsuit.screen import Eyes

stage, only = Path(sys.argv[1]).resolve(), sys.argv[2:]
cards, asked = [], []
def ui(state, text="", hold=0.0, at=None):
    if state == "card": cards.append((at, text))
    if state == "confirm":
        s = Eyes().snapshot(False); print("     ASKED", text, "| front", s.exe, s.title, "| focus", s.focused and (s.focused.kind, s.focused.name, s.focused.multiline)); asked.append(text); threading.Timer(.2, lambda: pilot.answer(False)).start()
_run = None
def spy(steps, snap=None, *a):
    res = _run(steps, snap, *a)
    if "-v" in sys.argv or res.error: print("     steps", steps, "->", res.error or "ok", flush=True)
    return res
pilot = Pilot({**load_config(), "keep_log": False}, ui, lambda s: None)
_run, pilot.hands.run = pilot.hands.run, spy
prof, total, results = tempfile.mkdtemp(prefix="wsedge"), [0.0], []
title = lambda: control.title_of(control.foreground())
front = lambda: Eyes().snapshot(False)
def show(page):
    subprocess.Popen([str(EDGE), f"--app={(stage / (page + '.html')).as_uri()}", f"--user-data-dir={prof}", "--no-first-run", "--force-renderer-accessibility", "--start-maximized"]); time.sleep(2.5)
def ask(text, steer=None, limit=45):
    pilot.last = {}; pilot.peek(); pilot.hear(text); t = time.perf_counter()
    for at, words in steer or []:
        time.sleep(max(0, at - (time.perf_counter() - t))); pilot.hear(words)
    while not pilot.last.get("finished") and time.perf_counter() - t < limit: time.sleep(.02)
    l = pilot.last; total[0] += l.get("cost") or 0
    print(f"   {text!r}: {l.get('path')} first {l.get('first_action_ms')} ms, total {l.get('ms')} ms, {l.get('calls')} calls, ${l.get('cost') or 0:.5f} | {l.get('reply')} {l.get('error') or ''} {"STOPPED" if l.get("stopped") else ""}", flush=True)
def check(name, ok, extra=""): results.append(ok); print("PASS" if ok else "FAIL", name, extra, flush=True)
def recipe():
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (1280, 720), "#8b6f55"); d = ImageDraw.Draw(im); d.rectangle((380, 40, 960, 700), fill="#f7f1df"); f = ImageFont.truetype("segoepr.ttf", 34)
    for i, s in enumerate(["Aunt Bea's Brownies", "2 eggs", "1 cup sugar", "3 tbsp cocoa", "3/4 cup flour", "1/2 tsp salt", "1 tsp vanilla", "Bake 25 min at 350 F"]): d.text((420, 60 + i * 74), s, fill="#23304a", font=f)
    b = io.BytesIO(); im.rotate(3).save(b, "JPEG"); return base64.b64encode(b.getvalue()).decode()

def mail():
    show("mail"); ask("What should I prioritize in my inbox? Show me a list."); check("answers in a card", bool(cards) and "Leah" in str(cards), str(cards[-1:]))
    ask("Reply to Leah and tell her I'm super down but five days is too ambitious, six or seven and I'm in. Don't send it yet.")
    v = next((e.value for e in front().elements if e.name == "Message"), ""); check("reply written, not sent", "six" in v.lower() and "sent" not in title(), v)
def combo():
    if not any(w["title"].startswith("Mail") for w in control.windows()): show("mail")
    show("trail"); ask("Can you take a screenshot of the elevation chart and then attach it in a reply to Leah's email? Let her know I'm super down to do the hike, but five days is way too ambitious. Six or seven and I'm a hundred percent down. Don't send it yet.")
    from wingsuit.capture import shot
    print("   saved", shot(None))
    check("chart attached", any(e.name == "Attached picture" for e in front().elements) and "Mail" in title())
def camera():
    real, B.capture.webcam = B.capture.webcam, recipe; cards.clear()
    ask("Can you read this recipe I'm holding and make it a list with all the ingredients?"); B.capture.webcam = real
    check("recipe became a card", bool(cards) and all(w in cards[-1][1].lower() for w in ("eggs", "cocoa", "flour", "vanilla")), str(cards[-1:]))
def game():
    show("game"); score = lambda: next((e.name for e in front().elements if e.name.startswith("Score")), "")
    ask("Play this game for me for about ten seconds.", steer=[(5, "Go faster, as fast as you possibly can.")]); check("played the game", int(score().split()[1].strip(",")) > 100, score())
def sudoku():
    show("sudoku"); ask("Solve this Sudoku for me.", limit=150); check("solved", title().startswith("Sudoku solved"), title())
def orb():
    show("orb"); text = lambda: (front().writing or (0, ""))[1]
    ask("Make the orb red and blue, and have it rotate across different axes."); check("code changed", "270 10% 85%" not in text() and "function tilt" in text(), text()[180:420].replace("\n", " "))
    ask("Now I need a two by two grid with four different colored orbs."); check("grid of four", "grid = 2" in text())

try:
    time.sleep(4); print("connected:", pilot.brain.problem or "yes")
    for case in (mail, combo, camera, game, orb, sudoku):
        if not only or case.__name__ in only:
            print("==", case.__name__)
            try: case()
            except Exception as e: check(case.__name__, False, f"{type(e).__name__}: {e}")
finally:
    for w in control.windows():
        if w["exe"] == "msedge" and w["title"].split(" - ")[0] in ("Mail", "Trail Guide", "2048", "Orb Studio") or w["exe"] == "msedge" and w["title"].startswith("Sudoku"): control.window_op("close", w["hwnd"])
    print(f"{sum(results)}/{len(results)} passed, ${total[0]:.4f}, asked: {asked}"); time.sleep(1); shutil.rmtree(prof, ignore_errors=True)
