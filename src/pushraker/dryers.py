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

The adapters come from plugins (find): the Flashforge VDS through ff-vds
(plugins/ff_vds), the Qidi Box's dryer through Happy Hare
(plugins/happy_hare). A printer whose own MMU dries (a Bambu Lab AMS 2
Pro or AMS HT) has its adapters in its harness (Printer.own_dryers).
"""

import time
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
# An AMS sends a single wrong reading now and then (ha-bambulab #2134): an
# MMU's humidity is sent when it is still high after this long
HUMID_HOLD = 60.
# A level (no percentage) has no points to fall below the limit: it can be
# sent again after it stayed well below this long, so that one going back
# and forth between two levels isn't sent each time
LEVEL_DRY = 3600.


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def find(objects: Sequence[str],
         status: Optional[Dict[str, Any]] = None) -> List[Any]:
    """The dryers this printer has: each plugin that knows a dryer
    (dryer_adapters(objects) -> adapters; plugins/ff_vds, the Qidi Box's in
    plugins/happy_hare) gives one adapter per dryer. status: what the
    printer said of its own set-up (mmu_machine), once it's known, for a
    plugin whose dryer_adapters takes it (DRYERS_BY_STATUS).

    An adapter: name (said in notifications), object (its main Klipper
    object), objects ({object: fields} to subscribe to; default {object:
    fields}), view(status) (what chambers/connected/error read; default
    the main object's status), chambers(st) -> {chamber name ("" for a
    dryer with one): {drying, paused, minutes, temperature, humidity,
    faults: [(fault, code)], finished (True: the dryer says it ended by
    itself)}}, connected(st) (True / False / None), error(st); and rows,
    the notifications it can give, when not all of DRYER_ROWS."""
    from . import extensions
    out: List[Any] = []
    for ext_id in extensions.REGISTRY.plugin_ids():
        mod = extensions.active(ext_id, objects)
        if mod is not None and hasattr(mod, "dryer_adapters"):
            try:
                out += list(
                    mod.dryer_adapters(objects, status) if status and
                    getattr(mod, "DRYERS_BY_STATUS", False)
                    else mod.dryer_adapters(objects))
            except Exception:
                continue
    return out


def own(printer: Any) -> List[Any]:
    """The printer's own dryers (Printer.own_dryers), as find()'s."""
    try:
        return list(printer.own_dryers())
    except Exception:
        return []


def rows(adapters: Sequence[Any]) -> List[str]:
    """The Dryer notifications these can give."""
    return [r for r in DRYER_ROWS
            if any(r in getattr(a, "rows", DRYER_ROWS) for a in adapters)]


def subscriptions(adapter: Any) -> Dict[str, Any]:
    return dict(getattr(adapter, "objects", None)
                or {adapter.object: list(adapter.fields)})


def reading(adapter: Any, status: Dict[str, Any]) -> Dict[str, Any]:
    """What an adapter reads, from every object's status."""
    if hasattr(adapter, "view"):
        return adapter.view(status)
    return status.get(adapter.object) or {}


def over(humidity: float, limit: float) -> Optional[bool]:
    """At or over the limit; False: well below it; None: between."""
    return True if humidity >= limit else \
        False if humidity <= limit - HUMID_HYSTERESIS else None


def _rose(sent: Dict[str, bool], name: str, damp: Optional[bool],
          drying: bool) -> bool:
    """Whether to send it now: once, and again only after it was well
    below."""
    if damp and not sent.get(name) and not drying:
        sent[name] = True
        return True
    if damp is False:
        sent[name] = False
    return False


class HumidityWatch:
    """The humidity in an MMU's units (Printer.mmu_humidity) between status
    updates, as DryerWatch has it for a dryer."""

    def __init__(self) -> None:
        self.sent: Dict[str, bool] = {}
        self.dry_since: Dict[str, float] = {}   # by its level

    @staticmethod
    def damp(unit: Dict[str, Any], limit: float) -> Optional[bool]:
        hum = unit.get("humidity")
        return unit.get("damp") if hum is None else over(hum, limit)

    def update(self, units: Sequence[Dict[str, Any]], limit: float
               ) -> List[Dict[str, Any]]:
        """The units that are damp now and weren't."""
        out = []
        for u in units:
            damp = self.damp(u, limit)
            if u["id"] not in self.sent:
                # (its first reading: what is there already isn't news)
                self.sent[u["id"]] = bool(damp)
                continue
            if u.get("humidity") is None:
                if damp is False:
                    self.dry_since.setdefault(u["id"], time.monotonic())
                    damp = None
                elif damp:
                    since = self.dry_since.pop(u["id"], None)
                    if since is not None and \
                            time.monotonic() - since >= LEVEL_DRY:
                        self.sent[u["id"]] = False
            if _rose(self.sent, u["id"], damp, u["drying"]):
                out.append(u)
        return out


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
                    and (now.get("finished") or (
                        was["minutes"] is not None
                        and was["minutes"] <= DONE_MINUTES)):
                events.append(("done", name, now))
            for fault, code in now["faults"]:
                if fault not in seen:
                    events.append(("fault", name,
                                   dict(now, fault=fault, fault_code=code)))
            # A fault that cleared can be sent again if it comes back
            seen.intersection_update(current)
            seen |= current
            hum = now["humidity"]
            if humid_limit is not None and hum is not None and _rose(
                    self.humid_sent, name, over(hum, humid_limit),
                    now["drying"]):
                events.append(("humid", name, now))
        return events

    def still_offline(self, gen: int) -> bool:
        """The connection went at offline_gen `gen` and hasn't come back."""
        return self.offline_gen == gen and self.online is False
