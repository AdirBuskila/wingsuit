"""The conversation with Claude, replayed from scripted responses. No network, no real clicks."""
import asyncio
import threading
import time
from types import SimpleNamespace as NS

import pytest

from wingsuit.actions import Result, Stopped
from wingsuit.brain import Brain
from wingsuit.screen import Element, Snapshot


def tool(i, **args):
    return NS(type="tool_use", id=f"t{i}", name=args.pop("name", "act"), input=args)


def text(s):
    return NS(type="text", text=s)


def msg(*content, stop=None, tokens=100):
    stop = stop or ("tool_use" if any(c.type == "tool_use" for c in content) else "end_turn")
    return NS(content=list(content), stop_reason=stop,
              usage=NS(input_tokens=tokens, cache_read_input_tokens=0, cache_creation_input_tokens=0))


class FakeClaude:
    def __init__(self, *script, delay=0.0):
        self.script, self.sent, self.delay, self.messages = list(script), [], delay, self

    def stream(self, **kw):
        self.sent.append([dict(m) for m in kw["messages"]])
        check_valid(kw["messages"])
        outer = self

        class S:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def get_final_message(self):
                await asyncio.sleep(outer.delay)
                return outer.script.pop(0)
        return S()


def check_valid(messages):
    """The API rejects a history where any tool call lacks a result in the next message."""
    for a, b in zip(messages, messages[1:]):
        if a["role"] == "assistant":
            want = {c.id for c in a["content"] if c.type == "tool_use"}
            got = {c["tool_use_id"] for c in b["content"] if c["type"] == "tool_result"}
            assert want == got
    assert messages[-1]["role"] == "user"


class FakeHands:
    def __init__(self, *results):
        self.abort, self.results, self.ran = threading.Event(), list(results), []

    def run(self, steps, snap):
        self.ran.append(steps)
        r = self.results.pop(0) if self.results else Result(done=["ok"])
        if isinstance(r, Exception):
            raise r
        return r


SNAP = Snapshot(1, "Inbox", "chrome", [Element(0, "button", "Compose", (0, 0, 10, 10))])


def brain(claude, *results):
    b = Brain(FakeHands(*results), "claude-haiku-5-5", "low", client=claude)
    b.eyes = NS(settled=lambda abort: SNAP)
    return b


def test_finish_needs_one_round_trip():
    b = brain(FakeClaude(msg(tool(1, steps=[{"do": "click", "id": 0}], finish=True, say="Opened."))))
    r = b.ask("compose", SNAP)
    assert (r.text, r.calls, r.error, len(b.client.sent)) == ("Opened.", 1, "", 1)


def test_next_request_answers_the_finished_call():
    b = brain(FakeClaude(msg(tool(1, steps=[], finish=True)), msg(text("Hi."))))
    b.ask("one", SNAP)
    assert b.ask("two", SNAP).text == "Hi."  # FakeClaude checks that the history is valid


def test_finish_is_ignored_when_a_step_fails():
    b = brain(FakeClaude(msg(tool(1, steps=[{"do": "click", "id": 0}], finish=True, say="Done.")), msg(text("It failed."))),
              Result(ok=False, error="step 1 failed"))
    r = b.ask("x", SNAP)
    assert r.text == "It failed."
    assert "step 1 failed" in b.client.sent[1][-1]["content"][0]["content"]


def test_calls_after_a_failure_do_not_run():
    b = brain(FakeClaude(msg(tool(1, steps=[{"do": "key"}]), tool(2, steps=[{"do": "click"}])), msg(text("no"))),
              Result(ok=False, error="bad"))
    b.ask("x", SNAP)
    assert len(b.hands.ran) == 1


def test_cut_off_call_never_runs():
    b = brain(FakeClaude(msg(tool(1, steps=[{"do": "click"}]), stop="max_tokens"), msg(text("again"))))
    assert b.ask("x", SNAP).text == "again" and b.hands.ran == []


@pytest.mark.parametrize("args", [{"steps": "click"}, {"steps": ["click"]}, {}])
def test_malformed_input_never_runs(args):
    b = brain(FakeClaude(msg(tool(1, **args)), msg(text("sorry"))))
    assert b.ask("x", SNAP).text == "sorry" and b.hands.ran == []


def test_user_takeover_then_new_request():
    b = brain(FakeClaude(msg(tool(1, steps=[{"do": "wait"}])), msg(text("fine"))), Stopped())
    assert b.ask("x", SNAP).stopped
    assert b.ask("y", SNAP).text == "fine"


def test_interrupt_while_claude_is_thinking():
    b = brain(FakeClaude(msg(text("late")), msg(text("next")), delay=1.0))
    threading.Timer(0.1, b.interrupt).start()
    t = time.perf_counter()
    assert b.ask("x", SNAP).stopped and time.perf_counter() - t < 0.5
    b.client.delay = 0
    assert b.ask("y", SNAP).error == ""


def test_long_conversations_start_over():
    b = brain(FakeClaude(msg(text("a"), tokens=90_000), msg(text("b"))))
    b.ask("first thing", SNAP)
    b.ask("second", SNAP)
    assert len(b.client.sent[1]) == 1 and "first thing" in b.client.sent[1][0]["content"][0]["text"]


def test_refusal_is_reported():
    b = brain(FakeClaude(msg(stop="refusal")))
    assert "declined" in b.ask("x", SNAP).error


def test_only_puzzles_get_thinking():
    from wingsuit.brain import _PUZZLE, _SUDOKU
    assert _SUDOKU.search("Solve this Seduku for me.") and _PUZZLE.search("Solve this riddle.") and _PUZZLE.search("work out the answer")
    assert not _PUZZLE.search("Play this game for me.") and not _PUZZLE.search("open the email from Dana")


