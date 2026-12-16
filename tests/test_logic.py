"""Logic that must hold without touching the real screen."""
import pytest

from wingsuit import control, obsidian, reflex, safety
from wingsuit.core import WAKE
from wingsuit.screen import Element, Snapshot


class FakeApps:
    names = {"notepad", "google chrome", "chrome", "spotify", "discord", "calculator", "visual studio code"}

    def find(self, name, cutoff=84):
        return (name, "id") if name in self.names else None


@pytest.fixture(autouse=True)
def no_windows(monkeypatch):
    monkeypatch.setattr(control, "find_window", lambda q, cutoff=82: {"title": "Spotify", "hwnd": 1} if q == "spotify" else None)
    monkeypatch.setattr(obsidian, "available", lambda: True)
    monkeypatch.setattr(reflex, "_known_note", lambda name: name.lower() in ("budget", "research and development"))


def el(i, kind, name, rect=(0, 0, 50, 20), **kw):
    return Element(i, kind, name, rect, **kw)


def steps(text, snap=None):
    r = reflex.parse(text, FakeApps(), snap)
    return None if r is None else r.steps


@pytest.mark.parametrize("said, want", [
    ("Open Notepad.", [{"do": "open", "app": "notepad"}]),
    ("Hey, can you open Chrome please?", [{"do": "open", "app": "chrome"}]),
    ("Set the volume to thirty five percent.", [{"do": "volume", "level": 35}]),
    ("Volume 30%", [{"do": "volume", "level": 30}]),
    ("Turn it up", [{"do": "volume", "change": 10}]),
    ("Mute.", [{"do": "volume", "mute": True}]),
    ("unmute", [{"do": "volume", "mute": False}]),
    ("Scroll down", [{"do": "scroll", "direction": "down", "amount": 6}]),
    ("New tab", [{"do": "key", "keys": "ctrl+t", "times": 1}]),
    ("Press control shift T", [{"do": "key", "keys": "ctrl+shift+t", "times": 1}]),
    ("Press tab three times", [{"do": "key", "keys": "tab", "times": 3}]),
    ("Go to github.com", [{"do": "url", "url": "github.com"}]),
    ("go to github dot com", [{"do": "url", "url": "github.com"}]),
    ("open YouTube", [{"do": "url", "url": "youtube.com"}]),
    ("Search for best pizza in Tel Aviv", [{"do": "url", "search": "best pizza in Tel Aviv"}]),
    ("switch to Spotify", [{"do": "switch", "app": "spotify"}]),
    ("close this window", [{"do": "window", "op": "close"}]),
    ("Minimize", [{"do": "window", "op": "minimize"}]),
    ("Type Hello, world", [{"do": "type", "text": "Hello, world"}]),
    ("type rock and roll", [{"do": "type", "text": "rock and roll"}]),
    ("type see you soon and press enter", [{"do": "type", "text": "see you soon"}, {"do": "key", "keys": "enter"}]),
    ("Open Notepad and type hello there", [{"do": "open", "app": "notepad"}, {"do": "type", "text": "hello there"}]),
])
def test_reflexes(said, want):
    assert steps(said) == want


@pytest.mark.parametrize("said", [
    "Open my latest email from Dana", "type my address", "open the file I downloaded yesterday",
    "send Dana a message saying hi", "what's on my screen", "open notepad and write a poem about rain",
    "search my emails for the invoice", "delete this", "shut down the computer", "close the other tabs",
    "click the second one", "buy it", "play some jazz on spotify", "open the settings and turn on dark mode",
])
def test_everything_else_goes_to_claude(said):
    assert reflex.parse(said, FakeApps(), Snapshot()) is None


def test_click_by_name_only_when_unambiguous():
    one = Snapshot(elements=[el(0, "button", "Reply all"), el(1, "button", "Archive")])
    assert steps("click archive", one) == [{"do": "click", "id": 1}]
    two = Snapshot(elements=[el(0, "button", "Edit"), el(1, "button", "Edit", (200, 200, 250, 220))])
    assert steps("click edit", two) is None


