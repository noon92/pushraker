# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A file on a printer, written whole or not at all: printer.cfg above all,
whose last part is Klipper's saved calibration, and which Klipper can't
start without.

  put()       through Moonraker. Its upload empties the file and copies the
              new text in, which a full disk or a power cut stops halfway.
              So: room is asked for first, the text goes into a file beside
              it, is read back, and only then renamed over it, which either
              happens or doesn't. Where that can't be done (a link; a
              Moonraker that won't), it is uploaded over the file, read back,
              and the text from before is put back when it isn't whole
  put_here()  the same for a file on this computer

Both keep the last KEEP copies of printer.cfg from before a change
(`copy`), as Klipper's SAVE_CONFIG keeps one."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import logging
import os
import re
import socket
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import i18n

# Left free on the printer's disk after a change
ROOM = 1024 * 1024
KEEP = 3
# Looks at what is there after a write, and seconds between them
LOOKS, LOOK_EVERY = 4, 1.
# One operation changes printer.cfg more than once: one copy for it
SAME_CHANGE = 60.

COPY = ".pushraker-"        # printer.cfg.pushraker-20261226-031500
RX_COPY = re.compile(r"\.pushraker-\d{8}-\d{6}$")


class NotWritten(OSError, RuntimeError):
    """Its text is for the user. `kind`: "room", "unchanged", "changed" (by
    somebody else meanwhile), "unread" or "gone" (no answer): the file is
    whole; "back": it wasn't, and is as before; "damaged", "damaged_copy":
    it isn't; "half": no answer, so it may not be."""

    def __init__(self, kind: str, text: str) -> None:
        super().__init__(text)
        self.kind = kind


SAID = {"room": "srv.file.room", "unchanged": "srv.file.unchanged",
        "changed": "srv.file.changed", "unread": "srv.file.unread",
        "gone": "srv.file.gone", "half": "srv.file.half",
        "back": "srv.file.back", "damaged": "srv.file.damaged",
        "damaged_copy": "srv.file.damaged_copy"}


class _NoAnswer(Exception):
    pass


def _why(e: Any) -> str:
    return (getattr(e, "strerror", None) or str(e) or type(e).__name__
            if isinstance(e, BaseException) else str(e)).rstrip(".")


def _copy_name(name: str) -> str:
    return name + COPY + time.strftime("%Y%m%d-%H%M%S")


def _old_copies(names: List[str], name: str, new: str) -> List[str]:
    """The copies of `name` there are too many of, with `new` just made."""
    have = sorted(n for n in names if n != new and n.startswith(name)
                  and RX_COPY.fullmatch(n[len(name):]))
    return have[:max(0, len(have) - (KEEP - 1))]


# What this Pushraker last wrote, by file: (its checksum, when)
_wrote: Dict[Tuple[Any, str], Tuple[str, float]] = {}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _own(key: Tuple[Any, str], was: bytes) -> bool:
    """Whether `was` is only a step of a change that has its copy."""
    last = _wrote.get(key)
    return last is not None and last[0] == _digest(was) and \
        time.monotonic() - last[1] < SAME_CHANGE


# ---- through Moonraker -----------------------------------------------------

def _part() -> str:
    """The end of the name of the file beside it: this Pushraker's own (two
    can look after one printer), the same each time, so that one left by a
    power cut is written over. (Not .cfg: an [include *.cfg] reads it.)"""
    from . import extensions
    me = f"{socket.gethostname()} {extensions.REGISTRY.install_dir}"
    return f".pushraker-{_digest(me.encode())[:8]}.part"


async def _look(client: Any, where: str) -> Optional[bytes]:
    """What is in the file now, None: there is none. _NoAnswer: not
    known."""
    path = "/server/files/config/" + where
    if hasattr(client, "fetch_bytes"):
        raw = await client.fetch_bytes(path)
    else:
        # (an earlier version's connector: text only)
        text = await client.fetch_text(path)
        if text is not None and "\ufffd" in text:
            raise _NoAnswer()
        raw = None if text is None else text.encode()
    if raw is not None or not hasattr(client, "fetch"):
        return raw
    # (None is also what a printer that doesn't answer gives)
    try:
        status, _ = await client.fetch(path)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        raise _NoAnswer() from e
    if status != 404:
        raise _NoAnswer()
    return None


async def _look_again(client: Any, where: str) -> Optional[bytes]:
    for n in range(LOOKS):
        try:
            return await _look(client, where)
        except _NoAnswer:
            if n == LOOKS - 1:
                raise
        await asyncio.sleep(LOOK_EVERY)
    raise _NoAnswer()


async def _drop(client: Any, where: str) -> None:
    with contextlib.suppress(Exception):
        await client.delete_file("config/" + where)


async def _folder(client: Any, folder: str
                  ) -> Tuple[Optional[int], Dict[str, Any]]:
    """(bytes free, the folder's files by name); None: not said."""
    for path in dict.fromkeys(("config/" + folder if folder else "config",
                               "config")):
        try:
            got = await client.call("server.files.get_directory",
                                    {"path": path})
        except asyncio.CancelledError:
            raise
        except Exception:
            continue            # (a folder that isn't there yet)
        if not isinstance(got, dict):
            continue
        disk = got.get("disk_usage")
        free = None
        if isinstance(disk, dict) and disk.get("total") and \
                isinstance(disk.get("free"), int):
            free = disk["free"]
        files = got.get("files") if path != "config" or not folder else []
        return free, {str(f.get("filename")): f for f in files or []
                      if isinstance(f, dict)}
    return None, {}


async def _beside(client: Any, where: str, data: bytes, folder: str) -> str:
    """`data` in a file beside it, seen to be whole: its path. Raises what
    went wrong, with nothing left behind."""
    part = where + _part()
    try:
        await client.upload("config", part.rpartition("/")[2], data,
                            **({"path": folder} if folder else {}))
        if await _look_again(client, part) != data:
            raise OSError(i18n.t("srv.file.short"))
    except _NoAnswer as e:
        raise NotWritten("gone", i18n.t("srv.file.gone",
                                        file=where)) from e
    except Exception:
        await _drop(client, part)
        raise
    return part


async def put(client: Any, name: str, data: bytes, folder: str = "",
              was: Optional[bytes] = None, copy: bool = False,
              must: bool = False) -> None:
    """`data` as the file `name` in the printer's config folder. `was`: the
    text it was made from; if the file has another by now, it is left alone.
    `copy`: a copy of the file from before is kept. `must`: Klipper can't
    start without this change, so it is tried on a full disk too. Raises
    NotWritten, whose text says what happened."""
    where = f"{folder}/{name}" if folder else name

    def refuse(kind: str, **values: Any) -> NotWritten:
        return NotWritten(kind, i18n.t(SAID[kind], file=where, **values))
    try:
        before = await _look_again(client, where)
    except _NoAnswer:
        raise refuse("unread")
    if was is not None and before != was:
        raise refuse("changed")
    if before == data:
        return
    free, files = await _folder(client, folder)
    full = free is not None and free < len(data) + ROOM
    if full and not must:
        raise refuse("room")
    kept = ""
    key = (getattr(client, "url", None) or id(client), where)
    if copy and before and _own(key, before):
        kept = "-"              # (this change's copy is there)
    elif copy and before and free is not None and \
            free >= len(data) + len(before) + ROOM:
        kept = _copy_name(where)
        try:
            await client.upload("config", kept.rpartition("/")[2], before,
                                **({"path": folder} if folder else {}))
            if await _look_again(client, kept) != before:
                raise OSError(i18n.t("srv.file.short"))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # (a disk that can't hold a copy isn't one to write to)
            await _drop(client, kept)
            if not must:
                raise refuse("gone") if isinstance(e, _NoAnswer) else \
                    refuse("unchanged", why=_why(e))
            kept = ""
        else:
            for old in _old_copies(list(files), name, kept):
                await _drop(client, f"{folder}/{old}" if folder else old)
    # (a link would be replaced by a file: Moonraker says "r" for one)
    link = (files.get(name) or {}).get("permissions") == "r"
    if not link and not full:
        part = ""
        try:
            part = await _beside(client, where, data, folder)
        except NotWritten:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if not must:
                raise refuse("unchanged", why=_why(e))
        if part and await _over(client, part, where, before, data, refuse):
            _wrote[key] = (_digest(data), time.monotonic())
            return
    await _upload_over(client, where, before, data, refuse,
                       "" if kept == "-" else kept)
    _wrote[key] = (_digest(data), time.monotonic())


async def _over(client: Any, part: str, where: str, before: Optional[bytes],
                data: bytes, refuse: Callable[..., NotWritten]) -> bool:
    """The file beside it renamed over it. False: this Moonraker doesn't,
    and the file is as it was."""
    try:
        if await _look_again(client, where) != before:
            await _drop(client, part)
            raise refuse("changed")
        why: Any = None
        try:
            await client.call("server.files.move", {
                "source": "config/" + part, "dest": "config/" + where})
        except asyncio.CancelledError:
            raise
        except Exception as e:
            why = e
        now = await _look_again(client, where)
    except _NoAnswer:
        raise refuse("gone")
    if now == data:
        return True
    await _drop(client, part)
    if now != before:
        raise refuse("changed")
    logging.info("[pushraker] %s couldn't be renamed into place (%s)",
                 where, why)
    return False


async def _upload_over(client: Any, where: str, before: Optional[bytes],
                       data: bytes, refuse: Callable[..., NotWritten],
                       kept: str) -> None:
    folder, _, name = where.rpartition("/")
    more = {"path": folder} if folder else {}
    why: Any = ""
    try:
        await client.upload("config", name, data, **more)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        why = e
    try:
        now = await _look_again(client, where)
        if now == data:
            return              # (also when only its answer was lost)
        if now == before:
            raise refuse("unchanged", why=_why(why or i18n.t("srv.file.short")))
        for _ in range(3):
            with contextlib.suppress(Exception):
                if before is None:
                    await client.delete_file("config/" + where)
                else:
                    await client.upload("config", name, before, **more)
            if await _look_again(client, where) == before:
                raise refuse("back") if before is not None else \
                    refuse("unchanged", why=_why(
                        why or i18n.t("srv.file.short")))
    except _NoAnswer:
        raise refuse("half")
    raise refuse("damaged_copy", copy=kept) if kept else refuse("damaged")


# ---- on this computer ------------------------------------------------------

def room_here(path: str, size: int) -> None:
    """NotWritten when `size` more bytes don't fit where `path` is."""
    try:
        st = os.statvfs(os.path.dirname(os.path.abspath(path)))
    except (OSError, AttributeError):       # (Windows has none)
        return
    # (root may use what is kept back for it)
    root = getattr(os, "geteuid", lambda: 1)() == 0
    free = (st.f_bfree if root else st.f_bavail) * (st.f_frsize or 1)
    if st.f_blocks and free < size + st.f_frsize:
        e = NotWritten("room", i18n.t("srv.file.room_here",
                                      file=os.path.basename(path)))
        e.errno = errno.ENOSPC
        raise e


def whole_here(path: str, data: bytes) -> None:
    """OSError unless the file just written holds `data`."""
    with open(path, "rb") as f:
        got = f.read()
    if got != data and got != data.replace(b"\n", os.linesep.encode()):
        raise OSError(errno.EIO, i18n.t("srv.file.short"))


def to_disk(f: Any) -> None:
    """What was written, on the disk itself. OSError: the disk is full or
    failing, so it isn't; a file system that can't do this is passed
    over."""
    f.flush()
    try:
        os.fsync(f.fileno())
    except OSError as e:
        if e.errno in (errno.ENOSPC, errno.EIO,
                       getattr(errno, "EDQUOT", errno.ENOSPC)):
            raise


def _write_here(path: str, data: bytes, mode: int,
                ready: Optional[Callable[[str], Any]]) -> None:
    tmp = path + ".tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            to_disk(f)
        whole_here(tmp, data)
        os.chmod(tmp, mode)
        if ready is not None:
            ready(tmp)
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    with contextlib.suppress(OSError):      # (the renaming too)
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def put_here(path: str, data: bytes, mode: int = 0o644, copy: bool = False,
             ready: Optional[Callable[[str], Any]] = None) -> None:
    """`data` as the file `path`; the file from before stays when it can't
    be written whole (NotWritten). `copy`: as in put(). `ready`: called with
    the new file's path before it takes the old one's place (its owner)."""
    path = os.path.realpath(path)       # (a link stays one)
    folder, name = os.path.split(path)
    room_here(path, len(data))
    try:
        before: Optional[bytes] = None
        with contextlib.suppress(FileNotFoundError):
            with open(path, "rb") as f:
                before = f.read()
        if copy and before and not _own((None, path), before):
            with contextlib.suppress(NotWritten):   # (if there is room)
                room_here(path, len(data) + len(before) + ROOM)
                kept = _copy_name(name)
                _write_here(os.path.join(folder, kept), before, mode, ready)
                for old in _old_copies(os.listdir(folder), name, kept):
                    os.remove(os.path.join(folder, old))
        _write_here(path, data, mode, ready)
    except OSError as e:
        raise NotWritten("unchanged", i18n.t(
            "srv.file.unchanged", file=name,
            why=_why(e))) from e
    _wrote[(None, path)] = (_digest(data), time.monotonic())
