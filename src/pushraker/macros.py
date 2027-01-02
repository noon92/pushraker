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

import asyncio
import fnmatch
import hashlib
import logging
import re
import time
from typing import Any, Dict, Optional, Sequence

from . import __version__, extensions, wholefile

MACRO_FILE = "pushraker.cfg"
# A pattern, not the plain name: Klipper refuses to start on an include
# whose file is missing, but skips a pattern that matches nothing. The
# macros left behind or deleted by hand never keep Klipper from starting
INCLUDE = "[include pushraker.cf?]"
# Replaced on add: the plain one (before 0.5), and one with a "]" in it,
# which Klipper on Python 3.9 or older reads only up to there and skips
OLD_INCLUDE = (f"[include {MACRO_FILE}]", "[include pushraker.cf[g]]")
INCLUDES = (INCLUDE,) + OLD_INCLUDE
# ...but the plain names on a printer whose own way of saving the
# configuration takes a pattern for a file's name (Printer.plain_include:
# Creality's CXSAVE_CONFIG says "Unable to parse existing config on
# SAVE_CONFIG", in the middle of its START_PRINT, and the print ends). A
# file that is missing then is put back (heal)
INCLUDE_PLAIN = f"[include {MACRO_FILE}]"
SAVE_CONFIG = "#*# <---------------------- SAVE_CONFIG"
# The file's first line once added here (the rest is the package's)
MACRO_HEAD = "# Added by pushraker"
# A macro of pushraker's own: Klipper has it when the macros are in
MACRO_OBJECT = "gcode_macro _PUSHRAKER_HOOKS"
# ...and by its name before version 8 of them: a printer that still has
# those goes on working with them
OLD_MACRO_OBJECT = "gcode_macro _NTFY_HOOKS"
MACRO_OBJECTS = (MACRO_OBJECT, OLD_MACRO_OBJECT)
# What removing the macros leaves: the ones a user's own macros call,
# doing nothing (the names before version 8 are gone: Klipper says "Unknown
# command" for a line that still calls one, and carries on)
# (always main's: the file stays on the printer longer than this version)
BY_HAND = extensions.DOCS_MAIN + "docs/guide.md#removing-by-hand"
STUB_HEAD = "# Pushraker's macros, removed"
# One more in them that nothing calls: Klipper has it once it runs the
# stand-ins. Without it, the macros Klipper has are the removed ones still,
# until it restarts (_not_restarted)
STUB_OBJECT = "gcode_macro _PUSHRAKER_REMOVED"
STUB = f"""{STUB_HEAD}: these do nothing, so your own macros that
# still call them keep working. To remove these as well, while nothing is
# printing, in this order:
#   1. In your own macros and in your slicer's G-code, delete every line
#      that starts with _PUSHRAKER_.
#   2. In printer.cfg, delete the lines that include pushraker.cfg and
#      pushraker_wrap.conf (their names there can end in "cf?" and "con?")
#      and the comments right above them.
#   3. Delete the files pushraker.cfg, pushraker_wrap.conf and
#      printer.cfg.pushraker-(date), beside printer.cfg.
#   4. Restart Klipper.
# More: {BY_HAND}

[{STUB_OBJECT}]
gcode:
    {{% set nothing = 0 %}}

[gcode_macro _PUSHRAKER_PRINT_END]
gcode:
    {{% set nothing = 0 %}}

[gcode_macro _PUSHRAKER_CANCEL_PRINT]
gcode:
    {{% set nothing = 0 %}}

[gcode_macro _PUSHRAKER_PAUSE_REASON]
gcode:
    {{% set nothing = 0 %}}
"""

# ...and where a printer plugin (Zmod's, Kiln OS's, Bespok3d) brings the
# macros as well: nothing in it, or it would replace the plugin's
STUB_NONE = f"""{STUB_HEAD} from here: the ones that came with the printer
# plugin go on working. To remove this file: first delete the line in
# printer.cfg that includes it, with the comments right above it, then this
# file, then restart Klipper.
"""

# Every version of the macros there has been (_body's SHA-256), newest
# first; a new one is added here (the tests say so). A copy that is one of
# these is as Pushraker wrote it: "Keep macros up to date" replaces it. Any
# other was edited by its owner, or is newer: left alone
KNOWN = frozenset((
    "61ac66cf9f938fa5b8ab667919bf52514be90e9d80af181e1e3c72485b44fac2",
    "af5e3df2a25c06174c8812248ac92ea601db872241ca4fc2a08502f42138121f",
    "420c2320a0e3f03d44a071d71d6b338339561a3c07c4a23a0f2be7ed2966ca92",
    "36535370a6d9676ecee95aa7b011bd3eb3877fc6b572ac359c23825eedf274ec",
    "8e884b090152ae7039ffd7a35da37cb7cf3afa8a7d80965fd71588a2727106b5",
    "ba063a0e3bf136f4473d4c174c867fba15c85970edb4637544170e36f2979721",
    "1718aa69c1c47de2abf22330e2d7977c3fcc53fac6c97a2480ee824fd332c7a4",
    "6d941978b1180acad579f1d07df559da995516127dec944f8a5c605b13c58ba2",
    "9a381b590261f682fbb8d8bbf19f799ae1e0a2bd220979839a83dcd3823de989",
    "e5d7c5ad2a592f946aef024789f78201365e855205cf37ccf339f52727057f1e",
    "00f1298517569dceae0d109b7939583a46ccfcefa533ac5eedbd8853c70f990d",
    "6d3ea33ca2ce21b094155b15f4b0a77e5353b68c1d3b3cd25b7c57bbdd18b9e9",
    "fdf5887e7a5de1a90a274f72ebef904b608cdb11b454caf46e76fc6244ed20f1",
    "8e06e52ccb3943c3bd5fae2804f6fa85158062392c04065dd70765f91183270b",
    "61c4d75a263056813703d188f179de65b25607f18d71f1f4f5f6f48757f85347",
    "52e4a3cd037ec0f93e653afa6e72b242e77e30ab9fa9808876efb315e5d6d5b7",
    "2f97db022e3e2668452844ab81daf1067abcbda01b6970101c90c8413c780c6d",
))

