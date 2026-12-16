"""The JSON channel of an open Craft app: finding it, proving who is who, and sending commands.

The app publishes its port and token in its settings folder while it accepts connections. Both
sides prove they hold the token, and the token itself is never sent.
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import socket
import time
import tomllib
import uuid
from pathlib import Path
from typing import Any, Callable

from .. import control

IDLE = 20  # the app hangs up after 30 quiet seconds
REPLY_SECONDS = 65  # the app itself gives up after 60
MAX_REPLY = 8 * 1024 * 1024


class CraftError(Exception):
    """The app can't be reached or said no. The message is for the user."""


class Refused(CraftError):
    """The app answered, and the answer was no. Nothing changed."""


class Channel:
    """how: "challenge" proves we know the token without sending it. Older releases want the token
    itself, once ("token") or with every line ("each"); then the caller has checked who is listening."""

    def __init__(self, port: int, token: str, label: str, how: str = "challenge") -> None:
        self._token, self._label, self._how = token.strip().lower().encode(), label, how
        self._n, self._buffer, self.used = 0, b"", time.monotonic()
        try:
            self._sock = socket.create_connection(("127.0.0.1", port), 2)
        except OSError:
            raise CraftError("it isn't answering") from None
        self._sock.settimeout(0.05)
        try:
            self._sign_in()
        except BaseException:
            self.close()
            raise

    def _proof(self, who: str, ours: str, theirs: str) -> str:
        return hmac.new(self._token, f"{self._label} {who}\n{ours}\n{theirs}".encode(), hashlib.sha256).hexdigest()

    def _sign_in(self) -> None:
        if self._how == "each":
            return
        if self._how == "token":
            self.call("auth", {"token": self._token.decode()}, limit=5)
            return
        ours = secrets.token_hex(32)
        hello = self.call("auth.challenge", {"clientNonce": ours}, limit=5)
        theirs = str(hello.get("serverNonce", "")) if isinstance(hello, dict) else ""
        if not theirs or not hmac.compare_digest(self._proof("server", ours, theirs), str(hello.get("serverProof", ""))):
            raise CraftError("something else is answering on its port, so I stopped")
        self.call("auth", {"proof": self._proof("client", ours, theirs)}, limit=5)

    def call(self, method: str, params: dict | None = None, alive: Callable[[], None] = lambda: None,
             limit: float = REPLY_SECONDS) -> Any:
        """One request and its answer. `alive` may raise to stop waiting. Nothing is ever sent twice."""
        self._n += 1
        ask = {"id": self._n, "method": method, "params": params or {}}
        if self._how == "each":
            ask["token"] = self._token.decode()
        line = json.dumps(ask) + "\n"
        try:
            self._sock.settimeout(5)
            self._sock.sendall(line.encode())
            self._sock.settimeout(0.05)
            reply = self._reply(alive, time.monotonic() + limit)
        except OSError:
            self.close()
            raise CraftError("the connection broke, so check the picture before you try again") from None
        except BaseException:
            self.close()  # a late answer must not be taken for the next one
            raise
        self.used = time.monotonic()
        if not reply.get("ok"):
            raise Refused(str(reply.get("error") or "it said no"))
        return reply.get("result")

    def _reply(self, alive: Callable[[], None], end: float) -> dict:
        while True:
            while b"\n" in self._buffer:
                line, self._buffer = self._buffer.split(b"\n", 1)
                try:
                    reply = json.loads(line)
                except ValueError:
                    raise OSError("not JSON") from None
                if isinstance(reply, dict) and reply.get("id") == self._n:
                    return reply
            alive()
            if time.monotonic() > end or len(self._buffer) > MAX_REPLY:
                raise OSError("no reply")
            try:
                data = self._sock.recv(65536)
            except TimeoutError:
                continue
            if not data:
                raise OSError("closed")
            self._buffer += data

    @property
    def stale(self) -> bool:
        return self._sock.fileno() < 0 or time.monotonic() - self.used > IDLE

    def close(self) -> None:
        self._sock.close()


# ------------------------------------------------------------ finding the app

def window_pid(exe: str) -> int:
    """The process behind the app's window: the one in front, else any. 0 when it isn't open."""
    front = control.foreground()
    if front and control.exe_of(front) == exe:
        return control.pid_of(front)
    return next((control.pid_of(w["hwnd"]) for w in control.windows() if control.exe_of(w["hwnd"]) == exe), 0)


def settings_dir(program: str, name: str) -> Path:
    """Where this copy of the app keeps its settings. A portable copy keeps them beside itself."""
    here = Path(program).parent
    if program and (here / "portable.txt").exists():
        return here / f"{name}Data"
    return Path(os.environ["APPDATA"]) / name.capitalize()


