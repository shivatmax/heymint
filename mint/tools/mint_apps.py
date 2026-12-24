# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps that are added when wanted: what there is, putting one on this Mac, taking it off, its settings.

An app is a small program of its own (mint-apps/<id> in the repository: app.json and Swift sources; mint-apps/README.md is
the guide for making one). GitHub builds the reviewed ones, signs them with the certificate Mint's releases have, and
publishes them with a list (index.json) on the release named mint-apps. Nothing else can be installed: not from a link, not
from a folder. Settings ▸ Mint apps shows the list; Install downloads one app, compares its sha256 with the list and its
signature with Mint's own, and puts it in Mint's folder. Mint Lite starts it and keeps it running (app/lite_apps.py).

What is chosen (on or off, its options, its shortcuts) is one setting, "mint_apps": {id: {"on", "version", "set": {key: value}}}:
only what differs from the app's own defaults. Nothing here imports AppKit.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from mint.core import config, prefs

log = logging.getLogger("mint.tools.mint_apps")

API = 1                                      # what Mint and an app say to each other (mint-apps/README.md)
RELEASE = "https://github.com/shivatmax/heymint/releases/download/mint-apps/"
SIGNED_AS = "io.github.shivatmax.heymint.app."           # + the app's id
NEEDS = {"accessibility": "Move, close and bring forward your windows", "screen": "Take pictures of your windows"}
LOOK_AGAIN = 20.0                            # s; after a try that failed
LOOK_EVERY = 600.0                           # s; the list is asked for again when the page opens, at most this often
MAX_ZIP, MAX_DISK = 60_000_000, 200_000_000
OWN_PAGES = {"windows", "switches", "files", "speech", "clipboard", "meetings", "dictation"}
_ID = re.compile(r"[a-z][a-z0-9]{1,23}")
_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
_VERSION = re.compile(r"\d{1,4}\.\d{1,4}(\.\d{1,4})?")

errors: dict[str, str] = {}                  # id -> why the last try failed, in plain words
working: dict[str, str] = {}                 # id -> what is being done to it now ("Installing…")
_going: set[str] = set()                     # being removed: not counted any more, though its folder is still there
_lock = threading.RLock()                    # the setting: read, change, write
_folder_locks: dict[str, threading.Lock] = {}
_looked = [-1e9]                             # when the list was last asked for
_failed = [-1e9]                             # when it last didn't come
_index_seen: dict = {}                       # the list as read from its file: {"at": mtime, "apps": {...}}


class Refused(RuntimeError):
    """str() is the reason in plain words."""


@dataclass(frozen=True)
class Row:
    """One option on the app's page."""
    key: str
    kind: str                                # switch | choice | shortcut
    title: str
    default: object
    hint: str = ""
    options: tuple = ()                      # choice: ((value, what it says), ...)
    command: str = ""                        # shortcut: the command its keys give


@dataclass(frozen=True)
class App:
    id: str
    name: str
    version: str
    about: str                               # one line, on its tile
    symbol: str
    tint: tuple
    author: str
    text: str = ""                           # a few sentences, on its page
    privacy: str = ""
    credits: str = ""
    features: tuple = ()
    needs: tuple = ()
    sections: tuple = ()                     # ((title, note, (Row, ...)), ...)
    commands: tuple = ()                     # ((key, title), ...)
    run: str = ""
    mint: str = "0"                          # the oldest Mint it works with
    macos: str = "14.2"
    api: int = API
    folder: Path | None = None               # where it is on this Mac
    file: str = ""                           # in the list: the download
    sha256: str = ""
    size: int = 0
    words: str = field(default="", compare=False)

    @property
    def rows(self) -> tuple:
        return tuple(row for _, _, rows in self.sections for row in rows)

    @property
    def program(self) -> Path | None:
        return self.folder / "Contents" / "MacOS" / self.run if self.folder else None


# --- what an app says about itself ------------------------------------------------------------------------------------------

def _text(data: dict, key: str, most: int, need: bool = True) -> str:
    value = data.get(key, "")
    if not isinstance(value, str) or (need and not value.strip()) or len(value) > most:
        raise ValueError(f"{key} must be text of at most {most} characters")
    if any(ord(c) < 32 for c in value):
        raise ValueError(f"{key} must be one line")
    return value.strip()


def _list(data: dict, key: str, most: int) -> list:
    value = data.get(key) or []
    if not isinstance(value, list) or len(value) > most:
        raise ValueError(f"{key} must be a list of at most {most}")
    return value


