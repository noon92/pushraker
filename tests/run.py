#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Runs the tests side by side, the slowest first, and prints what fails.

    python3 tests/run.py                  # everything
    python3 tests/run.py --changed        # what uncommitted changes touch
    python3 tests/run.py --changed main   # ...and commits since main
    python3 tests/run.py --quick          # about two minutes' worth
    python3 tests/run.py restarts bambu   # test_restarts.py, test_bambu.py

    -j N       at most N at a time (else by this computer's processors and
               memory, and never a new one while the processors are busy)
    --list     what would run, and why; nothing is run
    --times    remember how long everything took (tests/times.json: only
               the order, the pieces and --quick go by it)
    --fail-log the whole output of what failed, not only its failed checks

Standard library only. Each test file is still a script of its own; most
of them wait far more than they compute, so many fit beside each other.
The long ones run in pieces (tests/parts.py). Every one has a temporary
folder of its own, removed at the end; the outputs are kept in the folder
named in the last lines when something failed."""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TIMES = os.path.join(HERE, "times.json")
STORE = "install/bespok3d/tests"
# A file longer than this many seconds runs in pieces about this long
PIECE = 40.
# One that hasn't ended after this is stopped, and has failed
LIMIT = 900.
# Always in --quick, whatever they take; the rest of it is what costs least
QUICK = ("test_pushraker", "test_settings", "test_standalone")
QUICK_CPU = 75.         # seconds of each processor
# --changed: files nearly everything runs through
EVERYTHING = re.compile(
    r"src/pushraker/(component|settings|extensions|compat|__init__)\.py$"
    r"|src/pushraker/(default_texts|engine|i18n)\.py$"
    r"|tests/(run|parts)\.py$|pyproject\.toml$")


class Piece:
    """A test file, or some of its parts."""

    def __init__(self, path, args=(), wait=5., cpu=1., n="", nth=0):
        self.path, self.args, self.nth = path, list(args), nth
        self.file = os.path.basename(path)[:-3]
        self.name = self.file + n
        self.wait, self.cpu = wait, cpu


def test_files():
    out = []
    for folder in ("tests", STORE):
        out += [f"{folder}/{n}" for n in sorted(
            os.listdir(os.path.join(ROOT, folder)))
            if n.startswith("test_") and n.endswith(".py")]
    return out


def read_times():
    try:
        with open(TIMES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def pieces(path, times):
    """The file whole, or in pieces: each names its parts, and the last
    runs all but those the others name (so nothing can be left out)."""
    t = times.get(os.path.basename(path)[:-3]) or {}
    wait, cpu = t.get("s", 5.), t.get("cpu", 1.)
    parts = t.get("parts") or {}
    whole = sum(parts.values())
    many = min(len(parts), int(whole / PIECE) + 1)
    if many < 2:
        return [Piece(path, wait=wait, cpu=cpu)]
    groups, left = [[]], whole
    for name, s in parts.items():
        now = sum(parts[n] for n in groups[-1])
        if groups[-1] and len(groups) < many and \
                now + s / 2 > left / (many - len(groups) + 1):
            left -= now
            groups.append([])
        groups[-1].append(name)
    out = []
    for i, g in enumerate(groups):
        s = sum(parts[n] for n in g)
        args = g if i < len(groups) - 1 else [
            "--but=" + ",".join(n for x in groups[:-1] for n in x)]
        out.append(Piece(path, args, s + 2., cpu * s / (whole or 1.) + .5,
                         f" ({i + 1} of {len(groups)})", i))
    return out


# ---- which ones -------------------------------------------------------------

def read(path):
    try:
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            return f.read()
    except (OSError, ValueError):
        return ""


def changed_files(ref):
    def git(*a):
        r = subprocess.run(["git", "-C", ROOT, *a], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True)
        if r.returncode:
            sys.exit("git: " + r.stderr.strip())
        return r.stdout.split("\0")
    base = git("merge-base", ref, "HEAD")[0].strip()
    return sorted(set(filter(None, git(
        "diff", "--name-only", "--no-renames", "-z", base) + git(
        "ls-files", "--others", "--exclude-standard", "-z"))))


def that_matter(changed, files):
    """{test file: the change it runs for}. By names: a test file is taken
    when it, or a test file or helper it uses, names what changed; what
    nothing names, and what everything goes through, takes all of them."""
    text = {f: read(f) for f in files}
    helpers = {f"tests/{n}": read(f"tests/{n}") for n in os.listdir(HERE)
               if n.endswith(".py") and not n.startswith("test_")}
    every = dict(text, **helpers)

    def word(w, among):
        r = re.compile(r"\b" + re.escape(w) + r"\b")
        return {f for f, t in among.items() if w in t and r.search(t)}
    # Which tests/ files each imports or starts (named in a comment only:
    # not used)
    uses = {f: set(re.findall(r"^\s*(?:import|from) (\w+)", t, re.M))
            | set(re.findall(r"[\"'](?:tests/)?(\w+)\.py[\"']", t))
            for f, t in every.items()}

    def users(of):
        """Those that use one of these tests/ files, however indirectly."""
        of = set(of)
        while True:
            names = {os.path.basename(f)[:-3] for f in of}
            more = {f for f, u in uses.items() if u & names} - of
            if not more:
                return of
            of |= more
    pages = {f for f in files if "playwright" in text[f]
             or "test_settings_page" in text[f]}
    out = {}
    for c in changed:
        name = os.path.basename(c)
        stem = name.rsplit(".", 1)[0]
        got = set()
        if EVERYTHING.search(c):
            got = set(files)
        elif c in every:
            got = users({c})
        elif c.startswith("tests/") and name == os.path.basename(TIMES):
            continue
        elif c.startswith("tests/"):        # (a fixture)
            got = users(set().union(*(word(w, every) for w in {
                name, stem, c.split("/")[2] if c.count("/") > 1
                else name})) or set(files))
        elif c.startswith("src/pushraker/web/"):
            got = pages | word("index.html", text) | word("web", text)
        elif c.startswith("src/"):
            # (costlog.py: test_cost.py, test_cost_page.py too)
            got = word(stem, text) | {f for f in files if any(
                len(w) > 3 and w in stem for w in
                os.path.basename(f)[5:-3].split("_"))}
            if "/standalone/" in c:
                got |= {f for f in files if "standalone" in text[f]}
        elif c.startswith(("harnesses/", "plugins/")):
            kind, which = c.split("/")[:2]
            # (snapmaker_u1: a test may only say "U1")
            got = word(which, text) | {
                f for f in files if any(w in f for w in which.split("_")
                                        if len(w) > 3)} | \
                word(kind, text)
        elif c.startswith("docs/") or name.endswith(".md"):
            got = word("docs", text) | word(name, text)
        elif c.startswith("install/"):
            got = {f for f in files if "install" in f or "bespok3d" in f} \
                | word(name, text) | word("install", text)
        elif c.startswith(("tools/", ".github/")):
            got = word(name, text) | (
                word("tools", text) if c.startswith("tools/") else set())
        if "/locales/" in c or name.endswith((".po", ".pot")):
            got |= word("locales", text) | word("i18n", text)
        for f in (got & set(files)) or set(files):
            out.setdefault(f, c)
    return out


def quick(all_pieces):
    """QUICK, then what costs the processors least, as much as fits."""
    room = QUICK_CPU * (os.cpu_count() or 2)
    out = [p for p in all_pieces if p.file in QUICK]
    room -= sum(p.cpu for p in out)
    for p in sorted(all_pieces, key=lambda p: p.cpu + p.wait / 10):
        if p.file in QUICK or p.wait > PIECE + 5:
            continue
        room -= p.cpu + p.wait / 10
        if room < 0:
            break
        out.append(p)
    return out


# ---- running them -----------------------------------------------------------

def how_many():
    n = 6 * (os.cpu_count() or 2)
    try:
        # (a test with a browser: about 400 MB)
        with open("/proc/meminfo") as f:
            free = int(re.search(r"MemAvailable:\s+(\d+)", f.read())[1])
        n = min(n, free // 400000)
    except (OSError, TypeError):
        pass
    return max(n, 2)


class Busy:
    """How busy the processors were since the last look (Linux; 0 where it
    can't be known)."""

    def __init__(self):
        self.was, self.at, self.part = None, 0., 0.

    def now(self):
        if time.monotonic() - self.at < .4:
            return self.part
        try:
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:]]
        except (OSError, ValueError):
            return 0.
        idle, total = v[3] + v[4], sum(v[:8])
        if self.was and total > self.was[1]:
            self.part = 1. - (idle - self.was[0]) / (total - self.was[1])
        self.was, self.at = (idle, total), time.monotonic()
        return self.part


