"""What you see: the flyer, the words under it, floating cards, and the lit screen edge.

The flyer rests at the top of the screen, moves with your voice, and flies to whatever
Wingsuit is working on. None of these windows ever takes focus. The Veil
clears them for the moment a screenshot is taken, so Claude never sees or clicks its own interface.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as W
import math
import os
import threading
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from .flyer3d import Pose, Renderer

INK, PAPER, DIM = QColor(17, 21, 28, 238), QColor(240, 243, 247), QColor(146, 156, 170)
SKY, FLARE, STOP_RED, GRASS = QColor(108, 190, 255), QColor(255, 170, 72), QColor(255, 104, 92), QColor(112, 214, 150)
TINT = {"idle": DIM, "listening": SKY, "thinking": SKY, "acting": FLARE, "confirm": FLARE, "done": GRASS, "error": STOP_RED}
# The light inside the 3D flyer's suit. Like a lantern, it is nearly white; the halo around it carries the state's colour.
LAMP = (1.0, 0.90, 0.66)
LIGHT = {"listening": LAMP, "thinking": LAMP, "acting": LAMP, "confirm": LAMP, "done": (0.72, 1.0, 0.50), "error": (0.95, 0.03, 0.04)}
STILL = str(Path(__file__).with_name("flyer.png"))
BASE = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)


def _renderer():
    """The 3D flyer's renderer, or None on a PC without OpenGL 3.3. Then a still picture stands in."""
    try:
        return Renderer()
    except RuntimeError as e:
        print("Using the still flyer:", e)
        return None


def _hide_from_capture(w: QWidget) -> None:
    """Keeps the overlay out of other programs' recordings. Windows 10 refuses this for see-through windows."""
    if not os.environ.get("WINGSUIT_SHOW_IN_CAPTURE"):
        ctypes.windll.user32.SetWindowDisplayAffinity(int(w.winId()), 0x11)


user32 = ctypes.WinDLL("user32")  # our own copy, so these types can't clash with another module's
user32.GetWindow.argtypes, user32.GetWindow.restype = [W.HWND, W.UINT], W.HWND
user32.GetWindowLongW.argtypes = [W.HWND, ctypes.c_int]
user32.IsWindowVisible.argtypes = [W.HWND]
user32.SetWindowPos.argtypes = [W.HWND, W.HWND] + [ctypes.c_int] * 4 + [W.UINT]


def sunk(hwnd: int) -> bool:
    """Whether an ordinary window lies over this one. Windows can leave a window marked as always on top
    and still put it behind others, so the mark proves nothing: only the real order does."""
    above = user32.GetWindow(hwnd, 3)
    for _ in range(500):  # the order can change while we walk it
        if not above:
            return False
        if user32.IsWindowVisible(above) and not user32.GetWindowLongW(above, -20) & 0x8:
            return True
        above = user32.GetWindow(above, 3)
    return False


def lift(hwnd: int) -> None:
    """Back over the ordinary windows, without taking the keyboard."""
    for after in (-1, 0):  # mark it as always on top, then raise it: the mark alone moves nothing if it is already set
        user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)


class Float(QObject):
    """Keeps the overlay over every ordinary window."""

    def __init__(self, widgets) -> None:
        super().__init__()
        self.widgets = widgets
        self.timer = QTimer(self, interval=300, timeout=self.check)
        self.timer.start()

    def check(self) -> None:
        for w in self.widgets:
            if w.isVisible() and sunk(int(w.winId())):
                lift(int(w.winId()))


class Veil(QObject):
    """Makes the overlay clear from any thread, and waits until it is."""
    _ask = Signal(bool, object)

    def __init__(self, widgets) -> None:
        super().__init__()
        self.widgets = widgets
        self._ask.connect(self._set, Qt.QueuedConnection)

    def __call__(self, on: bool) -> None:
        done = threading.Event()
        self._ask.emit(on, done)
        done.wait(0.25)

    def _set(self, on: bool, done) -> None:
        for w in self.widgets:
            w.setWindowOpacity(0.0 if on else 1.0)
        done.set()


