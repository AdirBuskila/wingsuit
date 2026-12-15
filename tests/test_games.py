"""Sudoku and Snake, on drawn boards. No clicks and no screen."""
import random

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from wingsuit import games

PUZZLE = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"
ANSWER = "534678912672195348198342567859761423426853791713924856961537284287419635345286179"


def sudoku(grid, red=(), cell=44, at=(200, 120), font="seguisb.ttf"):
    img = np.full((720, 1000, 3), 255, np.uint8)
    for i in range(10):
        dark, w = ((20, 35, 60), 2) if i % 3 == 0 else ((190, 198, 212), 1)
        x, y = at[0] + i * cell, at[1] + i * cell
        cv2.line(img, (x, at[1]), (x, at[1] + 9 * cell), dark, w)
        cv2.line(img, (at[0], y), (at[0] + 9 * cell, y), dark, w)
    pic = Image.fromarray(img)
    draw, face = ImageDraw.Draw(pic), ImageFont.truetype(font, round(cell * 0.65))
    for i, d in enumerate(grid):
        if d != "0":
            draw.text((at[0] + (i % 9 + .5) * cell, at[1] + (i // 9 + .5) * cell), d, anchor="mm", font=face,
                      fill=(229, 92, 108) if i in red else (30, 40, 70))
    return np.asarray(pic).copy()


@pytest.mark.parametrize("cell", [30, 44, 60])
def test_board_is_found_and_read(cell):
    img = sudoku(PUZZLE, red=(0,), cell=cell)
    l, t, r, b = games.find_board(img)
    assert max(abs(l - 200), abs(t - 120), abs(r - 200 - 9 * cell), abs(b - 120 - 9 * cell)) <= 5
    assert games.read_marks(img, (l, t, r, b)) == "!" + "".join("." if d == "0" else "#" for d in PUZZLE[1:])


@pytest.mark.parametrize("font", ["seguisb.ttf", "comic.ttf", "pala.ttf", "ariblk.ttf", "lucon.ttf"])
def test_digits_are_read_in_fonts_it_has_not_seen(font):
    img = sudoku(PUZZLE, font=font)
    assert games.read_digits(img, games.find_board(img)) == PUZZLE


def test_no_board():
    assert games.find_board(np.full((720, 1000, 3), 255, np.uint8)) is None


def test_solving():
    assert games.solve(PUZZLE) == [ANSWER]
    assert games.solve("55" + PUZZLE[2:]) == [] and games.clash("55" + PUZZLE[2:]) == (0, 1)
    assert len(games.solve("0" * 81)) == 2


class FakeSnake:
    """Google's rules: the head moves one square per tick, drawn sliding; a turn counts from the next tick."""
    SIZE = 45

    def __init__(self, seed, cols=17, rows=15):
        self.rng, self.cols, self.rows = random.Random(seed), cols, rows
        self.body, self.way, self.next, self.alive = [(4, 7), (3, 7), (2, 7), (1, 7)], (1, 0), (1, 0), True
        self.apple, self.eaten, self.old_tail = (12, 7), 0, (1, 7)

    def tick(self):
        self.way = self.next
        c = self.body[0][0] + self.way[0], self.body[0][1] + self.way[1]
        self.old_tail = self.body[-1]
        if not (0 <= c[0] < self.cols and 0 <= c[1] < self.rows) or c in self.body[:-1]:
            self.alive = False
            return
        self.body.insert(0, c)
        if c == self.apple:
            self.eaten += 1
            free = [(x, y) for x in range(self.cols) for y in range(self.rows) if (x, y) not in self.body]
            self.apple = self.rng.choice(free)
        else:
            self.body.pop()

    def draw(self, part):
        """part: how far the head has slid into its square, 0 to 1."""
        s = self.SIZE
        img = np.zeros((self.rows * s, self.cols * s, 3), np.uint8)
        for y in range(self.rows):
            for x in range(self.cols):
                img[y * s:y * s + s, x * s:x * s + s] = (162, 209, 73) if (x + y) % 2 else (170, 215, 81)
        mid = lambda c: np.array([(c[0] + .5) * s, (c[1] + .5) * s])
        cv2.circle(img, tuple(map(int, mid(self.apple))), int(s * .36), (231, 71, 29), -1)
        head = mid(self.body[1]) + (mid(self.body[0]) - mid(self.body[1])) * part
        tail = mid(self.old_tail) + (mid(self.body[-1]) - mid(self.old_tail)) * part
        pts = [head, *(mid(c) for c in self.body[1:]), tail]
        for a, b in zip(pts, pts[1:]):
            cv2.line(img, tuple(map(int, a)), tuple(map(int, b)), (70, 116, 233), int(s * .72))
        if abs(self.body[0][0] - self.apple[0]) + abs(self.body[0][1] - self.apple[1]) < 4:  # the mouth opens wide
            cv2.circle(img, tuple(map(int, head + np.array(self.way) * s * .5)), int(s * .5), (70, 116, 233), -1)
            cv2.circle(img, tuple(map(int, head + np.array(self.way) * s * .5)), int(s * .3), (25, 60, 140), -1)
        side = np.array([-self.way[1], self.way[0]])
        for k in (-1, 1) if self.rng.random() > 0.15 else ():  # it blinks
            cv2.circle(img, tuple(map(int, head + side * k * s * .25)), 6, (255, 255, 255), -1)
        return img


def play(seed, late, ticks=350):
    """late: how much of a tick passes between a picture and the key it leads to."""
    game = FakeSnake(seed)
    game.rng.random = lambda: 1
    frame = cv2.copyMakeBorder(game.draw(1), 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=(87, 138, 52))
    bot = games.Snake(frame)
    assert (bot.cols, bot.rows, bot.head, bot.heading, bot.apple) == (17, 15, (4, 7), "right", (12, 7))
    del game.rng.random
    due = None
    for _ in range(ticks):
        game.tick()
        if not game.alive:
            break
        for part in (0.15, 0.4, 0.65, 0.9):
            if due and part >= due[0]:
                game.next, due = games.MOVES[due[1]], None
            if key := bot.feed(game.draw(part)):
                due = (part + late, key)
        if due:
            game.next, due = games.MOVES[due[1]], None
    return game, bot


@pytest.mark.parametrize("seed", range(2))
def test_the_snake_eats_a_lot(seed):
    game, bot = play(seed, 0.2)
    assert game.alive and game.eaten >= 15 and abs(bot.apples - game.eaten) <= 1


class Screen:
    """A Sudoku page that reacts to clicks and keys."""

    def __init__(self, shown, shift_after=None, keys=True, answer=ANSWER):
        self.grid, self.at, self.red, self.top = list(shown), None, set(), 120
        self.n, self.shift_after, self.keys, self.answer = 0, shift_after, keys, answer

    def picture(self):
        return sudoku("".join(self.grid), self.red, at=(200, self.top))

    def click(self, x, y):
        c, r = (x - 200) // 44, (y - self.top) // 44
        self.at = r * 9 + c if 0 <= c < 9 and 0 <= r < 9 else None

    def press(self, key):
        if self.at is None or not self.keys:
            return
        self.grid[self.at] = key
        (self.red.discard if key == self.answer[self.at] else self.red.add)(self.at)
        self.n += 1
        if self.n == self.shift_after:
            self.top += 60  # an advert loads


def run(monkeypatch, page, rows=None):
    from types import SimpleNamespace as NS
    from wingsuit import actions, capture, control
    monkeypatch.setattr(capture, "grab", page.picture)
    monkeypatch.setattr(control, "click", page.click)
    monkeypatch.setattr(control, "press", page.press)
    monkeypatch.setattr(control, "foreground", lambda: 1)
    monkeypatch.setattr(control.pointer, "user_moved", lambda: False)
    snap = NS(hwnd=1, elements=[], exe="chrome", focused=None)
    h = actions.Hands(None, NS(snapshot=lambda *_: snap), lambda _: True, lambda *a: None)
    return h.run([{"do": "sudoku", **({"rows": rows} if rows else {})}], snap)


def test_sudoku_is_entered_and_checked(monkeypatch):
    page = Screen(PUZZLE)
    res = run(monkeypatch, page)
    assert res.ok and "".join(page.grid) == ANSWER and page.n == PUZZLE.count("0")


def test_sudoku_survives_the_page_moving(monkeypatch):
    page = Screen(PUZZLE, shift_after=1)
    assert run(monkeypatch, page).ok and "".join(page.grid) == ANSWER


def test_sudoku_replaces_a_red_mistake(monkeypatch):
    page = Screen("537" + PUZZLE[3:])
    page.red.add(2)
    assert run(monkeypatch, page).ok and "".join(page.grid) == ANSWER


def test_claude_can_correct_a_misread_board(monkeypatch):
    rows = [PUZZLE[r:r + 9].replace("0", "") for r in range(0, 81, 9)]
    monkeypatch.setattr(games, "read_digits", lambda *a: "55" + PUZZLE[2:])
    page = Screen(PUZZLE)
    assert "clash" in run(monkeypatch, page).error and page.n == 0
    assert "must hold" in run(monkeypatch, page, ["5"] + rows[1:]).error and page.n == 0
    assert run(monkeypatch, page, rows).ok and "".join(page.grid) == ANSWER


def test_sudoku_stops_at_the_first_wrong_or_missing_number(monkeypatch):
    page = Screen(PUZZLE, answer="9" * 81)
    assert "first number was not accepted" in run(monkeypatch, page).error and page.n == 1
    assert "did not appear" in run(monkeypatch, Screen(PUZZLE, keys=False)).error


def test_a_doubtful_digit_is_settled_by_the_rules(monkeypatch):
    real = games._shape
    sevens = [f[6] for f in games._typefaces()]
    calls = iter(range(99))
    # The first digit (a 5) looks a little more like a 7 than a 5.
    monkeypatch.setattr(games, "_shape", lambda ink: 0.5 * real(ink) + 0.55 * sevens[1] if next(calls) == 0 else real(ink))
    img = sudoku(PUZZLE)
    assert games.read_digits(img, games.find_board(img)) == PUZZLE


def test_snake_notices_the_score_screen():
    game = FakeSnake(1)
    game.rng.random = lambda: 1
    bot = games.Snake(game.draw(1))
    assert bot.feed(game.draw(1)) is None and not bot.over
    assert bot.feed((game.draw(1) * 0.3).astype(np.uint8)) is None and bot.over


def test_sudoku_waits_for_a_banner_to_go(monkeypatch):
    page, real, looks = Screen(PUZZLE), Screen.picture, []

    def picture(self):
        img = real(self)
        looks.append(1)
        if len(looks) < 3:
            img[300:340, 220:580] = (48, 90, 180)
        return img
    monkeypatch.setattr(Screen, "picture", picture)
    assert run(monkeypatch, page).ok and "".join(page.grid) == ANSWER
