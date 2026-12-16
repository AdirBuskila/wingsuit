"""The sentences of crafts/filmcraft.py on a real FilmCraft, without microphone, Claude or anybody's files.

    python bench/filmcraft_live.py path\\to\\filmcraft.exe [25 | 30000/1001] [folder to keep the results in]

It makes three clips in which the grays of the two halves count the frames and every clip has its own tint, opens its own
FilmCraft window with temporary settings, speaks to it, and then reads the exported files back frame by frame
with ffmpeg. So it knows which frames are really in them. Take the desktop first when others use it.
"""
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TINTS = {"red": 112, "green": 128, "blue": 144}  # the blue-difference channel of each clip
LONG = 150  # frames in each clip
bad: list[str] = []


def check(what: str, ok: bool, got: object = "") -> None:
    print("ok  " if ok else "BAD ", what, "->", got, flush=True)
    if not ok:
        bad.append(what)


def ffmpeg(*args: str) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True, capture_output=True).stdout


def make_clips(home: Path, rate: str) -> list[Path]:
    out = []
    for n, (name, tint) in enumerate(TINTS.items()):
        out.append(home / f"{name}.mp4")
        ffmpeg("-f", "lavfi", "-i", f"color=black:s=64x36:r={rate},format=yuv420p,geq=lum='if(lt(X,32),60+20*mod(N,8),60+8*floor(N/8))':cb={tint}:cr=128,scale=1920:1080:flags=neighbor,"
               "setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709:range=tv",
               "-f", "lavfi", "-i", f"sine=frequency={300 * (n + 1)}:sample_rate=48000", "-frames:v", str(LONG), "-shortest",
               "-c:v", "libx264", "-crf", "8", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out[-1]))
    return out


def frames(path: Path) -> list[tuple[str, int]]:
    """Which clip and which of its frames every picture in this file is. Looks at the middle only."""
    return [(name, n) for name, n, _ in pictures(path)]


def pictures(path: Path) -> list[tuple[str, int, float]]:
    """The same, with how bright the left half is: 16 is black."""
    raw = ffmpeg("-i", str(path), "-vf", "crop=iw/4:ih/4,scale=16:16:flags=area,format=yuv444p", "-fps_mode", "passthrough", "-f", "rawvideo", "-")
    out = []
    for i in range(0, len(raw), 768):
        y, u = raw[i:i + 256], sum(raw[i + 256:i + 512]) / 256
        left, right = (sum(y[r * 16 + c] for r in range(16) for c in cols) / 96 for cols in (range(1, 7), range(9, 15)))
        out.append((min(TINTS, key=lambda t: abs(TINTS[t] - u)), round((left - 60) / 20) + 8 * round((right - 60) / 8), left))
    return out


def part(name: str, a: int = 0, b: int = LONG) -> list[tuple[str, int]]:
    return [(name, n) for n in range(a, b)]


def probe(path: Path) -> str:
    return subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames,duration", "-of", "compact=p=0", str(path)],
                          capture_output=True, text=True).stdout.replace("\r", "").replace("\n", "  ")


