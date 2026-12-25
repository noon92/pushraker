# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Elegoo Neptune 4 Pro, Plus and Max (harness): Klipper on Elegoo's
ZNP-K1 board, with Elegoo's own image or OpenNept4une.

What sets them apart for pushraker is the bed's outer zone, a
heater_generic (heater_bed_outer): a heater_generic is otherwise taken
for a chamber heater, which would send chamber notifications whenever the
outer zone heats. Checked on a Neptune 4 Pro running OpenNept4une."""
from __future__ import annotations

import re
from typing import Any, List, Optional, Sequence

from pushraker.printers import Printer

try:
    from pushraker.i18n import extension
    T = extension("elegoo_neptune4")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

OUTER_BED = "heater_generic heater_bed_outer"


class Neptune4(Printer):
    name = "Elegoo Neptune 4"
    model_name = "Elegoo Neptune 4"
    # Two lights (OpenNept4une, printer-confs/base.cfg, by SET_PIN; both on
    # the Neptune 4 Pro this was made from): the one on the frame, over the
    # whole bed; Part_Light is the print head's. Elegoo's own image has
    # neither
    picture_light = "output_pin Frame_Light"
    # Fluidd on port 80 (both images; OpenNept4une puts Mainsail on 81)
    web_page = "http://{host}/"
    web_page_name = "Fluidd"
    # The maker's page about maintenance (Maintenance due's button)
    # The Pro has one of its own; for the Plus and Max there is the whole
    # series' page about the lead screws
    maintenance_url = (
        "https://wiki.elegoo.com/en/machines/neptune/maintenance/"
        "neptune-4-series/lead-screw-routine-maintenance")
    maintenance_urls = {
        "Elegoo Neptune 4 Pro":
            "https://wiki.elegoo.com/en/neptune/neptune-4-pro/"
            "routine-maintenance",
    }

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return OUTER_BED in objects

    def chamber_heaters(self) -> List[str]:
        # The outer bed zone isn't a chamber
        return [h for h in super().chamber_heaters() if h != OUTER_BED]

    def hint(self, obj: str) -> Optional[str]:
        return T("elegoo_neptune4.outer_bed", "outer bed zone") \
            if obj == OUTER_BED else None


PRINTER = Neptune4
