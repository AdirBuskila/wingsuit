"""Hands: mouse, keyboard, windows, apps, volume. Win32 through ctypes, no hooks.

Nothing here decides whether an action is allowed; see safety.py and actions.py.
"""
from __future__ import annotations

import contextlib
import ctypes as C
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes as W
from pathlib import Path
from typing import Callable

from rapidfuzz import fuzz, process as rf

user32 = C.WinDLL("user32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
dwmapi = C.WinDLL("dwmapi")

sys.coinit_flags = 0  # comtypes reads this on import: multithreaded COM


def com_init() -> None:
    """Join the multithreaded COM apartment. Safe to call again on the same thread."""
    import comtypes
    try:
        comtypes.CoInitializeEx(0)
    except OSError:
        pass  # this thread already chose a mode, which works too


# ---------------------------------------------------------------- raw input

ULONG_PTR = C.c_size_t


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(C.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _U)]


user32.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
user32.SendInput.restype = W.UINT
user32.GetForegroundWindow.restype = W.HWND
user32.GetAsyncKeyState.restype = C.c_short
user32.GetWindow.restype = W.HWND
user32.GetWindow.argtypes = [W.HWND, W.UINT]
user32.VkKeyScanW.restype = C.c_short
user32.VkKeyScanW.argtypes = [W.WCHAR]

KEYUP, EXTENDED, UNICODE = 0x2, 0x1, 0x4


class InputBlocked(RuntimeError):
    """Windows refused our input, usually because an administrator window is in front."""


TALK_KEY = 0xA3  # right Ctrl


def wait_talk_key() -> None:
    """The user may hold right Ctrl to speak while we work. A key typed then would be a shortcut."""
    while key_down(TALK_KEY):
        time.sleep(0.01)


def _send(items: list[INPUT]) -> None:
    wait_talk_key()
    if not items:
        return
    if items[0].type == 0:
        ghost.on()
    arr = (INPUT * len(items))(*items)
    if user32.SendInput(len(items), arr, C.sizeof(INPUT)) != len(items):
        raise InputBlocked("Windows blocked the input (is an administrator window in front?)")


def _key(vk: int, up: bool = False) -> INPUT:
    flags = (KEYUP if up else 0) | (EXTENDED if vk in _EXT else 0)
    i = INPUT(type=1)
    i.u.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
    return i


VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "printscreen": 0x2C, "capslock": 0x14, "menu": 0x5D, "plus": 0xBB, "minus": 0xBD,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0,
    "prevtrack": 0xB1, "playpause": 0xB3, "browserback": 0xA6, "browserforward": 0xA7,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
}
_EXT = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D,
        0xA6, 0xA7, 0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB3}


def parse_keys(combo: str) -> list[int]:
    """'ctrl+shift+t' -> virtual key codes. Raises ValueError on an unknown key."""
    out: list[int] = []
    for name in combo.lower().replace(" ", "").split("+"):
        if name in VK:
            vk = VK[name]
        elif len(name) == 1:
            vk = user32.VkKeyScanW(name) & 0xFF
            if vk == 0xFF:
                raise ValueError(f"unknown key {name!r}")
        else:
            raise ValueError(f"unknown key {name!r}")
        out.append(vk)
    return out


class Ghost:
    """Lets our own clicks fall through Wingsuit's windows. The flyer points at what is clicked, so it can be
    right on the spot: it would swallow the click, and take it for the user's own click on the flyer."""

    THROUGH, HOLD = 0x20, 0.25  # WS_EX_TRANSPARENT; seconds after our last move or click

    def __init__(self) -> None:
        self.windows: list[int] = []  # set by the app
        self.lock, self.until, self.active = threading.Lock(), 0.0, False

    def on(self) -> None:
        if not self.windows:
            return
        with self.lock:
            self.until = time.monotonic() + self.HOLD
            if self.active:
                return
            self.active = True
            self._set(True)
        threading.Thread(target=self._fade, name="ghost", daemon=True).start()

    def _fade(self) -> None:
        while True:
            time.sleep(max(0.0, self.until - time.monotonic()))
            with self.lock:
                if time.monotonic() >= self.until:
                    self._set(False)
                    self.active = False
                    return

    def _set(self, through: bool) -> None:
        for hwnd in self.windows:
            style = user32.GetWindowLongW(W.HWND(hwnd), -20)
            user32.SetWindowLongW(W.HWND(hwnd), -20, style | self.THROUGH if through else style & ~self.THROUGH)


ghost = Ghost()


