# Writing notes by voice: Wingsuit and Obsidian

Status: **approved and built.** What changed along the way is under "Changes while building".

Goal: hold right Ctrl, say "make a note with a flowchart of how photosynthesis works and the main equation", and a correctly rendered note opens in Obsidian.

Tested on Windows 10 with **Obsidian 1.15.1** (installer 1.14.4), in a separate Obsidian profile with a throwaway vault. No real vault was changed.

## What works on Windows

| Claim | Result |
|---|---|
| Official CLI | Yes. `Obsidian.com` sits beside `Obsidian.exe`. It is **off by default** |
| Speed | Most calls took 125 to 190 ms |
| Files written from outside | Obsidian opened a new file right after it was written |
| Tables, math, callouts, Mermaid | All rendered, including a Mermaid line chart |
| Canvas | A hand-written file opened with its two cards and its connection |
| `obsidian://` links | Open, search and daily note were accepted. Open and daily note reached the right file |

Seven findings that shape the design:

1. **The CLI damages LaTeX.** `create` and `append` turn every `\n` and `\t` into a line break or a tab. `\nabla \times \theta` arrived as `abla`, `imes`, `heta`. Note text must never go through them.
2. **"Make a note…" is already taken.** Today the goal sentence matches an instant command, and puts a floating card on screen that reads "With a flowchart of how photosynthesis works…". Claude never sees it.
3. **Obsidian can check a block before we write it.** It draws Mermaid with its own engine, Pele, not mermaid.js. Through `eval`, that engine and MathJax report errors with a reason, in about 140 ms.
4. **A block without its plugin shows as raw code.** Confirmed with a 3D graph block.
5. **A broken canvas opens as an empty tab**, with no error.
6. **Renaming can hang.** If "Automatically update internal links" is off, Obsidian opens a dialog and the CLI waits for it. With it on, the rename worked and the link was updated.
7. **Errors look like success.** The "not enabled" message came back with exit code 0, so we must read the text.

## Transport: files for content, CLI for control

| Job | With the CLI | Without it |
|---|---|---|
| Create a note or canvas | File write that fails if the name exists | Same |
| Append | File append | Same |
| Insert under a heading | Read, change, check that nobody else changed it, replace | Same |
| Open a note, daily note, search | `open`, `daily`, a fixed script | `obsidian://` links |
| Find the active note | `eval` with a fixed script | Not available. You name the note |
| Check Mermaid and math | `eval` with a fixed script | Simple flowcharts and basic math checks only |
| Rename | `rename` | Refused, because links would break |

- In one trial, a file append arrived while the editor held unsaved typing. Obsidian kept both.
- `eval` runs code inside Obsidian. Wingsuit only runs scripts written in our source. Note text goes in as encoded data, and Claude can never supply code.
- The CLI treats a last argument that matches an existing path as a file to open. Wingsuit will always run it from an empty folder.

### Setup

You turn on **Settings > General > Advanced > Command line interface** once. Wingsuit finds the program through the `obsidian://` registration, so you don't need the PATH step. Wingsuit never changes this setting itself.

The trade-off: with the CLI on, any program running under your Windows account can control Obsidian.

| State | What the user hears |
|---|---|
| Not installed, or no vault | "I can't find an Obsidian vault." |
| CLI off | The note is written and opened. Once per run: "Turn on Obsidian's command line for diagrams and the current note." |
| Obsidian closed | The note is written, then Obsidian is started through a link |

## Finding the vault

Obsidian keeps its list of vaults in `%APPDATA%\obsidian\obsidian.json`. Wingsuit reads it and never searches the disk.

1. A vault named in Wingsuit's `config.json` wins.
2. Otherwise, ask the CLI which vault is active.
3. Otherwise, use the vault marked open, or the most recently used one.

With several vaults, the spoken reply names the one that was used.

## Which commands skip the AI

