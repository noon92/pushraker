# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""FLSUN T1 (harness): a delta (steppers a, b, c on TMC5160s) on FLSUN's
Debian with Klipper and Moonraker. Taken from DIEHARDave's T1 Pro
(https://projects.die-hard.net), Dec 2026.

The generic printer covers the rest: the towers' drivers for Driver
running hot, the webcams Moonraker lists, the web UIs (Fluidd on 80,
Mainsail on 81). Power-loss recovery is the firmware_recovery plugin's
(FLSUN's was_interrupted in save_variables, alongside t1_power_loss).

Here: which model it is (the Pro by Klipper's host name, FLSunT1Pro).
"""
from __future__ import annotations
from typing import Sequence

from pushraker.printers import Printer

OBJECTS = ("t1_power_loss", "t1_box_light")


class FlsunT1(Printer):
    name = "FLSUN T1"
    model_name = "FLSUN T1"

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return any(o in objects for o in OBJECTS)

    def model(self, hostname: str = "") -> str:
        return "FLSUN T1 Pro" if "pro" in hostname.lower() else self.name


PRINTER = FlsunT1
