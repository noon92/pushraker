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
standalone: the host's data folder). On a printer both limits have a
ceiling (CAP); standalone has none (uncapped()). Blocking file work:
call from a thread. Nothing is added while the disk is almost full
(diskroom.py); on a printer the oldest then make room (make_room).

Each entry's folder also holds an empty file named rid.<its rid>, so a
page of the history is chosen (by whose it is, later by notification)
without reading every entry.json: only the page's own are read (page).

entry.json:
  {"id", "time" (epoch s), "rid", "key" (its template), "label" (its
   name on the page), "test" (Send Test), "title", "body", "links":
   [[name, url]], "pictures": [file names], "sends": [
     {"dest", "name", "type", "title", "body", "picture" (a file name or
      ""), "card" (the status card, or null), "ok", "tries", "cause",
      "at" (epoch s), "log": [[epoch s, text]]}]}

open.json: the same, of one that has been on its way for a while, with the
sends that aren't through yet ("waiting"). Pushraker was killed when it is
there at the next start: those were cut off (recover).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import weakref
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import diskroom, i18n, old_defaults

# How many each printer keeps (0: none), and at most how many MB (each
# printer's, pictures included), whichever is less. On a printer: at
# most CAP; standalone (uncapped()): any number, a larger default count
CAP = (500, 200)
NO_LIMIT = (10 ** 6, 10 ** 6)
KEEP_DEFAULT = 27
MB_DEFAULT = 5
STANDALONE_DEFAULT = (50, 5)
KEEP = KEEP_DEFAULT
MB = MB_DEFAULT
_cap: Optional[tuple] = CAP
_keep_file = ""
# Every printer's history in this process (standalone: all of them)
INSTANCES: "weakref.WeakSet[History]" = weakref.WeakSet()


def uncapped() -> None:
    """Standalone: no ceiling on either limit, and its own defaults."""
    global _cap, KEEP_DEFAULT, MB_DEFAULT, KEEP, MB
    _cap = None
    KEEP_DEFAULT, MB_DEFAULT = STANDALONE_DEFAULT
    KEEP, MB = KEEP_DEFAULT, MB_DEFAULT


def old_keep() -> int:
    """How many the versions before kept by default, here."""
    return old_defaults.HISTORY["printer" if _cap else "standalone"]


def cap() -> Optional[tuple]:
    return _cap


def check_keep(n: Any) -> int:
    """How many to keep, as a whole number from 0 (off) up to the cap;
    ValueError saying what it must be otherwise."""
    hi = _cap[0] if _cap else None
    try:
        v = int(str(n).strip())
    except (TypeError, ValueError):
        raise ValueError(i18n.t("srv.hist.keep_to_number", max=hi) if hi
                         else i18n.t("srv.hist.keep_number"))
    if v < 0 or (hi is not None and v > hi):
        raise ValueError(i18n.t("srv.hist.keep_to", max=hi) if hi
                         else i18n.t("srv.hist.keep"))
    return v


def check_mb(n: Any) -> int:
    """The size limit, as whole MB from 1 up to the cap."""
    hi = _cap[1] if _cap else None
    try:
        v = int(str(n).strip())
    except (TypeError, ValueError):
        raise ValueError(i18n.t("srv.hist.size_to_number", max=hi) if hi
                         else i18n.t("srv.hist.size_number"))
    if v < 1 or (hi is not None and v > hi):
        raise ValueError(i18n.t("srv.hist.size_to", max=hi) if hi
                         else i18n.t("srv.hist.size"))
    return v


def clamp_keep(n: Any) -> int:
    """A stored or restored count made usable: the nearest allowed."""
    try:
        v = max(0, int(n))
    except (TypeError, ValueError):
        return KEEP_DEFAULT
    return min(v, _cap[0]) if _cap else v


def clamp_mb(n: Any) -> int:
    try:
        v = max(1, int(n))
    except (TypeError, ValueError):
        return MB_DEFAULT
    return min(v, _cap[1]) if _cap else v


