# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Whether the device that answers at a printer's address is that printer
(standalone: a router can give a printer's address to another one).

A printer refused by mistake sends no notifications, which is worse than
the fault, so a device is refused only when it is certainly another one.
What Moonraker offers to tell (machine.system_info, no host name in it):

  cpu   the processor's serial number (/proc/cpuinfo; many boards: none)
  sd    the serial number of the SD card or eMMC (the Snapmaker U1's
        Moonraker: the printer's own)
  mac   the network adapters' addresses, those in use only

Any one of them the same: the same printer (a card, an adapter or a board
is replaced one at a time, and firmware may stop reporting one). All of
them different isn't enough: a new mainboard changes all three. Refused
then only when the device is

  - another printer added here: what that one reports fits it, by its
    processor's number or by two of the three
  - or a machine of another size (the axes' lengths, from Klipper), which
    no spare part changes

Not used: the host name and the machine id (printers of one model share
them, from one image) and Moonraker's own id (a file, copied with the
rest). Without a login Moonraker answers nothing that identifies it.

A Bambu Lab printer has its serial number in its certificate, which comes
before the access code is sent (Identity.cert_*). An Elegoo printer says
its own (Identity.serial_*).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

from .. import i18n

log = logging.getLogger(__name__)

HARDWARE = ("cpu", "sd", "mac")
# Another size: an axis longer or shorter by this much, in mm, and by this
# part of it (a printer's own may change a little with its configuration)
SIZE_MM, SIZE_PART = 30., .15


def _serial(v: Any) -> str:
    """A serial number, "" for one that says nothing (000000, unknown)."""
    s = str(v or "").strip().lower()
    return s if len(s) >= 6 and len(set(s)) > 2 and \
        re.fullmatch(r"[0-9a-z_-]+", s) and not re.fullmatch(
            r"0*(123456789?(abcdef|0)?|deadbeef)|unknown|default|none", s) \
        else ""


def _macs(network: Any) -> List[str]:
    """The adapters' own addresses. Not those made up by software (the
    second bit: containers, bridges, a random one at each start)."""
    out = set()
    for x in (network or {}).values() if isinstance(network, dict) else ():
        mac = str((x or {}).get("mac_address") or "").lower() \
            if isinstance(x, dict) else ""
        if re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", mac) and \
                not int(mac[:2], 16) & 3 and mac[9:] != "00:00:00":
            out.add(mac)
    return sorted(out)


def facts(system_info: Any = None, toolhead: Any = None) -> Dict[str, Any]:
    """What identifies a printer, from Moonraker's machine.system_info and
    Klipper's toolhead (axis_minimum, axis_maximum); only what's there."""
    si: Dict[str, Any] = system_info if isinstance(system_info, dict) else {}
    inner = si.get("system_info")
    si = inner if isinstance(inner, dict) else si

    def part(name: str) -> Dict[str, Any]:
        v = si.get(name)
        return v if isinstance(v, dict) else {}
    out: Dict[str, Any] = {
        "cpu": _serial(part("cpu_info").get("serial_number")),
        "sd": _serial(part("sd_info").get("serial_number")),
        "mac": _macs(si.get("network"))}
    try:
        lo, hi = toolhead["axis_minimum"], toolhead["axis_maximum"]
        size = [round(float(b) - float(a), 1) for a, b in
                zip(lo[:3], hi[:3])]
        if len(size) == 3 and all(x > 0 for x in size):
            out["size"] = size
    except (TypeError, KeyError, ValueError, IndexError):
        pass
    return {k: v for k, v in out.items() if v}


def matches(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, bool]:
    """Each kind of hardware both know: whether it's the same."""
    out = {}
    for k in HARDWARE:
        x, y = a.get(k), b.get(k)
        if x and y:
            out[k] = bool(set(x) & set(y)) if k == "mac" else x == y
    return out


def other_size(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    x, y = a.get("size"), b.get("size")
    if not x or not y:
        return False
    return any(abs(p - q) > max(SIZE_MM, SIZE_PART * max(p, q))
               for p, q in zip(x, y))


def cert_serial(der: Optional[bytes]) -> str:
    """The serial number in a Bambu Lab printer's certificate."""
    from . import scan
    names = scan._cert_names(der or b"")
    if len(names) < 2 or "BBL" not in names[0]:
        return ""
    s = names[-1].strip().upper()
    return s if re.fullmatch(r"[0-9A-Z]{8,20}", s) else ""


class Identity:
    """One printer's: what it's known by is kept in its record
    (standalone.json, "identity"). The connector asks; a refusal is the
    reason in words, and `other` is what was found."""

    def __init__(self, conf: Dict[str, Any],
                 others: Callable[[], List[Dict[str, Any]]],
                 save: Callable[[], None],
                 tell: Callable[[str], bool]) -> None:
        self.conf = conf
        self.others = others      # the other printers' records
        self._save = save
        self._tell = tell         # one notification; False: couldn't yet
        # The device refused: what it's known by, while it's refused
        self.other: Optional[Dict[str, Any]] = None
        self.why = ""

    @property
    def known(self) -> Dict[str, Any]:
        v = self.conf.get("identity")
        return v if isinstance(v, dict) else {}

    def _keep(self, found: Dict[str, Any]) -> None:
        self.other = None
        told = self.conf.pop("other_told", None)
        if found != self.known or told is not None:
            self.conf["identity"] = found
            try:
                self._save()
            except OSError as e:
                log.warning("[pushraker] can't save what a printer is "
                            "known by: %s", e)

    def _refuse(self, found: Dict[str, Any], name: str) -> str:
        self.other = found
        from . import scan
        address = scan.address_of(str(self.conf.get("url") or ""))
        why = i18n.t("srv.host.other.named", address=address, name=name) \
            if name else i18n.t("srv.host.other", address=address)
        self.why = why
        # Once for each device, also after a restart
        mark = str(found.get("serial") or found.get("cpu") or
                   found.get("sd") or found.get("mac"))
        if self.conf.get("other_told") != mark and self._tell(why):
            self.conf["other_told"] = mark
            try:
                self._save()
            except OSError:
                pass
        return why

    # -- Moonraker --

    def check(self, system_info: Any, toolhead: Any = None,
              hostname: str = "") -> Optional[str]:
        """What answered: "" it's the printer (or nothing says it isn't),
        None the same so far, to be asked again once Klipper is ready, or
        why it's refused."""
        found, known = facts(system_info, toolhead), self.known
        if not any(found.get(k) for k in HARDWARE):
            self.other = None
            return None if system_info is None else ""
        same = matches(known, found)
        if not same or any(same.values()):
            # (what it doesn't report this time is still known)
            self._keep({**known, **found})
            return "" if self.known.get("size") else None
        for o in self.others():
            rec = o.get("identity")
            rec = rec if isinstance(rec, dict) else {}
            m = matches(rec, found)
            if m and all(m.values()) and ("cpu" in m or len(m) > 1) and \
                    not (other_size(rec, found) and known.get("size")
                         and not other_size(known, found)):
                return self._refuse(found, str(o.get("name") or ""))
        if other_size(known, found):
            return self._refuse(found, hostname[:60])
        if known.get("size") and not found.get("size"):
            self.other = None
            return None
        # Can't be told from this printer with a new mainboard
        self._keep(found)
        return ""

    # -- Bambu Lab --

    @property
    def _own_serial(self) -> str:
        return str(self.conf.get("username") or "").strip().upper()

    def cert_other(self, der: Optional[bytes]) -> bool:
        """Certainly another printer's certificate: of one added here, or
        not the one this printer had when it last connected. (Only
        reads: called in the connection's own thread.)"""
        return self.serial_other(cert_serial(der))

    def cert_refused(self, der: Optional[bytes]) -> str:
        """Why, for that certificate, or for one with another serial
        number once the printer refused the login or sent nothing; "" when
        the certificate is this printer's."""
        return self.serial_refused(cert_serial(der))

    def cert_good(self, der: Optional[bytes]) -> None:
        """Connected, with this certificate."""
        self.serial_good(cert_serial(der))

    # -- any printer that says its serial number --

    def serial_other(self, serial: str, connector: str = "bambu") -> bool:
        """cert_other, for a serial number."""
        s = serial.strip().upper()
        if not s or s in (self._own_serial, self.known.get("serial")):
            return False
        return bool(self.known.get("serial")) or any(
            str(o.get("username") or "").strip().upper() == s
            for o in self.others() if o.get("connector") == connector)

    def serial_refused(self, serial: str, connector: str = "bambu") -> str:
        """cert_refused, for a serial number."""
        s = serial.strip().upper()
        if not s or s in (self._own_serial, self.known.get("serial")):
            self.other = None
            return ""
        name = next((str(o.get("name") or "") for o in self.others()
                     if str(o.get("username") or "").strip().upper() == s
                     and o.get("connector") == connector), "")
        found = {"serial": s}
        if serial.strip() != s:
            # (an Elegoo board id: it is asked by it as the printer says it)
            found["said"] = serial.strip()
        return self._refuse(found, name or s)

    def serial_good(self, serial: str) -> None:
        """Connected to the printer that has it."""
        s = serial.strip().upper()
        self._keep({"serial": s} if s else self.known)

    # -- the user's answer --

    def same_printer(self) -> None:
        """"It's the same printer": known by what was found from now on."""
        found = self.other
        if not found:
            return
        if found.get("serial"):
            # (a Bambu Lab, Elegoo or Anycubic printer's mainboard replaced:
            # its new serial number is also what it is asked by)
            self.conf["username"] = found.get("said") or found["serial"]
        self._keep({k: v for k, v in found.items() if k != "said"})

    @staticmethod
    def forget(conf: Dict[str, Any]) -> None:
        """Its address typed by the user: whatever answers there."""
        conf.pop("identity", None)
        conf.pop("other_told", None)
