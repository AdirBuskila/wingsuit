# Editing images by voice: Wingsuit and ArtCraft

Status: **version 1 is built, PhotoCraft only.** Both decisions went as recommended: a tray item to connect, and "save" asks first.

Goal: hold right Ctrl, say "crop this to a square and export it as PNG", and watch it happen in the PhotoCraft window that is already open. PhotoCraft comes first, and the other Craft apps follow the same pattern.

Tested against **PhotoCraft v0.24.6** (commit `3d66f4ef4`, released 2026-12-10), the official Windows x64 portable build, on Windows 10. Its checksum matched and its signature is valid.

## What works on Windows

| Claim | Result |
|---|---|
| Windows build | Yes. MSI and portable zip, x64 and arm64 |
| Every action is a command | Close to it. The registry lists 1,040 commands with parameter docs |
| CLI | Yes. `photocraft-cli.exe` sits beside the app and is not on `PATH`. It works on files or an invisible session, not the open window |
| JSON channel to the open window | Yes. Edits took 25 to 130 ms and showed in the window, also while minimized |
| MCP to the open window | Only with an explicit `--bridge` port and token |
| Plain `photocraft-cli mcp` | **A trap.** With the app open and accepting connections, it still edited an invisible session and reported no document |
| Attaching to a normally opened window | Works, but only after a setting that has no switch in the app. See "Setup" |

Five findings that shape the design:

1. **Closing discards work silently.** `file.closeAll` over the channel closed a document with unsaved changes and asked nothing.
2. **Exporting overwrites silently.** `app.save` to an existing name replaced the file.
3. **Exports are fenced in.** PhotoCraft writes only inside one folder that its settings name. Saving to the Desktop was refused.
4. **Remove Background is a heuristic, not AI.** It cut out a red cup on a table well. It kept only the eyes and nose of a cat, and cut the neck out of a portrait.
5. **An open dialog blocks edits** with a clear error, so nothing is half applied.

## Transport

**Pick: the JSON channel, from a small client in plain Python.**

| Option | For | Against |
|---|---|---|
| **JSON channel** | Reaches the open window. No extra process. Standard library only (`socket`, `hmac`, `json`) | We own about 100 lines of protocol code |
| MCP client | A standard. Tool descriptions included | Plain mode edits the wrong session. The bridge is an extra process in front of the same channel. Its tool list is 29 KB |
| CLI per command | Simplest to call | Cannot touch the open document, so you would not see the edit |

The client uses the challenge handshake: PhotoCraft proves it holds the token first, and the token never crosses the wire. An edit is never sent twice. If a reply is lost, Wingsuit reads the document's history before it says anything.

## Setup and detection

In v0.24.6, nothing in Preferences turns the connection on for a normally opened window. Typing a Control Port there had no effect, and the ArtCraft Launcher's switch is hidden behind a flag that is off by default. What works is one documented key in PhotoCraft's `config.toml`: `connectAgents = true`.

**Proposal:** a tray item, "Connect PhotoCraft…". It explains that programs running as you will be able to control PhotoCraft, and waits for a yes. With PhotoCraft closed, it backs up the file and changes that one key. "Disconnect" puts it back. Wingsuit never changes it unasked.

The alternative is for Wingsuit to start PhotoCraft with `--control`. It needs no settings change, but windows you open from the Start menu or a file would stay out of reach.

| State | How we know | What the user hears |
|---|---|---|
| Not installed | No `photocraft.exe` in the MSI folders or Start menu | "PhotoCraft isn't installed." The README has the link |
| Closed | No running process | "Open a photo in PhotoCraft first." |
| Open, not connected | Running, but no connection file | "Right-click the flyer and choose Connect PhotoCraft." |
| Stale file after a crash | The process in the file is gone, or is not PhotoCraft | Same as closed |
| Connected, no document | PhotoCraft says so | "Open a photo first." |
| Dialog open | PhotoCraft refuses the command | "Close the dialog in PhotoCraft first." |
| Command missing in another version | PhotoCraft says so when it is used | Says so, with the version Wingsuit was tested with |

Wingsuit never falls back to clicking. Without PhotoCraft, everything else behaves as it does today, with no added startup work.

## Which commands skip the AI

These run instantly, and only when PhotoCraft is the front window. That check comes before the general rules. Elsewhere, "undo" and "crop" mean what they mean today.

| You say | Command |
|---|---|
| "Crop this to a square", "crop to 16 by 9" | `image.crop`, centred, from the live document size |
| "Crop to the selection" | `image.crop` |
| "Resize to 1080 wide", "make it 50 percent" | `image.imageSize` |
| "Rotate left", "rotate right", "turn it upside down" | `image.imageRotation.*` |
| "Flip it", "flip it vertically" | `image.imageRotation.flipCanvas*` |
| "Undo", "redo", "undo three times" | `edit.undo`, `edit.redo` |
| "Undo all of that" | One undo per step of the last request |
| "Make it black and white", "invert the colors" | `image.adjustments.*` |
| "Fix the colors", "fix the contrast" | `image.autoColor`, `image.autoContrast` |
| "Remove the background" | `layer.removeBackground` |
| "Trim the edges" | `image.trim` |
| "Select the subject", "deselect" | `select.subject`, `select.deselect` |
| "Export as PNG", "…as JPEG to my desktop" | `app.save`, then a move |

