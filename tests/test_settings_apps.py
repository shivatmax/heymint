# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Settings ▸ Mint apps (Dec 2026): the small apps inside Mint as tiles, each with a page of its own, out of the sidebar."""
import pytest

from mint.core import prefs
from mint.tools import windows
from mint.ui import settings, settings_apps
from test_settings_redesign import _built, _fake_facts, _window, agy, fresh_prefs  # noqa: F401


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _tiles_of(page) -> dict:
    return {str(t.accessibilityLabel()).split(",")[0]: t for t in _all(page.doc, settings_apps.MintAppTile)}


def test_the_lists_agree():
    keys = [key for key, _ in settings_apps.APPS]
    pages = dict((k, t) for k, t, _ in settings.PAGES)
    assert set(keys) == settings.MINT_APPS == set(settings_apps.SCENES) and set(keys) <= set(pages)
    assert all(pages[key].startswith("Mint ") and key in settings.PAGE_TINTS for key in keys)
    assert len({settings.PAGE_TINTS[key] for key in keys}) == len(keys)          # each has a colour of its own


def test_a_tile_opens_its_app_and_all_of_them_fit_the_window(fresh_prefs, monkeypatch, agy):  # noqa: F811
    prefs.set("mint_parts", {"windows": True, "switches": True})
    win = _window()
    page = _built(win, "mint_apps")
    tiles = _tiles_of(page)
    assert list(tiles) == [f"Mint {n}" for n in ("Windows", "Switches", "Files", "Dictation", "Clipboard", "Meetings")]
    opened = []
    monkeypatch.setattr(win, "select", lambda key, anchor="": opened.append(key))
    for tile in tiles.values():
        frame = tile.frame()
        assert frame.origin.x >= 0 and frame.origin.x + frame.size.width <= page.width + 0.5
        assert frame.origin.y + frame.size.height <= settings.H - 70 - 8         # no scrolling
        tile.on_click(tile)
    assert opened == [key for key, _ in settings_apps.APPS]


def test_the_sidebar_is_shorter_and_an_app_has_a_way_back(fresh_prefs, monkeypatch, agy):  # noqa: F811
    _fake_facts(monkeypatch)
    monkeypatch.setattr(settings.SettingsWindow, "_front", lambda self: None)
    monkeypatch.setattr(settings.SettingsWindow, "_perm_watch", lambda self, gen: None)
    win = settings.SettingsWindow({"audio_status": lambda: "ok"})
    win.show("clipboard")
    try:
        side = [v for v in win._sidebar_items.subviews() if isinstance(v, settings._SettingsSideItem)]
        assert [v.key for v in side if v.key in settings.MINT_APPS] == [] and len(side) == 13
        assert [v.key for v in side if v._chosen()] == ["mint_apps"]              # its page is part of that entry
        import AppKit
        back = next(b for b in _all(win.window.contentView(), AppKit.NSButton) if b.toolTip() == "Back to Mint apps")
        back.target().performSelector_withObject_(back.action(), back)
        assert win.page_key == "mint_apps"
        assert not [b for b in _all(win.window.contentView(), AppKit.NSButton) if b.toolTip() == "Back to Mint apps"]
    finally:
        win.window.close()


@pytest.mark.parametrize("changed,key,said", [
    ({"window_keys_on": False}, "windows", ("Shortcuts off", False)),
    ({"window_keys_on": True}, "windows", ("⌃⌥ and arrows", True)),
    ({"window_keys_on": True, "window_keys": {"left_half": "ctrl+cmd+a"}}, "windows", ("Shortcuts on", True)),
    ({"notch_switches": True, "notch_mode": True}, "switches", ("In the notch", True)),
    ({"notch_switches": True, "notch_mode": False}, "switches", ("Notch is off", False)),
    ({"shortcuts": {"dictate_toggle": "ctrl+option+d"}}, "speech", ("⌃⌥D", True)),
    ({"notch_switches": False}, "switches", ("Off", False)), ({"file_actions_on": False}, "files", ("Off", False)),
    ({"shortcuts": {}}, "speech", ("No shortcut", False)), ({"shortcuts": {"dictate": "fn"}}, "speech", ("Hold fn", True)),
    ({"shortcuts": {"clipboard": "ctrl+option+v"}}, "clipboard", ("⌃⌥V", True)),
    ({"meeting_auto_record": True}, "meetings", ("Records by itself", True))])