def load_keep(folder: str) -> int:
    """How many are kept, from the file in `folder` (the default when
    there's none or it's odd)."""
    global KEEP, MB, _keep_file
    _keep_file = os.path.join(folder, "history_keep")
    KEEP, MB = KEEP_DEFAULT, MB_DEFAULT
    try:
        # "<how many>" (before the size limit), or "<how many> <MB>"
        with open(_keep_file, encoding="utf-8") as f:
            parts = [int(x) for x in f.read().split()]
        # (the third: which of the two were at their default, 1 the first,
        # 2 the second. Without it, from before: the default's value)
        same = parts[2] if len(parts) > 2 else \
            (parts[0] == old_keep()) \
            + 2 * (parts[1:2] == [old_defaults.HISTORY_MB])
        if not same & 1:
            KEEP = clamp_keep(parts[0])
        if len(parts) > 1 and not same & 2:
            MB = clamp_mb(parts[1])
    except FileNotFoundError:
        pass
    except (OSError, ValueError, IndexError):
        # There, but what it says is lost: the most that can be kept, so
        # nothing saved is deleted for it (standalone, with no ceiling:
        # more than there can be), until Keep is saved again
        KEEP, MB = _cap or NO_LIMIT
        logging.warning(
            "[pushraker] %s can't be read: up to %d notifications and %d MB "
            "are kept for each printer until Keep is saved again on "
            "Pushraker > General", _keep_file, KEEP, MB)
    for h in list(INSTANCES):
        h.set_keep(KEEP)
    return KEEP


def set_keep_all(n: Any, mb: Any = None, clamp: bool = False) -> int:
    """Pushraker › General's Keep (how many, and at most how many MB):
    saved, and every printer's history trimmed to it (or emptied: off).
    ValueError for a value that isn't allowed; with `clamp` (a restore)
    the nearest allowed one is used instead. OSError when it can't be
    saved: then nothing changes."""
    global KEEP, MB
    n = clamp_keep(n) if clamp else check_keep(n)
    if mb is not None:
        mb = clamp_mb(mb) if clamp else check_mb(mb)
    else:
        mb = MB
    if _keep_file:
        os.makedirs(os.path.dirname(_keep_file), exist_ok=True)
        # (whole or not at all: a full disk or a power cut left it empty)
        tmp = _keep_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"{n} {mb} {(n == KEEP_DEFAULT) + 2 * (mb == MB_DEFAULT)}"
                    "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, _keep_file)
    KEEP, MB = n, mb
    for h in list(INSTANCES):
        h.set_keep(n)
    return n


# The system notifications (Pushraker's errors and its updates): no
# printer's, though one sends and keeps them (settings.UNIVERSAL_ROWS)
# (pushraker_login: a test build's, kept apart in histories that have it)
SYSTEM_ROWS = ("pushraker_error", "pushraker_update", "pushraker_login",
               "pushraker_hardware", "pushraker_diagnostics")


def is_system(entry: Dict[str, Any]) -> bool:
    return entry.get("rid") in SYSTEM_ROWS


def _each() -> List["History"]:
    """Every printer's history once: a printer reconnected (or removed and
    added again) can leave an older History of the same folder behind
    until it's collected, which would count its notifications twice."""
    seen: Dict[str, "History"] = {}
    for h in list(INSTANCES):
        seen[os.path.realpath(h.folder)] = h
    return list(seen.values())


def would_delete(keep: int, mb: int) -> int:
    """How many notifications a smaller Keep (how many, how many MB) would
    delete, every printer's together."""
    return sum(h.would_delete(keep, mb) for h in _each())


def totals() -> Dict[str, int]:
    """Every printer's history together: how many, and their size."""
    count = size = 0
    for h in _each():
        count += len(h._ids())
        size += h.size()
    return {"count": count, "size": size}


def clear_all() -> None:
    for h in _each():
        h.clear()


# The newest that a full disk never takes: a few hundred KB
ROOM_KEEPS = 5


