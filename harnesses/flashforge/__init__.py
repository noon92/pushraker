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
The VDS dryer is the ff_vds plugin's.

Here: which model it is; Flashforge's ADC readings that Klipper lists as
temperature sensors (the filament scale, the cutter, motor and current
readings) kept out of the Objects picker: they aren't temperatures; and
power-loss recovery, from the firmware's own record of the interrupted
print job:

  zmod   Zmod: while printing it keeps
         /opt/config/mod_data/klipper_data.json, deleted when the print
         job ends; ZRESTORE resumes it. A file on the printer, so only
         with pushraker on the printer
  kiln   Kiln OS: the ad5x_resume Klipper object (available, file, z);
         RESUME_INTERRUPTED CONFIRM=1 resumes it
"""
from __future__ import annotations
import json
import os
import re
from typing import Any, Dict, Optional, Sequence

from pushraker.printers import Printer

try:
    from pushraker.i18n import extension
    T = extension("flashforge")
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


# Zmod's recovery record: written while printing, removed when a print ends
ZMOD_RESTORE = "/opt/config/mod_data/klipper_data.json"


def _number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

# Zmod's own objects, and Kiln OS's (ad5x_*); the Creator 5's heater
# board
ZMOD = ("zmod_color", "zmod_ifs")
KILN_AD5X = ("ad5x_config", "ad5x_setup")
CREATOR_5 = "mcu eheaterboard"


class Flashforge(Printer):
    name = "Flashforge"
    web_page_name = "Web UI"
    # The chamber light, one white LED: in Flashforge's own configuration of
    # the Adventurer 5M, the AD5X and the Creator 5 (github.com/ghzserg/zmod,
    # Native_firmware/config), and on all three printers this was made from.
    # Zmod's SET_LED does nothing until its start is over, then what
    # Klipper's does
    picture_light = "led chamber_led"
    # Zmod's Klipper, on Cancel in the web interface (github.com/ghzserg/
    # klipper, klippy/gcode.py check_cancel): it stops the print like a
    # pause, then runs CANCEL_PRINT
    cancel_errors = ("Operation cancelled",)
    # ADC values Flashforge's configs read through temperature_sensor
    hidden_objects = (
        "temperature_sensor weightValue", "temperature_sensor filamentValue",
        "temperature_sensor cutValue", "temperature_sensor motor_value",
        "temperature_sensor adc_current_value",
        "temperature_sensor extruder_servo_value",
    )

    # The maker's page about maintenance (Maintenance due's button)
    maintenance_urls = {
        "Flashforge AD5X":
            "https://wiki.flashforge.com/en/ad5x/maintenance",
        "Flashforge Creator 5":
            "https://wiki.flashforge.com/en/creator-series/creator-5-series/"
            "maintenance",
        "Flashforge Adventurer 5M":
            "https://wiki.flashforge.com/en/adventurer-series/maintenance",
    }
    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return any(o in objects for o in ZMOD + KILN_AD5X + (CREATOR_5,))

    def __init__(self, objects: Sequence[str]) -> None:
        super().__init__(objects)
        o = set(self.objects)
        # (the fault button: Flashforge's list of each model's error codes)
        if CREATOR_5 in o:
            self.model_name = "Flashforge Creator 5"
            self.error_index_url = (
                "https://wiki.flashforge.com/en/creator-series/"
                "creator-5-series/error_code_creator_5")
        elif "zmod_ifs" in o or any(x in o for x in KILN_AD5X):
            # The AD5X's IFS (four-spool changer); Kiln OS is AD5X-only
            self.model_name = "Flashforge AD5X"
            self.error_index_url = (
                "https://wiki.flashforge.com/en/ad5x/error_code_list_ad5x")
        else:
            self.model_name = "Flashforge Adventurer 5M"


    RESUME = Words(lambda: {
        "zmod": T("flashforge.resume.zmod", "Resume it with ZRESTORE (or "
                  "the prompt on the screen)."),
        "kiln": T("flashforge.resume.kiln",
                  "Resume it with RESUME_INTERRUPTED CONFIRM=1.")})

    async def recovery_kind(self, query: Any) -> str:
        if "ad5x_resume" in self.objects:
            return "kiln"
        if os.path.isdir(os.path.dirname(ZMOD_RESTORE)):
            return "zmod"
        return ""

    async def interrupted_print(self, query: Any
                                ) -> Optional[Dict[str, Any]]:
        info: Optional[Dict[str, Any]] = None
        if self.recovery == "kiln":
            res = await query({"ad5x_resume": None})
            st = res.get("ad5x_resume") or {}
            if st.get("available"):
                info = {"file": str(st.get("file") or ""),
                        "z": _number(st.get("z")), "duration": None}
        elif self.recovery == "zmod":
            # A small file, read here
            try:
                with open(ZMOD_RESTORE) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                d = None
            if isinstance(d, dict):
                pos = d.get("position") or []
                info = {"file": str((d.get("file_params") or {})
                                    .get("file_path") or ""),
                        "z": _number(pos[2]) if isinstance(pos, list)
                        and len(pos) > 2 else None, "duration": None}
        if info is not None:
            info["file"] = os.path.basename(info["file"])
            info["resume"] = self.recovery_resume()
        return info


PRINTER = Flashforge