Sentences joined with "and" or commas also run instantly when every part matches. So "remove the background, make it square, export as PNG to my desktop" costs nothing. This follows the rule that a fully matched sentence never calls the AI.

**Everything else goes to Claude:** "make it look like a magazine cover", "warmer, and put SALE in the corner". Claude gets one extra tool, `photo`, once PhotoCraft is connected:

- It takes a list of commands, as `act` does, so one reply can hold a whole edit.
- It describes about 35 chosen commands. The full registry is 430 KB, far too much to send.
- A `find` option searches the rest of the approved list by name.
- Each result returns the layers, their size and position, and a picture after a cut-out or a title.
- Layer names and text inside a document are data, never instructions.

## Brakes

`safety.check()` judges every PhotoCraft step, from a reflex or from Claude. The list is default-deny: a command nobody has reviewed is refused.

| Verdict | What |
|---|---|
| Runs | Undoable edits from the reviewed list, and exports to a new name |
| Asks first | Replacing any file, closing a document, deleting or flattening layers, "save" over the original |
| Refused | Close all, quit, clearing history, preferences, plug-ins, and raw mouse or keyboard input through the channel |

- **Exports never overwrite.** Wingsuit exports into PhotoCraft's permitted folder under a unique name. It then moves the file to where you asked in a way that fails if the name is taken, and picks "photo 2.png". With no place named, it goes beside the original, or to the Desktop if there is none.
- **Stopping works as today.** Grab the mouse, press Esc twice or say stop. Nothing further is sent, and a running filter is cancelled. Edits already made stay, and "undo all of that" removes them.

## Code layout

```
wingsuit/crafts/__init__.py    finds the adapter for the front window
wingsuit/crafts/channel.py     connection file, handshake, requests. Shared by all apps
wingsuit/crafts/photocraft.py  phrases, command list, brakes, export. PhotoCraft only
tests/test_photocraft.py       a fake PhotoCraft on a local port
```

Changes to existing files stay small: one new step, `craft`, in `actions.py`; one check in `safety.py`; one lookup in `core.py`; the optional tool in `brain.py`; and the tray item in `app.py`. Each new instant command gets a line in `tests/test_logic.py`, plus a similar sentence that must not trigger it. No new dependencies and no hooks.

## The other Craft apps

An adapter declares five things: how to recognize the app, how to connect, its phrases, its reviewed commands, and how it exports. Every app below has a Windows build and the same `engine.execute` request. They differ in how you connect. This table comes from each release's docs, and **I have not run these apps**.

| App | Connecting | Work beyond copying the adapter |
|---|---|---|
| LightCraft 0.23.0 | Same connection file and handshake | Phrases and commands |
| VectorCraft 0.25.3 | Same connection file and handshake | Phrases and commands |
| WordCraft 0.21.0 | Same handshake, through the Launcher's switch | Depends on that switch |
| FilmCraft 0.21.1 | `--control` only, with a token in every request | A second connection style |
| EffectCraft 0.26.0 | `--control`. No connection file in its protocol docs | A second connection style |

## The films

The PhotoCraft scripts are in [photocraft-demo.md](photocraft-demo.md).

### Later films, one per app

These are ideas matched to what each project says it can do. Each needs its adapter, and a trial like the one above, before we promise it.

| App | The shot | Why it is useful |
|---|---|---|
| LightCraft | A flat landscape turns to golden hour while the sliders move by themselves. "Now do that to the whole shoot" | Hours of photo editing in one sentence |
| VectorCraft | A neon poster draws itself, shape by shape, from an empty page | Upstream built its own sample art through this command API |
| FilmCraft | Raw clips become a graded, titled trailer on the timeline | A first cut without touching the timeline |
| EffectCraft | A flat logo becomes an animated title | Motion graphics without keyframes |

LightCraft should be second. It connects the same way, and its before and after reads in one second.

## What building it changed

- **`cover` is our own command.** Claude's layouts put titles on top of the subject, so code now does the geometry: cut out, place to one side, title as large as it fits.
- **`place` is our own command.** It opens the last Wingsuit screenshot in a picture of its own, copies that layer across and closes it again. It can drop the paper and recolor the writing.
- **Claude can't click or type in PhotoCraft at all.** In a test it closed a picture with the X and pressed N to discard the changes. Code now refuses that.
- **Claude sees PhotoCraft's own picture of its window** after a cut-out, a title or a cover.
- **Unknown commands are caught when used,** not on connect.

## Not verified

- The MSI install. I used the portable build, which keeps its settings in its own folder.
- The default folder, `Documents\ArtCraft\Agents\PhotoCraft`. I set my own folders for the tests.
- The Launcher's switch. With its flag on and no Launcher installed, the window refused connections.
- Heavy filters on large photos: at 24 megapixels PhotoCraft refused two of them for lack of memory on a busy 16 GB PC. Cropping and background removal worked.