class Run:
    def __init__(self, piece, folder):
        self.piece = piece
        safe = re.sub(r"\W+", "_", piece.name).strip("_")
        self.out = os.path.join(folder, safe + ".txt")
        self.times = os.path.join(folder, safe + ".json")
        self.tmp = tempfile.mkdtemp(prefix="pushraker-test-")
        os.chmod(self.tmp, 0o1777)
        self.began = time.monotonic()
        with open(self.out, "wb") as f:
            self.p = subprocess.Popen(
                [sys.executable, "-u", piece.path, *piece.args], cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=f, stderr=f,
                start_new_session=True, env=dict(
                    os.environ, TMPDIR=self.tmp,
                    PUSHRAKER_TEST_TIMES=self.times,
                    # (one of these looks for what doesn't belong in the
                    # package: no __pycache__ made there meanwhile)
                    **({"PYTHONDONTWRITEBYTECODE": "1"}
                       if piece.path.startswith(STORE) else {})))
        self.code = self.cpu = None

    def over(self):
        """Whether it has ended (or is stopped: it took too long)."""
        late = time.monotonic() - self.began > LIMIT
        if late:
            self.stop()
        pid, status, used = os.wait4(self.p.pid, 0 if late else os.WNOHANG)
        if not pid:
            return False
        self.p.returncode = self.code = \
            -(status & 0x7f) if status & 0x7f else status >> 8
        self.took = time.monotonic() - self.began
        self.cpu = used.ru_utime + used.ru_stime
        # (a server or a browser it left behind)
        self.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)
        with open(self.out, encoding="utf-8", errors="replace") as f:
            self.text = f.read()
        if late:
            self.text += f"\n  FAIL  stopped: not over after {LIMIT:.0f} s\n"
        self.bad = [x.strip() for x in self.text.splitlines()
                    if re.match(r"\s*FAIL\b", x)]
        # (those that count say it at the end; the others, line by line)
        last = re.findall(r"(\d+) passed, \d+ failed", self.text)
        self.good = int(last[-1]) if last else len(
            re.findall(r"^\s*ok\b", self.text, re.M))
        self.skipped = [x.strip() for x in self.text.splitlines()
                        if re.match(r"(?i)\s*skipped\b|.*: skipped$", x)]
        return True

    def stop(self):
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except OSError:
            pass


