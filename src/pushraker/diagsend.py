# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Send to the Pushraker team: a finished diagnostics download, uploaded
to the project's relay only when the user presses the button, and a
short code given back to paste into a GitHub issue. The file goes to a
private store; the code says which file, nothing more.

Nothing is sent unless the button is pressed. The relay's address is the
only thing of it kept here: it holds no key (a key in public code is
everyone's), so the relay itself limits what anyone may send to it.

A file above PART_MAX goes as several parts under one code. Read from
disk a piece at a time, at low priority: on a printer this runs inside
Moonraker."""

import hashlib
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.parse
import zipfile
from typing import Any, Callable, Dict, Optional

from . import __version__

# The relay's address. PUSHRAKER_DIAG_RELAY overrides it (tests, a fork's
# own relay); "none" there: no relay, and the button isn't offered
RELAY = "https://pushraker-diagnostics.noon92.workers.dev"
# The largest part sent in one request, and the most parts of one file
PART_MAX = 50 * 1024 * 1024
PARTS_MAX = 8
# One piece read and written at a time
PIECE = 256 * 1024
TIMEOUT = 60


# A diagnostics file's identifier: six letters and digits a person can
# read out and type (none that look alike: no 0 O 1 I L U)
ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
ID_LENGTH = 6
RX_ID = re.compile(r"[%s]{%d}" % (ALPHABET, ID_LENGTH))
ID_FILE = "identifier.txt"


def identifier(seed: str) -> str:
    """Six characters from a checksum of `seed`."""
    d = hashlib.sha256(seed.encode("utf-8", "replace")).digest()
    return "".join(ALPHABET[b % len(ALPHABET)] for b in d[:ID_LENGTH])


def stamp(path: str) -> str:
    """The finished diagnostics file at `path` given its identifier: made
    from the checksums of everything in it (Pushraker's own log among
    them) and the time, and written into it as identifier.txt, so the
    file says which one it is wherever it ends up. Its identifier."""
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        seed = "".join(f"{i.filename}:{i.CRC:08x}:{i.file_size};"
                       for i in z.infolist()) + str(time.time_ns())
        ident = identifier(seed)
        z.writestr(ID_FILE, ident + "\n")
    return ident


def named(name: str, ident: str) -> str:
    """A diagnostics file's name with its identifier in it:
    pushraker-diagnostics-…-K7M2QX.zip"""
    stem, ext = os.path.splitext(name)
    return f"{stem}-{ident}{ext or '.zip'}"


def of_name(name: str) -> str:
    """The identifier in a diagnostics file's name ("" none)."""
    m = re.search(r"-(%s)\.zip$" % RX_ID.pattern, name or "")
    return m.group(1) if m else ""


def relay() -> str:
    own = os.environ.get("PUSHRAKER_DIAG_RELAY", "").strip()
    if own.lower() in ("none", "off"):
        return ""
    return (own or RELAY).rstrip("/")


def available() -> bool:
    return bool(relay())


class Refused(Exception):
    """The relay said no, or couldn't be reached: its reason, for the
    page."""


def _connection(url: str) -> Any:
    u = urllib.parse.urlsplit(url)
    if u.scheme == "https":
        return http.client.HTTPSConnection(
            u.hostname, u.port or 443, timeout=TIMEOUT,
            context=ssl.create_default_context()), u
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost",
                                             "::1"):
        # (a test's own relay; never a real one in the clear)
        return http.client.HTTPConnection(u.hostname, u.port or 80,
                                          timeout=TIMEOUT), u
    raise Refused("the relay's address isn't https")


