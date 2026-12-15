"""Compares speech models on the same synthesized commands: accuracy and time.
Usage: python -m bench.hearing MODEL_FOLDER [MODEL_FOLDER ...]
"""
import re
import sys
import time
from pathlib import Path

import numpy as np

from wingsuit.audio import RATE, Recognizer, Voice
from wingsuit.core import ROOT

LINES = ["Open Notepad.", "Type look, no hands.", "Select all.", "Copy.", "Open calculator.", "Click seven.",
         "Press plus.", "Click eight.", "Press enter.", "Close this window.", "What time is it?", "Switch to Chrome.",
         "Scroll down.", "Go back.", "New tab.", "Undo.", "Set the volume to twenty percent.", "Mute.",
         "Open settings.", "Search Google for flights to Rome.", "Maximize.", "Open YouTube.",
         "Open the game twenty forty eight on the internet.", "Turn on dark mode in settings."]


def words(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def resample(s: np.ndarray, rate: int) -> np.ndarray:
    """Low-pass first: plain interpolation folds high frequencies back into the speech."""
    n = int(len(s) * RATE / rate)
    spec = np.fft.rfft(s)
    return (np.fft.irfft(spec[: n // 2 + 1], n) * n / len(s)).astype(np.float32)


def main() -> None:
    clips = []
    for folder in sorted((ROOT / "models").glob("vits-*")):
        if folder.name.endswith("int8"):
            continue
        v = Voice(folder, lambda *_: None)
        for line in LINES:
            s, r = v.synth(line)
            quiet = np.zeros(RATE // 5, np.float32)
            clips.append((folder.name.split("-")[3], line, np.concatenate([quiet, resample(np.asarray(s), r), quiet])))
    for m in sys.argv[1:]:
        t = time.perf_counter()
        rec = Recognizer(Path(m))
        load = time.perf_counter() - t
        rec.text(clips[0][2])
        ms, wrong = [], []
        for voice, line, pcm in clips:
            t = time.perf_counter()
            heard = rec.text(pcm)
            ms.append((time.perf_counter() - t) * 1000)
            if words(heard) != words(line):
                wrong.append(f"   {voice:9} {line!r} -> {heard!r}")
        print(f"{Path(m).name}: load {load:.1f} s, median {np.median(ms):.0f} ms, worst {max(ms):.0f} ms, "
              f"exact {len(clips) - len(wrong)}/{len(clips)}")
        print("\n".join(wrong))


if __name__ == "__main__":
    main()
