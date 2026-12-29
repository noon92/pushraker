# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pictures drawn, converted or turned: asked of a program of their own
(drawing.py), which is started for it and ends with it. Pillow is never
loaded here: on a printer this is Moonraker's process, and what is loaded
stays in its memory.

The program is the Python that runs this one, with as little as it takes: no
site-packages but Pillow's folder, nothing of the user's surroundings. It
inherits the lowest CPU priority from the thread that starts it, is only
started when there is memory for it and can't take more than there is, and has
a time limit. One at a time: several notifications at once need the memory of
one.

work() raises Failed with the reason when there is no picture; whoever asked
sends the notification without it, or with the picture as it was."""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import bootguard, i18n, within

# (Pillow missing altogether: this module fails to import, and the component
# then has no pictures drawn)
if importlib.util.find_spec("PIL") is None:
    raise ImportError("Pillow isn't installed")

RGB = Tuple[int, int, int]
# In all, with the wait for those before it. A picture takes 0.1 s on a
# computer and about 1 s on the slowest printer
WAIT = 30.
_ONE = threading.Lock()
# In MB: what is left to everybody else; what the program takes with Pillow
# loaded (24 measured); and for each million pixels of a picture that it draws
SPARE = 16
BASE = 26
DRAWN_MB = 5
# One that didn't end when it was told to (it waits for a disk): no other is
# started until it has
_stuck: "List[subprocess.Popen[bytes]]" = []
GONE_IN = 3.
_CODE = ("import sys; sys.path.append(sys.argv[1]); import drawing; "
         "sys.path[-1] = sys.argv[2]; drawing.main()")


class Failed(Exception):
    """No picture, and why: the program couldn't be started, or didn't get
    to its end."""


class Unreadable(Failed):
    """...it did: the picture given to it isn't one it can read."""


class TooLarge(Unreadable):
    """More pixels than there is memory for."""


class _Program:
    """For within.Limit, which ends what is being waited for."""

    def __init__(self, proc: "subprocess.Popen[bytes]") -> None:
        self._proc = proc

    def shutdown(self, _how: int) -> None:
        self._proc.kill()


def python() -> Optional[str]:
    """This Python as a program. sys.executable isn't one inside a frozen
    program or one that only has Python in it: started, that would be a
    second Moonraker."""
    ours = "python%d.%d" % sys.version_info[:2]
    for path in (sys.executable, getattr(sys, "_base_executable", ""),
                 os.path.join(sys.base_prefix, "bin", ours)):
        if path and os.path.basename(path).lower().startswith("python") and \
                not getattr(sys, "frozen", False) and os.access(path, os.X_OK):
            return path
    return None


def _command() -> List[str]:
    program = python()
    if program is None:
        raise Failed("this Python can't be started as a program")
    spec = importlib.util.find_spec("PIL")
    folders = list(spec.submodule_search_locations or ()) if spec else []
    if not folders:
        raise Failed("Pillow isn't installed")
    # (-I takes nothing from the environment; a Python that is told there
    # where its own files are needs that)
    alone = ["-s"] if os.environ.get("PYTHONHOME") else ["-I"]
    return [program, *alone, "-S", *(["-B"] if sys.dont_write_bytecode
                                     else []),
            "-c", _CODE, os.path.dirname(os.path.abspath(__file__)),
            os.path.dirname(folders[0])]


def need(job: Dict[str, Any]) -> int:
    """The memory it takes to make this one, in MB. (A picture to change: its
    size isn't known here. Whoever asks knows what there is for it, and the
    program ends itself where that isn't enough.)"""
    if job["what"] != "rows":
        return BASE
    high = 12
    for r in job["rows"]:
        lines = 1 + max(0, len(r.get("refills") or []) - 1) // 2
        high += 374 * lines + 30        # (drawing.ROW, LINE_GAP, NOTE_H)
    return BASE + round(max(900, min(high, 1400)) * high * DRAWN_MB / 1e6)


def work(jobs: Sequence[Dict[str, Any]], data: bytes = b"") -> List[bytes]:
    """The JPEGs of these jobs (drawing._made), `data`: the picture to
    change. All of a notification's in one go. Blocking."""
    end = time.monotonic() + WAIT
    if not _ONE.acquire(timeout=WAIT):
        raise Failed("other pictures took too long")
    try:
        return _run(jobs, data, max(1., end - time.monotonic()))
    finally:
        _ONE.release()