def _wants_calm() -> bool:
    """True when the user turned off animations in Windows."""
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return not on.value


class Flyer(QWidget):
    """The character from the icon, in 3D. Your voice enters at the spine and travels out through the wings as light."""
    clicked = Signal()
    menu_wanted = Signal(object)
    moved = Signal()
    hovered = Signal(bool)

    BOX = 132
    SIZE = {"idle": 68.0, "listening": 94.0, "confirm": 84.0}
    ROLL_TIME = 0.62

    def __init__(self) -> None:
        super().__init__(None, BASE)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Wingsuit")
        self.resize(self.BOX, self.BOX)
        self.state, self.live, self.level = "idle", False, 0.0
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.perch = QPointF(g.center().x(), g.top() + 58)
        self.at, self.speed = QPointF(g.center().x(), g.top() - 90), QPointF(0, 0)  # drops in from above
        self.target: QPointF | None = None
        self.leave_at = 0.0
        self.calm = _wants_calm()
        self.size_now, self.tilt, self.turning = 68.0, 24.0, 0.0
        self.bank, self.pitch, self.flap, self.wind, self.look = 0.0, 0.0, -0.5, 1.0, 0.0
        self.lit, self.light = [0.0] * 5, LIGHT["acting"]
        self.voice = deque([0.0] * 16, 16)  # the last quarter second, newest first
        self.drag_from, self.hover = None, False
        self.born = self.last = self.since = time.monotonic()
        self.rolled_at = 0.0 if self.calm else self.born + 0.1  # the entrance ends in a barrel roll
        self.pen, self.still = _renderer(), None
        self.timer = QTimer(self, interval=16, timeout=self._tick)
        self.timer.start()

    def showEvent(self, e) -> None:
        _hide_from_capture(self)

    def set(self, state: str) -> None:
        now = time.monotonic()
        if state == "done" and self.state in ("acting", "thinking") and not self.calm:
            self.rolled_at = now  # a barrel roll for a job done
        if state not in ("acting", "thinking"):
            self.leave_at = min(self.leave_at, now + 0.35)
        if state != self.state:
            self.since = now
        self.state = state

    def fly_to(self, x: float, y: float) -> None:
        """Like a mouse pointer: the head touches the spot and the body hangs below it."""
        self.target, self.leave_at = QPointF(x + 20, y + 32), time.monotonic() + 1.6

    # -------------------------------------------------------------- motion

    def _tick(self) -> None:
        now = time.monotonic()
        dt, self.last = min(now - self.last, 0.05), now
        if self.target and now > self.leave_at:
            self.target = None
        away = self.target is not None
        goal = self.target or self.perch + QPointF(0, 2.5 * math.sin(now * 1.7))
        was = QPointF(self.speed)
        if self.drag_from is None:
            k = 15.0 if away else 9.0  # a critically damped spring: quick out, gentle home
            for _ in range(2):
                h = dt / 2
                pull = (goal - self.at) * (k * k) - self.speed * (2 * k)
                self.speed += pull * h
                self.at += self.speed * h
        vx, vy = self.speed.x(), self.speed.y()
        fast = math.hypot(vx, vy)
        braking = (math.hypot(was.x(), was.y()) - fast) / max(dt, 0.001)

        def ease(value: float, want: float, rate: float) -> float:
            return value + (want - value) * (1 - math.exp(-dt * rate))

        # Heading is a springy turn that keeps its momentum, so a new target never makes it jump.
        if fast > 260:
            want = math.degrees(math.atan2(vx, -vy))  # nose into the wind
        elif away:
            want = -32.0
        else:
            want = 24.0 + 3 * math.sin(now * 1.1)
        off = (want - self.tilt + 180) % 360 - 180
        stiff = 17.0 if fast > 260 else 11.0
        self.turning += (off * stiff * stiff - self.turning * 1.5 * stiff) * dt
        self.tilt += self.turning * dt
        # It leans into turns, folds its wings for speed and flares them to brake.
        rush = min(1.0, fast / 1800)
        breath = math.sin(now * 1.75)
        sway = math.sin(now * 1.1 - 0.4)
        self.bank = ease(self.bank, max(-0.9, min(0.9, self.turning * 0.0035)) - 0.22 + 0.06 * sway, 10)
        self.pitch = ease(self.pitch, -0.18 + 0.35 * rush - max(-0.2, min(0.45, braking / 22000)), 12)
        flare = max(0.0, min(0.5, braking / 16000))
        beat = self.voice[0] * 0.30 if self.state == "listening" else 0.0
        self.flap = ease(self.flap, 0.06 * breath - 0.30 * rush + flare + beat, 14)
        self.wind = ease(self.wind, 0.10 + 1.1 * rush + (0.25 if self.state == "acting" else 0.0), 8)
        self.look = ease(self.look, self._gaze(now, away), 7)
        size = 70.0 if away else self.SIZE.get(self.state, 80.0)
        self.size_now = ease(self.size_now, size, 11)
        self._lights(now, dt)
        # Every picture costs the same, so draw 60 a second only while it really moves.
        still = fast < 8 and now - self.rolled_at > 1
        resting = still and self.state == "idle" and not away and not self.hover
        self.timer.setInterval(45 if resting else 30 if still else 16)
        self.move(round(self.at.x() - self.BOX / 2), round(self.at.y() - self.BOX / 2))
        self.update()

    def _gaze(self, now: float, away: bool) -> float:
        """Which way the head turns on the neck, in radians. At rest it follows the mouse."""
        if self.state == "error":
            t = now - self.since  # a quick "no"
            return 0.0 if self.calm else 0.5 * math.sin(t * 22) * math.exp(-t * 4)
        if self.state == "thinking":
            return 0.45 * math.sin(now * 1.9)
        if away or self.state == "acting":
            return 0.0
        d = QPointF(QCursor.pos()) - self.at
        if math.hypot(d.x(), d.y()) < 30:
            return 0.0
        side = (math.degrees(math.atan2(d.x(), -d.y())) - self.tilt + 180) % 360 - 180
        return max(-0.5, min(0.5, math.radians(side) * 0.35))

    def _lights(self, now: float, dt: float) -> None:
        """How bright each wing cell is, from the spine (0) to the wing tip (4)."""
        self.voice.appendleft(self.level if self.state == "listening" else 0.0)
        t = now - self.since
        for i in range(5):
            if self.state == "listening":
                want = 0.06 + 1.2 * self.voice[min(15, round(i * 0.048 / max(dt, 0.012)))]  # 48 ms later than the cell before it
            elif self.state in ("thinking", "acting"):
                want = 0.9 * max(0.0, math.sin(now * (5.5 if self.state == "thinking" else 9) - i * 0.95)) ** 2
            elif self.state == "confirm":
                want = 0.45 + 0.30 * math.sin(now * 3.4)
            elif self.state == "done":
                want = max(0.0, 1.0 - abs(t - 0.10 - i * 0.07) / 0.32) + 0.25  # one wave out to the tips
            elif self.state == "error":
                want = 0.85 * math.exp(-t * 1.2) + 0.2
            else:
                want = (0.55 - 0.16 * i + 0.14 * math.sin(now * 2.2)) if self.live else 0.0
            self.lit[i] += (max(0.0, min(1.0, want)) - self.lit[i]) * min(1.0, dt * 26)
        goal = LIGHT["error"] if self.state == "idle" and self.live else LIGHT.get(self.state)
        if goal:
            self.light = tuple(a + (b - a) * min(1.0, dt * 14) for a, b in zip(self.light, goal))

    def _roll(self) -> float:
        """The barrel roll, 0 to 360 degrees: a small wind-up, then around with a soft landing."""
        t = (time.monotonic() - self.rolled_at) / self.ROLL_TIME
        if not self.rolled_at or not 0 <= t < 1:
            return 0.0
        if t < 0.16:
            return -16 * math.sin(t / 0.16 * math.pi / 2)
        u = (t - 0.16) / 0.84
        return -16 + 376 * (1 - (1 - u) ** 3)

    # ------------------------------------------------------------- drawing

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        tint = STOP_RED if self.live and self.state == "idle" else TINT[self.state]
        mid = QPointF(self.BOX / 2, self.BOX / 2)
        halo = QRadialGradient(mid, self.BOX / 2)
        strength = 0 if self.state == "idle" and not self.live else 70 + round(90 * self.level)
        for spot, share in ((0.25, 1.0), (0.55, 0.42), (0.8, 0.1), (1.0, 0.0)):  # fades like light, with no visible rim
            halo.setColorAt(spot, QColor(tint.red(), tint.green(), tint.blue(), round(min(170, strength) * share)))
        p.setPen(Qt.NoPen)
        p.setBrush(halo)
        p.drawEllipse(mid, self.BOX / 2, self.BOX / 2)
        p.setBrush(QColor(0, 0, 0, 1))  # almost invisible, but makes the whole flyer easy to click
        p.drawEllipse(mid, self.size_now * 0.5, self.size_now * 0.5)
        picture = self._picture()
        if picture is None:
            self._draw_still(p, mid)
        else:
            p.drawImage(QRectF(self.rect()), picture)

    def _picture(self):
        if self.pen is None:
            return None
        now = time.monotonic()
        pose = Pose(time=(now - self.born) % 600, zoom=self.size_now / self.BOX, roll=self.bank + math.radians(self._roll()),
                    pitch=self.pitch, heading=math.radians(self.tilt), flap=self.flap, wind=self.wind, look=self.look,
                    glow=self.light, cells=self.lit, puff=[x * 0.9 for x in self.lit])
        try:
            return self.pen.draw(round(self.BOX * self.devicePixelRatioF()), pose)
        except RuntimeError:  # the graphics driver restarted, or the session moved to another screen
            self.pen = None
            return None

    def _draw_still(self, p: QPainter, mid: QPointF) -> None:
        """The same flyer as one ready-made picture, turned and squashed."""
        if self.still is None:
            self.still = QPixmap(STILL)
        side, squash = self.BOX, math.cos(math.radians(self._roll()))
        p.translate(mid)
        p.rotate(self.tilt)
        k = self.size_now / self.BOX / 0.85 * (1 + 0.10 * self.lit[0])  # the picture is drawn at 85% to leave room for its edge
        p.scale(k * (squash if abs(squash) > 0.08 else 0.08), k)
        p.drawPixmap(QRectF(-side / 2, -side / 2, side, side), self.still, QRectF(self.still.rect()))

    # --------------------------------------------------------------- mouse

    def enterEvent(self, _) -> None:
        self.hover = True
        self.hovered.emit(True)

    def leaveEvent(self, _) -> None:
        self.hover = False
        self.hovered.emit(False)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self.menu_wanted.emit(e.globalPosition().toPoint())
        else:
            self.drag_from = (e.globalPosition(), QPointF(self.at), False)

    def mouseMoveEvent(self, e) -> None:
        if self.drag_from:
            start, at, dragged = self.drag_from
            d = e.globalPosition() - start
            if dragged or d.manhattanLength() > 6:
                self.drag_from, self.at, self.speed = (start, at, True), at + d, QPointF(0, 0)
                self.perch = QPointF(self.at)
                self.moved.emit()

    def mouseReleaseEvent(self, e) -> None:
        if self.drag_from and e.button() == Qt.LeftButton:
            dragged, self.drag_from = self.drag_from[2], None
            if not dragged:
                self.clicked.emit()