def _row(data, commands) -> Row:
    if not isinstance(data, dict):
        raise ValueError("a row of settings must be an object")
    key, kind = data.get("key"), data.get("type")
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError(f"settings key {key!r}: small letters, digits and _")
    title, hint, default = _text(data, "title", 60), _text(data, "hint", 200, need=False), data.get("default")
    if kind == "switch":
        if not isinstance(default, bool):
            raise ValueError(f"{key}: a switch's default is true or false")
        return Row(key, kind, title, default, hint)
    if kind == "choice":
        options = tuple((str(o[0]), str(o[1])) for o in _list(data, "options", 12) if isinstance(o, list) and len(o) == 2)
        if len(options) < 2 or default not in [value for value, _ in options]:
            raise ValueError(f"{key}: a choice needs two options or more, [value, words] each, and one of them as its default")
        return Row(key, kind, title, default, hint, options)
    if kind == "shortcut":
        from mint.core import hotkeys
        if data.get("command") not in commands:
            raise ValueError(f"{key}: a shortcut names one of the app's commands")
        if default != "" and (not isinstance(default, str) or not hotkeys.parse(default) or "+" not in default):
            raise ValueError(f"{key}: the default is keys such as option+tab, or nothing")
        return Row(key, kind, title, default, hint, command=data["command"])
    raise ValueError(f"{key}: type is switch, choice or shortcut")


def parse(data, folder: Path | None = None) -> App:
    """app.json (or its copy in the list) as an App. ValueError says what is wrong with it."""
    if not isinstance(data, dict):
        raise ValueError("app.json must be an object")
    ident = data.get("id")
    if not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in OWN_PAGES:
        raise ValueError("id: 2 to 24 small letters and digits, not the name of one of Mint's own apps")
    version, mint, macos = data.get("version"), data.get("mint", "0.0"), data.get("macos", "14.2")
    for name, value in (("version", version), ("mint", mint), ("macos", macos)):
        if not isinstance(value, str) or not _VERSION.fullmatch(value):
            raise ValueError(f"{name}: a version such as 1.0.0")
    api = data.get("api")
    if not isinstance(api, int) or isinstance(api, bool) or api < 1:
        raise ValueError("api: 1")
    tint = data.get("tint")
    if not isinstance(tint, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", tint):
        raise ValueError("tint: a colour such as #19B88C")
    needs = tuple(_list(data, "needs", len(NEEDS)))
    if any(not isinstance(kind, str) or kind not in NEEDS for kind in needs):
        raise ValueError(f"needs: only {', '.join(NEEDS)}")
    run = data.get("run")
    if not isinstance(run, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]{1,31}", run):
        raise ValueError("run: the program's name, letters and digits")
    commands = []
    for item in _list(data, "commands", 20):
        if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not _KEY.fullmatch(item["key"]):
            raise ValueError("commands: each has a key and a title")
        commands.append((item["key"], _text(item, "title", 60)))
    names = [key for key, _ in commands]
    sections = []
    for part in _list(data, "settings", 12):
        if not isinstance(part, dict):
            raise ValueError("settings: a list of sections, each with a title and rows")
        sections.append((_text(part, "title", 40), _text(part, "note", 240, need=False),
                         tuple(_row(row, names) for row in _list(part, "rows", 20))))
    keys = [row.key for _, _, rows in sections for row in rows]
    if len(set(keys)) != len(keys) or len(set(names)) != len(names):
        raise ValueError("two settings or two commands have the same key")
    features = tuple(str(line)[:120] for line in _list(data, "features", 12))
    size, sha256, file = data.get("size", 0), data.get("sha256", ""), data.get("file", "")
    return App(ident, _text(data, "name", 24), version, _text(data, "about", 48), _text(data, "symbol", 60),
               tuple(int(tint[n:n + 2], 16) / 255 for n in (1, 3, 5)), _text(data, "author", 60),
               _text(data, "text", 600, need=False), _text(data, "privacy", 240, need=False),
               _text(data, "credits", 240, need=False), features, needs, tuple(sections), tuple(commands), run, mint, macos,
               api, folder, file if isinstance(file, str) else "", sha256 if isinstance(sha256, str) else "",
               size if isinstance(size, int) and not isinstance(size, bool) else 0,
               _text(data, "words", 240, need=False))


def why_not(app: App) -> str:
    """Why it can't run here ("" = it can)."""
    from mint import __version__
    from mint.app.updater import parse_version
    trying = _chosen().get(app.id, {}).get("trying") is True        # (its maker put it here: scripts/mint_apps.py try)
    if app.api > API or (parse_version(app.mint) > parse_version(__version__) and not trying):
        return "Update Mint first"
    if parse_version(app.macos) > parse_version(platform.mac_ver()[0] or "99"):
        return f"Needs macOS {app.macos}"
    return ""


# --- what is on this Mac ----------------------------------------------------------------------------------------------------

def folder() -> Path:
    base = os.environ.get("MINT_APPS_DIR")
    return Path(base) if base else config.PROJECT_ROOT / "installed-apps"


def _read(place: Path) -> App | None:
    """The app in installed-apps/<id>, or None if there is none (or a damaged one)."""
    for manifest in sorted(place.glob("*.app/Contents/Resources/app.json")):
        try:
            app = parse(json.loads(manifest.read_text(encoding="utf-8")), manifest.parents[2])
            if app.id == place.name and app.program.is_file():
                return app
        except (OSError, ValueError) as error:
            log.warning("the app in %s can't be read: %s", place, error)
    return None


def installed() -> dict[str, App]:
    try:
        places = sorted(p for p in folder().iterdir() if _ID.fullmatch(p.name) and p.is_dir())
    except OSError:
        return {}
    return {app.id: app for app in (_read(place) for place in places if place.name not in _going) if app is not None}


def get(ident: str) -> App | None:
    return _read(folder() / ident) if isinstance(ident, str) and _ID.fullmatch(ident) else None


# --- the list of what there is ------------------------------------------------------------------------------------------------

def _index_file() -> Path:
    return folder() / "index.json"


def _parse_index(raw: bytes) -> dict[str, App]:
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("apps"), list):
        raise ValueError("not a list of apps")
    apps = {}
    for item in data["apps"][:200]:
        try:
            app = parse(item)
            if not (re.fullmatch(r"[0-9a-f]{64}", app.sha256) and 0 < app.size <= MAX_ZIP
                    and re.fullmatch(r"[A-Za-z0-9._-]+\.zip", app.file)):
                raise ValueError("no download")
            apps[app.id] = app
        except ValueError as error:              # (one for a newer Mint: the others still show)
            log.info("an app in the list was left out: %s", error)
    return apps


