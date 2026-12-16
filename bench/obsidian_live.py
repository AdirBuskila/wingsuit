"""Real Obsidian with its own profile and a copy of the test vault. Your own vaults are never touched.
Usage: python -m bench.obsidian_live [claude | voice | more]
claude sends a dozen requests to Claude, for about a cent. voice speaks a few and runs the whole app."""
import ctypes as C, json, os, re, shutil, subprocess, sys, tempfile, threading, time
from ctypes import wintypes as W
from pathlib import Path
from wingsuit import control, obsidian
from wingsuit.actions import Hands
from wingsuit.screen import Element, Snapshot

sys.stdout.reconfigure(encoding="utf-8")
def turn(*words):
    """Several sessions may share this desktop: .claude/desktop.py in the main checkout says whose turn it is. Without it, go ahead."""
    git = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, cwd=Path(__file__).parent).stdout.strip()
    script = Path(git).parent / ".claude" / "desktop.py"
    return not git or not script.exists() or subprocess.run([sys.executable, str(script), *words]).returncode == 0

if not turn("take", "obsidian", "bench/obsidian_live.py", "5"): sys.exit(1)
REAL, HOME = obsidian.REGISTRY, Path(tempfile.mkdtemp(prefix="wsnotes"))
VAULT, PROFILE = HOME / "wingsuit-test", HOME / "profile"
shutil.copytree(Path(__file__).parent.parent / "tests" / "data" / "vault", VAULT); PROFILE.mkdir()
(VAULT / ".obsidian/community-plugins.json").write_text("[]")
for f in REAL.parent.glob("obsidian-*.asar"): shutil.copy(f, PROFILE)  # the version in use, not the installer's
(PROFILE / "obsidian.json").write_text(json.dumps({"cli": True, "vaults": {"a" * 16: {"path": str(VAULT), "ts": 1, "open": True}}}))
obsidian.REGISTRY = PROFILE / "obsidian.json"
APP = obsidian.Cli().program().with_suffix(".exe")
k = C.WinDLL("kernel32", use_last_error=True); k.CreateNamedPipeW.restype = W.HANDLE
k.ConnectNamedPipe.argtypes = [W.HANDLE, C.c_void_p]; k.CloseHandle.argtypes = [W.HANDLE]
k.ReadFile.argtypes = [W.HANDLE, C.c_void_p, W.DWORD, C.POINTER(W.DWORD), C.c_void_p]

class StageCli(obsidian.Cli):
    """Does what Obsidian.com does, but for the test profile, which Obsidian.com can't be pointed at."""
    count, ms = 0, []
    def send(self, args, timeout):
        StageCli.count += 1; name, out, t = f"wsnotes-{os.getpid()}-{StageCli.count}", [], time.perf_counter()
        pipe = k.CreateNamedPipeW("\\\\.\\pipe\\" + name, 3, 0, 1, 65536, 65536, 0, None)
        def read():
            k.ConnectNamedPipe(pipe, None); buf, n = C.create_string_buffer(65536), W.DWORD()
            while k.ReadFile(pipe, buf, 65536, C.byref(n), None) and n.value: out.append(buf.raw[:n.value])
        th = threading.Thread(target=read, daemon=True); th.start()
        subprocess.Popen([str(APP), f"--user-data-dir={PROFILE}", "session=" + name, *args], stdout=-3, stderr=-3, cwd=HOME)
        th.join(timeout); StageCli.ms.append(round((time.perf_counter() - t) * 1000))
        if StageCli.ms[-1] > 1500: print("SLOW", StageCli.ms[-1], [a[:60] for a in args], flush=True)
        if th.is_alive(): raise obsidian.NoteError("Obsidian did not answer. A dialog may be open there")
        k.CloseHandle(pipe); return b"".join(out).decode("utf-8", "replace").strip()

