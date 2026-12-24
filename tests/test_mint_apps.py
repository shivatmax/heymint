# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint apps that are added: what app.json may say, the list, installing (what is refused, and that nothing is lost then),
Mint Lite running them, their tiles and pages. No network: the "download" is a file; the programs are small scripts."""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import time
import zipfile
from pathlib import Path

import pytest

from mint.app import lite_apps, lite_client, updater
from mint.core import extras, prefs
from mint.tools import mint_apps, windows
from mint.ui import settings, settings_apps
from test_settings_redesign import _built, _window, agy, fresh_prefs  # noqa: F401

FETCH = extras.fetch                                    # (conftest puts one that refuses in its place)
ROOT = Path(__file__).resolve().parents[1]
TALLY = {
    "id": "tally", "name": "Mint Tally", "version": "1.0.0", "api": 1, "mint": "1.0.0", "macos": "14.2",
    "about": "Counts words", "text": "It counts.", "symbol": "number", "tint": "#E8833A", "author": "Alex", "run": "Tally",
    "words": "tally count words", "features": ["Counts"], "needs": ["accessibility"],
    "commands": [{"key": "open", "title": "Show the count"}, {"key": "reset", "title": "Start over"}],
    "settings": [{"title": "Counting", "note": "A note.", "rows": [
        {"key": "live", "type": "switch", "title": "While you type", "default": True},
        {"key": "unit", "type": "choice", "title": "Count", "default": "words", "options": [["words", "Words"], ["lines", "Lines"]]},
        {"key": "open_keys", "type": "shortcut", "title": "Show it", "command": "open", "default": "ctrl+option+t"},
        {"key": "reset_keys", "type": "shortcut", "title": "Start over", "command": "reset", "default": ""}]}]}


@pytest.fixture(autouse=True)
def own(monkeypatch, tmp_path, fresh_prefs):  # noqa: F811
    monkeypatch.setenv("MINT_APPS_DIR", str(tmp_path / "apps"))
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    monkeypatch.setattr(mint_apps, "_failed", [-1e9])
    monkeypatch.setattr(mint_apps, "errors", {})
    monkeypatch.setattr(mint_apps, "working", {})
    monkeypatch.setattr(updater, "_get", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "no Lite"})
    return tmp_path


def said(**changes) -> dict:
    return {**copy.deepcopy(TALLY), **changes}


def place(data=None, program: str = "#!/bin/sh\ncat >/dev/null\n") -> mint_apps.App:
    """An app as it is once installed; its program is a script."""
    data = data or said()
    bundle = mint_apps.folder() / data["id"] / f"{data['run']}.app"
    for part in ("MacOS", "Resources"):
        (bundle / "Contents" / part).mkdir(parents=True, exist_ok=True)
    (bundle / "Contents/Resources/app.json").write_text(json.dumps(data))
    run = bundle / "Contents/MacOS" / data["run"]
    run.write_text(program)
    run.chmod(0o755)
    return mint_apps.get(data["id"])


# --- app.json ---------------------------------------------------------------------------------------------------------------

def test_every_app_of_the_repository_is_as_the_guide_says():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import mint_apps as tool
    finally:
        sys.path.pop(0)
    assert "peek" in tool.every()
    assert {ident: tool.problems(ident) for ident in tool.every() if tool.problems(ident)} == {}


@pytest.mark.parametrize("change,word", [
    ({"id": "windows"}, "id"), ({"id": "../x"}, "id"), ({"id": "Tally"}, "id"), ({"id": 3}, "id"), ({"version": "1"}, "version"),
    ({"version": "1.0-beta"}, "version"), ({"api": True}, "api"), ({"api": "1"}, "api"), ({"tint": "red"}, "tint"),
    ({"needs": ["microphone"]}, "needs"), ({"needs": "screen"}, "needs"), ({"run": "../sh"}, "run"), ({"run": ""}, "run"),
    ({"name": ""}, "name"), ({"name": "x" * 40}, "name"), ({"about": "two\nlines"}, "about"), ({"commands": [{"title": "x"}]}, "commands"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "switch", "title": "A", "default": 1}]}]}, "switch"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "choice", "title": "A", "default": "z",
                                            "options": [["x", "X"], ["y", "Y"]]}]}]}, "choice"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "shortcut", "title": "A", "command": "none", "default": ""}]}]}, "command"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "shortcut", "title": "A", "command": "open", "default": "t"}]}]}, "keys"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "text", "title": "A", "default": ""}]}]}, "type"),
    ({"settings": [{"title": "A", "rows": [{"key": "a", "type": "switch", "title": "A", "default": True}] * 2}]}, "same key")])
def test_what_app_json_may_not_say(change, word):
    mint_apps.parse(said())
    with pytest.raises(ValueError, match=word):
        mint_apps.parse(said(**change))


def test_an_app_for_a_newer_mint_or_macos_waits(monkeypatch):
    assert mint_apps.why_not(mint_apps.parse(said())) == ""
    assert mint_apps.why_not(mint_apps.parse(said(mint="99.0"))) == "Update Mint first"
    assert mint_apps.why_not(mint_apps.parse(said(api=2))) == "Update Mint first"
    assert mint_apps.why_not(mint_apps.parse(said(macos="99.0"))) == "Needs macOS 99.0"
    mint_apps._change("tally", trying=True)                       # its maker tries it before the Mint it needs is out
    assert mint_apps.why_not(mint_apps.parse(said(mint="99.0"))) == ""


# --- its options --------------------------------------------------------------------------------------------------------------

def test_options_have_defaults_and_keep_only_what_was_changed():
    app = place()
    assert mint_apps.values(app) == {"live": True, "unit": "words"} and mint_apps.shortcuts(app) == {"open_keys": ("open", "ctrl+option+t")}
    mint_apps.set_value(app, "unit", "lines")
    mint_apps.set_value(app, "live", False)
    mint_apps.set_value(app, "live", True)
    assert prefs.get("mint_apps")["tally"]["set"] == {"unit": "lines"}
    mint_apps.set_value(app, "reset_keys", "ctrl+option+t")       # a shortcut has one job
    assert mint_apps.shortcuts(app) == {"reset_keys": ("reset", "ctrl+option+t")}
    prefs.set("mint_apps", {"tally": {"on": 1, "set": {"unit": "pages", "live": "yes", "open_keys": None}}})
    assert mint_apps.values(app) == {"live": True, "unit": "words"} and not mint_apps.is_on("tally")
    prefs.set("mint_apps", ["broken"])
    assert mint_apps.values(app) == {"live": True, "unit": "words"}


# --- the list and installing -------------------------------------------------------------------------------------------------------

def bundle_of(tmp_path, data, name="Tally.app") -> Path:
    """A .app with a real (ad hoc) signature."""
    bundle = tmp_path / "made" / name
    shutil.rmtree(bundle, ignore_errors=True)
    for part in ("MacOS", "Resources"):
        (bundle / "Contents" / part).mkdir(parents=True)
    shutil.copy("/usr/bin/true", bundle / "Contents/MacOS" / data["run"])
    (bundle / "Contents/Resources/app.json").write_text(json.dumps(data))
    import plistlib
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": mint_apps.SIGNED_AS + data["id"], "CFBundleExecutable": data["run"], "CFBundlePackageType": "APPL"}))
    subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True, capture_output=True)
    return bundle


def offer(monkeypatch, tmp_path, data=None, inside=None, archive=None, **changes) -> Path:
    """The list on the "release", with one app in it. `inside`: what the download says it is instead."""
    data = data or said()
    zipped = tmp_path / f"{data['id']}-{data['version']}.zip"
    if archive is not None:
        archive(zipped)
    else:
        zipped.unlink(missing_ok=True)
        subprocess.run(["ditto", "-c", "-k", "--keepParent", "--norsrc", "--noextattr", str(bundle_of(tmp_path, inside or data)),
                        str(zipped)], check=True)
    raw = zipped.read_bytes()
    row = {**data, "file": zipped.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), **changes}
    monkeypatch.setattr(updater, "_get", lambda url, limit=0: json.dumps({"apps": [row]}).encode())
    monkeypatch.setattr(extras, "fetch", FETCH)
    monkeypatch.setattr(extras, "_stream", lambda url, part, size: shutil.copy(tmp_path / url.rsplit("/", 1)[1], part))
    monkeypatch.setattr(mint_apps, "_looked", [-1e9])
    assert mint_apps.look() or changes
    return zipped


def test_the_list_leaves_out_what_it_cannot_read(monkeypatch):
    good = {**said(), "file": "tally-1.0.0.zip", "size": 10, "sha256": "a" * 64}
    rows = [good, said(id="other"), {**good, "id": "big", "size": 10**9}, {**good, "id": "path", "file": "../x.zip"}, 7,
            {**good, "id": "newer", "needs": [{"kind": "screen"}]}, {**good, "id": "odd", "needs": [["x"]]},
            {**good, "id": "later", "settings": [{"title": "A", "rows": [{"key": "a", "type": "dial", "title": "A"}]}]}]
    monkeypatch.setattr(updater, "_get", lambda *a, **k: json.dumps({"apps": rows}).encode())
    assert mint_apps.look() and list(mint_apps.catalogue()) == ["tally"]
    assert not mint_apps.look()                                                  # not again so soon
    monkeypatch.setattr(updater, "_get", lambda *a, **k: b"<html>")
    assert not mint_apps.look(0) and list(mint_apps.catalogue()) == ["tally"]    # a bad answer doesn't take the list away


def test_offline_it_asks_again_soon(monkeypatch):
    """A first look without a network must not hide the apps for ten minutes."""
    now, asked = [1000.0], []

    def get(*_args, **_kw):
        asked.append(now[0])
        if len(asked) == 1:
            raise OSError("offline")
        return json.dumps({"apps": [{**said(), "file": "tally-1.0.0.zip", "size": 10, "sha256": "a" * 64}]}).encode()
    monkeypatch.setattr(mint_apps.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(updater, "_get", get)
    assert not mint_apps.look() and not mint_apps.look(60.0) and len(asked) == 1        # not at once
    now[0] += mint_apps.LOOK_AGAIN + 1
    assert mint_apps.look() and len(asked) == 2
    now[0] += mint_apps.LOOK_AGAIN + 1
    assert not mint_apps.look() and len(asked) == 2                                      # it is there: every ten minutes


def test_one_that_is_going_counts_no_more(monkeypatch):
    """Whoever hears of the setting (Settings' card, its page) looks while the folder is still there."""
    place()
    seen = []
    monkeypatch.setattr(prefs, "_listeners", [])

    def work() -> None:                      # (as in the app: from a thread, so the listeners are told at once)
        mint_apps._change("tally", on=True)
        prefs.on_change(lambda key, value: seen.append(
            (key, list(mint_apps.installed()), (mint_apps.folder() / "tally").is_dir())))
        mint_apps.remove("tally")
    thread = threading.Thread(target=work)
    thread.start()
    thread.join(20)
    assert seen == [("mint_apps", [], True)] and not (mint_apps.folder() / "tally").exists() and mint_apps._going == set()


def test_install_update_and_remove(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    assert [a.id for a in mint_apps.more()] == ["tally"] and mint_apps.installed() == {}
    done = mint_apps.install("tally")
    assert done.version == "1.0.0" and done.program.is_file() and mint_apps.is_on("tally") and mint_apps.more() == []
    assert sorted(p.name for p in mint_apps.folder().iterdir()) == ["index.json", "tally"]       # nothing left over
    mint_apps.set_value(done, "unit", "lines")
    mint_apps.turn("tally", False)
    (mint_apps.data_folder("tally") / "counts").write_text("7")
    offer(monkeypatch, tmp_path, said(version="1.1.0"))
    assert mint_apps.update_for(mint_apps.get("tally")).version == "1.1.0"
    done = mint_apps.install("tally")
    assert done.version == "1.1.0" and mint_apps.update_for(done) is None
    assert not mint_apps.is_on("tally") and mint_apps.value(done, "unit") == "lines"             # as it was left
    assert (mint_apps.data_folder("tally") / "counts").read_text() == "7"
    mint_apps.remove("tally")
    assert mint_apps.installed() == {} and prefs.get("mint_apps") == {} and not (mint_apps.folder() / "tally").exists()


def test_an_app_that_is_here_is_never_replaced_by_an_older_one(monkeypatch, tmp_path):
    place(said(version="2.0.0"))
    offer(monkeypatch, tmp_path)
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")
    mint_apps.turn("tally", False)
    offer(monkeypatch, tmp_path, said(version="3.0.0", mint="99.0"))             # the new one is for a newer Mint: this one still works
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")
    mint_apps.turn("tally", False)
    monkeypatch.setattr(mint_apps, "catalogue", lambda: {})                      # no longer in the list
    assert mint_apps.install("tally").version == "2.0.0" and mint_apps.is_on("tally")


def test_a_download_that_fails_promises_nothing(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    monkeypatch.setattr(extras, "_stream", lambda *a: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(mint_apps.Refused) as said_:
        mint_apps.install("tally")
    assert "online" in str(said_.value) and "by itself" not in str(said_.value) and "0 MB" not in str(said_.value)


def test_removing_waits_until_its_program_has_ended(monkeypatch):
    place()
    answers = [{"tally": {"pid": 7}}, {"tally": {"ending": 7}}, {"tally": {"ending": 7}}, {}]
    left = []
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True, "apps": answers[0] if len(answers) == 1 else answers.pop(0)})
    monkeypatch.setattr(shutil, "rmtree", lambda path, **k: left.append(len(answers)))
    mint_apps.remove("tally")
    assert left == [1]


def evil(name: str, link: bool = False):
    def make(path: Path) -> None:
        with zipfile.ZipFile(path, "w") as pack:
            pack.writestr("Tally.app/Contents/Resources/app.json", json.dumps(said()))
            item = zipfile.ZipInfo(name)
            item.external_attr = (0o120777 if link else 0o100644) << 16
            pack.writestr(item, "/etc")
    return make


@pytest.mark.parametrize("how,why", [
    ({"sha256": "b" * 64}, "download"), ({"inside": said(id="other")}, "asked for"), ({"inside": said(version="0.9.0")}, "asked for"),
    ({"inside": said(needs=["accessibility", "screen"])}, "permissions"), ({"archive": evil("Tally.app/../../x")}, "Mint app"),
    ({"archive": evil("/tmp/x")}, "Mint app"), ({"archive": evil("Other.app/x")}, "Mint app"),
    ({"archive": evil("Tally.app/Contents/link", True)}, "Mint app"), ({"archive": lambda p: p.write_bytes(b"PK no")}, "wrong"),
    ({"archive": evil("Tally.app/Contents/x")}, "signature")])
def test_what_is_refused_and_the_one_that_works_stays(monkeypatch, tmp_path, how, why):
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    data = said(version="1.1.0")
    how = dict(how)
    if "inside" in how and how["inside"]["version"] == "1.0.0":
        how["inside"] = {**how["inside"], "version": "1.1.0"}
    offer(monkeypatch, tmp_path, data, **how)
    with pytest.raises(mint_apps.Refused, match=why):
        mint_apps.install("tally")
    assert why in mint_apps.errors["tally"] and mint_apps.get("tally").version == "1.0.0" and mint_apps.is_on("tally")
    assert sorted(p.name for p in mint_apps.folder().iterdir()) == ["index.json", "tally"] and not mint_apps.working


def test_only_what_the_maker_of_this_mint_signed(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    mine = tmp_path / "Hey Mint.app"
    signers = {"mine": {"adhoc": False, "leaf": "aa"}, "theirs": {"adhoc": True, "leaf": ""}}
    monkeypatch.setattr(updater, "running_app", lambda: mine)
    monkeypatch.setattr(updater, "signer", lambda app: signers["mine" if app == mine else "theirs"])
    for theirs in ({"adhoc": True, "leaf": ""}, {"adhoc": False, "leaf": ""}, {"adhoc": False, "leaf": "bb"}):
        signers["theirs"] = theirs
        with pytest.raises(mint_apps.Refused, match="signed"):
            mint_apps.install("tally")
    assert mint_apps.installed() == {}
    signers["theirs"] = {"adhoc": True, "leaf": ""}
    signers["mine"] = {"adhoc": True, "known": False, "leaf": ""}                 # (moved or being replaced: it can't be read)
    with pytest.raises(mint_apps.Refused, match="signature"):
        mint_apps.install("tally")
    signers["mine"], signers["theirs"] = {"adhoc": False, "leaf": "aa"}, {"adhoc": False, "leaf": "aa"}
    assert mint_apps.install("tally").version == "1.0.0"


# --- Mint Lite runs them --------------------------------------------------------------------------------------------------------------

TALKS = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    def say(**message): print(json.dumps(message), flush=True)
    out = open(os.path.join(os.path.dirname(__file__), "heard"), "a")
    print("not json", flush=True)
    for line in sys.stdin:
        out.write(line); out.flush()
        message = json.loads(line)
        if message["type"] == "hello":
            out.write(json.dumps({{"env": sorted(os.environ)}}) + "\\n"); out.flush()
            say(type="ready"); say(type="status", text="Counting", needs=["accessibility", "camera"])
        if message.get("command") == "reset": sys.exit(3)
        if message["type"] == "quit": break
    out.write('{{"type": "gone"}}\\n')
    """)


class Hot:
    """hotkeys.HotKeys without the Mac."""
    def __init__(self, refuse=()):
        self.keys, self.refuse = {}, refuse

    def register(self, keys, callback, group=""):
        if keys in self.refuse:
            return False
        self.keys[keys] = (callback, group)
        return True

    def clear(self, group=None):
        self.keys = {k: v for k, v in self.keys.items() if v[1] != group}


class Loop:
    """The main thread, and its timers: run when the test says so."""
    def __init__(self):
        self.jobs, self.timers, self.lock = [], [], threading.Lock()

    def main(self, job):
        with self.lock:
            self.jobs.append(job)

    def later(self, seconds, job):
        self.timers.append((seconds, job))

    def until(self, check, seconds=8.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with self.lock:
                jobs, self.jobs = self.jobs, []
            for job in jobs:
                job()
            if check():
                return True
            time.sleep(0.01)
        return False


@pytest.fixture
def lite():
    loop = Loop()
    made = []

    def make(hot=None):
        service = lite_apps.Service(hot, main=loop.main, later=loop.later)
        made.append(service)
        service.start()
        return service, loop
    yield make
    for service in made:
        service.stop()


def heard(app) -> list:
    path = app.program.parent / "heard"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_lite_runs_what_is_on_and_tells_it_what_changes(monkeypatch, lite):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("SOME_TOKEN", "x")
    app = place(program=TALKS)
    hot = Hot()
    service, loop = lite(hot)
    assert service.running == {} and hot.keys == {}                              # installed, but off
    mint_apps.turn("tally", True)
    service.prefs_changed()
    assert loop.until(lambda: service.running["tally"].words)
    now = service._status({})["apps"]["tally"]
    assert now["ready"] and now["text"] == "Counting" and now["needs"] == ["accessibility"] and now["taken"] == []
    first, env = heard(app)[:2]
    assert first["type"] == "hello" and first["api"] == 1 and first["settings"] == {"live": True, "unit": "words"}
    assert Path(first["data"]).is_dir() and "GEMINI_API_KEY" not in env["env"] and "SOME_TOKEN" not in env["env"] and "PATH" in env["env"]
    mint_apps.set_value(app, "unit", "lines")
    service.prefs_changed()
    service.prefs_changed()                                                      # (nothing new: nothing said)
    hot.keys["ctrl+option+t"][0]()
    assert service.do("tally", "nothing") and service.do("other", "open")
    asked = []
    threading.Thread(target=lambda: asked.append(service._do({"id": "tally", "do": "none"}))).start()        # as the socket asks
    assert loop.until(lambda: asked) and asked == [{"ok": False, "error": "it can't do that"}]
    assert loop.until(lambda: len(heard(app)) >= 4)
    assert heard(app)[2:] == [{"type": "settings", "settings": {"live": True, "unit": "lines"}},
                              {"type": "do", "command": "open", "keys": "ctrl+option+t"}]
    process = service.running["tally"].process
    mint_apps.turn("tally", False)
    service.prefs_changed()
    assert loop.until(lambda: process.poll() is not None) and process.returncode == 0
    assert heard(app)[-1] == {"type": "gone"} and service.running == {} and hot.keys == {} and loop.timers == []


def test_one_that_crashes_comes_back_a_few_times_then_stays_off(lite):
    place(program="#!/bin/sh\nexit 1\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    for n, wait in enumerate(lite_apps.RESTARTS):
        assert loop.until(lambda n=n: len(loop.timers) == n + 1)
        assert loop.timers[n][0] == wait and "tally" not in service.running
        service.prefs_changed()                                                  # another setting changes: it isn't started early
        assert "tally" not in service.running
        loop.timers[n][1]()
    assert loop.until(lambda: service.given_up) and service._status({})["apps"] == {"tally": {"stopped": True}}
    service.prefs_changed()
    assert service.running == {} and len(loop.timers) == len(lite_apps.RESTARTS)
    app = place(program=TALKS)
    service.again("tally")
    assert loop.until(lambda: service.running["tally"].ready)
    service.do("tally", "reset")                                                 # and a crash later on counts from one again
    assert loop.until(lambda: len(loop.timers) == len(lite_apps.RESTARTS) + 1) and loop.timers[-1][0] == lite_apps.RESTARTS[0]
    assert app.id not in service.given_up


def test_a_new_version_is_given_a_chance_after_the_old_one_was_left_off(lite):
    place(program="#!/bin/sh\nexit 1\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    for n in range(len(lite_apps.RESTARTS)):
        assert loop.until(lambda n=n: len(loop.timers) == n + 1)
        loop.timers[n][1]()
    assert loop.until(lambda: service.given_up)
    place(said(version="1.0.1"), program=TALKS)
    service.prefs_changed()
    assert loop.until(lambda: "tally" in service.running and service.running["tally"].ready) and not service.crashes


def test_lite_says_which_program_is_still_ending(lite):
    place(program="#!/bin/sh\ntrap '' TERM\ncat >/dev/null\nsleep 0.6\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    pid = service.running["tally"].process.pid
    mint_apps.turn("tally", False)
    service.prefs_changed()
    assert service._status({})["apps"] == {"tally": {"ending": pid}}
    assert loop.until(lambda: service._status({})["apps"] == {})


def test_an_app_that_does_not_listen_never_holds_mint_up(lite):
    place(program="#!/bin/sh\nexec sleep 60\n")
    mint_apps.turn("tally", True)
    service, loop = lite()
    now = service.running["tally"]
    began = time.monotonic()
    for _ in range(3000):
        service.do("tally", "open")
        if "tally" not in service.running or now.process.poll() is not None:
            break
    assert time.monotonic() - began < 3 and loop.until(lambda: now.process.poll() is not None)


def test_lite_that_ends_takes_them_along(lite):
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    service, loop = lite()
    assert loop.until(lambda: service.running["tally"].ready)
    process = service.running["tally"].process
    service.stop()
    assert process.poll() == 0 and heard(app)[-1] == {"type": "gone"}
    service.prefs_changed()
    assert service.running == {} and loop.timers == []


def test_mints_own_shortcuts_win_and_all_wait_while_one_is_recorded(monkeypatch, lite):
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    mint_apps.set_value(app, "reset_keys", "ctrl+option+r")
    monkeypatch.setattr(windows, "clashes", lambda keys: "files" if keys == "ctrl+option+t" else "")
    hot = Hot(refuse=("ctrl+option+r",))
    service, _ = lite(hot)
    assert hot.keys == {} and sorted(service.taken["tally"]) == ["open_keys", "reset_keys"]
    hot.refuse = ()
    service.register()
    assert list(hot.keys) == ["ctrl+option+r"]
    from mint.app import lite_windows
    monkeypatch.setattr("PyObjCTools.AppHelper.callLater", lambda *a: None)
    layouts = lite_windows.Service(None)
    layouts.added = service
    layouts.pause(True)
    assert hot.keys == {}
    layouts.pause(False)
    assert list(hot.keys) == ["ctrl+option+r"]


def test_a_layout_takes_its_keys_from_an_app_and_gives_them_back(monkeypatch, lite):
    from mint.app import lite_windows
    app = place(program=TALKS)
    mint_apps.turn("tally", True)
    mint_apps.set_value(app, "open_keys", windows.shortcut("left_half"))

    class One(Hot):                                          # a key belongs to who asked first, as in the real one
        def register(self, keys, callback, group=""):
            return keys not in self.keys and super().register(keys, callback, group)
    hot = One()
    monkeypatch.setattr(windows, "clashes", lambda keys: "")
    service, _ = lite(hot)
    layouts = lite_windows.Service(hot)
    layouts.added = service
    assert hot.keys[windows.shortcut("left_half")][1] == lite_apps.GROUP
    prefs.set("mint_parts", {"windows": True})
    prefs.set("window_keys_on", True)
    layouts.register()
    assert hot.keys[windows.shortcut("left_half")][1] == lite_windows.GROUP and "left_half" not in layouts.taken
    assert service.taken == {"tally": ["open_keys"]}
    prefs.set("window_keys_on", False)
    layouts.register()
    assert hot.keys[windows.shortcut("left_half")][1] == lite_apps.GROUP and service.taken == {}


# --- by voice, and in Settings ---------------------------------------------------------------------------------------------------------------

def test_by_voice(monkeypatch, tmp_path):
    from mint.tools import mac
    offer(monkeypatch, tmp_path)
    ask = lambda value, app="": mac.tool({"control": "mint_app", "value": value, "app": app})  # noqa: E731
    assert "can be installed" in ask("list") and ask("install", "the Peek app").startswith("FAILED")
    assert ask("open", "Mint Tally").startswith("FAILED") and "isn't installed" in ask("open", "Mint Tally")
    assert ask("install", "Mint Tally").startswith("Mint Tally is installed") and "already" in ask("install", "tally")
    assert ask("off", "tally") == "Mint Tally is off." and not mint_apps.is_on("tally")
    assert "open (Show the count)" in ask("dance", "tally")
    asked = []
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: asked.append((command, k)) or {"ok": True})
    assert ask("Show the count", "word tally") == "Show the count: done." and asked == [("mint_app", {"id": "tally", "do": "open"})]
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": True, "apps": {}})
    assert ask("remove", "tally").startswith("Mint Tally is off this Mac") and mint_apps.installed() == {}


def test_a_word_for_mints_own_app_never_touches_an_added_one(monkeypatch, tmp_path):
    place(said(words="count window windows clipboard words"))
    mint_apps.turn("tally", True)
    for words in ("Mint Windows", "windows", "the windows app", "clipboard", "Mint Files"):
        for action in ("off", "remove", "open"):
            mint_apps.control(action, words)
            assert mint_apps.is_on("tally") and mint_apps.get("tally") is not None, (action, words)
    assert mint_apps.control("remove", "count words").startswith("FAILED") and mint_apps.is_on("tally")      # by its name only
    assert mint_apps.find("count words").id == "tally"


def test_voice_says_on_only_when_it_is(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(lite_client, "request", lambda command, *a, **k: asked.append((command, k)) or {"ok": True})
    offer(monkeypatch, tmp_path)
    mint_apps.install("tally")
    mint_apps.turn("tally", False)
    offer(monkeypatch, tmp_path, said(version="1.1.0"))
    assert "installed and on" in mint_apps.control("install", "tally") and mint_apps.is_on("tally")
    assert mint_apps.get("tally").version == "1.1.0"
    assert mint_apps.control("on", "tally") == "Mint Tally is on." and ("mint_app_again", {"id": "tally"}) in asked
    place(said(mint="99.0"))
    shutil.rmtree(mint_apps.folder() / "tally")
    place(said(mint="99.0"))
    assert mint_apps.control("on", "tally").startswith("FAILED") and "Update Mint" in mint_apps.control("on", "tally")


def _all(view, kind) -> list:
    return ([view] if isinstance(view, kind) else []) + [v for sub in view.subviews() for v in _all(sub, kind)]


def _words(page) -> str:
    import AppKit
    return "\n".join(str(v.stringValue()) for v in _all(page.doc, AppKit.NSTextField))


def test_tiles_to_get_more_and_a_page_before_and_after(monkeypatch, tmp_path, agy):  # noqa: F811
    monkeypatch.setattr(settings_apps, "_look", lambda owner: None)
    prefs.set("mint_parts", {"windows": True, "switches": True})
    win = _window()
    assert "Get more" not in _words(_built(win, "mint_apps"))                    # nothing to get: no empty part
    offer(monkeypatch, tmp_path)
    page = _built(win, "mint_apps")
    tiles = {str(t.accessibilityLabel()): t for t in _all(page.doc, settings_apps.MintAppTile)}
    assert "Get more" in _words(page) and list(tiles)[-1] == "Mint Tally, Counts words, Install" and len(tiles) == 7
    opened = []
    monkeypatch.setattr(win, "select", lambda key, anchor="": opened.append(key))
    list(tiles.values())[-1].on_click(None)
    assert opened == ["app:tally"]
    before = _words(_built(win, "app:tally"))
    assert "What it does" in before and "Accessibility" in before and "Install" in [
        str(b.title()) for b in _all(_built(win, "app:tally").doc, __import__("AppKit").NSButton)]
    app = mint_apps.install("tally")
    page = _built(win, "mint_apps")
    assert "Get more" not in _words(page)
    assert str(_all(page.doc, settings_apps.MintAppTile)[-1].accessibilityLabel()) == "Mint Tally, Counts words, ⌃⌥T"
    monkeypatch.setattr(settings_apps, "app_facts", lambda key: {"helper": True, "allowed": {"accessibility": "ask"},
                                                                 "now": {"ready": True, "text": "", "taken": ["open_keys"]}})
    settings._FACTS_CACHE.clear()
    after = _words(_built(win, "app:tally"))
    for words in ("On.", "Needs your OK", "Counting", "While you type", "A note.", "Something else on this Mac uses these keys.",
                  "Remove it from this Mac", "By Alex."):
        assert words in after, words
    assert settings.page_title("app:tally") == "Mint Tally" and settings.page_tint("app:tally") == app.tint


def test_settings_finds_an_added_app_and_never_opens_one_that_is_gone(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    assert settings.search("tally")[0] == ("app:tally", "", "Mint apps ▸ Mint Tally")
    assert settings.page_for("tally") == settings.page_for("app:tally") == "app:tally" and settings.side_key("app:tally") == "mint_apps"
    assert settings.page_for("app:gone") == "mint_apps" and settings.page_for("gone") == "general" and settings.page_for("windows") == "windows"


def test_the_tile_installs_and_says_why_it_could_not(monkeypatch, tmp_path):
    offer(monkeypatch, tmp_path)
    drawn = threading.Event()
    monkeypatch.setattr(settings_apps, "_again", lambda owner, *keys: None)
    monkeypatch.setattr(settings._AppHelper if hasattr(settings, "_AppHelper") else settings.AppHelper, "callAfter", lambda *a: drawn.set())
    settings_apps.get(None, "tally")
    assert drawn.wait(15) and mint_apps.is_on("tally") and not mint_apps.working
    drawn.clear()
    offer(monkeypatch, tmp_path, said(version="1.1.0"), sha256="b" * 64)
    settings_apps.get(None, "tally")
    assert drawn.wait(15) and mint_apps.errors["tally"] and not mint_apps.working and mint_apps.get("tally").version == "1.0.0"


def test_nothing_of_the_apps_is_in_the_repository():
    done = subprocess.run(["git", "ls-files", "installed-apps", "mint-apps"], capture_output=True, text=True, cwd=ROOT)
    assert not [f for f in done.stdout.split() if f.startswith("installed-apps") or f.endswith((".zip", ".o", ".dylib"))]
    assert os.path.isdir(ROOT / "mint-apps" / "kit")