class Pill(QWidget):
    """The words next to the flyer. Nothing is shown while there is nothing to say."""
    answered = Signal(bool)

    W, H = 560, 60

    def __init__(self) -> None:
        super().__init__(None, BASE)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.flyer = Flyer()
        self.clicked, self.menu_wanted = self.flyer.clicked, self.flyer.menu_wanted
        self.state, self.text, self.hint = "idle", "", False
        self.hands_free = False
        self._live = False
        self.w_now, self.h_now, self.fade = 120.0, 40.0, 0.0
        self.until = 0.0
        self.below = True  # words go under the flyer, or over it when it sits low on the screen
        self.font_main = QFont("Segoe UI Variable Text", 11)
        self.font_main.setStyleHint(QFont.SansSerif)
        self.font_small = QFont("Segoe UI", 9)
        self.yes, self.no = QRectF(), QRectF()
        self.timer = QTimer(self, interval=16, timeout=self._tick)
        self.resize(self.W + 40, 240)
        self._place()
        self.flyer.moved.connect(self._place)
        self.flyer.hovered.connect(self._hover)
        QGuiApplication.primaryScreen().availableGeometryChanged.connect(self._place)

    @property
    def live(self) -> bool:
        return self._live

    @live.setter
    def live(self, on: bool) -> None:
        self._live = self.flyer.live = on

    def showEvent(self, e) -> None:
        _hide_from_capture(self)
        self.flyer.show()

    def _place(self, *_) -> None:
        g, c = QGuiApplication.primaryScreen().availableGeometry(), self.flyer.perch
        self.below = c.y() < g.center().y()
        x = max(g.left(), min(round(c.x()) - self.width() // 2, g.right() - self.width()))
        self.move(x, round(c.y()) + 48 if self.below else round(c.y()) - 48 - self.height())

    def _hover(self, on: bool) -> None:
        self.hint = on
        self.timer.start()

    def set(self, state: str, text: str = "", hold: float = 0.0) -> None:
        self.state, self.text = state, text
        self.flyer.set(state)
        self.until = time.monotonic() + hold if hold else 0.0
        if self._words():
            w, h = self._goal()
            self.w_now, self.h_now = max(w, self.w_now), max(h, self.h_now)
        self.timer.start()
        self.update()

    def set_level(self, rms: float) -> None:
        self.flyer.level = min(1.0, math.sqrt(max(rms, 0)) * 3.2)

    # -------------------------------------------------------------- layout

    def _words(self) -> str:
        if self.state == "idle":
            if not self.hint:
                return ""
            return ("Live. Just talk, or click to end" if self._live else
                    "Say “Wingsuit…”, or click to go live" if self.hands_free else
                    "Hold right Ctrl to talk, or click to go live")
        return self.text or {"listening": "Listening", "thinking": "Thinking", "acting": "Working"}.get(self.state, "")

    def _lines(self, width: int) -> list[str]:
        fm, lines = QFontMetrics(self.font_main), []
        for para in self._words().split("\n"):
            cur = ""
            for word in para.split(" "):
                trial = f"{cur} {word}".strip()
                if fm.horizontalAdvance(trial) <= width:
                    cur = trial
                else:
                    if cur:
                        lines.append(cur)
                    cur = fm.elidedText(word, Qt.ElideRight, width)
            lines.append(cur)
        if len(lines) > 6:
            # While talking the newest words matter; otherwise the beginning does.
            lines = lines[-6:] if self.state == "listening" else lines[:5] + [lines[5] + " …"]
        return lines

    def _goal(self) -> tuple[float, float]:
        lines = self._lines(self.W - 48)
        widest = max(QFontMetrics(self.font_main).horizontalAdvance(s) for s in lines)
        w, h = max(96.0, min(float(self.W), widest + 42.0)), 38.0 + 21 * (len(lines) - 1)
        return (max(w, 380.0), h + 50) if self.state == "confirm" else (w, h)

    def _tick(self) -> None:
        if self.until and time.monotonic() > self.until:
            self.set("idle")
        shown = bool(self._words())
        self.fade += ((1.0 if shown else 0.0) - self.fade) * 0.3
        if shown:
            gw, gh = self._goal()
            snap = 1.0 if self.fade < 0.35 else 0.34  # appear at the right size, then stretch
            # Grow at once so words are never cut off, and shrink smoothly.
            self.w_now = max(gw, self.w_now + (gw - self.w_now) * snap)
            self.h_now = max(gh, self.h_now + (gh - self.h_now) * snap)
        self.update()
        if not shown and self.fade < 0.02:
            self.fade = 0.0
            self.timer.stop()  # no CPU while resting

    # ------------------------------------------------------------- drawing

    def paintEvent(self, _) -> None:
        self.yes = self.no = QRectF()
        if self.fade < 0.02 or not self._words():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self.fade)
        tint = TINT[self.state]
        top = 6 if self.below else self.height() - self.h_now - 6
        box = QRectF((self.width() - self.w_now) / 2, top, self.w_now, self.h_now)
        path = QPainterPath()
        path.addRoundedRect(box, min(19.0, self.h_now / 2), min(19.0, self.h_now / 2))
        p.fillPath(path, INK)
        p.setPen(QPen(QColor(tint.red(), tint.green(), tint.blue(), 150), 1.2))
        p.drawPath(path)
        p.setFont(self.font_main)
        p.setPen(PAPER if self.text else DIM)
        lines, middle = self._lines(self.W - 48), self.state != "confirm"
        for i, line in enumerate(lines):
            p.drawText(QRectF(box.left() + 18, box.top() + 7 + i * 21, box.width() - 36, 24),
                       Qt.AlignVCenter | (Qt.AlignHCenter if middle and len(lines) == 1 else Qt.AlignLeft), line)
        if self.state == "confirm":
            y = box.bottom() - 46
            self.yes = QRectF(box.right() - 106, y, 92, 34)
            self.no = QRectF(box.right() - 206, y, 92, 34)
            for r, label, fill, ink in ((self.yes, "Yes", FLARE, QColor(25, 18, 8)), (self.no, "No", QColor(48, 56, 70), PAPER)):
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r, 17, 17)
                p.setPen(ink)
                p.drawText(r, Qt.AlignCenter, label)
            p.setFont(self.font_small)
            p.setPen(DIM)
            p.drawText(QRectF(box.left() + 20, y, 150, 34), Qt.AlignVCenter | Qt.AlignLeft, "Click, or say yes or no")

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.RightButton:
            self.menu_wanted.emit(e.globalPosition().toPoint())
        elif self.yes.contains(e.position()):
            self.answered.emit(True)
        elif self.no.contains(e.position()):
            self.answered.emit(False)


