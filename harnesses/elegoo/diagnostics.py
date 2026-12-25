# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics for an Elegoo printer (Pushraker > About > Download
diagnostics): what a developer needs to fix a problem or to support this
model better, in one .zip. Nothing on the printer is changed.

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness,
  notifications it can't send here), from the component.
- printer.json: what the printer says it is (model, firmware, what it can
  do), and what it answers on the network without a login.
- state.json: the printer's whole status, what pushraker read in it, the
  last prints seen, and every kind of request pushraker sends.
- recent.jsonl: the last messages that said something new: a print's start,
  a pause, an error, an end, and what the printer answered about them.
- recording.jsonl: every message during one minute.
- last-print.json: the printer's own record of the last print seen.
- camera.txt: whether the camera answers, and the size of a picture (not
  the picture).
- ports.txt: which of the printer's other ports answer.

Never in it: the access code, pictures. The serial number or board id is
taken out. Removed: tokens and logins in addresses, IP and MAC addresses,
e-mail addresses, phone numbers, card and bank account numbers, Wi-Fi and
host names, user names in folder paths.

It may still contain identifying information. Use caution when sharing."""

from __future__ import annotations

import asyncio
import datetime
import io
import json
import re
import socket
import time
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from pushraker.scrub import literals_from, scrub_data, scrub_text

from . import cc2

RECORD = 60.
RECORD_MAX = 5 * 1024 * 1024
# (not the camera's: it has very few places, and holds one for a while after
# whoever had it is gone. camera.txt says whether it answers)
PORTS = ((80, "web page, files"), (3030, "Centauri Carbon: status"),
         (1883, "Centauri Carbon 2: status"),
         (7125, "Moonraker (another firmware)"))
# Names whose value says who somebody or which printer it is, or lets
# somebody in
PERSONAL = frozenset((
    "mainboardid", "mainboardip", "mainboardmac", "sn", "mac", "ip",
    "client_id", "request_id", "requestid", "name", "host_name", "hostname",
    "token", "access_code", "pin_code", "ssid", "id_card"))
# (but the plain "name" of a filament, a file's setting...)
_NAME_STAYS = ("color_map", "tray_list", "filament")


def tidy(x: Any, serial: str, inside: str = "") -> Any:
    """What is known to be private by its name or by the printer's own id
    taken out, before the general scrubbing, which finds the rest."""
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            low = str(k).lower()
            gone = low in PERSONAL and isinstance(v, (str, int)) and v and \
                not (low == "name" and any(s in inside for s in _NAME_STAYS))
            out[tidy(str(k), serial)] = "<removed>" if gone else \
                tidy(v, serial, low)
        return out
    if isinstance(x, (list, tuple)):
        return [tidy(v, serial, inside) for v in x]
    if isinstance(x, str):
        if serial:
            x = re.sub(re.escape(serial), "<serial>", x, flags=re.I)
        # (a client's own name in a topic)
        return re.sub(r"\b1_PC_\d+\b|\b0cli[0-9a-f]{6}\b", "<client>", x)
    return x


def _ports(host: str) -> str:
    out = []
    for port, what in PORTS:
        try:
            with socket.create_connection((host, port), timeout=3):
                out.append(f"{port} {what}: open")
        except OSError as e:
            out.append(f"{port} {what}: {type(e).__name__}")
    return "\n".join(out) + "\n"


def _found(host: str) -> Dict[str, Any]:
    """Both ways these printers announce themselves, asked for once."""
    out: Dict[str, Any] = {"udp 52700": cc2.ask_who(host) or "no answer"}
    try:
        with socket.socket(socket.AF_INET6 if ":" in host else
                           socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(2.)
            s.connect((host, 3000))
            s.send(b"M99999")
            out["udp 3000"] = json.loads(s.recv(8192))
    except (OSError, ValueError) as e:
        out["udp 3000"] = f"no answer ({type(e).__name__})"
    return out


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
            recording.append({"t": round(time.time(), 2), "msg": what})
        if before is not None:
            before(kind, what)
    client.tap = tap
    try:
        end = time.monotonic() + RECORD
        while time.monotonic() < end:
            await asyncio.sleep(1.)
            say(2 + 70 * (1 - (end - time.monotonic()) / RECORD))
    finally:
        client.tap = before
    if not client.connected.is_set():
        notes.append("Pushraker wasn't connected for (part of) the "
                     f"recording: {client.last_error}")
    last = client.jobs[-1] if client.jobs else None
    record: Any = None
    if last is not None and last.task and client.connected.is_set():
        try:
            record = await (client._record(last.task)
                            if client.WAY == "sdcp" else
                            client._ask(cc2.PRINT_LIST))
            if client.WAY == "cc2" and record:
                rows = record.get("history_task_list") or []
                record = [x for x in rows if isinstance(x, dict)][-5:]
        except Exception as e:
            notes.append(f"The print's record: {type(e).__name__}")
    say(80)
    try:
        jpg = await run_in_thread(client.snapshot)
        cam = f"a picture of {len(jpg)} bytes\n"
    except Exception as e:
        cam = f"no picture: {e}\n"
    say(85)
    try:
        ports = await run_in_thread(_ports, client.host)
        found = await run_in_thread(_found, client.host)
    except Exception as e:
        ports, found = f"(not checked: {type(e).__name__})\n", {}
    say(90)
    data: Dict[str, Any] = {
        "pushraker.json": extra,
        "printer.json": {"way": client.WAY, "model": client.model_name,
                         "key": client.key, "firmware": client.firmware,
                         "says": client.attributes, "announces": found},
        "state.json": {
            "connected": client.connected.is_set(),
            "last_error": client.last_error, "status": client.raw,
            "read_as": client._status(),
            "canvas": getattr(client, "canvas", None),
            "jobs": [j.kept() for j in client.jobs],
            "requests": dict(client.READS, **client.CHANGES)},
        "recent.jsonl": list(client.recent),
        "recording.jsonl": recording, "last-print.json": record}
    # (a serial number, whichever way it was written)
    serial = client.serial
    private = [x for x in (client.code, serial, client.host)
               if x and len(x) >= 4]
    known = literals_from(data["state.json"]) + list(literals) + private
    texts = {"camera.txt": cam, "ports.txt": ports,
             "README.txt": __doc__.split("\n\n", 1)[1].strip() + "\n\n" + (
                 "Notes:\n" + "\n".join(notes) + "\n" if notes else "")
             + f"\npushraker {version}, {asked:%Y-%m-%d %H:%M}\n"}

    def build() -> bytes:
        buf = io.BytesIO()
        total, done = len(data) + len(texts), 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in texts.items():
                z.writestr(n, scrub_text(tidy(t, serial), known))
                done += 1
                say(99 * done / total, "anonymizing")
            for n, v in data.items():
                if n.endswith(".jsonl"):
                    with z.open(n, "w") as out:
                        for x in v:
                            out.write((json.dumps(scrub_data(
                                tidy(x, serial), known), default=str)
                                + "\n").encode("utf-8"))
                else:
                    z.writestr(n, json.dumps(scrub_data(
                        tidy(v, serial), known), indent=1, default=str))
                done += 1
                say(99 * done / total, "anonymizing")
        return buf.getvalue()
    say(0, "anonymizing")
    zipped = await run_in_thread(build)
    say(100, "anonymizing")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", printer).strip("-") or "printer"
    return (f"pushraker-diagnostics-{safe}-{asked:%Y%m%d-%H%M}.zip", zipped)