def test_stop_and_answers():
    assert reflex.parse("Stop!").stop
    assert reflex.answer("Yes.") is True
    assert reflex.answer("No, don't") is False
    assert reflex.answer("yesterday") is None
    assert reflex.answer("no wait that is wrong") is False


def test_wake_word():
    assert WAKE.match("Wingsuit, open Chrome").end() == 10
    assert WAKE.match("Hey wing suit open Chrome")
    assert not WAKE.match("I was wearing a wingsuit")


def verdict(step, snap=None, target=None):
    return safety.check(step, snap or Snapshot(exe="chrome"), target).kind


@pytest.mark.parametrize("name", ["Send", "Delete", "Place your order", "Buy now", "Post", "Don’t save", "Sign out",
                                  "Uninstall", "Submit", "Accept all", "Empty Recycle Bin"])
def test_risky_buttons_need_a_yes(name):
    assert verdict({"do": "click", "id": 0}, target=el(0, "button", name)) == "confirm"


@pytest.mark.parametrize("name", ["Archive", "New chat", "Settings", "Compose", "Sendai travel guide", "Postman",
                                  "How to delete a commit in git without losing any of the work that you did"])
def test_ordinary_clicks_do_not(name):
    assert verdict({"do": "click", "id": 0}, target=el(0, "button", name)) == "allow"


def test_unreadable_click_needs_a_yes():
    assert verdict({"do": "click", "x": 5, "y": 5}) == "confirm"


def test_secrets_and_wallets_are_blocked():
    assert verdict({"do": "type", "text": "x"}, target=el(0, "edit", "Email", password=True)) == "block"
    for name in ("Password", "Card number", "CVV", "Recovery phrase"):
        assert verdict({"do": "type", "text": "x"}, target=el(0, "edit", name)) == "block"
    focused = Snapshot(exe="chrome", elements=[el(0, "edit", "Passcode", focused=True)])
    assert verdict({"do": "type", "text": "x"}, focused) == "block"
    assert verdict({"do": "click", "id": 0}, Snapshot(exe="ledger live"), el(0, "button", "Portfolio")) == "block"


def test_enter_depends_on_where():
    def enter(exe, name, kind="edit"):
        return verdict({"do": "key", "keys": "enter"}, Snapshot(exe=exe, elements=[el(0, kind, name, focused=True)]))
    assert enter("chrome", "Address and search bar") == "allow"
    assert enter("discord", "Message @dana") == "confirm"
    assert enter("notepad", "Text editor", "document") == "allow"
    assert enter("windowsterminal", "PowerShell", "text") == "confirm"
    assert verdict({"do": "key", "keys": "enter"}) == "confirm"
    chat = Snapshot(exe="discord", elements=[el(0, "edit", "Message @dana", focused=True)])
    assert verdict({"do": "type", "text": "hi\n"}, chat) == "confirm"
    assert verdict({"do": "type", "text": "hi"}, chat) == "allow"


def test_powershell_always_asks():
    assert verdict({"do": "powershell", "text": "Get-Date"}) == "confirm"


def test_keys():
    assert control.parse_keys("ctrl+shift+t") == [0x11, 0x10, 0x54]
    with pytest.raises(ValueError):
        control.parse_keys("ctrl+banana")


@pytest.mark.parametrize("heard, want", [
    ("Open note pad.", [{"do": "open", "app": "notepad"}]),
    ("Hope and Calculator.", [{"do": "open", "app": "calculator"}]),
    ("set the volume to twenty per cent.", [{"do": "volume", "level": 20}]),
    ("Newta.", [{"do": "key", "keys": "ctrl+t", "times": 1}]),
    ("Newt.", [{"do": "volume", "mute": True}]),
])
def test_near_misses_are_understood(heard, want):
    assert steps(heard) == want


