# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What Pushraker's memory is used for, for diagnostics (memory.json): so
a report of high memory or a leak can be tracked down from one download.

- the process as the system sees it: resident, peak, virtual, threads,
  open files;
- Python's objects by type: how many, and their own size (shallow);
- each component's biggest attributes, sized deeply (what it holds);
- asyncio's tasks, by what they run;
- the heavy libraries loaded (each adds tens of MB);
- if tracemalloc is tracing (started by hand, PYTHONTRACEMALLOC=1;
  nothing in Pushraker starts it), the lines that allocated most.

Two downloads some hours apart show what grew. Only counts and sizes:
no contents, nothing private."""

from __future__ import annotations

import asyncio
import collections
import gc
import os
import sys
import threading
import time
from typing import Any, Dict, Iterable, List, Optional

# Libraries that make a process big when loaded
HEAVY = ("aiortc", "av", "numpy", "PIL", "apprise", "requests", "cryptography",
         "tornado", "jinja2", "yaml", "lxml", "cv2")


def _status_mb() -> Dict[str, Any]:
    """/proc/self/status's memory lines, in MB (Linux; else empty)."""
    out: Dict[str, Any] = {}
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                if key in ("VmRSS", "VmHWM", "VmSize", "VmData", "RssAnon",
                           "RssFile", "VmSwap"):
                    out[key] = round(int(rest.split()[0]) / 1024, 1)
                elif key == "Threads":
                    out[key] = int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    try:
        out["open_files"] = len(os.listdir("/proc/self/fd"))
    except OSError:
        pass
    return out


def deep_size(obj: Any, limit: int = 50000) -> int:
    """obj and the containers it holds (dicts, lists, sets, deques and
    their items), in bytes; other objects are counted, not followed (a
    component's links to the server would take in everything). Each
    counted once; at most `limit` looked at, so a huge one can't stall."""
    seen = set()
    todo = [obj]
    total = 0
    while todo and len(seen) < limit:
        o = todo.pop()
        if id(o) in seen or isinstance(o, (type, type(sys))):
            continue
        seen.add(id(o))
        try:
            total += sys.getsizeof(o)
        except TypeError:
            continue
        if isinstance(o, dict):
            todo.extend(o.keys())
            todo.extend(o.values())
        elif isinstance(o, (list, tuple, set, frozenset, collections.deque)):
            todo.extend(o)
    return total


def attributes(obj: Any, top: int = 15) -> List[Dict[str, Any]]:
    """obj's biggest attributes, sized deeply (KB)."""
    sizes = []
    for k, v in list(getattr(obj, "__dict__", {}).items()):
        if callable(v) and not isinstance(v, (dict, list)):
            continue
        try:
            sizes.append((deep_size(v), k, type(v).__name__))
        except Exception:
            continue
    sizes.sort(reverse=True)
    return [{"attribute": k, "type": t, "kb": round(n / 1024, 1)}
            for n, k, t in sizes[:top]]


def census(components: Optional[Dict[str, Any]] = None,
           top: int = 40, tasks: Optional[Iterable[Any]] = None
           ) -> Dict[str, Any]:
    """The whole report (memory.json). components: {name: object} whose
    attributes are sized (each printer's Pushraker). tasks: asyncio's,
    taken on the event loop (census runs in a thread, where there are
    none to see)."""
    started = time.monotonic()
    out: Dict[str, Any] = {"process_mb": _status_mb(),
                           "python": sys.version.split()[0]}
    counts: Dict[str, int] = collections.Counter()
    sizes: Dict[str, int] = collections.Counter()
    objs = gc.get_objects()
    for o in objs:
        name = type(o).__name__
        counts[name] += 1
        try:
            sizes[name] += sys.getsizeof(o)
        except TypeError:
            pass
    out["gc"] = {"tracked_objects": len(objs), "counts": gc.get_count(),
                 "garbage": len(gc.garbage)}
    del objs
    out["by_type"] = [
        {"type": t, "count": counts[t], "kb": round(n / 1024, 1)}
        for t, n in sizes.most_common(top)]
    if tasks is None:
        try:
            tasks = asyncio.all_tasks()
        except RuntimeError:
            tasks = set()
    tasks = list(tasks)
    names: Dict[str, int] = collections.Counter()
    for t in tasks:
        coro = t.get_coro()
        names[getattr(coro, "__qualname__", type(coro).__name__)] += 1
    out["asyncio_tasks"] = {"total": len(tasks),
                            "by_coroutine": dict(names.most_common(top))}
    out["threads"] = sorted(t.name for t in threading.enumerate())
    out["modules"] = {"loaded": len(sys.modules),
                      "heavy": sorted(m for m in HEAVY if m in sys.modules)}
    if components:
        out["components"] = {n: attributes(c)
                             for n, c in components.items()}
    try:
        import tracemalloc
        if tracemalloc.is_tracing():
            snap = tracemalloc.take_snapshot()
            out["tracemalloc_top"] = [
                {"where": str(s.traceback), "kb": round(s.size / 1024, 1),
                 "count": s.count}
                for s in snap.statistics("lineno")[:top]]
    except Exception as e:
        out["tracemalloc_error"] = str(e)
    out["took_s"] = round(time.monotonic() - started, 2)
    return out


def components_of(items: Iterable[Any]) -> Dict[str, Any]:
    """{name: component} for census, from printers or components."""
    out: Dict[str, Any] = {}
    for x in items:
        c = getattr(x, "component", x)
        name = str(getattr(c, "name", "") or getattr(x, "id", "") or id(c))
        out[name] = c
    return out
