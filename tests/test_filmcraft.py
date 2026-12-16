"""FilmCraft by command, against a small fake of it on a local port. No real window, no real video.

The fake follows FilmCraft v0.21.1: a token in every request, undo as snapshots (200 at most), an Out
mark that includes its frame, exports as jobs, and a half-written file left behind by a cancelled one.
"""
import copy
import io
import json
import socketserver
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from tests.test_brain import SNAP, FakeClaude, brain, msg, text, tool
from wingsuit import actions, crafts, reflex, safety
from wingsuit.crafts import filmcraft
from wingsuit.crafts.channel import CraftError
from wingsuit.crafts.filmcraft import FilmCraft
from wingsuit.screen import Snapshot

TOKEN = "cd" * 32
TICKS = 254_016_000_000
FILM = Snapshot(title="holiday", exe="filmcraft")


class FakeFilmCraft:
    """One sequence with picture and linked sound, edited the way the engine does it."""

    def __init__(self, folder):
        self.num, self.den, self.drop, self.size = 25, 1, False, (1920, 1080)
        self.project = str(folder / "project" / "holiday.fcproj")
        (folder / "project").mkdir()
        self.open, self.playhead, self.playing, self.selection = True, 0, False, []
        self.ran, self.jobs, self.exports, self.lines = [], [], [], []
        self.starting, self.refuse, self.next, self.gone = 0, set(), 100, False
        self.undo, self.redo, self.s = [], [], {"v": [self.track(1, "V1")], "a": [self.track(2, "A1")], "in": None, "out": None}
        for name, start, n in (("beach.mp4", 0, 250), ("boat.mp4", 250, 250), ("sunset.mp4", 500, 500)):
            link = self.new()
            for kind in "va":
                self.s[kind][0]["items"].append(self.clip(name, start, n, link))
        outer = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                outer.serve(self.rfile, self.wfile)
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *a: None  # a client that hangs up in the middle is part of the tests
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def new(self):
        self.next += 1
        return self.next

    @staticmethod
    def track(i, name):
        return {"id": i, "name": name, "locked": False, "syncLock": True, "enabled": True, "muted": False, "solo": False, "items": [], "transitions": []}

    def clip(self, name, start, n, link, effect=None):
        motion = {"effect": "motion", "enabled": True, "params": {"scale": {"value": "Float(100.0)", "keyframes": 0},
                  "position": {"value": "Vec2(Vec2 { x: NaN, y: NaN })", "keyframes": 0}}}
        return {"clip": self.new(), "name": name, "startFrame": start, "durationFrames": n, "speed": 1.0, "reverse": False,
                "gainDb": 0.0, "enabled": True, "link": link, "effects": [motion] + ([{"effect": effect, "enabled": True, "params": {}}] if effect else [])}

    # ------------------------------------------------------------ the wire

    def serve(self, r, w):
        for line in r:
            if self.gone:
                return
            m = json.loads(line)
            self.lines.append(m)
            if m.get("token") != TOKEN:
                w.write(b'{"ok": false, "error": "control authentication failed; closing the connection"}\n')
                return
            if self.starting:
                self.starting -= 1
                reply = {"ok": False, "error": "FilmCraft is still starting; send the request again"}
            else:
                try:
                    reply = {"ok": True, "result": self.answer(m["method"], m["params"])}
                except ValueError as e:
                    reply = {"ok": False, "error": str(e)}
            w.write((json.dumps({"id": m["id"], **reply}) + "\n").encode())

    def answer(self, method, p):
        if method == "ui.playback":
            self.playing = p["action"] == "play"
            return {"playing": self.playing, "playhead": 0}
        if method == "ui.screenshot":
            Image.new("RGB", (1600, 1000)).save(p["path"], "PNG")
            return {"path": p["path"], "width": 1600, "height": 1000}
        assert method == "engine.execute", method
        return self.execute(p["command"], p["params"])

    # ---------------------------------------------------------- the engine

    @property
    def tracks(self):
        return self.s["v"] + self.s["a"]

    @property
    def items(self):
        return [i for t in self.tracks for i in t["items"]]

    @property
    def length(self):
        return max((i["startFrame"] + i["durationFrames"] for i in self.items), default=0)

    def names(self, kind="v", track=0):
        return [(i["name"], i["startFrame"], i["durationFrames"]) for i in self.s[kind][track]["items"]]

    def edit(self, label):
        self.undo.append((label, copy.deepcopy((self.s, self.size))))
        del self.undo[:-200]
        self.redo.clear()

    def execute(self, c, p):
        if c in ("history.list", "jobs.list", "project.inspect"):
            return {"history.list": lambda: {"undo": [u[0] for u in self.undo], "redo": [u[0] for u in self.redo]},
                    "project.inspect": lambda: {"name": "holiday", "path": self.project, "dirty": True},
                    "jobs.list": lambda: self.jobs}[c]()
        if not self.open:
            raise ValueError("no active sequence" if c == "sequence.inspect" else f"command `{c}` is not available right now: no sequence is open")
        if c == "sequence.inspect":
            return self.inspect()
        self.ran.append((c, p))
        if c in self.refuse:
            raise ValueError("edit failed: track is locked")
        name = {"graphics.set": "props", "captions.add": "caption"}.get(c, c.split(".")[1])
        out = getattr(self, "do_" + name)(p)
        for t in self.tracks:
            t["items"].sort(key=lambda i: i["startFrame"])
        return out

    def inspect(self):
        tick = lambda f: f * TICKS * self.den // self.num
        s = copy.deepcopy(self.s)
        for t in s["v"] + s["a"]:
            for i in t["items"]:
                i["endFrame"] = i["startFrame"] + i["durationFrames"]
        return {"id": 1, "name": "Holiday", "durationFrames": self.length, "playhead": tick(self.playhead) if self.playhead else None, "in": s["in"] and tick(s["in"]),
                "out": s["out"] and tick(s["out"]), "video": s["v"], "audio": s["a"], "selection": self.selection,
                "settings": {"width": self.size[0], "height": self.size[1], "frame_rate": {"num": self.num, "den": self.den}, "drop_frame": self.drop}}

    def split(self, t, at, only=None, links=None):
        for i in t["items"]:
            if i["startFrame"] < at < i["startFrame"] + i["durationFrames"] and (only is None or i["clip"] in only):
                right = copy.deepcopy(i)
                right.update(clip=self.new(), startFrame=at, durationFrames=i["startFrame"] + i["durationFrames"] - at)
                right["link"] = links.setdefault(i["link"], self.new())
                i["durationFrames"] = at - i["startFrame"]
                t["items"].append(right)
                return 1
        return 0

    def do_set(self, p):
        self.playhead = max(0, p["frame"])
        return {"time": 0}

    def do_razor(self, p):
        self.edit("Razor")
        links, only = {}, self.linked([p["clip"]])
        return {"cuts": sum(self.split(t, p["frame"], only, links) for t in self.tracks if not t["locked"])}

    def linked(self, ids):
        links = {i["link"] for i in self.items if i["clip"] in ids and i["link"]}
        return {i["clip"] for i in self.items if i["clip"] in ids or i["link"] in links}

    def mark(self, which, p):
        assert p["target"] == "program", "would go to the Source monitor when that has the focus"
        self.edit("Mark " + which.capitalize())
        self.s[which] = p["frame"]

    def do_markIn(self, p):
        self.mark("in", p)

    def do_markOut(self, p):
        self.mark("out", p)

    def do_extract(self, p):
        a, b = self.s["in"], self.s["out"] + 1
        self.edit("Extract")
        links = {}
        for t in self.tracks:
            if t["locked"]:
                continue
            self.split(t, a, None, links)
            self.split(t, b, None, links)
            t["items"] = [i for i in t["items"] if not a <= i["startFrame"] < b]
            for i in t["items"]:
                i["startFrame"] -= (b - a) if i["startFrame"] >= b else 0
        self.s["in"] = self.s["out"] = None
        return {"copied": 1}

    def do_rippleDelete(self, p):
        self.edit("Ripple Delete")
        ids = self.linked(p["clips"])
        gone = next(i for i in self.items if i["clip"] in ids)
        for t in self.tracks:
            t["items"] = [i for i in t["items"] if i["clip"] not in ids]
            for i in t["items"]:
                i["startFrame"] -= gone["durationFrames"] if i["startFrame"] > gone["startFrame"] else 0

    def do_trim(self, p):
        self.edit("Ripple Trim")
        d, ids = p["deltaFrames"], self.linked([p["clip"]])
        d = min(d, 50) if p["edge"] == "out" else d  # two more seconds of footage, not more
        for t in self.tracks:
            end = next((i["startFrame"] for i in t["items"] if i["clip"] in ids), 0)
            for i in t["items"]:
                if i["clip"] in ids:
                    i["durationFrames"] += d if p["edge"] == "out" else -d
                elif i["startFrame"] > end:
                    i["startFrame"] += d if p["edge"] == "out" else -d
        return {"delta": d * TICKS * self.den // self.num}

    def do_speedDuration(self, p):
        self.edit("Speed/Duration")
        ids = self.linked(p["clips"])
        for i in self.items:
            if i["clip"] in ids:
                i["durationFrames"] = round(i["durationFrames"] * i["speed"] * 100 / p["speed"])
                i.update(speed=p["speed"] / 100, reverse=p["reverse"])

    def do_audioGain(self, p):
        self.edit("Audio Gain")
        hit = [i for t in self.s["a"] for i in t["items"] if i["clip"] in p["clips"]]
        for i in hit:
            i["gainDb"] = p["db"] + (i["gainDb"] if p["mode"] == "adjust" else 0)
        return {"mode": p["mode"], "clips": len(hit), "gainDb": []}

    def do_setTrack(self, p):
        self.edit("Track Settings")
        next(t for t in self.tracks if t["id"] == p["track"])["muted"] = p["muted"]

    def do_select(self, p):
        self.selection = p["clips"]
        return {"selection": self.selection}

    def do_enable(self, p):
        assert "clips" not in p, "would switch the linked picture off too"
        self.edit("Enable")
        for i in self.items:
            i["enabled"] ^= i["clip"] in self.selection

    def transition(self, kind, p):
        self.edit("Apply Transition")
        t = next(t for t in self.s[kind] if any(i["clip"] == p["clip"] for i in t["items"]))
        new = {"id": self.new(), "effect": p["effect"], "duration": p.get("frames", 25) * TICKS * self.den // self.num, "clip": p["clip"], "edge": p["edge"]}
        t["transitions"].append(new)
        return {"transition": new["id"]}

    def do_applyVideoTransition(self, p):
        return self.transition("v", p)

    def do_applyAudioTransition(self, p):
        return self.transition("a", p)

    def do_newText(self, p):
        self.edit("New Graphic")
        new = self.clip(p["text"], p["frame"], round(p["seconds"] * self.num / self.den), None, "graphic_text")
        self.s["v"].append(self.track(self.new(), "V2"))
        self.s["v"][-1]["items"].append(new)
        self.selection = [new["clip"]]
        return {"clip": new["clip"], "layer": 0}

    def do_props(self, p):
        self.edit("Change Graphic")

    def do_caption(self, p):
        if not self.s.get("captions"):
            self.edit("New Caption Track")
        self.edit("Add Caption")
        self.s.setdefault("captions", []).append((p["text"], p["frame"], p["durationSeconds"]))

    def do_add(self, p):
        self.edit("Add Marker")

    def do_setParam(self, p):
        self.edit("Change Effect Parameter")
        item = next(i for i in self.items if i["clip"] == p["clip"])
        effect = next(e for e in item["effects"] if e["effect"] == p["effect"])
        effect["params"][p["param"]] = {"value": f"Float({p['value']})" if p["param"] == "scale" else str(p["value"]), "keyframes": 0}
        return {"keyframes": 0, "param": p["param"], "value": p["value"]}

    def do_alignFrame(self, p):
        self.edit("Align Layers")

    def do_settings(self, p):
        self.edit("Sequence Settings")
        k = min(p["width"] / self.size[0], p["height"] / self.size[1])
        self.size = (p["width"], p["height"])
        for t in self.s["v"]:
            for i in t["items"]:
                scale = i["effects"][0]["params"]["scale"]
                scale["value"] = f"Float({float(scale['value'][6:-1]) * k})"
        return {"scaledClips": 3}

    def do_undo(self, p):
        if not self.undo:
            raise ValueError("command `edit.undo` is not available right now: nothing to undo")
        label, before = self.undo.pop()
        self.redo.append((label, copy.deepcopy((self.s, self.size))))
        self.s, self.size = before
        return {"undone": label}

    def do_redo(self, p):
        if not self.redo:
            raise ValueError("command `edit.redo` is not available right now: nothing to redo")
        label, after = self.redo.pop()
        self.undo.append((label, copy.deepcopy((self.s, self.size))))
        self.s, self.size = after
        return {"redone": label}

    def do_exportMedia(self, p):
        self.exports.append(p)
        Path(p["path"]).write_text("half a video")
        job = {"id": len(self.jobs) + 1, "label": "Export " + Path(p["path"]).name, "progress": 0.0, "etaSeconds": None,
               "done": 0, "total": self.length, "status": "Exporting", "finished": False, "result": None}
        self.jobs.append(job)
        return {"job": job["id"], "path": p["path"], "warnings": [], "poll": "jobs.list", "cancel": "jobs.cancel"}

    def do_cancel(self, p):
        job = next(j for j in self.jobs if j["id"] == p["job"])
        threading.Timer(0.1, lambda: job.update(finished=True, result={"error": "cancelled"})).start()

    def finish(self, n=1, error=""):
        self.jobs[n - 1].update(progress=1.0, finished=True, result={"error": error} if error else {"path": "x", "frames": 1000})


@pytest.fixture
def app(tmp_path, monkeypatch):
    fake = FakeFilmCraft(tmp_path)
    fake.pid, fake.folder, fake.token, fake.listens = 42, tmp_path, TOKEN, True
    monkeypatch.setattr(filmcraft, "folder", lambda name: tmp_path / name)
    monkeypatch.setattr(FilmCraft, "where", classmethod(lambda cls: (tmp_path, fake.pid)))
    monkeypatch.setattr(FilmCraft, "link", classmethod(lambda cls, where, pid: (fake.port, fake.token, cls.SIGN_IN) if fake.listens else None))
    monkeypatch.setattr(FilmCraft, "program", classmethod(lambda cls: "C:/FilmCraft/filmcraft.exe"))
    (tmp_path / "desktop").mkdir()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def hands(app, monkeypatch):
    monkeypatch.setattr(actions.control, "foreground", lambda: 1)
    monkeypatch.setattr(actions.control.pointer, "user_moved", lambda *a: False)
    h = actions.Hands(None, None, lambda what: h.asked.append(what) or False, lambda *a: None)
    h.asked, h.news = [], []
    h.crafts["filmcraft"].tell = lambda ok, said: h.news.append((ok, said))
    return h


def say(hands, words):
    hands.crafts["filmcraft"].begin()
    heard = reflex.parse(words, exe="filmcraft")
    assert heard and heard.steps and heard.steps[0]["do"] == "craft", f"not understood: {words}"
    return hands.run(heard.steps, FILM)


def film(command, **params):
    return {"do": "craft", "app": "filmcraft", "command": command, "params": params}


def steps(words):
    return [(s["command"], s["params"]) for s in filmcraft.parse(words) or []]


# -------------------------------------------------------------- spoken times

@pytest.mark.parametrize("said, seconds", [
    ("a minute twenty", 80), ("one minute and twenty seconds", 80), ("1 minute 20", 80), ("1:20", 80), ("1:02:03", 3723),
    ("a minute and a half", 90), ("two and a half minutes", 150), ("half a minute", 30), ("ninety seconds", 90), ("12.5 seconds", 12.5),
    ("two point five seconds", 2.5), ("a second", 1), ("half a second", 0.5), ("a second and a half", 1.5), ("five", 5), ("the ten second mark", 10),
    ("a couple of seconds", 2), ("twenty-five seconds", 25), ("two minutes", 120), ("an hour and five minutes", 3900),
    ("1 hour 2 minutes 3 seconds", 3723), ("one minute, twenty seconds", 80)])
def test_spoken_times(said, seconds):
    assert filmcraft.seconds(said) == seconds


@pytest.mark.parametrize("said", ["", "a few seconds", "the chorus", "minute", "half", "full", "one two", "1:75", "twenty ten", "that"])
def test_what_is_not_a_time(said):
    assert filmcraft.seconds(said) is None


@pytest.mark.parametrize("num, den, drop, frame", [
    (25, 1, False, 2000), (24000, 1001, False, 1920), (30, 1, False, 2400), (60, 1, False, 4800),
    (30000, 1001, False, 2400), (30000, 1001, True, 2398), (60000, 1001, True, 4796)])
def test_a_minute_twenty_is_where_the_timecode_says_so(app, hands, num, den, drop, frame):
    """At 29.97 drop-frame, 00;01;20;00 is frame 2398, because each minute skips two numbers."""
    app.num, app.den, app.drop = num, den, drop
    app.s["v"][0]["items"][-1]["durationFrames"] = 9000
    assert say(hands, "go to a minute twenty").ok and app.playhead == frame
    assert "1:20" in say(hands, "go to a minute twenty").done[0]


def test_ten_minutes_in_drop_frame(app, hands):
    app.num, app.den, app.drop = 30000, 1001, True
    app.s["v"][0]["items"][-1]["durationFrames"] = 30000
    say(hands, "go to ten minutes")
    assert app.playhead == 17982


# ------------------------------------------------------------- what is said

@pytest.mark.parametrize("said, want", [
    ("play", [("play", {})]), ("play the video from the start", [("play", {"from": "start"})]), ("pause the video", [("pause", {})]),
    ("jump to 1:20", [("go", {"to": 80})]), ("go to the beginning", [("go", {"to": "start"})]), ("skip ahead ten seconds", [("go", {"by": 10})]),
    ("go back 5 seconds", [("go", {"by": -5})]), ("go to the next cut", [("go", {"to": "next cut"})]),
    ("split here", [("split", {})]), ("cut the clip at 12 seconds", [("split", {"at": 12})]),
    ("remove from 5 to 8 seconds", [("cut", {"from": 5, "to": 8})]), ("cut out everything between 1:00 and 1:10", [("cut", {"from": 60, "to": 70})]),
    ("delete from 1 to 2 minutes", [("cut", {"from": 60, "to": 120})]), ("remove the last three seconds", [("cut", {"from": "end-3", "to": "end"})]),
    ("cut the first 2 seconds off", [("cut", {"from": "start", "to": 2})]), ("trim two seconds off the end", [("cut", {"from": "end-2", "to": "end"})]),
    ("delete everything after a minute twenty", [("cut", {"from": 80, "to": "end"})]), ("remove everything before this point", [("cut", {"from": "start", "to": "here"})]),
    ("keep only 5 to 20 seconds", [("keep", {"from": 5, "to": 20})]),
    ("delete this clip", [("delete", {})]), ("delete the second clip", [("delete", {"nth": 2})]), ("remove the last clip", [("delete", {"nth": "last"})]),
    ("trim the start of this clip by 2 seconds", [("trim", {"edge": "start", "seconds": 2})]),
    ("trim one second off the end of the second clip", [("trim", {"edge": "end", "seconds": 1, "nth": 2})]),
    ("trim the start to here", [("trim", {"edge": "start", "to": "here"})]),
    ("extend the end of the clip by one second", [("trim", {"edge": "end", "seconds": -1})]),
    ("speed this clip up to 200 percent", [("speed", {"percent": 200})]), ("make it twice as fast", [("speed", {"times": 2})]),
    ("play this clip at half speed", [("speed", {"percent": 50})]), ("slow the clip down by half", [("speed", {"times": 0.5})]),
    ("speed up the last clip by 50 percent", [("speed", {"times": 1.5, "nth": "last"})]),
    ("set the clip to normal speed", [("speed", {"percent": 100})]),
    ("mute this clip", [("mute", {"on": True})]), ("unmute the video", [("mute", {"on": False, "all": True})]),
    ("make the clip louder", [("volume", {"db": 6})]), ("turn the video down by 3 decibels", [("volume", {"db": -3, "all": True})]),
    ("set the volume of this clip to 50 percent", [("volume", {"percent": 50})]),
    ("fade in", [("fade", {"in": True, "out": False})]), ("fade in and out", [("fade", {"in": True, "out": True})]),
    ("fade the video out over two seconds", [("fade", {"in": False, "out": True, "seconds": 2})]),
    ("add a one second fade out", [("fade", {"in": False, "out": True, "seconds": 1})]),
    ("fade out the last clip", [("fade", {"in": False, "out": True, "nth": "last"})]),
    ("add a title that says Summer in Rome", [("title", {"text": "Summer in Rome"})]),
    ("Add a title saying Chapter One at the bottom for 3 seconds.", [("title", {"text": "Chapter One", "place": "bottom", "seconds": 3})]),
    ("add a title that says The End at 12 seconds", [("title", {"text": "The End", "at": 12})]),
    ("add a transition", [("transition", {})]), ("add a dip to black between every clip", [("transition", {"name": "dip_to_black", "all": True})]),
    ("put a cross dissolve here", [("transition", {"name": "cross_dissolve"})]),
    ("make it vertical", [("shape", {"shape": "vertical"})]), ("make the video vertical for TikTok", [("shape", {"shape": "vertical"})]),
    ("make the video square", [("shape", {"shape": "square"})]), ("make it nine by sixteen", [("shape", {"shape": "vertical"})]),
    ("export it", [("export", {})]), ("export the video as an MP4 to my desktop", [("export", {"place": "desktop"})]),
    ("export it in 720p", [("export", {"height": 720})]), ("render the video in 4k", [("export", {"height": 2160})]),
    ("export it as Holiday Cut", [("export", {"name": "Holiday Cut"})]),
    ("export it as Holiday Cut in 720p to my desktop", [("export", {"place": "desktop", "height": 720, "name": "Holiday Cut"})]),
    ("how is the export going", [("export_status", {})]), ("is the export done", [("export_status", {})]), ("stop the export", [("stop_export", {})]),
    ("cut from 5 seconds to a minute and ten", [("cut", {"from": 5, "to": 70})]), ("remove from 50 to 1 minute 10", [("cut", {"from": 50, "to": 70})]),
    ("cut out from ten seconds before the end to the end", [("cut", {"from": "end-10", "to": "end"})]),
    ("remove between a minute and a half and two minutes", [("cut", {"from": 90, "to": 120})]),
    ("trim the first second of this clip", [("trim", {"edge": "start", "seconds": 1})]), ("fade to black", [("fade", {"in": False, "out": True})]),
    ("fade in this clip", [("fade", {"in": True, "out": False, "nth": "this"})]), ("add a two second cross dissolve", [("transition", {"name": "cross_dissolve", "seconds": 2})]),
    ("undo", [("undo", {"times": 1})]), ("undo that twice", [("undo", {"times": 2})]), ("undo all of that", [("undo", {"times": 1})]), ("redo", [("redo", {})]),
    ("go to a minute and twenty seconds and split here", [("go", {"to": 80}), ("split", {})]),
    ("split at 5 seconds, then delete the second clip", [("split", {"at": 5}), ("delete", {"nth": 2})]),
])
def test_sentences(said, want):
    assert steps(said) == want


@pytest.mark.parametrize("said", [
    "cut", "copy", "paste", "delete", "scroll down", "press enter", "save", "mute", "unmute", "volume up", "make it louder", "go back", "play music",
    "open chrome", "go to youtube", "switch to spotify", "volume to 30", "cut from the part where he laughs to the end", "split the bill", "add a title",
    "remove from 8 to 5 seconds", "delete the file", "fade", "remove the first clip and make it beautiful", "delete the zeroth clip", "type split here",
    "add a title that says Doors open at 5:00", "add a title that says Hello and export it", "add a title that says Rock and play", "remove the last three", "make it faster", "cut it", "go to page two",
    "export it as a gif", "export it as soon as you can", "speed up the video to 200 percent", "fade out the music", "delete everything", "trim the video",
    "stop", "export the audio as wav", "make it better", "keep the first clip", "undo the last three months of work"])
def test_what_is_left_to_others(said):
    assert filmcraft.parse(said) is None


def test_everyday_keys_still_work_and_only_in_front_of_filmcraft():
    assert reflex.parse("cut", exe="filmcraft").steps == [{"do": "key", "keys": "ctrl+x", "times": 1}]
    assert reflex.parse("mute", exe="filmcraft").steps[0]["do"] == "volume"
    assert reflex.parse("play", exe="chrome").steps[0]["do"] == "key"


# ------------------------------------------------------------------- brakes

def test_unreviewed_commands_are_refused():
    for c in ("file.save", "file.saveAs", "file.open", "file.exportMedia", "file.newProject", "history.clear", "prefs.set", "app.quit", "jobs.cancel", ""):
        assert safety.check(film(c), FILM, None).kind == safety.BLOCK
    for c in ("cut", "delete", "export", "undo"):
        assert safety.check(film(c), FILM, None).kind == safety.ALLOW


def test_a_refused_command_never_reaches_filmcraft(app, hands):
    assert not hands.run([film("file.newProject")], FILM).ok and app.lines == []
    with pytest.raises(CraftError):
        hands.crafts["filmcraft"].run("file.newProject", {})
    assert app.lines == []


# ------------------------------------------------------------------ editing

def test_play_pause_and_play_from(app, hands):
    assert say(hands, "play").ok and app.playing
    assert say(hands, "pause").ok and not app.playing
    assert say(hands, "play from 12 seconds").ok and app.playing and app.playhead == 300


def test_going_around(app, hands):
    for said, frame in (("go to the end", 1000), ("go back 5 seconds", 875), ("go to the previous cut", 500), ("go to the next cut", 1000),
                        ("go to the start", 0), ("skip ahead two seconds", 50)):
        assert say(hands, said).ok and app.playhead == frame, said
    res = say(hands, "go to two minutes")
    assert not res.ok and "0:40" in res.error and app.playhead == 50


def test_removing_a_range_closes_the_gap_on_every_track(app, hands):
    res = say(hands, "remove from 5 to 8 seconds")
    assert res.ok and "0:05" in res.done[0] and "0:08" in res.done[0] and "0:37" in res.done[0]
    for kind in "va":
        assert app.names(kind) == [("beach.mp4", 0, 125), ("beach.mp4", 125, 50), ("boat.mp4", 175, 250), ("sunset.mp4", 425, 500)]


def test_the_last_three_seconds(app, hands):
    assert say(hands, "remove the last three seconds").ok and app.names()[-1] == ("sunset.mp4", 500, 425)


def test_removing_keeps_the_users_in_and_out_marks(app, hands):
    app.s["in"], app.s["out"] = 600, 700
    say(hands, "remove from 5 to 8 seconds")
    assert (app.s["in"], app.s["out"]) == (525, 625)


def test_removing_says_when_a_locked_track_stayed(app, hands):
    app.s["a"][0]["locked"] = True
    res = say(hands, "remove from 5 to 8 seconds")
    assert res.ok and "A1" in res.done[0] and "locked" in res.done[0]


def test_removing_past_the_end_or_everything(app, hands):
    assert "0:40" in say(hands, "remove from 50 to 60 seconds").error
    assert "whole video" in say(hands, "remove from 0 to 40 seconds").error
    assert app.undo == []


def test_keeping_only_a_part(app, hands):
    assert say(hands, "keep only 5 to 20 seconds").ok
    assert app.names() == [("beach.mp4", 0, 125), ("boat.mp4", 125, 250)]


def test_splitting_names_the_clip(app, hands):
    app.playhead = 300
    res = say(hands, "split here")
    assert res.ok and "boat.mp4" in res.done[0] and "0:12" in res.done[0]
    assert app.names() == app.names("a") == [("beach.mp4", 0, 250), ("boat.mp4", 250, 50), ("boat.mp4", 300, 200), ("sunset.mp4", 500, 500)]


def test_splitting_where_there_already_is_a_cut(app, hands):
    app.playhead = 250
    assert "already" in say(hands, "split here").error and app.undo == []


def test_which_clip_is_meant(app, hands):
    app.playhead = 300
    assert "boat.mp4" in say(hands, "mute this clip").done[0]
    app.selection = [i["clip"] for i in app.items if i["name"] == "sunset.mp4"]  # a selection says it louder than the playhead
    assert "sunset.mp4" in say(hands, "mute this clip").done[0]
    assert "beach.mp4" in say(hands, "mute the first clip").done[0]
    app.selection = [i["clip"] for i in app.items]
    assert "Several clips" in say(hands, "mute this clip").error
    assert "only 3" in say(hands, "mute the fifth clip").error


def test_the_picture_under_a_title_is_meant_not_the_title(app, hands):
    say(hands, "add a title that says Hello")
    app.selection = []
    assert "beach.mp4" in say(hands, "mute this clip").done[0]


def test_deleting_a_clip_closes_the_gap(app, hands):
    res = say(hands, "delete the second clip")
    assert res.ok and "boat.mp4" in res.done[0] and "0:10" in res.done[0] and "0:20" in res.done[0]
    assert app.names() == app.names("a") == [("beach.mp4", 0, 250), ("sunset.mp4", 250, 500)]


def test_trimming(app, hands):
    assert say(hands, "trim the start of the second clip by 2 seconds").ok and app.names()[1:] == [("boat.mp4", 250, 200), ("sunset.mp4", 450, 500)]
    assert say(hands, "trim two seconds off the end of the second clip").ok and app.names()[1] == ("boat.mp4", 250, 150)
    app.playhead = 275
    assert say(hands, "trim the start to here").ok and app.names()[1] == ("boat.mp4", 250, 125)
    assert "only" in say(hands, "trim the start of this clip by 20 seconds").error


def test_extending_says_how_far_it_really_went(app, hands):
    res = say(hands, "extend the end of this clip by 5 seconds")
    assert res.ok and "2 seconds" in res.done[0] and "no more" in res.done[0]


def test_fading_a_selected_clip_means_that_clip(app, hands):
    app.selection = [app.s["v"][0]["items"][2]["clip"]]
    assert say(hands, "fade out this clip").ok
    assert app.s["v"][0]["transitions"][0]["clip"] == app.selection[0]


def test_stopping_halfway_puts_everything_back(app, hands):
    def alive():
        if len(app.undo) >= 2:
            raise actions.Stopped()
    craft = hands.crafts["filmcraft"]
    craft.begin()
    craft.alive = alive
    with pytest.raises(actions.Stopped):
        craft.run("transition", {"all": True})
    assert app.undo == [] and app.s["v"][0]["transitions"] == []


def test_the_timecode_of_a_frame_reads_back(app):
    for num, den, drop in ((25, 1, False), (24000, 1001, False), (30000, 1001, True), (60000, 1001, True)):
        app.num, app.den, app.drop = num, den, drop
        f = filmcraft.Film(app.inspect())
        for s in (0, 1, 59, 60, 61, 80, 119, 120, 599, 600, 601, 660, 3600, 3661):
            assert filmcraft.seconds(f.clock(f.frame(s))) == s, (num, den, s)


def test_speed(app, hands):
    app.s["v"][0]["items"][0]["reverse"] = True
    res = say(hands, "make this clip twice as fast")
    assert res.ok and "200" in res.done[0] and app.names()[0] == ("beach.mp4", 0, 125) and app.s["v"][0]["items"][0]["reverse"]
    say(hands, "make it twice as fast")
    assert app.s["v"][0]["items"][0]["speed"] == 4
    say(hands, "set the clip to normal speed")
    assert app.s["v"][0]["items"][0]["speed"] == 1


def test_volume(app, hands):
    gain = lambda n=0: round(app.s["a"][0]["items"][n]["gainDb"], 1)
    say(hands, "make the clip louder")
    assert (gain(), gain(1)) == (6, 0)
    say(hands, "set the volume of this clip to 50 percent")
    assert gain() == -6
    say(hands, "turn the video up by 3 decibels")
    assert (gain(), gain(1)) == (-3, 3)
    app.s["a"][0]["items"] = []
    assert "no sound" in say(hands, "make the clip louder").error


def test_muting_a_clip_keeps_its_picture_and_the_selection(app, hands):
    assert say(hands, "mute this clip").ok
    assert not app.s["a"][0]["items"][0]["enabled"] and app.s["v"][0]["items"][0]["enabled"] and app.selection == []
    assert "already" in say(hands, "mute this clip").done[0] and not app.s["a"][0]["items"][0]["enabled"]
    assert say(hands, "unmute this clip").ok and app.s["a"][0]["items"][0]["enabled"]


def test_muting_the_video(app, hands):
    assert say(hands, "mute the video").ok and app.s["a"][0]["muted"]
    assert say(hands, "unmute the video").ok and not app.s["a"][0]["muted"]


def test_fading_the_whole_video(app, hands):
    assert say(hands, "fade in and out over two seconds").ok
    for kind, effect in (("v", "cross_dissolve"), ("a", "constant_power")):
        t = app.s[kind][0]
        assert [(x["clip"], x["edge"], x["effect"], x["duration"]) for x in t["transitions"]] == [
            (t["items"][0]["clip"], "in", effect, 2 * TICKS), (t["items"][2]["clip"], "out", effect, 2 * TICKS)]


def test_a_clip_in_the_middle_does_not_fade_from_black(app, hands):
    """FilmCraft would make that a cross dissolve with its neighbour."""
    assert "dip to black" in say(hands, "fade in the second clip").error and app.undo == []


def test_a_transition_goes_on_the_nearest_cut(app, hands):
    app.playhead = 480
    res = say(hands, "add a cross dissolve")
    assert res.ok and "boat.mp4" in res.done[0] and "sunset.mp4" in res.done[0] and "0:20" in res.done[0]
    right = app.s["v"][0]["items"][2]["clip"]
    assert [(x["clip"], x["edge"]) for x in app.s["v"][0]["transitions"]] == [(right, "in")] and len(app.s["a"][0]["transitions"]) == 1


def test_transitions_everywhere_and_nowhere(app, hands):
    assert say(hands, "add a dip to black between every clip").ok and len(app.s["v"][0]["transitions"]) == 2
    app.s["v"][0]["items"] = app.s["v"][0]["items"][:1]
    assert "no cut" in say(hands, "add a transition").error
    assert "don't know" in hands.run([film("transition", name="star_explosion")], FILM).error


def test_a_title_stays_inside_the_video(app, hands):
    app.playhead = 950
    res = say(hands, "add a title that says Summer in Rome")
    assert res.ok and "Summer in Rome" in res.done[0] and app.names("v", 1) == [("Summer in Rome", 950, 50)] and app.length == 1000
    p = next(p for c, p in app.ran if c == "graphics.newText")
    assert p["newClip"] and "clip" not in p and p["size"] * len("Summer in Rome") * 0.5 < 1920
    app.playhead = 1000
    assert "end" in say(hands, "add a title that says Late").error


def test_a_caption_and_its_new_track_are_one_thing_to_undo(app, hands):
    app.playhead = 100
    assert say(hands, "add a caption that says Hello there").ok and app.s["captions"] == [("Hello there", 100, 3)]
    assert say(hands, "undo").ok and app.undo == [] and not app.s.get("captions")


def test_filmcrafts_own_commands_count_as_edits(app, hands):
    assert hands.run([film("markers.add", name="here")], FILM).ok and say(hands, "undo").ok and app.undo == []


def test_vertical_fills_the_frame(app, hands):
    res = say(hands, "make it vertical")
    assert res.ok and app.size == (1080, 1920) and "sides" in res.done[0]
    scale = float(app.s["v"][0]["items"][0]["effects"][0]["params"]["scale"]["value"][6:-1])
    assert round(scale, 1) == 177.8  # 1080 high footage, 1920 high frame
    assert say(hands, "undo").ok and app.size == (1920, 1080) and app.undo == []


def test_vertical_leaves_titles_whole_and_says_what_moves(app, hands):
    say(hands, "add a title that says Hello")
    app.s["v"][0]["items"][1]["effects"][0]["params"]["scale"]["keyframes"] = 2
    res = say(hands, "make it vertical")
    assert float(app.s["v"][1]["items"][0]["effects"][0]["params"]["scale"]["value"][6:-1]) == 56.25
    assert "boat.mp4" in res.done[0] and "already" in say(hands, "make it vertical").done[0]


# --------------------------------------------------------------------- undo

def test_one_request_is_one_thing_to_undo(app, hands):
    before = app.names()
    say(hands, "mute this clip")
    say(hands, "remove from 5 to 8 seconds and split at 2 seconds")
    assert len(app.undo) == 5
    assert say(hands, "undo").ok and app.names() == before and len(app.undo) == 1
    assert say(hands, "redo").ok and len(app.undo) == 5 and app.names() != before
    assert say(hands, "undo that twice").ok and app.undo == [] and app.s["a"][0]["items"][0]["enabled"]
    assert "nothing to undo" in say(hands, "undo").error


def test_undo_takes_back_the_users_own_work_one_step_at_a_time(app, hands):
    say(hands, "remove from 5 to 8 seconds")
    app.edit("Move Clips")
    assert "Move Clips" in say(hands, "undo").done[0] and len(app.undo) == 3
    assert say(hands, "undo").ok and app.undo == []


def test_undo_works_when_the_history_is_full(app, hands):
    for i in range(200):
        app.edit(f"Nudge {i}")
    before = app.names()
    say(hands, "remove from 5 to 8 seconds")
    assert say(hands, "undo").ok and app.names() == before and app.undo[-1][0] == "Nudge 199"


def test_a_failed_edit_leaves_nothing_behind(app, hands):
    before = app.names()
    app.refuse = {"sequence.extract"}
    res = say(hands, "remove from 5 to 8 seconds")
    assert not res.ok and "locked" in res.error and app.names() == before and app.undo == [] and app.s["in"] is None


# ------------------------------------------------------------------- export

def test_export_runs_on_its_own_and_never_claims_to_be_done(app, hands):
    t = time.monotonic()
    res = say(hands, "export it")
    assert res.ok and time.monotonic() - t < 3 and res.done[0].startswith("exporting")
    p = app.exports[0]
    assert Path(p["path"]) == app.folder / "project" / "holiday.mp4" and p["range"] == "entire" and p["format"] == "h264" and not p.get("wait")
    app.jobs[0].update(progress=0.4, etaSeconds=95.0)
    said = say(hands, "how is the export going").done[0]
    assert "40" in said and "2 minutes" in said and hands.news == []
    app.finish()
    for _ in range(60):
        if hands.news:
            break
        time.sleep(0.05)
    assert hands.news == [(True, "holiday.mp4 is ready, next to the project")]
    assert "ready" in say(hands, "is the export done").done[0]


def test_a_failed_export_is_said_so(app, hands):
    say(hands, "export it")
    app.finish(error="disk full")
    assert "disk full" in say(hands, "how is the export going").done[0]


def test_captions_are_in_the_exported_picture(app, hands):
    """FilmCraft leaves them out unless it is told to."""
    say(hands, "export it")
    assert app.exports[0]["burnCaptions"] is True


def test_an_export_with_missing_footage_is_not_called_ready(app, hands):
    say(hands, "export it")
    app.jobs[0]["offlineMedia"] = [{"name": "boat.mp4"}]
    app.finish()
    for _ in range(60):
        if hands.news:
            break
        time.sleep(0.05)
    assert not hands.news[0][0] and "missing" in hands.news[0][1]


def test_editing_goes_on_during_an_export(app, hands):
    say(hands, "export it")
    assert say(hands, "remove from 5 to 8 seconds").ok and say(hands, "undo").ok and not app.jobs[0]["finished"]


def test_export_never_replaces_a_file(app, hands):
    mine = app.folder / "project" / "holiday.mp4"
    mine.write_text("mine")
    say(hands, "export it")
    say(hands, "export it")
    assert mine.read_text() == "mine" and [Path(p["path"]).name for p in app.exports] == ["holiday 2.mp4", "holiday 3.mp4"]


def test_export_places_names_and_sizes(app, hands):
    say(hands, "export it as Holiday Cut")
    say(hands, "export the video in 720p to my desktop")
    app.project = None
    say(hands, "export it")
    assert [Path(p["path"]).relative_to(app.folder).as_posix() for p in app.exports] == ["project/Holiday Cut.mp4", "desktop/holiday.mp4", "desktop/holiday 2.mp4"]
    assert (app.exports[1]["width"], app.exports[1]["height"]) == (1280, 720)
    hands.run([film("export", name="..\\..\\evil.exe"), film("export", name="con")], FILM)
    assert [Path(p["path"]).parent == app.folder / "desktop" for p in app.exports[-2:]] == [True, True] and Path(app.exports[-2]["path"]).suffix == ".mp4"
    assert not hands.run([film("export", place="C:\\Windows")], FILM).ok


def test_stopping_an_export_removes_the_half_file(app, hands):
    say(hands, "export it")
    path = Path(app.exports[0]["path"])
    assert path.exists()
    res = say(hands, "stop the export")
    assert res.ok and "stopped" in res.done[0] and not path.exists()
    assert "no export" in say(hands, "stop the export").error


def test_stopping_never_deletes_what_it_did_not_write(app, hands):
    """An export the user started in FilmCraft may be writing over a file of theirs."""
    theirs = app.folder / "theirs.mp4"
    app.do_exportMedia({"path": str(theirs)})
    assert say(hands, "stop the export").ok and theirs.exists()


def test_an_export_that_finished_while_stopping_is_kept(app, hands):
    say(hands, "export it")
    app.do_cancel = lambda p: app.finish()
    assert "already" in say(hands, "stop the export").done[0] and Path(app.exports[0]["path"]).exists()


# --------------------------------------------------------- when it can't work

def test_what_the_user_hears_when_it_cannot_work(app, hands, monkeypatch):
    app.open = False
    assert "Open a project" in say(hands, "split here").error
    app.open, app.s["v"][0]["items"], app.s["a"][0]["items"] = True, [], []
    assert "nothing on the timeline" in say(hands, "split here").error
    app.listens = False  # a window the user opened, which has no channel
    hands.crafts["filmcraft"]._link.close()
    assert "Connect FilmCraft" in say(hands, "split here").error and not FilmCraft.ready()
    app.pid = 0
    assert "Open a project in FilmCraft" in say(hands, "split here").error
    monkeypatch.setattr(FilmCraft, "program", classmethod(lambda cls: ""))
    assert "isn't installed" in say(hands, "split here").error


def test_it_waits_while_filmcraft_is_starting(app, hands):
    app.starting = 3
    assert say(hands, "play").ok and app.playing


def test_taking_over_stops_the_wait(app, hands):
    app.starting = 10 ** 6
    threading.Timer(0.3, hands.abort.set).start()
    with pytest.raises(actions.Stopped):
        say(hands, "play")


def test_closing_filmcraft_during_an_export_is_told(app, hands):
    say(hands, "export it")
    app.pid, app.gone = 0, True
    for _ in range(60):
        if hands.news:
            break
        time.sleep(0.05)
    assert hands.news == [(False, "FilmCraft closed before holiday.mp4 was finished")]


# --------------------------------------------------------------- connecting

def test_a_portable_copy_keeps_its_settings_in_data(tmp_path, monkeypatch):
    from wingsuit.crafts import launched
    monkeypatch.setattr(launched.Craft, "where", classmethod(lambda cls: (tmp_path / "FilmCraftData", 5)))
    assert FilmCraft.where() == (tmp_path / "data", 5)
    monkeypatch.setattr(launched.Craft, "where", classmethod(lambda cls: (tmp_path / "Filmcraft", 5)))
    assert FilmCraft.where() == (tmp_path / "Filmcraft", 5)


def test_a_wrong_token_is_a_plain_error(app, hands, monkeypatch):
    app.token = "00" * 32
    res = say(hands, "play")
    assert not res.ok and app.ran == [] and not app.playing


# ------------------------------------------------------------------- Claude

def test_claude_sees_the_timeline(app, hands):
    app.playhead = 300
    say(hands, "export it")
    said = hands.crafts["filmcraft"].describe()
    for part in ("1920 x 1080", "25 frames", "0:40", "0:12", "beach.mp4", "V1", "holiday.mp4"):
        assert part in said, part
    assert len(said) < 1500


def test_claude_edits_by_clip_number_and_gets_to_see_a_title(app, hands):
    clip = app.s["v"][0]["items"][1]["clip"]
    claude = FakeClaude(msg(tool(1, name="film", commands=[{"command": "delete", "params": {"clip": clip}},
                                                           {"command": "title", "params": {"text": "Hi", "at": "0:02"}}], finish=True, say="Done.")),
                        msg(text("Looks good.")))
    b = brain(claude)
    b.hands = hands
    assert b.ask("make it nicer", SNAP).text == "Looks good."
    assert [n for n, *_ in app.names()] == ["beach.mp4", "sunset.mp4"] and app.names("v", 1)[0][1] == 50
    assert "image/jpeg" in str(claude.sent[1])


def test_claude_cannot_smuggle_bad_values(app, hands):
    for bad in (film("split", at="soon"), film("cut", **{"from": 8, "to": 5}), film("speed", percent=-5), film("speed", percent="nan"),
                film("trim", edge="middle", seconds=1), film("fade"), film("title", text=" "), film("shape", shape="round"),
                film("volume"), film("delete", clip=99999), film("export", height=5), film("undo", times="many"), film("go")):
        assert not hands.run([bad], FILM).ok, bad
    assert app.undo == [] and app.exports == []


def test_the_tool_text_is_compact():
    from wingsuit.crafts.photocraft import PhotoCraft
    assert len(FilmCraft.TOOL["description"]) < 0.5 * len(PhotoCraft.TOOL["description"])
    assert all(c in FilmCraft.TOOL["description"] for c in FilmCraft.OURS) and crafts.by_tool("film") is FilmCraft
