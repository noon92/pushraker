# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Standalone pushraker's own log: pushraker.log in the data folder,
rotated with one older file kept (pushraker.log.1): info and up, 5 MB a
file; with debug logging (pushraker.debuglog), everything and each
printer's recording, 10 MB a file. Each line names the printer it's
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
import zipfile
from typing import List, Optional

MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 1                    # two files in all
NAME = "pushraker.log"

# The printer a line is about: set where a printer's work starts (its
# connection, its page's requests); tasks started from there inherit it
PRINTER: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pushraker_printer", default="")

# This install's log file, once setup() has run (standalone only)
path: Optional[str] = None

# Libraries that are chatty at debug level: their info and up only
QUIET = ("asyncio", "aiohttp.client", "aiohttp.internal", "aiohttp.server",
         "aiohttp.web", "urllib3", "paho", "PIL", "chardet", "charset_normalizer")


class _Printer(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.printer = PRINTER.get() or "-"
        return True


def setup(data_dir: str) -> None:
    """Console at info (docker logs), the file as debug logging says."""
    global path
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


# What diagnostics remove (as the printer's diagnostics do): secrets in
# URLs and key=value pairs, JSON secrets, IP and MAC addresses
_QUERY = re.compile(
    r"((?:key|token|api_key|access_code|password|passwd|secret|auth)=)"
    r"[^&\s\"']+", re.I)
_JSON = re.compile(
    r'("(?:[^"]*(?:key|token|password|secret|access_code|auth)[^"]*)"\s*:\s*)'
    r'"[^"]*"', re.I)
_URL_CRED = re.compile(r"(://)[^/\s:@]+(?::[^/\s@]*)?@")
_BEARER = re.compile(r"(Bearer\s+)\S+", re.I)
_MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def scrub(text: str) -> str:
    text = _QUERY.sub(r"\1<removed>", text)
    text = _JSON.sub(r'\1"<removed>"', text)
    text = _URL_CRED.sub(r"\1<removed>@", text)
    text = _BEARER.sub(r"\1<removed>", text)
    text = _MAC.sub("<mac>", text)
    return _IPV4.sub("<ip>", text)


def write_to(z: zipfile.ZipFile, folder: str = "standalone-logs") -> int:
    """This install's log files into an open .zip, scrubbed. How many."""
    n = 0
    for p in files():
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        z.writestr(f"{folder}/{os.path.basename(p)}", scrub(text),
                   compress_type=zipfile.ZIP_DEFLATED)
        n += 1
    return n


def add_to(data: bytes) -> bytes:
    """A printer's diagnostics .zip with this install's logs added."""
    if not files():
        return data
    buf = io.BytesIO(data)
    with zipfile.ZipFile(buf, "a") as z:
        write_to(z)
    return buf.getvalue()
