"""Qidi Q2 (harness): a Klipper printer with a load-cell probe, a heated
chamber (heater_generic chamber) and the Qidi Box, which runs Happy Hare
(mmu, mmu_machine: unit0, 4 gates, a dryer heater of its own).

The generic printer covers most of it (Happy Hare's dryer and its own
sensors are left out there). Here: the chamber heater is the one named
chamber, and the model name."""
from __future__ import annotations
from typing import List, Sequence

from pushraker.printers import Printer


class QidiQ2(Printer):
    name = "Qidi Q2"
    # The chamber light: Qidi's own configuration (github.com/QIDITECH/
    # QIDI_Q2, config/printer.cfg) and its wiki ("How to control LED light",
    # by SET_PIN); on the Q2 with Happy Hare that this was made from too
    picture_light = "output_pin caselight"
    # Qidi's error codes, a page each (the fault button). Not the Q2's
    # own "Error Code List": it has one entry
    error_index_url = "https://wiki.qidi3d.com/en/QDC"
    # The maker's page about maintenance (Maintenance due's button)
    maintenance_url = "https://wiki.qidi3d.com/en/Q2/Maintenance-Manual"

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        # The Box's controller and the load-cell probe: the Q2's
        return "multi_color_controller" in objects \
            and "load_cell_probe" in objects

    def chamber_heaters(self) -> List[str]:
        if "heater_generic chamber" in self.objects:
            return ["heater_generic chamber"]
        return super().chamber_heaters()


PRINTER = QidiQ2
