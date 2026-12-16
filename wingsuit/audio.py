"""Ears and voice, both fully local. No audio is ever written to disk or sent anywhere."""
from __future__ import annotations

import collections
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

RATE = 16000
BLOCK = 512  # 32 ms, the window the voice detector expects
SILENCE_RMS = 0.006


class Recognizer:
    def __init__(self, folder: Path, threads: int = 4) -> None:
        import sherpa_onnx

        def pick(stem: str) -> str:
            return str(next(iter(sorted(folder.glob(f"{stem}*.onnx")))))

        self._rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=pick("encoder"), decoder=pick("decoder"), joiner=pick("joiner"),
            tokens=str(folder / "tokens.txt"), num_threads=threads, model_type="nemo_transducer")
        self._lock = threading.Lock()
        self.text(np.zeros(RATE, np.float32))  # first run is slow; pay for it at startup

    def text(self, samples: np.ndarray) -> str:
        with self._lock:
            s = self._rec.create_stream()
            s.accept_waveform(RATE, samples)
            self._rec.decode_stream(s)
            return s.result.text.strip()


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x * x))) if len(x) else 0.0


def more_to_come(text: str) -> float:
    """Seconds to wait after a pause. Short commands run at once; a long sentence, or one that
    stops halfway, is often followed by another that belongs to it."""
    words = re.findall(r"[a-z']+", text.lower())
    if re.match(r"(?:from now on )?(?:when|whenever|every ?time|each time|if) i (?:say|snap)\b", " ".join(words)):
        return 0.9  # "When I say good morning," and then what to do
    return 0.65 if len(words) >= 10 or (len(words) > 2 and words[-1] in _DANGLING) else 0.0


_DANGLING = {"and", "then", "to", "the", "a", "an", "of", "with", "or", "but", "so", "my", "in", "for", "because", "um", "uh"}


