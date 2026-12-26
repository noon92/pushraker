# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What an Anycubic Kobra in LAN mode says, and how it is asked: the login
(handshake), the topics, the words for a print's states, the error codes.
Every fact is from the public sources in NOTICE.md; nobody here has one of
these printers. Everything the printer sends is untrusted."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import math
import re
import secrets
import socket
import string
import threading
import time
import urllib.parse
from functools import partial
from typing import Any, Dict, Optional, Tuple

from . import aes
from .words import T

HTTP_PORT = 18910
CAMERA_PORT = 18088
PREFIX = "anycubic/anycubicCloud/v1"
ANSWER_MAX = 256 * 1024
TEXT_MAX = 300

# modelId -> (the marker the harnesses match, the name). (local, link and
# control agree; 20021-20023 are the Kobra 2 Pro, Plus and Max, whose
# firmware has no LAN mode: control, deskhub)
MODELS = {
    "20024": ("kobra3", "Anycubic Kobra 3"),
    "20027": ("kobra3_v2", "Anycubic Kobra 3 V2"),
    "20026": ("kobra3_max", "Anycubic Kobra 3 Max"),
    "20025": ("kobra_s1", "Anycubic Kobra S1"),
    "20029": ("kobra_s1_max", "Anycubic Kobra S1 Max"),
    "20028": ("kobra4", "Anycubic Kobra 4"),
    "20030": ("kobra_x", "Anycubic Kobra X"),
}
# The multi-material units' own model numbers (local, lan)
ACE_MODELS = {"40001": "ACE Pro", "40002": "ACE 2 Pro"}

# A print's states (project.state in "info", state in "print"; link's list
# from Anycubic's own page, local's and bridge's recordings). Any other
# word of a busy printer's print is one of its preparation steps
PRINTING = ("printing", "resumed")
PAUSED = ("paused", "pause")
# The file is on its way to the printer: "progress" counts the file, 0 to
# 100, before the print's own begins at 0 (lan, a print sent by the slicer)
FETCHING = ("downloading",)
# On the way to a state: nothing has changed yet
BETWEEN = ("pausing", "resuming", "stopping", "updated", "init")
# (the firmware writes "stoped")
ENDS = {"finished": "completed", "stoped": "cancelled",
        "stopped": "cancelled", "canceled": "cancelled",
        "cancelled": "cancelled", "failed": "error"}

# A person did it, on the screen, in the slicer or in the app
USER_PAUSED, USER_STOPPED = 10401, 10601
OK_CODES = (0, 200)
# "print" stoped with one of these is a cancel; with any other code the
# printer ended the print itself (local, control)
CANCEL_CODES = OK_CODES + (USER_STOPPED,)
# Out of filament (10402: local, link; 10107: Anycubic's page for it says
# the filament broke)
RUNOUT_CODES = (10402, 10107)

# What Anycubic's own error pages call these codes (the wiki's titles, as
# local and link list them, where the two agree). Any other code: the
# printer's own words
FAULTS = {
    10107: partial(T, "anycubic.fault.10107", "Filament broken"),
    10111: partial(T, "anycubic.fault.10111",
                   "The printer ended the print by itself"),
    10115: partial(T, "anycubic.fault.10115",
                   "The printer can't read the file"),
    10118: partial(T, "anycubic.fault.10118", "X-axis homing failed"),
    10119: partial(T, "anycubic.fault.10119", "Y-axis homing failed"),
    10120: partial(T, "anycubic.fault.10120", "Z-axis homing failed"),
    10121: partial(T, "anycubic.fault.10121", "Bed heating fault"),
    10122: partial(T, "anycubic.fault.10122", "Nozzle heating fault"),
    10123: partial(T, "anycubic.fault.10123",
                   "Bed temperature sensor fault"),
    10124: partial(T, "anycubic.fault.10124",
                   "Nozzle temperature sensor fault"),
    10402: partial(T, "anycubic.fault.10402", "Filament ran out"),
    11518: partial(T, "anycubic.fault.11518", "Filament is stuck"),
    11519: partial(T, "anycubic.fault.11519", "Filament is tangled"),
    11520: partial(T, "anycubic.fault.11520", "ACE filament fault"),
    11801: partial(T, "anycubic.fault.11801", "Spaghetti detected"),
    11842: partial(T, "anycubic.fault.11842",
                   "Filament is stuck or tangled"),
}


