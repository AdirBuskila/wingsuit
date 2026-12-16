"""The flyer on a fake clock, never shown on the screen."""
import math

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

from wingsuit import overlay


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 100.0

        def monotonic(self):
            return self.now

    c = Clock()
    monkeypatch.setattr(overlay, "time", c)
    return c


@pytest.fixture(params=["3d", "still"])
def flyer(request, clock, monkeypatch):
    app = QApplication.instance() or QApplication([])
    if request.param == "still":
        monkeypatch.setattr(overlay, "_renderer", lambda: None)
    monkeypatch.setattr(overlay, "_wants_calm", lambda: False)
    f = overlay.Flyer()
    f.timer.stop()
    f.clock, f.app = clock, app
    if request.param == "3d" and f.pen is None:
        pytest.skip("no OpenGL 3.3 on this machine")
    return f


def run(f, seconds):
    for _ in range(round(seconds * 60)):
        f.clock.now += 1 / 60
        f._tick()


def solid(f):
    """How many of the flyer's pixels are fully painted."""
    img = f.grab().toImage()
    return sum(img.pixelColor(x, y).alpha() > 250 for x in range(0, img.width(), 3) for y in range(0, img.height(), 3))


def test_it_draws_a_flyer_in_every_state(flyer):
    for state in ("idle", "listening", "thinking", "acting", "confirm", "done", "error"):
        flyer.set(state)
        run(flyer, 0.8)
        assert solid(flyer) > 60, state


def test_the_head_lands_on_the_target(flyer):
    run(flyer, 2)
    x, y = flyer.perch.x() + 600, flyer.perch.y() + 400
    flyer.set("acting")
    flyer.fly_to(x, y)
    run(flyer, 1.2)
    lean, reach = math.radians(flyer.tilt), 0.85 * flyer.size_now / 2
    tip = flyer.at + QPointF(math.sin(lean) * reach, -math.cos(lean) * reach)
    assert math.hypot(tip.x() - x, tip.y() - y) < 10


def test_the_voice_travels_from_the_spine_to_the_wing_tips(flyer):
    run(flyer, 2)
    flyer.set("listening")
    run(flyer, 0.6)
    flyer.level = 0.9
    run(flyer, 0.1)
    assert flyer.lit[0] > 0.5 > flyer.lit[4]
    run(flyer, 0.4)
    assert flyer.lit[4] > 0.5


def test_a_finished_job_is_one_full_roll(flyer):
    run(flyer, 2)
    flyer.set("acting")
    flyer.set("done")
    turns = []
    for _ in range(60):
        run(flyer, 1 / 60)
        turns.append(flyer._roll())
    assert max(turns) > 350 and turns[-1] == 0.0


def test_a_lost_graphics_driver_falls_back_to_the_still_flyer(flyer):
    if flyer.pen is None:
        return

    def gone(*_):
        raise RuntimeError("context lost")

    flyer.pen.draw = gone
    run(flyer, 1)
    assert solid(flyer) > 60
    assert flyer.pen is None
