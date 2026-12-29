# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The way back from an update by pip that doesn't work (selfupdate.py).

Before pip runs, the version in use is kept beside it (keep()), in
<site-packages>/pushraker.before: hard links to its files, which take no
space (pip never writes into a file that is there), or copies where the
disk has no links. When the new one can't be loaded, what was kept is put
back (put_back()).

Standalone starts itself again after an update, and a new version that
can't start (this computer's settings, its port, its Python) would leave
nobody to press a button. So that one start goes through this file, the
copy's own: python <copy>/pushraker/putback.py <the new version>
<Pushraker's arguments>. It runs Pushraker in this same process. Ending
with an error within PROVEN seconds means it didn't work: the version
before is put back and started. After that the copy is deleted.

On a printer, Moonraker's file for Pushraker (__main__.SHIM) comes by the
copy's own putback.py at each start while there is a copy: load(). How far
the update is, is the name of one empty file in the copy (WORDS): renamed,
so it can be changed on a full disk, and a power cut leaves the old name
or the new one. A start that finds an update cut off, or one that was
started once and never got to PROVEN seconds or to being stopped on
purpose, puts the version before back; so does one that can't load it.
A copy without such a file is standalone's.

Python's own modules only, and nothing of Pushraker's: this runs over
either version, and over half of one.
"""

import errno
import logging
import os
import shutil
import signal
import sys
import threading
import time
import traceback

FOLDER = "pushraker.before"
PACKAGE = "pushraker"
PROVEN = 120.
# What the version before is told when it is started again: the version
# that didn't work, and why (selfupdate.load_auto)
TOLD = "PUSHRAKER_UPDATE_FAILED"

# On a printer. pip: it is at work. new: it is done. trying: Moonraker was
# started with it. undo: it is being moved away. back: the version before
# is being moved in
WORDS = ("pip", "new", "trying", "undo", "back")
STATE = "state."
# ...as long as install.py's
PROVEN_PRINTER = 180.
# Moonraker still doesn't answer this long after that: it hangs
HANGS = 60.
# The same as TOLD, in Pushraker's data folder: it outlasts the process
TOLD_FILE = "update_failed"
# Why it was taken back (texts' keys: selfupdate.py)
CUT = "srv.upd.why.cut"
EARLY = "srv.upd.why.early"
HUNG = "srv.upd.why.hung"
# Moonraker's restart after a version that failed half-way through
# loading: how long after, and between looks at whether it prints
RESTART = 20.


def _parts(folder, packages=(PACKAGE,)):
    """The package and what pip knows about it, in a folder."""
    return [n for n in sorted(os.listdir(folder)) if any(n == p or (
        n.startswith(p + "-") and n.endswith(".dist-info"))
        for p in packages)]


def _cut_off(folder, packages=(PACKAGE,)):
    """What a pip that was cut off had moved aside to delete."""
    return [n for n in sorted(os.listdir(folder))
            if any(n.startswith("~" + p[1:]) for p in packages)]


def _packages(kept):
    """What a copy is of: Pushraker, and standalone the packages that are
    updated with it (keep: also)."""
    try:
        with open(os.path.join(kept, "also")) as f:
            return (PACKAGE,) + tuple(f.read().split())
    except (OSError, ValueError):
        return (PACKAGE,)


def _files(folder, packages=(PACKAGE,)):
    """Those parts' files, with their sizes."""
    out = {}
    for part in _parts(folder, packages):
        for top, _dirs, names in os.walk(os.path.join(folder, part)):
            for n in names:
                if not n.endswith(".pyc"):
                    path = os.path.join(top, n)
                    out[os.path.relpath(path, folder)] = \
                        os.path.getsize(path)
    return out


def _versions(folder):
    return [n[len(PACKAGE) + 1:-len(".dist-info")] for n in _parts(folder)
            if n != PACKAGE]


def _on_disk(folder):
    """What was renamed in a folder is on the disk, before what follows."""
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return              # (Windows opens no folders)
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def written(folder, packages=(PACKAGE,)):
    """The package's files in a folder are on the disk: after a power cut
    they are whole."""
    for part in _parts(folder, packages):
        for top, _dirs, names in os.walk(os.path.join(folder, part)):
            for n in names:
                if not n.endswith(".pyc"):
                    _file_on_disk(os.path.join(top, n))
            _on_disk(top)
    _on_disk(folder)


def _file_on_disk(path):
    with open(path, "rb") as f:
        try:
            os.fsync(f.fileno())
        except OSError:
            if os.name != "nt":     # (not opened for writing)
                raise


