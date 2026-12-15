"""The pill at the bottom of the screen, and the glow shown while Wingsuit is in control.

Neither window ever takes focus, and both are hidden from screenshots so Claude
never sees or clicks its own interface.
"""
from __future__ import annotations

import ctypes
import math
import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

INK, PAPER, DIM = QColor(17, 21, 28, 238), QColor(240, 243, 247), QColor(146, 156, 170)
SKY, FLARE, STOP_RED, GRASS = QColor(108, 190, 255), QColor(255, 170, 72), QColor(255, 104, 92), QColor(112, 214, 150)
TINT = {"idle": DIM, "listening": SKY, "thinking": SKY, "acting": FLARE, "confirm": FLARE, "done": GRASS, "error": STOP_RED}
BASE = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)


def _hide_from_capture(w: QWidget) -> None:
    if not os.environ.get("WINGSUIT_SHOW_IN_CAPTURE"):
        ctypes.windll.user32.SetWindowDisplayAffinity(int(w.winId()), 0x11)


class Pill(QWidget):
    answered = Signal(bool)
    clicked = Signal()
    menu_wanted = Signal(object)

    W, H = 560, 60

    def __init__(self) -> None:
        super().__init__(None, BASE)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.state, self.text, self.hint = "idle", "", ""
        self.levels = [0.0] * 5
        self.level = 0.0
        self.hands_free = False
        self.w_now, self.h_now = 150.0, 36.0
        self.until = 0.0
        self.font_main = QFont("Segoe UI Variable Text", 11)
        self.font_main.setStyleHint(QFont.SansSerif)
        self.font_small = QFont("Segoe UI", 9)
        self.yes, self.no = QRectF(), QRectF()
        self.timer = QTimer(self, interval=16, timeout=self._tick)
        self.resize(self.W + 40, 260)
        self._place()
        QGuiApplication.primaryScreen().availableGeometryChanged.connect(self._place)
        self.setAccessibleName("Wingsuit")

    def showEvent(self, e) -> None:
        _hide_from_capture(self)

    def _place(self, *_) -> None:
        g = QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.center().x() - self.width() // 2, g.bottom() - self.height() - 10)

    def set(self, state: str, text: str = "", hold: float = 0.0) -> None:
        self.state, self.text = state, text
        self.until = time.monotonic() + hold if hold else 0.0
        if not self.timer.isActive():
            self.timer.start()
        self.update()

    def set_level(self, rms: float) -> None:
        self.level = min(1.0, math.sqrt(max(rms, 0)) * 3.2)

    # -------------------------------------------------------------- layout

    def _lines(self, width: int) -> list[str]:
        fm, lines = QFontMetrics(self.font_main), []
        for para in self.text.split("\n"):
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
        return lines

    def _goal(self) -> tuple[float, float]:
        if self.state == "idle":
            return (172.0 if self.hands_free else 190.0), 34.0
        n = len(self._lines(self.W - 90)[:6]) if self.text else 1
        widest = max((QFontMetrics(self.font_main).horizontalAdvance(s) for s in self._lines(self.W - 90)), default=0)
        w = max(230.0, min(float(self.W), widest + 92.0))
        h = 46.0 + 21 * (max(1, min(n, 6)) - 1)
        if self.state == "confirm":
            return max(w, 380.0), h + 50
        return w, h

    def _tick(self) -> None:
        if self.until and time.monotonic() > self.until:
            self.state, self.text, self.until = "idle", "", 0.0
        gw, gh = self._goal()
        self.w_now += (gw - self.w_now) * 0.32
        self.h_now += (gh - self.h_now) * 0.32
        now = time.monotonic()
        for i in range(5):
            if self.state == "listening":
                want = 0.16 + self.level * (0.65 + 0.35 * math.sin(now * 11 + i * 1.9))
            elif self.state == "thinking":
                want = 0.2 + 0.5 * max(0.0, math.sin(now * 6 - i * 0.8))
            else:
                want = 0.16
            self.levels[i] += (want - self.levels[i]) * 0.4
        self.update()
        if self.state == "idle" and abs(gw - self.w_now) < 0.5 and abs(gh - self.h_now) < 0.5:
            self.timer.stop()  # no CPU while resting

    # ------------------------------------------------------------- drawing

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        tint = TINT[self.state]
        box = QRectF((self.width() - self.w_now) / 2, self.height() - self.h_now - 8, self.w_now, self.h_now)
        radius = min(23.0, self.h_now / 2)
        path = QPainterPath()
        path.addRoundedRect(box, radius, radius)
        p.setOpacity(0.72 if self.state == "idle" else 1.0)
        p.fillPath(path, INK)
        p.setPen(QPen(QColor(tint.red(), tint.green(), tint.blue(), 70 if self.state == "idle" else 190), 1.4))
        p.drawPath(path)
        if self.state == "idle":
            p.setPen(Qt.NoPen)
            p.setBrush(SKY if self.hands_free else DIM)
            p.drawEllipse(QPointF(box.left() + 18, box.center().y()), 3.5, 3.5)
            p.setPen(PAPER)
            p.setFont(self.font_small)
            p.drawText(box.adjusted(30, 0, -12, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       "Say “Wingsuit…”" if self.hands_free else "Hold right Ctrl to talk")
            return
        mid = box.top() + 23
        p.setPen(Qt.NoPen)
        p.setBrush(tint)
        for i, lv in enumerate(self.levels):
            h = 4 + 20 * max(0.0, min(lv, 1.0))
            p.drawRoundedRect(QRectF(box.left() + 20 + i * 6.5, mid - h / 2, 3.2, h), 1.6, 1.6)
        p.setFont(self.font_main)
        p.setPen(PAPER if self.text else DIM)
        placeholder = {"listening": "Listening", "thinking": "Thinking", "acting": "Working"}.get(self.state, "")
        lines = self._lines(self.W - 90) if self.text else [placeholder]
        if len(lines) > 6:
            # While talking the newest words matter; otherwise the beginning does.
            lines = lines[-6:] if self.state == "listening" else lines[:5] + [lines[5] + " …"]
        for i, s in enumerate(lines):
            p.drawText(QRectF(box.left() + 64, mid - 12 + i * 21, box.width() - 78, 24), Qt.AlignVCenter | Qt.AlignLeft, s)
        self.yes = self.no = QRectF()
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
        pos = e.position()
        if e.button() == Qt.RightButton:
            self.menu_wanted.emit(e.globalPosition().toPoint())
        elif self.state == "confirm":
            if self.yes.contains(pos):
                self.answered.emit(True)
            elif self.no.contains(pos):
                self.answered.emit(False)
        else:
            self.clicked.emit()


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
