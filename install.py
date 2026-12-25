#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The installer is install/install.py. This file is where it was up to
0.4.8, whose README and installer tell people to run this address again to
update, so it has to stay: it gets the installer and runs it, with the same
arguments. All of these work:

  python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install.py').read())" --uninstall
  curl -sSL <that address> | python3 - --uninstall
  python3 install.py --uninstall

The installer comes from the same branch or tag as this file: the address
in the command above says which, and in a copy of the repository it is the
file beside this one. A file saved by itself can't know, and takes main's.

Standard library only; it has to be read by any Python 3, so that the
installer can say which one it needs.
"""

import os
import re
import sys

MAIN = "https://raw.githubusercontent.com/noon92/pushraker/main/"
INSTALLER = "install/install.py"


def command():
    """The code given to python3 -c, when that is how this runs."""
    if sys.argv[:1] != ["-c"]:
        return ""
    words = getattr(sys, "orig_argv", None)     # (Python 3.10)
    if not words:
        try:
            with open("/proc/self/cmdline", "rb") as f:
                words = f.read().decode("utf-8", "replace").split("\0")[:-1]
        except OSError:
            return ""
    # (what follows it is in sys.argv too)
    at = len(words) - len(sys.argv)
    return words[at] if at > 0 else ""


def address():
    """The installer's address, beside the one this file came from."""
    came = re.search(r"(https?://[^\s'\"]+/)install\.py\b", command())
    return (came.group(1) if came else MAIN) + INSTALLER


def beside():
    """The installer in the same copy of the repository, or ""."""
    me = globals().get("__file__") or ""
    if not os.path.isfile(me):
        return ""
    folder = os.path.dirname(os.path.abspath(me))
    path = os.path.join(folder, "install", "install.py")
    ours = os.path.isdir(os.path.join(folder, "src", "pushraker"))
    return path if ours and os.path.isfile(path) else ""


def download(url):
    import http.client
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.read()
    except (OSError, ValueError, http.client.HTTPException) as e:
        sys.exit("Pushraker's installer couldn't be downloaded (%s). Nothing "
                 "was changed. Check that this device is connected to the "
                 "internet, then run the same command again."
                 % (getattr(e, "reason", "") or e or type(e).__name__))


def main():
    path = beside()
    where = path or address()
    print("Running Pushraker's installer, " + where)
    sys.stdout.flush()
    if path:
        with open(path, "rb") as f:
            code = f.read()
    else:
        code = download(where)
    try:
        code = compile(code, "install.py", "exec")
    except (SyntaxError, ValueError):
        # (a network's sign-in page, or a Python too old to read it)
        sys.exit("What came from %s can't be run by Python %d.%d. Nothing was "
                 "changed. The installer needs Python 3.7 or newer; with "
                 "that, check that this device's internet connection works."
                 % ((where,) + tuple(sys.version_info[:2])))
    exec(code, {"__name__": "__main__"})


if __name__ == "__main__":
    main()