# The wrappers: a second file, written for each printer's own macros, so
# nobody has to put the hooks into PRINT_END and CANCEL_PRINT by hand. A
# section whose name differs from the printer's macro only in case
# ([gcode_macro print_end] beside [gcode_macro PRINT_END]) is another
# section to Klipper and the same command: with rename_existing it takes
# the command over when Klipper connects, runs the hook, then the
# printer's own macro with what it was called with. The printer's macro,
# its variables and its own rename_existing are as they were. (Proved by
# running Klipper itself: docs/porting-guide.md, "The wrappers".)
# (not .cfg: an owner's [include *.cfg] would read it early as well, and a
# section read twice counts where it was read first)
WRAP_FILE = "pushraker_wrap.conf"
# Its own line, the last in printer.cfg: a macro with a rename_existing of
# its own (CANCEL_PRINT, mostly) takes the command over in the order
# Klipper reads them, and the hook has to be the outermost, or it runs
# after the head has parked. A pattern, like INCLUDE
WRAP_INCLUDE = "[include pushraker_wrap.con?]"
WRAP_INCLUDE_PLAIN = f"[include {WRAP_FILE}]"
WRAP_INCLUDES = (WRAP_INCLUDE, WRAP_INCLUDE_PLAIN)


def _plain(client: Any) -> bool:
    return bool(getattr(client, "plain_include", False))


def _wrong(client: Any) -> tuple:
    """The includes of the macros that this printer's isn't."""
    right = INCLUDE_PLAIN if _plain(client) else INCLUDE
    return tuple(x for x in INCLUDES if x != right)


def _righted(client: Any, cfg: str) -> str:
    """printer.cfg with the macros' include as this printer needs it."""
    right = INCLUDE_PLAIN if _plain(client) else INCLUDE
    return "".join(right + "\n" if line.strip().startswith(_wrong(client))
                   else line for line in cfg.splitlines(keepends=True))


# Above it, for an owner who deleted a wrapped macro while no Pushraker
# was there to mend it (heal): Klipper's words then, and the way out
WRAP_NOTE = ("# Pushraker's wrappers: keep this line the last one. If "
             "Klipper ever says\n"
             "# \"Existing command ... not found in gcode_macro rename\", "
             "delete this line.\n"
             "# To remove Pushraker: the top of pushraker.cfg says how.")
WRAP_HEAD = "# Pushraker's wrappers"
WRAP_VERSION = 1
# The commands wrapped where a printer has a macro for them, and the hook
# each runs first
WRAPPED = {"PRINT_END": "_PUSHRAKER_PRINT_END",
           "END_PRINT": "_PUSHRAKER_PRINT_END",
           "CANCEL_PRINT": "_PUSHRAKER_CANCEL_PRINT"}
# What the printer's own macro is called once wrapped
RENAMED = "_PUSHRAKER_WRAPPED_"
# No wrappers (Remove macros, or a printer with nothing to wrap): the file
# stays, with only this
WRAP_NONE = f"""{WRAP_HEAD}: none. This printer has no macros of its own
# that Pushraker runs before (PRINT_END, END_PRINT, CANCEL_PRINT), or
# Pushraker's macros were removed. To remove this file: first delete the line
# in printer.cfg that includes it, with the comments right above it, then
# this file, then restart Klipper.
"""
# Klipper's words when a wrapped macro is gone (Creality's Klipper puts
# them inside a JSON text): it doesn't start until the wrapper is gone too
RX_GONE = re.compile(
    r"Existing command '(\w+)' not found in gcode_macro rename")


def wrapper(section: str, command: str) -> str:
    """One wrapper: [gcode_macro <section>], for the printer's own macro
    of the command (its name in other case). Nothing in it can fail before
    the printer's macro runs: no value of the printer is read but whether
    the hook is there (with pushraker.cfg gone, only the printer's macro
    runs)."""
    hook = WRAPPED[command]
    return f"""
[gcode_macro {section}]
description: Pushraker: a picture, then this printer's {command}
rename_existing: {RENAMED}{command}
gcode:
    {{% if "gcode_macro {hook}" in printer %}}
    {hook}
    {{% endif %}}
    {RENAMED}{command} {{rawparams}}
"""


def wrap_text(wraps: Sequence[Sequence[str]]) -> str:
    """The wrappers' file for (section, command) pairs."""
    if not wraps:
        return WRAP_NONE
    return f"""{WRAP_HEAD}: written by Pushraker for this printer's own
# macros, which stay as they are. Each section below takes over one
# command (its name is the macro's, in other case), runs Pushraker's hook
# for a picture before the print head parks, then the printer's macro
# itself. Written again when the printer's macros change.
#
# To remove them: Remove macros, on Pushraker's page. By hand, while nothing
# is printing: delete the line that includes this file in printer.cfg
# ([include pushraker_wrap.con?], or its whole name) and the comments right
# above it, then this file, then restart Klipper. With pushraker.cfg still
# there, Pushraker writes both again: the top of that file says how to remove
# everything.
#
# pushraker wrappers version: {WRAP_VERSION}
""" + "".join(wrapper(s, c) for s, c in wraps)


RX_WRAP_SECTION = re.compile(r"^\[gcode_macro (\w+)\]\s*$", re.M)


def wrapped_in(text: Optional[str]) -> Optional[list]:
    """The (section, command) pairs of a wrappers' file as Pushraker wrote
    it; None for one its owner changed (left alone), [] for none."""
    if not text or not text.strip():
        return []
    pairs = [(s, s.upper()) for s in RX_WRAP_SECTION.findall(text)]
    if any(c not in WRAPPED for _, c in pairs) or \
            _wrap_body(text) != _wrap_body(wrap_text(pairs)):
        return None
    return pairs


