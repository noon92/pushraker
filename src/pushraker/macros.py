# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker's Klipper macros on a printer (the Moonraker connector's
pushraker.cfg, for a picture before the print head parks): whether they're
there, adding them and taking them out, all through Moonraker's file API,
so the same on the printer and standalone. Only ever from a button the
user pressed.

`client`: the connector's MoonrakerClient. `objects`: Klipper's object
list as pushraker last saw it (used when the printer can't be asked)."""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Optional, Sequence

from . import __version__, extensions

MACRO_FILE = "pushraker.cfg"
# A pattern, not the plain name: Klipper refuses to start on an include
# whose file is missing, but skips a pattern that matches nothing. The
# macros left behind or deleted by hand never keep Klipper from starting
INCLUDE = "[include pushraker.cf[g]]"
OLD_INCLUDE = f"[include {MACRO_FILE}]"     # before 0.5: replaced on add
INCLUDES = (INCLUDE, OLD_INCLUDE)
SAVE_CONFIG = "#*# <---------------------- SAVE_CONFIG"
# The file's first line once added here (the rest is the package's)
MACRO_HEAD = "# Added by pushraker"
# A macro of pushraker's own: Klipper has it when the macros are in
MACRO_OBJECT = "gcode_macro _NTFY_HOOKS"


RX_MACRO_VERSION = re.compile(r"^# pushraker macros version: (\d+)\s*$", re.M)


def macro_version(text: Optional[str]) -> int:
    """The macros' own version (its "# pushraker macros version: N"
    line); 0 for a copy from before they had one."""
    m = RX_MACRO_VERSION.search(text or "")
    return int(m.group(1)) if m else 0


def _body(text: str) -> str:
    """The macros without the header added with them."""
    return "\n".join(line for line in text.strip().splitlines()
                     if not line.startswith(MACRO_HEAD)).strip()


async def status(client: Any, objects: Sequence[str] = (),
                 model: str = "", own_only: bool = False
                 ) -> Dict[str, Any]:
    """own_only: Klipper's macros can only be Pushraker's own (a printer
    install whose firmware doesn't bring them): macros Klipper still has
    with no file are ones removed before Klipper restarted, not another
    copy, so adding them is safe."""
    # Not answering: nothing can be said about its macros (what Klipper
    # had when last seen isn't proof of anything now)
    connected = getattr(client, "connected", None)
    if connected is not None and not connected.is_set():
        raise RuntimeError("Can't reach the printer right now")
    with open(extensions.REGISTRY.macro_file(), encoding="utf-8") as f:
        ours = f.read()
    theirs = await client.fetch_text(
        "/server/files/config/" + MACRO_FILE)
    cfg = await client.fetch_text("/server/files/config/printer.cfg")
    included = bool(cfg) and any(
        line.strip().startswith(INCLUDES)
        for line in cfg.splitlines())
    # Klipper has them, not from the file added here: the printer's
    # own (paxx's U1 firmware, pushraker installed on the printer)
    try:
        objs = (await client.call("printer.objects.list")).get(
            "objects") or []
    except Exception:
        objs = list(objects)
    elsewhere = not own_only and MACRO_OBJECT in set(objs) \
        and not (theirs is not None and included)
    # Macros Klipper has that report through the console line (version
    # 2, pushraker 0.4.6 and newer: they have via_console); older ones
    # only reach a pushraker installed on the printer
    console = True
    if MACRO_OBJECT in set(objs):
        try:
            res = await client.call("printer.objects.query",
                                    {"objects": {MACRO_OBJECT: None}})
            have = ((res or {}).get("status") or {}).get(MACRO_OBJECT) or {}
            console = "via_console" in have
        except Exception:
            pass
    current = theirs is not None and _body(theirs) == _body(ours)
    mine, there = macro_version(ours), macro_version(theirs)
    # Not the same: older or newer by their versions (a copy without
    # one is older); the same version with other text, "different"
    compare = "" if theirs is None or current else (
        "older" if there < mine else "newer" if there > mine
        else "different")
    return {"model": model, "file": theirs is not None,
            "current": current, "compare": compare,
            "version": mine, "printer_version": there,
            "included": included, "printer_cfg": cfg is not None,
            "elsewhere": elsewhere,
        "console": console,
        # A pushraker installed on the printer too (it holds the remote
        # method): it shares these macros
        "printer_pushraker": "pushraker" in getattr(client, "remote_taken",
                                                    ()),
            "macros": ours, "include": INCLUDE}


async def install(client: Any, objects: Sequence[str] = (),
                  model: str = "", own_only: bool = False) -> Dict[str, Any]:
    """Put pushraker.cfg in the printer's config folder and include it
    from printer.cfg (before SAVE_CONFIG's block). Only ever called
    from the button the user pressed after reading what it adds."""
    with open(extensions.REGISTRY.macro_file(), encoding="utf-8") as f:
        ours = f.read()
    st = await status(client, objects, model, own_only)
    if st["elsewhere"]:
        # Never a second copy: Klipper would run whichever came last
        raise RuntimeError("This printer already has Pushraker's macros "
                           "(its firmware's, or Pushraker installed on "
                           "it): nothing added")
    cfg = await client.fetch_text("/server/files/config/printer.cfg")
    if cfg is None:
        raise RuntimeError("Couldn't read printer.cfg")
    # An older copy is replaced whole; the header says what added it
    head = (f"{MACRO_HEAD} {__version__} on "
            f"{time.strftime('%Y-%m-%d %H:%M')}. Remove them from "
            "pushraker's page.\n")
    await client.upload("config", MACRO_FILE, (head + ours).encode())
    if any(line.strip().startswith(OLD_INCLUDE) for line in
           cfg.splitlines()):
        # The plain include from before: the pattern instead
        cfg = "".join(INCLUDE + "\n" if line.strip().startswith(OLD_INCLUDE)
                      else line for line in cfg.splitlines(keepends=True))
        await client.upload("config", "printer.cfg", cfg.encode())
    if not any(line.strip().startswith(INCLUDES)
               for line in cfg.splitlines()):
        i = cfg.find(SAVE_CONFIG)
        add = f"\n# pushraker's macros (added from pushraker, "\
              f"{time.strftime('%Y-%m-%d')})\n{INCLUDE}\n"
        cfg = (cfg[:i].rstrip("\n") + "\n" + add + "\n" + cfg[i:]) \
            if i >= 0 else cfg.rstrip("\n") + "\n" + add
        await client.upload("config", "printer.cfg", cfg.encode())
    return await status(client, objects, model, own_only)


async def remove(client: Any, objects: Sequence[str] = (),
                 model: str = "", own_only: bool = False) -> Dict[str, Any]:
    """Undo macro_install: the include line (and the comment above it)
    out of printer.cfg, then the file. Only from the user's button."""
    cfg = await client.fetch_text("/server/files/config/printer.cfg")
    if cfg is None:
        raise RuntimeError("Couldn't read printer.cfg")
    lines = cfg.splitlines(keepends=True)
    drop = set()
    for i, line in enumerate(lines):
        if not line.strip().startswith(INCLUDES):
            continue
        drop.add(i)
        j = i - 1
        if j >= 0 and lines[j].startswith("# pushraker's macros"):
            drop.add(j)
            # and the blank lines install put around them
            if j - 1 >= 0 and not lines[j - 1].strip():
                drop.add(j - 1)
            if i + 1 < len(lines) and not lines[i + 1].strip():
                drop.add(i + 1)
    new = "".join(x for k, x in enumerate(lines) if k not in drop)
    if new != cfg:
        await client.upload("config", "printer.cfg", new.encode())
    if await client.fetch_text("/server/files/config/" + MACRO_FILE) \
            is not None:
        await client.http_json(
            "DELETE", "/server/files/config/" + MACRO_FILE)
    return await status(client, objects, model, own_only)
