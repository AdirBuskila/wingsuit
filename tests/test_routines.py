import json
import time
from types import SimpleNamespace as NS

import pytest

from wingsuit import early, reflex, routines
from wingsuit.audio import more_to_come
from wingsuit.core import TAKEN


class Apps:
    ALIASES = {}
    apps = {"notepad": "1", "paint": "2", "spotify": "3"}

    def find(self, name):
        return (name, self.apps[name]) if name in self.apps else None


@pytest.fixture
def mine(tmp_path):
    return routines.Routines(tmp_path / "commands.json")


@pytest.mark.parametrize("said, name, what", [
    ("When I say good morning, open Gmail and set the volume to 40.", "good morning", "open Gmail and set the volume to 40"),
    ("when I say good morning open Gmail", "good morning", "open Gmail"),
    ("From now on, when I say movie night, then turn the volume up.", "movie night", "turn the volume up"),
    ("Whenever I say “focus mode”, please close Spotify", "focus mode", "close Spotify"),
    ("Every time I say the words wrap it up, you should write a summary of this page.", "wrap it up", "write a summary of this page"),
    ("When I say good morning, Wingsuit, open Gmail.", "good morning wingsuit", "open Gmail"),
])
def test_a_lesson_is_understood(said, name, what):
    assert routines.lesson(said) == (name, what)


@pytest.mark.parametrize("said", ["Open Notepad and write when I say go.", "When I snap my fingers, hit send.", "What time is it?",
                                  "When I said good morning, open was my answer.", "Type when I say jump."])
def test_other_sentences_are_not_lessons(said):
    assert routines.lesson(said) is None


def test_teach_use_change_list_forget(mine):
    assert mine.handle("When I say good morning, open Notepad and open Paint.", Apps(), TAKEN)[:2] == \
        ("done", "Learned. Say “good morning” to open Notepad and open Paint")
    assert mine.match("Good morning!") == mine.match("Good mornin") == "good morning"
    assert not mine.match("Good evening") and not mine.match("Good morning everyone") and not mine.match("")
    assert routines.Routines(mine.path).all == {"good morning": "open Notepad and open Paint"}  # survives a restart
    assert mine.handle("When I say good morning, write a poem about today", Apps(), TAKEN)[1] == \
        "Changed. Say “good morning” to write a poem about today. This one uses Claude"
    assert "good morning" in mine.handle("What are my commands?", Apps(), TAKEN)[2]
    assert mine.handle("Forget good morning", Apps(), TAKEN)[0] == "done" and not mine.all
    assert json.loads(mine.path.read_text("utf-8")) == {}
    assert mine.handle("Forget good morning", Apps(), TAKEN) is None  # nothing of ours: goes on as any sentence


@pytest.mark.parametrize("said, why", [
    ("When I say stop it, open Notepad", "already does"), ("When I say go ahead, open Notepad", "already does"),
    ("When I say open Paint, open Notepad", ""), ("When I say select all, open Notepad", "already does"),
    ("When I say work, open Notepad", "two words"), ("When I say good morning", "didn't catch"),
    ("When I say one two three four five six seven eight, open Notepad", "seven words"),
])
def test_what_it_refuses_to_learn(mine, said, why):
    state, text, _ = mine.handle(said, Apps(), TAKEN)
    assert state == "error" and why in text and not mine.all


def test_a_damaged_file_is_kept_aside(tmp_path):
    p = tmp_path / "commands.json"
    p.write_text("{oops", "utf-8")
    assert routines.Routines(p).all == {} and (tmp_path / "commands.broken.json").read_text("utf-8") == "{oops"


def test_a_pause_after_the_name_is_waited_for():
    assert more_to_come("When I say good morning,") > .8 and more_to_come("Good morning.") == 0


def test_nothing_starts_early_while_teaching():
    s = early.Sentence()
    for said in ("When I say good", "When I say good morning, open Notepad", "When I say good morning, open Notepad and open",
                 "When I say good morning, open Notepad and open Paint", "When I say good morning, open Notepad and open Paint and play"):
        assert s.hear(said, Apps()) is None
