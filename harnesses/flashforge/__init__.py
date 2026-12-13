# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Flashforge (harness): the AD5X, Creator 5 and Adventurer 5M running
Zmod or Kiln OS (both bring Moonraker to a printer whose own firmware has
none). Taken from DIEHARDave's printers (https://projects.die-hard.net):
an AD5X on Zmod 1.7.7, an AD5X on Kiln OS 1.3.0 and a Creator 5 on Zmod
1.7.7, Dec 2026.

The generic printer covers the rest: the Creator 5's four extruders and
its chamber heater (heater_generic chamber_heater), the webcams Moonraker
lists, and AFC (Zmod's IFS, through its AFC object; the AFC plugin).
Power-loss recovery is the firmware_recovery plugin's (Zmod's and Kiln
OS's own records). The VDS dryer is the ff_vds plugin's.

Here: which model it is, and Flashforge's ADC readings that Klipper
lists as temperature sensors (the filament scale, the cutter, motor and
current readings) kept out of the Objects picker: they aren't
temperatures.
"""
from __future__ import annotations
from typing import Sequence

from pushraker.printers import Printer

# Zmod's own objects, and Kiln OS's (ad5x_*); the Creator 5's heater
# board
ZMOD = ("zmod_color", "zmod_ifs")
KILN_AD5X = ("ad5x_config", "ad5x_setup")
CREATOR_5 = "mcu eheaterboard"


class Flashforge(Printer):
    name = "Flashforge"
    web_page_name = "Web UI"
    # ADC values Flashforge's configs read through temperature_sensor
    hidden_objects = (
        "temperature_sensor weightValue", "temperature_sensor filamentValue",
        "temperature_sensor cutValue", "temperature_sensor motor_value",
        "temperature_sensor adc_current_value",
        "temperature_sensor extruder_servo_value",
    )

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return any(o in objects for o in ZMOD + KILN_AD5X + (CREATOR_5,))

    def __init__(self, objects: Sequence[str]) -> None:
        super().__init__(objects)
        o = set(self.objects)
        if CREATOR_5 in o:
            self.model_name = "Flashforge Creator 5"
        elif "zmod_ifs" in o or any(x in o for x in KILN_AD5X):
            # The AD5X's IFS (four-spool changer); Kiln OS is AD5X-only
            self.model_name = "Flashforge AD5X"
        else:
            self.model_name = "Flashforge Adventurer 5M"


PRINTER = Flashforge
