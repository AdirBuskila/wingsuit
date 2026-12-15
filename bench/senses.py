import glob, sys, time, wave
from pathlib import Path
import numpy as np
from wingsuit.audio import RATE, Recognizer, Voice
from wingsuit.core import MODELS
v = Voice(MODELS / "vits-piper-en_US-ljspeech-medium", lambda on: None)
clips = []
for t in ["Open Notepad and type hello there.", "Set the volume to thirty percent.", "Search my email for the invoice from last month and open the newest one.", "Wingsuit, switch to Spotify."]:
    a = time.perf_counter(); s, r = v.synth(t); ms = (time.perf_counter() - a) * 1000
    n = int(len(s) * RATE / r); clips.append((t, np.interp(np.linspace(0, len(s) - 1, n), np.arange(len(s)), s).astype(np.float32)))
    print(f"voice {ms:.0f} ms for {len(s)/r:.1f}s")
for folder in sys.argv[1:]:
    for th in (2, 4, 8):
        rec = Recognizer(Path(folder), th)
        for t, c in clips:
            a = time.perf_counter(); out = rec.text(c); ms = (time.perf_counter() - a) * 1000
            print(f"{Path(folder).name[:40]} x{th} {ms:4.0f} ms / {len(c)/RATE:.1f}s  {out}")
