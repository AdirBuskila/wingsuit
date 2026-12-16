"""What every Craft app has in common: is it open, may we in, run a command, stop it, look at it.

An app is one subclass in its own module, listed in __init__.py. It brings its phrases (parse), its
reviewed commands (REVIEWED, ASKS, OURS), its tool for Claude (TOOL) and what it has open (describe).
Nothing outside the crafts folder knows an app by name.
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
import winreg
from pathlib import Path
from typing import Callable

from PIL import Image

from .. import control
from .channel import Channel, CraftError, Refused, accepts, launcher_decides, published, set_accepts, settings_dir, window_pid

PREVIEW = 1280  # pixels on the long side


class Craft:
    """The class answers what needs no connection. An instance holds one connection and the last request."""

    EXE = NAME = TESTED = LABEL = ""  # program, name on screen, version we tested, handshake label
    THING = "a file"  # what the user opens in it
    INVITE = "Let Wingsuit work in this app?"  # the question before connecting
    TOOL: dict = {}  # how Claude reaches it; the tool's name must be different for every app
    OURS: set[str] = set()  # our own commands, each a method _name(params)
    REVIEWED: set[str] = set()  # the app's commands that can be undone
    ASKS: dict[str, str] = {}  # allowed after a yes, with the question
    LOOK_AFTER: set[str] = set()  # Claude gets a picture after these

    def __init__(self) -> None:
        self.alive: Callable[[], None] = lambda: None  # raises when the user takes over
        self.tell: Callable[[bool, str], None] = lambda ok, said: None  # news after the request, such as a finished export; any thread
        self.shot: Path | None = None  # the last screenshot Wingsuit took
        self.shot_of = ""  # what it shows
        self._link: Channel | None = None
        self._pid = 0
        self._settings = Path()
        self._known: dict[str, dict] = {}

    # ------------------------------------------------- each app brings these

    @staticmethod
    def parse(text: str) -> list[dict] | None:
        """Steps for a sentence that needs no AI. Every part must be a known command, or none of it is."""
        return None

    @classmethod
    def judge(cls, command: str, params: dict) -> tuple[str, str]:
        """("allow", "confirm" or "block", and why) for one step."""
        if command in cls.ASKS:
            return "confirm", cls.ASKS[command]
        if command in cls.OURS or command in cls.REVIEWED:
            return "allow", ""
        return "block", f"{command or 'that'} is not on the list of reviewed {cls.NAME} commands"

    @staticmethod
    def label(command: str) -> str:
        """What the flyer shows while it happens."""
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", re.split(r"[._]", command)[-1]).capitalize()

    @staticmethod
    def clean(params: dict) -> dict:
        """Put right what Claude often gets slightly wrong."""
        return params

    @classmethod
    def arrange(cls, commands: list[dict]) -> list[dict]:
        """Claude's commands in the shape the app expects, before any of them is judged."""
        return commands

    def describe(self) -> str:
        """What is open, in a few lines, for Claude."""
        raise NotImplementedError

    def begin(self) -> None:
        """A new request starts."""

    def run(self, command: str, params: dict) -> tuple[str, object]:
        """Returns what was done, and the app's answer. The brakes have already said yes."""
        raise NotImplementedError

    def on_open(self) -> None:
        """Another window of the app than before: forget what was known about the old one."""

    # ------------------------------------------------- is it there, and open

    @classmethod
    def where(cls) -> tuple[Path, int]:
        """Its settings folder, and its process when a window is open."""
        pid = window_pid(cls.EXE)
        return settings_dir(control.path_of(pid) if pid else "", cls.NAME), pid

    @classmethod
    def link(cls, where: Path, pid: int) -> tuple[int, str, str] | None:
        """Port, token and way to sign in of the window with this process id, or None when it accepts nobody."""
        found = published(where, pid)
        return (*found, "challenge") if found else None

    @classmethod
    def no_link(cls) -> str:
        """What the user has to do when the open window accepts nobody."""
        if launcher_decides():
            return "Turn on “Let AI agents use Craft apps” in the ArtCraft Launcher"
        return f"I'm not connected to {cls.NAME}. Right-click the flyer and choose Connect {cls.NAME}"

    @classmethod
    def ready(cls) -> bool:
        """It is open and lets us in. Reads one small file, so it is cheap to ask."""
        where, pid = cls.where()
        return bool(pid and cls.link(where, pid))

    @classmethod
    def shut_out(cls) -> str:
        """Why we can't edit although the app is in front, or '' when that is not the case."""
        if control.exe_of(control.foreground()) != cls.EXE or cls.ready():
            return ""
        return f"Don't edit in {cls.NAME} by clicking or keys. Tell the user this: {cls.no_link()}."

    @classmethod
    def installed(cls) -> bool:
        return bool(cls.install_path())

    @classmethod
    def install_path(cls) -> str:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, rf"Software\{cls.NAME}") as k:
                    exe = Path(winreg.QueryValueEx(k, "InstallDir")[0]) / f"{cls.EXE}.exe"
                    if exe.exists():
                        return str(exe)
            except OSError:
                pass
        return ""

    @classmethod
    def present(cls) -> bool:
        """This PC has it, so the menu should offer it."""
        where, pid = cls.where()
        return bool(pid) or (where / "config.toml").exists() or cls.installed()

    @classmethod
    def connected(cls) -> bool:
        """Whether the setting is on, with the app open or closed."""
        return accepts(cls.where()[0])

    @classmethod
    def connect(cls, on: bool) -> str:
        """Turn the connection on or off in the app's settings. Only ever after the user's yes."""
        where, pid = cls.where()
        if pid:
            raise CraftError(f"Close {cls.NAME} first, then choose this again")
        if not (where / "config.toml").exists() and not cls.installed():
            raise CraftError(f"{cls.NAME} isn't installed yet")
        try:
            set_accepts(where, on)
        except CraftError as e:
            raise CraftError(f"{cls.NAME}: {e}") from None
        if on and launcher_decides():
            return "Almost there. Turn on “Let AI agents use Craft apps” in the ArtCraft Launcher"
        return f"{cls.NAME} is connected. Open {cls.THING} and talk" if on else f"{cls.NAME} is disconnected"

    @classmethod
    def opens(cls, name: str) -> bool:
        """Whether "open ..." with this name has to go through start()."""
        return False

    @classmethod
    def start(cls, *files: str) -> None:
        raise NotImplementedError

    @classmethod
    def consent(cls) -> str:
        """What saying yes changes, for the question before connecting."""
        return (f"This changes one setting in {cls.NAME} (connectAgents) and keeps a backup of its settings file.\n\n"
                f"While {cls.NAME} is open, programs running under your Windows account will then be able to control it. "
                "You can undo this from the same menu.")

    # ---------------------------------------------------------- connection

    @classmethod
    def plainly(cls, error: str) -> str:
        """The app's own error, in words for the user."""
        low = error.lower()
        if "modal" in low and "open" in low:
            return f"Close the dialog in {cls.NAME} first"
        if "no document" in low:
            return f"Open {cls.THING} in {cls.NAME} first"
        if "unknown command" in low:
            return f"This {cls.NAME} doesn't have that command. Wingsuit was tested with version {cls.TESTED}"
        return error[:400]

    def _channel(self) -> Channel:
        where, pid = self.where()
        if not pid:
            there = self.installed() or (where / "config.toml").exists()
            raise CraftError(f"Open {self.THING} in {self.NAME} first" if there else f"{self.NAME} isn't installed")
        if self._link and (self._link.stale or pid != self._pid):
            self._link.close()
            self._link = None
        if self._link:
            return self._link
        found = self.link(where, pid)
        if not found:
            raise CraftError(self.no_link())
        port, token, how = found
        try:
            link = Channel(port, token, self.LABEL, how)
        except CraftError as e:
            raise CraftError(f"I can't reach {self.NAME}: {e}") from None
        if pid != self._pid:
            self._known = {}
            self.on_open()
        self._link, self._pid, self._settings = link, pid, where
        return link

    def _call(self, method: str, params: dict | None = None):
        try:
            return self._channel().call(method, params, self.alive)
        except Refused as e:
            raise Refused(self.plainly(str(e))) from None

    def _engine(self, command: str, params: dict | None = None):
        """One of the app's commands. Slow ones run as a job, so that stopping can cancel them."""
        out = self._call("engine.execute", {"command": command, "params": params or {}, "wait": False})
        if not (isinstance(out, dict) and out.get("pending") and "job" in out):
            return out
        job = out["job"]
        try:
            while True:
                rows = self._call("jobs.list")
                rows = rows.get("jobs", []) if isinstance(rows, dict) else rows
                row = next((r for r in rows if r.get("id") == job), None)
                if row is None:
                    raise CraftError(f"{self.NAME} lost track of that edit, so check the result")
                if row.get("state") == "done":
                    return row.get("result")
                if row.get("state") in ("failed", "cancelled"):
                    raise Refused(self.plainly(str(row.get("error") or "the edit was cancelled")))
                self.alive()
                time.sleep(0.05)
        except CraftError:
            raise
        except BaseException:  # the user took over
            try:
                self._channel().call("jobs.cancel", {"job": job}, limit=2)
            except CraftError:
                pass
            raise

    def preview(self) -> str:
        """The app's own picture of its window as a base64 JPEG, whatever window is in front."""
        shot = base64.b64decode(self._call("ui.screenshot", {"focus": False})["base64"])
        out = io.BytesIO()
        with Image.open(io.BytesIO(shot)) as im:
            im.thumbnail((PREVIEW, PREVIEW))
            im.convert("RGB").save(out, "JPEG", quality=80)
        return base64.b64encode(out.getvalue()).decode()

    def find(self, word: str) -> str:
        """Parameter help, from the running app, for the commands we allow."""
        self._channel()
        if not self._known:
            self._known = {c["id"]: c for c in self._call("engine.commands")}
        hits = [c for i, c in self._known.items()
                if (i in self.REVIEWED or i in self.ASKS) and word.lower() in f"{i} {c.get('label')}".lower()]
        return "\n".join(f"{c['id']} {str(c.get('params'))[:900]}" for c in hits[:8]) or "nothing on the reviewed list matches"


def brief(out: object) -> str:
    """An app's answer, short enough for Claude."""
    return "" if out is None or isinstance(out, bool) else json.dumps(out, ensure_ascii=False)[:400]
