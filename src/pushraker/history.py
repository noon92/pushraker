# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Notification history: the last notifications a printer sent (the
printer's Notification history tab), each with what every destination
got and how its send went.

One folder per notification under <data>/pushraker/history/:
entry.json and its pictures (one copy each, shared by the destinations
that got it). The newest `keep` are kept (KEEP_CHOICES; 0: none, and
nothing is stored). How many are kept is Pushraker's, for every printer
(Pushraker › General): KEEP, kept in <folder>/history_keep (load_keep;
standalone: the host's data folder). Blocking file work: call from a
thread.

entry.json:
  {"id", "time" (epoch s), "rid", "key" (its template), "label" (its
   name on the page), "test" (Send Test), "title", "body", "links":
   [[name, url]], "pictures": [file names], "sends": [
     {"dest", "name", "type", "title", "body", "picture" (a file name or
      ""), "card" (the status card, or null), "ok", "tries", "cause",
      "at" (epoch s), "log": [[epoch s, text]]}]}
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import weakref
from typing import Any, Dict, List, Optional

KEEP_CHOICES = (0, 9, 27, 54, 99)
KEEP_DEFAULT = 27
KEEP = KEEP_DEFAULT
# ...or this many MB (each printer's, pictures included), whichever is less
MB_CHOICES = (5, 10, 20, 50, 100)
MB_DEFAULT = 5
MB = MB_DEFAULT
_keep_file = ""
# Every printer's history in this process (standalone: all of them)
INSTANCES: "weakref.WeakSet[History]" = weakref.WeakSet()


def load_keep(folder: str) -> int:
    """How many are kept, from the file in `folder` (the default when
    there's none or it's odd)."""
    global KEEP, MB, _keep_file
    _keep_file = os.path.join(folder, "history_keep")
    KEEP, MB = KEEP_DEFAULT, MB_DEFAULT
    try:
        # "<how many>" (before the size limit), or "<how many> <MB>"
        with open(_keep_file, encoding="utf-8") as f:
            parts = f.read().split()
        n = int(parts[0])
        KEEP = n if n in KEEP_CHOICES else KEEP_DEFAULT
        if len(parts) > 1 and int(parts[1]) in MB_CHOICES:
            MB = int(parts[1])
    except (OSError, ValueError, IndexError):
        pass
    for h in list(INSTANCES):
        h.set_keep(KEEP)
    return KEEP


def set_keep_all(n: int, mb: Optional[int] = None) -> int:
    """Pushraker › General's Keep (how many, and at most how many MB):
    saved, and every printer's history trimmed to it (or emptied: off)."""
    global KEEP, MB
    if n not in KEEP_CHOICES:
        raise ValueError("Keep 0, 9, 27, 54 or 99")
    if mb is not None and mb not in MB_CHOICES:
        raise ValueError("Keep 5, 10, 20, 50 or 100 MB")
    KEEP = n
    if mb is not None:
        MB = mb
    if _keep_file:
        try:
            os.makedirs(os.path.dirname(_keep_file), exist_ok=True)
            with open(_keep_file, "w", encoding="utf-8") as f:
                f.write(f"{n} {MB}\n")
        except OSError:
            pass
    for h in list(INSTANCES):
        h.set_keep(n)
    return n


# The system notifications (Pushraker's errors and its updates): no
# printer's, though one sends and keeps them (settings.UNIVERSAL_ROWS)
SYSTEM_ROWS = ("pushraker_error", "pushraker_update", "pushraker_login")


def is_system(entry: Dict[str, Any]) -> bool:
    return entry.get("rid") in SYSTEM_ROWS


def would_delete(keep: int, mb: int) -> int:
    """How many notifications a smaller Keep (how many, how many MB) would
    delete, every printer's together."""
    return sum(h.would_delete(keep, mb) for h in list(INSTANCES))


def totals() -> Dict[str, int]:
    """Every printer's history together: how many, and their size."""
    count = size = 0
    for h in list(INSTANCES):
        count += len(h._ids())
        size += h.size()
    return {"count": count, "size": size}


def clear_all() -> None:
    for h in list(INSTANCES):
        h.clear()
RX_ID = re.compile(r"^\d{13}-\d{3}$")
# Pictures bigger than this are kept as they are but not served larger
PICTURE_MAX = 10 * 1024 * 1024


def _size(path: str) -> int:
    total = 0
    for dirpath, _d, names in os.walk(path):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(dirpath, n))
            except OSError:
                pass
    return total


class Entry:
    """One notification being sent: its sends gathered as they finish,
    written once all are done (History.finish)."""

    def __init__(self, history: "History", rid: str, key: str, label: str,
                 title: str, body: str, links: List[List[str]],
                 test: bool = False) -> None:
        self.history = history
        self.id = history.new_id()
        self.data: Dict[str, Any] = {
            "id": self.id, "time": time.time(), "rid": rid, "key": key,
            "label": label, "test": test, "title": title, "body": body,
            "links": links, "pictures": [], "sends": []}
        self._pics: Dict[str, str] = {}     # source path -> file name
        self._lock = threading.Lock()

    @property
    def folder(self) -> str:
        return os.path.join(self.history.folder, self.id)

    def picture(self, path: Optional[str]) -> str:
        """A copy of a picture in the entry (once per source), its file
        name; "" when there's none or it can't be read."""
        if not path:
            return ""
        with self._lock:
            if path in self._pics:
                return self._pics[path]
            try:
                if os.path.getsize(path) > PICTURE_MAX:
                    return ""
                os.makedirs(self.folder, exist_ok=True)
                ext = os.path.splitext(path)[1].lower()
                if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
                    ext = ".jpg"
                name = f"pic-{len(self._pics)}{ext}"
                shutil.copyfile(path, os.path.join(self.folder, name))
            except OSError:
                return ""
            self._pics[path] = name
            self.data["pictures"].append(name)
            return name

    def add(self, send: Dict[str, Any]) -> None:
        with self._lock:
            self.data["sends"].append(send)


