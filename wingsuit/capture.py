"""Screenshots, short screen recordings and the webcam. Files land in Pictures\\Wingsuit and on
the clipboard, so the next step can simply paste them into an email or a chat."""
from __future__ import annotations

import base64
import contextlib
import ctypes as C
import io
import re
import struct
import threading
import time
from pathlib import Path

from . import control

Rect = tuple[int, int, int, int]
u32, k32 = C.WinDLL("user32", use_last_error=True), C.WinDLL("kernel32", use_last_error=True)
k32.GlobalAlloc.restype = k32.GlobalLock.restype = C.c_void_p
k32.GlobalAlloc.argtypes = [C.c_uint, C.c_size_t]
k32.GlobalLock.argtypes = k32.GlobalUnlock.argtypes = k32.GlobalFree.argtypes = [C.c_void_p]
u32.SetClipboardData.argtypes = [C.c_uint, C.c_void_p]
u32.SetClipboardData.restype = u32.GetClipboardData.restype = C.c_void_p
k32.GlobalSize.argtypes, k32.GlobalSize.restype = [C.c_void_p], C.c_size_t
CF_DIB, CF_UNICODETEXT, CF_HDROP = 8, 13, 15


def _path(ext: str) -> Path:
    folder = Path.home() / "Pictures" / "Wingsuit"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{time.strftime('%Y-%m-%d %H.%M.%S')}-{time.monotonic_ns() // 1_000_000 % 1000:03}.{ext}"


def _box(rect: Rect | None, monitor: dict) -> dict:
    """The part of the rectangle that is on the main screen, with even sides for video."""
    l0, t0 = monitor["left"], monitor["top"]
    r0, b0 = l0 + monitor["width"], t0 + monitor["height"]
    l, t, r, b = rect or (l0, t0, r0, b0)
    l, t, r, b = max(l, l0), max(t, t0), min(r, r0), min(b, b0)
    if r - l < 16 or b - t < 16:
        raise OSError("that area is not on the main screen")
    return {"left": l, "top": t, "width": (r - l) // 2 * 2, "height": (b - t) // 2 * 2}


def shot(rect: Rect | None = None) -> Path:
    import mss
    from PIL import Image
    with mss.MSS() as s, control.unseen():
        raw = s.grab(_box(rect, s.monitors[1]))
    img, path = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), _path("png")
    img.save(path)
    buf = io.BytesIO()
    img.save(buf, "BMP")
    to_clipboard(path, buf.getvalue()[14:])
    return path


@contextlib.contextmanager
def camera_roll():
    """Gives a function that takes pictures of the screen quickly, as RGB arrays."""
    import mss
    import numpy as np
    with mss.MSS() as s:
        def grab(rect: Rect | None):
            m = s.monitors[1]
            box = m if rect is None else {"left": m["left"] + rect[0], "top": m["top"] + rect[1],
                                          "width": rect[2] - rect[0], "height": rect[3] - rect[1]}
            return np.asarray(s.grab(box))[:, :, 2::-1]
        yield grab


def grab():
    """The main screen as an RGB array, without our overlay."""
    with camera_roll() as take, control.unseen():
        return take(None).copy()


def record(rect: Rect | None, seconds: float, alive=lambda: None, fps: int = 20) -> Path:
    """H.264 in MP4, which plays in any browser, phone and mail app."""
    import av
    import mss
    import numpy as np
    path = _path("mp4")
    try:
        with mss.MSS() as s, av.open(str(path), "w", options={"movflags": "faststart"}) as out:
            box = _box(rect, s.monitors[1])
            v = out.add_stream("libx264", rate=fps, options={"preset": "ultrafast", "crf": "24"})
            v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = box["width"], box["height"], "yuv420p"
            t0, n, total = time.perf_counter(), 0, round(seconds * fps)
            while n < total:
                alive()
                frame = av.VideoFrame.from_ndarray(np.asarray(s.grab(box)), format="bgra")
                frame.pts = n
                out.mux(v.encode(frame))
                # Skip ahead when the PC is slow: the picture holds, the length stays right.
                n = max(n + 1, round((time.perf_counter() - t0) * fps))
                time.sleep(max(0.0, n / fps - (time.perf_counter() - t0)))
            out.mux(v.encode(None))
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    to_clipboard(path)
    return path


def to_clipboard(path: Path, dib: bytes = b"") -> None:
    """As a file, which email and chat apps attach on paste, and as a picture when there is one."""
    files = struct.pack("<5I", 20, 0, 0, 0, 1) + (str(path) + "\0\0").encode("utf-16-le")
    _put((CF_HDROP, files), (CF_DIB, dib))


@contextlib.contextmanager
def borrowed_clipboard():
    """Lets a paste use the clipboard, then puts back the files, picture or text that were there.
    Without this, pasting a long message would replace the screenshot meant to follow it."""
    kept = []
    if _open():
        try:
            for fmt in (CF_HDROP, CF_DIB, CF_UNICODETEXT):
                if not (u32.IsClipboardFormatAvailable(fmt) and (h := u32.GetClipboardData(fmt))):
                    continue
                if p := k32.GlobalLock(h):
                    kept.append((fmt, C.string_at(p, k32.GlobalSize(h))))
                    k32.GlobalUnlock(h)
        finally:
            u32.CloseClipboard()
    try:
        yield
    finally:
        if kept:
            time.sleep(0.15)  # the app reads the clipboard a moment after Ctrl+V
            _put(*kept)


def text_to_clipboard(text: str) -> None:
    _put((CF_UNICODETEXT, (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le")))


def _open() -> bool:
    for _ in range(20):
        if u32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _put(*formats: tuple[int, bytes]) -> None:
    if not _open():
        raise OSError("another app is holding the clipboard")
    try:
        u32.EmptyClipboard()
        for fmt, data in formats:
            if not data:
                continue
            h = k32.GlobalAlloc(0x42, len(data))
            C.memmove(k32.GlobalLock(h), data, len(data))
            k32.GlobalUnlock(h)
            if not u32.SetClipboardData(fmt, h):
                k32.GlobalFree(h)
    finally:
        u32.CloseClipboard()


_camera_lock = threading.Lock()


# Not cameras anyone holds things up to: OBS and friends, and the infrared one for sign-in.
_NOT_A_CAMERA = re.compile(r"virtual|\bobs\b|infrared|\bir\b", re.I)


def camera_names() -> list[str]:
    """DirectShow's list, in the order OpenCV numbers them."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from comtypes.automation import VARIANT

    def empty(n):
        return [COMMETHOD([], HRESULT, f"_unused{i}") for i in range(n)]

    class Bag(IUnknown):
        _iid_ = GUID("{55272A00-42CB-11CE-8135-00AA004BB851}")
        _methods_ = [COMMETHOD([], HRESULT, "Read", (["in"], C.c_wchar_p), (["in"], C.POINTER(VARIANT)), (["in"], C.c_void_p))]

    class Moniker(IUnknown):
        _iid_ = GUID("{0000000F-0000-0000-C000-000000000046}")
        _methods_ = empty(6) + [COMMETHOD([], HRESULT, "BindToStorage", (["in"], C.c_void_p), (["in"], C.c_void_p),
                                          (["in"], C.POINTER(GUID)), (["in"], C.POINTER(C.POINTER(Bag))))]

    class Monikers(IUnknown):
        _iid_ = GUID("{00000102-0000-0000-C000-000000000046}")
        _methods_ = [COMMETHOD([], HRESULT, "Next", (["in"], C.c_ulong), (["in"], C.POINTER(C.POINTER(Moniker))),
                               (["in"], C.c_void_p))]

    class Devices(IUnknown):
        _iid_ = GUID("{29840822-5B84-11D0-BD3B-00A0C911CE86}")
        _methods_ = [COMMETHOD([], HRESULT, "CreateClassEnumerator", (["in"], C.POINTER(GUID)),
                               (["in"], C.POINTER(C.POINTER(Monikers))), (["in"], C.c_ulong))]

    control.com_init()
    dev = comtypes.CoCreateInstance(GUID("{62BE5D10-60EB-11D0-BD3B-00A0C911CE86}"), Devices)
    each, names = C.POINTER(Monikers)(), []
    dev.CreateClassEnumerator(C.byref(GUID("{860BB310-5D01-11D0-BD3B-00A0C911CE86}")), C.byref(each), 0)
    while each:
        m, bag, name = C.POINTER(Moniker)(), C.POINTER(Bag)(), VARIANT()
        if each.Next(1, C.byref(m), None) != 0 or not m:
            break
        try:
            m.BindToStorage(None, None, C.byref(Bag._iid_), C.byref(bag))
            bag.Read("FriendlyName", C.byref(name), None)
            names.append(str(name.value))
        except OSError:
            names.append("")  # keep the numbering right
    return names


def _open_camera():
    import cv2
    try:
        names = camera_names()
    except OSError:
        names = [""] * 3
    for i in (i for i, n in enumerate(names) if not _NOT_A_CAMERA.search(n)):
        # Everything in one go: changing the size afterwards starts the camera a second time.
        cam = cv2.VideoCapture(i, cv2.CAP_DSHOW, [cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"),
                                                  cv2.CAP_PROP_FRAME_WIDTH, 1280, cv2.CAP_PROP_FRAME_HEIGHT, 720])
        if not cam.isOpened():
            cam = cv2.VideoCapture(i, cv2.CAP_DSHOW)
        if cam.isOpened() and all(cam.read()[0] for _ in range(3)):  # exposure needs a few frames to settle
            return cam
        cam.release()
    raise OSError("no working camera, or another app is using it. If its picture is on the screen, look at the window instead")


def camera_app(hwnd: int) -> bool:
    return control.title_of(hwnd).strip().lower() in ("camera", "windows camera") and \
        control.exe_of(hwnd) in ("applicationframehost", "windowscamera")


def webcam() -> str:
    """One sharp frame as base64 JPEG. The camera is on only for this call."""
    import cv2
    with _camera_lock:
        cam = _open_camera()
        try:
            frames, end = [], time.monotonic() + 4
            while len(frames) < 5 and time.monotonic() < end:
                ok, f = cam.read()
                if ok and f.std() > 4:  # a camera that just woke up sends black frames first
                    frames.append(f)
        finally:
            cam.release()
    if not frames:
        raise OSError("the camera is on but its picture is blank. Its cover may be closed, or its privacy key may be on")
    best = max(frames, key=lambda f: cv2.Laplacian(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    return base64.b64encode(cv2.imencode(".jpg", best, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()).decode()


def front_window() -> Rect:
    from .screen import window_rect
    return window_rect(control.foreground())
