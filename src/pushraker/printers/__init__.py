# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What differs between printers.

The component works on any Moonraker printer from Klipper's standard
objects (print_stats, virtual_sdcard, exclude_object, idle_timeout, the
heater_generic and tmc objects): that's Printer, below. Everything beyond
that is a harness, a Printer subclass in the repository's harnesses/<id>/
(the Snapmaker U1, Creality), downloaded and loaded when a printer needs
it (pushraker.extensions), and chosen from the printer's object list at
Klipper's ready. Extra hardware and firmware add-ons (AFC, power-loss
recovery on Zmod, Kiln OS, the FLSUN T1) are plugins, in plugins/<id>/,
used from here through extensions.module(). A printer's specifics go in its
harness, not in the component.
"""

from __future__ import annotations
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .. import dryers, extensions, preprint

log = logging.getLogger(__name__)


class Frame(bytes):
    """A JPEG from snapshot() that was taken earlier, not just now:
    `taken` is when (time.time()). The notification then says how old it
    is, when it's old."""
    taken: Optional[float] = None

    def __new__(cls, data: bytes, taken: Optional[float]) -> "Frame":
        obj = super().__new__(cls, data)
        obj.taken = taken
        return obj


RX_ERROR_JSON = re.compile(r'\{"code"\s*:\s*"(key\d+)"?\s*,\s*"msg"\s*:\s*"'
                           r'((?:[^"\\]|\\.)*)"')
RX_ERROR_INFO = re.compile(r"error_info:(\S+)\s+(\S.*?)\s*$")


