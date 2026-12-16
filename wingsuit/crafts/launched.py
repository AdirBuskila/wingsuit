"""Craft apps whose releases have no "let agents in" switch yet: Wingsuit opens them itself.

They only accept a control connection that was asked for when they started (--control, plus a token
from whoever started them). So after the user's yes, "open FilmCraft" starts it with a fresh token that
goes by environment variable, never on the command line. A window opened any other way stays closed to us.
When a release does publish its own connection, that one is used instead.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import socket
import struct
import subprocess
from pathlib import Path

from .. import control
from .base import Craft
from .channel import CraftError, published


class Launched(Craft):
    SIGN_IN = "challenge"  # how its releases check our own token; see channel.Channel

    # ----------------------------------------------------------- what we keep

    @classmethod
    def _file(cls) -> Path:
        home = Path(os.environ.get("WINGSUIT_HOME") or Path.home() / ".wingsuit")
        return home / "crafts" / f"{cls.EXE}.json"

    @classmethod
    def _saved(cls) -> dict:
        try:
            d = json.loads(cls._file().read_text("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    @classmethod
    def _save(cls, **change) -> None:
        f = cls._file()
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            new = f.with_suffix(".new")
            new.write_text(json.dumps({**cls._saved(), **change}), "utf-8")
            os.replace(new, f)
        except OSError as e:
            raise CraftError(f"I couldn't save that: {e}") from None

    # ---------------------------------------------------------- the connection

    @classmethod
    def link(cls, where: Path, pid: int) -> tuple[int, str, str] | None:
        if found := published(where, pid):
            return *found, "challenge"
        d = cls._saved()
        port, token = d.get("port"), d.get("token")
        # Only the window itself may hold the port, or the token would go to a stranger.
        if d.get("on") is True and isinstance(port, int) and token and listener(port) == pid:
            return port, str(token), cls.SIGN_IN
        return None

    @classmethod
    def no_link(cls) -> str:
        if cls.connected():
            return f"{cls.NAME} was opened without me. Close it and say “open {cls.NAME}”"
        return super().no_link()

    @classmethod
    def connected(cls) -> bool:
        return cls._saved().get("on") is True

    @classmethod
    def connect(cls, on: bool) -> str:
        if on and not cls.program():
            raise CraftError(f"{cls.NAME} isn't installed yet")
        if not on:
            cls._save(on=False, port=None, token=None)
            return f"{cls.NAME} is disconnected"
        cls._save(on=True, program=cls.program())
        if cls.where()[1] and not cls.ready():
            return f"{cls.NAME} is connected. Close it once and say “open {cls.NAME}”"
        return f"{cls.NAME} is connected. Say “open {cls.NAME}”"

    @classmethod
    def consent(cls) -> str:
        return (f"{cls.NAME} only lets another program in when that program opened it. So from now on, “open {cls.NAME}” "
                "starts it with a key that Wingsuit makes fresh each time and keeps in your .wingsuit folder.\n\n"
                f"While {cls.NAME} is open, programs running under your Windows account could read that key and control it too. "
                "You can undo this from the same menu.")

    # ---------------------------------------------------------------- opening

    @classmethod
    def program(cls) -> str:
        """Its exe: the one that is open, else the installed one, else the one that was open when the user said yes."""
        pid = cls.where()[1]
        for path in (control.path_of(pid) if pid else "", cls.install_path(), cls._saved().get("program")):
            if path and Path(path).is_file() and Path(path).stem.lower() == cls.EXE:
                return str(path)
        return ""

    @classmethod
    def present(cls) -> bool:
        return bool(cls.program())

    @classmethod
    def start(cls, *files: str) -> None:
        """Open it so that we are let in. Only when it isn't open yet."""
        program = cls.program()
        if not program:
            raise CraftError(f"{cls.NAME} isn't installed")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        token = secrets.token_hex(32)
        cls._save(port=port, token=token)
        mine = re.compile(rf"{cls.EXE}_CONTROL_", re.I)
        env = {k: v for k, v in os.environ.items() if not mine.match(k)}
        env[f"{cls.EXE.upper()}_CONTROL_TOKEN"] = token
        try:
            subprocess.Popen([program, "--control", str(port), *files], env=env, cwd=str(Path(program).parent), close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        except OSError as e:
            raise CraftError(f"I couldn't start {cls.NAME}: {e}") from None

    @classmethod
    def opens(cls, name: str) -> bool:
        """"open ..." with this name means us: the user said yes, and it isn't open."""
        said = re.sub(r"[^a-z]", "", name.lower())
        return said == cls.EXE and cls.connected() and not cls.where()[1] and bool(cls.program())


def listener(port: int) -> int:
    """The process that listens on this port of this PC, or 0."""
    size = ctypes.c_ulong(0)
    ask = ctypes.windll.iphlpapi.GetExtendedTcpTable
    for _ in range(4):  # the table can grow between asking its size and reading it
        buf = ctypes.create_string_buffer(size.value or 1)
        code = ask(buf, ctypes.byref(size), False, socket.AF_INET, 3, 0)  # 3: listeners with their process
        if code != 122:  # too small
            break
    if code:
        return 0
    (n,), owners = struct.unpack_from("<I", buf), set()
    for i in range(n):
        _, addr, p, _, _, pid = struct.unpack_from("<6I", buf, 4 + i * 24)
        if socket.ntohs(p & 0xFFFF) == port and addr in (0, 0x0100007F):
            owners.add(pid)
    return owners.pop() if len(owners) == 1 else 0
