# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The way back from an update by pip that doesn't work (selfupdate.py).

Before pip runs, the version in use is copied beside it (keep()), into
<site-packages>/pushraker.before. When the new one can't be loaded, the
copy is put back (put_back()).

Standalone starts itself again after an update, and a new version that
can't start (this computer's settings, its port, its Python) would leave
nobody to press a button. So that one start goes through this file, the
copy's own: python <copy>/pushraker/putback.py <the new version>
<Pushraker's arguments>. It runs Pushraker in this same process. Ending
with an error within PROVEN seconds means it didn't work: the version
before is put back and started. After that the copy is deleted.

Python's own modules only, and nothing of Pushraker's: this runs over
either version.
"""

import os
import shutil
import sys
import threading
import traceback

FOLDER = "pushraker.before"
PACKAGE = "pushraker"
PROVEN = 120.
# What the version before is told when it is started again: the version
# that didn't work, and why (selfupdate.load_auto)
TOLD = "PUSHRAKER_UPDATE_FAILED"


def _parts(folder):
    """The package and what pip knows about it, in a folder."""
    return [n for n in sorted(os.listdir(folder)) if n == PACKAGE or (
        n.startswith(PACKAGE + "-") and n.endswith(".dist-info"))]


def _files(folder):
    """Those parts' files, with their sizes."""
    out = {}
    for part in _parts(folder):
        for top, _dirs, names in os.walk(os.path.join(folder, part)):
            for n in names:
                if not n.endswith(".pyc"):
                    path = os.path.join(top, n)
                    out[os.path.relpath(path, folder)] = \
                        os.path.getsize(path)
    return out


def keep(site):
    """The Pushraker in this site-packages folder copied. The copy's
    folder."""
    kept = os.path.join(site, FOLDER)
    shutil.rmtree(kept, ignore_errors=True)
    try:
        os.makedirs(kept)
        for part in _parts(site):
            shutil.copytree(os.path.join(site, part),
                            os.path.join(kept, part),
                            ignore=shutil.ignore_patterns("__pycache__"))
    except BaseException:
        shutil.rmtree(kept, ignore_errors=True)
        raise
    return kept


def put_back(kept):
    """The copy in place of what is there now, unless that is the same
    (a pip that failed puts its own changes back). Only renames: it works
    on a full disk too."""
    site = os.path.dirname(kept)
    if _files(site) != _files(kept):
        away = os.path.join(kept, "away")
        shutil.rmtree(away, ignore_errors=True)
        os.makedirs(away)
        for part in _parts(site):
            os.rename(os.path.join(site, part), os.path.join(away, part))
        for part in _parts(kept):
            os.rename(os.path.join(kept, part), os.path.join(site, part))
    shutil.rmtree(kept, ignore_errors=True)


def main():
    import runpy
    here = os.path.dirname(os.path.abspath(__file__))
    kept = os.path.dirname(here)
    if os.path.basename(kept) != FOLDER:
        # (the installed file: its folder is every package's, and the
        # copy's is deleted below)
        sys.exit("putback.py only runs from the copy that an update makes")
    version, args = sys.argv[1], sys.argv[2:]
    # As python -m pushraker has it: not this file's folder, but the
    # current one
    if sys.path and os.path.realpath(sys.path[0]) == os.path.realpath(here):
        sys.path[0] = os.getcwd()
    sys.argv[:] = [PACKAGE] + args
    proven = threading.Event()

    def works():
        proven.set()
        shutil.rmtree(kept, ignore_errors=True)
    timer = threading.Timer(PROVEN, works)
    timer.daemon = True
    timer.start()
    try:
        runpy.run_module(PACKAGE, run_name="__main__", alter_sys=True)
        why = ""
    except SystemExit as e:
        if e.code in (None, 0) or proven.is_set():
            if not proven.is_set():
                timer.cancel()
                works()         # (stopped on purpose: it ran)
            raise
        why = str(e.code)
    except Exception as e:
        if proven.is_set():
            raise
        traceback.print_exc()
        why = "%s: %s" % (type(e).__name__, e)
    timer.cancel()
    if not why:
        works()
        return
    print("Pushraker %s didn't start (%s): back to the version before"
          % (version, why), file=sys.stderr)
    put_back(kept)
    os.environ[TOLD] = version + "\n" + why
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, "-m", PACKAGE] + args)


if __name__ == "__main__":
    main()
