# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps: the parts of Mint that are small apps of their own (windows, switches, files, dictation, the
clipboard, meetings), each a tile with a little scene that moves under the pointer. A click opens the app's own page.

A new one needs a line in APPS, its page in settings.PAGES, and a scene here (one without gets its symbol)."""

from __future__ import annotations

import AppKit
import objc
import Quartz

from mint.core import hotkeys, prefs
from mint.ui import settings as _sw

# (page key, what it does, in the order of the page)
APPS = (("windows", "Halves, corners, all windows at once"), ("switches", "Dark mode, keep awake, the Dock"),
        ("files", "Right-click a file for quick actions"), ("speech", "Talk, and it types where you are"),
        ("clipboard", "What you copied, for 7 days"), ("meetings", "Notes from your calls"))
TILE_H, SCENE_H, GAP = 146.0, 88.0, 14.0             # (three rows fit the window)
STAGE = (120.0, 72.0)                    # the scene's own points, in the middle of its band
MOVE = 0.42                              # s
WATCHED = ("window_keys_on", "window_keys", "notch_switches", "notch_mode", "file_actions_on", "shortcuts", "meeting_auto_record")


def status(key: str) -> tuple:
    """(what the tile's corner says, is it on) - from the settings alone, so that the page is there at once."""
    keys = prefs.get("shortcuts") or {}
    if key == "windows":
        from mint.tools import windows
        if prefs.get("window_keys_on") and windows.rectangle_runs():
            return "Waits for Rectangle", False
        return ("⌃⌥ and arrows", True) if prefs.get("window_keys_on") and not prefs.get("window_keys") else \
            ("Shortcuts on", True) if prefs.get("window_keys_on") else ("Shortcuts off", False)
    if key == "switches":
        return ("Off", False) if not prefs.get("notch_switches") else \
            ("In the notch", True) if prefs.get("notch_mode") else ("Notch is off", False)
    if key == "files":
        return (hotkeys.display(keys.get("files") or "") or "On", True) if prefs.get("file_actions_on") is not False \
            else ("Off", False)
    if key == "speech":
        words = hotkeys.display(keys.get("dictate") or "")
        other = hotkeys.display(keys.get("dictate_toggle") or "")
        return (f"Hold {words}", True) if words else (other, True) if other else ("No shortcut", False)
    if key == "clipboard":
        words = hotkeys.display(keys.get("clipboard") or "")
        return (words, True) if words else ("No shortcut", False)
    if key == "meetings":
        return ("Records by itself", True) if prefs.get("meeting_auto_record") else ("Asks first", True)
    return "", True


# --- the scenes ---------------------------------------------------------------------------------------------------------

class Scene:
    """A few rounded shapes that have two places each: at rest, and under the pointer."""

    def __init__(self, stage) -> None:
        self.stage = stage
        self.moves: list = []                    # (layer, at rest, under the pointer): each (frame, colour, radius)

    def add(self, frame, fill=(1, 1, 1, 0.9), radius: float = 3.0, to=None, to_fill=None, border=None, parent=None):
        layer = Quartz.CALayer.layer()
        if border:
            layer.setBorderColor_(Quartz.CGColorCreateSRGB(*border))
            layer.setBorderWidth_(1.5)
        (parent or self.stage).addSublayer_(layer)
        rest = (frame, fill, radius)
        self._place(layer, rest)
        if to is not None or to_fill is not None:
            self.moves.append((layer, rest, (to or frame, to_fill or fill, radius)))
        return layer

    @staticmethod
    def _place(layer, state) -> None:
        (x, y, w, h), fill, radius = state
        layer.setFrame_(Quartz.CGRectMake(x, y, w, h))
        layer.setCornerRadius_(min(radius, w / 2, h / 2))
        layer.setBackgroundColor_(Quartz.CGColorCreateSRGB(*fill))

    def play(self, on: bool) -> None:
        from mint.ui import kinetics
        if kinetics.reduce_motion():
            return
        Quartz.CATransaction.begin()
        Quartz.CATransaction.setAnimationDuration_(MOVE)
        Quartz.CATransaction.setAnimationTimingFunction_(
            Quartz.CAMediaTimingFunction.functionWithControlPoints____(0.3, 1.25, 0.5, 1.0))
        for layer, rest, hover in self.moves:
            self._place(layer, hover if on else rest)
        Quartz.CATransaction.commit()


WHITE, SOFT, FAINT = (1, 1, 1, 0.95), (1, 1, 1, 0.62), (1, 1, 1, 0.3)


def _ink(rgb, alpha: float = 0.55) -> tuple:
    return (*(c * 0.62 for c in rgb), alpha)


def _windows(scene: Scene, rgb) -> None:
    """Three windows lying about; then side by side."""
    scene.add((8, 2, 104, 68), (1, 1, 1, 0.16), 7, border=(1, 1, 1, 0.55))
    for rest, there, fill in (((20, 26, 48, 34), (62, 38, 45, 27), FAINT), ((52, 9, 46, 32), (62, 7, 45, 27), SOFT),
                              ((34, 18, 50, 36), (13, 7, 45, 58), WHITE)):
        window = scene.add(rest, fill, 4, to=there)
        for n in range(3):
            scene.add((4 + 5 * n, 4, 3, 3), _ink(rgb), 1.5, parent=window)


def _switches(scene: Scene, rgb) -> None:
    """Three switches; two of them flip."""
    for n, (on, after) in enumerate(((True, False), (False, True), (True, True))):
        track = scene.add((39, 2 + 25 * n, 42, 20), WHITE if on else FAINT, 10, to_fill=WHITE if after else FAINT)
        left, right = (3, 3, 14, 14), (25, 3, 14, 14)
        tint = (*rgb, 1.0)
        scene.add(right if on else left, tint if on else WHITE, 7, to=right if after else left,
                  to_fill=tint if after else WHITE, parent=track)


def _files(scene: Scene, rgb) -> None:
    """A page with the wheel around it, which opens."""
    import math
    for n in range(8):
        angle = math.pi * 2 * n / 8 - math.pi / 2
        fill = WHITE if n in (0, 3) else SOFT if n % 2 else FAINT
        spots = [(60 + r * math.cos(angle) - d / 2, 36 + r * math.sin(angle) - d / 2, d, d) for r, d in ((26, 8), (31, 10))]
        scene.add(spots[0], fill, 5, to=spots[1])
    page = scene.add((49, 21, 22, 30), WHITE, 3)
    for n, w in enumerate((14, 14, 9)):
        scene.add((4, 7 + 6 * n, w, 2.5), _ink(rgb), 1.2, parent=page)


def _speech(scene: Scene, rgb) -> None:
    """Sound, and the words it becomes."""
    for n, (low, high) in enumerate(zip((8, 16, 26, 14, 34, 20, 30, 14, 22, 12, 8), (14, 30, 12, 36, 18, 38, 14, 30, 12, 24, 14))):
        x = 24 + 6.8 * n
        scene.add((x, 24 - low / 2, 4, low), WHITE if 2 < n < 8 else SOFT, 2, to=(x, 24 - high / 2, 4, high))
    scene.add((24, 56, 26, 5), SOFT, 2.5, to=(24, 56, 62, 5))
    scene.add((54, 52, 2, 13), WHITE, 1, to=(90, 52, 2, 13))


def _clipboard(scene: Scene, rgb) -> None:
    """A stack of copies that fans out."""
    for rest, there, fill in (((48, 6, 40, 50), (74, 11, 38, 50), FAINT), ((41, 9, 40, 50), (41, 11, 38, 50), SOFT),
                              ((34, 12, 40, 50), (8, 11, 38, 50), WHITE)):
        card = scene.add(rest, fill, 5, to=there)
        for n, w in enumerate((26, 26, 16)):
            scene.add((7, 10 + 8 * n, w, 3), _ink(rgb, 0.5), 1.5, parent=card)


def _meetings(scene: Scene, rgb) -> None:
    """Two people talk, and it is written down."""
    for y, x, bubble, there, fill in ((6, 10, (32, 5, 44, 22), (32, 5, 66, 22), WHITE),
                                      (42, 92, (52, 41, 34, 22), (22, 41, 64, 22), SOFT)):
        scene.add((x, y + 1, 18, 18), fill, 9)
        words = scene.add(bubble, fill, 7, to=there)
        scene.add((7, 7, bubble[2] - 16, 3), _ink(rgb, 0.5), 1.5, to=(7, 7, there[2] - 16, 3), parent=words)
        scene.add((7, 13, bubble[2] - 24, 3), _ink(rgb, 0.5), 1.5, to=(7, 13, there[2] - 28, 3), parent=words)
    scene.add((104, 4, 8, 8), (1.0, 0.27, 0.23, 1), 6, to=(102, 2, 12, 12))


SCENES = {"windows": _windows, "switches": _switches, "files": _files, "speech": _speech, "clipboard": _clipboard,
          "meetings": _meetings}


# --- the tiles -----------------------------------------------------------------------------------------------------------

class MintAppTile(_sw._SettingsTile):
    """One app: its scene on a band of its colour, its name, what it does, and its shortcut or state."""

    def mouseEntered_(self, event):
        objc.super(MintAppTile, self).mouseEntered_(event)
        if getattr(self, "scene", None) is not None:
            self.scene.play(True)

    def mouseExited_(self, event):
        objc.super(MintAppTile, self).mouseExited_(event)
        if getattr(self, "scene", None) is not None:
            self.scene.play(False)


def _band(tile, key: str, symbol: str, rgb: tuple, w: float):
    """The tile's upper part. -> its Scene (None: the symbol alone)."""
    band = _sw._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, SCENE_H))
    band.setWantsLayer_(True)
    colours = Quartz.CAGradientLayer.layer()
    colours.setFrame_(Quartz.CGRectMake(0, 0, w, SCENE_H))
    light = tuple(c + (1 - c) * 0.22 for c in rgb)
    colours.setColors_([Quartz.CGColorCreateSRGB(*light, 1), Quartz.CGColorCreateSRGB(*(c * 0.86 for c in rgb), 1)])
    colours.setStartPoint_((0.0, 0.0))
    colours.setEndPoint_((1.0, 1.0))
    band.layer().addSublayer_(colours)
    tile.addSubview_(band)
    draw = SCENES.get(key)
    if draw is None:
        picture = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(w / 2 - 22, SCENE_H / 2 - 22, 44, 44))
        picture.setImage_(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, None))
        picture.setContentTintColor_(AppKit.NSColor.whiteColor())
        band.addSubview_(picture)
        return None
    stage = Quartz.CALayer.layer()
    stage.setFrame_(Quartz.CGRectMake((w - STAGE[0]) / 2, (SCENE_H - STAGE[1]) / 2, *STAGE))
    band.layer().addSublayer_(stage)
    scene = Scene(stage)
    draw(scene, rgb)
    return scene


