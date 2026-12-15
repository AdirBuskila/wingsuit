# Filming Wingsuit with PhotoCraft

Two scripts: one built to travel, and a plain 30-second demo. Both use only lines the app can do today.

## Before you film

1. Connect PhotoCraft once (see the README) and open your picture in it.
2. **Record the whole screen, not one window.** The flyer is its own window, so a window recording leaves it out.
3. On Windows 11, quit Wingsuit and start it with this, or the flyer hides from recorders. Windows 10 doesn't need it.

   ```powershell
   $env:WINGSUIT_SHOW_IN_CAPTURE = "1"; & "$env:USERPROFILE\.wingsuit\venv\Scripts\pythonw.exe" -m wingsuit.app
   ```

4. Wait for "Ready" on the flyer. Drag it to the top middle, over the picture.
5. Take your hand off the mouse. Moving it stops Wingsuit, which makes a good extra shot.
6. Turn off notifications. PhotoCraft shows a small "Saved…" note after an export. Crop it out or leave it.

**Make the flyer the star.** Start on it, not on the photo. Hold each shot until you have seen it listen (blue, wings moving with your voice), fly over the picture while it works (orange), and report back (green). Zoom in on it for the first two seconds.

## Script 1: "Say My Name" (about 35 seconds)

The hook: it carries the **Br** and **Ba** symbols from your notes into a poster, and nobody touches the mouse.

Use a wide picture with the character on the left or in the middle and an empty, dark top right corner. In Obsidian, use a **separate demo vault** with one empty note, in Live Preview, with a large font.

| Time | Picture | You say |
|---|---|---|
| 0–3 s | Close on the flyer over the poster photo. Caption: "I'm not touching the mouse" | Nothing. Put both hands in frame |
| 3–9 s | Obsidian. The symbols type themselves | "Write just the symbols Br and Ba in LaTeX, nothing else." |
| 9–13 s | Click below the line so the symbols render. The flyer works | "Take a screenshot of just the symbols." |
| 13–20 s | PhotoCraft comes forward. The symbols land in chalk white, without its background | "Switch to PhotoCraft and put that screenshot big in the top right corner, in white like chalk." |
| 20–25 s | The title drops in | "Add the title Say My Name at the bottom, big, in yellow." |
| 25–28 s | Instant. The flyer turns green | "Export it as a PNG." |
| 28–35 s | Plain photo, then the poster. End on the flyer and the link | Silence, then the sting |

- Use Br and Ba, the tiles from the show's logo, not the drug's formula. In a rehearsal Claude refused to write that formula, and then refused to screenshot it or place it.
- Close every other Obsidian window first. Wingsuit types into whichever window is in front.
- If the symbols land too small, say "undo that" and capture again, closer around them.
- A still from the show belongs to its studio. Fan edits are common, but this video also promotes your app, so a claim or takedown is possible. A friend in a black hat and glasses against a dark wall gives you the same joke and is yours to use.

## Script 2: plain demo (30 seconds)

Use your own photo: one object with a clear outline on a plain background. Avoid fur, hair and portraits, because PhotoCraft's background removal struggles with them.

| Time | Picture | You say |
|---|---|---|
| 0–3 s | Close on the flyer, then pull back to a photo of a cup | Nothing |
| 3–8 s | It snaps to a square and a new file appears. No AI, about a third of a second | "Crop this to a square and export it as PNG." |
| 8–10 s | It snaps back | "Undo that." |
| 10–20 s | The background drops out, a sunset fades in, the title lands beside the cup. The flyer hovers over it | "Turn this into a YouTube cover with the title Slow Mornings, in warm sunset colors." |
| 20–22 s | Everything reverts | "Undo all of that." |
| 22–28 s | The same cup as a tall story | "Make an Instagram story out of it, saying Slow Mornings, in dark blue. Export it." |
| 28–30 s | Photo and cover side by side, the flyer on top, the link | Silence |

## How these were tested

- Script 2's kinds of request all ran on the real PhotoCraft window. Covers took 3 to 5 seconds, including Claude.
- Script 1 ran from start to finish once on the real PhotoCraft, with a stand-in page instead of Obsidian: type, tight screenshot, chalk white in the top right corner, title, export. Claude took 2 to 3 seconds a line.
- That take used a longer first line, so the symbols came out small and the second one was cut off. **The shorter line above has not had a clean full take, and Obsidian itself has not been tried.** Rehearse it before filming.