def _wrap_body(text: str) -> str:
    """A wrappers' file without its comments (their words may change)."""
    return "\n".join(line.rstrip() for line in text.splitlines()
                     if line.strip() and not line.startswith("#"))


def _macro_names(config: Dict[str, Any]) -> list:
    return [k.split()[1] for k in config
            if k.lower().startswith("gcode_macro ") and len(k.split()) == 2]


def _is_wrapper(options: Any) -> bool:
    return str((options or {}).get("rename_existing") or "").startswith(
        RENAMED)


def hooks_in(objects: Sequence[str]) -> str:
    """Pushraker's macros among Klipper's objects, by either name; ""."""
    have = set(objects)
    return next((o for o in MACRO_OBJECTS if o in have), "")


def _calls(cancel: bool, text: str, config: Dict[str, Any],
           new: bool) -> bool:
    """Whether a macro's text runs the hook: by its name, or by one from
    before version 8 where Klipper still has those and they stay (new: this
    version's macros are in, or about to be)."""
    if RX_CALLS[cancel].search(text):
        return True
    m = None if new else RX_OLD_CALLS[cancel].search(text)
    return bool(m) and any(k.lower() == "gcode_macro " + m.group(1).lower()
                           for k in config)


def wants(config: Dict[str, Any], new: bool = False) -> list:
    """The wrappers a printer should have, by the configuration Klipper
    runs (configfile's "config": every section as written): one for each
    command in WRAPPED the printer has a macro of its own for, unless that
    macro runs the hook itself already (new: see _calls). In WRAPPED's
    order."""
    names = _macro_names(config)
    theirs = [n for n in names
              if not _is_wrapper(config.get("gcode_macro " + n))]
    out = []
    for i, command in enumerate(WRAPPED):
        own = [n for n in theirs if n.upper() == command]
        if not own or any(_calls(i > 1, str(
                (config.get("gcode_macro " + n) or {}).get("gcode") or ""),
                config, new) for n in own):
            continue
        # The same name in other case: the one Klipper has now where
        # that's still free, so nothing changes without a reason
        now = [n for n in names if n.upper() == command and n not in own]
        free = [s for s in now + [command.lower(), command,
                                  command.capitalize(), command.title()]
                if s not in own]
        out.append((free[0], command))
    return out


def uncovered(config: Dict[str, Any], wraps: Sequence[Sequence[str]],
              new: bool = False) -> list:
    """What still has no hook once `wraps` are in: "end" when the printer
    has no PRINT_END or END_PRINT macro at all and nothing else of its own
    runs the hook (the slicer's end G-code does the parking then: only its
    owner can put the hook there). A printer without a CANCEL_PRINT macro
    has Klipper's own, which doesn't park: nothing missing."""
    theirs = [str((v or {}).get("gcode") or "") for k, v in config.items()
              if k.lower().startswith("gcode_macro ")
              and not RX_OWN_MACRO.match(k) and not _is_wrapper(v)]
    if any(c != "CANCEL_PRINT" for _, c in wraps) or \
            any(_calls(False, t, config, new) for t in theirs):
        return []
    return ["end"]


RX_INCLUDE = re.compile(r"\[include\s+([^\s\]][^\]]*)\]")


def _loads(line: str) -> bool:
    """Whether a line of printer.cfg includes the macros' file: as
    Pushraker writes it, or as an owner may have ([include ./pushraker.cfg],
    [include pushraker*.cfg])."""
    line = line.strip()
    if line.startswith(INCLUDES):
        return True
    m = RX_INCLUDE.match(line)
    return bool(m) and fnmatch.fnmatchcase(
        MACRO_FILE, re.sub(r"^\./", "", m.group(1).strip()))


def left_alone(text: str, ours: str, keep_up: bool = True) -> str:
    """Why the macros on a printer (text) aren't replaced with this
    version's (ours) when Pushraker is set up again over them: "current",
    "removed" (Remove macros), "edited" (or newer), or "off" (an older
    version, with Keep macros up to date off). "": they are replaced."""
    if is_stub(text):
        return "removed"
    if _body(text) == _body(ours):
        return "current"
    if hashlib.sha256(_body(text).encode(
            "utf-8", "surrogateescape")).hexdigest() not in KNOWN:
        return "edited"
    return "" if keep_up else "off"


def forget(printer: str) -> None:
    """A printer removed: its notes in macros.json
    (component._macros_note)."""
    reg = extensions.REGISTRY
    with reg._lock:
        have = reg._read_json("macros.json", {})
        left = {k: v for k, v in have.items() if k not in (
            printer, f"{printer}:failed", f"{printer}:kept")}
        if left != have:
            reg._write_json("macros.json", left)


def is_stub(text: Optional[str]) -> bool:
    return (text or "").startswith(STUB_HEAD)


async def _not_restarted(client: Any, stub: str, objs: Sequence[str]) -> bool:
    """Whether Klipper, which has Pushraker's macros, still has the removed
    ones: the stand-ins (stub, the file's text) are there and it hasn't
    restarted since. Told by the printer itself, as whoever removed them may
    be gone: the printer removed from Pushraker and added again, Pushraker
    restarted, or another Pushraker."""
    if "[gcode_macro" not in stub:
        return False            # (STUB_NONE: a printer plugin's go on)
    if f"[{STUB_OBJECT}]" in stub:
        return STUB_OBJECT not in objs
    # Stand-ins an earlier version left: by what Klipper runs (not known
    # under a print: then taken as another copy)
    config = await klipper_config(client)
    return config is not None and not any(
        "set nothing = 0" in str((v or {}).get("gcode") or "")
        for k, v in config.items() if RX_OWN_MACRO.match(k))


RX_MACRO_VERSION = re.compile(r"^# pushraker macros version: (\d+)\s*$", re.M)