def catalogue() -> dict[str, App]:
    """The list as last fetched (from its file: no network)."""
    try:
        path = _index_file()
        at = path.stat().st_mtime_ns
        if _index_seen.get("at") != (str(path), at):
            _index_seen.update(at=(str(path), at), apps=_parse_index(path.read_bytes()))
        return dict(_index_seen["apps"])
    except (OSError, ValueError):
        return {}


def look(every: float = LOOK_EVERY) -> bool:
    """Ask for the list if it wasn't lately (a thread's work: it waits for the network). -> it is different now."""
    if time.monotonic() - _looked[0] < every or time.monotonic() - _failed[0] < min(every, LOOK_AGAIN):
        return False
    _looked[0] = time.monotonic()
    from mint.app import updater
    try:
        raw = updater._get(RELEASE + "index.json")
        fresh = _parse_index(raw)
    except Exception as error:                   # offline, or nothing published yet: the list of last time stands
        log.info("the list of Mint apps: %s", error)
        _looked[0], _failed[0] = -1e9, time.monotonic()
        return False
    before = catalogue()
    path = _index_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".index.{os.getpid()}.{threading.get_ident()}")
    part.write_bytes(raw)
    os.replace(part, path)
    return fresh != before


def more() -> list[App]:
    """In the list and not on this Mac."""
    have = installed()
    return [app for ident, app in sorted(catalogue().items(), key=lambda item: item[1].name) if ident not in have]


def update_for(app: App) -> App | None:
    from mint.app.updater import newer
    fresh = catalogue().get(app.id)
    return fresh if fresh is not None and newer(fresh.version, app.version) and not why_not(fresh) else None


# --- what the user chose -------------------------------------------------------------------------------------------------------