def published(folder: Path, pid: int) -> tuple[int, str] | None:
    """Port and token of the window with this process id, or None when it accepts nobody."""
    try:
        info = json.loads((folder / "agent-connection.json").read_text("utf-8"))
        if info["version"] != 1 or info["pid"] != pid:  # left behind by a crash, or another window's
            return None
        return int(info["port"]), Path(info["tokenFile"]).read_text("utf-8")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def launcher_decides() -> bool:
    """The suite's own switch is in charge, so the app's setting means nothing."""
    try:
        flags = tomllib.loads((Path(os.environ["LOCALAPPDATA"]) / "ArtCraft" / "flags.toml").read_text("utf-8"))
        return flags.get("flags", {}).get("AI-MCP") is True
    except (OSError, ValueError, KeyError, AttributeError):
        return False


def accepts(folder: Path) -> bool:
    """Whether the app is set to accept connections when it is open."""
    try:
        part = tomllib.loads((folder / "config.toml").read_text("utf-8")).get("integrations", {})
        return part.get("connectAgents") is True and part.get("allowAgentControl", True) is True
    except (OSError, ValueError, AttributeError):
        return False


def set_accepts(folder: Path, on: bool) -> None:
    """Change that one setting. The app must be closed, or it would write its own copy back."""
    path = folder / "config.toml"
    try:
        text = path.read_bytes().decode("utf-8")
        before = tomllib.loads(text)
    except FileNotFoundError:
        raise CraftError("open it once and close it again first, so that it has settings") from None
    except (OSError, ValueError):
        raise CraftError("I can't read its settings file, so I left it alone") from None
    if on and before.get("integrations", {}).get("allowAgentControl") is False:
        raise CraftError("“Allow Agent Control” is off in its Preferences. Turn that on first")
    value = "true" if on else "false"
    nl = "\r\n" if "\r\n" in text else "\n"
    head = re.search(r"(?m)^\[integrations\][ \t]*\r?$\n?", text)
    if not head:
        new = text.rstrip() + f"{nl}{nl}[integrations]{nl}connectAgents = {value}{nl}"
    else:
        after = re.search(r"(?m)^\[", text[head.end():])
        end = head.end() + after.start() if after else len(text)
        part, n = re.subn(r"(?m)^connectAgents[ \t]*=[^\r\n]*", f"connectAgents = {value}", text[head.end():end])
        new = text[:head.end()] + ("" if n else f"connectAgents = {value}{nl}") + part + text[end:]
    want = {**before, "integrations": {**before.get("integrations", {}), "connectAgents": on}}
    try:
        good = tomllib.loads(new) == want
    except ValueError:
        good = False
    if not good:
        raise CraftError("its settings file looks different from what I expect, so I left it alone")
    backup, fresh = path.with_name("config.toml.before-wingsuit"), path.with_name("config.toml.wingsuit-new")
    try:
        if not backup.exists():
            shutil.copy2(path, backup)
        fresh.write_bytes(new.encode("utf-8"))
        os.replace(fresh, path)
    except OSError as e:
        raise CraftError(f"I couldn't write its settings: {e}") from None


# -------------------------------------------------------------------- files

_FOLDERS = {"desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
            "downloads": "374DE290-123F-4565-9164-39C4925E467B", "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB"}


def folder(name: str) -> Path:
    """Desktop and friends, wherever Windows really keeps them. OneDrive often moves them."""
    out = ctypes.c_wchar_p()
    guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(_FOLDERS[name]).bytes_le)
    if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out)):
        raise CraftError(f"I can't find your {name} folder")
    try:
        return Path(out.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def agent_folder(settings: Path, name: str, key: str) -> Path:
    """The one folder the app lets us save in (writeRoot) or open from (readRoot)."""
    try:
        own = tomllib.loads((settings / "config.toml").read_text("utf-8")).get("integrations", {}).get(key)
    except (OSError, ValueError, AttributeError):
        own = ""
    return Path(own.strip()) if own and own.strip() else folder("documents") / "ArtCraft" / "Agents" / name


def free_name(where: Path, stem: str, ending: str) -> Path:
    path, n = where / f"{stem}.{ending}", 2
    while path.exists():
        path, n = where / f"{stem} {n}.{ending}", n + 1
    return path


def move_new(src: Path, where: Path, stem: str, ending: str) -> Path:
    """Move a file without ever replacing one, even one that appears at the last moment."""
    while True:
        target = free_name(where, stem, ending)
        try:
            with open(target, "xb") as out:
                try:
                    with open(src, "rb") as f:
                        shutil.copyfileobj(f, out)
                except BaseException:
                    out.close()
                    target.unlink(missing_ok=True)
                    raise
        except FileExistsError:
            continue
        src.unlink(missing_ok=True)
        return target


def replace_file(src: Path, target: Path) -> Path:
    """Put the new file in place of the old one in a single step, so a failure keeps the old one."""
    beside = free_name(target.parent, f"{target.stem} (new)", target.suffix[1:])
    try:
        shutil.copyfile(src, beside)
        os.replace(beside, target)
    finally:
        beside.unlink(missing_ok=True)
    src.unlink(missing_ok=True)
    return target
