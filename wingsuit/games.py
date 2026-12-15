"""Games that need exact or fast play. Claude reads the board or says "play"; the rest runs here,
because a language model is too slow to steer a snake and too unreliable to solve a Sudoku in its head."""
from __future__ import annotations

import os
from collections import deque
from functools import lru_cache
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np

Rect = tuple[int, int, int, int]
Cell = tuple[int, int]  # column, row


# ------------------------------------------------------------------ Sudoku

def find_board(rgb: np.ndarray) -> Rect | None:
    """The largest square on the picture that is divided into nine by nine."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 2)
    across = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, 60), np.uint8))
    down = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((60, 1), np.uint8))
    found, _ = cv2.findContours(cv2.dilate(across | down, np.ones((3, 3), np.uint8)), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for x, y, w, h in sorted((cv2.boundingRect(c) for c in found), key=lambda b: -b[2] * b[3]):
        if min(w, h) < 180:
            break
        if not 0.95 < w / h < 1.05:
            continue
        near = max(3, w // 90)

        def ruled(mask, size, start, along):
            seen = []
            for i in range(10):
                at = start + round(size * i / 9)
                band = mask[max(0, at - near):at + near + 1, x:x + w] if along else mask[y:y + h, max(0, at - near):at + near + 1].T
                seen.append((band.max(axis=0) > 0).mean() if band.size else 0)
            thick, thin = seen[::3], [v for i, v in enumerate(seen) if i % 3]  # thin lines are often very faint
            return min(thick) > 0.8 and sum(v > 0.4 for v in thin) >= 5
        if ruled(across, h, y, True) and ruled(down, w, x, False):
            return x + 2, y + 2, x + w - 3, y + h - 3  # the middle of the outer lines
    return None


def center(board: Rect, i: int) -> tuple[int, int]:
    l, t, r, b = board
    return round(l + (r - l) * (i % 9 + 0.5) / 9), round(t + (b - t) * (i // 9 + 0.5) / 9)


def read_marks(rgb: np.ndarray, board: Rect) -> str:
    """One character per square: "." empty, "#" a digit, "!" a digit in red, which means wrong."""
    return "".join(m for m, _ in _squares(rgb, board))


def read_digits(rgb: np.ndarray, board: Rect) -> str:
    """The printed digits, 0 where a square is empty or red."""
    fonts, grid, doubts = _typefaces(), ["0"] * 81, []
    for i, (m, ink) in enumerate(_squares(rgb, board)):
        if m == "#":
            shape = _shape(ink)
            like = [max(float((shape * f[d]).sum()) for f in fonts) for d in range(9)]
            second, first = np.argsort(like)[-2:]
            grid[i] = str(first + 1)
            doubts.append((like[first] - like[second], i, str(second + 1)))
    if len(solve("".join(grid))) != 1:  # the rules of the game show a misread digit: try the least certain ones
        doubts = sorted(doubts)[:10]
        for swap in [(d,) for d in doubts] + list(combinations(doubts[:6], 2)):
            other = grid.copy()
            for _, i, d in swap:
                other[i] = d
            if len(solve("".join(other))) == 1:
                return "".join(other)
    return "".join(grid)


def _shape(ink: np.ndarray) -> np.ndarray:
    """A digit scaled to one size, so it can be compared. Narrow ones stay narrow."""
    ys, xs = np.nonzero(ink > 0.3)
    ink = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.float32)
    h, w = ink.shape
    ink = cv2.resize(ink, (max(2, min(28, round(w * 32 / h))), 32), interpolation=cv2.INTER_AREA if h > 32 else cv2.INTER_LINEAR)
    out = np.zeros((36, 32), np.float32)
    at = (32 - ink.shape[1]) // 2
    out[2:34, at:at + ink.shape[1]] = ink
    out = cv2.GaussianBlur(out, (0, 0), 1.5)
    out -= out.mean()
    return out / (np.linalg.norm(out) + 1e-6)


@lru_cache(1)
def _typefaces() -> list[list[np.ndarray]]:
    """What 1 to 9 look like in the fonts that come with Windows, thin to bold."""
    from PIL import Image, ImageDraw, ImageFont
    folder, out = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", []
    for name in ("segoeuil", "segoeui", "segoeuib", "arial", "arialbd", "calibri", "calibrib", "verdana", "tahoma", "trebuc",
                 "times", "timesbd", "georgia", "consola", "cambriab", "corbel", "candara", "bahnschrift", "framd", "gadugi"):
        try:
            font = ImageFont.truetype(str(folder / f"{name}.ttf"), 64)
        except OSError:
            continue
        face = []
        for d in "123456789":
            img = Image.new("L", (90, 110))
            ImageDraw.Draw(img).text((20, 10), d, fill=255, font=font)
            face.append(_shape(np.asarray(img) / 255))
        out.append(face)
    return out


def _squares(rgb: np.ndarray, board: Rect):
    """For each square: its mark, and the digit's ink from 0 to 1."""
    size = (board[2] - board[0]) / 9
    for i in range(81):
        x, y = center(board, i)
        k = round(size * 0.36)
        cell = rgb[y - k:y + k, x - k:x + k].astype(int)
        paper = np.median(cell.reshape(-1, 3), axis=0)
        ink = (np.abs(cell - paper).max(axis=2) > 70).astype(np.uint8)
        n, parts, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        tallest = max(range(1, n), key=lambda j: stats[j, cv2.CC_STAT_HEIGHT], default=0)
        if not tallest or stats[tallest, cv2.CC_STAT_HEIGHT] < size * 0.3:  # nothing, or small pencil marks
            yield ".", None
            continue
        soft = np.abs(cell - paper).max(axis=2)
        soft = np.clip(soft / np.percentile(soft[parts == tallest], 90), 0, 1)
        soft[cv2.dilate((parts == tallest).astype(np.uint8), np.ones((3, 3), np.uint8)) == 0] = 0
        strong = cell[ink > 0]
        red = (strong[:, 0] - strong[:, 1:].max(axis=1) > 60).mean() > 0.25
        yield "!" if red else "#", soft