class Upload:
    """One diagnostics file's send, for the page to follow: whether it
    is running, its percent, why it failed. Stopped by stop(); started
    again, it goes on from the part it was at."""

    def __init__(self) -> None:
        self.running = False
        self.percent = 0
        self.error = ""
        self._stop = threading.Event()
        self._resume: Dict[str, Any] = {}

    def info(self) -> Dict[str, Any]:
        return {"running": self.running, "percent": self.percent,
                "error": self.error}

    def stop(self) -> None:
        self._stop.set()

    def begin(self) -> None:
        """Before run(), where the page asked: running from now."""
        self._stop.clear()
        self.running, self.error = True, ""

    def run(self, path: str,
            also_stop: Optional[Callable[[], str]] = None
            ) -> Optional[Dict[str, Any]]:
        """Blocking (a thread). The send's result; None stopped or
        failed (error says why, "" stopped by the user). also_stop():
        a reason to stop that isn't the user's ("" none)."""
        why = [""]

        def stopped() -> bool:
            if self._stop.is_set():
                return True
            why[0] = also_stop() if also_stop is not None else ""
            return bool(why[0])

        def moved(sent: int, total: int) -> None:
            # (100 is for the relay having answered)
            self.percent = min(99, sent * 100 // max(1, total))
        try:
            got = send(path, moved, stopped, self._resume)
        except Refused as e:
            self.error = why[0] or (
                "" if self._stop.is_set() else f"Not sent: {e}")
            return None
        except Exception as e:      # (never left running)
            self.error = f"Not sent: {e}"
            return None
        finally:
            self.running = False
        self.percent = 100
        return got


def _reason(status: int, body: bytes) -> str:
    try:
        said = str(json.loads(body.decode("utf-8", "replace")).get("error")
                   or "")
    except (ValueError, AttributeError):
        said = ""
    if said:
        return said[:200]
    return {409: "its identifier is already used: download diagnostics "
                 "again, then send",
            413: "the file is too large for the relay",
            429: "too many sent from here today: try again tomorrow",
            }.get(status, f"the relay answered {status}")


def send(path: str, progress: Optional[Callable[[int, int], None]] = None,
         stop: Optional[Callable[[], bool]] = None,
         resume: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The file at `path` sent to the relay under the identifier in its
    name: {"code", "parts"}. Raises
    Refused with the reason. progress(sent, total) as it goes; stop():
    true to give up between pieces. resume: a dict this keeps the parts
    done and the relay's token in, so a send that was stopped or failed
    goes on from the part it was at. Blocking: run it in a thread."""
    base = relay()
    if not base:
        raise Refused("this Pushraker has no relay to send to")
    try:
        total = os.path.getsize(path)
    except OSError as e:
        raise Refused(f"the file can't be read ({e.strerror or e})")
    if total <= 0:
        raise Refused("the file is empty")
    parts = max(1, -(-total // PART_MAX))
    if parts > PARTS_MAX:
        raise Refused("the file is too large to send")
    code, token, sent = of_name(os.path.basename(path)), "", 0
    kept = resume if resume is not None else {}
    done = int(kept.get("done") or 0) if kept.get("token") else 0
    token = str(kept.get("token") or "") if done else ""
    if not code:
        raise Refused("the file has no identifier: download diagnostics "
                      "again")
    with open(path, "rb") as f:
        for n in range(1, parts + 1):
            size = min(PART_MAX, total - (n - 1) * PART_MAX)
            if n <= done:
                # (sent before this was stopped)
                f.seek(size, os.SEEK_CUR)
                sent += size
                continue
            query = {"part": n, "parts": parts, "size": total,
                     "name": os.path.basename(path)[:120], "code": code}
            conn, u = _connection(base + "/upload")
            try:
                conn.putrequest(
                    "POST", (u.path or "/") + "?"
                    + urllib.parse.urlencode(query))
                conn.putheader("Content-Type", "application/octet-stream")
                conn.putheader("Content-Length", str(size))
                conn.putheader("User-Agent", f"pushraker/{__version__}")
                if token:
                    conn.putheader("X-Upload-Token", token)
                conn.endheaders()
                left = size
                while left > 0:
                    if stop is not None and stop():
                        raise Refused("stopped")
                    piece = f.read(min(PIECE, left))
                    if not piece:
                        raise Refused("the file changed while it was sent")
                    conn.send(piece)
                    left -= len(piece)
                    sent += len(piece)
                    if progress is not None:
                        progress(sent, total)
                resp = conn.getresponse()
                body = resp.read(65536)
            except Refused:
                raise
            except (OSError, http.client.HTTPException) as e:
                raise Refused("the relay couldn't be reached "
                              f"({getattr(e, 'strerror', '') or e})")
            finally:
                conn.close()
            if resp.status != 200:
                raise Refused(_reason(resp.status, body))
            try:
                said = json.loads(body.decode("utf-8"))
                if str(said["code"]) != code:
                    raise ValueError("another identifier")
                token = str(said.get("token") or token)
            except (ValueError, KeyError, TypeError):
                raise Refused("the relay's answer made no sense")
            kept["token"], kept["done"] = token, n
    return {"code": code, "parts": parts}
