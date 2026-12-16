"""Finger snaps, cards, recordings and talking over a running request."""
import threading
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

from tests.test_brain import SNAP, FakeClaude, brain, msg, text, tool
from tests.test_logic import el, steps
from wingsuit import brain as brain_module
from wingsuit import reflex, safety
from wingsuit.core import SEND
from wingsuit.screen import Snapshot
from wingsuit.snaps import RATE, Snaps

rng = np.random.default_rng(7)


def click(ms=12, freq=2600, loud=0.6):
    t = np.arange(int(RATE * 0.06)) / RATE
    return (loud * np.exp(-t / (ms / 4000)) * (np.sin(2 * np.pi * freq * t) + 0.4 * rng.standard_normal(len(t)))).astype(np.float32)


def room(seconds, level=0.001):
    return (level * rng.standard_normal(int(RATE * seconds))).astype(np.float32)


def count(audio, idle=10_000):
    got = []
    s = Snaps(lambda: got.append(1), idle_ms=lambda: idle)
    for i in range(0, len(audio), 512):
        s.feed(audio[i:i + 512])
    return len(got)


def test_a_snap_is_heard_once():
    assert count(np.concatenate([room(0.5), click(), room(0.5)])) == 1


def test_not_a_snap():
    t = np.arange(RATE) / RATE
    voice = (0.2 * np.sin(2 * np.pi * 140 * t) * (1 + np.sin(2 * np.pi * 4 * t))).astype(np.float32)
    thud = (0.6 * np.exp(-t[:3000] / 0.02) * np.sin(2 * np.pi * 90 * t[:3000])).astype(np.float32)
    for sound in (room(1), voice, thud, np.concatenate([click()] * 6)[:5000]):
        assert count(np.concatenate([room(0.5), sound, room(0.5)])) == 0


def test_typing_is_not_snapping():
    assert count(np.concatenate([room(0.5), click(), room(0.5)]), idle=50) == 0


@pytest.mark.parametrize("said, want", [
    ("Take a screenshot.", [{"do": "capture", "whole_screen": False}]),
    ("Take a screenshot of the screen", [{"do": "capture", "whole_screen": True}]),
    ("Make a three second screen recording.", [{"do": "record", "seconds": 3, "whole_screen": False}]),
    ("Record the screen for five seconds", [{"do": "record", "seconds": 5, "whole_screen": True}]),
    ("Keep scrolling.", [{"do": "scroll", "direction": "down", "keep": True}]),
    ("Make a shopping list, flour, sugar and cocoa.",
     [{"do": "card", "title": "Shopping list", "text": "• flour\n• sugar\n• cocoa"}]),
    ("Make a packing list, boots, rain jacket, and snacks.",
     [{"do": "card", "title": "Packing list", "text": "• boots\n• rain jacket\n• snacks"}]),
    ("Close the card", [{"do": "card", "title": "", "text": ""}]),
    ("Make a list with all the ingredients", None),
    ("Make a list of my files and folders", None),
    ("Record this song for me", None),
])
def test_new_instant_commands(said, want):
    assert steps(said) == want


@pytest.mark.parametrize("said, rule", [
    ("From now on, every time I snap my fingers, can you hit send?", "hit send"),
    ("Whenever I clap my hands, scroll down", "scroll down"),
    ("Forget the snaps", "off"),
])
def test_snap_rules(said, rule):
    assert reflex.parse(said).rule == rule


def test_a_snap_can_only_press_plain_send():
    assert SEND.fullmatch("Send") and SEND.fullmatch("Send ‪(Ctrl-Enter)‬") and SEND.fullmatch("Send message")
    assert not any(SEND.fullmatch(n) for n in ("Send money", "Send payment", "Send and archive", "Resend", "Delete"))


def test_gmail_send_button_is_found_by_its_plain_name():
    snap = Snapshot(title="Gmail", elements=[el(0, "button", "Send ‪(Ctrl-Enter)‬"), el(1, "button", "More send options")])
    assert steps("Click send", snap) == [{"do": "click", "id": 0}]