def _link(source, dest):
    try:
        os.link(source, dest)
    except (OSError, NotImplementedError, AttributeError):
        if not source.endswith(".pyc"):
            shutil.copy2(source, dest)


def keep(site, version="", also=()):
    """The Pushraker in this site-packages folder kept, before an update to
    this version (on a printer; "": standalone, nobody but this process
    puts it back). also: other packages kept with it, standalone only: a
    printer's are Moonraker's. The copy's folder: whole, or not there."""
    packages = (PACKAGE,) + tuple(also)
    kept = os.path.join(site, FOLDER)
    discard(kept)
    part_way = kept + ".tmp"
    shutil.rmtree(part_way, ignore_errors=True)
    try:
        # (made now: a full disk may have no room for a folder)
        os.makedirs(os.path.join(part_way, "away"))
        for part in _parts(site, packages):
            shutil.copytree(os.path.join(site, part),
                            os.path.join(part_way, part),
                            copy_function=_link)
        if also:
            with open(os.path.join(part_way, "also"), "w") as f:
                f.write(" ".join(also))
        if version:
            _link(os.path.join(part_way, PACKAGE, "putback.py"),
                  os.path.join(part_way, "putback.py"))
            for name, text in (("version", version), ("lock", ""),
                               (STATE + WORDS[0], "")):
                with open(os.path.join(part_way, name), "w") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
            _file_on_disk(os.path.join(part_way, "putback.py"))
        written(part_way, packages)
        os.rename(part_way, kept)
        _on_disk(site)
    except BaseException:
        shutil.rmtree(part_way, ignore_errors=True)
        raise
    return kept


def discard(kept):
    """The copy deleted: gone at once, never half of one."""
    gone = kept + ".gone"
    shutil.rmtree(gone, ignore_errors=True)
    if os.path.isdir(kept):
        try:
            os.rename(kept, gone)
            _on_disk(os.path.dirname(kept))
        except OSError:
            gone = kept
        shutil.rmtree(gone, ignore_errors=True)


def tidy(site):
    """At a start: what a power cut left of a copy that was being made or
    deleted."""
    for end in (".tmp", ".gone"):
        shutil.rmtree(os.path.join(site, FOLDER + end), ignore_errors=True)


def word(kept):
    """How far the update on a printer is ("": no copy, or standalone's)."""
    for w in WORDS:
        if os.path.exists(os.path.join(kept, STATE + w)):
            return w
    return ""


def now_at(kept, w):
    was = word(kept)
    if was and was != w:
        os.rename(os.path.join(kept, STATE + was),
                  os.path.join(kept, STATE + w))
        _on_disk(kept)


def put_back(kept, always=False):
    """The copy in place of what is there now, unless that is the same (a
    pip that failed puts its own changes back; always: not looked at, after
    a power cut a file can have its size and not its contents). Only
    renames: it works on a full disk too, and one that is cut off goes on
    where it was the next time."""
    site, packages = os.path.dirname(kept), _packages(kept)
    if word(kept) != "back":
        if not os.path.isfile(os.path.join(kept, PACKAGE, "__init__.py")):
            raise OSError("no version to put back in " + kept)
        if not always and _files(site, packages) == \
                _files(kept, packages):
            discard(kept)
            return
        now_at(kept, "undo")
        away = os.path.join(kept, "away")
        if not os.path.isdir(away):
            os.makedirs(away)
        for part in _parts(site, packages) + _cut_off(site, packages):
            n = 0
            while os.path.exists(os.path.join(away, "%d-%s" % (n, part))):
                n += 1
            os.rename(os.path.join(site, part),
                      os.path.join(away, "%d-%s" % (n, part)))
        _on_disk(site)
        now_at(kept, "back")
    if not os.path.isdir(os.path.join(site, PACKAGE)) or \
            not os.path.isdir(os.path.join(kept, PACKAGE)):
        # (else one was installed by hand since)
        for part in _parts(kept, packages):
            os.rename(os.path.join(kept, part), os.path.join(site, part))
    _on_disk(site)
    discard(kept)


# ---- on a printer: Moonraker's file for Pushraker comes by here -------------

class Busy(Exception):
    """pip is at work in this process: Moonraker restarted beside it."""


