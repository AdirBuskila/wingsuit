"""The sentences of crafts/gridcraft.py on a real GridCraft, without microphone, Claude or anybody's files.

    python bench/gridcraft_live.py path\\to\\gridcraft.exe an\\empty\\folder

It opens its own window on a made-up sheet, with everything it writes in that folder, and closes it again.
Take the desktop first when others use it. Every line says what Wingsuit would say, and cells are read back.
"""
import base64
import csv
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROWS = "Item,City,Price,Units\nLamp,Haifa,100,3\nChair,Tel Aviv,250,1\nDesk,Haifa,900,2\nRug,Eilat,40,10\n"
# What to say (or a command), a word that must be in the answer ("!" in front: it has to fail, with that word), and cells to read back.
BODY = [["Lamp", "Haifa", 100, 3], ["Chair", "Tel Aviv", 250, 1], ["Desk", "Haifa", 900, 2], ["Rug", "Eilat", 40, 10]]
VAT = {"name": "With VAT", "formula": "=[Price]*[Units]*1.17", "number": "shekels"}
CHECKS = [
    ("what's the sum of column price", "1,290"), ("how many rows", "4 rows"),
    ("put twelve hundred in G2", "1", "G2", [[1200]]), ("put C2 times D2 in G2", "300", "G2", [[300]]),
    (("set", {"cell": "G3", "value": "=C2/Z9"}), "!#DIV/0!"), ("undo", "undone", "G2:G3", [[300], [None]]),
    ("clear g2", "cleared", "G2", [[None]]),
    (("add_column", VAT), "4 rows", "E1:E5", [["With VAT"], [351], [292.5], [2106], [468]]),
    ("undo", "undone", "E1:E5", [[None]] * 5), (("add_column", VAT), "4 rows"),
    ("sort by price descending", "highest first", "A2:C5", [["Desk", "Haifa", 900], ["Chair", "Tel Aviv", 250], ["Lamp", "Haifa", 100], ["Rug", "Eilat", 40]]),
    ("what's in a2", "Desk"), ("add a total under column price", "C6", "C6", [[1290]]), ("what's the sum of column price", "1,290"),
    ("show only rows where price is above 200", "2 of 4"), ("show all rows", "all rows"), ("show only rows where city is Paris", "!No row"),
    ("make the header bold and highlight it yellow", "bold"), ("format column price as currency", "currency"), ("what's in c2", "$900.00"),
    ("freeze the header", "froze"), ("fit the columns", "fitted"), ("make a pie chart of price by item", "pie"), ("make a bar chart", "bar"),
    ("insert two rows below row 3", "2 rows", "A3:A6", [["Chair"], [None], [None], ["Lamp"]]), ("undo", "undone", "A3:A4", [["Chair"], ["Lamp"]]),
    ("delete column C", "error"), ("undo", "undone", "C6", [[1290]]),
    ("clear a2 to b3", "cleared", "A2:B3", [[None, None], [None, None]]), ("undo", "undone", "A2:B2", [["Desk", "Haifa"]]),
    (("write", {"at": "I1", "rows": [["a", 1], ["b", "=J1+1"]]}), "filled", "I1:J2", [["a", 1], ["b", 2]]), ("undo", "undone", "I1", [[None]]),
    ("put 7 in h1 and fill h1 down to row 3", "filled", "H1:H3", [[7], [7], [7]]), ("undo all of that", "took", "H1:H3", [[None]] * 3),
    ("add a sheet called Budget", "Budget"), ("go to the budget sheet", "Budget"), ("put 5 in a1", "5", "A1", [[5]]), ("previous sheet", "on the sheet", "A1", [["Item"]]),
    ("export as csv", "exported"), ("export as csv", "exported"), ("export as pdf", "exported"), ("save as excel", "exported"),
    (("table", {}), "table"), (("add_column", {"name": "Double", "formula": "=[Price]*2"}), "4 rows", "F2", [[1800]]),
    ("show only rows where double is above 1000", "1 of 4"), ("show only rows where double is above 99999", "!No row"),
    ("show only rows where city is Haifa", "of 4"), ("show all rows", "all rows"), ("sort by item", "lowest first", "A2", [["Chair"]]),
    (("write", {"at": "L1", "rows": [["x"], ["a"], ["b"], ["a"], ["a"]]}), "filled"),
    (("data.removeDuplicates", {"range": "L1:L5", "columns": ["L"], "header": True}), "deleted 2 duplicate rows, 2 left", "L1:L5", [["x"], ["a"], ["b"], [None], [None]]),
    (("data.removeDuplicates", {"range": "L1:L3", "columns": ["L"], "header": True}), "found no duplicate rows"),
    (("home.conditionalFormat", {"range": "C2:C5", "rule": {"type": "cellIs", "operator": "greater", "value": 200, "preset": "lightRedFill"}}), "added the color rule"),
    (("home.conditionalFormat", {"range": "C2:C5", "rule": {"type": "duplicate", "preset": "yellowFill"}}), "added the color rule"),
    (("home.conditionalFormat", {"range": "A2:E5", "rule": {"type": "cellIs", "operator": "greater", "value": 200}}), "!whole rows"),
    (("home.conditionalFormat", {"range": "A2:E5", "rule": {"type": "expression", "formula": "=$C2>200", "preset": "greenFill"}}), "added the color rule"),
    (("home.conditionalFormat", {"range": "C2:C5", "rule": {"type": "top10", "rank": 1, "preset": "greenFill"}}), "added the color rule"),
    (("home.conditionalFormat", {"range": "C2:C5", "rule": {"type": "colorScale"}}), "added the color rule"),
    (("home.conditionalFormat", {"range": "C2:C5", "rule": {"type": "dataBar"}}), "added the color rule"),
    ("make the header italic and make it red", "italic"), ("undo all of that", "took"), (("home.deleteSheet", {"sheet": "Budget"}), "deleted"),
]