def test_a_tile_says_how_its_app_is_set(monkeypatch, changed, key, said):
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda name: changed[name] if name in changed else real(name))
    monkeypatch.setattr(windows, "rectangle_runs", lambda: False)
    assert settings_apps.status(key) == said
    if changed.get("window_keys_on"):                            # Rectangle has the keys while it runs
        monkeypatch.setattr(windows, "rectangle_runs", lambda: True)
        assert settings_apps.status(key) == ("Waits for Rectangle", False)


def test_the_scenes_move_and_go_back_and_stay_still_when_asked(monkeypatch):
    import Quartz

    from mint.ui import kinetics
    for key, draw in settings_apps.SCENES.items():
        scene = settings_apps.Scene(Quartz.CALayer.layer())
        draw(scene, settings.PAGE_TINTS[key])

        def now(scene=scene):
            return [(layer.frame().origin.x, layer.frame().origin.y, layer.frame().size.width, layer.frame().size.height)
                    for layer, *_ in scene.moves]
        rest = now()
        monkeypatch.setattr(kinetics, "reduce_motion", lambda: True)
        scene.play(True)
        assert now() == rest, key
        monkeypatch.setattr(kinetics, "reduce_motion", lambda: False)
        scene.play(True)
        assert scene.moves and now() != rest, key
        scene.play(False)
        assert now() == rest, key


def test_old_names_and_search_still_find_them():
    for old, new in {"dictation": "speech", "file actions": "files", "mac switches": "switches", "rectangle": "windows",
                     "recording": "meetings", "mint apps": "mint_apps"}.items():
        assert settings.page_for(old) == new
    for words, page in (("clipboard", "clipboard"), ("screenshot", "clipboard"), ("dictation", "speech"),
                        ("mint apps", "mint_apps"), ("hidden files", "switches")):
        assert settings.search(words)[0][0] == page, words
    for words, page in (("mac switches", "switches"), ("clipboard shortcut", "clipboard"), ("clear history", "clipboard")):
        assert page in [row[0] for row in settings.search(words)], words


def test_clearing_the_clipboard_asks_first(fresh_prefs, monkeypatch, agy):  # noqa: F811
    import AppKit
    from types import SimpleNamespace

    from mint.tools import clipboard
    win, asked, ran = _window(), [], []
    page = _built(win, "clipboard")
    monkeypatch.setattr(win, "_background", lambda name, work, *a: ran.append(name))
    monkeypatch.setattr(clipboard, "delete", lambda ids: ran.append(ids))
    answer = [AppKit.NSAlertSecondButtonReturn]

    class Alert:
        alloc = classmethod(lambda cls: SimpleNamespace(init=lambda: cls()))
        setMessageText_ = setInformativeText_ = lambda self, text: asked.append(text)
        addButtonWithTitle_ = lambda self, title: None
        runModal = lambda self: answer[0]
    monkeypatch.setattr(settings.AppKit, "NSAlert", Alert)
    clear = next(b for b in _all(page.doc, AppKit.NSButton)
                 if "Clear history" in (str(b.title()), str(b.toolTip()), str(b.accessibilityLabel())))
    clear.target().performSelector_withObject_(clear.action(), clear)
    assert asked and not ran
    answer[0] = AppKit.NSAlertFirstButtonReturn
    clear.target().performSelector_withObject_(clear.action(), clear)
    assert ran == ["clipboard-clear"]
