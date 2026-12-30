# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""python -m pushraker install|uninstall|status: wire the package into a
Moonraker + Klipper installation.

  install     put the component shim into Moonraker's components folder,
              enable [pushraker] in Moonraker's config, include
              the Klipper macro file, and (once) move settings over from
              an INI section such as the Snapmaker U1 extended firmware's
              extended2.cfg [notifications]
  uninstall   take those out again (the settings and secrets stay unless
              --purge)
  status      say what is in place

With --page-port (or --page-include-dir), install also puts the settings
page on an nginx server of its own, for printers where the web UI's
address can't reach Moonraker's route (pushraker/webpage.py).

Paths default to a standard printer_data layout under the running user's
home (~/moonraker, ~/printer_data); the Snapmaker U1 extended firmware's
harness passes its own, and install.py (the one-line install over SSH)
passes what it found in the running Moonraker.
"""

from __future__ import annotations
import argparse
import os
import re
import shutil
import sys
from typing import List, Optional

from . import __version__, putback
from . import settings as cfgmod
from . import sidebar, wholefile
from . import webpage

SHIM_NAME = "pushraker.py"
SECTION = "pushraker"
# What 0.1.x installed under the old component name: replaced on install
OLD_SHIM_NAME = "push_notifications.py"
OLD_SECTION = "push_notifications"
MOONRAKER_INCLUDE = "pushraker.cfg"
# The HelixScreen screen plugin (plugins/helixscreen), added from the
# settings page to <config>/helixscreen/plugins/pushraker; its marker file
# says the copy is pushraker's, so uninstall removes it, while a folder put
# there by hand is left alone
HELIX_ID = "pushraker"
HELIX_MARKER = ".installed-by-pushraker"
KLIPPER_INCLUDE = "pushraker.cfg"
# printer.cfg includes it by a pattern (macros.INCLUDE): Klipper skips a
# pattern that matches nothing, so a missing file never stops Klipper
KLIPPER_INCLUDE_AS = "pushraker.cf?"
# Earlier includes, replaced: the plain name (before 0.5), and one that
# Klipper on Python 3.9 or older skipped (macros.OLD_INCLUDE)
KLIPPER_INCLUDE_OLD = (KLIPPER_INCLUDE, "pushraker.cf[g]")
# ...but the plain name stays where it is, and is the one added, on a
# printer whose own saving of the configuration opens a pattern as a
# file's name (macros.INCLUDE_PLAIN: a Creality Hi or K2, where every
# print started from Fluidd then ends). Such a printer's printer.cfg has
# one of these
KLIPPER_PLAIN_SIGNS = ("include box.cfg", "box", "filament_rack")
SHIM = '''# pushraker: Moonraker loads components from this folder; this file hands
# over to the installed package. Written by `python -m pushraker install`.
# To remove Pushraker: docs/guide.md#removing-by-hand in
# https://github.com/noon92/pushraker
# While an update is being tried, the version before is in BEFORE, and is
# put back when the new one doesn't work (pushraker/putback.py).
import logging
import os
import sys
for _p in {paths!r}:
    if _p and _p not in sys.path:
        sys.path.append(_p)
BEFORE = {before!r}


def installed(config):
    try:
        from pushraker.component import load_component as load
    except Exception as e:
        e.pushraker_import = True
        raise
    return load(config)


def load_component(config):
    way = {{"__name__": "pushraker_putback",
           "__file__": os.path.join(BEFORE, "putback.py")}}
    try:
        if os.path.isfile(way["__file__"]):
            with open(way["__file__"], encoding="utf-8") as f:
                exec(compile(f.read(), way["__file__"], "exec"), way)
    except Exception as e:
        logging.warning("[pushraker] update: %s", e)
        way = {{}}
    if "load" in way:
        return way["load"](config, installed)
    return installed(config)
'''


def shim_text(paths: List[str]) -> str:
    """Moonraker's file for this package."""
    return SHIM.format(paths=list(paths), before=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        putback.FOLDER))


def home(sub: str) -> str:
    return os.path.join(os.path.expanduser("~"), sub)