def make_room(enough: Callable[[], bool]) -> int:
    """The disk is almost full: the oldest notifications deleted, one at a
    time, until there is enough room or only the newest few are left. How
    many went."""
    gone = 0
    for h in _each():
        gone += h.make_room(enough)
    return gone


RX_ID = re.compile(r"^\d{13}-\d{3}$")
RX_RID = re.compile(r"[A-Za-z0-9_.-]{1,80}")
PER_PAGE_MAX = 60
# Why a send that Pushraker's end cut off didn't arrive
STOPPED = "Pushraker was stopped"


def shown(entry: Dict[str, Any]) -> Dict[str, Any]:
    """An entry for the page: the notification's name, kept in English, in
    Pushraker's language now. (What set it off, "received", stays as it is
    kept: the page goes by it.)"""
    if i18n.saying() == i18n.ENGLISH:
        return entry
    from . import settings
    rid, key = str(entry.get("rid") or ""), str(entry.get("key") or "")
    row = next((r for r in (
        "macro" if rid.startswith("macro_") else "progress"
        if rid.startswith("progress_") else key, rid)
        if r in settings.ROW_LABELS), "")
    out = dict(entry)
    if rid == "test":
        # (the editor's Test: of which notification)
        of = key[len("custom_"):] if key.startswith("custom_") else \
            settings.row_label(settings.TEMPLATE[key][1]) \
            if key in settings.TEMPLATE else ""
        out["label"] = i18n.t("srv.hist.test") + (f": {of}" if of else "")
    elif row and not rid.startswith("custom_"):
        out["label"] = settings.row_label(row)
    return out


