# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""HelixScreen (https://github.com/prestonbrown/helixscreen): pushraker's
settings on the printer's screen. Its screen plugin (screen/: main.lua,
manifest.json, ui/*.xml; first written by DIEHARDave, https://projects.die-hard.net)
goes into HelixScreen's plugins folder on the printer,
config/helixscreen/plugins/pushraker, through Moonraker's file API, only
when the user adds it (the printer's General tab: Add to the printer's
screen), and comes out the same way. A marker file says the copy is
pushraker's, so a folder put there by hand is left alone.

The component does the Moonraker part (endpoint screen); this says what to
copy."""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict
from xml.sax.saxutils import quoteattr

try:
    from pushraker.i18n import extension
    T = extension("helixscreen")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

log = logging.getLogger(__name__)

HELIX_DIR = "helixscreen"                       # in Moonraker's config root
TARGET = "helixscreen/plugins/pushraker"
MARKER = ".installed-by-pushraker"
SCREEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screen")


AGENT_LINE = b'local AGENT = "pushraker"'
TEXTS_LINE = b"local TEXTS = {}"
# main.lua's own texts: T("key", "the English"
RX_LUA = re.compile(r'\bT\("([a-z0-9_.-]+)",\s*"([^"\\]*)"')


def _lua(text: str) -> str:
    """A Lua string. Anything but plain characters by its number: a
    translation can't end the string, or be code."""
    return '"' + "".join(
        "\\%03d" % b if b < 32 or b == 127 or chr(b) in '"\\' else chr(b)
        for b in text.encode("utf-8")) + '"'


def _translated(out: Dict[str, bytes]) -> None:
    """The screen's texts in Pushraker's language, as they are when the
    plugin is put on the printer. In English nothing is changed."""
    look_up = T
    lua = RX_LUA.findall(out["main.lua"].decode("utf-8"))
    said = {k: look_up(k, en) for k, en in lua if look_up(k, en) != en}
    if said:
        table = "local TEXTS = {%s}" % ", ".join(
            f"[{_lua(k)}] = {_lua(v)}" for k, v in sorted(said.items()))
        out["main.lua"] = out["main.lua"].replace(
            TEXTS_LINE, table.encode("latin-1"), 1)
    # (a text, as each file has it)
    for name, was, now in (
            ("ui/pushraker__choose.xml", 'title="Choose"', T(
                "helixscreen.screen.xml.choose", "Choose")),
            ("ui/pushraker__page.xml", 'title="Notifications"', T(
                "helixscreen.screen.xml.title", "Notifications")),
            ("ui/pushraker__page.xml", 'text="Notifications"', T(
                "helixscreen.screen.xml.tab_events", "Notifications")),
            ("ui/pushraker__page.xml", 'text="General"', T(
                "helixscreen.screen.xml.tab_general", "General")),
            ("ui/pushraker__page.xml", 'text="Refresh"', T(
                "helixscreen.screen.xml.refresh", "Refresh")),
            ("ui/pushraker__tile.xml", 'text="Notifications"', T(
                "helixscreen.screen.xml.tile", "Notifications"))):
        attr = was.split("=", 1)[0]
        new = f"{attr}={quoteattr(now)}"
        if new != was and name in out:
            out[name] = out[name].replace(was.encode(), new.encode("utf-8"),
                                          1)
    _manifest(out)


def _manifest(out: Dict[str, bytes]) -> None:
    """The names HelixScreen shows in its own settings."""
    man = json.loads(out["manifest.json"].decode("utf-8"))
    was = json.dumps(man)
    man["description"] = T(
        "helixscreen.screen.description", "pushraker's settings on the "
        "printer screen: which notifications are sent and how loud, "
        "notifications on or off, and a test send. The push service, "
        "messages and custom notifications are set up on pushraker's web "
        "settings page.")
    man["widgets"][0]["description"] = T(
        "helixscreen.screen.tile", "Whether notifications are on and where "
        "they go; tap to change which are sent")
    man["settings"][0]["label"] = T(
        "helixscreen.screen.open", "Open the notification settings")
    if json.dumps(man) != was:
        out["manifest.json"] = json.dumps(
            man, ensure_ascii=False, indent=2).encode("utf-8")


def files(agent: str = "pushraker") -> Dict[str, bytes]:
    """The screen plugin's files, by path under TARGET, pointed at the
    pushraker adding it (`agent`: its name on Moonraker)."""
    out: Dict[str, bytes] = {}
    for d, _, names in os.walk(SCREEN):
        for n in sorted(names):
            if n.endswith((".pyc", ".tmp")) or n.startswith("."):
                continue
            path = os.path.join(d, n)
            with open(path, "rb") as f:
                out[os.path.relpath(path, SCREEN).replace(os.sep, "/")] = \
                    f.read()
    try:
        _translated(out)
    except Exception:
        # (never without the plugin for want of a translation)
        log.warning("[pushraker] HelixScreen's texts", exc_info=True)
    if agent != "pushraker":
        safe = "".join(c for c in agent if c.isalnum() or c in "-_")
        out["main.lua"] = out["main.lua"].replace(
            AGENT_LINE, b'local AGENT = "' + safe.encode() + b'"', 1)
    return out
