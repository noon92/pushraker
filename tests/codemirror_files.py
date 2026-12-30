# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""For the tests and the test servers: the CodeMirror plugin as on a user's
machine, not installed until somebody installs it (a checkout's harnesses
and plugins all count as installed), its files served from this checkout
in place of GitHub."""

import io
import json
import os
import time
import urllib.error
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
FILES = os.path.join(ROOT, "plugins", "codemirror")
SCRIPT = "pushraker-codemirror.js"


class Slow(io.BytesIO):
    """A download that takes its time: `wait` seconds for each piece."""
    wait = 0.

    def read(self, n=-1):
        time.sleep(self.wait)
        return super().read(n)


def github(offline=lambda: False, wait=lambda: 0., asked=None):
    """urlopen, for this plugin's files and the list of versions; anything
    else as it was."""
    def opener(url, timeout=None):
        if asked is not None:
            asked.append(url)
        if isinstance(url, str) and url.endswith("/extensions-history.json"):
            # (every version there has been: this checkout's list)
            return open(os.path.join(ROOT, "extensions-history.json"), "rb")
        if "/plugins/codemirror/" not in url:
            return urllib.request.urlopen(url, timeout=timeout)
        if offline():
            raise urllib.error.URLError("no network here")
        with open(os.path.join(FILES, url.split(
                "/plugins/codemirror/")[1]), "rb") as f:
            out = Slow(f.read())
        out.wait = wait()
        return out
    return opener


def apart(reg, opener):
    """This registry (a checkout's) with CodeMirror only where it was
    installed. Returns what undoes it."""
    from pushraker import extensions
    was, had = reg.location, reg.opener
    own = extensions.Registry(dev=False, catalog=reg.catalog)

    def location(ext_id):
        if ext_id != "codemirror":
            return was(ext_id)
        own.install_dir, own.catalog = reg.install_dir, reg.catalog
        own._stale = reg._stale
        return own.location(ext_id)
    reg.location, reg.opener = location, opener

    def undo():
        del reg.location
        reg.opener = had
    return undo


def before(folder, script=b""):
    """What a version from before it was a plugin left in `folder`
    (<data>/pushraker/codemirror)."""
    os.makedirs(folder, exist_ok=True)
    if not script:
        with open(os.path.join(ROOT, "codemirror", SCRIPT), "rb") as f:
            script = f.read()
    with open(os.path.join(folder, SCRIPT), "wb") as f:
        f.write(script)
    with open(os.path.join(folder, "installed.json"), "w") as f:
        json.dump({"version": "6.36.8", "sha256": "", "pushraker":
                   "0.5.0b2"}, f)