class History:
    def __init__(self, folder: str, keep: Optional[int] = None) -> None:
        self.folder = folder
        keep = KEEP if keep is None else keep
        self.keep = keep if keep in KEEP_CHOICES else KEEP_DEFAULT
        self._lock = threading.Lock()
        self._last = ""
        INSTANCES.add(self)

    def new_id(self) -> str:
        with self._lock:
            ms = int(time.time() * 1000)
            n = 0
            while True:
                ident = f"{ms:013d}-{n:03d}"
                if ident > self._last:
                    break
                if n < 999:
                    n += 1
                else:
                    ms, n = ms + 1, 0
            self._last = ident
            return ident

    @property
    def on(self) -> bool:
        return self.keep > 0

    def start(self, rid: str, key: str, label: str, title: str, body: str,
              links: List[Any], test: bool = False) -> Optional[Entry]:
        if not self.on:
            return None
        return Entry(self, rid, key, label, title, body,
                     [[str(a), str(b)] for a, b in links], test)

    def finish(self, entry: Optional[Entry]) -> None:
        """Written, then the oldest beyond `keep` removed."""
        if entry is None or not self.on:
            return
        data = dict(entry.data)
        data["sends"] = sorted(data["sends"], key=lambda s: s.get("name")
                               or "")
        try:
            os.makedirs(entry.folder, exist_ok=True)
            tmp = os.path.join(entry.folder, "entry.json.part")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, default=str)
            os.replace(tmp, os.path.join(entry.folder, "entry.json"))
        except OSError:
            shutil.rmtree(entry.folder, ignore_errors=True)
            return
        self.prune()

    def _ids(self) -> List[str]:
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        return sorted((n for n in names if RX_ID.match(n)), reverse=True)

    def prune(self) -> None:
        ids = self._ids()
        for ident in ids[self.keep:]:
            shutil.rmtree(os.path.join(self.folder, ident),
                          ignore_errors=True)
        # ...and the oldest beyond the size limit (the newest always stays)
        ids = ids[:self.keep]
        sizes = [_size(os.path.join(self.folder, i)) for i in ids]
        total, limit = sum(sizes), MB * 1024 * 1024
        while len(ids) > 1 and total > limit:
            total -= sizes.pop()
            shutil.rmtree(os.path.join(self.folder, ids.pop()),
                          ignore_errors=True)

    def set_keep(self, keep: int) -> None:
        self.keep = keep if keep in KEEP_CHOICES else KEEP_DEFAULT
        if self.keep:
            self.prune()
        else:
            self.clear()

    def clear(self, what: str = "all") -> None:
        """Everything, or only the system notifications ("system"), or
        only this printer's own ("own")."""
        ids = self._ids()
        if what in ("system", "own"):
            keep_sys = what == "own"
            sysids = {str(e.get("id")) for e in self.entries()
                      if is_system(e)}
            ids = [i for i in ids if (i in sysids) != keep_sys]
        for ident in ids:
            shutil.rmtree(os.path.join(self.folder, ident),
                          ignore_errors=True)

    def counts(self) -> Dict[str, int]:
        es = self.entries()
        n = sum(1 for e in es if is_system(e))
        return {"own": len(es) - n, "system": n}

    def would_delete(self, keep: int, mb: int) -> int:
        ids = self._ids()
        if keep <= 0:
            return len(ids)
        gone = max(0, len(ids) - keep)
        ids = ids[:keep]
        sizes = [_size(os.path.join(self.folder, i)) for i in ids]
        total = sum(sizes)
        while len(sizes) > 1 and total > mb * 1024 * 1024:
            total -= sizes.pop()
            gone += 1
        return gone

    def entries(self) -> List[Dict[str, Any]]:
        """Newest first; one that can't be read is left out."""
        out = []
        for ident in self._ids()[:max(self.keep, 0) or None]:
            try:
                with open(os.path.join(self.folder, ident, "entry.json"),
                          encoding="utf-8") as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(d, dict):
                out.append(d)
        out.sort(key=lambda d: d.get("time") or 0, reverse=True)
        return out

    def size(self) -> int:
        return _size(self.folder) if os.path.isdir(self.folder) else 0

    def picture_path(self, ident: str, name: str) -> Optional[str]:
        """A stored picture's file, or None (never outside the history)."""
        if not RX_ID.match(ident or "") or \
                not re.fullmatch(r"pic-\d+\.(jpg|jpeg|png|gif|webp)",
                                 name or ""):
            return None
        path = os.path.join(self.folder, ident, name)
        return path if os.path.isfile(path) else None
