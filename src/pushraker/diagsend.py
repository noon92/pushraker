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
import platform
import os
import re
import ssl
import threading
import time
import urllib.parse
import zipfile
from typing import Any, Callable, Dict, Optional

from . import __version__, i18n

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


# Beside a diagnostics file that was sent: an empty file of its name plus
# this, so Pushraker still knows after a restart (and opens the box at
# Upload complete, not at the question)
SENT = ".sent"


def mark_sent(path: str) -> None:
    try:
        open(path + SENT, "w").close()
    except OSError:
        pass        # (not kept: asked again, the relay says it has it)


def was_sent(path: str) -> str:
    """The identifier of the file at `path` if it was sent ("" not)."""
    return of_name(os.path.basename(path)) \
        if os.path.isfile(path + SENT) else ""


def forget_sent(path: str) -> None:
    try:
        os.remove(path + SENT)
    except OSError:
        pass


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
    raise Refused(i18n.t("srv.send.https"))


# Where Pushraker runs, as the issue's install details word it
ON_PRINTER = "On the printer"
IN_DOCKER = "Standalone, in Docker"
NOT_DOCKER = "Standalone, not in Docker"


def issue_fields(where: str, printers: Any, installed: Any
                 ) -> Dict[str, str]:
    """What Open a GitHub issue fills into the issue form from this
    install, so nobody has to look it up: the version, the printers'
    models, and (install) where it runs, each printer's harness and
    connector, and the harnesses and plugins installed. Nothing that
    names the user: no printer names, no addresses.
    printers: {"model", "harness", "connector"} each; installed:
    (name, version) each."""
    models, lines = [], [
        f"Pushraker {__version__}, {where[:1].lower()}{where[1:]}",
        f"Python {platform.python_version()}, {platform.system()} "
        f"{platform.machine()}"]
    for p in printers:
        model = str(p.get("model") or "").strip() or "unknown model"
        if model not in models:
            models.append(model)
        lines.append(f"Printer: {model}; harness: "
                     f"{p.get('harness') or 'generic'}; connector: "
                     f"{p.get('connector') or 'Moonraker'}")
    got = ", ".join(f"{n} {v}".strip() for n, v in installed)
    lines.append("Installed: " + (got or "nothing"))
    return {"version": __version__, "printer": ", ".join(models)[:200],
            "install": "\n".join(lines)[:2000]}


class Upload:
    """One diagnostics file's send, for the page to follow: whether it
    is running, its percent, why it failed. Stopped by stop(); started
    again, it goes on from the part it was at."""

    def __init__(self) -> None:
        self.running = False
        self.percent = 0
        self.error = ""
        self._stop = threading.Event()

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
            got = send(path, moved, stopped)
        except Refused as e:
            self.error = why[0] or (
                "" if self._stop.is_set() else i18n.t("srv.send.failed", why=e))
            return None
        except Exception as e:      # (never left running)
            self.error = i18n.t("srv.send.failed", why=e)
            return None
        finally:
            self.running = False
        self.percent = 100
        mark_sent(path)
        return got


def _reason(status: int, body: bytes) -> str:
    try:
        said = str(json.loads(body.decode("utf-8", "replace")).get("error")
                   or "")
    except (ValueError, AttributeError):
        said = ""
    if said:
        return said[:200]
    return {409: i18n.t("srv.send.taken"),
            413: i18n.t("srv.send.large"),
            429: i18n.t("srv.send.many"),
            }.get(status, i18n.t("srv.send.answer", code=status))


def file_token(path: str, total: int) -> str:
    """The file's own token for the relay: made from the file (its first
    megabyte and its size), so Pushraker has it again after a restart
    without keeping anything, and only who holds the file can add to its
    package."""
    h = hashlib.sha256(b"pushraker-diagnostics:%d:" % total)
    with open(path, "rb") as f:
        h.update(f.read(1 << 20))
    return h.hexdigest()


