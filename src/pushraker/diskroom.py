# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How much room there is on the disk Pushraker writes to, and what is
still written when there is little: the one place that knows.

On a printer that is the printer's own disk, which its G-code files,
timelapses and logs fill, and which Klipper and Moonraker need too;
standalone, it is this computer's. (Each Klipper printer's disk, seen from
standalone, is looked at by the component, through Moonraker, with the
same limit().)

Two steps:

- **low()**: under limit(). Nothing is written that can wait: no
  notification history, pictures, logs, diagnostics, downloads, updates or
  macros. Notifications go out all the same, a picture on its way through
  memory (temp_dir()). It stays low until there is a quarter more than the
  limit, so that it doesn't flip back and forth.
- **Under SAVE_ROOM**: no settings are saved either (need_save()), said
  before anything is written: a file cut short, or one of two written, is
  worse than none.

The small files a print's notifications go by (which print it is, what was
told) are still written over the ones before them, which takes no room.

limit(): 2 % of the disk, 50 MB at least and 500 MB at most, but never more
than a quarter of it. A printer with 8 GB: about 150 MB, a couple of large
G-code files, so there is time to act while everything still works; one
whose data has a partition of 128 MB: 32 MB.

Reading the free space is one call to the system, with nothing read from
the disk, and is remembered for a few seconds: fine on the event loop."""

from __future__ import annotations

import errno
import os
import shutil
import tempfile
import threading
import time
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple

from . import i18n

MB = 1 << 20
LEAST, MOST, PART, QUARTER = 50 * MB, 500 * MB, 0.02, 0.25
BACK = 1.25             # of the limit: room again
SAVE_ROOM = MB          # the settings, their copies and the new files
PICTURE_ROOM = 8 * MB   # in a temporary folder that is memory
KEEP_SECONDS = 5.
# Where programs keep files in memory (Linux)
MEMORY = "/dev/shm"
# How much of a disk is looked through for what fills it
MOST_FILES, MOST_SECONDS = 50000, 20.


class Space(NamedTuple):
    free: int
    total: int


class Full(OSError):
    """Not written: too little room on the disk (or it is read-only). Its
    text is for the user."""

    def __init__(self, said: str, number: int = errno.ENOSPC) -> None:
        super().__init__(number, said)
        self.said = said

    def __str__(self) -> str:
        return self.said


# What Pushraker writes to (home()): the default of what is asked here
_home = ""
_lock = threading.Lock()
# a disk (its device number): (when, its space, low)
_seen: Dict[int, Tuple[float, Optional[Space], bool]] = {}


def home(folder: str) -> None:
    """Pushraker's own data folder."""
    global _home
    _home = folder
    forget()


def forget() -> None:
    """The next question reads the disk again."""
    with _lock:
        for k, (_at, sp, was) in list(_seen.items()):
            _seen[k] = (-1e9, sp, was)


def limit(total: int) -> int:
    """Under this much, in bytes, a disk of this size is almost full."""
    return int(min(max(LEAST, min(MOST, total * PART)), total * QUARTER))


def chosen(text: str, total: int) -> float:
    """The user's own limit in bytes: "800" is MB, "5%" a part of the
    disk; empty (0): the one above."""
    n = text.rstrip("% ")
    try:
        return float(n) * (total / 100. if "%" in text else MB) if n else 0.
    except ValueError:
        return 0.


def under(space: Space, text: str, was: bool = False) -> bool:
    """Under the user's own limit; `was`: until there is a quarter more
    (half of what is above a limit so high that this is never there)."""
    least = chosen(text, space.total)
    if was:
        least = min(least * BACK, (least + space.total) / 2.)
    return space.total > 0 and space.free < least


def is_low(space: Optional[Space], was: bool = False) -> bool:
    if space is None or space.total <= 0:
        return False
    return space.free < limit(space.total) * (BACK if was else 1)


def _there(folder: str) -> str:
    """The folder, or the one it will be made in."""
    folder = os.path.abspath(folder or ".")
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
    return folder


def read(folder: str) -> Optional[Space]:
    """The disk's space at this moment; None when it can't be told."""
    try:
        d = shutil.disk_usage(_there(folder))
    except (OSError, ValueError):
        return None
    total = int(getattr(d, "total", 0) or 0)
    return Space(int(d.free), total) if total > 0 else None


def _look(folder: str = "") -> Tuple[Optional[Space], bool]:
    folder = folder or _home
    if not folder:
        return None, False
    now = time.monotonic()
    try:
        disk = os.stat(_there(folder)).st_dev
    except OSError:
        return None, False
    with _lock:
        had = _seen.get(disk)
    if had is not None and now - had[0] < KEEP_SECONDS:
        return had[1], had[2]
    sp = read(folder)
    low_now = is_low(sp, had[2] if had else False)
    with _lock:
        _seen[disk] = (now, sp, low_now)
    return sp, low_now


def space(folder: str = "") -> Optional[Space]:
    return _look(folder)[0]


def low(folder: str = "") -> bool:
    """Almost full: nothing is written there that can wait."""
    return _look(folder)[1]


