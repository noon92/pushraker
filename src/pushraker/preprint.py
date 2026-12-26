# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pre-print calibrations on any Klipper printer, for printers whose
profile has no detection of its own (the U1 has: printers/snapmaker_u1.py).

What ran between the job's start and its first layer, and how long each
took, from what stock Klipper reports:
- Bed mesh: BED_MESH_CALIBRATE ends with the console line "Mesh Bed
  Leveling Complete" (klippy/extras/bed_mesh.py). It starts by clearing
  the mesh (bed_mesh.profile_name goes to ""): the last clear before the
  line is its start. (The Creality Hi: its START_PRINT clears and reloads
  the mesh a few times before calibrating; the last clear is 16 s before
  the calibration's own start, 3 min 36 s against 3 min 20 s.)
  A clear only shows when there was a mesh, and a start macro often clears
  it minutes before (it heats the bed in between). So a mesh begins no
  earlier than these say: "Adapted mesh bounds: ..." (or the line before it,
  "Original mesh bounds: ..."), which an adaptive mesh begins with, and the
  first of its "probe at x,y is z=..." lines. Beacon and Cartographer probes
  measure in one sweep, without those lines, and end with "Mesh calibration
  complete". With none of them the time isn't known, and isn't said.
- (The same goes for what follows: where nothing says when it began, it has
  no time. It is never counted from the print's start, with the heating.)
- Z tilt / gantry level (Z_TILT_ADJUST, QUAD_GANTRY_LEVEL): `applied` goes
  False at the start and True when within tolerance (z_tilt.py,
  quad_gantry_level.py); without those updates, the console's "Making
  the following Z adjustments" and "Retries: n/m Probed points range: r
  tolerance: t" lines (done when r <= t).
Which ones will run isn't always known in advance: a start macro decides
(the Hi levels the bed on prints started from Fluidd, and as the Creality app
was set on its own prints). So what ran is reported once the first layer
starts; what certainly will, at the print's start (pushraker.startmacro).
"""

import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import i18n

BED_MESH = "Bed mesh"
Z_TILT = "Z tilt"
GANTRY = "Gantry level"
OBJECTS = ("bed_mesh", "z_tilt", "quad_gantry_level")
STATUS_FIELDS = {"bed_mesh": ["profile_name"], "z_tilt": ["applied"],
                 "quad_gantry_level": ["applied"]}
MESH_DONE = ("Mesh Bed Leveling Complete", "Mesh calibration complete")
MESH_ADAPTIVE = ("Original mesh bounds:", "Adapted mesh bounds:")
PROBED = "probe at "
# Seconds: the head's way to the first point, after the clear; and between
# two points of one mesh
MESH_WAY = 45.
MESH_STEP = 60.
TILT_MADE = "Making the following Z adjustments"
RX_RETRIES = re.compile(r"Retries:\s*\d+/\d+\s+Probed points range:\s*"
                        r"([0-9.]+)\s+tolerance:\s*([0-9.]+)")


def available(objects: Sequence[str]) -> bool:
    """Whether the printer has anything this can see."""
    return any(o in objects for o in OBJECTS)


def duration_text(seconds: float) -> str:
    """45 s, 3 min 20 s, 12 min."""
    t = max(0, int(round(seconds)))
    if t < 60:
        return f"{t} s"
    m, s = divmod(t, 60)
    return f"{m} min {s} s" if s and m < 10 else f"{m} min"


def said(name: str) -> str:
    """BED_MESH, Z_TILT or GANTRY in words; a harness's own words as they
    are."""
    key = {BED_MESH: "srv.cmp.preprint.bed_mesh",
           Z_TILT: "srv.cmp.preprint.z_tilt",
           GANTRY: "srv.cmp.preprint.gantry"}.get(name)
    return i18n.t(key) if key else str(name)


class PreprintWatch:
    """One job's start routine. Feed it the status updates and console
    lines until the first layer; `ran()` lists what completed."""

    def __init__(self, objects: Sequence[str],
                 before: Sequence[Tuple[str, float]] = (),
                 homing: Sequence[str] = ()) -> None:
        # `before`: what ran before the job began (Printer.preprint_before)
        # `homing`: what is part of homing here (Printer.preprint_homing)
        self.homing = tuple(homing)
        self.gantry = "quad_gantry_level" in objects
        # (seconds None: it ran, how long isn't known)
        self.done: List[Tuple[str, Optional[float]]] = list(before)
        self._mesh_start: Optional[float] = None
        self._adaptive: Optional[float] = None
        self._meshed: Optional[float] = None
        self._probing: Optional[Tuple[float, float]] = None  # first, last
        self._tilt_start: Optional[float] = None
        self._tilt_made: Optional[float] = None
        self._tilt_began: Optional[float] = None

    def _add(self, name: str, secs: Optional[float]) -> None:
        for i, (n, s) in enumerate(self.done):
            if n == name:           # ran again: one entry, both times
                self.done[i] = (n, None if s is None or secs is None
                                else s + secs)
                return
        self.done.append((name, secs))

    def _from(self, began: Optional[float], now: float) -> Optional[float]:
        """When it began: at this sign of it, or at the first point it
        measured when the sign came long before that. None: not known."""
        if self._probing is not None and now - self._probing[1] < MESH_STEP:
            first = self._probing[0]
            if began is None or first - began > MESH_WAY:
                return first
        return began

    def _mesh_done(self, now: float) -> None:
        if self._meshed is not None and now - self._meshed < 2. and \
                self._adaptive is self._probing is None:
            return              # (one mesh, said in both ways)
        self._meshed = now
        began = self._from(self._mesh_start, now) \
            if self._adaptive is None else self._adaptive
        self._mesh_start = self._adaptive = self._probing = None
        self._add(BED_MESH, None if began is None else max(0., now - began))

    def status(self, data: Dict[str, Any], now: Optional[float] = None
               ) -> None:
        now = time.monotonic() if now is None else now
        mesh = data.get("bed_mesh")
        if isinstance(mesh, dict) and "profile_name" in mesh \
                and not mesh["profile_name"]:
            self._mesh_start, self._probing = now, None
        for obj in ("z_tilt", "quad_gantry_level"):
            st = data.get(obj)
            if not isinstance(st, dict) or "applied" not in st:
                continue
            if not st["applied"]:
                # (the motors went off, or it begins: the last time counts)
                if self._tilt_made is None:
                    self._tilt_start = now
            elif self._tilt_start is not None or self._tilt_made:
                self._tilt_done(now)

    def _tilt_done(self, now: float) -> None:
        began = self._from(self._tilt_start, now) \
            if self._tilt_made is None else self._tilt_began
        self._tilt_start = self._tilt_made = self._tilt_began = None
        self._probing = None
        self._add(GANTRY if self.gantry else Z_TILT,
                  None if began is None else max(0., now - began))

    def console(self, line: str, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        text = line.strip()
        if text.startswith("// "):
            text = text[3:]
        if text.startswith(MESH_DONE):
            self._mesh_done(now)
        elif text.startswith(MESH_ADAPTIVE):
            if self._adaptive is None:
                self._adaptive = now
        elif text.startswith(PROBED):
            first, last = self._probing or (now, now)
            self._probing = (now if now - last > MESH_STEP else first, now)
        elif text.startswith(TILT_MADE):
            if self._tilt_made is None:
                self._tilt_began = self._from(self._tilt_start, now)
            self._tilt_made, self._probing = now, None
        else:
            m = RX_RETRIES.search(text)
            if m and (self._tilt_start is not None or self._tilt_made):
                try:
                    within = float(m.group(1)) <= float(m.group(2))
                except ValueError:
                    within = False
                if within:
                    self._tilt_done(now)

    def first_layer(self, now: Optional[float] = None) -> None:
        """The first layer began: an adjustment made but never confirmed
        (no retries configured) counts as done when it was made."""
        if self._tilt_made is not None:
            self._tilt_done(self._tilt_made)

    def ran(self) -> List[str]:
        """["Bed mesh (3 min 20 s)", ...] in the order they finished."""
        return [said(n) if s is None else f"{said(n)} ({duration_text(s)})"
                for n, s in self.done if n not in self.homing]