def macro_version(text: Optional[str]) -> int:
    """The macros' own version (its "# pushraker macros version: N"
    line); 0 for a copy from before they had one."""
    m = RX_MACRO_VERSION.search(text or "")
    return int(m.group(1)) if m else 0


def running_version(have: Optional[Dict[str, Any]]) -> Optional[int]:
    """The version of the macros Klipper runs, by MACRO_OBJECTS' status: 0
    for one from before version 3, None when Klipper has none."""
    if not have:
        return None
    try:
        return int(have.get("version") or 0)
    except (TypeError, ValueError):
        return 0


async def running(client: Any) -> Optional[int]:
    return running_version(await _hooks(client))


async def _hooks(client: Any) -> Dict[str, Any]:
    """The macros' own variables, as Klipper has them ({}: none). The
    newest copy's when it has two: an older one beside Pushraker's own (a
    firmware's) stays, and is no reason to wait for an update."""
    res = await client.call("printer.objects.query",
                            {"objects": dict.fromkeys(MACRO_OBJECTS)})
    st = (res or {}).get("status") or {}
    return max((st[o] for o in MACRO_OBJECTS if st.get(o)),
               key=lambda have: running_version(have) or 0, default={})


# Klipper's words for a configuration it can't start with name the macro,
# or the file
RX_BLAMES = re.compile(
    r"pushraker\.cf|\b_PUSHRAKER_|_PUSHRAKER\b|\b_NTFY_|_NTFY\b", re.I)


def blamed(info: Optional[Dict[str, Any]]) -> str:
    """What Klipper says (printer.info), when it couldn't start and the
    macros are why; else ""."""
    said = str((info or {}).get("state_message") or "")
    if (info or {}).get("state") != "error" or not RX_BLAMES.search(said):
        return ""
    return said.strip().splitlines()[0].strip()


def blamed_line(info: Optional[Dict[str, Any]]) -> str:
    """Klipper's own words for why it can't start: their first line."""
    said = str((info or {}).get("state_message") or "").strip()
    return said.splitlines()[0].strip() if said else ""


def wrapping(config: Dict[str, Any]) -> list:
    """The commands Klipper runs a wrapper for now, by its
    configuration."""
    return [k.split()[1].upper() for k, v in config.items()
            if k.lower().startswith("gcode_macro ") and len(k.split()) == 2
            and _is_wrapper(v)]


async def _file_there(client: Any, name: str) -> Optional[str]:
    """A file of the config folder as text; None only where the printer
    says that there is none. No answer, or any other one, raises: what
    follows would write over an owner's file, or give up on Klipper."""
    path = "/server/files/config/" + name
    if not hasattr(client, "fetch"):        # (an earlier connector's)
        return await client.fetch_text(path)
    try:
        status, text = await client.fetch(path)
    except Exception as e:
        raise RuntimeError(f"Couldn't read {name}: {e}") from e
    if status not in (200, 404):
        raise RuntimeError(f"Couldn't read {name}: HTTP {status}")
    return text if status == 200 else None


async def put_back(client: Any, text: str, new: str) -> bool:
    """The macros from before an update, in place of the new ones (not of
    anything else: then False). Their include is as it was."""
    theirs = await _file_there(client, MACRO_FILE)
    if theirs is None or _body(theirs) != _body(new):
        return False
    await wholefile.put(client, MACRO_FILE, text.encode(), must=True)
    return True


def _body(text: str) -> str:
    """The macros without the header added with them."""
    return "\n".join(line for line in text.strip().splitlines()
                     if not line.startswith(MACRO_HEAD)).strip()


async def _printer_cfg(client: Any) -> Optional[str]:
    """printer.cfg as text, None when it can't be read. Bytes that aren't
    UTF-8 (a ° typed in Latin-1, a maker's comments in GBK) are kept as
    they are (_write_cfg puts them back)."""
    path = "/server/files/config/printer.cfg"
    if hasattr(client, "fetch_bytes"):
        raw = await client.fetch_bytes(path)
        return None if raw is None else raw.decode("utf-8",
                                                   "surrogateescape")
    # An earlier version's connector: only as text, which has lost them
    text = await client.fetch_text(path)
    return None if text is None or "\ufffd" in text else text


async def _write_cfg(client: Any, text: str, was: str) -> None:
    """printer.cfg changed from `was`: whole or not at all, with a copy from
    before beside it (wholefile.put, which raises what the user is told)."""
    await wholefile.put(client, "printer.cfg",
                        text.encode("utf-8", "surrogateescape"),
                        was=was.encode("utf-8", "surrogateescape"),
                        copy=True)


# What an owner's own macros call for the picture: at a print's end, at a
# cancel
RX_CALLS = (
    re.compile(r"^[ \t]*(_PUSHRAKER_PRINT_END|_PRINT_END_PUSHRAKER)\b",
               re.I | re.M),
    re.compile(r"^[ \t]*(_PUSHRAKER_CANCEL_PRINT|_CANCEL_PRINT_PUSHRAKER)\b",
               re.I | re.M))
# ...by the names before version 8 (_calls)
RX_OLD_CALLS = (re.compile(r"^[ \t]*(_PRINT_END_NTFY)\b", re.I | re.M),
                re.compile(r"^[ \t]*(_CANCEL_PRINT_NTFY)\b", re.I | re.M))
