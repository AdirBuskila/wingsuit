"""Drives the real desktop with synthesized speech through the full path: audio, speech to text, reflex, action."""
import sys, threading, time
import numpy as np
from bench.hearing import resample
from wingsuit import control
from wingsuit.audio import BLOCK, RATE, Ears, Recognizer, Voice
from wingsuit.core import MODELS, Pilot, load_config
from wingsuit.screen import Eyes

log, asked = [], []
def ui(state, text="", hold=0.0, at=None):
    log.append((state, text))
    if state == "confirm": asked.append(text); threading.Timer(0.3, lambda: pilot.answer(False)).start()
cfg = {**load_config(), "keep_log": False}
pilot = Pilot(cfg, ui, lambda s: None)
tts = Voice(MODELS / (sys.argv[1] if len(sys.argv) > 1 else "vits-piper-en_US-ljspeech-medium"), lambda on: None); tts.synth("warm up")
rec = Recognizer(MODELS / "speech-small")
finals = []
def final(text, info): finals.append((time.perf_counter(), text, info)); pilot.hear(text, info)
ears = Ears(rec, MODELS / "silero_vad.onnx", lambda t: None, final, lambda l: None); ears.run_threads()

def speak(text, timeout=12):
    s, r = tts.synth(text)
    pcm = np.concatenate([np.zeros(RATE // 5, np.float32), resample(np.asarray(s), r)])
    pilot.last = {}; finals.clear()
    ears.begin(); pilot.peek()
    for i in range(0, len(pcm), BLOCK): ears.feed(np.resize(pcm[i:i + BLOCK], BLOCK)); time.sleep(BLOCK / RATE)
    for _ in range(4): ears.feed(np.zeros(BLOCK, np.float32)); time.sleep(BLOCK / RATE)
    t = time.perf_counter(); ears.end()
    while not pilot.last.get("finished") and time.perf_counter() - t < timeout: time.sleep(0.005)
    total = (time.perf_counter() - t) * 1000; l = pilot.last
    print(f"{total:5.0f} ms key-up to done | stt {finals[0][2]['stt_ms'] if finals else '-'} reused {finals[0][2]['reused'] if finals else '-'} | start {l.get('start_ms')} | {l.get('path')} ok={l.get('ok')} | heard: {finals[0][1] if finals else None!r} {l.get('error','')}", flush=True)
    return l

def field():
    s = Eyes().snapshot(False); return s.title, s.exe, next((e.value for e in s.elements if e.kind in ("edit", "document")), None)

if __name__ == "__main__":
    time.sleep(3); print("apps", len(pilot.apps.apps), "| brain:", pilot.brain.problem[:60])
    vol = control._endpoint().GetMasterVolumeLevelScalar()
    speak("Set the volume to twenty percent."); print("   volume now", round(control._endpoint().GetMasterVolumeLevelScalar() * 100))
    control.set_volume(round(vol * 100)); 
    speak("Open Notepad."); print("  ", field())
    speak("Type hello from Wingsuit, this was typed by voice."); print("  ", field())
    speak("Select all."); speak("Press delete."); print("  ", field(), "asked:", asked)
    speak("Maximize this window."); speak("What time is it?"); print("  ", log[-1])
    speak("Open calculator."); print("  ", Eyes().snapshot(False).title, len(Eyes().snapshot(False).elements), "controls")
    speak("Click seven."); speak("Press plus."); speak("Click eight."); speak("Press enter."); print("   asked:", asked)
    s = Eyes().snapshot(False); print("  ", [e.name for e in s.elements if "isplay" in e.name])
    speak("Close this window."); speak("Switch to Notepad."); print("  ", field())
    speak("Close this window."); print("   now in front:", Eyes().snapshot(False).title)