def page(listed: List[Tuple[str, str, Any]], read: Callable[[Any, str],
         Optional[Dict[str, Any]]], number: Any, per: Any
         ) -> Dict[str, Any]:
    """One page of a history: `listed` (id, rid, whose) newest first and
    already filtered; only the page's entries are read (read(whose, id)).
    Returns {entries, page, pages, count}."""
    try:
        per = min(PER_PAGE_MAX, max(1, int(per)))
    except (TypeError, ValueError):
        per = 9
    pages = max(1, -(-len(listed) // per))
    try:
        number = min(max(0, int(number)), pages - 1)
    except (TypeError, ValueError):
        number = 0
    out = []
    for ident, _rid, whose in listed[number * per:number * per + per]:
        d = read(whose, ident)
        if d is not None:
            out.append(shown(d))
    return {"entries": out, "page": number, "pages": pages,
            "count": len(listed)}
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
        # Those that aren't through yet: each what add() would get
        self.waiting: Dict[Any, Dict[str, Any]] = {}
        self._pics: Dict[str, str] = {}     # source path -> file name
        self._lock = threading.Lock()
        # Two destinations done at once each write the entry, on threads
        self.writing = threading.Lock()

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
                if os.path.getsize(path) > PICTURE_MAX or \
                        diskroom.low(self.history.folder):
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

    def stopped(self) -> None:
        """Those that aren't through never will be."""
        with self._lock:
            _cut_off(self.data, list(self.waiting.values()))
            self.waiting.clear()


def _cut_off(data: Dict[str, Any], waiting: List[Dict[str, Any]]) -> None:
    now = time.time()
    data["sends"] = list(data.get("sends") or []) + [dict(
        {"picture": "", "card": None}, **dict(
            x, ok=False, tries=x.get("tries") or 0, cause=STOPPED, at=now,
            log=[[now, STOPPED]])) for x in waiting]


class History:
    def __init__(self, folder: str, keep: Optional[int] = None) -> None:
        self.folder = folder
        self.keep = clamp_keep(KEEP if keep is None else keep)
        # This printer's own notifications are kept (its General's Enable
        # notification history); the system notifications are kept
        # whatever it says
        self.own = True
        self._lock = threading.Lock()
        self._last = ""
        # id -> rid, from each entry's rid.<rid> file (an entry from
        # before it: its entry.json read once, and the file written)
        self._rids: Dict[str, str] = {}
        # id -> bytes, of entries already written (one never changes
        # after that): not measured again at every notification
        self._sizes: Dict[str, int] = {}
        # Those still being sent (one waiting for the internet can become
        # the oldest: its pictures are there, its entry.json not yet)
        self._open: "weakref.WeakSet[Entry]" = weakref.WeakSet()
        # The newest from before this start, until recover()
        self._before = next(iter(self._ids()), "")
        INSTANCES.add(self)

    def new_id(self) -> str:
        with self._lock:
            # After the newest there is, whatever the clock says: one set
            # back (a printer with no clock of its own starts at an old
            # date) made each new entry the oldest, removed at once
            last = self._last or next(iter(self._ids()), "")
            ms, n = int(time.time() * 1000), 0
            if last and f"{ms:013d}-{n:03d}" <= last:
                ms, n = int(last[:13]), int(last[14:]) + 1
                if n > 999:
                    ms, n = ms + 1, 0
            ident = f"{ms:013d}-{n:03d}"
            self._last = ident
            return ident

    @property
    def on(self) -> bool:
        return self.keep > 0

    def start(self, rid: str, key: str, label: str, title: str, body: str,
              links: List[Any], test: bool = False) -> Optional[Entry]:
        if not self.on or (not self.own and rid not in SYSTEM_ROWS) or \
                diskroom.low(self.folder):
            return None
        entry = Entry(self, rid, key, label, title, body,
                      [[str(a), str(b)] for a, b in links], test)
        with self._lock:
            self._open.add(entry)
        return entry

    def finish(self, entry: Optional[Entry], done: bool = True) -> None:
        """Written, then the oldest beyond `keep` removed. done=False: as
        far as it has got (one destination has it, another is still
        tried, or Pushraker stops): written again when it is done."""
        if entry is None:
            return
        if done:
            with self._lock:
                self._open.discard(entry)
        else:
            self.keep_open(entry)
        if not self.on:
            return
        if diskroom.low(self.folder):
            # (the disk filled up while it was being sent)
            shutil.rmtree(entry.folder, ignore_errors=True)
            return
        with entry.writing:
            data = dict(entry.data)
            data["sends"] = sorted(data["sends"],
                                   key=lambda s: s.get("name") or "")
            try:
                os.makedirs(entry.folder, exist_ok=True)
                tmp = os.path.join(entry.folder, "entry.json.part")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, default=str)
                os.replace(tmp, os.path.join(entry.folder, "entry.json"))
                self._mark(entry.folder, str(data.get("rid") or ""))
                if done:
                    self._closed(entry.folder)
            except OSError:
                if done:        # (else it is written again, or was before)
                    shutil.rmtree(entry.folder, ignore_errors=True)
                return
        if done:
            self.prune()

    def keep_open(self, entry: Entry) -> None:
        """One that isn't through yet, for the next start (see the top)."""
        if not self.on or diskroom.low(self.folder):
            return
        with entry.writing:
            # (asked here: one that ends meanwhile stays ended)
            with self._lock:
                going = entry in self._open
            with entry._lock:
                data = dict(entry.data, sends=list(entry.data["sends"]),
                            waiting=list(entry.waiting.values()))
            if not going:
                return
            try:
                if not data["waiting"]:
                    self._closed(entry.folder)
                    return
                os.makedirs(entry.folder, exist_ok=True)
                tmp = os.path.join(entry.folder, "open.json.part")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, default=str)
                os.replace(tmp, os.path.join(entry.folder, "open.json"))
            except OSError:
                pass

    @staticmethod
    def _closed(folder: str) -> None:
        try:
            os.unlink(os.path.join(folder, "open.json"))
        except OSError:
            pass

    def recover(self) -> None:
        """What was on its way when Pushraker was killed: said as that."""
        with self._lock:
            before, self._before = self._before, ""
        for ident in self._ids() if before else []:
            folder = os.path.join(self.folder, ident)
            path = os.path.join(folder, "open.json")
            if ident > before or not os.path.exists(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                _cut_off(data, data.pop("waiting"))
                tmp = os.path.join(folder, "entry.json.part")
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, default=str)
                os.replace(tmp, os.path.join(folder, "entry.json"))
                self._mark(folder, str(data.get("rid") or ""))
            except (OSError, ValueError, KeyError, TypeError,
                    AttributeError):
                pass
            self._closed(folder)

    def _ids(self) -> List[str]:
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        return sorted((n for n in names if RX_ID.match(n)), reverse=True)

    def prune(self) -> None:
        with self._lock:
            sending = {e.id for e in self._open}
        ids = [i for i in self._ids() if i not in sending]
        for ident in ids[self.keep:]:
            shutil.rmtree(os.path.join(self.folder, ident),
                          ignore_errors=True)
        # ...and the oldest beyond the size limit (the newest always stays)
        ids = ids[:self.keep]
        sizes, known = [], {}
        for i in ids:
            n = self._sizes.get(i)
            if n is None:
                folder = os.path.join(self.folder, i)
                n = _size(folder)
                if not os.path.exists(os.path.join(folder, "entry.json")):
                    sizes.append(n)     # (still being put together)
                    continue
            known[i] = n
            sizes.append(n)
        self._sizes = known
        total, limit = sum(sizes), MB * 1024 * 1024
        while len(ids) > 1 and total > limit:
            total -= sizes.pop()
            known.pop(ids[-1], None)
            shutil.rmtree(os.path.join(self.folder, ids.pop()),
                          ignore_errors=True)

    def make_room(self, enough: Callable[[], bool]) -> int:
        with self._lock:
            sending = {e.id for e in self._open}
        gone = 0
        for ident in reversed(self._ids()[ROOM_KEEPS:]):
            if enough():
                break
            if ident not in sending:
                shutil.rmtree(os.path.join(self.folder, ident),
                              ignore_errors=True)
                gone += 1
        return gone

    def set_keep(self, keep: int) -> None:
        self.keep = clamp_keep(keep)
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
            ids = [i for i, rid in self.index()
                   if (rid in SYSTEM_ROWS) != keep_sys]
        for ident in ids:
            shutil.rmtree(os.path.join(self.folder, ident),
                          ignore_errors=True)

    def counts(self) -> Dict[str, int]:
        idx = self.index()
        n = sum(1 for _i, rid in idx if rid in SYSTEM_ROWS)
        return {"own": len(idx) - n, "system": n}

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

    @staticmethod
    def _mark(folder: str, rid: str) -> None:
        if RX_RID.fullmatch(rid):
            try:
                open(os.path.join(folder, "rid." + rid), "w").close()
            except OSError:
                pass

    def rid_of(self, ident: str) -> str:
        """An entry's rid, from its rid.<rid> file ("" unreadable)."""
        if ident in self._rids:
            return self._rids[ident]
        folder = os.path.join(self.folder, ident)
        try:
            names = os.listdir(folder)
        except OSError:
            return ""
        rid = next((n[4:] for n in names if n.startswith("rid.")), None)
        if rid is None:
            d = self.read(ident)
            if d is None:
                # Not written yet (its pictures come first): looked at
                # again next time, never remembered as nobody's
                return ""
            rid = str(d.get("rid") or "")
            self._mark(folder, rid)
        self._rids[ident] = rid
        return rid

    def index(self) -> List[Tuple[str, str]]:
        """(id, rid) of every entry kept, newest first; no entry.json
        read (but once for an entry from before rid files)."""
        self.recover()
        ids = self._ids()[:max(self.keep, 0) or None]
        live = set(ids)
        # (another thread may be adding to it: a copy of its keys)
        for gone in [i for i in list(self._rids) if i not in live]:
            self._rids.pop(gone, None)
        return [(i, self.rid_of(i)) for i in ids]

    def read(self, ident: str) -> Optional[Dict[str, Any]]:
        try:
            with open(os.path.join(self.folder, ident, "entry.json"),
                      encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None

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