def _chosen() -> dict:
    value = prefs.get("mint_apps")
    return {k: dict(v) for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def _change(ident: str, **changes) -> None:
    with _lock:
        every = _chosen()
        every[ident] = {**every.get(ident, {}), **changes}
        prefs.set("mint_apps", every)


def is_on(ident: str) -> bool:
    return _chosen().get(ident, {}).get("on") is True


def turn(ident: str, on: bool) -> None:
    _change(ident, on=bool(on))


def value(app: App, key: str):
    """An option as chosen, or its default (also when what is stored is no longer possible)."""
    row = next(row for row in app.rows if row.key == key)
    chosen = _chosen().get(app.id, {}).get("set")
    have = chosen.get(key, row.default) if isinstance(chosen, dict) else row.default
    if row.kind == "switch":
        return have if isinstance(have, bool) else row.default
    if row.kind == "choice":
        return have if have in [v for v, _ in row.options] else row.default
    return have if isinstance(have, str) else row.default


def set_value(app: App, key: str, new) -> None:
    from mint.core import hotkeys
    row = next(row for row in app.rows if row.key == key)
    with _lock:
        chosen = _chosen().get(app.id, {}).get("set")
        chosen = dict(chosen) if isinstance(chosen, dict) else {}
        if row.kind == "shortcut" and new:       # a shortcut has one job
            for other in app.rows:
                if other.kind == "shortcut" and other.key != key and hotkeys.parse(value(app, other.key)) == hotkeys.parse(new):
                    chosen[other.key] = ""
        chosen[key] = new
        _change(app.id, set={k: v for k, v in chosen.items()
                             if any(r.key == k and r.default != v for r in app.rows)})


def values(app: App) -> dict:
    """What the app is told: its switches and choices."""
    return {row.key: value(app, row.key) for row in app.rows if row.kind != "shortcut"}


def shortcuts(app: App) -> dict[str, tuple[str, str]]:
    """{option: (command, keys)} of the shortcuts that are set."""
    return {row.key: (row.command, value(app, row.key)) for row in app.rows if row.kind == "shortcut" and value(app, row.key)}


# --- putting one on this Mac, and taking it off ---------------------------------------------------------------------------------

def _one_at_a_time(ident: str) -> threading.Lock:
    with _lock:
        return _folder_locks.setdefault(ident, threading.Lock())


def _unpack(archive: Path, into: Path) -> Path:
    """The .app of the download. Nothing may land outside `into`, and it can't be a disk filler."""
    with zipfile.ZipFile(archive) as pack:
        names = pack.namelist()
        tops = {name.split("/", 1)[0] for name in names}
        if len(tops) != 1 or not next(iter(tops)).endswith(".app") or \
                any(name.startswith("/") or ".." in name.split("/") or "\\" in name for name in names):
            raise Refused("the download isn't a Mint app")
        if sum(item.file_size for item in pack.infolist()) > MAX_DISK or \
                any((item.external_attr >> 16) & 0o170000 == 0o120000 for item in pack.infolist()):
            raise Refused("the download isn't a Mint app")
    done = subprocess.run(["ditto", "-x", "-k", "--noqtn", str(archive), str(into)], capture_output=True, timeout=120,
                          stdin=subprocess.DEVNULL)
    if done.returncode:
        raise Refused("the download couldn't be unpacked")
    return into / next(iter(tops))


def check(bundle: Path, wanted: App) -> App:
    """It is the app the list promised, whole, and signed by who signed this Mint. -> as an App; Refused otherwise."""
    from mint.app import updater
    sealed = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], capture_output=True, text=True,
                            timeout=120, stdin=subprocess.DEVNULL)
    if sealed.returncode:
        raise Refused("its signature is broken")
    try:
        app = parse(json.loads((bundle / "Contents" / "Resources" / "app.json").read_text(encoding="utf-8")), bundle)
    except (OSError, ValueError):
        raise Refused("it doesn't say what it is") from None
    if (app.id, app.version) != (wanted.id, wanted.version) or not app.program.is_file():
        raise Refused("it isn't the app that was asked for")
    if set(app.needs) - set(wanted.needs):
        raise Refused("it wants more permissions than the list says")
    mine = updater.running_app()
    mine = updater.signer(mine) if mine is not None else {"adhoc": True}
    if mine["adhoc"] and not mine.get("known", True):
        raise Refused("Mint's own signature can't be read just now")
    if not mine["adhoc"]:                        # (a Mint built by its user has no certificate to compare with)
        theirs = updater.signer(bundle)
        if theirs["adhoc"] or not theirs["leaf"] or theirs["leaf"] != mine["leaf"]:
            raise Refused("it isn't signed by who signed Mint")
        if updater._info(bundle).get("CFBundleIdentifier") != SIGNED_AS + app.id:
            raise Refused("it isn't the app that was asked for")
    return app