# ---- values from the printer ----------------------------------------------

def num(v: Any, default: Optional[float] = None) -> Optional[float]:
    """A finite number, or `default`."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return default
    try:
        n = float(v)
    except (ValueError, OverflowError):
        return default
    return n if math.isfinite(n) and abs(n) < 1e12 else default


def whole(v: Any, default: int = 0) -> int:
    n = num(v)
    return default if n is None else int(n)


def text(v: Any, most: int = TEXT_MAX) -> str:
    """One line of the printer's own words."""
    if not isinstance(v, (str, int)) or isinstance(v, bool):
        return ""
    return " ".join("".join(c if c.isprintable() else " "
                            for c in str(v)[:most * 2]).split())[:most]


def job_name(v: Any) -> str:
    """The print's file: a print started on the screen, or from a 3MF, is
    named with the folder it is unpacked in (".3mf_temp/<name>.gcode":
    local issue 12, lan)."""
    name = text(v, 400).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return "" if name in (".", "..") else name[:255]


def same_file(a: str, b: str) -> bool:
    """The same print's file, by either of its names: "x.gcode.3mf" is
    printed as "x.gcode" (lan)."""
    def stem(n: str) -> str:
        return re.sub(r"(?i)(\.gcode)?(\.3mf)?$", "", n)
    return bool(a and b) and stem(a) == stem(b)


def model(model_id: Any, name: Any = "") -> Tuple[str, str]:
    key, label = MODELS.get(str(model_id), ("unknown", ""))
    return key, label or text(name, 60) or "Anycubic printer"


def fault_text(code: int, said: Any = "") -> str:
    """What a code means: Anycubic's own name for it, else what the
    printer said with it (which can be Chinese), else that nothing is
    known."""
    known = FAULTS.get(code)
    return known() if known else text(said) or T(
        "anycubic.fault.unknown", "No description known")


def not_known() -> str:
    """The text of a print that is over, and nothing says how: told as an
    error (somebody should look), never as complete."""
    return T("anycubic.unseen", "Whether the print finished isn't known: the "
             "printer doesn't say")


# ---- the login --------------------------------------------------------------

class Refused(Exception):
    """Why the printer can't be used, in words for its page. `kind`:
    "cloud" LAN mode is off, "limit" it says that it takes no more
    connections, "unsupported", "other"; at its MQTT broker: "certificate"
    it wants another certificate, "login" it refused the login, "dropped"
    it hung up before it answered the login, "taken" it ended a connection
    that worked."""

    def __init__(self, why: str, kind: str = "other") -> None:
        super().__init__(why)
        self.kind = kind


def lan_off() -> str:
    return T("anycubic.connect.lan_off",
             "LAN mode is off on the printer. Turning it on removes the "
             "printer from your Anycubic account, and turning LAN mode off "
             "again doesn't bring the printer back")


def busy() -> str:
    return T("anycubic.connect.busy",
             "the printer takes no more connections: close Anycubic Slicer "
             "Next, or another program connected to the printer")


def taken() -> str:
    return T("anycubic.connect.taken",
             "the printer ended the connection: another program, such as "
             "Anycubic Slicer Next, seems to have the printer. Pushraker "
             "waits longer before each new try")


def certificate() -> str:
    return T("anycubic.connect.certificate",
             "this printer seems to accept only Anycubic's own programs: it "
             "asks for a certificate that Pushraker doesn't have")


def unsure() -> str:
    return T("anycubic.connect.unsure",
             "the printer ended the connection before the login. Either "
             "another program, such as Anycubic Slicer Next, has the "
             "printer, or the printer accepts only Anycubic's own programs")


def unsupported() -> str:
    return T("anycubic.connect.unsupported",
             "this printer has no LAN mode that Pushraker can use")


def strange() -> str:
    return T("anycubic.connect.strange",
             "the printer's answer couldn't be read")


