# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone pushraker's own log: pushraker.log in the data folder,
rotated with one older file kept (pushraker.log.1): info and up, 5 MB a
file; with debug logging (pushraker.debuglog), everything and each
printer's recording, up to the Maximum log size. Each line names the printer it's
about. On a printer pushraker
logs into Moonraker's log instead, so none of this runs there.

Diagnostics add these files (scrubbed like the rest of the .zip):
a printer's own download and the all-printers download both."""

from __future__ import annotations

import contextvars
import io
import logging
import logging.handlers
import os
import re
import time
import zipfile
from typing import Callable, Iterable, List, Optional

from ..scrub import pieces, scrub_text

MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 1                    # two files in all
NAME = "pushraker.log"

# The printer a line is about: set where a printer's work starts (its
# connection, its page's requests); tasks started from there inherit it
PRINTER: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pushraker_printer", default="")

# What is private in this install's own settings, every printer's (its
# topics, accounts, servers, access codes): the log is about all of them.
# The host puts its own here (host.py)
private: Callable[[], Iterable[str]] = lambda: ()

# This install's log file, once setup() has run (standalone only)
path: Optional[str] = None

# Libraries that are chatty at debug level: their info and up only
QUIET = ("asyncio", "aiohttp.client", "aiohttp.internal", "aiohttp.server",
         "aiohttp.web", "urllib3", "paho", "PIL", "chardet", "charset_normalizer")


class _Printer(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.printer = PRINTER.get() or "-"
        return True


class _NoKeys(logging.Filter):
    """A request's line without an incoming webhook's key (the key is the
    webhook's only lock; the log and the console aren't secret), without
    the key of a "Mute this print" link (k) and without the page's own
    key (pk, door.py)."""
    KEY = re.compile(r"([?&](?:key|k|pk)=)[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            text = record.getMessage()
            if "k=" in text or "key=" in text:
                record.msg, record.args = self.KEY.sub(r"\1<removed>",
                                                       text), None
        except Exception:
            pass
        return True


def setup(data_dir: str) -> None:
    """Console at info (docker logs), the file as debug logging says."""
    global path
    logging.getLogger("aiohttp.access").addFilter(_NoKeys())
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s [%(printer)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    tag = _Printer()
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(fmt)
    console.addFilter(tag)
    root.addHandler(console)
    for name in QUIET:
        logging.getLogger(name).setLevel(logging.INFO)
    try:
        os.makedirs(data_dir, exist_ok=True)
        p = os.path.join(data_dir, NAME)
        f = logging.handlers.RotatingFileHandler(
            p, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    except OSError as e:
        logging.warning("No log file in %s: %s", data_dir, e)
        return
    f.setLevel(logging.INFO)
    f.setFormatter(fmt)
    f.addFilter(tag)
    root.addHandler(f)
    path = p
    from .. import debuglog
    debuglog.use_handler(f)
    debuglog.load(os.path.join(data_dir, "debug_log"))


def files() -> List[str]:
    """The log files there are, older first."""
    if not path:
        return []
    out = [f"{path}.{i}" for i in range(BACKUPS, 0, -1)] + [path]
    return [p for p in out if os.path.isfile(p)]


def scrub(text: str, literals: Iterable[str] = ()) -> str:
    """Everything private out (pushraker.scrub), as the printer's
    diagnostics do."""
    return scrub_text(text, literals)


def write_to(z: zipfile.ZipFile, folder: str = "standalone-logs",
             moved: Optional[Callable[[int, int], None]] = None,
             literals: Iterable[str] = ()) -> int:
    """This install's log files into an open .zip, scrubbed. How many.
    A piece at a time (whole lines): a debug log is many MB, and read
    whole it would take several times its size in memory. moved(done,
    total): how far along, in bytes of the logs, after each piece.
    `literals`: more to remove wherever it is, with what every printer's
    settings say is private."""
    n = 0
    gone = list(literals)
    try:
        gone += private()
    except Exception as e:
        logging.warning("[pushraker] diagnostics: the settings' names not "
                        "read: %s", type(e).__name__)
    paths = files()
    total = sum(os.path.getsize(p) for p in paths if os.path.isfile(p))
    done = 0
    for p in paths:
        try:
            info = zipfile.ZipInfo(f"{folder}/{os.path.basename(p)}",
                                   time.localtime()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(p, encoding="utf-8", errors="replace") as f, \
                    z.open(info, "w", force_zip64=True) as out:
                # (128 KB at a time: on a slow computer each piece
                # takes seconds, and the progress bar moves with it)
                for lines in pieces(f, 1 << 17):
                    out.write(scrub("".join(lines), gone).encode("utf-8"))
                    done += sum(len(x) for x in lines)
                    if moved is not None:
                        moved(min(done, total), total)
        except OSError:
            continue
        n += 1
    return n


def add_to_file(path: str, literals: Iterable[str] = ()) -> None:
    """A printer's diagnostics .zip on disk with this install's logs
    added, a piece at a time."""
    if not files():
        return
    with zipfile.ZipFile(path, "a") as z:
        write_to(z, literals=literals)


def add_to(data: bytes, literals: Iterable[str] = ()) -> bytes:
    """A printer's diagnostics .zip with this install's logs added."""
    if not files():
        return data
    buf = io.BytesIO(data)
    with zipfile.ZipFile(buf, "a") as z:
        write_to(z, literals=literals)
    return buf.getvalue()