RX_OWN_MACRO = re.compile(
    r"gcode_macro (_pushraker_|\w+_pushraker$|_ntfy_|\w+_ntfy$)", re.I)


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
    stub, left = is_stub(theirs), theirs
    if stub:
        theirs = None           # removed: nothing of Pushraker's to keep
    cfg = await _printer_cfg(client)
    loads = bool(cfg) and any(_loads(line) for line in cfg.splitlines())
    included = not stub and loads
    # Klipper has them, not from the file added here: the printer's
    # own (paxx's U1 firmware, pushraker installed on the printer)
    try:
        objs = (await client.call("printer.objects.list")).get(
            "objects") or []
    except Exception:
        objs = list(objects)
    # ...unless Pushraker removed its own and Klipper hasn't restarted
    # since: Klipper still has those, and they're not another copy
    removed = bool(getattr(client, "macros_removed", False))
    elsewhere = not own_only and not removed \
        and bool(hooks_in(objs)) \
        and not (theirs is not None and included) \
        and not (stub and loads
                 and await _not_restarted(client, left, objs))
    # Macros Klipper has that report through the console line (version
    # 2, pushraker 0.4.6 and newer: they have via_console); older ones
    # only reach a pushraker installed on the printer
    console, running = True, None
    if hooks_in(objs):
        try:
            have = await _hooks(client)
            console = "via_console" in have
            running = running_version(have)
        except Exception:
            pass
    # In a file Klipper has skipped: Replace writes the include that works
    old_include = included and not hooks_in(objs) and any(
        line.strip().startswith(_wrong(client))
        for line in (cfg or "").splitlines())
    current = theirs is not None and _body(theirs) == _body(ours)
    wraps = None if stub else wrapped_in(
        await client.fetch_text("/server/files/config/" + WRAP_FILE))
    mine, there = macro_version(ours), macro_version(theirs)
    # Not the same: older or newer by their versions (a copy without
    # one is older); the same version with other text, "different"
    compare = "" if theirs is None or current else (
        "older" if there < mine else "newer" if there > mine
        else "different")
    outdated = theirs is not None and not current and included \
        and not elsewhere and hashlib.sha256(
            _body(theirs).encode()).hexdigest() in KNOWN
    return {"model": model, "file": theirs is not None,
            # An earlier version, unedited: brought up by itself
            "outdated": outdated,
            "current": current, "compare": compare,
            "version": mine, "printer_version": there,
            "included": included, "old_include": old_include,
            "printer_cfg": cfg is not None,
            "elsewhere": elsewhere,
        # Klipper has them now (not only the file: a restart since)
        "loaded": bool(hooks_in(objs)),
        # The version it has (0: from before 3, which don't say), None:
        # not known. Lower than the file's until Klipper restarts
        "running": running,
        "console": console,
        # A pushraker installed on the printer too (it holds the remote
        # method): it shares these macros
        "printer_pushraker": "pushraker" in getattr(client, "remote_taken",
                                                    ()),
            "macros": ours,
            "include": INCLUDE_PLAIN if _plain(client) else INCLUDE, "stub": stub,
            # The printer's own macros Pushraker runs before, by the
            # wrappers' file ([]: none; None: its owner changed the file)
            "wraps": None if wraps is None else [c for _, c in wraps],
            "wrap_included": bool(cfg) and any(
                line.strip() in WRAP_INCLUDES for line in cfg.splitlines())}


async def klipper_config(client: Any) -> Optional[Dict[str, Any]]:
    """The configuration Klipper runs, every section as written
    (configfile's "config"). None: not known, or printing (the whole
    configuration is a lot for a small printer; nothing is changed under
    a print anyway)."""
    try:
        if await printing(client):
            return None
        res = await client.call("printer.objects.query",
                                {"objects": {"configfile": ["config"]}})
        config = res["status"]["configfile"]["config"]
        return config if isinstance(config, dict) and config else None
    except Exception:
        return None


def _wrap_last(cfg: str, include: str = WRAP_INCLUDE) -> str:
    """printer.cfg with the wrappers' include as its last line (before
    SAVE_CONFIG's block); as it was when it is that already."""
    i = cfg.find(SAVE_CONFIG)
    head, tail = (cfg[:i], cfg[i:]) if i >= 0 else (cfg, "")
    real = [line.strip() for line in head.splitlines()
            if line.strip() and not line.strip().startswith(("#", ";"))]
    if real and real[-1] == include and \
            sum(x in WRAP_INCLUDES for x in real) == 1:
        return cfg
    kept = [line for line in head.splitlines(keepends=True)
            if line.strip() not in (*WRAP_INCLUDES,
                                    *WRAP_NOTE.splitlines())]
    head = "".join(kept).rstrip("\n") + "\n"
    return head + f"\n{WRAP_NOTE}\n{include}\n" + (
        "\n" + tail if tail else "")


async def wrap_sync(client: Any, config: Optional[Dict[str, Any]],
                    only: Optional[Sequence[Sequence[str]]] = None,
                    must: bool = False, new: bool = False
                    ) -> Optional[list]:
    """The wrappers' file and its include brought to what the printer's
    configuration (klipper_config) asks for; `only`: to exactly these
    pairs. `must`: only the file, on a full disk too (heal). `new`: see
    _calls. Returns the pairs in the file afterwards; None when the file is
    left alone (its owner changed it). Nothing is written that is there
    already. In effect when Klipper restarts."""
    theirs = await _file_there(client, WRAP_FILE)
    have = wrapped_in(theirs)
    if have is None:
        return None
    want = list(only) if only is not None else \
        have if config is None else wants(config, new)
    text = wrap_text(want)
    if (theirs is not None or want) and (
            theirs is None or _wrap_body(theirs) != _wrap_body(text)
            or (not want and theirs.strip() != WRAP_NONE.strip())):
        await wholefile.put(client, WRAP_FILE, text.encode(), must=must)
    if want and not must:
        cfg = await _printer_cfg(client)
        if cfg is None:
            raise RuntimeError("Couldn't read printer.cfg")
        last = _righted(client, _wrap_last(
            cfg, WRAP_INCLUDE_PLAIN if _plain(client) else WRAP_INCLUDE))
        if last != cfg:
            await _write_cfg(client, last, cfg)
    elif _plain(client) and not must:
        # Nothing to wrap (its owner put the hooks in by hand, as 0.5.0b2
        # asked): a pattern from before still ends this printer's prints
        cfg = await _printer_cfg(client)
        if theirs is None and any(line.strip() == WRAP_INCLUDE for line
                                  in (cfg or "").splitlines()):
            # (by its plain name Klipper doesn't start without the file)
            await wholefile.put(client, WRAP_FILE, text.encode())
        last = cfg if cfg is None else "".join(
            WRAP_INCLUDE_PLAIN + "\n" if line.strip() == WRAP_INCLUDE
            else line for line in _righted(client, cfg).splitlines(
                keepends=True))
        if last != cfg:
            await _write_cfg(client, last, cfg)
    return want