def _run(jobs: Sequence[Dict[str, Any]], data: bytes,
         seconds: float) -> List[bytes]:
    _stuck[:] = [p for p in _stuck if p.poll() is None]
    if _stuck:
        raise Failed("the last one hasn't ended yet")
    free, takes = bootguard.free_mb(), max(map(need, jobs), default=0)
    if 0 <= free < takes + SPARE:
        raise Failed(f"{free} MB of memory free, {takes + SPARE} needed")
    asked = json.dumps({"seconds": int(seconds) + 1, "do": list(jobs),
                        "room": free - SPARE if free >= 0 else -1})
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    try:
        # (no preexec_fn: with one, all of Moonraker is copied to start it)
        proc = subprocess.Popen(
            _command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, cwd=os.sep, **(
                {"creationflags": 0x40} if os.name == "nt" else {}))
    except (OSError, MemoryError, subprocess.SubprocessError) as e:
        raise Failed(f"not started ({getattr(e, 'strerror', '') or e})")
    with within.Limit(None) as limit:
        limit.on(_Program(proc))
        try:
            out, err = proc.communicate(
                asked.encode() + b"\n" + data, timeout=seconds)
        except subprocess.TimeoutExpired:
            raise Failed(f"not done in {seconds:.0f} s")
        finally:
            _end(proc)
        if limit.late:
            raise Failed("Pushraker is stopping")
    head, _, rest = out.partition(b"\n")
    try:
        said = json.loads(head)
    except ValueError:
        last = err.decode("utf-8", "replace").strip().splitlines()[-1:]
        if proc.returncode and proc.returncode < 0:
            raise Failed("ended by the system (signal "
                         f"{-proc.returncode}): short of memory?")
        raise Failed(last[0] if last else f"exit {proc.returncode}")
    if "sizes" not in said:
        kind = str(said.get("kind") or "")
        raise (Failed if kind in ("ImportError", "ModuleNotFoundError",
                                  "MemoryError")
               else TooLarge if kind == "TooLarge" else Unreadable)(
                   str(said.get("error") or kind))
    made, at = [], 0
    for size in said["sizes"]:
        made.append(rest[at:at + size])
        at += size
    if at != len(rest):
        raise Failed("the picture was cut short")
    return made


def _end(proc: "subprocess.Popen[bytes]") -> None:
    """It is over, or is ended. (Not Popen's own way at the end of a `with`,
    which waits for it however long that takes: the next picture, and with it
    the next notification, would wait too)"""
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(GONE_IN)
        except subprocess.TimeoutExpired:
            _stuck.append(proc)
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if pipe:
                pipe.close()
        except OSError:
            pass


def parse_hex(value: Any) -> Optional[RGB]:
    s = str(value or "").strip().lstrip("#")
    if len(s) >= 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            return None
    return None


# What is drawn of a row (drawing.render); it can hold more
_DRAWN = ("toolhead", "status", "needs", "remaining", "full", "colour",
          "name", "match", "inexact", "unknown", "note")


def _in_words(spool: Dict[str, Any]) -> Dict[str, Any]:
    """A spool with what is left as text: the texts are only known here."""
    left = spool.get("remaining")
    return dict({k: spool[k] for k in _DRAWN if k in spool},
                amount="" if left is None else
                i18n.t("srv.pic.unknown") if spool.get("unknown")
                else grams_text(left, spool.get("full")),
                refills=[_in_words(x) for x in spool.get("refills") or []])


def rows_job(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The spool picture of these rows (drawing.render), for work()."""
    return {"what": "rows", "rows": [_in_words(r) for r in rows],
            "words": {"refill": i18n.t("srv.pic.refill"),
                      "order": i18n.t("srv.pic.order")}}


def _put(jpeg: bytes, path: str) -> str:
    with open(path, "wb") as f:
        f.write(jpeg)
    return path


def render(rows: Sequence[Dict[str, Any]], path: str) -> str:
    """The rows drawn, saved as a JPEG at `path`."""
    return _put(work([rows_job(rows)])[0], path)


def grams_text(remaining: float, full: Optional[float]) -> str:
    if full and full > 0:
        return i18n.t("srv.pic.left_of", grams=f"{remaining:.0f}",
                      full=f"{full:.0f}")
    return i18n.t("srv.pic.left", grams=f"{remaining:.0f}")


def problem(title: str, reason: str, path: str) -> str:
    """A picture saying why there's no picture (drawing.problem)."""
    return _put(work([{"what": "problem", "title": str(title),
                       "reason": str(reason)}])[0], path)


def convert(data: bytes, kinds: Sequence[str], most: float,
            room: float) -> bytes:
    """A picture of one of these kinds (Pillow's names) as a JPEG. TooLarge:
    it has more than `most` pixels; Failed: more than the `room` there is in
    the memory."""
    return work([{"what": "convert", "kinds": list(kinds), "most": most,
                  "room": room}], data)[0]