cli, results = StageCli(), []
obsidian.Notes._link = staticmethod(lambda action, **p: cli.send([f"obsidian://{action}?" + "&".join(f"{a}={obsidian.quote(b, safe='')}" for a, b in p.items())], 8))
control.pointer.user_moved = lambda *a: False
def check(name, ok, extra=""): results.append(bool(ok)); print("PASS" if ok else "FAIL", name, extra, flush=True)
notes = obsidian.Notes(cli=cli); yes = [True]; asked = []
hands = Hands(None, type("E", (), {"snapshot": lambda s, *a: Snapshot()})(), lambda why: asked.append(why) or yes[0], lambda *a: None); hands.notes = notes
def do(**step):
    t = time.perf_counter(); r = hands.run([{"do": "note", **step}], Snapshot()); return r, round((time.perf_counter() - t) * 1000)
def js(body, data=None): return cli.script("", body, data)
STATE = """const c=app.workspace.activeLeaf.view.containerEl;const n=(q)=>c.querySelectorAll(q).length;
return JSON.stringify({path:app.workspace.getActiveFile()?.path,hidden:document.hidden,nodes:app.workspace.activeLeaf.view.canvas?.nodes?.size,mermaid:n('.mermaid svg'),math:n('mjx-container'),bad:n('mjx-merror,.mermaid-error'),
table:n('table'),callout:n('.callout'),cards:n('.canvas-node'),titles:n('.inline-title')+n('.HyperMD-header-1'),raw:n('pre>code[class*=mermaid],.cm-line.HyperMD-codeblock')})"""

DEMO = r"""```mermaid
flowchart TD
  L[Light (sun)] --> C["Chlorophyll"]
  C --> W["Water splits"]
  W --> S["Sugar"]
```

$$6CO_2 + 6H_2O \xrightarrow{\text{light}} C_6H_{12}O_6 + 6O_2$$

> [!tip] In one line
> Light, water and carbon dioxide become sugar and oxygen.

| Goes in | Comes out |
| --- | --- |
| $CO_2$ | $O_2$ |"""