def clash(grid: str) -> tuple[int, int] | None:
    """Two squares that break the rules."""
    for i in range(81):
        for j in range(i):
            if grid[i] != "0" and grid[i] == grid[j] and (
                    i // 9 == j // 9 or i % 9 == j % 9 or (i // 27 == j // 27 and i % 9 // 3 == j % 9 // 3)):
                return j, i
    return None


_PEERS = [[j for j in range(81) if j != i and (i // 9 == j // 9 or i % 9 == j % 9 or
                                               (i // 27 == j // 27 and i % 9 // 3 == j % 9 // 3))] for i in range(81)]


def solve(grid: str) -> list[str]:
    """Up to two solutions: none or two means the board was read wrong."""
    if clash(grid):
        return []
    cells, found, tries = [int(c) for c in grid], [], [0]

    def step() -> None:
        tries[0] += 1
        best, options = -1, None
        for i in range(81):
            if cells[i]:
                continue
            used = {cells[j] for j in _PEERS[i]}
            free = [d for d in range(1, 10) if d not in used]
            if options is None or len(free) < len(options):
                best, options = i, free
                if len(free) < 2:
                    break
        if options is None:
            found.append("".join(map(str, cells)))
            return
        for d in options:
            cells[best] = d
            step()
            if len(found) > 1 or tries[0] > 60_000:
                break
        cells[best] = 0
    step()
    return found


# ------------------------------------------------------------------- Snake

MOVES: dict[str, Cell] = {"right": (1, 0), "down": (0, 1), "left": (-1, 0), "up": (0, -1)}


class Snake:
    """Steers the snake in Google's Snake. Feed it pictures; it says which arrow key to press."""

    def __init__(self, rgb: np.ndarray) -> None:
        light, dark = self._greens(rgb)
        n, _, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(
            (light | dark).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))
        if n < 2:
            raise ValueError("I can't see Google's Snake board")
        x, y, w, h, area = stats[1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))]
        if min(w, h) < 120 or area < 0.6 * w * h:
            raise ValueError("I can't see Google's Snake board")
        # Squares alternate between two greens, so the top row gives their size.
        row = np.median(light[y + 4:y + 10, x:x + w], axis=0) > 0.5
        edges = np.flatnonzero(np.diff(row.astype(int)))
        runs = np.diff(edges)
        if len(runs) < 4:
            raise ValueError("I can't see the squares of the Snake board")
        size = float(np.median(runs))
        self.cols, self.rows = round(w / size), round(h / size)
        self.box: Rect = (int(x), int(y), int(x + w), int(y + h))
        self.apples, self.over = 0, False
        self.head: Cell | None = None
        self.heading = "right"
        self.apple: Cell | None = None
        self.body: list[Cell] = []  # from the head back
        self.asked = ""  # the last key: the snake goes there or straight on, nowhere else
        self.reach = deque([0.7], 8)  # lately, from the eyes to the tip of the nose, in squares
        self._see(rgb[self.box[1]:self.box[3], self.box[0]:self.box[2]], first=True)
        if self.head is None:
            raise ValueError("I can't see the snake. Press Play first")

    @staticmethod
    def _greens(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        p = rgb.astype(np.int16)
        near = lambda c: np.abs(p - np.array(c)).max(axis=2) <= 12
        light, dark = near((170, 215, 81)), near((162, 209, 73))
        closer = np.abs(p[..., 0] - 170) < np.abs(p[..., 0] - 162)
        return (light | dark) & closer, (light | dark) & ~closer

    def _shares(self, mask: np.ndarray) -> np.ndarray:
        """How much of the middle of each square the mask covers, as [row, column]."""
        h, w = mask.shape
        total = cv2.integral(mask.astype(np.uint8))
        edges = lambda n, size: (((np.arange(n) + .22) * size / n).astype(int), ((np.arange(n) + .78) * size / n).astype(int))
        (l, r), (t, b) = edges(self.cols, w), edges(self.rows, h)
        at = lambda y, x: total[np.ix_(y, x)].astype(float)
        return (at(b, r) - at(t, r) - at(b, l) + at(t, l)) / np.outer(b - t, r - l)

    def _see(self, board: np.ndarray, first: bool = False) -> bool:
        """Update from a picture of the board alone. True when the head entered a new square."""
        if board.shape[1] >= 34 * self.cols:
            board = board[::2, ::2]  # plenty of detail left, in a quarter of the time
        p = board.astype(np.int16)
        r, g, b = p[..., 0], p[..., 1], p[..., 2]
        blue = (b > 100) & (b - r > 55) & (b - g > 40)
        red = (r > 200) & (g < 110) & (b < 90)
        filled = self._shares(blue)
        on = {(int(c), int(r_)) for r_, c in zip(*np.nonzero(filled > 0.12))}
        apples = self._shares(red)
        at = np.unravel_index(int(np.argmax(apples)), apples.shape)
        apple = (int(at[1]), int(at[0])) if apples[at] > 0.25 else None
        if apple and self.apple and apple != self.apple:
            self.apples += 1
        self.apple = apple or self.apple
        eye = self._eyes(p, blue)
        if first:
            if len(on) < 2 or eye is None:
                return False
            self.head = round(eye[0]), round(eye[1])
            beside = lambda c: sum((c[0] + dx, c[1] + dy) in on for dx, dy in MOVES.values())
            nose = min(on, key=lambda c: (beside(c) > 1, abs(c[0] - eye[0]) + abs(c[1] - eye[1])))
            self.body = self._trace((on - {nose}) | {self.head})
            if len(self.body) > 1:
                d = (self.head[0] - self.body[1][0], self.head[1] - self.body[1][1])
                self.heading = next(k for k, v in MOVES.items() if v == d)
            return True
        # The head slides from the middle of one square to the next, and a key counts in the square it
        # is sliding to. Its eyes are at its middle; the mouth opens far ahead near an apple.
        moved = False
        if eye:
            d = MOVES[self.heading]
            reach = self._nose(blue, d) - (eye[0] - self.head[0]) * d[0] - (eye[1] - self.head[1]) * d[1]
            if 0.3 < reach < 1.6:
                self.reach.append(reach)
        for _ in range(3):
            if eye:
                off = eye[0] - self.head[0], eye[1] - self.head[1]
                ahead = {k: off[0] * d[0] + off[1] * d[1] for k, d in MOVES.items()}
            else:  # it blinks
                ahead = {k: self._nose(blue, d) - max(self.reach) for k, d in MOVES.items()
                         if (self.head[0] + d[0], self.head[1] + d[1]) not in self.body}
            ahead = {k: v - (0 if k == self.heading else 0.1) for k, v in ahead.items()} or {self.heading: 0}
            ahead = {k: v for k, v in ahead.items() if k in (self.heading, self.asked)}
            if not ahead:
                break
            way = max(ahead, key=ahead.get)
            c = self.head[0] + MOVES[way][0], self.head[1] + MOVES[way][1]
            if ahead[way] < 0.15 or (len(self.body) > 1 and c == self.body[1]):
                break
            self.heading, self.head, moved = way, c, True
            self.body.insert(0, c)
        while len(self.body) > 1 and self.body[-1] not in on:
            self.body.pop()
        return moved

    def _nose(self, blue: np.ndarray, d: Cell) -> float:
        """How far the snake reaches from the middle of the head's square in this direction, in squares."""
        sx, sy = blue.shape[1] / self.cols, blue.shape[0] / self.rows
        t = np.arange(-1 if d == MOVES[self.heading] else 0, 2, 0.04)
        x = ((self.head[0] + .5 + t * d[0]) * sx).astype(int)
        y = ((self.head[1] + .5 + t * d[1]) * sy).astype(int)
        inside = (x >= 0) & (x < blue.shape[1]) & (y >= 0) & (y < blue.shape[0])
        on = np.zeros(len(t), bool)
        on[inside] = blue[y[inside], x[inside]]
        return float(t[np.argmin(on)]) if not on.all() else 2.0

    def _eyes(self, p: np.ndarray, blue: np.ndarray) -> tuple[float, float] | None:
        """The point between the eyes, in squares."""
        size = p.shape[1] / self.cols
        k = max(3, int(size / 4)) | 1
        white = (p.min(axis=2) > 215) & (cv2.dilate(blue.astype(np.uint8), np.ones((k, k), np.uint8)) > 0)
        n, _, stats, mid = cv2.connectedComponentsWithStats(
            cv2.morphologyEx(white.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)))
        spots = sorted(range(1, n), key=lambda i: -stats[i, cv2.CC_STAT_AREA])[:2]
        spots = [i for i in spots if stats[i, cv2.CC_STAT_AREA] > max(size * size * 0.02, 0.4 * stats[spots[0], cv2.CC_STAT_AREA])]
        if not spots:
            return None
        x, y = mid[spots].mean(axis=0)
        return x / size - 0.5, y / (p.shape[0] / self.rows) - 0.5

    def _trace(self, on: set[Cell]) -> list[Cell]:
        path = [self.head]
        while True:
            x, y = path[-1]
            step = next(((x + dx, y + dy) for dx, dy in MOVES.values() if (x + dx, y + dy) in on and (x + dx, y + dy) not in path), None)
            if step is None:
                return path
            path.append(step)

    def feed(self, board: np.ndarray) -> str | None:
        """The arrow key to press now, if the snake should turn."""
        light, dark = self._greens(board[::4, ::4])
        self.over = (light | dark).mean() < 0.1  # the score screen dims the board
        if self.over or not self._see(board):
            return None
        self.asked = self.choose()
        return self.asked if self.asked != self.heading else None

    def start(self) -> str:
        """The first key, which also starts the game."""
        self.asked = self.choose()
        return self.asked

    # ------------------------------------------------------------ planning

    def _free(self, c: Cell, body: list[Cell], steps: int) -> bool:
        """Whether c is empty after so many moves: the tail clears out as the snake goes."""
        if not (0 <= c[0] < self.cols and 0 <= c[1] < self.rows):
            return False
        return c not in body or len(body) - body.index(c) < steps

    def _path(self, body: list[Cell], goal: Cell) -> list[Cell]:
        start, seen, q = body[0], {body[0]}, deque([(body[0], 0)])
        came: dict[Cell, Cell] = {}
        while q:
            c, n = q.popleft()
            if c == goal and c != start:
                path = [c]
                while came[path[-1]] != start:
                    path.append(came[path[-1]])
                return path[::-1]
            for d in MOVES.values():
                nxt = c[0] + d[0], c[1] + d[1]
                if nxt not in seen and (self._free(nxt, body, n + 1) or nxt == goal):
                    seen.add(nxt)
                    came[nxt] = c
                    q.append((nxt, n + 1))
        return []

    def _room(self, body: list[Cell]) -> int:
        seen, q = {body[0]}, deque([(body[0], 0)])
        while q:
            c, n = q.popleft()
            for d in MOVES.values():
                nxt = c[0] + d[0], c[1] + d[1]
                if nxt not in seen and self._free(nxt, body, n + 1):
                    seen.add(nxt)
                    q.append((nxt, n + 1))
        return len(seen)

    def _safe(self, body: list[Cell]) -> bool:
        """A snake that can still reach its own tail is never trapped."""
        return len(body) < 4 or bool(self._path(body, body[-1]))

    def choose(self) -> str:
        """The shortest way to the apple, unless that would trap the snake."""
        head, body = self.head, self.body
        name = lambda c: next(k for k, d in MOVES.items() if (head[0] + d[0], head[1] + d[1]) == c)
        if self.apple and self.apple != head and (path := self._path(body, self.apple)):
            after = (path[::-1] + body)[:len(body) + 1]
            if self._safe(after):
                return name(path[0])
        options = []
        for k, d in MOVES.items():
            c = head[0] + d[0], head[1] + d[1]
            if self._free(c, body, 1):
                new = [c] + body[:-1]
                far = abs(c[0] - self.apple[0]) + abs(c[1] - self.apple[1]) if self.apple else 0
                options.append((self._safe(new), self._room(new), far, k))  # wait by taking the long way round
        return max(options)[3] if options else self.heading
