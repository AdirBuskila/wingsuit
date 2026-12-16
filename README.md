<p align="center"><img src="assets/icon.png" width="140" alt="Wingsuit icon: an orange wingsuit flyer climbing over sunlit clouds"></p>

<h1 align="center">Wingsuit</h1>

<p align="center"><b>Talk to Windows. It moves before you've put your hand back on the mouse.</b></p>

<p align="center">
<a href="#install">Install</a> · <a href="#your-first-five-minutes">First five minutes</a> · <a href="#what-you-can-say">What you can say</a> · <a href="#the-brakes">The brakes</a> · <a href="#how-it-gets-this-fast">How it works</a> · <a href="#questions">Questions</a> · <a href="#limits">Limits</a>
</p>

<p align="center"><img src="assets/voice-notepad.gif" width="820" alt="Notepad opens while the sentence is still being spoken, then a short poem is typed into it"></p>
<p align="center"><b>"Open Notepad and write a short poem about tennis."</b><br><sub>A real voice at real speed. Notepad was open more than two seconds before the sentence was finished.<br>It heard "tenants", so the poem is about tenants. It mishears a word now and then.</sub></p>

Hold **right Ctrl**, say what you want, let go. Wingsuit opens apps, clicks, types, edits photos, cuts video, works in spreadsheets and writes your notes. It's free and open source, the simple commands run entirely on your PC, and anything risky waits for your yes.

## See it work

Recorded by Adir, who built it, with a real microphone. The gaps between commands are cut. Nothing is sped up.

<table align="center">
<tr>
<td align="center" width="50%"><img src="assets/voice-photocraft.gif" width="400" alt="A snowboarding photo is cropped to a square, then its background disappears"><br><b>"Crop this image to a square."<br>"Remove the background for me."</b><br><sub>Photos, in PhotoCraft. No AI model in the cloud.</sub></td>
<td align="center" width="50%"><img src="assets/voice-filmcraft.gif" width="400" alt="Three seconds are cut from a video, a title appears, and the video becomes square"><br><b>"Remove from five to eight seconds."<br>"Add a title that says Summer in Rome."</b><br><sub>Videos, in FilmCraft. No AI model in the cloud.</sub></td>
</tr>
<tr>
<td align="center"><img src="assets/voice-gridcraft.gif" width="400" alt="A table is filtered, gets a revenue column and then a pie chart"><br><b>"Add a column with the revenue of every row, and tell me which item earned the most."</b><br><sub>Spreadsheets, in GridCraft. Claude answered in three seconds: the desk, at 1,800.</sub></td>
<td align="center"><img src="assets/voice-pdfcraft.gif" width="400" alt="A PDF jumps to page three, then Wingsuit asks before it deletes page four"><br><b>"Go to page three."<br>"Remove page four."</b><br><sub>PDFs, in PdfCraft. It asks before it deletes. No AI model in the cloud.</sub></td>
</tr>
<tr>
<td align="center"><img src="assets/voice-flowchart.gif" width="400" alt="A flowchart of making coffee appears in an Obsidian note"><br><b>"Add a flowchart about how to make coffee."</b><br><sub>Notes, in Obsidian. Two seconds, with Claude.</sub></td>
<td align="center"><img src="assets/demo.gif" width="400" alt="Notepad opens early, a photo becomes a YouTube cover, a canvas of ideas appears, and a taught command opens two apps"><br><b>"When I say good morning…"</b><br><sub>Teach it your own commands. This one uses a synthetic voice.</sub></td>
</tr>
</table>

<p align="center"><a href="https://github.com/AdirBuskila/wingsuit/releases/latest"><b>Watch the videos with sound</b></a></p>
<p align="center"><sub>The spreadsheet clip is from an earlier session, where a bug hid the flyer behind the app. It now stays on top.</sub></p>

## It plays, too

Say "Solve this Sudoku" or "Play this game" and take your hands off the keyboard.

<table align="center"><tr>
<td align="center"><img src="assets/sudoku.gif" width="480" alt="An easy Sudoku filling itself in, number by number, with no mistakes"><br><b>"Solve this Sudoku."</b><br><sub>Read, solved and typed in under 13 seconds. 0 mistakes.</sub></td>
<td align="center"><img src="assets/snake.gif" width="341" alt="A long snake steering itself from apple to apple in Google's Snake"><br><b>"Play this game."</b><br><sub>32 apples in a minute, and still going.</sub></td>
</tr></table>

