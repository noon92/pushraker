# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics for a Bambu Lab printer (Pushraker › About › Download
diagnostics): what a developer needs to fix a problem or support another
Bambu model, in one .zip, read over the printer's local API. Nothing on
the printer is changed.

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness, MMUs,
  notifications it can't send here), from the component.
- state.json: everything the printer has reported (its full status), its
  firmware versions, the jobs seen since pushraker connected.
- mqtt.jsonl: every message the printer sends during RECORD seconds, with
  when it came (one full status is asked for at the start).
- sdcard.txt: the SD card's file list (names and sizes, nothing read).
- ports.txt: which of the printer's ports answer (MQTT 8883, SD card 990,
  camera 6000 or RTSP 322).
- announce.txt: the printer's network announcement (its model code).
- job/: the current or last job's metadata, the object names from its
  3MF, and its G-code (whole, or its start, filament changes and end
  when it is very large).

The access code is never in it. The serial number keeps only its first
three characters (the model). Removed: passwords, keys, tokens, IP and
MAC addresses, e-mail addresses, phone numbers, card and bank account
numbers, Wi-Fi and host names, user names in folder paths.

It may still contain identifying information. Use caution when sharing
it."""

from __future__ import annotations

import asyncio
import collections
import datetime
import io
import json
import re
import time
import zipfile
from typing import (Any, Callable, Deque, Dict, List, Optional, Sequence, Set,
                    Tuple)

from pushraker import scrub as scrubbing
from pushraker.scrub import literals_from, scrub_text

from . import protocol as bp

RECORD = 60.            # seconds of live messages
GCODE_MAX = 20 * 1024 * 1024    # a job's G-code, whole, up to this
EDGE_LINES = 1500       # of a bigger one: this many at its start and end
PORTS = ((8883, "MQTT"), (990, "SD card (FTPS)"), (6000, "camera (A1/P1)"),
         (322, "camera (RTSP, X1/P2/H2)"))
# Lines a port is checked against when the G-code is too big to send
CHANGE_LINE = re.compile(
    r"^\s*(T\d+\b|M620\b|M621\b|M400 U1\b|M1002\b|M600\b|M601\b|"
    r";\s*(CP TOOLCHANGE|TOOLCHANGE|FILAMENT_CHANGE|filament|"
    r"MACHINE_START|MACHINE_END|CHANGE_LAYER|LAYER_CHANGE))", re.I)



def _scrub(text: str, serial: str, literals: List[str] = (),
           moved: Optional[Callable[[int], None]] = None) -> str:
    """Everything private out (pushraker.scrub); the serial keeps its
    first three characters, the model."""
    if serial:
        text = text.replace(serial, serial[:3] + "<serial>")
    return scrub_text(text, literals, moved)


def as_json(value: Any, serial: str, literals: Sequence[str] = (),
            indent: Optional[int] = 1) -> str:
    """JSON with everything private out of its values, before it's
    written. (With an older Pushraker, which can't: out of its text.)"""
    data = getattr(scrubbing, "scrub_data", None)
    value = _no_ips(value)
    if data is None:
        return _scrub(json.dumps(value, indent=indent, default=str),
                      serial, literals)
    return json.dumps(data(_no_serial(value, serial), literals),
                      indent=indent, default=str)


def _no_serial(x: Any, serial: str) -> Any:
    if not serial or x is None or isinstance(x, (bool, int, float)):
        return x
    if isinstance(x, dict):
        return {_no_serial(str(k), serial): _no_serial(v, serial)
                for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_serial(v, serial) for v in x]
    return str(x).replace(serial, serial[:3] + "<serial>")


def _no_ips(x: Any) -> Any:
    """Bambu also gives addresses as plain numbers, under "ip" keys."""
    if isinstance(x, dict):
        return {k: "<ip>" if str(k).lower() in ("ip", "mask", "gateway")
                else _no_ips(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_no_ips(v) for v in x]
    return x


def _ports(host: str) -> str:
    """Which ports answer: tells which camera the printer has."""
    import socket
    out = []
    for port, what in PORTS:
        try:
            with socket.create_connection((host, port), timeout=4):
                out.append(f"{port} {what}: open")
        except OSError as e:
            out.append(f"{port} {what}: {e.__class__.__name__}")
    return "\n".join(out) + "\n"


def _gcode(path: str, part: str) -> Tuple[str, bool]:
    """(text, whole?): the job's G-code (`part` of the 3MF at `path`), or
    its start, filament changes and end when it is very large, read line
    by line."""
    with zipfile.ZipFile(path) as z, bp._open(z, part) as raw:
        if z.getinfo(part).file_size <= GCODE_MAX:
            return raw.read().decode("utf-8", "replace"), True
        out: List[str] = []
        size, last = 0, -1

        def keep(i: int, line: str) -> None:
            nonlocal size, last
            if i != last + 1:
                out.append(f"; ----- line {i + 1} -----")
            out.append(line)
            size += len(line)
            last = i
        end: Deque[Tuple[int, str]] = collections.deque()
        i = -1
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
                if CHANGE_LINE.match(line) and size < GCODE_MAX:
                    keep(n, line)
        for n, line in end:
            keep(n, line)
    return "\n".join(out) + "\n", False


def _sdcard(host: str, code: str) -> str:
    f = bp.ftps(host, code)
    out: List[str] = []

    def line(text: str) -> None:
        if len(out) < 20000:
            out.append(text[:500])
    try:
        for d in ("/", "/cache", "/model", "/timelapse"):
            out.append(f"== {d}")
            try:
                f.retrlines("LIST " + d, line)
            except Exception as e:
                out.append(f"({e})")
    finally:
        try:
            f.quit()
        except Exception:
            pass
        f.close()
    return "\n".join(out)


async def collect(client: Any, extra: Dict[str, Any], version: str,
                  printer: str, run_in_thread: Callable[..., Any],
                  progress: Optional[Callable[[int], None]] = None,
                  now: Optional[datetime.datetime] = None,
                  literals: Any = (),
                  ) -> Tuple[str, bytes]:
    """(file name, the .zip), like the Moonraker connector's collect().
    `client`: the BambuClient. `now`: when it was asked for, in the
    settings' time zone (its name); `literals`: more to remove wherever
    it is (the settings' own names)."""
    asked = now or datetime.datetime.now()
    notes: List[str] = []
    def say(pct: int, stage: str = "gathering") -> None:
        if progress:
            progress(int(pct), stage)
    say(2)
    # Live messages for RECORD seconds, from a full status on
    msgs: List[Dict[str, Any]] = []
    original = client._report

    def tap(body: Dict[str, Any]) -> None:
        msgs.append({"t": round(time.time(), 3), "msg": body})
        original(body)
    client._report = tap
    # The printer's network announcement (its model code), heard while
    # recording; standalone only
    heard: Dict[str, Dict[str, str]] = {}
    listeners: List[Any] = []
    try:
        from pushraker.standalone import scan
        listeners = await scan.listen_bambu(heard)
    except Exception as e:
        notes.append(f"Couldn't listen for the printer's announcement: {e}")
    try:
        client._pushall()
        # Every module and its version: the model, AMS kind, toolheads
        client._request({"info": {"sequence_id": "2",
                                  "command": "get_version"}})
        end = time.monotonic() + RECORD
        while time.monotonic() < end:
            await asyncio.sleep(1.)
            say(2 + int(70 * (1 - (end - time.monotonic()) / RECORD)))
    finally:
        client._report = original
        for t in listeners:
            try:
                t.close()
            except Exception:
                pass
    if not client.connected.is_set():
        notes.append("The printer wasn't connected for (part of) the "
                     "recording.")
    try:
        sd = await run_in_thread(_sdcard, client.host, client.code)
    except Exception as e:
        sd = f"(the SD card couldn't be listed: {e})"
    try:
        ports = await run_in_thread(_ports, client.host)
    except Exception as e:
        ports = f"(not checked: {e})\n"
    head = heard.get(client.host) or {}
    announce = "\n".join(f"{k}: {v}" for k, v in sorted(head.items())) + \
        "\n" if head else "(no announcement heard in the recording)\n"
    say(85)
    now = time.time()
    state = {"model": client.model_name, "family": client.family,
             "firmware": client.version, "status": client.raw,
             "jobs": [j.record(now) for j in client.jobs],
             "connected": client.connected.is_set(),
             "last_error": client.last_error}
    serial = client.serial
    literals = literals_from(state) + list(literals) + [
        x for x in (getattr(client, "code", ""),
                    getattr(client, "access_code", "")) if x and len(x) >= 4]
    named = getattr(scrubbing, "scrub_name", None)
    used: Set[str] = set()
    # Text (scrubbed as it's written), and what is written as JSON (its
    # values scrubbed first)
    texts: Dict[str, str] = {}
    data: Dict[str, Any] = {"pushraker.json": extra, "state.json": state,
                            "mqtt.jsonl": msgs}
    for name, f in (client.files or {}).items():
        safe = str(name)
        if serial:
            safe = safe.replace(serial, serial[:3] + "(serial)")
        # (its name too: a print called after the customer's e-mail)
        safe = "job/" + (named(safe, literals, used) if named else safe)
        data[f"{safe}.json"] = {
            "name": name, "path": f.get("path"), "size": f.get("size"),
            "plate": f.get("plate"), "metadata": f.get("meta"),
            "objects": f.get("objects"), "filaments": f.get("filaments")}
        if f.get("gcode"):
            try:
                text, whole = await run_in_thread(_gcode, f["file"],
                                                  f["gcode"])
                texts[f"{safe}.gcode" if whole
                      else f"{safe}.gcode.excerpt"] = text
            except Exception as e:      # (another job started meanwhile)
                notes.append(f"The job's G-code couldn't be read: {e}")
    texts = {
        "README.txt": __doc__.split("\n", 2)[2].strip() + "\n\n"
        + (("Notes:\n" + "\n".join(notes) + "\n") if notes else "")
        + f"\npushraker {version}, {asked:%Y-%m-%d %H:%M}\n",
        "sdcard.txt": sd, "ports.txt": ports, "announce.txt": announce,
        **texts}
    say(100)

    def build() -> bytes:
        buf = io.BytesIO()
        done = [0]
        sizes = {n: len(json.dumps(v, default=str)) for n, v in data.items()}
        total = max(1, sum(sizes.values())
                    + sum(len(t) for t in texts.values()))

        def moved(n: int) -> None:
            say(min(99, int(100 * (done[0] + n) / total)), "anonymizing")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in texts.items():
                z.writestr(n, _scrub(t, serial, literals, moved))
                done[0] += len(t)
            for n, v in data.items():
                if n == "mqtt.jsonl":
                    with z.open(n, "w") as out:
                        for m in v:
                            out.write((as_json(m, serial, literals, None)
                                       + "\n").encode("utf-8"))
                else:
                    z.writestr(n, as_json(v, serial, literals))
                done[0] += sizes[n]
                moved(0)
        return buf.getvalue()
    say(0, "anonymizing")
    data = await run_in_thread(build)
    say(100, "anonymizing")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", printer).strip("-") or "printer"
    return (f"pushraker-diagnostics-{safe}-"
            f"{asked:%Y%m%d-%H%M}.zip", data)