async def includes_plain(client: Any) -> bool:
    """A printer that can't save its configuration with a pattern in an
    include (_plain): Pushraker's two includes in printer.cfg by their
    files' plain names, whatever else is so (the macros removed, Keep
    macros up to date off, wrappers their owner changed). An include whose
    file isn't there loaded nothing, and goes: by its plain name Klipper
    wouldn't start. Klipper reads the same files before and after, so it
    needn't restart, and nothing comes back that its owner removed. True:
    printer.cfg was written."""
    if not _plain(client):
        return False
    cfg = await _printer_cfg(client)
    lines = (cfg or "").splitlines(keepends=True)
    macro = [i for i, line in enumerate(lines)
             if line.strip().startswith(_wrong(client))]
    wrap = [i for i, line in enumerate(lines)
            if line.strip() == WRAP_INCLUDE]
    if not macro and not wrap:
        return False
    for at, name, plain in ((macro, MACRO_FILE, INCLUDE_PLAIN),
                            (wrap, WRAP_FILE, WRAP_INCLUDE_PLAIN)):
        there = bool(at) and await _file_there(client, name) is not None
        for i in at:
            lines[i] = plain + "\n" if there else ""
            if not there and i and lines[i - 1].startswith(
                    "# pushraker's macros (added from"):
                lines[i - 1] = ""       # (install's line above it)
        if at and not there and name == WRAP_FILE:
            # (its note: "keep this line the last one")
            lines = ["" if line.strip() in WRAP_NOTE.splitlines() else line
                     for line in lines]
    await _write_cfg(client, "".join(lines), cfg)
    return True


async def at_rest(client: Any) -> bool:
    """Klipper says that nothing prints and that it does nothing else.
    What it doesn't say counts as busy."""
    st = await client.call("printer.objects.query", {
        "objects": {"print_stats": ["state"], "idle_timeout": ["state"]}})
    status = (st or {}).get("status") or {}
    return (status.get("print_stats") or {}).get("state") in (
        "standby", "complete", "cancelled", "error") \
        and (status.get("idle_timeout") or {}).get("state") in (
            "Idle", "Ready")


RX_MISSING = re.compile(r"Include file '(?:[^']*/)?(%s|%s)' does not exist" % (
    re.escape(MACRO_FILE), re.escape(WRAP_FILE)))


async def heal(client: Any, info: Optional[Dict[str, Any]]) -> str:
    """Klipper can't start (printer.info) and says one of the wrappers is
    why: the macro it wrapped is gone (RX_GONE), or the wrapper's section
    is named. That wrapper is taken out of the file. Returns the command
    whose wrapper went ("": nothing of ours, nothing done). The caller
    restarts Klipper."""
    said = str((info or {}).get("state_message") or "")
    if (info or {}).get("state") != "error" or not said:
        return ""
    # Included by its plain name, and deleted by hand
    m = RX_MISSING.search(said)
    if m:
        name = m.group(1)
        if await _file_there(client, name) is None:
            await client.upload("config", name, (
                STUB if name == MACRO_FILE else WRAP_NONE).encode())
            return name
    have = wrapped_in(await _file_there(client, WRAP_FILE))
    if not have:
        return ""
    gone = RX_GONE.search(said)
    for section, command in have:
        if (gone and gone.group(1).upper() == command) or re.search(
                rf"gcode_macro {re.escape(section)}\b", said) \
                or RENAMED + command in said:
            await wrap_sync(client, None, only=[
                pair for pair in have if pair[1] != command], must=True)
            return command
    return ""


async def page_status(client: Any, objects: Sequence[str] = (),
                      model: str = "", own_only: bool = False
                      ) -> Dict[str, Any]:
    """status, for the General tab: with what Add or Replace macros would
    wrap ("wrap_wanted": the printer's own macros, by name), and what is
    left to the owner afterwards ("missing": see uncovered; "called" is
    the same for pages of earlier versions). None, or not there: not
    known now."""
    out = await status(client, objects, model, own_only)
    if out["elsewhere"]:
        return out
    config = await klipper_config(client)
    if config is None:
        if out["file"] and out["included"]:
            out["called"] = None
        return out
    want = wants(config, True) if out["wraps"] is not None else []
    out["wrap_wanted"] = [c for _, c in want]
    if out["file"] and out["included"]:
        # (wrappers their owner changed: theirs to know)
        new = out["current"]
        out["missing"] = uncovered(config, wants(config, new), new) \
            if out["wraps"] is not None else []
        out["called"] = not out["missing"]
    return out


