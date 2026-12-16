"""Acting on the first part of a sentence while the rest is still being said."""
import queue
import threading
import time
from types import SimpleNamespace as NS

import pytest

from wingsuit import control, core, early, reflex, routines
from wingsuit.actions import Result, Stopped
from wingsuit.brain import Reply
from wingsuit.screen import Snapshot

NAMES = ("google chrome", "spotify", "notepad", "word", "windows powershell", "registry editor", "settings", "visual studio code", "wordpad")


@pytest.fixture(autouse=True)
def pc(monkeypatch, tmp_path):
    monkeypatch.setattr(control, "find_window", lambda *a: None)
    monkeypatch.setattr(reflex.obsidian, "available", lambda: False)


@pytest.fixture
def apps(tmp_path):
    a = control.Apps(tmp_path / "apps.json")
    a.apps = {n: n for n in NAMES}
    return a


def say(words, apps):
    """Speaks word by word, and returns what started early with the words heard by then."""
    s, out, w = early.Sentence(), [], words.split()
    for i in range(1, len(w) + 1):
        if step := s.hear(" ".join(w[:i]), apps):
            out.append((step.get("app") or step.get("url") or step, " ".join(w[:i])))
    return out


@pytest.mark.parametrize("said, want", [
    ("open up Chrome and play ACDC on YouTube", [("chrome", "open up Chrome and play")]),
    ("Can you open Spotify, then play some jazz", [("spotify", "Can you open Spotify, then play")]),
    ("open Chrome and open Spotify and play some jazz", [("chrome", "open Chrome and open"), ("spotify", "open Chrome and open Spotify and play")]),
    ("open YouTube and search for cats", [("youtube.com", "open YouTube and search")]),
    ("open Notepad and type rock and roll and open Chrome", [("notepad", "open Notepad and type")]),
])
def test_a_finished_part_starts_early(said, want, apps):
    assert say(said, apps) == want


@pytest.mark.parametrize("said", [
    "open Chrome", "type rock and roll", "type open Chrome and play music", "write open Chrome and go home", "search for salt and pepper",
    "search for salt and play jazz", "don't open Chrome and play music", "please don't open Chrome and play music", "open Chrome settings and click sync",
    "if it rains open Chrome and play jazz", "he said open Chrome and play jazz", "open Chrome no, open Spotify", "open Chrome, no, open Spotify",
    "open Chrome and Spotify", "open visual and type hello", "open PowerShell and type dir", "open registry editor and go to run", "open Word and write a letter",
    "close Chrome and open Spotify", "press enter and open Chrome", "delete this and open Chrome", "open my notes and add milk", "open example.com and click login",
    "take a screenshot and open Chrome", "type hello then open Chrome and play jazz",
])
def test_everything_else_waits_for_the_end(said, apps):
    assert say(said, apps) == []


def test_word_may_come_forward_early_only_when_it_is_open(apps, monkeypatch):
    monkeypatch.setattr(control, "find_window", lambda name, *a: {"hwnd": 1, "title": "Letter - Word"} if name == "word" else None)
    assert [a for a, _ in say("switch to Word and type hello", apps)] == ["word"]


def test_words_that_still_change_do_not_count(apps):
    s = early.Sentence()
    assert s.hear("open word", apps) is None and s.hear("open wordpad and type", apps) is None
    assert s.hear("open wordpad and type hi", apps)["app"] == "wordpad"


def test_hearing_the_start_differently_ends_early_action(apps):
    s = early.Sentence()
    s.hear("open Chrome", apps)
    assert s.hear("open Chrome and open", apps)
    for words in ("open Krone and open Spotify", "open Chrome and open Spotify and play", "open Chrome and open Spotify and play it"):
        assert s.hear(words, apps) is None


def test_what_is_left(apps):
    name = ("app", "google chrome", False)
    assert early.left("Open up Chrome, and play ACDC on YouTube.", [name], apps) == "play ACDC on YouTube."
    assert early.left("Open Chrome.", [name], apps) == "" and early.left("Open Spotify and play jazz", [name], apps) is None


def test_the_name_of_a_step_does_not_depend_on_what_is_open(apps, monkeypatch):
    before = early.action("switch to chrome", apps), early.action("go to youtube", apps)
    monkeypatch.setattr(control, "find_window", lambda *a: {"hwnd": 1, "title": "x"})
    after = early.action("switch to chrome", apps), early.action("go to youtube", apps)
    assert [a[0] for a in before] == [a[0] for a in after] and before[0][1] != after[0][1]