def parse(argv: List[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m pushraker",
                                description=__doc__.split("\n\n")[0])
    p.add_argument("command", choices=["install", "uninstall", "status"])
    p.add_argument("--moonraker-dir", default=home("moonraker"),
                   help="Moonraker's source directory: holds "
                        "moonraker/components (packaged layout) or "
                        "components (older, flat layout)")
    p.add_argument("--components-dir", default=None,
                   help="Moonraker's components folder itself (default: "
                        "found under --moonraker-dir)")
    p.add_argument("--data-dir", default=home("printer_data"),
                   help="printer_data (config/, the secrets file lives here)")
    p.add_argument("--moonraker-conf", default=None,
                   help="moonraker.conf (default: <data-dir>/config/moonraker.conf)")
    p.add_argument("--moonraker-include-dir", default=None,
                   help="a directory moonraker.conf already includes: the "
                        "[pushraker] section is written there as "
                        "pushraker.cfg instead of into moonraker.conf")
    p.add_argument("--printer-cfg", default=None,
                   help="printer.cfg (default: <data-dir>/config/printer.cfg)")
    p.add_argument("--klipper-include-dir", default=None,
                   help="a directory printer.cfg already includes: the macro "
                        "file is copied there instead of being included from "
                        "printer.cfg")
    p.add_argument("--site-packages", action="append", default=[],
                   help="extra sys.path entries for the shim (the package's "
                        "venv, when Moonraker's Python can't see it)")
    p.add_argument("--name", default="Printer",
                   help="the printer's default name in notifications")
    p.add_argument("--harness", default="",
                   help="the printer harness to use (snapmaker_u1, creality, "
                        "...), or moonraker for none: a plain Klipper "
                        "printer; default: found from the printer")
    p.add_argument("--error-index-url", default="",
                   help="the printer maker's error-code index, linked from "
                        "fault notifications")
    p.add_argument("--import-ini", nargs=2, metavar=("FILE", "SECTION"),
                   help="settings to move into pushraker.conf when it doesn't "
                        "exist yet (e.g. extended2.cfg notifications)")
    p.add_argument("--import-secrets", nargs=2, metavar=("FILE", "SECTION"),
                   help="the secrets that go with --import-ini (e.g. "
                        "moonraker.secrets notifications)")
    p.add_argument("--no-klipper", action="store_true",
                   help="install: leave Klipper's config alone (no macro "
                        "file, no include in printer.cfg)")
    p.add_argument("--backup", default="", metavar="SUFFIX",
                   help="copy moonraker.conf and printer.cfg to "
                        "<file><SUFFIX> before their first change (an "
                        "existing copy is kept)")
    p.add_argument("--purge", action="store_true",
                   help="uninstall: also remove pushraker.conf, the secrets, "
                        "the history, the plugins and the logs")
    p.add_argument("--helixscreen-dir", default=None,
                   help="HelixScreen's folder in Moonraker's config "
                   "(default: <data-dir>/config/helixscreen): uninstall "
                   "removes Pushraker's screen plugin from it")
    p.add_argument("--page-port", type=int, default=0, metavar="PORT",
                   help="install: also serve the settings page on an nginx "
                        "server of its own on PORT (/notifications/), with "
                        "Moonraker's API behind it")
    p.add_argument("--page-include-dir", default="", metavar="DIR",
                   help="install: instead, only the /notifications/ location, "
                        "in a folder an existing nginx server includes")
    p.add_argument("--page-conf-dir", default="", metavar="DIR",
                   help="where the --page-port server goes (default: "
                        + " or ".join(webpage.CONF_DIRS) + ")")
    p.add_argument("--moonraker-url", default=webpage.MOONRAKER,
                   help="Moonraker as nginx reaches it (default: %(default)s)")
    p.add_argument("--nginx-test", default=webpage.NGINX_TEST,
                   help="command that checks nginx's config "
                        "(default: %(default)s)")
    p.add_argument("--nginx-reload", default=webpage.NGINX_RELOAD,
                   help="command that reloads nginx (default: %(default)s)")
    p.add_argument("--owner", default="",
                   help="user[:group] the written files belong to (default: "
                        "whoever owns the directory they go into)")
    return p.parse_args(argv)


def write(path: str, text: str, mode: int = 0o644,
          owner: str = "", copy: bool = False) -> bool:
    """Write if different; returns whether it changed. Files take the
    owner of their directory unless --owner says otherwise. Whole or not
    at all (wholefile.NotWritten); copy: one from before is kept."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # A file that's there keeps its own permissions (a printer.cfg made
    # private stays private)
    # (only where the caller asked for nothing special)
    try:
        if mode == 0o644:
            mode = os.stat(path).st_mode & 0o777
    except OSError:
        pass
    # Bytes that aren't UTF-8 (read_lines) go back as they were
    wholefile.put_here(
        path, text.encode("utf-8", "surrogateescape"), mode, copy,
        lambda new: chown(new, owner, os.path.dirname(path)))
    return True


def chown(path: str, owner: str, like: str) -> None:
    try:
        if owner:
            import pwd
            import grp
            user, _, group = owner.partition(":")
            uid = pwd.getpwnam(user).pw_uid
            gid = grp.getgrnam(group).gr_gid if group else \
                pwd.getpwnam(user).pw_gid
        else:
            st = os.stat(like)
            uid, gid = st.st_uid, st.st_gid
        os.chown(path, uid, gid)
    except (KeyError, OSError, ImportError):
        pass


def backup(path: str, suffix: str) -> None:
    """A copy of a file about to change, once: an earlier copy is the
    original, never overwritten."""
    if suffix and os.path.isfile(path) and not os.path.exists(path + suffix):
        with open(path, "rb") as f:
            wholefile.put_here(path + suffix, f.read(),
                               ready=lambda new: shutil.copystat(path, new))
        print(f"Backed up {path} to {path + suffix}")


def remove(path: str) -> bool:
    try:
        os.remove(path)
        return True
    except OSError:
        return False


SAVE_CONFIG_HEADER = "#*# <---------------------- SAVE_CONFIG"


def read_lines(conf: str) -> List[str]:
    """A config file's lines; none when there is no such file. A file
    that's there is never taken for empty: what is written back from
    these lines replaces it. Bytes that aren't UTF-8 (a ° typed in
    Latin-1, a maker's comments in GBK) are kept as they are; a file
    that can't be read is an error, not an empty file."""
    try:
        with open(conf, encoding="utf-8", errors="surrogateescape") as f:
            return f.read().splitlines(True)
    except FileNotFoundError:
        return []


_HEADER = re.compile(r"^(\[.*?\])\s*(?:[#;].*)?$")


def header(line: str) -> str:
    """A line's section header ("[name]", a comment after it left off),
    or "" when the line isn't one."""
    m = _HEADER.match(line.strip())
    return m.group(1) if m else ""


def is_header(line: str, section: str) -> bool:
    return header(line).lower().replace(" ", "") == \
        f"[{section}]".lower().replace(" ", "")


def ensure_section(conf: str, section: str, text: str, owner: str,
                   copy: bool = False) -> bool:
    """Add a section to a config file if it has none: before Klipper's
    SAVE_CONFIG block when there is one (Klipper refuses anything after
    that header and drops the saved calibration), else at the end."""
    lines = read_lines(conf)
    if any(is_header(ln, section) for ln in lines):
        return False
    at = next((i for i, ln in enumerate(lines)
               if ln.startswith(SAVE_CONFIG_HEADER)), len(lines))
    block = text if text.endswith("\n") else text + "\n"
    before = "".join(lines[:at])
    if before and not before.endswith("\n"):
        before += "\n"
    if before and not before.endswith("\n\n"):
        before += "\n"
    after = "".join(lines[at:])
    return write(conf, before + block + ("\n" + after if after else ""),
                 owner=owner, copy=copy)


def drop_section(conf: str, section: str, owner: str,
                 copy: bool = False) -> bool:
    """Remove a section from a config file: an [include ...] is its one
    line; anything else runs to the next header or Klipper's SAVE_CONFIG
    block."""
    lines = read_lines(conf)
    if not lines:
        return False
    out: List[str] = []
    skipping = False
    one_line = section.lower().startswith("include ")
    for ln in lines:
        s = ln.strip()
        if is_header(ln, section):
            if one_line:
                continue
            skipping = True
            continue
        if skipping and (header(ln)
                         or ln.startswith(SAVE_CONFIG_HEADER)):
            skipping = False
        if not skipping:
            out.append(ln)
    text = "".join(out)
    if text == "".join(lines):
        return False
    return write(conf, text, owner=owner, copy=copy)


def klipper_include_as(printer_cfg: str) -> str:
    """The name printer.cfg includes the macros by. One that works and is
    there already is kept (the plain name was put there for a Creality, by
    Pushraker on the printer, or by an install before 0.5): of the two,
    the plain one on a Creality. None there: the plain name on a Creality
    (KLIPPER_PLAIN_SIGNS), else the pattern."""
    lines = read_lines(printer_cfg)
    plain = any(is_header(ln, sign) for ln in lines
                for sign in KLIPPER_PLAIN_SIGNS)
    forms = (KLIPPER_INCLUDE, KLIPPER_INCLUDE_AS) if plain \
        else (KLIPPER_INCLUDE_AS, KLIPPER_INCLUDE)
    for form in forms:
        if any(is_header(ln, f"include {form}") for ln in lines):
            return form
    return forms[0]


def include_macros(printer_cfg: str, owner: str) -> bool:
    """printer.cfg includes the macros once, by klipper_include_as; the
    other forms go. True: the file was written."""
    name = klipper_include_as(printer_cfg)
    wrote = False
    for other in (KLIPPER_INCLUDE_AS,) + KLIPPER_INCLUDE_OLD:
        if other != name and drop_section(
                printer_cfg, f"include {other}", owner, copy=True):
            wrote = True
    return ensure_section(printer_cfg, f"include {name}",
                          f"[include {name}]\n", owner, copy=True) or wrote


def plain_includes(p: dict, owner: str) -> bool:
    """Uninstall, on a Creality (KLIPPER_PLAIN_SIGNS): what stays included
    is so by its plain name. A pattern ends its prints, and no Pushraker is
    there any more to put it right (macros.includes_plain). The wrappers'
    goes when their file isn't there: Klipper wouldn't start."""
    from . import macros as _macros
    lines = read_lines(p["printer_cfg"])
    if not any(is_header(ln, sign) for ln in lines
               for sign in KLIPPER_PLAIN_SIGNS):
        return False
    wraps = os.path.join(os.path.dirname(p["klipper_include"]),
                         _macros.WRAP_FILE)
    new = {_macros.INCLUDE: _macros.INCLUDE_PLAIN + "\n",
           _macros.WRAP_INCLUDE: _macros.WRAP_INCLUDE_PLAIN + "\n"
           if os.path.isfile(wraps) else ""}
    text = "".join(new.get(ln.strip(), ln) for ln in lines)
    return text != "".join(lines) and write(
        p["printer_cfg"], text, owner=owner, copy=True)


def others_here(a: argparse.Namespace, conf: str) -> List[str]:
    """The moonraker.conf of other printers on this computer (their data
    folders lie side by side) that have [pushraker]: they can load it
    through the same file in one Moonraker's components folder."""
    import glob
    data = os.path.abspath(a.data_dir)
    return [c for c in sorted(glob.glob(os.path.join(
        glob.escape(os.path.dirname(data)), "*", "config",
        "moonraker.conf")))
        if os.path.realpath(c) != os.path.realpath(conf)
        and os.access(c, os.R_OK)
        and any(is_header(ln, SECTION) for ln in read_lines(c))]


def macro_file() -> str:
    """The Moonraker connector's macro file (harnesses/moonraker/
    pushraker.cfg). From a checkout, its own copy; installed, the
    connector is downloaded (checked against this release's checksums)
    into a folder of its own here: pushraker keeps its downloads under
    Moonraker's data folder itself, as Moonraker's user, once it runs."""
    from . import extensions
    import tempfile
    if not extensions.REGISTRY.install_dir:
        extensions.REGISTRY.configure(
            tempfile.mkdtemp(prefix="pushraker-install-"))
    return extensions.REGISTRY.macro_file()


def components_dir(a: argparse.Namespace) -> str:
    """moonraker/components (the packaged layout, 2023 on), else a flat
    Moonraker's components (moonraker.py beside it, as on the Creality
    Hi), unless given."""
    if a.components_dir:
        return a.components_dir
    packaged = os.path.join(a.moonraker_dir, "moonraker", "components")
    flat = os.path.join(a.moonraker_dir, "components")
    if not os.path.isdir(packaged) and os.path.isdir(flat):
        return flat
    return packaged


def places(a: argparse.Namespace) -> dict:
    config_dir = os.path.join(a.data_dir, "config")
    comps = components_dir(a)
    return dict(
        shim=os.path.join(comps, SHIM_NAME),
        old_shim=os.path.join(comps, OLD_SHIM_NAME),
        moonraker_conf=a.moonraker_conf
        or os.path.join(config_dir, "moonraker.conf"),
        moonraker_include=os.path.join(a.moonraker_include_dir,
                                       MOONRAKER_INCLUDE)
        if a.moonraker_include_dir else "",
        printer_cfg=a.printer_cfg or os.path.join(config_dir, "printer.cfg"),
        klipper_include=os.path.join(a.klipper_include_dir, KLIPPER_INCLUDE)
        if a.klipper_include_dir else os.path.join(config_dir,
                                                   KLIPPER_INCLUDE),
        store=cfgmod.Store(config_dir, a.data_dir, name=a.name))


def helix_target(a: argparse.Namespace) -> str:
    base = a.helixscreen_dir or os.path.join(a.data_dir, "config",
                                             "helixscreen")
    return os.path.join(base, "plugins", HELIX_ID)


def helix_uninstall(a: argparse.Namespace) -> Optional[str]:
    target = helix_target(a)
    if not os.path.isfile(os.path.join(target, HELIX_MARKER)):
        return None
    shutil.rmtree(target, ignore_errors=True)
    return target


# At the top of [pushraker] in moonraker.conf: how to take everything off
# the printer without Pushraker's own uninstall
BY_HAND = """\
#
# To remove Pushraker from this printer: run the command that installed it
# again with --uninstall --purge after it (installed with pip: python -m
# pushraker uninstall --purge). By hand, while nothing is printing (while
# another printer of this computer has Pushraker too, without 3 and 7):
#   1. The macros, if there is a pushraker.cfg beside printer.cfg: the top
#      of that file says how, with Mainsail's link and HelixScreen's page.
#   2. Delete this section, up to the next line in square brackets.
#   3. Delete pushraker.py in Moonraker's folder components (moonraker/
#      moonraker/components or moonraker/components).
#   4. Restart Moonraker. (Before the next steps: as it stops, Pushraker
#      still writes a file.)
#   5. Beside this file, and in the folder config of printer_data, delete
#      every file whose name begins with pushraker or ends in
#      .bak-pushraker, and moonraker.conf.pushraker- with a date after it.
#   6. In the folder printer_data, and in its folder logs, delete everything
#      whose name begins with pushraker.
#   7. Delete the folder pushraker-install. Installed with pip: run pip
#      uninstall pushraker, with the pip of Moonraker's Python, and delete
#      the folder pushraker.before in its site-packages, if there is one.
#   8. If there is a pushraker-page.conf in /etc/nginx: delete it, and
#      restart nginx.
# More: %s
#"""


OURS = "# pushraker (python -m pushraker install); settings are in " \
    "pushraker.conf"


def by_hand() -> List[str]:
    from .extensions import DOCS_MAIN
    return (BY_HAND % (DOCS_MAIN + "docs/guide.md#removing-by-hand")
            ).splitlines()


def add_by_hand(conf: str, owner: str) -> bool:
    """A [pushraker] section that a version before 0.5.0b3 wrote gets the
    steps to remove Pushraker too. Nothing else in it changes, and one that
    somebody else wrote (a firmware, an owner) stays as it is."""
    try:
        # (its line ends as they are)
        with open(conf, encoding="utf-8", errors="surrogateescape",
                  newline="") as f:
            lines = f.read().splitlines(True)
    except FileNotFoundError:
        return False
    at, inside = -1, False
    for i, ln in enumerate(lines):
        if header(ln):
            inside = is_header(ln, SECTION)
        elif inside and "To remove Pushraker" in ln:
            return False
        elif inside and ln.strip() == OURS:
            at = i + 1
    if at < 0:
        return False
    end = "\r\n" if lines[at - 1].endswith("\r\n") else "\n"
    lines[at - 1] = lines[at - 1].rstrip("\r\n") + end
    return write(conf, "".join(
        lines[:at] + [ln + end for ln in by_hand()] + lines[at:]),
        owner=owner, copy=True)


def section_text(a: argparse.Namespace) -> str:
    # (Moonraker takes a # or ; after a space for a comment, unless there's
    # a backslash before it)
    name = re.sub(r"(^| )([#;])", r"\1\\\2",
                  cfgmod.clean_name(a.name) or "Printer")
    lines = [f"[{SECTION}]",
             OURS,
             *by_hand(),
             f"name: {name}"]
    if a.error_index_url:
        lines.append(f"error_index_url: {a.error_index_url}")
    if getattr(a, "harness", ""):
        lines.append(f"harness: {a.harness}")
    return "\n".join(lines) + "\n"


# Why the macros on the printer stay as they are (macros.left_alone)
MACROS_STAY = {
    "removed": "left as it is: the macros were removed on Pushraker's page, "
               "where they can be added again.",
    "edited": "left as it is: edited, or newer than this Pushraker's.",
    "off": "left as it is: Keep macros up to date is off."}


def macros_stay(p: dict, ours: str, before: bool) -> str:
    """Why the printer's macros aren't written over ("": they are). before:
    Pushraker was set up here already. Macros its owner edited are never
    replaced. What was chosen on the page (Remove macros, Keep macros up to
    date off) stays, unless Pushraker is new here or install.py was told
    to add them (--klipper)."""
    from . import macros as _macros
    try:
        with open(p["klipper_include"], encoding="utf-8",
                  errors="surrogateescape") as f:
            theirs = f.read()
    except OSError:
        return ""
    asked = not before or bool(os.environ.get("PUSHRAKER_INSTALLER"))
    keep_up = True
    if not asked:
        try:
            keep_up = bool(not p["store"].exists()
                           or p["store"].now().get("macros_update", True))
        except OSError:
            pass
    why = _macros.left_alone(theirs, ours, keep_up)
    return "" if asked and why == "removed" else why


def cmd_install(a: argparse.Namespace) -> int:
    p = places(a)
    changed = []
    if p["moonraker_include"] and os.path.realpath(p["moonraker_include"]) \
            == os.path.realpath(p["klipper_include"]):
        print("ERROR: --moonraker-include-dir and the Klipper include "
              "directory are the same; both files are named pushraker.cfg")
        return 1
    if not os.path.isdir(os.path.dirname(p["shim"])):
        print(f"ERROR: no Moonraker components directory at "
              f"{os.path.dirname(p['shim'])} (--moonraker-dir, "
              f"--components-dir)")
        return 1
    # Set up already: an update, or the FLSUN T1's look at each boot
    before = os.path.isfile(p["shim"]) or any(
        is_header(ln, SECTION) for ln in read_lines(
            p["moonraker_include"] or p["moonraker_conf"]))
    if write(p["shim"], shim_text(a.site_packages),
             owner=a.owner):
        changed.append(p["shim"])
    # 0.1.x's names: the old shim and section would load the component a
    # second time
    if remove(p["old_shim"]):
        changed.append(f"removed {p['old_shim']}")
    # The old section may live in moonraker.conf even when the new section
    # is installed through an include directory. Leaving it behind asks
    # Moonraker to load the shim we just removed.
    lines = read_lines(p["moonraker_conf"])
    if any(is_header(ln, OLD_SECTION) for ln in lines) or (
            not p["moonraker_include"]
            and not any(is_header(ln, SECTION) for ln in lines)):
        backup(p["moonraker_conf"], a.backup)
    if drop_section(p["moonraker_conf"], OLD_SECTION, a.owner):
        changed.append(f"[{OLD_SECTION}] removed from {p['moonraker_conf']}")
    if p["moonraker_include"]:
        if write(p["moonraker_include"], section_text(a), owner=a.owner):
            changed.append(p["moonraker_include"])
    else:
        if ensure_section(p["moonraker_conf"], SECTION, section_text(a),
                          a.owner) or \
                add_by_hand(p["moonraker_conf"], a.owner):
            changed.append(p["moonraker_conf"])
    if not a.no_klipper:
        with open(macro_file()) as f:
            macros = f.read()
        why = macros_stay(p, macros, before)
        if why in MACROS_STAY:
            print(f"{p['klipper_include']}: {MACROS_STAY[why]}")
        if not why and write(p["klipper_include"], macros, owner=a.owner):
            changed.append(p["klipper_include"])
        if not a.klipper_include_dir:
            name = klipper_include_as(p["printer_cfg"])
            if not any(is_header(ln, f"include {name}")
                       for ln in read_lines(p["printer_cfg"])):
                backup(p["printer_cfg"], a.backup)
            if include_macros(p["printer_cfg"], a.owner):
                changed.append(p["printer_cfg"])
    store = p["store"]
    if not store.exists():
        s = None
        if a.import_ini:
            s = cfgmod.import_ini(a.import_ini[0], a.import_ini[1],
                                  *(a.import_secrets or ("", "")),
                                  name=a.name)
            if s["enabled"] or s["destinations"]:
                print(f"Moving settings from {a.import_ini[0]} "
                      f"[{a.import_ini[1]}] to {store.settings_path}")
            else:
                s = None
        if s is not None:
            store.save(s)
            chown(store.settings_path, a.owner,
                  os.path.dirname(store.settings_path))
            if os.path.exists(store.secrets_path):
                chown(store.secrets_path, a.owner, a.data_dir)
            changed.append(store.settings_path)
        # Otherwise the component writes it at its first start, with the
        # defaults for the printer it finds
    if a.page_port or a.page_include_dir:
        try:
            changed += webpage.install(
                a.data_dir, port=a.page_port,
                include_dir=a.page_include_dir,
                conf_folder=a.page_conf_dir, moonraker=a.moonraker_url,
                test=a.nginx_test, reload=a.nginx_reload)
        except (webpage.PageError, OSError) as e:
            for path in changed:
                print(f"Updated: {path}")
            print(f"ERROR: settings page server: {e}")
            return 1
    for path in changed:
        print(f"Updated: {path}")
    if not changed:
        print("Already installed; nothing changed.")
    if p["klipper_include"] in changed:
        print("For pictures before the print head parks, Pushraker "
              "writes pushraker_wrap.conf once Klipper is ready: a picture "
              "is then taken at the start of PRINT_END and CANCEL_PRINT. "
              "Your own macros are not edited.")
    # install.py restarts Moonraker itself and says what to open
    if not os.environ.get("PUSHRAKER_INSTALLER"):
        print(f"Pushraker {__version__} is set up. Restart Moonraker"
              + ("" if a.no_klipper else " and Klipper")
              + " to load it, then open the notifications page.")
    return 0


def remove_data(data_dir: str) -> List[str]:
    """What Pushraker kept for this printer besides its settings: the
    history, pictures, plugins (the folder pushraker) and its logs."""
    gone, logs = [], os.path.join(data_dir, "logs")
    folder = os.path.join(data_dir, "pushraker")
    if os.path.isdir(folder) and not os.path.islink(folder):
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.isdir(folder):
            gone.append(folder)
    try:
        names = sorted(os.listdir(logs))
    except OSError:
        names = []
    return gone + [os.path.join(logs, n) for n in names
                   if re.fullmatch(r"pushraker\.log(\.\d+)?", n)
                   and remove(os.path.join(logs, n))]


def cmd_uninstall(a: argparse.Namespace) -> int:
    p = places(a)
    removed = []
    # (install.py sees to it itself: its take_out)
    keep = [] if os.environ.get("PUSHRAKER_INSTALLER") else \
        others_here(a, p["moonraker_conf"])
    if keep and os.path.isfile(p["shim"]):
        print(f"Kept {p['shim']}: another printer here has Pushraker too ("
              + ", ".join(keep) + ").")
    for path in ("" if keep else p["shim"], p["old_shim"],
                 p["moonraker_include"]):
        if path and remove(path):
            removed.append(path)
    # (an update that waits for Moonraker's restart, or is being tried)
    if not keep:
        putback.discard(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), putback.FOLDER))
    # The Klipper macros: left as do-nothing stand-ins (macros.STUB), still
    # included, so a PRINT_END that still calls them keeps working
    stubbed = False
    if p["klipper_include"] and os.path.isfile(p["klipper_include"]):
        from . import macros as _macros
        write(p["klipper_include"], _macros.STUB, owner=a.owner)
        stubbed = True
        # (the wrappers go with them: PRINT_END and CANCEL_PRINT are the
        # printer's own again when Klipper restarts)
        wraps = os.path.join(os.path.dirname(p["klipper_include"]),
                             _macros.WRAP_FILE)
        if os.path.isfile(wraps):
            write(wraps, _macros.WRAP_NONE, owner=a.owner)
        print(f"Left do-nothing stand-ins in {p['klipper_include']}: "
              "take the _PUSHRAKER_PRINT_END, _PUSHRAKER_CANCEL_PRINT and "
              "_PUSHRAKER_PAUSE_REASON lines (_PRINT_END_NTFY, "
              "_CANCEL_PRINT_NTFY and _NTFY_PAUSE_REASON in older "
              "versions) out of your macros, then delete it and its "
              "[include].")
    if not p["moonraker_include"]:
        for section in (SECTION, OLD_SECTION):
            if any(is_header(ln, section)
                   for ln in read_lines(p["moonraker_conf"])):
                backup(p["moonraker_conf"], a.backup)
            if drop_section(p["moonraker_conf"], section, a.owner):
                removed.append(f"[{section}] in {p['moonraker_conf']}")
    if stubbed and not a.klipper_include_dir:
        # The stand-ins stay included, as they were (klipper_include_as)
        include_macros(p["printer_cfg"], a.owner)
        plain_includes(p, a.owner)
    else:
        for inc in (KLIPPER_INCLUDE_AS,) + KLIPPER_INCLUDE_OLD:
            if not a.klipper_include_dir and drop_section(
                    p["printer_cfg"], f"include {inc}", a.owner, copy=True):
                removed.append(f"[include {inc}] in {p['printer_cfg']}")
    # Mainsail's sidebar link (sidebar.py)
    try:
        msg = sidebar.apply(os.path.dirname(p["store"].settings_path), False)
    except Exception as e:
        msg = f"Mainsail sidebar link not removed: {e}"
    if msg:
        print(msg)
    helix = helix_uninstall(a)
    if helix:
        removed.append(helix)
    try:
        removed += webpage.uninstall(a.data_dir)
    except (webpage.PageError, OSError) as e:
        print(f"WARNING: settings page server: {e}")
    if a.purge:
        # (and the copies kept beside them: one holds tokens)
        from . import extensions as ex
        for path in [p["store"].settings_path, p["store"].secrets_path,
                     # (a plugin's access token)
                     os.path.join(a.data_dir, "pushraker", "extensions",
                                  ex.SECRETS_FILE),
                     *p["store"].copies()]:
            if remove(path):
                removed.append(path)
        # (install.py does this once Moonraker has restarted: until then
        # Pushraker still writes there)
        if not os.environ.get("PUSHRAKER_INSTALLER"):
            removed += remove_data(a.data_dir)
    for path in removed:
        print(f"Removed {path}")
    if not removed:
        print("Nothing to remove.")
    if not os.environ.get("PUSHRAKER_INSTALLER"):
        print("Restart Moonraker and Klipper to unload Pushraker.")
    return 0


