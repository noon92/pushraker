# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Diagnostics for a Prusa printer (Pushraker > About > Download diagnostics):
what a developer needs to fix a problem or to support this model better, in
one .zip. Nothing on the printer is changed.

In it:
- README.txt: what is in it and what was removed.
- pushraker.json: what pushraker made of the printer (harness,
  notifications it can't send here), from the component.
- state.json: the printer's model and firmware, its state now, the prints
  seen since pushraker started.
- recent.jsonl: the last changes of the printer's state.
- recording.jsonl: everything the printer answered during one minute.

Never in it: the password, the serial number, the printer's name on the
network. Removed: IP and MAC addresses, e-mail addresses, phone numbers, card
and bank account numbers, Wi-Fi and host names, tokens and logins in
addresses, user names in folder paths. The names of printed files stay.

It may still contain identifying information. Use caution when sharing."""

from __future__ import annotations

import asyncio
import datetime
import io
import json
import re
import time
import zipfile
from typing import Any, Callable, Dict, List, Optional, Tuple

from pushraker.scrub import literals_from, scrub_data, scrub_text

RECORD = 60.                    # seconds of everything that comes
RECORD_MAX = 2 * 1024 * 1024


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
    say(84)
    state = {
        "connected": client.connected.is_set(),
        "last_error": client.last_error, "firmware": client.firmware,
        "model": client.model_key, "mmu": client.mmu,
        "nozzle_diameter": client.nozzle, "restarts": client.restarts,
        "status": client._status(), "jobs": [j.kept() for j in client.jobs]}
    data: Dict[str, Any] = {
        "pushraker.json": extra, "state.json": state,
        "recent.jsonl": list(client.recent), "recording.jsonl": recording}
    known = literals_from(state) + list(literals) + [
        x for x in (client.password, client.serial, client.host)
        if x and len(x) >= 4]
    readme = __doc__.strip() + "\n\n" + (
        "Notes:\n" + "\n".join(notes) + "\n" if notes else "") + \
        f"\npushraker {version}, {asked:%Y-%m-%d %H:%M}\n"

    def build() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("README.txt", scrub_text(readme, known))
            for i, (n, v) in enumerate(data.items(), 1):
                z.writestr(n, "".join(
                    json.dumps(scrub_data(x, known), default=str) + "\n"
                    for x in v) if n.endswith(".jsonl") else json.dumps(
                        scrub_data(v, known), indent=1, default=str))
                say(99 * i / len(data), "anonymizing")
        return buf.getvalue()
    say(0, "anonymizing")
    zipped = await run_in_thread(build)
    say(100, "anonymizing")
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", printer).strip("-") or "printer"
    return (f"pushraker-diagnostics-{safe}-{asked:%Y%m%d-%H%M}.zip", zipped)
