# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""PrusaLink, the web server in a Prusa printer, as Prusa's own source has it
(github.com/prusa3d/Prusa-Firmware-Buddy, master in December 2026; file:line
is there). Nothing here was seen on a printer yet.

  login      HTTP Digest as in RFC 2069: no qop, no algorithm
             (lib/WUI/nhttp/status_page.cpp:98, req_parser.cpp:392). User
             "maker" (lib/WUI/wui_api.h:19), realm "Printer API"
             (AUTH_REALM). A nonce is 16 hex digits: a number made anew at
             each start of the printer, then its clock (req_parser.cpp:323);
             it is good for 300 s (src/common/http/types.h:164)
  answers    checked and cleaned here, whatever comes: Status, file_of,
             version_of, info_of"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import urllib.parse
from typing import Any, Dict, Optional, Tuple

USER = "maker"
REALM = "Printer API"
# The whole challenge, nothing looser: another device at this address could
# use an answer to guess the password
RX_CHALLENGE = re.compile(
    r'Digest realm="' + REALM + r'", *nonce="([0-9a-f]{16})"'
    r'(?:, *stale=(?:true|false))?')

# /api/version "printer", "type.version.subversion"
# (include/common/printer_model_data.hpp:27-175; from firmware 6.5 on:
# lib/WUI/link_content/basic_gets.cpp:222) -> (key of the marker object
# "prusa_model <key>", name)
MODELS = {
    "1.3.5": ("mk3_5", "Prusa MK3.5"), "1.3.6": ("mk3_5s", "Prusa MK3.5S"),
    "1.3.9": ("mk3_9", "Prusa MK3.9"), "1.3.10": ("mk3_9s", "Prusa MK3.9S"),
    "1.4.0": ("mk4", "Prusa MK4"), "1.4.1": ("mk4s", "Prusa MK4S"),
    "2.1.0": ("mini", "Prusa MINI"),
    "3.1.0": ("xl", "Prusa XL"), "5.1.0": ("xl", "Prusa XL"),
    "3.1.1": ("xl_plus", "Prusa XL+"),
    "7.1.0": ("core_one", "Prusa CORE One"),
    "7.2.0": ("core_one", "Prusa CORE One"),
    "7.10.0": ("core_one_indx", "Prusa CORE One INDX"),
    "8.1.0": ("core_one_l", "Prusa CORE One L"),
    "8.10.0": ("core_one_l_indx", "Prusa CORE One L INDX")}

# printer.state (src/state/printer_state.cpp:634, to_str)
STATES = ("IDLE", "BUSY", "PRINTING", "PAUSED", "FINISHED", "STOPPED",
          "ERROR", "ATTENTION", "READY", "UNKNOWN")
NAME_MAX = 255


class BadAnswer(Exception):
    """Not what PrusaLink answers. Holds nothing of what came."""


def nonce_of(headers: Any) -> str:
    """The nonce of a 401's WWW-Authenticate headers; "" when none of them
    is PrusaLink's."""
    for h in list(headers)[:8]:
        m = RX_CHALLENGE.fullmatch(str(h).strip())
        if m:
            return m.group(1)
    return ""


def digest(password: str, nonce: str, uri: str) -> str:
    """The Authorization header of a GET. The password isn't in it."""
    def md5(text: str) -> str:
        return hashlib.md5(text.encode("utf-8")).hexdigest()
    answer = md5(md5(f"{USER}:{REALM}:{password}") + f":{nonce}:"
                 + md5(f"GET:{uri}"))
    return (f'Digest username="{USER}", realm="{REALM}", nonce="{nonce}", '
            f'uri="{uri}", response="{answer}"')


