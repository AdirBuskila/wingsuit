import base64

import cv2
import numpy as np
import pytest

from wingsuit import capture


class Camera:
    def __init__(self, black):
        self.black, self.off = black, False

    def read(self):
        self.black -= 1
        if self.black >= 0:
            return True, np.zeros((72, 128, 3), np.uint8)
        return True, np.random.default_rng(1).integers(0, 255, (72, 128, 3), np.uint8)

    def release(self):
        self.off = True


def test_webcam_waits_for_a_real_picture(monkeypatch):
    cam = Camera(black=30)
    monkeypatch.setattr(capture, "_open_camera", lambda: cam)
    img = cv2.imdecode(np.frombuffer(base64.b64decode(capture.webcam()), np.uint8), 1)
    assert img.mean() > 50 and cam.off


def test_webcam_says_so_when_it_stays_black(monkeypatch):
    cam, now = Camera(black=10**9), iter(range(100))
    monkeypatch.setattr(capture, "_open_camera", lambda: cam)
    monkeypatch.setattr(capture.time, "monotonic", lambda: next(now))
    with pytest.raises(OSError, match="blank"):
        capture.webcam()
    assert cam.off


@pytest.mark.parametrize("name, real", [("USB2.0 HD UVC WebCam", True), ("OBS Virtual Camera", False),
                                        ("USB2.0 IR UVC WebCam", False)])
def test_only_real_cameras_are_used(name, real):
    assert bool(capture._NOT_A_CAMERA.search(name)) != real
