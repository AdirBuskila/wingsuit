"""The overlay stays over ordinary windows. Uses two tiny windows of its own."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from wingsuit import overlay


@pytest.fixture
def pair():
    app = QApplication.instance() or QApplication([])
    if app.platformName() != "windows":
        pytest.skip("needs real windows")
    plain = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    flyer = QWidget(None, overlay.BASE)
    for w in (plain, flyer):
        w.setAttribute(Qt.WA_ShowWithoutActivating)
        w.setGeometry(0, 0, 8, 8)
        w.show()
    app.processEvents()
    yield flyer, int(flyer.winId()), int(plain.winId())
    flyer.close(), plain.close()


def test_comes_back_after_sinking(pair):
    flyer, top, plain = pair
    keeper = overlay.Float((flyer,))
    assert not overlay.sunk(top)
    overlay.user32.SetWindowPos(top, plain, 0, 0, 0, 0, 0x13)  # right behind an ordinary window
    assert overlay.sunk(top)
    keeper.check()
    assert not overlay.sunk(top)


def test_a_marked_window_is_raised_too(pair, monkeypatch):
    """Seen on a real PC: still marked as always on top, yet behind other windows."""
    calls = []
    monkeypatch.setattr(overlay, "user32", type("U", (), {"SetWindowPos": lambda *a: calls.append(a[2])})())
    overlay.lift(pair[1])
    assert calls == [-1, 0]


def test_leaves_the_order_alone_when_all_is_well(pair, monkeypatch):
    lifted = []
    monkeypatch.setattr(overlay, "lift", lifted.append)
    overlay.Float((pair[0],)).check()
    assert lifted == []