def exports(home: Path) -> None:
    """Read the files with something other than GridCraft."""
    for f in sorted(p for p in home.glob("shop*") if p.name != "shop.csv"):
        if f.suffix == ".csv":
            print(f.name, list(csv.reader(f.open(encoding="utf-8-sig")))[:3])
        elif f.suffix == ".pdf":
            print(f.name, subprocess.run(["pdftotext", "-layout", str(f), "-"], capture_output=True, text=True, encoding="utf-8").stdout.split()[:14])
        else:
            with zipfile.ZipFile(f) as z:
                cells = z.read("xl/worksheets/sheet1.xml").decode()
                print(f.name, z.testzip(), re.findall(r'name="([^"]+)"', z.read("xl/workbook.xml").decode()), re.findall(r"<f[^>]*>([^<]+)", cells),
                      sum("charts/chart" in n for n in z.namelist()), "charts")


def main(exe: str, folder: str) -> int:
    home = Path(folder).resolve()
    (home / "settings").mkdir(parents=True)
    os.environ.update(APPDATA=str(home / "settings"), WINGSUIT_HOME=str(home / "wingsuit"))
    from wingsuit import actions, control
    from wingsuit.crafts import channel
    from wingsuit.crafts.gridcraft import GridCraft, parse
    from wingsuit.screen import Snapshot
    if channel.window_pid("gridcraft"):
        print("GridCraft is already open, and that window is not ours. Stopping.")
        return 2
    sheet = home / "shop.csv"
    sheet.write_text(ROWS)
    GridCraft._save(on=True, program=exe)
    GridCraft.start(str(sheet))
    end = time.monotonic() + 30
    while not GridCraft.ready() and time.monotonic() < end:
        time.sleep(0.2)
    pid, bad = channel.window_pid("gridcraft"), 0
    hands = actions.Hands(None, None, lambda what: print("     asked:", what) or True, lambda *a: None)
    app = hands.crafts["gridcraft"]
    try:
        if not GridCraft.ready():
            print("It never let us in.")
            return 1
        time.sleep(1)
        print(app.describe(), "\n")
        for n, (said, want, *cells) in enumerate(CHECKS):
            steps = parse(said) if isinstance(said, str) else [{"do": "craft", "command": said[0], "params": said[1]}]
            app.begin()
            res = hands.run([{**s, "app": "gridcraft"} for s in steps], Snapshot(exe="gridcraft"))
            got = "; ".join(res.done) if res.ok else res.error
            ok = res.ok != want.startswith("!") and want.lstrip("!") in got
            if cells and (there := app._values(cells[0])) != cells[1]:
                ok, got = False, f"{got}  BUT {cells[0]} holds {there}"
            bad += not ok
            print("ok  " if ok else "BAD ", said, "->", got)
            if not ok or n == len(CHECKS) - 1 or "chart" in str(said):
                (home / f"look-{n}.jpg").write_bytes(base64.b64decode(app.preview()))
        print("\n" + app.describe() + "\n")
        exports(home)
    finally:
        if pid and Path(control.path_of(pid)).resolve() == Path(exe).resolve():
            os.kill(pid, 9)  # ours, started above; nothing is saved
    print(f"{len(CHECKS) - bad} of {len(CHECKS)} as expected")
    return bool(bad)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1], sys.argv[2]))
