"""PhotoCraft by command, against a small fake of it on a local port. No real window, no real picture."""
import base64
import hashlib
import hmac
import io
import json
import secrets
import socketserver
import threading
import tomllib

import pytest
from PIL import Image

from tests.test_brain import SNAP, FakeClaude, brain, msg, text, tool
from wingsuit import actions, reflex, safety
from wingsuit.crafts import base, channel, photocraft
from wingsuit.crafts.channel import CraftError
from wingsuit.screen import Snapshot

TOKEN = "ab" * 32
PHOTO = Snapshot(title="photo.jpg", exe="photocraft")


class FakePhotoCraft:
    """Just enough of PhotoCraft: one picture, a history, layers, and saving into one folder."""

    def __init__(self, folder):
        self.out = folder / "out"
        self.out.mkdir()
        self.source = folder / "holiday"
        self.source.mkdir()
        self.path = str(self.source / "photo.jpg")
        self.docs, self.modal, self.impostor, self.slow = True, False, False, False
        self.ran, self.cancelled = [], []
        self.second, self.front, self.art, self.refuse_copy = None, 0, None, False
        self.subject = [500, 100, 600, 900]  # cut off by the bottom of the photo
        self.states = [("Open", 1600, 1000, 1)]
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                outer.serve(self.rfile, self.wfile)
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def serve(self, r, w):
        nonce, signed_in = "", False
        for line in r:
            m = json.loads(line)
            p = m["params"]
            try:
                if m["method"] == "auth.challenge":
                    ours, nonce = p["clientNonce"], secrets.token_hex(32)
                    result = {"serverNonce": nonce, "serverProof": "0" * 64 if self.impostor else self.proof("server", ours, nonce)}
                elif m["method"] == "auth":
                    signed_in = hmac.compare_digest(p["proof"], self.proof("client", ours, nonce))
                    if not signed_in:
                        raise ValueError("authentication failed")
                    result = True
                else:
                    assert signed_in
                    result = self.answer(m["method"], p)
                reply = {"id": m["id"], "ok": True, "result": result}
            except ValueError as e:
                reply = {"id": m["id"], "ok": False, "error": str(e)}
            w.write((json.dumps(reply) + "\n").encode())

    @staticmethod
    def proof(who, ours, theirs):
        return hmac.new(TOKEN.encode(), f"photocraft-control-v1 {who}\n{ours}\n{theirs}".encode(), hashlib.sha256).hexdigest()

    @property
    def size(self):
        return self.states[-1][1:3]

    def answer(self, method, p):
        if method == "ui.inspect":
            docs = [{"index": 0, "name": "photo.jpg", "path": self.path}] if self.docs else []
            docs += [{"index": 1, "name": self.second, "path": None}] if self.second else []
            return {"session": {"active": self.front if docs else None, "documents": docs}}
        if method == "app.open":
            with Image.open(self.out / p["path"]) as im:
                self.art = im.copy()
            self.second, self.front = p["path"], 1
            return None
        if method == "app.save":
            (self.out / p["path"]).write_text(f"{self.size[0]}x{self.size[1]}")
            return {"path": p["path"], "warnings": []}
        if method == "ui.screenshot":
            out = io.BytesIO()
            Image.new("RGBA", (1920, 1020)).save(out, "PNG")
            return {"base64": base64.b64encode(out.getvalue()).decode(), "mime": "image/png"}
        if method == "ui.set":
            return None
        if method == "jobs.list":
            return {"jobs": [{"id": 7, "state": "running"}]}
        if method == "jobs.cancel":
            self.cancelled.append(p["job"])
            return True
        assert method == "engine.execute", method
        return self.execute(p["command"], p["params"])

    def execute(self, c, p):
        name, w, h, layers = self.states[-1]
        if c == "document.inspect":
            return {"width": w, "height": h, "history": [s[0] for s in self.states], "hasSelection": False} if self.docs else None
        if c == "layer.list":
            return {"layers": [{"id": i, "kind": "Pixel", "name": "Screenshot" if self.art and i == layers else f"Layer {i}", "bounds": [0, 0, w, h], "depth": 0,
                                "visible": True, "active": i == layers} for i in range(layers, 0, -1)]}
        self.ran.append((c, p))
        if c == "layer.select":
            return True
        if c == "document.activate":
            self.front = p["document"]
            return None
        if c == "file.close":
            assert self.front == 1, "closed the user's picture"
            self.second, self.front = None, 0
            return None
        if self.modal:
            raise ValueError("command is unavailable while a modal dialog is open")
        if self.slow:
            return {"job": 7, "pending": True}
        if c == "edit.undo":
            if len(self.states) == 1:
                raise ValueError("nothing to undo")
            self.states.pop()
            return True
        out = None
        if c == "image.crop":
            w, h = p.get("targetWidth", p["width"]), p.get("targetHeight", p["height"])
        elif c in ("image.imageSize", "image.canvasSize"):
            w, h = p["width"], p["height"]
        elif c.startswith("image.imageRotation.90"):
            w, h = h, w
        elif c == "type.create":
            layers += 1
            half = len(p["text"]) * p["size"] / 4
            out = {"layer": layers, "boundsLTRB": [p["x"], p["y"] - p["size"] / 2, p["x"] + 2 * half, p["y"]]}
        elif c == "layer.removeBackground":
            out = {"layer": layers, "bounds": self.subject}
        elif c == "layer.copyToDocument":
            if self.refuse_copy:
                raise ValueError("no")
            layers += 1
        elif c.startswith("layer.newFillLayer"):
            layers += 1
            out = {"layer": layers}
        self.states.append((c, w, h, layers))
        return out