async def install(client: Any, objects: Sequence[str] = (),
                  model: str = "", own_only: bool = False) -> Dict[str, Any]:
    """Put pushraker.cfg in the printer's config folder and include it
    from printer.cfg (before SAVE_CONFIG's block). Called from the
    button the user pressed after reading what it adds, and to bring an
    earlier version up to date (component._macros_keep_up)."""
    with open(extensions.REGISTRY.macro_file(), encoding="utf-8") as f:
        ours = f.read()
    st = await status(client, objects, model, own_only)
    if st["elsewhere"]:
        # Never a second copy: Klipper would run whichever came last
        raise RuntimeError("This printer already has Pushraker's macros "
                           "(its firmware's, or Pushraker installed on "
                           "it): nothing added")
    cfg = await _printer_cfg(client)
    if cfg is None:
        raise RuntimeError("Couldn't read printer.cfg")
    # An older copy is replaced whole; the header says what added it
    head = (f"{MACRO_HEAD} {__version__} on "
            f"{time.strftime('%Y-%m-%d %H:%M')}. Remove them from "
            "pushraker's page, or by hand as below.\n")
    await wholefile.put(client, MACRO_FILE, (head + ours).encode())
    if _righted(client, cfg) != cfg:
        # The include from before: the one that works here instead
        was, cfg = cfg, _righted(client, cfg)
        await _write_cfg(client, cfg, was)
    if not any(_loads(line) for line in cfg.splitlines()):
        was = cfg
        i = cfg.find(SAVE_CONFIG)
        add = f"\n# pushraker's macros (added from pushraker, "\
              f"{time.strftime('%Y-%m-%d')}). To remove them: the top of " \
              "pushraker.cfg says how\n" \
              f"{INCLUDE_PLAIN if _plain(client) else INCLUDE}\n"
        cfg = (cfg[:i].rstrip("\n") + "\n" + add + "\n" + cfg[i:]) \
            if i >= 0 else cfg.rstrip("\n") + "\n" + add
        await _write_cfg(client, cfg, was)
    # The printer's own PRINT_END and CANCEL_PRINT run the hooks from now
    # on (wrappers); with Klipper not answering, or printing, they follow
    # when it is next ready (component._wraps_follow)
    config = await klipper_config(client)
    want = await wrap_sync(client, config, new=True)
    out = await status(client, objects, model, own_only)
    if config is not None:
        out["missing"] = uncovered(config, want or [], True)
    return out


async def remove(client: Any, objects: Sequence[str] = (),
                 model: str = "", own_only: bool = False,
                 brought: bool = False) -> Dict[str, Any]:
    """Undo install, safely: the file becomes the do-nothing stand-ins
    (STUB), still included (by the pattern), so a PRINT_END or
    CANCEL_PRINT that still calls them keeps working. Only from the
    user's button. `brought`: a printer plugin has them too (STUB_NONE)."""
    cfg = await _printer_cfg(client)
    if cfg is None:
        raise RuntimeError("Couldn't read printer.cfg")
    await wholefile.put(client, MACRO_FILE,
                        (STUB_NONE if brought else STUB).encode())
    # The wrappers go, an owner's changed ones too (they are Pushraker's
    # macros all the same): the printer's own macros are the commands
    # again when Klipper restarts
    wraps = await client.fetch_text("/server/files/config/" + WRAP_FILE)
    if wraps is not None and "rename_existing" in wraps:
        await wholefile.put(client, WRAP_FILE, WRAP_NONE.encode())
    # Klipper keeps the macros until it restarts (the component clears
    # this then): adding them again before that is safe
    try:
        client.macros_removed = not brought
    except AttributeError:
        pass
    if _righted(client, cfg) != cfg:
        await _write_cfg(client, _righted(client, cfg), cfg)
    return await status(client, objects, model, own_only)


async def unstub(client: Any) -> None:
    """The do-nothing stand-ins an earlier version's Remove macros left
    where a printer plugin brings the macros: read last, they replaced the
    plugin's, and no print's end had its picture before the head parks."""
    theirs = await client.fetch_text("/server/files/config/" + MACRO_FILE)
    if is_stub(theirs) and "[gcode_macro" in (theirs or "") and \
            not await printing(client):
        await wholefile.put(client, MACRO_FILE, STUB_NONE.encode())


async def restart(client: Any, printer: Any = None) -> None:
    """Klipper restarted, so that it reads its settings again: RESTART (no
    need to reset the MCUs), or what the printer's harness says
    (Printer.restart_call)."""
    how = getattr(printer, "restart_call", "") or "printer.restart"
    if how == "printer.restart":
        # (a printer that needs the other one, without its harness)
        how = getattr(client, "restart_call", "") or how
    await client.call(how)
    if how == "printer.firmware_restart":
        # Now and then a board isn't back in time (1 of 14 on a Hi, 26 Dec
        # 2026: "Can not update MCU rpi config as it is shutdown"), and
        # Klipper stays down until it is restarted once more
        task = asyncio.ensure_future(_up_again(client, how))
        _WAITING.add(task)
        task.add_done_callback(_WAITING.discard)


_WAITING: set = set()
RX_BOARD = re.compile(r"\bmcu\b|serial connection", re.I)
UP_AGAIN = (3., 2., 40)     # seconds first, between looks; how many looks


async def _up_again(client: Any, how: str) -> None:
    await asyncio.sleep(UP_AGAIN[0])
    for _ in range(UP_AGAIN[2]):
        try:
            info = await client.call("printer.info") or {}
            state = info.get("state")
            if state == "ready":
                return
            said = str(info.get("state_message") or "")
            if state in ("error", "shutdown"):
                if RX_BOARD.search(said) and not blamed(info):
                    logging.info("[pushraker] Klipper didn't start (%s): "
                                 "restarted once more", said[:200])
                    await client.call(how)
                return
        except Exception:       # (Klipper on its way down or up)
            pass
        await asyncio.sleep(UP_AGAIN[1])


# What a print's end can still have running (a delayed power off), at most
PRINT_TAIL = 86400.
# A clock before this (2020-01-01 UTC) is the printer's, set wrong: a print
# that "ended" then may really be ending now
PLAUSIBLE_EPOCH = 1577836800.


async def restart_if_idle(client: Any, printer: Any = None) -> bool:
    """Klipper restarted (restart) so macros just added take effect, unless
    the printer is busy: printing or paused, or doing anything at all
    (idle_timeout "Printing": homing, a mesh, heating). Then they wait
    for the next restart. True: restarted."""
    if not await idle(client) or await _heating(client):
        return False
    await restart(client, printer)
    return True


