# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's Home as the user made it: what is beside Mint, and which round buttons are under it.

Mint itself (or the player, while music plays) stays at the top left. Beside it is the week, the battery, nothing, or widgets of
the user's: then Home is a board (boards.py) whose first two by two cells are Mint's.

    [Mint          ][calendar   ]
    [● ● ● ● ●     ][timer][sound]
    [system       ][ ... ]                it grows by what is on it, up to four rows

Three settings: "notch_home_side", "notch_home_buttons" and "notch_home" (cols, items). now() is all of it as one board, with
"side" and "buttons" beside its items; everything takes a board and returns a new one, only save() writes. No AppKit here.
"""

from __future__ import annotations

import copy

from mint.core import prefs
from mint.widgets import boards

ID, NAME = "home", "Home"
PREF, SIDE, ROUND = "notch_home", "notch_home_side", "notch_home_buttons"
COLS, MOST_ROWS = (3, 4), 4
MINT = frozenset((c, r) for c in range(2) for r in range(2))          # the cells that are Mint's
SIDES = (("calendar", "Your week"), ("battery", "Battery"), ("widgets", "Widgets you pick"), ("none", "Nothing"))
# (key, the button's symbol in notch.py, what it is). Stop isn't one of them: it shows whenever there is something to stop.
BUTTONS = (("mic", "mic.fill", "Microphone"), ("voice", "speaker.wave.2.fill", "Spoken replies"),
           ("chat", "bubble.left.and.bubble.right.fill", "Chat"), ("sleep", "moon.zzz.fill", "Sleep"),
           ("share", "eye.slash", "Screen sharing"), ("hide", "arrow.up.to.line", "Hide Mint"),
           ("settings", "slider.horizontal.3", "Settings"))
USUAL = ({"id": "w1", "w": "calendar", "size": "2x1", "set": {}}, {"id": "w2", "w": "timer", "size": "1x1", "set": {}},
         {"id": "w3", "w": "battery", "size": "1x1", "set": {}})
VOICE = ("mic", "voice", "sleep")        # only for talking: gone while Voice is off, and back in their places with it
_KEYS = tuple(key for key, _, _ in BUTTONS)


def clean(home) -> dict:
    """Home as it should be, whatever was stored."""
    home = home if isinstance(home, dict) else {}
    given = home if isinstance(home.get("items"), list) else {**home, "items": list(USUAL)}
    board = boards.clean({**given, "id": ID, "name": NAME})
    cols = int(home["cols"]) if home.get("cols") in COLS else COLS[-1]
    items = board["items"]
    while rows(items, cols) > MOST_ROWS:
        items = items[:-1]
    side, chosen = home.get("side"), home.get("buttons")
    keys = [key for key in dict.fromkeys(k for k in chosen if isinstance(k, str)) if key in _KEYS] if isinstance(chosen, list) else list(_KEYS)
    return {**board, "cols": cols, "rows": max(2, min(MOST_ROWS, rows(items, cols))), "items": items,
            "side": side if isinstance(side, str) and side in dict(SIDES) else "calendar", "buttons": keys}


def rows(items: list[dict], cols: int) -> int:
    return boards.rows_used(items, cols, MINT)


def fits(board: dict) -> bool:
    return rows(board["items"], board["cols"]) <= MOST_ROWS


def now() -> dict:
    kept = prefs.get(PREF)
    return clean({**(kept if isinstance(kept, dict) else {}), "side": prefs.get(SIDE), "buttons": prefs.get(ROUND)})


def own_items() -> list[dict]:
    """The widgets the user put here (none: it is still the usual ones)."""
    kept = prefs.get(PREF)
    return now()["items"] if isinstance(kept, dict) and isinstance(kept.get("items"), list) else []


def seen(home: dict) -> list[str]:
    """The round buttons that show now."""
    return [key for key in home["buttons"] if prefs.voice() or key not in VOICE]


def moved(home: dict, key: str, to: int) -> dict:
    """Home with this round button at place `to` of those that show. One that doesn't show stays where it is."""
    show = seen(home)
    if key not in show:
        return home
    rest = [k for k in show if k != key]
    rest.insert(max(0, min(len(rest), to)), key)
    order = iter(rest)
    return {**home, "buttons": [next(order) if k in show else k for k in home["buttons"]]}


def save(home: dict) -> None:
    """Only what changed is written: whoever listens hears about that alone."""
    home, before = clean(home), now()
    if (home["cols"], home["items"]) != (before["cols"], before["items"]):
        usual = home["cols"] == COLS[-1] and home["items"] == clean({})["items"]            # (back to how it came: nothing of the user's)
        prefs.set(PREF, {} if usual else {"cols": home["cols"], "items": copy.deepcopy(home["items"])})
    if home["buttons"] != before["buttons"]:
        prefs.set(ROUND, None if tuple(home["buttons"]) == _KEYS else home["buttons"])
    if home["side"] != before["side"]:
        prefs.set(SIDE, home["side"])