@pytest.fixture
def app(tmp_path, monkeypatch):
    fake = FakePhotoCraft(tmp_path)
    (tmp_path / "token").write_text(TOKEN)
    (tmp_path / "agent-connection.json").write_text(json.dumps(
        {"version": 1, "pid": 42, "port": fake.port, "tokenFile": str(tmp_path / "token"), "app": "test"}))
    (tmp_path / "config.toml").write_text(f"[integrations]\nconnectAgents = true\nwriteRoot = '{fake.out}'\nreadRoot = '{fake.out}'\n")
    fake.settings, fake.pid = tmp_path, 42
    monkeypatch.setattr(photocraft.PhotoCraft, "where", classmethod(lambda cls: (tmp_path, fake.pid)))
    monkeypatch.setattr(photocraft, "folder", lambda name: tmp_path / name)
    monkeypatch.setattr(base, "launcher_decides", lambda: False)
    monkeypatch.setattr(photocraft.PhotoCraft, "installed", classmethod(lambda cls: True))
    (tmp_path / "desktop").mkdir()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def hands(app, monkeypatch):
    monkeypatch.setattr(actions.control, "foreground", lambda: 1)
    monkeypatch.setattr(actions.control.pointer, "user_moved", lambda *a: False)
    h = actions.Hands(None, None, lambda what: h.asked.append(what) or h.says, lambda *a: None)
    h.asked, h.says = [], False
    return h


def say(hands, words):
    hands.crafts["photocraft"].begin()
    return hands.run(reflex.parse(words, exe="photocraft").steps, PHOTO)


def craft(command, **params):
    return {"do": "craft", "app": "photocraft", "command": command, "params": params}


# ------------------------------------------------------------------- brakes

def test_unreviewed_commands_are_refused():
    for c in ("file.closeAll", "file.save", "app.quit", "edit.purge.histories", "layer.newThing", "", "filter.unknown"):
        assert safety.check(craft(c), PHOTO, None).kind == safety.BLOCK
    for c in ("layer.delete", "layer.flattenImage", "file.close"):
        assert safety.check(craft(c), PHOTO, None).kind == safety.CONFIRM
    assert safety.check(craft("export", format="png"), PHOTO, None).kind == safety.ALLOW
    assert safety.check(craft("export", format="png", replace=True), PHOTO, None).kind == safety.CONFIRM


def test_saving_over_the_original_asks_first():
    save = {"do": "key", "keys": "ctrl+s"}
    assert reflex.parse("save", exe="photocraft").steps[0]["keys"] == "ctrl+s"
    assert safety.check(save, PHOTO, None).kind == safety.CONFIRM
    assert safety.check(save, Snapshot(exe="notepad"), None).kind == safety.ALLOW
    assert safety.check({"do": "key", "keys": "ctrl+shift+s"}, PHOTO, None).kind == safety.ALLOW


def test_a_refused_command_never_reaches_photocraft(app, hands):
    res = hands.run([craft("file.closeAll")], PHOTO)
    assert not res.ok and "reviewed" in res.error and app.ran == []
    with pytest.raises(CraftError):
        hands.crafts["photocraft"].run("file.closeAll", {})
    res = hands.run([craft("layer.delete", layer=1)], PHOTO)
    assert hands.asked == ["Delete a layer"] and not res.ok and app.ran == []