def hold(kept):
    """The copy is this process's, for as long as the file returned is open
    (and pip has it open too). None: another process has it."""
    import fcntl
    try:
        f = open(os.path.join(kept, "lock"), "r+")
    except PermissionError:
        return None             # (another user's Moonraker)
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EACCES):
            f.close()
            return None
        # (a disk without locks: as if it were free)
    try:
        f.truncate(0)
        f.write("%d\n" % os.getpid())
        f.flush()
    except OSError:
        pass                # (a full disk)
    return f


def _holders(kept):
    """The processes that have it: Moonraker's, and pip's."""
    try:
        with open(os.path.join(kept, "lock")) as f:
            return [n for n in map(int, f.read().split()) if n > 1]
    except (OSError, ValueError):
        return []


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def before_another(kept):
    """Another update is asked for. False: one is at work still (Moonraker
    was restarted beside its pip). One that is in place and never ran is
    taken back first: what is kept has to be a version that ran."""
    if word(kept) not in ("pip", "new"):
        return True
    held = hold(kept)
    if held is None:
        return False
    try:
        if word(kept) == "new":
            put_back(kept, True)
        return True
    finally:
        held.close()


def _take(kept):
    """hold(), at a start. A pip whose Moonraker has gone is ended first:
    it would write into what is put back. None: it is another Moonraker's
    (two printers on one computer)."""
    held = hold(kept)
    if held is not None:
        return held
    pids = _holders(kept)
    if pids[:1] == [os.getpid()]:
        raise Busy()
    if pids and _alive(pids[0]):
        return None
    for pid in pids[1:]:
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                if b"pip" in f.read().split(b"\0"):
                    # (its own group: selfupdate._pip_run)
                    os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    until = time.monotonic() + 3.
    while held is None and time.monotonic() < until:
        time.sleep(.05)
        held = hold(kept)
    return held


def _version(kept):
    try:
        with open(os.path.join(kept, "version")) as f:
            return f.read(80).strip()
    except (OSError, ValueError):
        return ""


def _tell(config, version, why):
    """For the version that runs now: what was taken back, and why (a
    text's key, or what was raised)."""
    try:
        if isinstance(why, BaseException):
            why = "%s: %s" % (type(why).__name__, why)
        why = " ".join(str(why).split())[:300]
    except Exception:
        why = ""
    os.environ[TOLD] = version + "\n" + why
    try:
        try:
            data = config.get_server().get_app_args().get("data_path")
        except Exception:
            data = ""
        folder = os.path.join(data or os.path.expanduser("~/printer_data"),
                              PACKAGE)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        path = os.path.join(folder, TOLD_FILE)
        with open(path + ".tmp", "w", encoding="utf-8",
                  errors="replace") as f:
            f.write(version + "\n" + why)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + ".tmp", path)
    except OSError:
        pass                # (a full disk: this process still knows)


def _undo(kept, config, why):
    version = _version(kept)
    logging.warning("[pushraker] update to %s: back to the version before "
                    "(%s)", version, why if isinstance(why, str)
                    else type(why).__name__)
    put_back(kept, True)
    _tell(config, version, why)


def settle(kept, config):
    """At a start: an update that was cut off or never proved itself taken
    back. One that is new: the file that says it is being tried by this
    process (hold), else None."""
    if not word(kept):
        return None
    held = _take(kept)
    if held is None:
        return None
    try:
        at, there = word(kept), _versions(os.path.dirname(kept))
        if at in ("pip", "new", "trying") and len(there) == 1 and \
                there[0] not in [_version(kept)] + _versions(kept):
            # (another version, installed by hand since)
            discard(kept)
        elif at == "new":
            now_at(kept, "trying")
            held, mine = None, held
            return mine
        elif at:
            _undo(kept, config, CUT if at == "pip" else EARLY)
        return None
    finally:
        if held is not None:
            held.close()


