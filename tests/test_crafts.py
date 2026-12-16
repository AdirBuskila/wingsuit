"""What must hold for every Craft app, whichever are added."""
import pytest

from wingsuit import crafts, reflex, safety
from wingsuit.actions import Hands
from wingsuit.screen import Snapshot

APPS = list(crafts.APPS.values())


def test_every_app_can_be_told_apart():
    for what in (lambda a: a.EXE, lambda a: a.NAME, lambda a: a.LABEL, lambda a: a.TOOL["name"]):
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
