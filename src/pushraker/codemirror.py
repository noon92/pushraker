# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The CodeMirror plugin (plugins/codemirror), as the notification editor
uses it: whether it's there, and its script for the page.

It was a part of Pushraker before there were plugins, with a folder of its
own: <data>/pushraker/codemirror/ (standalone: one in each printer's).
take_over() makes the plugin of what is there."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Dict, Optional

from . import __version__, extensions, i18n

ID = "codemirror"
SCRIPT = "pushraker-codemirror.js"
LICENCE_URL = ("https://github.com/noon92/pushraker/blob/{ref}/"
               "plugins/codemirror/LICENSE.txt")


def script(reg: extensions.Registry) -> Optional[str]:
    """The installed plugin's script, as it was installed (location()
    checks its checksum); None: not there, or turned off. Reads files."""
    folder = None if reg.disabled(ID) else reg.location(ID)
    path = os.path.join(folder or "", SCRIPT)
    return path if folder and os.path.isfile(path) else None


def read(reg: extensions.Registry) -> Optional[str]:
    path = script(reg)
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def status(reg: extensions.Registry) -> Dict[str, Any]:
    """For the editor. installed: there and turned on; off: there, turned
    off. (up_to_date, version, size, free and total are what a page from
    before it was a plugin shows, still open after an upgrade.)"""
    man = reg.manifest(ID) or {}
    here = reg.installed(ID)
    return {"installed": script(reg) is not None,
            "off": here and reg.disabled(ID),
            "size": int(man.get("size") or 0),
            "size_text": extensions.size_text(ID),
            # 0 to 1, while it is downloaded
            "downloading": reg.downloading.get(ID),
            "licence_url": LICENCE_URL.format(ref=extensions.refs(
                __version__, reg.ref)[0]),
            "project": str(man.get("url") or ""),
            "version": str(man.get("version") or ""),
            "installed_version": str(man.get("version") or "")
            if here else None,
            "up_to_date": here, "free": None, "total": None,
            "licence": "MIT", "pushraker": __version__}


def take_over(reg: extensions.Registry, folder: str) -> None:
    """At start: the CodeMirror an earlier version installed becomes the
    plugin, from the file on disk: installed and on at once, without the
    network. It counts as an earlier version of the plugin, so the
    plugin's own files replace it as for any other (Registry.missing).

    The folder stays, for a downgrade: that version reads it. It goes
    when the plugin is uninstalled (Registry.former), or the next start
    would bring the plugin back."""
    path = os.path.join(folder, SCRIPT)
    if not os.path.isfile(path) or not os.path.isfile(
            os.path.join(folder, "installed.json")):
        return
    reg.former.setdefault(ID, set()).add(folder)
    if reg.installed(ID) or reg.user_installed(ID):
        return
    try:
        with open(path, "rb") as f:
            files = {SCRIPT: f.read(), "__init__.py":
                     b'"""CodeMirror, as an earlier Pushraker installed '
                     b'it"""\n'}
        files[extensions.AS_INSTALLED] = json.dumps(
            {k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
            sort_keys=True).encode()
        reg.put(ID, files)
        logging.info("[pushraker] CodeMirror is a plugin now: installed "
                     "from %s", folder)
    except Exception as e:
        logging.warning("[pushraker] CodeMirror: %s", i18n.in_english(e))
