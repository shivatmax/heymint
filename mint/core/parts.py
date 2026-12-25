# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The parts of Mint that are there only for who wants them: Mint Windows and Mint Switches. Settings ▸ Mint apps offers them
under "Get more", like the apps that are downloaded (tools/mint_apps.py); their code is small and comes with Mint, so Install
is at once and works offline. Without one there is no tab, no menu, no shortcut and no page of it, and its code isn't loaded.
What people say works either way ("put Chrome on the left", "dark mode"): that is Mint, not one of these.

The four that everybody has - Dictation, Clipboard, Files and Meetings - can be switched off instead (`on`): their pages stay,
and nothing of them runs."""

from __future__ import annotations

import logging
import threading

from mint.core import prefs

log = logging.getLogger("mint.core.parts")

OPTIONAL = {"windows": "Mint Windows", "switches": "Mint Switches"}
PREF = "mint_parts"
SWITCHED = {"speech": "dictation_on", "clipboard": "clipboard_on", "files": "file_actions_on", "meetings": "meetings_on"}
NAMES = {"speech": "Mint Dictation", "clipboard": "Mint Clipboard", "files": "Mint Files", "meetings": "Mint Meetings"}


refused: set = set()                                 # Remove was asked for and macOS didn't let it be done
_lock = threading.Lock()                             # PREF: read, change, write
DRAG = "windows_drag"                                # in PREF: dragging was on when Mint Windows was removed


def _chosen() -> dict:
    chosen = prefs.get(PREF)
    return chosen if isinstance(chosen, dict) else {}


def has(key: str) -> bool:
    """Is this page's app there? (One that isn't optional always is.)"""
    if key not in OPTIONAL:
        return True
    return _chosen().get(key) is True


def on(key: str) -> bool:
    """Does it run? Off: no shortcut, no menu row, nothing watched or noted down."""
    pref = SWITCHED.get(key)
    return prefs.is_on(pref) if pref else has(key)


def off_words(key: str) -> str:
    """What Mint answers when something of one that is off is asked for."""
    return f"{NAMES[key]} is off. Turn it on in Settings ▸ Mint apps ▸ {NAMES[key]}."


def _set(key: str, on: bool) -> None:
    with _lock:
        prefs.set(PREF, {**_chosen(), key: on})


def add(key: str) -> None:
    """Install: it is ready to use at once. (Not on the main thread: Mint Windows may run a command of macOS.)"""
    if key not in OPTIONAL or has(key):
        return
    if key == "windows":
        from mint.tools import windows
        found = windows.take_over()                  # someone's choices in Rectangle
        if not prefs.is_set("window_keys_on"):       # (else as it was left)
            prefs.set("window_keys_on", True)
        prefs.set("notch_windows", True)
        drag = found.get("window_drag") if found else _chosen().get(DRAG)
        _set(key, True)
        if drag:
            try:
                windows.set_drag(True)
            except Exception:                        # its switch says that it is off
                log.warning("dragging to an edge: macOS didn't let it be changed", exc_info=True)
        return
    prefs.set("notch_switches", True)
    _set(key, True)


def remove(key: str) -> bool:
    """Gone from Mint; what was chosen is remembered for another time. -> False: macOS didn't let its own dragging to an edge
    be put back, so all stays as it is (try again)."""
    if key not in OPTIONAL or not has(key):
        return True
    if key == "windows":
        drag = bool(prefs.get("window_drag"))
        if drag:
            from mint.tools import windows
            try:
                windows.set_drag(False)
            except Exception:
                log.warning("macOS's own dragging to an edge can't be put back now", exc_info=True)
                refused.add(key)
                return False
        _set(DRAG, drag)
    if prefs.get("notch_open_to") == key:
        prefs.set("notch_open_to", "auto")
    _set(key, False)
    refused.discard(key)
    return True
