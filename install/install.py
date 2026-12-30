#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker installer: one command, run on the printer over SSH, for a
printer whose Moonraker came with its firmware (no pip, no curl needed):

  python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"

Options go after it (python3 -c "..." --uninstall), or run the file:
python3 install.py [--uninstall] [--version X] [--wheel FILE] ...

What it does:
  * finds the running Moonraker (its command line in /proc): its Python,
    its components folder (flat or packaged layout), moonraker.conf, the
    data path, how it is restarted;
  * checks what pushraker needs: Python 3.7+, Moonraker's job_state
    component, Jinja2 >= 3.0 (it never adds, upgrades or
    removes a package of Moonraker's Python);
  * downloads the pushraker wheel from PyPI (checked against the sha256
    PyPI gives) and unpacks it into <data path>/../pushraker-install/lib,
    outside
    the firmware (pushraker-install/, marked as install.py's own). An
    update is unpacked beside the version that runs and takes its place
    only when Moonraker restarts; when it doesn't work, the version before
    is put back (LOADER, below);
  * has the package write the two things Moonraker needs: one component
    file in Moonraker's components folder and a [pushraker] section in
    moonraker.conf (backed up first as moonraker.conf.bak-pushraker);
  * restarts Moonraker (not while printing), checks it loaded pushraker
    (if not: an update goes back to the version before, a first install is
    taken out again), and prints the settings page's URL.

Run it again to upgrade or to put back what a firmware update removed: the
settings (printer_data/config/pushraker.conf) are kept. --uninstall takes
it all out again except the settings (--purge: those, the history,
plugins and logs too), also when
Moonraker no longer starts (from the paths recorded at install).

Python 3.7 syntax, standard library only: it runs on the printer's own
python3.
"""

import argparse
import configparser
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

PACKAGE = "pushraker"
PYPI = "https://pypi.org/pypi/pushraker"
BACKUP = ".bak-pushraker"
# install.py's own folder (code under lib/) and the file that marks it as
# install.py's: only a folder with this file is ever deleted, and it holds
# the paths found at install, for an uninstall while Moonraker is down
DEFAULT_DIR = "pushraker-install"
MARKER = ".pushraker-install.json"
# Where an install folder is looked for when Moonraker isn't running
SEARCH = ("/mnt/UDISK", "/usr/data", "~", "/home/*", "/root")
MIN_PYTHON = (3, 7)
NEEDS = (("jinja2", (3, 0)),)
OPTIONAL = (("PIL", "Pillow", (8, 2)),)
HEALTHY_WAIT = 60.
# A version that can't be imported is refused before anything changes: how
# long it may take (a printer needs about 25 s), and the memory needed
IMPORT_WAIT = 180.
IMPORT_MB = 120
# ...and what compiling it takes at its most, here or in Moonraker (Python
# 3.9: 94 MB). With less, the system ends a program: that was Moonraker
COMPILE_MB = 100
PAGE = "/server/pushraker/page"
PAGE_SHORT = "/pushraker"     # the same page, where Moonraker serves it


# Moonraker's file for Pushraker (components/pushraker.py), as install.py
# writes it. It also puts an update in place, so that Moonraker always
# starts with a version that works, wherever an update stopped (a power
# cut, a full disk). In pushraker-install/:
#
#   lib            the version Moonraker loads
#   lib.new        an update, unpacked
#   lib.old        the version before, until the update has proven itself
#   update-state   staged: lib.new is complete; the next start takes it
#                  trying: lib is an update nobody has seen work yet
#                  undo:   it didn't work
#                  failed: it didn't work, and lib is the version before
#                  (no file: nothing is going on)
#                  After staged and failed, a line with the update's
#                  version; after failed, one with why. Pushraker's page
#                  shows them (selfupdate.py)
#
# A start that finds "trying" follows one that didn't get there: the
# version before is put back. An update works once Moonraker has run with it
# for PROVEN seconds, or stops on purpose before that. Python 3.7, and nothing here may keep
# Pushraker from loading.
LOADER = '''# Pushraker: Moonraker loads components from this folder; this file hands
# over to Pushraker's own folder. Written by Pushraker's install.py.
# To remove Pushraker:
# https://github.com/noon92/pushraker/blob/main/docs/guide.md#removing-by-hand
import asyncio
import logging
import os
import shutil
import sys
import threading
import time

FOLDER = @FOLDER@
# Pushraker's secrets and settings
FILES = @FILES@
LIB = os.path.join(FOLDER, "lib")
NEW, OLD, BAD = LIB + ".new", LIB + ".old", LIB + ".bad"
STATE = os.path.join(FOLDER, "update-state")
PROVEN = 180.
# In lib.old: whether the settings had a copy when the update began
BEGAN = "update-began"
# What Pushraker calls the copy its first save after an update keeps
COPY = ".before-upgrade"
# Several Moonrakers can share this folder (printers on one host). The one
# that puts an update in place or takes it back holds a lock on the folder
# meanwhile, and for as long as it tries the update: another's start is
# not a restart of that one
held = []


class Lock:
    def __init__(self, fd):
        self.fd = fd

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    __del__ = close


def lock():
    """The folder, locked; None when another process has it. False where
    there are no such locks: as with one Moonraker."""
    try:
        import fcntl
        fd = os.open(FOLDER, os.O_RDONLY)
    except (ImportError, OSError):
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return Lock(fd)


def release():
    while held:
        held.pop().close()


def own_files(config):
    """This Moonraker's secrets and settings: the component file can be
    another printer's too (one Moonraker checkout), written for the one
    install.py ran for last."""
    args = config.get_server().get_app_args()
    data, here = args["data_path"], os.path.dirname(args["config_file"])
    top = os.path.realpath(data)
    if os.path.commonpath([os.path.realpath(here), top]) != top:
        here = os.path.join(data, "config")
    return [os.path.join(data, "pushraker.secrets"),
            os.path.join(here, "pushraker.conf")]


def state():
    try:
        with open(STATE, encoding="utf-8", errors="replace") as f:
            return f.readline().strip()
    except (OSError, ValueError):
        return ""


def update_version():
    """The update's version, wherever its files are now."""
    for folder in (LIB, BAD, NEW) if os.path.isdir(OLD) else (BAD, NEW):
        try:
            with open(os.path.join(folder, "pushraker", "__init__.py")) as f:
                for line in f:
                    if line.startswith("__version__"):
                        return line.split('"')[1]
        except (OSError, ValueError, IndexError):
            pass
    return ""


def on_disk():
    """What was renamed in the folder is on the disk, in that order."""
    try:
        fd = os.open(FOLDER, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def put_state(word):
    with open(STATE + ".tmp", "w", encoding="utf-8", errors="replace") as f:
        f.write(word)
        f.flush()
        os.fsync(f.fileno())
    os.replace(STATE + ".tmp", STATE)
    on_disk()


def settings_back():
    """The settings as the version before left them, when the update kept a
    copy of them at its first save: it can't read all of the update's.
    Whether they were."""
    try:
        with open(os.path.join(OLD, BEGAN)) as f:
            if f.read() != "no copy" or not os.path.exists(FILES[-1] + COPY):
                return False
        # (the settings last: a power cut in between, and the next start
        # does the rest)
        for path in FILES:
            if os.path.exists(path + COPY):
                os.replace(path + COPY, path)
        return True
    except OSError:
        return False


def undo(why="The printer restarted before the update had run for 3 "
         "minutes."):
    """The version before, back in place. why (a text or what was raised):
    for Pushraker's page."""
    version = update_version()
    try:
        if isinstance(why, Exception):
            why = "%s: %s" % (type(why).__name__, why)
        why = " ".join(why.split())[:300]
    except Exception:
        why = ""
    if settings_back():
        why = (why + " The settings are as they were before the update."
               ).strip()
    if os.path.isdir(OLD):
        if os.path.isdir(LIB):
            shutil.rmtree(BAD, ignore_errors=True)
            os.rename(LIB, BAD)
            on_disk()
        os.rename(OLD, LIB)
        on_disk()
    shutil.rmtree(BAD, ignore_errors=True)
    try:
        put_state("failed\\n%s\\n%s" % (version, why))
    except OSError:             # (a full disk)
        os.remove(STATE)
    release()


def confirm():
    """The update works: it stays."""
    if state() == "trying":
        os.remove(STATE)
        on_disk()
        shutil.rmtree(OLD, ignore_errors=True)
    release()


def settle():
    """At each start: an update put in place, or taken back. Whether the
    version in lib is one still to prove itself."""
    now = state()
    if not held and (now in ("trying", "staged", "undo")
                     or os.path.isdir(OLD)):
        mine = lock()
        if mine is None:
            # Another Moonraker is trying the update right now: its to
            # take back, and no second one on top of it. (lib is away for
            # a moment while it is put in place)
            for _ in range(50):
                if os.path.isdir(LIB):
                    break
                time.sleep(.1)
            return False
        if mine:
            held.append(mine)
    try:
        return settling(now)
    finally:
        if state() != "trying":
            release()


def settling(now):
    if now == "undo":
        undo("Moonraker, the printer's server, didn't start with it.")
    elif now == "trying" or (
            os.path.isdir(OLD) and not os.path.isdir(LIB)):
        undo()
    elif now == "staged" and os.path.isdir(NEW) and not (
            # Moonraker restarted in the same process, and the version in
            # it can't take new files: at the next start of the process
            "pushraker" in sys.modules
            and "pushraker.start" not in sys.modules):
        shutil.rmtree(OLD, ignore_errors=True)
        if os.path.exists(OLD):
            raise OSError(OLD + " is in the way")
        with open(os.path.join(LIB, BEGAN), "w") as f:
            f.write("a copy" if os.path.exists(FILES[-1] + COPY)
                    else "no copy")
        put_state("trying")
        try:
            os.rename(LIB, OLD)
            on_disk()
            os.rename(NEW, LIB)
            on_disk()
        except OSError as e:
            undo(e)
            raise
        return True
    return False


def ours():
    return [n for n in list(sys.modules)
            if n == "pushraker" or n.startswith("pushraker.")]


def on_close(part):
    """Moonraker stopping on purpose while the update runs: it works too
    (a crash or a power cut doesn't come by here)."""
    close = getattr(part, "close", None)
    if close is None:
        return

    def closing(*args, **kwargs):
        try:
            confirm()
        except Exception as e:
            logging.info("[pushraker] update: %s", e)
        return close(*args, **kwargs)
    part.close = closing


def load(config):
    if LIB not in sys.path:
        sys.path.append(LIB)
    try:
        from pushraker.component import load_component as real
    except Exception as e:
        e.pushraker_import = True
        raise
    return real(config)


def load_component(config):
    global FILES
    trying, ran = False, sys.modules.get("pushraker")
    try:
        FILES = own_files(config)
    except Exception:           # (an old Moonraker: as install.py wrote)
        pass
    try:
        trying = settle()
    except Exception as e:
        logging.warning("[pushraker] update: %s", e)
    try:
        part = load(config)
    except Exception as e:
        if not trying:
            raise
        logging.exception("[pushraker] the update doesn't load: back to "
                          "the version before")
        undo(e)
        if not getattr(e, "pushraker_import", False):
            # (part of it is in Moonraker already: the next start)
            raise
        for name in ours():
            del sys.modules[name]
        return load(config)
    if trying and ran is not None and sys.modules.get("pushraker") is ran:
        # Moonraker restarted in the same process, and the version that
        # ran before went on (pushraker/start.py): so do its files
        undo("The version before was still running.")
    elif trying:
        try:
            asyncio.get_event_loop().call_later(PROVEN, lambda: (
                threading.Thread(target=confirm, daemon=True).start()))
            on_close(part)
        except Exception as e:
            logging.info("[pushraker] update: %s", e)
    return part
'''


TRIED_NOW = "Another printer of this computer was updated a moment ago. " \
    "Run this again in 3 minutes."


class Stop(Exception):
    """A reason to stop, already worded for the user."""


class NoMoonraker(Stop):
    """No running Moonraker process."""


def say(msg=""):
    print(msg, flush=True)


def warn(msg):
    print("⚠️  " + msg, flush=True)


# ---- finding Moonraker ------------------------------------------------------

def read_proc(path, binary=False):
    try:
        with open(path, "rb") as f:
            data = f.read()
        return data if binary else data.decode("utf-8", "replace")
    except OSError:
        return b"" if binary else ""


def moonraker_processes(proc="/proc"):
    """[(pid, argv)] of the processes that look like Moonraker: a python
    running .../moonraker.py, .../moonraker/server.py or -m moonraker."""
    found = []
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return found
    for pid in sorted(pids, key=int):
        raw = read_proc(os.path.join(proc, pid, "cmdline"), binary=True)
        argv = [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]
        if len(argv) < 2 or "python" not in os.path.basename(argv[0]):
            continue
        script = argv[1]
        if script.endswith("moonraker.py") or \
                script.endswith(os.path.join("moonraker", "server.py")) or \
                (script == "-m" and len(argv) > 2
                 and argv[2] == "moonraker"):
            found.append((int(pid), argv))
    return found


def option(argv, short, long):
    """The value of -x V / --long V / --long=V in a command line."""
    for i, a in enumerate(argv):
        if a in (short, long) and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(long + "="):
            return a.split("=", 1)[1]
    return None


def environ(pid, proc="/proc"):
    raw = read_proc(os.path.join(proc, str(pid), "environ"), binary=True)
    out = {}
    for item in raw.split(b"\0"):
        k, _, v = item.decode("utf-8", "replace").partition("=")
        if k:
            out[k] = v
    return out


def describe(pid, argv, proc="/proc"):
    """What a Moonraker process tells about the installation."""
    try:
        cwd = os.readlink(os.path.join(proc, str(pid), "cwd"))
    except OSError:
        cwd = "/"
    python = argv[0]
    if not os.path.isabs(python):
        python = os.path.realpath(os.path.join(proc, str(pid), "exe"))
    env = environ(pid, proc)
    home = env.get("HOME") or os.path.expanduser("~")
    m = {"pid": pid, "python": python, "argv": argv, "home": home}
    if argv[1] == "-m":
        m["script"] = None
    else:
        script = argv[1]
        if not os.path.isabs(script):
            script = os.path.join(cwd, script)
        m["script"] = os.path.normpath(script)

    def path(v):
        v = os.path.expanduser(v.replace("~", home, 1)
                               if v.startswith("~") else v)
        return os.path.normpath(v if os.path.isabs(v)
                                else os.path.join(cwd, v))
    # (Moonraker's own installer starts "python -m moonraker" and has the
    # rest in the environment: Moonraker takes these where an option is
    # missing)
    m["pythonpath"] = os.pathsep.join(
        path(x) for x in env.get("PYTHONPATH", "").split(os.pathsep) if x)
    d = option(argv, "-d", "--datapath") or env.get("MOONRAKER_DATA_PATH")
    m["data_path"] = path(d) if d else os.path.join(home, "printer_data")
    c = option(argv, "-c", "--configfile") or \
        env.get("MOONRAKER_CONFIG_PATH")
    m["conf"] = path(c) if c else os.path.join(m["data_path"], "config",
                                               "moonraker.conf")
    lg = option(argv, "-l", "--logfile") or env.get("MOONRAKER_LOG_PATH")
    m["log"] = path(lg) if lg else os.path.join(m["data_path"], "logs",
                                                "moonraker.log")
    return m


def components_dir(m, run=None):
    """Moonraker's components folder: next to the script it runs (flat:
    /usr/share/moonraker/components beside moonraker.py; packaged:
    moonraker/components beside server.py), or the installed package's."""
    if m["script"]:
        return os.path.join(os.path.dirname(m["script"]), "components")
    # (from a source folder: Moonraker is only found with the PYTHONPATH it
    # was started with)
    env = dict(os.environ, PYTHONPATH=m["pythonpath"]) \
        if m.get("pythonpath") else None
    out = (run or (lambda py, code: python_run(py, code, env)))(
        m["python"], "import moonraker, os; "
        "print(os.path.dirname(moonraker.__file__))")
    return os.path.join(out.strip(), "components")


def python_run(python, code, env=None):
    r = subprocess.run([python, "-c", code], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True,
                       cwd="/", env=env)
    if r.returncode:
        raise Stop(f"{python} failed: {r.stderr.strip()[-400:]}")
    return r.stdout


PROBE = r"""
import json, sys, importlib
out = {"python": list(sys.version_info[:3])}
for name in ("jinja2", "certifi", "PIL", "pushraker"):
    try:
        mod = importlib.import_module(name)
        out[name] = {"version": str(getattr(mod, "__version__", "?")),
                     "file": getattr(mod, "__file__", "") or ""}
    except Exception as e:
        out[name] = None
try:
    import ssl
    c = ssl.create_default_context()
    out["certificates"] = bool(out["certifi"] or c.cert_store_stats()["x509"]
        or [x for x in (ssl.get_default_verify_paths().capath or "",)
            if x and __import__("os").listdir(x)])
except Exception:
    out["certificates"] = bool(out["certifi"])
print(json.dumps(out))
"""


def version_tuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or "")[:3]) or (0,)


def check_python(m, probe):
    """Refuse below the floor, saying exactly what is missing."""
    problems = []
    py = tuple(probe["python"])
    if py[:2] < MIN_PYTHON:
        problems.append(
            f"Moonraker runs Python {'.'.join(map(str, py))} "
            f"({m['python']}); Pushraker needs Python "
            f"{'.'.join(map(str, MIN_PYTHON))} or newer.")
    for name, least in NEEDS:
        got = probe.get(name)
        if got is None:
            problems.append(
                f"Moonraker's Python ({m['python']}) has no '{name}' "
                f"package; Pushraker needs it"
                + (f" ({'.'.join(map(str, least))} or newer)" if least
                   else "")
                + ". install.py never adds packages to Moonraker's "
                  "Python.")
        elif least and version_tuple(got["version"]) < least:
            problems.append(
                f"Moonraker's Python has {name} {got['version']}; "
                f"Pushraker needs {'.'.join(map(str, least))} or newer. "
                f"install.py doesn't upgrade it.")
    if probe.get("certificates") is False:
        warn("This printer has no list of certificates, neither its own nor "
             "Python's certifi: nothing can be sent to an address with "
             "https://, which most services have.")
    for name, label, least in OPTIONAL:
        got = probe.get(name)
        if got is None:
            warn(f"Moonraker's Python has no {label}: notifications go "
                 f"without spool pictures and preview images.")
        elif version_tuple(got["version"]) < least:
            warn(f"Moonraker's Python has {label} {got['version']}; "
                 f"Pushraker is checked down to "
                 f"{'.'.join(map(str, least))}.")
    return problems


# ---- Moonraker's API ----------------------------------------------------------

def moonraker_port(conf):
    p = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        p.read(conf, encoding="utf-8")
        return p.getint("server", "port", fallback=7125)
    except (configparser.Error, ValueError, UnicodeDecodeError):
        return 7125


def api(port, path, method="GET", timeout=10.):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 method=method,
                                 data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8")).get("result")


def printing_state(port):
    """What the printer does: print_stats.state, "busy" (homing, a mesh,
    heating), or "" when Klipper isn't running (then it isn't printing
    either). Raises Stop when it can't be known: that counts as
    printing."""
    for _ in range(10):
        try:
            info = api(port, "/server/info") or {}
        except (OSError, ValueError) as e:
            raise Stop(f"Moonraker doesn't answer on port {port}: {e}")
        # (a Moonraker that just started says "disconnected", then
        # "startup", whatever Klipper does)
        klippy = info.get("klippy_state")
        if klippy in ("ready", "error", "shutdown"):
            break
        time.sleep(1.)
    if klippy in ("error", "shutdown", "disconnected"):
        return ""
    if klippy != "ready":
        raise Stop(f"Klipper is still starting ({klippy}): run this again "
                   "in a minute.")
    try:
        st = api(port, "/printer/objects/query?print_stats=state"
                       "&idle_timeout=state")["status"]
        state = st["print_stats"]["state"]
        busy = st["idle_timeout"]["state"] == "Printing"
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Stop(f"Couldn't read the printer's state: {e}")
    if state in ("printing", "paused"):
        return state
    if state not in ("standby", "complete", "cancelled", "error"):
        raise Stop(f"Couldn't tell whether the printer is printing (it "
                   f"says '{state}').")
    return "busy" if busy else state


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # No packet is sent: this only picks the interface of the route
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return socket.gethostname()
    finally:
        s.close()


# ---- restarting --------------------------------------------------------------

def restart_method(m, proc="/proc", init_dir="/etc/init.d"):
    """("systemd", unit) | ("initd", script) | ("api", "")."""
    cg = read_proc(os.path.join(proc, str(m["pid"]), "cgroup"))
    unit = re.search(r"/([^/\s]+\.service)\b", cg)
    if unit and shutil.which("systemctl"):
        return "systemd", unit.group(1)
    try:
        names = sorted(os.listdir(init_dir))
    except OSError:
        names = []
    # The init script that starts this Moonraker: it names its script or
    # its config (the Creality Hi's /etc/init.d/moonraker names both). A
    # script for another Moonraker would restart the wrong one.
    marks = [x for x in (m.get("script"), m.get("conf")) if x]
    for name in names:
        if "moonraker" not in name.lower():
            continue
        path = os.path.join(init_dir, name)
        text = read_proc(path)
        if any(x in text for x in marks):
            return "initd", path
    return "api", ""


def restart(m, port):
    how, what = m["restart"]
    if how == "systemd":
        cmd = ["systemctl", "restart", what]
        if os.geteuid() != 0:
            cmd = ["sudo", "-n"] + cmd
        say(f"Restarting Moonraker: {' '.join(cmd)}")
        r = subprocess.run(cmd)
        if r.returncode:
            raise Stop(f"'{' '.join(cmd)}' failed; restart Moonraker "
                       f"yourself and run this again to check.")
    elif how == "initd":
        say(f"Restarting Moonraker: {what} restart")
        r = subprocess.run([what, "restart"])
        if r.returncode:
            raise Stop(f"'{what} restart' failed (exit {r.returncode}).")
    else:
        say("Restarting Moonraker through its API (/server/restart)")
        try:
            api(port, "/server/restart", "POST")
        except (OSError, ValueError):
            pass    # it may close the connection while restarting


def klippy_connected(port):
    """Whether Moonraker is connected to Klipper now (False if it doesn't
    answer): a restart is only expected to bring back what was there."""
    try:
        return bool((api(port, "/server/info", timeout=5.) or {})
                    .get("klippy_connected"))
    except (OSError, ValueError):
        return False


def wait_healthy(port, want_loaded, need_klippy=True, ready=None):
    """Wait for Moonraker to answer again, with pushraker loaded (or not),
    and connected to Klipper if it was before. ready: false while it is
    still the Moonraker from before the restart. Returns (ok, info)."""
    deadline = time.monotonic() + HEALTHY_WAIT
    info = None
    time.sleep(3.)
    while time.monotonic() < deadline:
        try:
            info = api(port, "/server/info", timeout=5.)
        except (OSError, ValueError):
            info = None
        if info and (ready is None or ready()):
            comps = info.get("components") or []
            failed = info.get("failed_components") or []
            if want_loaded and PACKAGE in failed:
                return False, info
            if (PACKAGE in comps) == want_loaded and \
                    (info.get("klippy_connected") or not need_klippy):
                return True, info
        time.sleep(2.)
    return False, info


def log_lines(path, words=("pushraker", "Traceback", "Error"), n=25):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-3000:]
    except OSError:
        return []
    return [ln.rstrip() for ln in lines if any(w in ln for w in words)][-n:]


# ---- the wheel ------------------------------------------------------------------

def pick_wheel(meta):
    """(url, sha256, filename) of the pure-Python wheel in PyPI's JSON."""
    for f in meta.get("urls") or []:
        if f.get("packagetype") == "bdist_wheel" and \
                f.get("filename", "").endswith("-py3-none-any.whl"):
            return f["url"], (f.get("digests") or {}).get("sha256", ""), \
                f["filename"]
    raise Stop("PyPI lists no pure-Python wheel for this Pushraker version.")


def fetch_wheel(version, workdir):
    url = f"{PYPI}/{version}/json" if version else f"{PYPI}/json"
    say(f"Looking up Pushraker {version or '(latest)'} on PyPI")
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            meta = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise Stop(f"PyPI: {e.code} for {url}"
                   + (" (no such version?)" if e.code == 404 else ""))
    except OSError as e:
        raise Stop(f"Can't reach PyPI ({e}). Download the wheel elsewhere "
                   f"and use --wheel FILE.")
    wurl, sha, name = pick_wheel(meta)
    if not sha:
        raise Stop("PyPI gave no sha256 for the wheel; not installing it.")
    path = os.path.join(workdir, name)
    say(f"Downloading {name}")
    with urllib.request.urlopen(wurl, timeout=120) as r, \
            open(path, "wb") as f:
        shutil.copyfileobj(r, f)
    got = sha256(path)
    if got != sha:
        raise Stop(f"The download's sha256 is {got}, PyPI says {sha}: "
                   f"not installing it.")
    say(f"sha256 checked: {sha}")
    return path



def page_answers(port, path):
    """The settings page answers at this address (the short one needs
    pushraker 0.5 and a Moonraker that serves it)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}",
                                    timeout=10) as r:
            return r.status == 200
    except Exception:
        return False

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def unpack(wheel, new):
    """The wheel's files into the folder new, emptied first. Its version."""
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(new)
    with zipfile.ZipFile(wheel) as z:
        for name in z.namelist():
            target = os.path.normpath(os.path.join(new, name))
            if not target.startswith(new + os.sep):
                raise Stop(f"The wheel has an unsafe path: {name}")
        z.extractall(new)
    for need in ("component.py", "__main__.py", "compat.py"):
        if not os.path.isfile(os.path.join(new, PACKAGE, need)):
            shutil.rmtree(new, ignore_errors=True)
            raise Stop(f"The wheel has no {PACKAGE}/{need}: too old for "
                       f"install.py (pushraker with older-Moonraker "
                       f"support is needed).")
    with open(os.path.join(new, PACKAGE, "__init__.py"),
              encoding="utf-8") as f:
        v = re.search(r"__version__\s*=\s*['\"]([^'\"]+)", f.read())
    return v.group(1) if v else "?"


def low_priority():
    try:
        os.nice(19)
    except OSError:
        pass


def precompile(m, lib):
    """Pushraker's files compiled now, here, with Moonraker's own Python:
    otherwise Moonraker compiles them itself when it next starts, which
    takes about 40 MB of its memory and keeps most of it. Not fatal."""
    try:
        subprocess.run([m["python"], "-m", "compileall", "-q",
                        os.path.join(lib, PACKAGE)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       cwd="/", timeout=300, preexec_fn=low_priority)
    except Exception as e:
        say(f"  (not compiled ahead: {e})")


def free_mb():
    m = re.search(r"MemAvailable:\s+(\d+)", read_proc("/proc/meminfo"))
    return int(m.group(1)) // 1024 if m else -1


def enough_memory(a):
    """Refuse on a printer that is too short of memory, before anything
    changes."""
    text = read_proc("/proc/meminfo")
    free = [int(x) // 1024 for x in re.findall(
        r"^(?:MemAvailable|SwapFree):\s+(\d+)", text, re.M)]
    if "MemAvailable" in text and sum(free) < COMPILE_MB and \
            not getattr(a, "low_memory", False):
        raise Stop(f"The printer has only {sum(free)} MB of memory free, and "
                   f"this needs {COMPILE_MB} MB for a moment. Nothing was "
                   "changed. Restart the printer, then try again before you "
                   "print." + (" (To do it all the same: --low-memory)"
                               if sys.stdout.isatty() else ""))


def check_import(m, lib):
    """Refuse a Pushraker that Moonraker's Python can't import, while
    nothing has changed yet. Not on a printer that is short of memory: it
    is loaded once more here."""
    if 0 <= free_mb() < IMPORT_MB:
        say("  (not tried ahead: the printer is short of memory)")
        return
    code = ("import sys; sys.path[:0] = [sys.argv[1]]; "
            f"import {PACKAGE}.component as c; c.load_component")
    try:
        r = subprocess.run([m["python"], "-c", code, lib],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           universal_newlines=True, cwd="/",
                           timeout=IMPORT_WAIT, preexec_fn=low_priority)
    except subprocess.TimeoutExpired:
        raise Stop(f"This Pushraker didn't load within {IMPORT_WAIT:.0f} s "
                   "when it was tried.")
    if r.returncode:
        raise Stop("This Pushraker doesn't load with Moonraker's Python: "
                   + r.stderr.strip()[-400:])


# ---- the package's own installer ---------------------------------------------------

def cli_args(m, a):
    args = ["--moonraker-dir", os.path.dirname(m["components"]),
            "--components-dir", m["components"],
            "--data-dir", m["data_path"],
            "--moonraker-conf", m["conf"],
            "--site-packages", m["lib"],
            "--backup", BACKUP]
    if a.name:
        args += ["--name", a.name]
    if not a.klipper:
        args.append("--no-klipper")
    return args


def run_cli(m, command, args, lib=""):
    """The package's own command; lib: the copy to run it from."""
    env = dict(os.environ, PYTHONPATH=lib or m["lib"],
               PYTHONDONTWRITEBYTECODE="1", PUSHRAKER_INSTALLER="1")
    try:
        r = subprocess.run([m["python"], "-m", PACKAGE, command] + args,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, cwd="/", env=env,
                           timeout=600)
    except subprocess.TimeoutExpired:
        raise Stop(f"python -m pushraker {command} didn't finish within 10 "
                   "minutes.")
    for line in r.stdout.splitlines():
        say("  " + line)
    if r.returncode:
        raise Stop(f"python -m pushraker {command} failed "
                   f"(exit {r.returncode}).")


def put_whole(path, text, st):
    """A file written whole or not at all (a full disk, the power going):
    beside it, on the disk, read back, then renamed over it. st: the
    os.stat whose mode and owner it gets."""
    data = text.encode("utf-8", "surrogateescape")
    tmp = path + ".tmp"
    try:
        disk = os.statvfs(os.path.dirname(os.path.abspath(path)))
        free = disk.f_bfree if os.geteuid() == 0 else disk.f_bavail
        if disk.f_blocks and free * disk.f_frsize < len(data):
            raise OSError("the disk is full")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        with open(tmp, "rb") as f:
            if f.read() != data:
                raise OSError("it wasn't written whole")
        os.chmod(tmp, st.st_mode & 0o777)
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise Stop(f"{path} couldn't be written "
                   f"({e.strerror or e}), so it was left as it was.")


def remove_by_hand(m):
    """Uninstall without the package (its folder already gone): the
    component file, and the [pushraker] section of moonraker.conf."""
    shim = os.path.join(m["components"], "pushraker.py")
    if os.path.isfile(shim):
        with open(shim, encoding="utf-8", errors="replace") as f:
            ours = "pushraker" in f.read()
        if ours:
            os.remove(shim)
            say(f"  Removed {shim}")
    try:
        with open(m["conf"], encoding="utf-8",
                  errors="surrogateescape") as f:
            lines = f.read().splitlines(True)
    except OSError:
        return
    out, skip = [], False
    for ln in lines:
        # A header, with or without a comment after it
        head = re.match(r"^(\[.*?\])\s*(?:[#;].*)?$", ln.strip())
        if head:
            skip = head.group(1).replace(" ", "").lower() == "[pushraker]"
            if skip:
                continue
        if not skip:
            out.append(ln)
    if out != lines:
        st = os.stat(m["conf"])
        if not os.path.exists(m["conf"] + BACKUP):
            put_whole(m["conf"] + BACKUP, "".join(lines), st)
        put_whole(m["conf"], "".join(out), st)
        say(f"  Removed [pushraker] from {m['conf']}")


# ---- main ------------------------------------------------------------------------

def parse(argv):
    p = argparse.ArgumentParser(
        prog="install.py",
        description="Install Pushraker into the running Moonraker.")
    p.add_argument("--uninstall", action="store_true",
                   help="take Pushraker out again (settings are kept)")
    p.add_argument("--purge", action="store_true",
                   help="with --uninstall: remove the settings, secrets, "
                        "history, plugins and logs too")
    p.add_argument("--version", default="",
                   help="the Pushraker version from PyPI (default: latest)")
    p.add_argument("--wheel", default="",
                   help="install this wheel file instead of downloading one")
    p.add_argument("--name", default="",
                   help="the printer's default name in notifications")
    p.add_argument("--install-dir", default="",
                   help="where Pushraker's code goes (default: "
                        "pushraker-install/ next to Moonraker's data folder; "
                        "an existing folder must be empty or install.py's)")
    p.add_argument("--klipper", action="store_true",
                   help="also add Pushraker's Klipper macro file and an "
                        "[include] for it to printer.cfg (for the print-end "
                        "snapshot hooks; Klipper needs a restart)")
    p.add_argument("--low-memory", action="store_true",
                   help="also with little memory free (Moonraker may be "
                        "ended by the system for it)")
    p.add_argument("--no-restart", action="store_true",
                   help="change the files only; restart Moonraker yourself")
    p.add_argument("--pid", type=int, default=0,
                   help="the Moonraker process to use when there are several")
    return p.parse_args(argv)


def started_in(m):
    """The current folder, when it is this Moonraker's install folder, or
    "": the Update button of 0.5.0b1 and b2 runs install.py in the folder
    Pushraker is in, and doesn't say that it isn't the usual one."""
    try:
        here = os.getcwd()
    except OSError:             # (deleted)
        return ""
    was = read_marker(here)
    return here if was and os.path.realpath(was["conf"]) == \
        os.path.realpath(m["conf"]) else ""


def find(a, proc="/proc"):
    procs = moonraker_processes(proc)
    if a.pid:
        procs = [(p, argv) for p, argv in procs if p == a.pid]
    if not procs:
        raise NoMoonraker("No running Moonraker found (no python process running "
                   "moonraker.py, moonraker/server.py or -m moonraker). "
                   "Start Moonraker and run this again.")
    if len(procs) > 1:
        raise Stop("Several Moonrakers are running; choose one with --pid:\n"
                   + "\n".join(f"  {p}: {' '.join(argv)}"
                               for p, argv in procs))
    m = describe(*procs[0], proc=proc)
    m["components"] = components_dir(m)
    m["restart"] = restart_method(m, proc)
    install_dir = os.path.abspath(os.path.expanduser(
        a.install_dir or started_in(m)
        or os.path.join(os.path.dirname(m["data_path"]), DEFAULT_DIR)))
    m["install_dir"] = install_dir
    m["lib"] = os.path.join(install_dir, "lib")
    m["port"] = moonraker_port(m["conf"])
    m["proc"] = proc
    return m


def show(m):
    say(f"Moonraker: {'pid ' + str(m['pid']) if m.get('pid') else 'not running'}"
        f", {m['python']}")
    say(f"  components: {m['components']}")
    say(f"  config:     {m['conf']}")
    say(f"  data:       {m['data_path']}")
    say(f"  restart:    {m['restart'][0]} {m['restart'][1]}".rstrip())
    say(f"  Pushraker:  {m['lib']}")


def check_floor(m):
    problems = []
    if not os.path.isdir(m["components"]):
        problems.append(f"Moonraker's components folder isn't at "
                        f"{m['components']}.")
    elif not os.path.isfile(os.path.join(m["components"], "job_state.py")):
        problems.append(
            f"This Moonraker has no job_state component "
            f"({m['components']}/job_state.py; upstream Moonraker has had "
            f"it since November 2021). Pushraker needs its print job "
            f"events.")
    if not os.path.isfile(m["conf"]):
        problems.append(f"moonraker.conf isn't at {m['conf']}.")
    elif not os.access(m["conf"], os.W_OK):
        problems.append(f"{m['conf']} isn't writable by this user.")
    if os.path.isdir(m["components"]) and \
            not os.access(m["components"], os.W_OK):
        problems.append(f"{m['components']} isn't writable by this user.")
    probe = json.loads(python_run(m["python"], PROBE))
    problems += check_python(m, probe)
    own = probe.get(PACKAGE)
    if own and not os.path.realpath(own["file"]).startswith(
            os.path.realpath(m["lib"]) + os.sep):
        problems.append(
            f"Pushraker {own['version']} is already installed in "
            f"Moonraker's Python ({own['file']}); it would be used instead "
            f"of this one. Update that one with pip and "
            f"'python -m pushraker install', or remove it first.")
    if problems:
        raise Stop("Can't install Pushraker here:\n" + "\n".join(
            "  - " + p for p in problems)
            + "\nIf this is a printer Pushraker should support, report "
              "these lines at https://github.com/noon92/pushraker/issues")
    return probe


def marker(install_dir):
    return os.path.join(install_dir, MARKER)


def claim_dir(install_dir):
    """The install folder is new, empty or install.py's own; anything
    else (a clone of the repo, a home folder) is left alone."""
    if not os.path.isdir(install_dir):
        if os.path.exists(install_dir):
            raise Stop(f"{install_dir} exists and isn't a folder; choose "
                       f"another --install-dir.")
        return
    if os.listdir(install_dir) and not os.path.isfile(marker(install_dir)):
        raise Stop(f"{install_dir} already exists and wasn't made by "
                   f"install.py (no {MARKER} in it); choose another "
                   f"--install-dir, or empty it.")


RECORDED = ("python", "components", "conf", "data_path", "log", "port",
            "restart", "install_dir", "lib")


def same_conf(a, b):
    return os.path.realpath(a["conf"]) == os.path.realpath(b["conf"])


def has_section(conf):
    try:
        with open(conf, encoding="utf-8", errors="replace") as f:
            return any(re.match(r"^\[\s*pushraker\s*\]\s*(?:[#;].*)?$",
                                ln.strip().lower()) for ln in f)
    except OSError:
        return False


def recorded_others(m):
    """The other Moonrakers the marker of m's install folder knows
    (several printers on one host share the folder: their data folders
    lie side by side) whose moonraker.conf still has [pushraker]."""
    was = read_marker(m["install_dir"])
    out = []
    for rec in ([was] + list(was.get("also") or ()) if was else ()):
        if not isinstance(rec, dict) or \
                not all(k in rec for k in RECORDED):
            continue
        if same_conf(rec, m) or any(same_conf(rec, o) for o in out) or \
                not has_section(rec["conf"]):
            continue
        out.append({k: rec[k] for k in RECORDED})
    return out


def others(m):
    """The other Moonrakers that still load Pushraker from m's install
    folder or through m's component file (one Moonraker checkout, several
    printers): recorded in the marker, or running now. While there is
    one, an uninstall leaves both in place."""
    out = recorded_others(m)
    proc = m.get("proc") or "/proc"
    for pid, argv in moonraker_processes(proc):
        if pid == m.get("pid"):
            continue
        try:
            o = describe(pid, argv, proc=proc)
            if same_conf(o, m) or any(same_conf(o, x) for x in out) or \
                    not has_section(o["conf"]):
                continue
            o["components"] = components_dir(o)
            folder = os.path.join(os.path.dirname(o["data_path"]),
                                  DEFAULT_DIR)
            if os.path.realpath(o["components"]) != \
                    os.path.realpath(m["components"]) and \
                    os.path.realpath(folder) != \
                    os.path.realpath(m["install_dir"]):
                continue
            o.update(restart=restart_method(o, proc),
                     port=moonraker_port(o["conf"]),
                     install_dir=m["install_dir"], lib=m["lib"])
        except Exception:       # (a process that went away, a Stop)
            continue
        out.append({k: o[k] for k in RECORDED})
    return out


def write_marker(m, version):
    data = {k: m[k] for k in RECORDED}
    also = recorded_others(m)
    if also:
        data["also"] = also
    data["version"] = version
    data["installed"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(marker(m["install_dir"]) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(marker(m["install_dir"]) + ".tmp", marker(m["install_dir"]))


def read_marker(install_dir):
    try:
        with open(marker(install_dir), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not all(k in data for k in RECORDED):
        return None
    data["restart"] = tuple(data["restart"])
    data["pid"] = 0
    data["script"] = None
    return data


def recorded_installs(a):
    """The install folders install.py made, from --install-dir or the
    usual places."""
    import glob
    if a.install_dir:
        dirs = [os.path.abspath(os.path.expanduser(a.install_dir))]
    else:
        dirs = []
        for base in SEARCH:
            for d in glob.glob(os.path.join(os.path.expanduser(base),
                                            DEFAULT_DIR)):
                dirs.append(os.path.abspath(d))
    out = []
    for d in dict.fromkeys(dirs):
        m = read_marker(d)
        if m is not None:
            out.append(m)
    return out


def ensure_idle(m, a):
    if a.no_restart:
        return
    try:
        state = printing_state(m["port"])
    except Stop as e:
        raise Stop(f"{e}\nMoonraker isn't restarted unless the printer says "
                   "that nothing is printing (or use --no-restart and "
                   "restart Moonraker yourself).")
    if state in ("printing", "paused"):
        raise Stop(f"The printer is {state}: Moonraker can't be restarted "
                   f"now. Run this again when the print is over (or use "
                   f"--no-restart and restart Moonraker later).")


def restart_idle(m, rescue=False):
    """Moonraker restarted, unless a print started since ensure_idle asked
    (a download and an unpack take minutes), or the printer doesn't say.
    rescue: Moonraker was just restarted, with nothing printing, and
    doesn't work: a Moonraker that doesn't answer is restarted again then
    (that never ends a print: Klipper prints by itself). Whether it was."""
    try:
        state = printing_state(m["port"])
    except Stop as e:
        if not rescue:
            warn(f"{e}\nMoonraker wasn't restarted.")
            return False
        state = ""
    if state in ("printing", "paused"):
        warn(f"The printer is {state} now: Moonraker wasn't restarted.")
        return False
    restart(m, m["port"])
    return True


def restart_klipper(m):
    """Klipper reads the macro file only when it starts. Asked again right
    before: a print started since the first check would end with it. Only
    when it's known that nothing prints."""
    try:
        state = printing_state(m["port"])
    except Stop:
        state = "not answering"
    if state in ("printing", "paused", "busy", "not answering"):
        say(f"The printer is {state}: Klipper wasn't restarted. It loads "
            "Pushraker's macros when it next starts.")
        return
    try:
        # (a Creality with motor boards of its own can't home after
        # RESTART: harnesses/creality, restart_call)
        objs = (api(m["port"], "/printer/objects/list") or {}).get(
            "objects") or []
        api(m["port"], "/printer/firmware_restart" if "motor_control" in objs
            else "/printer/restart", "POST")
        say("Klipper restarted to load Pushraker's macros.")
    except (OSError, ValueError):
        warn("Restart Klipper (RESTART in the console) to load "
             "pushraker's macros.")


def settings_files(m):
    """Pushraker's secrets and settings (pushraker/compat.py, config_dir:
    beside moonraker.conf when that is in the data path)."""
    data, here = m["data_path"], os.path.dirname(m["conf"])
    top = os.path.realpath(data)
    if os.path.commonpath([os.path.realpath(here), top]) != top:
        here = os.path.join(data, "config")
    return [os.path.join(data, "pushraker.secrets"),
            os.path.join(here, "pushraker.conf")]


def loader(m):
    """components/pushraker.py's text for this install, and its functions
    (install.py uses the same)."""
    text = LOADER.replace("@FOLDER@", repr(m["install_dir"])).replace(
        "@FILES@", repr(settings_files(m)))
    names = {}
    exec(compile(text, "pushraker-loader", "exec"), names)
    return text, names


def write_loader(m, text):
    path = os.path.join(m["components"], "pushraker.py")
    # (python -m pushraker install wrote one there: its mode and owner)
    st = os.stat(path if os.path.exists(path) else m["conf"])
    put_whole(path, text, st)


def owned_by_moonraker(m):
    """Moonraker puts updates in place itself, so its user owns the
    folder, also when root ran this."""
    try:
        st = os.stat(f"/proc/{m['pid']}")
        if os.geteuid() != 0 or st.st_uid == 0:
            return
        for top, _dirs, files in os.walk(m["install_dir"]):
            for path in [top] + [os.path.join(top, f) for f in files]:
                os.chown(path, st.st_uid, st.st_gid, follow_symlinks=False)
    except OSError as e:
        say(f"  (the folder's owner stays: {e})")


def pushraker_loaded(port):
    try:
        return PACKAGE in ((api(port, "/server/info") or {})
                           .get("components") or [])
    except (OSError, ValueError):
        return False


def prepare(a, m, names):
    """The new version complete in lib.new, tried, and the two things
    Moonraker needs written. Returns (its version, whether it is an
    update). What fails here changes nothing about the version that
    runs."""
    lib, new = m["lib"], names["NEW"]
    # What an update that was stopped left behind
    if names["state"]() == "trying" and pushraker_loaded(m["port"]):
        names["confirm"]()
    elif names["state"]() == "trying" and names["lock"]() is None:
        # (another printer of this computer runs it: not to be taken back)
        raise Stop(TRIED_NOW)
    elif names["state"]() in ("trying", "undo") or (
            os.path.isdir(names["OLD"]) and not os.path.isdir(lib)):
        names["undo"]()
    if names["state"]():
        os.remove(names["STATE"])
        names["on_disk"]()
    enough_memory(a)
    update = os.path.isdir(lib)
    # (its own name: what a power cut left there goes)
    work = os.path.join(m["install_dir"], "download")
    shutil.rmtree(work, ignore_errors=True)
    try:
        os.makedirs(work)
        if a.wheel:
            wheel = os.path.abspath(a.wheel)
            say(f"Using {wheel} (sha256 {sha256(wheel)})")
        else:
            wheel = fetch_wheel(a.version, work)
        version = unpack(wheel, new)
        shutil.rmtree(work, ignore_errors=True)
        say(f"Pushraker {version} unpacked into {new if update else lib}")
        precompile(m, new)
        check_import(m, new)
        # (every file on the disk, before anything says it is complete)
        os.sync()
        if not update:
            os.rename(new, lib)
        run_cli(m, "install", cli_args(m, a), new if update else lib)
        write_loader(m, loader(m)[0])
        owned_by_moonraker(m)
        if update:
            os.sync()
            names["put_state"]("staged\n" + version)
    except BaseException as e:
        shutil.rmtree(new, ignore_errors=True)
        if isinstance(e, (Stop, OSError, zipfile.BadZipFile)):
            raise Stop(str(e) + (
                "\nNothing changed: the Pushraker that was installed is "
                "still in use." if update else ""))
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return version, update


def back_to_before(m, names, version, was_loaded, need_klippy):
    """An update that didn't work: the version before, running again.
    Returns only when that one doesn't run either and never did."""
    if names["state"]() == "trying":
        try:
            names["put_state"]("undo")
        except OSError:
            # (a full disk: over the word that is there. Moonraker
            # stopping would otherwise say that the update works)
            try:
                with open(names["STATE"], "r+") as f:
                    f.write("undo")
                    f.truncate()
            except OSError:
                pass
    kept = f"Pushraker {version} didn't work. "
    if not restart_idle(m, rescue=True):
        raise Stop(kept + "The version before is put back when Moonraker "
                   "next starts: restart it when the print is over.")
    ok, info = wait_healthy(
        m["port"], True, need_klippy,
        lambda: names["state"]() not in ("undo", "trying"))
    if ok:
        raise Stop(kept + "The version before is back, and running.")
    if was_loaded or PACKAGE in ((info or {}).get("components") or []):
        raise Stop(kept + "The version before is back in place, but "
                   + ("Klipper isn't connected yet: check it."
                      if info else
                      f"Moonraker doesn't answer yet: check it ({m['log']})."
                      ))


def install(a, m):
    probe = check_floor(m)
    ensure_idle(m, a)
    claim_dir(m["install_dir"])
    os.makedirs(m["install_dir"], exist_ok=True)
    if not os.path.isfile(marker(m["install_dir"])):
        # Marked at once: a download or unpack that fails leaves a folder
        # the next run recognises as its own
        write_marker(m, "?")
    names = loader(m)[1]
    was_loaded = pushraker_loaded(m["port"])
    version, update = prepare(a, m, names)

    def installed():
        try:
            write_marker(m, version)
        except OSError as e:
            say(f"  ({marker(m['install_dir'])}: {e})")
    if not update:
        installed()
    until = " Until then the version before goes on." if update else ""
    if a.no_restart:
        say("Restart Moonraker to load Pushraker." + until)
        return 0
    # Klipper down or in error before: not a reason to undo the install
    need_klippy = klippy_connected(m["port"])
    if not restart_idle(m):
        say("Restart Moonraker when the print is over to load Pushraker"
            + (", then Klipper to load its macros." if a.klipper else ".")
            + until)
        return 0
    ok, info = wait_healthy(m["port"], True, need_klippy, (
        lambda: names["state"]() != "staged") if update else None)
    state = names["state"]() if update else ""
    if state == "staged" and info and m["restart"][0] == "api":
        # (Moonraker restarted in the same process, with the file from
        # before this install.py)
        say(f"Pushraker {version} is loaded when the printer next starts."
            + until)
        return 0
    if update and info and (state == "staged" or ok and state == "failed"):
        for line in log_lines(m["log"]):
            say("  " + line)
        # (another printer of this computer tries one: names["lock"])
        busy = state == "staged" and names["lock"]() is None
        if state == "staged":
            os.remove(names["STATE"])
            shutil.rmtree(names["NEW"], ignore_errors=True)
        if busy:
            raise Stop(TRIED_NOW)
        raise Stop(f"Pushraker {version} couldn't be "
                   + ("put in place" if state == "staged" else "loaded")
                   + ". The version before is still running.")
    if ok:
        # (an update stays "trying": Moonraker's file for Pushraker keeps
        # the version before until this one has run for PROVEN seconds)
        if update:
            installed()
    else:
        warn("Moonraker didn't come back with Pushraker loaded within "
             f"{HEALTHY_WAIT:.0f} s. "
             + ("Going back to the version before." if update
                else "Taking Pushraker out again."))
        for line in log_lines(m["log"]):
            say("  " + line)
        if update:
            back_to_before(m, names, version, was_loaded, need_klippy)
        # (not another Moonraker's component file: take_out)
        take_out(a, m)
        if not restart_idle(m, rescue=True):
            raise Stop("Pushraker was removed again. Restart Moonraker "
                       "when the print is over.")
        back, _ = wait_healthy(m["port"], False, need_klippy)
        raise Stop("Pushraker was removed again; Moonraker is "
                   + ("running." if back else
                      "NOT answering: check it (" + m["log"] + ")."))
    if a.klipper:
        if klippy_connected(m["port"]):
            restart_klipper(m)
        else:
            say("Klipper isn't connected: it loads Pushraker's macros when "
                "it next starts.")
    say("")
    say(f"Pushraker {version} is running in Moonraker "
        f"(Python {'.'.join(map(str, probe['python']))}).")
    if update:
        say("Leave the printer on for 3 minutes. Until then, the version "
            "before comes back if this one stops working.")
    page = PAGE_SHORT if page_answers(m["port"], PAGE_SHORT) else PAGE
    say(f"Settings page (served by Moonraker): "
        f"http://{lan_ip()}:{m['port']}{page}")
    say("  (Through the printer's own web interface only where its web "
        "server is set up for it: see the README.)")
    say(f"Settings file: {os.path.join(m['data_path'], 'config', 'pushraker.conf')}")
    say("Run this command again to update, or after a firmware update "
        "removed it; the settings are kept.")
    return 0


def installed_in(m):
    """Whether this Moonraker has pushraker's component file or section."""
    # (the component file alone says nothing while another Moonraker
    # keeps it)
    if os.path.isfile(os.path.join(m["components"], "pushraker.py")) \
            and not others(m):
        return True
    try:
        with open(m["conf"], encoding="utf-8", errors="replace") as f:
            return any(ln.strip().replace(" ", "").lower() == "[pushraker]"
                       for ln in f)
    except OSError:
        return False


def take_out(a, m):
    # Another Moonraker loads Pushraker through the same component file:
    # only this one's [pushraker] goes
    shim = os.path.join(m["components"], "pushraker.py")
    text = st = None
    if others(m) and os.path.isfile(shim):
        try:
            st = os.stat(shim)
            with open(shim, encoding="utf-8",
                      errors="surrogateescape") as f:
                text = f.read()
        except OSError:
            text = None
    try:
        take_out_files(a, m)
    finally:
        if text is not None and not os.path.exists(shim):
            put_whole(shim, text, st)


def take_out_files(a, m):
    args = cli_args(m, a)
    if a.purge:
        args.append("--purge")
    try:
        run_cli(m, "uninstall", args)
    except Stop:
        remove_by_hand(m)
    if not os.path.isfile(os.path.join(m["lib"], PACKAGE, "__main__.py")):
        remove_by_hand(m)
    plain_includes(m)


def plain_includes(m):
    """On a Creality (a Hi, a K2), Pushraker's files that stay behind are
    included by their plain names: a pattern ends every print started from
    Fluidd, and the uninstall of a version before 0.5.0b3 leaves one
    (pushraker/__main__.py, plain_includes)."""
    folder = os.path.join(m["data_path"], "config")
    path = os.path.join(folder, "printer.cfg")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().splitlines(True)
        st = os.stat(path)
    except OSError:
        return
    if not any(re.match(r"\[(include box\.cfg|box|filament_rack)\]",
                        ln.strip()) for ln in lines):
        return
    new = {}
    for pattern, name in (("pushraker.cf?", "pushraker.cfg"),
                          ("pushraker.cf[g]", "pushraker.cfg"),
                          ("pushraker_wrap.con?", "pushraker_wrap.conf")):
        # (its file gone: by its plain name Klipper wouldn't start)
        new[f"[include {pattern}]"] = f"[include {name}]\n" \
            if os.path.isfile(os.path.join(folder, name)) else ""
    text = "".join(new.get(ln.strip(), ln) for ln in lines)
    if text != "".join(lines):
        put_whole(path, text, st)


def remove_install_dir(m):
    keep = others(m)
    if keep:
        say(f"Kept Pushraker's code ({m['install_dir']}) and "
            f"{os.path.join(m['components'], 'pushraker.py')}: another "
            "Moonraker here still uses them ("
            + ", ".join(o["conf"] for o in keep) + ").")
        if os.path.isfile(marker(m["install_dir"])) and \
                not has_section(m["conf"]):
            # (the record is the next one's now)
            was = read_marker(m["install_dir"]) or {}
            try:
                write_marker(keep[0], was.get("version", "?"))
            except OSError as e:
                say(f"  ({marker(m['install_dir'])}: {e})")
        return
    if os.path.isfile(marker(m["install_dir"])):
        shutil.rmtree(m["install_dir"], ignore_errors=True)
        say(f"Removed {m['install_dir']}")
    elif os.path.isdir(m["install_dir"]):
        say(f"Left {m['install_dir']} alone: it isn't marked as "
            f"install.py's ({MARKER}).")


def remove_data(m):
    """--purge: the settings, history, pictures, plugins and logs (the same as
    pushraker/__main__.py's; that code is gone by now). Not before
    Moonraker has restarted: Pushraker writes there as it stops."""
    # (the settings and tokens: python -m pushraker uninstall does it, where
    # it can still run)
    for path in settings_files(m):
        there, base = os.path.split(path)
        try:
            names = sorted(os.listdir(there))
        except OSError:
            continue
        for name in names:
            if name == base or name.startswith(tuple(
                    base + x for x in (".before-upgrade", ".unread", ".last"))):
                try:
                    os.remove(os.path.join(there, name))
                    say(f"Removed {os.path.join(there, name)}")
                except OSError as e:
                    say(f"  ({os.path.join(there, name)}: {e})")
    folder = os.path.join(m["data_path"], "pushraker")
    if os.path.isdir(folder) and not os.path.islink(folder):
        shutil.rmtree(folder, ignore_errors=True)
        say(("Couldn't remove " if os.path.isdir(folder) else "Removed ")
            + folder)
    logs = os.path.join(m["data_path"], "logs")
    try:
        names = sorted(os.listdir(logs))
    except OSError:
        names = []
    for name in names:
        if re.fullmatch(r"pushraker\.log(\.\d+)?", name):
            try:
                os.remove(os.path.join(logs, name))
                say(f"Removed {os.path.join(logs, name)}")
            except OSError as e:
                say(f"  ({os.path.join(logs, name)}: {e})")


def runs_on(m):
    """Moonraker still runs Pushraker from the install folder (taken out,
    not restarted yet: a print): its code stays until it no longer does.
    Whether it does, said."""
    if not (m.get("pid") and m.get("port")
            and pushraker_loaded(m["port"])):
        return False
    say(f"Moonraker still runs Pushraker, so its code stays at "
        f"{m['install_dir']}. Restart Moonraker (when the print is over) "
        "and run this again to remove it.")
    return True


def uninstall(a, m):
    if not installed_in(m):
        say(f"Pushraker isn't in this Moonraker ({m['conf']}): nothing to "
            f"take out, nothing restarted.")
        if not runs_on(m):
            remove_install_dir(m)
            if a.purge:
                remove_data(m)
        return 0
    ensure_idle(m, a)
    need_klippy = klippy_connected(m["port"])
    take_out(a, m)
    if not a.no_restart:
        if not restart_idle(m):
            # (its code stays until Moonraker no longer runs it)
            say("Pushraker is taken out of Moonraker's settings. When the "
                "print is over, restart Moonraker and run this again to "
                "remove Pushraker's files.")
            return 0
        ok, _ = wait_healthy(m["port"], False, need_klippy)
        if not ok:
            raise Stop("Moonraker didn't come back healthy without "
                       f"pushraker; check it ({m['log']}). Pushraker's "
                       f"code is left at {m['install_dir']}.")
    elif runs_on(m):
        say("Pushraker is taken out of Moonraker's settings"
            + ("." if a.purge else "; its settings are kept."))
        return 0
    remove_install_dir(m)
    if a.purge:
        remove_data(m)
    say("Pushraker is uninstalled"
        + ("." if a.purge else "; its settings are kept (--purge removes "
           "them)."))
    return 0


def uninstall_offline(a, why):
    """--uninstall with no Moonraker running (the case that matters most:
    it doesn't start any more): the paths recorded at install, then start
    Moonraker. There is no printing check (it would go through Moonraker);
    starting Moonraker doesn't touch a print Klipper is running."""
    found = recorded_installs(a)
    if not found:
        raise Stop(f"{why}\nNo install made by install.py found either "
                   f"(looked for {DEFAULT_DIR}/{MARKER} in "
                   f"{', '.join(SEARCH)}); give --install-dir.")
    if len(found) > 1:
        raise Stop("Several installs found; choose one with --install-dir:\n"
                   + "\n".join("  " + m["install_dir"] for m in found))
    m = found[0]
    say("That Moonraker isn't running; uninstalling from what install.py "
        f"recorded in {marker(m['install_dir'])}")
    show(m)
    take_out(a, m)
    how, what = m["restart"]
    if a.no_restart or how == "api":
        remove_install_dir(m)
        if a.purge:
            remove_data(m)
        say("Start Moonraker yourself now"
            + ("." if a.no_restart else " (it has no service install.py "
               "knows how to start)."))
        return 0
    restart(m, m["port"])
    ok, _ = wait_healthy(m["port"], False, False)
    remove_install_dir(m)
    if a.purge:
        remove_data(m)
    if not ok:
        raise Stop(f"Pushraker is out, but Moonraker didn't answer within "
                   f"{HEALTHY_WAIT:.0f} s: check its log ({m['log']}).")
    say("Moonraker is running again, without Pushraker.")
    return 0


def choose_uninstall(a, proc):
    """The Moonraker to take pushraker out of: the running one whose
    config is the one recorded at install; else, with an install recorded
    (and --install-dir naming it, or none running), from the record with
    Moonraker down. Never another Moonraker that merely happens to run."""
    recorded = recorded_installs(a)
    try:
        live = find(a, proc)
    except NoMoonraker as e:
        return uninstall_offline(a, str(e))
    for rec in recorded:
        if any(isinstance(r, dict) and "conf" in r and same_conf(r, live)
               for r in [rec] + list(rec.get("also") or ())):
            live.update(install_dir=rec["install_dir"], lib=rec["lib"])
            show(live)
            return uninstall(a, live)
    if a.install_dir and recorded:
        return uninstall_offline(a, "The running Moonraker isn't the one "
                                 "recorded in " + recorded[0]["install_dir"])
    show(live)
    return uninstall(a, live)


def main(argv=None, proc="/proc"):
    a = parse(sys.argv[1:] if argv is None else argv)
    try:
        if sys.version_info[:2] < MIN_PYTHON:
            raise Stop("install.py needs Python 3.7 or newer to run.")
        if a.uninstall:
            return choose_uninstall(a, proc)
        m = find(a, proc)
        show(m)
        return install(a, m)
    except (Stop, OSError) as e:
        say("")
        warn(str(e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
