# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings: what the web page edits, how they are checked, stored and
turned into the component's options (an address for each notification: sending.py).

Settings live in <data_path>/config/pushraker.conf, a plain INI file
([pushraker] section) that shows in Fluidd's and Mainsail's config editor
and can be edited by hand or by other tools; the component re-reads it
when it changes. Tokens and passwords live apart, in
<data_path>/pushraker.secrets (mode 0600, outside config/, so Moonraker's
file manager never serves it), as Moonraker does with its own secrets.
"""

from __future__ import annotations
import configparser
import datetime
import hashlib
import io
import ipaddress
import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request
import unicodedata
import zlib
from typing import (Any, Callable, Collection, Dict, List, Optional, Sequence, Set,
                    Tuple)
from urllib.parse import quote, urlparse

from . import addresses, examples, i18n, old_defaults, services, wholefile
from . import mute as mutemod
from . import cost as costmod
from . import maintenance
from . import updates as updmod
from . import versions, webhook
from .extensions import DOCS_MAIN
from .wholefile import to_disk as _to_disk

PROVIDERS = ["ntfy", "gotify", "pushover", "telegram", "discord",
             "discord_dm", *services.TYPES]
EMAIL_SECURITY = ["starttls", "ssl", "none"]
PRIORITIES = ["min", "low", "default", "high", "max"]
# Pushover emergency (2) repeats until acknowledged, beyond ntfy's "max";
# both high and max map to Pushover high priority.
PUSHOVER_PRIORITY = {"min": -2, "low": -1, "default": 0, "high": 1, "max": 1}
GOTIFY_PRIORITY = {"min": "low", "low": "moderate", "default": "normal",
                   "high": "high", "max": "emergency"}
# Telegram has no priorities: min and low arrive without a sound
TELEGRAM_SILENT = ("min", "low")
TELEGRAM_API = "https://api.telegram.org/bot"
# Discord: min and low arrive without a sound; the channel mention is only
# added to high and max
DISCORD_PING = ("high", "max")
AUTH_MODES = ["none", "token", "basic"]
# What pushraker writes in the Klipper console about its sends: every line
# ("Sent notification ..."), only the failures (lines starting "!!"), or
# nothing
CONSOLE_MODES = ("all", "failures", "none")
PICTURE_TURNS = ("auto", "yes", "no")

# id, label, icon, default push, default priority, image ("render",
# "snapshot", "spool" (drawn spool picture) or None), group, default email
ROWS = [
    ("started", "Print started", "▶️", True, "default", "render", "print",
     False),
    # When the pre-print calibrations chosen for the print job are done
    # (printers that have them)
    ("preprint_done", "Pre-print calibrations finished", "📐", True,
     "default", "render", "print", False),
    ("paused", "Print paused", "⏸️", True, "default", "snapshot", "print",
     False),
    # upcoming_pause_layers before each pause the print job's file asks for
    ("upcoming_pause", "Upcoming pause", "🔜", True, "high", "snapshot",
     "print", False),
    ("resumed", "Print resumed", "▶️", False, "default", "snapshot", "print",
     False),
    # Off by default: for watching the first layer go down after a long
    # start routine (homing, bed mesh, flow calibration)
    ("layer_started", "First layer started", "🎬", False, "default",
     "snapshot", "print", False),
    ("first_layer", "Layer complete", "🔍", True, "default",
     "snapshot", "print", False),
    # At the progress marks chosen under it (progress_marks); sent to the
    # component as its progress_25/50/75 rows
    ("progress", "Progress", "⏳", False, "low", "snapshot", "print", False),
    # Every report_interval minutes of print time (a pause stops the clock)
    ("status_report", "Status report", "⏱️", False, "low", "snapshot",
     "print", False),
    ("complete", "Print complete", "✅", True, "default", "snapshot", "print",
     True),
    ("cancelled", "Print cancelled", "🚫", True, "default", "snapshot",
     "print", False),
    # After a print ends (complete, cancelled or failed), once the bed is below
    # bed_cool_temp: the print can come off
    ("bed_cooled", "Bed cooled", "🛏️", False, "default", "snapshot", "print",
     False),
    ("calibration", "Manual calibrations", "📐", True, "high", "snapshot",
     "print", False),
    # The Obico plugin's: once for each print that Obico doesn't watch, or
    # stops watching
    ("obico_unwatched", "Obico isn't watching this print", "🕵️", True,
     "default", None, "print", True),
    # Filaments: loaded into or unloaded from a toolhead,
    # outside a print job
    ("filament_change", "Filament loaded / unloaded", "🧵", False, "low",
     "spool", "filament", False),
    # An MMU's filament change during a print job (Happy Hare): started
    # and complete, one notification (event.kind); off by default, a
    # multi-colour print has many
    ("mmu_change", "Filament change started / complete", "🔀", False,
     "low", None, "filament", False),
    # Need the Spoolman integration
    ("filament_short", "Not enough filament", "🧵", True, "high", "spool",
     "spoolman", True),
    ("filament_low", "Spool running low", "🧵", True, "default", "spool",
     "spoolman", True),
    # The printer's own refill (its toolhead map), with or without
    # Spoolman: Spoolman only adds the spools' names and weights
    ("spool_switch", "Switched to backup spool", "🔄", True, "default",
     "spool", "refill", False),
    # multiACE: the slot feeding a toolhead went empty mid-print
    ("slot_empty", "Spool in MMU ran out", "🧵", True, "default",
     "spool", "refill", False),
    # An MMU that measures its humidity (a Bambu Lab AMS), at or over
    # mmu_humidity while it isn't drying
    ("mmu_humid", "MMU humidity high", "💧", True, "default", None,
     "filament", True),
    # The printer: its firmware ready after the printer was switched on
    # (once per boot), and ready again after a firmware restart (Klipper's
    # RESTART or FIRMWARE_RESTART). Its id stays
    # klipper_restart (settings from before keep working)
    ("printer_on", "Printer on", "🟢", True, "high", None, "printer", False),
    ("klipper_restart", "Firmware restarted", "🔄", True, "default", None,
     "printer", False),
    # The user's own list of jobs (General › Maintenance reminders), one of
    # them due: told once, between prints
    ("maintenance", "Maintenance due", "🔧", True, "default", None,
     "printer", True),
    # Moonraker's update manager, checked at update_times on update_days:
    # what has an update (off by default)
    ("updates", "Software updates", "⬆️", False, "default", None, "printer",
     False),
    # A filament dryer next to the printer (the Flashforge VDS through
    # ff-vds): only on a printer that has one (pushraker.dryers)
    ("dryer_done", "Drying done", "💨", True, "default", None, "dryer",
     False),
    ("dryer_fault", "Dryer faults", "⚠️", True, "high", None, "dryer",
     True),
    ("dryer_lost", "Dryer not responding", "🔌", True, "default", None,
     "dryer", False),
    # A chamber's humidity at or over dryer_humidity while it isn't drying
    ("dryer_humid", "Dryer humidity high", "💧", True, "default", None,
     "dryer", True),
    # Chamber temperature: only when a print job waits on a chamber target
    # (any chamber heater, or Snapmaker's own chamber wait)
    ("chamber_waiting", "Waiting for chamber temperature", "🌡️", True,
     "default", "snapshot", "chamber", False),
    ("chamber_reached", "Reached chamber temperature", "🌡️", True,
     "default", "snapshot", "chamber", False),
    ("chamber_fault", "Chamber heating faults", "⚠️", True, "high", "snapshot",
     "chamber", True),
    ("error", "Error", "⚠️", True, "max", "snapshot", "fault", True),
    ("warning", "Warning", "⚠️", True, "max", "snapshot", "fault", True),
    ("shutdown", "Klipper shutdown", "🛑", True, "max", "snapshot", "fault",
     True),
    ("power_loss", "Power loss recovery", "🔌", True, "max", "snapshot", "fault",
     True),
    # X or Y stepper driver at or over the set temperature; once per print
    # job, again after a pause
    ("driver_hot", "Driver running hot", "🌡️", True, "max", "snapshot",
     "fault", True),
    # The printer's disk (where Moonraker is) almost full; standalone, also
    # that of the computer Pushraker runs on (diskroom.py). Once, until
    # there is room again
    ("disk_full", "Disk almost full", "💾", True, "max", None, "fault",
     True),
    # The Obico plugin's (pushraker.obico): only on a printer that Obico
    # watches. Obico saw what looks like a failure; not a second time when
    # Obico paused the print and Print paused says why
    ("print_failure", "Possible print failure", "🕵️", True, "high",
     "snapshot", "fault", True),
    # Standalone: the printer unreachable for at least reconnect_minutes
    # (one priority step above the row's), and answering again after that
    # (at the row's)
    ("reconnected", "Connection lost / restored", "🔗", True, "default",
     None, "fault", False),
    # pushraker's own errors (a destination that fails, a wrong password or
    # token, a template that won't render, a harness or plugin that can't
    # be downloaded, any other error it logs): its text can't be edited
    ("pushraker_error", "Pushraker errors", "⚠️", True, "high", None,
     "pushraker", True),
    # A new Pushraker on PyPI (checked once a day, About › Check for
    # updates automatically): default priority, high when the release's
    # title says "(security)". Not where the firmware brings Pushraker
    ("pushraker_update", "Pushraker updates", "⬆️", True, "default", None,
     "pushraker", False),
    # Hardware a plugin supports, newly seen on a printer already added
    # (never while adding one: onboarding asks then), its plugin not on
    # for that printer; found together, one notification. Text not
    # editable
    ("pushraker_hardware", "New supported hardware detected", "🧩", True,
     "default", None, "pushraker", False),
    # Download diagnostics finished (21 Dec): its link (kept 24 hours),
    # sent because a download can take minutes and the page needn't stay
    # open. Text not editable
    ("pushraker_diagnostics", "Diagnostics ready", "📦", True, "default",
     None, "pushraker", False),
    ("macro", "Incoming (external) notifications", "📣", True, "default", "snapshot",
     "pushraker", False),
]
ROW_IDS = [r[0] for r in ROWS]
# Notifications whose text can't be edited (pushraker's own): the editor
# shows it read-only, and edits to it are dropped. The rest (the limit,
# the status card...) is the user's, as the priority is
LOCKED_ROWS = ("pushraker_error", "pushraker_hardware",
               "pushraker_diagnostics")
LOCKED_FIELDS = ("title", "contents")
# A plugin's own notifications: on the Custom notifications tab, under the
# plugin's name, only while it is there. (What it is about stays its group:
# Possible print failure is a fault, for Mute and Do not disturb.)
PLUGIN_ROWS = {"print_failure": "obico", "obico_unwatched": "obico"}
# Pushraker's own notifications, set once for every printer (Pushraker ›
# General): on standalone each printer keeps a copy, and a save on one
# copies them to the others (copy_universal)
UNIVERSAL_ROWS = ("pushraker_error", "pushraker_update", "pushraker_hardware",
                  "pushraker_diagnostics")

# Notification templates (templates/<key>.title.j2 and <key>.j2): key, the
# row whose destinations it uses, its name on the page, the image it sends
# by default and the images it offers. Render: the print job's picture,
# camera: a snapshot, graphic: pushraker's spool picture.
IMAGES = ("none", "render", "camera", "graphic")
JOB_IMAGES = ("none", "render", "camera")
SPOOL_IMAGES = ("none", "render", "camera", "graphic")
TEMPLATES = [
    ("started", "started", "Print started", "render", JOB_IMAGES),
    ("preprint_done", "preprint_done", "Pre-print calibrations finished",
     "render", JOB_IMAGES),
    ("paused", "paused", "Print paused", "camera", JOB_IMAGES),
    ("upcoming_pause", "upcoming_pause", "Upcoming pause", "camera",
     JOB_IMAGES),
    ("resumed", "resumed", "Print resumed", "camera", JOB_IMAGES),
    ("layer_started", "layer_started", "First layer started", "camera",
     JOB_IMAGES),
    ("first_layer", "first_layer", "Layer complete", "camera", JOB_IMAGES),
    ("progress", "progress", "Progress", "camera", JOB_IMAGES),
    ("status_report", "status_report", "Status report", "camera",
     JOB_IMAGES),
    ("complete", "complete", "Print complete", "camera", JOB_IMAGES),
    ("cancelled", "cancelled", "Print cancelled", "camera", JOB_IMAGES),
    ("bed_cooled", "bed_cooled", "Bed cooled", "render", JOB_IMAGES),
    ("calibration", "calibration", "Manual calibrations", "camera",
     JOB_IMAGES),
    ("obico_unwatched", "obico_unwatched", "Obico isn't watching this print",
     "none", JOB_IMAGES),
    ("macro", "macro", "Incoming (external) notifications", "camera", JOB_IMAGES),
    ("filament_change", "filament_change", "Filament loaded / unloaded",
     "graphic", ("none", "camera", "graphic")),
    ("mmu_change", "mmu_change", "Filament change started / complete",
     "none", ("none", "camera")),
    ("chamber_waiting", "chamber_waiting", "Waiting for chamber temperature",
     "camera", JOB_IMAGES),
    ("chamber_reached", "chamber_reached", "Reached chamber temperature",
     "camera", JOB_IMAGES),
    ("chamber_fault", "chamber_fault", "Chamber heating faults", "camera",
     JOB_IMAGES),
    ("dryer_done", "dryer_done", "Drying done", "none", ("none", "camera")),
    ("dryer_fault", "dryer_fault", "Dryer faults", "none",
     ("none", "camera")),
    ("dryer_lost", "dryer_lost", "Dryer not responding", "none",
     ("none", "camera")),
    ("dryer_humid", "dryer_humid", "Dryer humidity high", "none",
     ("none", "camera")),
    ("error", "error", "Error", "camera", JOB_IMAGES),
    ("warning", "warning", "Warning", "camera", JOB_IMAGES),
    ("shutdown", "shutdown", "Klipper shutdown", "camera", JOB_IMAGES),
    ("power_loss", "power_loss", "Power loss recovery", "camera",
     JOB_IMAGES),
    ("driver_hot", "driver_hot", "Driver running hot", "camera", JOB_IMAGES),
    ("disk_full", "disk_full", "Disk almost full", "none",
     ("none", "camera")),
    ("print_failure", "print_failure", "Possible print failure", "camera",
     JOB_IMAGES),
    ("printer_on", "printer_on", "Printer on", "none", ("none", "camera")),
    ("reconnected", "reconnected", "Connection lost / restored", "none",
     ("none", "camera")),
    ("pushraker_error", "pushraker_error", "Pushraker errors", "none",
     ("none",)),
    ("klipper_restart", "klipper_restart", "Firmware restarted", "none",
     ("none", "camera")),
    ("maintenance", "maintenance", "Maintenance due", "none",
     ("none", "camera")),
    ("updates", "updates", "Software updates", "none", ("none",)),
    ("pushraker_update", "pushraker_update", "Pushraker updates", "none",
     ("none",)),
    ("pushraker_hardware", "pushraker_hardware",
     "New supported hardware detected", "none", ("none",)),
    ("pushraker_diagnostics", "pushraker_diagnostics", "Diagnostics ready",
     "none", ("none",)),
    ("filament_short", "filament_short", "Not enough filament", "graphic",
     SPOOL_IMAGES),
    ("filament_low", "filament_low", "Spool running low", "graphic",
     SPOOL_IMAGES),
    ("spool_switch", "spool_switch", "Switched to backup spool", "graphic",
     SPOOL_IMAGES),
    ("slot_empty", "slot_empty", "Spool in MMU ran out", "graphic",
     SPOOL_IMAGES),
    ("mmu_humid", "mmu_humid", "MMU humidity high", "none",
     ("none", "camera")),
]
TEMPLATE_KEYS = [t[0] for t in TEMPLATES]
TEMPLATE = {t[0]: t for t in TEMPLATES}
TEMPLATE_FIELDS = ("title", "contents", "image", "camera", "remaining",
                   "card", "topic", "limit", "buttons", "remind",
                   "conditions")
# What a user set in Set preview conditions ({value: as typed}): kept with
# the notification for its preview and Test, never read by a real send, and
# no change of the notification itself (it still follows the defaults)
CONDITIONS = "conditions"
# An edited title or contents: which language's default it was written in
# place of (left out for English). It is only ever compared with that
# default: a text the same as another language's default is still the
# user's own, whatever Pushraker's language becomes
WORD_FIELDS = ("title", "contents")
WORD_LANGUAGE = {f: f + "_language" for f in WORD_FIELDS}
# "At most one every" (minutes; 0: no limit), a notification's choices
LIMITS = (0, 1, 2, 3, 5, 10, 20, 30, 60)


def clean_limit(v: Any) -> Optional[int]:
    """A notification's limit as one of LIMITS, or None."""
    try:
        n = int(v or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n in LIMITS else None


# "Repeat until dealt with" (minutes; 0: off): the notifications about
# something that waits for a person, sent again for as long as it does
REMIND_KEYS = ("paused", "error", "shutdown")
REMINDS = (0, 5, 10, 15, 30, 60)


def clean_remind(v: Any) -> Optional[int]:
    """How often a notification is repeated as one of REMINDS, or None."""
    try:
        n = int(v or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if n in REMINDS else None


def clean_conditions(v: Any, texts: Optional[Sequence[str]] = None
                     ) -> Optional[Dict[str, Any]]:
    """A notification's preview conditions, checked as the preview's
    request is (conditions.given); None: they can't be used. texts: its
    When, title and contents: what they no longer use is dropped."""
    from . import conditions
    if isinstance(v, str):
        try:
            v = json.loads(v or "{}")
        except (ValueError, RecursionError):
            return None
    try:
        got = conditions.given(v)
    except ValueError:
        return None
    if texts is not None:
        got = conditions.used(got, texts)
    return dict(sorted(got.items()))


def conditions_line(v: Dict[str, Any]) -> str:
    return json.dumps(v, ensure_ascii=False)


# Template fields that are yes/no (true|false in pushraker.conf)
BOOL_TEMPLATE_FIELDS = ("remaining", "card")
# A notification's own topic (ntfy: a topic on the same server; Telegram:
# a topic of the chat, by ID, in groups with topics on); "": the default.
# Other services have none.
TOPIC_PROVIDERS = ("ntfy", "telegram")
RX_NTFY_URL = re.compile(r"(p?ntfys?://[^/?]+/)[^?]*(\?.*)?")
RX_TGRAM_URL = re.compile(r"(tgram://[^/?]+/[^?:]+)(?::\d+)?(\?.*)?")


def topics_not_for(s: Dict[str, Any]) -> List[str]:
    """The notifications whose own topic the push service can't take
    (Telegram: a topic ID, a number)."""
    if s.get("provider") != "telegram":
        return []
    bad = [row_label(key) for key, t in (s.get("templates") or {}).items()
           if key in TEMPLATE and (t or {}).get("topic")
           and not str(t["topic"]).isdigit()]
    bad += [c["name"] for c in s.get("custom") or []
            if c.get("topic") and not str(c["topic"]).isdigit()]
    return bad


def with_topic(url: str, topic: str) -> Optional[str]:
    """A push address sent to another topic (None: the service has none,
    or the topic isn't one it takes)."""
    topic = str(topic or "").strip()
    if not RX_TOPIC.fullmatch(topic) or services.kind_of(url):
        return None
    m = RX_NTFY_URL.fullmatch(url)
    if m:
        return f"{m.group(1)}{topic}{m.group(2) or ''}"
    m = RX_TGRAM_URL.fullmatch(url)
    if m and topic.isdigit():
        return f"{m.group(1)}:{topic}{m.group(2) or ''}"
    return None
TITLE_MAX = 1000          # the template, not the title it writes
CONTENTS_MAX = 5000
# The component's names for a row's notifications, to their templates
OPTION_KEYS = dict({f"progress_{m}": "progress" for m in (25, 50, 75, "live")},
                   **{f"macro_{p}": "macro" for p in
                      ("min", "low", "default", "high", "max")})
ROW = {r[0]: r for r in ROWS}
# Each notification's name on the page: its text's key (i18n.py). The names
# in ROWS and TEMPLATES are the same in English, for what isn't shown
ROW_LABELS = {
    "started": "srv.row.started",
    "preprint_done": "srv.row.preprint_done",
    "paused": "srv.row.paused",
    "upcoming_pause": "srv.row.upcoming_pause",
    "resumed": "srv.row.resumed",
    "layer_started": "srv.row.layer_started",
    "first_layer": "srv.row.first_layer",
    "progress": "srv.row.progress",
    "status_report": "srv.row.status_report",
    "complete": "srv.row.complete",
    "cancelled": "srv.row.cancelled",
    "bed_cooled": "srv.row.bed_cooled",
    "calibration": "srv.row.calibration",
    "filament_change": "srv.row.filament_change",
    "mmu_change": "srv.row.mmu_change",
    "filament_short": "srv.row.filament_short",
    "filament_low": "srv.row.filament_low",
    "spool_switch": "srv.row.spool_switch",
    "slot_empty": "srv.row.slot_empty",
    "mmu_humid": "srv.row.mmu_humid",
    "printer_on": "srv.row.printer_on",
    "klipper_restart": "srv.row.klipper_restart",
    "maintenance": "srv.row.maintenance",
    "updates": "srv.row.updates",
    "dryer_done": "srv.row.dryer_done",
    "dryer_fault": "srv.row.dryer_fault",
    "dryer_lost": "srv.row.dryer_lost",
    "dryer_humid": "srv.row.dryer_humid",
    "chamber_waiting": "srv.row.chamber_waiting",
    "chamber_reached": "srv.row.chamber_reached",
    "chamber_fault": "srv.row.chamber_fault",
    "error": "srv.row.error",
    "warning": "srv.row.warning",
    "shutdown": "srv.row.shutdown",
    "power_loss": "srv.row.power_loss",
    "driver_hot": "srv.row.driver_hot",
    "disk_full": "srv.row.disk_full",
    "print_failure": "srv.row.print_failure",
    "obico_unwatched": "srv.row.obico_unwatched",
    "reconnected": "srv.row.reconnected",
    "pushraker_error": "srv.row.pushraker_error",
    "pushraker_update": "srv.row.pushraker_update",
    "pushraker_hardware": "srv.row.pushraker_hardware",
    "pushraker_diagnostics": "srv.row.pushraker_diagnostics",
    "macro": "srv.row.macro",
}


def row_label(rid: str) -> str:
    """A notification's name, in Pushraker's language."""
    return i18n.t(ROW_LABELS[rid])


# Pre-print calibrations done (printers that have them)
PREPRINT_ROW = "preprint_done"
# The Progress row's marks, and the component's row for each
PROGRESS_MARKS = (25, 50, 75)
PROGRESS_ROWS = {m: f"progress_{m}" for m in PROGRESS_MARKS}
# Notification data (templating.py): a row adds the default data, its own
# text, or nothing
ERROR_ROWS = ("error", "warning", "shutdown")
# Rows that read Spoolman (the first two need it; the switch works without)
SPOOLMAN_ROWS = ("filament_short", "filament_low", "spool_switch")
SPOOLMAN_ONLY = ("filament_short", "filament_low")
# The rows the Klipper print hooks act on (_PUSHRAKER_PRINT_END,
# _PUSHRAKER_CANCEL_PRINT)
HOOK_ROWS = ("complete", "cancelled", "error")

RX_TOPIC = re.compile(r"[A-Za-z0-9_\-]{1,64}")
RX_TOKEN = re.compile(r"[A-Za-z0-9_\-]{1,128}")
RX_USER = re.compile(r"[^\s:]{1,64}")
RX_PUSHOVER_KEY = re.compile(r"[A-Za-z0-9]{20,40}")
RX_GOTIFY_TOKEN = re.compile(r"[A-Za-z0-9._\-]{8,64}")
# (several, as Pushover takes them: iphone,tablet)
RX_PUSHOVER_DEVICE = re.compile(
    r"(?:[A-Za-z0-9_\-]{1,25}(?:,[A-Za-z0-9_\-]{1,25}){0,19})?")
RX_TELEGRAM_TOKEN = re.compile(r"[0-9]{5,16}:[A-Za-z0-9_\-]{30,64}")
RX_TELEGRAM_CHAT = re.compile(r"-?[0-9]{1,20}|@[A-Za-z][A-Za-z0-9_]{3,31}")
RX_DISCORD_WEBHOOK = re.compile(
    r"https://(?:(?:www|ptb|canary)\.)?discord(?:app)?\.com/api(?:/v[0-9]+)?"
    r"/webhooks/([0-9]{5,25})/([A-Za-z0-9_\-]{20,100})/?"
    # (a thread, or a post in a forum channel, which needs one)
    r"(?:\?thread_id=([0-9]{5,25}))?")
RX_DISCORD_TOKEN = re.compile(r"[A-Za-z0-9_\-]{20,40}\.[A-Za-z0-9_\-]{4,10}"
                              r"\.[A-Za-z0-9_\-]{20,60}")
RX_DISCORD_ID = re.compile(r"[0-9]{5,25}")
RX_DISCORD_MENTION = re.compile(
    r"|[0-9]{5,25}|role:[0-9]{5,25}|everyone|here")
RX_WEBHOOK = re.compile(r"https?://[^\s]{3,2000}")
# A maker's app as the UI link (Bambu Handy: bambulab://bbl, Android and
# iPhone): an app's own scheme with a plain host and path; never a web,
# script or intent scheme
RX_APP_URL = re.compile(r"[a-z][a-z0-9.+-]{1,30}://[A-Za-z0-9._~-]*"
                        r"(/[A-Za-z0-9._~/-]*)?")
NOT_APP_SCHEMES = {"http", "https", "javascript", "file", "data", "vbscript",
                   "ftp", "ftps", "ws", "wss", "about", "blob", "intent"}


def is_app_url(url: str) -> bool:
    url = url or ""
    if not RX_APP_URL.fullmatch(url):
        return False
    return url.split("://", 1)[0] not in NOT_APP_SCHEMES
# A printer's name: whatever its owner calls it ("Dave's U1", "Voron #2",
# "AC/DC"), in any script. Not what a line of the settings file can't hold,
# or what turns the text round it about (control characters, line and
# paragraph separators, half an emoji, the marks that reverse a text)
NAME_MAX = 60
NAME_NOT = "\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069" \
    "\ud800-\udfff"
RX_NAME = re.compile(f"[^{NAME_NOT}]{{1,{NAME_MAX}}}")


# ...of those, what nobody sees and nobody typed: a name copied from a web
# page or an app brings it along. Taken out; the others are a space
NAME_UNSEEN = "\u202a-\u202e\u2066-\u2069\ud800-\udfff"
# A name of nothing but these can't be seen at all
RX_BLANK = re.compile("[\\s\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5"
                      "\u180b-\u180f\u200b-\u200f\u2060-\u206f\u3164\ufe00-\ufe0f"
                      "\ufeff\uffa0]*")


def tidy_name(text: Any) -> str:
    """A printer's or destination's name as typed or pasted, without what a
    name can't have. "" when nothing that can be seen is left."""
    text = re.sub(f"[{NAME_UNSEEN}]+", "", str(text or ""))
    text = re.sub(f"[{NAME_NOT}]+", " ", text).strip()
    return "" if RX_BLANK.fullmatch(text) else text


def clean_name(text: Any) -> str:
    """tidy_name, ending at NAME_MAX: a name that wasn't typed just now."""
    return tidy_name(text)[:NAME_MAX].strip()


def same_name(a: str, b: str) -> bool:
    """Whether two names look the same: capitals, and an accent typed as a
    character of its own, don't tell them apart."""
    def plain(x: str) -> str:
        return unicodedata.normalize("NFC", x).casefold()
    return plain(a) == plain(b)


# Notification buttons (the Buttons/links tab): three slots and the fault
# button (on faults: after the others, or in place of the third). ui: the
# UI link (Web UI, or the maker's app); camera: the Live Camera link;
# error: the maker's error page (the fault's own where the printer has
# one, else its list); spoolman: Spoolman's page (when the printer's
# Moonraker has one set); custom: a name and an address
BUTTON_KINDS = ("none", "ui", "camera", "error", "spoolman", "custom",
                "mmu", "auto", "mute")
BUTTON_SLOTS = 3
# A notification's own buttons (its editor, under the preview): one choice
# a slot, kept as "first,second,third". Empty: as the Buttons/links tab
# has that slot. Else what the button opens: one of these, or one of the
# user's own buttons ("custom:<id>").
# mute, stop: Mute this print and Stop reminding (pushraker.mute), pages of
# Pushraker's own. stop is a notification's only (REMIND_KEYS and
# Maintenance due), never the Buttons/links tab's
NOTE_BUTTON_KINDS = ("ui", "camera", "error", "spoolman", "mmu", "none",
                     "mute", "stop")
NOTE_BUTTONS_DEFAULT = "," * (BUTTON_SLOTS - 1)
RX_NOTE_BUTTON_OWN = re.compile(r"custom:[A-Za-z0-9_-]{1,16}")


def clean_note_buttons(raw: Any) -> Optional[str]:
    """A notification's own buttons as they are kept ("ui,,custom:c1"),
    from that or a list; None when it isn't one."""
    if raw is None or raw == "":
        return NOTE_BUTTONS_DEFAULT
    parts = [str(x or "").strip() for x in raw] \
        if isinstance(raw, (list, tuple)) else str(raw).split(",")
    parts = [x.strip() for x in parts]
    if len(parts) != BUTTON_SLOTS or any(
            x and x not in NOTE_BUTTON_KINDS
            and not RX_NOTE_BUTTON_OWN.fullmatch(x) for x in parts):
        return None
    return ",".join(parts)


def note_buttons(s: Dict[str, Any], rid: str) -> List[str]:
    """A notification's own choice for each button ("": the Buttons/links
    tab's), by the component's name for it (a custom one: custom_<name>)."""
    raw = None
    if rid in TEMPLATE:
        raw = ((s.get("templates") or {}).get(rid) or {}).get("buttons")
    else:
        for c in s.get("custom") or []:
            if isinstance(c, dict) and custom_rid(str(c.get("name"))) == rid:
                raw = c.get("buttons")
                break
    got = clean_note_buttons(raw) or NOTE_BUTTONS_DEFAULT
    return got.split(",")


def note_button(token: str) -> Dict[str, str]:
    """A notification's own choice as a button (settings.button reads it)."""
    if token.startswith("custom:"):
        return {"kind": "custom", "id": token[len("custom:"):]}
    return {"kind": token}


def note_button_named(s: Dict[str, Any], value: Any) -> str:
    """What a template's {% set button3 = "..." %} says, as a choice: one
    of NOTE_BUTTON_KINDS, or one of the user's own buttons by its name
    (any case); "" when it's neither."""
    want = str(value if value is not None else "none").strip()
    if want.lower() in NOTE_BUTTON_KINDS:
        return want.lower()
    for c in (s.get("buttons") or {}).get("custom") or []:
        if want and str(c.get("name") or "").casefold() == want.casefold():
            return f"custom:{c['id']}"
    return ""


def _note_holders(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Everything that holds a notification's own buttons."""
    return [t for t in list((s.get("templates") or {}).values())
            + list(s.get("custom") or [])
            if isinstance(t, dict) and t.get("buttons")]


def map_note_buttons(raw: Any, move: Callable[[str], Optional[str]]) -> Any:
    """A notification's own buttons with each custom one's id (or, in a
    file, its name) changed by `move`; None: that button is the default
    again. What isn't buttons is left for the check to refuse."""
    if isinstance(raw, (list, tuple)):
        raw = ",".join(str(x or "") for x in raw)
    if not isinstance(raw, str):
        return raw
    out = []
    for x in raw.split(","):
        x = x.strip()
        if x.startswith("custom:"):
            got = move(x[len("custom:"):].strip())
            x = f"custom:{got}" if got else ""
        out.append(x)
    return ",".join(out)


def drop_lost_note_buttons(s: Dict[str, Any]) -> None:
    """A notification whose button was one of the user's own, deleted
    since: that button is the default again."""
    ids = {c.get("id") for c in (s.get("buttons") or {}).get("custom") or []}
    for t in _note_holders(s):
        t["buttons"] = map_note_buttons(
            t["buttons"], lambda i: i if i in ids else None)
    for key, t in list((s.get("templates") or {}).items()):
        if isinstance(t, dict) and t.get("buttons") == NOTE_BUTTONS_DEFAULT:
            t.pop("buttons")
            if not t:
                s["templates"].pop(key)


def button_names(bt: Any) -> Dict[str, str]:
    """The user's own buttons: {id: name}."""
    items = bt.get("custom") if isinstance(bt, dict) else None
    return {str(c.get("id")): str(c.get("name") or "")
            for c in (items if isinstance(items, list) else [])
            if isinstance(c, dict) and c.get("id")}


def move_note_buttons(holders: Any, theirs: Dict[str, str],
                      here: Dict[str, str]) -> List[str]:
    """Notifications from one list of custom buttons pointed at another's
    (a backup's at the ones here), by the buttons' names: ids are c1,
    c2... everywhere, so the same id says nothing. One with no button of
    that name here: the default again. Returns those names."""
    ids = {n.casefold(): i for i, n in here.items() if n}
    lost: List[str] = []

    def move(i: str) -> Optional[str]:
        name = (theirs.get(i) or "").casefold()
        got = i if name and (here.get(i) or "").casefold() == name \
            else ids.get(name)
        if not got and name and theirs[i] not in lost:
            lost.append(theirs[i])
        return got
    for t in holders:
        if isinstance(t, dict) and t.get("buttons"):
            t["buttons"] = map_note_buttons(t["buttons"], move)
    return lost


def restore_note_buttons(data: Dict[str, Any], parts: Sequence[str],
                         theirs: Dict[str, str],
                         was: Dict[str, str]) -> List[str]:
    """Settings put together from a backup's parts and the ones here: each
    notification's custom buttons found by name among those the printer
    will have. theirs: the backup's custom buttons' names; was: the ones
    here before. Returns the names not found."""
    now = button_names(data.get("buttons"))
    lost: List[str] = []
    for part, holders in (
            ("stock", list((data.get("templates") or {}).values())),
            ("custom", list(data.get("custom") or []))):
        lost += move_note_buttons(holders, theirs if part in parts else was,
                                  now)
    return list(dict.fromkeys(lost))
# A custom button's name: ntfy's actions are split on , and ;
RX_BUTTON_NAME = re.compile(r"[\w .()\-&'!/+#]{1,24}")
# The first is the Web UI (or the maker's app), the second the Live
# Camera, the fault button the maker's error page. auto (the third's
# default; only the third has it): while a print runs, Mute this print
# (Stop reminding on a notification that is repeated: auto_page), else the
# printer's Spoolman, else nothing
DEFAULT_BUTTONS = {"slots": [{"kind": "ui"}, {"kind": "camera"},
                             {"kind": "auto"}],
                   "fault": {"kind": "error"}}
# Button/link URLs (the Buttons/links tab's second section): where each
# kind of button goes, whichever place it is chosen in. "urls": the Web
# UI's port and path after the remote access IP or hostname; the Live
# Camera's (the same, or a whole address: a Custom URL in place of the
# camera bridge); Spoolman's whole address in place of Moonraker's.
# "custom": the user's own buttons (a name and an address each), chosen
# in a place by their id
BUTTON_URL_KINDS = ("ui", "camera", "spoolman")
CUSTOM_BUTTONS = 4
RX_CUSTOM_ID = re.compile(r"c[0-9a-z]{1,8}")
BUTTON_TITLES = {"ui": "Web UI", "camera": "Live Camera",
                 "error": "Error page", "spoolman": "Spoolman"}
# (the texts shown; the names above are what a webhook's fields are
# called, in every language)
BUTTON_KEYS = {"ui": "srv.set.title.ui", "camera": "srv.set.title.camera",
               "error": "srv.set.title.error"}
RX_CAMERA = re.compile(r"[^\x00-\x1f\x7f]{0,64}")   # a Moonraker webcam name
RX_TIMEZONE = re.compile(r"[A-Za-z0-9_+\-/]{0,64}")
RX_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
RX_HALF = re.compile("[\ud800-\udfff]")
# The printer's remote access IP or hostname (General): a name or an
# address, no port (a button's own part after it has the port and path)
def remote_host_ok(host: str) -> bool:
    """A valid IPv4 or IPv6 address, or a valid host name; no scheme, port
    or slashes."""
    return bool(addresses.host(host))


def phone_host_ok(host: str) -> bool:
    """Whether a link on this host can open on a phone: not this
    computer's address for itself (127.0.0.1, localhost, ::1), not a name
    only this computer or its Docker network knows (one without a dot,
    host.docker.internal)."""
    h = host.strip().strip("[]").rstrip(".").lower()
    if not h or not remote_host_ok(h):
        return False
    try:
        ip = ipaddress.ip_address(h)
        return not (ip.is_loopback or ip.is_unspecified)
    except ValueError:
        pass
    return "." in h and h != "localhost" and not h.endswith(
        (".localhost", ".docker.internal"))
# A Web UI or Live Camera button's address after the IP or hostname:
# a port and/or a path (":4408/", "/webcam/?action=stream")
RX_LINK_PATH = re.compile(r"(:\d{1,5})?(/[^\s\"<>]{0,500})?")
RX_EMAIL_USER = re.compile(r"[^\s]{1,255}")
MAX_RECIPIENTS = 5


def disk_limit_text(raw: Any) -> str:
    """The limit as it is stored: "800" of "800 MB", "5%" of "5 %"."""
    return re.sub(r"(?i)\s*(MB$)?", "", str(raw or ""))


def disk_limit_ok(text: str) -> bool:
    """Disk almost full's limit: MB, or a percentage of the disk."""
    m = re.fullmatch(r"(\d{1,7}(?:\.\d)?)(%?)", text, re.A)
    return m is not None and (0 < float(m[1]) <= 90 if m[2]
                              else 50 <= float(m[1]) <= 1000000)


# The longest "Prints over … minutes" of Progress: about a week
PROGRESS_OVER_MAX = 9999
# The printer's own settings ([pushraker])
STRING_FIELDS = ("printer_url", "live_camera", "remote_host",
                 "camera", "name", "timezone", "browser_timezone",
                 "first_layer_objects",
                 "filament_change_events",
                 "complete_objects",
                 "progress_marks", "progress_values", "time_left", "console",
                 "mainsail_link", "disk_limit", "picture_turn", "update_times", "update_days",
                 "update_notify", "update_ignore", "mute_codes",
                 "cost_currency", "cost_per_kg", "cost_watts", "cost_kwh")
INT_FIELDS = ("layers_complete", "filament_low_percent",
              "filament_low_grams", "driver_temp", "report_interval",
              "bed_cool_temp", "upcoming_pause_layers", "dryer_humidity",
              "mmu_humidity",
              "reconnect_minutes", "maintenance_repeat_days",
              "maintenance_repeat_times", "progress_over", "countdown")
BOOL_FIELDS = ("enabled", "filament_unknown", "external_gcode",
               "picture_light", "macros_update", "progress_update",
               "history_enabled")
# Destinations: where notifications go, each its own section
# ([pushraker destination <id>]): a push service, an email account or a
# webhook. A destination's settings, by kind (the names they had when
# there was one push service, one email account and one webhook)
DEST_PUSH_FIELDS = ("server", "topic", "auth", "username", "pushover_user",
                    "pushover_device", "gotify_server", "telegram_chat",
                    "discord_user", "discord_mention")
# The settings the newer services share (services.py)
DEST_SERVICE_FIELDS = ("service_server", "service_user", "service_channel",
                       "service_mention", *services.SMS_FIELDS)
DEST_PUSH_FIELDS += DEST_SERVICE_FIELDS
# (email_check_certificate: "true", or "false" for a mail server of one's
# own whose certificate can't be checked)
DEST_EMAIL_FIELDS = ("email_host", "email_security",
                     "email_check_certificate", "email_username",
                     "email_from", "email_to")
DEST_STRING_FIELDS = DEST_PUSH_FIELDS + DEST_EMAIL_FIELDS
# In pushraker.secrets, never in pushraker.conf or a backup
SECRET_FIELDS = ("secret", "email_password", "webhook_url")
# What one of them is entered for (merge_page)
SECRET_BESIDE = ("type", "server", "auth", "username", "gotify_server",
                 "service_server", "service_user", "service_balance",
                 "email_host", "email_port", "email_security", "email_username")
SECRET_SCOPES = ("secret_for", "email_password_for")
DEST_FIELDS = DEST_STRING_FIELDS + ("email_port",) + SECRET_FIELDS \
    + SECRET_SCOPES
DEST_TYPES = PROVIDERS + ["email", "webhook"]
# A group of their own at the top of the page's list (dest_types)
DEST_POPULAR = ("discord", "discord_dm", "email", "homeassistant", "ntfy",
                "telegram")
DEST_SECTION = "pushraker destination "
RX_DEST_ID = re.compile(r"[a-z0-9]{1,16}")
# (as a printer's: "Dad's phone", "Phone #2")
RX_DEST_NAME = re.compile(f"[^{NAME_NOT}]{{1,32}}")
MAX_DESTINATIONS = 20
# Where each kind of destination sends a printer's notifications: set per
# printer (dest_channels); the kinds not here have none of their own
CHANNEL_FIELD = {"ntfy": "topic", "telegram": "telegram_chat",
                 "discord_dm": "discord_user", "email": "email_to",
                 **{t: "service_channel" for t in services.CHANNELS}}
CHANNEL_MAX = 600
# Those a notification can't go without (Telegram finds its chat, and a
# Discord bot messages its owner, when left empty)
CHANNEL_REQUIRED = ("ntfy", "email", *services.CHANNELS)
# The settings before destinations, in [pushraker] (read once, then
# written as destinations)
LEGACY_STRING_FIELDS = ("provider",) + DEST_STRING_FIELDS
LEGACY_BOOL_FIELDS = ("push_enabled", "email_enabled", "webhook_enabled")
# Incoming webhooks: each program's secret URL, by the name it was given
# (in pushraker.secrets as JSON, never in pushraker.conf or a backup)
HOOKS_KEY = "incoming_webhooks"
# In the settings for one save: a reset of the destinations, so also of the
# ones in the file that couldn't be loaded
FORGET = "_forget_kept"
# In the settings: whether the Web UI link's port and path is the printer's
# default or the user's own isn't known yet (from an older version, or
# typed while the printer's default wasn't known). Kept, in the file too
# (UI_UNKNOWN), until the default is known (follow_ui)
OLD_FILE = "_old"
UI_UNKNOWN = "web_ui_default"
# In a backup's settings: its Web UI link is the default's
UI_DEFAULT = "_ui_default"
# (letters of any script)
RX_HOOK_NAME = re.compile(r"[^\W_][\w .'()&+-]{0,39}")
# event.source for anything sent with G-code
GCODE_SOURCE = "gcode"
# Settings the form fills in for common providers
EMAIL_PRESETS = {
    "gmail": {"label": "Gmail", "host": "smtp.gmail.com", "port": 587,
              "security": "starttls"},
    "brevo": {"label": "Brevo", "host": "smtp-relay.brevo.com", "port": 587,
              "security": "starttls"},
}
# The Snapmaker U1 extended firmware's old form named the cameras by their
# place; Moonraker's webcams are named by the user. Only its settings are
# converted: in pushraker's own a webcam may well be called "internal"
LEGACY_CAMERAS = {"internal": "case", "usb": "usb"}
# How pushraker.conf is written. 3: only what was chosen; a setting that is
# at its default is a comment, and follows a later version's default. 2 (the
# builds after 0.5.0b2): each destination a section, the buttons' addresses
# apart from the buttons: a release from before reads it without them, and
# its next save deletes them (Store.save keeps a copy). Before 3 every
# setting was written, its default too: old_defaults.py
SETTINGS_FORMAT = 3
# What isn't a setting with a default, but a fact of this install (and
# whether its notifications are on at all): always written. Every other
# setting follows its default until it is changed; a new one too, with
# nothing to do for it (tests/test_defaults_follow.py)
FACTS = ("enabled", "name", "timezone", "browser_timezone", "printer_url",
         "live_camera", "remote_host")
# A destination's settings that have a default (the rest are its own facts)
DEST_FOLLOW = ("auth", "email_port", "email_security",
               "email_check_certificate")

# Do not disturb, one list for the whole of Pushraker, kept with the
# destinations ([pushraker do_not_disturb] in their file). A line each:
#   1: mon,tue,wed,thu,fri 22:00-07:00 lower,faults to=* on=*
#   2: sat 00:00-24:00 off to=d1+d2 on=voron+@pushraker
# to: the destinations it applies to, on: whose notifications (printers'
# ids; @pushraker: Pushraker's own). *: all of them, also the ones added
# later; -: none. One removed goes out of the lists, which never become *.
# days: the days a rule starts on (one that ends at or before its start
# runs into the next day); what: lower (the priority one step down; with
# by2, by3 or by4 after it, that many steps), faults (only faults and
# errors), off (nothing is sent), and dark (the printer's light isn't
# turned on for pictures), alone or with the first two. The steps are a word of their own, so
# that a Pushraker that doesn't know them reads "lower,by3" as lower: the
# rule isn't lost there, it lowers by 1. The times are the
# printer's (time_zone), by the clock on the wall: 22:00 is 22:00 on a day
# the clock changes too. Nothing held back is sent later.
# One without times is turned on by hand, for so many hours or until it is
# turned off, and stays for the next time:
#   3: now 8h faults to=* on=* until=1798227600 id=k3f9a2 name=Evening off
#   4: now stay off to=d1 on=* id=p0x7c1 name=Guests
# until: when it is over (seconds since 1970), or "on": it has no end; not
# there: it is off. A set of times that is turned off has "paused" there.
# id: the page's, to know it again; name: the rest of the line ("#" and "%"
# in it as %23 and %25: "#" starts a comment in the file).
DND_KEY = "do_not_disturb"
DND_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DND_WHAT = ("lower", "faults", "off")
# With the first two or alone: Dark mode, the light isn't turned on for
# pictures. About the printer, not about notifications: it goes by on=, and
# to= changes nothing
DND_DARK = "dark"
DND_DOES = DND_WHAT + (DND_DARK,)
DND_SECTION = "pushraker do_not_disturb"
DND_OWN = "@pushraker"      # (no printer's id: slug() in standalone/host.py)
DND_MAX = 100               # in the file (the page adds up to DND_PAGE_MAX)
DND_PAGE_MAX = 8
DND_STEPS = 4               # from max to min
RX_DND_TIME = re.compile(r"([01]?\d|2[0-4]):([0-5]\d)")
RX_DND_BY = re.compile(r"(?:^|,)by(\d)(?=,|$)")
DND_NAME = 60               # letters
DND_HOURS = 24 * 30         # the most
DND_ON = -1                 # "until": on, without an end
DND_LATEST = 4102444800     # the latest "until" (the year 2100)
RX_DND_RULE = re.compile(
    r"(?:now\s+(?:(?P<hours>\d+(?:\.\d+)?)h|stay)"
    r"|(?P<days>\S+)\s+(?P<from>\d{1,2}:\d{2})\s*-\s*(?P<to>\d{1,2}:\d{2}))"
    r"(?:\s+(?P<does>(?!(?:to|on|until|id|name)=|paused(?:\s|$))\S+))?"
    r"(?:\s+to=(?P<dests>\S+))?(?:\s+on=(?P<printers>\S+))?"
    r"(?:\s+(?:(?P<paused>paused)|until=(?P<until>on|\d{1,12})))?"
    r"(?:\s+id=(?P<id>[\w-]{1,20}))?(?:\s+name=(?P<name>.*))?", re.I)
# "Only faults and errors": the stock notifications that say something
# went wrong with the printer, its print or Pushraker. A custom or an
# incoming notification has no kind: one sent at max priority counts
# (dnd_fault)
DND_FAULT_ROWS = ("error", "warning", "shutdown", "power_loss", "driver_hot",
                  "disk_full",
                  "print_failure",
                  "chamber_fault", "dryer_fault", "reconnected",
                  "pushraker_error")


def _dnd_minutes(text: Any) -> Optional[int]:
    if isinstance(text, int) and not isinstance(text, bool):
        return text if 0 <= text <= 24 * 60 else None
    m = RX_DND_TIME.fullmatch(str(text).strip())
    if not m:
        return None
    n = int(m.group(1)) * 60 + int(m.group(2))
    return n if n <= 24 * 60 else None


def _dnd_clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _dnd_days(text: str) -> Optional[List[int]]:
    """"mon,wed-fri" -> [0, 2, 3, 4]; "none": no day (a rule kept while it
    is being made); None: not days."""
    out: Set[int] = set()
    if text.lower() in ("none", "-"):
        return []
    for part in text.lower().split(","):
        a, _, b = part.partition("-")
        if a in ("daily", "all") and not b:
            out.update(range(7))
            continue
        if a not in DND_DAYS or (b and b not in DND_DAYS):
            return None
        i, j = DND_DAYS.index(a), DND_DAYS.index(b or a)
        out.update(range(i, j + 1) if i <= j
                   else list(range(i, 7)) + list(range(0, j + 1)))
    return sorted(out)


def _dnd_steps(raw: Any) -> int:
    """How far a rule lowers the priority: True (as it was before there
    were steps) is 1; 0: not at all."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return int(bool(raw))
    return max(0, min(DND_STEPS, int(raw)))


def _dnd_ids(raw: Any) -> Optional[List[str]]:
    """to= or on=: None: all; a list: only these."""
    if raw is None or raw == "*":
        return None
    items = raw.split("+") if isinstance(raw, str) else raw
    if not isinstance(items, list):
        return []
    return list(dict.fromkeys(
        x for x in items if isinstance(x, str)
        and re.fullmatch(r"@?[\w.-]+", x) and x != "-"))


def _dnd_rule(r: Any) -> Optional[Dict[str, Any]]:
    """One set of times, from its line or as a dict; None: can't be read."""
    if isinstance(r, str):
        m = RX_DND_RULE.fullmatch(" ".join(r.split()))
        if not m:
            return None
        does = (m["does"] or "").lower()
        if does and not set(does.split(",")) & set(DND_DOES):
            return None
        by = RX_DND_BY.search(does)
        over = (m["until"] or "").lower()
        if over.isdecimal() and int(over) > DND_LATEST:
            return None         # (no date a calendar here has)
        r = {"days": m["days"], "from": m["from"], "to": m["to"],
             **{w: True for w in does.split(",") if w in DND_DOES},
             "dests": m["dests"], "printers": m["printers"],
             "now": m["days"] is None,
             "hours": float(m["hours"]) if m["hours"] else None,
             "until": DND_ON if over == "on" else int(over or 0),
             "paused": bool(m["paused"]), "id": m["id"],
             "name": (m["name"] or "").replace("%23", "#")
             .replace("%25", "%")}
        if by and r.get("lower"):
            r["lower"] = max(1, int(by.group(1)))
    if not isinstance(r, dict):
        return None
    if r.get("now"):
        r = dict(r, days=[])
        r["from"] = r["to"] = 0
    days = r.get("days")
    if isinstance(days, str):
        days = _dnd_days(days)
    start, end = _dnd_minutes(r.get("from")), _dnd_minutes(r.get("to"))
    if not isinstance(days, list) or start is None or end is None or \
            start == 24 * 60 or not all(
                isinstance(x, int) and not isinstance(x, bool)
                and 0 <= x < 7 for x in days):
        return None
    off = bool(r.get("off"))
    return {"days": sorted(set(days)), "from": start, "to": end,
            "lower": 0 if off else _dnd_steps(r.get("lower")),
            "faults": bool(r.get("faults")) and not off, "off": off,
            "dark": bool(r.get("dark")) and not off,
            "dests": _dnd_ids(r.get("dests")),
            "printers": _dnd_ids(r.get("printers")),
            "now": bool(r.get("now")), "hours": _dnd_hours(r.get("hours")),
            "until": int(r.get("until") or 0) if r.get("now") else 0,
            "paused": bool(r.get("paused")) and not r.get("now"),
            "id": str(r.get("id") or ""),
            "name": " ".join(RX_CONTROL.sub(" ", str(
                r.get("name") or "")).split())[:DND_NAME].strip()}


def _dnd_hours(raw: Any) -> Optional[float]:
    """For how long one that is turned on by hand lasts (half an hour to
    a month, by the tenth); None: until it is turned off."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    return round(max(0.1, min(DND_HOURS, raw)), 1)


def dnd_rules(raw: Any) -> List[Dict[str, Any]]:
    """The ones that can be read: [{"days": [0..6, Monday first], "from",
    "to": minutes of the day, "lower": the steps (0: not lowered),
    "faults", "off", "dark", "dests", "printers": ids (None: all), "paused":
    a set of times that is turned off, "now": it is turned on by hand (no days or
    times), "hours": for so long (None: until it is turned off), "until":
    when that is over (DND_ON: no end; 0: it is off), "id", "name"}]. raw:
    their lines, or the same as dicts."""
    return [r for r in map(_dnd_rule, raw if isinstance(raw, list) else [])
            if r is not None]


def dnd_line(r: Dict[str, Any]) -> str:
    """A set of times (_dnd_rule's) as the file and the page have it."""
    does = ",".join(w + (f",by{r[w]}" if w == "lower" and r[w] > 1 else "")
                    for w in DND_DOES if r[w])

    def ids(xs: Optional[List[str]]) -> str:
        return "*" if xs is None else "+".join(xs) or "-"
    when = ("now", "stay" if r["hours"] is None else f"{r['hours']:g}h") \
        if r["now"] else (
            ",".join(DND_DAYS[d] for d in r["days"]) or "none",
            f"{_dnd_clock(r['from'])}-{_dnd_clock(r['to'])}")
    name = r["name"].replace("%", "%25").replace("#", "%23")
    return " ".join(x for x in (
        *when, does, f"to={ids(r['dests'])}", f"on={ids(r['printers'])}",
        "paused" if r["paused"] else "",
        "" if not r["until"] else "until=on" if r["until"] < 0
        else f"until={r['until']}",
        f"id={r['id']}" if r["id"] else "",
        f"name={name}" if name else "") if x)


def _dnd_same(r: Dict[str, Any]) -> str:
    """What one is known by again: its id, else its line without whether
    it is on."""
    return r["id"] or dnd_line(dict(r, until=0, paused=False))


def dnd_keep(raw: Any, had: Any, now: float) -> List[str]:
    """The list as a page saves it, each turned on or off as it is stored
    (had): that is changed by its switch alone (dnd_switch), and a page
    opened before then would undo it. More or fewer hours while it is on:
    from when it was turned on."""
    old = {_dnd_same(r): r for r in dnd_rules(had)}
    out: List[str] = []
    for x in dnd_clean(raw):
        r = _dnd_rule(x)
        o = old.get(_dnd_same(r)) if r is not None else None
        if r is not None and o is not None and o["now"] == r["now"]:
            until = o["until"]
            if until and r["hours"] != o["hours"]:
                until = DND_ON if r["hours"] is None else int(
                    r["hours"] * 3600 + (now if o["hours"] is None
                                         else until - o["hours"] * 3600))
            x = dnd_line(dict(r, until=until, paused=o["paused"]))
        out.append(x)
    return out


def dnd_switch(raw: Any, line: Any, was: Any, on: bool, now: float
               ) -> Optional[List[str]]:
    """The list with one turned on or off, as the page shows it (line) and
    stored so; was: its line as stored (None: it is new, and goes first).
    None: the line can't be read."""
    r = _dnd_rule(line)
    if r is None:
        return None
    r["paused"] = not on and not r["now"]
    r["until"] = 0 if not on or not r["now"] else DND_ON \
        if r["hours"] is None else int(now + r["hours"] * 3600)
    out = dnd_clean(raw)
    known = {_dnd_same(x) for x in (_dnd_rule(was), r) if x is not None}
    for n, x in enumerate(out):
        o = _dnd_rule(x)
        if o is not None and _dnd_same(o) in known:
            out[n] = dnd_line(r)
            return out
    return ([dnd_line(r)] + out)[:DND_MAX]


def dnd_clean(raw: Any) -> List[str]:
    """The list as it is stored. A line that can't be read (typed into the
    file) stays as it is: it does nothing, and the page says so."""
    out: List[str] = []
    for x in raw if isinstance(raw, list) else []:
        r = _dnd_rule(x)
        if r is not None:
            out.append(dnd_line(r))
        elif isinstance(x, str) and x.strip():
            out.append(" ".join(RX_CONTROL.sub(" ", x).split())[:200])
    return out[:DND_MAX]


def dnd_unread(raw: Any) -> List[str]:
    """The lines that can't be read."""
    return [x for x in raw if _dnd_rule(x) is None] \
        if isinstance(raw, list) else []


def dnd_only(raw: Any, dests: Any = None, printers: Any = None,
             gone: Any = None) -> List[str]:
    """The list without the ids that aren't here any more: dests: the
    destinations there are; gone: a printer that was removed."""
    out: List[str] = []
    for x in dnd_clean(raw):
        r = _dnd_rule(x)
        if r is not None:
            if dests is not None and r["dests"] is not None:
                r["dests"] = [d for d in r["dests"] if d in dests]
            if r["printers"] is not None:
                r["printers"] = [p for p in r["printers"] if p != gone]
            x = dnd_line(r)
        out.append(x)
    return out


def dnd_moved(raw: Any, dests: Any, printers: Any) -> List[str]:
    """A backup's list with the ids here: dests, printers: {its id there:
    the one here}. One that isn't here goes out of its list. One that is
    turned on by hand is off: it was on when the backup was made."""
    dests = dests if isinstance(dests, dict) else {}
    printers = dict(printers if isinstance(printers, dict) else {},
                    **{DND_OWN: DND_OWN})
    out: List[str] = []
    for x in dnd_clean(raw):
        r = _dnd_rule(x)
        if r is not None:
            for key, ids in (("dests", dests), ("printers", printers)):
                if r[key] is not None:
                    r[key] = [str(ids[i]) for i in r[key] if ids.get(i)]
            x = dnd_line(dict(r, dests=_dnd_ids(r["dests"]), until=0,
                              printers=_dnd_ids(r["printers"])))
        out.append(x)
    return out


def dnd_from_dests(dests: Any) -> List[str]:
    """From when each destination had its own times (do_not_disturb in its
    section, "; " between them): each different one once, for the
    destinations that had it and every printer."""
    had: Dict[str, List[str]] = {}
    for d in dests if isinstance(dests, list) else []:
        raw = d.get(DND_KEY) if isinstance(d, dict) else None
        for x in raw.split(";") if isinstance(raw, str) else []:
            for line in dnd_clean([x]):
                had.setdefault(line, []).append(str(d.get("id")))
    out: List[str] = []
    for line, ids in had.items():
        r = _dnd_rule(line)
        out.append(line if r is None else dnd_line(dict(
            r, dests=list(dict.fromkeys(ids)))))
    return out


def dnd_first() -> str:
    """The one there is before anything was saved (decided 26 Dec): turned
    off; turned on, only faults and errors for 8 hours."""
    name = i18n.t("srv.set.dnd.first").replace("%", "%25").replace(
        "#", "%23")
    return f"now 8h faults to=* on=* id=first name={name}"


def dnd_lines(raw: Any) -> List[str]:
    """[pushraker do_not_disturb]. Also with nothing in it: the one a new
    install has was removed."""
    items = dnd_clean(raw)
    return ["", f"[{DND_SECTION}]",
            "# <days> <from>-<to> <what> to=<destination ids, joined by +> "
            "on=<printer ids>",
            f"# (*: all, -: none, {DND_OWN}: Pushraker's own notifications;",
            "# in place of <days> <from>-<to>: now <hours>h or now stay, "
            "turned on on the page)"
            ] + [f"{n}: {x}" for n, x in enumerate(items, 1)]


def dnd_read(cfg: Any, dests: List[Dict[str, Any]]) -> List[str]:
    """The list from a settings file, with what its destinations still had
    of their own (taken out of them)."""
    out = [plain(v) for k, v in cfg[DND_SECTION].items()] \
        if cfg.has_section(DND_SECTION) else []
    out += dnd_from_dests(dests)
    if not out and not cfg.has_section(DND_SECTION):
        out = [dnd_first()]
    for d in dests:
        d.pop(DND_KEY, None)
    return dnd_clean([x for x in out if x])


def dnd_end(raw: Any, when: datetime.datetime, dest: Optional[str],
            printer: Optional[str]) -> Optional[datetime.datetime]:
    """Until when Do not disturb applies to them without a break, by the
    clock (when's time zone left out); None: not now. A week on: always."""
    start = at = when.replace(tzinfo=None, second=0, microsecond=0)
    rules = [r for r in dnd_rules(raw) if _dnd_for(r, dest, printer)
             and any(r[w] for w in DND_WHAT)]
    # (the ones turned on by hand: by the moment, on the same clock)
    by_hand = [start + datetime.timedelta(days=7) if r["until"] < 0
               else datetime.datetime.fromtimestamp(
                   r["until"], when.tzinfo).replace(tzinfo=None)
               for r in rules if _dnd_on(r, when)]
    while at - start < datetime.timedelta(days=7):
        ends = [e for r in rules for e in [_dnd_until(r, at)] if e] + [
            e for e in by_hand if e > at]
        if not ends:
            break
        at = max(ends)
    return at if at > start else None


def dnd_active(raw: Any, dests: List[str], zones: Dict[str, Any]
               ) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """The destinations and printers a set of times applies to now, each
    with until when: {"time": "07:00", "day": 0..6 when that is more than
    a day away, else None}; {} when it doesn't end. zones: {a printer's id:
    now, in its time zone}. Pushraker's own notifications: by the first
    printer's."""
    out: Dict[str, Dict[str, Dict[str, Any]]] = {"dests": {}, "printers": {}}
    left: Dict[Tuple[str, str], datetime.timedelta] = {}
    who = list(zones.items())
    who += [(DND_OWN, who[0][1])] if who else []
    for pid, moment in who:
        now = moment.replace(tzinfo=None, second=0, microsecond=0)
        for did in dests:
            end = dnd_end(raw, moment, did, pid)
            if end is None:
                continue
            long = end - now
            said = {} if long >= datetime.timedelta(days=7) else {
                "time": f"{end:%H:%M}", "day": end.weekday()
                if long > datetime.timedelta(days=1) else None}
            for kind, i in (("dests", did), ("printers", pid)):
                if i != DND_OWN and long > left.get(
                        (kind, i), datetime.timedelta()):
                    left[kind, i], out[kind][i] = long, said
    return out


def _dnd_for(r: Dict[str, Any], dest: Optional[str],
             printer: Optional[str]) -> bool:
    """Whether a set of times is for this destination and this printer
    (None: whichever)."""
    return r["dests"] != [] and r["printers"] != [] and not any(
        who is not None and ids is not None and who not in ids
        for who, ids in ((dest, r["dests"]), (printer, r["printers"])))


def _dnd_on(r: Dict[str, Any], when: datetime.datetime) -> bool:
    """Whether one that is turned on by hand is on at this moment."""
    return r["until"] < 0 or when.timestamp() < r["until"]


def _dnd_until(r: Dict[str, Any], when: datetime.datetime
               ) -> Optional[datetime.datetime]:
    """When a set of times that applies at this moment is over, by the
    clock; None: it doesn't apply."""
    if r["now"] or r["paused"]:
        return None
    now = when.hour * 60 + when.minute
    day = when.replace(tzinfo=None, hour=0, minute=0, second=0,
                       microsecond=0)
    ends = []
    if r["from"] < r["to"]:
        if when.weekday() in r["days"] and r["from"] <= now < r["to"]:
            ends.append(r["to"])
    else:
        # Over midnight (or a whole day from its start): the day it
        # started on is the one ticked
        if (when.weekday() - 1) % 7 in r["days"] and now < r["to"]:
            ends.append(r["to"])
        if when.weekday() in r["days"] and now >= r["from"]:
            ends.append(r["to"] + 24 * 60)
    return day + datetime.timedelta(minutes=max(ends)) if ends else None


def dnd_now(raw: Any, when: datetime.datetime, dest: Optional[str] = None,
            printer: Optional[str] = None) -> Dict[str, int]:
    """What Do not disturb does at a moment (when: in the printer's time
    zone) for this destination and this printer (DND_OWN: Pushraker's own
    notifications; None: whichever): {} nothing, else "off", or "lower"
    (the steps; of two sets of times, the larger number) and "faults"
    (every one that applies, together). By the day and the time the clock
    shows, so right on a day the clock changes."""
    out: Dict[str, int] = {}
    for r in dnd_rules(raw):
        if _dnd_for(r, dest, printer) and (
                _dnd_until(r, when) or _dnd_on(r, when)):
            for w in DND_WHAT:
                if r[w]:
                    out[w] = max(out.get(w, 0), r[w])
    if out.get("off"):
        return {"off": True}
    return out


def dnd_dark(raw: Any, when: datetime.datetime, printer: str,
             dests: Any = (), known: bool = True) -> bool:
    """Whether this printer's light is left off for pictures at a moment
    (when: in its time zone): Dark mode applies to it, or nothing is sent to
    any of dests (the ids of the destinations it sends to). known: the clock
    is right; while it isn't (after a power cut), whatever goes by it
    counts as on: better a dark picture than a light at night."""
    def on(r: Dict[str, Any]) -> bool:
        if not known:
            return not r["paused"] and bool(
                r["until"] if r["now"] else r["days"])
        return bool(_dnd_until(r, when) or _dnd_on(r, when))
    rules = [r for r in dnd_rules(raw)
             if (r["dark"] or r["off"] and dests) and on(r)]
    return any(r["dark"] and _dnd_for(dict(r, dests=None), None, printer)
               for r in rules) or bool(dests) and all(
        any(r["off"] and _dnd_for(r, d, printer) for r in rules)
        for d in dests)


def dnd_fault(rid: str, priority: str = "") -> bool:
    """Whether "Only faults and errors" lets a notification through."""
    if rid.startswith(("custom_", "macro_")) or rid == "macro":
        return priority == "max"
    return rid in DND_FAULT_ROWS


def _dnd_level(service: str, priority: str) -> Any:
    """How a service treats a priority: two with the same level arrive
    the same way."""
    if service == "pushover":
        return PUSHOVER_PRIORITY[priority]
    if service == "telegram":
        return priority in TELEGRAM_SILENT
    if service in ("discord", "discord_dm"):
        return (priority in TELEGRAM_SILENT, priority in DISCORD_PING)
    if service == "slack":          # a mention, or none
        return priority in ("high", "max")
    if service == "matrix":
        return priority in ("min", "low")
    if service == "bark":
        return {"min": 0, "low": 0, "default": 1}.get(priority, 2)
    if service in ("signal", "sms"):
        return ""
    return priority


def dnd_lowered(service: str, priority: str, steps: int = 1) -> str:
    """A priority lowered by so many steps, as the service has them: each
    is the next one down that arrives differently there (Pushover has high
    for both high and max: normal; Telegram has only with a sound and
    without: without; Discord: with a mention, with a sound, without). The
    lowest stays the lowest; email and a webhook have no priority."""
    if service in ("email", "webhook") or priority not in PRIORITIES:
        return priority
    for p in reversed(PRIORITIES[:PRIORITIES.index(priority)]):
        if steps < 1:
            break
        if _dnd_level(service, p) != _dnd_level(service, priority):
            priority = p
            steps -= 1
    return priority


class SecretsNotRestored(OSError):
    """Saving failed after the secrets were written, and the previous
    secrets couldn't be put back: something was changed."""


class ConfigError(Exception):
    """A setting that can't be used; `field`: which (its pushraker.conf
    name), when it's one. `every`: all of them, this one first."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(message)
        self.field = field
        self.dest = ""              # (whose field it is: a destination's)
        self.part = False           # (the rest of what it is about goes on)
        self.every: List["ConfigError"] = [self]


def refuse(found: List["ConfigError"]) -> None:
    """Raises the first of what is wrong, with all of them in it."""
    if found:
        found[0].every = list(found)
        raise found[0]


def problem_list(found: List["ConfigError"]) -> List[Dict[str, Any]]:
    """What is wrong, as the page is given it: once for each field."""
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for e in found:
        out.setdefault((e.dest, e.field), dict(
            {"field": e.field, "message": str(e)},
            **({"dest": e.dest} if e.dest else {}),
            **({"part": True} if e.part else {})))
    return list(out.values())


class Env:
    """What the printer offers, found at runtime by the component (or the
    harness): the settings can't know it on their own.

      cameras       Moonraker's enabled webcams: name -> {"snapshot": URL
                    the component fetches (absolute), "stream": the live
                    view's path or URL for the notification's link}
      spoolman_url  Spoolman's base URL when Moonraker has [spoolman], else ""
      error_index_url  the printer maker's error-code index, linked from
                    fault notifications ("" for none)
      name          the printer's default name
      rows_unavailable  rows the printer can't produce (off by default and
                    left off the page unless turned on in pushraker.conf)
      rows_missing  rows for hardware the printer doesn't have (a chamber,
                    driver temperatures): left off the page even when on;
                    their settings stay as saved
      preprint      the printer has pre-print calibrations (the Print
                    started row's checkbox)
      time_methods  [{"id", "label", "help"}] the time-left methods on
                    offer, and time_default the printer's default;
                    time_note: which was the most accurate on this model,
                    where that was measured, "" elsewhere
      bridge_url    pushraker's own live view of the camera (standalone,
                    a Bambu Lab printer), "" when there's none or its
                    address isn't set
      known         the printer has said what it is since Pushraker started:
                    False while it's off (time_default is then not its own)
      chamber       its chamber sensor, as the printer names it (Load
                    example); "": none
      app_urls      the maker's app as UI link choices: [{"menu": Fill
                    in's entry, "button": the notification button's name,
                    "url"}] (one per phone system)
    """

    def __init__(self, cameras: Optional[Dict[str, Dict[str, str]]] = None,
                 spoolman_url: str = "",
                 error_index_url: str = "", name: str = "Printer",
                 rows_unavailable: Sequence[str] = (),
                 rows_missing: Sequence[str] = (),
                 preprint: bool = False,
                 time_methods: Optional[List[Dict[str, str]]] = None,
                 time_default: str = "blend",
                 time_note: str = "",
                 app_urls: Optional[List[Dict[str, str]]] = None,
                 bridge_url: str = "",
                 mmu_ui: Optional[List[Dict[str, Any]]] = None,
                 printer_host: str = "", ui_path: str = "",
                 picture_light: bool = False,
                 mmu: bool = False, mute_url: str = "",
                 fault_codes: Optional[Dict[str, str]] = None,
                 own_spools: bool = False,
                 spool_notes: Optional[Dict[str, str]] = None,
                 known: bool = True, chamber: str = "",
                 no_web_page: bool = False) -> None:
        self.known = known
        # The printer is known to have no web page of its own, nor its
        # maker's app to open: there is no Web UI button
        self.no_web_page = no_web_page
        self.chamber = chamber
        # The printer itself knows what is left on its spools (a Bambu Lab
        # printer's AMS), and what its two notifications need, for their
        # rows; empty: nothing there to know it now, the rows aren't shown
        self.own_spools = own_spools
        self.spool_notes = dict(spool_notes or {})
        # The Mute this print button's page (pushraker.mute), "" when
        # Pushraker's address isn't known; the print's key is added when
        # a notification is sent
        self.mute_url = mute_url
        # A printer whose faults have codes: {"example": a code as it
        # writes them, "pattern": what one looks like (mute.code_key)};
        # empty: General has no Mute error codes
        self.fault_codes = dict(fault_codes or {})
        # An MMU's plugin is in use here (the page says what the light for
        # pictures does during its filament changes)
        self.mmu = mmu
        # The printer has a light Pushraker can turn on for pictures
        self.picture_light = picture_light
        self.cameras = cameras or {}
        # The printer's own network address (where Pushraker reaches it):
        # an MMU panel's link when General has no address
        self.printer_host = printer_host
        # Its own web page's port and path (its harness's web_page), the
        # Web UI button's default; "" when that isn't known
        self.ui_path = ui_path
        # This printer's MMUs' web panels (their plugins' MMU_UI): [{"name",
        # "port", "path"}]
        self.mmu_ui = list(mmu_ui or [])
        self.bridge_url = bridge_url
        self.app_urls = list(app_urls or [])
        self.time_methods = time_methods or []
        self.time_default = time_default
        self.time_note = time_note
        self.preprint = preprint
        self.rows_unavailable = set(rows_unavailable)
        self.rows_missing = set(rows_missing)
        self.spoolman_url = spoolman_url.rstrip("/")
        self.error_index_url = error_index_url
        self.name = name


# ---- defaults and storage ---------------------------------------------

def defaults(name: str = "Printer",
             unavailable: Sequence[str] = ()) -> Dict[str, Any]:
    """The settings a new install starts with. Rows the printer can't
    produce start off (push and email), so they don't show on its page;
    turned on in pushraker.conf, they show and work as any other."""
    s = _defaults(name)
    for rid in unavailable:
        if rid in s["rows"]:
            s["rows"][rid]["enabled"] = False
            s["rows"][rid]["email"] = False
    return s


# The kinds with something looked up as they are saved (dest_lookups)
LOOKED_UP = ("telegram", "discord_dm")

# The topic of settings from before 0.5 that name none
OLD_TOPIC = "printer"

# A new destination's settings (all kinds: the page keeps what was typed
# when the type changes; pushraker.conf holds its own kind's)
DEST_DEFAULTS: Dict[str, Any] = {
    "server": "",
    # (none: a topic nobody typed is one anyone could guess. "printer" was
    # the default until 0.5: parse_destinations, migrate_destinations)
    "topic": "",
    "auth": "none",
    "username": "",
    "pushover_user": "",
    "pushover_device": "",
    "gotify_server": "",
    "telegram_chat": "",
    "discord_user": "",
    # The Telegram chat or Discord user of the printer these settings are
    # couldn't be looked up (the message): marked, looked up again before
    # each notification. In memory only: standalone's printers share the
    # file, and one's failed lookup is nothing to another
    "lookup_failed": "",
    "discord_mention": "",
    # Slack, Matrix, Signal... (services.py): the server's address, the
    # account beside the token, each printer's channel, who is mentioned
    "service_server": "",
    "service_user": "",
    "service_channel": "",
    "service_mention": "",
    # SMS: what its provider calls the key, the sender, the recipient and
    # the text, and how they are sent (json, form)
    **{k: "" for k in services.SMS_FIELDS},
    "secret": "",
    "secret_for": "",       # the service the push secret belongs to
    "email_host": "",
    "email_port": 587,
    "email_security": "starttls",
    "email_check_certificate": "true",
    "email_username": "",
    "email_password": "",
    "email_password_for": "",   # the SMTP server and account it's for
    "email_from": "",
    "email_to": "",
    "webhook_url": "",
}


def _defaults(name: str) -> Dict[str, Any]:
    return {
        "format": SETTINGS_FORMAT,
        "enabled": False,
        # Where notifications go (new_destination: what each one holds)
        "destinations": [],
        "printer_url": "",
        # The printer's remote access IP or hostname (General): the Web UI
        # and Live Camera buttons are http://<it><their own port and
        # path>; printer_url and live_camera are made from them
        "remote_host": "",
        # The Live Camera link where the UI link doesn't give one (a
        # Bambu Lab printer): "" none, "bridge" pushraker's own live view,
        # or an address
        "live_camera": "",
        "camera": "",           # a camera's name; "": see camera_none
        # "" chosen on purpose (in the file: camera: none); otherwise an
        # empty camera is the printer's own, if it has one
        "camera_none": False,
        # The printer's light on while its camera takes a picture for a
        # notification, then as it was (lights.py)
        "picture_light": False,
        # A camera flipped or rotated in Fluidd or Mainsail: its pictures
        # too. auto: where they surely come as its video does (turn.py)
        "picture_turn": "auto",
        "name": name,
        # "browser": the time zone of the browser the page was last saved
        # from (browser_timezone); or a time zone of its own
        "timezone": "browser",
        "browser_timezone": "",
        # The Klipper console lines about sends: all, failures or none
        "console": "all",
        "layers_complete": 2,
        # Print-by-object: "layer N complete" and "Print complete" for
        # each object, or once per print job
        "first_layer_objects": "each",
        "filament_change_events": "loaded,unloaded",
        "complete_objects": "each",
        "filament_low_percent": 10,
        "filament_low_grams": 50,
        "filament_unknown": True,
        # External notifications: G-code and macros may send them (the
        # incoming webhooks have their own URLs)
        "external_gcode": True,
        # Notification history: this printer's notifications are kept
        # (off: deleted, and none kept; the system notifications are kept
        # whatever it says)
        "history_enabled": True,
        # Pushraker's macros on this printer, an earlier version of them:
        # brought up to date when Pushraker starts
        "macros_update": True,
        "hooks": [],
        # The Progress row: which of 25, 50, 75 % it reports
        "progress_marks": "25,50,75",
        # The Progress row's three percentages, one per mark slot (the
        # slots keep their names 25, 50, 75: progress_marks ticks them)
        "progress_values": "25,50,75",
        # Only for prints longer than this many minutes (0: for every print)
        "progress_over": 30,
        # The Progress row on Discord and Telegram: one message that is
        # updated (component.LIVE_ROW), in place of one at each mark
        "progress_update": False,
        # Time-left method (component.TIME_METHODS and the printer's own);
        # "" for the printer's default
        "time_left": "",
        # "Push notifications" in Mainsail's sidebar (sidebar.py): shown,
        # hidden (off by default: it writes to Mainsail's config folder)
        "mainsail_link": "hidden",
        "driver_temp": 105,     # °C, X or Y stepper driver (row: driver_hot)
        "bed_cool_temp": 40,    # °C, the bed after a print (row: bed_cooled)
        "reconnect_minutes": 10,  # min unreachable (row: reconnected)
        # Maintenance due sent again while a job is due: every so many
        # days (0: never), so many times (0: until it is done)
        "maintenance_repeat_days": 0,
        "maintenance_repeat_times": 0,
        # Seconds before a confirmation's red button works (Reset, Remove,
        # Restore, Discard changes...); 0: no countdown. Only in the file
        "countdown": 3,
        # layers before a pause in the file (row: upcoming_pause)
        "upcoming_pause_layers": 3,
        "report_interval": 30,  # minutes of print time between status reports
        "dryer_humidity": 40,   # %RH in a dryer chamber (row: dryer_humid)
        "mmu_humidity": 40,     # %RH in an MMU (row: mmu_humid)
        "disk_limit": "",       # "800" (MB) or "5%" (row: disk_full)
        # Software updates: when to check (times, days, in the time zone
        # above), whether to repeat what was already reported (changes:
        # only when something new turns up; always), and the update
        # manager entries left out (comma-separated)
        "update_times": updmod.DEFAULT_TIMES,
        "update_days": updmod.DEFAULT_DAYS,
        "update_notify": updmod.DEFAULT_NOTIFY,
        "update_ignore": "",
        # Error codes that send no notification of their own (General ›
        # Mute error codes; pushraker.mute), comma-separated
        "mute_codes": "",
        # Print cost (General; cost.py), for the values event.cost and
        # job.cost: the currency; the price per kilogram by material where
        # Spoolman has none, before the file's ("PLA=20, PETG=24.5,
        # other=30"); the printer's average power (W) and the price of a
        # kWh ("" for either: electricity isn't counted)
        "cost_currency": "",
        "cost_per_kg": "",
        "cost_watts": "",
        "cost_kwh": "",
        "rows": {r[0]: {"enabled": r[3], "priority": r[4],
                        "email": r[7], "to": None}
                 for r in ROWS},
        # Each destination's channel for this printer (ntfy topic, email
        # recipients, Telegram chat, Discord user), by destination id; a
        # destination missing here uses its own (settings from before)
        "dest_channels": {},
        # The system notifications' own channel for a destination (empty:
        # the printer's that sends them)
        "system_channels": {},
        # Do not disturb: the whole of Pushraker's (DND_KEY above)
        "do_not_disturb": [dnd_first()],
        # The notifications' buttons (DEFAULT_BUTTONS, clean_buttons)
        "buttons": json.loads(json.dumps(DEFAULT_BUTTONS)),
        # A plugin's web page for this printer, typed in its Settings in
        # place of the default (plugin id: address); none: the default
        "plugin_links": {},
        # Each notification's template and image, where they differ from
        # the default: {key: {title, contents, image, camera, remaining}}.
        # What isn't here follows the default, also after an upgrade.
        "templates": {},
        # Maintenance reminders, the user's own list: {id, name, every
        # (print hours), used (counted when it was put on the list: a
        # backup's)}.
        # What is counted since is in maintenance.json (maintenance.py)
        "reminders": [],
        # Notifications of the user's own: [pushraker custom <name>]
        "custom": [],
        # ...and the ones in the file that couldn't be loaded, kept as
        # typed (custom_kept); a reset of the custom notifications takes
        # them too
        "custom_kept": [],
    }


def escape_text(text: str) -> str:
    """Line breaks on one INI line."""
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def unescape_text(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n"
                  else m.group(1), text)


SECTION = "pushraker"
CUSTOM_SECTION = "pushraker custom "

# Custom notifications: a name (letters, digits, _; it's how G-code fires
# one: RESPOND PREFIX=notify_custom MSG=pushraker.<name>), a condition (a Jinja
# expression, evaluated every few seconds: sent when it turns true; or at
# each layer change, tool change... : sent when true), and a template like
# the built-in ones
CUSTOM_MAX = 20
RX_CUSTOM_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
# pushraker.<name> in templates: a built-in notification's or pushraker's
# own, so not a custom notification's name
PUSHRAKER_NAMES = ("enabled", "version", "started", "push", "email", "last",
                   "failed")
CUSTOM_IMAGES = ("none", "render", "camera")
CUSTOM_REPEATS = ("change", "job", "job_pause", "minutes")
# When the condition is evaluated: every few seconds (poll), or at each
# layer change, tool change, next object (printing by object), excluded
# object, 1% of progress, console line
CUSTOM_EVALUATES = ("poll", "layer", "tool", "object", "excluded",
                    "progress", "console")
WHEN_MAX = 1000
CUSTOM_DEFAULT = {
    "enabled": True, "priority": "default", "email": False, "to": None,
    "when": "",
    "title": "🔔 {{ machine.name }} {{ event.name }}",
    # Empty: the editor shows an example; sent empty, the title stands alone
    "contents": "",
    "image": "camera", "camera": "", "topic": "", "card": True, "limit": 0,
    "buttons": NOTE_BUTTONS_DEFAULT,
    "repeat": "change", "repeat_minutes": 10, "evaluate": "poll",
    CONDITIONS: {},
}
# Those of them that follow their default until they are changed, besides
# what its line says (on, its priority)
CUSTOM_FOLLOW = ("evaluate", "title", "contents", "image", "camera", "topic",
                 "card", "limit", "buttons", "repeat")


# ---- what was never changed follows the default (docs/design.md) ----------

def _row_words(r: Dict[str, Any]) -> List[str]:
    """A notification's line, as its words: on or off, its priority, and
    (while it goes by push and email being on) email or not."""
    return ["on" if r.get("enabled") else "off", str(r.get("priority"))] + (
        ["email" if r.get("email") else "no_email"]
        if r.get("to") is None else [])


def unchanged(r: Dict[str, Any], base: Dict[str, Any],
              s: Optional[Dict[str, Any]] = None, rid: str = "") -> List[str]:
    """The words of a notification that are its default's: written with it
    (unchanged=on+default), so that a version with another default knows
    that nobody chose them. With a list of destinations it is that list
    that was chosen or not, by the destinations there are (s; None: not
    known): "off" with a list that is what a default of off gives (a
    webhook gets those too)."""
    theirs = _row_words(dict(base, to=None))
    if r.get("to") is None:
        return [w for w in _row_words(r) if w in theirs]
    same = s is not None and set(r["to"]) == set(
        row_to(s, dict(base, to=None), rid))
    return (theirs[:1] + theirs[2:] if same else []) + [
        w for w in _row_words(r)[1:] if w in theirs]


def follow_row(r: Dict[str, Any], words: Sequence[str],
               base: Dict[str, Any], may_start: bool = True) -> None:
    """A notification as stored, its words that were the default's (words)
    as today's default. One changed by hand since isn't what `words` says,
    and stays. may_start False: never turned on by it (hardware the
    printer doesn't have)."""
    mine, now = _row_words(r), "on" if base["enabled"] else "off"
    said = [w for w in words if w in ("on", "off")]
    # (a list of destinations by the default: also when only email accounts
    # get it by another default now)
    mail = {"email": True, "no_email": False}
    old = [mail[w] for w in words if w in mail] \
        if r.get("to") is not None else []
    if said and (now not in said or (old and old[0] != bool(base["email"]))) \
            and (may_start or not base["enabled"]) and (
            mine[0] in said if r.get("to") is None
            else bool(r.get("enabled")) == bool(r["to"])):
        r["enabled"] = bool(base["enabled"])
        if r.get("to") is not None or base["enabled"]:
            # (its destinations: the ones the default gives. Without a
            # list, from 0.4, email is a choice of its own: below)
            if r.get("to") is not None:
                r["email"] = bool(base["email"])
            r["to"] = None
    if mine[1] in words:
        r["priority"] = base["priority"]
    if len(mine) > 2 and mine[2] in words and (
            may_start or not base["email"]):
        r["email"] = bool(base["email"])


def _old_words(r: Dict[str, Any], old: Any,
               s: Optional[Dict[str, Any]] = None, rid: str = "") -> List[str]:
    """The same for a notification stored by a version that didn't say:
    what was its default then."""
    if not old:
        return []
    if rid == "updates" and r.get("to") == []:
        # (the only one those versions didn't give a webhook by default:
        # nobody took it off there, so it goes by today's)
        r["to"] = None
    return unchanged(r, dict(zip(("enabled", "priority", "email"), old)),
                     s, rid)


def _only_data(s: Dict[str, Any], r: Dict[str, Any], rid: str) -> bool:
    """A notification with no destination but those that get every one."""
    return set(r.get("to") or []) <= set(row_to(s, {}, rid))


def never_offered(s: Dict[str, Any], rid: str,
                  unavailable: Sequence[str]) -> bool:
    """A notification this printer can't send now, and which is off: the
    page doesn't show it, so nobody turned it off. Stored as its default,
    to be on once the printer can (a plugin, new hardware, a harness that
    learned it): with the destinations' list a save gives every one of
    them, it stayed off for good."""
    r = s["rows"][rid]
    return rid in unavailable and _only_data(s, r, rid) and (
        r.get("to") is not None or not r.get("enabled"))


def _follow_old_lists(s: Dict[str, Any], sec: Any,
                      fresh: Dict[str, Any],
                      newly: Sequence[str] = ()) -> None:
    """The rest of parse_section for a file from before format 3, once the
    destinations are read: a notification with a list of them, on or off
    by a default that is another now. fresh: the rows of a new install.
    newly: those that this printer couldn't send in those versions."""
    if _format_of(sec) >= 3:
        return
    for rid in ROW_IDS:
        row = s["rows"][rid]
        if sec.get(rid) and row.get("to") is not None:
            words = _old_words(row, old_defaults.ROWS.get(rid), s, rid)
            if rid in newly and _only_data(s, row, rid):
                words = ["off"]
            follow_row(row, [w for w in words if w not in PRIORITIES],
                       row_default(rid), bool(fresh[rid]["enabled"])
                       or not ROW[rid][3])


def row_default(rid: str) -> Dict[str, Any]:
    return {"enabled": ROW[rid][3], "priority": ROW[rid][4],
            "email": ROW[rid][7]}


def _with_dests(dests: Any) -> Optional[Dict[str, Any]]:
    """Destinations as JSON has them, for unchanged() (None: not there)."""
    return {"destinations": [
        d for d in dests if isinstance(d, dict) and isinstance(
            d.get("id"), str) and isinstance(d.get("type"), str)]} \
        if isinstance(dests, list) else None


def mark_rows(rows: Any, dests: Any = None) -> Any:
    """Notifications to keep as JSON (a backup, standalone's own), each
    saying what is its default's. dests: the destinations there are."""
    s = _with_dests(dests)
    return {rid: dict(r, unchanged=unchanged(r, row_default(rid), s, rid))
            if rid in ROW and isinstance(r, dict) else r
            for rid, r in (rows or {}).items()}


def follow_rows(rows: Any, dests: Any = None) -> Any:
    """mark_rows read back, or from a version that didn't say."""
    out, s = {}, _with_dests(dests)
    for rid, r in (rows or {}).items():
        if rid in ROW and isinstance(r, dict):
            r = dict(r)
            words = r.pop("unchanged", None)
            follow_row(r, words if isinstance(words, list) else _old_words(
                r, old_defaults.ROWS.get(rid), s, rid), row_default(rid))
        out[rid] = r
    return out


def _same(key: str, value: Any, old: Dict[str, Any]) -> bool:
    return key in old and value == old[key] and \
        isinstance(value, bool) == isinstance(old[key], bool)


def custom_rid(name: str) -> str:
    """The component's name for a custom notification."""
    return f"custom_{name}"


def option_key(rid: str, what: str) -> str:
    """The option of a notification's email accounts, webhooks or names
    (what: email, webhook, names) in render_options. A custom one's has a
    dot, which no name has: "door"'s email isn't "door_email"'s push."""
    return f"{rid}{'.' if rid.startswith('custom_') else '_'}{what}"


def clean_to(raw: Any) -> Optional[List[str]]:
    """A notification's destinations (ids), or None: chosen the old way
    (push on, email on)."""
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out: List[str] = []
    for x in raw:
        x = str(x)
        if RX_DEST_ID.fullmatch(x) and x not in out:
            out.append(x)
    return out


def _to_part(r: Dict[str, Any]) -> str:
    return "" if r.get("to") is None else ", to=" + "+".join(r["to"])


def when_template(when: str) -> str:
    """A condition as a template that reads "1" when it's true."""
    return "{% if (" + (when or "false") + ") %}1{% endif %}"


def when_error(message: str, when: str = "") -> str:
    """A mistake in a condition, in the user's terms: the condition is
    checked inside brackets of pushraker's own (when_template), and one
    that ends too soon ("temperature >") was reported as an unexpected
    ")" or "}" the user never typed."""
    if when.count(")") > when.count("(") or "}" in when:
        return message      # (a bracket of the user's own is the mistake)
    if re.search(r"unexpected '[)}]'|unexpected end of template|"
                 r"got 'end of statement block'", message):
        head = re.match(r"(line \d+: )", message)
        return (head.group(1) if head else "") + \
            i18n.t("srv.set.custom.when_unfinished")
    return message


def clean_custom(items: Any, strict: bool = False) -> List[Dict[str, Any]]:
    """The custom notifications, checked. strict (saving from the page):
    a mistake is refused with what and where; otherwise the bad one is
    left out."""
    from . import engine
    if not isinstance(items, list):
        if strict:
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        return []
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for raw in items[:CUSTOM_MAX] if not strict else items:
        try:
            if not isinstance(raw, dict):
                raise ConfigError(i18n.t("srv.set.invalid_request"))
            c = dict(CUSTOM_DEFAULT)
            name = str(raw.get("name") or "").strip()
            if not RX_CUSTOM_NAME.fullmatch(name):
                raise ConfigError(
                    i18n.t("srv.set.custom.name_bad", name=name))
            if name.lower() in seen:
                raise ConfigError(i18n.t("srv.set.custom.name_twice",
                                         name=name))
            if strict and name.lower() in {r[0] for r in ROWS} | set(
                    PUSHRAKER_NAMES):
                raise ConfigError(
                    i18n.t("srv.set.custom.name_taken", name=name))
            c["name"] = name
            c["enabled"] = bool(raw.get("enabled", c["enabled"]))
            c["email"] = bool(raw.get("email", c["email"]))
            c["to"] = clean_to(raw.get("to", c["to"]))
            if c["to"] is not None:
                c["enabled"] = bool(c["to"])
            if raw.get("priority") in PRIORITIES:
                c["priority"] = raw["priority"]
            c["when"] = clean_text(raw.get("when", ""), WHEN_MAX).strip()
            c["title"] = clean_text(raw.get("title", c["title"]), TITLE_MAX)
            c["contents"] = clean_text(raw.get("contents", c["contents"]),
                                       CONTENTS_MAX)
            image = str(raw.get("image") or c["image"])
            if image not in CUSTOM_IMAGES:
                raise ConfigError(i18n.t("srv.set.custom.no_image", name=name))
            c["image"] = image
            cam = str(raw.get("camera", c["camera"]) or "")
            if not RX_CAMERA.fullmatch(cam):
                raise ConfigError(i18n.t("srv.set.custom.camera_bad"))
            c["camera"] = cam
            topic = str(raw.get("topic", c["topic"]) or "").strip()
            if topic and not RX_TOPIC.fullmatch(topic):
                raise ConfigError(i18n.t("srv.set.custom.topic_bad", name=name))
            c["topic"] = topic
            c["card"] = bool(raw.get("card", c["card"]))
            limit = clean_limit(raw.get("limit", c["limit"]))
            if limit is None:
                raise ConfigError(i18n.t("srv.set.custom.no_limit", name=name))
            c["limit"] = limit
            own = clean_note_buttons(raw.get("buttons", c["buttons"]))
            if own is None:
                raise ConfigError(i18n.t("srv.set.custom.no_button", name=name))
            c["buttons"] = own
            repeat = str(raw.get("repeat") or c["repeat"])
            if repeat not in CUSTOM_REPEATS:
                raise ConfigError(i18n.t("srv.set.custom.no_repeat", name=name))
            c["repeat"] = repeat
            try:
                minutes = int(raw.get("repeat_minutes", c["repeat_minutes"]))
            except (TypeError, ValueError, OverflowError):
                minutes = 0
            if not 1 <= minutes <= 1440:
                raise ConfigError(i18n.t("srv.set.custom.repeat_range",
                                         name=name))
            c["repeat_minutes"] = minutes
            evaluate = str(raw.get("evaluate") or c["evaluate"])
            if evaluate not in CUSTOM_EVALUATES:
                raise ConfigError(i18n.t("srv.set.custom.no_evaluate",
                                         name=name))
            c["evaluate"] = evaluate
            set_ = clean_conditions(raw.get(CONDITIONS) or {}, [
                when_template(c["when"]), c["title"], c["contents"]]
                if strict else None)
            if set_ is None and strict:
                raise ConfigError(i18n.t("srv.set.tpl.conditions",
                                         notification=name))
            # (in the file, a mistake in them loses them, never the
            # notification)
            c[CONDITIONS] = set_ or {}
            for field, text in (("When", when_template(c["when"])),
                                ("title", c["title"]),
                                ("contents", c["contents"])):
                # (a When is all expression; a title or a message only
                # inside its {{ }} and {% %})
                left = next(iter(
                    engine.unfilled(c["when"]) if field == "When"
                    else engine.placeholders(text)), None)
                if left:
                    raise ConfigError(i18n.t("srv.set.custom.number",
                                             name=name,
                                             value=left))
                bad = engine.check(text, evaluate if field == "When" else "")
                if bad:
                    if field == "When":
                        bad = when_error(bad, c["when"])
                    raise ConfigError(i18n.t(
                        {"When": "srv.set.custom.bad_when",
                         "title": "srv.set.custom.bad_title",
                         "contents": "srv.set.custom.bad_contents"}[field],
                        name=name, why=bad))
        except ConfigError:
            if strict:
                raise
            continue
        seen.add(name.lower())
        out.append(c)
    if strict and len(out) > CUSTOM_MAX:
        raise ConfigError(i18n.t("srv.set.custom.max", max=CUSTOM_MAX))
    return out


def _setting(key: str, text: Any, default: bool) -> str:
    """A setting's line; at its default a comment, which follows a later
    version's."""
    return f"{'# ' if default else ''}{key}: {text}".rstrip()


def _row_line(r: Dict[str, Any], base: Dict[str, Any],
              s: Dict[str, Any], rid: str = "", never: bool = False) -> str:
    """never: nobody was offered it, so its "off" is the default's."""
    same = unchanged(r, base, s, rid)
    if never:
        same = ["off"] + [w for w in same if w not in ("on", "off")]
        if not r["email"] and "no_email" not in same:
            same.append("no_email")
    # (with an empty list it is off: "on" with one is typed by hand)
    on = r["enabled"] and r.get("to") != []
    return f"{'on' if on else 'off'}, {r['priority']}, " \
        f"{'email' if r['email'] else 'no_email'}" + _to_part(r) + (
            ", unchanged=" + "+".join(same) if same else "")


def custom_lines(s: Dict[str, Any]) -> List[str]:
    """The custom notifications as [pushraker custom <name>] sections."""
    lines: List[str] = []
    for c in s.get("custom") or []:
        lines += ["", f"[{CUSTOM_SECTION}{c['name']}]",
                  "notification: " + _row_line(c, CUSTOM_DEFAULT, s),
                  f"when: {escape_text(c['when'])}"]
        for key, text in (
                ("evaluate", c["evaluate"]), ("title", escape_text(c["title"])),
                ("contents", escape_text(c["contents"])),
                ("image", c["image"]), ("camera", camera_line(c["camera"])),
                ("topic", c["topic"]),
                ("card", "true" if c["card"] else "false"),
                ("limit", c["limit"]),
                ("buttons", c.get("buttons") or NOTE_BUTTONS_DEFAULT),
                ("repeat", c["repeat_minutes"] if c["repeat"] == "minutes"
                 else c["repeat"]),
                *([(CONDITIONS, conditions_line(c[CONDITIONS]))]
                  if c.get(CONDITIONS) else [])):
            lines.append(_setting(key, text, c.get(key) == CUSTOM_DEFAULT[key]
                                  and c["repeat"] != "minutes"
                                  if key == "repeat" else
                                  c.get(key) == CUSTOM_DEFAULT[key]))
    # The ones that couldn't be loaded (custom_kept): written back as
    # they were, never lost to the next save
    names = {str(c["name"]).lower() for c in s.get("custom") or []}
    for k in s.get("custom_kept") or []:
        if not isinstance(k, dict) or not k.get("name"):
            continue
        name, items = str(k["name"]), k.get("items") or {}
        # (one of that name there or made on the page since: two sections
        # of one name would be read as one. With nothing else wrong with
        # it, it gets a name that doesn't load, or it would turn itself on)
        name = _free_name(name, names, "-" if name.lower() in names
                          and clean_custom([_custom_item(items, name)])
                          else "_")
        names.add(name.lower())
        lines += _kept_lines(CUSTOM_SECTION + name, items)
    return lines


def _free_name(name: str, taken: Set[str], sep: str = " ",
               most: int = 32) -> str:
    """`name`, or with the first free number after it (taken: in lower
    case)."""
    n, out = 1, name
    while out.lower() in taken:
        n += 1
        end = f"{sep}{n}"
        out = name[:most - len(end)].rstrip() + end
    return out


def _kept_lines(section: str, items: Any) -> List[str]:
    """A section that couldn't be read, written back as it was."""
    return ["", NOT_LOADED, f"[{section}]"] + [
        f"{key}: " + str(v).replace("\n", "\n  ")
        for key, v in items.items()]


NOT_LOADED = "# Not loaded (a mistake in it or its name, or a newer " \
    "Pushraker's): fix it here or delete it"


def _custom_item(sec: Any, name: str, old: bool = False) -> Dict[str, Any]:
    """A [pushraker custom <name>] section, as clean_custom takes one. old:
    from a version that wrote the defaults too."""
    c: Dict[str, Any] = {"name": name}
    row = {k: CUSTOM_DEFAULT[k] for k in ("enabled", "priority", "email",
                                          "to")}
    if sec.get("notification"):
        words = _parse_row(row, sec.get("notification"))[1]
        follow_row(row, _old_words(row, [old_defaults.CUSTOM[k] for k in (
            "enabled", "priority", "email")]) if old else words,
            CUSTOM_DEFAULT)
    c.update(row)
    for key in ("when", "title", "contents"):
        if key in sec:
            c[key] = unescape_text(sec.get(key).strip())
    for key in ("image", "topic", "limit", "buttons"):
        if key in sec:
            c[key] = plain(sec.get(key))
    if CONDITIONS in sec:
        c[CONDITIONS] = clean_conditions(sec.get(CONDITIONS)) or {}
    if "camera" in sec:
        c["camera"] = plain_camera(sec.get("camera"))
    if "card" in sec:
        c["card"] = truthy(plain(sec.get("card")))
    if "evaluate" in sec:
        c["evaluate"] = plain(sec.get("evaluate")).lower()
    repeat = plain(sec.get("repeat") or "").lower()
    # (not isdigit: "\u00b2" is a digit to it, and int() refuses it)
    if repeat.isdecimal() and len(repeat) <= 6:
        c["repeat"], c["repeat_minutes"] = "minutes", int(repeat)
    elif repeat:
        c["repeat"] = repeat
    if old:
        for key in CUSTOM_FOLLOW:
            if key in c and str(c[key]) == str(old_defaults.CUSTOM[key]):
                del c[key]
    return c


def read_custom(cfg: Any) -> Tuple[List[Dict[str, Any]],
                                   List[Dict[str, Any]]]:
    """The [pushraker custom <name>] sections of pushraker.conf: the ones
    that load, and the ones that don't (a mistake typed in the file,
    something a newer Pushraker wrote, a template an update no longer
    accepts, a name there twice, more than CUSTOM_MAX): their lines as
    they are, so that a save writes them back. Left out as they used to
    be, the next save of anything else deleted them for good."""
    old = _format(cfg) < 3
    loaded: List[Dict[str, Any]] = []
    kept: List[Dict[str, Any]] = []
    for sec_name in cfg.sections():
        name = sec_name[len(CUSTOM_SECTION):].strip()
        if not sec_name.startswith(CUSTOM_SECTION) or not name:
            continue
        sec = cfg[sec_name]
        got: List[Dict[str, Any]] = []
        if len(loaded) < CUSTOM_MAX and not any(
                c["name"].lower() == name.lower() for c in loaded):
            got = clean_custom([_custom_item(sec, name, old)])
        if got:
            loaded += got
            continue
        kept.append({"name": name,
                     "items": {k: str(v) for k, v in sec.items()}})
        logging.warning("[pushraker] custom notification %s couldn't be "
                        "loaded (a mistake in it): kept in the settings "
                        "file as it is", name)
    return loaded, kept


def parse_custom(cfg: Any) -> List[Dict[str, Any]]:
    """The [pushraker custom <name>] sections of pushraker.conf that
    load."""
    return read_custom(cfg)[0]


SECRETS_SECTION = "pushraker"
CONF_NAME = "pushraker.conf"
SECRETS_NAME = "pushraker.secrets"


def section_lines(s: Dict[str, Any],
                  unavailable: Sequence[str] = ()) -> List[str]:
    """pushraker.conf as written: every setting on its own line, the
    rows as on|off, priority, image|no_image, email|no_email.
    unavailable: the notifications this printer can't send now."""
    base = _defaults("Printer")
    lines = [
        f"[{SECTION}]",
        "# pushraker settings. Edit here or on the notifications page; the",
        "# component re-reads this file when it changes. Tokens and passwords",
        f"# are in {SECRETS_NAME} next to printer_data/config (never here).",
        "# A setting with a # before it was never changed: it is at its",
        "# default, also when a later version has another one. To change it,",
        "# take the # away and write another value.",
        "# To remove Pushraker from a printer:",
        f"# {DOCS_MAIN}docs/guide.md#removing-by-hand",
        f"format: {SETTINGS_FORMAT}",
    ]
    for key in BOOL_FIELDS + STRING_FIELDS + INT_FIELDS:
        v = s[key]
        same = key not in FACTS and v == base[key]
        if key in BOOL_FIELDS:
            v = "true" if v else "false"
        elif key == "name":
            v = name_line(v)
        elif key == "camera":
            if s.get("camera_none") and not v:
                v, same = "none", False
            else:
                v = camera_line(v)
        elif key == "printer_url" and not v:
            # (left empty here it once meant no Web UI button)
            continue
        lines.append(_setting(key, v, same))
        if key == "printer_url" and s.get(OLD_FILE):
            lines += ["# Whether that port and path is the printer's own "
                      "isn't known yet",
                      f"{UI_UNKNOWN}: unknown"]
    lines += ["# <notification>: on|off (push), <priority>, "
              "email|no_email, to=<destination ids, joined by +>,",
              "# unchanged=<what in the line is its default, and follows it>"]
    for rid in ROW_IDS:
        lines.append(f"{rid}: " + _row_line(
            s["rows"][rid], row_default(rid), s, rid,
            never_offered(s, rid, unavailable)))
    lines.append("# Each destination's channel for this printer (topic, "
                 "recipients, chat), by id")
    lines.append("dest_channels: " + json.dumps(
        s.get("dest_channels") or {}, ensure_ascii=False))
    if s.get("system_channels"):
        lines.append("# The same, for the system notifications")
        lines.append("system_channels: " + json.dumps(
            s.get("system_channels") or {}, ensure_ascii=False))
    lines.append("# Notification buttons/links: three slots and the fault "
                 "button (kind: none|ui|camera|error|custom; auto: its "
                 "default)")
    bt = buttons_stored(s.get("buttons") or DEFAULT_BUTTONS)
    lines.append(_setting("buttons", json.dumps(bt, ensure_ascii=False),
                          bt == buttons_stored(DEFAULT_BUTTONS)))
    if s.get("plugin_links"):
        lines.append("# A plugin's web page typed in its Settings "
                     "(plugin: address)")
        lines.append("plugin_links: " + json.dumps(
            s["plugin_links"], ensure_ascii=False))
    if s.get("reminders"):
        lines.append("# Maintenance reminders: every so many print hours; "
                     "used: how many were on the")
        lines.append("# count when it was added. A new id starts a new "
                     "count")
        lines.append("reminders: " + json.dumps(
            s["reminders"], ensure_ascii=False))
    lines.append("# Templates (Jinja; \\n for a line break) and images, "
                 "where they differ from the")
    lines.append("# defaults: <notification>_title, _contents, _image "
                 "(none|render|camera|graphic),")
    lines.append("# _camera (a Moonraker webcam name), _remaining "
                 "(true|false: filament left on the graphic), _card "
                 "(true|false: the status card on Discord and email), _topic "
                 "(ntfy, Telegram),")
    lines.append("# _limit (at most one every N minutes: 1, 2, 3, 5, 10, 20, "
                 "30 or 60; 0: no limit), _buttons (what its three "
                 "buttons open: ui, camera, error,")
    lines.append("# spoolman, mmu, mute, stop, none or custom:<id>, "
                 "comma-separated; empty: as in buttons above),")
    lines.append("# _remind (paused, error, shutdown: repeated every N "
                 "minutes until dealt with: 5, 10, 15, 30 or 60; 0: not),")
    lines.append("# _conditions (the values set for its preview and Test; "
                 "a notification never uses them)")
    for key in TEMPLATE_KEYS:
        t = s["templates"].get(key) or {}
        for field in TEMPLATE_FIELDS:
            if field not in t:
                continue
            v = t[field]
            v = ("true" if v else "false") if field in BOOL_TEMPLATE_FIELDS else \
                escape_text(v) if field in ("title", "contents") else \
                camera_line(str(v)) if field == "camera" else \
                conditions_line(v) if field == CONDITIONS else v
            lines.append(f"{key}_{field}: {v}")
        for field in WORD_LANGUAGE.values():
            if t.get(field):
                lines.append(f"{key}_{field}: {t[field]}")
    lines += custom_lines(s)
    if not s.get("_shared_destinations"):
        lines += destination_lines(s.get("destinations") or [])
        lines += dnd_lines(s.get(DND_KEY))
    return [ln + "\n" for ln in lines]


def buttons_stored(bt: Dict[str, Any]) -> Dict[str, Any]:
    """The buttons as they are stored: a place that has its default's as
    "auto", which every version reads as its own default."""
    auto = {"kind": "auto"}
    return dict(bt, slots=[dict(auto) if b == d else b for b, d in zip(
        bt.get("slots") or [], DEFAULT_BUTTONS["slots"])],
        fault=dict(auto) if bt.get("fault") == DEFAULT_BUTTONS["fault"]
        else bt.get("fault") or {"kind": "none"})


def read_buttons(raw: Any, old: bool = False) -> Dict[str, Any]:
    """Stored buttons, a place that was at its default as today's. old: by
    a version that wrote the default's own kind, or a backup."""
    bt = clean_buttons(raw)
    for n, b in enumerate(raw["slots"]):
        if b.get("kind") == "auto" or (
                old and b.get("kind") in old_defaults.SLOTS[n]):
            bt["slots"][n] = json.loads(json.dumps(
                DEFAULT_BUTTONS["slots"][n]))
    fault = (raw.get("fault") or {}).get("kind")
    if fault == "auto" or (old and fault in old_defaults.FAULT):
        bt["fault"] = json.loads(json.dumps(DEFAULT_BUTTONS["fault"]))
    return bt


def destination_lines(dests: List[Dict[str, Any]]) -> List[str]:
    """[pushraker destination <id>] sections: type, name, on|off and its
    kind's settings (its secrets are in pushraker.secrets)."""
    lines: List[str] = []
    for d in dests:
        kind = dest_kind(d["type"])
        lines += ["", f"[{DEST_SECTION}{d['id']}]",
                  f"type: {d['type']}", f"name: {name_line(d['name'])}",
                  f"enabled: {'true' if d['enabled'] else 'false'}"]
        keys = DEST_PUSH_FIELDS if kind == "push" else \
            DEST_EMAIL_FIELDS + ("email_port",) if kind == "email" else ()
        for key in keys:
            if key in DEST_SERVICE_FIELDS and not d[key] \
                    and (d["type"] not in services.TYPES
                         or key in services.SMS_FIELDS):
                continue
            lines.append(_setting(key, d[key], key in DEST_FOLLOW
                                  and d[key] == DEST_DEFAULTS[key]))
        # (its own: standalone's file of them has no [pushraker] section)
        lines.append(f"format: {SETTINGS_FORMAT}")
    return lines


# A comment after a value, as docs/configuration-file.md writes them. Only
# where it can't be the value: none of the plain settings can hold a space
# and then a #...
RX_COMMENT = re.compile(r"\s+#.*$", re.S)
# ...but in a name ("Voron #2", wrong as it is) or a list of addresses
# ("a@b.com, #c@d.com") it takes a space after the # as well
RX_COMMENT_SPACED = re.compile(r"\s+#(?:\s.*)?$", re.S)
# ...and a camera's name can hold even that ("Cam # 2"): two spaces before
# it, or a name too long to be one
RX_COMMENT_CAMERA = re.compile(r"\s{2,}#(?:\s.*)?$", re.S)
SPACED_FIELDS = ("name", "email_to", "email_from", "email_username")


def plain(raw: Any, key: str = "") -> str:
    """A plain setting's value (never a title, a text, a condition or
    JSON) without the comment after it. key: the setting."""
    v = str(raw or "").strip()
    if "#" not in v:
        return v
    if key in SPACED_FIELDS:
        v = RX_COMMENT_SPACED.sub("", v)
        return "" if re.match(r"#(\s|$)", v) else v
    v = RX_COMMENT.sub("", v)
    # (nothing but a comment: the value is empty. "#bob" may be a user)
    return "" if v == "#" or (v[:1] == "#" and re.search(r"\s", v)) else v


def plain_camera(raw: Any) -> str:
    """A camera's name without the comment after it. One in double quotes
    that needs them (camera_line) is taken as it is."""
    raw = str(raw or "").strip()
    if raw.startswith('"'):
        try:
            name = _json(raw)
            if isinstance(name, str) and camera_line(name) != name:
                return name
        except ValueError:
            pass
    v = RX_COMMENT_CAMERA.sub("", raw)
    if not RX_CAMERA.fullmatch(v):
        v = RX_COMMENT_SPACED.sub("", v)
    return "" if re.match(r"#(\s|$)", v) else v


def camera_line(name: str) -> str:
    """A camera's name as it is written: in quotes where a part of it
    would read as a comment ("Cam  # 2", "# 1")."""
    bare = RX_COMMENT_CAMERA.sub("", name) == name \
        and not re.match(r"#(\s|$)", name)
    return name if bare else json.dumps(name, ensure_ascii=False)


def plain_name(raw: Any) -> str:
    """The printer's name without the comment after it. One in double
    quotes that needs them (name_line) is taken as it is."""
    raw = str(raw or "").strip()
    if raw.startswith('"'):
        try:
            name = _json(raw)
            if isinstance(name, str) and name_line(name) != name:
                return name
        except ValueError:
            pass
    return plain(raw, "name")


def name_line(name: str) -> str:
    """The printer's name as it is written: in quotes where a part of it
    would read as a comment ("Voron # 2"), or it starts with a quote."""
    return name if plain(name, "name") == name and name[:1] != '"' \
        else json.dumps(name, ensure_ascii=False)


def _json(raw: str) -> Any:
    """A setting kept as JSON; a comment may follow it. ValueError when
    it isn't JSON."""
    raw = raw.strip()
    got, end = json.JSONDecoder().raw_decode(raw)
    if raw[end:].strip()[:1] not in ("", "#"):
        raise ValueError("more after the JSON")
    return got


def _string(sec: Any, key: str) -> str:
    return plain_camera(sec.get(key)) if key == "camera" \
        else plain_name(sec.get(key)) if key == "name" \
        else plain(sec.get(key), key)


def _dest_id(section: str) -> str:
    return section[len(DEST_SECTION):].strip()


def _dest_sections(cfg: Any) -> Dict[str, str]:
    """The destinations' sections that can be loaded: id -> section."""
    out: Dict[str, str] = {}
    for name in cfg.sections():
        if name.startswith(DEST_SECTION):
            ident = _dest_id(name)
            if RX_DEST_ID.fullmatch(ident) and ident not in out and \
                    plain(cfg[name].get("type")).lower() in DEST_TYPES:
                out[ident] = name
    return out


def other_destinations(cfg: Any) -> List[str]:
    """The names of those of 0.5.0b3's type "Other (Apprise address)", which
    nothing is sent to any more: they stay in the file."""
    return [plain_name(cfg[name].get("name")) or _dest_id(name)
            for name in cfg.sections() if name.startswith(DEST_SECTION)
            and plain(cfg[name].get("type")).lower() == "apprise"
            and truthy(plain(cfg[name].get("enabled", "true")))]


def checks(text: Any) -> str:
    """Whether the mail server's certificate is checked, "true" or "false".
    It is, unless something plainly says that it isn't."""
    return "false" if text is False or str(text).strip().lower() in (
        "false", "no", "off", "0") else "true"


def checks_for(host: Any, text: Any) -> str:
    """...of this mail server: Gmail's and Brevo's always is. The page has
    no checkbox for them, so it couldn't show that it's off."""
    return "true" if str(host).strip().lower() in {
        p["host"] for p in EMAIL_PRESETS.values()} else checks(text)


def parse_destinations(cfg: Any) -> List[Dict[str, Any]]:
    """The [pushraker destination <id>] sections, in file order. One that
    can't be loaded (its type unknown) stays in the file: _save_files."""
    out: List[Dict[str, Any]] = []
    for ident, name in _dest_sections(cfg).items():
        sec = cfg[name]
        dtype = plain(sec.get("type")).lower()
        d = new_destination(dtype, ident, plain_name(sec.get("name")))
        d["enabled"] = truthy(plain(sec.get("enabled", "true")))
        if dtype == "ntfy" and "topic" not in sec:
            d["topic"] = OLD_TOPIC
        for key in DEST_STRING_FIELDS:
            if key in sec:
                # (each is one line: a line break put into an address by
                # hand would be another address, and its token be dropped)
                d[key] = _string(sec, key).replace("\n", "")
        d["email_check_certificate"] = checks_for(
            d["email_host"], d["email_check_certificate"])
        # (from before the list for the whole of Pushraker: dnd_read)
        if plain(sec.get(DND_KEY, "")):
            d[DND_KEY] = plain(sec.get(DND_KEY))
        try:
            d["email_port"] = int(plain(sec.get("email_port", d["email_port"])))
        except ValueError:
            pass
        if _format_of(sec) < 3:
            for key in DEST_FOLLOW:
                if d[key] == old_defaults.DESTINATION.get(key):
                    d[key] = DEST_DEFAULTS[key]
        out.append(d)
    return out


def parse_legacy(sec: Any) -> Dict[str, Any]:
    """The push, email and webhook settings [pushraker] held before
    destinations (migrate_destinations makes them destinations)."""
    out: Dict[str, Any] = {}
    for key in LEGACY_STRING_FIELDS:
        if key in sec:
            out[key] = _string(sec, key)
    for key in SECRET_FIELDS:
        if key in sec:
            out[key] = sec.get(key).strip()
    if "provider" in out:
        out["provider"] = out["provider"].lower()
    for key in LEGACY_BOOL_FIELDS:
        if key in sec:
            out[key] = truthy(plain(sec.get(key)))
    if "email_port" in sec:
        try:
            out["email_port"] = int(plain(sec.get("email_port")))
        except ValueError:
            pass
    return out


# Beside a password in pushraker.secrets: the spaces it begins and ends with
# (an older Pushraker passes over it), and which password that is: another one
# typed into the file has none of them
SPACES = "_spaces"


def _spaces(raw: Any, word: str) -> Tuple[str, str]:
    try:
        start, end, of = json.loads(raw or "")
        if of == zlib.crc32(word.encode("utf-8", "replace")) and \
                not (start + end).strip():
            return start, end
    except (ValueError, TypeError):
        pass
    return "", ""


def is_password(dtype: str, key: str, auth: Any = "") -> bool:
    """A password somebody chose; the others are tokens and addresses."""
    return key == "email_password" or key == "secret" and (
        dtype == "mqtt" or dtype == "ntfy" and auth == "basic")


def dest_secrets(d: Dict[str, Any]) -> Dict[str, str]:
    """A destination's lines in pushraker.secrets: <id>.<secret>."""
    out = {f"{d['id']}.{k}": d[k] for k in SECRET_FIELDS if d.get(k)}
    for k in SECRET_FIELDS:
        v = d.get(k) or ""
        if v != v.strip():
            # (the file drops the spaces at a value's ends)
            out[f"{d['id']}.{k}{SPACES}"] = json.dumps(
                [v[:len(v) - len(v.lstrip())], v[len(v.rstrip()):],
                 zlib.crc32(v.strip().encode("utf-8", "replace"))])
    for key, of in (("secret_for", "secret"),
                    ("email_password_for", "email_password")):
        if d.get(key) and d.get(of):
            out[f"{d['id']}.{key}"] = d[key]
    return out


def legacy_secrets(secrets: Dict[str, str]) -> Dict[str, str]:
    """The secrets from before destinations, for migrate_destinations. Also
    by the names they get as destinations: the power went in the middle of
    the first save, after the secrets and before the settings."""
    ids = {"email_password": "email", "email_password_for": "email",
           "webhook_url": "webhook"}
    out = {k: secrets.get(k) or secrets.get(f"{ids.get(k, 'push')}.{k}")
           for k in SECRET_FIELDS + SECRET_SCOPES}
    return {k: v for k, v in out.items() if v}


def fill_secrets(dests: List[Dict[str, Any]], secrets: Dict[str, str],
                 legacy: bool = False) -> None:
    """The secrets for each destination; a migrated one (legacy) takes the
    single ones from before destinations."""
    for d in dests:
        for key in SECRET_FIELDS + SECRET_SCOPES:
            v = secrets.get(f"{d['id']}.{key}")
            if v is None and legacy:
                v = secrets.get(key)
            if v:
                start, end = _spaces(
                    secrets.get(f"{d['id']}.{key}{SPACES}"), v)
                v = start + v + end
            if v:
                d[key] = str(v)
        _check_scopes(d)


def _check_scopes(d: Dict[str, Any]) -> None:
    """A stored secret stays with the service and server it was entered
    for (a server changed by hand drops it)."""
    if dest_kind(d["type"]) != "push":
        d["secret"] = d["secret_for"] = ""
    if dest_kind(d["type"]) != "email":
        d["email_password"] = d["email_password_for"] = ""
    if dest_kind(d["type"]) != "webhook":
        d["webhook_url"] = ""
    v = view({}, d)
    # From before the secrets were scoped: they belong to the service and
    # server they were saved with
    if d["secret"] and not stored_scope(d["secret_for"]):
        if d["secret_for"].split("|")[0] in ("", d["type"]):
            d["secret_for"] = secret_stamp(v)
    if d["secret"] and (stored_scope(d["secret_for"]) != secret_scope(v)
                        or in_the_clear(d["secret_for"], v)):
        d["secret"] = d["secret_for"] = ""
    if d["email_password"] and not d["email_password_for"]:
        d["email_password_for"] = email_scope(v)
    # A server or account changed by hand drops the password, as a push
    # secret's does
    if d["email_password"] and d["email_password_for"] != email_scope(v):
        d["email_password"] = d["email_password_for"] = ""


# A settings file and its secrets end with this line, and say so at their
# top: one that says it and has no such line was cut short (a power cut, a
# full disk). A file from an older version, or typed by hand, doesn't say
# it; to an older version both are comments
FILE_END = "# end"
FILE_TOP = ('# The last line of this file is "# end". Without it, the file '
            "counts as cut",
            "# short, and Pushraker uses the last settings that worked.")
# The copy of the last settings that worked, beside each file
LAST = ".last"
_last_lock = threading.Lock()


class _Files:
    """A settings file and its secrets as they are read: one that comes
    back empty, cut short or with NUL bytes in it (what a power cut can
    leave) is the last one that worked, never a new install's."""
    settings_path: str
    secrets_path: str
    # The damaged files at the last load: name -> whether the last one that
    # worked was there to use in its place
    damaged: Dict[str, bool] = {}
    # (path -> its bytes when it last was as it should be)
    _worked: Dict[str, bytes] = {}
    _seen: Any = None
    _kept: Any = None

    @staticmethod
    def _bytes(path: str) -> Optional[bytes]:
        """_read_bytes, None when there is no such file."""
        raw = _read_bytes(path)
        return raw if raw or os.path.exists(path) else None

    def _is_damaged(self, path: str, raw: Optional[bytes]) -> bool:
        if raw is None:
            return False        # (none, or deleted: a new install)
        if b"\0" in raw and raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
            return True
        text = _decode(raw, "replace").strip()
        if not re.search(r"(?m)^\s*[#;\[]|[=:]", text):
            # Empty, or nothing in it is a setting: Pushraker never writes
            # that. With nothing beside it there is nothing to lose: a new
            # install
            return bool(self._worked.get(path) or self._bytes(path + LAST)
                        or self._bytes(self.secrets_path
                                       if path == self.settings_path
                                       else self.settings_path))
        if FILE_TOP[0].startswith(text):
            return True         # (cut within its first line)
        return text.startswith(FILE_TOP[0]) and not any(
            ln.strip() == FILE_END for ln in text.split("\n"))

    def _read(self) -> Tuple[bytes, bytes, bytes, bytes]:
        """The settings and the secrets as they are used, then as they are
        in the files. OSError: _read_bytes."""
        used, there = [], []
        damaged: Dict[str, bool] = {}
        for path in (self.settings_path, self.secrets_path):
            raw = self._bytes(path)
            there.append(raw or b"")
            if self._is_damaged(path, raw):
                last = self._worked.get(path) or self._bytes(path + LAST)
                if last and self._is_damaged(path, last):
                    last = None
                damaged[os.path.basename(path)] = bool(last)
                raw = last or raw
            used.append(raw or b"")
        if damaged != self.damaged:
            for name, last in damaged.items():
                # (told of by the component, once it can send)
                logging.warning("[pushraker] %s is damaged: %s", name,
                                "the last one that worked is used" if last
                                else "read as far as it can be")
        self.damaged = damaged
        if not damaged:
            self._worked = {self.settings_path: used[0],
                            self.secrets_path: used[1]}
        return used[0], used[1], there[0], there[1]

    def others(self) -> List[str]:
        """other_destinations, of the file that has the destinations."""
        shared = getattr(self, "shared", None)
        if shared is not None:
            return shared.others()      # type: ignore[no-any-return]
        return other_destinations(_parse_ini(_decode(
            self._read()[0], "replace"))[0])

    def damage(self) -> Dict[str, bool]:
        """damaged, standalone the shared destinations' files too."""
        shared = getattr(self, "shared", None)
        return dict(shared.damaged if shared else {}, **self.damaged)

    def keep_last(self) -> None:
        """The files copied as the last ones that worked, once they have
        been the same for two looks: a power cut just after a save can
        damage what was written then, and leaves the copy from before.
        For a thread; nothing is done when nothing changed."""
        if getattr(self, "shared", None) is not None:
            self.shared.keep_last()     # type: ignore[attr-defined]
        paths = (self.settings_path, self.secrets_path)
        stamp = Store._stamp_of(paths)
        if stamp == self._kept or stamp[0] is None:
            return
        if stamp != self._seen:
            self._seen = stamp
            return
        self._kept = stamp
        with _last_lock:
            raws = [self._bytes(p) for p in paths]
            if any(self._is_damaged(p, r) for p, r in zip(paths, raws)):
                return
            for path, raw, mode in ((paths[1], raws[1], 0o600),
                                    (paths[0], raws[0], 0)):
                if raw is None:
                    try:
                        os.remove(path + LAST)
                    except FileNotFoundError:
                        pass
                elif self._bytes(path + LAST) != raw:
                    _keep_copy(path, path + LAST, mode)


class DestinationStore(_Files):
    """Standalone: the destinations every printer sends to, in their own
    files (destinations.conf, destinations.secrets) beside the printers'."""

    def __init__(self, data_dir: str) -> None:
        self.settings_path = os.path.join(data_dir, "destinations.conf")
        self.secrets_path = os.path.join(data_dir, "destinations.secrets")

    def stamp(self) -> Any:
        return Store._stamp_of((self.settings_path, self.secrets_path))

    def load(self) -> List[Dict[str, Any]]:
        """The destinations (load_all)."""
        return self.load_all()[0]

    def load_all(self) -> Tuple[List[Dict[str, Any]], List[str]]:
        """The destinations and Do not disturb's times. OSError: a file is
        there and can't be read (Store.load)."""
        raw, raw_secrets = self._read()[:2]
        cfg = _parse_ini(_decode(raw, "replace"))[0]
        dests = parse_destinations(cfg)
        quiet = dnd_read(cfg, dests)
        fill_secrets(dests, _parse_secrets(_decode(
            raw_secrets, "surrogateescape"), SECRETS_SECTION)[0])
        return dests, quiet

    def printer_gone(self, pid: str) -> None:
        """A printer removed: out of Do not disturb's lists (one added
        later under its name gets the same id)."""
        dests, quiet = self.load_all()
        left = dnd_only(quiet, gone=pid)
        if left != quiet:
            self.save(dests, quiet=left)

    def save(self, dests: List[Dict[str, Any]],
             forget: bool = False, quiet: Any = None) -> None:
        """Both files, or neither. forget (a reset): also without the
        destinations in the file that couldn't be loaded, and without Do
        not disturb's times. quiet: those (None: as they are stored)."""
        if quiet is None:
            quiet = [dnd_first()] if forget else self.load_all()[1]
        secrets: Dict[str, str] = {}
        for d in dests:
            secrets.update(dest_secrets(d))
        os.makedirs(os.path.dirname(self.settings_path), exist_ok=True)
        lines = ["# pushraker: where every printer's notifications go "
                 "(the tokens and", "# passwords are in "
                 "destinations.secrets)"] + destination_lines(dests) \
            + dnd_lines(dnd_only(quiet, dests={d["id"] for d in dests}))
        _save_files(self,
                    [ln + "\n" for ln in lines], secrets,
                    {d["id"] for d in dests}, forget)

    def copies(self) -> List[str]:
        return _copies_of((self.settings_path, self.secrets_path))


# The copies kept beside a settings file and its secrets, never written
# over: as they were before the first save in a newer format (to go back to
# the older release), and one with something in it that couldn't be read
# (the save after it would have lost that). They stay on this machine: a
# diagnostics file only takes .conf, .cfg... files, a backup none
BEFORE_UPGRADE = ".before-upgrade"
UNREAD = ".unread"


def _copies_of(paths: Sequence[str]) -> List[str]:
    """The copies there are (one holds tokens: what removes the settings
    removes them too)."""
    out = []
    for p in paths:
        folder, base = os.path.split(p)
        try:
            names = os.listdir(folder or ".")
        except OSError:
            continue
        out += [os.path.join(folder, n) for n in sorted(names)
                if n.startswith((base + BEFORE_UPGRADE, base + UNREAD,
                                 base + LAST))]
    return out


def _keep_copy(path: str, to: str, mode: int = 0) -> None:
    """A copy with the same permissions (or `mode`, a secrets file's) and
    owner; whole or not at all."""
    with open(path, "rb") as f:
        data = f.read()
        st = os.fstat(f.fileno())
    tmp = to + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
        _to_disk(out)
    os.chmod(tmp, mode or st.st_mode & 0o777)
    try:
        os.chown(tmp, st.st_uid, st.st_gid)
    except (OSError, AttributeError):
        pass
    os.replace(tmp, to)


def _keep_unread(path: str, raw: bytes, mode: int = 0) -> None:
    if not raw:
        return
    n = 1
    to = path + UNREAD
    while os.path.exists(to):
        with open(to, "rb") as f:
            if f.read() == raw:
                return
        n += 1
        to = f"{path}{UNREAD}-{n}"
    _keep_copy(path, to, mode)


def _save_files(files: _Files, lines: List[str],
                secrets: Dict[str, str], ids: Set[str],
                forget: bool = False) -> None:
    """A settings file and its secrets written, both or neither. What the
    file has that couldn't be loaded (a destination of an unknown type, a
    section of a newer Pushraker) goes back in, with its secrets; ids: the
    destinations being saved. OSError: a file there now can't be read, so
    nothing is written over it."""
    settings_path, secrets_path = files.settings_path, files.secrets_path
    used, used_secrets, raw, raw_secrets = files._read()
    cfg, whole = _parse_ini(_decode(used, "replace"))
    old_secrets = _decode(used_secrets, "surrogateescape")
    stored, secrets_whole = _parse_secrets(old_secrets, SECRETS_SECTION)
    lines, secrets = list(lines), dict(secrets)
    known = _dest_sections(cfg)
    loads, odd = set(known.values()), not whole
    for name in cfg.sections():
        if name in (SECTION, DND_SECTION) or name in loads or (
                name.startswith(CUSTOM_SECTION)
                and name[len(CUSTOM_SECTION):].strip()):
            continue        # (the custom ones: custom_lines)
        if name.startswith(DEST_SECTION):
            if forget:
                continue
            ident = _dest_id(name)
            to = ident
            if ident in ids and name == DEST_SECTION + ident:
                # (one added since with its id: never read as one. An id
                # that can be loaded once its mistake is corrected)
                to = _free_name(ident[:12] + "x", ids | {
                    _dest_id(x) for x in cfg.sections()
                    if x.startswith(DEST_SECTION)}, "x", 16)
                name = DEST_SECTION + to
                secrets.update({
                    to + k[len(ident):]: v for k, v in stored.items()
                    if k.startswith(ident + ".")})
            items = cfg[DEST_SECTION + ident if to != ident else name]
            logging.warning("[pushraker] destination %s couldn't be loaded: "
                            "kept in the settings file as it is", ident)
        else:
            items = cfg[name]
        odd = True
        lines += [ln + "\n" for ln in _kept_lines(name, dict(items))]
    lines = [ln + "\n" for ln in FILE_TOP] + lines + [FILE_END + "\n"]
    text = "".join(lines)
    if odd and not forget:
        # (the tokens of what couldn't be read, by its id)
        secrets.update({k: v for k, v in stored.items() if "." in k and
                        k.split(".")[0] not in ids | set(known)})
    new_secrets = _secrets_text(secrets)
    try:
        for x in (text, new_secrets):
            x.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError as e:
        # (before anything is written: both or neither)
        raise OSError(f"a character that can't be stored: {e}") from e
    if not whole or not secrets_whole or files.damaged:
        # (both: the tokens of what one lost are in the other, and the
        # next save, of a whole file again, would drop them)
        _keep_unread(settings_path, raw)
        _keep_unread(secrets_path, raw_secrets, 0o600)
    if _format(cfg) < SETTINGS_FORMAT and \
            not os.path.exists(settings_path + BEFORE_UPGRADE):
        # (the settings' copy last: it says both are made)
        if raw_secrets and not os.path.exists(secrets_path + BEFORE_UPGRADE):
            _keep_copy(secrets_path, secrets_path + BEFORE_UPGRADE, 0o600)
        _keep_copy(settings_path, settings_path + BEFORE_UPGRADE)
    Store._write(secrets_path, new_secrets, 0o600)
    try:
        os.makedirs(os.path.dirname(settings_path), exist_ok=True)
        Store._write(settings_path, text, 0o644)
    except OSError as save_error:
        try:
            Store._write(secrets_path, old_secrets, 0o600)
        except OSError as restore_error:
            raise SecretsNotRestored(
                "Settings save failed and the previous secrets "
                f"could not be restored: {restore_error}") from save_error
        raise
    files._read()       # (what is there now is what worked last)


def _format_of(sec: Any) -> int:
    try:
        return int(plain(sec.get("format") or "1"))
    except ValueError:
        return 1


def _format(cfg: Any) -> int:
    """A settings file's format; standalone's file of the destinations has
    no [pushraker]: the oldest of theirs."""
    if cfg.has_section(SECTION):
        return _format_of(cfg[SECTION])
    return min([_format_of(cfg[x]) for x in _dest_sections(cfg).values()]
               + [SETTINGS_FORMAT])


def _secrets_text(secrets: Dict[str, str]) -> str:
    if not secrets:
        return ""
    cfg = configparser.RawConfigParser(strict=False, interpolation=None)
    cfg.optionxform = str       # type: ignore[assignment,method-assign]
    cfg.add_section(SECRETS_SECTION)
    for k, v in secrets.items():
        cfg.set(SECRETS_SECTION, k, v)
    buf = io.StringIO()
    cfg.write(buf)
    return "\n".join(FILE_TOP) + "\n" + buf.getvalue() + FILE_END + "\n"


def _mark_ui(s: Dict[str, Any], sec: Any) -> None:
    """OLD_FILE, for settings read from this section."""
    if s["printer_url"] and not button_url(s, "ui") and (
            _format_of(sec) < 3
            or plain(sec.get(UI_UNKNOWN) or "") == "unknown"):
        s[OLD_FILE] = True


def parse_section(sec: Any, s: Dict[str, Any]) -> Dict[str, Any]:
    """A [pushraker] (or the old [notifications]) INI section over `s`
    (the defaults). A setting that isn't in it is at its default; from
    before format 3, when all were written, so is one that has the value
    its default had then."""
    old = _format_of(sec) < 3
    base = {k: s[k] for k in old_defaults.PLAIN if k in s}
    for key in BOOL_FIELDS:
        if key in sec:
            s[key] = truthy(plain(sec.get(key)))
    for key in STRING_FIELDS:
        if key in sec:
            s[key] = _string(sec, key)
    s["disk_limit"] = disk_limit_text(s["disk_limit"])
    if s["camera"] == "none":
        s["camera"], s["camera_none"] = "", True
    for key in INT_FIELDS:
        try:
            s[key] = int(plain(sec.get(key, str(s[key]))))
        except ValueError:
            pass
    for key in base if old else ():
        if key in sec and _same(key, s[key], old_defaults.PLAIN) \
                and not (key == "camera" and s["camera_none"]):
            s[key] = base[key]
    s["countdown"] = min(max(s["countdown"], 0), 60)
    if sec.get("dest_channels"):
        try:
            s["dest_channels"] = clean_channels(_json(
                sec.get("dest_channels")))
        except (ValueError, ConfigError):
            pass
    if sec.get("system_channels"):
        try:
            s["system_channels"] = clean_channels(_json(
                sec.get("system_channels")))
        except (ValueError, ConfigError):
            pass
    if sec.get("buttons"):
        try:
            s["buttons"] = read_buttons(_json(sec.get("buttons")), old)
        except (ValueError, ConfigError, TypeError, AttributeError,
                IndexError):
            pass
    elif old and "printer_url" in sec and not s["printer_url"] and (
            s["enabled"] or any(plain(sec.get(k)) for k in (
                "server", "pushover_user", "gotify_server", "telegram_chat",
                "discord_user", "email_host"))):
        # From before Buttons/links: an empty UI link gave no Web UI or
        # Live Camera button (the UI link is now filled in by itself)
        s["buttons"] = {"slots": [{"kind": "none"}] * BUTTON_SLOTS,
                        "fault": {"kind": "error"}}
    # (after the buttons' if/elif, never between them: there it turned
    # every load without a typed plugin link into the old migration and
    # wiped the buttons, 21 Dec)
    if sec.get("plugin_links"):
        try:
            s["plugin_links"] = clean_plugin_links(
                _json(sec.get("plugin_links")))
        except (ValueError, ConfigError):
            pass
    if sec.get("reminders"):
        try:
            s["reminders"] = clean_reminders(_json(sec.get("reminders")))
        except (ValueError, ConfigError):
            pass
    migrate_remote(s)
    if "timezone" in sec and "browser_timezone" not in sec:
        # Before the setting: the page saved the browser's time zone
        s["browser_timezone"] = s["timezone"] if s["timezone"] not in (
            "", "browser") else ""
        s["timezone"] = "browser"
    for rid in ROW_IDS:
        raw = plain(sec.get(rid))
        if rid == PREPRINT_ROW and raw and raw.strip().lower() in (
                "true", "false"):
            # Before its row: a checkbox under Print started, with its
            # settings
            s["rows"][rid].update(dict(s["rows"]["started"]),
                                  enabled=raw.strip().lower() == "true"
                                  and s["rows"]["started"]["enabled"])
            if raw.strip().lower() == "false":
                s["rows"][rid]["email"] = False
            continue
        if raw:
            row = s["rows"][rid]
            may_start = bool(row["enabled"]) or not ROW[rid][3]
            image, words = _parse_row(row, raw)
            follow_row(row, _old_words(row, old_defaults.ROWS.get(rid))
                       if old else words, row_default(rid), may_start)
            if image is False:
                # Before templates: no_image on the row: its notifications
                # send none
                for t in TEMPLATES:
                    if t[1] == rid:
                        s["templates"].setdefault(t[0], {})["image"] = "none"
    # Notification data (before templates) isn't carried over: its tokens
    # aren't Jinja; templates replace it
    for key in TEMPLATE_KEYS:
        t: Dict[str, Any] = {}
        for field in TEMPLATE_FIELDS:
            raw = sec.get(f"{key}_{field}")
            if raw is None:
                continue
            raw = raw.strip()
            if field == CONDITIONS:
                own = clean_conditions(raw)
                if own:
                    t[field] = own
                continue
            if field not in ("title", "contents"):
                raw = plain_camera(raw) if field == "camera" else plain(raw)
            if field in BOOL_TEMPLATE_FIELDS:
                t[field] = truthy(raw)
            elif field == "limit":
                n = clean_limit(raw)
                if n is not None:
                    t[field] = n
            elif field == "remind":
                n = clean_remind(raw)
                if n is not None:
                    t[field] = n
            elif field == "buttons":
                own = clean_note_buttons(raw)
                if own is not None:
                    t[field] = own
            elif field in ("title", "contents"):
                t[field] = unescape_text(raw)
            else:
                t[field] = raw
        for field in WORD_LANGUAGE.values():
            if sec.get(f"{key}_{field}"):
                t[field] = plain(sec.get(f"{key}_{field}"))
        if t:
            s["templates"].setdefault(key, {}).update(t)
    s["templates"] = clean_templates(s["templates"])
    # Settings from before the Progress row: 25% / 50% / 75% complete were
    # rows of their own; the first one on gives the row its settings
    marks = [(m, sec.get(PROGRESS_ROWS[m])) for m in PROGRESS_MARKS]
    if any(raw for _, raw in marks) and not sec.get("progress"):
        rows = {m: dict(s["rows"]["progress"]) for m, raw in marks if raw}
        for m, raw in marks:
            if raw:
                _parse_row(rows[m], raw)
        on = [m for m, r in rows.items() if r["enabled"] or r["email"]]
        s["progress_marks"] = ",".join(str(m) for m in on) \
            if on else s["progress_marks"]
        first = rows[on[0]] if on else rows[min(rows)]
        s["rows"]["progress"].update(
            enabled=first["enabled"], priority=first["priority"],
            email=first["email"])
    return s


def _parse_row(row: Dict[str, Any], raw: str
               ) -> Tuple[Optional[bool], List[str]]:
    """on|off, priority, email|no_email, to=, unchanged= into `row`. Its
    image|no_image (before templates; None: not said), and the words that
    were its default (unchanged())."""
    parts = [p.strip().lower() for p in plain(raw).split(",")]
    row["enabled"] = truthy(parts[0])
    image, words = None, []
    for p in parts[1:]:
        if p in PRIORITIES:
            row["priority"] = p
        elif p in ("email", "no_email"):
            row["email"] = p == "email"
        elif p in ("image", "no_image"):
            image = p == "image"
        elif p.startswith("to="):
            row["to"] = [x for x in p[3:].split("+") if RX_DEST_ID.fullmatch(x)]
        elif p.startswith("unchanged="):
            words = p[10:].split("+")
    # "on" (typed by hand over "off", whose list is empty): by on and
    # email, as a line without a list
    if row["enabled"] and row.get("to") == []:
        row["to"] = None
    # "off" (typed by hand over "on"): off, whatever its list says
    if not row["enabled"] and row.get("to"):
        row["to"] = []
        words = [w for w in words if w not in ("on", "off")]
    return image, words


def _read_bytes(path: str) -> bytes:
    """A file's bytes, none when there is no such file. OSError: it's
    there and can't be read now (too many open files, say): never taken
    for a new install, whose defaults the next save would write over it."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return b""


def _decode(raw: bytes, errors: str) -> str:
    """A settings file's text, whatever an editor or a power cut did to
    it: a byte-order mark, Windows' UTF-16, NUL bytes."""
    utf16 = raw[:2] in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw[:64]
    text = raw.decode("utf-16", "replace") if utf16 else \
        raw.decode("utf-8-sig", errors)
    return text.replace("\0", "").replace("\r\n", "\n").replace("\r", "\n")


def _parse_ini(text: str, settings: bool = True
               ) -> Tuple[configparser.RawConfigParser, bool]:
    """As much of an INI text as can be read, and whether that is all of
    it (comments aside). settings: not a secrets file (_unfold)."""
    cfg = configparser.RawConfigParser(strict=False, interpolation=None)
    # (a section's name with a space before it reads as more of the value
    # above, and its settings as the section's above)
    text = re.sub(r"(?m)^[ \t]+(?=\[pushraker)", "", text)
    # Nothing before the first [section] is a setting
    first = re.search(r"(?m)^[ \t]*\[", text)
    before = text[:first.start()] if first else text
    whole = all(not ln.strip() or ln.strip()[0] in "#;"
                for ln in before.split("\n"))
    try:
        cfg.read_string(text[first.start():] if first else "")
    except configparser.Error:
        whole = False       # a line that isn't a setting: the rest is kept
    for name in cfg.sections() if settings else ():
        if name == SECTION or name.startswith(DEST_SECTION):
            _unfold(cfg[name])
    return cfg, whole


RX_FOLDED = re.compile(r"([a-z][a-z0-9_]*)[ \t]*[:=][ \t]*(.*)")


def _unfold(sec: Any) -> None:
    """[pushraker]'s settings, and a destination's, typed with a space
    before them: each reads as more of the value above (so both were at
    their defaults, and the next save wrote those; a destination's address
    was another one, and its token dropped). They are settings of their own
    when every such line is one; a value over several lines stays as it is,
    a notification's text too ("time: {{ time.total }}" is a line of it)."""
    ours = {f"{k}_{f}" for k in TEMPLATE_KEYS for f in TEMPLATE_FIELDS} | {
        k for k in BOOL_FIELDS + STRING_FIELDS + INT_FIELDS if "_" in k}
    for key, value in list(sec.items()):
        first, *more = str(value or "").split("\n")
        found = [RX_FOLDED.fullmatch(ln.strip()) for ln in more]
        if not more or not all(found) or any(
                m.group(1) in sec for m in found if m):
            continue
        if key.endswith(("_title", "_contents")) and not all(
                m.group(1) in ours for m in found if m):
            continue
        sec[key] = first
        for m in found:
            if m:
                sec[m.group(1)] = m.group(2)


def read_ini(path: str) -> configparser.RawConfigParser:
    """A settings file, as much of it as can be read: one odd byte or
    line never makes the whole file read as empty (a new install's
    settings, which the next save would then write over the real ones,
    emptying the secrets file with them). A byte-order mark (Windows
    editors), bytes that aren't UTF-8 and lines that aren't settings are
    passed over. OSError: it's there and can't be read."""
    return _parse_ini(_decode(_read_bytes(path), "replace"))[0]


class Store(_Files):
    """pushraker.conf (everything but the secrets) and pushraker.secrets
    (0600)."""

    def __init__(self, config_dir: str, data_dir: str,
                 name: str = "Printer",
                 shared: Optional["DestinationStore"] = None) -> None:
        self.settings_path = os.path.join(config_dir, CONF_NAME)
        self.secrets_path = os.path.join(data_dir, SECRETS_NAME)
        # Standalone: the destinations every printer shares
        self.shared = shared
        # (one it was added under before names were checked: usable)
        self.default_name = clean_name(name) or "Printer"
        # Rows the printer can't produce (set once it is known): they start
        # off when there is no settings file yet
        self.unavailable: Sequence[str] = ()
        # (those among the others that it couldn't before settings format 3)
        self.newly: Sequence[str] = ()
        self._stamp: Any = None
        # Why the last load failed: nothing is saved until one works
        self._unread: Optional[OSError] = None

    def exists(self) -> bool:
        return os.path.exists(self.settings_path)

    def stamp(self) -> Any:
        """Changes when either file does (for re-reading edits), or the
        shared destinations' (another printer's page saved them)."""
        own = self._stamp_of((self.settings_path, self.secrets_path))
        return own + (self.shared.stamp(),) if self.shared else own

    @staticmethod
    def _stamp_of(paths: Sequence[str]) -> Any:
        out = []
        for p in paths:
            try:
                st = os.stat(p)
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
        return tuple(out)

    def changed(self) -> bool:
        """Whether the files changed since the last load or save."""
        return self.stamp() != self._stamp

    def load(self) -> Dict[str, Any]:
        """The settings as stored; a new install's when there are none.
        OSError: a file is there and can't be read now: whoever has
        settings keeps them, and tries again (changed() stays True)."""
        # (from before the files are read: an edit made meanwhile is read
        # at the next look)
        stamp = self.stamp()
        self._stamp = None
        try:
            s = self._load()
        except OSError as e:
            self._unread = e
            raise
        self._unread = None
        self._stamp = stamp if self.shared is None else \
            stamp[:-1] + (self.shared.stamp(),) if self._made_shared \
            else stamp
        return s

    def look_again(self) -> None:
        """changed() is True until the next load."""
        self._stamp = None

    def now(self) -> Dict[str, Any]:
        """The settings as the files have them at this moment, for a write
        made from them at once. changed() stays as it was: whoever holds
        the settings hasn't taken these over. OSError: as load()."""
        stamp = self._stamp
        try:
            return self.load()
        finally:
            self._stamp = stamp

    _made_shared = False

    def _load(self) -> Dict[str, Any]:
        self._made_shared = False
        s = defaults(self.default_name, self.unavailable)
        raw, raw_secrets = self._read()[:2]
        cfg = _parse_ini(_decode(raw, "replace"))[0]
        legacy: Dict[str, Any] = {}
        if cfg.has_section(SECTION):
            parse_section(cfg[SECTION], s)
            legacy = parse_legacy(cfg[SECTION])
            _mark_ui(s, cfg[SECTION])
        s["custom"], s["custom_kept"] = read_custom(cfg)
        secrets = _parse_secrets(_decode(
            raw_secrets, "surrogateescape"), SECRETS_SECTION)[0]
        if self.shared is not None and not os.path.exists(
                self.shared.settings_path) and (cfg.sections() or legacy):
            # The first printer here with settings of its own (from before
            # destinations were shared): they become everyone's
            own = parse_destinations(cfg)
            quiet = dnd_read(cfg, own)
            if not own:
                legacy.update(legacy_secrets(secrets))
                own = migrate_destinations(legacy)
            fill_secrets(own, secrets, legacy=not parse_destinations(cfg))
            if own:
                self.shared.save(own, quiet=quiet)
                self._made_shared = True
        if self.shared is not None:
            s["destinations"], s[DND_KEY] = self.shared.load_all()
        else:
            dests = parse_destinations(cfg)
            s[DND_KEY] = dnd_read(cfg, dests)
            # From before destinations: the one push service, email
            # account and webhook become destinations (written as such
            # on the next save)
            old = not dests and not any(
                n.startswith(DEST_SECTION) for n in cfg.sections())
            if old:
                legacy.update(legacy_secrets(secrets))
                dests = migrate_destinations(legacy)
            fill_secrets(dests, secrets, legacy=old)
            s["destinations"] = dests
        if cfg.has_section(SECTION):
            # (its lists were made for the destinations there were then:
            # another printer's page may have saved others since)
            then = parse_destinations(read_ini(
                self.shared.settings_path + BEFORE_UPGRADE)) \
                if self.shared is not None and _format(cfg) < 3 else []
            _follow_old_lists(dict(s, destinations=then or s["destinations"]),
                              cfg[SECTION], defaults(
                self.default_name, self.unavailable)["rows"], self.newly)
        s["hooks"] = clean_hooks(secrets.get(HOOKS_KEY))
        return s

    def save(self, s: Dict[str, Any], own_only: bool = False) -> None:
        """Save both files, restoring the old secrets if settings fail.
        Standalone: the destinations go to the shared files; own_only:
        only this printer's own files (a change to something of its own:
        its copy of the shared destinations may be older than another
        printer's save, and must not be written back over it)."""
        if self._unread is not None:
            # What is in the files isn't known: not written over
            raise self._unread
        self.saves = getattr(self, "saves", 0) + 1
        # (a reset of the destinations: validate)
        forget = bool(s.pop(FORGET, False))
        secrets: Dict[str, str] = {}
        ids: Set[str] = set()
        if self.shared is not None:
            if not own_only:
                self.shared.save(s.get("destinations") or [], forget,
                                 s.get(DND_KEY) or [])
            s = dict(s, _shared_destinations=True)
        else:
            for d in s.get("destinations") or []:
                secrets.update(dest_secrets(d))
                ids.add(d["id"])
        if s.get("hooks"):
            secrets[HOOKS_KEY] = json.dumps(s["hooks"])
        _save_files(self, section_lines(s, self.unavailable),
                    secrets, ids, forget)
        self._stamp = self.stamp()

    def copies(self) -> List[str]:
        """The copies kept beside this printer's own files."""
        return _copies_of((self.settings_path, self.secrets_path))

    def forget_destinations(self, gone: Set[str]) -> bool:
        """Standalone: destinations another printer's page removed, out of
        this printer's file (what goes to them, their topics): the next
        destination added may get the same id. Read again at the next
        look (True when something changed)."""
        s = self.load()
        try:
            if not drop_destinations(s, gone):
                return False
            self.save(s, own_only=True)
            return True
        finally:
            self._stamp = None

    @staticmethod
    def _write(path: str, text: str, mode: int) -> None:
        if not text:
            try:
                os.remove(path)
            except OSError:
                pass
            return
        data = text.encode("utf-8", "surrogateescape")
        try:
            with open(path, "rb") as had:
                same = had.read() == data \
                    and os.fstat(had.fileno()).st_mode & 0o777 == mode
        except OSError:
            same = False
        if same:
            # (as it is already: nothing for the disk to do, and no other
            # printer reads it again)
            return
        wholefile.room_here(path, len(data))
        tmp = path + ".tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
            # (bytes that weren't UTF-8 when read go back as they were)
            with os.fdopen(fd, "w", encoding="utf-8",
                           errors="surrogateescape") as f:
                f.write(text)
                # (on the disk before it replaces the old file: a power cut
                # otherwise could leave an empty settings file)
                _to_disk(f)
            wholefile.whole_here(tmp, data)
        except OSError:
            # (the good file stays; a full disk gets its room back)
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
        os.chmod(tmp, mode)
        try:
            st = os.stat(path)
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
        os.replace(tmp, path)


def clean_hooks(raw: Any) -> List[Dict[str, str]]:
    """The incoming webhooks as stored (a JSON list of {name, key}): the
    well-formed ones, each name once."""
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        # (a file cut short: the ones before the cut)
        items = []
        for one in re.findall(r"\{[^{}]*\}", str(raw)):
            try:
                items.append(json.loads(one))
            except ValueError:
                pass
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for h in items if isinstance(items, list) else []:
        if not isinstance(h, dict):
            continue
        name, key = str(h.get("name") or ""), str(h.get("key") or "")
        if RX_HOOK_NAME.fullmatch(name) and len(key) >= 32 and \
                name.lower() not in seen and name.lower() != GCODE_SOURCE:
            seen.add(name.lower())
            out.append({"name": name, "key": key})
    return out


def _parse_secrets(text: str, section: str) -> Tuple[Dict[str, str], bool]:
    """A section of an INI text, or a key of a JSON object (Moonraker's
    secrets file can be either), and whether all of it could be read. As
    much as can be, as read_ini: one odd line emptied every secret."""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            sec = data.get(section) or {}
            return ({k: str(v) for k, v in sec.items()}
                    if isinstance(sec, dict) else {}), True
    except ValueError:
        pass
    cfg, whole = _parse_ini(text, False)
    if not cfg.has_section(section):
        return {}, whole and not any(cfg[x] for x in cfg.sections())
    out = {}
    for k, v in cfg[section].items():
        # (a stray line that is indented reads as more of the value above:
        # no token or password has two lines)
        lines = str(v or "").split("\n")
        out[k] = lines[0]
        whole = whole and len(lines) == 1
    return out, whole


def _read_ini_or_json_section(path: str, section: str) -> Dict[str, str]:
    """_parse_secrets of a file; none when there is no such file. OSError:
    it's there and can't be read."""
    # (a byte that isn't UTF-8, in a comment added by hand, say: read
    # around it; refusing the file emptied every secret)
    return _parse_secrets(_decode(_read_bytes(path), "surrogateescape"),
                          section)[0]


def import_ini(settings_file: str, section: str,
               secrets_file: str = "", secrets_section: str = "",
               name: str = "Printer") -> Dict[str, Any]:
    """Settings from an INI section as the Snapmaker U1 extended firmware's
    form wrote them (extended2.cfg [notifications], secrets in Moonraker's
    secrets file, INI or JSON), for the move to pushraker.conf."""
    cfg = read_ini(settings_file)
    s = defaults(name)
    if not cfg.has_section(section):
        return s
    parse_section(cfg[section], s)
    _mark_ui(s, cfg[section])
    s["camera"] = LEGACY_CAMERAS.get(s["camera"], s["camera"])
    legacy = parse_legacy(cfg[section])
    stored: Dict[str, str] = {}
    if secrets_file:
        stored = _read_ini_or_json_section(secrets_file, secrets_section)
        legacy.update({k: stored[k] for k in SECRET_FIELDS + SECRET_SCOPES
                       if stored.get(k)})
    s["destinations"] = migrate_destinations(legacy)
    fill_secrets(s["destinations"], stored, legacy=True)
    return s


# ---- validation ----------------------------------------------------------

def check_updates(s: Dict[str, Any]) -> None:
    """The Software updates settings, checked and written one way."""
    try:
        s["update_times"] = updmod.times_text(
            updmod.parse_times(s["update_times"]))
    except ValueError as e:
        raise ConfigError(i18n.t("srv.set.updates.bad", why=e),
                          "update_times")
    try:
        s["update_days"] = updmod.days_text(
            updmod.parse_days(s["update_days"]))
    except ValueError as e:
        raise ConfigError(i18n.t("srv.set.updates.bad", why=e),
                          "update_days")
    s["update_notify"] = s["update_notify"].lower() or updmod.DEFAULT_NOTIFY
    if s["update_notify"] not in updmod.NOTIFY:
        raise ConfigError(i18n.t("srv.set.updates.notify"),
                          "update_notify")
    names = updmod.ignore_list(s["update_ignore"])
    if any(not updmod.RX_ENTRY.fullmatch(n) for n in names):
        raise ConfigError(i18n.t("srv.set.updates.ignore"), "update_ignore")
    s["update_ignore"] = ", ".join(names)


def check_mute_codes(s: Dict[str, Any], env: Optional[Env],
                     stored: bool = False) -> None:
    """Mute error codes: each as this printer writes its codes (its
    harness's fault_code_pattern), tidied; ConfigError naming the first
    that isn't a code. stored: they are as stored before."""
    if stored and env is not None and not env.known:
        return          # (how this printer writes them isn't known now)
    fc = getattr(env, "fault_codes", None) or {}
    codes, bad = mutemod.parse_codes(s.get("mute_codes"),
                                     str(fc.get("pattern") or ""))
    if bad:
        raise ConfigError(i18n.t(
            "srv.set.mute_codes.bad", code=bad[0],
            example=fc.get("example") or "0002-0532-0000-0002"),
            "mute_codes")
    if len(codes) > mutemod.CODES_MAX:
        raise ConfigError(i18n.t("srv.set.mute_codes.many",
                                 max=mutemod.CODES_MAX), "mute_codes")
    s["mute_codes"] = ", ".join(codes)


def check_cost(s: Dict[str, Any]) -> None:
    """Print cost: each as cost.py reads it, written one way."""
    found: List[ConfigError] = []
    if s["cost_currency"] and not costmod.RX_CURRENCY.fullmatch(
            s["cost_currency"]):
        found.append(ConfigError(i18n.t("srv.set.cost.currency"),
                                 "cost_currency"))
    prices, bad = costmod.parse_prices(s["cost_per_kg"])
    if bad:
        found.append(ConfigError(i18n.t(
            "srv.set.cost.price", entry=bad[0].replace("=", " ").strip()),
            "cost_per_kg"))
    if len(prices) > costmod.MATERIALS_MAX:
        found.append(ConfigError(i18n.t(
            "srv.set.cost.many", most=costmod.MATERIALS_MAX), "cost_per_kg"))
    s["cost_per_kg"] = costmod.prices_text(prices)
    for key in ("cost_watts", "cost_kwh"):
        value = costmod.amount(s[key] or 0)
        if value is None:
            found.append(ConfigError(
                i18n.t("srv.set.cost.watts") if key == "cost_watts"
                else i18n.t("srv.set.cost.kwh"), key))
            continue
        s[key] = costmod.plain_amount(value) if value else ""
    refuse(found)


def _host_in_url(host: str) -> str:
    host = host.strip("[]")
    return f"[{host}]" if ":" in host else host


def _after_host(url: str) -> str:
    """What follows the host in an http address: its port and path
    ("http://u1:4408/x" → ":4408/x")."""
    try:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return ""
        port = f":{u.port}" if u.port else ""
    except ValueError:
        return ""
    rest = url.split("://", 1)[1]
    rest = rest[rest.find("/"):] if "/" in rest else ""
    # A port alone: its slash after it
    return port + (rest or ("/" if port else ""))


def button_kind(b: Any, slot: Any) -> str:
    """A button's kind as it acts: Automatic is what it stands for in its
    place (the first the Web UI, the second the Live Camera, the fault
    button the error page; the third stays Automatic)."""
    kind = str((b or {}).get("kind") or "") if isinstance(b, dict) else ""
    return AUTO_KINDS.get(slot, kind) if kind == "auto" else kind


def bridge_in_use(s: Dict[str, Any]) -> Dict[str, Any]:
    """A printer whose Live Camera is pushraker's own camera bridge
    (standalone, a Bambu Lab printer): the bridge is on while a button
    (a notification's own too) is the Live Camera, as the second is on a
    new printer, and off when none is. The same rule the page saves by, so that a printer added
    and never opened has its bridge too."""
    on = any(button_kind(b, slot) == "camera"
             for slot, b in _slots(s.get("buttons") or {})) or any(
        "camera" in str(t["buttons"]).split(",") for t in _note_holders(s))
    # (a Custom URL chosen in place of the bridge: that address)
    own = button_url(s, "camera")
    s["live_camera"] = own if "://" in own else "bridge" if on else ""
    return s


def _slots(bt: Dict[str, Any]) -> List[Tuple[Any, Dict[str, Any]]]:
    """Each button with its place: (0, 1, 2 or "fault", the button)."""
    out: List[Tuple[Any, Dict[str, Any]]] = list(
        enumerate(bt.get("slots") or []))
    return out + [("fault", bt.get("fault") or {})]


def button_url(s: Dict[str, Any], kind: str) -> str:
    """What Button/link URLs holds for a kind of button ("" nothing:
    its default)."""
    urls = (s.get("buttons") or {}).get("urls")
    return str((urls or {}).get(kind) or "") if isinstance(urls, dict) \
        else ""


def custom_button(s: Dict[str, Any], cid: Any) -> Optional[Dict[str, str]]:
    """One of the user's own buttons, by its id."""
    for c in (s.get("buttons") or {}).get("custom") or []:
        if isinstance(c, dict) and c.get("id") == cid:
            return c
    return None


def _slot_path(s: Dict[str, Any], kind: str) -> str:
    """A kind of button's port and path after the remote access IP or
    hostname: Button/link URLs', else (settings from before it) the
    first button of that kind's own."""
    own = button_url(s, kind)
    if own:
        return "" if "://" in own else own
    bt = s.get("buttons") or DEFAULT_BUTTONS
    for slot, b in _slots(bt):
        if isinstance(b, dict) and button_kind(b, slot) == kind \
                and b.get("path"):
            return str(b["path"])
    return ""


def _here(channels: Any, dests: Any) -> Dict[str, str]:
    """Channels (by destination id) of the destinations there are."""
    ids = {d.get("id") for d in dests or []}
    return {k: v for k, v in (channels or {}).items() if k in ids}


def channels_of(s: Dict[str, Any]) -> Dict[str, str]:
    """Each destination's channel for this printer that has one: the
    printer's, or (from before each printer had its own) the
    destination's."""
    out: Dict[str, str] = {}
    for d in s.get("destinations") or []:
        field = CHANNEL_FIELD.get(d["type"])
        got = str(view(s, d).get(field) or "") if field else ""
        if got:
            out[d["id"]] = got
    return out


def _system_here(channels: Any, dests: Any) -> Dict[str, str]:
    """The system notifications' own channels, as they are kept: an empty
    one is none of their own, so the printer's is used."""
    return {k: v for k, v in _here(channels, dests).items() if v}


def drop_destinations(s: Dict[str, Any], gone: Set[str]) -> bool:
    """Removed destinations (ids) out of settings (a printer's, or the
    system notifications' own, "channels"): what goes to them, and their
    topics and recipients. True when there was any."""
    hit = False
    for key in ASSIGNMENT_KEYS + ("channels",):
        ch = s.get(key)
        if isinstance(ch, dict) and gone & set(ch):
            s[key] = {k: v for k, v in ch.items() if k not in gone}
            hit = True
    for r in list((s.get("rows") or {}).values()) + list(
            s.get("custom") or []):
        if isinstance(r, dict) and gone & set(r.get("to") or []):
            r["to"] = [x for x in r["to"] if x not in gone]
            r["enabled"] = bool(r["to"])
            hit = True
    return hit


def copy_universal(src: Dict[str, Any], dst: Dict[str, Any]) -> bool:
    """Pushraker's own notifications' settings (where they go, priority,
    text) from one printer's settings onto another's. True when that
    changed anything."""
    before = json.dumps([dst["rows"].get(r) for r in UNIVERSAL_ROWS]
                        + [(dst.get("templates") or {}).get(r)
                           for r in UNIVERSAL_ROWS]
                        + [dst.get("system_channels") or {}],
                        sort_keys=True)
    if "channels" in src:
        dst["system_channels"] = _system_here(src.get("channels"),
                                              dst.get("destinations"))
    for rid in UNIVERSAL_ROWS:
        if rid in src.get("rows", {}):
            dst["rows"][rid] = json.loads(json.dumps(src["rows"][rid]))
        tpl = (src.get("templates") or {}).get(rid)
        dst.setdefault("templates", {})
        if tpl is None:
            dst["templates"].pop(rid, None)
        else:
            tpl = json.loads(json.dumps(tpl))
            if isinstance(tpl, dict) and tpl.get("buttons"):
                # (custom buttons are each printer's own: another's
                # would be a button of the same id, not the same one)
                tpl["buttons"] = map_note_buttons(tpl["buttons"],
                                                  lambda i: None)
                if tpl["buttons"] == NOTE_BUTTONS_DEFAULT:
                    tpl.pop("buttons")
            dst["templates"][rid] = tpl
    after = json.dumps([dst["rows"].get(r) for r in UNIVERSAL_ROWS]
                       + [(dst.get("templates") or {}).get(r)
                          for r in UNIVERSAL_ROWS]
                       + [dst.get("system_channels") or {}],
                       sort_keys=True)
    return before != after


def has_app_ui(env: Optional[Env]) -> bool:
    """A printer whose Web UI is its maker's app (Bambu Handy)."""
    return any(a.get("default") and a.get("url")
               for a in getattr(env, "app_urls", None) or [])


def no_ui(s: Dict[str, Any], env: Optional[Env]) -> bool:
    """No Web UI button: the printer has no web page, and nobody entered
    another one (a port or path) for it."""
    return bool(getattr(env, "no_web_page", False)) and \
        not button_url(s, "ui")


def _ui_default(s: Dict[str, Any], env: Optional[Env]) -> str:
    """The Web UI's default port and path, "" where there is none or it
    isn't known."""
    return "" if has_app_ui(env) or is_app_url(s.get("printer_url") or "") \
        else str(getattr(env, "ui_path", "") or "")


def choose_ui(s: Dict[str, Any], env: Optional[Env], path: str = "") -> None:
    """The Web UI's port and path as an address of the user's (`path`, or
    the one there), unless it is the default: nobody chose that."""
    default = _ui_default(s, env)
    if not default:
        return
    bt = s.get("buttons") or {}
    urls = dict(bt.get("urls") or {})
    own = urls.get("ui") or path
    if not own:
        return
    urls.pop("ui", None)
    if own.rstrip("/") != default.rstrip("/"):
        urls["ui"] = own
    if urls != (bt.get("urls") or {}):
        s["buttons"] = dict(bt, urls=urls)
        if not urls:
            s["buttons"].pop("urls")


def follow_ui(s: Dict[str, Any], env: Optional[Env]) -> None:
    """The stored settings' Web UI: its default, unless another was chosen.
    Where that isn't known yet (OLD_FILE), the link itself says which it
    was, as soon as the default is known; the mark stays until then."""
    pu = s.get("printer_url") or ""
    if not pu or is_app_url(pu) or button_url(s, "ui"):
        s.pop(OLD_FILE, None)
    if not pu or not _ui_default(s, env):
        return
    old = s.pop(OLD_FILE, False)
    choose_ui(s, env, (_after_host(pu) or "/") if old else "")
    if s.get("remote_host"):
        s["printer_url"] = ("https://" if pu.startswith("https://")
                            else "http://") + _host_in_url(
            s["remote_host"].strip()) + (_slot_path(s, "ui")
                                         or _ui_default(s, env))


def derive_links(s: Dict[str, Any], env: Optional[Env] = None) -> None:
    """printer_url and live_camera from the remote access IP or hostname
    and the Web UI and Live Camera buttons' own port and path (kept as
    before, for templates, webhooks and older versions). The maker's app
    (Bambu Handy) and Pushraker's live view stay as they are."""
    host = (s.get("remote_host") or "").strip()
    if not host:
        if "://" in button_url(s, "camera"):
            s["live_camera"] = button_url(s, "camera")
        return
    pu = s.get("printer_url") or ""
    lc = s.get("live_camera") or ""
    # The links' own scheme kept (https behind a reverse proxy)
    def root(old: str) -> str:
        return ("https://" if old.startswith("https://") else "http://") \
            + _host_in_url(host)
    if not has_app_ui(env) and not is_app_url(pu):
        s["printer_url"] = root(pu) + (_slot_path(s, "ui")
                                       or _ui_default(s, env)
                                       or _after_host(pu) or "/")
    own = button_url(s, "camera")
    if "://" in own:
        # A whole address typed for the Live Camera (in place of the
        # camera bridge): as typed
        s["live_camera"] = own
    elif lc != "bridge":
        cam = _slot_path(s, "camera")
        s["live_camera"] = root(lc or pu) + cam if cam else ""


def link_host(s: Dict[str, Any]) -> str:
    """The Web UI link's host, "" without one (or its maker's app)."""
    pu = s.get("printer_url") or ""
    try:
        host = "" if not pu or is_app_url(pu) else urlparse(pu).hostname or ""
    except ValueError:
        return ""
    return host if remote_host_ok(host) else ""


def migrate_remote(s: Dict[str, Any]) -> None:
    """Settings from before the remote access IP or hostname: it from the
    UI link's host, the Web UI buttons' port and path from the rest; a
    typed Live Camera link on that host as the Live Camera buttons' path,
    one on another address (or none) as a Custom URL button."""
    if s.get("remote_host"):
        return
    pu = s.get("printer_url") or ""
    host = ""
    try:
        if pu and not is_app_url(pu) and urlparse(pu).hostname:
            host = urlparse(pu).hostname or ""
    except ValueError:
        host = ""
    bt = s.get("buttons") or json.loads(json.dumps(DEFAULT_BUTTONS))
    every = _slots(bt)
    if host:
        s["remote_host"] = host
        rest = _after_host(pu)
        for slot, b in every:
            if button_kind(b, slot) == "ui" and not b.get("path") and rest \
                    and rest != "/":
                b["path"] = rest
    lc = s.get("live_camera") or ""
    if lc and lc == str((bt.get("urls") or {}).get("camera") or ""):
        # (the Live Camera's own address from Button/link URLs, on a
        # printer with no remote access IP or hostname: not an old link)
        lc = ""
    if lc and lc != "bridge":
        try:
            same = bool(host) and (urlparse(lc).hostname or "").lower() \
                == host.lower()
        except ValueError:
            same = False
        for slot, b in every:
            if button_kind(b, slot) != "camera":
                continue
            if same:
                b["path"] = _after_host(lc) or "/"
            else:
                b.clear()
                b.update(kind="custom", name="Live Camera", url=lc)
                break
        if not same:
            s["live_camera"] = ""
    s["buttons"] = normal_buttons(bt)


def _swap_host(url: str, old: str, new: str) -> str:
    """url with its host `old` changed to `new` (its own port kept)."""
    try:
        u = urlparse(url)
        if not u.hostname or u.hostname.lower() != old.lower():
            return url
        port = f":{u.port}" if u.port else ""
    except ValueError:
        return url
    host = f"[{new}]" if ":" in new else new
    return u._replace(netloc=host + port).geturl()


def _follow_ui_host(old_url: str, s: Dict[str, Any],
                    current: Optional[Dict[str, Any]] = None) -> None:
    """The UI link's address changed (a new IP, a Tailscale name): the
    other links on this printer's buttons that used the old one (a typed
    Live Camera link, Custom URL buttons) change with it. current: the
    settings from before; an address typed in this same save (another
    than it was) is left as typed."""
    new_url = s.get("printer_url") or ""
    if not old_url or not new_url or is_app_url(old_url) or \
            is_app_url(new_url):
        return
    try:
        old, new = urlparse(old_url).hostname, urlparse(new_url).hostname
    except ValueError:
        return
    if not old or not new or old.lower() == new.lower():
        return
    was = current or {}
    wbt = was.get("buttons") or {}
    wurls = wbt.get("urls") or {}
    wcustom = {c.get("id"): c.get("url") for c in wbt.get("custom") or []
               if isinstance(c, dict)}
    wlinks = was.get("plugin_links") or {}

    def kept(now: Any, before: Any) -> bool:
        # (no settings from before to go by: every one follows)
        return current is None or str(now or "") == str(before or "")
    lc = s.get("live_camera") or ""
    if lc and lc != "bridge" and kept(lc, was.get("live_camera")):
        s["live_camera"] = _swap_host(lc, old, new)
    bt = s.get("buttons") or {}
    for b in list(bt.get("slots") or []) + [bt.get("fault") or {}]:
        if isinstance(b, dict) and b.get("kind") == "custom" and b.get("url"):
            b["url"] = _swap_host(str(b["url"]), old, new)
    for c in bt.get("custom") or []:
        if isinstance(c, dict) and c.get("url") and kept(
                c["url"], wcustom.get(c.get("id"))):
            c["url"] = _swap_host(str(c["url"]), old, new)
    # ...and what was typed whole in Button/link URLs (the Live Camera's
    # Custom URL, Spoolman's address, an MMU's panel's)
    urls = bt.get("urls") or {}
    for kind in ("camera", "spoolman"):
        if "://" in str(urls.get(kind) or "") and kept(
                urls[kind], wurls.get(kind)):
            urls[kind] = _swap_host(str(urls[kind]), old, new)
    if "://" in str(urls.get("camera") or "") and lc and lc != "bridge":
        s["live_camera"] = urls["camera"]
    links = s.get("plugin_links") or {}
    for pid in list(links):
        if kept(links[pid], wlinks.get(pid)):
            links[pid] = _swap_host(str(links[pid]), old, new)


def _encodable(v: Any) -> Any:
    """A request without half characters (half an emoji, which JSON can
    hold and no file can): left out, as control characters are."""
    if isinstance(v, str):
        return RX_HALF.sub("", v)
    if isinstance(v, dict):
        return {_encodable(k): _encodable(x) for k, x in v.items()}
    return [_encodable(x) for x in v] if isinstance(v, list) else v


def validate(data: Dict[str, Any], current: Dict[str, Any],
             env: Optional[Env] = None) -> Dict[str, Any]:
    """Merge submitted JSON over current settings and validate."""
    if not isinstance(data, dict):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    data = _legacy_data(merge_page(_encodable(data), current), current)
    s = json.loads(json.dumps(current))
    if data.get("destinations_kept") == []:
        s[FORGET] = True
    for key in BOOL_FIELDS:
        if key in data:
            s[key] = bool(data[key])
    for key in STRING_FIELDS:
        if key in data:
            s[key] = tidy_name(data[key]) if key == "name" else \
                str(data[key] or "").strip()
    if "camera" in data:
        s["camera_none"] = not s["camera"] and bool(
            data.get("camera_none", True))
    for key, lo, hi in (("filament_low_percent", 0, 90),
                        ("filament_low_grams", 0, 5000)):
        if key in data:
            try:
                s[key] = int(data[key] or 0)
            except (TypeError, ValueError, OverflowError):
                raise ConfigError(i18n.t("srv.set.filament_numbers"), key)
        if not lo <= s[key] <= hi:
            raise ConfigError(i18n.t("srv.set.filament_range"), key)
    if "layers_complete" in data:
        try:
            s["layers_complete"] = int(data["layers_complete"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.layer"), "layers_complete")
    if "driver_temp" in data:
        try:
            s["driver_temp"] = int(data["driver_temp"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.driver_number"), "driver_temp")
    if not 40 <= s["driver_temp"] <= 150:
        raise ConfigError(i18n.t("srv.set.driver_range"), "driver_temp")
    if "bed_cool_temp" in data:
        try:
            s["bed_cool_temp"] = int(data["bed_cool_temp"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.bed_number"), "bed_cool_temp")
    if not 20 <= s["bed_cool_temp"] <= 100:
        raise ConfigError(i18n.t("srv.set.bed_range"), "bed_cool_temp")
    if "reconnect_minutes" in data:
        try:
            s["reconnect_minutes"] = int(data["reconnect_minutes"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.reconnect_number"), "reconnect_minutes")
    if not 1 <= s["reconnect_minutes"] <= 1440:
        raise ConfigError(i18n.t("srv.set.reconnect_range"),
                          "reconnect_minutes")
    for key, most in (
            ("maintenance_repeat_days", maintenance.REPEAT_DAYS_MAX),
            ("maintenance_repeat_times", maintenance.REPEAT_TIMES_MAX)):
        try:
            number = int(data.get(key, s[key]))
        except (TypeError, ValueError, OverflowError):
            number = -1
        if not 0 <= number <= most:
            raise ConfigError(
                i18n.t("srv.set.maint_days", most=most)
                if key == "maintenance_repeat_days"
                else i18n.t("srv.set.maint_times", most=most), key)
        s[key] = number
    if "countdown" in data:
        try:
            s["countdown"] = int(data["countdown"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.countdown_number"), "countdown")
    if not 0 <= s["countdown"] <= 60:
        raise ConfigError(i18n.t("srv.set.countdown_range"), "countdown")
    if "dryer_humidity" in data:
        try:
            s["dryer_humidity"] = int(data["dryer_humidity"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.humidity_number"), "dryer_humidity")
    if not 10 <= s["dryer_humidity"] <= 90:
        raise ConfigError(i18n.t("srv.set.humidity_range"), "dryer_humidity")
    if "mmu_humidity" in data:
        try:
            s["mmu_humidity"] = int(data["mmu_humidity"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.mmu_humidity"), "mmu_humidity")
    if not 10 <= s["mmu_humidity"] <= 90:
        raise ConfigError(i18n.t("srv.set.mmu_humidity"), "mmu_humidity")
    if "disk_limit" in data:
        s["disk_limit"] = disk_limit_text(data["disk_limit"])
    if s["disk_limit"] and not disk_limit_ok(s["disk_limit"]):
        raise ConfigError(i18n.t("srv.set.disk_limit"), "disk_limit")
    if "upcoming_pause_layers" in data:
        try:
            s["upcoming_pause_layers"] = int(data["upcoming_pause_layers"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.pause_number"),
                              "upcoming_pause_layers")
    if not 1 <= s["upcoming_pause_layers"] <= 10:
        raise ConfigError(i18n.t("srv.set.pause_range"),
                          "upcoming_pause_layers")
    if "report_interval" in data:
        try:
            s["report_interval"] = int(data["report_interval"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.report_number"), "report_interval")
    if not 5 <= s["report_interval"] <= 720:
        raise ConfigError(i18n.t("srv.set.report_range"), "report_interval")
    rows = data.get("rows") or {}
    if not isinstance(rows, dict):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    for rid, row in rows.items():
        if rid not in s["rows"] or not isinstance(row, dict):
            continue
        r = s["rows"][rid]
        r["enabled"] = bool(row.get("enabled", r["enabled"]))
        if row.get("priority") in PRIORITIES:
            r["priority"] = row["priority"]
        r["email"] = bool(row.get("email", r["email"]))
        if "to" in row:
            r["to"] = clean_to(row["to"])
        elif ("enabled" in row or "email" in row) and \
                r.get("to") is not None:
            # The shape from before destinations (push on/off, email
            # on/off; HelixScreen's plugin) over a row with its own list:
            # email is its email accounts, push all the others. Off takes
            # out all of that kind; on keeps the ones it has, else adds
            # every one
            kinds = {d["id"]: dest_kind(d["type"])
                     for d in s.get("destinations") or []}
            for given, mail in (("enabled", False), ("email", True)):
                if given not in row:
                    continue
                mine = [i for i, k in kinds.items()
                        if (k == "email") is mail]
                if not row[given]:
                    r["to"] = [i for i in r["to"] if i not in mine]
                elif not any(i in mine for i in r["to"]):
                    r["to"] = r["to"] + mine
    types = {str(d.get("id")): str(d.get("type")) for d in (
        data["destinations"] if isinstance(data.get("destinations"), list)
        else s.get("destinations") or []) if isinstance(d, dict)}
    if "dest_channels" in data:
        s["dest_channels"] = clean_channels(data["dest_channels"], types)
    if "system_channels" in data:
        s["system_channels"] = clean_channels(data["system_channels"], types)
    if "buttons" in data:
        raw = data["buttons"]
        if isinstance(raw, dict):
            # What a request doesn't mention stays as it is (the places
            # sent without the addresses or the custom buttons didn't
            # mean to delete those). A button sent with a port and path
            # of its own (as they were saved before Button/link URLs)
            # says its kind's: that one is the button's, the rest stay
            was = current.get("buttons") or {}
            raw = dict(raw)
            for key in ("urls", "custom", "fault"):
                if key not in raw and was.get(key):
                    raw[key] = json.loads(json.dumps(was[key]))
                    if key == "urls":
                        slots = raw.get("slots")
                        places = list(enumerate(
                            slots if isinstance(slots, list) else []))
                        for slot, b in places + [("fault", raw.get("fault"))]:
                            if not isinstance(b, dict) or not str(
                                    b.get("path") or "").strip():
                                continue
                            kind = b.get("kind")
                            if kind == "auto":
                                kind = AUTO_KINDS.get(slot)
                            # (only the kinds a port and path is for)
                            if kind in ("ui", "camera"):
                                raw[key].pop(kind, None)
        s["buttons"] = clean_buttons(raw)
    if "plugin_links" in data:
        # (a backup's; the page sets them through the plugin's Settings)
        s["plugin_links"] = clean_plugin_links(data["plugin_links"] or {})
    if "reminders" in data:
        s["reminders"] = clean_reminders(data["reminders"] or [], True)
    if "templates" in data:
        tpls = data["templates"]
        if not isinstance(tpls, dict):
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        for key, t in tpls.items():
            if key not in TEMPLATE or not isinstance(t, (dict, type(None))):
                continue
            if not t:
                s["templates"].pop(key, None)        # reset to the default
                continue
            had = s["templates"].get(key) or {}
            new = dict(had)
            for field in TEMPLATE_FIELDS:
                if field in t and t[field] is None:
                    # (the default again: whole_notes)
                    new.pop(field, None)
                    new.pop(WORD_LANGUAGE.get(field, ""), None)
                elif field in t:
                    new[field] = t[field]
            t = {k: v for k, v in t.items() if v is not None}
            for field, lang in WORD_LANGUAGE.items():
                # (the page sends the whole of an edited notification:
                # an edit it didn't change stays as it was made; what
                # it did is in place of the default the page showed)
                if field not in t or (field in had
                                      and t[field] == had[field]):
                    continue
                new.pop(lang, None)
                new[lang] = str(t.get(lang) or data.get("texts_language")
                                or "")
            s["templates"][key] = new
        s["templates"] = clean_templates(s["templates"], strict=True)
    if "custom" in data:
        s["custom"] = clean_custom(data["custom"], strict=True)
    drop_lost_note_buttons(s)
    if "custom_kept" in data and \
            data["custom_kept"] != current.get("custom_kept"):
        # (a reset of the custom notifications: the ones kept in the file
        # because they couldn't be loaded go too; a backup's come back.
        # The page never sends them)
        s["custom_kept"] = clean_kept(data["custom_kept"])
    bad = topics_not_for(s)
    if bad:
        raise ConfigError(i18n.t("srv.set.telegram_topics",
                                 names=", ".join(bad)), "topic")
    # (what is typed freely: all that is wrong in it is said at once, with
    # the destinations' below)
    refused: List[ConfigError] = []

    def tried(check: Callable[[], Any]) -> Any:
        try:
            return check()
        except ConfigError as e:
            refused.extend(e.every)
            return None
    tried(lambda: check_updates(s))
    tried(lambda: check_mute_codes(
        s, env, bool(data.get(AS_STORED)) or s["mute_codes"]
        == current.get("mute_codes")))
    tried(lambda: check_cost(s))
    if s["time_left"] == "first_layer":       # 0.3.1's name
        s["time_left"] = "slicer_first_layer"
    if env is not None and not env.known and (
            data.get(AS_STORED) or s["time_left"] == current.get("time_left")):
        # The printer is off: which methods it has, and which is its
        # default, isn't known. One chosen before stays as it is
        pass
    elif env is not None:
        if s["time_left"] and env.time_methods and \
                s["time_left"] not in {m["id"] for m in env.time_methods}:
            raise ConfigError(i18n.t("srv.set.time_left"), "time_left")
        if s["time_left"] == env.time_default:
            s["time_left"] = ""          # the printer's default: follow it
    marks = [m.strip() for m in s["progress_marks"].split(",") if m.strip()]
    if any(m not in ("25", "50", "75") for m in marks):
        raise ConfigError(i18n.t("srv.set.progress_marks"),
                          "progress_marks")
    s["progress_marks"] = ",".join(
        str(m) for m in PROGRESS_MARKS if str(m) in marks)
    vals = [v.strip() for v in str(s.get("progress_values") or
                                    "25,50,75").split(",")]
    if len(vals) != 3 or not all(v.isdecimal() and len(v) < 9 and 1 <= int(v) <= 99
                                 for v in vals):
        raise ConfigError(i18n.t("srv.set.progress_values"),
                          "progress_values")
    s["progress_values"] = ",".join(str(int(v)) for v in vals)
    if "progress_over" in data:
        try:
            s["progress_over"] = int(data["progress_over"])
        except (TypeError, ValueError, OverflowError):
            raise ConfigError(i18n.t("srv.set.progress_over"), "progress_over")
    if not 0 <= s["progress_over"] <= PROGRESS_OVER_MAX:
        raise ConfigError(i18n.t("srv.set.progress_over"), "progress_over")

    for key in STRING_FIELDS:
        if RX_CONTROL.search(s[key]):
            raise ConfigError(i18n.t("srv.set.control", setting=key), key)
    if not RX_CAMERA.fullmatch(s["camera"]):
        raise ConfigError(i18n.t("srv.set.camera"), "camera")
    if s["layers_complete"] not in (1, 2, 3):
        raise ConfigError(i18n.t("srv.set.layer"), "layers_complete")
    s["console"] = s["console"].lower() or "all"
    if s["console"] not in CONSOLE_MODES:
        raise ConfigError(i18n.t("srv.set.console"),
                          "console")
    s["picture_turn"] = s["picture_turn"].lower() or "auto"
    if s["picture_turn"] not in PICTURE_TURNS:
        raise ConfigError(i18n.t("srv.set.turn"), "picture_turn")
    for key in ("first_layer_objects", "complete_objects"):
        if s[key] not in ("each", "once"):
            raise ConfigError(i18n.t("srv.set.by_object"), key)
    if not s["mainsail_link"]:
        s["mainsail_link"] = "hidden"
    if s["mainsail_link"] not in ("shown", "hidden"):
        raise ConfigError(i18n.t("srv.set.mainsail"),
                          "mainsail_link")
    events = [e.strip() for e in s["filament_change_events"].split(",")
              if e.strip()]
    if any(e not in ("loaded", "unloaded") for e in events):
        raise ConfigError(i18n.t("srv.set.filament_events"),
                          "filament_change_events")
    s["filament_change_events"] = ",".join(events)
    s["name"] = tidy_name(s["name"])
    if not RX_NAME.fullmatch(s["name"]):
        raise ConfigError(i18n.t("srv.set.name"), "name")
    if not s["timezone"]:
        s["timezone"] = "browser"
    for key in ("timezone", "browser_timezone"):
        if not RX_TIMEZONE.fullmatch(s[key]):
            raise ConfigError(i18n.t("srv.set.timezone"), key)
    s["remote_host"] = addresses.seen(s.get("remote_host"))
    if s["remote_host"]:
        if not remote_host_ok(s["remote_host"]):
            raise ConfigError(i18n.t("srv.set.remote_host"), "remote_host")
        if not s["remote_host"].isascii():
            s["remote_host"] = addresses.host(s["remote_host"])
    # A Web UI link sent with a port and path of its own: chosen (not the
    # default, nor the one there already)
    path = _after_host(s["printer_url"]) or "/"
    chosen = ""
    if "printer_url" in data:
        if not s["printer_url"] or data.get(UI_DEFAULT):
            s.pop(OLD_FILE, None)       # the default's
        elif data.get(WHOLE) or path != (_after_host(
                current.get("printer_url") or "") or "/"):
            # (settings that are whole say it for themselves: that it is
            # as the one here doesn't make it the default)
            chosen = path
            if not _ui_default(s, env):
                s[OLD_FILE] = True
    if button_url(s, "ui") or is_app_url(s["printer_url"]):
        s.pop(OLD_FILE, None)
    choose_ui(s, env, chosen)
    derive_links(s, env)
    s["plugin_links"] = clean_plugin_links(s.get("plugin_links") or {})
    if s["printer_url"] and not is_app_url(s["printer_url"]):
        s["printer_url"] = addresses.link(s["printer_url"])
        if not s["printer_url"]:
            raise ConfigError(i18n.t("srv.set.ui_link"), "printer_url")
    lc = s.get("live_camera") or ""
    if lc and lc != "bridge":
        s["live_camera"] = addresses.link(lc)
        if not s["live_camera"]:
            raise ConfigError(i18n.t("srv.set.live_camera"),
                              "live_camera")
    if not data.get(WHOLE):
        _follow_ui_host(current.get("printer_url") or "", s, current)
    if "destinations" in data:
        s["destinations"] = tried(lambda: validate_destinations(
            data["destinations"], current.get("destinations") or [], s)) or []
    else:
        # The stored ones, checked again (a stored problem shows)
        s["destinations"] = [_check_destination(
            d, d, s) for d in s.get("destinations") or []]
    refuse(refused)
    _sync_to(s)
    # A removed destination's topics and recipients go with it (the next
    # one added may get its id)
    s["dest_channels"] = _here(s.get("dest_channels"), s["destinations"])
    s["system_channels"] = _system_here(s.get("system_channels"),
                                        s["destinations"])
    if DND_KEY in data:
        s[DND_KEY] = data[DND_KEY]
    s[DND_KEY] = dnd_only(s.get(DND_KEY),
                          dests={d["id"] for d in s["destinations"]})
    # A destination a notification sends to needs this printer's channel
    ss = system_settings(s)
    # The system notifications' own channels: checked as a printer's. One
    # that isn't right stops only them (view)
    wrong: Dict[str, str] = {}
    partly: Set[str] = set()
    for d in s["destinations"]:
        if s["system_channels"].get(d["id"]):
            p = next((p for p in _check_destination(d, d, ss).get(
                "problems") or [] if p["field"] == CHANNEL_FIELD.get(
                    d["type"])), {})
            wrong[d["id"]] = p.get("message", "")
            if p.get("part"):
                partly.add(d["id"])
    for d in s["destinations"]:
        field = CHANNEL_FIELD.get(d["type"]) \
            if d["type"] in CHANNEL_REQUIRED else None
        # (one that's off isn't sent to)
        if not field or not d["enabled"]:
            continue
        # Used by a notification of this printer's: its channel here;
        # only by the system notifications: theirs will do
        # (a notification this printer doesn't have, a plugin's not
        # installed say, uses nothing: the page doesn't show it, so
        # nobody could give it a channel or take it off)
        users = [rid for rid, ids in all_to(s) if d["id"] in ids
                 and (env is None or rid not in ROW_IDS
                      or (rid in available_rows(env)
                          and rid not in env.rows_missing))]
        own = [r for r in users if r not in UNIVERSAL_ROWS]
        if own and not str(view(s, d).get(field) or "").strip():
            _also(d, i18n.t("srv.svc.missing", printer=s["name"],
                            channel=services.channel_labels()[d["type"]])
                  if d["type"] in services.CHANNELS else i18n.t(
                {"ntfy": "srv.set.missing.topic",
                 "email": "srv.set.missing.recipients"}[d["type"]],
                printer=s["name"]), field, missing=not wrong.get(d["id"]))
        # By a system notification: theirs, or with none set the
        # printer's (the page is shown that one, and asks for one)
        system = [r for r in users if r in UNIVERSAL_ROWS]
        theirs = str(view(ss, d).get(field) or "").strip()
        if (system or (users and not own)) and not theirs:
            _also(d, i18n.t("srv.svc.missing.system",
                            channel=services.channel_labels()[d["type"]])
                  if d["type"] in services.CHANNELS else i18n.t(
                {"ntfy": "srv.set.missing.system_topic",
                 "email": "srv.set.missing.system_recipients"}[d["type"]]),
                "system_channels")
    for d in s["destinations"]:
        if wrong.get(d["id"]):
            _also(d, wrong[d["id"]], "system_channels",
                  part=d["id"] in partly)
        if d.get("problem"):
            if d["id"] in wrong:
                d["own_system"] = True
            d.pop("problem_part", None)
            whole = [p for p in d["problems"] if not p.get("part")]
            if not whole:
                d["problem_part"] = True
            elif all(p["field"] == "system_channels" for p in whole):
                # (the first is what the page goes by: only these stop)
                d["problems"].sort(key=lambda p: bool(p.get("part")))
                d["problem"] = d["problems"][0]["message"]
                d["problem_field"] = "system_channels"
    # (one that isn't fully set up, or that nothing goes to yet, is saved
    # as it is: only none at all, or none on, is refused)
    if s["enabled"] and not any(d["enabled"] for d in s["destinations"]):
        raise ConfigError(i18n.t("srv.set.no_dest_enabled")
                          if s["destinations"] else
                          i18n.t("srv.set.no_dest"), "destinations")
    return s


def shown(s: Dict[str, Any]) -> Dict[str, Any]:
    """The settings as the page is given them: secrets blanked, and where
    each notification goes and each destination's channel worked out."""
    out = json.loads(json.dumps(s))
    for d in out.get("destinations") or []:
        orig = next(x for x in s["destinations"] if x["id"] == d["id"])
        d["ready"] = dest_ready(s, orig)
        # Which service and server the stored secret is for (the page
        # keeps it only while those stay)
        d["secret_scope"] = stored_scope(d["secret_for"]) if d["secret"] \
            else ""
        # (an MQTT password that was entered for an encrypted connection)
        d["secret_encrypted"] = bool(d["secret"]) and \
            entered_encrypted(d["secret_for"])
        for key in SECRET_FIELDS:
            d[f"has_{key}"] = bool(d[key])
            d[key] = ""
        d.pop("secret_for", None)
        d.pop("email_password_for", None)
    out.pop("camera_none", None)
    # Each notification's destinations as they are now (settings from
    # before: worked out from push and email on), and each destination's
    # channel for this printer (its own, where the printer has none yet)
    for rid in ROW_IDS:
        out["rows"][rid]["to"] = row_to(s, s["rows"][rid], rid)
    for c, oc in zip(s.get("custom") or [], out.get("custom") or []):
        oc["to"] = row_to(s, c)
    chans: Dict[str, str] = {}
    for d in s.get("destinations") or []:
        field = CHANNEL_FIELD.get(d["type"])
        if field:
            ch = channel(s, d)
            chans[d["id"]] = ch if ch is not None else str(d.get(field) or "")
    out["dest_channels"] = chans
    # The system notifications' own, where set; the page shows the
    # printer's in place of one that isn't (never given as theirs: a save
    # would then make it theirs, on standalone for every printer)
    out["system_channels"] = _system_here(s.get("system_channels"),
                                          s.get("destinations"))
    # The incoming webhooks' keys: only through /server/pushraker/hooks
    out.pop("hooks", None)
    out.pop(OLD_FILE, None)
    out.pop(UI_DEFAULT, None)
    return out


def merge_page(data: Dict[str, Any],
               current: Dict[str, Any]) -> Dict[str, Any]:
    """A page sends everything it shows, also what was changed since on
    another page. With it, what it was opened on:

      page: {"was": what it would have sent when it was opened,
             "loaded": the settings it was given then (shown()),
             "added": [ids of the destinations added on it]}

    What wasn't touched on the page (as in `was`) and was changed
    elsewhere since (stored now is another than `loaded`) stays as it is
    stored. A destination, a custom notification or a custom button that
    isn't in `was` and is stored was added elsewhere: kept, with what goes
    to it. One in `was` that isn't stored was removed elsewhere: not
    brought back (without its token). With nothing changed elsewhere it is
    all as sent; so it is without `page` (an older page, another
    program)."""
    page = data.get("page")
    # (of the shape a page sends, or not at all)
    if isinstance(page, dict) and any(
            isinstance(d, dict) and not isinstance(d.get(k, kind()), kind)
            for d in (page.get("was"), page.get("loaded"))
            for k, kind in (("rows", dict), ("templates", dict),
                            ("buttons", dict), ("dest_channels", dict),
                            ("system_channels", dict), ("custom", list),
                            ("plugin_links", dict), ("destinations", list))):
        page = None
    was = page.get("was") if isinstance(page, dict) else None
    loaded = page.get("loaded") if isinstance(page, dict) else None
    if not isinstance(was, dict) or not isinstance(loaded, dict):
        return data
    data = json.loads(json.dumps(data))
    del data["page"]
    now = shown(current)

    def fields(new: Dict[str, Any], old: Any, had: Any, cur: Any,
               put: Any = None) -> None:
        """What `new` has untouched and was changed elsewhere: out of it,
        or as it is stored (put)."""
        if not all(isinstance(x, dict) for x in (old, had, cur)):
            return
        for k in list(new):
            if k in old and k in had and new[k] == old[k] and \
                    cur.get(k) != had[k]:
                if put is None:
                    new.pop(k)
                else:
                    new[k] = put.get(k)

    def items(key: str, by: str, src: Any = None) -> Tuple[
            Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        """A list in was, loaded and what is stored, by its items' name."""
        return tuple({      # type: ignore[return-value]
            str(x.get(by)).lower(): x for x in (
                d.get(key) if isinstance(d.get(key), list) else [])
            if isinstance(x, dict)} for d in (src or (was, loaded, now)))

    def merged(new: List[Any], key: str, by: str, src: Any = None,
               whole: Any = None) -> Tuple[List[Any], List[Any]]:
        """A list sent, and the items added elsewhere."""
        old, had, cur = items(key, by, src)
        whole = whole or cur
        out, sent = [], set()
        for x in new:
            name = str(x.get(by)).lower() if isinstance(x, dict) else ""
            if name in old and name not in cur:
                continue            # (removed elsewhere)
            if isinstance(x, dict):
                sent.add(name)
                fields(x, old.get(name), had.get(name), cur.get(name),
                       whole.get(name))
            out.append(x)
        return out, [whole[n] for n in cur if n not in old and n not in sent]
    rows, had_rows = data.get("rows"), was.get("rows")
    raw, custom = data.get("destinations"), data.get("custom")
    old_ids = set(items("destinations", "id")[0])
    added_here = {str(d.get("id")) for d in raw if isinstance(d, dict)} \
        - old_ids if isinstance(raw, list) else set()
    # (also one stored already, with the printer saved before this one)
    if isinstance(page.get("added"), list):
        added_here |= {str(x) for x in page["added"]}

    def goes(new: Any, old: Any, cur: Any, stored: Any) -> None:
        """Where a notification goes: what was ticked or cleared here,
        and what was elsewhere."""
        if not isinstance(new, dict) or not isinstance(stored, dict) or \
                not isinstance(new.get("to"), list):
            return
        theirs = list((cur or {}).get("to") or [])
        mine = set((old or {}).get("to") or []) & old_ids
        new["to"] = [x for x in new["to"]
                     if x in theirs or x not in mine] + [
            x for x in theirs if x not in mine and x not in new["to"]
            # (by its own list; not from push on, email on, which take in
            # one just added on this page)
            and (x not in added_here or stored.get("to") is not None)]
    if isinstance(rows, dict):
        for rid, r in rows.items():
            old = (had_rows or {}).get(rid) if isinstance(
                had_rows, dict) else None
            if not isinstance(r, dict) or not isinstance(old, dict):
                continue
            goes(r, old, now["rows"].get(rid), current["rows"].get(rid))
            to = r.pop("to", None)
            fields(r, old, (loaded.get("rows") or {}).get(rid),
                   now["rows"].get(rid))
            if to is not None:
                r["to"] = to
    by_name = {c["name"].lower(): c for c in current.get("custom") or []}
    if isinstance(custom, list) and isinstance(was.get("custom"), list):
        old_custom, _, cur_custom = items("custom", "name")
        for c in custom:
            n = str(c.get("name")).lower() if isinstance(c, dict) else ""
            if n in old_custom:
                goes(c, old_custom[n], cur_custom.get(n), by_name.get(n))
        tos = {id(c): c.pop("to") for c in custom
               if isinstance(c, dict) and "to" in c}
        out, new = merged(custom, "custom", "name", whole=by_name)
        for c in out:
            if id(c) in tos:
                c["to"] = tos[id(c)]
        # (one of a name given here and elsewhere: this page's gets a
        # number, unless it's the same one, sent again)
        taken = {str(c.get("name")).lower() for c in out
                 if isinstance(c, dict)} | set(by_name)
        for c in list(out):
            n = str(c.get("name")).lower() if isinstance(c, dict) else ""
            there = by_name.get(n)
            if n in old_custom or there is None or all(
                    c.get(k, there[k]) == there[k]
                    for k in ("when", "title", "contents", "evaluate")):
                continue
            c["name"] = _free_name(str(c["name"]), taken, "_")
            taken.add(c["name"].lower())
            new.append(there)
        data["custom"] = out + json.loads(json.dumps(new))
    if isinstance(raw, list) and isinstance(was.get("destinations"), list):
        # A token or password typed here is for the server and account it
        # stands beside on this page, never for one put there elsewhere
        # since
        typed = {id(d): {k: d[k] for k in SECRET_BESIDE if k in d}
                 for d in raw if isinstance(d, dict)
                 and any(str(d.get(k) or "").strip() for k in SECRET_FIELDS)}
        out, new = merged(raw, "destinations", "id")
        for d in out:
            if id(d) in typed:
                d.update(typed[id(d)])
        names = {str(d["name"]).lower() for d in new}
        taken = names | {str(d.get("name")).lower() for d in out
                         if isinstance(d, dict)}
        for d in out:
            if isinstance(d, dict) and str(d.get("name")).lower() in names:
                d["name"] = _free_name(str(d["name"]), taken)
                taken.add(d["name"].lower())
        data["destinations"] = out + [
            {k: d[k] for k in ("id", "type", "name", "enabled",
                               "email_port") + DEST_STRING_FIELDS}
            for d in new]
    # One value for each of several names: added, changed or removed
    # elsewhere and untouched here, as it is stored
    for key in ("dest_channels", "system_channels", "plugin_links"):
        new = data.get(key)
        if not isinstance(new, dict) or not isinstance(was.get(key), dict):
            continue
        old, had, cur = was[key], loaded.get(key) or {}, now.get(key) or {}
        for k in set(new) | set(old) | set(cur):
            if new.get(k, "") == old.get(k, "") and \
                    cur.get(k, "") != had.get(k, ""):
                new[k] = cur.get(k, "")
        data[key] = {k: v for k, v in new.items() if v or k in cur}
    bt, old_bt = data.get("buttons"), was.get("buttons")
    if isinstance(bt, dict) and isinstance(old_bt, dict):
        had_bt, cur_bt = (x.get("buttons") or {} for x in (loaded, now))
        for key in ("slots", "fault"):
            if key in bt and bt[key] == old_bt.get(key) and \
                    cur_bt.get(key) != had_bt.get(key):
                bt[key] = cur_bt.get(key)
        new = bt.get("urls")
        if isinstance(new, dict):
            old, had, cur = (x.get("urls") or {}
                             for x in (old_bt, had_bt, cur_bt))
            for k in set(new) | set(old) | set(cur):
                if new.get(k, "") == old.get(k, "") and \
                        cur.get(k, "") != had.get(k, ""):
                    new[k] = cur.get(k, "")
        if isinstance(bt.get("custom"), list):
            out, more = merged(bt["custom"], "custom", "id",
                               (old_bt, had_bt, cur_bt))
            bt["custom"] = out + more
    tpls, old_tpls = data.get("templates"), was.get("templates")
    if isinstance(tpls, dict) and isinstance(old_tpls, dict):
        fields(tpls, old_tpls,
               {k: (loaded.get("templates") or {}).get(k) for k in tpls},
               now.get("templates") or {})
    fields_of = ("destinations", "custom", "rows", "templates", "buttons",
                 "dest_channels", "system_channels", "plugin_links",
                 "texts_language")
    top = {k: v for k, v in data.items() if k not in fields_of}
    fields(top, was, loaded, now)
    return dict({k: v for k, v in data.items() if k in fields_of}, **top)


def _legacy_data(data: Dict[str, Any],
                 current: Dict[str, Any]) -> Dict[str, Any]:
    """A request in the shape from before destinations (one push service,
    one email account, one webhook, as flat settings): applied to the
    first destination of each kind, made when it isn't there. Scripts
    that saved settings that way keep working."""
    keys = set(LEGACY_STRING_FIELDS + LEGACY_BOOL_FIELDS + SECRET_FIELDS
               + ("email_port",))
    if "destinations" in data or not keys & set(data):
        return data
    data = dict(data)
    dests = [dict(d) for d in current.get("destinations") or []]
    for d in dests:
        for key in SECRET_FIELDS:
            d[key] = ""             # empty: keep the stored one
    forget = data.get("forget") if isinstance(data.get("forget"),
                                              list) else []

    def first(kind: str, make: bool) -> Optional[Dict[str, Any]]:
        d = next((x for x in dests if dest_kind(x["type"]) == kind), None)
        if d is None and make:
            d = new_destination(kind if kind != "push" else str(
                data.get("provider") or "ntfy"), kind)
            for key in SECRET_FIELDS:
                d[key] = ""
            dests.append(d)
        return d
    push_keys = {"provider", "push_enabled", "secret"} | set(DEST_PUSH_FIELDS)
    if push_keys & set(data):
        d = first("push", bool(data.get("push_enabled", True)) and any(
            data.get(k) for k in push_keys - {"push_enabled", "topic",
                                              "auth"}))
        if d is not None:
            if data.get("provider") in PROVIDERS:
                d["type"] = data["provider"]
            if "push_enabled" in data:
                d["enabled"] = bool(data["push_enabled"])
            for key in DEST_PUSH_FIELDS + ("secret",):
                if key in data:
                    d[key] = data[key]
    email_keys = {"email_enabled", "email_port", "email_password"} | set(
        DEST_EMAIL_FIELDS)
    if email_keys & set(data):
        d = first("email", bool(data.get("email_enabled")))
        if d is not None:
            if "email_enabled" in data:
                d["enabled"] = bool(data["email_enabled"])
            for key in DEST_EMAIL_FIELDS + ("email_port", "email_password"):
                if key in data:
                    d[key] = data[key]
    if {"webhook_enabled", "webhook_url"} & set(data):
        d = first("webhook", bool(data.get("webhook_enabled")))
        if d is not None:
            if "webhook_enabled" in data:
                d["enabled"] = bool(data["webhook_enabled"])
            if "webhook_url" in data:
                d["webhook_url"] = data["webhook_url"]
    for d in dests:
        d["forget"] = [k for k in SECRET_FIELDS if k in forget]
    for key in keys:
        data.pop(key, None)
    data["destinations"] = dests
    return data


def validate_destinations(raw: Any, current: List[Dict[str, Any]],
                          s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The page's destinations over the stored ones (by id): a secret left
    empty keeps the stored one, for the same service and server."""
    if not isinstance(raw, list) or len(raw) > MAX_DESTINATIONS:
        raise ConfigError(i18n.t("srv.set.dest.max", max=MAX_DESTINATIONS))
    cur = {d["id"]: d for d in current}
    out: List[Dict[str, Any]] = []
    names: Set[str] = set()
    found: List[ConfigError] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConfigError(i18n.t("srv.set.dest.invalid"))
        ident, dtype = str(item.get("id") or ""), str(item.get("type") or "")
        if not RX_DEST_ID.fullmatch(ident) or dtype not in DEST_TYPES or \
                any(d["id"] == ident for d in out):
            raise ConfigError(i18n.t("srv.set.dest.invalid"))
        old = cur.get(ident)
        d = json.loads(json.dumps(old)) if old else \
            new_destination(dtype, ident)
        if d["type"] != dtype:
            d["lookup_failed"] = ""     # (the other service's)
        d["type"] = dtype
        name = tidy_name(item.get("name")) or \
            new_destination(dtype, ident)["name"]
        if not RX_DEST_NAME.fullmatch(name):
            found.append(_dest_error(d, i18n.t("srv.set.dest.name"), "name",
                                     named=False))
        elif any(same_name(name, x) for x in names):
            found.append(_dest_error(d, i18n.t(
                "srv.set.dest.name_twice", name=name), "name", named=False))
        names.add(name)
        d["name"] = name
        d["enabled"] = bool(item.get("enabled", True))
        for key in DEST_STRING_FIELDS:
            if key in item:
                d[key] = checks(item[key]) if key == \
                    "email_check_certificate" else \
                    tidy_field(dtype, key, item[key])
                if key in ("server", "gotify_server", "service_server") and \
                        addresses.has_login(d[key]):
                    # (never stored there: this file goes into backups)
                    found.append(_dest_error(
                        d, i18n.t("srv.set.dest.login"), key))
                # What the settings file can't hold: a line break would be
                # settings of its own there, a # after a space a comment
                # (the value cut off at it, its password then dropped)
                if RX_CONTROL.search(d[key]):
                    found.append(_dest_error(
                        d, i18n.t("srv.set.dest.unseen"), key))
                elif plain(d[key], key) != d[key]:
                    found.append(_dest_error(
                        d, i18n.t("srv.set.dest.hash"), key))
        d["email_check_certificate"] = checks_for(
            d["email_host"], d["email_check_certificate"])
        if "email_port" in item:
            try:
                d["email_port"] = int(item["email_port"])
            except (TypeError, ValueError, OverflowError):
                found.append(_dest_error(d, i18n.t("srv.set.dest.port_number"),
                                         "email_port"))
        # A reset: the stored token, password or webhook URL dropped (one
        # typed is kept)
        for key in item.get("forget") or []:
            if key in SECRET_FIELDS:
                d[key] = ""
        for key in SECRET_FIELDS:
            # (a space pasted with a token goes. A password is kept as it
            # was typed: only its own server knows whether it is part of it)
            typed = str(item.get(key) or "")
            if not typed.strip() or not is_password(
                    dtype, key, d.get("auth")):
                typed = tidy_field(dtype, key, typed)
            if key == "email_password" and d["email_host"].lower() == \
                    EMAIL_PRESETS["gmail"]["host"]:
                # (copied from Google's page, where the groups of an app
                # password have these between them)
                typed = typed.replace("\u00a0", " ")
            if typed and RX_CONTROL.search(typed):
                found.append(_dest_error(
                    d, i18n.t("srv.set.dest.unseen"), key))
            if typed:
                d[key] = typed
                if key == "secret":
                    d["secret_for"] = ""    # set once the service is known
                if key == "email_password":
                    d["email_password_for"] = ""
        if dtype in services.OPEN and not d["service_user"] and \
                old and old.get("service_user") and \
                not str(item.get("secret") or "").strip():
            # (its user name was emptied: a login no longer needed. The
            # page can't empty the password, which it isn't given. One
            # that never had its user name keeps waiting for it)
            d["secret"] = d["secret_for"] = ""
        if not any(e.dest == ident for e in found):
            try:
                out.append(_check_destination(d, old or d, s))
            except ConfigError as e:
                found.append(e)
    refuse(found)
    return out


# problem and problem_field: the first one; problems: every one of them
# ({"field", "message"}), for the page to outline them all
# ("part": only one of its recipients is wrong, the others get theirs;
# problem_part: nothing more than that is). own_system: the System
# notifications have recipients or a topic of their own for it
PROBLEM_KEYS = ("problem", "problem_field", "problem_missing", "problem_part",
                "own_system", "problems")


def _mark(d: Dict[str, Any], message: str, field: str,
          missing: bool = False, part: bool = False) -> None:
    """A destination's problem: kept, and not sent to until fixed.
    missing: only that this printer has no channel for it. What has one
    (the system notifications, with their own) still goes there. Those of
    its other fields stay in the list."""
    others = [p for p in d.get("problems") or [] if p["field"] != field]
    own = d.get("own_system")
    _unmark(d)
    if own:
        d["own_system"] = True
    d["problem"], d["problem_field"] = message, field
    d["problems"] = [dict({"field": field, "message": message},
                          **({"part": True} if part else {}))] + others
    if missing:
        d["problem_missing"] = True


def _also(d: Dict[str, Any], message: str, field: str,
          missing: bool = False, part: bool = False) -> None:
    """One more: behind the first, when the destination has one already."""
    if not d.get("problem"):
        _mark(d, message, field, missing, part)
    elif all(p["field"] != field for p in d["problems"]):
        d["problems"].append(dict({"field": field, "message": message},
                                  **({"part": True} if part else {})))


def _unmark(d: Dict[str, Any]) -> None:
    for key in PROBLEM_KEYS:
        d.pop(key, None)


def _stopped(s: Dict[str, Any], d: Dict[str, Any]) -> bool:
    """Whether a destination's problem keeps what these settings are for
    (a printer's notifications, or system_settings') from being sent."""
    if not d.get("problem"):
        return False
    system = bool(s.get("_system"))
    own = system and bool(d.get("own_system"))
    if d.get("problem_missing") and not own:
        # (without a channel nothing is sent anyway: push_configured)
        return False

    def stops(p: Dict[str, Any]) -> bool:
        if p.get("part"):
            return False
        if p["field"] == "system_channels":
            return system
        # (the system's own recipients or topic: a printer's don't matter)
        return not (own and p["field"] == CHANNEL_FIELD.get(d["type"]))
    return any(stops(p) for p in d.get("problems") or [
        {"field": d.get("problem_field")}])


def _mark_lookup(s: Dict[str, Any], d: Dict[str, Any]) -> None:
    """A destination whose Telegram chat or Discord user this printer
    doesn't have: marked, and looked up again before each notification
    (after a restart too: worked out from the settings, not kept)."""
    field = CHANNEL_FIELD.get(d["type"], "")
    if d["type"] not in LOOKED_UP or str(view(s, d).get(field) or ""):
        d["lookup_failed"] = ""
        return
    if not (s["enabled"] and d["enabled"] and d["secret"]) or (
            d.get("problem") and d["problem_field"] != "system_channels"):
        return
    if not d.get("lookup_failed"):
        if not dest_in_use(s, d["id"]):
            return
        d["lookup_failed"] = i18n.t(
            "srv.set.lookup.telegram_start" if d["type"] == "telegram"
            else "srv.set.lookup.discord_owner", i18n.ENGLISH)
    _mark(d, lookup_text(str(d["lookup_failed"])), field,
          missing=not d.get("problem"))


def mark_problems(s: Dict[str, Any], env: Optional[Env] = None
                  ) -> Dict[str, Any]:
    """The stored settings with each destination's problem marked (as a
    save would mark them): one with a problem isn't sent to."""
    try:
        got = validate({}, s, env)
    except ConfigError:
        # Another setting refused: each destination still checked on its
        # own (a broken one is never sent to because something else is
        # wrong too)
        got = {"destinations": []}
        for d in s.get("destinations") or []:
            try:
                got["destinations"].append(_check_destination(d, d, s))
            except (ConfigError, KeyError, TypeError, ValueError) as e:
                got["destinations"].append(dict(
                    id=d.get("id"), problem=str(e),
                    problem_field=getattr(e, "field", "") or "",
                    problems=[{"field": getattr(e, "field", "") or "",
                               "message": str(e)}]))
    marked = {d["id"]: d for d in got.get("destinations") or []}
    for d in s.get("destinations") or []:
        g = marked.get(d["id"]) or {}
        for key in PROBLEM_KEYS:
            if g.get(key):
                d[key] = g[key]
            else:
                d.pop(key, None)
        _mark_lookup(s, d)
    return s


def _dest_error(d: Dict[str, Any], message: str, field: str = "",
                named: bool = True) -> "ConfigError":
    """An error about one destination: its name first (named); the page
    opens its tab (dest)."""
    name = d.get("name") or i18n.t("srv.set.dest.unnamed")
    e = ConfigError(f"{name}: {message}"
                    if named else message, field)
    e.dest = d.get("id", "")
    return e


def address_without_login(address: str) -> str:
    """A server's address as typed, without a login typed into it
    (https://me:secret@host: the password would go to pushraker.conf and
    into backups). A password with / in it can't be told from the
    address's path: then nothing is kept (a server's address has no @
    of its own)."""
    out = re.sub(r"^(\s*[A-Za-z][A-Za-z0-9+.-]*://)[^/\s]*@", r"\1",
                 address)
    # Still an @: after a host[:port], it's in the path or the query (kept).
    # After anything else ("me:pa" of "me:pa/ss@host"), it ends a login
    # whose password holds a /
    m = re.match(r"\s*(?:[A-Za-z][A-Za-z0-9+.-]*://)?([^/\s]*)", out)
    host = m.group(1) if m else ""
    m = re.fullmatch(r"(\[[0-9A-Fa-f:.]+\]|[^:@\[\]]+)(:\d{1,5})?", host)
    # ...and "me:2024" of "me:2024/x@host" reads as host:port too: with a
    # port, only a name with a dot in it (or an IP in brackets) is taken
    # for a host. A login already taken off and another @ after it
    # ("me:p@ss/word@host"): what's left isn't the address. In doubt the
    # address is emptied (a dotless name with a port and an @ in its
    # path is); a login whose user name has a dot, with a password of
    # digits and a /, still reads as a host: accepted, it can't be told
    plain = m is not None and out == address and (
        not m.group(2) or "." in m.group(1) or m.group(1).startswith("["))
    return "" if "@" in out and not plain else out


def _check_destination(d: Dict[str, Any], prev: Dict[str, Any],
                       s: Dict[str, Any]) -> Dict[str, Any]:
    """One destination's settings checked, as they would be sent (on or
    off: an empty one that's off is fine). One that doesn't pass is kept
    as it is, with what is wrong with it (PROBLEM_KEYS): it isn't sent to
    until that's fixed (the page outlines every field). Control characters
    are refused."""
    d = json.loads(json.dumps(d))
    _unmark(d)
    prev = dict(prev)
    prev.pop("problem", None)
    field = CHANNEL_FIELD.get(d["type"])
    own = d.get(field) if field else None
    v = view(dict(s, enabled=True), d)
    # An empty channel is checked later (where a notification uses it)
    if field and not str(v.get(field) or "").strip():
        v[field] = {"topic": "unused-channel-check",
                    "email_to": "unused@example.com"}.get(field, "")
    kept = json.loads(json.dumps(d))
    found = _check_view(d, v, view(dict(s, enabled=True), prev))
    if found:
        d = kept
        # Kept as typed, but never a password in a field that isn't a
        # secret's (these go to pushraker.conf and into backups): a
        # login inside a server's address, a webhook's address pasted
        # into a field for a name
        for key in ("server", "gotify_server", "service_server"):
            if isinstance(d.get(key), str) and "@" in d[key]:
                d[key] = address_without_login(d[key])
        for key in ("discord_mention", "discord_user", "telegram_chat",
                    "username", "pushover_device", "service_user",
                    "service_mention"):
            if isinstance(d.get(key), str) and "/webhooks/" in d[key]:
                d[key] = ""
        # A token or password entered for another service or server is
        # dropped, as when it's off (never kept for a host it wasn't for)
        for key, scope in (("secret", "secret_for"),
                           ("email_password", "email_password_for")):
            if d.get(key) and not v.get(key):
                d[key], d[scope] = "", ""
        # One typed in this save: tied to the service and server it was
        # typed for, as on a save that passes (a later save that moves the
        # server must never send it there)
        # (no server typed yet: it is for the one that is still to be filled
        # in, and isn't asked for again then)
        scope = secret_scope(v)
        if d.get("secret") and not d.get("secret_for") and \
                not scope.endswith("|"):
            d["secret_for"] = secret_stamp(v)
        if d.get("email_password") and not d.get("email_password_for") and \
                v["email_host"]:
            d["email_password_for"] = email_scope(v)
        problems = problem_list(found)
        d["problem"] = problems[0]["message"]
        d["problem_field"] = problems[0]["field"]
        d["problems"] = problems
        if all(p.get("part") for p in problems):
            d["problem_part"] = True
    if field:
        # The printer's channel stays the printer's
        d[field] = own if own is not None else DEST_DEFAULTS[field]
    return d


def _check_view(d: Dict[str, Any], v: Dict[str, Any],
                cv: Dict[str, Any]) -> List[ConfigError]:
    """The checks for one destination (v: the settings as it sees them;
    cv: as it was saved): all that is wrong with it. Nothing: what was
    tidied goes back into d."""
    found: List[ConfigError] = []

    def bad(key: str, field: str) -> None:
        found.append(ConfigError(i18n.t(key), field))
    for key in DEST_STRING_FIELDS + SECRET_FIELDS:
        if RX_CONTROL.search(str(v[key])):
            # (typed by hand in the file: one typed on the page is refused
            # before it gets here)
            bad("srv.set.dest.unseen", key)
    if found:
        return found

    def server(field: str, text: str, port: str = "", path: bool = True
               ) -> None:
        """A server's address, checked and tidied."""
        good = addresses.server(v[field], path)
        if good:
            v[field] = good
        else:
            bad("srv.set.dest.login" if addresses.has_login(v[field]) else
                port if port and addresses.port_wrong(v[field]) else text,
                field)
    # The push secret is one field for every service (ntfy token or
    # password, Pushover app token, Telegram bot token, Discord token or
    # webhook). A stored one is only reused for the service, and for ntfy
    # and Gotify the host, it was entered for: never sent anywhere else.
    # (The port, scheme, path or auth mode can change.)
    if v["provider"] in services.TYPES and \
            v["provider"] not in services.SECRETS:
        # (Signal has none: one left from the type it was before)
        v["secret"] = ""
    scope = secret_scope(v)
    was = v.get("secret_for", "")
    # (dropped without a word where no login is asked for any more)
    needed = v["push_enabled"] and not (
        v["provider"] == "ntfy" and v["auth"] == "none"
        or v["provider"] in services.OPEN and not v["service_user"])
    if v["secret"] and in_the_clear(was, v):
        v["secret"] = was = ""
        if needed:
            bad("srv.set.dest.secret_clear", "secret")
    if was:
        was = stored_scope(was) or (
            secret_scope(cv) if cv.get("provider") == was
            else was)
    if v["secret"] and was not in ("", scope):
        v["secret"] = ""
        if needed:
            bad("srv.set.dest.secret_other", "secret")
    v["secret_for"] = secret_stamp(v) if v["secret"] else ""
    if v["auth"] not in AUTH_MODES:
        bad("srv.set.dest.auth", "auth")
    found += validate_email(v)
    if v["webhook_enabled"]:
        try:
            u = urlparse(v["webhook_url"])
            ok = bool(RX_WEBHOOK.fullmatch(v["webhook_url"])
                      and addresses.host(u.hostname)
                      and (u.port is None or 0 < u.port < 65536))
        except ValueError:
            ok = False
        if not ok:
            bad("srv.set.dest.webhook", "webhook_url")
    if not v["push_enabled"]:
        pass
    elif v["provider"] == "ntfy":
        if v["enabled"] or v["server"]:
            server("server", "srv.set.dest.ntfy_server",
                   "srv.set.dest.ntfy_port", path=False)
            if not RX_TOPIC.fullmatch(v["topic"]):
                bad("srv.set.dest.ntfy_topic", "topic")
            elif is_public(v["server"]) and len(v["topic"]) < 16:
                bad("srv.set.dest.ntfy_public", "topic")
        if v["auth"] == "token":
            if not RX_TOKEN.fullmatch(v["secret"]):
                bad("srv.set.dest.ntfy_token", "secret")
        elif v["auth"] == "basic":
            if not RX_USER.fullmatch(v["username"]):
                bad("srv.set.dest.ntfy_user", "username")
            if not v["secret"].strip():
                bad("srv.set.dest.ntfy_password", "secret")
        if not found and v["auth"] != "basic":
            v["username"] = ""
        if not found and v["auth"] == "none":
            v["secret"] = ""
    elif v["provider"] == "gotify":
        if v["enabled"] or v["gotify_server"]:
            server("gotify_server", "srv.set.dest.gotify_server",
                   "srv.set.dest.gotify_port")
            if "//[" in v["gotify_server"]:
                # (the versions up to 0.5.0b3 could send to another address
                # than an IPv6 one, and one of them can be put back)
                bad("srv.set.dest.gotify_server", "gotify_server")
        if v["enabled"] or v["secret"]:
            if not RX_GOTIFY_TOKEN.fullmatch(v["secret"]):
                bad("srv.set.dest.gotify_token", "secret")
    elif v["provider"] == "telegram":
        if v["enabled"] or v["secret"]:
            if not RX_TELEGRAM_TOKEN.fullmatch(v["secret"]):
                bad("srv.set.dest.telegram_token", "secret")
        if v["telegram_chat"] and \
                not RX_TELEGRAM_CHAT.fullmatch(v["telegram_chat"]):
            bad("srv.set.dest.telegram_chat", "telegram_chat")
    elif v["provider"] == "discord":
        if v["enabled"] or v["secret"]:
            if not RX_DISCORD_WEBHOOK.fullmatch(v["secret"]):
                bad("srv.set.dest.discord_webhook", "secret")
        if not RX_DISCORD_MENTION.fullmatch(v["discord_mention"]):
            bad("srv.set.dest.discord_mention", "discord_mention")
    elif v["provider"] == "discord_dm":
        if v["enabled"] or v["secret"]:
            if not RX_DISCORD_TOKEN.fullmatch(v["secret"]):
                bad("srv.set.dest.discord_token", "secret")
        if v["discord_user"] and not RX_DISCORD_ID.fullmatch(
                v["discord_user"]):
            bad("srv.set.dest.discord_user", "discord_user")
    elif v["provider"] in LABELLED_SERVICES:
        if v["enabled"] or v["secret"] or v["service_server"]:
            found += [ConfigError(*p)
                      for p in services.problems(v, addresses.server)]
    else:
        if v["enabled"] or v["pushover_user"]:
            if not RX_PUSHOVER_KEY.fullmatch(v["pushover_user"]):
                bad("srv.set.dest.pushover_user", "pushover_user")
            if not RX_PUSHOVER_KEY.fullmatch(v["secret"]):
                bad("srv.set.dest.pushover_token", "secret")
        if not RX_PUSHOVER_DEVICE.fullmatch(v["pushover_device"]):
            bad("srv.set.dest.pushover_device", "pushover_device")
    if not found:
        for key in DEST_FIELDS:
            d[key] = v[key]
    return found


LABELLED_SERVICES = services.TYPES


def clean_text(value: Any, cap: int) -> str:
    """A template as typed: line breaks and tabs kept, other control
    characters dropped, capped."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(c for c in text if c in "\n\t" or not RX_CONTROL.match(c))
    if len(text) > cap:
        raise ConfigError(i18n.t("srv.set.tpl.long", max=cap))
    return text.rstrip()


def template_default(key: str, language: Optional[str] = None
                     ) -> Dict[str, Any]:
    """A notification's default template, image and options, in
    Pushraker's language (or the one said)."""
    from . import defaults
    title, contents = defaults.default(key, language) or ("", "")
    return {"title": title, "contents": contents,
            "image": TEMPLATE[key][3], "camera": "", "remaining": True,
            "card": True, "topic": "", "limit": 0,
            "buttons": NOTE_BUTTONS_DEFAULT, "remind": 0,
            CONDITIONS: {}}


def clean_templates(tpls: Dict[str, Any],
                    strict: bool = False) -> Dict[str, Any]:
    """Each notification's edits, checked: what equals the default is
    dropped (it follows the default again). strict (saving from the
    page): a template Jinja can't read is refused, with where."""
    from . import engine
    out: Dict[str, Any] = {}
    for key, t in (tpls or {}).items():
        if key not in TEMPLATE or not isinstance(t, dict):
            continue
        if key in LOCKED_ROWS:
            t = {k: v for k, v in t.items() if k not in LOCKED_FIELDS}
        d = template_default(key)
        kept: Dict[str, Any] = {}
        for field in TEMPLATE_FIELDS:
            if field not in t:
                continue
            v = t[field]
            if field in ("title", "contents"):
                try:
                    v = clean_text(v, TITLE_MAX if field == "title"
                                   else CONTENTS_MAX)
                except ConfigError:
                    if strict:
                        raise
                    # Stored (edited by hand): this one follows the
                    # default; the rest of the settings still load
                    continue
            elif field == "image":
                v = str(v)
                if v not in TEMPLATE[key][4]:
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.no_image",
                                                 notification=row_label(key)))
                    continue
            elif field == "camera":
                v = str(v or "")
                if not RX_CAMERA.fullmatch(v):
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.camera"))
                    continue
            elif field == "topic":
                v = str(v or "").strip()
                if v and not RX_TOPIC.fullmatch(v):
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.topic",
                                                 notification=row_label(key)))
                    continue
            elif field == "limit":
                n = clean_limit(v)
                if n is None:
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.no_limit",
                                                 notification=row_label(key)))
                    continue
                v = n
            elif field == "remind":
                n = clean_remind(v) if key in REMIND_KEYS else 0
                if n is None:
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.no_remind",
                                                 notification=row_label(key)))
                    continue
                v = n
            elif field == "buttons":
                own = clean_note_buttons(v)
                if own is None:
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.no_button",
                                                 notification=row_label(key)))
                    continue
                v = own
            elif field == CONDITIONS:
                own = clean_conditions(v, [
                    kept.get("title", d["title"]),
                    kept.get("contents", d["contents"])] if strict else None)
                if own is None:
                    if strict:
                        raise ConfigError(i18n.t("srv.set.tpl.conditions",
                                                 notification=row_label(key)))
                    continue
                v = own
            else:
                v = bool(v)
            if field in ("title", "contents") and strict:
                left = engine.placeholders(v)
                if left:
                    raise ConfigError(i18n.t("srv.set.tpl.number",
                                             notification=row_label(key),
                                             value=left[0]))
                bad = engine.check(v)
                if bad:
                    raise ConfigError(i18n.t(
                        {"title": "srv.set.tpl.bad_title",
                         "contents": "srv.set.tpl.bad_contents"}[field],
                        notification=row_label(key), why=bad))
            if field in WORD_FIELDS:
                # (one written in place of another language's default)
                lang = str(t.get(WORD_LANGUAGE[field]) or "")
                if not i18n.RX_CODE.fullmatch(lang):
                    lang = i18n.ENGLISH
                if v != template_default(key, lang)[field]:
                    kept[field] = v
                    if lang != i18n.ENGLISH:
                        kept[WORD_LANGUAGE[field]] = lang
            elif v != d[field]:
                kept[field] = v
        if kept:
            out[key] = kept
    return out


def template(s: Dict[str, Any], key: str) -> Dict[str, Any]:
    """A notification's template as it stands: its edits over the
    default."""
    t = template_default(key)
    mine = (s.get("templates") or {}).get(key) or {}
    if key in LOCKED_ROWS:
        mine = {k: v for k, v in mine.items() if k not in LOCKED_FIELDS}
    t.update(mine)
    return t


def progress_values(s: Dict[str, Any]) -> Dict[int, int]:
    """Each mark slot (25, 50, 75) and its percentage."""
    try:
        vals = [int(v) for v in str(s.get("progress_values") or
                                    "25,50,75").split(",")]
        if len(vals) == 3 and all(1 <= v <= 99 for v in vals):
            return dict(zip(PROGRESS_MARKS, vals))
    except ValueError:
        pass
    return dict(zip(PROGRESS_MARKS, PROGRESS_MARKS))


# Progress as one message that updates itself (Discord, Telegram;
# progressmsg.py): taken out on 25 Dec, before it was ever released: an old
# message has scrolled away long before the print ends. The code is kept.
# False: not on the page, and a setting left from a build that had it does
# nothing
ONE_MESSAGE = False
# The destinations whose Progress can be one message that is updated
UPDATE_PROVIDERS = ("telegram", "discord", "discord_dm")
# ...and the component's row for it
PROGRESS_LIVE = "progress_live"


def progress_marks(s: Dict[str, Any]) -> List[int]:
    return [m for m in PROGRESS_MARKS if str(m) in s["progress_marks"].split(",")]


def recipients(s: Dict[str, Any]) -> List[str]:
    return [a for a in addresses.emails(s["email_to"]).split(", ") if a]


def validate_email(s: Dict[str, Any]) -> List[ConfigError]:
    """What is wrong with an email account's settings; tidied in place."""
    found: List[ConfigError] = []

    def bad(field: str, text: str) -> None:
        found.append(ConfigError(text, field))
    # Only when email is on: the form always sends its preset server, and
    # half-filled email settings must not block saving push settings.
    if not s["email_enabled"]:
        return found
    if s["email_security"] not in EMAIL_SECURITY:
        bad("email_security", i18n.t("srv.set.mail.security"))
    if not 1 <= s["email_port"] <= 65535:
        bad("email_port", i18n.t("srv.set.mail.port"))
    host = addresses.host(s["email_host"])
    if host and not re.search("[_:]", host):
        # (one with these isn't taken: the versions up to 0.5.0b3, and one
        # of them can be put back, log in at the server of the user name's
        # address then)
        s["email_host"] = host
    if not host or re.search("[_:]", host):
        bad("email_host", i18n.t("srv.set.mail.host"))
    if s["email_username"] and not RX_EMAIL_USER.fullmatch(
            s["email_username"]):
        bad("email_username", i18n.t("srv.set.mail.user"))
    elif not s["email_username"].isascii():
        # (nor a user name, as the password below)
        bad("email_username", i18n.t("srv.set.mail.user_letters"))
    if not s["email_username"] and s["email_host"].lower() in (
            p["host"] for p in EMAIL_PRESETS.values()):
        # (a server of one's own may do without; these don't)
        bad("email_username", i18n.t("srv.set.mail.user_missing"))
        if not s["email_password"]:
            bad("email_password", i18n.t("srv.set.mail.password"))
    # (whose password it is, only once those are right: a mistyped server
    # doesn't cost the stored one)
    if not found:
        scope = email_scope(s)
        if s["email_password"] and s.get("email_password_for", "") \
                not in ("", scope):
            s["email_password"] = ""
            if s["email_username"]:
                bad("email_password",
                    i18n.t("srv.set.mail.password_other"))
        s["email_password_for"] = scope if s["email_password"] else ""
    if s["email_username"] and not s["email_password"]:
        bad("email_password", i18n.t("srv.set.mail.password"))
    if s["email_username"] and not s["email_password"].isascii():
        # (Python's smtplib can't send one)
        bad("email_password", i18n.t(
            "srv.set.dest.unseen" if RX_ODD_SPACE.sub(
                "", s["email_password"]).isascii()
            else "srv.set.mail.password_letters"))
    sender = addresses.email(s["email_from"])
    if sender:
        s["email_from"] = sender
    else:
        bad("email_from", i18n.t(
            "srv.set.mail.from_letters" if addresses.email_unsendable(
                s["email_from"]) else "srv.set.mail.from"))
    to = recipients(s)
    odd = [a for a in to if not addresses.email(a)]
    if not to or len(to) > MAX_RECIPIENTS:
        bad("email_to", i18n.t("srv.set.mail.to", max=MAX_RECIPIENTS))
    elif odd:
        bad("email_to", i18n.t(
            "srv.set.mail.to_letters" if addresses.email_unsendable(odd[0])
            else "srv.set.mail.to_odd", address=odd[0]))
        # (the others go on: an update never stops their emails)
        found[-1].part = len(odd) < len(to)
    if found:
        return found
    s["email_to"] = ", ".join(to)
    if not s["email_username"]:
        s["email_password"] = ""
        s["email_password_for"] = ""
    return found


def is_public(server: str) -> bool:
    return urlparse(server).hostname in ("ntfy.sh", "www.ntfy.sh")


def email_scope(s: Dict[str, Any]) -> str:
    """What a stored email password is bound to: the server and account it
    was entered for, so it is never sent to another host (or in the clear
    to the same one)."""
    return (f"{s['email_host'].lower()}|{s['email_port']}|"
            f"{s['email_security']}|{s['email_username']}")


def secret_scope(s: Dict[str, Any]) -> str:
    """What a stored push secret is bound to: the service it was entered
    for and, where the user picks the server, its host. Fixing the port,
    scheme or path keeps it; another host doesn't."""
    if s["provider"] == "ntfy":
        return f"ntfy|{_hostname(s.get('server'))}"
    if s["provider"] == "gotify":
        return f"gotify|{_hostname(s.get('gotify_server'))}"
    if s["provider"] in services.SERVERS:
        host = _hostname(services.server_of(s))
        # (SMS: the balance is asked for with the key, too)
        left = _hostname(s.get("service_balance")) \
            if s["provider"] == "sms" else ""
        return f"{s['provider']}|{host}" + (
            f"|{left}" if left and left != host else "")
    return s["provider"]


# At the end of a stored MQTT password's secret_for: it was entered for an
# encrypted connection (mqtts://)
ENCRYPTED = "|encrypted"


def secret_stamp(s: Dict[str, Any]) -> str:
    """secret_scope as it is stored with the secret."""
    return secret_scope(s) + (ENCRYPTED if _encrypted(s) else "")


def entered_encrypted(stored: str) -> bool:
    return str(stored or "").endswith(ENCRYPTED)


def _encrypted(s: Dict[str, Any]) -> bool:
    return s["provider"] == "mqtt" and \
        services.server_of(s).startswith("mqtts:")


def in_the_clear(stored: str, s: Dict[str, Any]) -> bool:
    """A password entered for an encrypted connection would now be sent
    unencrypted: it is asked for again (as an email account's is)."""
    return entered_encrypted(stored) and s["provider"] == "mqtt" and \
        not _encrypted(s)


def _hostname(url: Any) -> str:
    try:
        return _stored_host(urlparse(str(url or "")).hostname or "")
    except ValueError:
        return ""


def _stored_host(name: str) -> str:
    """As it is stored (addresses.host), to compare it by."""
    return (addresses.host(name) or name).lower()


def stored_scope(stored: str) -> str:
    """A saved secret_for as secret_scope writes it. Older ones: "ntfy|
    token|https://host|" has its host; "ntfy" alone has none: "" (it
    belongs to the server saved with it)."""
    stored = str(stored or "")
    if entered_encrypted(stored):
        stored = stored[:-len(ENCRYPTED)]
    parts = stored.split("|")
    if parts[0] not in ("ntfy", "gotify", *services.SERVERS):
        return parts[0]
    if len(parts) == 1:
        return ""
    if len(parts) == 2:
        return f"{parts[0]}|{_stored_host(parts[1])}"
    return f"{parts[0]}|{_hostname(parts[2])}"


# ---- destinations ------------------------------------------------------

def dest_kind(dtype: str) -> str:
    """push, email or webhook."""
    return dtype if dtype in ("email", "webhook") else "push"


def dest_group(dtype: str) -> str:
    """Which default a destination goes by (decided 26 Dec): "push", what
    shows on a phone (Home Assistant's app too); "email", for what matters
    hours later, and SMS, where each one costs money; "webhook", every notification: the program that gets it
    decides what to do with it (a webhook, MQTT)."""
    return {"mqtt": "webhook", "sms": "email"}.get(dtype) or dest_kind(dtype)


def dest_label(dtype: str) -> str:
    """A destination type's name in the page's list of them."""
    keys = {"email": "srv.set.type.email", "webhook": "srv.set.type.webhook",
            "discord": "srv.set.type.discord",
            "discord_dm": "srv.set.type.discord_dm"}
    return i18n.t(keys[dtype]) if dtype in keys else type_name(dtype)


def dest_types() -> List[Dict[str, Any]]:
    """The types as the page lists them: the popular ones, then the rest,
    each group by name."""
    return sorted(
        ({"type": t, "label": dest_label(t), "kind": dest_kind(t),
          "group": dest_group(t),
          "popular": t in DEST_POPULAR} for t in DEST_TYPES),
        key=lambda d: (not d["popular"], str(d["label"]).casefold()))


def type_name(dtype: str) -> str:
    """A destination type's name in English: a new destination's, which
    is stored."""
    return {"email": "Email", "webhook": "Webhook",
            "discord": "Discord (server channel)",
            "discord_dm": "Discord (direct message)"}.get(
        dtype, PROVIDER_LABELS.get(dtype, dtype))


def new_destination(dtype: str, ident: str, name: str = "") -> Dict[str, Any]:
    d: Dict[str, Any] = {"id": ident, "type": dtype,
                         "name": name or PROVIDER_LABELS.get(
                             dtype, type_name(dtype)),
                         "enabled": True}
    d.update(json.loads(json.dumps(DEST_DEFAULTS)))
    return d


# Spaces that look like the usual one, and what can't be seen at all
RX_ODD_SPACE = re.compile("[\u00a0\u00ad\u2000-\u200f\u202a-\u202f\u205f-\u2069"
                          "\u3000\ufeff]")
RX_MINUS = re.compile("^[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]")


def _ascii_digits(text: str) -> str:
    """Digits of any script as 0 to 9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit()
                   and not c.isascii() else c for c in text)


def tidy_field(dtype: str, field: str, value: Any) -> str:
    """A destination's setting as it is stored, of what was typed or pasted:
    the same thing in the form the service wants, where that can't be
    mistaken (a link in place of the ID in it, say). What isn't known stays
    as it was typed, and the checks say what is wrong with it."""
    if field == "service_channel" and dtype in ("mqtt", "matrix"):
        # (what can't be seen may belong to it: Persian is written with it)
        text = str(value or "").strip()
    else:
        text = addresses.seen(value)
    if field in ("telegram_chat", "discord_user", "discord_mention"):
        text = _ascii_digits(text)
    if field == "telegram_chat":
        text = RX_MINUS.sub("-", text)
        m = re.fullmatch(r"(?i)(?:https?://)?(?:www\.)?t(?:elegram)?\.me/"
                         r"(?:c/([0-9]+)|([a-z][a-z0-9_]{3,31}))"
                         r"(?:/[0-9]+)*/?(?:\?\S*)?", text)
        if m and m.group(1):
            return f"-100{m.group(1)}"
        if m and m.group(2).lower() not in ("joinchat", "addstickers",
                                            "share", "proxy", "socks"):
            return f"@{m.group(2)}"
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", text):
            return f"@{text}"
    elif field == "discord_user":
        m = re.fullmatch(r"<@!?([0-9]+)>", text)
        return m.group(1) if m else text
    elif field == "discord_mention":
        m = re.fullmatch(r"<@([!&]?)([0-9]+)>", text)
        if m:
            return ("role:" if m.group(1) == "&" else "") + m.group(2)
        if text.lower().lstrip("@") in ("everyone", "here"):
            return text.lower().lstrip("@")
    elif field == "pushover_device":
        return re.sub(r"\s*,\s*", ",", text)
    elif field == "email_to":
        return addresses.emails(text)
    elif field == "email_from":
        return addresses.email(text) or text
    elif field == "secret" and dtype == "discord":
        # (only the thread is kept of what comes after it: ?wait=true)
        base, _, q = text.partition("?")
        m = re.search(r"(?:^|&)thread_id=([0-9]+)", q)
        return base + (f"?thread_id={m.group(1)}" if m else "")
    elif field == "secret" and dtype in (
            "discord_dm", "homeassistant", "matrix", "gotify", "ntfy",
            "slack"):
        return re.sub(r"(?i)^(?:bot|bearer)\s+", "", text)
    elif field in ("service_channel", "service_mention", "secret",
                   "service_server"):
        return services.tidy(dtype, field, text)
    return text


def clean_channels(raw: Any, types: Optional[Dict[str, str]] = None
                   ) -> Dict[str, str]:
    """Each destination's channel for this printer, checked lightly (the
    destination's checks say what's wrong with one). types: each one's type,
    for what was typed on the page (tidy_field)."""
    if not isinstance(raw, dict):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out: Dict[str, str] = {}
    for k, v in raw.items():
        k, v = str(k), str(v if v is not None else "").strip()
        if not RX_DEST_ID.fullmatch(k):
            continue
        dtype = (types or {}).get(k, "")
        if v and dtype in CHANNEL_FIELD:
            v = tidy_field(dtype, CHANNEL_FIELD[dtype], v)
        if RX_CONTROL.search(v) or len(v) > CHANNEL_MAX:
            raise ConfigError(i18n.t("srv.set.channel"), "destinations")
        out[k] = v
    return out


def _clean_button(raw: Any) -> Dict[str, str]:
    if not isinstance(raw, dict):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    kind = str(raw.get("kind") or "none")
    if kind not in BUTTON_KINDS:
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out = {"kind": kind}
    # (Automatic keeps one too: the first two stand for these)
    if kind in ("ui", "camera", "auto"):
        path = str(raw.get("path") or "").strip()
        if path:
            m = re.match(r":(\d+)", path)
            if not RX_LINK_PATH.fullmatch(path) or (
                    m and not 1 <= int(m.group(1)) <= 65535):
                raise ConfigError(i18n.t("srv.set.button.path"),
                                  "buttons")
            out["path"] = path
    if kind == "custom" and raw.get("id") is not None:
        # One of the user's own buttons (Button/link URLs), by its id
        cid = str(raw.get("id"))
        if not RX_CUSTOM_ID.fullmatch(cid):
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        return {"kind": "custom", "id": cid}
    if kind == "custom":
        name = str(raw.get("name") or "").strip()
        url = str(raw.get("url") or "").strip()
        if not name and not url:
            # A Custom URL left empty: no button
            return {"kind": "none"}
        if not RX_BUTTON_NAME.fullmatch(name):
            raise ConfigError(i18n.t("srv.set.button.name"),
                              "buttons")
        if not is_app_url(url):
            url = addresses.link(url)
        if not url:
            raise ConfigError(i18n.t("srv.set.button.address"),
                              "buttons")
        out.update(name=name, url=url)
    return out


RX_PLUGIN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


def clean_plugin_links(raw: Any) -> Dict[str, str]:
    """{plugin id: an http(s) address} typed in plugins' Settings."""
    if not isinstance(raw, dict):
        raise ConfigError(i18n.t("srv.set.plugin.links"))
    out: Dict[str, str] = {}
    for k, v in raw.items():
        k, v = str(k), str(v or "").strip()
        if not v:
            continue
        if not RX_PLUGIN_ID.fullmatch(k):
            raise ConfigError(i18n.t("srv.set.plugin.unknown", plugin=k[:64]))
        v = addresses.link(v)
        if not v or len(v) > 500:
            raise ConfigError(i18n.t("srv.set.plugin.address", plugin=k))
        out[k] = v
    return out


def clean_reminders(raw: Any, strict: bool = False
                    ) -> List[Dict[str, Any]]:
    """The maintenance reminders, checked. strict (saving): one that isn't
    right is refused; else (the file, edited by hand) it is left out."""
    if not isinstance(raw, list):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out: List[Dict[str, Any]] = []
    ids: Set[str] = set()
    for x in raw:
        try:
            if not isinstance(x, dict):
                raise ConfigError(i18n.t("srv.set.invalid_request"))
            name = " ".join(str(x.get("name") or "").split())
            if not name or len(name) > maintenance.NAME_MAX or \
                    RX_CONTROL.search(name):
                raise ConfigError(i18n.t("srv.set.reminder.name",
                                         most=maintenance.NAME_MAX),
                                  "reminders")
            most = maintenance.EVERY_MAX
            try:
                every, used = int(x.get("every") or 0), int(
                    x.get("used") or 0)
            except (TypeError, ValueError, OverflowError):
                every = used = -1
            if not 1 <= every <= most or not 0 <= used <= most:
                raise ConfigError(i18n.t("srv.set.reminder.number",
                                         name=name, most=most), "reminders")
        except ConfigError:
            if strict:
                raise
            continue
        ident = str(x.get("id") or "")
        if not maintenance.RX_ID.fullmatch(ident) or ident in ids:
            # (none, typed into the file by hand: one that stays the same
            # each time it is read)
            n = 0
            while True:
                ident = hashlib.sha256(
                    f"{name}/{n}".encode()).hexdigest()[:8]
                if ident not in ids:
                    break
                n += 1
        ids.add(ident)
        out.append({"id": ident, "name": name, "every": every,
                    "used": used})
    if len(out) > maintenance.MAX:
        if strict:
            raise ConfigError(i18n.t("srv.set.reminder.many",
                                     most=maintenance.MAX), "reminders")
        out = out[:maintenance.MAX]
    return out


def _clean_custom(raw: Any) -> List[Dict[str, str]]:
    """The user's own buttons: [{"id", "name", "url"}], up to
    CUSTOM_BUTTONS. One left empty is dropped."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out: List[Dict[str, str]] = []
    for c in raw:
        if not isinstance(c, dict):
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        cid = str(c.get("id") or "")
        if not RX_CUSTOM_ID.fullmatch(cid) or any(
                x["id"] == cid for x in out):
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        b = _clean_button({"kind": "custom", "name": c.get("name"),
                           "url": c.get("url")})
        if b["kind"] == "custom":
            out.append({"id": cid, "name": b["name"], "url": b["url"]})
    if len(out) > CUSTOM_BUTTONS:
        raise ConfigError(i18n.t("srv.set.button.max", max=CUSTOM_BUTTONS),
                          "buttons")
    return out


def _clean_urls(raw: Any) -> Dict[str, str]:
    """Button/link URLs' own addresses (BUTTON_URL_KINDS)."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    out: Dict[str, str] = {}
    for kind in BUTTON_URL_KINDS:
        v = str(raw.get(kind) or "").strip()
        if not v:
            continue
        whole = "://" in v
        if kind == "ui" and whole:
            raise ConfigError(i18n.t("srv.set.invalid_request"))
        if whole:
            # (Spoolman's, or the Live Camera's in place of the bridge)
            v = addresses.link(v)
            if not v or len(v) > 500:
                raise ConfigError(i18n.t(
                    "srv.set.button.spoolman_url" if kind == "spoolman"
                    else "srv.set.button.camera_url"), "buttons")
        elif kind == "spoolman":
            raise ConfigError(i18n.t("srv.set.button.spoolman"), "buttons")
        else:
            m = re.match(r":(\d+)", v)
            if not RX_LINK_PATH.fullmatch(v) or (
                    m and not 1 <= int(m.group(1)) <= 65535):
                raise ConfigError(i18n.t("srv.set.button.url_path"),
                                  "buttons")
        out[kind] = v
    return out


def normal_buttons(bt: Dict[str, Any]) -> Dict[str, Any]:
    """Buttons from before Button/link URLs, as they are kept now: a Web
    UI or Live Camera button's own port and path is that kind's (the
    first found); a Custom URL button's name and address is one of the
    user's own buttons, the button its id. Nothing a notification shows
    changes."""
    urls = dict(bt.get("urls") or {})
    custom = [dict(c) for c in bt.get("custom") or []]
    for slot, b in _slots(bt):
        if not isinstance(b, dict):
            continue
        path = b.pop("path", "")
        kind = button_kind(b, slot)
        if b.get("kind") == "auto" and kind != "auto":
            # Automatic where it only ever meant one thing (the first:
            # the Web UI; the second: the Live Camera; the fault button:
            # the error page): that thing by name
            b["kind"] = kind
        if path and kind in ("ui", "camera") and not urls.get(kind):
            urls[kind] = path
        if b.get("kind") != "custom" or b.get("id") or not b.get("url"):
            continue
        same = next((c for c in custom if c.get("name") == b.get("name")
                     and c.get("url") == b.get("url")), None)
        if same is None and len(custom) < CUSTOM_BUTTONS:
            n = 1
            while any(c.get("id") == f"c{n}" for c in custom):
                n += 1
            same = {"id": f"c{n}", "name": b.get("name") or "",
                    "url": b.get("url") or ""}
            custom.append(same)
        if same is not None:
            # (no room left: it stays as it was, and still works)
            b.pop("name", None)
            b.pop("url", None)
            b["id"] = same["id"]
    ids = {c.get("id") for c in custom}
    for slot, b in _slots(bt):
        if isinstance(b, dict) and b.get("kind") == "custom" \
                and b.get("id") and b["id"] not in ids:
            # Its button was deleted: nothing in its place
            b.clear()
            b["kind"] = "none"
    out = {"slots": list(bt.get("slots") or []),
           "fault": bt.get("fault") or {"kind": "none"}}
    if urls:
        out["urls"] = urls
    if custom:
        out["custom"] = custom
    return out


def clean_buttons(raw: Any) -> Dict[str, Any]:
    """The Buttons/links tab's settings: three slots and the fault
    button, Button/link URLs' addresses, the user's own buttons."""
    if not isinstance(raw, dict) or not isinstance(raw.get("slots"), list) \
            or len(raw["slots"]) != BUTTON_SLOTS:
        raise ConfigError(i18n.t("srv.set.invalid_request"))
    return normal_buttons({
        "slots": [_clean_button(b) for b in raw["slots"]],
        "fault": _clean_button(raw.get("fault") or {"kind": "none"}),
        "urls": _clean_urls(raw.get("urls")),
        "custom": _clean_custom(raw.get("custom"))})


def channel(s: Dict[str, Any], d: Dict[str, Any]) -> Optional[str]:
    """A destination's channel for this printer (None: it has none, or
    the printer's settings predate channels: its own is used)."""
    field = CHANNEL_FIELD.get(d["type"])
    if not field:
        return None
    ch = s.get("dest_channels") or {}
    if d["id"] not in ch or (not ch[d["id"]]
                             and d["type"] not in CHANNEL_REQUIRED):
        return None
    return ch[d["id"]]


def view(s: Dict[str, Any], d: Dict[str, Any]) -> Dict[str, Any]:
    """The settings as one destination sees them: the printer's, with that
    destination's in the names the single push service, email account and
    webhook had (what row_url, email_url, push_configured... read), and
    the printer's own channel for it (topic, recipients...)."""
    v = dict(s)
    for key in DEST_FIELDS:
        v[key] = d.get(key, DEST_DEFAULTS[key])
    ch = channel(s, d)
    if ch is not None:
        v[CHANNEL_FIELD[d["type"]]] = ch
    kind = dest_kind(d["type"])
    v["provider"] = d["type"] if kind == "push" else "ntfy"
    # (one with a problem isn't sent to until it's fixed)
    on = bool(d["enabled"]) and not _stopped(s, d)
    v["push_enabled"] = kind == "push" and on
    v["email_enabled"] = kind == "email" and on
    v["webhook_enabled"] = kind == "webhook" and on
    v["dest_id"], v["dest_name"] = d["id"], d["name"]
    return v


def dest_views(s: Dict[str, Any], kind: str = "") -> List[Dict[str, Any]]:
    return [view(s, d) for d in s.get("destinations") or []
            if not kind or dest_kind(d["type"]) == kind]


def push_views(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The push destinations notifications go to (set up and on)."""
    return [v for v in dest_views(s, "push") if push_configured(v)]


def email_views(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [v for v in dest_views(s, "email") if email_configured(v)]


def mail_untrusted(s: Dict[str, Any], shown: List[Dict[str, Any]],
                   bad: Callable[[str], bool]) -> None:
    """For the page: each email destination whose server's certificate
    wasn't trusted at the last email (bad) says so at its checkbox. It is
    sent to all the same: the certificate can be put right on the server."""
    stored = {d.get("id"): d for d in s.get("destinations") or []
              if d.get("type") == "email" and d.get("enabled")
              and d.get("email_host")}
    for i, d in enumerate(shown):
        own = stored.get(d.get("id"))
        if own and bad(email_url(view(dict(s, enabled=True), own))):
            # (not in what is stored)
            d = shown[i] = dict(d, problems=list(d.get("problems") or []))
            only = not d.get("problem") or bool(d.get("problem_part"))
            _also(d, i18n.t("srv.set.mail_untrusted"),
                  "email_check_certificate", part=True)
            if only:
                d["problem_part"] = True


def webhook_views(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [v for v in dest_views(s, "webhook") if webhook_configured(v)]


def dest_ready(s: Dict[str, Any], d: Dict[str, Any]) -> bool:
    """Set up and on (the tab list's dot), with notifications on or off."""
    if d.get("problem") and d.get("problem_field") != "system_channels" and \
            not d.get("problem_part"):
        return False
    v = view(dict(s, enabled=True), d)
    field = CHANNEL_FIELD.get(d["type"])
    if field and not str(v.get(field) or "").strip():
        # Its channel is each printer's: not what "set up" means
        v[field] = {"topic": "unused-channel-check",
                    "email_to": "unused@example.com"}.get(field, "0")
    kind = dest_kind(d["type"])
    return push_configured(v) if kind == "push" else \
        email_configured(v) if kind == "email" else webhook_configured(v)


def before_destinations(settings_path: str, secrets_path: str) -> bool:
    """The settings are those of 0.4 or earlier (one push service, email
    account and webhook), with somewhere to send to, and not saved by a
    later version yet. False when the file can't be read."""
    try:
        cfg = read_ini(settings_path)
        if not cfg.has_section(SECTION) or _dest_sections(cfg):
            return False
        legacy = parse_legacy(cfg[SECTION])
        secrets = read_ini(secrets_path)
        if secrets.has_section(SECRETS_SECTION):
            legacy.update(legacy_secrets(dict(secrets[SECRETS_SECTION])))
        return any(d.get("enabled") for d in migrate_destinations(legacy))
    except Exception:
        return False


def migrate_destinations(legacy: Dict[str, Any], backup: bool = False
                         ) -> List[Dict[str, Any]]:
    """The settings from before destinations (one push service, one email
    account, one webhook, in [pushraker] and pushraker.secrets) as
    destinations: those that were filled in, on or off as they were.
    backup: from a backup, which leaves the secrets out. One that is
    nothing but its secret is known by being chosen, and one that only
    lacks its secret stays on (marked on the page, as any restored one)."""
    out: List[Dict[str, Any]] = []
    provider = str(legacy.get("provider") or "ntfy")
    if provider == "none":
        provider, legacy["push_enabled"] = "ntfy", False
    if provider not in PROVIDERS:
        provider = "ntfy"
    push = any(legacy.get(k) for k in (
        "server", "pushover_user", "gotify_server", "telegram_chat",
        "discord_user", "secret"))
    if push or (backup and provider in ("telegram", "discord",
                                        "discord_dm")):
        d = new_destination(provider, "push")
        d["topic"] = OLD_TOPIC
        for key in DEST_PUSH_FIELDS + ("secret", "secret_for"):
            if key in legacy:
                d[key] = legacy[key]
        d["enabled"] = bool(legacy.get("push_enabled", True))
        out.append(d)
    if legacy.get("email_host"):
        d = new_destination("email", "email")
        for key in DEST_EMAIL_FIELDS + ("email_port", "email_password",
                                        "email_password_for"):
            if key in legacy:
                d[key] = legacy[key]
        d["enabled"] = bool(legacy.get("email_enabled", False))
        out.append(d)
    if legacy.get("webhook_url") or (backup
                                     and legacy.get("webhook_enabled")):
        d = new_destination("webhook", "webhook")
        d["webhook_url"] = legacy.get("webhook_url") or ""
        d["enabled"] = bool(legacy.get("webhook_enabled", False))
        out.append(d)
    # One left half filled in (notifications were off, so it was never
    # checked) starts off, not as a problem to fix
    left_out = {k: "x" for k in SECRET_FIELDS} if backup else {}
    for d in out:
        if d["enabled"] and not dest_ready({}, dict(d, **left_out)):
            d["enabled"] = False
    return out


def push_configured(s: Dict[str, Any]) -> bool:
    if not s["enabled"] or not s["push_enabled"]:
        return False
    if s["provider"] == "ntfy":
        return bool(s["server"] and s["topic"])
    if s["provider"] == "pushover":
        return bool(s["pushover_user"] and s["secret"])
    if s["provider"] == "gotify":
        return bool(s["gotify_server"] and s["secret"])
    if s["provider"] == "telegram":
        return bool(s["secret"] and s["telegram_chat"])
    if s["provider"] == "discord":
        return bool(s["secret"])
    if s["provider"] == "discord_dm":
        return bool(s["secret"] and s["discord_user"])
    if s["provider"] in LABELLED_SERVICES:
        return services.ready(s)
    return False


def email_configured(s: Dict[str, Any]) -> bool:
    return bool(s["enabled"] and s["email_enabled"] and s["email_host"]
                and s["email_from"] and addresses.sendable(s["email_to"]))


def webhook_configured(s: Dict[str, Any]) -> bool:
    return bool(s["enabled"] and s["webhook_enabled"] and s["webhook_url"])


def configured(s: Dict[str, Any]) -> bool:
    """Some destination to send to."""
    return bool(push_views(s) or email_views(s) or webhook_views(s))


def stored_error(s: Dict[str, Any], env: Optional[Env] = None) -> str:
    """Why the stored settings no longer pass validation (e.g. after an
    update or an edit by hand), or ""."""
    return stored_problem(s, env)["message"]


def stored_problem(s: Dict[str, Any], env: Optional[Env] = None
                   ) -> Dict[str, Any]:
    """stored_error, with the setting it's about and its value in
    pushraker.conf (for the page to point at)."""
    try:
        validate({}, s, env)
    except ConfigError as e:
        field = getattr(e, "field", "")
        dest = getattr(e, "dest", "")
        where = next((d for d in s.get("destinations") or []
                      if d["id"] == dest), s) if dest else s
        # Never a token or password: the page shows the value
        value = where.get(field) if field and field in where \
            and field not in SECRET_FIELDS else None
        return {"message": str(e), "field": field, "dest": dest,
                "value": "" if value is None else str(value)}
    return {"message": "", "field": "", "dest": "", "value": ""}


def usable(s: Dict[str, Any], env: Optional[Env] = None
           ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], str]:
    """The stored settings made usable when validation refuses them (an
    edit by hand, a rule a newer release tightened): a refused number
    becomes the nearest one allowed, anything else refused its default.
    Returns the settings to apply, what was replaced ([{field, was, now,
    why}]), and the message of a problem that isn't one setting's (a
    destination's, a notification's): that one is left as it is."""
    out = json.loads(json.dumps(s))
    follow_ui(out, env)
    fixes: List[Dict[str, Any]] = []
    # (a name that can't be used: as much of it as can)
    base = _defaults(clean_name(out.get("name")) or "Printer")
    for _ in range(40):
        pb = stored_problem(out, env)
        if not pb["message"]:
            return mark_problems(out, env), fixes, ""
        field = pb["field"]
        # Only a plain setting (a number, yes/no, text): a list or a
        # section is never replaced, so a save can't wipe it
        if not field or pb["dest"] or field not in base \
                or not isinstance(base[field], (int, float, str, bool)) \
                or any(f["field"] == field for f in fixes):
            return mark_problems(out, env), fixes, pb["message"]
        was = out.get(field)

        def passes(value: Any) -> bool:
            return stored_problem(dict(out, **{field: value}),
                                  env)["field"] != field
        now = base[field]
        if not passes(now):
            return mark_problems(out, env), fixes, pb["message"]
        if _plain_number(was) and _plain_number(now):
            now = _nearest(now, was, passes)
        out[field] = now
        fixes.append({"field": field, "was": was, "now": now,
                      "why": pb["message"]})
    return mark_problems(out, env), fixes, stored_problem(out, env)["message"]


def _plain_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _nearest(good: Any, bad: Any, passes: Any) -> Any:
    """The value nearest `bad` that passes, looking between it and
    `good` (which does)."""
    if isinstance(good, int) and isinstance(bad, int):
        while abs(bad - good) > 1:
            mid = (good + bad) // 2
            good, bad = (mid, bad) if passes(mid) else (good, mid)
        return good
    lo, hi = float(good), float(bad)
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if passes(mid) else (lo, mid)
    tidy = round(lo, 2)
    tidy = tidy if passes(tidy) else lo
    return int(tidy) if isinstance(good, int) and tidy == int(tidy) else tidy


# ---- the printer's address and cameras --------------------------------

def camera(s: Dict[str, Any], env: Env) -> Optional[Dict[str, str]]:
    """The chosen webcam's URLs, or None when it isn't one Moonraker has."""
    return env.cameras.get(s["camera"]) if s["camera"] else None


def camera_live_url(s: Dict[str, Any], env: Env) -> str:
    """The live view for the notification's link: the webcam's stream URL,
    under the printer URL when it is a path."""
    cam = camera(s, env)
    if not cam or not s["printer_url"] or is_app_url(s["printer_url"]):
        return ""
    stream = cam.get("stream") or ""
    if not stream:
        return ""
    if "://" in stream:
        return stream
    if stream.startswith(":"):
        # A camera server on its own port (pushraker.discover): that port
        # on the UI link's host
        port, _, path = stream[1:].partition("/")
        u = urlparse(printer_root(s, env))
        if not u.hostname or not port.isdigit():
            return ""
        host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
        return f"{u.scheme or 'http'}://{host}:{port}/{path}"
    return printer_root(s, env) + "/" + stream.lstrip("/")


def _is_rtsp(url: Any) -> bool:
    return str(url or "").lower().startswith(("rtsp://", "rtsps://"))


def camera_rtsp(s: Dict[str, Any], env: Env) -> str:
    """The chosen camera's RTSP address when it has no live view a browser
    can open: its stream is RTSP, or it has no stream and its picture is
    ("" for any other camera). One rule for the Live Camera link, the
    camera bridge and the page."""
    try:
        cam = camera(s, env) or {}
    except Exception:
        return ""
    stream, snap = cam.get("stream") or "", cam.get("snapshot") or ""
    if _is_rtsp(stream):
        return str(stream)
    return str(snap) if not stream and _is_rtsp(snap) else ""


def wants_rtsp(s: Dict[str, Any], env: Optional[Env]) -> bool:
    """Whether this printer needs the FFmpeg plugin: a camera with no
    other way to a picture than RTSP, or one that is used (the printer's
    camera, or a notification's own) and is read or shown live by RTSP.
    A camera's RTSP stream that is only on offer ("also") doesn't count."""
    cams = getattr(env, "cameras", None) or {}
    if env is None or not cams:
        return False
    if any(_is_rtsp((c or {}).get("snapshot")) and not (c or {}).get("also")
           for c in cams.values()):
        return True
    if s.get("camera") and camera_rtsp(s, env):
        return True
    own = [t.get("camera") for t in (s.get("templates") or {}).values()
           if isinstance(t, dict)] \
        + [c.get("camera") for c in s.get("custom") or []]
    return any(_is_rtsp((cams.get(n) or {}).get("snapshot"))
               for n in own if n)


def app_button(s: Dict[str, Any], env: Optional[Env]) -> str:
    """The button for an app link as the UI link: the printer's name
    for it ("Handy app"), else "App"."""
    for app in getattr(env, "app_urls", None) or []:
        if app.get("url") == s["printer_url"]:
            return str(app.get("button") or i18n.t("srv.set.title.app"))
    return i18n.t("srv.set.title.app")


def printer_root(s: Dict[str, Any], env: Optional[Env]) -> str:
    """The UI link without a trailing slash, as sent."""
    return s["printer_url"].rstrip("/")


def live_link(s: Dict[str, Any], env: Optional[Env]) -> str:
    """The Live Camera link: as set (pushraker's bridge, or an address),
    else the chosen webcam's stream under the UI link."""
    lc = s.get("live_camera") or ""
    if lc == "bridge":
        return str(getattr(env, "bridge_url", "") or "")
    if lc:
        return lc
    if env is not None and camera_rtsp(s, env):
        # A camera that only sends RTSP: no browser opens that (and the
        # address may hold the camera's password). pushraker's own live
        # view of it where there is one (standalone), else no link
        return str(getattr(env, "bridge_url", "") or "")
    return camera_live_url(s, env) if env is not None else ""


# Automatic, by the button's place: the first the Web UI, the second the
# Live Camera, the fault button the maker's error page; the third (None
# here) the printer's Spoolman
AUTO_KINDS = {0: "ui", 1: "camera", "fault": "error"}


def button(s: Dict[str, Any], b: Dict[str, str], env: Optional[Env],
           slot: Any = None) -> Optional[Tuple[str, str, str]]:
    """(kind, title, url) of one button, None when it has nothing to open
    (no UI link, no camera, a printer without an error page). slot: its
    place (0, 1, 2 or "fault"), which decides what Automatic means."""
    kind = b.get("kind")
    if kind == "auto" and slot in AUTO_KINDS:
        # What it stands for there, with its own port and path
        return button(s, dict(b, kind=AUTO_KINDS[slot]), env)
    if kind == "ui":
        # A printer whose UI is its maker's app (Bambu Handy): always the
        # app (another address is a Custom URL button)
        app = next((a for a in getattr(env, "app_urls", None) or []
                    if a.get("default") and a.get("url")), None)
        if app:
            return ("ui", str(app.get("button") or i18n.t("srv.set.title.app")), str(app["url"]))
        if s["printer_url"] and is_app_url(s["printer_url"]):
            return ("ui", app_button(s, env), s["printer_url"])
        if s["printer_url"] and not no_ui(s, env):
            return ("ui", i18n.t("srv.set.title.ui"), printer_root(s, env) + "/")
    elif kind == "camera":
        live = live_link(s, env)
        if live:
            return ("camera", i18n.t("srv.set.title.camera"), live)
    elif kind == "error":
        url = getattr(env, "error_index_url", "") or ""
        if url:
            return ("error", i18n.t("srv.set.title.error"), url)
    elif kind == "spoolman":
        url = spoolman_link(s, env)
        if url:
            return ("spoolman", "Spoolman", url)
    elif kind == "mmu":
        url, name = mmu_link(s, env)
        if url:
            return ("mmu", name, url)
    elif kind in mutemod.PAGES:
        url = mutemod.page_url(str(getattr(env, "mute_url", "") or ""), kind)
        if url:
            return (kind, i18n.t("srv.set.title.mute") if kind == "mute"
                    else i18n.t("srv.set.title.stop"), url)
    elif kind == "auto":
        # Spoolman, where the printer has it (an MMU's panel is chosen
        # by name: Automatic doesn't pick it)
        return button(s, {"kind": "spoolman"}, env)
    elif kind == "custom" and b.get("id"):
        own = custom_button(s, b.get("id"))
        if own and own.get("url"):
            return ("custom", own.get("name") or i18n.t("srv.set.title.link"), own["url"])
    elif kind == "custom" and b.get("url"):
        return ("custom", b.get("name") or i18n.t("srv.set.title.link"), b["url"])
    return None


def plugin_link(s: Dict[str, Any], env: Optional[Env], plugin: str,
                places: Optional[List[Dict[str, Any]]] = None
                ) -> Dict[str, str]:
    """A plugin's web page on this printer, for its Settings:
    {"default": its own place at this printer's address (the remote
    access IP or hostname from General, where one is set), "typed":
    what was typed in place of it ("" none)}. Empty: no web page."""
    places = places or [ui for ui in getattr(env, "mmu_ui", None) or []
                        if str(ui.get("plugin") or "") == plugin]
    if not places:
        return {}
    bare = dict(s, plugin_links={})
    one = Env.__new__(Env)
    one.__dict__.update(getattr(env, "__dict__", {}))
    one.mmu_ui = places
    return {"default": mmu_place(bare, one)[0], "name": MMU_TITLE,
            "typed": str((s.get("plugin_links") or {}).get(plugin) or "")}


# An MMU's web panel as its button is named, whichever unit it is (a
# printer may have several kinds)
MMU_TITLE = "MMU"


def mmu_link(s: Dict[str, Any], env: Optional[Env]) -> Tuple[str, str]:
    """(url, button name) of this printer's MMU's web panel; ("", "")
    without one. The button is named MMU whichever unit it is."""
    url = mmu_place(s, env)[0]
    return (url, MMU_TITLE) if url else ("", "")


def mmu_place(s: Dict[str, Any], env: Optional[Env]) -> Tuple[str, str]:
    """(url, the unit's own name) of this printer's MMU's web panel: on a
    port of its own (multiACE's 7126), or a path on the printer's web page
    (multiACE's /multiace/), at the remote access IP or hostname; ("", "")
    without one."""
    pu = s.get("printer_url") or ""
    for ui in getattr(env, "mmu_ui", None) or []:
        path = str(ui.get("path") or "/")
        path = path if path.startswith("/") else "/" + path
        name = str(ui.get("name") or "MMU")
        # Typed for this printer (Button/link URLs): as typed
        mine = (s.get("plugin_links") or {}).get(str(ui.get("plugin") or ""))
        if mine:
            return (mine, name)
        if not ui.get("port"):
            # On the printer's web page
            if pu and not is_app_url(pu):
                u = urlparse(pu)
                return (f"{u.scheme}://{u.netloc}{path}", name)
            own = str(getattr(env, "printer_host", "") or "")
            if own:
                return (f"http://{_host_in_url(own)}{path}", name)
            continue
        host = (s.get("remote_host") or "").strip() or (
            urlparse(pu).hostname if pu and not is_app_url(pu) else "") \
            or str(getattr(env, "printer_host", "") or "")
        try:
            port = int(ui.get("port") or 0)
        except (TypeError, ValueError, OverflowError):
            port = 0
        if host and 0 < port < 65536:
            return (f"http://{_host_in_url(host)}:{port}{path}", name)
    return "", ""


def spoolman_link(s: Dict[str, Any], env: Optional[Env]) -> str:
    """Spoolman's page, as a phone can open it: Moonraker's address for
    it, with "localhost" (Spoolman on the printer itself) as the
    printer's own address."""
    own = button_url(s, "spoolman")
    if own:
        # Typed in Button/link URLs: as typed
        return own
    url = str(getattr(env, "spoolman_url", "") or "")
    if not url:
        return ""
    u = urlparse(url)
    if u.hostname in ("localhost", "127.0.0.1", "::1"):
        host = urlparse(printer_root(s, env) if s.get("printer_url")
                        else "").hostname
        if not host:
            return ""
        url = u._replace(netloc=_host_in_url(host) + (f":{u.port}" if u.port else "")
                         ).geturl()
    return url.rstrip("/") + "/"


def mutes_row(rid: str) -> bool:
    """Whether this notification is about a print that is going on, so that
    Mute this print stops more of its kind (rid: the component's name or
    the page's). Not the faults and the like, which a muted print still
    sends, nor a print's end, nor what isn't about a print."""
    if rid.startswith("custom"):
        return True
    base = OPTION_KEYS.get(rid, rid)
    base = TEMPLATE[base][1] if base in TEMPLATE else base
    group = ROW[base][6] if base in ROW else ""
    return base == "macro" or base not in mutemod.END_ROWS + (
        "calibration", "filament_change", "mmu_humid") and \
        group in ("print", "filament", "spoolman", "refill", "chamber") \
        and mutemod.muted_row(rid, group)


def about_spools(rid: str) -> bool:
    """Whether this notification is about how much filament there is, so
    that Spoolman is what helps (decided on 26 Dec 2026)."""
    base = OPTION_KEYS.get(rid, rid)
    base = TEMPLATE[base][1] if base in TEMPLATE else base
    return base in ROW and ROW[base][6] in ("spoolman", "refill")


def auto_page(s: Dict[str, Any], rid: str, live: Collection[str],
              spoolman: bool = False) -> str:
    """The page of Pushraker's own that the third button stands for at its
    default (Automatic) on this notification now: "stop" while it is
    repeated (that ends what bothers, and the print's end is still told),
    else "mute" on a running print's; "" for neither (Spoolman). live:
    the pages that would do something now. spoolman: the printer has one:
    it stays the button of what is about filament running out."""
    if "stop" in live and rid in REMIND_KEYS and clean_remind(
            ((s.get("templates") or {}).get(rid) or {}).get("remind")):
        return "stop"
    return "mute" if "mute" in live and mutes_row(rid) and not (
        spoolman and about_spools(rid)) else ""


def button_slots(s: Dict[str, Any], rid: str, env: Optional[Env],
                 picks: Optional[Dict[int, str]] = None,
                 live: Collection[str] = ()
                 ) -> List[Optional[Tuple[str, str, str]]]:
    """A notification's three buttons, each (kind, title, url) or None
    (nothing there): what its template set for that button (picks: {0:
    "mmu"}), else the notification's own choice, else the Buttons/links
    tab's. On a fault the fault button takes the third's place, unless
    the third was chosen. live: what the third can stand for at its
    default, as it is sent (auto_page); without it, Spoolman, as in the
    addresses kept for each notification and a webhook's fields."""
    cfg = s.get("buttons") or DEFAULT_BUTTONS
    own = note_buttons(s, OPTION_KEYS.get(rid, rid))
    for i, token in enumerate(own):
        if token.startswith("custom:") and not custom_button(
                s, token[len("custom:"):]):
            own[i] = ""         # (deleted: the default)
    for i, token in (picks or {}).items():
        # (one this printer has nothing for, an MMU's panel without an
        # MMU: as without the template)
        if token == "none" or button(s, note_button(token), env):
            own[i] = token
    slots = cfg.get("slots") or []
    out: List[Optional[Tuple[str, str, str]]] = []
    for i in range(BUTTON_SLOTS):
        if own[i]:
            out.append(None if own[i] == "none"
                       else button(s, note_button(own[i]), env))
        else:
            b = slots[i] if i < len(slots) else {}
            page = auto_page(s, rid, live, bool(
                button(s, {"kind": "spoolman"}, env))) \
                if i == BUTTON_SLOTS - 1 and b.get("kind") == "auto" else ""
            if any(x and x[0] == page for x in out):
                page = ""           # (on another button already)
            out.append((button(s, {"kind": page}, env) if page else None)
                       or button(s, b, env, i))
    last = BUTTON_SLOTS - 1
    if rid in ERROR_ROWS and not own[last]:
        f = button(s, cfg.get("fault") or {}, env, "fault")
        if f and f[2] not in (x[2] for x in out if x):
            if out[last] and None in out and not any(own):
                # (a place free before the third: the others move up, and
                # none is lost)
                out.remove(None)
                out.append(f)
            else:
                out[last] = f
    return out


def button_items(s: Dict[str, Any], rid: str, env: Optional[Env]
                 ) -> List[Tuple[str, str, str]]:
    """(kind, title, url) of a notification's buttons, in order: the
    slots (each the notification's own choice, else the Buttons/links
    tab's), and on a fault the fault button after them, or in place of
    the third."""
    return [x for x in button_slots(s, rid, env) if x]


def links(s: Dict[str, Any], rid: str, env: Env) -> List[Tuple[str, str]]:
    """(title, url) buttons for a notification."""
    return [(t, u) for _, t, u in button_items(s, rid, env)]


def ntfy_actions(items: Sequence[Tuple[str, str, str]]) -> str:
    """Buttons as ntfy's actions (it takes at most three)."""
    return "; ".join(
        # (a name that begins with ' would be read as quoted up to the next)
        (f'view, "{t}", ' if t[:1] == "'" else f"view, {t}, ")
        + (f'"{url}"' if any(c in url for c in ",;")
                          else url)
        + (", clear=true" if k == "ui" else "")
        for k, t, url in items[:BUTTON_SLOTS])


def swap_address(url: str, old: str, new: str) -> str:
    """A push address with one button's address replaced by another (as
    written, and percent-encoded in a query)."""
    return url.replace(quote(old, safe=""), quote(new, safe="")) \
        .replace(old, new) if old and old != new else url


def with_buttons(url: str, items: Sequence[Tuple[str, str, str]]) -> str:
    """A push address with these buttons in place of its own (row_url's:
    ntfy's actions, Pushover's one link). The others have their links in
    the text, which isn't in the address."""
    scheme = url.split("://", 1)[0]
    if services.kind_of(url):
        return services.with_buttons(url, items)
    if scheme in ("ntfy", "ntfys", "pntfy"):
        names, new = ("actions",), {"actions": ntfy_actions(items)} \
            if items else {}
    elif scheme == "pover":
        names, new = ("url", "url_title"), {
            "url": items[0][2], "url_title": items[0][1]} if items else {}
    else:
        return url
    base, _, q = url.partition("?")
    kept = [x for x in q.split("&")
            if x and x.split("=", 1)[0] not in names]
    return base + "?" + "&".join(kept + ([query(new)] if new else []))


def query(params: Dict[str, Any]) -> str:
    return "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())


def row_url(s: Dict[str, Any], rid: str, priority: str, env: Env) -> str:
    """The address for one notification row (sending.py)."""
    if s["provider"] in LABELLED_SERVICES:
        return services.row_url(s, priority, button_items(s, rid, env))
    btns = links(s, rid, env)
    if s["provider"] == "pushover":
        # One link only: the Web UI, or the error index for faults when no
        # printer URL is set
        params: Dict[str, Any] = {"priority": PUSHOVER_PRIORITY[priority]}
        if btns:
            title, url = btns[0]
            params["url"], params["url_title"] = url, title
        device = f"/{s['pushover_device']}" if s["pushover_device"] else ""
        return (f"pover://{s['pushover_user']}@{s['secret']}{device}"
                f"?{query(params)}")
    if s["provider"] == "gotify":
        # Markdown, links in the text (the component adds them); no
        # pictures: Gotify messages can't carry attachments
        u = urlparse(s["gotify_server"])
        scheme = "gotifys" if u.scheme == "https" else "gotify"
        port = f":{u.port}" if u.port else ""
        path = (u.path or "/").rstrip("/") + "/"
        params = {"priority": GOTIFY_PRIORITY[priority], "format": "markdown"}
        host = f"[{u.hostname}]" if ":" in str(u.hostname) else u.hostname
        return (f"{scheme}://{host}{port}{path}{s['secret']}"
                f"?{query(params)}")
    if s["provider"] == "telegram":
        # Sent as HTML, links in the text (the component adds them);
        params = {"silent": "yes" if priority in TELEGRAM_SILENT else "no"}
        return (f"tgram://{s['secret']}/{quote(s['telegram_chat'], safe='@-')}"
                f"?{query(params)}")
    if s["provider"] in ("discord", "discord_dm"):
        # discordwh:// and discorddm:// (pushraker.discord); the priority
        # colours the embed's side line
        params = {"silent": "yes" if priority in TELEGRAM_SILENT else "no",
                  "priority": priority}
        if s["provider"] == "discord_dm":
            return (f"discorddm://{s['secret']}@{s['discord_user']}"
                    f"?{query(params)}")
        m = RX_DISCORD_WEBHOOK.fullmatch(s["secret"])
        if m is None:
            raise ValueError("Discord webhook URL")
        params["name"] = s["name"]
        if m.group(3):
            params["thread"] = m.group(3)
        if s["discord_mention"] and priority in DISCORD_PING:
            params["ping"] = s["discord_mention"]
        return f"discordwh://{m.group(1)}/{m.group(2)}?{query(params)}"
    u = urlparse(s["server"])
    params = {"secure": "yes" if u.scheme == "https" else "no",
              "priority": priority}
    items = button_items(s, rid, env)
    if items:
        params["actions"] = ntfy_actions(items)
    if s["auth"] == "basic":
        params.update(user=s["username"], **{"pass": s["secret"]})
    elif s["auth"] == "token":
        params["token"] = s["secret"]
    return f"pntfy://{u.netloc}/{s['topic']}?{query(params)}"


# What a webhook's "event" calls each of Progress's marks: by its place, as
# the percentage can be changed (progress_25 and so on before 0.5.0b3)
WEBHOOK_EVENTS = {f"progress_{m}": f"progress_{x}"
                  for m, x in zip(PROGRESS_MARKS, "abc")}
# A webhook's own fields
WEBHOOK_FIELDS = ("event", "printer", "version", "title", "message",
                  "attachments", "type")


def webhook_url(s: Dict[str, Any], rid: str, env: Env) -> str:
    """The webhook's address: it is sent {"title", "message", "type",
    "attachments": [image as base64], "event": <notification>, "printer":
    <name>} (webhooksend.py)."""
    event = WEBHOOK_EVENTS.get(rid, rid)
    # The links, as fields (a webhook has no buttons)
    # (named as they always were: an MMU's panel by the unit's own name)
    names = {"Web UI": "web_ui", "Live Camera": "live_camera",
             "Error page": "error_index"}

    def field(kind: str, t: str) -> str:
        if kind == "mmu":
            t = mmu_place(s, env)[1] or t
        # (a field's name is the same in every language)
        if kind in BUTTON_KEYS and t == i18n.t(BUTTON_KEYS[kind]):
            t = BUTTON_TITLES[kind]
        elif kind == "ui" and t == i18n.t("srv.set.title.app"):
            t = "App"
        elif kind == "custom" and t == i18n.t("srv.set.title.link"):
            t = "Link"
        return names.get(t) or re.sub(r"[^a-z0-9]+", "_", t.lower())
    fields: Dict[str, str] = {}
    for kind, title, url in button_items(s, rid, env):
        if kind in mutemod.PAGES:
            # (a page to press a button on, good for one print or one
            # reminder: not a field for another program, which has
            # /server/pushraker/mute)
            continue
        name = field(kind, title)
        if name in WEBHOOK_FIELDS or fields.get(name, url) != url:
            # (one of the user's own, called as a field there is, "Printer",
            # or as another button: with its id, "c1_printer")
            cid = next((str(c.get("id")) for c in (s.get("buttons") or {})
                        .get("custom") or [] if c.get("name") == title
                        and f"{c.get('id')}_{name}" not in fields), "button")
            name = f"{cid}_{name}"
        fields[name] = url
    return webhook.url(s["webhook_url"], dict(
        event=event, printer=s["name"], **fields))


def email_url(s: Dict[str, Any], inline: bool = True) -> str:
    """The address for email (mailsend.py). inline: the image shown in the HTML
    card (a backup file goes as a plain attachment)."""
    scheme = "mailto" if s["email_security"] == "none" else "mailtos"
    userinfo = ""
    if s["email_username"]:
        userinfo = (quote(s["email_username"], safe="") + ":" +
                    quote(s["email_password"], safe="") + "@")
    params = {"from": s["email_from"], "name": "Pushraker",
              "to": ",".join(addresses.sendable(s["email_to"])),
              "inline": "yes" if inline else "no"}
    if s["email_security"] != "none":
        params["mode"] = s["email_security"]
        if checks_for(s["email_host"],
                      s.get("email_check_certificate")) == "false":
            params["verify"] = "no"
    return (f"{scheme}://{userinfo}{s['email_host']}:{s['email_port']}"
            f"?{query(params)}")


PROVIDER_LABELS = {"ntfy": "ntfy", "gotify": "Gotify", "pushover": "Pushover",
                   "telegram": "Telegram", "discord": "Discord",
                   "discord_dm": "Discord", **services.LABELS}
# Reset…: the page's sections, in its order, with the settings each one
# puts back to a new install's and the secret it drops
RESET_SECTIONS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    # Every destination, with its tokens and passwords
    "destinations": (("destinations", "do_not_disturb"), ()),
    # (each setting under a notification's row; it is in ROW_OPTIONS too,
    # for that notification's file. tests/test_settings.py goes through
    # every setting there is: a new one with no place fails it)
    "stock": (("rows", "templates", "layers_complete", "first_layer_objects",
               "filament_change_events", "complete_objects",
               "filament_low_percent", "filament_low_grams",
               "filament_unknown", "progress_marks", "progress_values",
               "progress_over", "progress_update", "driver_temp", "bed_cool_temp", "reconnect_minutes",
               "upcoming_pause_layers", "maintenance_repeat_days",
               "maintenance_repeat_times",
               "report_interval", "dryer_humidity", "mmu_humidity",
               "disk_limit",
               "update_times",
               "update_days", "update_notify", "update_ignore"), ()),
    "custom": (("custom", "custom_kept"), ()),
    # The Buttons/links tab (an MMU's panel's address is set there too)
    "buttons": (("buttons", "printer_url", "live_camera", "plugin_links"),
                ()),
}


def reset(s: Dict[str, Any], fresh: Dict[str, Any],
          sections: Any) -> Tuple[Dict[str, Any], List[str], List[str]]:
    """The settings with the chosen sections as a new install has them
    ("all": every one, and the rest), the secrets that go with them (to
    drop on saving), and which settings those were."""
    if not isinstance(sections, list) or not sections or any(
            x not in ("all", "general") and x not in RESET_SECTIONS
            for x in sections):
        raise ConfigError(i18n.t("srv.set.reset_none"))
    out = json.loads(json.dumps(s))
    fresh = json.loads(json.dumps(fresh))
    if "all" in sections:
        keys: List[str] = list(fresh)
    else:
        # general: the General tab (Buttons/links is a part of its own),
        # its incoming webhooks with it: a reset leaves nothing behind
        # The remote access IP or hostname goes with the links made from
        # it (left, they'd bring it back on the next load); the buttons'
        # own choices, ports and paths stay
        keys = [k for x in sections for k in (
            part_keys(fresh, x) + ["printer_url", "live_camera", "hooks"]
            if x == "general" else RESET_SECTIONS[x][0])]
        # Each destination's topic or recipients for this printer stay
        # with the destinations (kept: a destination in use without one
        # can't be saved)
        keys = [k for k in dict.fromkeys(keys) if k not in ASSIGNMENT_KEYS]
    for key in keys:
        out[key] = fresh[key]
    if "printer_url" in keys:
        out.pop(OLD_FILE, None)
    elif not out.get(OLD_FILE):
        out[UI_DEFAULT] = True              # (validate: nothing chosen)
    if "destinations" in keys:
        out["destinations_kept"] = []       # (validate)
    # The destinations go whole (their secrets with them): nothing to forget
    return out, [], keys


def truthy(v: Any) -> bool:
    """A yes/no from a request or a file: true, or "true", "on", "yes",
    "1" (any case); anything else (including "false") is no."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


# A backup: the settings in a file, without what pushraker.secrets holds.
# 1: one printer's settings (destinations in them); 2: any printers, each
# with the parts chosen, and the destinations on their own
BACKUP_FORMAT = 2
# A printer's settings in parts (Backup, Restore and Reset choose)
BACKUP_PARTS = ("general", "buttons", "stock", "custom")


# In settings given to validate(): they are whole (whole_buttons)
WHOLE = "_whole"
# ...and that a backup's are as they were stored: a setting that was at its
# default there says so, so none is taken for the default here (validate)
AS_STORED = "_as_stored"


def whole_buttons(data: Dict[str, Any]) -> Dict[str, Any]:
    """Settings that are whole (a Reset's, a backup's), for validate():
    their buttons say their addresses and custom buttons, none too (left
    out, validate keeps the ones saved: a request that didn't mention
    them)."""
    bt = data.get("buttons")
    if isinstance(bt, dict):
        # (...and their addresses are the ones meant: none is moved to
        # the remote access name, as one left from before a new name is)
        data = dict(data, buttons=dict({"urls": {}, "custom": []}, **bt),
                    **{WHOLE: True})
    return data


# What a backup's settings can hold that says nothing where it is left out
# (it is at its default): a backup names the ones its version had
# ("knows"), so that a restore puts those back to the default and leaves
# the ones it never heard of as they are
BACKUP_KNOWS = TEMPLATE_FIELDS + ("urls", "custom_kept")


def backup_knows(printer: Dict[str, Any], version: str = "") -> List[str]:
    """A backup's printer's "knows"; worked out for a file from before it."""
    if isinstance(printer.get("knows"), list):
        return [k for k in BACKUP_KNOWS if k in printer["knows"]]
    s = printer.get("settings") or {}
    notes = list((s.get("templates") or {}).values()) + list(
        s.get("custom") or [])
    knows = {k for t in notes if isinstance(t, dict) for k in t}
    bt = s.get("buttons")
    if isinstance(bt, dict) and (bt.get("urls") or bt.get("custom")):
        # (24 Dec's: a notification's own buttons are from then too)
        knows.add("urls")
    if versions.order(version) >= versions.key("0.5.0.dev0") or \
            "limit" in knows:
        knows.add("limit")
    if s.get("custom_kept") is not None:
        knows.add("custom_kept")
    old = set(TEMPLATE_FIELDS) - {"limit", "buttons", "remind", CONDITIONS}
    return [k for k in BACKUP_KNOWS if k in knows | old]


def whole_notes(src: Dict[str, Any], here: Dict[str, Any],
                knows: Sequence[str], assignments: bool = True) -> None:
    """A backup's notifications and buttons made whole, for validate(),
    which leaves alone what isn't mentioned: what the backup has at its
    default says so (None), and what it doesn't know (an older version's)
    stays as it is here."""
    fields = [f for f in TEMPLATE_FIELDS if f in knows
              and (assignments or f != "topic")]
    if isinstance(src.get("templates"), dict):
        rows = src.get("rows")
        for key in list(dict(here.get("templates") or {},
                             **src["templates"])):
            t = src["templates"].get(key)
            if key not in TEMPLATE or (t is None and isinstance(rows, dict)
                                       and TEMPLATE[key][1] not in rows):
                # (a notification newer than the backup)
                continue
            mine = (here.get("templates") or {}).get(key) or {}
            src["templates"][key] = dict(
                {f: None for f in fields},
                **{f: mine[f] for f in TEMPLATE_FIELDS
                   if f not in knows and f in mine}, **{
                    k: v for k, v in (t or {}).items()
                    if k in knows or k not in TEMPLATE_FIELDS})
    if isinstance(src.get("custom"), list):
        mine = {str(c.get("name")).lower(): c
                for c in here.get("custom") or []}
        for c in src["custom"]:
            old = mine.get(str(c.get("name")).lower()) \
                if isinstance(c, dict) else None
            for f in CUSTOM_DEFAULT if old else ():
                if f not in c and f not in knows and f != "to" and f in old:
                    c[f] = old[f]
    bt, now = src.get("buttons"), here.get("buttons") or {}
    if isinstance(bt, dict) and "urls" not in knows:
        # From before Button/link URLs, when each button had its own port
        # and path: the file says those of the buttons in it. The rest
        # (Spoolman's address, the custom buttons) it couldn't: as here
        own = {button_kind(b, slot) for slot, b in _slots(bt)
               if isinstance(b, dict)} - {"spoolman"}
        src["buttons"] = dict({
            "urls": {k: v for k, v in (now.get("urls") or {}).items()
                     if k not in own},
            "custom": json.loads(json.dumps(now.get("custom") or []))}, **bt)


def part_keys(s: Dict[str, Any], part: str) -> List[str]:
    """The settings one part is: stock and custom as Reset has them;
    general, everything else a printer has (not the destinations, which
    every printer shares, nor the incoming webhooks)."""
    # A backup from before 0.5's end has these in the part they were in
    # then: restored with it where the file lacks the part they are in now
    if part == "stock":
        return list(RESET_SECTIONS["stock"][0]) + (
            ["time_left"] if "time_left" in s and "name" not in s else [])
    if part == "custom":
        # (the ones that couldn't be loaded: a file from before they were
        # in it leaves those here alone)
        return ["custom"] + (["custom_kept"] if "custom_kept" in s else [])
    if part == "buttons":
        return list(RESET_SECTIONS["buttons"][0]) + (
            [UI_DEFAULT] if UI_DEFAULT in s else [])
    taken = set(RESET_SECTIONS["stock"][0]) | set(
        RESET_SECTIONS["buttons"][0]) | {UI_DEFAULT, "custom", "custom_kept",
                                         "destinations", "hooks", DND_KEY}
    if "rows" not in s:
        taken.discard("progress_values")
    return [k for k in s if k not in taken]


def _kept_rows(settings: Dict[str, Any],
               to: Callable[[List[str]], Optional[List[str]]]) -> None:
    """The destinations in the custom notifications that couldn't be
    loaded (custom_kept; lines as typed, "to=d1+d2" in the notification
    line): changed by `to` (None: said nothing about)."""
    def new(m: Any) -> str:
        ids = to([x for x in m.group(1).split("+") if x])
        return "" if ids is None else ", to=" + "+".join(ids)
    for k in settings.get("custom_kept") or []:
        items = k.get("items") if isinstance(k, dict) else None
        if isinstance(items, dict) and isinstance(
                items.get("notification"), str):
            items["notification"] = re.sub(
                r",\s*to=([^,\s]*)", new, items["notification"])


def clean_kept(raw: Any) -> List[Dict[str, Any]]:
    """A backup's custom notifications that couldn't be loaded: as they
    are, but only what can stand in the settings file as one section
    each."""
    out: List[Dict[str, Any]] = []
    for k in raw if isinstance(raw, list) else []:
        name = str(k.get("name") or "").strip() if isinstance(k, dict) \
            else ""
        items = k.get("items") if isinstance(k, dict) else None
        if not name or len(name) > 64 or RX_CONTROL.search(name) \
                or "]" in name or not isinstance(items, dict) or any(
                    o["name"].lower() == name.lower() for o in out):
            continue
        out.append({"name": name, "items": {
            key.strip(): re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", v)[:20000]
            for key, v in items.items()
            if isinstance(key, str) and isinstance(v, str)
            and re.fullmatch(r"[^\x00-\x1f\x7f=:\[\]#;]{1,64}", key)
            and key.strip()}})
    return out[:CUSTOM_MAX]


def dest_map(theirs: Any, here: List[Dict[str, Any]],
             by_id: bool = False) -> Dict[str, str]:
    """A backup's destinations matched to the ones here: {its id: the id
    here}, by kind and name. One with no match isn't in it. Never by id
    alone: every install counts d1, d2..., so the same id says nothing,
    and a destination of another name would take over the token stored
    here (its messages sent with another's credentials). by_id is kept
    for callers of before and does nothing."""
    out: Dict[str, str] = {}
    taken: Set[str] = set()

    def find(test: Callable[[Dict[str, Any]], bool]) -> Optional[str]:
        return next((h["id"] for h in here
                     if h["id"] not in taken and test(h)), None)
    items = [d for d in theirs or [] if isinstance(d, dict)]
    for by_name in (True,):
        for d in items:
            old, kind = str(d.get("id") or ""), d.get("type")
            if old in out:
                continue
            name = str(d.get("name") or "").strip().lower()
            got = find(lambda h: h["type"] == kind and str(
                h.get("name") or "").strip().lower() == name) if by_name \
                else find(lambda h: h["type"] == kind and h["id"] == old)
            if got:
                out[old] = got
                taken.add(got)
    return out


def restore_destinations(theirs: Any, here: List[Dict[str, Any]]
                         ) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
    """The destinations to save here after a restore, and {a backup
    destination's id: its id here}. A backup's destination that matches
    one here (dest_map: kind and name) overwrites it and takes its id, so
    the token or password stored for it stays; another is added with an
    id nothing here has. A destination here that the backup doesn't have
    stays as it is: a restore adds and overwrites, it never deletes."""
    if not isinstance(theirs, list):
        raise ConfigError(i18n.t("srv.set.backup.dest_damaged"))
    # (0.5.0b3 had a type more, "apprise", for any address of Apprise's:
    # the rest of such a backup is restored)
    theirs = [d for d in theirs if not isinstance(d, dict)
              or d.get("type") != "apprise"]
    ids = dest_map(theirs, here)
    used = set(ids.values()) | {h["id"] for h in here}
    new: Dict[str, Dict[str, Any]] = {}
    added: List[Dict[str, Any]] = []
    for d in theirs:
        if not isinstance(d, dict):
            continue
        old = str(d.get("id") or "")
        match = old in ids
        if not match:
            nid, n = old, 1
            while not RX_DEST_ID.fullmatch(nid) or nid in used:
                nid, n = f"r{n}", n + 1
            ids[old] = nid
            used.add(nid)
        item = dict({k: v for k, v in d.items()
                     if k not in SECRET_FIELDS + SECRET_SCOPES},
                    id=ids[old])
        if match:
            new[ids[old]] = item
        else:
            added.append(item)
    kept = [new.get(h["id"]) or {k: v for k, v in h.items()
                                 if k not in SECRET_FIELDS + SECRET_SCOPES}
            for h in here]
    return kept + added, ids


def remap_destinations(settings: Dict[str, Any],
                       ids: Dict[str, str]) -> None:
    """A backup's settings pointed at the destinations here: each
    notification's list and each channel, by `ids` ({the backup's id: the
    id here}); one with no match is dropped."""
    def move(to: Any) -> Any:
        if not isinstance(to, list):
            return to
        return [ids[x] for x in to if isinstance(x, str) and x in ids]
    for r in (settings.get("rows") or {}).values():
        if isinstance(r, dict) and "to" in r:
            r["to"] = move(r["to"])
    for c in settings.get("custom") or []:
        if isinstance(c, dict) and "to" in c:
            c["to"] = move(c["to"])
    _kept_rows(settings, lambda to: [ids[x] for x in to if x in ids])
    for key in ASSIGNMENT_KEYS:
        if isinstance(settings.get(key), dict):
            settings[key] = {ids[k]: v for k, v in settings[key].items()
                             if k in ids}


def backup_printer(s: Dict[str, Any], version: str, model: str,
                   parts: Any, assignments: bool = True,
                   env: Optional[Env] = None) -> Dict[str, Any]:
    """One printer's chosen parts for a backup file, without secrets.
    assignments False (the destinations aren't in the file): nothing
    about them either: not which destinations a notification goes to,
    nor this printer's topics and recipients."""
    if not isinstance(parts, list) or any(x not in BACKUP_PARTS
                                          for x in parts):
        raise ConfigError(i18n.t("srv.set.backup.none"))
    whole = backup(s, version, "", model, env)
    out = whole["settings"]
    keep = {k for x in parts for k in part_keys(out, x)}
    kept = {k: v for k, v in out.items() if k in keep}
    data = {"name": s.get("name") or "Printer", "model": model,
            "parts": [x for x in BACKUP_PARTS if x in parts],
            "knows": list(BACKUP_KNOWS),
            "at_default": {k: v for k, v in whole["at_default"].items()
                           if k in kept},
            "settings": kept}
    if "general" in parts and s.get("hooks"):
        # The incoming webhooks by name: never their keys (the secret
        # part of their URLs)
        data["hooks"] = [str(h.get("name") or "") for h in s["hooks"]
                         if isinstance(h, dict) and h.get("name")]
    if "buttons" not in parts and any("custom:" in str(t["buttons"])
                                      for t in _note_holders(kept)):
        # The names of the custom buttons its notifications open: how a
        # restore finds them again
        data["button_names"] = button_names(s.get("buttons"))
    if not assignments:
        strip_assignments(kept)
        data["assignments"] = False
    return data


ASSIGNMENT_KEYS = ("dest_channels", "system_channels")


def strip_assignments(settings: Dict[str, Any]) -> None:
    """Everything about destinations out of a printer's settings."""
    # (email: whether it went to an email account; topic: a notification's
    # own ntfy topic)
    for r in (settings.get("rows") or {}).values():
        if isinstance(r, dict):
            r.pop("to", None)
            r.pop("email", None)
    for c in settings.get("custom") or []:
        if isinstance(c, dict):
            for key in ("to", "email", "topic"):
                c.pop(key, None)
    _kept_rows(settings, lambda to: None)
    for k in settings.get("custom_kept") or []:
        if isinstance(k, dict) and isinstance(k.get("items"), dict):
            k["items"].pop("topic", None)
    for t in (settings.get("templates") or {}).values():
        if isinstance(t, dict):
            t.pop("topic", None)
    for key in ASSIGNMENT_KEYS:
        settings.pop(key, None)


def keep_assignments(src: Dict[str, Any], here: Dict[str, Any]) -> None:
    """A backup with nothing about destinations, restored: each
    notification goes where it goes here now (a custom one by its name;
    a new one, everywhere), and the topics and recipients here stay."""
    strip_assignments(src)
    mine = here.get("rows") or {}
    for rid, r in (src.get("rows") or {}).items():
        if isinstance(r, dict) and isinstance(mine.get(rid), dict):
            for key in ("to", "enabled", "email"):
                if key in mine[rid]:
                    r[key] = mine[rid][key]
    by_name = {c.get("name"): c for c in here.get("custom") or []
               if isinstance(c, dict)}
    for c in src.get("custom") or []:
        old = by_name.get(c.get("name")) if isinstance(c, dict) else None
        if old is not None:
            for key in ("to", "enabled", "email", "topic"):
                if key in old:
                    c[key] = old[key]
        elif isinstance(c, dict):
            # Not here yet: everywhere when it is on, nowhere when off
            # (with no list the old on/off flags would choose for it)
            c["to"] = [d["id"] for d in here.get("destinations") or []
                       if isinstance(d, dict) and d.get("id")] \
                if c.get("enabled", True) else []
    kept = {str(k.get("name")).lower(): k.get("items") or {}
            for k in here.get("custom_kept") or [] if isinstance(k, dict)}
    for k in src.get("custom_kept") or []:
        old = kept.get(str(k.get("name")).lower()) \
            if isinstance(k, dict) and isinstance(k.get("items"), dict) \
            else None
        if old is not None:
            k["items"].update({x: old[x] for x in ("notification", "topic")
                               if x in old})
    # A notification's own topic: the one here
    mine_tpl = here.get("templates") or {}
    for key, t in (src.get("templates") or {}).items():
        old = mine_tpl.get(key)
        if isinstance(t, dict) and isinstance(old, dict) \
                and old.get("topic"):
            t["topic"] = old["topic"]


def backup_destinations(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The destinations for a backup file, without tokens or passwords."""
    return backup(s, "", "")["settings"].get("destinations") or []


def _in_language(t: Dict[str, Any], language: str) -> Dict[str, Any]:
    """An edited template's fields, its texts with the language of the
    defaults they are in place of."""
    t = {k: v for k, v in t.items() if v is not None}
    for field, lang in WORD_LANGUAGE.items():
        if field in t and not t.get(lang) and language not in (
                "", i18n.ENGLISH):
            t[lang] = language
    return t


def backup_file(printers: Any, destinations: Any, version: str,
                created: str, own: Any = None,
                quiet: Any = None) -> Dict[str, Any]:
    """A backup file: the printers' parts and, if chosen, the
    destinations, with Do not disturb (quiet: {"times": its list,
    "printers": {a printer's id: its name}})."""
    if not isinstance(printers, list) or not all(
            isinstance(p, dict) for p in printers):
        raise ConfigError(i18n.t("srv.set.backup.none"))
    if not printers and not isinstance(destinations, list) and not own:
        raise ConfigError(i18n.t("srv.set.backup.none"))
    data: Dict[str, Any] = {
        "pushraker_backup": BACKUP_FORMAT, "version": version,
        "created": created, "from": {"pushraker": version},
        "printers": printers}
    if isinstance(destinations, list):
        data["destinations"] = destinations
        quiet = _backup_quiet(quiet)
        if quiet:
            data[DND_KEY] = quiet
    if isinstance(own, dict) and own:
        # Pushraker's own settings (the page gathers them): as given, and
        # what of them is at its default
        own = dict(own, at_default={
            f"{part}.{k}": v for part, k, v, _ in _own_defaults()
            if isinstance(own.get(part), dict) and own[part].get(k) == v})
        sysn = own.get("system")
        if isinstance(sysn, dict) and isinstance(sysn.get("rows"), dict):
            own["system"] = sysn = dict(sysn, rows=mark_rows(
                sysn["rows"], destinations))
        if isinstance(sysn, dict) and isinstance(sysn.get("templates"), dict):
            # Only the edits (a page may send whole texts), each with the
            # language it is in place of, and which parts there were
            said = str(sysn.get("texts_language") or "")
            own["system"] = dict(
                {k: v for k, v in sysn.items() if k != "texts_language"},
                knows=list(TEMPLATE_FIELDS), templates=clean_templates({
                    k: _in_language(t, said)
                    for k, t in sysn["templates"].items()
                    if isinstance(t, dict)}))
        data["pushraker"] = own
    return data


def _backup_quiet(raw: Any) -> Optional[Dict[str, Any]]:
    """Do not disturb in a backup file, in the shape it is read."""
    if not isinstance(raw, dict) or not dnd_clean(raw.get("times")):
        return None
    names = raw.get("printers")
    return {"times": dnd_clean(raw["times"]), "printers": {
        str(k): str(v) for k, v in names.items()}
        if isinstance(names, dict) else {}}


def backup_file_name(printers: List[Dict[str, Any]], day: str) -> str:
    if len(printers) == 1:
        return backup_name(printers[0], day)
    return f"pushraker-backup-{day}.json"


def backup_read(data: Any) -> Dict[str, Any]:
    """_backup_read, a file that isn't shaped like a backup said as that
    (a number where a list belongs was a TypeError, unexplained)."""
    try:
        return _backup_read(data)
    except ConfigError:
        raise
    except (TypeError, ValueError, OverflowError, AttributeError,
            KeyError, IndexError):
        raise ConfigError(i18n.t("srv.set.backup.damaged")) from None


def _backup_read(data: Any) -> Dict[str, Any]:
    """Any backup file as format 2: its printers (name, model, parts,
    settings) and destinations (None: not in it). A format 1 file is one
    printer with every part, its destinations alongside."""
    if not isinstance(data, dict) or "pushraker_backup" not in data:
        raise ConfigError(i18n.t("srv.set.backup.not_one"))
    try:
        fmt = int(data["pushraker_backup"])
    except (TypeError, ValueError, OverflowError):
        raise ConfigError(i18n.t("srv.set.backup.not_one"))
    if fmt > BACKUP_FORMAT:
        raise ConfigError(i18n.t("srv.set.backup.newer"))
    frm = data.get("from") if isinstance(data.get("from"), dict) else {}
    out: Dict[str, Any] = {
        "version": str(data.get("version") or frm.get("pushraker") or ""),
        "created": str(data.get("created") or "")}
    if fmt < 2:
        settings = backup_settings(data)
        dests = settings.pop("destinations", None)
        out["printers"] = [{
            "name": str(data.get("printer") or settings.get("name")
                        or "Printer"),
            "model": str(frm.get("printer") or ""),
            "parts": list(BACKUP_PARTS), "settings": settings}]
        out["printers"][0]["knows"] = backup_knows(
            dict(out["printers"][0], knows=data.get("knows")),
            out["version"])
        out["destinations"] = dests if isinstance(dests, list) else None
        return out
    printers = []
    for p in data.get("printers") or []:
        if not isinstance(p, dict) or not isinstance(p.get("settings"),
                                                     dict):
            raise ConfigError(i18n.t("srv.set.backup.damaged"))
        parts = list(p.get("parts") or [])
        if "general" in parts and any(
                k in p["settings"] for k in RESET_SECTIONS["buttons"][0]
                if k != "plugin_links"):
            # From before Buttons/links was a part of its own
            parts.append("buttons")
        printers.append({
            "name": str(p.get("name") or "Printer"),
            "model": str(p.get("model") or ""),
            "parts": [x for x in BACKUP_PARTS if x in parts],
            "knows": backup_knows(p, out["version"]),
            "settings": follow_backup(p["settings"], p.get("at_default"),
                                      data.get("destinations")),
            **({"assignments": False} if p.get("assignments") is False
               else {}),
            **({"hooks": [str(h) for h in p["hooks"] if isinstance(h, str)
                          and RX_HOOK_NAME.fullmatch(h)]}
               if isinstance(p.get("hooks"), list) else {}),
            **({"button_names": {str(k): str(v) for k, v in
                                 p["button_names"].items()}}
               if isinstance(p.get("button_names"), dict) else {}),
            # Where the printer is (standalone adds it again from this)
            **{k: str(p[k])[:200] for k in ("address", "harness",
                                           "connector", "serial", "way")
               if isinstance(p.get(k), str) and p[k]}})
    dests = data.get("destinations")
    out["printers"] = printers
    out["destinations"] = follow_items(dests, "destinations") \
        if isinstance(dests, list) else None
    out["pushraker"] = _backup_own(data.get("pushraker"), dests)
    if out["destinations"] is not None:
        # (from when each destination had its own: in them)
        out[DND_KEY] = _backup_quiet(data.get(DND_KEY)) or _backup_quiet(
            {"times": dnd_from_dests(out["destinations"])})
        for d in out["destinations"]:
            if isinstance(d, dict):
                d.pop(DND_KEY, None)
    if not printers and out["destinations"] is None \
            and out["pushraker"] is None:
        raise ConfigError(i18n.t("srv.set.backup.empty"))
    return out
def _own_defaults() -> List[Tuple[str, str, Any, Tuple[Any, ...]]]:
    """Pushraker's own settings with a default, in a backup: their part,
    name, today's default, and those written out by older versions."""
    from . import debuglog, history
    return [("history", "keep", history.KEEP_DEFAULT,
             (history.old_keep(),)),
            ("history", "mb", history.MB_DEFAULT,
             (old_defaults.HISTORY_MB,)),
            ("logging", "mb", debuglog.DEBUG_MB, (old_defaults.DEBUG_MB,))]


def _backup_own(own: Any, dests: Any = None) -> Optional[Dict[str, Any]]:
    """A backup's "pushraker" section (Pushraker's own settings, gathered
    by the page), only in the shapes the page reads: a damaged or made-up
    file says so here, not as a page that stops."""
    if not isinstance(own, dict) or not own:
        return None
    out: Dict[str, Any] = {}

    def strs(v: Any) -> List[str]:
        return [x for x in v if isinstance(x, str)] \
            if isinstance(v, list) else []
    for key in ("history", "logging", "updates"):
        if isinstance(own.get(key), dict):
            out[key] = {k: v for k, v in own[key].items()
                        if isinstance(v, (bool, int))}
    said = own.get("at_default")
    for part, k, v, old in _own_defaults():
        if k in out.get(part, {}) and (
                said.get(f"{part}.{k}") == out[part][k]
                if isinstance(said, dict)
                else out[part][k] in old):
            out[part][k] = v
    # Pushraker's language, a code (the page passes over one it lacks)
    if isinstance(own.get("language"), str) and re.fullmatch(
            r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?", own["language"]):
        out["language"] = own["language"]
    sysn = own.get("system")
    if isinstance(sysn, dict):
        out["system"] = {
            "rows": follow_rows({
                k: v for k, v in (sysn.get("rows") or {}).items()
                if k in UNIVERSAL_ROWS and isinstance(v, dict)}, dests)
            if isinstance(sysn.get("rows"), dict) else {},
            "templates": {k: v for k, v in
                          (sysn.get("templates") or {}).items()
                          if k in UNIVERSAL_ROWS}
            if isinstance(sysn.get("templates"), dict) else {}}
        there = _with_dests(dests)
        for rid, r in out["system"]["rows"].items():
            if there and "to" in r and r["to"] is None:
                # (at another default now: the page goes by a list)
                r["to"] = row_to(there, r, rid)
        for k, t in out["system"]["templates"].items():
            if isinstance(t, dict):
                # What the backup has at its default says so (whole_notes)
                known = strs(sysn.get("knows"))
                if "knows" not in sysn:
                    # (0.5's betas wrote a changed one out whole: a text
                    # that was only the default then is today's)
                    known = [f for f, were in old_defaults.OLD_TEXTS.get(
                        k, {}).items() if isinstance(t.get(f), str)
                        and old_defaults.old_text(t[f]) in were]
                    t = {f: v for f, v in t.items() if f not in known}
                out["system"]["templates"][k] = dict(
                    {f: None for f in known if f in TEMPLATE_FIELDS},
                    **_in_language(t, str(sysn.get("texts_language") or "")))
        if isinstance(sysn.get("channels"), dict):
            out["system"]["channels"] = {
                k: v for k, v in sysn["channels"].items()
                if isinstance(k, str) and isinstance(v, str)}
    adr = own.get("address")
    if isinstance(adr, dict) and isinstance(adr.get("address"), str):
        out["address"] = {"address": adr["address"][:200],
                          "port": adr.get("port") if isinstance(
                              adr.get("port"), int) else 0}
    ts = own.get("tailscale")
    if isinstance(ts, dict) and isinstance(ts.get("site"), int):
        out["tailscale"] = {"site": ts["site"],
                            "printers": strs(ts.get("printers"))}
    pl = own.get("plugins")
    if isinstance(pl, dict):
        def items(v: Any) -> List[Dict[str, Any]]:
            got = []
            for x in v if isinstance(v, list) else []:
                if isinstance(x, dict) and isinstance(x.get("id"), str):
                    y = {k: x[k] for k in (
                        "id", "name", "kind", "version", "source", "build")
                        if isinstance(x.get(k), str)}
                    y.setdefault("name", y["id"])
                    for k in ("third_party", "uploaded", "custom", "held"):
                        y[k] = bool(x.get(k))
                    y["auto"] = x.get("auto") if isinstance(
                        x.get("auto"), bool) else None
                    # (Enable plugin; not in a backup from before it: on)
                    y["enabled"] = x.get("enabled") is not False
                    # its own settings: yes/no and plain values only, or
                    # one for each printer, by its name
                    if isinstance(x.get("options"), dict):
                        plain = (bool, int, float, str)
                        y["options"] = {
                            str(k): v if isinstance(v, plain) else {
                                n: w for n, w in v.items()
                                if isinstance(n, str)
                                and isinstance(w, plain)}
                            for k, v in x["options"].items()
                            if isinstance(k, str) and (
                                isinstance(v, plain) or k == "printers"
                                and isinstance(v, dict))}
                    for k in ("on", "known"):
                        y[k] = strs(x[k]) if isinstance(x.get(k), list) \
                            else None
                    got.append(y)
            return got
        out["plugins"] = {"plugins": items(pl.get("plugins")),
                          "harnesses": items(pl.get("harnesses"))}
    return out or None


# Push services that can carry a backup file, and why the others can't
BACKUP_PUSH = {"ntfy": "", "telegram": "", "discord": "", "discord_dm": "",
               "pushover": "srv.set.backup.pushover",
               "gotify": "srv.set.backup.gotify"}
# (services.py sends pictures only)


def backup(s: Dict[str, Any], version: str, created: str,
           model: str = "", env: Optional[Env] = None) -> Dict[str, Any]:
    """The saved settings as a backup: never tokens, passwords or the
    webhook URL (the secrets), nothing about which service they were for.
    "from": the pushraker and the printer model it was made on (what
    Restore compares). env: the printer, whose Web UI's default tells
    whether the link is at it; not known, the backup doesn't say."""
    out = json.loads(json.dumps(s))
    out.pop("hooks", None)
    out.pop(DND_KEY, None)      # (not a printer's: backup_file)
    for d in out.get("destinations") or []:
        for key in SECRET_FIELDS + SECRET_SCOPES + (
                "lookup_failed",) + PROBLEM_KEYS:
            d.pop(key, None)
    if not out.get("camera_none"):
        out.pop("camera_none", None)
    out.pop(OLD_FILE, None)
    # What is at its default says so: restored, it follows it (its value
    # said again: another in the settings was typed into the file since)
    out["rows"] = mark_rows(out.get("rows"), out.get("destinations"))
    for c in out.get("custom") or []:
        c["unchanged"] = unchanged(c, CUSTOM_DEFAULT, out)
        c["at_default"] = {k: c[k] for k in CUSTOM_FOLLOW
                           if c.get(k) == CUSTOM_DEFAULT[k]}
    for d in out.get("destinations") or []:
        d["at_default"] = {k: d[k] for k in DEST_FOLLOW
                           if d.get(k) == DEST_DEFAULTS[k]}
    base = _defaults("Printer")
    same = {k: out[k] for k in BOOL_FIELDS + STRING_FIELDS + INT_FIELDS
            if k not in FACTS and k in out and out[k] == base[k]
            and not (k == "camera" and out.get("camera_none"))}
    if isinstance(out.get("buttons"), dict):
        out["buttons"] = buttons_stored(out["buttons"])
        default = _ui_default(out, env)
        if default and not button_url(out, "ui") and (_after_host(
                out.get("printer_url") or "") or "/").rstrip("/") \
                == default.rstrip("/"):
            same["printer_url"] = out.get("printer_url")
    data = {"pushraker_backup": 1, "version": version,
            "printer": s.get("name") or "Printer", "created": created,
            "from": {"pushraker": version, "printer": model},
            "knows": list(BACKUP_KNOWS), "at_default": same,
            "settings": out}
    return data


def follow_items(items: Any, kind: str, dests: Any = None) -> Any:
    """A backup's destinations or custom notifications: what was at its
    default as today's default."""
    now, old, keys = (DEST_DEFAULTS, old_defaults.DESTINATION, DEST_FOLLOW) \
        if kind == "destinations" else (CUSTOM_DEFAULT, old_defaults.CUSTOM,
                                        CUSTOM_FOLLOW)
    out = []
    for x in items if isinstance(items, list) else []:
        if isinstance(x, dict):
            x = dict(x)
            said = x.pop("at_default", None)
            for k in keys:
                if k in x and _same(k, x[k], said if isinstance(said, dict)
                                    else old):
                    x[k] = now[k]
            words = x.pop("unchanged", None)
            if kind == "custom" and "priority" in x and "enabled" in x:
                follow_row(x, words if isinstance(words, list) else
                           _old_words(x, [old[k] for k in (
                               "enabled", "priority", "email")],
                               _with_dests(dests)), now)
        out.append(x)
    return out if isinstance(items, list) else items


def follow_backup(settings: Dict[str, Any], said: Any,
                  dests: Any = None) -> Dict[str, Any]:
    """A backup's settings, what was at its default (said: its
    "at_default"; without one, from before, what had the default's value)
    as today's default. dests: the file's destinations, where they aren't
    in the settings."""
    out = dict(settings)
    if isinstance(out.get("destinations"), list):
        dests = out["destinations"]
    said = said if isinstance(said, dict) else None
    base = _defaults("Printer")
    then = old_defaults.PLAIN if said is None else said
    for k in then:
        if k in out and k in base and k not in FACTS and _same(
                k, out[k], then) and not (
                k == "camera" and out.get("camera_none")):
            out[k] = base[k]
    if said and "printer_url" in said and \
            said["printer_url"] == out.get("printer_url"):
        out[UI_DEFAULT] = True
    if isinstance(out.get("rows"), dict):
        out["rows"] = follow_rows(out["rows"], dests)
    for key in ("custom", "destinations"):
        if key in out:
            out[key] = follow_items(out[key], key, dests)
    bt = out.get("buttons")
    if isinstance(bt, dict) and isinstance(bt.get("slots"), list) and \
            len(bt["slots"]) == BUTTON_SLOTS and all(
                isinstance(b, dict) for b in bt["slots"]):
        # (each place kept as it is but for its kind: an old one has its
        # button's own port and path in it)
        for n, b in enumerate(bt["slots"]):
            if b.get("kind") == "auto" or (
                    said is None and b.get("kind") in old_defaults.SLOTS[n]):
                b = dict(b, **DEFAULT_BUTTONS["slots"][n])
            bt = dict(bt, slots=bt["slots"][:n] + [b] + bt["slots"][n + 1:])
        fault = bt.get("fault")
        if isinstance(fault, dict) and (fault.get("kind") == "auto" or (
                said is None and fault.get("kind") in old_defaults.FAULT)):
            bt = dict(bt, fault=dict(DEFAULT_BUTTONS["fault"]))
        out["buttons"] = bt
    return out


# What the Restore dialog says about a backup before it is restored: only
# the lines that apply, never asking the user to set anything up (this
# wording lives here alone)
# (each one's text by its key: i18n.py)
RESTORE_NOTES = {
    "older": "srv.set.restore.older",
    "newer": "srv.set.restore.newer",
    "unknown": "srv.set.restore.unknown",
    "model": "srv.set.restore.model",
    "model_an": "srv.set.restore.model_an",
    "hidden": "srv.set.restore.hidden",
    "unused": "srv.set.restore.unused",
    "secrets": "srv.set.restore.secrets",
}


def _an(word: str) -> str:
    """"_an" for a name English puts "an" before."""
    return "_an" if word[:1].lower() in "aeiou" else ""


def restore_notes(data: Any, version: str, model: str,
                  hidden_rows: Sequence[str] = ()) -> List[str]:
    """The Restore dialog's lines for a backup file (see RESTORE_NOTES):
    where it is from when that differs from here, the notifications it has
    on that this printer can't show (their settings are kept), and the
    settings this version doesn't know (ignored)."""
    if not isinstance(data, dict):
        return []
    out: List[str] = []
    frm = data.get("from") if isinstance(data.get("from"), dict) else None
    if frm is None:
        out.append(i18n.t(RESTORE_NOTES["unknown"]))
    else:
        theirs = str(frm.get("pushraker") or "")
        a, b = versions.order(theirs), versions.order(version)
        if theirs and a != b:
            out.append(i18n.t(RESTORE_NOTES["older" if a < b else "newer"],
                              version=theirs.split("+")[0]))
        other = str(frm.get("printer") or "").strip()
        if other and model and other.lower() != model.lower():
            out.append(i18n.t(RESTORE_NOTES["model" + _an(other)],
                              model=other))
    if "secrets" in data:
        out.append(i18n.t(RESTORE_NOTES["secrets"]))    # from an earlier build
    settings = data.get("settings")
    if not isinstance(settings, dict):
        return out
    rows = settings.get("rows") if isinstance(settings.get("rows"),
                                              dict) else {}
    labels = {r: row_label(r) for r in ROW_IDS}
    hidden = [labels[r] for r in labels if r in hidden_rows
              and isinstance(rows.get(r), dict)
              and (rows[r].get("enabled") or rows[r].get("email"))]
    if hidden:
        out.append(i18n.t(RESTORE_NOTES["hidden"], rows=", ".join(hidden)))
    fresh = _defaults("Printer")
    # From before destinations: made destinations on restore
    known = set(fresh) | set(SECRET_FIELDS) | set(SECRET_SCOPES) | set(
        LEGACY_STRING_FIELDS) | set(LEGACY_BOOL_FIELDS) | {
        "email_port", "meta"}
    unused = sorted(k for k in settings
                    if k not in known and not k.startswith("has_"))
    # A row this version doesn't have: a notification of a newer one
    unused += sorted(i18n.t("srv.set.restore.unknown_row", id=r)
                     for r in rows
                     if r not in fresh["rows"] and r not in labels)
    if unused:
        out.append(i18n.t(RESTORE_NOTES["unused"], keys=", ".join(unused)))
    return out


# ---- one notification in a file (Export / Import) ----------------------

NOTIFICATION_FORMAT = 1
# A stock notification's own settings beyond on/off, priority and email:
# the settings under its row on the page
ROW_OPTIONS: Dict[str, Tuple[str, ...]] = {
    "first_layer": ("layers_complete", "first_layer_objects"),
    "complete": ("complete_objects",),
    "progress": ("progress_marks", "progress_values", "progress_over",
                 "progress_update"),
    "status_report": ("report_interval",),
    "bed_cooled": ("bed_cool_temp",),
    "reconnected": ("reconnect_minutes",),
    "upcoming_pause": ("upcoming_pause_layers",),
    "driver_hot": ("driver_temp",),
    "maintenance": ("maintenance_repeat_days", "maintenance_repeat_times"),
    "dryer_humid": ("dryer_humidity",),
    "mmu_humid": ("mmu_humidity",),
    "disk_full": ("disk_limit",),
    "filament_low": ("filament_low_percent", "filament_low_grams"),
    "filament_short": ("filament_unknown",),
    "filament_change": ("filament_change_events",),
    "updates": ("update_times", "update_days", "update_notify",
                "update_ignore"),
}
ROW_KEYS = ("enabled", "priority", "email")
# A notification's own topic is an address (on a public ntfy server,
# whoever knows it reads it): never in a file, never taken from one
FILE_TEMPLATE_FIELDS = tuple(f for f in TEMPLATE_FIELDS if f != "topic")
FILE_CUSTOM_FIELDS = tuple(k for k in CUSTOM_DEFAULT
                           if k not in ("topic", "to"))
# What the Import dialog says, only the lines that apply (this
# wording lives here alone)
IMPORT_NOTES = {
    "older": "srv.set.import.older",
    "newer": "srv.set.import.newer",
    "model": "srv.set.import.model",
    "model_an": "srv.set.import.model_an",
    "hidden": "srv.set.import.hidden",
    "missing": "srv.set.import.missing",
    "unknown": "srv.set.import.unknown",
    "unused": "srv.set.import.unused",
    "buttons": "srv.set.import.buttons",
    "left_out": "srv.set.import.left_out",
    "marks": "srv.set.import.marks",
}


def notification_slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", text).strip("-")[:60] or \
        "notification"


def notification_file_name(kind: str, ident: str) -> str:
    return f"pushraker-{notification_slug(ident)}.json"


def notification_read(data: Any) -> Tuple[str, str, Dict[str, Any],
                                           List[str]]:
    """A notification file's (kind, id or name, its settings, the keys in
    them this version doesn't use). A file that isn't one, or names no
    notification this version has, is refused with why."""
    if not isinstance(data, dict) or "pushraker_notification" not in data:
        raise ConfigError(i18n.t("srv.set.file.not_one"))
    try:
        fmt = int(data["pushraker_notification"])
    except (TypeError, ValueError, OverflowError):
        raise ConfigError(i18n.t("srv.set.file.not_one"))
    if fmt > NOTIFICATION_FORMAT:
        raise ConfigError(i18n.t("srv.set.file.newer"))
    kind = data.get("kind")
    n = data.get("notification")
    if not isinstance(n, dict):
        raise ConfigError(i18n.t("srv.set.file.empty"))
    if kind == "stock":
        ident = str(data.get("id") or "")
        if ident not in TEMPLATE:
            raise ConfigError(i18n.t("srv.set.file.unknown", id=ident))
        allowed = set(ROW_KEYS) | set(FILE_TEMPLATE_FIELDS) | set(
            ROW_OPTIONS.get(ident, ())) | set(WORD_LANGUAGE.values())
    elif kind == "custom":
        ident = str(data.get("name") or n.get("name") or "").strip()
        if not RX_CUSTOM_NAME.fullmatch(ident):
            raise ConfigError(
                i18n.t("srv.set.file.name", name=ident))
        allowed = set(FILE_CUSTOM_FIELDS) | {"name"}
    else:
        raise ConfigError(i18n.t("srv.set.file.kind"))
    unused = sorted(k for k in n if k not in allowed)
    n = {k: v for k, v in n.items() if k in allowed}
    if marks_left_out(data):
        n["progress_values"] = None     # (the ones here: notification_values)
    if kind == "stock":
        follow_old_texts(data, ident, n)
    return kind, ident, n, unused


def follow_old_texts(data: Dict[str, Any], key: str,
                     n: Dict[str, Any]) -> None:
    """A title or contents nobody edited, in a file a Pushraker with
    another default exported: left out of n, so that it follows today's.
    One the file says is its owner's own stays ("own", written by Export
    since these defaults changed), and so does everything in a file
    written by hand (no "from")."""
    if not isinstance(data.get("from"), dict):
        return
    own = data.get("own")
    for field, were in old_defaults.OLD_TEXTS.get(key, {}).items():
        if isinstance(n.get(field), str) and not (
                isinstance(own, list) and field in own) and \
                old_defaults.old_text(n[field]) in were:
            del n[field]
            n.pop(WORD_LANGUAGE[field], None)


def marks_left_out(data: Any) -> bool:
    """A Progress file from 0.5's betas, where its three percentages could
    be changed but weren't put in the file: not known, so not the default
    (before them there were only 25, 50 and 75, which are)."""
    frm, n = data.get("from"), data.get("notification")
    return data.get("id") == "progress" and isinstance(n, dict) \
        and "progress_values" not in n and isinstance(frm, dict) \
        and bool(re.match(r"0\.5\.0b\d", str(frm.get("pushraker") or "")))


# What a template sets for its own notification that a file from somebody
# else may not: where it goes ({% set topic %}: on a public ntfy server,
# to whoever wrote the file; destinations, skip) and whether it is sent
FILE_NO_SETS = ("topic", "destinations", "skip", "send")
# ...and what Export leaves out of the file: the topic and the names of the
# destinations are this install's own
EXPORT_NO_SETS = ("topic", "destinations")
# A file's templates, and how long each may be
FILE_TEXTS = (("title", TITLE_MAX), ("contents", CONTENTS_MAX))


def notification_foreign(n: Dict[str, Any],
                         names: Sequence[str] = FILE_NO_SETS
                         ) -> Tuple[Dict[str, Any], List[str]]:
    """A file's notification as it is imported: its title and contents
    without their {% set topic %}, destinations, skip and send lines, and
    which of those they had (the Import window says so). Whoever imports
    it can type them back in. Not for a backup: that is the user's own.
    names: the ones to leave out (EXPORT_NO_SETS for Export)."""
    from . import engine
    out = dict(n)
    left: List[str] = []
    for field, cap in FILE_TEXTS:
        if field not in n:
            continue
        if not isinstance(n[field], str):
            # (a list or a number would be made a text of later on, past
            # this look at it)
            raise ConfigError(i18n.t("srv.set.file.text"))
        try:
            # As a save keeps it: what is looked at is what is sent
            out[field], had = engine.without_sets(
                clean_text(_encodable(n[field]), cap), names)
        except engine.TemplateError as e:
            raise ConfigError(str(e)) from None
        left += [x for x in had if x not in left]
    return out, [x for x in names if x in left]


def text_read_back(text: str, cap: int) -> str:
    """A title or contents as a send has it after this one is saved and
    Pushraker has started again: cleaned as a save cleans it, written to
    the settings file and read from it."""
    text = clean_text(_encodable(text), cap)
    raw = ("[s]\nk: " + escape_text(text) + "\n").encode(
        "utf-8", "surrogateescape")
    cfg = _parse_ini(_decode(raw, "replace"))[0]
    back = cfg.get("s", "k", fallback="") if cfg.has_section("s") else ""
    return clean_text(unescape_text(back.strip()), cap)


def foreign_texts_ok(values: Dict[str, Any]) -> None:
    """A file's notification as it would be kept (notification_values'
    result): refused when its title or contents still chooses where the
    notification goes or whether it is sent, or when that can't be told
    for certain. Asked of the template engine itself, about the text as
    it is kept and as it is read back from the settings file: whatever
    the file held, and whatever cleaning the text went through."""
    from . import engine
    kept = values.get("custom") or values.get("template") or {}
    for field, cap in FILE_TEXTS:
        text = kept.get(field)
        if text is None:
            continue        # (the default: Pushraker's own)
        for _ in range(3):
            if not isinstance(text, str):
                raise ConfigError(i18n.t("srv.set.file.text"))
            try:
                found = engine.exports(text)
            except engine.TemplateError as e:
                raise ConfigError(str(e)) from None
            bad = [x for x in FILE_NO_SETS if x in found]
            if bad:
                raise ConfigError(i18n.t("srv.tmpl.sets",
                                         names=", ".join(bad)))
            was, text = text, text_read_back(text, cap)
            if text == was:
                break
        else:
            # (a text that keeps changing as it is kept)
            raise ConfigError(i18n.t("srv.tmpl.sets",
                                     names=", ".join(FILE_NO_SETS)))


def file_buttons(raw: Any, s: Dict[str, Any]
                 ) -> Tuple[Any, List[str]]:
    """A notification file's buttons as they are kept here: a custom
    button is in a file by its name ("custom:Grafana"), as its id is each
    install's own. Returns them, and the names no custom button here
    has (those are the default)."""
    ids = {n.casefold(): i for i, n in
           button_names(s.get("buttons")).items() if n}
    lost: List[str] = []

    def find(name: str) -> Optional[str]:
        got = ids.get(name.casefold())
        if not got and name not in lost:
            lost.append(name)
        return got
    return map_note_buttons(raw, find), lost


def notification_values(s: Dict[str, Any], kind: str, ident: str,
                        n: Dict[str, Any], env: Optional[Env] = None,
                        cams: Optional[Set[str]] = None,
                        foreign: bool = False) -> Dict[str, Any]:
    """A notification's settings from a file, checked like a save, as
    they replace that notification here: what the file leaves out is the
    default. A camera this printer doesn't have: the one set here stays.
    {"row", "template" (the edits over the default, None for none),
    "options"} for a stock one; {"custom"} for a custom one. foreign:
    somebody else's file (foreign_texts_ok)."""
    out = _notification_values(s, kind, ident, n, env, cams)
    if foreign:
        foreign_texts_ok(out)
    return out


def _notification_values(s: Dict[str, Any], kind: str, ident: str,
                         n: Dict[str, Any], env: Optional[Env] = None,
                         cams: Optional[Set[str]] = None
                         ) -> Dict[str, Any]:
    cams = set(cams or ())
    if "buttons" in n:
        n = dict(n, buttons=file_buttons(n["buttons"], s)[0])
    if not isinstance(n.get("camera", ""), str):
        raise ConfigError(i18n.t(
            "srv.set.file.camera", notification=ident
            if kind == "custom" else row_label(ident)))
    if kind == "custom":
        here = next((c for c in s.get("custom") or []
                     if c["name"].lower() == ident.lower()), None)
        entry = dict(n, name=ident)
        if entry.get("camera") and entry["camera"] not in cams:
            entry["camera"] = (here or {}).get("camera", "")
        entry["topic"] = (here or {}).get("topic", "")
        return {"custom": clean_custom([entry], strict=True)[0]}
    rid = ident
    fresh = _defaults(s.get("name") or "Printer")
    row = dict(fresh["rows"][rid])
    for k in ROW_KEYS:
        if k in n:
            row[k] = n[k]
    if not isinstance(row["enabled"], bool) or \
            not isinstance(row["email"], bool):
        raise ConfigError(i18n.t("srv.set.file.true_false",
                                 notification=row_label(rid)))
    if row["priority"] not in PRIORITIES:
        raise ConfigError(i18n.t("srv.set.file.priority",
                                 notification=row_label(rid)))
    here_tpl = (s.get("templates") or {}).get(rid) or {}
    tpl = {f: n[f] for f in FILE_TEMPLATE_FIELDS
           + tuple(WORD_LANGUAGE.values()) if f in n}
    if tpl.get("camera") and tpl["camera"] not in cams:
        tpl["camera"] = here_tpl.get("camera", "")
    if here_tpl.get("topic"):
        tpl["topic"] = here_tpl["topic"]
    data: Dict[str, Any] = {"rows": {rid: row}, "templates": {rid: tpl}}
    for opt in ROW_OPTIONS.get(rid, ()):
        data[opt] = n.get(opt, fresh[opt])
    if "progress_values" in n and n["progress_values"] is None:
        data["progress_values"] = s["progress_values"]  # (marks_left_out)
    base = json.loads(json.dumps(s))
    base.setdefault("templates", {}).pop(rid, None)
    checked = validate(data, base, env)
    return {"row": {k: v for k, v in checked["rows"][rid].items()
                    if k != "to"},
            "template": (checked.get("templates") or {}).get(rid) or None,
            "options": {o: checked[o] for o in ROW_OPTIONS.get(rid, ())}}


def notification_export(values: Dict[str, Any], kind: str, ident: str,
                        version: str, model: str, given: Any = None
                        ) -> Dict[str, Any]:
    """The file for one notification, from notification_values' result:
    complete, every setting written out even when it equals today's
    default (a default can change in a later version); no addresses,
    tokens or server settings (and no topic). given: its buttons as the
    editor sent them, custom ones by name (one added on the page and not
    saved yet has no other)."""
    if kind == "custom":
        c = values["custom"]
        n = {k: c[k] for k in FILE_CUSTOM_FIELDS if k in c}
        head: Dict[str, Any] = {"kind": "custom", "name": c["name"]}
    else:
        n = dict(values["row"])
        # Destinations are each install's own: push and email on or off
        n.pop("to", None)
        mine = values["template"] or {}
        tpl = dict(template_default(ident), **mine)
        n.update({k: tpl[k] for k in FILE_TEMPLATE_FIELDS})
        for field, key in WORD_LANGUAGE.items():
            # (which default it is, or is in place of: one left as it is
            # follows the language of whoever imports it)
            lang = mine.get(key) if field in mine else i18n.language()
            if lang and lang != i18n.ENGLISH:
                n[key] = lang
        n.update(values["options"])
        head = {"kind": "stock", "id": ident}
        # (an edited text that was once the default stays an edited one)
        head["own"] = [f for f in WORD_FIELDS if f in mine]
    if given:
        n["buttons"] = map_note_buttons(
            given, lambda x: x if RX_BUTTON_NAME.fullmatch(x) else None)
    return dict({"pushraker_notification": NOTIFICATION_FORMAT,
                 "from": {"pushraker": version, "printer": model}},
                **head, notification=n)


def import_notes(data: Any, version: str, model: str) -> List[str]:
    """The Import dialog's lines about where a file is from (only when it
    says, and it differs from here)."""
    out: List[str] = []
    frm = data.get("from") if isinstance(data, dict) else None
    if not isinstance(frm, dict):
        return out
    theirs = str(frm.get("pushraker") or "")
    a, b = versions.order(theirs), versions.order(version)
    if theirs and a != b:
        out.append(i18n.t(IMPORT_NOTES["older" if a < b else "newer"],
                          version=theirs.split("+")[0]))
    other = str(frm.get("printer") or "").strip()
    if other and model and other.lower() != model.lower():
        out.append(i18n.t(IMPORT_NOTES["model" + _an(other)], model=other))
    if marks_left_out(data):
        out.append(i18n.t(IMPORT_NOTES["marks"]))
    return out


def backup_name(s: Dict[str, Any], day: str) -> str:
    """The same name with or without tokens and passwords in it: a name
    that says so marks the file worth taking."""
    name = re.sub(r"[^\w.-]+", "-", s.get("name") or "Printer")
    return f"pushraker-backup-{name.strip('-') or 'Printer'}-{day}.json"


def backup_targets(s: Dict[str, Any]) -> Dict[str, Any]:
    """Where a backup can be sent with the saved settings, even with
    notifications off: the push service (or why not), and email."""
    on = dict(s, enabled=True)
    pv = [v for v in (view(on, dict(d, enabled=True))
                      for d in s.get("destinations") or []
                      if dest_kind(d["type"]) == "push"
                      # (one with a problem isn't sent to until fixed)
                      and not _stopped(on, d))
          if push_configured(v)]
    # The first push destination that can carry a file, else the first
    v = next((v for v in pv if not BACKUP_PUSH.get(v["provider"], "x")),
             pv[0] if pv else None)
    if v is None:
        push, label, dest = i18n.t("srv.set.backup.no_push"), "", ""
    else:
        label, dest = v["dest_name"], v["dest_id"]
        push = BACKUP_PUSH.get(v["provider"], "srv.set.backup.no_files")
        push = i18n.t(push) if push else ""
    ev = [view(on, d) for d in s.get("destinations") or []
          if d["type"] == "email" and d["email_host"] and d["email_from"]
          and not _stopped(on, d) and not d.get("problem_missing")]
    return {"push": push, "push_label": label, "push_dest": dest,
            "email": "" if ev else i18n.t("srv.set.backup.no_email"),
            "email_dest": ev[0]["dest_id"] if ev else "",
            "email_to": (recipients(ev[0]) or [""])[0] if ev else ""}


# Before backups said where they were made ("from"), pushraker ran only on
# the Snapmaker U1: a backup without it is a U1's
OLD_BACKUP_MODEL = "Snapmaker U1"


def backup_model(data: Any) -> str:
    """The printer model a backup file was made on ("" when it says
    nothing about the printer)."""
    if not isinstance(data, dict):
        return ""
    frm = data.get("from")
    if not isinstance(frm, dict):
        return OLD_BACKUP_MODEL
    return str(frm.get("printer") or "").strip()


def other_model(data: Any, model: str) -> bool:
    """Whether a backup is from another printer model than `model`: its
    UI link (that printer's address) is then left out, the one here
    kept."""
    theirs = backup_model(data)
    return bool(theirs and model and theirs.lower() != model.lower())


def backup_settings(data: Any) -> Dict[str, Any]:
    """A backup file's settings, checked enough for the page to load
    them (Save & Apply validates them as any other)."""
    if not isinstance(data, dict) or "pushraker_backup" not in data:
        raise ConfigError(i18n.t("srv.set.backup.not_one"))
    if not isinstance(data.get("settings"), dict):
        raise ConfigError(i18n.t("srv.set.backup.empty"))
    try:
        fmt = int(data["pushraker_backup"])
    except (TypeError, ValueError, OverflowError):
        raise ConfigError(i18n.t("srv.set.backup.not_one"))
    if fmt > 1:
        raise ConfigError(i18n.t("srv.set.backup.newer"))
    out = follow_backup(data["settings"], data.get("at_default"))
    if "destinations" not in out:
        # From before destinations: its push service, email account and
        # webhook as destinations (their secrets weren't in it)
        legacy = {k: out.pop(k) for k in list(out) if k in (
            LEGACY_STRING_FIELDS + LEGACY_BOOL_FIELDS + SECRET_FIELDS
            + SECRET_SCOPES + ("email_port",))}
        out["destinations"] = migrate_destinations(legacy, backup=True)
        # Its notifications went by push and email being on: said, or the
        # lists here would stay. Its topic and recipients were the
        # printer's: said too, or the ones here would be used
        for r in list((out.get("rows") or {}).values()) + list(
                out.get("custom") or []):
            if isinstance(r, dict):
                r.setdefault("to", None)
        out["dest_channels"] = {
            d["id"]: d[CHANNEL_FIELD[d["type"]]] for d in out["destinations"]
            if d["type"] in CHANNEL_FIELD and d[CHANNEL_FIELD[d["type"]]]}
    return out


def old_links(src: Dict[str, Any], here: Dict[str, Any]) -> None:
    """A backup from before the remote access IP or hostname, which had
    whole addresses for the Web UI and the Live Camera: them as they are
    kept now, the buttons here otherwise as they are. Without it the page
    put this printer's name before the backup's port and path."""
    pu = str(src.get("printer_url") or "")
    if "remote_host" in src or "buttons" in src or is_app_url(pu) \
            or not _hostname(pu):
        return
    bt = json.loads(json.dumps(here.get("buttons") or DEFAULT_BUTTONS))
    urls = {k: v for k, v in (bt.get("urls") or {}).items() if k != "ui"
            and not (k == "camera" and src.get("live_camera"))}
    bt["urls"] = urls
    for slot, b in _slots(bt):
        if isinstance(b, dict) and (button_kind(b, slot) == "ui" or (
                button_kind(b, slot) == "camera" and src.get("live_camera"))):
            b.pop("path", None)
    old = {"printer_url": pu, "live_camera": src.get("live_camera") or "",
           "buttons": bt}
    migrate_remote(old)
    src.update(old)


def available_rows(env: Env) -> List[str]:
    """The filament rows need the Spoolman integration or a printer that
    knows its spools itself; pre-print calibrations, a printer that has
    them."""
    return [rid for rid in ROW_IDS
            if (env.spoolman_url or env.own_spools
                or rid not in SPOOLMAN_ONLY)
            and (env.preprint or rid != PREPRINT_ROW)]


def row_to(s: Dict[str, Any], r: Dict[str, Any],
           rid: str = "") -> List[str]:
    """The destinations (ids) a notification goes to: its own list, or
    for settings from before (push on, email on): every push destination
    when push is on, every email account when email is on, and the
    webhooks (every notification). By dest_group: MQTT is one of those."""
    if r.get("to") is not None:
        return list(r["to"])
    out: List[str] = []
    for d in s.get("destinations") or []:
        kind = dest_group(d["type"])
        if (kind == "push" and r.get("enabled")) or \
                (kind == "email" and r.get("email")) or \
                kind == "webhook":
            out.append(d["id"])
    return out


def all_to(s: Dict[str, Any]) -> List[Tuple[str, List[str]]]:
    """Every notification's destinations: (rid, ids), built-in rows by
    id, custom ones by their component name."""
    out = [(rid, row_to(s, s["rows"][rid], rid)) for rid in ROW_IDS]
    out += [(custom_rid(c["name"]), row_to(s, c))
            for c in s.get("custom") or []]
    return out


def _sync_to(s: Dict[str, Any]) -> None:
    """A notification with its own destinations: on when it has some;
    "email" when one is an email account (what older code reads)."""
    kinds = {d["id"]: dest_kind(d["type"])
             for d in s.get("destinations") or []}
    ids = set(kinds)
    for r in list(s["rows"].values()) + list(s.get("custom") or []):
        if r.get("to") is None:
            continue
        r["to"] = [x for x in r["to"] if x in ids]
        r["enabled"] = bool(r["to"])
        r["email"] = any(kinds.get(x) == "email" for x in r["to"])


def dest_in_use(s: Dict[str, Any], dest_id: str) -> bool:
    return any(dest_id in ids for _, ids in all_to(s))


def _views_to(views: List[Dict[str, Any]],
              ids: List[str]) -> List[Dict[str, Any]]:
    return [v for v in views if v["dest_id"] in ids]


def system_settings(s: Dict[str, Any]) -> Dict[str, Any]:
    """The settings as the system notifications (UNIVERSAL_ROWS) see them:
    each destination's own channel for them where one is set, else this
    printer's. s itself when none is set."""
    sysch = {k: v for k, v in (s.get("system_channels") or {}).items() if v}
    if not sysch:
        return s
    return dict(s, dest_channels=dict(s.get("dest_channels") or {}, **sysch),
                _system=True)


def changed_plugin_rows(s: Dict[str, Any], ext_id: str) -> List[str]:
    """A plugin's own notifications that aren't as they come: the texts,
    the priority or the destinations changed, not the preview's conditions (what uninstalling the plugin
    keeps, unless the user says to delete it)."""
    out = []
    for rid in (r for r, i in PLUGIN_ROWS.items() if i == ext_id):
        r = (s.get("rows") or {}).get(rid)
        if not isinstance(r, dict):
            continue
        base = dict(row_default(rid), to=None)
        if set((s.get("templates") or {}).get(rid) or ()) - {CONDITIONS} \
                or r.get("priority") != base["priority"] \
                or set(row_to(s, r, rid)) != set(row_to(s, base, rid)):
            out.append(rid)
    return out


def _rows_with(s: Dict[str, Any], env: Env, views: Any) -> List[str]:
    mine, system = views(s), views(system_settings(s))
    return [rid for rid in available_rows(env)
            if _views_to(system if rid in UNIVERSAL_ROWS else mine,
                         row_to(s, s["rows"][rid], rid))]


def push_rows(s: Dict[str, Any], env: Env) -> List[str]:
    return _rows_with(s, env, push_views)


def email_rows(s: Dict[str, Any], env: Env) -> List[str]:
    return _rows_with(s, env, email_views)


def webhook_rows(s: Dict[str, Any], env: Env) -> List[str]:
    return _rows_with(s, env, webhook_views)


def enabled_rows(s: Dict[str, Any], env: Env) -> List[str]:
    """Notifications sent to at least one destination."""
    push, email, hook = push_rows(s, env), email_rows(s, env), \
        webhook_rows(s, env)
    return [rid for rid in ROW_IDS if rid in push or rid in email
            or rid in hook]


# The component's names for the images
IMAGE_KIND = {"none": "none", "render": "render", "camera": "snapshot",
              "graphic": "spool"}


def image_kind(s: Dict[str, Any], name: str, env: Env) -> str:
    """The image a notification (by the component's name for it) sends:
    render, snapshot, spool or none."""
    key = OPTION_KEYS.get(name, name)
    if key not in TEMPLATE:
        return "none"
    t = template(s, key)
    kind = IMAGE_KIND.get(t["image"], "none")
    if kind == "snapshot" and not template_camera(s, key, env):
        return "none"
    return kind


def template_camera(s: Dict[str, Any], key: str,
                    env: Env) -> Optional[Dict[str, Any]]:
    """The camera a notification's snapshot comes from: its own, else the
    one chosen for the printer."""
    name = template(s, key)["camera"]
    if name and name in env.cameras:
        return env.cameras[name]
    return camera(s, env)


def render_options(s: Dict[str, Any], env: Env) -> Dict[str, str]:
    """The component's options, as the generated Moonraker config used to
    hold them: {} when nothing is configured. Secrets are in the URLs as
    they are (the dict never leaves the component)."""
    if not configured(s):
        return {}
    rows = enabled_rows(s, env)
    if not rows and not any(
            _views_to(dest_views(s), row_to(s, c))
            for c in s.get("custom") or []):
        return {}
    cam = camera(s, env)
    out: Dict[str, str] = {"name": s["name"]}
    if cam and cam.get("snapshot"):
        out["snapshot_url"] = cam["snapshot"]
    out["layers_complete"] = str(s["layers_complete"])
    out["console"] = s["console"]
    out["complete_objects"] = s["complete_objects"]
    out["first_layer_objects"] = s["first_layer_objects"]
    if "filament_change" in rows:
        out["filament_change_events"] = s["filament_change_events"]
    if "driver_hot" in rows:
        out["driver_temp"] = str(s["driver_temp"])
    if "bed_cooled" in rows:
        out["bed_cool_temp"] = str(s["bed_cool_temp"])
    if "reconnected" in rows:
        out["reconnect_minutes"] = str(s["reconnect_minutes"])
    if "upcoming_pause" in rows:
        out["upcoming_pause_layers"] = str(s["upcoming_pause_layers"])
    out["progress_over"] = str(s["progress_over"])
    if "status_report" in rows:
        out["report_interval"] = str(s["report_interval"])
    if "dryer_humid" in rows:
        out["dryer_humidity"] = str(s["dryer_humidity"])
    if "mmu_humid" in rows:
        out["mmu_humidity"] = str(s["mmu_humidity"])
    if "disk_full" in rows:
        out["disk_limit"] = s["disk_limit"]
    if "updates" in rows:
        for key in ROW_OPTIONS["updates"]:
            out[key] = s[key]
    tz = time_zone(s)
    if tz:
        out["timezone"] = tz
    if s["time_left"]:
        out["time_left"] = s["time_left"]
    out["external_gcode"] = "true" if s.get("external_gcode", True) \
        else "false"
    if any(r in rows for r in SPOOLMAN_ROWS) and (env.spoolman_url
                                                  or env.own_spools):
        if env.spoolman_url:
            out["spoolman_url"] = env.spoolman_url
        out["filament_low_percent"] = str(s["filament_low_percent"])
        out["filament_low_grams"] = str(s["filament_low_grams"])
        out["filament_unknown"] = "true" if s["filament_unknown"] else "false"
    pv, ev, wv = push_views(s), email_views(s), webhook_views(s)
    # Links in the text: email and Telegram have no buttons
    text_links = ev or any(v["provider"] in (
        "gotify", "telegram", "discord", "discord_dm",
        *services.TEXT_LINKS) for v in pv)
    if text_links and s["printer_url"] and is_app_url(s["printer_url"]):
        out["web_ui_url"] = s["printer_url"]
        out["web_ui_label"] = app_button(s, env)
    elif text_links and s["printer_url"] and not no_ui(s, env):
        out["web_ui_url"] = printer_root(s, env) + "/"
    live = live_link(s, env) if text_links else ""
    if live:
        out["camera_url"] = live
    if env.error_index_url:
        out["error_index_url"] = env.error_index_url
    if text_links:
        # The buttons as links in the text: the slots, and the fault
        # button with how it goes in (component._links)
        slots = [x for x in (button(s, b, env, i) for i, b in enumerate(
            (s.get("buttons") or DEFAULT_BUTTONS)["slots"])) if x]
        f = button(s, (s.get("buttons") or DEFAULT_BUTTONS).get("fault")
                   or {}, env, "fault")
        out["buttons"] = json.dumps({
            "slots": [list(x) for x in slots],
            "fault": list(f) if f else None}, ensure_ascii=False)
    for key in TEMPLATE_KEYS:
        cam = template_camera(s, key, env)
        if cam and cam.get("snapshot") and template(s, key)["camera"]:
            out[f"snapshot_url_{key}"] = cam["snapshot"]

    # Each destination is a line of its own ("<image>, <url>"), push
    # destinations in the same order at every priority; <key>_names: their
    # names, line for line (a template can pick by name)
    to: List[str] = []
    # The system notifications: each destination's own channel for them,
    # where one is set (else this printer's)
    ss = system_settings(s)
    mine = (pv, ev, wv)
    system = (push_views(ss), email_views(ss), webhook_views(ss)) \
        if ss is not s else mine
    cur = [mine]

    def push(rid: str, prio: str, kind: str) -> str:
        return "\n".join(
            f"{'none' if v['provider'] in ('gotify', 'bark', 'sms') else kind}, "
            f"{row_url(v, rid, prio, env)}" for v in _views_to(cur[0][0], to))

    def push_urls(rid: str, prio: str) -> str:
        return "\n".join(row_url(v, rid, prio, env)
                         for v in _views_to(cur[0][0], to))

    def mail(kind: str) -> str:
        return "\n".join(f"{kind}, {email_url(v)}"
                         for v in _views_to(cur[0][1], to))

    def hook(kind: str, name: str) -> str:
        return "\n".join(f"{kind}, {webhook_url(v, name, env)}"
                         for v in _views_to(cur[0][2], to))

    def names(views: List[Dict[str, Any]]) -> str:
        return "\n".join(v["dest_name"] for v in _views_to(views, to))

    def put(name: str, value: str, views: List[Dict[str, Any]]) -> None:
        if value:
            out[name] = value
            out[option_key(name, "names")] = names(views)
    push_on, email_on, hook_on = push_rows(s, env), email_rows(s, env), \
        webhook_rows(s, env)
    # Custom notifications: like a row
    for c in s.get("custom") or []:
        rid = custom_rid(c["name"])
        kind = IMAGE_KIND[c["image"]]
        if kind == "snapshot" and not (
                env.cameras.get(c["camera"]) or camera(s, env) or {}
        ).get("snapshot"):
            kind = "none"
        if c["camera"] and (env.cameras.get(c["camera"]) or {}).get(
                "snapshot"):
            out[f"snapshot_url_{rid}"] = env.cameras[c["camera"]]["snapshot"]
        to[:] = row_to(s, c)
        if _views_to(pv, to):
            put(rid, push(rid, c["priority"], kind), pv)
            for p in PRIORITIES:
                if p != c["priority"]:
                    out[f"{rid}@{p}"] = push_urls(rid, p)
        put(option_key(rid, "email"), mail(kind), ev)
        put(option_key(rid, "webhook"), hook(kind, rid), wv)
    for rid in rows:
        # Before anything is made for the row (a branch below may be done
        # with it early)
        cur[0] = system if rid in UNIVERSAL_ROWS else mine
        kind = image_kind(s, rid, env)
        to[:] = row_to(s, s["rows"][rid], rid)
        if rid == "progress":
            # The component has a row per mark, and one for the message
            # that is updated: a destination is in one or the other
            live = [v for v in pv if ONE_MESSAGE and s["progress_update"]
                    and v["provider"] in UPDATE_PROVIDERS]
            others = [v for v in pv if v not in live]
            if rid in push_on and _views_to(live, to):
                prio = s["rows"][rid]["priority"]
                cur[0] = (live, ev, wv)
                put(PROGRESS_LIVE, push(rid, prio, kind), live)
                for pr in PRIORITIES:
                    if pr != prio:
                        out[f"{PROGRESS_LIVE}@{pr}"] = push_urls(rid, pr)
            cur[0] = (others, ev, wv)
            for m in progress_marks(s):
                name = PROGRESS_ROWS[m]
                if rid in push_on:
                    prio = s["rows"][rid]["priority"]
                    put(name, push(rid, prio, kind), others)
                    for pr in PRIORITIES:
                        if pr != prio:
                            out[f"{name}@{pr}"] = push_urls(rid, pr)
                if rid in email_on:
                    put(f"{name}_email", mail(kind), ev)
                if rid in hook_on:
                    put(f"{name}_webhook", hook(kind, name), wv)
            continue
        if rid == "macro":
            # One set of destinations per priority: a RESPOND PREFIX=notify
            # line may name its own; the row's priority is the default
            out["macro_priority"] = s["rows"][rid]["priority"]
            for p in PRIORITIES:
                name = f"macro_{p}"
                if rid in push_on:
                    put(name, push(rid, p, kind), pv)
                if rid in email_on:
                    put(f"{name}_email", mail(kind), ev)
                if rid in hook_on:
                    put(f"{name}_webhook", hook(kind, "macro"), wv)
            continue
        if rid == "reconnected":
            # Connection lost goes one step above this
            out["reconnected_priority"] = s["rows"][rid]["priority"]
        if rid in push_on:
            prio = s["rows"][rid]["priority"]
            put(rid, push(rid, prio, kind), cur[0][0])
            # A template may set its own priority ({% set priority =
            # "max" %}): the row's push addresses at each other priority
            for p in PRIORITIES:
                if p != prio:
                    out[f"{rid}@{p}"] = push_urls(rid, p)
        if rid in email_on:
            put(f"{rid}_email", mail(kind), cur[0][1])
        if rid in hook_on:
            put(f"{rid}_webhook", hook(kind, rid), cur[0][2])
    return out


def time_zone(s: Dict[str, Any]) -> str:
    """The time zone ETAs are given in."""
    return s["browser_timezone"] if s["timezone"] in ("", "browser") \
        else s["timezone"]


def hook_values(s: Dict[str, Any], env: Env) -> Dict[str, int]:
    """What the Klipper print hooks do, per event: 0 nothing, 1 report, 2
    lift the toolhead for the snapshot and report (SET_GCODE_VARIABLE on
    _PUSHRAKER_HOOKS; see harnesses/moonraker/pushraker.cfg)."""
    rows = enabled_rows(s, env) if configured(s) else []

    def value(rid: Optional[str]) -> int:
        if not rid or rid not in rows:
            return 0
        return 2 if image_kind(s, rid, env) == "snapshot" else 1
    return {"complete": value("complete"),
            "cancelled": value("cancelled"),
            # A cancel after a fault: the error row, else the cancel row
            "fault": value("error" if "error" in rows else "cancelled")}


# ---- lookups the page asks for at save time ------------------------------

# What a lookup that failed says (kept in English in "lookup_failed")
LOOKUP_TEXTS = (
    "srv.set.lookup.telegram_token", "srv.set.lookup.telegram_lost",
    "srv.set.lookup.telegram_start", "srv.set.lookup.discord_owner",
    "srv.set.lookup.discord_server")


def lookup_text(stored: str) -> str:
    """A stored lookup's error in Pushraker's language; one that isn't
    known (or came in the service's own words) as it is."""
    if i18n.language() != i18n.ENGLISH:
        for key in LOOKUP_TEXTS:
            m = re.fullmatch(re.sub(
                r"\\\{(\w+)\\\}", r"(?P<\1>.*)",
                re.escape(i18n.t(key, i18n.ENGLISH))), stored, re.S)
            if m:
                return i18n.t(key, **m.groupdict())
    return stored


def telegram_find_chat(s: Dict[str, Any]) -> str:
    """Fill in an empty Telegram chat ID from the bot's recent messages:
    the chat of the latest message sent to the bot (a private chat, or a
    group the bot was added to). Telegram keeps them for 24 hours. Returns
    a line for the user, "" when nothing was looked up."""
    if not s["push_enabled"] or s["provider"] != "telegram" or \
            s["telegram_chat"] or not s["secret"]:
        return ""
    url = f"{TELEGRAM_API}{s['secret']}/getUpdates"
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code in (401, 404):
            raise ConfigError(i18n.t("srv.set.lookup.telegram_token"))
        raise ConfigError(i18n.t("srv.set.lookup.telegram_lost", why=e))
    except Exception as e:
        raise ConfigError(i18n.t("srv.set.lookup.telegram_lost", why=e))
    chat = None
    for upd in data.get("result") or []:
        msg = (upd.get("message") or upd.get("my_chat_member")
               or upd.get("channel_post") or {})
        chat = msg.get("chat") or chat
    if not chat or "id" not in chat:
        raise ConfigError(i18n.t("srv.set.lookup.telegram_start"))
    s["telegram_chat"] = str(chat["id"])
    name = chat.get("title") or " ".join(
        x for x in (chat.get("first_name"), chat.get("last_name")) if x) \
        or chat.get("username") or ""
    return i18n.t("srv.set.lookup.telegram_found", name=name,
                  id=s["telegram_chat"])


def discord_find_user(s: Dict[str, Any]) -> str:
    """Discord DM: check the bot token and send to the bot's owner (the
    person who made it in the Developer Portal) unless a user ID is set.
    The bot must share a server with that user."""
    if not s["push_enabled"] or s["provider"] != "discord_dm" or \
            not s["secret"]:
        return ""
    from . import discord as d
    app, why = d.bot_info(s["secret"])
    if app is None:
        if s["discord_user"] and why != i18n.t("srv.set.discord.refused"):
            # Discord didn't answer, or not as usual: nothing learned
            # about a destination that may well work
            return ""
        raise ConfigError(i18n.t("srv.set.lookup.discord_token", why=why))
    line = ""
    if not s["discord_user"]:
        s["discord_user"] = d.owner_id(app)
        if not s["discord_user"]:
            raise ConfigError(i18n.t("srv.set.lookup.discord_owner"))
        line = i18n.t("srv.set.lookup.discord_found", name=(
            app.get("owner") or {}).get("username") or s["discord_user"])
    if d.bot_servers(s["secret"]) == 0:
        raise ConfigError(i18n.t("srv.set.lookup.discord_server",
                                 address=d.invite_url(app["id"])))
    return line


def dest_lookups(s: Dict[str, Any]) -> Dict[str, Tuple[str, str]]:
    """What the page can't fill in, for each destination that's on: the
    Telegram chat, the Discord bot's owner. {destination's id: (what was
    found, a line for its page that says whose it is)}."""
    lines: Dict[str, Tuple[str, str]] = {}
    for d in s.get("destinations") or []:
        # (one whose lookup failed before: tried again)
        if not d["enabled"] or d["type"] not in LOOKED_UP or (
                d.get("problem") and not d.get("lookup_failed")
                and d["problem_field"] != "system_channels"):
            continue
        field = CHANNEL_FIELD[d["type"]]
        v = view(s, {k: x for k, x in d.items() if k not in PROBLEM_KEYS})
        had = str(v.get(field) or "")
        theirs = d.get("problem_field") == "system_channels"
        try:
            line = telegram_find_chat(v) or discord_find_user(v)
        except ConfigError as e:
            # Saved as it is, marked, and looked up again before each
            # notification until found
            _mark(d, str(e), getattr(e, "field", "") or field,
                  missing=not had and not theirs)
            # (kept in English, said in the language of the moment)
            d["lookup_failed"] = i18n.in_english(e)
            continue
        d["lookup_failed"] = ""
        if not theirs:
            left = [p for p in d.get("problems") or []
                    if p["field"] == "system_channels"]
            _unmark(d)
            for p in left:
                _mark(d, p["message"], p["field"])
        if not had:
            # (what was found; one of this printer's own stays its own)
            d[field] = v[field]
            # ...kept as this printer's own: the destination is shared, and
            # the next printer's save doesn't have it
            if v[field]:
                s["dest_channels"] = dict(s.get("dest_channels") or {},
                                          **{d["id"]: v[field]})
        if line:
            lines[d["id"]] = (str(v[field] or ""), line)
    return lines


# ---- what the page sees ---------------------------------------------------

def summary(s: Dict[str, Any], env: Optional[Env] = None) -> str:
    """One line: what's on."""
    if stored_error(s, env):
        return i18n.t("srv.set.summary.problem")
    if not s["enabled"]:
        return i18n.t("srv.set.summary.off")
    on = [v["dest_name"] for v in push_views(s) + email_views(s)
          + webhook_views(s)]
    return i18n.t("srv.set.summary.on",
                  destinations=", ".join(on)) if on \
        else i18n.t("srv.set.summary.not_set_up")


def _plugin_name(ext_id: str) -> str:
    from . import extensions
    return str((extensions.REGISTRY.manifest(ext_id) or {}).get("name")
               or ext_id)


def public_view(s: Dict[str, Any], env: Env, busy: bool,
                version: str) -> Dict[str, Any]:
    """The settings for the page: secrets blanked (has_<secret> says
    whether one is stored), plus what the page needs to know about the
    printer."""
    out = shown(s)
    out["meta"] = {
        "version": version,
        "one_message": ONE_MESSAGE,
        # A stock notification's own settings, for its file (Export)
        "row_options": {k: list(v) for k, v in ROW_OPTIONS.items()},
        "rows": [{"id": r[0], "label": row_label(r[0]), "icon": r[2],
                  "image": r[5], "group": r[6],
                  "plugin": PLUGIN_ROWS.get(r[0], ""),
                  # (its place among that plugin's)
                  "plugin_at": list(PLUGIN_ROWS).index(r[0])
                  if r[0] in PLUGIN_ROWS else 0,
                  # A new install's push, priority and email (the
                  # editor's Reset)
                  "default": {"enabled": r[3], "priority": r[4],
                              "email": r[7]},
                  "available": r[0] not in env.rows_unavailable
                  and r[0] not in env.rows_missing,
                  # Left off the page when the hardware isn't there, or
                  # when the printer can't produce it and it is off: one
                  # turned on in pushraker.conf shows
                  "hidden": r[0] in env.rows_missing
                  or (r[0] in env.rows_unavailable
                      and not s["rows"][r[0]]["enabled"]
                      and not s["rows"][r[0]]["email"])}
                 for r in ROWS],
        # (their headings there)
        "plugin_names": {i: _plugin_name(i)
                         for i in set(PLUGIN_ROWS.values())},
        "email_presets": EMAIL_PRESETS,
        "spoolman": bool(env.spoolman_url),
        # ...or the printer's own data: what the two notifications need
        "spool_notes": env.spool_notes,
        # Where the Spoolman button opens (the page warns of a local one)
        "spoolman_link": spoolman_link(s, env),
        "preprint": env.preprint,
        "picture_light": env.picture_light,
        "mmu": env.mmu,
        # Mute this print has a page to open; Mute error codes: this
        # printer's faults have codes (an example of one)
        "mute_button": bool(getattr(env, "mute_url", "")),
        # The notifications whose third button is Mute this print by default
        "mute_rows": [k for k in TEMPLATE_KEYS if mutes_row(k) and not (
            env.spoolman_url and about_spools(k))],
        "fault_code": str((getattr(env, "fault_codes", None) or {})
                          .get("example") or ""),
        "progress_marks": list(PROGRESS_MARKS),
        "time_methods": env.time_methods,
        "time_default": env.time_default,
        "time_note": env.time_note,
        # The language of the default texts below: said again when the
        # page saves, as it may have changed meanwhile (the request's: a
        # page opened in another language has its texts too)
        "texts_language": i18n.saying(),
        "templates": [{"key": t[0], "row": t[1], "label": row_label(t[0]),
                       "images": list(t[4]),
                       "default": template_default(t[0], i18n.saying())}
                      for t in TEMPLATES],
        "title_max": TITLE_MAX, "contents_max": CONTENTS_MAX,
        "custom_default": CUSTOM_DEFAULT, "custom_max": CUSTOM_MAX,
        "custom_examples": examples.examples(
            env.chamber, "print_failure" not in env.rows_missing),
        # A new install's (the Stock notifications tab's guide card)
        "filament_default": {k: defaults()[k] for k in (
            "filament_low_percent", "filament_low_grams", "filament_unknown")},
        "backup": backup_targets(s),
        "priorities": PRIORITIES,
        "providers": PROVIDERS,
        "dest_types": dest_types(),
        "dnd_max": DND_PAGE_MAX,
        "dest_defaults": dict(DEST_DEFAULTS, **{k: "" for k in SECRET_FIELDS}),
        "max_destinations": MAX_DESTINATIONS,
        "channel_labels": {
            "ntfy": i18n.t("srv.set.channel.topic"),
            "telegram": i18n.t("srv.set.channel.chat"),
            "discord_dm": i18n.t("srv.set.channel.user"),
            "email": i18n.t("srv.set.channel.recipients"),
            **services.channel_labels()},
        "services": services.describe(),
        "reminders": {"max": maintenance.MAX,
                      "name_max": maintenance.NAME_MAX,
                      "every_max": maintenance.EVERY_MAX},
        "cameras": {name: {"snapshot": bool(c.get("snapshot")),
                           "stream": bool(c.get("stream"))}
                    for name, c in env.cameras.items()},
        "busy": busy,
        "default_name": env.name,
        "stored_error": stored_error(s, env),
        "stored_problem": stored_problem(s, env),
        "summary": summary(s, env),
    }
    return out
