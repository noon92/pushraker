# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics for a printer that runs Marlin (Pushraker > About > Download
diagnostics): what a developer needs to fix a problem or to support this
model better, in one .zip. Nothing on the printer is changed.

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness,
  notifications it can't send here), from the component.
- firmware.json: what the printer says about itself (M115: its firmware,
  its machine's name, what it can do), its nozzles, bed and chamber.
- state.json: how it is reached, the state now, the prints seen since
  pushraker started; through OctoPrint: its version, the names of its
  plugins, what the API key may do.
- recent.jsonl: the last lines between the printer and OctoPrint (or
  pushraker), without a print's moves and temperature reports, and what
  OctoPrint said happened.
- recording.jsonl: everything that came during one minute.
- octoprint.json: those of OctoPrint's settings that decide how it talks to
  the printer, and its webcams.
- job/: the current or last print's G-code (whole, or its start, its pauses
  and its end when it is large) and what pushraker read in it.

Never in it: the API key, passwords, the settings of OctoPrint's plugins,
user names, the serial number in a USB port's name. Removed: tokens and
logins in addresses, IP and MAC addresses, e-mail addresses, phone numbers,
card and bank account numbers, Wi-Fi and host names, user names in folder
paths.

It may still contain identifying information. Use caution when sharing."""

from __future__ import annotations

import asyncio
import collections
import datetime
import io
import json
import re
import time
import urllib.parse
import zipfile
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from pushraker.scrub import (literals_from, scrub_data, scrub_name,
                             scrub_text)

RECORD = 60.                    # seconds of everything that comes
RECORD_MAX = 5 * 1024 * 1024
GCODE_MAX = 5 * 1024 * 1024     # a print's G-code, whole, up to this
EDGE_LINES = 1500               # of a larger one: at its start and its end
MIDDLE_MAX = 2 * 1024 * 1024
KEEP_LINE = re.compile(
    r"^\s*(M0\b|M1\b|M25\b|M73\b|M117\b|M226\b|M600\b|M601\b|T\d+\b|@pause|"
    r";\s*(LAYER|TYPE:.*(?:Custom|Pause)|PAUSE|TIME_ELAPSED|"
    r"COLOR_CHANGE|CP TOOLCHANGE|filament))", re.I)
# Of OctoPrint's settings, by section: only these names. Never a plugin's
# own, but for its serial connection's (2.0 has it as a plugin)
FEATURES = ("sdSupport", "g90InfluencesExtruder", "autoUppercaseBlacklist",
            "sizeThreshold", "temperatureGraph", "printStartConfirmation")
SERIAL = re.compile(
    r"(?i)(baud|timeout|resend|checksum|wait|ok|capab|autoreport|block|pause|"
    r"emergency|disconnect|error|heatup|swallow|unknown|temperature|sd|hello|"
    r"handshake|ack|exclusive|max|log|busy|position|command|autoconnect|"
    r"external|firmware|repetier|identical|notify|parity|low)")
WEBCAM = ("webcamEnabled", "timelapseEnabled", "flipH", "flipV", "rotate90",
          "streamRatio", "streamTimeout", "snapshotTimeout", "cacheBuster",
          "defaultWebcam", "snapshotWebcam")
# Names whose value says who somebody is, or lets them in
PERSONAL = frozenset((
    "user", "owner", "username", "userid", "remoteaddress", "apikey",
    "api_key", "session", "password", "token", "email", "hash", "salt",
    "secret", "author", "ip", "hostname"))


def bare_url(url: Any) -> Any:
    """An address without what is private in it: its login, the values of
    its query, its host unless that is only "this machine"."""
    if not isinstance(url, str) or not url:
        return url
    try:
        p = urllib.parse.urlsplit(url)
        host, port = p.hostname or "", p.port
    except ValueError:
        return "<address>"
    keys = "&".join(
        f"{k}={v}" if k == "action" and re.fullmatch(r"[a-z]{1,12}", v)
        else f"{k[:30]}=<removed>" for k, v in urllib.parse.parse_qsl(
            p.query, keep_blank_values=True))
    where = "" if not host else (host if host in (
        "localhost", "127.0.0.1", "::1") else "<host>") + (
            f":{port}" if port else "")
    # (a path can hold a camera's key as well: only its known words stay)
    path = "/".join(x if re.fullmatch(
        r"(?i)|webcam\d?|stream|snapshot|mjpg|mjpeg|video|cam\d?|camera\d?|"
        r"cgi-bin|api|live|[a-z]{1,12}\.(cgi|jpg|jpeg|mjpg|php)", x)
        else "<removed>" for x in p.path.split("/"))
    return urllib.parse.urlunsplit((p.scheme, where, path, keys, ""))


def port_name(port: Any) -> Any:
    """A serial port's name without the serial number of what is on it."""
    if not isinstance(port, str):
        return port
    return re.sub(r"(/by-id/).*", r"\1<id>", re.sub(
        r"(/dev/(?:cu|tty)\.[A-Za-z]{2,20}).*", r"\1<id>", port)) \
        if port.startswith("/dev/") or port in ("AUTO", "VIRTUAL") else \
        port if re.fullmatch(r"COM\d+", port) else "<port>"