<p align="center"><sub>Real time, on sudoku.com and Google's Snake. Wingsuit's own game code is playing, recorded in a background browser, so the flyer isn't in the picture. No AI calls: your PC does the seeing, solving and steering.</sub></p>

## Why

OpenAI launched Skydive on December 14, and it's Mac-only for now. Windows users got a "later".

Wingsuit is the answer for the rest of us: free, open source, built for Windows. Hold **right Ctrl**, say what you want, let go. Or tap it twice and just keep talking.

**Good to know first:** it understands English only, and the bigger requests use Claude through your own API key. So far one request has usually cost between $0.0004 and $0.004. The simple commands are free and need no account.

## The numbers

Measured on a laptop (Ryzen 9 5900HX, speech runs on the CPU), from letting go of the key to the action being finished:

| You say | Done in |
|---|---|
| "Press plus" | 108 ms |
| "Select all" | 121 ms |
| "Type hello from Wingsuit, this was typed by voice" | 197 ms |
| "Click seven" | 240 ms |
| "Open Calculator" | 418 ms |
| "Open Notepad" | 669 ms |

In live mode, where you don't hold a key, add about half a second: it has to be sure you've finished talking. Requests that go to Claude usually take 1 to 6 seconds after the last word. Longer jobs take longer: one trip through a music site took about half a minute.

About 90 ms of each is a deliberate wait, so your last word isn't clipped. These are single runs: `bench/live.py` gets you your own.

And from the first recording session with a real microphone, counted from the moment Wingsuit had the words, which takes about 0.1 seconds more:

| In | You say | Done in |
|---|---|---|
| GridCraft | "Make a pie chart of price by item" | 137 ms |
| FilmCraft | "Add a title that says Summer in Rome" | 126 ms |
| PhotoCraft | "Crop this image to a square" | 159 ms |
| FilmCraft | "Remove from five to eight seconds" | 172 ms |
| PhotoCraft | "Remove the background for me" | 501 ms |
| Obsidian, with Claude | "Add a flowchart about how to make coffee" | 1.9 s |
| GridCraft, with Claude | "Add a column with the revenue of every row, and tell me which item earned the most" | 3.0 s |

**None of those commands touch the internet or an AI model.** "Volume up" shouldn't need a round trip to a data center, so here it doesn't take one.

**It starts before you finish.** Say "open Notepad and write a short poem about flying", and Notepad opens while you're still talking. Only harmless first parts start early: opening or switching to an app, opening a well-known site, and the volume. In a test of 30 spoken sentences with nothing really opened, 28 started early, half of them a second or more sooner. It never started the wrong thing in 42 sentences, including ones built to trick it (`bench/early.py`). Set `"early": false` in `config.json` to turn it off.

## Install

