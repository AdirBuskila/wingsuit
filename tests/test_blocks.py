"""What may be written into a note. None of this needs Obsidian."""
import json

import pytest

from wingsuit import blocks

GOOD = r"""# Photosynthesis

Costs $5 and $10, or $900 | $1,200. Inline $E = mc^2$ works.

```mermaid
flowchart TD
  A[Light] --> B{Enough?}
  B -->|yes| C["Sugar (glucose)"]
```

$$6CO_2 + 6H_2O \xrightarrow{\text{light}} C_6H_{12}O_6 + 6O_2$$

> [!tip] Remember
> Light becomes sugar.

| Laptop | Price |
| --- | --- |
| A \| B | 1 |

```python
x = "$$ | \frac"
```
"""


def kinds(text, plugins=frozenset(), engine=None):
    return [p.kind for p in blocks.problems(blocks.tidy(text), plugins, engine)]


def fence(lang, body):
    return f"```{lang}\n{body}\n```"


def test_a_good_note_passes_and_is_left_alone():
    assert kinds(GOOD) == []
    assert blocks.tidy(GOOD) == GOOD.strip("\n")


@pytest.mark.parametrize("text, kind", [
    ("```python\nx = 1", "fence"),
    (fence("dataview", "LIST"), "plugin"),
    (fence("desmos-graph-3d", "z=x"), "plugin"),
    (fence("stl", "cube"), "plugin"),
    (fence("mermaid", "flowchart TD\n A[Light --> B"), "mermaid"),
    (fence("mermaid", "flowchart TD\n start --> end"), "mermaid"),
    (fence("mermaid", "hello world"), "mermaid"),
    (r"$$\frac{1}{2$$", "math"),
    (r"$$\left( x$$", "math"),
    (r"$$\begin{matrix} a$$", "math"),
    ("text $$x", "math"),
    (r"The answer is \frac{1}{2}.", "math"),
    ("| a | b |\n| --- | --- |\n| 1 | 2 | 3 |", "table"),
    ("| a | b |\n| --- |\n| 1 | 2 |", "table"),
    ("| a | b |\n| 1 | 2 |", "table"),
    ("bad \x07 bell", "text"),
])
def test_what_would_not_render_is_found(text, kind):
    assert kinds(text) == [kind]


def test_a_plugin_block_is_fine_when_its_plugin_is_on():
    assert kinds(fence("desmos-graph-3d", "z=x"), {"desmos-three-d"}) == []


def test_lost_backslashes_in_math_come_back():
    assert blocks.tidy("$$\theta \times \x0crac{1}{2} + \nabla f$$") == r"$$\theta \times \frac{1}{2} + \nabla f$$"


def test_other_delimiters_become_the_ones_obsidian_draws():
    assert blocks.tidy(r"So \(x^2\) and \[y = \sqrt{2}\] but \[not math\]") == r"So $x^2$ and $$y = \sqrt{2}$$ but \[not math\]"


def test_brackets_in_a_label_get_quotes():
    assert 'A["Light (sun)"] --> B' in blocks.tidy(fence("mermaid", "flowchart TD\n A[Light (sun)] --> B"))
    for shape in ("A[(Database)] --> B", "A([Start]) --> B", "A[[Sub]] --> B"):
        assert shape in blocks.tidy(fence("mermaid", "flowchart TD\n " + shape))


def test_a_table_under_a_paragraph_gets_room():
    assert blocks.tidy("Prices:\n| a |\n| --- |\n| 1 |").startswith("Prices:\n\n| a |")


def test_obsidians_engine_has_the_last_word():
    seen = []

    def engine(items):
        seen.extend(items)
        return ["Parse error on line 2" if k == "mermaid" else "" for k, _ in items]
    assert kinds(fence("mermaid", "sequenceDiagram\n A->>B: hi") + "\n\n$x$", engine=engine) == ["mermaid"]
    assert [k for k, _ in seen] == ["mermaid", "math"]
    assert kinds(fence("mermaid", "sequenceDiagram\n A->>B: hi"), engine=lambda items: ["" for _ in items]) == []


def test_without_the_engine_only_simple_flowcharts_pass():
    assert kinds(fence("mermaid", "sequenceDiagram\n A->>B: hi"), engine=lambda items: None) == ["mermaid"]
    assert kinds(fence("mermaid", "flowchart LR\n a[One] --> b(Two)\n b -.-> c((Three))\n c -- \"No\" --> a")) == []


def test_broken_blocks_become_something_readable():
    def fixed(text):
        t = blocks.tidy(text)
        return blocks.fall_back(t, blocks.problems(t))
    out, said = fixed("# T\n\n" + fence("mermaid", "flowchart TD\n A[Log in] -->|ok| B[Home]\n start --> end"))
    assert "1. Log in → Home (ok)" in out and "```" not in out and "list" in said[0]
    assert blocks.steps_of('flowchart TD\n A{"Valid?"} -- "No" --> B["Show an error"]') == ["Valid? → Show an error (No)"]
    out, said = fixed("| a | b |\n| --- | --- |\n| 1 | 2 | 3 |\n| 4 |")
    assert out.split("\n")[2:] == [r"| 1 | 2 \| 3 |", "| 4 |  |"] and not said
    out, said = fixed("Before\n\n$$\\frac{1}{2$$\n\nAfter")
    assert "frac" not in out and "After" in out and "formula" in said[0]
    for text in ("a\n\n" + fence("dataview", "LIST"), "```python\nx = 1"):
        out, _ = fixed(text)
        assert blocks.problems(out) == []


def test_canvas_is_valid_and_nothing_overlaps():
    cards = [{"id": i, "text": f"Card {i}\n" + "word " * 30, "color": "4"} for i in "abcd"]
    d = json.loads(blocks.canvas(cards, [{"from": "a", "to": "b"}, {"from": "a", "to": "c", "label": "why"},
                                         {"from": "c", "to": "d"}, {"from": "d", "to": "a"}]))
    assert len(d["nodes"]) == 4 and len(d["edges"]) == 4 and d["edges"][1]["label"] == "why"
    n = d["nodes"]
    for i, a in enumerate(n):
        for b in n[i + 1:]:
            assert a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or \
                a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]


@pytest.mark.parametrize("cards, links", [([], []), ([{"id": "a", "text": "x"}] * 2, []), ([{"id": "a", "text": ""}], []),
                                          ([{"id": "a", "text": "x"}], [{"from": "a", "to": "z"}])])
def test_a_bad_canvas_is_refused(cards, links):
    with pytest.raises(ValueError):
        blocks.canvas(cards, links)
