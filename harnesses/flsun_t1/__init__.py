# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""FLSUN T1 (harness): a delta (steppers a, b, c on TMC5160s) on FLSUN's
Debian with Klipper and Moonraker. Taken from DIEHARDave's T1 Pro
(https://projects.die-hard.net), Dec 2026.

The generic printer covers the rest: the towers' drivers for Driver
running hot, the webcams Moonraker lists, the web UIs (Fluidd on 80,
Mainsail on 81).

Here: which model it is (the Pro by Klipper's host name, FLSunT1Pro), and
power-loss recovery: FLSUN's power_loss_recover keeps was_interrupted,
sd_filename, z_pos and print_duration in save_variables (it has no status
of its own); the printer's screen offers to resume.
"""
from __future__ import annotations
import os
import re
from typing import Any, Dict, Optional, Sequence

from pushraker.printers import Printer

try:
    from pushraker.i18n import extension
    T = extension("flsun_t1")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)


class Words:
    """An attribute whose texts are looked up each time it's read: in the
    language Pushraker is in then."""

    def __init__(self, read: Any) -> None:
        self.read = read

    def __get__(self, obj: Any, owner: Any = None) -> Any:
        return self.read()


# (DeltaKit v0.5.0 renamed t1_box_light to deltakit_box_light; its
# deltakit_power_loss is on every DeltaKit printer, so it isn't one)
OBJECTS = ("t1_power_loss", "t1_box_light", "deltakit_box_light")


# The chamber light: a module of DeltaKit's (github.com/DIEHARDave/
# deltakit-klipper, extras/deltakit_box_light.py; t1_box_light.py before),
# with FLSUN's own command F106 S1 and S0, and a "value", 1 or 0, that is
# read from the light itself
BOX_LIGHTS = ("deltakit_box_light", "t1_box_light")


class FlsunT1(Printer):
    name = "FLSUN T1"
    model_name = "FLSUN T1"
    # FLSUN has no list of the T1's error codes: its page of hardware
    # problems and what to do about each (the fault button)
    error_index_url = "https://wiki.flsun3d.com/en/MachineHardwareProblems"
    # The maker's page about maintenance (Maintenance due's button)
    # The T1's own page, which lists its maintenance
    maintenance_url = "https://wiki.flsun3d.com/en/FlsunT1"
    maintenance_urls = {
        "FLSUN T1 Pro":
            "https://wiki.flsun3d.com/en/"
            "FLsunT1ProRegularMaintenanceRecommendations",
    }

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return any(o in objects for o in OBJECTS)

    def __init__(self, objects: Sequence[str]) -> None:
        super().__init__(objects)
        self.picture_light = next(
            (o for o in BOX_LIGHTS if o in self.objects), "")

    def light_gcode(self, name: str, on: bool) -> str:
        return f"F106 S{int(on)}"

    def model(self, hostname: str = "") -> str:
        return "FLSUN T1 Pro" if "pro" in hostname.lower() else self.name


    RESUME = Words(lambda: {"flsun": T(
        "flsun_t1.resume", "The printer's screen offers to resume it.")})

    @staticmethod
    async def _variables(query: Any) -> Dict[str, Any]:
        res = await query({"save_variables": ["variables"]})
        v = (res.get("save_variables") or {}).get("variables")
        return v if isinstance(v, dict) else {}

    async def recovery_kind(self, query: Any) -> str:
        if "save_variables" in self.objects and \
                "was_interrupted" in await self._variables(query):
            return "flsun"
        return ""

    async def interrupted_print(self, query: Any
                                ) -> Optional[Dict[str, Any]]:
        if self.recovery != "flsun":
            return None
        v = await self._variables(query)
        if v.get("was_interrupted") is not True:
            return None

        def number(x: Any) -> Optional[float]:
            try:
                return float(x)
            except (TypeError, ValueError):
                return None
        return {"file": os.path.basename(str(v.get("sd_filename") or "")),
                "z": number(v.get("z_pos")),
                "duration": number(v.get("print_duration")),
                "resume": self.recovery_resume()}


PRINTER = FlsunT1