Windows 10 or 11, with Python 3.12 or 3.13 or [uv](https://docs.astral.sh/uv/). No administrator rights.

```powershell
git clone https://github.com/AdirBuskila/wingsuit
cd wingsuit
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Then open **Wingsuit** from the Start menu. The installer downloads about 110 MB of speech models, plus Python libraries, and checks each model against a fixed checksum.

Simple commands work right away, offline, with no account. For everything else, right-click the flyer and add a [Claude API key](https://platform.claude.com). It's stored in Windows Credential Manager, and you pay Anthropic directly for what you use.

## Your first five minutes

You don't need an API key for any of this. Hold right Ctrl, say the line, let go.

| Say | What happens |
|---|---|
| "Open Notepad and type hello" | Two commands in one breath |
| "Select all", then "copy" | Any shortcut, by name |
| "Open YouTube and set the volume to twenty" | YouTube opens before you get to the volume |
| "Open Calculator", then "click seven" | It clicks buttons by their name |
| "Keep scrolling", then "stop" | Reads along with you, hands off |
| "When I say focus time, mute and open Notepad" | Now "focus time" is a command of yours |

Then add a Claude key and ask for something bigger: "Summarize this page and show me a list."

## What you can say

**Instant, on your PC:** open or switch to an app · type anything · click a button by its name · press any shortcut · scroll, and keep scrolling until you say stop · tabs, back, refresh · copy, paste, undo · volume and music · search Google or YouTube · close, minimize, maximize · record the screen for 10 seconds · put a note on the screen · chain two, like "open Notepad and type hello"

**Anything else goes to Claude**, which reads the window in front of you and does the steps:

- "What should I prioritize in my inbox? Show me a list." The answer floats on your screen as a card.
- "Take a screenshot of the chart and attach it in a reply to Leah."
- "Make the orb red and blue, and have it rotate."
- "Play this game for me for about ten seconds." Then, while it plays: "Go faster."
- "Solve this Sudoku." It reads the board, solves it and fills it in on your PC, with no AI call when the whole board is in view.
- "From now on, every time I snap my fingers, hit send."

<p align="center"><img src="assets/claude.gif" width="720" alt="Wingsuit sorting an inbox, replying with a chart, changing code and playing a game by voice"></p>
<p align="center"><sub>Real speed, gaps trimmed. The pages are <a href="tools/stage">staged demo pages</a> and the voice is synthetic, so you can <a href="tools/film.py">film it again yourself</a>. <a href="https://github.com/AdirBuskila/wingsuit/releases/download/v0.1.0/wingsuit-launch.mp4">Watch the full film with sound.</a></sub></p>

### Teach it your own commands

Tell it once, in your own words, and it remembers, also after a restart:

- "When I say good morning, open Gmail, open Spotify and set the volume to 40." From then on, "good morning" does all three.
- "When I say wrap it up, write a summary of this page."
- "What are my commands?" · "Forget good morning."

If every part is an instant command, so is yours, with no AI. Otherwise it goes to Claude, and Wingsuit tells you so when you teach it. Anything that normally asks first still asks. Names need two words or more, and they can't replace a command that already exists. They're stored in `%USERPROFILE%\.wingsuit\commands.json`, as plain text, so don't teach it a password.

## Edit photos by voice, with ArtCraft

[PhotoCraft](https://github.com/storytold/photocraft) is the free, open-source photo editor from the ArtCraft suite. Wingsuit drives it through PhotoCraft's own commands, so nothing gets clicked and you watch the edits happen in your open picture.

**Set it up once:**

1. Install PhotoCraft from its [releases page](https://github.com/storytold/photocraft/releases). Wingsuit is tested with **0.24.6**. The project moves fast, so other versions may differ.
2. Open PhotoCraft once, then close it.
3. Right-click the flyer, choose **Connect PhotoCraft…** and say yes. This changes one setting in PhotoCraft and keeps a backup. While PhotoCraft is open, programs running under your Windows account can then control it. The same menu disconnects it.
4. Open a photo in PhotoCraft, hold right Ctrl and talk.

**Instant, with no AI,** while PhotoCraft is in front:

- "Crop this to a square and export it as PNG."
- "Remove the background, make it square, export as PNG to my desktop."
- "Crop to 16 by 9" · "resize it to 1080 wide" · "make it 50 percent" · "rotate it left" · "flip it" · "make it black and white" · "fix the colors" · "trim the edges" · "select the subject"
- "Undo" · "undo three times" · "undo all of that", which takes back your whole last request

**With Claude:**

- "Turn this into a YouTube cover with the title Slow Mornings, in warm sunset colors."
- "Export it for Instagram, a story and a YouTube thumbnail."
- "Make it warmer and a bit punchier."
- "Take a screenshot of just the formula." Then: "Put that in PhotoCraft in the top right corner, in white like chalk."

**Your files are safe by default.** An export is always a new file, next to the original unless you name a place. Replacing a file, saving over the original, deleting or flattening layers and closing a picture all ask first. Commands that nobody has reviewed are refused.

Good to know: PhotoCraft's background removal works well on objects with a clear outline, and poorly on fur, hair and portraits. Very large photos can be too much for its heavier filters.

### PDFs, videos and spreadsheets too

Three more apps from the same suite work with Wingsuit:

| App | Tested with | Say, with no AI | Or ask Claude |
| --- | --- | --- | --- |
| [PdfCraft](https://github.com/storytold/pdfcraft/releases/tag/v0.23.2) | 0.23.2 | "Go to page 3" · "rotate pages 1 to 2 right" · "remove pages two and four" · "extract page 1 to my desktop" · "make it smaller" · "export it to Word" | "Highlight the total, stamp it as a draft, and tell me what this document says." |
| [FilmCraft](https://github.com/storytold/filmcraft/releases/tag/v0.21.1) | 0.21.1 | "Split here" · "remove from 5 to 8 seconds" · "make it twice as fast" · "mute this clip" · "add a title that says Summer in Rome" · "make the video square" · "export it as Holiday Cut" | "Cut this down to the first six seconds and put a title on it that says Slow Mornings." |
| [GridCraft](https://github.com/storytold/gridcraft/releases/tag/v0.20.0) | 0.20.0 | "Put C2 times D2 in F2" · "what's the average of column D" · "sort by price" · "show only rows where price is above 200" · "make a pie chart of price by item" · "export as PDF" | "Add a column with the revenue of every row, highlight the rows above 500, and tell me which item earned the most." |

**Set one up:** install it, right-click the flyer, choose **Connect** with the app's name and say yes. Then say **"open PdfCraft"**, "open FilmCraft" or "open GridCraft", and open your file there. Always open them through Wingsuit: these versions only let in the program that started them, so a window you opened yourself has to be closed first. While the app is open, programs running under your Windows account could control it too. The same menu disconnects it.

**What happens to your files:** edits to the content of a PDF go into a new file beside the original. Exports are new files too. Replacing a file, deleting a whole sheet and removing duplicate rows ask first. Wingsuit never signs a PDF or fills in signature and password fields, and it refuses Python in spreadsheet cells.

They can't open a file for you by voice yet, so pick the file yourself with Ctrl+O. All three are new and were tested on small files. In FilmCraft, frame rates of 25 and 29.97 were checked, but not drop-frame timecode, locked tracks or missing footage.

## Notes in Obsidian

Say what you want written, and a finished note opens in [Obsidian](https://obsidian.md): tables, flowcharts, charts, formulas, callouts and canvases.

**Instant, with no AI call:**

- "New note called shopping" · "Open the note budget" · "Open today's note"
- "Search my vault for pizza"
- "Add to this note: buy milk" · "Add a task to water the plants", which goes to today's daily note

**With Claude:**

- "Make a note with a flowchart of how photosynthesis works and the main equation."
- "Make a note comparing these three laptops as a table," with the laptops on your screen.
- "Add a flowchart of the login flow." · "Write the quadratic formula." · "Chart my last five run times."
- "Make a canvas of ideas for a birthday party."

"Note that the gate code changed" still puts a card on your screen instead.

**Setup**

1. Install Obsidian and open a vault once. Wingsuit finds it by itself.
2. In Obsidian, turn on **Settings > General > Advanced > Command line interface**. On Windows this needs the 1.12.4 installer or newer. It also lets any program running under your Windows account control Obsidian.
3. Restart Wingsuit.

Without step 2, notes are still written and opened, but Wingsuit can't tell which note is open, can't rename, and draws only simple flowcharts.

**How it stays safe**

- Diagrams and formulas are checked by Obsidian's own engines before anything is written. If one can't be drawn, you get a list instead, and Wingsuit says so.
- It adds and creates. Changing existing text or renaming a note waits for your yes, and it has no way to delete one.
- With Obsidian in front, Claude gets the name of the open note and not the rest of the window. It reads a note only when your request needs it.

New notes go in a `Wingsuit` folder. To change that, or to pick a vault, set `"notes_folder"` and `"vault"` in `%USERPROFILE%\.wingsuit\config.json`.

## The flyer

The little flyer at the top of the screen is the whole interface. Your voice travels through its wings as light, and it flies to whatever it's clicking, so you always see what's about to happen. Drag it wherever you like.

- **Hold right Ctrl** to talk, let go to run.
- **Tap right Ctrl twice, or click the flyer,** for live mode: it keeps listening, and you can change your mind while it works.
- **Right-click it** for settings, your API key and what you've spent on Claude this month.

## The brakes

An assistant that can click anything needs brakes you can trust. These are code, not a polite request in a prompt, so text on a web page can't switch them off.

- **Grab the mouse and it lets go.** Stopped within 15 ms in testing. Pressing Esc twice works too.
- **Send, delete, buy, post, install:** it shows you the exact step and waits for your yes.
- **Every PowerShell command** is shown in full and waits for your yes.
- **Passwords, card numbers and recovery phrases:** it refuses to type into those fields.
- **Crypto wallet apps:** it won't touch the ones it knows.

It recognizes risky buttons by their English names, so treat it as a strong seat belt, not a guarantee.

## How it gets this fast

1. **It transcribes while you're still talking.** When you let go, the text is usually ready. NVIDIA's Parakeet model runs on the CPU in about 45 ms for a short command.
2. **It reads the screen instead of looking at it.** Windows can describe every button as text, in about 20 ms for a simple window and 250 to 400 ms for a crowded one. A screenshot is the fallback.
3. **Plain commands skip the AI.** If the whole sentence matches a known command, it runs. If there's any doubt, it goes to Claude.
4. **Claude acts in batches.** It plans several steps in one reply instead of one click per round trip.

There are no keyboard or mouse hooks, so nothing sits in the path of your own typing.

## Privacy

- Audio is processed in memory on your PC. It's never saved and never sent.
- The microphone stays open while Wingsuit runs, so your first word isn't lost. Quit from the tray to close it.
- Commands that need Claude send your words and the text of the front window to Anthropic, sometimes with a screenshot.
- A log of your commands stays in `%USERPROFILE%\.wingsuit`. Set `"keep_log": false` in `config.json` there to turn it off.

## Questions

**Is it really free?** Yes, and the code is MIT licensed. The simple commands cost nothing. For the bigger ones you pay Anthropic for what you use: so far usually well under a cent per request. The flyer's menu shows this month's total.

**Does it listen all the time?** The microphone is open while Wingsuit runs, but nothing is recorded or sent. It acts when you hold the key, in live mode, or after "Wingsuit…" if you turn on Hands-free.

**Can it delete or send something by mistake?** It shows you the step and waits for your yes. It knows risky buttons by their English names, so read [the brakes](#the-brakes) too.

**Do I need the Craft apps or Obsidian?** No. They're optional, and free.

**How do I stop it?** Grab the mouse, say "stop", or press Esc twice.

## Limits

This is a very new project, so here's what to expect:

- English only for now.
- It was tested on one Windows 10 laptop, mostly with a synthetic voice and for a short while by its maker, with a real microphone. It misheard a few names there ("GridCraft" became "grid crash"), and those are fixed. Live mode, finger snaps and the webcam need more testing with real microphones, rooms and cameras. If one of them fails for you, that's a useful bug report.
- It can play 2048, Sudoku and Google's Snake, and it does lose at Snake sometimes. Other games that keep moving by themselves are too fast for it.
- Claude can get things wrong. In testing it sometimes needed a second try on long requests with several steps.
- The speech model is small and fast, and it sometimes mishears short words. Wingsuit fixes the common slips ("note pad", "flick seven").
- It can't control windows running as administrator. Windows forbids it.
- Obsidian notes were tested with version 1.15.1. Names are easy to mishear, so check a task after you add it. Graphs of functions need the Desmos plugins, and 3D models can't be embedded.
- Some apps and games don't describe their buttons, so those need Claude and a screenshot.

## Make it better

Wingsuit is open source, and ideas are as welcome as code. If you think it should do something differently, say so or build it.

Found something broken? [Open an issue](https://github.com/AdirBuskila/wingsuit/issues) with the sentence you said and what happened. The best first contribution is a new instant command: they're all in [`reflex.py`](wingsuit/reflex.py), and each one needs a line in [`test_logic.py`](tests/test_logic.py).

```powershell
& "$env:USERPROFILE\.wingsuit\venv\Scripts\python.exe" -m pytest tests
```

## Credits

Built by [Adir Buskila](https://github.com/AdirBuskila) with Claude. Powered by Claude, [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), [NVIDIA Parakeet](https://huggingface.co/nvidia/parakeet-tdt_ctc-110m) (CC BY 4.0), [Silero VAD](https://github.com/snakers4/silero-vad) and a [Piper](https://github.com/rhasspy/piper) voice trained on the public-domain LJ Speech dataset.

[MIT license](LICENSE). Not affiliated with OpenAI or Anthropic.
