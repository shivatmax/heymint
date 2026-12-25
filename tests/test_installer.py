# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one-line installer and the DMG's layout files: cheap checks that catch the mistakes that only show up on
someone else's Mac (a `$NAME…` read as one variable name in a C locale broke the script in Terminal once)."""
import os
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "install.sh"


def test_installer_parses():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


def test_installer_has_no_variable_glued_to_a_non_ascii_character():
    # bash in a C locale reads the UTF-8 bytes of "…" as part of the name: "$DEST…" is an unbound variable.
    bad = re.findall(r"\$[A-Za-z_][A-Za-z_0-9]*[^\x00-\x7f]", SCRIPT.read_text())
    assert not bad, bad


def test_installer_is_executable_and_named_in_the_guide():
    assert SCRIPT.stat().st_mode & 0o111
    assert "hey-mint.pages.dev/install.sh" in (ROOT / "README.md").read_text()


def test_the_terminal_line_comes_before_the_download():
    # A downloaded copy needs "Open Anyway" in System Settings; the line does not, so people should meet it first.
    line = re.compile(r"curl -fsSL https://\S+?install\.sh \| bash")
    pages = ["README.md", ".github/workflows/release.yml"]
    pages += [f"guide/{p}.html" for p in ("index", "skydive-alternative", "wispr-flow-alternative", "granola-alternative",
                                          "notch-app", "mint-apps", "docs", "docs/start")]
    for page in pages:
        text = (ROOT / page).read_text()
        if page.endswith(".html"):
            text = re.sub(r"</?(?:wbr|span)\b[^>]*>", "", text[text.index("</header>"):])
        found = line.search(text)
        assert found, page
        download = re.search(r"releases/latest|Download \*\*Hey-Mint", text)
        assert download, page
        assert found.start() < download.start(), page


def test_dmg_files_are_there():
    assert (ROOT / "packaging" / "dmg" / "background.png").exists()
    assert (ROOT / "packaging" / "dmg" / "background@2x.png").exists()
    settings = (ROOT / "packaging" / "dmg_settings.py").read_text()
    assert "Applications" in settings and "icon_locations" in settings


def test_edit_menu_source_is_part_of_the_launcher():
    # The first-run key prompt must accept a paste: its Edit menu and pasteable fields (launcher/ear/EditMenu.swift).
    swift = ROOT / "launcher" / "ear"
    assert (swift / "EditMenu.swift").exists()
    assert "PasteableSecureTextField" in (swift / "Packaged.swift").read_text()
    assert "EditMenu.install()" in (swift / "main.swift").read_text()


def _set_key(folder: pathlib.Path, key: str) -> subprocess.CompletedProcess:
    for name in ("set-key.sh", ".env.example"):
        shutil.copy(ROOT / name, folder / name)
    return subprocess.run(["bash", str(folder / "set-key.sh"), key], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(folder / "home")})


@pytest.mark.parametrize("half_built", [False, True])
def test_saving_the_key_works_before_anything_is_installed(tmp_path, half_built):
    """The README's source build runs it right after git clone, when there is nothing to check the key with."""
    if half_built:                                      # a .venv whose dependencies never arrived
        python = tmp_path / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("#!/bin/sh\nexit 1\n")
        python.chmod(0o755)
    key = "AIza" + "0" * 35
    done = _set_key(tmp_path, key)
    assert done.returncode == 0, done.stderr
    assert f"export GEMINI_API_KEY={key}" in (tmp_path / ".env").read_text()
    assert "not checked yet" in done.stdout


def test_saving_the_key_keeps_the_other_keys_of_the_installed_app(tmp_path):
    installed = tmp_path / "home/Library/Application Support/Mint/.env"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(b"GEMINI_API_KEY = old\nexport GEMINI_API_KEY_2=second\nNOTE=caf\xe9\nTELEGRAM_BOT_TOKEN=bot\n")
    key = "AIza" + "1" * 35
    done = _set_key(tmp_path, key)
    assert done.returncode == 0, done.stderr
    assert installed.read_bytes() == (f"export GEMINI_API_KEY={key}\nexport GEMINI_API_KEY_2=second\n".encode()
                                      + b"NOTE=caf\xe9\nTELEGRAM_BOT_TOKEN=bot\n")
    assert [file.name for file in installed.parent.iterdir()] == [".env"]
    assert installed.stat().st_mode & 0o777 == 0o600