class Trial:
    """The first start with a new version: kept once Moonraker has run
    PROVEN_PRINTER seconds with it, or is stopped on purpose; taken back
    when it can't be loaded, or Moonraker hangs."""

    def __init__(self, kept, config, held):
        self.kept, self.config, self.held = kept, config, held
        self.over, self.up = threading.Event(), threading.Event()
        self.lock, self.loop = threading.Lock(), None
        threading.Thread(target=self._watch, name="pushraker-update",
                         daemon=True).start()

    def _end(self):
        """Whether it was still on (the next update has a copy of its
        own, in the same place)."""
        with self.lock:
            on = not self.over.is_set()
            self.over.set()
            self.up.set()
            return on and word(self.kept) == "trying"

    def works(self):
        if self._end():
            discard(self.kept)
            self.held.close()

    def fails(self, why):
        if self._end():
            try:
                _undo(self.kept, self.config, why)
            finally:
                self.held.close()

    def loaded(self, part):
        import asyncio
        self.loop = asyncio.get_event_loop()
        self.up.set()
        init = getattr(part, "component_init", None)

        async def starting():
            """What Moonraker calls once everything is loaded. When it
            fails, Moonraker runs on without Pushraker."""
            try:
                said = init()
                if said is not None:
                    await said
            except Exception as e:
                self.fails(e)
                self.restart_later()
                raise
        if init is not None:
            part.component_init = starting
        close = getattr(part, "close", None)
        if close is None:
            return

        def closing(*args, **kwargs):
            """Moonraker stopping on purpose: it works (a crash or a power
            cut doesn't come by here)."""
            try:
                self.works()
            except Exception as e:
                logging.info("[pushraker] update: %s", e)
            return close(*args, **kwargs)
        part.close = closing

    def restart_later(self):
        try:
            import asyncio
            asyncio.get_event_loop().create_task(
                _restart(self.config.get_server()))
        except Exception as e:
            logging.info("[pushraker] update: %s", e)

    def _watch(self):
        """Its time is over: Moonraker is asked whether it still answers.
        When it hangs: the version before, and Moonraker started again as
        it was, in this process."""
        if self.up.wait(PROVEN_PRINTER + HANGS):
            if self.over.wait(PROVEN_PRINTER):
                return
            answers = threading.Event()
            try:
                self.loop.call_soon_threadsafe(answers.set)
            except RuntimeError:
                return              # (it has stopped)
            if answers.wait(HANGS):
                self.works()
                return
        if not self._end():
            return
        try:
            with open("/proc/self/cmdline", "rb") as f:
                args = f.read().split(b"\0")[1:-1]
        except OSError:
            args = []
        try:
            _undo(self.kept, self.config, HUNG)
        except Exception as e:
            # (a failing disk: the next start is without Pushraker, load)
            logging.warning("[pushraker] update: %s", e)
        if args and sys.executable:
            os.execv(sys.executable, [os.fsencode(sys.executable)] + args)


def _ours():
    return [n for n in list(sys.modules)
            if n == PACKAGE or n.startswith(PACKAGE + ".")]


async def _restart(server):
    """Moonraker restarted once it is known not to print: part of the
    version that failed is in it, so the one before can't be loaded."""
    import asyncio
    while True:
        await asyncio.sleep(RESTART)
        try:
            said = await server.lookup_component("klippy_apis").query_objects(
                {"print_stats": None})
            state = said["print_stats"]["state"]
        except Exception:
            continue        # (Klipper isn't there: not known)
        if state not in ("printing", "paused"):
            server.restart()
            return


def load(config, real):
    """What Moonraker's file for Pushraker calls while there is a copy.
    real(config) loads what is installed."""
    kept = os.path.dirname(os.path.abspath(__file__))
    ran, trial = sys.modules.get(PACKAGE), None
    try:
        held = settle(kept, config)
        if held is not None:
            trial = Trial(kept, config, held)
    except Busy:
        now = sys.modules.get(PACKAGE + ".start")
        if now is not None:
            return now.load(config)     # (what ran goes on)
    except Exception as e:
        logging.warning("[pushraker] update: %s", e)
        if word(kept):
            # (a failing disk. Not proven, and there would be no way back:
            # Moonraker without Pushraker rather than one that hangs)
            raise
    if trial is None:
        return real(config)
    try:
        part = real(config)
    except Exception as e:
        logging.exception("[pushraker] the update doesn't load")
        try:
            trial.fails(e)
        except Exception as no:
            logging.warning("[pushraker] update: %s", no)
            raise e
        if not getattr(e, "pushraker_import", False):
            trial.restart_later()
            raise
        for name in _ours():
            del sys.modules[name]
        return real(config)
    try:
        if ran is not None and sys.modules.get(PACKAGE) is ran:
            # Moonraker restarted in the same process, and start.py went
            # on with the version that ran: so do its files
            trial.fails(getattr(sys.modules.get(PACKAGE + ".start"),
                                "UNLOADED", None) or "")
            # (it is loaded already: told now)
            told = sys.modules.get(PACKAGE + ".selfupdate")
            if told is not None:
                told.load_auto(os.path.dirname(told.tried_file))
        else:
            trial.loaded(part)
    except Exception as e:
        logging.warning("[pushraker] update: %s", e)
    return part


# ---- standalone: python <copy>/pushraker/putback.py -------------------------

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
        discard(kept)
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
