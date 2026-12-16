"""The sentences of crafts/filmcraft.py on a real FilmCraft, without microphone, Claude or anybody's files.

    python bench/filmcraft_live.py path\\to\\filmcraft.exe

It opens its own window on FilmCraft's demo project, with settings in a temporary folder, and closes it again.
Take the desktop first when others use it. Every line says what Wingsuit would say.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# What to say (or a command), and a word that must be in the answer. "!" in front: it has to fail, with that word.
CHECKS = [
    ("go to the start", "0:00"), ("play", "playing"), ("pause", "paused"), ("go to 2 seconds", "0:02"), ("split here", "split"), ("undo", "last request"),
    ("split here", "split"), ("split here", "!already"), ("remove from 1 to 2 seconds", "removed"), ("undo", "last request"), ("redo", "last request"),
    ("remove the last second", "removed"), ("go to the previous cut", "went"), ("trim one second off the end of the first clip", "trimmed"), ("undo", "last request"),
    ("make the first clip twice as fast", "200"), ("undo", "last request"), ("mute the video", "muted"), ("unmute the video", "unmuted"),
    (("mute", {"nth": 1}), "muted"), ("undo", "last request"), ("make the video louder", "louder"),
    ("add a cross dissolve", "cross dissolve"), ("fade in and out", "fades"), ("go to the start", "0:00"),
    ("add a title that says Summer in Rome", "Summer in Rome"), ("add a caption that says Hello", "Hello"),
    ("make it vertical", "vertical"), ("undo", "last request"), ("make it vertical", "vertical"),
    ("delete the last clip", "deleted"), ("go to nine hours", "!only"),
    ("export it in 720p", "exporting"), ("how is the export going", "percent|ready"), ("stop the export", "stopped|finished"),
    ("export it", "exporting"),
]


def main(exe: str) -> int:
    with tempfile.TemporaryDirectory(prefix="wingsuit-film-", ignore_cleanup_errors=True) as tmp:
        home = Path(tmp)
        os.environ.update(APPDATA=str(home / "settings"), WINGSUIT_HOME=str(home / "wingsuit"), FILMCRAFT_DATA_DIR=str(home / "settings" / "FilmCraft"))
        (home / "settings" / "FilmCraft").mkdir(parents=True)
        from wingsuit import control
        from wingsuit.crafts import channel, filmcraft
        from wingsuit.crafts.filmcraft import FilmCraft, parse
        filmcraft.folder = lambda name: home  # the demo project has no folder, so exports would go to the real desktop
        if channel.window_pid("filmcraft"):
            print("FilmCraft is already open, and that window is not ours. Stopping.")
            return 2
        FilmCraft._save(on=True, program=exe)
        FilmCraft.start("--demo")
        end = time.monotonic() + 60
        while not FilmCraft.ready() and time.monotonic() < end:
            time.sleep(0.2)
        pid, app, bad, news = channel.window_pid("filmcraft"), FilmCraft(), 0, []
        app.tell = lambda ok, said: news.append((ok, said))
        try:
            if not FilmCraft.ready():
                print("It never let us in.")
                return 1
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
            (home / "look.txt").write_text(f"{len(app.preview())} characters of picture")
            end = time.monotonic() + 180
            while not news and time.monotonic() < end:
                time.sleep(0.5)
            print("\nnews:", news, "\nfiles:", ", ".join(f"{p.name} {p.stat().st_size}" for p in home.glob("*.*")))
            bad += not (news and news[0][0])
        finally:
            if pid and Path(control.path_of(pid)).resolve() == Path(exe).resolve():
                os.kill(pid, 9)  # ours, started above
                time.sleep(1)
        print(f"{bad} not as expected")
        return bool(bad)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1]))