def slow_claude(monkeypatch, seconds):
    """Stands in for the anthropic library while it is still connecting."""
    made = []

    class Client(FakeClaude):
        def __init__(self, **kw):
            super().__init__(msg(text("Four.")))
            made.append(self)

        async def create(self, **kw):
            await asyncio.sleep(seconds)
    monkeypatch.setitem(__import__("sys").modules, "anthropic", NS(AsyncAnthropic=Client))
    monkeypatch.setattr("wingsuit.brain.saved_key", lambda: "test")
    return made


def test_a_request_during_startup_waits_and_connects_only_once(monkeypatch):
    made = slow_claude(monkeypatch, 0.5)
    b = brain(None)
    threading.Thread(target=b.start, daemon=True).start()
    time.sleep(0.1)
    assert not b.connected.is_set()  # so the app does not say it is ready yet
    assert b.ask("two plus two", SNAP).text == "Four." and b.connected.is_set() and len(made) == 1


def test_stopping_works_while_claude_is_still_connecting(monkeypatch):
    slow_claude(monkeypatch, 3)
    b = brain(None)
    threading.Thread(target=b.start, daemon=True).start()
    time.sleep(0.1)
    threading.Timer(0.2, b.hands.abort.set).start()
    t = time.perf_counter()
    assert b.ask("two plus two", SNAP).stopped and time.perf_counter() - t < 1


def test_the_app_says_ready_only_once_claude_is_connected(monkeypatch):
    from wingsuit import app, audio
    slow_claude(monkeypatch, 2.5)
    for name in ("Voice", "Recognizer", "Ears"):
        monkeypatch.setattr(audio, name, lambda *a, **k: NS(start=lambda: None))
    b, shown = brain(None), []
    me = NS(cfg={"voice": "", "speak": False, "hands_free": False}, _speaking=None, _partial=None, _final=None, _hotkey=lambda: None,
            bus=NS(level=NS(emit=None), ui=NS(emit=lambda s, t, *a: shown.append((t, b.connected.is_set())))),
            pilot=NS(brain=b, busy=threading.Event(), rule="", begin_sentence=None), snaps=None)
    threading.Thread(target=b.start, daemon=True).start()
    time.sleep(0.1)
    app.App._load(me)
    assert [t.split(",")[0].split(".")[0] for t, _ in shown] == ["Almost ready", "Ready"] and shown[-1][1]


@pytest.fixture
def note_brain(monkeypatch):
    from wingsuit import obsidian
    monkeypatch.setattr(obsidian, "available", lambda: True)

    def make(claude, *results):
        hands = FakeHands(*results)
        hands.notes = NS(plugins=lambda: {"desmos-three-d"})
        b = Brain(hands, "claude-haiku-5-5", "low", client=claude)
        b.eyes = NS(settled=lambda abort: SNAP)
        return b
    return make


def test_a_note_needs_one_round_trip(note_brain):
    b = note_brain(FakeClaude(msg(tool(1, name="note", op="create", title="T", text="x", finish=True, say="Here it is."))), Result(done=["made T"]))
    assert b.ask("make a note", SNAP).text == "Here it is." and len(b.client.sent) == 1
    assert b.hands.ran == [[{"do": "note", "op": "create", "title": "T", "text": "x", "fallback": False}]]
    assert "desmos-graph-3d" in b._tools[-1]["description"]


def test_a_refused_note_gets_one_more_try_and_then_the_fallback(note_brain):
    call = lambda i: msg(tool(i, name="note", op="create", title="T", text="x", finish=True, say="Done."))
    b = note_brain(FakeClaude(call(1), call(2)), Result(ok=False, error="step 1 (note) failed: nothing was written. mermaid: bad"),
                   Result(done=["made T. I wrote the diagram as a list."]))
    assert b.ask("make a note", SNAP).text == "Done. I wrote the diagram as a list."
    assert [r[0]["fallback"] for r in b.hands.ran] == [False, True]
    assert "mermaid: bad" in str(b.client.sent[1][-1])


def test_obsidians_window_is_not_sent(note_brain):
    secret = Snapshot(1, "Budget - vault - Obsidian", "obsidian", [Element(0, "item", "Salary letter", (0, 0, 10, 10))])
    b = note_brain(FakeClaude(msg(tool(1, name="look", source="window")), msg(text("ok"))))
    b.ask("fix the typos", secret)
    assert "Salary" not in str(b.client.sent) and "Budget - vault" in str(b.client.sent[0]) and "op read" in str(b.client.sent[1][-1])


def test_without_a_vault_there_is_no_note_tool(monkeypatch):
    from wingsuit import obsidian
    monkeypatch.setattr(obsidian, "available", lambda: False)
    assert [t["name"] for t in brain(FakeClaude())._tools] == ["act", "look"]


def test_notes_and_photos_work_side_by_side(note_brain, monkeypatch):
    from wingsuit.crafts import photocraft
    b = note_brain(FakeClaude(msg(tool(1, name="note", op="create", title="T", text="x", finish=True, say="Done."))), Result(done=["made T"]))
    monkeypatch.setattr(photocraft.PhotoCraft, "ready", lambda: True)
    b.hands.crafts = {"photocraft": NS(describe=lambda: "cat.png, 800 x 600")}
    assert b.ask("make a note about this picture", SNAP).text == "Done."
    assert [t["name"] for t in b._request([], 10)["tools"]] == ["act", "look", "note", "photo"]
    assert "cat.png" in str(b.client.sent[0]) and len(b._tools) == 3  # the list itself never grows