async def _heating(client: Any) -> bool:
    """Whether a heater has a target (a bed warming up before a print,
    which idle_timeout doesn't count): a restart turns it off."""
    try:
        st = await client.call("printer.objects.query", {
            "objects": {"heaters": ["available_heaters"]}})
        heaters = (((st or {}).get("status") or {}).get("heaters")
                   or {}).get("available_heaters") or []
        if not heaters:
            return False
        st = await client.call("printer.objects.query", {
            "objects": {str(h): ["target"] for h in heaters}})
        status = (st or {}).get("status") or {}
        return any((status.get(str(h)) or {}).get("target")
                   for h in heaters)
    except Exception:
        return False            # (not said: as before)


async def idle(client: Any) -> bool:
    """Not printing, paused, or doing anything else, and no calibration
    waiting for SAVE_CONFIG, which a restart loses (restart_if_idle)."""
    st = await client.call("printer.objects.query", {
        "objects": {"print_stats": ["state"], "idle_timeout": ["state"],
                    "configfile": ["save_config_pending"],
                    "manual_probe": ["is_active"],
                    "bed_screws": ["is_active"]}})
    status = (st or {}).get("status") or {}
    # (manual_probe: the nozzle's height being set by hand, between its
    # steps, when Klipper is otherwise at rest; bed_screws: the bed being
    # leveled by hand, the same)
    return (status.get("print_stats") or {}).get("state") not in (
        "printing", "paused") \
        and (status.get("idle_timeout") or {}).get("state") != "Printing" \
        and not (status.get("configfile") or {}).get("save_config_pending") \
        and not (status.get("manual_probe") or {}).get("is_active") \
        and not (status.get("bed_screws") or {}).get("is_active")


async def _printed(client: Any, up: Any) -> Optional[bool]:
    """Whether a print may have ended since Klipper started, so a delayed
    G-code of its end could still be running (nothing_to_lose). By the job
    history: Klipper says "standby" again once the file of a print that
    ended is cleared (SDCARD_RESET_FILE). Three answers: True, a print
    ended recently (something to lose); False, the history answered and
    holds no recent print, an empty history (a printer that never printed)
    included, so it can restart; None, the history can't tell, so the
    caller falls back to the bed-cool check (nothing_to_lose's cool): no
    history component or no answer, no uptime to bound the window, a last
    job still running (no end_time) or with an unreadable or implausible
    one (a printer whose clock is wrong)."""
    try:
        up = float(up)
    except (TypeError, ValueError):
        return None             # (no uptime: the window can't be bounded)
    if up <= 0.:
        return None             # (just booted, or unreadable: the same)
    try:
        r = await client.call("server.history.list",
                              {"limit": 1, "order": "desc"})
    except Exception:
        return None             # (no history component, or it didn't answer)
    jobs = (r or {}).get("jobs")
    if not isinstance(jobs, list):
        return None
    if not jobs:
        return False            # (it has a history, and nothing printed)
    end = jobs[0].get("end_time")
    if end is None:
        return None             # (the last print is still running)
    try:
        ended = float(end)
    except (TypeError, ValueError):
        return None
    now = time.time()
    if ended > now or ended < PLAUSIBLE_EPOCH:
        return None             # (the printer's clock is ahead or wrong)
    return ended > now - min(up, PRINT_TAIL)


async def no_history(client: Any, up: Any) -> bool:
    """Whether the job history can't say if a print just ended, so the
    bed-cool check has to decide (_printed returned None): a Klipper
    without the history component, or one that couldn't answer. For the
    cool-wait loop, to leave a printer that does have a history alone."""
    return await _printed(client, up) is None


async def printing(client: Any) -> bool:
    st = await client.call("printer.objects.query", {
        "objects": {"print_stats": ["state"]}})
    return (((st or {}).get("status") or {}).get("print_stats") or {}).get(
        "state") in ("printing", "paused")


async def nothing_to_lose(client: Any, cool: Any = None) -> bool:
    """Whether a restart of Klipper that nobody asked for costs nothing:
    idle, no heater has a target, no calibration waits to be saved, and
    nothing was printed since it started (as after power on): after a print,
    a delayed G-code of the printer's end macro can be waiting (a fan's
    run-on, the power off once the bed is cold), which Klipper doesn't
    report and a restart loses. Homed axes don't count (decided 28 Dec):
    they are homed again. What Klipper doesn't say counts as something to
    lose.
    cool: an optional async callable for the case the job history can't
    tell whether a print ended (a Klipper without the history component).
    It returns True (the heated bed has held steady, so any end G-code is
    long done: nothing to lose), False (still changing, or not watched long
    enough yet), or None (no heated bed, so idle alone decides: restart).
    Without it, a history that can't tell counts as something to lose."""
    if not await idle(client):
        return False
    st = await client.call("printer.objects.query", {"objects": {
        "print_stats": ["state"],
        "heaters": ["available_heaters"],
        "toolhead": ["estimated_print_time"],
        "configfile": ["save_config_pending"],
        "manual_probe": ["is_active"]}})
    status = (st or {}).get("status") or {}
    heaters = (status.get("heaters") or {}).get("available_heaters")
    recent = await _printed(client, (status.get("toolhead") or {}).get(
        "estimated_print_time"))
    if recent is None:
        # The history can't tell: the bed-cool check decides, or, without
        # one, it counts as a print that may have ended. The check says
        # False only when the bed is still changing; steady (True) or no
        # heated bed (None) both mean nothing is lost by a restart.
        recent = True if cool is None else await cool() is False
    if (status.get("print_stats") or {}).get("state") != "standby" \
            or not isinstance(heaters, list) \
            or (status.get("configfile") or {}).get(
                "save_config_pending") is not False \
            or (status.get("manual_probe") or {}).get("is_active") \
            or recent:
        return False
    if not heaters:
        return True
    st = await client.call("printer.objects.query", {
        "objects": {str(h): ["target"] for h in heaters}})
    status = (st or {}).get("status") or {}
    return all((status.get(str(h)) or {}).get("target") == 0
               for h in heaters)

