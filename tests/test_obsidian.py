"""Notes in a copy of the test vault, with a stand-in for Obsidian's command line."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wingsuit import control, obsidian, safety
from wingsuit.actions import Hands
from wingsuit.obsidian import NoteError, Notes
from wingsuit.screen import Snapshot

FLOW = "```mermaid\nflowchart TD\n A[Light] --> B[Sugar]\n```"
SEQ = "```mermaid\nsequenceDiagram\n A->>B: hi\n```"


class FakeCli(obsidian.Cli):
    """Answers like Obsidian 1.15.1 did in the live trials."""

    def __init__(self, root, on=True):
        super().__init__()
        self.raw = False
        self.root, self.on, self.active, self.sent, self.bad = root, on, "", [], {}

    def send(self, args, timeout):
        args = [a for a in args if not a.startswith("vault=")]
        self.sent.append(args)
        if not self.on:
            return "Command line interface is not enabled. Please turn it on in Settings > General > Advanced."
        if args[0] == "open":
            self.active = args[1].removeprefix("path=")
        if args[0] == "daily:path":
            return "Daily/2026-12-16.md"
        if args[0] == "rename":
            (self.root / args[1].removeprefix("path=")).rename((self.root / args[1].removeprefix("path=")).with_name(args[2].removeprefix("name=")))
        return "ok"

    def script(self, vault, body, data=None, timeout=8):
        self.send(["eval"], timeout)
        if not self.on:
            self.off = True
            raise NoteError(obsidian.TURN_ON)
        if body is obsidian._ACTIVE:
            return {"path": self.active, "base": str(self.root)}
        if body is obsidian._CHECK:
            return [next((why for part, why in self.bad.items() if part in src), "") for _, src in data]
        if body is obsidian._SEEN:
            return {"path": data["path"], "drawn": 1, "bad": 0, "code": self.raw}
        return 1


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    shutil.copytree(Path(__file__).parent / "data" / "vault", root)
    reg = tmp_path / "obsidian.json"
    reg.write_text(json.dumps({"vaults": {"abc": {"path": str(root), "ts": 1, "open": True}}}), "utf-8")
    monkeypatch.setattr(obsidian, "REGISTRY", reg)
    monkeypatch.setattr(obsidian, "running", lambda: True)
    monkeypatch.setattr(Notes, "_front", lambda self: None)
    monkeypatch.setattr(Notes, "_link", staticmethod(lambda action, **p: LINKS.append((action, p))))
    LINKS.clear()
    return root


LINKS = []


@pytest.fixture
def notes(vault):
    return Notes(cli=FakeCli(vault))


def do(notes, **step):
    return notes.do({"do": "note", **step})


# ---- creating

def test_a_new_note_lands_in_its_folder_and_opens(notes, vault):
    done, out = do(notes, op="create", title="Photosynthesis", text=f"{FLOW}\n\n$$E=mc^2$$")
    text = (vault / "Wingsuit" / "Photosynthesis.md").read_text("utf-8")
    assert text.startswith("\n```mermaid") and done == "made Photosynthesis" and "shows it" in out
    assert notes.cli.active == "Wingsuit/Photosynthesis.md"


@pytest.mark.parametrize("inline, text, want", [
    (True, "# plan\n\nx", "x\n"), (True, "# Other\n\nx", "# Other\n\nx\n"), (True, "---\na: 1\n---\n# Plan\n\nx", "---\na: 1\n---\nx\n"),
    (False, "x", "# Plan\n\nx\n"), (False, "# Plan\n\nx", "# Plan\n\nx\n")])
def test_a_note_shows_its_title_once(notes, vault, inline, text, want):
    (vault / ".obsidian" / "app.json").write_text(json.dumps({"showInlineTitle": inline}), "utf-8")
    do(notes, op="create", title="Plan", text=text)
    assert (vault / "Wingsuit" / "Plan.md").read_text("utf-8") == want


def test_source_on_screen_does_not_count_as_drawn(notes):
    notes.cli.raw = True
    assert "could not see" in do(notes, op="create", title="P", text=FLOW)[1]


def test_a_taken_name_gets_a_number(notes, vault):
    for _ in range(2):
        do(notes, op="create", title="Plan", text="x")
    assert {p.name for p in (vault / "Wingsuit").iterdir()} == {"Plan.md", "Plan 2.md"}


def test_note_text_never_goes_through_the_command_line(notes, vault):
    do(notes, op="create", title="Math", text=r"$$\nabla \times \theta$$")
    assert r"\nabla \times \theta" in (vault / "Wingsuit/Math.md").read_text("utf-8")
    assert not any(a.startswith("content=") for args in notes.cli.sent for a in args)


@pytest.mark.parametrize("title, want", [("a/b: c?", "a b c"), ("..", "Note"), ("CON", "CON note"), ("[[x]] #1", "x 1"), ("קניות", "קניות"), ("x" * 200, "x" * 80)])
def test_names_windows_and_links_can_use(title, want):
    assert obsidian.file_name(title) == want


def test_frontmatter_stays_first(notes, vault):
    do(notes, op="create", title="T", text="---\ntags: [a]\n---\n\nBody")
    assert (vault / "Wingsuit/T.md").read_text("utf-8") == "---\ntags: [a]\n---\n\nBody\n"


def test_a_canvas(notes, vault):
    do(notes, op="canvas", title="Map", cards=[{"id": "a", "text": "A"}, {"id": "b", "text": "B"}], links=[{"from": "a", "to": "b"}])
    assert len(json.loads((vault / "Wingsuit/Map.canvas").read_text("utf-8"))["nodes"]) == 2
    with pytest.raises(NoteError):
        do(notes, op="canvas", title="Bad", cards=[{"id": "a", "text": "A"}], links=[{"from": "a", "to": "b"}])
    assert not (vault / "Wingsuit/Bad.canvas").exists()


# ---- checking first

def test_a_broken_block_is_never_written(notes, vault):
    notes.cli.bad = {"sequenceDiagram": "Parse error on line 2"}
    with pytest.raises(NoteError, match="nothing was written.*Parse error on line 2"):
        do(notes, op="create", title="Flow", text=SEQ)
    assert not (vault / "Wingsuit").exists()
    do(notes, op="create", title="Flow", text=SEQ, fallback=True)
    text = (vault / "Wingsuit/Flow.md").read_text("utf-8")
    assert "```" not in text and "1. A → B: hi" in text and "couldn't be drawn" in notes.said


def test_a_missing_plugin_is_refused_and_a_present_one_is_not(notes):
    with pytest.raises(NoteError, match="dataview"):
        do(notes, op="create", title="L", text="```dataview\nLIST\n```")
    do(notes, op="create", title="G", text="```desmos-graph-3d\nz=x^2\n```")


# ---- adding and changing

def test_add_goes_to_the_open_note(notes, vault):
    notes.cli.active = "Runs.md"
    do(notes, op="say", text="Wed 30")
    do(notes, op="add", text="- Thu 28")
    assert (vault / "Runs.md").read_text("utf-8") == "# Runs\n\n- Mon 31\n- Tue 29\n\nWed 30\n\n- Thu 28\n"


def test_add_under_a_heading(notes, vault):
    do(notes, op="add", note="budget", heading="costs", text="- Food")
    do(notes, op="add", note="budget", heading="Income", text="- Gifts")
    text = (vault / "Budget.md").read_text("utf-8")
    assert "- Salary\n\n- Gifts\n\n## Costs" in text and text.endswith("- Rent\n\n- Food\n")


def test_windows_line_endings_are_kept(notes, vault):
    (vault / "W.md").write_bytes(b"# W\r\n\r\n- a\r\n")
    do(notes, op="add", note="W", text="- b")
    assert (vault / "W.md").read_bytes() == b"# W\r\n\r\n- a\r\n- b\r\n"
    do(notes, op="replace", note="W", old="- a\n- b", text="- c")
    assert (vault / "W.md").read_bytes() == b"# W\r\n\r\n- c\r\n"


def test_replace_needs_one_exact_match(notes, vault):
    with pytest.raises(NoteError):
        do(notes, op="replace", note="Budget", old="Nothing like it", text="x")
    do(notes, op="replace", note="Budget", old="- Rent", text="- Rent 900")
    assert "- Rent 900" in (vault / "Budget.md").read_text("utf-8")


def test_a_note_that_changed_meanwhile_is_left_alone(notes, vault):
    path = vault / "Budget.md"

    def edit(old):
        path.write_text("typed by the user", "utf-8")
        return old + "x"
    with pytest.raises(NoteError, match="changed"):
        notes.change(path, edit)
    assert path.read_text("utf-8") == "typed by the user"


def test_a_file_that_is_not_text_is_left_alone(notes, vault):
    (vault / "Odd.md").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(NoteError, match="not plain text"):
        do(notes, op="add", note="Odd", text="x")
    assert (vault / "Odd.md").read_bytes() == b"\xff\xfe\x00bad"


def test_tasks_go_to_todays_note(notes, vault):
    (vault / "Daily").mkdir()
    do(notes, op="task", text="Call Dana")
    do(notes, op="task", text="Buy milk")
    assert (vault / "Daily/2026-12-16.md").read_text("utf-8") == "- [ ] Call Dana\n- [ ] Buy milk\n"


# ---- finding and renaming

def test_finding_by_spoken_name(notes):
    assert [p.stem for p in notes.find("login flow")] == ["Login flow"]
    assert [p.stem for p in notes.find("log in flow")] == ["Login flow"]
    assert notes.find("recipes") == []


def test_several_matches_are_shown_not_guessed(notes, vault):
    (vault / "Projects/Budget.md").write_text("x", "utf-8")
    cards = []
    notes.card = lambda title, text: cards.append(text)
    do(notes, op="open", note="budget")
    assert notes.cli.active == "" and set(cards[0].split("\n")) == {"Budget", "Projects/Budget"}
    assert [p.name for p in notes.find("projects/budget")] == ["Budget.md"]
    with pytest.raises(NoteError, match="several"):
        do(notes, op="add", note="budget", text="x")


def test_rename_goes_through_obsidian(notes, vault):
    do(notes, op="rename", note="Budget", title="Money")
    assert (vault / "Money.md").exists() and notes.cli.sent[-1][0] == "rename"
    with pytest.raises(NoteError, match="already"):
        do(notes, op="rename", note="Money", title="Runs")
    (vault / ".obsidian/app.json").write_text("{}", "utf-8")  # Obsidian would open a dialog and wait
    with pytest.raises(NoteError, match="internal links"):
        do(notes, op="rename", note="Money", title="Cash")


# ---- without the command line

@pytest.fixture
def offline(vault):
    return Notes(cli=FakeCli(vault, on=False))


def test_without_the_command_line_notes_still_work(offline, vault):
    do(offline, op="create", title="Plan", text=FLOW)
    assert (vault / "Wingsuit/Plan.md").exists() and LINKS[-1][0] == "open" and "command line" in offline.said
    do(offline, op="add", note="Plan", text="more")
    assert offline.said == ""  # told once
    with pytest.raises(NoteError):  # can't be checked, so not written
        do(offline, op="create", title="Seq", text=SEQ)
    with pytest.raises(NoteError, match="which note is open|no note is open"):
        do(offline, op="say", text="x")
    with pytest.raises(NoteError):
        do(offline, op="rename", note="Plan", title="B")
    do(offline, op="task", text="Call Dana")
    assert len(list((vault / "Daily").iterdir())) == 1


def test_no_vault(vault, monkeypatch, tmp_path):
    monkeypatch.setattr(obsidian, "REGISTRY", tmp_path / "none.json")
    assert not obsidian.available()
    with pytest.raises(NoteError, match="can't find"):
        do(Notes(), op="create", title="x", text="x")


def test_a_real_call_is_recognized_as_off_or_failed(vault, monkeypatch):
    cli = obsidian.Cli()
    monkeypatch.setattr(cli, "send", lambda a, t: "Error: File \"x\" not found.")
    with pytest.raises(NoteError, match="not found"):
        cli.call("abc", "open", "path=x")
    monkeypatch.setattr(cli, "send", lambda a, t: "[warn] noise\n=> {\"path\": \"a\"}")
    assert cli.script("abc", obsidian._ACTIVE) == {"path": "a"}


# ---- brakes

@pytest.mark.parametrize("step, want", [
    ({"op": "create", "title": "x"}, "allow"), ({"op": "add"}, "allow"), ({"op": "task"}, "allow"),
    ({"op": "replace", "old": "a"}, "confirm"), ({"op": "rename", "title": "b"}, "confirm"),
    ({"op": "delete", "note": "Budget"}, "block"), ({"op": "eval"}, "block"), ({}, "block"),
    ({"op": "add", "note": "../secret"}, "block"), ({"op": "read", "note": ".obsidian/app.json"}, "block"),
    ({"op": "read", "note": "C:/Users/x.md"}, "block"), ({"op": "open", "note": "/etc/x"}, "block")])
def test_brakes(step, want):
    assert safety.check({"do": "note", **step}, Snapshot(), None).kind == want


def test_nothing_is_replaced_without_a_yes(notes, vault, monkeypatch):
    monkeypatch.setattr(control, "foreground", lambda: 0)
    monkeypatch.setattr(control.pointer, "user_moved", lambda *a: False)
    asked = []
    front = Snapshot(2, "Budget - vault - Obsidian", "obsidian")
    hands = Hands(None, NS(snapshot=lambda *a: front), lambda why: asked.append(why) or False, lambda *a: None)
    hands.notes = notes
    res = hands.run([{"do": "note", "op": "replace", "note": "Budget", "old": "- Rent", "text": "- X"}], Snapshot())
    assert not res.ok and "- Rent" in asked[0] and "- Rent" in (vault / "Budget.md").read_text("utf-8")
    assert hands.run([{"do": "note", "op": "add", "note": "Budget", "text": "ok"}], Snapshot()).ok and len(asked) == 1
    assert hands.snap is front  # a step after this one is judged by the new window


def test_the_vault_from_the_settings_wins(vault, tmp_path):
    other = tmp_path / "Work"
    other.mkdir()
    obsidian.REGISTRY.write_text(json.dumps({"vaults": {"abc": {"path": str(vault), "ts": 2, "open": True}, "def": {"path": str(other), "ts": 1}}}), "utf-8")
    assert Notes(cli=FakeCli(vault)).vault() == ("abc", vault) and Notes("work", cli=FakeCli(vault)).vault() == ("def", other)
    with pytest.raises(NoteError, match="no vault called"):
        Notes("Home").vault()
