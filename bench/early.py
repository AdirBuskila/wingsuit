"""How much sooner does the first part of a sentence start, and does anything start that shouldn't?
Synthetic speech goes through the real microphone code and speech model. Nothing is opened.
Usage: python -m bench.early [rounds]"""
import statistics
import sys
import threading
import time

import numpy as np

from bench.hearing import resample
from wingsuit import control, early
from wingsuit.audio import BLOCK, RATE, Ears, Recognizer, Voice
from wingsuit.core import MODELS, ROOT, load_config

GOOD = [("Open up Chrome", "and play some jazz on YouTube."), ("Open Spotify", "and play my morning playlist."), ("Can you open Notepad", "and write a poem about rain?"),
        ("Open YouTube", "and search for cooking videos."), ("Open the calculator", "and type twenty times four."), ("Turn the volume up", "and play the next song."),
        ("Open Chrome,", "then go to the news."), ("Switch to Chrome", "and open a new tab."), ("Open Paint", "and draw a circle."), ("Open Gmail", "and find the last email from Dana.")]
BAD = ["Type rock and roll and play some music.", "Search for salt and pepper.", "Search for salt and play some jazz.", "Don't open Chrome and play music.",
       "Open Chrome, no, open Spotify.", "Open Chrome settings and click on privacy.", "If it rains tomorrow, open Chrome and play jazz.", "Open PowerShell and type hello.",
       "Write open Chrome and go home.", "Close Chrome and open Spotify.", "Open Chrome and Spotify.", "I think we should open Chrome and play something.", "Delete this and open Chrome.", "Open my notes and add milk."]

if __name__ == "__main__":
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    big = MODELS / "speech"
    voice, rec = Voice(MODELS / load_config()["voice"], lambda on: None), Recognizer(big if (big / "tokens.txt").exists() else MODELS / "speech-small")
    apps = control.Apps(ROOT / "apps.json")
    apps.apps.setdefault("spotify", "x"), apps.apps.setdefault("windows powershell", "x")
    now = {"s": early.Sentence(), "early": [], "final": None}

    def partial(text):
        if step := now["s"].hear(text, apps):
            now["early"].append((time.perf_counter(), step, text))

    ended = threading.Event()
    ears = Ears(rec, MODELS / "silero_vad.onnx", partial, lambda text, info: (now.update(final=(time.perf_counter(), text)), ended.set()), lambda level: None)
    ears.run_threads()

    def sound(text):
        pcm, rate = voice.synth(text)
        return resample(pcm, rate)

    def speak(pcm):
        now.update(s=early.Sentence(), early=[], final=None), ended.clear(), ears.begin()
        start = time.perf_counter()
        for k, i in enumerate(range(0, len(pcm), BLOCK)):
            b = pcm[i:i + BLOCK]
            ears.feed(np.pad(b, (0, BLOCK - len(b))))
            time.sleep(max(0.0, start + (k + 1) * BLOCK / RATE - time.perf_counter()))
        ears.end(), ended.wait(5)
        return start

    gains, started, wrong = [], 0, 0
    for _ in range(rounds):
        for first, rest in GOOD:
            part = len(sound(first)) / RATE  # about when the first part ends inside the whole sentence
            t0 = speak(sound(f"{first} {rest}"))
            final = now["final"][0] - t0
            if now["early"]:
                at = now["early"][0][0] - t0
                started += 1
                gains.append(final - at)
                print(f"  {first!r}: started {at - part:.2f} s after it was said, {final - at:.2f} s before the full text. Extra parts: {[e[1] for e in now['early'][1:]]}")
            else:
                print(f"  {first!r}: waited for the end, heard {now['final'][1]!r}")
        for text in BAD:
            speak(sound(text))
            if now["early"]:
                wrong += 1
                print(f"  WRONG {text!r}: {[(e[1], e[2]) for e in now['early']]}")
    print(f"started early {started}/{rounds * len(GOOD)}, median {statistics.median(gains):.2f} s sooner, wrong {wrong}/{rounds * len(BAD)}")
