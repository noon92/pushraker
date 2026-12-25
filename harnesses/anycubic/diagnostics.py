# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics for an Anycubic printer (Pushraker › About › Download
diagnostics): what a developer needs to fix a problem or support a model
better, in one .zip, read over the printer's local network API. Nothing on
the printer is changed.

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness, MMUs,
  notifications it can't send here), from the component.
- state.json: the printer's model and firmware, everything it last said,
  the prints seen since pushraker started, and what went wrong with the
  connection.
- info.json: what the printer says of itself without a login.
- recent.jsonl: the last messages of the printer from before the download
  (each step of a print, faults, the ACE), with when they came.
- mqtt.jsonl: every message during RECORD seconds, and the printer's
  answers to each thing pushraker asks.
- ports.txt: which of the printer's ports answer.

Removed: the printer's login, tokens and upload address, its serial
number and device number, the name given to it, IP and MAC addresses,
passwords, keys, e-mail addresses, phone numbers, card and bank account
numbers, Wi-Fi and host names, user names in folder paths. Pictures are
left out.

It may still contain identifying information, the names of printed files
among it. Use caution when sharing it."""

from __future__ import annotations

import asyncio
import datetime
import io
import json
import re
import time
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from pushraker import scrub as scrubbing
from pushraker.scrub import literals_from, scrub_text

from . import protocol as ap

RECORD = 60.            # seconds of live messages
# (not its MQTT broker's or its camera's: each can take one program at a
# time. state.json says how the connection went)
PORTS = ((18910, "says what it is"), (7125, "Moonraker (Rinkhals)"), (80, "web page"))


def _ports(host: str) -> str:
    import socket
    out = []
    for port, what in PORTS:
        try:
            with socket.create_connection((host, port), timeout=4):
                out.append(f"{port} {what}: open")
        except OSError as e:
            out.append(f"{port} {what}: {e.__class__.__name__}")
    return "\n".join(out) + "\n"


def _lines(value: Any, literals: List[str], indent: Optional[int] = 1
           ) -> str:
    return json.dumps(scrubbing.scrub_data(value, literals), indent=indent,
                      default=str, ensure_ascii=False)


async def collect(client: Any, extra: Dict[str, Any], version: str,
                  printer: str, run_in_thread: Callable[..., Any],
                  progress: Optional[Callable[[int], None]] = None,
                  now: Optional[datetime.datetime] = None,
                  literals: Any = (),
                  ) -> Tuple[str, bytes]:
    """(file name, the .zip), like the Moonraker connector's collect()."""
    asked = now or datetime.datetime.now()
    notes: List[str] = []

    def say(pct: int, stage: str = "gathering") -> None:
        if progress:
            progress(int(pct), stage)  # type: ignore[call-arg]
    say(2)
    before = list(client.recent)
    msgs = type(client.recent)(5000)
    original = client._message

    def listen(topic: str, body: Any, size: int = 0) -> None:
        if isinstance(body, dict):
            clean, much = msgs.short(ap.secrets_out(body), size)
            # (the topic's end only: before it is the device's number)
            msgs.append({"t": round(time.time(), 3),
                         "report": "/".join(topic.split("/")[7:])[:100],
                         "msg": clean}, much)
        original(topic, body, size)
    client._message = listen
    try:
        for kind in ("info", "multiColorBox", "peripherie"):
            client._ask(kind)
        end = time.monotonic() + RECORD
        while time.monotonic() < end:
            await asyncio.sleep(1.)
            say(2 + int(80 * (1 - (end - time.monotonic()) / RECORD)))
    finally:
        client._message = original
    if not client.connected.is_set():
        notes.append("The printer wasn't connected for (part of) the "
                     f"recording: {client.last_error}")
    about = dict(client.about)
    if not about:
        try:
            about = await run_in_thread(ap.info, client.host)
        except Exception as e:
            notes.append("The printer didn't say what it is: "
                         f"{type(e).__name__}")
    try:
        ports = await run_in_thread(_ports, client.host)
    except Exception as e:
        ports = f"(not checked: {type(e).__name__})\n"
    say(90)
    at = time.time()
    state = {
        "model": client.model_name, "model_id": client.model_id,
        "family": client.family, "firmware": client.info.get("version"),
        "connected": client.connected.is_set(),
        "last_error": client.last_error, "trouble": client.trouble,
        # (each login of the last try: "certificate" the printer wants
        # another certificate, "login" it refused the login, "dropped" it
        # hung up without a word)
        "last_try": client.tries,
        "printer_certificate_used": client.cert_used,
        "info": client.info, "temperatures": client.temps,
        "fans": client.fans, "fitted": client.fitted,
        "units": client.units, "external_spool": client.spool,
        "camera_path": re.sub(r"/live/.*", "/live/<token>", re.sub(
            r"^\w+://[^/]*", "", client._camera)),
        "jobs": [dict(j.record(at), ended_by_code=j.code, last_phase=j.phase)
                 for j in client.jobs]}
    # What the printer is known by, wherever it says it
    mine = [str(x) for x in list(client.hidden) + [
        client.serial, client.device, about.get("cn"), about.get("usn"),
        about.get("deviceName"), client.info.get("printerName")]
        if x and len(str(x)) >= 4 and str(x) != client.model_name]
    mine += [m.replace("-", ":") for u in [str(about.get("usn") or "")]
             for m in re.findall(r"(?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}", u)]
    literals = literals_from(state) + mine + list(literals)
    data: Dict[str, Any] = {
        "pushraker.json": extra, "state.json": state,
        "info.json": ap.secrets_out(about)}
    lines = {"recent.jsonl": before, "mqtt.jsonl": list(msgs)}
    texts = {
        "README.txt": __doc__.split("\n", 2)[2].strip() + "\n\n"
        + (("Notes:\n" + "\n".join(notes) + "\n") if notes else "")
        + f"\npushraker {version}, {asked:%Y-%m-%d %H:%M}\n",
        "ports.txt": ports}
    say(100)

    def build() -> bytes:
        buf = io.BytesIO()
        total = max(1, len(texts) + len(data) + sum(map(len, lines.values())))
        done = 0
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, t in texts.items():
                z.writestr(n, scrub_text(t, literals))
            for n, v in data.items():
                z.writestr(n, _lines(v, literals))
            for n, rows in lines.items():
                with z.open(n, "w") as out:
                    for r in rows:
                        out.write((_lines(r, literals, None) + "\n")
                                  .encode("utf-8"))
                        done += 1
                        say(min(99, int(100 * done / total)), "anonymizing")
        return buf.getvalue()
    say(0, "anonymizing")
    made = await run_in_thread(build)
    say(100, "anonymizing")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", printer).strip("-") or "printer"
    return (f"pushraker-diagnostics-{safe}-{asked:%Y%m%d-%H%M}.zip", made)