class Printer:
    """A plain Moonraker printer."""
    name = "generic"
    # A Klipper printer (False: another kind, Bambu Lab's, through its own
    # connector: no macros, Klipper console, Mainsail link or HelixScreen)
    klipper = True
    # Whether camera servers that Moonraker doesn't list are looked for on
    # the printer (discover.py), and on which ports its web pages are (None:
    # the usual ones). A printer with a program of its own on those ports is
    # left alone
    finds_cameras = True
    web_ports: Optional[Tuple[int, ...]] = None
    # What people with this printer call an MMU, in what the page shows
    mmu_word = "MMU"
    # The harness's id (set when it's loaded; values_map's profile key)
    key = "generic"
    # Standalone (pushraker on another machine): the printer's address,
    # for a harness that reaches its hardware over the network instead
    # of the printer's own disk; None on the printer itself
    remote_host: Optional[str] = None
    # The printer maker's page of error codes: the Error page button
    # (Buttons/links) where error_page() has none for the fault's code
    error_index_url = ""

    def error_page(self, code: str) -> str:
        """The maker's page for one fault code ("" when it has none: the
        error_index_url is linked)."""
        return ""

    # The maker's own page about looking after this printer (greasing,
    # belts, screws): the Maintenance guide button of Maintenance due.
    # Where the models' pages differ: {model, as model() names it: its
    # page}; a model that isn't in it has maintenance_url
    maintenance_url = ""
    maintenance_urls: Dict[str, str] = {}

    # A printer whose faults have codes a user meets (in a notification,
    # on its screen): one as an example, as a notification writes it, and
    # what a code looks like once only its letters and digits are left,
    # upper case (a regular expression; pushraker.mute.code_key). With
    # an example, the printer's General tab has Mute error codes.
    fault_code_example = ""
    fault_code_pattern = ""

    # The maker's app as UI link choices: [{"menu": Fill in's entry,
    # "button": the notification button's name, "url", "default": the
    # UI link a new printer starts with}] (Bambu Handy)
    app_urls: Tuple[Dict[str, str], ...] = ()
    # Minutes the printer usually spends preparing before it prints
    # (heating, homing, the default calibrations): added to the ETA until
    # printing begins, and the ETA is then shown as approximate. A rough
    # figure: it changes with the macros and the calibrations chosen.
    # 0: not known.
    prep_minutes = 0
    # The same for a print the maker's own program prepared before it
    # started (preprint_before): what is left then
    prep_minutes_after = 0
    # Minutes each pre-print calibration chosen for the job adds to that
    # (keyed as preprint_calibrations; one with a toolhead in
    # preprint_codes counts once per toolhead it runs on), measured from
    # the printer's console history (porting guide § Pre-print timings).
    # The sum gets 10% more, rounded to the minute: an estimate ("~").
    prep_steps: Dict[str, float] = {}
    # Each pre-print calibration's id in templates (job.preprint.<id>),
    # keyed as preprint_calibrations: bed_levelling, flow_calibration,
    # input_shaping, or a new id for a calibration no other printer has
    preprint_ids: Dict[str, str] = {}
    # The printer's model as people know it ("Snapmaker U1"), for backups'
    # "from"; empty: the profile's name stands in
    model_name = ""
    # Moonraker event carrying the printer's coded faults (None: only
    # print_stats and Klipper shutdowns report faults)
    exception_event: Optional[str] = None
    # Where the printer's own texts for fault codes are (json, "<id>-
    # <index>-<code>": "<title>_<details>")
    exception_text_paths: Sequence[str] = ()
    # The exception manager module id of filament runouts (see the U1)
    runout_exception_id: Optional[int] = None
    # The modules whose faults, while a runout is being refilled from a
    # backup spool, say that the refill failed (toolheads, feeders); and
    # machine_state_manager's action_code while the printer refills
    refill_fault_ids: Tuple[int, ...] = ()
    action_refilling: Optional[int] = None
    # machine_state_manager.main_state values of the touchscreen
    # calibrations, and the states that mean idle and abnormal
    calibrations: Dict[int, str] = {}
    msm_idle = 0
    msm_abnormal = 7
    # The states that are no calibration (printing, a firmware upgrade,
    # loads and unloads). A printer that names them gets every other state
    # reported as a calibration, by name where `calibrations` has one
    # (a calibration its maker adds later still comes through)
    msm_other: Tuple[int, ...] = ()
    # action_code values of the steps that wait for a person: the toolhead
    # to brush, by number
    manual_clean: Dict[int, int] = {}
    # The chamber temperature sensor's object name, and whether the
    # printer's own chamber wait (purifier) exists
    chamber_sensor: str = ""
    # The toolheads as the printer itself names them, by number from 0
    # (extruder, extruder1...): ("Right nozzle", "Left nozzle") on a Bambu
    # Lab H2D. Shown wherever a toolhead is named, and in templates as
    # printer.extruder1.label, extruders.current.label, extruders.labels.
    # () : "Toolhead 1", "Toolhead 2"...
    toolhead_labels: Tuple[str, ...] = ()
    action_preheat_chamber: Optional[int] = None
    # Power-loss recovery: where the interrupted print's record is kept
    power_loss_env_paths: Sequence[str] = ()
    # Without that: the firmware's own print recovery, found at Klippy
    # ready (find_recovery; the harness's recovery_kind), or "" for none
    recovery = ""
    # How each of the harness's recoveries is resumed (the notification
    # says it)
    RESUME: Dict[str, str] = {}
    # The extruder objects, in toolhead order (nozzle checks for refills)
    extruders: List[str] = ["extruder"]
    # The printer's own toolhead map and refill (print_task_config): with
    # it, runouts can be refilled from another toolhead
    toolhead_map = False
    # Pre-print calibrations a print job can be started with (chosen on
    # the printer when the job starts): the flag in print_task_config ->
    # its name; and the action_code values (machine_state_manager) while
    # each runs, -> (the flag, the toolhead index for per-toolhead ones,
    # else None). Empty: the printer has none (no line, no checkbox)
    preprint_calibrations: Dict[str, str] = {}
    preprint_codes: Dict[int, Tuple[str, Optional[int]]] = {}
    # The print-end snapshot lift keeps Z at or below this; 0 means 5 mm
    # under the printer's axis maximum (the macro file reads it)
    lift_ceiling = 0
    # Notification rows that need something this printer doesn't have
    # (the page leaves them out): touchscreen calibrations, the toolhead
    # map's filament sensing and refills, an MMU, power-loss recovery,
    # coded warnings
    # Rows it couldn't send in 0.5.0b2 and before: off in those versions'
    # settings, and nobody's choice
    rows_newly: Sequence[str] = ()
    rows_unavailable: Sequence[str] = ("calibration", "filament_change",
                                       "spool_switch", "slot_empty",
                                       "power_loss", "warning",
                                       "preprint_done")
    # Notification data (templating.py): objects of this printer's own
    # that the picker shouldn't list (typed tokens still work), beyond
    # Klipper's internals
    hidden_objects: Sequence[str] = ()
    # Time-left methods of this printer's own (id -> (label, help); see
    # component.TIME_METHODS for the generic ones and left_seconds for the
    # computing), and the method this printer defaults to: the one on its
    # own screen, even where another is more accurate
    time_methods: Dict[str, Tuple[str, str]] = {}
    time_default = "blend"
    # One short line under the choices: which method was the most accurate
    # on this printer. Only from many prints measured on this very model
    # (docs/porting-guide.md, 4.4.1); "": no line
    time_note = ""
    # The light over the print, for "Turn on light for pictures"
    # (pushraker.lights): its object, as this printer has it. Only a harness
    # says so, never a name that sounds like one: the Creality Hi has a pin
    # called LED that isn't its light. "": the setting isn't shown.
    #   "led cavity_led"         (neopixel, dotstar...) by SET_LED
    #   "output_pin caselight"   by SET_PIN
    #   any other object with a "value", 1 on and 0 off: by light_gcode
    picture_light = ""
    # Its firmware can have requests of its own (light_requests), which
    # don't wait for the G-code Klipper is running, as SET_LED does:
    # Pushraker looks whether the first one's address is there
    light_direct = False
    # A printer without Klipper: its connector's client sets the light
    # (client.set_light), which waits for nothing the printer is running,
    # and says how it is: an object of picture_light's name, with
    # "color_data" or "value", or client.read_light, asked when needed
    light_by_client = False
    # The light isn't Klipper's (another program on the printer has it):
    # the harness reads and sets it (light_read, light_set)
    light_by_harness = False

    # How Klipper is restarted so that it reads its settings again (new
    # macros): RESTART, which leaves the boards alone, unless the printer
    # can't home after one: then "printer.firmware_restart"
    restart_call = "printer.restart"

    # What Klipper says in the console ("!! ...") when a print is being
    # canceled, on a firmware that pauses the print for a moment first: that
    # is no pause to tell of
    cancel_errors: Sequence[str] = ()

    # printer.cfg includes Pushraker's files by their plain names, not by a
    # pattern: for a printer whose Klipper can't save its configuration
    # with a pattern in it (macros.INCLUDE_PLAIN)
    plain_include = False

    def error_words(self, text: str) -> str:
        """The printer's own error text as people should read it, on a
        printer that wraps it in something else. Creality's Klipper, on
        every printer of theirs (the K1s and the Ender-3 V3 KE have no
        harness): {"code": "key22", "msg": "No trigger on y after full
        movement", "values": ["y"]}, now and then with a quote missing."""
        m = RX_ERROR_JSON.match(text.strip())
        if not m or not m.group(2).strip():
            return text
        # (its first line, the code after it: a shutdown has advice below)
        lines = m.group(2).replace("\\n", "\n").strip().split("\n")
        lines[0] = f"{lines[0].strip()} ({m.group(1)})"
        return "\n".join(lines)

    def shutdown_said(self, line: str) -> str:
        """Why Klipper shuts down, from a console line just before
        "Klipper state: Shutdown"; "" for any other line. FLSUN's Klipper
        (rotate_logger.py): "error_info:00-00-004  Lost communication
        with MCU 'mcu'"."""
        m = RX_ERROR_INFO.match(line)
        return f"{m.group(2)} ({m.group(1)})" if m else ""

    def preprint_console(self, line: str) -> None:
        """Each line of the printer's console, on a printer whose
        preparation is watched (generic_preprint), also while it is idle."""

    def preprint_before(self) -> Optional[List[Tuple[str, float]]]:
        """Asked once, as a print starts: the calibrations the maker's own
        program ran for it before it started, each with its seconds
        ([(preprint.BED_MESH, 44.)]; [] when it ran none). None: the print
        wasn't prepared like that, so preprint_ahead is asked."""
        return None

    # The maker's own G-code commands that certainly run a calibration, for
    # the reading of the start macro (pushraker.startmacro): {"G29.0":
    # preprint.BED_MESH}. One that only checks whether it has to isn't one
    preprint_commands: Dict[str, str] = {}
    # The steps preprint.py knows (preprint.BED_MESH, Z_TILT, GANTRY) that are
    # part of homing on this printer, so no calibration: neither listed when
    # the print starts nor told when it is prepared
    preprint_homing: Sequence[str] = ()
    # What the printer is going to do before the print can change (or only
    # be known) after Print started's place was taken: preprint_ahead is
    # asked again with each update until layer 1 (Bambu Lab's stages)
    preprint_follow = False

    def preprint_known(self, status: Dict[str, Dict[str, Any]]
                       ) -> Dict[str, Dict[str, Any]]:
        """What the start macro reads that it also changes itself, as it
        was when the print that starts now began, where the harness knows
        it: {"gcode_macro START_PRINT": {"prepare": 0}}."""
        return {}

    def preprint_ahead(self, status: Dict[str, Dict[str, Any]]
                       ) -> List[str]:
        """The calibrations the print that starts now will run, where the
        harness can tell and Pushraker couldn't read the start macro
        (pushraker.startmacro): preprint.BED_MESH, Z_TILT, GANTRY, or a
        name in words. For Print started; what ran is watched all the same
        (generic_preprint)."""
        return []

    def light(self) -> str:
        """The light's object ("led cavity_led"), "" when there is none."""
        if self.light_by_harness:
            return self.picture_light
        if not (self.klipper or self.light_by_client):
            return ""
        return self.picture_light if self.picture_light in self.objects \
            else ""

    def light_gcode(self, name: str, on: bool) -> str:
        """The G-code that turns a light with a "value" on or off."""
        return ""

    async def light_read(self) -> Optional[bool]:
        """With light_by_harness: whether the light is on; None: this
        printer doesn't say. Never blocks the event loop. Raises when it
        can't be asked: the light is then left alone for a while."""
        return None

    async def light_set(self, on: bool) -> None:
        """With light_by_harness: turn it on or off. Done once the printer
        says that it is so; raises asyncio.TimeoutError when it doesn't
        answer (it may still do it), anything else when it refuses."""
        raise NotImplementedError

    def light_requests(self, name: str, colors: List[Tuple[
            float, float, float, float]]) -> List[Tuple[str, Dict[str, Any]]]:
        """With light_direct: the requests to Moonraker, (path, JSON), that
        set each LED's red, green, blue and white (0 to 1)."""
        return []

    # Status fields adjust_status reads, subscribed and queried with the
    # component's ({object: [fields]}); Klipper leaves out the fields an
    # object doesn't have. virtual_sdcard's layer and layer_count: Creality's
    # Klipper fork (the Hi, confirmed; the K1 family probably, unconfirmed)
    # counts layers there instead of in print_stats.info
    status_fields: Dict[str, List[str]] = {
        "virtual_sdcard": ["layer", "layer_count"]}
    # The printer's own web page (its web UI), for the UI link: a URL
    # with "{host}" for the printer's address as the browser reaches it
    # ("http://{host}:4408/"), and what to call it on the page. "": none
    # declared, the web pages found on the machine are offered instead
    # (pushraker.discover.web_pages)
    web_page = ""
    web_page_name = ""
    # Why this printer's own camera picture can be old (snapshot() giving a
    # Frame taken earlier): the end of the text's "Camera image from 74 s
    # ago: ..." line; "" says only how old
    frame_note = ""

    def __init__(self, objects: Sequence[str]) -> None:
        self.objects = list(objects)
        # X and Y stepper drivers that report their own temperature
        # (TMC2240 and TMC5160 have an ADC; others only report a flag);
        # on a delta, the A, B and C towers' drivers
        self.drivers: Dict[str, str] = {
            o: o.rsplit("_", 1)[-1].upper() for o in self.objects
            if o.startswith(("tmc2240 ", "tmc5160 "))
            and o.endswith(("stepper_x", "stepper_y", "stepper_a",
                            "stepper_b", "stepper_c"))}
        self.extruders = [e for e in ("extruder", "extruder1", "extruder2",
                                      "extruder3", "extruder4", "extruder5")
                          if e in self.objects] or ["extruder"]
        # Whether print_stats.info comes from the slicer (SET_PRINT_STATS_
        # INFO; Klipper only sets current_layer together with total_layer)
        self._slicer_layers = False
        # Pre-print calibrations from stock Klipper (pushraker.preprint),
        # for a profile without detection of its own: bed mesh, Z tilt,
        # gantry level, as far as the printer has them
        self.generic_preprint = not self.preprint_calibrations and \
            preprint.available(self.objects)
        if self.generic_preprint:
            fields = dict(self.status_fields)
            for obj, f in preprint.STATUS_FIELDS.items():
                if obj in self.objects:
                    fields[obj] = list(dict.fromkeys(
                        list(fields.get(obj, [])) + f))
            self.status_fields = fields
            self.rows_unavailable = tuple(
                r for r in self.rows_unavailable if r != "preprint_done")
        # A harness that knows its firmware's own print recovery: Power loss
        # recovery is there, also before the printer was reached, until the
        # printer says that it has none (find_recovery)
        if self.RESUME:
            self.rows_unavailable = tuple(
                r for r in self.rows_unavailable if r != "power_loss")
        # AFC (plugins/afc): loads and unloads, backup lanes (infinite
        # spool). With a toolhead map of its own (the U1) only the backup
        # lanes: its feeders tell loads and unloads, and its map which
        # spool is on which toolhead
        afc = extensions.active("afc", self.objects)
        self.afc_mod = afc
        self.afc_lanes = afc.lanes(self.objects) if afc else []
        self.afc = afc.Tracker(self.afc_lanes) if self.afc_lanes else None
        if self.afc_lanes:
            fields = dict(self.status_fields)
            for obj, f in afc.status_fields(self.afc_lanes).items():
                fields[obj] = list(dict.fromkeys(
                    list(fields.get(obj, [])) + f))
            self.status_fields = fields
            self.rows_unavailable = tuple(
                r for r in self.rows_unavailable if r not in afc.ROWS)
        # MMUs (plugins with mmu_units: multiACE, AFC, Happy Hare): their
        # objects subscribed, for mmu.* and event.mmu (pushraker.mmu)
        self.mmu_mods: List[Any] = []
        # ...the ones that say which tool is loaded
        self.mmu_fed: Set[str] = set()
        for ext_id in extensions.REGISTRY.plugin_ids():
            mod = extensions.active(ext_id, self.objects)
            if mod is None or not hasattr(mod, "mmu_units"):
                continue
            # (one that fails is left out: without a printer nothing is
            # watched, and no notification is ever sent)
            try:
                wants = dict(mod.mmu_fields(self.objects) or {})
                fields = dict(self.status_fields)
                for obj, f in wants.items():
                    if f is None or fields.get(obj, []) is None:
                        fields[obj] = None
                    else:
                        fields[obj] = list(dict.fromkeys(
                            list(fields.get(obj, [])) + list(f)))
            except Exception:
                log.exception("[pushraker] the %s plugin failed, and is "
                              "left out", ext_id)
                continue
            self.mmu_mods.append(mod)
            if hasattr(mod, "tool_spools"):
                self.mmu_fed |= set(wants)
            self.status_fields = fields
        # Not enough filament, Spool running low: with several toolheads
        # and no toolhead map, only where an MMU's software says which
        # spool is on which (its plugin's tool_spools); Moonraker has one
        # active spool
        if self.klipper and not self.toolhead_map and \
                len(self.extruders) > 1 and not any(
                    hasattr(m, "tool_spools") for m in self.mmu_mods):
            self.rows_unavailable = tuple(self.rows_unavailable) + tuple(
                r for r in ("filament_short", "filament_low")
                if r not in self.rows_unavailable)
        # Spool in MMU ran out: multiACE's (plugins/ace), so only with it
        if self.ace_mod is None and \
                "slot_empty" not in self.rows_unavailable:
            self.rows_unavailable = tuple(self.rows_unavailable) + (
                "slot_empty",)
        # Filament change started / complete, and its loads and unloads:
        # an MMU plugin that reports them (Happy Hare)
        if not any(getattr(m, "FILAMENT_CHANGES", False)
                   for m in self.mmu_mods):
            if "mmu_change" not in self.rows_unavailable:
                self.rows_unavailable = tuple(self.rows_unavailable) + (
                    "mmu_change",)
        else:
            self.rows_unavailable = tuple(
                r for r in self.rows_unavailable if r != "filament_change")
        # MMU humidity high: only where one measures it
        if self.humidity_object not in self.objects:
            self.rows_unavailable = tuple(self.rows_unavailable) + (
                "mmu_humid",)
        # A filament dryer (pushraker.dryers): only the rows one can give
        dry = dryers.rows(dryers.find(self.objects) + dryers.own(self))
        self.rows_unavailable = tuple(self.rows_unavailable) + tuple(
            r for r in dryers.DRYER_ROWS
            if r not in dry and r not in self.rows_unavailable)

    @property
    def ace_mod(self) -> Any:
        """multiACE's plugin (plugins/ace), when this printer has one."""
        return next((m for m in getattr(self, "mmu_mods", [])
                     if getattr(m, "MMU_TYPE", "") == "ace"), None)

    def mmu_units(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Every MMU on this printer, in the shared shape (pushraker.mmu)."""
        out: List[Dict[str, Any]] = []
        for mod in self.mmu_mods:
            try:
                out += mod.mmu_units(status, self.objects)
            except Exception:
                continue
        return out

    # What the printer itself knows of its spools, for Not enough filament
    # and Spool running low without Spoolman (a Bambu Lab printer's AMS):
    # a method, own_spools(status) -> [spool], each
    #   {"key": the slot as a number, "id": the spool's own name ("": none),
    #    "mmu", "unit", "slot": where, as mmu_units has it,
    #    "nozzle": the extruder it feeds (0, 1; None: not known),
    #    "tools": [the slicer's filaments this print takes from it],
    #    "active": in use by this print now,
    #    "left", "full": grams (None: not known, and never a warning),
    #    "exact": good enough to compare with what a print needs, give or
    #    take "tolerance" (a share: .05),
    #    "vendor", "name", "color", "colors",
    #    "refill": the printer goes on from another spool by itself (None:
    #    not known), "backups": [the keys of those]}
    # None: it knows nothing.
    own_spools: Any = None

    # How damp it is in an MMU's units, for MMU humidity high: the object
    # that is there when one measures it, and mmu_humidity(status) ->
    # [{"id", "name" ("AMS 1"), "humidity" (%, or None), "level" (what its
    # screen shows without a percentage: "C"), "damp" (by the level: True;
    # False: well below; None: between), "drying"}]
    humidity_object = ""

    def mmu_humidity(self, status: Dict[str, Any]) -> List[Dict[str, Any]]:
        return []

    def own_dryers(self) -> List[Any]:
        """The filament dryers that are the printer's own (an MMU that
        dries), by self.objects: adapters as pushraker.dryers.find has
        them. For the Dryer notifications."""
        return []

    def spool_notes(self, status: Dict[str, Any]) -> Dict[str, str]:
        """With own_spools: what each of the two notifications needs, for
        its row on the page ({"filament_low": a few words,
        "filament_low.tip": its ?}). {}: nothing here that knows its spools
        (no AMS), and the two aren't offered."""
        return {}

    def has(self, obj: str) -> bool:
        return obj in self.objects

    # Happy Hare (an MMU): its dryer heaters (mmu_machine's filament_heater
    # for each unit, found by find_mmu at Klippy ready) and its own filament
    # sensors are neither the chamber's heater nor the printer's runout
    # sensor
    mmu_heaters: Tuple[str, ...] = ()
    # What mmu_machine said then
    mmu_setup: Dict[str, Any] = {}
    MMU_SENSORS = ("mmu_", "filament_tension", "filament_compression")

    async def find_mmu(self, query: Any) -> None:
        if "mmu_machine" not in self.objects:
            return
        try:
            st = (await query({"mmu_machine": None})).get("mmu_machine") or {}
        except Exception:
            return
        # (one for the unit, or one for each gate)
        self.mmu_heaters = tuple(sorted({
            str(h) for k, v in st.items()
            if k.startswith("unit_") and isinstance(v, dict)
            for h in [v.get("filament_heater"),
                      *(v.get("filament_heaters") or ())] if h}))
        self.mmu_setup = {"mmu_machine": st}

    def find_dryers(self) -> List[Any]:
        """The printer's dryers (pushraker.dryers), once find_mmu has asked:
        their rows are then there too."""
        found = dryers.find(self.objects, self.mmu_setup) + dryers.own(self)
        there = dryers.rows(found)
        self.rows_unavailable = tuple(
            r for r in self.rows_unavailable if r not in there)
        return found

    def chamber_heaters(self) -> List[str]:
        """The heaters that set a chamber target (M141/M191): every
        heater_generic but an MMU's dryers (AFC has them by their names
        only: Vivid_1_dryer)."""
        return [o for o in self.objects if o.startswith("heater_generic ")
                and o not in self.mmu_heaters
                and ("dryer" not in o.lower() or "chamber" in o.lower())]

    def chamber_object(self) -> str:
        """The object with the chamber's temperature: the harness's sensor
        (also before the printer has said what it has), else one named for
        a chamber; "" for none."""
        if self.chamber_sensor and (not self.objects
                                    or self.chamber_sensor in self.objects):
            return self.chamber_sensor
        return next((o for kind in ("temperature_sensor ", "heater_generic ",
                                    "temperature_fan ")
                     for o in self.objects if o.startswith(kind)
                     and re.search(r"chamber|cavity|enclosure", o, re.I)
                     and o not in self.mmu_heaters
                     and o not in self.hidden_objects), "")

    def runout_sensors(self) -> List[str]:
        """The printer's filament sensors: with Happy Hare, not its own
        (gates, buffer, tension)."""
        hh = "mmu" in self.objects
        return [o for o in self.objects if o.startswith(
            ("filament_switch_sensor ", "filament_motion_sensor "))
            and not (hh and o.split(" ", 1)[1].startswith(self.MMU_SENSORS))]

    async def recovery_kind(self, query: Any) -> str:
        """A harness whose firmware keeps its own record of the print job
        a power cut interrupted says which it has here (a name of its own,
        a key of RESUME), or "" for none. `query`: Klipper objects -> their
        status (async)."""
        return ""

    def went_on(self, print_stats: Dict[str, Any]) -> bool:
        """Whether the print job that starts now is the one a power cut
        interrupted, gone on with as a new job (print_stats as the job
        starts): "resumed after power loss" then, not "started". A harness
        with recovery_kind says so where its firmware shows it."""
        return False

    async def find_recovery(self, query: Any) -> None:
        """A profile without power_loss_env_paths: whether the firmware
        keeps a record of the interrupted print job (recovery_kind: the
        Flashforge and FLSUN T1 harnesses), which makes the Power loss
        recovery row available."""
        if self.power_loss_env_paths:
            return

        async def asked(objects: Dict[str, Any]) -> Any:
            got = await query(objects)
            if not got:         # (what Pushraker makes of no answer)
                raise ConnectionError("no answer")
            return got
        try:
            self.recovery = await self.recovery_kind(asked)
        except Exception:
            self.recovery = ""
            return              # (not reached: not known)
        if self.recovery:
            self.rows_unavailable = tuple(
                r for r in self.rows_unavailable if r != "power_loss")
        elif "power_loss" not in self.rows_unavailable:
            self.rows_unavailable = tuple(self.rows_unavailable) + (
                "power_loss",)

    async def interrupted_print(self, query: Any
                                ) -> Optional[Dict[str, Any]]:
        """The print job the last power cut interrupted, from the
        firmware's record (the harness's): {"file", "z", "duration",
        "resume"}, or None."""
        return None

    def recovery_resume(self) -> str:
        """How the firmware's recovery resumes a print (the notification
        says it), or ""."""
        if not self.recovery and len(self.RESUME) == 1:
            # (the only one it can be: the printer wasn't reached yet)
            return next(iter(self.RESUME.values()))
        return self.RESUME.get(self.recovery, "")

    def own_addresses(self) -> List[Dict[str, str]]:
        """With pushraker on the printer: network addresses the printer
        has that Moonraker leaves out of its list (it lists only Ethernet
        adapters that say they're up, so never Tailscale), as [{"name":
        interface, "address": IPv4}], for the UI link's Fill in.
        Blocking (called in a thread). None on a plain printer."""
        return []

    def cameras(self) -> Dict[str, Dict[str, str]]:
        """The printer's own cameras that neither Moonraker nor the
        generic discovery (pushraker.discover) can find: {name:
        {"snapshot": a URL giving a JPEG, "stream": the live view's path
        or URL}}. None on a plain printer."""
        return {}

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        """A JPEG from one of this printer's own cameras ("printer:<name>"
        addresses from cameras()), or why there's none. `ctx`: "state"
        (print_stats.state), "since_end" (seconds since a print ended, or
        None). Blocking: called in a thread. A picture taken earlier
        comes as a Frame, with when."""
        return None, "this printer has no camera of its own"

    async def find_model(self, query: Any) -> None:
        """At connect: the model from Klipper's settings, where the
        harness's manifest says how (extensions.model_by_config)."""
        man = extensions.REGISTRY.manifest(self.key) or {}
        if not man.get("model_by"):
            return
        try:
            st = (await query({"configfile": ["settings"]})) or {}
        except Exception:
            return
        model = extensions.model_by_config(
            man, (st.get("configfile") or {}).get("settings"))
        if model:
            self.model_name = model

    def model(self, hostname: str = "") -> str:
        """The most specific model name known (`hostname`: Klipper's,
        from printer.info)."""
        return self.model_name or self.name

    def missing_rows(self) -> Set[str]:
        """Rows for hardware this printer doesn't have, from Klipper's
        objects at Klippy ready (one added later shows after a restart):
        left off the page whatever their setting, which stays as saved.
        One table for every printer; empty before Klipper is known."""
        # No Klipper (Bambu Lab): nothing reports a boot or a restart
        no_klipper = set() if getattr(self, "klipper", True) else {
            "printer_on", "klipper_restart"}
        o = self.objects
        if not o:
            return no_klipper
        chamber = bool(self.chamber_heaters()) or \
            "purifier" in o or "dragonbreath" in o
        needs = {
            # a chamber target: any heater_generic (M141/M191), Snapmaker's
            # chamber wait (its purifier), a DragonBreath
            "chamber_waiting": chamber,
            "chamber_reached": chamber,
            "chamber_fault": chamber,
            # X/Y (or delta A/B/C) drivers that report their own temperature
            "driver_hot": bool(self.drivers),
            "bed_cooled": "heater_bed" in o,
        }
        return {rid for rid, ok in needs.items() if not ok} | no_klipper

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        """Whether this is the printer behind an object list."""
        return False

    # -- notification data (templating.py) --

    def hint(self, obj: str) -> Optional[str]:
        """A few words shown next to one of this printer's objects in the
        picker ("cavity"); the object keeps its Klipper name."""
        return None

    def filament_extruder(self, index: int, ctx: Dict[str, Any]
                          ) -> Optional[int]:
        """The extruder (0 = extruder, 1 = extruder1...) that prints the
        slicer's filament `index` (0 = the slicer's filament 1): T<n> on a
        plain printer; a printer with a toolhead map looks it up."""
        return index

    def extruder_values(self, ch: int, ctx: Dict[str, Any]) -> Dict[str, Any]:
        """What pushraker adds to extruder <ch>: {"filament": {"name",
        "material", "vendor", "color"} of the filament loaded, "slot": the
        MMU slot feeding it, "spool_id": its Spoolman spool}. `ctx`:
        status (the component's subscribed objects), ptc, map, ace. Empty
        when the printer doesn't know."""
        return {}

    def extruder_catalogue(self, obj: str, spoolman: bool
                           ) -> List[Dict[str, Any]]:
        """Picker entries for what extruder_values gives (templating.node
        trees under the extruder `obj`); none on a plain printer."""
        return []

    def fan_catalogue(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Picker entries for fans of this printer's own objects (the
        objects' current status in `state`)."""
        return []

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        """Fill in a standard value the printer keeps somewhere else (in
        place, in `status`: the component's merged status), after each
        update `data` is merged. The values the notifications show stay
        the standard ones; only where they come from differs.

        Layers: Creality's Klipper fork counts them in virtual_sdcard
        (`layer`: +1 at each layer marker in the file, ";LAYER_CHANGE" and
        the like, the first at the start of layer 1, 0 before it and while
        idle, restored after a power-loss resume; `layer_count`: the file's
        layer count, set when the print starts; both zeroed when the print
        ends, is cancelled or fails), and Creality Print doesn't write
        SET_PRINT_STATS_INFO, so print_stats.info stays empty. Wherever
        those fields exist they are copied into print_stats.info, unless a
        slicer did write SET_PRINT_STATS_INFO: that one wins."""
        ps = status.get("print_stats")
        if ps is None:
            return
        new_info = (data.get("print_stats") or {}).get("info")
        if isinstance(new_info, dict):
            self._slicer_layers = new_info.get("total_layer") is not None
        if self._slicer_layers:
            return
        vsd = status.get("virtual_sdcard") or {}
        if "layer" not in vsd and "layer_count" not in vsd:
            return              # a standard virtual_sdcard
        try:
            total = int(vsd.get("layer_count") or 0)
            layer = int(vsd.get("layer") or 0)
        except (TypeError, ValueError):
            return
        if not total and not layer:
            if ps.get("state") in ("complete", "cancelled", "error"):
                return          # zeroed at the end: keep the job's last
            info: Dict[str, Any] = {"total_layer": None,
                                    "current_layer": None}
        else:
            info = {"total_layer": total or None,
                    "current_layer": min(layer, total) if total else layer}
        ps["info"] = info

    def fault_row(self, excep: Dict[str, Any]
                  ) -> Optional[Tuple[str, Dict[str, Any]]]:
        """A coded fault that is really another notification (Bambu Lab's
        "switched to the slot with the same filament": spool_switch):
        (that row's id, what its event adds), or None for a fault."""
        return None

    def fault_skip(self, excep: Dict[str, Any]) -> Optional[str]:
        """Why a coded fault isn't reported as one (a power loss, reported
        when the printer is back), or None to report it."""
        return None

    def pause_reason(self, status: Dict[str, Dict[str, Any]]
                     ) -> Optional[Tuple[str, str]]:
        """Why the print just paused, when the printer itself says so
        (status: the component's merged status): (reason in words, source),
        or None. Source "user": somebody paused it; "file": a pause in the
        file did (on a printer without a file position, only these two can
        be the planned pause at this layer). Checked before the generic ways (macros, MMUs, runout
        sensors, the console)."""
        return None

    # Upcoming pause by time, 5 minutes before: for a printer that says how
    # long it is to the next pause (pause_ahead), but has no layers
    pause_by_time = False

    def pause_ahead(self, status: Dict[str, Dict[str, Any]]
                    ) -> Optional[float]:
        """Seconds to the next planned pause or filament change, where the
        printer itself says so (pause_by_time); None: it doesn't now."""
        return None

    def print_ids(self, status: Dict[str, Dict[str, Any]]
                  ) -> Dict[str, str]:
        """The printer's own ids for the print it has (name: id), where it
        has any beside the job history's: the same ids are the same print,
        whatever happened in between (pushraker.whichprint). "start": when
        the printer says that it began (epoch s); a later one is
        another print's."""
        return {}

    def print_time_known(self, status: Dict[str, Dict[str, Any]]) -> bool:
        """Whether print_stats has the whole print's time. False: the
        printer doesn't say it, and Pushraker didn't see all of the print
        (a Bambu Lab printer's, joined part-way): then it isn't told."""
        return True

    def fault_there(self, fault: Dict[str, Any],
                    status: Dict[str, Dict[str, Any]]) -> bool:
        """Whether the printer still reports this fault (event.fault: its
        code, message...): it is repeated until it doesn't, where the user
        chose that. False where the printer doesn't say."""
        return False

    def left_seconds(self, method: str, ctx: Dict[str, Any]) -> Optional[float]:
        """Seconds left by one of this printer's own time_methods. `ctx`:
        estimated (the slicer's seconds), print_duration, progress (file
        progress over the G-code's byte range), sd_progress (Klipper's raw
        virtual_sdcard.progress), layer1_pd (print time when layer 1
        began, or None). None when it can't be computed."""
        return None


def harnesses(objects: Optional[Sequence[str]] = None,
              on_printer: bool = True) -> Tuple[type, ...]:
    """The printer classes of the installed harnesses (with `objects`:
    those whose manifest matches)."""
    return tuple(extensions.REGISTRY.harness_classes(objects, on_printer))


# A harness choice meaning none: a plain Klipper printer
NO_HARNESS = ("moonraker", "generic")


def detect(objects: Sequence[str], on_printer: bool = True,
           harness: str = "") -> Printer:
    """The printer behind a Klipper object list: the harness chosen by
    hand (standalone's add-printer, or [pushraker] harness: on the
    printer; NO_HARNESS for none), else the first installed harness that
    recognises it, else the generic one."""
    if harness in NO_HARNESS:
        return Printer(objects)
    reg = extensions.REGISTRY
    if harness and (reg.manifest(harness) or {}).get("connector") == harness:
        # A connector chosen as such (no harness): its own printer, where
        # it has one (Bambu Lab's), else the generic one
        try:
            fb = getattr(reg.module(harness), "FALLBACK", None)
            if isinstance(fb, type):
                fb.key = harness
                return fb(objects)
        except Exception:
            pass
        return Printer(objects)
    if harness:
        cls = extensions.REGISTRY.harness_class(harness)
        if cls is not None:
            try:
                return cls(objects)
            except Exception:
                pass
    for cls in harnesses(objects, on_printer):
        try:
            if cls.matches(objects):
                return cls(objects)
        except Exception:
            continue
    # No harness for this model: its connector's own printer, where it
    # has one (a Bambu Lab model without a harness yet)
    for ext_id, man in list(reg.catalog.items()):
        if man.get("connector") != ext_id or ext_id in NO_HARNESS:
            continue
        try:
            mod = reg.module(ext_id) if reg.installed(ext_id) else None
            fb = getattr(mod, "FALLBACK", None)
            if isinstance(fb, type) and fb.matches(objects):
                fb.key = ext_id
                return fb(objects)
        except Exception:
            continue
    return Printer(objects)


def exception_events() -> Tuple[str, ...]:
    """Events to listen for before the printer is known, from the
    harnesses' manifests (a handler for an event that never fires costs
    nothing). Asked when the component registers its handlers: a
    third-party harness is only known once the registry has its folder."""
    return tuple(extensions.REGISTRY.events())


# (the official ones: what there was before exception_events())
EXCEPTION_EVENTS = exception_events()