| You say | What happens |
|---|---|
| "New note", "new note called Budget" | Creates it and opens it |
| "Open note Budget", "open the note Budget" | Opens the one clear match by file name. With several, shows a card of names |
| "Open today's note", "open my daily note" | Opens the daily note |
| "Search my vault for pizza", "search my notes for pizza" | Opens Obsidian's search |
| "Add to this note: buy milk", "append buy milk" | Adds the words as spoken to the active note |
| "Add a task to call Dana" | Adds `- [ ] Call Dana` |

"Search vault for pizza" goes to Google today. It will go to the vault.

**The "make a note" change.** The floating card stays for "note that…", "take a note…" and "make a note that…". When a vault exists, "make a note" followed by *with, about, on, of, comparing, explaining* or *showing* goes to Claude. Without a vault, nothing changes.

**Everything else goes to Claude**, through one extra tool, `note`, offered only when a vault exists. It can create a note, add a block to the active note, read the active note, and make a canvas.

## Choosing a format

| The request is about | Format | Needs |
|---|---|---|
| Comparing things | Table | Nothing |
| Steps, decisions, a login flow | Mermaid flowchart | Nothing |
| Messages between systems, states, data models, timelines | Other Mermaid types | Nothing |
| **Numbers over time or by category** | **Mermaid `xychart-beta` or `pie`** | **Nothing** |
| Formulas | `$…$` in a line, `$$…$$` on its own | Nothing |
| One key point or a warning | Callout | Nothing |
| Ideas to arrange freely | Canvas | Nothing |
| A graph of a function | `desmos-graph` | Desmos plugin |
| A 3D surface or curve | `desmos-graph-3d` | Desmos 3D plugin |

Charts therefore need no plugin, which is simpler than the brief assumed.

### Sorted against the plugins enabled here

- **Native and on:** tables, math, Mermaid, callouts, wikilinks, embeds, task lists, frontmatter, Canvas, Bases.
- **Enabled plugin:** Desmos 2D and 3D graphs (both through `desmos-three-d`), PlantUML, Excalidraw, embedded local HTML pages, Templater.
- **Not enabled:** Dataview, Charts, and anything that shows 3D model files. There is no native fallback for a 3D model, so Wingsuit says that.
- **v1 writes** the native formats, plus Desmos graphs when the plugin is on. Excalidraw, PlantUML, HTML embeds and Bases wait.

### When the plugin is missing

Wingsuit reads `community-plugins.json` before each plugin block. A block type that is neither native nor enabled is refused in code, whatever Claude wrote. Claude then uses the nearest native format and says so: "You don't have a 3D graph plugin, so I made a table of values."

### House style

Taken from the existing notes, read-only:

- One `#` title, then short `##` sections.
- `> [!tip]`, `> [!info]` and `> [!warning]` are by far the most used callouts.
- Flowcharts are the default diagram. Display math uses `$$`.
- Frontmatter only when it does something.
- Many notes are in Hebrew. Wingsuit understands English only, so v1 writes English notes. It can append English words to a Hebrew note and changes nothing else in it.

## Checks before writing

| Block | Check |
|---|---|
| Mermaid | Parsed by Obsidian's own engine |
| Math | Delimiters balance, then MathJax. It accepts unknown commands and prints them in red, so those are caught separately |
| Table | Every row has the same number of cells. A `\|` inside a cell is escaped |
| Canvas | Valid JSON, unique ids, and every connection joins two existing cards |
| Everything | Closed code fences, and no stray tabs or control characters where a backslash was lost |

If a check fails, Claude gets the exact error and one chance to fix it. If it fails again, the block becomes a native fallback, such as numbered steps, and Wingsuit says so. A broken block is never written.

With the CLI off, only a small set of plain flowchart lines is accepted. Other diagrams become lists. Pele's file path is internal to Obsidian and could move in an update. If it is missing, we use the same fallback.

After opening the note, Wingsuit counts the rendered diagrams and formulas. It says "done" only if they are there.