def put(bundle: Path, app: App) -> App:
    """Move a checked .app into its place (the old one goes; its data stays). -> the app as installed."""
    place = folder() / app.id
    place.mkdir(parents=True, exist_ok=True)
    old = place / ".old"
    shutil.rmtree(old, ignore_errors=True)
    old.mkdir()
    for before in place.glob("*.app"):
        os.rename(before, old / before.name)
    try:
        os.rename(bundle, place / bundle.name)
    except OSError:
        for before in old.iterdir():
            os.rename(before, place / before.name)
        raise
    shutil.rmtree(old, ignore_errors=True)
    done = _read(place)
    if done is None:
        raise Refused("it couldn't be put in Mint's folder")
    return done


def install(ident: str) -> App:
    """Download, check and switch on (or update) one app of the list. A thread's work. Refused says why not."""
    from mint.app import updater
    from mint.core import extras
    with _one_at_a_time(ident):
        app, have = catalogue().get(ident), get(ident)
        if have is not None and (app is None or why_not(app) or not updater.newer(app.version, have.version)):
            if why_not(have):
                raise Refused(why_not(have))
            turn(ident, True)                    # nothing newer that works here: the one that is here will do
            return have
        if app is None:
            raise Refused("there is no such app")
        if why_not(app):
            raise Refused(why_not(app))
        working[ident] = "Updating…" if have else "Installing…"
        work = folder() / f".{ident}-new"
        try:
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            item = extras.Download(f"mint-app-{ident}", app.name, (RELEASE + app.file,), app.sha256, app.size,
                                   str(work / app.file))
            try:
                extras.fetch(item)
            except extras.Unavailable as error:
                extras.errors.pop(item.name, None)
                raise Refused("there isn't enough free disk space" if "disk space" in str(error)
                              else "the download didn't work. Is the Mac online?") from error
            done = put(check(_unpack(item.path, work / "app"), app).folder, app)
            was = _chosen().get(ident, {})
            _change(ident, version=done.version, on=was.get("on", True) if have else True, trying=False)
            errors.pop(ident, None)
            log.info("installed %s %s", ident, done.version)
            return done
        except Refused as error:
            errors[ident] = str(error)
            raise
        except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
            log.warning("installing %s", ident, exc_info=True)
            errors[ident] = "something went wrong; try again"
            raise Refused(errors[ident]) from error
        finally:
            working.pop(ident, None)
            shutil.rmtree(work, ignore_errors=True)


def remove(ident: str) -> None:
    """Off this Mac, with its settings and its data. (Mint Lite stops the program when the setting goes.)"""
    if not _ID.fullmatch(ident or ""):
        return
    with _one_at_a_time(ident):
        _going.add(ident)                        # (before the setting: who hears of that looks at once)
        try:
            _remove(ident)
        finally:
            _going.discard(ident)


def going(ident: str) -> bool:
    """Is it being removed now?"""
    return ident in _going


def _remove(ident: str) -> None:
    with _lock:
        every = _chosen()
        every.pop(ident, None)
        prefs.set("mint_apps", every)
    errors.pop(ident, None)
    from mint.app import lite_client
    for _ in range(35):                      # its program ends first, so that it doesn't write into a folder that goes
        lite = lite_client.request("mint_apps", 1.0)
        now = (lite.get("apps") or {}).get(ident) or {}
        if not lite.get("ok") or not (now.get("pid") or now.get("ending")):
            break
        time.sleep(0.15)
    shutil.rmtree(folder() / ident, ignore_errors=True)


def data_folder(ident: str) -> Path:
    """Where the app keeps what it wants to remember; it goes when the app is removed."""
    path = folder() / ident / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


# --- by voice ---------------------------------------------------------------------------------------------------------------------

def _asked(words: str) -> list[str]:
    return [w for w in re.sub(r"[^a-z0-9 ]", " ", (words or "").lower()).split() if w not in ("mint", "app", "the", "my", "a")]


def _own(words: str) -> str:
    """One of the apps that are part of Mint: "Mint Windows", "clipboard" ("" = none of them)."""
    name = "".join(_asked(words))
    return name if name in OWN_PAGES else name + "s" if name + "s" in OWN_PAGES else ""