# A port's name anywhere in a line ("Connecting to port /dev/serial/...")
RX_PORT = re.compile(r"/dev/(?:serial/[\w./:+-]+|(?:cu|tty)\.[\w.-]+)")
# (in a line or an error: an address)
RX_URL = re.compile(r"(?i)\b(?:https?|rtsps?|ws|wss)://[^\s\"'<>]+")


# Marlin's own version, "2.0.9.7", reads as an IP address: written 2.0.9-7
RX_VERSION = re.compile(
    r"(?i)(marlin\S{0,20}[ :v_-]{1,3})([12]\.\d\.\d{1,2})\.(\d{1,2})"
    r"(?![\d.:/])")


def tidy(x: Any) -> Any:
    """What is said by its name alone taken out, addresses and ports made
    bare: before the general scrubbing, which finds the rest."""
    if isinstance(x, dict):
        return {k: "<removed>" if str(k).lower() in PERSONAL and v
                else tidy(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [tidy(v) for v in x]
    if isinstance(x, str):
        x = RX_VERSION.sub(r"\1\2-\3", x)
        x = RX_PORT.sub(lambda m: port_name(m.group(0)), x)
        return RX_URL.sub(lambda m: bare_url(m.group(0)), x)
    return x


def settings_that_matter(s: Any) -> Dict[str, Any]:
    """OctoPrint's settings, by the lists above."""
    if not isinstance(s, dict):
        return {}

    def part(d: Any, wanted: Callable[[str], Any]) -> Dict[str, Any]:
        return {k: v for k, v in d.items() if wanted(str(k)) and (
            not isinstance(v, (dict, str)) or isinstance(v, str)
            and len(v) < 60)} if isinstance(d, dict) else {}
    plugins = s.get("plugins")
    plugins = plugins if isinstance(plugins, dict) else {}
    old, new = s.get("serial"), plugins.get("serial_connector")
    cam = s.get("webcam")
    cam = cam if isinstance(cam, dict) else {}
    webcams = cam.get("webcams")
    out: Dict[str, Any] = {
        "feature": part(s.get("feature"), FEATURES.__contains__),
        "serial": part(old, SERIAL.search),
        "serial_connector": part(new, SERIAL.search),
        "webcam": dict(part(cam, WEBCAM.__contains__),
                       streamUrl=bare_url(cam.get("streamUrl")),
                       snapshotUrl=bare_url(cam.get("snapshotUrl"))),
        "webcams": []}
    if isinstance(old, dict):
        out["serial"]["port"] = port_name(old.get("port"))
    for c in webcams[:8] if isinstance(webcams, list) else []:
        if isinstance(c, dict):
            compat = c.get("compat")
            compat = compat if isinstance(compat, dict) else {}
            out["webcams"].append({
                "provider": c.get("provider"),
                "canSnapshot": c.get("canSnapshot"),
                "stream": bare_url(compat.get("stream")),
                "snapshot": bare_url(compat.get("snapshot"))})
    return out


def _gcode(path: str, size: int) -> Tuple[str, bool]:
    """(text, whole?): the print's file, read line by line."""
    with open(path, "rb") as raw:
        if size <= GCODE_MAX:
            return raw.read(GCODE_MAX).decode("utf-8", "replace"), True
        out: List[str] = []
        end: Deque[Tuple[int, str]] = collections.deque()
        kept, last, i = 0, -1, -1

        def keep(n: int, line: str) -> None:
            nonlocal kept, last
            if n != last + 1:
                out.append(f"; ----- line {n + 1} -----")
            out.append(line)
            kept, last = kept + len(line), n
        while True:
            data = raw.readline(65536)
            if not data:
                break
            i += 1
            line = data.decode("utf-8", "replace").rstrip("\r\n")
            if i < EDGE_LINES:
                keep(i, line)
                continue
            end.append((i, line))
            if len(end) > EDGE_LINES:
                n, line = end.popleft()
                if kept < MIDDLE_MAX and KEEP_LINE.match(line):
                    keep(n, line)
        for n, line in end:
            keep(n, line)
    return "\n".join(out) + "\n", False


async def collect(client: Any, extra: Dict[str, Any], version: str,
                  printer: str, run_in_thread: Callable[..., Any],
                  progress: Optional[Callable[..., None]] = None,
                  now: Optional[datetime.datetime] = None,
                  literals: Any = (),
                  ) -> Tuple[str, bytes]:
    """(file name, the .zip), like the Moonraker connector's collect()."""
    asked = now or datetime.datetime.now()
    notes: List[str] = []

    def say(pct: float, stage: str = "gathering") -> None:
        if progress:
            progress(int(pct), stage)
    say(2)
    recording: List[Any] = []
    size = 0
    before = client.tap

    def tap(kind: str, what: Any) -> None:
        nonlocal size
        if size < RECORD_MAX:
            size += len(str(what))
            recording.append({"t": round(time.time(), 2), kind: what})
        if before is not None:
            before(kind, what)
    client.tap = tap
    try:
        end = time.monotonic() + RECORD
        while time.monotonic() < end:
            await asyncio.sleep(1.)
            say(2 + 80 * (1 - (end - time.monotonic()) / RECORD))
    finally:
        client.tap = before
    if not client.connected.is_set():
        notes.append("Pushraker wasn't connected for (part of) the "
                     f"recording: {client.last_error}")
    if not client.fw.m115:
        notes.append(
            "What the printer says about itself (M115) isn't known yet: "
            "in OctoPrint, press Disconnect, then Connect (not during a "
            "print), and download diagnostics again.")
    if client.permissions and \
            "MONITOR_TERMINAL" not in client.permissions:
        notes.append("The API key may not read OctoPrint's terminal: why a "
                     "print pauses can't be told.")
    say(84)
    firmware = {"m115": client.fw.m115, "capabilities": client.fw.caps,
                "has": client.has, "temperatures": client.fw.temps,
                "message": client.fw.message, "last_error": client.fw.error}
    state: Dict[str, Any] = {
        "connected": client.connected.is_set(),
        "printer_connected": client.operational,
        "last_error": client.last_error,
        "status": client._status(),
        "jobs": [j.kept() for j in client.jobs],
        "octoprint": client.server, "plugins": client.plugins,
        "permissions": client.permissions,
        "current": {k: v for k, v in client.cur.items()
                    if k not in ("logs", "messages")}}
    data: Dict[str, Any] = {
        "pushraker.json": extra, "firmware.json": firmware,
        "state.json": state, "recent.jsonl": list(client.recent),
        "recording.jsonl": recording,
        "octoprint.json": settings_that_matter(client.settings_seen)}
    private = [x for x in (client.api_key, client.user,
                           client.host) if x and len(x) >= 4]
    known = literals_from(state) + list(literals) + private
    texts: Dict[str, str] = {}
    used: Set[str] = set()
    for name, f in list(client.files.items()):
        # (its name too: a print called after the customer's e-mail)
        safe = "job/" + scrub_name(name, known, used)
        data[safe + ".json"] = {"name": name, "size": f["size"],
                                "metadata": f["meta"],
                                "layers": len(f["layers"])}
        try:
            text, whole = await run_in_thread(_gcode, f["file"], f["size"])
            texts[safe if whole else safe + ".excerpt"] = text
        except OSError as e:        # (another print began meanwhile)
            notes.append("The print's G-code couldn't be read: "
                         f"{type(e).__name__}")
    texts["README.txt"] = __doc__.strip() + "\n\n" + (
        "Notes:\n" + "\n".join(notes) + "\n" if notes else "") + \
        f"\npushraker {version}, {asked:%Y-%m-%d %H:%M}\n"

    def build() -> bytes:
        buf = io.BytesIO()
        total = max(1, len(data) + len(texts))
        done = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in texts.items():
                z.writestr(n, scrub_text(RX_PORT.sub(
                    lambda m: port_name(m.group(0)), t), known))
                done += 1
                say(99 * done / total, "anonymizing")
            for n, v in data.items():
                if n.endswith(".jsonl"):
                    with z.open(n, "w") as out:
                        for x in v:
                            out.write((json.dumps(scrub_data(
                                tidy(x), known), default=str)
                                + "\n").encode("utf-8"))
                else:
                    z.writestr(n, json.dumps(scrub_data(tidy(v), known),
                                             indent=1, default=str))
                done += 1
                say(99 * done / total, "anonymizing")
        return buf.getvalue()
    say(0, "anonymizing")
    zipped = await run_in_thread(build)
    say(100, "anonymizing")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", printer).strip("-") or "printer"
    return (f"pushraker-diagnostics-{safe}-{asked:%Y%m%d-%H%M}.zip", zipped)