@pytest.mark.parametrize("heard", ["Hope and pray.", "Open my note pad file.", "Close tap.", "Delete tab."])
def test_second_hearing_does_not_guess(heard):
    assert steps(heard) is None


@pytest.mark.parametrize("said, button", [("Click 7.", "Seven"), ("Click seven.", "7"), ("Flick seven.", "Seven")])
def test_numbers_match_buttons_either_way(said, button):
    snap = Snapshot(title="Calc", elements=[el(1, "button", "Eight"), el(2, "button", button)])
    assert steps(said, snap) == [{"do": "click", "id": 2}]


@pytest.mark.parametrize("said, title, want", [
    ("Solve this Seduku for me.", "Chrome", "sudoku"), ("Nice. Now from this screenshot, solve the game.", "Easy Sudoku - Chrome", "sudoku"),
    ("Did you solve it?", "Easy Sudoku - Chrome", None), ("Solve this for me", "Homework", None),
    ("Press the new game", "Easy Sudoku", None), ("Take control.", "classic snake game - Google", "snake"),
    ("All right, play the game.", "Snake", "snake"), ("Play this game for me.", "2048", None), ("play snake charmer on spotify", "Snake", None)])
def test_games_played_without_claude(said, title, want):
    r = reflex.parse(said, FakeApps(), Snapshot(1, title, "chrome", []))
    assert (r.steps[0]["do"] if r else None) == want


@pytest.mark.parametrize("said, want", [
    ("crop this to a square and export it as PNG", [("crop_ratio", {"width": 1, "height": 1}), ("export", {"format": "png"})]),
    ("Crop this to a square, and export it as a P.N.G.", [("crop_ratio", {"width": 1, "height": 1}), ("export", {"format": "png"})]),
    ("remove the background, make it square, export as PNG to my desktop",
     [("layer.removeBackground", {}), ("crop_ratio", {"width": 1, "height": 1}), ("export", {"format": "png", "place": "desktop"})]),
    ("Crop it to sixteen by nine.", [("crop_ratio", {"width": 16, "height": 9})]),
    ("crop to 1080 by 1350", [("crop_size", {"width": 1080, "height": 1350})]),
    ("crop to the selection", [("image.crop", {})]),
    ("resize it to ten eighty wide", [("resize", {"width": 1080})]),
    ("resize this to 1,200 pixels tall", [("resize", {"height": 1200})]),
    ("make it fifty percent", [("resize", {"percent": 50})]),
    ("make it half the size", [("resize", {"percent": 50})]),
    ("rotate it to the left", [("image.imageRotation.90ccw", {})]),
    ("turn it upside down", [("image.imageRotation.180", {})]),
    ("flip it", [("image.imageRotation.flipCanvasHorizontal", {})]),
    ("flip it vertically", [("image.imageRotation.flipCanvasVertical", {})]),
    ("make it black and white and rotate it right", [("image.adjustments.desaturate", {}), ("image.imageRotation.90cw", {})]),
    ("undo", [("undo", {"times": 1})]),
    ("undo three times", [("undo", {"times": 3})]),
    ("undo all of that", [("undo_all", {})]),
    ("redo", [("edit.redo", {})]),
    ("invert the colors", [("image.adjustments.invert", {})]),
    ("fix the contrast", [("image.autoContrast", {})]),
    ("auto tone", [("image.autoTone", {})]),
    ("select the sky", [("select.sky", {})]),
    ("deselect everything", [("select.deselect", {})]),
    ("fix the colors", [("image.autoColor", {})]),
    ("trim the edges", [("image.trim", {})]),
    ("select the subject", [("select.subject", {})]),
    ("save it as a JPEG on the desktop", [("export", {"format": "jpg", "place": "desktop"})]),
])
def test_photo_phrases(said, want):
    got = reflex.parse(said, exe="photocraft").steps
    assert [(s["command"], s["params"]) for s in got] == want
    assert all(s["do"] == "craft" for s in got)