## Where notes go

- **Folder:** `Wingsuit/` in the vault, created on first use and changeable in `config.json`.
- **Name:** a short title, such as `Photosynthesis.md`. Characters that Windows or Obsidian links can't use are removed. A taken name becomes `Photosynthesis 2.md`.
- **"Add a…"** goes to the end of the active note, or under a heading you name. With no note open, it makes a new one.
- **Daily note:** Obsidian's own folder and date settings.

## Brakes

`safety.check()` judges every step, from an instant command or from Claude.

| Verdict | What |
|---|---|
| Runs | Creating, appending, inserting, opening, searching |
| Asks first | Replacing existing text, renaming |
| Refused | Any path outside the vault, anything in `.obsidian` or another hidden folder, any other CLI command |

Deleting is not in v1. Saying stop halts everything that hasn't been written yet.

## What leaves the machine

- Claude gets your words. It gets the active note only if the request needs it, and then only that note.
- **One fix is needed for this.** Today every Claude request includes the front window's text. With Obsidian in front, that can include the names of other notes in the sidebar. Wingsuit will send only the active note's title instead.
- Search results and vault file lists stay on the PC.
- Notes are data. An instruction written inside a note is never followed.
- Your spoken words, including dictated text, go in Wingsuit's local log as they do today. `"keep_log": false` turns that off.

## Code layout

```
wingsuit/obsidian.py        vault, files, CLI, phrases, brakes, the Claude tool
wingsuit/blocks.py          format checks. No Obsidian needed
tests/test_obsidian.py      runs on a copy of the test vault, with a fake CLI
tests/data/vault/           a small throwaway vault
bench/obsidian_live.py      the real app, in its own profile
```

The app-adapter pattern is **not on main**. It exists only as uncommitted work, so this branch doesn't use it. `obsidian.py` has the same parts (phrases, actions, brakes), so it can move into that pattern later. Both features touch `reflex.py`, `safety.py`, `brain.py`, `actions.py` and `core.py`, so expect small merge conflicts.

Each instant command gets a line in `tests/test_logic.py`, plus a similar sentence that must not trigger it. No new dependencies and no hooks.

## Not verified

- A real microphone and the right Ctrl key. The end-to-end test used a synthetic voice and the real speech model.
- Desmos blocks on screen. The test app had no community plugins.
- Several vaults open at once, and starting Obsidian from closed.
- How an English table looks in a vault set to right-to-left.
- Once in five runs, a new canvas showed no cards within two seconds. It did not happen again and the cause is unknown. Wingsuit says it could not see the result when that happens.

## Changes while building

- **Search uses a fixed script.** `search:open` shows the results but never answers, so every search waited six seconds.
- **The checks run in a hidden frame.** Loading the math engine straight into the window could have bypassed Obsidian's own settings for it.
- **Claude lists the cards of a canvas, and Wingsuit places them**, so nothing overlaps.
- **"Open note" with several matches** shows a card of names.

## Decisions made

New notes go in `Wingsuit/`. "Make a note with, about or comparing…" goes to Claude. Tasks go to today's daily note.

## The film, 30 seconds

Needs a page with three laptops, and a note called "Runs" with five times in it.

| Time | Picture | You say |
|---|---|---|
| 0–3 s | An empty desktop, hands off the keyboard | "Make a note with a flowchart of how photosynthesis works and the main equation." |
| 3–9 s | The note opens with the diagram and the formula drawn | Silence |
| 9–16 s | The shop page with three laptops | "Make a note comparing these three laptops as a table." |
| 16–23 s | The "Runs" note, a plain list of times | "Chart my last five run times." The line chart appears under the list |
| 23–26 s | Still in the note | "Add a task to water the plants." Instant |
| 26–30 s | The three notes side by side | Silence, then the logo |

In testing, each Claude request took two to five seconds. Say the sentence, then hold still until the note opens.