class Ears:
    """Push-to-talk between begin() and end(), or hands-free with a voice detector.

    Transcribes while the user is still speaking, so when they finish there is often
    nothing left to compute.
    """

    PREROLL = 0.5  # kept in memory so the first syllable is not lost; at 0.35 "crop" was heard as "drop"

    def __init__(self, rec: Recognizer, vad_model: Path, on_partial: Callable[[str], None],
                 on_final: Callable[[str, dict], None], on_level: Callable[[float], None]) -> None:
        self.rec, self.vad_model = rec, vad_model
        self.on_partial, self.on_final, self.on_level = on_partial, on_final, on_level
        self.hands_free = False
        self.muted = False  # True while our own voice is playing
        self.on_begin: Callable[[], None] = lambda: None  # a new sentence starts
        self.on_block: Callable[[np.ndarray], None] = lambda block: None  # every block we did not cause
        self._q: queue.Queue[np.ndarray] = queue.Queue(maxsize=400)
        self._pre: collections.deque = collections.deque(maxlen=int(self.PREROLL * RATE / BLOCK))
        self._lock = threading.Lock()
        self._held = False
        self._buf: list[np.ndarray] = []
        self._n = 0
        self._partial = ("", 0)  # text, and how many samples it covered
        self._utterance = 0
        self._stream = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        import sounddevice as sd

        def cb(data, frames, t, status):
            try:
                self._q.put_nowait(data[:, 0].copy())
            except queue.Full:
                pass

        def open_stream(**kw):
            s = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                               latency="low", callback=cb, **kw)
            s.start()
            return s

        try:
            api = next(i for i, a in enumerate(sd.query_hostapis()) if "WASAPI" in a["name"])
            dev = sd.query_hostapis(api)["default_input_device"]
            self._stream = open_stream(device=dev, extra_settings=sd.WasapiSettings(auto_convert=True))
        except (StopIteration, sd.PortAudioError, ValueError):
            self._stream = open_stream()
        self.run_threads()

    def run_threads(self) -> None:
        threading.Thread(target=self._pump, name="ears", daemon=True).start()
        threading.Thread(target=self._partials, name="partials", daemon=True).start()

    def feed(self, samples: np.ndarray) -> None:
        """Stand-in for the microphone, used by the tests."""
        self._q.put(samples)

    # --------------------------------------------------------- push to talk

    def begin(self) -> None:
        with self._lock:
            self._reset(list(self._pre))
            self._held = True
        self.on_begin()

    def cancel(self) -> None:
        with self._lock:
            self._held = False
            self._reset([])

    def end(self) -> None:
        threading.Thread(target=self._end, daemon=True).start()

    def _end(self) -> None:
        t0 = time.perf_counter()
        time.sleep(0.09)  # people let go slightly before the last sound ends
        with self._lock:
            if not self._held:
                return
            self._held = False
            audio, partial = self._audio(), self._partial
            self._reset([])
            self._pre.clear()  # used, so it can't be heard again in the next sentence
        self._finish(audio, partial, t0, True)

    # ------------------------------------------------------------ internals

    def _reset(self, blocks: list[np.ndarray]) -> None:
        self._buf, self._n = blocks, sum(map(len, blocks))
        self._partial = ("", 0)
        self._utterance += 1

    def _audio(self) -> np.ndarray:
        return np.concatenate(self._buf) if self._buf else np.zeros(0, np.float32)

    def _finish(self, audio: np.ndarray, partial: tuple[str, int], t0: float, held: bool) -> None:
        info = {"audio_s": round(len(audio) / RATE, 2), "reused": False, "held": held}
        if len(audio) < RATE * 0.25 or _rms(audio) < SILENCE_RMS / 4:
            text = ""
        elif partial[0] and _rms(audio[partial[1]:]) < SILENCE_RMS:
            text, info["reused"] = partial[0], True
        else:
            text = self.rec.text(audio)
        info["stt_ms"] = round((time.perf_counter() - t0) * 1000)
        self.on_final(text, info)

    def _pump(self) -> None:
        import sherpa_onnx
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = str(self.vad_model)
        cfg.silero_vad.threshold = 0.5
        cfg.silero_vad.min_silence_duration = 0.38
        cfg.silero_vad.min_speech_duration = 0.15
        cfg.silero_vad.max_speech_duration = 30
        cfg.sample_rate = RATE
        vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)
        talking, active = False, False
        wait: float | None = None  # seconds of silence left before the sentence counts as finished
        while True:
            block = self._q.get()
            self._pre.append(block)
            if not self.muted:
                self.on_block(block)
            with self._lock:
                held = self._held
                if held or talking:
                    self._buf.append(block)
                    self._n += len(block)
            if held or talking:
                self.on_level(_rms(block))
            if held or self.muted or not self.hands_free:
                if active:
                    vad.reset()
                    active = False
                    if talking and not held:
                        with self._lock:
                            self._reset([])
                talking, wait = False, None
                continue
            active = True
            vad.accept_waveform(block)
            if vad.is_speech_detected():
                wait = None
            if vad.is_speech_detected() and not talking:
                talking = True
                with self._lock:
                    self._reset(list(self._pre))
                self.on_begin()
            elif talking and not vad.is_speech_detected():
                wait = more_to_come(self._partial[0]) if wait is None else wait - len(block) / RATE
                if wait > 0:
                    continue
                talking, wait = False, None
                while not vad.empty():
                    vad.pop()
                with self._lock:
                    audio, partial = self._audio(), self._partial
                    self._reset([])
                while len(self._pre) > int(0.3 * RATE / BLOCK):  # leave only the quiet, not the end of the last word
                    self._pre.popleft()
                self._finish(audio, partial, time.perf_counter(), False)

    def _partials(self) -> None:
        while True:
            time.sleep(0.05)
            with self._lock:
                n, covered, utt = self._n, self._partial[1], self._utterance
                if not self._buf or n - covered < RATE * 0.25 or n < RATE * 0.4:
                    continue
                audio = self._audio()
            if _rms(audio[covered:]) < SILENCE_RMS:
                continue  # nothing new was said
            t = time.perf_counter()
            text = self.rec.text(audio)
            took = time.perf_counter() - t
            with self._lock:
                if utt != self._utterance:
                    continue
                self._partial = (text, n)
            if text:
                self.on_partial(text)
            time.sleep(min(took, 0.6))  # never use more than about half of the cores' time


class Voice:
    """Piper speech, with sentences queued so the first one starts as soon as it exists."""

    def __init__(self, folder: Path, on_speaking: Callable[[bool], None]) -> None:
        import sherpa_onnx
        onnx = next(folder.glob("*.onnx"))
        cfg = sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(onnx), tokens=str(folder / "tokens.txt"), data_dir=str(folder / "espeak-ng-data")),
                num_threads=2))
        self._tts = sherpa_onnx.OfflineTts(cfg)
        self.on_speaking = on_speaking
        self.enabled = True
        self._q: queue.Queue[tuple[int, str]] = queue.Queue()
        self._gen = 0
        threading.Thread(target=self._loop, name="voice", daemon=True).start()

    def synth(self, text: str) -> tuple[np.ndarray, int]:
        a = self._tts.generate(text, sid=0, speed=1.12)
        return np.asarray(a.samples, np.float32), a.sample_rate

    def say(self, text: str) -> None:
        if self.enabled and text.strip():
            self._q.put((self._gen, text.strip()))

    def hush(self) -> None:
        self._gen += 1

    def _loop(self) -> None:
        import sounddevice as sd
        while True:
            gen, text = self._q.get()
            if gen != self._gen:
                continue
            try:
                samples, rate = self.synth(text)
                if gen != self._gen or not len(samples):
                    continue
                self.on_speaking(True)
                with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as out:
                    for i in range(0, len(samples), 1024):
                        if gen != self._gen:
                            out.abort()
                            break
                        out.write(samples[i:i + 1024].reshape(-1, 1))
            except Exception as e:  # no speaker, device unplugged: stay silent, keep working
                print(f"voice: {e}", flush=True)
            finally:
                if self._q.empty():
                    self.on_speaking(False)