class Card(QWidget):
    """A list or note that floats over everything until it is closed. Drag it anywhere."""

    W, PAD, ROW = 340, 20, 24

    def __init__(self) -> None:
        super().__init__(None, BASE)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAccessibleName("Wingsuit card")
        self.title, self.rows, self.born, self.grab_at = "", [], 0.0, None
        self.font_title = QFont("Segoe UI Variable Display", 13, QFont.DemiBold)
        self.font_row = QFont("Segoe UI Variable Text", 11)
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def showEvent(self, e) -> None:
        _hide_from_capture(self)

    def show_note(self, title: str, text: str) -> None:
        if not title and not text:
            self.hide()
            return
        fresh, self.title = not self.isVisible(), title
        fm, width = QFontMetrics(self.font_row), self.W - 2 * self.PAD
        self.rows = []
        for para in text.split("\n"):
            indent = "   " if para.startswith("•") else ""
            cur = ""
            for word in para.split():
                trial = f"{cur} {word}".strip() if cur else word
                if cur and fm.horizontalAdvance(trial) > width:
                    self.rows.append(cur)
                    trial = indent + word
                cur = trial
            self.rows.append(cur)
        self.rows = self.rows[:22]
        self.resize(self.W, 2 * self.PAD + (34 if title else 0) + self.ROW * len(self.rows))
        if fresh:
            g = QGuiApplication.primaryScreen().availableGeometry()
            self.move(g.right() - self.width() - 28, g.top() + 28)
        self.setAccessibleDescription(text)
        self.born = time.monotonic()
        self.show()
        self.raise_()
        self.timer.start()

    def _tick(self) -> None:
        self.update()
        if time.monotonic() - self.born > 0.25 + 0.05 * len(self.rows) + 0.3:
            self.timer.stop()

    def paintEvent(self, _) -> None:
        p, age = QPainter(self), time.monotonic() - self.born
        p.setRenderHint(QPainter.Antialiasing)
        box, path = QRectF(self.rect()).adjusted(1, 1, -1, -1), QPainterPath()
        path.addRoundedRect(box, 18, 18)
        p.fillPath(path, INK)
        p.setPen(QPen(QColor(SKY.red(), SKY.green(), SKY.blue(), 110), 1.2))
        p.drawPath(path)
        y = self.PAD
        if self.title:
            p.setFont(self.font_title)
            p.setPen(PAPER)
            p.drawText(QRectF(self.PAD, y - 4, self.W - 2 * self.PAD - 18, 28), Qt.AlignVCenter,
                       QFontMetrics(self.font_title).elidedText(self.title, Qt.ElideRight, self.W - 2 * self.PAD - 18))
            y += 34
        p.setPen(QPen(DIM, 1.6))
        c = QPointF(self.W - 24, 24)
        p.drawLine(c + QPointF(-4, -4), c + QPointF(4, 4))
        p.drawLine(c + QPointF(-4, 4), c + QPointF(4, -4))
        p.setFont(self.font_row)
        for i, row in enumerate(self.rows):  # rows arrive one after another
            k = max(0.0, min(1.0, (age - 0.05 * i) / 0.25))
            p.setOpacity(k)
            p.setPen(PAPER)
            p.drawText(QRectF(self.PAD, y + self.ROW * i + 6 * (1 - k), self.W - 2 * self.PAD, self.ROW), Qt.AlignVCenter, row)

    def mousePressEvent(self, e) -> None:
        if e.position().x() > self.W - 42 and e.position().y() < 42:
            self.hide()
        else:
            self.grab_at = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e) -> None:
        if self.grab_at is not None:
            self.move(e.globalPosition().toPoint() - self.grab_at)

    def mouseReleaseEvent(self, _) -> None:
        self.grab_at = None