def page(owner, page) -> None:
    """Settings ▸ Mint apps."""
    titles = {key: (title, symbol) for key, title, symbol in _sw.PAGES}
    owner._label(page.doc, "Small apps that come with Mint. Open one to see what it does and set it up.", 4, page.y,
                 page.width - 8, h=18, size=12, alpha=0.65)
    page.gap(32)
    w = (page.width - GAP) / 2
    for n, (key, words) in enumerate(APPS):
        title, symbol = titles[key]
        rgb = _sw.PAGE_TINTS[key]
        tile = MintAppTile.alloc().initWithFrame_(AppKit.NSMakeRect((n % 2) * (w + GAP), page.y + (n // 2) * (TILE_H + GAP),
                                                                    w, TILE_H))
        tile.setWantsLayer_(True)
        _sw._tint(tile, rgb, 0.08, 0.28)
        tile.layer().setCornerRadius_(14)
        tile.layer().setMasksToBounds_(True)
        tile.scene = _band(tile, key, symbol, rgb, w)
        state, on = status(key)
        chip_w = 0.0
        if state:
            chip_w = min(_sw._text_width(state, 11, bold=True) + 20, w * 0.48)
            owner._chip(tile, state, w - 12, SCENE_H + 20, rgb if on else "off", max_w=chip_w)
        name = owner._label(tile, title, 14, SCENE_H + 11, w - 14 - 12 - chip_w - 6, h=19, size=14, bold=True)
        name.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        small = owner._label(tile, words, 14, SCENE_H + 32, w - 26, h=16, size=12, alpha=0.62)
        small.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        tile.on_click = lambda _tile, k=key: owner.select(k)
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        tile.setAccessibilityLabel_(f"{title}, {words}, {state}")
        page.doc.addSubview_(tile)
    rows = (len(APPS) + 1) // 2
    page.gap(rows * (TILE_H + GAP))
    for key in WATCHED:                      # a change elsewhere (by voice, in the menu) shows here
        owner._drawn[key] = prefs.get(key)