def _hang_up(line: socket.socket) -> None:
    """Ends a connection that another thread may be reading from."""
    try:
        line.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _ask(host: str, port: int, method: str, path: str,
         timeout: float) -> Any:
    """One request, always to the printer's own address, wherever its
    answers point (no redirect is followed)."""
    c = http.client.HTTPConnection(host, port, timeout=timeout)
    late: Optional[threading.Timer] = None
    try:
        c.connect()
        # (a limit for the whole answer: the socket's is for each read)
        late = threading.Timer(2 * timeout, _hang_up, (c.sock,))
        late.daemon = True
        late.start()
        c.request(method, path, headers={"Accept": "application/json"})
        r = c.getresponse()
        body = r.read(ANSWER_MAX + 1)
        if r.status != 200 or len(body) > ANSWER_MAX:
            raise Refused(strange())
        return json.loads(body.decode("utf-8"))
    except (http.client.HTTPException, ValueError, RecursionError):
        raise Refused(strange()) from None
    finally:
        if late is not None:
            late.cancel()
        c.close()


def info(host: str, timeout: float = 8.) -> Dict[str, Any]:
    """GET /info: which printer it is and whether LAN mode is on, without
    a login."""
    d = _ask(host, HTTP_PORT, "GET", "/info", timeout)
    if not isinstance(d, dict) or not (d.get("modelId")
                                       or d.get("ctrlType")):
        raise Refused(strange())
    return d


def sign(token: str, stamp: str, nonce: str) -> str:
    def md5(s: str) -> str:
        return hashlib.md5(s.encode()).hexdigest()
    return md5(md5(token[:16]) + stamp + nonce)


def login(host: str, d: Dict[str, Any], timeout: float = 8.
          ) -> Dict[str, Any]:
    """The broker's login, from what /info said: {"port", "username",
    "password", "device", "cert", "key" (the printer's own certificate for
    whoever connects; "" when it gives none)}."""
    if d.get("ctrlType") == "cloud":
        raise Refused(lan_off(), "cloud")
    token, url = d.get("token"), d.get("ctrlInfoUrl")
    if not isinstance(token, str) or len(token) < 32 or \
            not isinstance(url, str) or not token.isascii():
        raise Refused(unsupported(), "unsupported")
    try:
        at = urllib.parse.urlsplit(url)
        port = at.port or HTTP_PORT
    except ValueError:
        raise Refused(strange()) from None
    stamp = str(int(time.time() * 1000))
    nonce = "".join(secrets.choice(string.ascii_letters + string.digits)
                    for _ in range(6))
    # (the same for each connection of this Pushraker to this printer:
    # not another client each time)
    me = hashlib.md5(f"pushraker:{d.get('cn')}".encode()).hexdigest().upper()
    path = "/" + urllib.parse.quote(at.path.lstrip("/")) + "?" + \
        urllib.parse.urlencode({"ts": stamp, "nonce": nonce,
                                "sign": sign(token, stamp, nonce),
                                "did": me})
    r = _ask(host, port, "POST", path, timeout)
    code = r.get("code") if isinstance(r, dict) else None
    if code == 19002:
        raise Refused(busy(), "limit")      # (link)
    sealed = r.get("data") if isinstance(r, dict) else None
    if code != 200 or not isinstance(sealed, dict):
        raise Refused(T("anycubic.connect.refused",
                        "the printer refused the connection (code {code})",
                        code=whole(code)))
    try:
        got = json.loads(aes.decrypt_cbc(
            base64.b64decode(sealed["info"]), token[16:32].encode(),
            str(sealed["token"]).encode()[:16].ljust(16, b"\0")))
        broker = urllib.parse.urlsplit(str(got["broker"]))
        out = {"port": broker.port or 9883,
               "username": str(got["username"]),
               "password": str(got["password"]),
               "device": str(got["deviceId"]),
               "cert": str(got.get("devicecrt") or ""),
               "key": str(got.get("devicepk") or "")}
    except (KeyError, TypeError, ValueError, RecursionError):
        raise Refused(strange()) from None
    # (it goes into the topics)
    if not re.fullmatch(r"[\w-]{1,64}", out["device"]):
        raise Refused(strange())
    return out


def secrets_out(x: Any) -> Any:
    """A message without what opens the printer: the addresses it gives
    (the upload's has a key in it, the camera's a token), and pictures,
    by their size."""
    if isinstance(x, dict):
        return {str(k): "<removed>" if str(k).lower() in (
            "urls", "fileuploadurl", "rtspurl", "token", "password",
            "username", "devicecrt", "devicepk", "ctrlinfourl")
            else secrets_out(v) for k, v in x.items()}
    if isinstance(x, list):
        return [secrets_out(v) for v in x]
    if isinstance(x, str) and len(x) > 2000:
        return f"<{len(x)} characters>"
    return x