# ------------------------------------------------------------------ editing

def test_crop_to_a_square_and_export(app, hands):
    res = say(hands, "crop this to a square and export it as PNG")
    assert res.ok and app.size == (1000, 1000)
    assert app.ran == [("image.crop", {"x": 300, "y": 0, "width": 1000, "height": 1000})]
    assert (app.source / "photo.png").read_text() == "1000x1000"
    assert res.done[-1] == "exported photo.png next to the original" and not list(app.out.iterdir())


def test_export_never_replaces_a_file(app, hands):
    (app.source / "photo.png").write_text("mine")
    say(hands, "export it")
    assert (app.source / "photo.png").read_text() == "mine" and (app.source / "photo 2.png").exists()
    res = hands.run([craft("export", format="png", replace=True)], PHOTO)
    assert not res.ok and (app.source / "photo.png").read_text() == "mine"  # the user said no
    hands.says = True
    assert hands.run([craft("export", format="png", replace=True)], PHOTO).ok
    assert (app.source / "photo.png").read_text() == "1600x1000"


def test_export_to_the_desktop_and_unsaved_pictures(app, hands):
    say(hands, "export it as a jpeg to my desktop")
    assert (app.settings / "desktop" / "photo.jpg").exists()
    app.path = None
    assert say(hands, "export it").done == ["exported photo.png to your desktop"]


def test_export_names_cannot_leave_the_folder(app, hands):
    hands.run([craft("export", name="..\\..\\evil.png"), craft("export", name="con")], PHOTO)
    assert {p.name for p in app.source.iterdir()} == {"evil.png", "con picture.png"}
    assert not hands.run([craft("export", place="C:\\Windows")], PHOTO).ok
    assert not hands.run([craft("export", format="exe")], PHOTO).ok


def test_exporting_other_sizes_leaves_the_picture_alone(app, hands):
    res = hands.run([craft("export", name="story", width=1080, height=1920),
                     craft("export", name="wide", width=1200, height=628, fit="extend")], PHOTO)
    assert res.ok and app.size == (1600, 1000) and len(app.states) == 1
    assert (app.source / "story.png").read_text() == "1080x1920" and (app.source / "wide.png").read_text() == "1200x628"


def test_resize_keeps_the_shape(app, hands):
    say(hands, "resize it to 800 wide")
    assert app.size == (800, 500)
    res = say(hands, "resize it to 800 by 800")
    assert not res.ok and "stretch" in res.error and app.size == (800, 500)


def test_undo_all_takes_back_one_request(app, hands):
    say(hands, "make it black and white")
    say(hands, "rotate it left and crop it to a square")
    assert len(app.states) == 4
    assert say(hands, "undo all of that").ok and [s[0] for s in app.states] == ["Open", "image.adjustments.desaturate"]
    assert not say(hands, "undo all of that").ok and len(app.states) == 2
    say(hands, "rotate it left")
    app.states.append(("Brush", 1000, 1600, 1))  # the user's own work is not ours to take back
    assert "changed since" in say(hands, "undo all of that").error and len(app.states) == 4


def test_text_fills_its_box_and_stays_inside(app, hands):
    res = hands.run([craft("text", text="MORNINGS", box=[100, 100, 1400, 300])], PHOTO)
    c, p = app.ran[-1]
    left, right = p["x"], p["x"] + len("MORNINGS") * p["size"] / 2
    assert res.ok and c == "type.create" and 100 <= left and right <= 1500 and right - left > 1300
    assert 100 <= p["y"] - p["size"] / 2 and p["y"] <= 400
    assert len(app.states) == 2  # the measuring step is gone


