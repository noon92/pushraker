# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Flashforge VDS filament dryer through ff-vds
(https://github.com/DIEHARDave/ff-vds): its adapter for the Dryer
notifications (pushraker.dryers)."""

import re
from functools import partial
from typing import Any, Dict, List, Optional, Sequence

try:
    from pushraker.i18n import extension
    T = extension("ff_vds")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)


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
    FAULTS = {
        "humidity_sensor": partial(T, "ff_vds.fault.humidity",
                                   "humidity sensor fault"),
        "thermistor": partial(T, "ff_vds.fault.thermistor",
                              "thermistor fault"),
        "over_temperature": partial(T, "ff_vds.fault.hot",
                                    "over temperature"),
        "fan": partial(T, "ff_vds.fault.fan", "fan fault")}

    def __init__(self) -> None:
        # chamber -> {fault: its words}, for as long as it lasts:
        # pushraker.dryers tells a new fault by its words, so another
        # language chosen meanwhile mustn't make an old one new
        self._said: Dict[str, Dict[str, str]] = {}

    def _faults(self, chamber: str, names: List[str]) -> List[str]:
        was = self._said.get(chamber) or {}
        self._said[chamber] = {
            f: was.get(f) or (self.FAULTS[f]() if f in self.FAULTS
                              else f.replace("_", " ")) for f in names}
        return [self._said[chamber][f] for f in names]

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
                "faults": [(said, codes[i] if i < len(codes) else "")
                           for i, said in enumerate(
                               self._faults(name, names))],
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
            return T("ff_vds.error.comm",
                     "it reports a communication fault")
        if st.get("bootloader"):
            return T("ff_vds.error.bootloader", "it is in its bootloader")
        return str(st.get("error") or "")




def dryer_adapters(objects: Sequence[str]) -> List[Any]:
    return [FFVDS()] if FFVDS.object in objects else []
