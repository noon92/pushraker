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

import os
from typing import Dict

HELIX_DIR = "helixscreen"                       # in Moonraker's config root
TARGET = "helixscreen/plugins/pushraker"
MARKER = ".installed-by-pushraker"
SCREEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screen")


AGENT_LINE = b'local AGENT = "pushraker"'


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
    if agent != "pushraker":
        safe = "".join(c for c in agent if c.isalnum() or c in "-_")
        out["main.lua"] = out["main.lua"].replace(
            AGENT_LINE, b'local AGENT = "' + safe.encode() + b'"', 1)
    return out