@pytest.mark.parametrize("said", [
    "crop out the man on the left", "make it square and then make it pop", "rotate the text", "flip to the next page",
    "make it warmer", "export the layers as png", "crop it to my face", "remove the background noise", "undo the crop but keep the text",
    "resize the logo to 200 wide", "fix the colors of the sky", "select the subject's face", "undo the last thing I painted", "invert the selection and delete it",
])
def test_photo_sentences_that_need_claude(said):
    assert reflex.parse(said, exe="photocraft") is None


def test_photo_phrases_only_count_in_photocraft():
    assert reflex.parse("crop this to a square", exe="chrome") is None
    assert reflex.parse("undo", exe="notepad").steps[0]["do"] == "key"
    assert reflex.parse("scroll down", exe="photocraft").steps[0]["do"] == "scroll"


def note(op, **kw):
    return [{"do": "note", "op": op, **kw}]


@pytest.mark.parametrize("said, want", [
    ("New note.", note("create", title="")),
    ("Create a new note called shopping", note("create", title="Shopping")),
    ("make a note called Budget", note("create", title="Budget")),
    ("Open the note Budget.", note("open", note="Budget")),
    ("open my budget note", note("open", note="budget")),
    ("open note research and development", note("open", note="research and development")),
    ("Open today's note", note("daily")), ("open my daily note", note("daily")),
    ("Search my vault for pizza", note("search", text="pizza")), ("search vault for pizza", note("search", text="pizza")),
    ("search my notes for pizza", note("search", text="pizza")), ("find pizza in my notes", note("search", text="pizza")),
    ("Add to this note: buy milk and eggs", note("say", text="Buy milk and eggs")), ("append buy milk", note("say", text="Buy milk")),
    ("Ed to this note buy milk", note("say", text="Buy milk")),
    ("Add a task to call Dana", note("task", text="Call Dana")), ("at a task to call Dana", note("task", text="Call Dana")), ("add a to-do: buy milk and eggs", note("task", text="Buy milk and eggs")),
    ("open note budget and type hello", note("open", note="budget") + [{"do": "type", "text": "hello"}]),
    ("take a note that the gate code changed", [{"do": "card", "title": "Note", "text": "The gate code changed"}]),
    ("make a note that the gate code changed", [{"do": "card", "title": "Note", "text": "The gate code changed"}]),
])
def test_note_commands(said, want):
    assert steps(said) == want


@pytest.mark.parametrize("said", [
    "make a note with a flowchart of how photosynthesis works and the main equation",
    "make a note comparing these three laptops as a table", "add a flowchart of the login flow", "write the quadratic formula",
    "chart my last five run times", "new note called Budget with a table of costs", "open note recipes", "open my latest note",
    "add to this note a table of prices", "append a summary", "append this to my note", "add a task list for the trip",
    "add a task to call Dana and then do the dishes", "add a task for tomorrow", "open note recipes and type hello",
])
def test_notes_that_need_claude(said):
    assert steps(said) is None


def test_without_a_vault_nothing_changes(monkeypatch):
    monkeypatch.setattr(obsidian, "available", lambda: False)
    assert steps("make a note with two eggs") == [{"do": "card", "title": "Note", "text": "With two eggs"}]
    assert steps("new note") is None


@pytest.mark.parametrize("heard, app", [
    ("Open grid crash.", "gridcraft"), ("Open Greed Grand", "gridcraft"), ("Open Greed Craft.", "gridcraft"),
    ("open cloud code", "claude"), ("open film crash", "filmcraft"), ("Open Photograph.", "photocraft"), ("open film grafts", "filmcraft"), ("open P.D.F. crafts", "pdfcraft")])
def test_app_names_as_they_were_really_heard(heard, app):
    class Apps:
        def find(self, name):
            return (name, "x") if name in ("gridcraft", "claude", "filmcraft", "pdfcraft", "photocraft") else None
    assert reflex.parse(heard, Apps()).steps == [{"do": "open", "app": app}]


def test_undue_is_undo():
    assert reflex.parse("Undue.").steps == reflex.parse("undo").steps