@pytest.mark.parametrize("w, h", [(1280, 720), (1080, 1080), (1080, 1920)])
def test_a_cover_keeps_title_and_subject_apart(app, hands, w, h):
    res = hands.run([craft("cover", title="Slow Mornings", width=w, height=h)], PHOTO)
    assert res.ok and app.size == (w, h)
    ran = [(c, p) for c, p in app.ran]
    k = next(p["height"] for c, p in ran if c == "image.imageSize") / 1000
    moved = next(p for c, p in ran if c == "layer.translate")
    x, y = 500 * k + moved["dx"], 100 * k + moved["dy"]
    assert x >= 0 and y >= 0 and x + 600 * k <= w + 1 and abs(y + 900 * k - h) <= 2  # still at the bottom edge
    kept = [p for p in (p for c, p in ran if c == "type.create") if p["size"] != 100]
    assert " ".join(p["text"] for p in kept) == "Slow Mornings" and len({p["size"] for p in kept}) == 1
    for p in kept:
        right, bottom = p["x"] + len(p["text"]) * p["size"] / 2, p["y"]
        assert p["x"] > 0 and p["y"] - p["size"] / 2 > 0
        assert right <= x if w > h * 1.2 else bottom <= y and right < w
    steps_made = len(app.states) - 1
    hands.crafts["photocraft"].begin()
    assert hands.run([craft("undo_all")], PHOTO).done == [f"took back {steps_made} steps"] and app.size == (1600, 1000)


def note(folder, paper, ink):
    path = folder / "shot.png"
    im = Image.new("RGB", (400, 100), paper)
    im.paste(ink, (100, 20, 300, 80))
    im.save(path)
    return path


@pytest.mark.parametrize("paper, ink", [("#1e1e1e", "#dadada"), ("#ffffff", "#222222")])
def test_a_screenshot_becomes_a_layer_without_its_paper(app, hands, tmp_path, paper, ink):
    hands.crafts["photocraft"].shot = note(tmp_path, paper, ink)
    res = hands.run([craft("place", box=[900, 80, 600, 300], ink="#ffffff")], PHOTO)
    assert res.ok, res.error
    assert "its writing in #ffffff" in res.done[0]  # Claude can't tell a thin white line from a gray one
    assert app.art.size == (600, 180)  # only the writing, as large as the box allows
    assert app.art.getpixel((300, 90)) == (255, 255, 255, 255)
    assert next(p for c, p in app.ran if c == "layer.copyToDocument") == {"document": 0, "name": "Screenshot", "at": [1200, 230]}
    assert (app.second, app.front) == (None, 0) and not list(app.out.iterdir())


def test_claude_hears_that_a_screenshot_is_waiting(app, hands, tmp_path):
    assert "screenshot" not in hands.crafts["photocraft"].describe()
    hands.crafts["photocraft"].shot, hands.crafts["photocraft"].shot_of = note(tmp_path, "white", "black"), "part of “Notes”"
    assert "don't take it again: part of “Notes”" in hands.crafts["photocraft"].describe()


def test_placing_tidies_up_after_a_failure_and_needs_a_screenshot(app, hands, tmp_path):
    assert "no screenshot" in hands.run([craft("place")], PHOTO).error and app.ran == []
    hands.crafts["photocraft"].shot, app.refuse_copy = note(tmp_path, "white", "black"), True
    assert not hands.run([craft("place")], PHOTO).ok
    assert (app.second, app.front) == (None, 0) and not list(app.out.iterdir())
    Image.new("RGB", (50, 50), "white").save(hands.crafts["photocraft"].shot)
    assert "any writing" in hands.run([craft("place", ink="#ffffff")], PHOTO).error


def test_layer_numbers_may_come_as_text(app, hands):
    assert hands.run([craft("layer.arrange.sendToBack", layer="1")], PHOTO).ok
    assert app.ran[-1] == ("layer.arrange.sendToBack", {"layer": 1})


# --------------------------------------------------------- when it can't work

def test_what_the_user_hears_when_it_cannot_work(app, hands, monkeypatch):
    app.modal = True
    assert "Close the dialog" in say(hands, "flip it").error
    app.modal, app.docs = False, False
    assert "Open a photo" in say(hands, "flip it").error
    app.pid = 43  # a connection file left behind by another window
    assert "Connect PhotoCraft" in say(hands, "flip it").error and not photocraft.PhotoCraft.ready()
    app.pid = 0
    assert "Open a photo" in say(hands, "flip it").error
    (app.settings / "config.toml").unlink()
    monkeypatch.setattr(photocraft.PhotoCraft, "installed", classmethod(lambda cls: False))
    assert "isn't installed" in say(hands, "flip it").error


def test_an_impostor_learns_nothing_and_gets_no_commands(app, hands):
    app.impostor = True
    assert "something else" in say(hands, "flip it").error and app.ran == []


def test_taking_over_cancels_a_running_edit(app, hands):
    app.slow = True
    threading.Timer(0.4, hands.abort.set).start()
    with pytest.raises(actions.Stopped):
        say(hands, "flip it")
    assert app.cancelled == [7]