def need(folder: str = "") -> None:
    """Before something that can wait (a download, an update, a file that
    was asked for). Full: not now, in words for the user."""
    sp, short = _look(folder)
    if short and sp is not None:
        raise Full(i18n.t("srv.disk.wait", free=size_text(sp.free)))


def need_save(folder: str = "") -> None:
    """Before settings are saved. Full: nothing was saved."""
    folder = folder or _home
    if folder and _read_only(folder):
        raise Full(i18n.t("srv.disk.not_saved_read_only"), errno.EROFS)
    sp = read(folder) if folder else None
    if sp is not None and sp.free < SAVE_ROOM:
        raise Full(i18n.t("srv.disk.not_saved"))


def _read_only(folder: str) -> bool:
    """A disk that only gives (an SD card that fails is made so)."""
    try:
        return bool(os.statvfs(_there(folder)).f_flag & os.ST_RDONLY)
    except (OSError, AttributeError, ValueError):   # (Windows has none)
        return False


def full(e: BaseException) -> bool:
    """Whether this error says that the disk is full."""
    return isinstance(e, OSError) and e.errno in (
        errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC))


def why(e: BaseException) -> Any:
    """An error's words: a full or read-only disk's plainly, and none with
    a number and the file's path in it."""
    if isinstance(e, Full):
        return e
    if full(e):
        return i18n.t("srv.disk.full")
    if isinstance(e, OSError) and e.errno == errno.EROFS:
        return i18n.t("srv.disk.read_only")
    if type(e) in (OSError, PermissionError, FileNotFoundError,
                   NotADirectoryError, IsADirectoryError) and e.errno:
        return e.strerror or e      # type: ignore[attr-defined]
    return e


def size_text(n: float) -> str:
    """"42 MB", "3.1 GB"."""
    if n >= 1000 * MB:
        return f"{n / (1 << 30):.1f} GB"
    return f"{int(n // MB)} MB"


# -- a picture on its way out --

def _same_disk(a: str, b: str) -> bool:
    try:
        return os.stat(_there(a)).st_dev == os.stat(_there(b)).st_dev
    except OSError:
        return False


def temp_dir() -> Optional[str]:
    """Where a temporary folder is made: None (the system's own place), or,
    when that is on a disk that is almost full, memory. Full when there is
    neither (the notification then goes out without its picture)."""
    there = tempfile.gettempdir()
    sp = read(there)
    if sp is None:
        return None
    if _home and _same_disk(there, _home):
        if not low():
            return None
    elif sp.free >= PICTURE_ROOM:
        return None         # (often memory itself: small, but not a disk)
    spare = read(MEMORY) if os.path.isdir(MEMORY) \
        and os.access(MEMORY, os.W_OK) else None
    if spare is not None and spare.free >= PICTURE_ROOM:
        return MEMORY
    raise Full(i18n.t("srv.disk.wait", free=size_text(sp.free)))


def mkdtemp(prefix: str) -> str:
    """tempfile.mkdtemp, for something small on its way out."""
    return tempfile.mkdtemp(prefix=prefix, dir=temp_dir())


# -- what fills a disk --

def _files(top: str, until: float, left: List[int]
           ) -> Iterator[Tuple[str, int]]:
    """(the folder in `top` it is under, size) of every file there."""
    todo = [(top, "")]
    while todo:
        folder, part = todo.pop()
        try:
            with os.scandir(folder) as it:
                for e in it:
                    left[0] -= 1
                    if left[0] < 0 or time.monotonic() > until:
                        return
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append((e.path, part or e.name))
                        elif e.is_file(follow_symlinks=False):
                            yield part, e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue


def kind_of(root: str, part: str = "") -> str:
    """What a file in this folder of Moonraker's is to the user."""
    if "timelapse" in (root.lower(), part.lower()):
        return "timelapses"
    return {"gcodes": "gcodes", "logs": "logs"}.get(root, "")


def fills(folders: Dict[str, str], disk: str) -> Dict[str, int]:
    """{"timelapses" | "gcodes" | "logs": bytes} of these folders of
    Moonraker's ({its name: its path}), those on the same disk as `disk`.
    Blocking: in a thread."""
    out: Dict[str, int] = {}
    until, left = time.monotonic() + MOST_SECONDS, [MOST_FILES]
    for root, path in folders.items():
        if not kind_of(root) or not os.path.isdir(path) or \
                not _same_disk(path, disk):
            continue
        for part, n in _files(path, until, left):
            k = kind_of(root, part)
            out[k] = out.get(k, 0) + n
    return out


def listed(files: Any, root: str, into: Dict[str, int]) -> None:
    """The same, from Moonraker's list of a folder's files."""
    for f in files if isinstance(files, list) else []:
        try:
            path, n = str(f.get("path") or ""), int(f.get("size") or 0)
        except (AttributeError, TypeError, ValueError):
            continue
        k = kind_of(root, path.split("/")[0] if "/" in path else "")
        if k:
            into[k] = into.get(k, 0) + n