# ---- the filament units --------------------------------------------------------

def _color(v: Any) -> str:
    if not isinstance(v, list) or len(v) < 3 or not all(
            isinstance(c, int) and 0 <= c <= 255 for c in v[:3]):
        return ""
    return "%02x%02x%02x" % tuple(v[:3])


def merge_units(old: Dict[int, Dict[str, Any]], data: Any,
                builtin: bool) -> Dict[int, Dict[str, Any]]:
    """The units after a "multiColorBox" message, which can list only
    some units, slots and fields (local): what isn't said stays. builtin:
    the Kobra X's own changer, number -1; on any other printer -1 is said
    of no unit at all (local)."""
    out = {k: dict(v, slots=dict(v["slots"])) for k, v in old.items()}
    boxes = data.get("multi_color_box") if isinstance(data, dict) else None
    if not isinstance(boxes, list):
        return out
    if not boxes:
        return {}               # (none connected: local, link)
    for b in boxes[:8]:
        uid = b.get("id") if isinstance(b, dict) else None
        if not isinstance(uid, int) or isinstance(uid, bool) or \
                not (0 <= uid <= 7 or uid == -1 and builtin):
            continue
        u = out.setdefault(uid, {"slots": {}})
        dry = b.get("drying_status")
        dry = dry if isinstance(dry, dict) else {}
        for key, v in (("model", b.get("model_id")),
                       ("temp", b.get("temp")),
                       ("loaded", b.get("loaded_slot")),
                       ("refill", b.get("auto_feed")),
                       ("humidity", b["humidity"] if num(b.get("humidity"))
                        is not None else dry.get("humidity")),
                       ("drying", dry.get("status")),
                       ("dry_target", dry.get("target_temp")),
                       ("dry_left", dry.get("remain_time"))):
            n = num(v)
            if n is not None:
                u[key] = int(n)
        slots = b.get("slots")
        for s in slots[:16] if isinstance(slots, list) else []:
            i = s.get("index") if isinstance(s, dict) else None
            if not isinstance(i, int) or not 0 <= i < 16:
                continue
            kind = text(s.get("type"), 40)
            u["slots"][i] = {
                # (4: no spool; link)
                "material": "" if s.get("status") == 4 else kind,
                "color": _color(s.get("color")),
                "sku": text(s.get("sku"), 40),
                "status": whole(s.get("status"), -1)}
    return out


def details(data: Any) -> Optional[Dict[str, Any]]:
    """What "fileDetails" says of a print's file (local issue 13, control):
    {"thumbnail": PNG or None, "meta": as Moonraker's}. None: another
    answer."""
    d = data.get("file_details") if isinstance(data, dict) else None
    if not isinstance(d, dict):
        return None
    png: Optional[bytes] = None
    for k in ("thumbnail", "png_image"):
        v = d.get(k)
        if isinstance(v, str) and 0 < len(v) < 3 * 1024 * 1024:
            try:
                got = base64.b64decode(v.split(",", 1)[-1])
            except ValueError:
                continue
            if got[:8] == b"\x89PNG\r\n\x1a\n" and len(got) > 24:
                png = got
                break
    meta: Dict[str, Any] = {}
    grams = [num(p.get("filament_used"), 0.) or 0.
             for p in d.get("paint_infos") or [] if isinstance(p, dict)] \
        if isinstance(d.get("paint_infos"), list) else []
    if sum(grams) > 0:
        meta["filament_weight_total"] = round(sum(grams), 2)
    # (a Kobra X's: control)
    for key, name in (("estimated_time_s", "estimated_time"),
                      ("layer_count", "layer_count")):
        n = num(d.get(key))
        if n and n > 0:
            meta[name] = int(n)
    return {"thumbnail": png, "meta": meta}


def png_size(png: bytes) -> Tuple[int, int]:
    return (int.from_bytes(png[16:20], "big"),
            int.from_bytes(png[20:24], "big"))


def topics(model_id: str, device: str) -> Tuple[str, str]:
    """(what the printer's reports are under, what it is asked under)."""
    return (f"{PREFIX}/printer/public/{model_id}/{device}",
            f"{PREFIX}/web/printer/{model_id}/{device}")