def cmd_status(a: argparse.Namespace) -> int:
    p = places(a)
    print(f"Pushraker {__version__}")
    for what, path in (("shim", p["shim"]),
                       ("Moonraker section", p["moonraker_include"]
                        or p["moonraker_conf"]),
                       ("Klipper macros", p["klipper_include"]),
                       ("HelixScreen plugin", helix_target(a)),
                       ("settings", p["store"].settings_path),
                       ("secrets", p["store"].secrets_path)):
        print(f"  {what}: {path} "
              f"({'present' if os.path.exists(path) else 'missing'})")
    print("  " + webpage.describe(a.data_dir))
    if p["store"].exists():
        print("  " + cfgmod.summary(p["store"].load()))
    return 0


def cmd_extensions(argv: List[str]) -> int:
    """python -m pushraker extensions list|install|remove|repo: the
    harnesses and plugins (pushraker.extensions). Install one ahead of
    time, e.g. into a firmware image (--from: a copy of the repository's
    folder, for a build without network)."""
    from . import extensions as ex
    p = argparse.ArgumentParser(prog="python -m pushraker extensions")
    p.add_argument("action", choices=["list", "install", "remove", "repo"])
    p.add_argument("target", nargs="?", default="",
                   help="install/remove: an id (list shows them); repo: a "
                        "GitHub repository's address")
    p.add_argument("--data-dir", default=home("printer_data"))
    p.add_argument("--install-dir", default="",
                   help="install into this folder instead (a firmware "
                        "image: /usr/local/share/pushraker/extensions, "
                        "used with no network)")
    p.add_argument("--from", dest="src", default="",
                   help="install: take the files from this folder (checked "
                        "against the same checksums) instead of GitHub")
    a = p.parse_args(argv)
    reg = ex.Registry(a.install_dir or os.path.join(
        a.data_dir, "pushraker", "extensions"), dev=False)
    if a.action == "list":
        for row in reg.overview([]):
            print(f"  {row['id']:<20} {row['kind']:<8} "
                  f"{'installed' if row['installed'] else '-':<10} "
                  f"{'third party ' + str(row['source']) if row['third_party'] else row['name']}")
        return 0
    if not a.target:
        p.error(f"{a.action} needs a target")
    try:
        if a.action == "install":
            lines: List[str] = []
            if a.src:
                reg.install_files(a.target, a.src)
            else:
                reg.install(a.target, lines)
            for line in lines:
                print("  " + line)
            print(f"Installed {a.target} into {reg.install_dir}")
        elif a.action == "remove":
            reg.remove(a.target)
            print(f"Removed {a.target}")
        else:
            print("Third-party harnesses and plugins run with Pushraker's "
                  "access and aren't checked by anyone: install only what "
                  "you trust.")
            for ext_id in reg.install_repo(a.target):
                print(f"Installed {ext_id}")
    except Exception as e:
        print(f"Failed: {e}", file=sys.stderr)
        return 1
    return 0