class Glow(QWidget):
    """Full-screen, click-through. A lit screen edge means Wingsuit has the controls."""

    def __init__(self) -> None:
        super().__init__(None, BASE | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setGeometry(QGuiApplication.primaryScreen().geometry())
        self.ping: tuple[QPointF, float] | None = None
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def showEvent(self, e) -> None:
        _hide_from_capture(self)

    def point(self, x: int, y: int) -> None:
        r = self.devicePixelRatioF()
        g = QGuiApplication.primaryScreen().geometry()
        self.ping = (QPointF(x / r - g.x(), y / r - g.y()), time.monotonic())
        self.timer.start()

    def _area(self) -> QRectF:
        c = self.ping[0]
        return QRectF(c.x() - 45, c.y() - 45, 90, 90)

    def _tick(self) -> None:
        if self.ping is None:
            self.timer.stop()
            return
        self.update(self._area().toAlignedRect())
        if time.monotonic() - self.ping[1] > 0.5:
            self.ping = None

    def paintEvent(self, e) -> None:
        p = QPainter(self)
        w, h, d = self.width(), self.height(), 16
        clear = QColor(FLARE.red(), FLARE.green(), FLARE.blue(), 0)
        lit = QColor(FLARE.red(), FLARE.green(), FLARE.blue(), 120)
        for rect, a, b in ((QRectF(0, 0, w, d), (0, 0), (0, d)), (QRectF(0, h - d, w, d), (0, h), (0, h - d)),
                           (QRectF(0, 0, d, h), (0, 0), (d, 0)), (QRectF(w - d, 0, d, h), (w, 0), (w - d, 0))):
            if e.rect().intersects(rect.toAlignedRect()):
                g = QLinearGradient(QPointF(*a), QPointF(*b))
                g.setColorAt(0, lit)
                g.setColorAt(1, clear)
                p.fillRect(rect, g)
        if self.ping:
            c, t0 = self.ping
            k = min(1.0, (time.monotonic() - t0) / 0.45)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(FLARE.red(), FLARE.green(), FLARE.blue(), round(255 * (1 - k))), 3))
            r = 8 + 28 * (1 - (1 - k) ** 3)
            p.drawEllipse(c, r, r)