class Pointer:
    """Remembers where we put the cursor, so any other position means the user moved it."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.expected: tuple[int, int] | None = None
        self.last_injected_esc = 0.0

    def place(self, x: int, y: int) -> None:
        ghost.on()
        with self.lock:
            user32.SetCursorPos(int(x), int(y))
            self.expected = cursor()  # Windows clamps to the screen edge

    def user_moved(self, slack: int = 25) -> bool:
        with self.lock:
            if self.expected is None:
                return False
            x, y = cursor()
            return abs(x - self.expected[0]) > slack or abs(y - self.expected[1]) > slack

    def arm(self) -> None:
        with self.lock:
            self.expected = cursor()

    def disarm(self) -> None:
        with self.lock:
            self.expected = None


pointer = Pointer()


veil: Callable[[bool], None] = lambda on: None  # set by the app: makes its overlay clear, or not


@contextlib.contextmanager
def unseen():
    """Keeps Wingsuit's own overlay out of a still picture. Windows 10 can't exclude see-through
    windows from capture, so they turn fully clear for a frame or two."""
    veil(True)
    try:
        C.windll.dwmapi.DwmFlush()
        C.windll.dwmapi.DwmFlush()
        yield
    finally:
        veil(False)


def cursor() -> tuple[int, int]:
    p = W.POINT()
    user32.GetCursorPos(C.byref(p))
    return p.x, p.y


def key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def press(combo: str, times: int = 1) -> None:
    vks = parse_keys(combo)
    if 0x1B in vks:
        pointer.last_injected_esc = time.monotonic()
    for _ in range(max(1, min(times, 50))):
        _send([_key(v) for v in vks] + [_key(v, True) for v in reversed(vks)])
        if times > 1:
            time.sleep(0.01)


def type_text(text: str, abort: threading.Event | None = None, soft: bool = False) -> None:
    """Unicode typing, so it works for any language whatever the keyboard layout."""
    batch: list[INPUT] = []
    for n, ch in enumerate(text.replace("\r\n", "\n")):
        if ch == "\n":
            enter = [_key(0x0D), _key(0x0D, True)]
            batch += [_key(0x10), *enter, _key(0x10, True)] if soft else enter
        elif ch == "\t":
            batch += [_key(0x09), _key(0x09, True)]
        else:
            raw = ch.encode("utf-16-le")
            for k in range(0, len(raw), 2):
                unit = int.from_bytes(raw[k:k + 2], "little")
                for up in (0, KEYUP):
                    i = INPUT(type=1)
                    i.u.ki = KEYBDINPUT(0, unit, UNICODE | up, 0, 0)
                    batch.append(i)
        if n % 24 == 23:
            wait_talk_key()
            if abort is not None and abort.is_set():
                return
            _send(batch)
            batch = []
            time.sleep(0.004)
    _send(batch)


def _mouse(flags: int, data: int = 0) -> INPUT:
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return i


def click(x: int, y: int, button: str = "left", count: int = 1) -> None:
    down, up = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}[button]
    pointer.place(x, y)
    time.sleep(0.012)  # let hover handlers see the cursor first
    _send([_mouse(down), _mouse(up)] * count)


def drag(x1: int, y1: int, x2: int, y2: int) -> None:
    pointer.place(x1, y1)
    time.sleep(0.03)
    _send([_mouse(0x2)])
    try:
        for s in range(1, 13):
            pointer.place(x1 + (x2 - x1) * s // 12, y1 + (y2 - y1) * s // 12)
            # SetCursorPos alone does not always produce WM_MOUSEMOVE during a drag
            _send([_mouse(0x1)])
            time.sleep(0.012)
    finally:
        _send([_mouse(0x4)])


def scroll(direction: str, amount: int = 5) -> None:
    amount = max(1, min(amount, 100))
    horiz = direction in ("left", "right")
    sign = 1 if direction in ("up", "right") else -1
    _send([_mouse(0x1000 if horiz else 0x800, sign * 120 * amount)])


def glide(direction: str, delta: int) -> None:
    """A fraction of a wheel notch (120), for smooth scrolling."""
    horiz = direction in ("left", "right")
    sign = 1 if direction in ("up", "right") else -1
    _send([_mouse(0x1000 if horiz else 0x800, sign * delta)])


# ------------------------------------------------------------------ windows

_ENUM = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)


def title_of(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = C.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def class_of(hwnd: int) -> str:
    buf = C.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def pid_of(hwnd: int) -> int:
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value


kernel32.OpenProcess.restype = W.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
kernel32.CloseHandle.argtypes = [W.HANDLE]


def path_of(pid: int) -> str:
    """Full path of a running program, or '' when Windows will not say."""
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf, n = C.create_unicode_buffer(520), W.DWORD(520)
        return buf.value if kernel32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n)) else ""
    finally:
        kernel32.CloseHandle(h)


def exe_of(hwnd: int) -> str:
    """Lower-case program name without .exe, or '' when Windows will not say."""
    return Path(path_of(pid_of(hwnd))).stem.lower()


def _cloaked(hwnd: int) -> bool:
    v = C.c_int(0)
    dwmapi.DwmGetWindowAttribute(W.HWND(hwnd), 14, C.byref(v), 4)
    return v.value != 0


def windows() -> list[dict]:
    """Windows the user would see in Alt+Tab, front to back."""
    out: list[dict] = []
    me = os.getpid()

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or pid_of(hwnd) == me:
            return True
        ex = user32.GetWindowLongW(hwnd, -20)
        if ex & 0x80 or (user32.GetWindow(hwnd, 4) and not ex & 0x40000):
            return True  # tool windows and owned dialogs
        t = title_of(hwnd)
        if t and class_of(hwnd) != "Progman" and not _cloaked(hwnd):
            out.append({"hwnd": hwnd, "title": t, "exe": exe_of(hwnd),
                        "min": bool(user32.IsIconic(hwnd))})
        return True

    user32.EnumWindows(_ENUM(cb), 0)
    return out


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def focus(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    if foreground() != hwnd:
        # Windows only lets the process that received the last input take the
        # foreground, so borrow the current foreground thread's input queue.
        cur, me = user32.GetWindowThreadProcessId(foreground(), None), kernel32.GetCurrentThreadId()
        user32.AttachThreadInput(me, cur, True)
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            user32.AttachThreadInput(me, cur, False)
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        if foreground() == hwnd:
            return True
        time.sleep(0.01)
    return False


def find_window(query: str, cutoff: int = 82) -> dict | None:
    q = query.lower().strip()
    best, score = None, 0.0
    for w in windows():
        title = w["title"].lower()
        app = title.rsplit(" - ", 1)[-1]
        s = max(fuzz.ratio(q, w["exe"]), fuzz.ratio(q, app),
                100 if q == title else 0,
                92 if len(q) >= 4 and f" {q} " in f" {title} " else 0)
        if s > score:
            best, score = w, s
    return best if score >= cutoff else None


def window_op(op: str, hwnd: int | None = None) -> None:
    hwnd = hwnd or foreground()
    if op == "close":
        user32.PostMessageW(W.HWND(hwnd), 0x10, 0, 0)
    else:
        user32.ShowWindow(W.HWND(hwnd), {"minimize": 6, "maximize": 3, "restore": 9}[op])


# --------------------------------------------------------------------- apps

class Apps:
    """Start menu index. Cached on disk because Windows takes over a second to list it."""

    ALIASES = {"chrome": "google chrome", "vs code": "visual studio code", "vscode": "visual studio code",
               "explorer": "file explorer", "files": "file explorer", "terminal": "windows powershell",
               "calc": "calculator", "edge": "microsoft edge", "word": "word", "settings": "settings"}

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self.apps: dict[str, str] = {}
        if cache.exists():
            try:
                self.apps = json.loads(cache.read_text("utf-8"))
            except ValueError:
                pass

    def refresh(self) -> None:
        cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
               "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True,
                           encoding="utf-8", creationflags=0x08000000, timeout=30)
        rows = json.loads(r.stdout)
        apps = {a["Name"].lower(): a["AppID"] for a in rows if not a["AppID"].startswith("http")}
        if apps:
            self.apps = apps
            self.cache.write_text(json.dumps(apps), "utf-8")

    def find(self, name: str, cutoff: int = 84) -> tuple[str, str] | None:
        q = name.lower().strip().removesuffix(" app").strip()
        q = self.ALIASES.get(q, q)
        if q in self.apps:
            return q, self.apps[q]
        starts = sorted((a for a in self.apps if a.startswith(q + " ") or a.endswith(" " + q)), key=len)
        if starts and len(q) >= 4 and not starts[0].startswith("uninstall"):
            return starts[0], self.apps[starts[0]]
        hit = rf.extractOne(q, list(self.apps), scorer=fuzz.ratio, score_cutoff=cutoff)
        return (hit[0], self.apps[hit[0]]) if hit else None

    @staticmethod
    def launch(app_id: str) -> None:
        os.startfile("shell:AppsFolder\\" + app_id)


def wait_new_foreground(before: int, timeout: float = 4.0, abort: threading.Event | None = None) -> bool:
    """Wait until a different window is in front and has a title."""
    end = time.monotonic() + timeout
    while time.monotonic() < end and not (abort and abort.is_set()):
        h = foreground()
        if h and h != before and title_of(h) and pid_of(h) != os.getpid():
            time.sleep(0.12)
            return True
        time.sleep(0.02)
    return False


# ------------------------------------------------------------------- volume

def _endpoint():
    com_init()
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def set_volume(level: int) -> None:
    _endpoint().SetMasterVolumeLevelScalar(max(0, min(level, 100)) / 100, None)


def change_volume(delta: int) -> int:
    ep = _endpoint()
    level = max(0, min(100, round(ep.GetMasterVolumeLevelScalar() * 100) + delta))
    ep.SetMasterVolumeLevelScalar(level / 100, None)
    return level


def set_mute(on: bool) -> None:
    _endpoint().SetMute(int(on), None)
