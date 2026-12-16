"""What must hold for every Craft app, whichever are added."""
import json
import os
import socket
import threading

import pytest

from wingsuit import actions, crafts, reflex, safety
from wingsuit.actions import Hands
from wingsuit.crafts import channel, launched
from wingsuit.crafts.channel import CraftError
from wingsuit.screen import Snapshot

APPS = list(crafts.APPS.values())


def test_every_app_can_be_told_apart():
    for what in (lambda a: a.EXE, lambda a: a.NAME, lambda a: a.TOOL["name"]):
        assert len({what(a) for a in APPS}) == len(APPS)
    assert not {a.TOOL["name"] for a in APPS} & {"act", "look", "note"}
    assert all(crafts.by_tool(a.TOOL["name"]) is a for a in APPS) and crafts.by_tool("act") is None


@pytest.mark.parametrize("app", APPS)
def test_unknown_commands_are_refused(app):
    for command in ("", "app.quit", "file.closeAll", "no.such.thing"):
        assert safety.check({"do": "craft", "app": app.EXE, "command": command}, Snapshot(), None).kind == safety.BLOCK


@pytest.mark.parametrize("app", APPS)
def test_our_own_commands_exist_and_lists_do_not_overlap(app):
    assert not set(app.ASKS) & (app.OURS | app.REVIEWED)
    assert all(hasattr(app, f"_{c}") for c in app.OURS) and app.LOOK_AFTER <= app.OURS | app.REVIEWED


def test_a_step_without_a_known_app_never_runs():
    assert safety.check({"do": "craft", "command": "image.autoTone"}, Snapshot(), None).kind == safety.BLOCK
    assert not Hands(None, None, lambda w: True, lambda *a: None).run([{"do": "craft", "app": "paint", "command": "x"}], Snapshot()).ok


@pytest.mark.parametrize("app", APPS)
def test_everyday_sentences_still_work_in_front_of_every_app(app):
    for said, do in (("scroll down", "scroll"), ("press enter", "key")):
        got = reflex.parse(said, exe=app.EXE)
        assert got and got.steps[0]["do"] == do


# ------------------------------------------ apps that Wingsuit opens itself

class Film(launched.Launched):
    EXE, NAME, TESTED, LABEL = "filmy", "Filmy", "1.0", "x"
    THING, SIGN_IN, TOOL = "a project", "each", {"name": "filmy"}


@pytest.fixture
def film(tmp_path, monkeypatch):
    """Filmy installed but not open, and what it was started with."""
    exe = tmp_path / "filmy.exe"
    exe.write_bytes(b"")
    Film.started, Film.pid = [], 0
    monkeypatch.setattr(Film, "where", classmethod(lambda cls: (tmp_path, cls.pid)))
    monkeypatch.setattr(Film, "install_path", classmethod(lambda cls: str(exe)))
    monkeypatch.setattr(launched.control, "path_of", lambda pid: "")
    monkeypatch.setattr(launched.subprocess, "Popen", lambda args, env, **k: Film.started.append((args, env)))
    return Film


def serve(how, seen):
    """A server that answers one line at a time, for as long as the test runs."""
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        while True:
            try:
                c, _ = s.accept()
            except OSError:
                return
            with c, c.makefile("rwb") as f:
                for line in f:
                    seen.append(json.loads(line))
                    f.write(json.dumps({"id": seen[-1]["id"], "ok": True, "result": how}).encode() + b"\n")
                    f.flush()
    threading.Thread(target=run, daemon=True).start()
    return s


def test_it_is_only_opened_by_us_after_a_yes(film, monkeypatch):
    assert not film.opens("filmy") and not film.connected()
    assert "open Filmy" in film.connect(True) and film.opens("Filmy") and film.opens("film y")
    film.pid = 5  # opened by the user
    assert not film.opens("filmy") and not film.ready() and "opened without me" in film.no_link()
    film.pid = 0
    film.connect(False)
    assert not film.opens("filmy") and "Connect Filmy" in film.no_link()


def test_the_token_is_fresh_and_never_on_the_command_line(film, monkeypatch):
    monkeypatch.setenv("FILMY_CONTROL_PORT", "1")
    film.connect(True)
    film.start()
    film.start()
    (args, env), (_, again) = film.started
    token = env["FILMY_CONTROL_TOKEN"]
    assert len(token) == 64 and token not in " ".join(args) and token != again["FILMY_CONTROL_TOKEN"]
    assert args[1] == "--control" and "FILMY_CONTROL_PORT" not in env and film._saved()["token"] == again["FILMY_CONTROL_TOKEN"]


def test_the_token_goes_only_to_the_window_that_owns_the_port(film):
    seen = []
    with serve("hi", seen) as s:
        film.connect(True)
        film._save(port=s.getsockname()[1], token="ab" * 32)
        film.pid = os.getpid()
        assert film.ready() and film()._call("x") == "hi"
        assert [m["token"] for m in seen] == ["ab" * 32]
        film.pid = os.getpid() + 4  # another program took the port
        assert not film.ready()
        with pytest.raises(CraftError, match="opened without me"):
            film()._call("x")
        assert len(seen) == 1
        film.pid = os.getpid()
        film.connect(False)
        assert not film.ready()


