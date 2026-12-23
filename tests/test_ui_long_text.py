# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Long words and long sentences in Mint's windows: nothing is silently cut off."""
from __future__ import annotations

import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("AppKit", allow_module_level=True)

import AppKit  # noqa: E402

FILE = "Opening Quarterly_planning_document_revised_by_Alex_and_Sam_really_final_version_two_for_Acme.docx"
HINDI = "मैंने वह तिमाही योजना वाला दस्तावेज़ ढूँढ लिया है जिसके बारे में आपने पूछा था, साथ में तीन पुराने मसौदे भी हैं।"


def test_every_chat_row_is_tall_enough_for_its_words():
    from mint.ui import chat
    panel = chat.ChatPanel(lambda *a: None, lambda: None)
    panel._doc = chat._Flipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 10))
    panel._scroll = AppKit.NSScrollView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, chat.W, 200))
    panel._scroll.setDocumentView_(panel._doc)
    panel._empty = AppKit.NSTextField.labelWithString_("")
    for kind in ("action", "fail", "note", "mint", "user"):
        for text in (FILE, HINDI, FILE + " " + HINDI):
            label = panel._add(kind, text)["label"]
            width, height = label.frame().size.width, label.frame().size.height
            need = label.cell().cellSizeForBounds_(AppKit.NSMakeRect(0, 0, width, 10000)).height
            assert height >= need, (kind, text[:20], height, need)


def test_a_toast_that_cannot_show_it_all_says_so_with_an_ellipsis():
    from mint.ui import file_toast
    view = file_toast.ToastView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, file_toast.W, 64))
    view.configure("failed", (HINDI + " ") * 3, (FILE + " ") * 3, dark=False)
    fields = [v for v in view.subviews() if isinstance(v, AppKit.NSTextField)]
    assert len(fields) == 2 and all(f.cell().truncatesLastVisibleLine() for f in fields)


def test_the_order_sheets_title_fits_beside_its_sort_buttons(tmp_path):
    from mint.ui import file_order
    for name in ("Make", "Merge"):
        suffix = ".png" if name == "Make" else ".pdf"
        sheet = file_order.OrderSheet()
        sheet.build([tmp_path / f"{i}{suffix}" for i in range(120)])
        label = sheet.title_label
        assert label.fittingSize().width <= label.frame().size.width, label.stringValue()