def run_all(todo, jobs, folder):
    todo = sorted(todo, key=lambda p: -p.wait)
    going, done, busy = [], [], Busy()
    least = min(jobs, (os.cpu_count() or 2) + 1)
    began = 0.
    try:
        while todo or going:
            for r in [r for r in going if r.over()]:
                going.remove(r)
                done.append(r)
                if r.code or r.bad:
                    print(f"{r.piece.name}: failed", flush=True)
                    for x in r.bad or r.text.strip().splitlines()[-12:]:
                        print("    " + x[:600], flush=True)
            # (one at a time: a start is mostly computing)
            while todo and len(going) < jobs and (
                    len(going) < least or busy.now() < .85
                    and time.monotonic() - began > .5):
                going.append(Run(todo.pop(0), folder))
                began = time.monotonic()
            time.sleep(.05)
    finally:
        for r in going:
            r.stop()
            shutil.rmtree(r.tmp, ignore_errors=True)
    return done


def keep_times(done, times):
    """What whole files and pieces took, for the next run's order."""
    for f in {r.piece.file for r in done}:
        of = [r for r in done if r.piece.file == f]
        was = times.get(f) or {}
        parts = {}
        # (in the file's order, which the pieces keep to)
        for r in sorted(of, key=lambda r: r.piece.nth):
            try:
                with open(r.times) as g:
                    parts.update(json.load(g))
            except (OSError, ValueError):
                pass
        if len(of) == 1 and of[0].piece.args and not parts:
            continue
        now = {"s": round(sum(r.took for r in of), 1),
               "cpu": round(sum(r.cpu for r in of), 1)}
        if len(parts) > 1:
            now["parts"] = parts
        elif was.get("parts") and of[0].piece.args:
            now["parts"] = was["parts"]
        times[f] = now
    with open(TIMES, "w") as g:
        g.write("{\n" + ",\n".join(
            f"{json.dumps(k)}: {json.dumps(times[k])}"
            for k in sorted(times)) + "\n}\n")