def loudness(path: Path) -> float:
    err = subprocess.run(["ffmpeg", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(err.split("mean_volume:")[1].split()[0])


def main(exe: str, rate: str, keep: Path | None) -> int:
    with tempfile.TemporaryDirectory(prefix="wingsuit-film-", ignore_cleanup_errors=True) as tmp:
        home = Path(tmp)
        os.environ.update(WINGSUIT_HOME=str(home / "wingsuit"), FILMCRAFT_DATA_DIR=str(home / "settings"))
        (home / "settings").mkdir()
        from wingsuit import actions, control, reflex
        from wingsuit.crafts import channel, filmcraft
        from wingsuit.crafts.filmcraft import FilmCraft
        from wingsuit.screen import Snapshot
        filmcraft.folder = lambda name: home  # never the real desktop
        if channel.window_pid("filmcraft"):
            print("FilmCraft is already open, and that window is not ours. Stopping.")
            return 2
        if keep:
            keep.mkdir(parents=True, exist_ok=True)
        clips = make_clips(home, rate)
        control.pointer.user_moved = lambda *a: False  # somebody may be working beside this
        hands, news = actions.Hands(None, None, lambda what: False, lambda *a: None), []
        app = hands.crafts["filmcraft"]
        app.tell = lambda ok, said: news.append((ok, said))

        def say(words: str, want: str, show: bool = True) -> str:
            """What to say, and a word that must be in the answer. "!" in front: it has to fail, with that word."""
            app.begin()
            heard = reflex.parse(words, exe="filmcraft")
            if not heard or not heard.steps or heard.steps[0]["do"] != "craft":
                check(words, False, "not understood")
                return ""
            t = time.perf_counter()
            res = hands.run(heard.steps, Snapshot(title="film", exe="filmcraft"))
            got = "; ".join(res.done) if res.ok else res.error
            check(words, res.ok != want.startswith("!") and any(w in got for w in want.lstrip("!").split("|")), f"{got} [{time.perf_counter() - t:.2f} s]")
            return got

        def picture(name: str) -> None:
            if keep:
                (keep / f"{name}.jpg").write_bytes(base64.b64decode(app.preview()))

        def row() -> list[tuple[str, int, int]]:
            return [(i["name"].split(".")[0], i["a"], i["b"]) for i in app._film().main]

        def export(words: str, want: list | None = None, limit: float = 180) -> Path | None:
            """Export, wait for the news, and compare every frame."""
            before, n = set(home.glob("*.mp4")), len(news)
            say(words, "exporting")
            end = time.monotonic() + limit
            while len(news) == n and time.monotonic() < end:
                time.sleep(0.2)
            new = set(home.glob("*.mp4")) - before
            check("news of the export", len(news) > n and news[-1][0] and len(new) == 1, news[n:])
            if len(new) != 1:
                return None
            path = new.pop()
            if keep:
                shutil.copy2(path, keep / path.name)
            got = frames(path)
            if want is not None:
                off = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), None)
                check("every frame is the right one", got == want, f"{len(got)} frames, wanted {len(want)}, first wrong {off}: "
                      f"{got[off] if off is not None else ''} {want[off] if off is not None else ''} | {probe(path)}")
            return path

        FilmCraft._save(on=True, program=exe)
        t = time.monotonic()
        FilmCraft.start("--empty")
        while not FilmCraft.ready() and time.monotonic() < t + 60:
            time.sleep(0.1)
        pid = channel.window_pid("filmcraft")
        try:
            if not FilmCraft.ready():
                print("It never let us in.")
                return 1
            run = app._engine
            run("history.list")
            print(f"opened and signed in after {time.monotonic() - t:.1f} s")
            say("split here", "!Open a project")
            # What a person does by hand: a project with the three clips one after another.
            run("file.newProject", {"name": "holiday"})
            print("import:", run("file.import", {"paths": [str(c) for c in clips]}))
            items = {c["name"].split(".")[0]: c["item"] for c in run("project.inspect")["root"]["children"] if "item" in c}
            print("sequence:", run("file.newSequenceFromClip", {"items": [items["red"]]}))
            run("timeline.place", {"item": items["green"], "track": "V1", "audioTrack": "A1", "frame": LONG})
            run("timeline.place", {"item": items["blue"], "track": "V1", "audioTrack": "A1", "frame": 2 * LONG})
            run("file.saveAs", {"path": str(home / "holiday.fcproj")})
            run("timeline.select", {"clips": []})
            film = app._film()
            print(app.describe(), "\n")
            start = [("red", 0, 150), ("green", 150, 300), ("blue", 300, 450)]
            check("the timeline is as made", row() == start, row())
            five, eight, size = film.frame(5), film.frame(8), film.size

            # moving around
            say("go to the start", "0:00")
            say("play", "playing")
            seen = []
            for _ in range(8):
                time.sleep(0.5)
                seen.append(app._film().at)
            say("pause", "paused")
            check("it really plays", seen[-1] > 25, seen)
            at = app._film().at
            time.sleep(0.5)
            check("it really pauses", app._film().at == at, (at, app._film().at))
            say("go to 12.5 seconds", "0:12.5")
            check("the playhead is there", app._film().at == film.frame(12.5), app._film().at)
            say("go to the previous cut", "0:1")
            say("go to two minutes", "!only")

            # cutting, and one undo for each request
            say("remove from 5 to 8 seconds", "removed")
            cut = part("red", 0, five) + part("green", eight - LONG) + part("blue")
            check("the gap is closed", row() == [("red", 0, five), ("green", five, five + 300 - eight), ("blue", five + 300 - eight, 450 - eight + five)], row())
            export("export it", cut)
            say("undo", "last request")
            check("one undo brings all of it back", row() == start, row())
            say("redo", "last request")
            say("undo", "last request")
            say("split at 2 seconds and delete the first clip", "deleted")
            check("split and delete", row()[0] == ("red", 0, LONG - film.frame(2)), row())
            say("undo", "last request")
            check("both undone at once", row() == start, row())
            say("remove the last three seconds", "removed")
            check("the end is gone", row()[-1] == ("blue", 300, 450 - film.frames(3)), row())
            say("undo", "last request")
            say("keep only 2 to 4 seconds", "kept")
            check("only that part", row() == [("red", 0, film.frame(4) - film.frame(2))], row())
            say("undo", "last request")
            say("trim one second off the end of the first clip", "trimmed")
            say("extend the end of the first clip by 5 seconds", "extended")
            check("trimmed and extended", row() == start, row())
            say("undo that twice", "last request")
            check("as it was", row() == start, row())
            say("go to 7 seconds and split here", "split")
            say("split here", "!already")
            say("undo", "last request")

            # speed and sound
            say("make the second clip twice as fast", "200")
            check("half as long", row()[1] == ("green", 150, 225), row())
            say("undo", "last request")
            say("mute the second clip", "muted")
            items_now = app._film().items
            check("only its sound is off", [(i["kind"], i["name"][:5], i["enabled"]) for i in items_now if not i["enabled"]] == [("audio", "green", False)],
                  [(i["kind"], i["name"], i["enabled"]) for i in items_now])
            say("unmute the second clip", "unmuted")
            check("and on again", all(i["enabled"] for i in app._film().items))
            say("make the first clip louder", "6 dB")
            check("6 dB", [i["gainDb"] for i in app._film().audio[0]["items"]] == [6, 0, 0], [i["gainDb"] for i in app._film().audio[0]["items"]])
            say("undo", "last request")
            say("mute the video", "muted")
            quiet = export("export it as Quiet", part("red") + part("green") + part("blue"))
            if quiet:
                check("no sound in it", loudness(quiet) < -80, loudness(quiet))
            say("unmute the video", "unmuted")
            check("sound again", not app._film().audio[0]["muted"])

            # looks
            say("go to 6 seconds", "0:06")
            say("add a cross dissolve", "cross dissolve")
            say("add a dip to black between every clip", "2 cuts")
            say("fade in and out", "fades in and out")
            picture("transitions")
            faded = export("export it as Faded")
            if faded:
                y = [p[2] for p in pictures(faded)]
                check("same length, dark at both ends and at the cuts", len(y) == 450 and y[0] < 20 and y[-1] < 70 and min(y[140:160]) < 30 and min(y[290:310]) < 30,
                      [round(v) for v in (y[0], y[12], y[24], *y[140:160:4], *y[290:310:4], *y[425:450:8])])
            say("undo that three times", "last request")
            say("go to 1 second", "0:01")
            say("add a title that says Summer in Rome", "Summer in Rome")
            say("add a title that says A rather long title that will not fit on a single line at the bottom for 2 seconds", "rather long")
            say("add a caption that says Hello there", "Hello there")
            picture("title")
            say("make it vertical", "vertical")
            check("the shape", app._film().size == (1080, 1920), app._film().size)
            picture("vertical")
            tall = export("export it as Tall in 720p")
            if tall:
                check("720 by 1280 and filled to the edges", "width=720|height=1280" in probe(tall) and tall.name == "Tall.mp4", (tall.name, probe(tall)))
                ffmpeg("-ss", "1.5", "-i", str(tall), "-frames:v", "1", str((keep or home) / "tall.png"))
                edge = ffmpeg("-ss", "5.5", "-i", str(tall), "-frames:v", "1", "-vf", "crop=40:40:0:0,scale=1:1,format=gray", "-f", "rawvideo", "-")
                check("no black bar at the top", edge[0] > 60, edge[0])
            say("undo that 4 times", "last request")
            check("everything undone", (row(), app._film().size, len(app._film().video)) == (start, size, 1), (row(), app._film().size))

            # exports: stop one, never replace one
            app._engine("file.save", {})
            for i in range(3):  # longer, so there is something to stop
                for n, c in enumerate(("red", "green", "blue")):
                    run("timeline.place", {"item": items[c], "track": "V1", "audioTrack": "A1", "frame": LONG * (3 * i + n + 3)})
            files = set(home.glob("*.mp4"))
            say("export it in 4k", "exporting")
            say("how is the export going", "percent")
            say("remove from 5 to 8 seconds", "removed")
            say("stop the export", "stopped")
            check("no half file is left", set(home.glob("*.mp4")) == files, {p.name for p in set(home.glob("*.mp4")) - files})
            say("stop the export", "!no export")
            check("names are never reused", (home / "holiday.mp4").exists() and "holiday 2.mp4" not in {p.name for p in files})
            # closing the window in the middle
            n = len(news)
            say("export it in 4k", "exporting")
        finally:
            if pid and Path(control.path_of(pid)).resolve() == Path(exe).resolve():
                os.kill(pid, 9)  # ours, started above
        end = time.monotonic() + 20
        while len(news) == n and time.monotonic() < end:
            time.sleep(0.1)
        check("a closed window is told", news[n:] and not news[-1][0], news[n:])
        time.sleep(1)
        print(f"\n{len(bad)} not as expected", *bad, sep="\n  ")
        return bool(bad)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "25", Path(sys.argv[3]) if len(sys.argv) > 3 else None))
