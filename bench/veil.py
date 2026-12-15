"""Checks on the real screen that stills leave the overlay out, and that it still works after.
Usage: python -m bench.veil"""
import os
import sys
import threading
import time

import mss
import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from wingsuit import control
from wingsuit.overlay import Pill, Veil

app = QApplication([])
pill = Pill()
pill.show()
control.veil = Veil((pill, pill.flyer))
pill.flyer.perch.setX(300), pill.flyer.perch.setY(300)
pill._place()
K = pill.devicePixelRatioF()
BOX = {"left": round(20 * K), "top": round(220 * K), "width": round(560 * K), "height": round(260 * K)}


def grab():
    with mss.MSS() as s:
        return np.asarray(s.grab(BOX))[..., :3].astype(int)


def differs(a, b) -> int:
    return int((abs(a - b).sum(axis=2) > 90).sum())


class Bus(QObject):
    say = Signal(str)


bus = Bus()
bus.say.connect(lambda t: pill.set("thinking", t))


def go():
    bad = 0

    def check(name, ok, extra=""):
        nonlocal bad
        bad += not ok
        print("PASS" if ok else "FAIL", name, extra, flush=True)
    time.sleep(2)
    for n in range(5):
        bus.say.emit("A")
        time.sleep(.7)
        a = grab()
        t = time.perf_counter()
        with control.unseen():
            hidden = grab()
        ms = (time.perf_counter() - t) * 1000
        bus.say.emit("A much longer line of text than before")
        time.sleep(.7)
        b = grab()
        with control.unseen():
            hidden2 = grab()
        check(f"round {n + 1}: left out of the still", differs(a, hidden) > 1500 and differs(hidden, hidden2) < 300,
              f"{differs(a, hidden)} px overlay, {differs(hidden, hidden2)} px left, {ms:.0f} ms")
        check(f"round {n + 1}: text still updates", differs(b, hidden2) > differs(a, hidden) + 3000, f"{differs(b, hidden2)} px")
    sys.stdout.flush()
    os._exit(bad > 0)


threading.Thread(target=go).start()
app.exec()