def _post(base: str, query: Dict[str, Any], token: str, size: int,
          body: Optional[Callable[[Any], None]] = None) -> Dict[str, Any]:
    """One request to the relay's /upload: its answer."""
    conn, u = _connection(base + "/upload")
    try:
        conn.putrequest("POST", (u.path or "/") + "?"
                        + urllib.parse.urlencode(query))
        conn.putheader("Content-Type", "application/octet-stream")
        conn.putheader("Content-Length", str(size))
        conn.putheader("User-Agent", f"pushraker/{__version__}")
        conn.putheader("X-Upload-Token", token)
        conn.endheaders()
        cut: Optional[OSError] = None
        if body is not None:
            try:
                body(conn)
            except (ConnectionError, ssl.SSLError) as e:
                # (the relay may have said no before it had the whole
                # part, and closed: its reason is there to read)
                cut = e
                if conn.sock is not None:
                    conn.sock.settimeout(10)
        try:
            resp = conn.getresponse()
            out = resp.read(65536)
        except (OSError, http.client.HTTPException):
            if cut is not None:
                raise cut
            raise
        if cut is not None and resp.status == 200:
            raise cut           # (it can't have the whole part)
    except Refused:
        raise
    except (OSError, http.client.HTTPException) as e:
        raise Refused(i18n.t("srv.send.lost",
                             why=getattr(e, "strerror", "") or e))
    finally:
        conn.close()
    if resp.status != 200:
        raise Refused(_reason(resp.status, out))
    try:
        said = json.loads(out.decode("utf-8"))
        if str(said["code"]) != str(query["code"]):
            raise ValueError("another identifier")
        said["have"] = [int(n) for n in said.get("have") or []]
    except (ValueError, KeyError, TypeError):
        raise Refused(i18n.t("srv.send.odd"))
    return said


def send(path: str, progress: Optional[Callable[[int, int], None]] = None,
         stop: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """The file at `path` sent to the relay under the identifier in its
    name: {"code", "parts"}. Raises Refused with the reason.
    progress(sent, total) as it goes; stop(): true to give up between
    pieces. The relay is asked first which parts it has, so a send that
    was stopped, failed, or cut off by a restart goes on from there, and
    a file sent before is simply found whole. Blocking: run it in a
    thread."""
    base = relay()
    if not base:
        raise Refused(i18n.t("srv.send.no_relay"))
    try:
        total = os.path.getsize(path)
    except OSError as e:
        raise Refused(i18n.t("srv.send.unread", why=e.strerror or e))
    if total <= 0:
        raise Refused(i18n.t("srv.send.empty"))
    parts = max(1, -(-total // PART_MAX))
    if parts > PARTS_MAX:
        raise Refused(i18n.t("srv.send.too_large"))
    name = os.path.basename(path)
    code, sent = of_name(name), 0
    if not code:
        raise Refused(i18n.t("srv.send.no_code"))
    try:
        token = file_token(path, total)
    except OSError as e:
        raise Refused(i18n.t("srv.send.unread", why=e.strerror or e))
    have = set(_post(base, {"code": code, "parts": parts, "check": 1},
                     token, 0)["have"])
    with open(path, "rb") as f:
        for n in range(1, parts + 1):
            size = min(PART_MAX, total - (n - 1) * PART_MAX)
            if n in have:
                # (the relay has it from before)
                f.seek(size, os.SEEK_CUR)
                sent += size
                if progress is not None:
                    progress(sent, total)
                continue

            def body(conn: Any, size: int = size) -> None:
                nonlocal sent
                left = size
                while left > 0:
                    if stop is not None and stop():
                        raise Refused("stopped")
                    piece = f.read(min(PIECE, left))
                    if not piece:
                        raise Refused(i18n.t("srv.send.changed"))
                    conn.send(piece)
                    left -= len(piece)
                    sent += len(piece)
                    if progress is not None:
                        progress(sent, total)
            _post(base, {"part": n, "parts": parts, "size": total,
                         "name": name[:120], "code": code}, token, size,
                  body)
    return {"code": code, "parts": parts}