def test_reply_opens_a_draft_but_never_posts_one(monkeypatch):
    import re
    from wingsuit import actions
    asked = []
    h = actions.Hands(None, None, lambda what: asked.append(what) or False, lambda *a: None)
    monkeypatch.setattr(actions.control, "foreground", lambda: 1)
    h.drafts = re.compile("reply", re.I)
    button, step = el(0, "button", "Reply"), {"do": "click", "id": 0}
    empty = Snapshot(elements=[button])
    assert h._gate(step, button, empty) is False and not asked
    written = Snapshot(elements=[button, el(1, "edit", "Post your reply", focused=True, value="so true")])
    with pytest.raises(actions.StepError):
        h._gate(step, button, written)
    h.typed = True
    with pytest.raises(actions.StepError):
        h._gate(step, button, empty)
    assert len(asked) == 2


def test_pasting_lines_is_not_pressing_enter():
    step, chat = {"do": "type", "text": "a\nb", "paste": True}, el(0, "edit", "Message", focused=True)
    assert safety.check(step, Snapshot(exe="chrome", elements=[chat]), None).kind == safety.ALLOW
    assert safety.check(step, Snapshot(exe="powershell", title="t", elements=[chat]), None).kind == safety.CONFIRM


def test_line_breaks_in_a_message_never_send_it():
    box = el(0, "edit", "Message", focused=True)
    step = {"do": "type", "text": "Hi\nBye"}
    assert safety.check(step, Snapshot(exe="chrome", elements=[box]), None).kind == safety.CONFIRM
    box.multiline = True
    web = Snapshot(exe="chrome", elements=[box])
    assert safety.check(step, web, None).kind == safety.ALLOW
    assert safety.check({"do": "key", "keys": "enter"}, web, None).kind == safety.CONFIRM
    assert safety.check({"do": "key", "keys": "shift+enter"}, web, None).kind == safety.ALLOW
    assert safety.check({"do": "key", "keys": "ctrl+shift+enter"}, web, None).kind == safety.CONFIRM
    assert safety.check(step, Snapshot(exe="powershell", title="t", elements=[box]), None).kind == safety.CONFIRM


def test_repeat_is_for_game_keys_only():
    go = lambda *k: safety.check({"do": "repeat", "sequence": list(k)}, Snapshot(), None).kind
    assert go("left", "down") == safety.ALLOW
    assert go("left", "enter") == go("delete") == go("alt+f4") == safety.BLOCK


def test_words_said_meanwhile_reach_claude():
    c = FakeClaude(msg(tool(1, steps=[{"do": "key", "keys": "left"}])), msg(text("Done.")), delay=0.15)
    b = brain(c)
    out = []
    t = threading.Thread(target=lambda: out.append(b.ask("play the game", SNAP)))
    t.start()
    time.sleep(0.05)
    b.steer("go faster", lambda: out.append("missed"))
    t.join(3)
    assert out[0].text == "Done."
    last = c.sent[1][-1]["content"]
    assert last[0]["type"] == "tool_result" and "User says now: go faster" in last[-1]["text"]


def test_words_said_during_the_last_answer_are_not_lost():
    c = FakeClaude(msg(text("Done.")), msg(text("Bigger now.")), delay=0.15)
    b = brain(c)
    out = []
    t = threading.Thread(target=lambda: out.append(b.ask("add the logo", SNAP)))
    t.start()
    time.sleep(0.05)
    b.steer("make it bigger", lambda: out.append("missed"))
    t.join(3)
    assert out[0].text == "Bigger now."


def test_words_after_the_end_start_a_new_request():
    b, missed = brain(FakeClaude(msg(text("Done.")))), threading.Event()
    b.ask("hello", SNAP)
    b.steer("and now this", missed.set)
    assert missed.wait(1)


@pytest.mark.parametrize("said, asks", [("Can you read this recipe and make it a list?", False), ("Open my email", True)])
def test_camera_needs_the_users_own_words(monkeypatch, said, asks):
    asked = []
    monkeypatch.setattr(brain_module.capture, "webcam", lambda: "jpeg")
    b = brain(FakeClaude(msg(tool(1, name="look", source="camera")), msg(text("Ok."))))
    b.hands.confirm = lambda what: asked.append(what) or False
    b.hands.show = lambda *a: None
    b.ask(said, SNAP)
    assert bool(asked) == asks


def test_long_sentences_get_time_for_another_one():
    from wingsuit.audio import more_to_come
    for quick in ("", "Stop.", "Open Notepad.", "Switch to trail guide.", "Close the card."):
        assert more_to_come(quick) == 0
    assert more_to_come("Take a screenshot of the chart and attach it in a reply to Leah's email.") > 0
    assert more_to_come("Open my mail and") > 0