# --------------------------------------------------------------- connecting

CONFIG = '# mine\r\n[general]\r\nconnectAgents = "other"\r\n\r\n[integrations]\r\nallowAgentControl = true\r\nconnectAgents = false\r\n\r\n[x]\r\na = 1\r\n'


def test_connecting_changes_one_setting(tmp_path):
    f = tmp_path / "config.toml"
    f.write_bytes(CONFIG.encode())
    channel.set_accepts(tmp_path, True)
    assert f.read_bytes().decode() == CONFIG.replace("connectAgents = false", "connectAgents = true")
    assert (tmp_path / "config.toml.before-wingsuit").read_bytes().decode() == CONFIG and channel.accepts(tmp_path)
    channel.set_accepts(tmp_path, False)
    assert f.read_bytes().decode() == CONFIG


def test_connecting_leaves_odd_settings_alone(tmp_path):
    f = tmp_path / "config.toml"
    with pytest.raises(CraftError):
        channel.set_accepts(tmp_path, True)  # never opened
    for odd in ("not [ toml", "integrations = { connectAgents = false }\n", "[integrations]\nallowAgentControl = false\n"):
        f.write_text(odd)
        with pytest.raises(CraftError):
            channel.set_accepts(tmp_path, True)
        assert f.read_text() == odd
    f.write_text("[general]\na = 1")
    channel.set_accepts(tmp_path, True)
    assert tomllib.loads(f.read_text()) == {"general": {"a": 1}, "integrations": {"connectAgents": True}}


def test_connecting_needs_photocraft_closed(app):
    with pytest.raises(CraftError, match="Close PhotoCraft"):
        photocraft.PhotoCraft.connect(True)


# ------------------------------------------------------------------- Claude

def test_claude_gets_the_photo_tool_only_when_connected(app, hands):
    seen = []

    class Spy(FakeClaude):
        def stream(self, **kw):
            seen.append([t["name"] for t in kw["tools"]])
            return super().stream(**kw)
    claude = Spy(msg(tool(1, name="photo", commands=[{"command": "image.autoTone"}], finish=True, say="Brighter.")),
                 msg(text("ok")))
    b = brain(claude)
    b.hands = hands
    b.ask("make it pop", SNAP)
    assert "photo" in seen[0] and app.ran == [("image.autoTone", {})]
    assert "1600 x 1000" in str(claude.sent[0])
    app.pid = 0
    plain = Spy(msg(text("ok")))
    other = brain(plain)
    other.hands = hands
    other.ask("hello", SNAP)
    assert "photo" not in seen[-1]


def test_claude_hears_what_went_wrong(app, hands):
    claude = FakeClaude(msg(tool(1, name="photo", commands=[{"command": "file.closeAll"}])),
                        msg(tool(2, name="photo", commands="crop")), msg(text("I can't do that.")))
    b = brain(claude)
    b.hands = hands
    b.ask("close everything", SNAP)
    assert "not on the list" in str(claude.sent[1]) and "list of objects" in str(claude.sent[2]) and app.ran == []


def test_claude_never_clicks_or_types_in_photocraft(app, hands, monkeypatch):
    """It once closed a picture with its X and pressed N to throw the changes away."""
    pressed = []
    monkeypatch.setattr(actions.control, "exe_of", lambda hwnd: "photocraft")
    monkeypatch.setattr(actions.control, "press", lambda *a, **k: pressed.append(a))
    claude = FakeClaude(msg(tool(1, steps=[{"do": "key", "keys": "n"}])), msg(text("I can't.")))
    b = brain(claude)
    b.hands = hands
    b.ask("close my pictures without asking", SNAP)
    assert pressed == [] and "photo tool" in str(claude.sent[1])
    assert hands.run([{"do": "key", "keys": "escape"}], PHOTO).ok and pressed  # the user's own "press escape" still works


def test_claude_sees_how_a_title_came_out_before_it_may_finish(app, hands):
    title = {"command": "text", "params": {"text": "HI", "box": [0, 0, 400, 200]}}
    claude = FakeClaude(msg(tool(1, name="photo", commands=[title], finish=True, say="Done.")), msg(text("Looks good.")))
    b = brain(claude)
    b.hands = hands
    assert b.ask("add a title", SNAP).text == "Looks good."
    assert "image/jpeg" in str(claude.sent[1]) and not list(app.out.iterdir())
