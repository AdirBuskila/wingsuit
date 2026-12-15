"""Hears a finger snap or a clap: a loud click out of near silence that is gone a moment later."""
from __future__ import annotations

import collections
import ctypes as C
import time

import numpy as np

RATE = 16000
HOP = 160  # 10 ms


class _LastInput(C.Structure):
    _fields_ = [("size", C.c_uint), ("tick", C.c_uint)]


def keys_idle_ms() -> int:
    """Milliseconds since the user last touched the keyboard or mouse. Typing clicks too."""
    li = _LastInput(C.sizeof(_LastInput))
    C.windll.user32.GetLastInputInfo(C.byref(li))
    return (C.windll.kernel32.GetTickCount() - li.tick) & 0xFFFFFFFF


class Snaps:
    BEFORE, AFTER = 15, 16  # 150 ms of quiet before, 160 ms to see it die away

    def __init__(self, on_snap, idle_ms=keys_idle_ms) -> None:
        self.on_snap, self.idle_ms = on_snap, idle_ms
        self._rest = np.zeros(0, np.float32)
        self._hops: collections.deque = collections.deque(maxlen=self.BEFORE + 1 + self.AFTER)
        self._busy_until = 0.0

    def feed(self, block: np.ndarray) -> None:
        x = np.concatenate([self._rest, block])
        n = len(x) // HOP
        self._rest = x[n * HOP:]
        for hop in x[: n * HOP].reshape(-1, HOP):
            self._hops.append(hop)
            if len(self._hops) == self._hops.maxlen and self._is_snap():
                now = time.monotonic()
                if now > self._busy_until and self.idle_ms() > 450:
                    self._busy_until = now + 0.7
                    self.on_snap()

    def _is_snap(self) -> bool:
        h = np.stack(self._hops)
        rms = np.sqrt(np.mean(h * h, axis=1))
        i = self.BEFORE
        peak = float(rms[i: i + 2].max())
        before = float(np.median(rms[: i - 1]))
        if rms[i] < 0.5 * peak or peak < 0.03 or peak < 8 * max(before, 1e-4) or rms[: i - 1].max() > 0.35 * peak:
            return False
        if float(rms[i + 8:].max()) > 0.16 * peak or float(rms[i + 4: i + 8].mean()) > 0.4 * peak:
            return False  # speech and music carry on; a snap does not
        spec = np.abs(np.fft.rfft(h[i: i + 3].ravel() * np.hanning(3 * HOP))) ** 2
        freq = np.fft.rfftfreq(3 * HOP, 1 / RATE)
        return float(spec[freq > 1200].sum()) > 0.55 * float(spec[freq > 60].sum() + 1e-12)