def main():
    a = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0], add_help=True)
    a.add_argument("names", nargs="*")
    a.add_argument("-j", type=int, default=0)
    a.add_argument("--changed", nargs="?", const="HEAD", metavar="REF")
    a.add_argument("--quick", action="store_true")
    a.add_argument("--list", action="store_true")
    a.add_argument("--times", action="store_true")
    a.add_argument("--fail-log", action="store_true")
    a = a.parse_args()
    times, files = read_times(), test_files()
    # (gone since)
    times = {k: v for k, v in times.items()
             if k in {os.path.basename(f)[:-3] for f in files}}
    why = {}
    if a.names:
        want = {re.sub(r"^test_|\.py$", "", os.path.basename(n))
                for n in a.names}
        files = [f for f in files if os.path.basename(f)[5:-3] in want]
        gone = want - {os.path.basename(f)[5:-3] for f in files}
        if gone:
            sys.exit("no such test: " + ", ".join(sorted(gone)))
    if a.changed:
        changed = changed_files(a.changed)
        why = that_matter(changed, files)
        files = [f for f in files if f in why]
        print(f"{len(changed)} files changed: {len(files)} test files")
    todo = [p for f in files for p in pieces(f, times)]
    if a.quick:
        todo = quick(todo)
    if a.list:
        for p in sorted(todo, key=lambda p: -p.wait):
            print(f"{p.wait:5.0f} s  {p.name}" + (
                f"  ({why[p.path]})" if p.path in why else ""))
        print(f"{len(todo)} to run")
        return 0
    if not todo:
        print("nothing to run")
        return 0
    jobs = a.j or how_many()
    folder = tempfile.mkdtemp(prefix="pushraker-tests-")
    began = time.monotonic()
    done = run_all(todo, jobs, folder)
    took = time.monotonic() - began
    failed = [r for r in done if r.code or r.bad]
    if a.fail_log:
        for r in failed:
            print(f"\n==== {r.piece.name}\n{r.text}")
    for x in sorted({f"{r.piece.file}: {s}"[:200] for r in done
                     for s in r.skipped}):
        print(x)
    if a.times:
        keep_times(done, times)
    print(f"{sum(r.good for r in done)} checks passed, "
          f"{sum(max(len(r.bad), 1) for r in failed)} failed"
          f"{' in ' + ', '.join(sorted(r.piece.name for r in failed)) if failed else ''}"
          f"; {len({r.piece.path for r in done})} test files, "
          f"{took // 60:.0f} min {took % 60:.0f} s, up to {jobs} at a time"
          + (f"; outputs: {folder}" if failed else ""))
    if not failed:
        shutil.rmtree(folder, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    # (stopped with Ctrl+C or by a time limit: what runs is stopped too)
    signal.signal(signal.SIGTERM, lambda *_a: sys.exit(143))
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