def cmd_standalone(argv: List[str]) -> int:
    """python -m pushraker standalone: pushraker off the printer (Docker,
    an SBC, a computer that's always on), for one printer or several,
    through each one's Moonraker API. Needs Tornado
    (pip install "pushraker[standalone]")."""
    p = argparse.ArgumentParser(prog="python -m pushraker standalone")
    p.add_argument("--data", default=os.environ.get(
        "PUSHRAKER_DATA", home("pushraker-data")),
        help="where the settings are kept (default ~/pushraker-data; "
             "/data in Docker)")
    p.add_argument("--port", type=int, default=0,
                   help="the web page's port (default 4665, or the one "
                        "saved)")
    p.add_argument("--bind", default="0.0.0.0",
                   help="the address to listen on (default every one)")
    p.add_argument("--remove-password", action="store_true",
                   help="remove the settings page's password, forgotten by "
                        "its owner, and end (stop Pushraker first)")
    a = p.parse_args(argv)
    # In Docker: as the data folder's owner, not as root (owner.py)
    from .standalone import owner
    owner.become(a.data, a.port)
    try:
        from .standalone import host
    except ImportError as e:
        print(f"Standalone needs Tornado: {sys.executable} -m pip install "
              f"--force-reinstall "
              f"\"pushraker[standalone]=={__version__}\" ({e})", file=sys.stderr)
        return 1
    if a.remove_password:
        print(host.forget_password(a.data))
        return 0
    host.run(a.data, a.port or None, a.bind)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["extensions"]:
        return cmd_extensions(argv[1:])
    if argv[:1] == ["standalone"]:
        return cmd_standalone(argv[1:])
    a = parse(argv)
    try:
        return {"install": cmd_install, "uninstall": cmd_uninstall,
                "status": cmd_status}[a.command](a)
    except wholefile.NotWritten as e:
        # (stderr: the FLSUN T1's sync.sh shows only that when it fails)
        print(f"ERROR: {e}.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
