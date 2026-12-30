# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Snapmaker U1 (with the extended firmware): what its Klipper adds
beyond the standard objects. The firmware-side harness (the install step,
the nginx alias, the Firmware Config entry) lives in the firmware's own
repository, overlay 42-feature-pushraker."""

from __future__ import annotations
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pushraker.printers import Printer

try:
    from pushraker.i18n import extension
    T = extension("snapmaker_u1")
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


class SnapmakerU1(Printer):
    name = "Snapmaker U1"
    exception_event = "snapmaker:exception_notification"
    # The touchscreen's own texts first; then this harness's copy of them
    # (standalone, or a printer without the file), taken from a U1
    exception_text_paths = (
        "/home/lava/resource/text/exception_en-GB.json",
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "exception_en-GB.json"),
    )
    runout_exception_id = 523
    # MODULE_ID_TOOLHEAD, MODULE_ID_FEEDING (exception_manager.py; multiACE
    # reports a failed Quad Replenish as the second, code 210);
    # PRINT_REPLENISHING (machine_state_manager.py)
    refill_fault_ids = (523, 525)
    action_refilling = 131
    # The extended firmware's web UI, served by its nginx at "/" (which
    # also serves this page at /notifications/); seen on a U1,
    # 2026-11-21
    web_page = "http://{host}/"
    # Measured on a U1 (18 and 20 Dec 2026): job start to the first layer
    # with nothing chosen 4 min 23 s to 5 min 34 s (homing, bed detection,
    # Z offset, heating, filament changes; five prints); bed levelling
    # 6 min 26 s to 6 min 27 s (BED_PREHEATING to IDLE; three); flow
    # calibration 3 min 18 s to 4 min 28 s per toolhead it runs on (four):
    # the averages, rounded up a little
    prep_minutes = 5.0
    prep_steps = {"auto_bed_leveling": 6.5, "flow_calibrate": 3.9}
    # (input shaper calibration: in the firmware, not offered on the
    # screen at a print's start, so never a pre-print one; 20 Dec 2026)
    preprint_ids = {"auto_bed_leveling": "bed_levelling",
                    "flow_calibrate": "flow_calibration"}
    error_index_url = ("https://wiki.snapmaker.com/en/snapmaker_u1/"
                       "troubleshooting/u1_error_codes")
    # The maker's page about maintenance (Maintenance due's button)
    maintenance_url = (
        "https://wiki.snapmaker.com/en/snapmaker_u1/troubleshooting/"
        "Core_Components_Maintenance_Guide")
    # Mute error codes: a code as the notifications write it (level,
    # module, index, code), also taken without its level
    fault_code_example = "0002-0532-0000-0002"
    fault_code_pattern = r"\d{16}|\d{12}"
    web_page_name = "Web UI"
    # The chamber light: one white LED. The Klipper Snapmaker publishes has
    # a request of its own for it (klippy/extras/led.py, control/led), which
    # waits for no G-code; the firmware measured (2.2.0, 24 Dec 2026) doesn't
    # have it. Pushraker looks, and uses SET_LED where it isn't there
    picture_light = "led cavity_led"
    light_direct = True
    # machine_state_manager.main_state values of the manual calibrations run
    # from the touchscreen (klippy/extras/machine_state_manager.py); the
    # calibration is complete when the state goes back to IDLE (0; PRINTING
    # is 1, seen in the Moonraker log as "machine state: {...}")
    calibrations = Words(lambda: {
        2: T("snapmaker_u1.cal.xyz", "XYZ offset calibration"),
        3: T("snapmaker_u1.cal.bed", "Bed levelling"),
        4: T("snapmaker_u1.cal.flow", "Flow calibration"),
        5: T("snapmaker_u1.cal.shaper", "Input shaper calibration"),
        8: T("snapmaker_u1.cal.screws", "Screws tilt adjust"),
        12: T("snapmaker_u1.cal.park", "Park point calibration"),
        13: T("snapmaker_u1.cal.homing", "Homing origin calibration"),
        14: T("snapmaker_u1.cal.motor", "Motor vibration calibration")})
    # PRINTING, UPGRADING, AUTO_LOAD, AUTO_UNLOAD, MANUAL_LOAD: no
    # calibrations (a state Snapmaker adds later is taken for one)
    msm_other = (1, 6, 9, 10, 11)
    msm_idle = 0
    msm_abnormal = 7
    # action_code values (same file) of the steps that wait for a person:
    # MANUAL_CLEAN_EXTRUDER..3 (brush the nozzle, then tap the screen)
    manual_clean = {192: 1, 193: 2, 194: 3, 195: 4}
    chamber_sensor = "temperature_sensor cavity"
    action_preheat_chamber = 3
    power_loss_env_paths = (
        "/home/lava/printer_data/klippy/pl_print_file_env.json",
        "/home/lava/printer_data/config/snapmaker/pl_print_file_env.json",
    )

    def recovery_resume(self) -> str:
        return T("snapmaker_u1.resume",
                 "Resume is available on the touchscreen.")

    toolhead_map = True
    # Chosen on the screen when a print job starts (print_task_config.py);
    # while each runs, machine_state_manager's action_code is BED_PREHEATING
    # (257), BED_PRESCANNING (258), BED_LEVELING (256),
    # EXTRUDER<n>_FLOW_CALIBRATING (320 + toolhead) or SHAPER_CALIBRATING
    # (384), back to IDLE (0) after each (seen on a U1: 257, 258, 256, 0;
    # 323, 0)
    preprint_calibrations = Words(lambda: {
        "auto_bed_leveling": T("snapmaker_u1.preprint.bed", "Bed levelling"),
        "flow_calibrate": T(
            "snapmaker_u1.preprint.flow",
            "Extrusion flow calibration (pressure advance)"),
    })
    preprint_codes = {
        256: ("auto_bed_leveling", None), 257: ("auto_bed_leveling", None),
        258: ("auto_bed_leveling", None),
        320: ("flow_calibrate", 0), 321: ("flow_calibrate", 1),
        322: ("flow_calibrate", 2), 323: ("flow_calibrate", 3),
    }
    rows_unavailable: Sequence[str] = ()
    # The stock PRINT_END / CANCEL_PRINT raise Z by 5 mm below 265 mm; the
    # lift stays inside that
    lift_ceiling = 265
    # Snapmaker's own objects the picker leaves out: state machines and
    # readers nobody wants in a notification; the purifier and multiACE
    # are offered with friendly names instead (catalogue below)
    hidden_objects: Sequence[str] = (
        "print_task_config", "machine_state_manager", "homing_xyz_override",
        "inductance_coil", "fm175xx_reader", "purifier", "ace",
        "filament_detect", "extruder_calibration", "flow_calibrator",
        "defect_detection", "filament_parameters", "filament_protocol",
        "filament_entangle_detect", "filament_feed", "auto_screws_tilt_adjust",
        "error_mcu", "garbage_collection", "extruder_config_bak",
    )
    # The touchscreen's "Remaining": the slicer's estimate scaled by the
    # share of the file still to print (confirmed against screen snapshots)
    time_methods = Words(lambda: {"snapmaker": (
        "Snapmaker", T("snapmaker_u1.time.tip", "What the touchscreen "
                       "shows: slicer estimate × share of the file left. "
                       "Ignores the actual pace."))})
    time_default = "snapmaker"
    # 139 of a U1's prints, 14 Oct to 29 Dec 2026, average miss at 25, 50
    # and 75 % of the file: up to 30 minutes blend 0.9, 0.7, 0.6 minutes and
    # M73 1.4, 1.3, 1.2; longer ones blend 4.0, 4.4, 3.0 and M73 3.3, 2.3, 1.5
    time_note = Words(lambda: T(
        "snapmaker_u1.time.note", "Most accurate on the U1: Blend for prints "
        "under 30 minutes, M73 for longer ones"))
    HINTS = Words(lambda: {"dragonbreath": T(
        "snapmaker_u1.hint.dragonbreath", "chamber heater")})

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        # print_task_config (the toolhead map) is Snapmaker's own
        return "print_task_config" in objects

    def __init__(self, objects: Sequence[str]) -> None:
        super().__init__(objects)
        self.extruders = ["extruder", "extruder1", "extruder2", "extruder3"]

    def fault_skip(self, excep: Dict[str, Any]) -> Optional[str]:
        # id 522 code 17, once per toolhead as the power goes: "Power loss
        # info saved", "mcu: Power loss triggered" (seen on a U1, 2.2.0).
        # Reported as power_loss when the printer starts again.
        if excep.get("id") == 522 and excep.get("code") == 17 and \
                "power loss" in str(excep.get("message") or "").lower():
            # (for the log: English)
            return "power loss, reported when the printer is back"
        return None

    def own_addresses(self) -> List[Dict[str, str]]:
        """Every IPv4 address the U1 has (ip -json -4 address), Tailscale's
        and Ethernet's too: Moonraker's list on the U1 holds only wlan0.
        Only with pushraker on the printer (the component asks only
        then)."""
        import json
        import subprocess
        from pushraker import lowprio
        try:
            r = subprocess.run(["ip", "-json", "-4", "address"],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=5,
                               preexec_fn=lowprio.preexec)
            data = json.loads(r.stdout.decode() or "[]")
        except (OSError, ValueError, subprocess.SubprocessError):
            return []
        out = []
        for iface in data if isinstance(data, list) else []:
            name = str(iface.get("ifname") or "")
            if not name or name == "lo":
                continue
            for a in iface.get("addr_info") or []:
                ip = str(a.get("local") or "")
                if ip and not ip.startswith(("127.", "169.254.")):
                    out.append({"name": name, "address": ip})
        return out

    def light_requests(self, name: str, colors: List[Any]
                       ) -> List[Tuple[str, Dict[str, Any]]]:
        led = name.partition(" ")[2]
        return [("/printer/control/led", dict(
            zip(("red", "green", "blue", "white"), c), led=led, index=i + 1,
            transmit=1, SYNC=0)) for i, c in enumerate(colors)]

    def hint(self, obj: str) -> Optional[str]:
        return self.HINTS.get(obj)

    def filament_extruder(self, index: int, ctx: Dict[str, Any]
                          ) -> Optional[int]:
        # The toolhead map chosen on the screen at print start
        emap = list((ctx.get("ptc") or {}).get("extruder_map_table")
                    or ctx.get("map") or [])
        if index < len(emap) and isinstance(emap[index], int):
            return emap[index]
        return index if index < 4 else None

    def extruder_values(self, ch: int, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """print_task_config keeps the filament of each toolhead (read by
        its RFID tag, or set on the screen); multiACE's head_source says
        which slot feeds it."""
        ptc = ctx.get("ptc") or {}

        def field(key: str) -> Optional[str]:
            v = list(ptc.get(key) or [])
            val = str(v[ch]).strip() if 0 <= ch < len(v) else ""
            return val if val and val.upper() != "NONE" else None
        exist = list(ptc.get("filament_exist") or [])
        loaded = bool(exist[ch]) if 0 <= ch < len(exist) else None
        out: Dict[str, Any] = {}
        if loaded is not False:
            material, vendor = field("filament_type"), field("filament_vendor")
            sub = field("filament_sub_type")
            rgba = field("filament_color_rgba")
            if material or vendor:
                out["filament"] = {
                    "name": " ".join(x for x in (vendor, material, sub) if x),
                    "material": material, "vendor": vendor,
                    "color": f"#{rgba[:6].upper()}" if rgba else None}
            ids = list(ptc.get("filament_spool_id") or [])
            if 0 <= ch < len(ids) and ids[ch]:
                out["spool_id"] = ids[ch]
        src = ((ctx.get("ace") or {}).get("head_source") or {}).get(str(ch))
        if isinstance(src, dict) and src.get("ace_index") is not None \
                and src.get("slot") is not None:
            out["slot"] = T("snapmaker_u1.ace_slot", "ACE {ace} slot {slot}",
                            ace=int(src["ace_index"]) + 1,
                            slot=int(src["slot"]) + 1)
        return out

    def extruder_catalogue(self, obj: str, spoolman: bool
                           ) -> List[Dict[str, Any]]:
        from pushraker import templating as tp
        fil = [tp.node("name", token=f"{obj}.filament.name"),
               tp.node("material", token=f"{obj}.filament.material"),
               tp.node("vendor", token=f"{obj}.filament.vendor"),
               tp.node("color", token=f"{obj}.filament.color")]
        if spoolman:
            fil.append(tp.node(
                "grams_left", info=T("snapmaker_u1.obj.grams_left",
                                     "Left on the spool (Spoolman)."),
                token=f"{obj}.filament.grams_left",
                formats=tp.format_options(640.0)))
            fil.append(tp.node(
                "grams_full", info=T(
                    "snapmaker_u1.obj.grams_full", "The spool's full "
                    "weight: 1000 for a 1 kg spool (Spoolman)."),
                token=f"{obj}.filament.grams_full",
                formats=tp.format_options(1000.0)))
            fil.append(tp.node(
                "percent_left", info=T(
                    "snapmaker_u1.obj.percent_left", "0 to 100: grams_left "
                    "of grams_full; none when the full weight isn't known "
                    "(Spoolman)."),
                token=f"{obj}.filament.percent_left",
                formats=tp.format_options(64.0)))
        out = [tp.node("filament",
                       hint=T("snapmaker_u1.hint.current", "current"),
                       info=T("snapmaker_u1.obj.filament", "The filament in "
                              "this toolhead, as set on the printer. "
                              "Generated by Pushraker."), children=fil)]
        if "ace" in self.objects:
            out.append(tp.node("slot", hint="multiACE",
                               info=T("snapmaker_u1.obj.slot", "The slot "
                                      "feeding this toolhead. Generated by "
                                      "Pushraker."),
                               token=f"{obj}.slot"))
        return out

    def fan_catalogue(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        from pushraker import templating as tp
        if "purifier" not in self.objects:
            return []
        st = state.get("purifier") or {}
        ex = (st.get("exhaust_fan") or {}).get("speed")
        inner = (st.get("inner_fan") or {}).get("speed")
        speed = ""
        return [tp.node("purifier", hint=T(
                "snapmaker_u1.hint.purifier", "exhaust and inner fans"),
                children=[
            tp.node("exhaust_fan", children=[tp.node(
                "speed", info=speed, token="purifier.exhaust_fan.speed",
                formats=tp.format_options(ex if ex is not None else 0.4,
                                          True))]),
            tp.node("inner_fan", children=[tp.node(
                "speed", info=speed, token="purifier.inner_fan.speed",
                formats=tp.format_options(inner if inner is not None
                                          else 1.0, True))]),
            tp.node("inner_fan_rpm", token="purifier.inner_fan_rpm"),
        ])]

    def left_seconds(self, method: str, ctx: Dict[str, Any]) -> Optional[float]:
        if method == "snapmaker" and ctx.get("estimated", 0) > 0:
            return ctx["estimated"] * (1. - ctx.get("sd_progress", 0.))
        return None

PRINTER = SnapmakerU1
