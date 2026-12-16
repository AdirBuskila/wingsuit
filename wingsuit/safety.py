"""Brakes. Every step, from a reflex or from Claude, goes through check() first.

This is code, not a prompt, so text on a web page cannot talk its way past it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import obsidian
from . import crafts
from .screen import Element, Snapshot

ALLOW, CONFIRM, BLOCK = "allow", "confirm", "block"


@dataclass(frozen=True)
class Verdict:
    kind: str
    reason: str = ""


OK = Verdict(ALLOW)

_RISKY = re.compile(
    r"\b(send|submit|post|publish|tweet|reply|forward|share|delete|remove|erase|discard|don['’]?t save|"
    r"empty recycle bin|buy|pay|purchase|place (your )?order|order now|checkout|check out|subscribe|"
    r"unsubscribe|donate|transfer|withdraw|deposit|trade|swap|confirm|accept|agree|allow|authorize|grant|"
    r"approve|install|uninstall|reset|format|factory|sign out|log ?out|shut ?down|restart|"
    r"deactivate|block|leave|merge|deploy|call)\b", re.I)
_SECRET = re.compile(
    r"\b(password|passcode|passphrase|pin( code)?|cvv|cvc|security code|card number|credit card|"
    r"account number|routing number|iban|social security|ssn|passport|api key|secret key|access token|"
    r"recovery phrase|seed phrase|private key|one.?time code|verification code)\b", re.I)
_HARMLESS_FIELD = re.compile(
    r"\b(search|address|find|filter|url|location|run|open|file name|go to|look up|query)\b", re.I)

_GAME_KEYS = {"up", "down", "left", "right", "space", "pageup", "pagedown", *"abcdefghijklmnopqrstuvwxyz0123456789"}

TERMINALS = {"windowsterminal", "powershell", "pwsh", "cmd", "conhost", "mintty", "wezterm-gui", "alacritty"}
WRITERS = {"notepad", "winword", "excel", "powerpnt", "obsidian", "onenote", "wordpad", "notepad++"}
WALLETS = {"ledger live", "ledger wallet", "exodus", "electrum", "metamask"}
_SAVE, _SAVE_MSG = re.compile(r"\W*save\b(?! as| a copy| for web)", re.I), "Save over the original file"
_WALLET_MSG = "I don't operate wallet apps. Please do that one yourself."


def _field(el: Element | None) -> str:
    return f"{el.name} {el.autoid}" if el else ""


def check(step: dict, snap: Snapshot, target: Element | None) -> Verdict:
    """Judge one step against what is on screen. `target` is what a click would land on."""
    do, exe = step.get("do"), snap.exe
    if do == "craft":
        params = step.get("params")
        app = crafts.APPS.get(step.get("app"))
        if not app:
            return Verdict(BLOCK, "I don't know that app")
        return Verdict(*app.judge(str(step.get("command") or ""), params if isinstance(params, dict) else {}))
    if do == "note":
        return Verdict(*obsidian.judge(step))
    if exe in WALLETS and do in ("click", "double_click", "right_click", "drag", "type", "key"):
        return Verdict(BLOCK, _WALLET_MSG)
    if do == "right_click":
        return OK
    if do == "drag":
        if target is None:
            return Verdict(CONFIRM, "Drag something I can't identify")
        return Verdict(CONFIRM, f"Drag “{target.name}”") if exe == "explorer" else OK
    if do in ("click", "double_click"):
        if target is None:
            return Verdict(CONFIRM, f"Click at {step.get('x')}, {step.get('y')}, where I can't read the control")
        if target.kind in ("edit", "document", "text", "combo"):
            return OK
        if exe in crafts.APPS and _SAVE.match(target.name):
            return Verdict(CONFIRM, _SAVE_MSG)
        # Long names are usually content (an email subject, a video title), not a command.
        if len(target.name) <= 60 and _RISKY.search(target.name):
            return Verdict(CONFIRM, f"Click “{target.name}”")
        return OK
    if do == "type":
        field = target or snap.focused
        if field and (field.password or _SECRET.search(_field(field))):
            return Verdict(BLOCK, "That's a field for a secret. Please type it yourself.")
        text = str(step.get("text", ""))
        if step.get("paste") and snap.exe not in TERMINALS:
            return OK  # pasted line breaks are text, not presses of Enter
        if soft_breaks(snap, field):
            return OK
        return _enter(snap, field, text) if "\n" in text else OK
    if do == "key":
        keys = str(step.get("keys", "")).lower().replace(" ", "").split("+")
        last, focused = keys[-1], snap.focused
        if last in ("enter", "return"):
            if "shift" in keys and "ctrl" not in keys and soft_breaks(snap, focused):
                return OK
            return _enter(snap, focused, "")
        if last in ("delete", "del") and (exe == "explorer" or "shift" in keys):
            return Verdict(CONFIRM, "Delete the selected item")
        if last == "space" and focused and focused.kind == "button" and _RISKY.search(focused.name):
            return Verdict(CONFIRM, f"Press “{focused.name}”")
        if exe in crafts.APPS and last == "s" and "ctrl" in keys and "shift" not in keys:
            return Verdict(CONFIRM, _SAVE_MSG)
        if last == "r" and ("win" in keys or "windows" in keys):
            return Verdict(CONFIRM, "Open the Run box")
        return OK
    if do == "repeat":
        bad = [k for k in step.get("sequence") or [] if str(k).lower() not in _GAME_KEYS]
        return Verdict(BLOCK, f"only arrow, letter, digit and space keys can repeat, not {bad[0]}") if bad else OK
    if do == "powershell":
        return Verdict(CONFIRM, f"Run this command:\n{step.get('text', '')}")
    return OK


def soft_breaks(snap: Snapshot, field: Element | None) -> bool:
    """Where Shift+Enter starts a new line, so a message of several lines can't send itself."""
    return bool(field and field.multiline) and snap.exe not in TERMINALS


def _enter(snap: Snapshot, field: Element | None, text: str) -> Verdict:
    """Enter is harmless in a search box and irreversible in a chat box."""
    if snap.exe in TERMINALS:
        return Verdict(CONFIRM, f"Run this in {snap.title}: {text.strip() or 'the current line'}")
    if snap.exe in WRITERS:
        return OK
    if field is None:
        return Verdict(CONFIRM, f"Press Enter in {snap.title or snap.exe}")
    if field.kind in ("edit", "combo", "document"):
        if _HARMLESS_FIELD.search(_field(field)):
            return OK
        return Verdict(CONFIRM, f"Press Enter in “{field.name or snap.title}”, which may send it")
    if len(field.name) <= 60 and _RISKY.search(field.name):
        return Verdict(CONFIRM, f"Press “{field.name}”")
    return OK