# ------------------------------------------------------------ the whole way

class Hands:
    def __init__(self):
        self.abort, self.nudge, self.ran, self.gliding, self.typed = threading.Event(), threading.Event(), [], False, False
        self.crafts, self.slow, self.bad = {"x": NS(begin=lambda: None)}, 0.0, ()

    def run(self, steps, snap=None):
        self.ran.append(steps)
        end = time.monotonic() + self.slow
        while time.monotonic() < end:
            if self.abort.is_set():
                raise Stopped()
            time.sleep(.005)
        if steps[0].get("app") in self.bad:
            return Result(ok=False, error="step 1 (open) failed: no window")
        return Result(done=[f"opened {s['app']}" if "app" in s else s["do"] for s in steps])


@pytest.fixture
def pilot(apps, monkeypatch, tmp_path):
    monkeypatch.setattr(control, "foreground", lambda: 0)
    p = core.Pilot.__new__(core.Pilot)
    p.cfg, p.apps, p.hands, p.asked, p.shown = {"keep_log": False, "early": True}, apps, Hands(), [], []
    p.ui, p.speak, p.hush = lambda state, text="", *a: p.shown.append((state, text)), lambda t: None, lambda: None
    p.busy, p.asking, p._jobs, p._answer = threading.Event(), threading.Event(), queue.Queue(), queue.Queue()
    p.live, p.rule, p.last, p._snap, p._parting, p.sentence, p._asked = False, "", {}, None, False, early.Sentence(), ("", -1e9)
    p._screen = lambda: Snapshot(5, "Chrome", "chrome")
    p._spend = lambda d: None
    p.routines = routines.Routines(tmp_path / "commands.json")
    p.replies = []

    def ask(text, snap, live=False, done=""):
        p.asked.append((text, live, done))
        return p.replies.pop(0) if p.replies else Reply(text="ok", calls=1)
    p.brain = NS(ask=ask, interrupt=p.hands.abort.set, steer=lambda text, missed: p.asked.append(("steer", text)))
    threading.Thread(target=p._work, daemon=True).start()
    return p


def speak(p, words, final=None, wait=True):
    p.begin_sentence()
    w = words.split()
    for i in range(1, len(w) + 1):
        p.hear_part(" ".join(w[:i]))
    p.hear(final or words)
    return settle(p) if wait else None


def settle(p):
    end = time.monotonic() + 3
    while not p.last.get("finished") and time.monotonic() < end:
        time.sleep(.005)
    return p.last


CHROME = {"do": "open", "app": "chrome"}


def test_each_part_runs_once_and_claude_hears_what_is_done(pilot):
    last = speak(pilot, "open up Chrome and play ACDC on YouTube")
    assert pilot.hands.ran == [[CHROME]] and last["early"] == "opened chrome"
    assert pilot.asked == [("open up Chrome and play ACDC on YouTube", False, "opened chrome")]


def test_the_rest_runs_in_the_spoken_order_even_when_the_first_part_is_slow(pilot):
    pilot.hands.slow = .1
    speak(pilot, "open Chrome and open Spotify and type rock and roll")
    assert pilot.hands.ran == [[CHROME], [{"do": "open", "app": "spotify"}], [{"do": "type", "text": "rock and roll"}]] and not pilot.asked


def test_a_corrected_sentence_repeats_nothing_and_says_what_happened(pilot):
    speak(pilot, "open Chrome and open", final="open Spotify")
    assert pilot.hands.ran == [[CHROME], [{"do": "open", "app": "spotify"}]]
    assert pilot.shown[-1] == ("done", "Opened spotify. Before that I opened chrome")


def test_a_step_is_not_repeated_when_only_the_order_was_misheard(pilot):
    speak(pilot, "volume up and open", final="open Spotify and volume up")
    assert [s for run in pilot.hands.ran for s in run] == [{"do": "volume", "change": 10}, {"do": "open", "app": "spotify"}]


def test_a_part_that_failed_gets_another_try_at_the_end(pilot):
    pilot.hands.bad = ("chrome",)
    speak(pilot, "open Chrome and open Spotify and play jazz")
    assert pilot.hands.ran == [[CHROME]] and pilot.asked[0][2] == ""


