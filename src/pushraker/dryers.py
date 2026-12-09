# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Filament dryers that report to Klipper: what the Dryer notifications
watch.

One adapter per kind of dryer reads its Klipper object into chambers
(drying, paused, minutes left, temperature, humidity, faults) and a
connection state. DryerWatch turns the changes into events for the
component: drying done, a new fault, humidity over the limit, connection
lost and back. Nothing here talks to Moonraker or Klipper, so the logic is
tested on its own (tests/test_pushraker.py, test_dryer).

Supported: the Flashforge VDS through ff-vds
(https://github.com/DIEHARDave/ff-vds), Klipper object ff_vds.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple

# The notifications (settings rows); the page shows them only on a printer
# with a dryer (printers.Printer.rows_unavailable)
DRYER_ROWS = ("dryer_done", "dryer_fault", "dryer_lost", "dryer_humid")
# A timed dry that stopped with this many minutes or fewer left ended by
# itself. More left: someone stopped it (the dryer's screen, VDS_STOP), and
# that isn't sent. Status arrives every few seconds and the minutes count
# down to 0, so the last reading before the end is 0 or 1.
DONE_MINUTES = 2
# Connection lost: sent only after this long without it coming back (a
# Klipper restart or a slow reply isn't worth a notification)
LOST_WAIT = 30.
# Humidity over the limit: sent once, again only after it fell this many
# points below the limit
HUMID_HYSTERESIS = 5


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class FFVDS:
    """The Flashforge VDS through ff-vds: Klipper object ff_vds with
    connected, comm_fault, bootloader, error and chamber_a / chamber_b
    (state, drying, paused, remaining_minutes, temperature, humidity,
    faults, fault_codes)."""
    object = "ff_vds"
    name = "VDS"
    fields = ["connected", "comm_fault", "bootloader", "error",
              "chamber_a", "chamber_b"]
    # ff-vds' fault names (VDS status v7..v10), as said in a notification
    FAULTS = {"humidity_sensor": "humidity sensor fault",
              "thermistor": "thermistor fault",
              "over_temperature": "over temperature",
              "fan": "fan fault"}

    def chambers(self, st: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for key, name in (("chamber_a", "A"), ("chamber_b", "B")):
            ch = st.get(key)
            if not isinstance(ch, dict):
                continue
            names = [str(f) for f in ch.get("faults") or []]
            codes = [str(c) for c in ch.get("fault_codes") or []]
            minutes = _num(ch.get("remaining_minutes"))
            out[name] = {
                "drying": bool(ch.get("drying")),
                "paused": bool(ch.get("paused")),
                "minutes": int(minutes) if minutes is not None else None,
                "temperature": _num(ch.get("temperature")),
                "humidity": _num(ch.get("humidity")),
                "faults": [(self.FAULTS.get(f, f.replace("_", " ")),
                            codes[i] if i < len(codes) else "")
                           for i, f in enumerate(names)],
            }
        return out

    def connected(self, st: Dict[str, Any]) -> Optional[bool]:
        """True: answering; False: not; None: not known yet."""
        if st.get("connected") is None:
            return None
        return bool(st.get("connected")) and not st.get("comm_fault") \
            and not st.get("bootloader")

    def error(self, st: Dict[str, Any]) -> str:
        if st.get("comm_fault"):
            return "it reports a communication fault"
        if st.get("bootloader"):
            return "it is in its bootloader"
        return str(st.get("error") or "")


ADAPTERS = (FFVDS(),)


def find(objects: Sequence[str]) -> List[Any]:
    """The dryers Klipper has (its object list)."""
    return [a for a in ADAPTERS if a.object in objects]


class DryerWatch:
    """One dryer's state between status updates. update() gives the events
    to send: ("done" | "fault" | "humid", chamber name, details) and
    ("back", "", details). Losing the connection is not an event here:
    went_offline() says when it happened, and the component sends "lost"
    after LOST_WAIT if it hasn't come back (still_offline())."""

    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter
        self.chambers: Dict[str, Dict[str, Any]] = {}
        self.faults: Dict[str, set] = {}
        self.humid_sent: Dict[str, bool] = {}
        self.online: Optional[bool] = None
        self.offline_gen = 0        # each time the connection goes
        self.lost_sent = False

    def update(self, st: Dict[str, Any], humid_limit: Optional[float]
               ) -> List[Tuple[str, str, Dict[str, Any]]]:
        events: List[Tuple[str, str, Dict[str, Any]]] = []
        now_online = self.adapter.connected(st)
        if now_online is not None:
            if self.online and not now_online:
                self.offline_gen += 1
            elif now_online and self.online is False and self.lost_sent:
                self.lost_sent = False
                events.append(("back", "", {}))
            self.online = now_online
        for name, now in self.adapter.chambers(st).items():
            was = self.chambers.get(name)
            self.chambers[name] = now
            seen = self.faults.setdefault(name, set())
            current = {f for f, _c in now["faults"]}
            if was is None:
                # First reading (pushraker or Klipper just started): what is
                # there already isn't news
                seen |= current
                hum = now["humidity"]
                self.humid_sent[name] = humid_limit is not None and \
                    hum is not None and hum >= humid_limit
                continue
            if was["drying"] and not now["drying"] and not now["paused"] \
                    and was["minutes"] is not None \
                    and was["minutes"] <= DONE_MINUTES:
                events.append(("done", name, now))
            for fault, code in now["faults"]:
                if fault not in seen:
                    events.append(("fault", name,
                                   dict(now, fault=fault, fault_code=code)))
            # A fault that cleared can be sent again if it comes back
            seen.intersection_update(current)
            seen |= current
            hum = now["humidity"]
            if humid_limit is not None and hum is not None:
                if hum >= humid_limit and not self.humid_sent.get(name) \
                        and not now["drying"]:
                    self.humid_sent[name] = True
                    events.append(("humid", name, now))
                elif hum <= humid_limit - HUMID_HYSTERESIS:
                    self.humid_sent[name] = False
        return events

    def still_offline(self, gen: int) -> bool:
        """The connection went at offline_gen `gen` and hasn't come back."""
        return self.offline_gen == gen and self.online is False
