"""The sentences of crafts/gridcraft.py on a real GridCraft, without microphone, Claude or anybody's files.

    python bench/gridcraft_live.py path\\to\\gridcraft.exe

It opens its own window on a made-up sheet, with settings in a temporary folder, and closes it again.
Take the desktop first when others use it. Every line says what Wingsuit would say.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROWS = "Item,City,Price,Units\nLamp,Haifa,100,3\nChair,Tel Aviv,250,1\nDesk,Haifa,900,2\nRug,Eilat,40,10\n"
# What to say (or a command), and a word that must be in the answer. "!" in front: it has to fail, with that word.
CHECKS = [
    ("what's the sum of column price", "1,290"), ("how many rows", "4 rows"),
    ("put twelve hundred in G2", "1"), ("put C2 times D2 in G2", "300"), (("set", {"cell": "G3", "value": "=C2/Z9"}), "!#DIV/0!"), ("undo", "undone"),
    (("add_column", {"name": "With VAT", "formula": "=[Price]*[Units]*1.17", "number": "shekels"}), "4 rows"),
    ("sort by price descending", "highest first"), ("what's in a2", "Desk"),
    ("add a total under column price", "1290|1,290"), ("what's the sum of column price", "1,290"),
    ("show only rows where price is above 200", "2 of 4"), ("show all rows", "all rows"), ("show only rows where city is Paris", "!No row"),
    ("make the header bold and highlight it yellow", "bold"), ("format column price as currency", "currency"), ("freeze the header", "froze"),
    ("fit the columns", "fitted"), ("make a pie chart of price by item", "pie"), ("insert two rows below row 3", "2 rows"), ("undo", "undone"),
    ("delete column C", "error"), ("undo", "undone"), ("clear a2 to b3", "cleared"), ("undo", "undone"),
    ("add a sheet called Budget", "Budget"), ("go to the budget sheet", "Budget"), ("previous sheet", "on the sheet"),
    ("export as csv", "exported"), ("export as pdf", "exported"), ("save as excel", "exported"), ("make this a table", "table"),
    ("make the header italic and make it red", "italic"), ("undo all of that", "took"),
]


def main(exe: str) -> int:
    with tempfile.TemporaryDirectory(prefix="wingsuit-grid-", ignore_cleanup_errors=True) as tmp:
        home = Path(tmp)
        os.environ.update(APPDATA=str(home / "settings"), WINGSUIT_HOME=str(home / "wingsuit"))
        (home / "settings").mkdir()
        from wingsuit import control
        from wingsuit.crafts import channel
        from wingsuit.crafts.gridcraft import GridCraft, parse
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
        pid, app, bad = channel.window_pid("gridcraft"), GridCraft(), 0
        try:
            if not GridCraft.ready():
                print("It never let us in.")
                return 1
            time.sleep(1)
            print(app.describe(), "\n")
            for said, want in CHECKS:
                steps = parse(said) if isinstance(said, str) else [{"command": said[0], "params": said[1]}]
                app.begin()
                try:
                    got, failed = "; ".join(app.run(s["command"], s["params"])[0] for s in steps), False
                except channel.CraftError as e:
                    got, failed = str(e), True
                ok = failed == want.startswith("!") and any(w in got for w in want.lstrip("!").split("|"))
                bad += not ok
                print("ok  " if ok else "BAD ", said, "->", got)
            print("\nfiles:", ", ".join(f"{p.name} {p.stat().st_size}" for p in home.glob("shop*")))
        finally:
            if pid and Path(control.path_of(pid)).resolve() == Path(exe).resolve():
                os.kill(pid, 9)  # ours, started above
                time.sleep(1)
        print(f"{len(CHECKS) - bad} of {len(CHECKS)} as expected")
        return bool(bad)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1]))