def stage():
    r, ms = do(op="create", title="Photosynthesis", text=DEMO); s = js(STATE)
    check("the demo note renders", r.ok and s["mermaid"] and s["math"] and s["table"] and s["callout"] and not s["bad"] and not s["raw"] and s["titles"] == 1, f"{ms} ms {s} {r.error}{r.output}")
    js("app.workspace.activeEditor.editor.setCursor(2);return '1'"); time.sleep(.5)
    check("source on screen is not taken for a drawing", notes.drawn(VAULT / "Wingsuit/Photosynthesis.md", .5) is None, str(js(STATE)))
    for kind, text in (("mermaid", "flowchart TD\n start --> end"), ("mermaid", "sequenceDiagram\n A->>B hi"), ("math", r"\frac{1}{"), ("math", r"\notacommand x")):
        r, ms = do(op="create", title="Broken", text=f"```mermaid\n{text}\n```" if kind == "mermaid" else f"$${text}$$")
        check(f"refused: {text[:24]!r}", not r.ok and not (VAULT / "Wingsuit/Broken.md").exists(), f"{ms} ms | {r.error[:150]}")
    r, ms = do(op="create", title="All kinds", text="\n\n".join(f"```mermaid\n{t}\n```" for t in (
        "sequenceDiagram\n A->>B: hi", 'xychart-beta\n title "Runs"\n x-axis ["Mon", "Tue"]\n y-axis "Min" 20 --> 40\n line [31, 29]', 'pie\n "a" : 3\n "b" : 4',
        "stateDiagram-v2\n [*] --> On", "erDiagram\n A ||--o{ B : has", "timeline\n 2020 : a")) + "\n\n" + r"$$\ce{H2O}$$ and $$\begin{bmatrix}1&2\\3&4\end{bmatrix}$$")
    check("other diagrams and chemistry pass", r.ok, f"{ms} ms {r.error}")
    r, ms = do(op="canvas", title="Ideas", cards=[{"id": "a", "text": "# Trip"}, {"id": "b", "text": "Food"}, {"id": "c", "text": "Hotel"}], links=[{"from": "a", "to": "b"}, {"from": "a", "to": "c", "label": "book"}])
    s = js(STATE); check("the canvas shows its cards", r.ok and s["cards"] == 3, f"{ms} ms {s}")
    names = ["Party", "Food", "Cake", "Pizza", "Games", "Music", "Guests", "Family", "Friends", "Budget", "Decor", "Balloons"]
    r, ms = do(op="canvas", title="Big", cards=[{"id": n, "text": f"# {n}\nSome words about it"} for n in names], links=[{"from": names[i // 3], "to": n} for i, n in enumerate(names) if i])
    s = js(STATE); z = js("const c=app.workspace.activeLeaf.view.canvas;return JSON.stringify({nodes:c.nodes.size,zoom:c.zoom,x:c.x,y:c.y})"); check("a big canvas shows its cards", r.ok and s["cards"] > 8, f"{ms} ms {s} {z} {r.output}")
    do(op="open", note="Runs"); js("app.workspace.activeEditor.editor.setValue('# Runs\\n\\n- Mon 31\\n- typed, not saved');return '1'".replace("\\\\", "\\"))
    r, ms = do(op="say", text="Wed 30"); time.sleep(3); text = (VAULT / "Runs.md").read_text("utf-8")
    check("adding keeps unsaved typing", r.ok and "typed, not saved" in text and "Wed 30" in text, f"{ms} ms {text!r}")
    r, _ = do(op="rename", note="Budget", title="Money"); time.sleep(1)
    check("rename asks first and fixes links", asked and "[[Money]]" in (VAULT / "Projects/Login flow.md").read_text("utf-8"), r.error)
    (VAULT / "Daily").mkdir(exist_ok=True); r, ms = do(op="task", text="Call Dana"); made = list((VAULT / "Daily").glob("*.md"))
    check("a task lands in today's note", r.ok and made and "- [ ] Call Dana" in made[0].read_text("utf-8"), f"{ms} ms {r.error}")
    r, _ = do(op="daily"); check("today's note opens", js(STATE)["path"].startswith("Daily/"), r.error)
    r, _ = do(op="search", text="photo"); check("search opens", "photo" in json.dumps(js("return JSON.stringify(app.workspace.getLeavesOfType('search')[0].getViewState())")), r.error)
    check("the user's math settings are untouched", js("return JSON.stringify(!window.__wingsuit.contentWindow||window.MathJax!==window.__wingsuit.contentWindow.MathJax)"))
    call, cli.call, script = cli.call, None, cli.script
    def off(*a, **kw): cli.off = True; raise obsidian.NoteError("off")
    cli.call = cli.script = off; r, _ = do(op="create", title="Offline", text="```mermaid\nflowchart TD\n A[One] --> B[Two]\n```"); cli.call, cli.script = call, script
    time.sleep(1); check("with the command line off, a link opens the note", js(STATE)["path"] == "Wingsuit/Offline.md", str(r.done))
    print("command line calls, ms:", sorted(StageCli.ms)[len(StageCli.ms) // 2], "median", max(StageCli.ms), "slowest")

LAPTOPS = [Element(i, "text", s, (0, 20 * i, 300, 20 * i + 18)) for i, s in enumerate([
    "Compare laptops", "Aero 14: $999, 14 inch, 16 GB memory, 1.2 kg, 12 h battery", "ThinkBook 15: $849, 15.6 inch, 16 GB memory, 1.7 kg, 9 h battery",
    "Nova Pro 16: $1,499, 16 inch, 32 GB memory, 2.1 kg, 14 h battery"])]
ASKS = [  # words, what must be in the note, what is open first
    ("make a note with a flowchart of how photosynthesis works and the main equation", r"```mermaid\s+(?:flowchart|graph)[\s\S]*\$\$", None),
    ("make a note comparing these three laptops as a table", r"\|[\s\S]*Aero[\s\S]*Nova", None),
    ("add a flowchart of the login flow", r"```mermaid\s+(?:flowchart|graph)", "Login flow"),
    ("write the quadratic formula", r"\\sqrt\{b\^2", "Login flow"),
    ("chart my last five run times", r"xychart-beta[\s\S]*31[\s\S]*29", "Runs"),
    ("make a note about how a bill becomes a law with a timeline", r"```mermaid\s+(?:timeline|flowchart|graph)", None),
    ("make a note explaining the chain rule with an example", r"\$.*\\frac|\$.*'", None),
    ("make a canvas of ideas for a birthday party", r'"nodes"', None),
    ("make a note with a sequence diagram of how a browser loads a website", r"```mermaid\s+sequenceDiagram", None),
    ("add a warning here that the gate code changes on Friday", r"> \[!(?:warning|caution|important|danger)\]", "Login flow"),
    ("make a note with a 3D model of a cube", r"", None),
    ("I have to remember to water the plants, put that on my tasks", r"- \[ \] .*[Ww]ater", "Login flow"),
    ("change tuesday to 28 minutes", r"Tue 28", "Runs"),
]
def claude():
    from wingsuit.brain import Brain
    from wingsuit.core import load_config
    cfg = load_config(); total = 0
    (VAULT / "Runs.md").write_text("# Runs\n\n- Mon 31\n- Tue 29\n- Wed 30\n- Thu 28\n- Fri 27\n", "utf-8")
    log, run = [], hands.run
    def spy(steps, snap=None): r = run(steps, snap); log.append((steps[0].get("op") or steps, r.ok, r.error)); return r
    hands.run = spy
    only = next((a[5:] for a in sys.argv if a.startswith("only=")), "")
    for words, want, first in [a for a in ASKS if only in a[0]]:
        brain = Brain(hands, cfg["model"], cfg["effort"]); brain.eyes = type("E", (), {"settled": lambda s, a: snap})(); brain.start()
        if first: do(op="open", note=first)
        snap = Snapshot(1, f"{first} - wingsuit-test - Obsidian", "obsidian") if first else Snapshot(1, "Compare laptops - Shop", "chrome", LAPTOPS)
        before = {p: p.stat().st_mtime_ns for p in notes.files(VAULT)}; log.clear(); r = brain.ask(words, snap); total += r.cost; time.sleep(.3)
        new = [p for p in notes.files(VAULT) if before.get(p) != p.stat().st_mtime_ns]; text = "\n".join(p.read_text("utf-8") for p in new); s = js(STATE)
        check(words, new and re.search(want, text) and not s["bad"] and not r.error, f"\n     {r.total_ms} ms, {r.calls} calls, ${r.cost:.4f} | {r.text} {r.error}\n     {log}\n     {[p.name for p in new]} {s}")
        if "-v" in sys.argv: print(text, "\n" + "-" * 60, flush=True)
    print(f"${total:.4f}")

def voice():
    """A synthetic voice, the speech model, the routing, Claude and Obsidian. Only the key and the microphone are missing."""
    from bench.hearing import resample
    from wingsuit.audio import RATE, Recognizer, Voice
    from wingsuit.core import MODELS, Pilot, load_config
    import numpy as np
    big = MODELS / "speech"; rec = Recognizer(big if (big / "tokens.txt").exists() else MODELS / "speech-small")
    cfg = {**load_config(), "keep_log": False}; say = Voice(MODELS / cfg["voice"], lambda *_: None); spoken = []
    Pilot._spend = lambda self, d: None
    pilot = Pilot(cfg, lambda state, text="", hold=0.0, at=None: spoken.append((state, text)), lambda s: None)
    pilot.hands.notes = notes; pilot.brain.connected.wait(40) if hasattr(pilot.brain, "connected") else time.sleep(5)
    for line, want in (("Make a note with a flowchart of how photosynthesis works and the main equation.", r"```mermaid[\s\S]*\$\$"),
                       ("Add a task to water the plants.", r"- \[ \] Water the plants"), ("Open the note budget.", ""), ("Add to this note, buy milk.", "Buy milk")):
        if "Make" in line: do(op="open", note="Runs")
        front = control.title_of(control.foreground())
        if "wingsuit-test" not in front: check(line, False, f"the test window is not in front: {front[:30]}"); continue  # never send the user's own screen
        s, r = say.synth(line); heard = rec.text(np.concatenate([np.zeros(RATE // 5, np.float32), resample(s, r), np.zeros(RATE // 5, np.float32)]))
        pilot.last = {}; t = time.perf_counter(); pilot.hear(heard)
        while not pilot.last.get("finished") and time.perf_counter() - t < 45: time.sleep(.02)
        ms = round((time.perf_counter() - t) * 1000); st = js(STATE); p = VAULT / st["path"]
        text = "".join(f.read_text("utf-8") for f in (VAULT / "Daily").glob("*.md")) if "task" in line else p.read_text("utf-8")
        check(line, re.search(want, text) and not st["bad"] and ("budget" not in line or p.stem == "Budget"), f"\n     heard {heard!r}, {pilot.last.get('path')}, {ms} ms, ${pilot.last.get('cost') or 0}, {spoken[-1]}\n     {st}")

def shot(name):
    """The test window as a picture, only while it is the one in front."""
    from PIL import Image; from mss import mss
    from wingsuit.screen import window_rect
    w = control.foreground(); out = next((a[6:] for a in sys.argv if a.startswith("shots=")), "")
    if not out or not any(v in control.title_of(w) for v in ("wingsuit-test", "wingsuit-other")): return print("     no picture,", control.title_of(w)[:40] if out else "shots= not given")
    l, t, r, b = window_rect(w)
    with mss() as s: g = s.grab({"left": max(l, 0), "top": max(t, 0), "width": r - max(l, 0), "height": b - max(t, 0)})
    Image.frombytes("RGB", g.size, g.rgb).save(Path(out) / f"{name}.png")

def more():
    """Plugins (plugins=FOLDER copies one from a vault), a right-to-left vault, two vaults, and a start from closed."""
    global app
    src = next((Path(a[8:]) for a in sys.argv if a.startswith("plugins=")), None)
    if src:
        shutil.copytree(src, VAULT / ".obsidian/plugins" / src.name); [os.chmod(d, 0o777) for d, *_ in os.walk(VAULT / ".obsidian/plugins")];  # read-only folders would be left behind
        js("await app.plugins.setEnable(true);await app.plugins.loadManifests();return '1'")
        js("await app.plugins.enablePluginAndSave(data);return '1'", src.name); print("     plugins on:", js("return JSON.stringify([...app.plugins.enabledPlugins])")); (VAULT / ".obsidian/community-plugins.json").write_text(json.dumps([src.name]))
        for lang, body in (("desmos-graph", "left=-5; right=5; bottom=-5; top=5;\n---\ny=x^2"), ("desmos-graph-3d", "z=x^2+y^2")):
            r, ms = do(op="create", title=lang, text=f"```{lang}\n{body}\n```"); time.sleep(6)
            seen = js("const c=app.workspace.activeLeaf.view.containerEl;const b=c.querySelector('.block-language-" + lang + "');return JSON.stringify(b?{children:b.querySelectorAll('*').length,text:b.innerText.slice(0,120),height:b.offsetHeight}:null)")
            check(f"{lang} is drawn by the plugin", r.ok and seen and seen["height"] > 100, f"{seen} {r.error}"); shot(lang)
    js("app.vault.setConfig('rightToLeft',true);return '1'"); r, _ = do(op="create", title="Laptops", text="Which one is lighter?\n\n| Laptop | Price | Weight |\n| --- | --- | --- |\n| Aero 14 | $999 | 1.2 kg |\n| Nova Pro 16 | $1,499 | 2.1 kg |")
    time.sleep(1); print("     first column left of the last one:", js("const h=[...app.workspace.activeLeaf.view.containerEl.querySelectorAll('th')].filter(e=>e.offsetHeight);return JSON.stringify(h.length?[h[0].getBoundingClientRect().x<h[h.length-1].getBoundingClientRect().x,getComputedStyle(h[0]).direction]:null)")); shot("rtl")
    other = HOME / "wingsuit-other"; (other / ".obsidian").mkdir(parents=True); (other / "Elsewhere.md").write_text("# Elsewhere\n", "utf-8")
    js("app.vault.setConfig('rightToLeft',false);return '1'"); subprocess.run(["taskkill", "/PID", str(app.pid), "/T", "/F"], capture_output=True); time.sleep(2)
    reg = json.loads(obsidian.REGISTRY.read_text("utf-8")); reg["vaults"]["b" * 16] = {"path": str(other), "ts": 2}; reg["vaults"]["a" * 16]["open"] = True; obsidian.REGISTRY.write_text(json.dumps(reg), "utf-8")
    uri = "obsidian://open?path=" + obsidian.quote(str(VAULT / "Runs.md"), safe=""); app = subprocess.Popen([str(APP), f"--user-data-dir={PROFILE}", uri], stdout=-3, stderr=-3)  # what Windows does with a link when Obsidian is closed
    t, st = time.perf_counter(), {}
    while time.perf_counter() - t < 25 and st.get("path") != "Runs.md":
        time.sleep(.5)
        try: st = js(STATE) or {}
        except obsidian.NoteError: pass
    check("a link starts Obsidian at the right note", st.get("path") == "Runs.md", f"{time.perf_counter() - t:.1f} s {st}")
    check("the open vault is used", notes.vault()[1] == VAULT)
    cli.send(["obsidian://open?path=" + obsidian.quote(str(other / "Elsewhere.md"), safe="")], 10); time.sleep(5)
    for w in control.windows():
        if w["exe"] == "obsidian" and "wingsuit-other" in w["title"]: control.focus(w["hwnd"])
    time.sleep(1); check("after switching, the other vault is used", notes.vault()[1] == other, str(notes.vault()[1].name))
    r, _ = do(op="say", text="Buy milk"); check("words go to the note open there", "Buy milk" in (other / "Elsewhere.md").read_text("utf-8"), r.error)
    notes.wanted = "wingsuit-test"; r, _ = do(op="create", title="Chosen", text="x"); check("a vault from the settings wins", (VAULT / "Wingsuit/Chosen.md").exists(), f"{r.done} {r.error}")
    time.sleep(1); check("and its window comes to the front", "wingsuit-test" in control.title_of(control.foreground()), control.title_of(control.foreground())[:40] if "wingsuit" in control.title_of(control.foreground()) else "another window")

def close():
    """Ends only the Obsidian that runs on this test profile, and frees the turn once it is gone."""
    find = f"Get-CimInstance Win32_Process -Filter \"Name='Obsidian.exe'\" | Where-Object {{ $_.CommandLine -like '*{HOME.name}*' }} | ForEach-Object {{ $_.ProcessId }}"
    for _ in range(10):
        left = subprocess.run(["powershell", "-NoProfile", "-Command", find], capture_output=True, text=True).stdout.split()
        if not left: break
        for pid in left: subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
        time.sleep(.5)
    for _ in range(20):
        shutil.rmtree(HOME, ignore_errors=True)
        if not HOME.exists(): break
        time.sleep(.5)
    print("test Obsidian closed" if not left else f"STILL OPEN: {left}", "" if not HOME.exists() else f"left behind: {HOME}", flush=True)
    if not left: turn("free", "obsidian")

def too_long(): print("FAIL stopped after 4 minutes", flush=True); close(); os._exit(1)
limit = threading.Timer(240, too_long); limit.daemon = True; limit.start()  # ends before the turn does
try:
    app = subprocess.Popen([str(APP), f"--user-data-dir={PROFILE}"], stdout=-3, stderr=-3)
    for _ in range(40):
        time.sleep(.5)
        try:
            if js(obsidian._ACTIVE): break
        except obsidian.NoteError: pass
    (claude if "claude" in sys.argv else voice if "voice" in sys.argv else more if "more" in sys.argv else stage)()
finally:
    limit.cancel(); print(f"{sum(results)}/{len(results)} passed"); close()