def test_stopping_while_talking_drops_the_rest_of_the_sentence(pilot):
    pilot.hands.slow = 1
    pilot.begin_sentence()
    for words in ("open Chrome", "open Chrome and open", "open Chrome and open Spotify", "open Chrome and open Spotify and play"):
        pilot.hear_part(words)
    time.sleep(.05)
    pilot.stop()  # Esc twice, or the mouse
    pilot.hear("open Chrome and open Spotify and play jazz")
    time.sleep(.1)
    assert pilot.hands.ran == [[CHROME]] and not pilot.asked and pilot.shown[-1][0] == "done" and "Stopped" in pilot.shown[-1][1]


def test_stopping_after_the_last_word_drops_what_was_waiting(pilot):
    pilot.hands.slow = .5
    speak(pilot, "open Chrome and open Spotify and play jazz", wait=False)
    time.sleep(.05)
    pilot.stop()
    time.sleep(.15)
    assert pilot.hands.ran == [[CHROME]] and not pilot.asked


def test_the_next_sentence_is_not_stopped_by_the_last_one(pilot):
    speak(pilot, "open Chrome and open Spotify")
    pilot.stop()
    pilot.last, pilot.hands.ran = {}, []
    speak(pilot, "open Notepad and type hi")
    assert pilot.hands.ran == [[{"do": "open", "app": "notepad"}], [{"do": "type", "text": "hi"}]]


def test_nothing_starts_early_during_a_request_or_a_question_or_when_turned_off(pilot):
    parts = ("open Chrome", "open Chrome and play", "open Chrome and play jazz")
    pilot.busy.set()
    [pilot.hear_part(w) for w in parts]
    pilot.busy.clear()
    pilot.asking.set()
    [pilot.hear_part(w) for w in parts]
    pilot.asking.clear()
    pilot.cfg["early"] = False
    [pilot.hear_part(w) for w in parts]
    time.sleep(.05)
    assert not pilot.hands.ran


def test_an_abandoned_sentence_leaves_nothing_behind(pilot):
    pilot.begin_sentence()
    [pilot.hear_part(w) for w in ("open Chrome", "open Chrome and play")]
    time.sleep(.05)
    speak(pilot, "open Chrome")  # the first one never ended, for example because the key was used as a shortcut
    assert pilot.hands.ran == [[CHROME], [CHROME]]


def test_live_mode_asks_again_when_claude_ignores_a_plain_command(pilot):
    pilot.live = True
    pilot.replies = [Reply(text="ignore", cost=.1), Reply(text="Here it is.", calls=1, cost=.1)]
    last = speak(pilot, "make a canvas of ideas for a birthday party")
    assert [a[1] for a in pilot.asked] == [True, False] and last["reply"] == "Here it is." and last["cost"] == .2


@pytest.mark.parametrize("said", ["make sure you lock the door, honey", "he made a cake", "yeah play it cool", "so I opened the door"])
def test_live_mode_still_ignores_talk(pilot, said):
    pilot.live, pilot.replies = True, [Reply(text="ignore")]
    speak(pilot, said)
    assert len(pilot.asked) == 1 and pilot.shown[-1] == ("idle", "")


def test_the_microphone_announces_each_new_sentence():
    from wingsuit.audio import Ears
    e, n = Ears(None, None, None, None, None), []
    e.on_begin = lambda: n.append(1)
    e.begin(), e.cancel(), e.begin()
    assert len(n) == 2


def test_claude_is_told_not_to_repeat_it(monkeypatch):
    from tests.test_brain import SNAP, FakeClaude, brain, msg, text
    b = brain(FakeClaude(msg(text("Playing."))))
    b.ask("open Chrome and play jazz", SNAP, False, "opened google chrome")
    assert "Already done while they were still speaking: opened google chrome. Do not do that again" in str(b.client.sent[0])


def test_a_taught_command_runs_without_claude(pilot):
    speak(pilot, "When I say good morning, open Chrome and open Spotify.", wait=False)
    assert pilot.hands.ran == [] and pilot.shown[-1][1].startswith("Learned")
    assert speak(pilot, "Good morning.")["routine"] == "good morning"
    assert pilot.hands.ran == [[CHROME, {"do": "open", "app": "spotify"}]] and not pilot.asked


def test_a_taught_request_for_claude_is_never_taken_for_talk(pilot):
    pilot.live = True
    speak(pilot, "When I say wrap it up, write a summary of this page", wait=False)
    speak(pilot, "Wrap it up")
    assert pilot.asked == [("write a summary of this page", False, "")]