def number(v: Any, low: float = 0., high: float = 1e9) -> Optional[float]:
    """A number in these bounds, or None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    # (compared before it is made a float: a whole number can be too large)
    return float(v) if low <= v <= high else None


def parse(body: bytes) -> Dict[str, Any]:
    try:
        d = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        raise BadAnswer from None
    if not isinstance(d, dict):
        raise BadAnswer
    return d


def part(d: Any, name: str) -> Dict[str, Any]:
    v = d.get(name) if isinstance(d, dict) else None
    return v if isinstance(v, dict) else {}


class Status:
    """/api/v1/status (lib/WUI/nhttp/status_renderer.cpp:18-80)."""

    def __init__(self, d: Dict[str, Any]) -> None:
        p = part(d, "printer")
        state = p.get("state")
        if not isinstance(state, str) or not state:
            raise BadAnswer
        self.state = state if state in STATES else "UNKNOWN"
        # "job" is only there while the printer has one (printer_state.cpp:
        # 620, has_job): not in FINISHED, STOPPED and BUSY
        job = part(d, "job")
        n = number(job.get("id"))
        self.job: Optional[int] = None if n is None else int(n)
        # percent, from the file's M73
        self.progress = number(job.get("progress"), 0., 100.)
        # seconds; left out while not known
        self.left = number(job.get("time_remaining"), 0., 1e8)
        self.printed = number(job.get("time_printing"), 0., 1e8)
        # to the next pause or filament change that the file has (M73 C);
        # from firmware 6.1.3 on
        self.change_in = number(job.get("filament_change_in"), 0., 1e8)
        self.values = {k: number(p.get(k), -1000., 100000.) for k in (
            "temp_bed", "target_bed", "temp_nozzle", "target_nozzle",
            "axis_z", "flow", "speed", "fan_hotend", "fan_print")}


def job_name(name: Any) -> str:
    """A file's name for a notification: one line, no path, "" for none."""
    if not isinstance(name, str):
        return ""
    out = "".join("_" if c in "/\\" or unicodedata.category(c) in (
        "Cc", "Cs") else c for c in name[:1000]).strip()
    out = out.encode()[:NAME_MAX - 10].decode("utf-8", "ignore").strip()
    return "" if out in ("", ".", "..") else out


def file_of(d: Dict[str, Any]) -> Tuple[str, str]:
    """(name, the picture's path on the printer or ""), from /api/v1/job
    (basic_gets.cpp:392-458, get_job_v1)."""
    f = part(d, "file")
    name = job_name(f.get("display_name")) or job_name(f.get("name"))
    pic = part(f, "refs").get("thumbnail")
    # (the printer's to say, so only ever a picture of its own storage)
    if not isinstance(pic, str) or len(pic) > 500 or ".." in pic or \
            not re.fullmatch(r"/thumb/l/[ -~]+", pic):
        return name, ""
    return name, urllib.parse.quote(pic, safe="/~")


def version_of(d: Dict[str, Any]) -> Tuple[str, str, str]:
    """(firmware, model's key, model's name) from /api/version
    (basic_gets.cpp:204-229, get_version). Before 6.5 it has neither."""
    fw = d.get("firmware")
    m = re.match(r"\d{1,2}\.\d{1,2}(?:\.\d{1,2})?(?:-[A-Za-z0-9]{1,12})?",
                 fw) if isinstance(fw, str) else None
    printer = d.get("printer")
    key, name = MODELS.get(printer, ("", "")) \
        if isinstance(printer, str) else ("", "")
    return m.group(0) if m else "", key, name


def info_of(d: Dict[str, Any]) -> Tuple[str, Optional[bool],
                                        Optional[float]]:
    """(serial number, whether an MMU is on, nozzle diameter) from
    /api/v1/info (basic_gets.cpp:232-256, get_info)."""
    s = d.get("serial")
    serial = s.strip().upper() if isinstance(s, str) else ""
    mmu = d.get("mmu")
    return (serial if re.fullmatch(r"[0-9A-Z-]{6,40}", serial) else "",
            mmu if isinstance(mmu, bool) else None,
            number(d.get("nozzle_diameter"), .05, 5.))