def _part(key: str, action: str) -> str:
    """The voice, about one of Mint's own: two of them are installed and removed (core/parts.py)."""
    from mint.core import parts
    title = parts.OPTIONAL.get(key)
    if title is None:
        return "FAILED: that one is always part of Mint. Its options are in Settings ▸ Mint apps."
    if action in ("install", "on"):
        if parts.has(key):
            return f"{title} is already installed."
        parts.add(key)
        return f"{title} is installed. " + ("Its shortcuts are in Settings ▸ Mint apps ▸ Mint Windows." if key == "windows" else
                                            "Its switches are in the open notch." if prefs.get("notch_mode") else
                                            "Its switches show once Mint lives in the notch (Settings ▸ Mint apps ▸ Mint Switches).")
    if action in ("remove", "off"):
        if not parts.has(key):
            return f"{title} isn't installed."
        if not parts.remove(key):
            return f"FAILED: {title} wasn't removed: macOS didn't let its own window dragging be put back. Try again in a moment."
        return f"{title} is removed. What was chosen in it is kept: installing it again brings it back."
    return f"FAILED: {title} can be installed or removed here. To move a window or switch something, use the other controls."


def find(words: str, by_name: bool = False) -> App | None:
    """The app meant by "Mint Peek", "peek" or (unless `by_name`) "the window previews": on this Mac or in the list."""
    asked = _asked(words)
    if _own(words):
        return None
    every = {**catalogue(), **installed()}
    for app in every.values():
        if "".join(asked) in (app.id, re.sub(r"[^a-z0-9]", "", app.name.lower().replace("mint", ""))):
            return app
    if by_name:
        return None
    scores = {app.id: sum(any(have == w or (len(w) > 3 and have.startswith(w)) for have in app.words.lower().split()) for w in asked)
              for app in every.values()}
    best = max(scores, key=scores.get, default=None)
    return every[best] if best is not None and asked and scores[best] == len(asked) else None


def control(action: str, words: str = "") -> str:
    """What was done or why not, for the voice. `action`: list, install, remove, on, off, or one of the app's commands."""
    action = (action or "").strip().lower()
    if action == "list":
        look(60.0)
        lines = [f"{app.name}: installed, {'on' if is_on(app.id) else 'off'}. {app.about}. It can do: "
                 + ("; ".join(f"{key} ({title})" for key, title in app.commands) or "nothing by voice") for app in installed().values()]
        lines += [f"{app.name}: can be installed. {app.about}." for app in more()]
        from mint.core import parts
        return "\n".join([f"{title}: {'installed' if parts.has(key) else 'can be installed'}." for key, title in parts.OPTIONAL.items()]
                         + lines)
    if _own(words):
        return _part(_own(words), action)
    by_name = action in ("on", "off", "remove")      # (never the wrong one because of a word that fits)
    if action == "install" or find(words, by_name) is None:
        look(60.0)
    app = find(words, by_name)
    if app is None:
        return f"FAILED: there is no Mint app called “{words[:40]}”. Settings ▸ Mint apps shows what there is."
    here = get(app.id)
    if action == "install":
        if here is not None and update_for(here) is None and is_on(app.id):
            return f"{app.name} is already installed and on."
        try:
            done = install(app.id)
        except Refused as error:
            return f"FAILED: {app.name} wasn't installed: {str(error).rstrip('.')}."
        turn(app.id, True)
        return f"{done.name} is installed and on. {done.text}"
    if here is None:
        return f"FAILED: {app.name} isn't installed. It can be: ask to install it, or use Settings ▸ Mint apps."
    if action == "remove":
        remove(app.id)
        return f"{app.name} is off this Mac."
    from mint.app import lite_client
    if action in ("on", "off"):
        turn(app.id, action == "on")
        if action == "on":
            if why_not(here):
                return f"FAILED: {app.name} can't run here: {why_not(here)}."
            lite_client.request("mint_app_again", 2.0, id=app.id)        # (one that was left off after it kept stopping)
        return f"{app.name} is {action}."
    titles = {**{title.lower(): key for key, title in here.commands}, **{key: key for key, _ in here.commands}}
    if action not in titles:
        return f"FAILED: {app.name} can do: " + ("; ".join(f"{k} ({t})" for k, t in here.commands) or "nothing by voice") + "."
    answer = lite_client.request("mint_app", 3.0, id=app.id, do=titles[action])
    return f"{dict(here.commands)[titles[action]]}: done." if answer.get("ok") else \
        f"FAILED: {app.name}: {answer.get('error') or 'Mint’s helper is not running'}."
