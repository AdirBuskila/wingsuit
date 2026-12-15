<p align="center"><img src="assets/icon.png" width="140" alt="Wingsuit icon: a flyer made of sound wave bars, diving over a sunset"></p>

<h1 align="center">Wingsuit</h1>

<p align="center"><b>Talk to Windows. It moves before you've put your hand back on the mouse.</b></p>

<p align="center">
<a href="#install">Install</a> · <a href="#what-you-can-say">What you can say</a> · <a href="#the-brakes">The brakes</a> · <a href="#how-it-gets-this-fast">How it works</a> · <a href="#limits">Limits</a>
</p>

<p align="center"><img src="assets/demo.gif" width="820" alt="Wingsuit opening Notepad, typing, and using Calculator by voice"></p>
<p align="center"><sub>Real app, real speed, not sped up. The commands are played by a synthetic voice so you can <a href="tools/demo.py">reproduce the recording</a>.</sub></p>

OpenAI launched Skydive on December 14, and it's Mac-only for now. Windows users got a "later".

Wingsuit is the answer for the rest of us: free, open source, built for Windows. Hold **right Ctrl**, say what you want, let go.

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

About 90 ms of each is a deliberate wait, so your last word isn't clipped. These are single runs: `bench/live.py` gets you your own.

**None of those commands touch the internet or an AI model.** "Volume up" shouldn't need a round trip to a data center, so here it doesn't take one.

## Install

Windows 10 or 11, with Python 3.11 to 3.13 or [uv](https://docs.astral.sh/uv/). No administrator rights.

```powershell
git clone https://github.com/AdirBuskila/wingsuit
cd wingsuit
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Then open **Wingsuit** from the Start menu. The installer downloads about 110 MB of speech models, plus Python libraries, and checks each model against a fixed checksum.

Simple commands work right away, offline, with no account. For everything else, right-click the pill and add a [Claude API key](https://platform.claude.com). It's stored in Windows Credential Manager, and you pay Anthropic directly for what you use.

## What you can say

**Instant, on your PC:** open or switch to an app · type anything · click a button by its name · press any shortcut · scroll · tabs, back, refresh · copy, paste, undo · volume and music · search Google or YouTube · close, minimize, maximize · chain two, like "open Notepad and type hello"

**Anything else goes to Claude**, which reads the window in front of you and does the steps: "open the email from Dana", "turn on dark mode in settings", "sort these files by date".

**Hands-free:** click the pill, then start with "Wingsuit…"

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

## Limits

This is a day-old project, so here's what to expect:

- English only for now.
- The instant commands are tested on a real desktop. The Claude side passes its tests against a simulated Claude, but it hasn't had real-world use yet. Expect rough edges there.
- The speech model is small and fast, and it sometimes mishears short words. Wingsuit fixes the common slips ("note pad", "flick seven").
- It can't control windows running as administrator. Windows forbids it.
- Some apps and games don't describe their buttons, so those need Claude and a screenshot.

Found something broken? [Open an issue](https://github.com/AdirBuskila/wingsuit/issues) with the sentence you said and what happened. The best first contribution is a new instant command: they're all in [`reflex.py`](wingsuit/reflex.py), and each one needs a line in [`test_logic.py`](tests/test_logic.py).

```powershell
& "$env:USERPROFILE\.wingsuit\venv\Scripts\python.exe" -m pytest tests
```

## Credits

Built by [Adir Buskila](https://github.com/AdirBuskila) with Claude. Powered by Claude, [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), [NVIDIA Parakeet](https://huggingface.co/nvidia/parakeet-tdt_ctc-110m) (CC BY 4.0), [Silero VAD](https://github.com/snakers4/silero-vad) and a [Piper](https://github.com/rhasspy/piper) voice trained on the public-domain LJ Speech dataset.

[MIT license](LICENSE). Not affiliated with OpenAI or Anthropic.
