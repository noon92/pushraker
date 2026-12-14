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

from typing import List, Optional, Sequence

from pushraker.printers import Printer

OUTER_BED = "heater_generic heater_bed_outer"


class Neptune4(Printer):
    name = "Elegoo Neptune 4"
    model_name = "Elegoo Neptune 4"
    # Fluidd on port 80 (both images; OpenNept4une puts Mainsail on 81)
    web_page = "http://{host}/"
    web_page_name = "Fluidd"

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return OUTER_BED in objects

    def chamber_heaters(self) -> List[str]:
        # The outer bed zone isn't a chamber
        return [h for h in super().chamber_heaters() if h != OUTER_BED]

    def hint(self, obj: str) -> Optional[str]:
        return "outer bed zone" if obj == OUTER_BED else None


PRINTER = Neptune4