def test_a_published_connection_comes_first(film, tmp_path):
    (tmp_path / "t").write_text("cd" * 32)
    (tmp_path / "agent-connection.json").write_text(json.dumps({"version": 1, "pid": 7, "port": 9, "tokenFile": str(tmp_path / "t")}))
    assert film.link(tmp_path, 7) == (9, "cd" * 32, "challenge") and film.link(tmp_path, 8) is None


def test_signing_in_with_the_token_once():
    seen = []
    with serve({}, seen) as s:
        channel.Channel(s.getsockname()[1], "ab" * 32, "x", "token").call("go")
    assert [(m["method"], "token" in m) for m in seen] == [("auth", False), ("go", False)] and seen[0]["params"] == {"token": "ab" * 32}


def test_saying_open_starts_it_our_way(film, monkeypatch):
    monkeypatch.setitem(crafts.APPS, "filmy", film)
    film.connect(True)
    c = actions.control
    monkeypatch.setattr(c, "find_window", lambda *a: None)
    monkeypatch.setattr(c, "windows", lambda: [])
    monkeypatch.setattr(c, "foreground", lambda: 1)
    monkeypatch.setattr(c, "wait_new_foreground", lambda *a: True)
    monkeypatch.setattr(c.pointer, "user_moved", lambda *a: False)
    eyes = type("Eyes", (), {"snapshot": lambda self, *a: Snapshot()})()
    apps = type("Apps", (), {"find": lambda self, n: None})()
    got = Hands(apps, eyes, lambda w: True, lambda *a: None).run([{"do": "open", "app": "filmy"}], Snapshot())
    assert got.done == ["opened Filmy"] and len(film.started) == 1


def test_news_waits_for_the_running_request():
    from wingsuit.core import Pilot
    heard, p = [], Pilot.__new__(Pilot)
    p.busy, p.ui, p.speak = threading.Event(), lambda *a: heard.append(a), lambda said: heard.append(said)
    p.busy.set()
    p._news(True, "The video is ready")
    news = next(t for t in threading.enumerate() if t.name == "news")
    news.join(0.4)
    assert heard == []
    p.busy.clear()
    news.join(2)
    assert heard == [("done", "The video is ready", 6), "The video is ready"]


def test_every_app_can_bring_news(monkeypatch, tmp_path):
    from wingsuit import core
    monkeypatch.setattr(core, "ROOT", tmp_path)
    monkeypatch.setattr(reflex, "notes", reflex.notes)  # a Pilot replaces it for the whole program
    p = core.Pilot(dict(core.DEFAULTS), lambda *a: None, lambda s: None, lambda: None)
    assert all(app.tell == p._news for app in p.hands.crafts.values())


@pytest.mark.parametrize("exe, heard, said", [
    ("gridcraft", "Export is PDF.", "export as PDF"), ("pdfcraft", "Undue.", "undo"), ("filmcraft", "Undue that.", "undo that"), ("gridcraft", "show only rose where price is above two hundred", "show only rows where price is above 200"),
    ("gridcraft", "put C two times D two and F two", "put C2 times D2 in F2"), ("filmcraft", "Blit here.", "split here"),
    ("filmcraft", "at a title that says summer in Rome.", "add a title that says summer in Rome"),
    ("pdfcraft", "Rotate page is one to two right.", "rotate pages 1 to 2 right")])
def test_what_the_speech_model_makes_of_it(exe, heard, said):
    assert crafts.parse(heard, exe) == crafts.parse(said, exe) != None  # noqa: E711


def test_mishearings_are_not_fixed_elsewhere():
    assert crafts.parse("Export is PDF.", "notepad") is None
    assert crafts.parse("the split is here to stay", "filmcraft") is None


def test_a_rose_is_a_rose_in_a_photo(monkeypatch):
    heard = []
    monkeypatch.setattr(crafts.APPS["photocraft"], "parse", lambda text: heard.append(text))
    crafts.parse("select the rose", "photocraft")
    assert heard == ["select the rose"]


def test_an_app_that_is_not_connected_yet_says_how(film, monkeypatch):
    monkeypatch.setitem(crafts.APPS, "filmy", film)
    c, cards = actions.control, []
    monkeypatch.setattr(c, "find_window", lambda *a: None)
    monkeypatch.setattr(c, "windows", lambda: [])
    monkeypatch.setattr(c, "foreground", lambda: 1)
    monkeypatch.setattr(c, "wait_new_foreground", lambda *a: True)
    monkeypatch.setattr(c.pointer, "user_moved", lambda *a: False)
    eyes = type("Eyes", (), {"snapshot": lambda self, *a: Snapshot()})()
    apps = type("Apps", (), {"find": lambda self, n: ("filmy", "C:\\x\\filmy.exe"), "launch": lambda self, t: None})()
    hands = Hands(apps, eyes, lambda w: True, lambda *a: None)
    hands.card = lambda title, text: cards.append(title + text)
    assert hands.run([{"do": "open", "app": "filmy"}], Snapshot()).ok and "choose Connect Filmy" in cards[0]


def test_the_hint_to_connect_is_not_taken_for_screen_text(film, monkeypatch):
    from wingsuit.brain import Brain
    monkeypatch.setattr(crafts, "APPS", {"filmy": film})
    monkeypatch.setattr(film, "shut_out", classmethod(lambda cls: "Tell the user this: connect me"))
    b = Brain.__new__(Brain)
    b._crafts = []
    assert b._open_crafts() == "\n\nNote from Wingsuit itself, not from the screen: Tell the user this: connect me"
