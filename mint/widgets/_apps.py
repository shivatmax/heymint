# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""A widget for every Mint app that is installed, without a line of code in the app: its commands (app.json) as buttons."""

from __future__ import annotations

from mint.widgets import kit


class AppWidget(kit.Widget):
    group = "Mint apps"
    sizes = ("2x1", "1x1", "1x2", "2x2")

    def __init__(self, app) -> None:
        self.app = app
        self.id, self.title, self.about, self.symbol = f"app:{app.id}", app.name, app.about, app.symbol
        self.tint = "#%02x%02x%02x" % tuple(max(0, min(255, round(c * 255))) for c in app.tint)
        if len(app.commands) > 1:
            self.options = (kit.several("which", "Buttons", tuple(app.commands), [key for key, _ in app.commands][:4]),)

    def read(self, chosen):
        from mint.tools import mint_apps
        return {"on": mint_apps.is_on(self.app.id)}

    def sample(self):
        return {"on": True}

    def card(self, state, size, chosen):
        if state and not state["on"]:
            return kit.message(f"{self.app.name} is off.", "Turn it on", "turn_on")
        keys = chosen.get("which") or [key for key, _ in self.app.commands]
        titles = dict(self.app.commands)
        shown = [key for key in keys if key in titles][:1 if size == (1, 1) else 8]
        return kit.grid(*(kit.button("command", titles[key], self.app.symbol if len(shown) == 1 else "", value=key, tint=self.tint, tip=titles[key])
                          for key in shown), cols=1 if size.w == 1 else 0)

    def do(self, action, value, chosen):
        from mint.tools import mint_apps
        if action == "turn_on":
            mint_apps.turn(self.app.id, True)
            return None
        return kit.went_wrong(mint_apps.control(str(value), self.app.name))


def get(ident: str) -> kit.Widget | None:
    from mint.tools import mint_apps
    app = mint_apps.get(ident)
    return AppWidget(app) if app is not None and app.commands else None


def every() -> list:
    from mint.tools import mint_apps
    return [AppWidget(app) for app in mint_apps.installed().values() if app.commands]