@pytest.mark.parametrize("reply, live, want", [
    ("ignore", True, True), ("Ignore.", False, True), ("I'll ignore", True, True),
    ("The user says they ran the tests, so I'll acknowledge and wait.\n\nGot it.", True, True),
    ("The user guide is open.", False, False), ("It is 17 degrees.", True, False)])
def test_overheard_talk_gets_no_answer(reply, live, want):
    from wingsuit.core import not_for_us
    assert not_for_us(reply, live) == want


def test_virtual_and_infrared_cameras_are_skipped():
    from wingsuit.capture import _NOT_A_CAMERA
    names = ["USB2.0 HD UVC WebCam", "USB2.0 IR UVC WebCam", "OBS Virtual Camera", "Logitech BRIO"]
    assert [n for n in names if not _NOT_A_CAMERA.search(n)] == ["USB2.0 HD UVC WebCam", "Logitech BRIO"]


def test_two_threads_can_start_reading_the_screen_at_once():
    """The first command after a start died when the peek and the command set this up together."""
    import subprocess
    import sys
    code = ("import sys, threading\nfrom wingsuit.screen import Eyes\nb, bad = threading.Barrier(4), []\n"
            "def go():\n    b.wait()\n    try:\n        Eyes()._uia()\n    except Exception as e:\n        bad.append(e)\n"
            "ts = [threading.Thread(target=go) for _ in range(4)]\n[t.start() for t in ts]\n[t.join() for t in ts]\nsys.exit(len(bad))")
    assert [subprocess.run([sys.executable, "-c", code]).returncode for _ in range(4)] == [0] * 4


def test_our_own_clicks_fall_through_the_flyer(monkeypatch):
    from wingsuit import control
    styles = {7: 0x80000, 8: 0x80000}
    monkeypatch.setattr(control, "user32", NS(GetWindowLongW=lambda h, i: styles[h.value], SetWindowLongW=lambda h, i, v: styles.__setitem__(h.value, v)))
    g = control.Ghost()
    g.on()
    assert styles == {7: 0x80000, 8: 0x80000}  # the app has not given its windows yet
    g.windows, g.HOLD = [7, 8], .1
    g.on()
    assert all(s & g.THROUGH for s in styles.values())
    time.sleep(.06)
    g.on()  # another click keeps it going
    time.sleep(.06)
    assert all(s & g.THROUGH for s in styles.values())
    time.sleep(.15)
    assert styles == {7: 0x80000, 8: 0x80000} and not g.active  # the user can click the flyer again


def test_a_new_window_left_behind_the_others_is_brought_forward(monkeypatch):
    from wingsuit import actions
    open_now, focused = [], []
    c = actions.control
    monkeypatch.setattr(c, "foreground", lambda: 1)
    monkeypatch.setattr(c, "windows", lambda: list(open_now))
    monkeypatch.setattr(c, "wait_new_foreground", lambda *a: False)
    monkeypatch.setattr(c, "find_window", lambda *a: open_now[0] if open_now else None)
    monkeypatch.setattr(c, "focus", lambda hwnd: focused.append(hwnd) or True)
    apps = NS(find=lambda n: ("notepad", "id"), launch=lambda i: open_now.append({"hwnd": 9, "title": "Untitled - Notepad"}))
    h = actions.Hands(apps, NS(snapshot=lambda *a: Snapshot()), lambda w: True, lambda *a: None)
    assert h.run([{"do": "open", "app": "notepad"}], Snapshot()).done == ["opened notepad"] and focused == [9]


def test_a_photo_edit_brings_the_photo_app_to_the_front(monkeypatch):
    from wingsuit import actions
    focused, front = [], ["obsidian"]
    c = actions.control
    monkeypatch.setattr(c, "foreground", lambda: 1)
    monkeypatch.setattr(c, "exe_of", lambda h: front[0])
    monkeypatch.setattr(c, "windows", lambda: [{"hwnd": 1, "exe": "obsidian"}, {"hwnd": 5, "exe": actions.photocraft.EXE}])
    monkeypatch.setattr(c, "focus", focused.append)
    actions.Hands._show_photos()
    front[0] = actions.photocraft.EXE
    actions.Hands._show_photos()  # already in front, left alone
    assert focused == [5]
