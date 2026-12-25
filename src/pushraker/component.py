# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# Push Notifications — print, progress and fault notifications with images,
# sent through Apprise (ntfy, Pushover, Telegram, Discord, a webhook, email).
#
# Sources:
#  * Moonraker job events: started, paused, resumed, error (and complete /
#    cancelled as a fallback when the print hooks did not report them).
#  * The Klipper print hooks (`_PUSHRAKER_PRINT_END`, `_PUSHRAKER_CANCEL_PRINT`), via
#    the `pushraker` remote method (`push_notification` in 0.1), so complete/cancelled snapshots
#    are taken before the printer parks.
#  * Snapmaker's exception manager: coded faults and warnings, including
#    those that never reach print_stats (Klipper shutdowns, idle faults).
#  * print_stats layer info and file progress: first layer and milestones.
#  * Power-loss recovery data after boot.
#
# Images are fetched before sending; when the camera or the thumbnail is not
# available, the notification is sent without the image. A send that the
# server answers with an error (or that can't connect) is retried after 6, 10,
# 14 and 30 s (five attempts, the last a minute after the first); the last
# retry is without the image. A wrong password or token isn't retried. Fault codes use Snapmaker's
# format LLLL-IIII-XXXX-CCCC (level-id-index-code).
#
# Settings normally come from pushraker.conf (the settings page writes it).
# The older form, still read: the section itself carries the notifications.
# Each notification can go to a push service (`<notification>: ...`) and/or email
# (`<notification>_email: ...`) and/or a webhook (`<notification>_webhook:
# ...`), each `<render|snapshot|spool|none>, <apprise url>`;
# notifications that are not listed are disabled. Each destination is sent
# and retried on its own. Emails, Telegram and Discord get the links (Web UI, Live
# Camera, Error Index) in the text, since they have no buttons:
#
#   [pushraker]
#   settings: options
#   name: U1
#   snapshot_url: http://127.0.0.1/webcam/snapshot.jpg
#   layers_complete: 2               # first-layer row: after layer 1, 2 or 3
#   timezone: Europe/Athens         # for ETA clock times (printer runs UTC)
#   web_ui_url: http://u1/           # links in the text (optional)
#   camera_url: http://u1/webcam/webrtc
#   started: render, ntfys://ntfy.example.com/u1?priority=default
#   error: snapshot, ntfys://ntfy.example.com/u1?priority=max
#   error_email: snapshot, mailtos://user:pass@smtp.example.com:587?...
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import asyncio
import base64
import hmac
import secrets
import collections
import datetime
import html
import http
import inspect
import functools
import math
import hashlib
import contextlib
import contextvars
import json
import logging
import os
import re
import shutil
import tempfile
import concurrent.futures
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
from typing import (
    TYPE_CHECKING, Any, AsyncIterator, Awaitable, Callable, Deque, Dict, FrozenSet,
    Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple, Union
)

import apprise

# Apprise's services loaded as they're used, not all 200 at once (about
# 20 MB less; before ntfy.py and discord.py below, which register with it)
from . import applite
applite.install()

from . import mmu as mmumod
from . import mute as mutemod
from . import whichprint
from . import resources

try:
    from . import images
except Exception as e:      # no Pillow: Spoolman notifications without images
    logging.warning("[pushraker] spool images unavailable: %s", e)
    images = None  # type: ignore

try:
    from . import email_html
except Exception as e:
    logging.warning("[pushraker] HTML email unavailable: %s", e)
    email_html = None  # type: ignore

try:
    # Registers pntfy://: ntfy with access tokens for an Apprise without
    # (1.2.0, the Creality Hi's)
    from . import ntfy
except Exception as e:
    logging.warning("[pushraker] own ntfy sender unavailable: %s", e)
    ntfy = None  # type: ignore

try:
    # Registers the discordwh:// and discorddm:// Apprise plugins
    from . import discord
except Exception as e:
    logging.warning("[pushraker] Discord unavailable: %s", e)
    discord = None  # type: ignore

from . import answers

try:
    # Registers psvc://: Slack, Matrix, Signal...
    from . import servicesend  # noqa: F401
except Exception as e:
    logging.warning("[pushraker] Slack, Matrix and others unavailable: %s", e)

try:
    from . import progressmsg
except Exception as e:
    logging.warning("[pushraker] Progress can't update itself: %s", e)
    progressmsg = None  # type: ignore

from . import compat
from . import services
from . import diagsend
from . import door
from . import i18n
from . import livepage
from . import debuglog
from . import discover
from . import rtsplive
from . import dryers
from . import webpage
from . import thumbs
from . import gmeta
from . import jobfile
from . import lights
from . import preprint
from . import macros
from . import sidebar
from . import updates as updmod
from . import selfupdate
from .compat import JobEvent
from . import settings as cfgmod
from . import values as pvalues
from . import bootguard, extensions, lowprio, maintenance, printers
# (load_component: Moonraker's file for Pushraker imports it from here)
from .start import (  # noqa: F401
    PAGE_ENDPOINT, PAGE_SHORT, PAUSED_PAGE, Paused, load_component)
from . import history as histmod
from . import templating as tp
from . import engine as jj
from . import defaults as dflt
from . import __version__

if TYPE_CHECKING:
    from moonraker.confighelper import ConfigHelper
    from moonraker.components.klippy_apis import KlippyAPI as APIComp

# The printer's own fault event (a harness's manifest names it); listened
# for from the start, it simply never fires on a printer without one
REMOTE_METHOD = "pushraker"
# Camera servers Moonraker doesn't know (the tests swap it)
FIND_CAMERAS = discover.discover
FIND_WEB_PAGES = discover.web_pages
PROBE_IMAGE = discover.probe
# Maintenance reminders (maintenance.py): how often the print time is
# looked at, and a sample one for the previews
MAINT_EVERY = 60.
# (after a print ends: its own notification goes first)
MAINT_SETTLE = 5.
# A Maintenance due that couldn't be sent: tried again, less and less often
MAINT_RETRY = (3600., 86400.)
# Jobs asked for at a time from the printer's job history, and how often
MAINT_JOBS, MAINT_PAGES = 50, 40
# Moonraker webcam services that show a web page, not a picture
NO_PICTURE_SERVICES = ("iframe",)
# The page as served, (what it was made from, its bytes): one copy for
# every printer, kept as UTF-8. As text its few emoji make every character take
# four bytes (600 KB of page: 2.4 MB, and standalone once per printer)
_PAGE: Optional[Tuple[Tuple[Any, ...], bytes]] = None
# The 0.1 name, still answered (a Klipper macro file from 0.1 calls it)
OLD_REMOTE_METHOD = "push_notification"
MILESTONES = (25, 50, 75)
ROW_IDS = (
    "started", "preprint_done", "layer_started", "first_layer", "progress_25", "progress_50", "progress_75",
    "progress_live", "status_report",
    "paused", "file_pause", "upcoming_pause", "resumed", "object_complete",
    "complete", "cancelled", "bed_cooled",
    "calibration",
    "chamber_waiting", "chamber_reached", "chamber_fault",
    "filament_change", "mmu_change",
    "macro_min", "macro_low", "macro_default", "macro_high", "macro_max",
    "error", "warning", "shutdown", "power_loss", "driver_hot",
    "filament_short", "filament_low", "spool_switch", "slot_empty",
    "printer_on", "klipper_restart", "reconnected", "pushraker_error",
    "dryer_done", "dryer_fault", "dryer_lost", "dryer_humid",
    "maintenance",
    "updates", "pushraker_update", "pushraker_hardware",
    "pushraker_diagnostics",
)
# Progress as one message that is updated (_onemsg_*): a row of its own, for
# the destinations that can. Its own steady pace, in seconds: a fortieth of
# what the services allow, and one camera picture each time. Where the light
# goes on for a picture, a new one only every LIVE_LIT
LIVE_ROW = "progress_live"
LIVE_EVERY = 300.
LIVE_LIT = 1800.
LIVE_ENDS = ("complete", "cancelled", "error")
# The end state that didn't get through: again after these seconds
LIVE_END_RETRY = (60., 300., 1800., 7200.)
# A print's record on disk is no use after this long; and how far a print's
# own clock may be off when it is told from the one before
LIVE_KEPT = 7 * 86400.
# Which print it is (_print_tick): looked at, and kept on disk, no more
# often than this (seconds)
PRINT_LOOK = 5.
PRINT_KEEP = 120.
SPOOLMAN_ROWS = ("filament_short", "filament_low", "spool_switch")
DATA_QUERY_TIMEOUT = 5.
# Time-left methods, id -> (label, help); see _left_seconds
# (their texts by key: i18n.py)
TIME_METHODS = {
    "blend": ("srv.cmp.left.blend", "srv.cmp.left.blend.tip"),
    "slicer": ("srv.cmp.left.slicer", "srv.cmp.left.slicer.tip"),
    "slicer_first_layer": ("srv.cmp.left.first_layer",
                           "srv.cmp.left.first_layer.tip"),
    "file": ("srv.cmp.left.file", "srv.cmp.left.file.tip"),
    "filament": ("srv.cmp.left.filament", "srv.cmp.left.filament.tip"),
    "m73": ("srv.cmp.left.m73", "srv.cmp.left.m73.tip"),
}
# (see _left_seconds); the printer harness may add its
# own and picks the default. KlipperScreen's blend hands over from the
# slicer's estimate to the measured pace from this far into the file
BLEND_ABOVE = 0.3
# How fast the print goes, for when its next pause comes: half trusted
# after this much of it (_pace)
PACE_TRUST = 600.
# The preview's sample print job (when none is running): a Benchy, with as
# many filaments and loaded toolheads as a token asks for
SAMPLE_FILAMENTS = [
    # name, material, vendor, colour, nozzle °C, bed °C
    ("PLA Basic White", "PLA", "Generic", "#FFFFFF", 220, 60),
    ("PETG HF Black", "PETG", "Generic", "#000000", 250, 80),
    ("TPU 95A Orange", "TPU", "Generic", "#F98C36", 230, 40),
    ("PLA Matte Grey", "PLA", "Generic", "#808080", 215, 55),
]
SAMPLE_LEFT = (24 * 60 + 3 * 60 + 12) * 60    # 1d 3h 12m remaining
SAMPLE_FILE = "3DBenchy_x40_4colour"
# The sample's job queue: name, hours, grams, meters, materials
SAMPLE_QUEUE = [("Cable_clips_x12_PETG", 0.75, 22.4, 7.32, ["PETG"]),
                ("Spool_holder_PLA", 2.2, 96.0, 32.21, ["PLA"]),
                ("Phone_stand_PLA_TPU", 1.1, 41.5, 13.87, ["PLA", "TPU"])]
# Klipper's toolheads (extruder, extruder1, ...) and the fields pushraker
# adds to them: the filament loaded, the MMU slot feeding it
RX_EXTRUDER = re.compile(r"extruder(\d*)")
# ...and its label, as the printer names the toolhead (Printer.
# toolhead_labels: "Right nozzle"; else "Toolhead 2")
EXTRUDER_ADDED = ("filament", "slot", "label")
# A camera that's RTSP only, with no FFmpeg plugin to read it
NO_FFMPEG = "srv.cmp.cam.ffmpeg"
class _Request(door.Inside):
    """A request to one of this component's own endpoints, made by
    Pushraker itself (Moonraker's WebRequest: its action and args)."""

    def __init__(self, action: str, args: Dict[str, Any]) -> None:
        self.action, self.args = action, args

    def get_action(self) -> str:
        return self.action

    def get_args(self) -> Dict[str, Any]:
        return self.args


# The memory FFmpeg needs for one picture, above the printer's floor
# (bootguard.MIN_FREE_MB): 23 MB measured on a Snapmaker U1 for a 1080p
# H.264 frame (plugins/ffmpeg), with room to spare
FFMPEG_MB = 32
# G-code files whose own metadata is kept (about 1 kB each), and how many
# of the job queue's are read for it: the rest go by Moonraker's
GMETA_KEPT, QUEUE_READ = 250, 200
# ...and what the queue's lines are made of (all of it in Moonraker's
# metadata: the file isn't read)
QUEUE_FIELDS = ("estimated_time", "filament_total", "filament_weight_total",
                "filament_type")
# extruders.<list>: every toolhead's value, as a list. Klipper's fields...
EXTRUDERS_KLIPPER = {"temperatures": "temperature", "targets": "target",
                     "powers": "power",
                     "nozzle_diameters": "nozzle_diameter"}
# ...and pushraker's (the filament loaded, the slot)
EXTRUDERS_ADDED = {"labels": ("label",),
                   "filaments": ("filament", "name"),
                   "materials": ("filament", "material"),
                   "vendors": ("filament", "vendor"),
                   "colors": ("filament", "color"),
                   "grams_left": ("filament", "grams_left"),
                   "grams_full": ("filament", "grams_full"),
                   "percent_left": ("filament", "percent_left"),
                   "slots": ("slot",)}
TITLES = {
    "started": "▶️ {name} print started",
    "preprint_done": "📐 {name} pre-print calibrations complete",
    "layer_started": "🎬 {name} first layer started",
    "first_layer": "🔍 {name} {ordinal} layer complete",
    "progress": "⏳ {name} {pct}%",
    "status_report": "⏱️ {name} status report",
    "paused": "⏸️ {name} print paused",
    "resumed": "▶️ {name} print resumed",
    "recovered": "▶️ {name} resumed after power loss",
    "object_complete": "📦 {name} object complete",
    "complete": "✅ {name} print complete",
    "cancelled": "🚫 {name} print cancelled",
    "calibration": "📐 {name} {what} complete",
    "macro": "📣 {name} {title}",
    "calibration_failed": "📐 {name} {what} failed",
    "intervention": "👋 {name} user intervention needed",
    "file_pause": "👋 {name} paused by the print job",
    "upcoming_pause": "🔜 {name} pause in {left}",
    "pause_skipped": "⚠️ {name} planned pause skipped",
    "chamber_waiting": "🌡️ {name} waiting for chamber temperature",
    "chamber_reached": "🌡️ {name} chamber temperature reached",
    "chamber_timeout": "⚠️ {name} timed out waiting for chamber "
                       "temperature, printing anyway",
    "chamber_off": "⚠️ {name} chamber heating turned off",
    "chamber_stalled": "⚠️ {name} chamber not heating",
    "chamber_fault": "⚠️ {name} chamber heater fault",
    "chamber_disconnected": "⚠️ {name} chamber heater disconnected",
    "dryer_done": "💨 {name} {where} done drying",
    "dryer_fault": "⚠️ {name} {dryer} fault",
    "dryer_lost": "🔌 {name} {dryer} not responding",
    "dryer_back": "🔌 {name} {dryer} responding again",
    "dryer_humid": "💧 {name} {where} humidity {humidity} %",
    "error": "⚠️ {name} Error: {kind}",
    "error_plain": "⚠️ {name} error",       # (no kind of its own)
    "warning": "⚠️ {name} Warning",
    "shutdown": "🛑 {name} stopped: Klipper shut down",
    "power_loss": "🔌 {name} power loss",
    "driver_hot": "🌡️ {name} driver running hot",
    "printer_on": "🟢 {name} is on",
    "reconnected": "🔗 {name} reachable again",
    "reconnected_lost": "🔗 {name} unreachable",
    "pushraker_error": "⚠️ Pushraker error",
    "klipper_restart": "🔄 {name} firmware restarted",
    "maintenance": "🔧 {name} maintenance due",
    "updates": "⬆️ {name} software updates",
    "pushraker_update": "⬆️ {what} {version} available",
    "pushraker_hardware": "🧩 {name} new supported hardware detected",
    "pushraker_diagnostics": "📦 Pushraker diagnostics ready",
    "bed_cooled": "🛏️ {name} bed cooled to {limit} °C",
    "filament_loaded": "🧵 {name} filament loaded",
    "mmu_change_started": "🔀 {name} filament change {frm} → {to}",
    "mmu_change_done": "🔀 {name} filament change done: {to}",
    "filament_loaded_unknown": "🧵 {name} unknown spool loaded",
    "filament_unloaded": "🧵 {name} filament unloaded",
    "filament_short": "🧵 {name} not enough filament",
    "filament_close": "🧵 {name} filament may be insufficient",
    "filament_unknown": "🧵 {name} filament amount unknown",
    "filament_problems": "🧵 {name} filament problems on {n} toolheads",
    "filament_low": "🧵 {name} spool running low",
    "filament_lows": "🧵 {name} {n} spools running low",
    "spool_switch": "🔄 {name} switched to backup spool",
    "slot_empty": "🧵 {name} spool in MMU ran out",
}
IMAGE_KINDS = ("render", "snapshot", "spool", "none")
# machine_state_manager.main_state values of the manual calibrations run
# from the touchscreen (klippy/extras/machine_state_manager.py); the
# calibration is complete when the state goes back to IDLE (0; PRINTING
# is 1, seen in the Moonraker log as "machine state: {...}")
# (the calibrations and their states are the printer's: printers.py)
# action_code values (same file) of the steps that wait for a person:
# MANUAL_CLEAN_EXTRUDER..3 (brush the nozzle, then tap the screen)
# (manual_clean: printers.py)
# ...and a calibration sitting at action IDLE (0) this long, with Klipper
# idle too (idle_timeout "Ready": no moves, no heat-up running), is the
# screen waiting for a tap (plate out / plate back in). Picking up and
# heating a toolhead also runs at action IDLE, for longer than this, but
# Klipper is "Printing" then, which restarts the count.
INTERVENTION_HOLD = 15.
# Filament loaded / unloaded: print_task_config.filament_exist per toolhead
# (the toolhead's sensor, or the feeder's). It can flicker while filament
# is fed, so a change is reported once it has held this long. Not during
# a print job: runouts and refills have their own notifications.
FILAMENT_CHANGE_SETTLE = 3.
FEED_PREFIX = "filament_feed "      # Snapmaker U1: left, right
# The same change from the feeder and from filament_exist: reported once
FILAMENT_CHANGE_SAME = 120.
FAULT_ROWS = ("error", "warning", "shutdown")
# While a fault is sent: (the error list's URL, the fault's own page), for
# the Error page button (_links, _at_priority)
ERROR_PAGE: "contextvars.ContextVar[Optional[Tuple[str, str]]]" = \
    contextvars.ContextVar("pushraker_error_page", default=None)
# While a notification is sent: (its row, the (kind, title, url) of its
# The Mute this print button's page and, with the running print's key,
# the address a notification sent now carries in place of it
MUTE_PAGE: "contextvars.ContextVar[Optional[Tuple[str, str]]]" = \
    contextvars.ContextVar("pushraker_mute_page", default=None)
# buttons) where its template set one ({% set button3 = "mmu" %})
NOTE_BUTTONS: "contextvars.ContextVar[Optional[Tuple[str, List[Any]]]]" = \
    contextvars.ContextVar("pushraker_note_buttons", default=None)
# While a notification is repeated (_remind_run): what it is about and which
# repeat it is; one that was dealt with, or that the next repeat overtook,
# before it could be sent isn't sent any more
REMINDER: "contextvars.ContextVar[Optional[Tuple[Dict[str, Any], int]]]" = \
    contextvars.ContextVar("pushraker_reminder", default=None)
# ...how often that is looked at, and how many times it is repeated at most
REMIND_POLL = 5.
# ...and how often a print's end or pause looks whether the fault behind
# it has been sent, before it counts as told (_tell)
TOLD_POLL = .5
REMIND_MOST = 12
# A repeat that Do not disturb or Mute this print holds back: looked at
# again this often
REMIND_HELD = 60.
# After a restart of Pushraker, the next one not sooner than this
REMIND_RESTART = 60.
# ...and forgotten when the printer couldn't be asked for this long
REMIND_LOST = 24 * 3600.
# Chamber temperature, whatever heats the chamber: a print job "waits" when,
# before its first layer, there is a chamber target and the chamber is below
# it. Targets come from any heater_generic (DragonBreath, Panda Breath,
# others; M141/M191) or Snapmaker's own chamber wait (WAIT_CHAMBER_TEMP,
# which only runs with Snapmaker's purifier connected and shows as action
# PREHEAT_CHAMBER). M191 releases a few degrees short of the target
# (DragonBreath: 5 °C), so within this of it counts as reached.
CHAMBER_ROWS = ("chamber_waiting", "chamber_reached", "chamber_fault")
CHAMBER_TOLERANCE = 5.
# Waiting with no rise of this much for this long: "not heating"
CHAMBER_STALL_RISE = 1.
CHAMBER_STALL_TIME = 600.
# A chamber wait counts once it has lasted this long: the printer's own
# wait can end within seconds (it asks for 45 °C in keep-warm mode and
# gives up at once with the lid off), and that is not worth two
# notifications. Nothing is sent about a wait that ended sooner.
CHAMBER_WAIT_MIN = 30.
# A print job whose slicer reports no layers has begun printing when its
# file is read on for this long (a wait holds the file where it is; the
# few lines of a purge before one are over sooner), with no break longer
# than CHAMBER_STILL
CHAMBER_MOVING = 20.
CHAMBER_STILL = 10.
# (the chamber sensor's name and the preheat action: printers.py)
DRAGONBREATH = "dragonbreath"
# The settings file is re-read this often for edits made by hand
SETTINGS_POLL = 20.
# Software updates: the schedule is looked at again at least this often
# (settings and the time zone may change, the clock may jump after boot)
UPDATE_WAKE = 300.
# ...and a check that comes due while printing waits this long and tries
# again (Moonraker doesn't look for updates during a print job)
UPDATE_BUSY_RETRY = 900.
# The Klipper macro holding what the print hooks do (harnesses/moonraker/pushraker.cfg).
# It keeps its name: older Pushrakers on the same printer set it too
HOOKS_MACRO = "_NTFY_HOOKS"
ORDINALS = {1: "1st", 2: "2nd", 3: "3rd"}
SNAPSHOT_TIMEOUT = 5.
SNAPSHOT_TOTAL = 10.        # seconds for a whole picture, however it trickles
SNAPSHOT_MAX = 5 * 1024 * 1024
# A pause is reported when it starts; the head moves away from the part
# afterwards, so the snapshot waits (the bed doesn't lower on a pause).
PAUSE_SNAPSHOT_DELAY = 3.
# Print resumed waits this long at most to hear whether its pause is told
PAUSE_DECIDE_WAIT = 90.
# A runout pause on a toolhead the printer can refill from a backup spool:
# Print paused says at once that it is refilling, and the error waits. The
# printer says itself when it can't (the Snapmaker U1 reports the runout as
# a fault only then: filament_switch_sensor.py, _runout_event_handler); with
# no word from it, the error goes out after this long. A whole refill
# (heating, loading, purging) was timed at 1 min 53 s
REFILL_WAIT = 150.
# ...and after this long when the printer has begun one (the toolhead map
# moved, or it says that it is refilling) and still hasn't gone on
REFILL_MOST = 600.
# A refill the printer refused this shortly before its pause was seen
REFILL_REFUSED = 10.
# A print found printing that began less than this long ago may still be
# told by its own start
STARTED_JUST = 5.
# After the printer couldn't be reached for longer than this (by the
# print's own clock), the layers and progress marks passed meanwhile
# aren't told
GAP_PAST = 60.
# multiACE (klipper/extras/ace.py): with Quad Replenish on, a runout on a
# head fed by an ACE is reloaded from another slot of the ACE (a full load
# takes ~90 s) and the print job resumes by itself: the error is held
# this long instead. Status fields read from the `ace` object; indices in
# it are 0-based, shown 1-based like multiACE's own messages.
ACE_OBJECT = "ace"
ACE_REFILL_WAIT = 180.
MACRO_PREFIX = "notify "
# RESPOND PREFIX=notify_custom MSG=pushraker.<name>: send a custom
# notification; MSG="pushraker.<name> <Jinja added at the end>"
CUSTOM_PREFIX = "notify_custom "
# RESPOND PREFIX=notify_pause MSG="<why>" (or _PUSHRAKER_PAUSE_REASON MSG=...,
# pushraker.cfg), just before a macro pauses the print job: why, for the
# Print paused notification. Used once, by a pause within this long
PAUSE_PREFIX = "notify_pause "
# The print hooks on a Moonraker without remote methods (the Creality
# Hi's): _PUSHRAKER_SEND says RESPOND PREFIX=pushraker_hook MSG="<event>"
HOOK_PREFIX = "pushraker_hook "
# The Moonraker connector (harnesses/moonraker): what the printer
# harnesses run on, on and off the printer
CONNECTOR = "moonraker"
PAUSE_REASON_WAIT = 60.
# A Klipper error ("!! ...") this recent explains a pause
PAUSE_CONSOLE_WAIT = 10.
# A runout sensor that lost its filament this recently explains a pause.
# Its state at the pause says nothing: on a printer with an MMU, sensors are
# empty in normal use (the toolhead's during a filament change, a gate's
# after its spool ran out and a backup took over, a buffer's)
RUNOUT_PAUSE_WINDOW = 30.
PAUSE_REASON_MAX = 320     # Happy Hare adds what to do
# (the pushraker. keeps a plain word from setting one off by chance)
CUSTOM_CALL = "pushraker."
RX_CUSTOM_CALL = re.compile(r"pushraker\.([A-Za-z0-9_]+)(?:\s+(.*))?",
                            re.I | re.S)
# Custom notifications' conditions are checked this often (seconds); one
# isn't sent again within CUSTOM_GAP of the last
CUSTOM_INTERVAL = 5.
CUSTOM_GAP = 60.
# One the computer was too busy to work out: looked at again after this
# long, twice as long each time in a row, up to the second
CUSTOM_BUSY = 30.
CUSTOM_BUSY_MAX = 300.
# Evaluated at an event (layer change, tool change...): sent each time it's
# true then, but not again within CUSTOM_EVENT_GAP seconds
CUSTOM_EVENT_GAP = 10.
# Which conditions have been true for their "for 3 minutes" is written to
# the disk at most this often (seconds)
HOLDS_SAVE_EVERY = 60.
# Events being evaluated at once, at most (a macro printing hundreds of
# console lines): the rest are skipped
CUSTOM_EVENT_PENDING = 20
MACRO_SEP = " || "
MACRO_LEVELS = ("min", "low", "default", "high", "max")
# Incoming webhooks: POST here with ?key=<the webhook's key>
HOOK_ENDPOINT = "/server/pushraker/hook"
# Mute this print: the page its button opens, and what the page's own
# button posts to (beside it, so the page asks for "mute_press")
MUTE_PAGE_ENDPOINT = "/server/pushraker/mute_print"
MUTE_PRESS_ENDPOINT = "/server/pushraker/mute_press"
# A picture another program sends with a notification (base64): at most this
# big, decoded
API_PICTURE_MAX = 10 * 1024 * 1024
# A picture's size once opened: a few hundred kB of PNG can hold enough
# pixels to take hundreds of MB of the printer's memory
PICTURE_PIXELS = 20 * 1000 * 1000

# Connection lost: at most one this often (minutes) unless the
# notification has its own "at most one every N minutes"
LOST_EVERY_MINUTES = 60


def _plugin_id(mod: Any) -> str:
    """A plugin module's id ("bmcu" for pushraker_ext_bmcu)."""
    name = str(getattr(mod, "__name__", "")).rsplit(".", 1)[-1]
    return name[len("pushraker_ext_"):] if \
        name.startswith("pushraker_ext_") else name



class _TooLarge(Exception):
    pass


def _rgb(raw: bytes) -> Any:
    """A picture's bytes as an RGB image (Pillow); ValueError when it has
    more pixels than a printer should hold."""
    import io
    from PIL import Image
    img = Image.open(io.BytesIO(raw))       # reads the header only
    if img.width * img.height > PICTURE_PIXELS:
        raise ValueError("the picture is too large "
                         f"({img.width} x {img.height})")
    return img.convert("RGB")
# (runout_exception_id: printers.py)
# No internet when a send needs it: wait this long at most for it to
# return. Waiting doesn't count as an attempt (nothing was delivered).
INTERNET_WAIT = 600.
# Spoolman notifications: how often to read the spools' remaining weight
# during a print. A toolhead is "may be insufficient" (orange) when it has
# enough by less than max(20 g, 5% of what it needs).
FILAMENT_POLL = 60.
# ...where the printer itself says what is left (nothing is asked for it)
OWN_SPOOLS_POLL = 15.
# ...and how far above the limit such a spool is before it can be low
# again (a share of a full one): an estimate goes up and down
OWN_SPOOLS_SLACK = .1
FILAMENT_CLOSE = 0.05
FILAMENT_CLOSE_G = 20.
RANK = {"green": 0, "orange": 1, "red": 2}
# Message length limits: (counted in characters?, limit). ntfy's is 4096
# bytes; Pushover's 1024 characters. Longer messages are split between
# toolheads, and names shortened with "…" only if one toolhead won't fit.
# Telegram's is 4096 characters after HTML escaping and the links.
# Discord's embed text is 4096 characters, after Markdown escaping and links.
BODY_LIMITS = {"pushover": (True, 1024), "ntfy": (False, 4000),
               "telegram": (True, 3500), "discord": (True, 3500),
               **services.LIMITS}
# Discord's embed colour (Apprise notification type) for each notification
NOTIFY_TYPES = {"pushraker_error": "warning",
                "complete": "success", "object_complete": "success",
                "calibration": "success", "chamber_reached": "success",
                "chamber_fault": "warning",
                "driver_hot": "warning", "error": "failure",
                "warning": "failure", "shutdown": "failure",
                "power_loss": "failure", "filament_short": "failure",
                "cancelled": "warning", "paused": "warning",
                "file_pause": "warning",
                "filament_low": "warning", "spool_switch": "warning",
                "slot_empty": "warning", "dryer_done": "success",
                "dryer_fault": "failure", "dryer_lost": "warning",
                "dryer_humid": "warning"}
# The status card's state (Discord and email) for the notifications that report one
# before Klipper shows it (the print-end hooks run while it says printing)
CARD_ROW_STATE = {"complete": "complete", "cancelled": "cancelled",
                  "error": "error", "shutdown": "error",
                  "paused": "paused", "file_pause": "paused"}
# Notifications that aren't about the printer's state get no status card
# (software updates: the last print's state and temperatures don't belong)
# Event values in minutes kept for templates written before their
# durations (seconds) replaced them: event.down_minutes (event.down),
# event.ended_minutes (event.ended_ago), a dryer's event.minutes
# (event.left), event.chamber.stalled_minutes (event.chamber.stalled)
OLD_MINUTES = ("down_minutes", "ended_minutes", "minutes")
NO_CARD_ROWS = frozenset({"maintenance", "updates", "pushraker_error", "pushraker_update",
                          "pushraker_hardware", "pushraker_diagnostics"})
# pushraker's own errors (the pushraker errors notification): the same
# error (where, why) is reported at most once in ERROR_EVERY, with how
# many times it happened since. Shared by every printer of a standalone
# pushraker: one broken ntfy server is one report, not one a printer.
ERROR_ROW = "pushraker_error"
ERROR_EVERY = 3600.
_ERRORS_SEEN: Dict[Tuple[str, str], List[float]] = {}
# A log record already reported (or about reporting): not again
REPORTED = {"pushraker_reported": True}
# Set while a pushraker errors notification is being sent (it would report
# itself), and during Send Test (the page and console already show the
# user what failed): what goes wrong there isn't reported
_NO_ERROR_REPORT: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "pushraker_no_error_report", default=False)


def hist_source(event: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """Who sent a notification, for its history entry: G-code (the
    console, a macro or the print job) or an incoming webhook (by name);
    None for Pushraker's own."""
    if not isinstance(event, dict) or not event.get("source"):
        return None
    if event.get("webhook"):
        return {"kind": "webhook", "name": str(event["source"])}
    if str(event["source"]).lower() == cfgmod.GCODE_SOURCE:
        return {"kind": "gcode"}
    return None


class ErrorLog(logging.Handler):
    """Every error pushraker logs, anticipated or not, as a pushraker
    errors notification: one handler for the process, sent by the
    component of the printer it's about (standalone: by the log line's
    printer, else the first). Errors logged from a thread are sent on the
    event loop."""

    installed: Optional["ErrorLog"] = None

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.components: List["PushNotifications"] = []
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    @classmethod
    def add(cls, comp: "PushNotifications") -> None:
        if cls.installed is None:
            cls.installed = cls()
            logging.getLogger().addHandler(cls.installed)
        # (the loop, from the start: an error first logged from a thread
        # had none to be reported on, and was dropped)
        try:
            cls.installed.loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
        cls.installed.components.append(comp)

    @classmethod
    def remove(cls, comp: "PushNotifications") -> None:
        if cls.installed is not None and comp in cls.installed.components:
            cls.installed.components.remove(comp)

    @staticmethod
    def ours(record: logging.LogRecord) -> bool:
        """pushraker's, its harnesses' and plugins' (their lines start
        "[pushraker]"), not another program's in the same process."""
        return str(record.msg).startswith("[pushraker]") or \
            record.name.startswith("pushraker")

    def component(self) -> Optional["PushNotifications"]:
        comps = [c for c in self.components if ERROR_ROW in c.rows]
        if not comps:
            return None
        try:
            from .standalone import hostlog
            name = hostlog.PRINTER.get()
        except Exception:
            name = ""
        for c in comps:
            if name and name in (c.name, (c.settings or {}).get("name")):
                return c
        return comps[0]

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if getattr(record, "pushraker_reported", False) or \
                    _NO_ERROR_REPORT.get() or not self.ours(record):
                return
            comp = self.component()
            if comp is None:
                return
            what = record.getMessage()
            if what.startswith("[pushraker] "):
                what = what[len("[pushraker] "):]
            what = what.splitlines()[0][:300] if what else "Error"
            cause = "see the log"
            if record.exc_info and record.exc_info[1] is not None:
                e = record.exc_info[1]
                cause = f"{type(e).__name__}: {e}"[:300]
            where = f"log:{record.pathname}:{record.lineno}"
            try:
                loop = asyncio.get_running_loop()
                self.loop = loop
                comp._pushraker_error(what, cause, key=where)
            except RuntimeError:
                if self.loop is not None and not self.loop.is_closed():
                    self.loop.call_soon_threadsafe(
                        comp._pushraker_error, what, cause, None, where)
        except Exception:
            pass
FILE_CAP = 30
# Emails about one print go in one thread (see _email_prepare). Faults
# join it while printing and this long after the print ended.
# After the print: still its thread (they name it)
THREAD_END_ROWS = ("started", "complete", "cancelled", "bed_cooled")
THREAD_FAULT_WINDOW = 120.
NAME_CAP_MIN = 8
PTC_FIELDS = ["extruder_map_table", "filament_spool_id", "extruders_used",
              "auto_replenish_filament", "replenish_ignore_color",
              "filament_exist", "filament_vendor", "filament_type",
              "filament_sub_type", "filament_color_rgba",
              "filament_color_multi"]
# The pre-print calibrations chosen for a job (printers that have them)
PREPRINT_FIELDS = ["auto_bed_leveling", "flow_calibrate",
                   "flow_calib_extruders", "shaper_calibrate",
                   "extruders_used"]
# The printer refills only from a toolhead with the same nozzle
# (extruders: printers.py)
NOZZLE_FIELDS = ["nozzle_diameter", "nozzle_volume_type"]
# A job that starts this far into its file is a power-loss recovery
RECOVERY_MIN_PROGRESS = 0.01
# ...and either kept its print time, or is this far in (a small file's
# start G-code alone is past 1 %)
RECOVERY_MIN_TIME = 30.
RECOVERY_SURE_PROGRESS = 0.10
# Below this file progress, time left comes from the slicer estimate rather
# than print time / progress (the first layer alone makes that ratio useless)
EARLY_PROGRESS = 0.10
SEND_RETRY_DELAYS = (6, 10, 14, 30)
# Notification history: each notification's name on the page
HIST_LABELS = {r[0]: r[1] for r in cfgmod.ROWS}
# Failures a retry can't fix: a wrong password or token
AUTH_CAUSES = ("401", "403", "530", "534", "535")
# A send with a picture the server refused for what was sent (HTTP 4xx;
# not "wait" or "try again": 408, 425, 429): the same without the picture,
# at once
RX_REFUSED = re.compile(r"4(?!08|25|29)\d\d ")
# ...and by service: Pushover answers 400 to a wrong token or user key,
# Discord 404 to a webhook that was removed
# or a webhook 404 or 410 where nothing listens
REFUSED_CAUSES = {"pushover": ("400",), "discord": ("404",),
                  "webhook": ("404", "410")}
# Failures that may only mean there's no internet: the attempt is taken
# again once the internet is back, not counted (INTERNET_WAIT at most)
UNREACHABLE_CAUSES = ("timed out", "server not found", "connection refused",
                      "could not connect")
# Asked to tell whether there is internet: any one answering is enough
INTERNET_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))
INTERNET_POLL = 15.
# ntfy timestamps messages to the second and its app orders by that time:
# two sends this far apart can't share a second and swap places
SEND_GAP = {"ntfy": 2.}   # seconds before each retry of a failed send
# Within one service (services never wait on each other), faults go ahead of
# everything else, and these status notifications are dropped if they could
# not be sent this long after they happened (e.g. a long outage): a 25%
# notification an hour late is noise. Faults and complete never expire.
URGENT_ROWS = ("error", "warning", "shutdown", "power_loss",
               "chamber_fault", "dryer_fault")
EXPIRING_ROWS = ("started", "preprint_done", "layer_started", "first_layer",
                 "status_report", "upcoming_pause", "progress_25",
                 "progress_50", "progress_75", "object_complete",
                 "chamber_waiting", "chamber_reached", "filament_change",
                 "mmu_change")
STATUS_EXPIRY = 300.
# Spoolman usage counts as tracked once spools lost this much; if nothing
# was used by this far into the file, it isn't tracked and the filament
# checks during the print job are skipped (the one at the start still runs)
USAGE_MIN_G = 0.5
USAGE_GRACE = 0.05
# Wait this long for the server's answer (Apprise default: 4 s), so a slow
# upload that the server accepted is not counted as failed and sent twice.
SEND_READ_TIMEOUT = 60.
# Driver running hot warns again once they've cooled this far below the
# limit (°C)
DRIVER_COOL = 10.
# Apprise's default (4 s) is short for a slow or relayed connection
SEND_CONNECT_TIMEOUT = 10.
# One send to one server, at the very most: a server that sends a byte now
# and then never trips the two above, and its destination's later
# notifications, faults too, would wait behind it for ever
SEND_LIMIT = SEND_CONNECT_TIMEOUT + SEND_READ_TIMEOUT + 30.
# A notification that doesn't expire (EXPIRING_ROWS) and couldn't be sent
# (its destination restarting, its name not found): tried again this often
# for this long after it happened, whatever the cause but a wrong password.
# Faults go ahead of it meanwhile
SEND_LATER_EVERY = 60.
SEND_LATER_FOR = INTERNET_WAIT
# Whoever waits for a send (to send the next thing, to note that it went
# out) waits until one destination has it, and this much longer for the
# others: never for one that is slow or is being tried again
SEND_TOGETHER = 1.
# A destination that is down for hours: at most this many notifications
# wait for it (ChannelGate.crowded), and only the first few with their
# pictures, which are in the temp folder, the memory of many printers
LINE_MOST = 50
LINE_PICTURES = 5
# ...and at one that takes them, where a burst only waits its turn
# (SEND_GAP)
BURST_PICTURES = 20
# The cause of a notification that "at most one every" dropped while it
# waited (_stale): not one that failed
LIMITED = "at most one every"
# (power_loss_env_paths: printers.py)
PL_WAIT_TIME = 60.
BOOT_WINDOW = 600.
# Seconds between tries at a harness or plugin that couldn't be downloaded
EXT_RETRY = (60, 120, 300, 600, 1800, 3600, 3600, 3600)
EXT_WAIT = 10.      # seconds Klipper ready waits for their download, at most
# A harness or plugin that arrived during a print waits for its end: looked
# for this often, twice in a row without a print
REPICK_POLL = 15.
# After the print hook: when to look whether the print job is still
# reading its file (seconds between looks), and how far on counts (bytes)
HOOK_RECHECK = (10., 20., 60.)
HOOK_READ_ON = 4096
HOOK_RATE = 6       # notifications a minute from one incoming webhook
# Printer on: Klipper's first ready this long after boot at most counts as
# the printer being switched on (BOOT_WINDOW); the boot's ID makes it once
# per boot, also when Moonraker restarts soon after (the tests swap both)
UPTIME_PATH = "/proc/uptime"
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
# After boot the camera service may still be starting: the power-loss
# snapshot is retried this long before sending without it.
PL_CAMERA_WAIT = 45.
PL_CAMERA_POLL = 5.

FaultKey = Tuple[Any, ...]
GCODE_EXTS = (".gcode", ".gco", ".g")
# The X and Y (on a delta A, B, C) stepper drivers report their own
# temperature (TMC2240 and TMC5160 ADC);
# the alert goes once per print job, and again after a pause (so a print
# job paused for the heat and resumed can warn a second time)
# (drivers: printers.py, found from the object list)
DRIVER_HOT_DEFAULT = 105
# Bed cooled: the bed is looked at this often after a print ends, for at
# most this long (a bed held hot by hand never sends)
BED_COOL_DEFAULT = 40
BED_COOL_POLL = 15.
BED_COOL_MAX = 3 * 3600.
# Print-by-object (Orca "print_sequence = by object"): the slicer's config
# block at the end of the file says so, and its EXCLUDE_OBJECT markers tell
# Klipper which object is being printed. Layer numbers run on across the
# objects, so an object's own layer is counted from the layer it began on.
CONFIG_TAIL = 256 * 1024
# The file's pauses and M73 markers (jobfile.py). A pause is told from a
# person's by virtual_sdcard.file_position, which is at most PAUSE_WINDOW
# past it.
PAUSE_WINDOW = 2048
# A template that names job.pauses: the file is searched for them
RX_NEEDS_PAUSES = re.compile(r"pauses?\d*")
# How long a notification waits for a search still running (seconds): one
# at the start of a print with a very large file goes out without its
# pauses. A pause waits longer: whether it was planned decides its text.
JOB_FILE_WAIT = 5.
JOB_FILE_PAUSED = 60.
# The light for Print complete's picture goes on this long before the end
# (seconds), and off again when the print goes on longer than that by far
LIGHT_AHEAD = 30.
LIGHT_AHEAD_MAX = 180.
# Macros to bring up to date, with the printer printing: looked at again
# this often
MACROS_EVERY = 3600.
# After Pushraker restarted Klipper for new macros: how often, and how long,
# to look whether it started with them...
MACROS_START = (2., 120.)
# ...and how often until it has, when it restarts later
MACROS_WATCH = 60.
# Whether a camera's name is the printer's: a picture waits this long for DNS
HOST_WAIT = 1.
# An update that waited for a print's end: Moonraker restarts once nothing is
# being sent any more, after this long at most (the retries take a minute)
SENDS_WAIT = 180.
SENDS_POLL = 1.
RX_BY_OBJECT = re.compile(rb"^; *print_sequence *= *by object *$", re.M)
# When the file was sliced, from its header: "; generated by OrcaSlicer
# 2.3.0 on 2025-03-20 at 15:39:31" (PrusaSlicer adds UTC)
RX_SLICED = re.compile(rb"^; *generated by .*? on (\d{4}-\d{2}-\d{2}) at "
                       rb"(\d{1,2}:\d{2}(?::\d{2})?)( UTC)?", re.M | re.I)
HEADER_HEAD = 16384
RX_OBJECT_NAME = re.compile(r"^(.*?)_id_(\d+)_copy_(\d+)$")


# A notification's text, or what works it out when it is needed
Text = Union[str, Callable[[], str]]


def built(text: Text) -> str:
    return text() if callable(text) else text


def uptime_text(seconds: float) -> str:
    """How long ago the printer booted: "45 s", "2 min 5 s"."""
    t = max(0, int(seconds))
    return f"{t // 60} min {t % 60} s" if t >= 60 else f"{t} s"


# An MMU's web panel is looked for at Klipper's ready, then after each of
# these waits (seconds) until it answers
MMU_LOOKS = (0, 20, 60, 180)


def cam_shown(url: str) -> str:
    """A camera's address for the log: without its query (a token) or
    its user name and password (rtsp://user:pass@host)."""
    u = str(url or "")
    if u.lower().startswith(("rtsp://", "rtsps://")):
        # (an RTSP camera's password may be in its path too: only where
        # it is, by the camera bridge's own rule)
        return rtsplive.shown(u)
    # (up to the last @ before the query: a password may hold @, / or #)
    u = re.sub(r"^([a-zA-Z][\w+.-]*://)[^?\s]*@", r"\1…@", u)
    return u.split("?", 1)[0] + ("?…" if "?" in u else "")


def shown(filename: str) -> str:
    """File name as shown to people: without the G-code extension (Klipper
    only prints .gcode, .gco and .g files; Bambu Lab prints .gcode.3mf)."""
    low = filename.lower()
    if low.endswith(".gcode.3mf") and len(filename) > 10:
        return filename[:-10]
    for ext in GCODE_EXTS:
        if low.endswith(ext) and len(filename) > len(ext):
            return filename[:-len(ext)]
    return filename


def format_code(ex: Dict[str, Any]) -> str:
    # A printer's own way of writing its codes (Bambu's HMS_0300_0100_...)
    if ex.get("display"):
        return str(ex["display"])
    try:
        return "%04d-%04d-%04d-%04d" % (
            int(ex["level"]), int(ex["id"]), int(ex["index"]),
            int(ex["code"]))
    except (KeyError, TypeError, ValueError):
        return "-".join(str(ex.get(k)) for k in ("level", "id", "index",
                                                  "code"))


# Klipper's fault messages are internal ("detected noodle"). The printer's
# screen shows its own text per code, from the firmware's exception text
# file ("<id>-<index>-<code>": "<title>_<details>"); notifications use the
# same. Faults it doesn't list keep Klipper's message.
# (exception_text_paths: the harness's; set by the component once the
# printer is known)
# A printer's fault texts, by where it keeps them (its harness's
# exception_text_paths): per printer, as standalone runs several printers
# in one process
_EXCEPTION_TEXTS: Dict[Tuple[str, ...], Dict[str, str]] = {}


def exception_text(paths: Sequence[str] = ()) -> Dict[str, str]:
    key = tuple(paths)
    if key not in _EXCEPTION_TEXTS:
        texts: Dict[str, str] = {}
        for path in key:
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    texts = {str(k): str(v) for k, v in data.items()}
                    break
            except Exception as e:
                logging.info("[pushraker] no exception texts in "
                             "%s: %s", path, i18n.in_english(e))
        _EXCEPTION_TEXTS[key] = texts
    return _EXCEPTION_TEXTS[key]


# An emoji before the error code for some kinds of fault, by module id and
# code (any toolhead), going by each code's text in exception_en-GB.json.
# Codes not listed get none.
def _codes(module: int, *codes: Any) -> Set[Tuple[int, int]]:
    out: Set[Tuple[int, int]] = set()
    for c in codes:
        for n in (c if isinstance(c, range) else (c,)):
            out.add((module, n))
    return out


FAULT_EMOJI: Dict[Tuple[int, int], str] = {}
for _emoji, _set in (
    # Temperature: heating module, nozzle, heated bed, chamber
    ("🌡️", _codes(522, 15) | _codes(523, 1, 2, 3, 36) | _codes(526, 0, 1)
     | _codes(527, 0) | _codes(533, 1)),
    ("💾", _codes(531, 9)),                                # storage space
    ("☁️", _codes(531, 7, 11, 12)),                        # cloud print file
    # Calibration (vibration compensation, flow, XYZ offset, homing)
    ("📐", _codes(522, 21) | _codes(523, 9000, 9001)
     | _codes(530, range(0, 10), 18, 19, 20, 23, range(24, 29))),
    ("🍝", _codes(532, 2)),                                # spaghetti
    # Spool and filament: runout, filament info, feeder loading/unloading
    ("🧵", _codes(523, 0, 39) | _codes(525, 0, 1, 2, 3, 5, 6, 8,
                                         range(10, 16), range(30, 36), 70,
                                         90)),
    # Toolhead: swapping, picking, parking, detached, placement, Pogopin,
    # maintenance
    ("🔧", _codes(523, range(7, 36), range(37, 38), range(40, 48))
     | _codes(528, 13, 14) | _codes(530, range(13, 17))),
):
    for _k in _set:
        FAULT_EMOJI[_k] = _emoji


def fault_emoji(ex: Dict[str, Any]) -> str:
    try:
        return FAULT_EMOJI.get((int(ex.get("id")), int(ex.get("code"))), "")
    except (TypeError, ValueError):
        return ""


def describe(ex: Dict[str, Any], paths: Sequence[str] = ()) -> str:
    """Error code and the text the printer shows for it, e.g.
    "0002-0532-0000-0002: Possible Spaghetti Defect Detected" and the
    screen's advice on the next line."""
    msg = str(ex.get("message") or "").strip()
    try:
        key = "%04d-%04d-%04d" % (int(ex.get("id")), int(ex.get("index")),
                                  int(ex.get("code")))
    except (TypeError, ValueError):
        key = ""
    text = exception_text(paths).get(key, "")
    title, _, details = text.partition("_")
    emoji = fault_emoji(ex)
    code = f"{emoji} {format_code(ex)}" if emoji else format_code(ex)
    if not title.strip():
        return f"{code}: {msg}"
    return "\n".join(x for x in (f"{code}: {title.strip()}",
                                 details.strip()) if x)


class NoAnswer(Dict[str, Any]):
    """printer.* when the printer didn't answer: every value reads n/a,
    which says nothing about how things are."""


def fault_event(ex: Dict[str, Any], paths: Sequence[str] = ()
                ) -> Dict[str, Any]:
    """event.fault: a fault's parts for a template. text is what the
    notifications write (code, the screen's title and advice)."""
    try:
        key = "%04d-%04d-%04d" % (int(ex.get("id")), int(ex.get("index")),
                                  int(ex.get("code")))
    except (TypeError, ValueError):
        key = ""
    title, _, details = exception_text(paths).get(key, "").partition("_")
    return {"code": format_code(ex), "emoji": fault_emoji(ex) or None,
            "title": title.strip() or None,
            "details": details.strip() or None,
            "message": str(ex.get("message") or "").strip() or None,
            "level": ex.get("level"), "text": describe(ex, paths)}


def coded(ps: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The Snapmaker fault recorded in print_stats, if any."""
    ex = ps.get("exception") or {}
    if isinstance(ex, dict) and ex.get("code") is not None:
        return ex
    return None


def fault_key(ex: Dict[str, Any]) -> FaultKey:
    return (ex.get("id"), ex.get("index"), ex.get("code"))


# Seconds by the clock a template's render is waited for. Long: the
# render stops itself after engine.RENDER_SECONDS of the processor's
# time, and this is only for one that never gets its turn (a computer
# too busy to run it). It was 2 seconds: a Raspberry Pi Zero busy
# anonymizing a download reported its stock templates as too slow
TEMPLATE_TIMEOUT = 20.
# Renders have threads of their own: in the shared pool they queued
# behind slow work (a camera picture waited 10 seconds for, a download,
# the internet check), each of which could take a render's whole time
# and more. That is what a Pi Zero's "took longer than 2 seconds" was
RENDER_POOL = concurrent.futures.ThreadPoolExecutor(
    max_workers=2, thread_name_prefix="pushraker-render",
    initializer=lowprio.lower_this_thread)

# CodeMirror for the template editor, installed on request: the build in
# this version's codemirror/ folder on GitHub (codemirror/build.sh),
# checked against this checksum. Upgrading pushraker updates it.
CODEMIRROR = {
    "version": "6.36.8",
    "file": "pushraker-codemirror.js",
    "sha256": "dc239946479e8a3d28ee9cb914e4c0d2f7ae77f501414a232cdaa373795aad45",
    "size": 327508,
    "url": "https://raw.githubusercontent.com/noon92/pushraker/{ref}/"
           "codemirror/{file}",
    "licence_url": "https://raw.githubusercontent.com/noon92/pushraker/"
                   "{ref}/codemirror/LICENSE.txt",
    "project": "https://codemirror.net/",
}
CODEMIRROR_TIMEOUT = 60.


def cm_refs(version: str) -> List[str]:
    """Where on GitHub this version's CodeMirror build is: its release tag
    (a test build, 0.4.3+test2, uses its release's: it has no tag of its
    own), then main. The checksum decides whether what's there is right."""
    return ["v" + version.split("+")[0], "main"]

# The preview's render: the sample print job (four 3DBenchy, public
# domain since 2025, drawn from the official model)
SAMPLE_RENDER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "web", "sample-render.jpg")

# event.* a notification has only sometimes: shown in the tree
# What a custom notification evaluated at an event has in event.*
CUSTOM_SAMPLES: Dict[str, Dict[str, Any]] = {
    "layer": {"layer": 120, "previous_layer": 119},
    "tool": {"toolhead": "extruder1", "previous_toolhead": "extruder"},
    "object": {"object": {"name": "Benchy", "number": 2, "count": 4},
               "previous_object": {"name": "Calibration cube", "number": 1,
                                   "count": 4}},
    "excluded": {"object": {"name": "Benchy", "number": 2, "count": 4}},
    "progress": {"progress": 50},
    "console": {"message": "Probe triggered at z=0.012"},
}
# job.pause in the preview: a pause planned in the file
SAMPLE_PAUSE = {"planned": True, "number": 1, "layer": 42,
                "kind": "filament change", "message": "Change to red"}
SAMPLE_PAUSE_LEFT = 2 * 3600.     # ...and until the one in job.pauses.next
# ...and event.repeat, in one repeated until dealt with
SAMPLE_REPEAT = {"number": 2, "waiting": tp.Duration(20 * 60), "last": False}
SAMPLE_EXTRA: Dict[str, Dict[str, Any]] = {
    "error": {"repeat": SAMPLE_REPEAT}, "shutdown": {"repeat": SAMPLE_REPEAT},
    "paused": {"repeat": SAMPLE_REPEAT, "planned": True, "pause": {
        "number": 1, "layer": 42, "kind": "filament change",
        "message": "Insert the magnets"}},
    "complete": {"object": {"name": "3DBenchy #3", "number": 3,
                            "count": 40}},
}

# The preview's sample spools: (name, spool id, grams left, colour)
SAMPLE_SPOOLS = [("Bambu PLA Basic White", 7, 780., (245, 245, 245)),
                 ("Elegoo PETG HF Black", 12, 95., (28, 28, 28)),
                 ("eSun TPU 95A Orange", 18, 410., (249, 140, 54)),
                 ("Elegoo PETG HF Black", 14, 640., (28, 28, 28))]

# Moving to templates: what each notification's default template gave
# against what was sent (see _parity)
PARITY_LOG: List[Tuple[str, str, str, str]] = []

# job.* paths that have values under them (a View in a template); some
# are values themselves too ({{ job.time.remaining }})
JOB_BRANCHES = [re.compile(p) for p in (
    r"time", r"time\.remaining", r"filaments", r"filament\d+",
    r"queue", r"queue\.next", r"queue\.(?:job)?\d+", r"extruders",
    r"pauses", r"pauses\.next", r"pause\d+", r"pause", r"objects")]

# job.* values: while a print job runs or is paused, and this long after it
# ends, for the notifications sent just after it
JOB_KEEP = 300.

format_duration = tp.format_duration      # 57h 22m: one style everywhere


class ChannelGate:
    """One service's send order. Each notification takes a ticket when it
    happens: (urgency, sequence). A send attempt waits until its ticket is
    the first one still pending and nothing else is sending, so
    notifications arrive in the order they happened (resumed never before
    paused), except that faults go ahead of status notifications. A ticket
    is held until its notification is sent or given up, so one that is
    waiting to retry holds the channel's later notifications back (they
    would arrive out of order otherwise); faults, with a lower ticket, go
    ahead of it. Services never wait on each other. A line has a most
    (crowded): past it, the oldest leaves it unsent."""

    def __init__(self) -> None:
        self._seq = 0
        self._tickets: Set[Tuple[int, int]] = set()
        # Those that left the line unsent (crowded), until they know
        self.dropped: Set[Tuple[int, int]] = set()
        self._busy: Optional[Tuple[int, int]] = None
        self._cond: Optional[asyncio.Condition] = None
        self.last_sent = -1e9   # monotonic time the last attempt ended
        self.failing = False    # it failed: the destination may be down

    def _condition(self) -> asyncio.Condition:
        if self._cond is None:
            self._cond = asyncio.Condition()
        return self._cond

    def ticket(self, urgent: bool) -> Tuple[int, int]:
        self._seq += 1
        t = (0 if urgent else 1, self._seq)
        self._tickets.add(t)
        return t

    @property
    def waiting(self) -> bool:
        """Something is being sent, or waits to be."""
        return bool(self._tickets)

    def ahead(self, t: Tuple[int, int]) -> int:
        """How many are before this one."""
        return sum(1 for other in self._tickets if other < t)

    def crowded(self, most: int) -> bool:
        """More than `most` in the line (a destination that has been down
        for long): the oldest that isn't a fault leaves it, unsent. A
        fault leaves only when faults are all there is, so never for a
        newer ordinary notification. True: wake() it."""
        if len(self._tickets) <= most:
            return False
        gone = min(self._tickets, key=lambda t: (-t[0], t[1]))
        self._tickets.discard(gone)
        self.dropped.add(gone)
        return True

    async def wake(self) -> None:
        cond = self._condition()
        async with cond:
            cond.notify_all()

    async def acquire(self, t: Tuple[int, int]) -> None:
        """Its turn; or at once for one that has left the line (dropped,
        which _stale sees)."""
        cond = self._condition()
        async with cond:
            await cond.wait_for(
                lambda: t not in self._tickets
                or self._busy is None and min(self._tickets) == t)
            if t in self._tickets:
                self._busy = t

    async def release(self, t: Tuple[int, int]) -> None:
        cond = self._condition()
        async with cond:
            if self._busy == t:
                self._busy = None
            cond.notify_all()

    async def done(self, t: Tuple[int, int]) -> None:
        cond = self._condition()
        async with cond:
            self._tickets.discard(t)
            self.dropped.discard(t)
            if self._busy == t:
                self._busy = None
            cond.notify_all()


class Ticket(NamedTuple):
    gate: ChannelGate
    ticket: Tuple[int, int]
    created: float              # monotonic time the notification happened
    # "At most one every": the notification's key, its own time and the
    # limit in seconds (_limit_turn)
    limit: Optional[Tuple[str, float, float]] = None
    # The destination as its notification's row had it then, and its id
    # in the settings (_dest_now)
    dest: Optional["Destination"] = None
    ident: str = ""
    # What gives another address of its row the priority, topic and
    # buttons this notification has (_as_sent)
    given: Optional[Callable[["Destination"], "Destination"]] = None


# Console lines (Fluidd/Mainsail): what was sent, to which services, and
# each failed attempt with a few words on why. Failed attempts of one
# notification with the same cause, at the same attempt, within this many
# seconds are one line.
CONSOLE_GROUP = 1.
CHANNEL_NAMES = {"ntfy": "ntfy", "gotify": "Gotify", "pushover": "Pushover",
                 "telegram": "Telegram", "discord": "Discord",
                 **services.LABELS,
                 "email": "email", "webhook": "webhook"}
CHANNEL_ORDER = list(CHANNEL_NAMES)
# Which service an Apprise log line is about: the file that logged it
APPRISE_SOURCES = (("discord.py", "discord"),
                   ("email", "email"), ("ntfy", "ntfy"),
                   ("gotify", "gotify"), ("pushover", "pushover"),
                   ("telegram", "telegram"), ("discord", "discord"),
                   ("json", "webhook"))
SMTP_PHRASES = {421: "server busy", 450: "mailbox busy", 451: "server busy",
                530: "login required", 534: "login rejected",
                535: "login rejected", 550: "rejected", 553: "rejected",
                554: "rejected"}


def short_cause(messages: List[str]) -> str:
    """Why a send failed, in a few words, from what Apprise logged:
    "401 Unauthorized", "timed out", "SSL error", "535 login rejected"."""
    said = services.cause_of(messages)
    if said:
        return said
    text = " | ".join(messages)
    low = text.lower()
    # ntfy's own codes have five digits, the HTTP status first (40301)
    m = re.search(r"error=(\d{3})(?:\d{2})?\b", text)
    if m:
        code = int(m.group(1))
        try:
            return f"{code} {http.HTTPStatus(code).phrase}"
        except ValueError:
            return f"HTTP {code}"
    m = re.search(r"\((\d{3}), b['\"]", text)
    if m:
        code = int(m.group(1))
        return f"{code} {SMTP_PHRASES.get(code, 'rejected by server')}"
    if "timed out" in low or "timeout" in low:
        return "timed out"
    if "ssl" in low or "certificate" in low:
        return "SSL error"
    if any(k in low for k in ("name or service not known", "name resolution",
                              "nodename nor servname", "getaddrinfo",
                              "no address associated", "failed to resolve")):
        return "server not found"
    if "connection refused" in low:
        return "connection refused"
    if "connect" in low:
        return "could not connect"
    return "failed"


# short_cause()'s words in Pushraker's language, for what is read (its
# English is what is compared, logged and kept in the history)
CAUSE_KEYS = {
    "timed out": "srv.cmp.cause.timeout", "SSL error": "srv.cmp.cause.ssl",
    "server not found": "srv.cmp.cause.not_found",
    "connection refused": "srv.cmp.cause.refused",
    "could not connect": "srv.cmp.cause.unreachable",
    "failed": "srv.cmp.cause.failed", "too old": "srv.cmp.cause.old",
    "dealt with": "srv.cmp.cause.dealt_with",
    "see the log": "srv.cmp.cause.log"}


def cause_text(cause: str) -> str:
    return i18n.t(CAUSE_KEYS[cause]) if cause in CAUSE_KEYS else \
        services.cause_text(cause) or cause


def jpeg_end(data: bytes, start: int) -> Optional[int]:
    """Where the JPEG at `start` really ends, walking its segments: an
    EXIF thumbnail inside APP1 has an end marker of its own. None while
    it's incomplete; a stream that isn't well formed: its first end
    marker, if any."""
    i, n = start + 2, len(data)
    while i + 1 < n:
        if data[i] != 0xFF:
            end = data.find(b"\xff\xd9", i)
            return end + 2 if end >= 0 else None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
        elif m == 0xD9:
            return i + 2
        elif m == 0x01 or 0xD0 <= m <= 0xD8:
            i += 2
        else:
            if i + 3 >= n:
                return None
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
            if m == 0xDA:       # the image data, up to the next marker
                while True:
                    i = data.find(b"\xff", i)
                    if i < 0 or i + 1 >= n:
                        return None
                    b = data[i + 1]
                    if b == 0 or 0xD0 <= b <= 0xD7:
                        i += 2
                    else:
                        break
    return None


# A harness's methods that failed, said once each (harness, method)
_HARNESS_FAILED: Set[Tuple[str, str]] = set()
_DRYER_FAILED: Set[str] = set()
# Not guarded: their callers say why themselves
UNGUARDED = ("snapshot",)


def guarded(printer: Any) -> Any:
    """The printer's harness, each method it has of its own (over
    printers.Printer's) called the one guarded way: one that raises (a
    firmware update changed what it reads) is reported once through
    Pushraker errors, and the plain printer's answer is used in its
    place. A harness is updated apart from Pushraker, and an exception
    from one took Print started, or every notification, with it. The
    object stays the harness's own (its class, its other attributes)."""
    cls, base = type(printer), printers.Printer
    if cls is base or not isinstance(printer, base):
        return printer
    for name, plain in vars(base).items():
        if name.startswith("_") or name in UNGUARDED or \
                not inspect.isfunction(plain) or \
                inspect.iscoroutinefunction(plain) or \
                inspect.iscoroutinefunction(getattr(cls, name, None)) or \
                name in vars(printer):
            continue

        def call(*a: Any, _name: str = name, _plain: Any = plain,
                 **kw: Any) -> Any:
            own = getattr(type(printer), _name)
            if own is _plain:
                return _plain(printer, *a, **kw)
            try:
                return own(printer, *a, **kw)
            except Exception as e:
                key = (type(printer).__name__, _name)
                if key not in _HARNESS_FAILED:
                    _HARNESS_FAILED.add(key)
                    logging.error(
                        "[pushraker] the %s harness's %s failed; a plain "
                        "printer's is used in its place", key[0], _name,
                        exc_info=e)
                return _plain(printer, *a, **kw)
        try:
            setattr(printer, name, call)
        except Exception:
            pass
    return printer


class _Refused:
    """What _send returns for a notification whose template said not to
    send it ({% set send = false %}, or no destination left): false, and
    told apart from one that failed."""

    def __bool__(self) -> bool:
        return False


REFUSED = _Refused()


class SnapshotProblem(str):
    """A camera picture that couldn't be taken: no picture (""), with the
    reason. The notification still goes out (with the print's render when
    it has one), and its text says why."""
    why = ""

    def __new__(cls, path: str, why: str) -> "SnapshotProblem":
        obj = super().__new__(cls, path)
        obj.why = why
        return obj


CAMERA_ERROR = "srv.cmp.cam.error"
# A picture older than this says how old (a printer's camera that only
# takes its own pictures now and then: the Creality Hi, one per layer)
CAMERA_OLD = 60.


class SnapshotPath(str):
    """A camera picture's file, with a line for the text (`note`: how old
    the picture is, when it's old)."""
    note = ""

    def __new__(cls, path: str, note: str) -> "SnapshotPath":
        obj = super().__new__(cls, path)
        obj.note = note
        return obj


def age_text(seconds: float) -> str:
    """74 s under 2 minutes, 4 min above."""
    t = max(0, int(seconds))
    return f"{t} s" if t < 120 else f"{t // 60} min"


def camera_age_line(age: Optional[float], why: str = "") -> str:
    """"Camera image from 74 s ago: <why>." for a picture older than
    CAMERA_OLD seconds (`why`: the printer's reason, its frame_note), else
    ""."""
    if age is None or age <= CAMERA_OLD:
        return ""
    if why:
        return i18n.t("srv.cmp.cam.old_why", age=age_text(age), why=why)
    return i18n.t("srv.cmp.cam.old", age=age_text(age))


def camera_line(path: Any) -> str:
    """The camera's line for the text: its error (a SnapshotProblem), or
    the picture's age (a SnapshotPath of an old picture); else ""."""
    why = getattr(path, "why", "")
    if why:
        return i18n.t(CAMERA_ERROR, why=why)
    return getattr(path, "note", "") or ""


def with_camera_error(body: str, path: Any) -> str:
    """The text with the camera's line appended (a blank line, then the
    line): its error, or how old an old picture is; else as it was."""
    line = camera_line(path)
    if not line:
        return body
    return f"{body}\n\n{line}"


# A value by its name in text from G-code: {{ job.layer }},
# {{ extruders[0].material }}, {{ printer["heater_bed"].temperature }}
RX_GCODE_VALUE = re.compile(
    r"\{\{\s*([A-Za-z_]\w{0,63}(?:\.[A-Za-z_]\w{0,63}|\[\d{1,4}\]"
    r"|\[\"[\w .:-]{1,64}\"\]|\['[\w .:-]{1,64}'\]){0,8})\s*\}\}")
GCODE_VALUES = 20       # in one text


class AppriseLog(logging.Handler):
    """Apprise's messages per service (debug ones too), to say why a send
    failed. Moonraker's log gets what it got before: Apprise's own logger
    no longer passes records up, and this passes on those at the level it
    logged at (debug lines can hold URLs with tokens)."""
    installed: Optional["AppriseLog"] = None
    # The send a thread is in the middle of: its own list of messages
    local = threading.local()

    @classmethod
    def tag(cls, ap: Any) -> List[str]:
        """The messages of this Apprise object's next sends, apart from
        every other destination's. Two destinations of one kind (two
        ntfy servers) sending at once used to read each other's: one
        timed out, read the other's "401", and wasn't tried again.
        Each service's send() is wrapped once, so whichever thread
        Apprise runs it in knows whose it is. What Apprise logs outside
        send() is still filed by kind, as before."""
        msgs: List[str] = []
        try:
            services = list(ap)
        except Exception:
            return msgs
        for srv in services:
            try:
                srv._pushraker_msgs = msgs
                if getattr(srv, "_pushraker_tagged", False):
                    continue
                srv.send = cls._tagged(srv, srv.send)
                srv._pushraker_tagged = True
            except Exception:
                pass
        return msgs

    @classmethod
    def _tagged(cls, srv: Any, send: Callable[..., Any]
                ) -> Callable[..., Any]:
        def run(*args: Any, **kwargs: Any) -> Any:
            cls.local.msgs = getattr(srv, "_pushraker_msgs", None)
            try:
                return send(*args, **kwargs)
            finally:
                cls.local.msgs = None
        return run

    def __init__(self, level: int) -> None:
        super().__init__(logging.DEBUG)
        self.forward_level = level
        self.messages: Dict[str, List[str]] = {}

    @classmethod
    def install(cls) -> "AppriseLog":
        if cls.installed is None:
            log = logging.getLogger("apprise")
            # Never its debug lines (they hold URLs with tokens), also
            # where everything is logged at debug (standalone's
            # pushraker.log)
            cls.installed = cls(max(logging.INFO, log.getEffectiveLevel()))
            log.addHandler(cls.installed)
            log.setLevel(logging.DEBUG)
            log.propagate = False
        return cls.installed

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= self.forward_level:
            logging.getLogger().handle(record)
        mine = getattr(self.local, "msgs", None)
        if mine is not None:
            try:
                mine.append(record.getMessage()[:500])
                del mine[:-20]
            except Exception:
                pass
            return
        path = (record.pathname or "").replace("\\", "/")
        # Lowercase: Apprise before 1.7 names its plugins NotifyNtfy.py,
        # NotifyEmail.py...; newer ones ntfy.py, email/...
        where = (path.rsplit("/apprise/", 1)[-1] if "/apprise/" in path
                 else os.path.basename(path)).lower()
        for key, channel in APPRISE_SOURCES:
            if key in where:
                try:
                    msgs = self.messages.setdefault(channel, [])
                    msgs.append(record.getMessage()[:500])
                    del msgs[:-20]
                except Exception:
                    pass
                return

    def take(self, channel: str, mine: Optional[List[str]] = None
             ) -> List[str]:
        """The messages since the last take: this send's own (see tag)
        when it has any, else the kind's."""
        rest = self.messages.pop(channel, [])
        if mine:
            rest = list(mine)
            del mine[:]
        return rest


PRIORITY_NAMES = ("min", "low", "default", "high", "max")
# {% set button1 = ... %} in a template, one a button
SET_BUTTONS = tuple(f"button{n + 1}" for n in range(cfgmod.BUTTON_SLOTS))
# {% set image = ... %} in a template: the page's names to the component's
IMAGE_SET = {"none": "none", "render": "render", "camera": "snapshot",
             "graphic": "spool"}


class Destination(NamedTuple):
    channel: str             # "ntfy", "pushover", "email", ... (for logs)
    ap: apprise.Apprise
    email: bool
    name: str = ""           # the destination's name (a template picks by it)
    url: str = ""            # its address (progressmsg.py)
    quiet: str = ""          # what its Do not disturb did (for the history)


def has_internet(timeout: float = 3.) -> bool:
    """True if one of INTERNET_PROBES answers (a TCP connection, nothing
    sent). Blocking: run it in a thread."""
    import socket
    for host, port in INTERNET_PROBES:
        try:
            socket.create_connection((host, port), timeout).close()
            return True
        except OSError:
            continue
    return False


def dest_is_local(dest: "Destination") -> bool:
    """A destination on this network (a self-hosted server by its local
    address or name): no internet needed to reach it."""
    import ipaddress
    for srv in dest.ap:
        host = str(getattr(srv, "host", None) or getattr(srv, "smtp_host", None)
                   or "").strip("[]").lower()
        if not host:
            return False        # a cloud service (Discord, Telegram, ...)
        try:
            ip = ipaddress.ip_address(host)
            if not (ip.is_private or ip.is_loopback or ip.is_link_local):
                return False
        except ValueError:
            if "." in host and not host.endswith((".local", ".lan",
                                                  ".home", ".internal")):
                return False
    return True


def _lan_ip() -> str:
    """This machine's IPv4 address on the local network ("" when it has
    none): the one it would send from. Nothing is sent."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))
            ip = str(s.getsockname()[0])
        finally:
            s.close()
        return "" if ip.startswith("127.") or ip == "0.0.0.0" else ip
    except OSError:
        return ""


class PushNotifications:
    def __init__(self, config: ConfigHelper) -> None:
        self.apprise_log = AppriseLog.install()
        # Errors pushraker logs: the pushraker errors notification
        ErrorLog.add(self)
        # Failed attempts waiting CONSOLE_GROUP to be joined into one line
        self._console_pending: Dict[Tuple[Any, ...], List[str]] = {}
        self.server = config.get_server()
        # Its own low-priority threads for heavy work (lowprio.py)
        self.eventloop = lowprio.Loop(self.server.get_event_loop())
        self.config_name = config.get_name()
        try:
            app_args = self.server.get_app_args()
        except Exception:
            app_args = {}
        data_path = app_args.get("data_path") or os.path.expanduser(
            "~/printer_data")
        # Harnesses and plugins (pushraker.extensions) go under the data
        # folder; standalone, the host says this isn't the printer itself
        self._on_printer = not app_args.get("pushraker_remote")
        # Its starts counted, on the printer (bootguard.py)
        self._guard = bootguard.BootGuard(data_path) \
            if self._on_printer else None
        # The printer's address as seen from here: its loopback on the
        # printer; standalone, the address the host reaches it by
        self._host = str(app_args.get("pushraker_host") or "127.0.0.1")
        self._ext_retrying = False
        self._quiet_ready = False
        self._repick_waits = False
        self._hook_times: Dict[str, List[float]] = {}
        # A harness chosen by hand: standalone's add-printer, or
        # [pushraker] harness: on the printer (the installer asks).
        # "moonraker": none, a plain Klipper printer
        self._harness = str(app_args.get("pushraker_harness")
                            or config.get("harness", "") or "").strip()
        # Given by the install (moonraker.conf, or standalone's add): the
        # printer is chosen
        self._config_harness = self._harness
        if not self._on_printer:
            # This machine's uptime and boot aren't the printer's: the
            # host asks the printer (harnesses/moonraker/shim.py)
            self._uptime = getattr(self.server, "printer_uptime",
                                   lambda: None)
            self._boot_id = getattr(self.server, "printer_boot_id",
                                    lambda: "")
        extensions.REGISTRY.configure(
            app_args.get("pushraker_extensions")
            or os.path.join(data_path, "pushraker", "extensions"))
        # printer_data/config, also when moonraker.conf lives elsewhere
        config_dir = compat.config_dir(app_args, data_path)
        self._low_path = os.path.join(data_path, ".pushraker.json")
        # The Progress messages that update themselves (_onemsg_load)
        self._onemsg_path = os.path.join(data_path, "pushraker",
                                       "progress.json")
        # The light's state from before a picture, while it is on for one
        self._light_path = os.path.join(data_path, "pushraker",
                                        "light.json")
        # The print being followed (pushraker.whichprint), kept over a
        # restart: which print it is, for all that goes on with it
        self._print_path = os.path.join(data_path, "pushraker",
                                        "print.json")
        self._print: Optional[Dict[str, Any]] = \
            whichprint.load(self._print_path)
        self._print_seen = self._print_saved = 0.
        # What is being told about the print (_tell), in the order it
        # happened; and whether the kept print is still to be compared
        # with the printer (_kept_print: once, at the first look at it)
        self._tellings: Set["asyncio.Task[Any]"] = set()
        self._told_n = self._told_done = 0
        self._kept_due = True
        # Klipper as it was last told of ({"state": "ready"}, or
        # "shutdown" and its "message"), kept over a restart; None: never
        # seen by a version that kept it
        self._klipper_told: Optional[Dict[str, str]] = None
        # Mute this print (pushraker.mute): the running print's key and
        # whether it is muted, kept over a restart
        self._mute_path = os.path.join(data_path, "pushraker", "mute.json")
        self._mute: Optional[Dict[str, Any]] = mutemod.load(self._mute_path)
        # Notifications a mute kept back that Notification history has
        # told of: one of each kind a print; a muted code: when
        self._mute_told: Set[str] = set()
        self._code_told: Dict[str, float] = {}
        # The no-warranty notice agreed to (first launch), kept here
        self._agree_path = os.path.join(data_path, "pushraker", "agreed")
        # On the printer, its first launch's Printer screen: the harness
        # chosen there ("" detects it) and that it was shown
        self._harness_path = os.path.join(data_path, "pushraker", "harness")
        # Notification history (pushraker.history); how many are kept is
        # Pushraker's (standalone: the host reads it)
        if self._on_printer:
            histmod.load_keep(os.path.join(data_path, "pushraker"))
        self.history = histmod.History(
            os.path.join(data_path, "pushraker", "history"))
        # About: storage (Pushraker's own files)
        self._data_path = data_path
        self._logs_dir = os.path.dirname(str(app_args.get("log_file")
                                             or "")) \
            or os.path.join(data_path, "logs")
        self._pf_job: Optional[Dict[str, Any]] = None
        self._printer_set_path = os.path.join(data_path, "pushraker",
                                              "printer_set")
        if self._on_printer and not self._harness:
            try:
                with open(self._harness_path, encoding="utf-8") as f:
                    self._harness = f.read().strip()
            except OSError:
                pass
        # The harness Klipper's objects point to, from the catalogue alone
        # (nothing downloaded): shown on the Printer page before the user
        # has chosen
        self._detected = ""
        # Debug logging (pushraker.debuglog): on a printer, pushraker.log
        # in Moonraker's logs folder (in every diagnostics download), and
        # the choice kept here; standalone, the host set both up
        if self._on_printer:
            logs = os.path.dirname(str(app_args.get("log_file") or "")) \
                or os.path.join(data_path, "logs")
            debuglog.printer_handler(logs)
            debuglog.load(os.path.join(data_path, "pushraker", "debug_log"))
            # Check for updates automatically (About), and the version last
            # notified (standalone: the host's)
            selfupdate.load_auto(os.path.join(data_path, "pushraker"))
        # Maintenance reminders: the print time counted for them
        self._maint = maintenance.Counter(os.path.join(
            data_path, "pushraker", "maintenance.json"))
        # (made by _maint_watch: on Python 3.9 one belongs to the event
        # loop it is made on)
        self._maint_wake: Optional[asyncio.Event] = None
        # Moonraker's job history has something to look at (a start, a
        # print's end, the printer back)
        self._maint_look = True
        self._maint_left: Optional[float] = None
        self._maint_at = 0.
        # (not before then, and then after how long: a failed send)
        self._maint_not_before = 0.
        self._maint_wait = MAINT_RETRY[0]
        # Maintenance due held back by a destination's Do not disturb: the
        # jobs each one wasn't told of, by its name
        self._maint_owed: Dict[str, Set[str]] = {}
        # The model maintenance_url was worked out for, and what by
        self._maint_model: Tuple[Any, str] = (None, "")
        # Software updates: what the last check reported (notify: changes)
        self._updates_path = os.path.join(data_path, "pushraker",
                                          "updates.json")
        # ...and, while it's sent, the updates with links to their changes
        self._update_links: List[Dict[str, Any]] = []
        # Where `python -m pushraker install` records the page's own server
        self._page_record_dir = data_path
        # CodeMirror, when installed: <data>/pushraker/codemirror/
        self._cm_dir = os.path.join(data_path, "pushraker", "codemirror")
        # Thumbnails read from G-code headers Moonraker didn't parse
        self._thumb_dir = os.path.join(data_path, "pushraker", "thumbs")
        # 0.1 kept it under this name; moved on first read
        self._holds_path = os.path.join(data_path, "pushraker", "held.json")
        self._old_low_path = os.path.join(data_path, ".push_notifications.json")
        # Where the settings come from: pushraker.conf (the page edits it,
        # the component re-reads it), or, when the [pushraker]
        # section itself carries notification options, those (the old
        # generated config, and the tests)
        self.store: Optional[cfgmod.Store] = None
        self.settings: Dict[str, Any] = {}
        self.env = cfgmod.Env()
        # The harness's, when it names one; else the printer profile's
        self._error_index_url: str = config.get("error_index_url", "")
        # A harness moving users over from an older setup: settings to read
        # when there is no pushraker.conf yet ("<file> <section>", INI; the
        # secrets likewise), and files that setup generated, renamed to
        # <file>.old at start so they don't load next to pushraker
        self.import_settings = config.get("import_settings", "").split()
        self.import_secrets = config.get("import_secrets", "").split()
        self.retire_files = [p.strip() for p in
                             config.get("retire_files", "").split(",")
                             if p.strip()]
        self.hook_values: Dict[str, int] = {}
        self._hooks_warned = False
        # Mainsail's sidebar link as last applied (None: not yet)
        self._sidebar_want: Optional[bool] = None
        # Download diagnostics: how far along (0 to 100) and the stage
        # ("gathering", then "anonymizing")
        self._diag_percent = 0
        self._diag_stage = "gathering"
        self._diag_running = False
        self._diag_pending = False
        self._diag_cancel = False
        # The finished download (path, name, size, made) and its timer;
        # why the last one failed
        self._diag_file: Optional[Dict[str, Any]] = None
        self._diag_timer: Any = None
        self._diag_error = ""
        # Standalone: this printer's page on the machine pushraker runs on,
        # for the sidebar link (set by the host; "" until the pushraker
        # address is set)
        self.page_url: Callable[[], str] = lambda: ""
        legacy = config.get("settings", "file") == "options" or any(
            config.get(k, None) is not None for rid in ROW_IDS
            for k in (rid, f"{rid}_email", f"{rid}_webhook"))
        if not legacy:
            # Standalone: the destinations are every printer's (the host's
            # folder), not this printer's own
            try:
                shared_dir = self.server.get_app_args().get(
                    "pushraker_destinations")
            except Exception:
                shared_dir = None
            # (on a printer the language is in a file of its own here;
            # standalone has one language for every printer: host.py)
            self._lang_dir = config.get("data_dir", data_path)
            if self._on_printer:
                i18n.set_language(i18n.read_file(self._lang_dir))
            self.store = cfgmod.Store(
                config.get("config_dir", config_dir),
                config.get("data_dir", data_path),
                name=config.get("name", "Printer"),
                shared=cfgmod.DestinationStore(shared_dir)
                if shared_dir else None)
        # Settings from before this start (an upgrade, not a fresh
        # install): its printer counts as chosen, Detect automatically, as
        # the version it had came with its printer's support built in
        self._prior_settings = self.store is not None and os.path.exists(
            self.store.settings_path)
        self._apply_options(self._legacy_options(config) if legacy else {})
        self._init_state()
        compat.register_job_events(self.server, self._on_job_event)
        # Older Moonraker sends status updates as an event rather than to a
        # subscription callback
        try:
            self._status_cb = compat.takes_status_callback(
                self.server.lookup_component("klippy_apis"))
        except Exception:
            self._status_cb = True
        if not self._status_cb:
            self.server.register_event_handler(
                "server:status_update", self._on_status_event)
        for event in printers.exception_events():
            self.server.register_event_handler(event, self._on_exception)
        self.server.register_event_handler(
            "server:klippy_shutdown", self._on_klippy_shutdown)
        # (Moonraker's own, since October 2021: Klipper has left its
        # startup. The only thing it says of a Klipper that was shut down
        # already when Moonraker started)
        self.server.register_event_handler(
            "server:klippy_started", self._on_klippy_started)
        self.server.register_event_handler(
            "server:klippy_ready", self._on_klippy_ready)
        # Standalone: the printer answering again after a time unreachable
        self.server.register_event_handler(
            "pushraker:reconnected", self._on_reconnected)
        # ...and not answering: Connection lost after reconnect_minutes
        self.server.register_event_handler(
            "pushraker:connection_lost", self._on_connection_lost)
        # ...and a job's file, downloaded after the job started
        self.server.register_event_handler(
            "pushraker:file_ready", self._on_file_ready)
        self.server.register_remote_method(REMOTE_METHOD, self._on_remote)
        self.server.register_remote_method(OLD_REMOTE_METHOD, self._on_remote)
        self.server.register_event_handler(
            "server:gcode_response", self._on_gcode_response)
        if self.store is not None:
            # /server/pushraker/...; /server/push_notifications/... is what
            # 0.1.x answered on, kept so nothing that used it breaks
            for base in ("/server/pushraker", "/server/push_notifications"):
                for path, methods, handler in (
                        ("config", ["GET", "POST"], self._ep_config),
                        ("test", ["POST"], self._ep_test),
                        ("logging", ["GET", "POST"], self._ep_logging),
                        ("agree", ["GET", "POST"], self._ep_agree),
                        ("printer", ["GET", "POST"], self._ep_printer),
                        ("objects", ["GET"], self._ep_objects),
                        ("preview", ["POST"], self._ep_preview),
                        ("preview_image", ["POST"],
                         self._ep_preview_image),
                        ("codemirror", ["GET", "POST"], self._ep_codemirror),
                        ("codemirror_js", ["GET"], self._ep_codemirror_js),
                        ("extensions", ["GET", "POST"],
                         self._ep_extensions),
                        ("status", ["GET"], self._ep_status),
                        ("hooks", ["GET", "POST"], self._ep_hooks),
                        ("backup", ["POST"], self._ep_backup),
                        ("diagnostics", ["POST"], self._ep_diagnostics),
                        ("language", ["POST"], self._ep_language),
                        ("screen", ["GET", "POST"], self._ep_screen),
                        ("macros", ["GET", "POST"], self._ep_macros),
                        ("selfupdate", ["GET", "POST"],
                         self._ep_selfupdate),
                        ("maintenance", ["GET", "POST"],
                         self._ep_maintenance),
                        ("updates_check", ["POST"],
                         self._ep_updates_check),
                        ("history", ["GET", "POST"], self._ep_history),
                        ("universal", ["POST"], self._ep_universal),
                        ("mute", ["GET", "POST"], self._ep_mute),
                        ("resources", ["GET"], self._ep_resources)):
                    try:
                        self.server.register_endpoint(
                            f"{base}/{path}", methods,
                            self._own_errors(handler))
                    except Exception as e:
                        logging.error("[pushraker] endpoint "
                                      "%s/%s: %s", base, path,
                                      i18n.in_english(e))
            # The camera bridge on the printer itself: its page, its video
            # (a stream, where this Moonraker can serve one) and the
            # reason when there's none. No pictures to fall back on here:
            # decoding every one would take a processor core
            self._live_routes = False
            try:
                if self._on_printer:
                    live = "/server/pushraker/live"
                    # (Moonraker's own server: on a printer self.server
                    # stands in for it, and keeps it as its host)
                    compat.register_stream(
                        getattr(self.server, "host", None) or self.server,
                        live + ".mp4", self._live_video_open)
                    compat.register_page(self.server, live,
                                         self._ep_live_page)
                    compat.register_page(self.server, live + ".why",
                                         self._ep_live_why,
                                         "text/plain; charset=UTF-8")
                    self._live_routes = True
            except Exception as e:
                logging.info("[pushraker] no camera bridge here: %s",
                             i18n.in_english(e))
            # The settings page itself, for printers without an nginx of
            # their own to serve it from (open http://<printer>:7125/server/
            # pushraker/page)
            try:
                compat.register_page(self.server, PAGE_ENDPOINT,
                                     self._ep_page)
            except Exception as e:
                logging.error("[pushraker] page endpoint: %s",
                              i18n.in_english(e))
            try:
                compat.register_page(self.server, PAGE_SHORT, self._ep_page)
            except Exception as e:
                logging.info("[pushraker] short page address %s: %s",
                             PAGE_SHORT, i18n.in_english(e))
            # Mute this print, from a notification's button: its page,
            # and the page's one button. The print's key in the link is
            # the only lock, as an incoming webhook's is (the link is
            # opened on a phone that isn't signed in)
            try:
                compat.register_page(self.server, MUTE_PAGE_ENDPOINT,
                                     self._own_errors(self._ep_mute_page))
                compat.register_open(self.server, MUTE_PRESS_ENDPOINT,
                                     self._own_errors(self._ep_mute_press))
            except Exception as e:
                logging.error("[pushraker] mute this print's page: %s",
                              i18n.in_english(e))
            # Incoming webhooks: other programs send notifications with a
            # URL of their own; its key is the only lock (no Moonraker
            # login, so a program outside the network can use it)
            try:
                compat.register_open(self.server, HOOK_ENDPOINT,
                                     self._ep_hook)
            except Exception as e:
                logging.error("[pushraker] incoming webhook endpoint: %s",
                              i18n.in_english(e))
            self._spawn(self._watch_settings())
            # (new macros from before this start that Klipper hadn't
            # started with yet)
            self._spawn(self._macros_watch())
            self._spawn(self._custom_watch())
            self._spawn(self._update_watch())
            self._spawn(self._maint_watch())
            self._spawn(self._cm_follow())
            self._retire()

    async def _ep_live_page(self, web_request: Any) -> str:
        """The camera bridge's page, on the printer's own Pushraker."""
        return livepage.page(self.name, pictures=False)

    async def _ep_live_why(self, web_request: Any) -> str:
        """Why the camera bridge has no video (for its page)."""
        cam = self.bridge()
        if cam is None:
            return i18n.t("srv.cmp.live.no_rtsp")
        # (FFmpeg's reason can hold what the camera answered, and an older
        # Moonraker serves this as a web page: nothing in it is a tag)
        why = re.sub(r"[<>]", "", str(getattr(cam, "video_error", "") or ""))
        return i18n.t("srv.cmp.live.why", why=why) if why else \
            i18n.t("srv.cmp.live.browser")

    async def _live_video_open(self) -> Any:
        """The camera's video for the bridge's page: its type and its
        pieces as they come. LookupError with the reason when none."""
        cam = self.bridge()
        if cam is None:
            raise LookupError(i18n.t("srv.cmp.live.none"))
        gen = cam.live_video()
        try:
            mime, header = await gen.__anext__()
        except StopAsyncIteration:
            raise LookupError(str(getattr(cam, "video_error", "")
                                  or i18n.t("srv.cmp.live.no_video")))

        async def parts() -> Any:
            try:
                yield header
                async for part in gen:
                    yield part
            finally:
                await gen.aclose()
        return mime, parts()

    async def _ep_page(self, web_request: Any) -> Any:
        """The settings page (web/index.html) in this Pushraker's language,
        or the one the address asks for (?klingon: i18n.py). Made on a
        low-priority thread, never on Moonraker's event loop, and kept:
        made again when the page, its texts or the language changed (a
        package upgrade without a Moonraker restart)."""
        try:
            args = dict(web_request.get_args() or {})
        except Exception:
            args = {}
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "web", "index.html")

        def made(code: str) -> bytes:
            with open(path, encoding="utf-8") as f:
                return door.in_page(i18n.localize(
                    extensions.docs_links(f.read()), code)).encode("utf-8")

        # (standalone puts its own parts in and sends the bytes: as text
        # the page is four times its size, for its emoji)
        raw = bool(getattr(web_request, "page_bytes", False))

        def page() -> Any:
            global _PAGE
            asked = i18n.by_argument(args)
            if asked:
                # (for this one browser: not kept)
                return made(asked) if raw else made(asked).decode("utf-8")
            code = i18n.language()
            stamp = (os.stat(path).st_mtime_ns,) + i18n.state(code)
            had = _PAGE
            if had is None or had[0] != stamp:
                had = _PAGE = (stamp, made(code))
                if raw:
                    # (several whole copies went into making it)
                    resources.trim()
            return had[1] if raw else had[1].decode("utf-8")
        try:
            return await lowprio.run(page)
        except OSError as e:
            raise self.server.error(i18n.t("srv.cmp.page_gone", why=e), 500)

    async def _ep_language(self, web_request: Any) -> Dict[str, Any]:
        """Pushraker › General's language list, on a printer: this
        Pushraker's language from now on (the page opens again in it)."""
        code = await i18n.ready(
            (web_request.get_args() or {}).get("language"))
        if self._on_printer:
            try:
                await lowprio.run(i18n.write_file, self._lang_dir, code)
            except OSError as e:
                raise self.server.error(
                    i18n.t("srv.cmp.language_unsaved", why=e.strerror or e),
                    500)
            i18n.set_language(code)
        return {"language": i18n.language()}

    async def on_exit(self) -> None:
        """Moonraker about to close (it calls this first, then closes its
        API, its connection to Klipper and only then the components): on
        the printer the light can be put back only now."""
        if self._on_printer:
            await self._light.close()

    async def close(self) -> None:
        """Moonraker shutting down or restarting (it reuses the process):
        stop the settings watcher and whatever else is in flight. Stopping
        on purpose isn't a failed start (bootguard.py)."""
        # Closed: never another notification (standalone: a printer
        # removed, or Reset; its connection closing after this reads as
        # lost, which would send Connection lost 10 minutes on)
        self._closed = True
        if self._guard is not None:
            self._guard.stopped()
        ErrorLog.remove(self)
        live = getattr(self, "_rtsp_live", None)
        if live is not None:
            # (the camera bridge: its FFmpeg ends, whoever watches is let go)
            live.close()
        # Diagnostics being gathered or sent: their threads end at their
        # next step (they'd outlive the restart, not see a print start,
        # and keep Moonraker from stopping)
        self._diag_cancel = True
        self._job_file_stop.set()
        up = (self._diag_file or {}).get("up")
        if up is not None:
            up.stop()
        # (before the tasks go, and the connection)
        await self._light.close()
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()
        # (cancelled before it ran: its own finally never cleared this)
        self._ext_retrying = False
        self._repick_waits = False
        self._diag_pending = False
        lost = getattr(self, "_lost_task", None)
        if lost is not None:
            lost.cancel()
            self._lost_task = None
        if self._on_printer and getattr(self.server, "host", None):
            # On the printer: the API connection load_component opened,
            # and the debug logging listener it holds
            forget = getattr(self.server, "forget", None)
            if forget is not None:
                forget()
            await self.server.client.close()

    async def component_init(self) -> None:
        """Moonraker, on the printer, once its components are loaded:
        start reading the printer over its API (load_component)."""
        if self._on_printer and getattr(self.server, "host", None):
            self.server.client.start()
        if self._on_printer:
            i18n.warm()     # (set_language began it, unless in moonraker.conf)
            # (debug logging: the memory in use every 30 s)
            debuglog.start_memory_log("Moonraker, Pushraker in it")
            # A diagnostics download from before a restart: kept for the
            # rest of its 24 hours (older ones deleted)
            self._diag_find()
        self.remind_restore()
        if self._guard is not None:
            self._spawn(self._steady())
        if self._on_printer:
            self._spawn(self._update_loop())

    async def _steady(self) -> None:
        """Moonraker running steadily with Pushraker: a good start."""
        await asyncio.sleep(bootguard.STABLE)
        if self._guard is not None:
            self._guard.good()

    def _legacy_options(self, config: ConfigHelper) -> Dict[str, str]:
        """The options of a [pushraker] section that carries the
        notifications itself (URLs may refer to Moonraker's secrets)."""
        out: Dict[str, str] = {}
        for key in ("name", "snapshot_url", "layers_complete",
                    "first_layer_objects", "filament_change_events",
                    "timezone", "min_level", "settle_time", "repeat_interval",
                    "spoolman_url", "filament_low_percent",
                    "filament_low_grams", "filament_unknown", "driver_temp",
                    "reconnect_minutes",
                    "web_ui_url", "web_ui_label", "camera_url",
                    "macro_priority", "reconnected_priority",
                    "error_index_url", "buttons", "console", "external_gcode", "update_times",
                    "update_days", "update_notify", "update_ignore"):
            v = config.get(key, None)
            if v is not None:
                out[key] = str(v)
        for rid in ROW_IDS:
            for key in (rid, f"{rid}_email", f"{rid}_webhook"):
                for k in (key, f"{key}_names"):
                    v = self._option(config, k)
                    if v:
                        out[k] = v
        return out

    def _apply_options(self, opts: Dict[str, str]) -> None:
        """Set everything that depends on the settings (the options the
        generated Moonraker config used to hold). Safe to call again: a
        changed settings file replaces the destinations in place."""
        def get(key: str, default: str) -> str:
            return str(opts.get(key, default))

        def num(key: str, default: float, lo: float, hi: float) -> float:
            try:
                return min(hi, max(lo, float(get(key, str(default)))))
            except ValueError:
                return default
        # The destinations first: a bad address leaves everything as it was
        rows: Dict[str, Tuple[str, List[Destination]]] = {}
        customs = [cfgmod.custom_rid(c["name"])
                   for c in (self.settings or {}).get("custom") or []]
        push_base: Dict[str, str] = {}
        # An address a row had before keeps its service: making each one
        # again (every row's, at every save and every reload) is most of
        # what applying the settings costs. By row and address, so no
        # two rows ever share one
        free = {k: list(v) for k, v in
                getattr(self, "_row_services", {}).items()}
        used: Dict[Tuple[str, str], List[Any]] = {}
        for rid in list(ROW_IDS) + customs:
            image = ""
            dests: List[Destination] = []
            # Each destination a line of its own ("<image>, <url>"); its
            # name on the same line of <key>_names
            for key, email, value, dname in (
                    (k, e, line, (str(opts.get(cfgmod.option_key(k, "names"))
                                       or "")
                                  .split("\n") + [""] * 99)[i])
                    for k, e in (
                        (rid, False),
                        (cfgmod.option_key(rid, "email"), True),
                        (cfgmod.option_key(rid, "webhook"), False))
                    for i, line in enumerate(
                        (opts.get(k) or "").split("\n"))):
                if not value:
                    continue
                kind, _, url = value.partition(",")
                kind, url = kind.strip(), url.strip()
                if kind not in IMAGE_KINDS or not url:
                    raise ValueError(
                        f"{key}: expected '<render|snapshot|spool|none>, "
                        "<url>'")
                had = free.get((key, url))
                if had:
                    ap = had.pop()
                else:
                    ap = apprise.Apprise()
                    if not ap.add(url):
                        raise ValueError(f"{key}: invalid notification URL")
                    answers.limit(ap)
                    for srv in ap:
                        srv.socket_read_timeout = max(
                            srv.socket_read_timeout, SEND_READ_TIMEOUT)
                        srv.socket_connect_timeout = max(
                            srv.socket_connect_timeout, SEND_CONNECT_TIMEOUT)
                used.setdefault((key, url), []).append(ap)
                channel = "email" if email else \
                    services.kind_of(url) or url.split(":", 1)[0]
                channel = {"ntfys": "ntfy", "pntfy": "ntfy",
                           "pover": "pushover",
                           "gotifys": "gotify",
                           "tgram": "telegram", "discordwh": "discord",
                           "discorddm": "discord", "json": "webhook",
                           "jsons": "webhook"}.get(
                    channel, channel)
                image = image or kind
                dests.append(Destination(channel, ap, email, dname, url))
                if key == rid:
                    push_base[rid] = "\n".join(
                        x for x in (push_base.get(rid), url) if x)
            if dests:
                rows[rid] = (image, dests)
        self.rows = rows
        self._row_services = used
        self.name: str = get("name", "Printer")
        self.snapshot_url: Optional[str] = opts.get("snapshot_url") or None
        # A notification's own camera, where it has one (by template key)
        self.snapshot_urls: Dict[str, str] = {
            k[len("snapshot_url_"):]: v for k, v in opts.items()
            if k.startswith("snapshot_url_") and v}
        # "Layer N complete" is reported when layer N + 1 starts
        self.layers_complete: int = int(num("layers_complete", 2, 1, 3))
        # Print-by-object: "layer N complete" for each object, or once
        self.first_layer_objects: str = get("first_layer_objects", "each")
        # The Klipper console lines about sends: all, failures or none
        self.console_mode: str = get("console", "all")
        # Print-by-object: Print complete for each object, or once
        self.complete_objects: str = get("complete_objects", "each")
        # A row's push addresses (one a line, a push destination each) at
        # another priority, for a template that sets its own ({% set
        # priority = "max" %}): "<row>@<priority>"
        self.priority_urls: Dict[str, str] = {
            k: v for k, v in opts.items() if "@" in k and v}
        # ...and each row's own (for a topic a template or the editor sets)
        self.priority_urls.update(push_base)
        # Which of loaded / unloaded the Filament loaded / unloaded row sends
        self.filament_change_events = {
            e.strip() for e in get(
                "filament_change_events", "loaded,unloaded").split(",")}
        self.tz: Optional[datetime.tzinfo] = None
        # A time zone a template set ({% set timezone = ... %}), for the
        # render running in this thread
        # (made once: a render running while the settings are applied
        # again keeps its own)
        if not isinstance(getattr(self, "_tz_here", None), threading.local):
            self._tz_here = threading.local()
        tz_name = get("timezone", "")
        if tz_name:
            try:
                from zoneinfo import ZoneInfo
                self.tz = ZoneInfo(tz_name)
            except Exception as e:
                logging.warning("[pushraker] time zone %s "
                                "unavailable, ETA shown as time left only: %s",
                                tz_name, i18n.in_english(e))
        self.min_level: int = int(num("min_level", 1, 1, 9))
        self.settle_time: float = num("settle_time", 3., 0., 3600.)
        self.repeat_interval: float = num("repeat_interval", 60., 0., 1e9)
        self.spoolman_url: str = get("spoolman_url", "").rstrip("/")
        self.filament_low_percent: float = num(
            "filament_low_percent", 10., 0., 100.)
        self.filament_low_grams: float = num("filament_low_grams", 50., 0., 1e9)
        # Warn at print start about a loaded spool Spoolman shows at 0 g
        # ("amount unknown"); off for people who don't track weights
        self.filament_unknown: bool = get(
            "filament_unknown", "true").strip().lower() in ("true", "1", "yes")
        # The option is driver_temp: driver_hot is the row
        self.driver_hot: float = num(
            "driver_temp", DRIVER_HOT_DEFAULT, 40., 150.)
        # Dryer humidity high: a chamber at or over this (%RH) while it
        # isn't drying (the row: dryer_humid)
        self.dryer_humidity: float = num("dryer_humidity", 40., 10., 90.)
        # Bed cooled: below this after a print ends (the row: bed_cooled)
        self.bed_cool: float = num(
            "bed_cool_temp", BED_COOL_DEFAULT, 20., 100.)
        # Connection lost / restored: unreachable at least this many minutes
        self.reconnect_minutes: float = num("reconnect_minutes", 10., 1.,
                                            1440.)
        # Upcoming pause: this many layers before a pause in the file
        self.upcoming_layers: int = int(num("upcoming_pause_layers", 3,
                                            1, 10))
        # Status report: every this many minutes of print time
        self.report_interval: float = num("report_interval", 30., 1., 720.)
        self.web_ui_url: str = get("web_ui_url", "")
        # The link's name: the printer's app ("Handy app"), or "" for "Web
        # UI" (said when it is sent: a text asked for here, as Moonraker
        # loads Pushraker, had to wait for the language file)
        self.web_ui_label: str = get("web_ui_label", "")
        self.camera_url: str = get("camera_url", "")
        # The Buttons/links tab, for links in the text: {"slots": [[kind,
        # title, url]], "fault": [kind, title, url] or None}
        try:
            self.buttons: Optional[Dict[str, Any]] = json.loads(
                get("buttons", "")) if get("buttons", "") else None
        except ValueError:
            self.buttons = None
        if opts.get("error_index_url"):
            self.error_index_url = opts["error_index_url"]
        # RESPOND PREFIX=notify MSG="title || message || priority"
        self.macro_priority: str = get("macro_priority", "default")
        # Connection lost / restored: restored at the row's priority, lost
        # one step above it
        self.reconnected_priority: str = get("reconnected_priority",
                                             "default")
        # External notifications from G-code and macros (RESPOND
        # PREFIX=notify, notify_custom): allowed unless turned off; the
        # incoming webhooks are separate
        self.external_gcode: bool = get(
            "external_gcode", "true").strip().lower() in ("true", "1", "yes")
        # Time-left method: "" means the printer's default
        self.time_left_method: str = get("time_left", "")
        # Software updates: when to check, notify on changes or always,
        # the update manager entries left out. A hand edit that can't be
        # read falls back to the default, with a warning.
        try:
            self.update_times = updmod.parse_times(
                get("update_times", updmod.DEFAULT_TIMES))
        except ValueError as e:
            logging.warning("[pushraker] update_times: %s", i18n.in_english(e))
            self.update_times = updmod.parse_times(updmod.DEFAULT_TIMES)
        try:
            self.update_days = updmod.parse_days(
                get("update_days", updmod.DEFAULT_DAYS))
        except ValueError as e:
            logging.warning("[pushraker] update_days: %s", i18n.in_english(e))
            self.update_days = updmod.parse_days(updmod.DEFAULT_DAYS)
        notify = get("update_notify", updmod.DEFAULT_NOTIFY).strip().lower()
        self.update_notify = notify if notify in updmod.NOTIFY \
            else updmod.DEFAULT_NOTIFY
        self.update_ignore = updmod.ignore_list(get("update_ignore", ""))
        logging.info("[pushraker] enabled: %s", ", ".join(
            f"{rid} ({'+'.join(d.channel for d in dests)})"
            for rid, (_, dests) in self.rows.items()) or "none")
        if getattr(self, "_job_active", False):
            # Something that needs the whole file, turned on mid-print
            self._job_file_read(self._file_wants())
        if hasattr(self, "_light"):
            self._light_look()

    def _init_state(self) -> None:
        self._driver_hot_sent = False
        # Custom notifications: each condition's last state, when each was
        # last sent (and in which print job), the last error logged
        self._custom_was: Dict[str, bool] = {}
        self._custom_sent: Dict[str, float] = {}
        self._custom_job: Dict[str, Tuple[int, int]] = {}
        # Resumes so far (which pause a look into one belongs to), and
        # those that were told: "once per print job, again after a pause"
        self._resumes = 0
        self._resumes_told = 0
        self._custom_err: Dict[str, str] = {}
        # A When that ran past its time, as it was: skipped until changed
        self._custom_stuck: Dict[str, str] = {}
        # One the computer was too busy for: its When, when to look at it
        # again, and how long that wait was
        self._custom_wait: Dict[str, Tuple[str, float, float]] = {}
        # Events custom notifications can be evaluated at: the layer, 1% of
        # progress, toolhead and excluded objects last seen in the job
        self._ev_layer = 0
        self._ev_pct = 0
        self._ev_tool = ""
        self._ev_excluded: Set[str] = set()
        # Every object excluded in this print job (Klipper may forget
        # them when the print ends: Print complete still says how many)
        self._excluded_seen: Set[str] = set()
        # pushraker's own console lines, and how many events are being
        # evaluated (a flood of console lines isn't rendered one each)
        self._own_lines: Deque[str] = collections.deque(maxlen=50)
        self._ev_busy = 0
        self._ev_dropped = False
        # pushraker.*: what each notification sent since pushraker started
        # (by its row: at, count, job, job_count, failed, failed_count),
        # the last one sent, and when pushraker started
        self._sent: Dict[str, Dict[str, Any]] = {}
        self._sent_last: Optional[str] = None
        self._sent_last_at = 0.
        self._boot_at = time.time()
        # A custom notification's When as last evaluated
        self._custom_state: Dict[str, bool] = {}
        # Each "for 3 minutes" of a When: how long it has been true. Kept
        # in a file: the ones that have been for their time (by name: the
        # When, their numbers), so that a restart doesn't send them again
        self._holds: Dict[str, jj.Holds] = {}
        self._holds_kept: Optional[Dict[str, Tuple[str, List[int]]]] = None
        self._holds_disk: Dict[str, Tuple[str, List[int]]] = {}
        self._holds_saved_at: Optional[float] = None
        # job.pause: the pause now (planned in the file or not)
        self._pause_now: Optional[Dict[str, Any]] = None
        # What waits for a person and is repeated until dealt with
        # (_remind_begin), and as kept for a restart of Pushraker
        self._remind: Optional[Dict[str, Any]] = None
        self._remind_kept: Optional[Dict[str, Any]] = None
        self._pause_at: Any = None      # the file position it paused at
        # The last of the file's pauses it came to, by index (-1: none yet)
        self._pause_last = -1
        # Where layer 1 began (or this print was joined): (print time, place
        # in the file), for how fast the print goes (_pace)
        self._pace_from: Optional[Tuple[float, int]] = None
        # Why the print job paused: what a macro said (notify_pause), an
        # MMU (Happy Hare, AFC), a runout sensor that just ran out, the
        # recent console errors
        self._pause_said: Optional[Tuple[float, str]] = None
        self._console_errors: Deque[Tuple[float, str]] = \
            collections.deque(maxlen=5)
        # MMU errors heard in the console (when, plugin, error), and those
        # its status may still show later: AFC's shows one message at a time
        self._mmu_console: Deque[Tuple[float, str, Dict[str, Any]]] = \
            collections.deque(maxlen=5)
        self._mmu_heard: Set[Tuple[str, str]] = set()
        self._runout_sensors: List[str] = []
        # Each runout sensor's last filament_detected, and when it last went
        # from filament to none (monotonic)
        self._runout_state: Dict[str, Optional[bool]] = {}
        self._runout_at: Dict[str, float] = {}
        self._afc_on = False
        self._hh_on = False         # Happy Hare (its object: mmu)
        self._filament_job = 0      # bumped per job; stops an old watcher
        # Print jobs started: "once per print job" (the time after a print
        # job ends still counts as that job)
        self._job_number = 0
        self._job_map: List[Any] = []       # extruder_map_table at start
        self._job_tools: Set[int] = set()   # slicer filaments the job uses
        self._job_weights: Dict[int, float] = {}  # grams per slicer filament
        self._switched_to: Set[int] = set() # channels refilled from
        self._job_ptc: Dict[str, Any] = {}  # print_task_config at start
        # Filament still needed is measured, not estimated: the slicer's
        # total for each slicer filament minus what Spoolman says its spools
        # used since the print job started (see _need_now)
        self._job_progress0 = 0.            # file progress the watch began at
        self._spool_start: Dict[int, float] = {}   # spool id -> g at start
        self._spool_now: Dict[int, float] = {}     # spool id -> g, latest
        # spool id -> g it may have lost before it was first read
        self._spool_before: Dict[int, float] = {}
        self._tool_spools: Dict[int, Set[int]] = {}  # slicer filament -> spools
        # Email thread of the current print: {"id", "file"}; kept across
        # restarts so a power-loss recovery continues the same thread
        self._thread: Optional[Dict[str, str]] = None
        self._job_ended = -1e9   # monotonic time the last job finished
        self._pack_used: List[Tuple[str, Dict[int, Optional[int]]]] = []
        self._klipper_version: Optional[str] = None
        # Bumped when a job starts or ends: an await that outlives its job
        # (seeding, the filament watch) checks it and gives up
        self._job_gen = 0
        # Klipper keeps print_stats.exception after a fault-pause is
        # resumed; the fault is over, and must not colour a later pause or
        # cancel. A new fault arrives as an exception event and clears this.
        self._stale_fault: Optional[FaultKey] = None
        self._pl_file = ""       # file of the print a power loss stopped
        # Spools already reported as running low (spool id -> time)
        self._low_sent: Optional[Dict[str, float]] = None
        # The boot that had its Printer on notification (its boot ID)
        self._boot_seen = ""
        self._tasks: Set[asyncio.Task] = set()
        # Faults already reported: key -> monotonic time
        self._faults_sent: Dict[FaultKey, float] = {}
        # Send order per channel (see ChannelGate); channels are independent
        self._gates: Dict[str, ChannelGate] = {}
        self._faults_pending: Set[FaultKey] = set()
        self._last_fault_send = 0.
        self._ready_once = False
        self._hostname = ""          # Klipper's (printer.info)
        # The files' own metadata (pushraker.gmeta), per file version
        self._gmeta_cache: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
        self._gmeta_lock = threading.Lock()
        # (one thumbnail read at a time: two notifications of one file
        # would write the same picture)
        self._thumb_lock = threading.Lock()
        # Camera servers Moonraker doesn't know, found at Klippy ready
        self._found_cams: Dict[str, Dict[str, str]] = {}
        # Moonraker webcams whose snapshot gave no picture at Klippy ready
        self._bad_webcams: Set[str] = set()
        # Each notification's last send, for its "at most one every"
        self._last_sent: Dict[str, float] = {}
        # Progress as one message that is updated: each print's record, when
        # the next update is due, when the next picture that needs the light
        # is, the places that asked to wait, those a failure was said of
        self._onemsgs: List[Dict[str, Any]] = []
        self._onemsg_read = False
        self._onemsg_saved: Optional[str] = None
        self._onemsg_file: Optional[asyncio.Lock] = None
        self._onemsg_due = 0.
        self._onemsg_lit = 0.
        self._onemsg_wait: Dict[str, float] = {}
        self._onemsg_failed: Set[str] = set()
        self._bed_watching = False
        # The printer's web pages (pushraker.discover.web_pages), for the
        # page's UI link "Fill in"; found at Klippy ready
        self._web_pages: List[Dict[str, Any]] = []
        self._status_seen = True     # logged after each Klippy ready
        # Per-job state
        self._job_active = False
        self._job_done_sent = False
        self._first_layer_sent = False
        self._layer_started_sent = False
        # Pre-print calibrations of this job: their names (for the started
        # notification), the ones still to run, the one running now
        self._pp_names: List[str] = []
        self._pp_pending: set = set()
        self._pp_running: Optional[Tuple[str, Optional[int]]] = None
        self._pp_sent = True
        # The generic pre-print watch (pushraker.preprint), during a job's
        # start routine on printers without detection of their own
        self._ppw: Optional[preprint.PreprintWatch] = None
        self._milestones_sent: Set[int] = set()
        # Print time (which stops while paused) the next status report is
        # due at; None until the job's first status update sets it
        self._report_next: Optional[float] = None
        self._gcode_bytes: Tuple[Any, Any] = (None, None)
        self._job_filename = ""
        # Print-by-object: the object being printed, the layer each began
        # on, and the objects already reported
        self._by_object = False
        # When the print job's file was sliced (its header)
        self._job_sliced: Optional[datetime.datetime] = None
        # Pauses in the print job's file (jobfile.py) and the ones
        # already reported, by index
        self._job_pauses = jobfile.Pauses()
        self._pauses_seen: Set[int] = set()
        self._obj_cur: Optional[str] = None
        self._obj_start: Dict[str, int] = {}
        self._obj_first_sent: Set[str] = set()
        # The printer behind the object list, known at Klipper's ready
        # Before it connects: the harness chosen for it, if any (its name,
        # its maker's app for the buttons), else the generic printer
        self.printer: printers.Printer = printers.Printer([])
        if self._harness:
            try:
                self.printer = guarded(printers.detect(
                    [], self._on_printer, self._harness))
            except Exception:
                pass
        # The slicer's settings from the job's file (per-filament
        # temperatures, materials, names; templating.slicer_settings)
        self._job_slicer: Dict[str, str] = {}
        # The file's M73 R lines (byte offset -> minutes remaining), for the
        # m73 method; the print time when layer 1 began (first_layer)
        self._job_m73: List[Tuple[int, float]] = []
        # The searches of the job's file (jobfile.py), begun when something
        # needs them: what was searched for -> its task
        self._job_read: Dict[str, "asyncio.Future[Any]"] = {}
        # The light on for pictures (lights.py), and on ahead of a print's
        # end: over once this is set
        self._light = lights.PictureLight(
            lambda: self.printer.light(), self._light_ask, self._light_send,
            lambda: self.printer.light_direct and self._light_request,
            self._light_free, self._light_ready, self._spawn, self._light_keep,
            lambda: lights.load(self._light_path), self._light_config)
        # Its section of Klipper's configuration, by its name
        self._light_section: Dict[str, Any] = {}
        # The printer's own request for the light is there (looked up:
        # _light_probe); until that's known, SET_LED
        self._light_request = self._light_looked = False
        self._ahead: Optional[asyncio.Event] = None
        self._ahead_next: Optional[float] = None
        self._ahead_said = ""
        self._same_host: Dict[
            str, "asyncio.Task[Optional[bool]]"] = {}
        self._job_read_at = 0.
        self._job_file: Optional[Tuple[str, int]] = None
        self._job_file_stop = threading.Event()
        self._layer1_pd: Optional[float] = None
        self._status: Dict[str, Dict[str, Any]] = {
            "print_stats": {}, "virtual_sdcard": {}, "print_task_config": {},
            "exclude_object": {}, "machine_state_manager": {},
            "idle_timeout": {}, "toolhead": {}, ACE_OBJECT: {}}
        self._cal_busy_at = 0.      # when Klipper was last seen busy
        self._idle_was = ""         # idle_timeout.state last seen
        # Filament loaded / unloaded: last reported filament_exist per
        # toolhead (None until seeded at klippy_ready), the filament each
        # toolhead last had (to name what was unloaded), pending changes
        self._exist_seen: Optional[List[bool]] = None
        self._exist_names: Dict[int, str] = {}
        self._exist_gen = 0
        self._exist_gens: Dict[int, int] = {}
        # The Snapmaker U1's feeders (filament_feed left/right): each
        # toolhead's channel_state; loading and unloading from the screen
        # end in load_finish / unload_finish while filament_exist stays
        # true (the filament is still in the inlet)
        self._feeds: List[str] = []
        self._feed_state: Dict[Tuple[str, str], str] = {}
        # Last filament change reported per toolhead: (loaded, when)
        self._fil_said: Dict[int, Tuple[bool, float]] = {}
        # Chamber: the printer's heater_generic objects, whether it has
        # Snapmaker's chamber sensor / purifier / a DragonBreath (found at
        # klippy_ready), and this job's chamber state (see _track_chamber)
        self._ch_heaters: List[str] = []
        self._ch_sensor = False
        self._ch_purifier = False
        self._ch_device = False
        # The DragonBreath heater outside a print job (_idle_heater_faults)
        self._db_idle: Dict[str, Any] = {}
        # Filament dryers Klipper has (pushraker.dryers), one watch each
        self._dryers: List[dryers.DryerWatch] = []
        self._ch: Dict[str, Any] = {}
        self._calibrating: Optional[int] = None  # main_state of a running one
        self._refills = 0      # refills from a backup spool seen so far
        # multiACE (see _track_ace): found at klippy_ready; the last
        # head_source seen; heads with a runout being held; slots already
        # reported empty this job
        self._ace_on = False
        self._ace_src: Dict[str, Any] = {}
        self._ace_runouts: Set[int] = set()
        self._slot_empty_sent: Set[Tuple[int, int]] = set()
        # AFC's lane objects, found at klippy_ready (printers/afc.py
        # tracks what changes on them)
        self._afc_lanes: List[str] = []
        self._cal_action: Optional[int] = None   # its last action_code
        self._cal_hold = 0                       # bumps on every action change

    # ---- settings: pushraker.conf, the page's endpoints ---------------------

    def _first_settings(self) -> Dict[str, Any]:
        assert self.store is not None
        if len(self.import_settings) == 2:
            sec = self.import_secrets if len(self.import_secrets) == 2 \
                else ["", ""]
            try:
                s = cfgmod.import_ini(self.import_settings[0],
                                      self.import_settings[1], sec[0], sec[1],
                                      name=self.store.default_name)
                if s["enabled"] or s["destinations"]:
                    logging.info("[pushraker] settings moved over "
                                 "from %s [%s]", *self.import_settings)
                    return s
            except Exception as e:
                logging.warning("[pushraker] older settings not "
                                "read: %s", i18n.in_english(e))
        return self.store.load()

    def _retire(self) -> None:
        for path in self.retire_files:
            if os.path.isfile(path):
                try:
                    os.replace(path, path + ".old")
                    logging.info("[pushraker] %s renamed to %s.old "
                                 "(an older setup's; Pushraker replaces it)",
                                 path, path)
                except OSError as e:
                    logging.warning("[pushraker] %s: %s", path,
                                    i18n.in_english(e))

    async def _env(self) -> cfgmod.Env:
        """What the printer offers right now."""
        cams: Dict[str, Dict[str, str]] = {}
        try:
            wc = self.server.lookup_component("webcam", None)
            if wc is not None:
                found = wc.get_webcams()
                if inspect.isawaitable(found):    # sync in Moonraker 0.9+
                    found = await found
                chosen = self._chosen_cameras()
                for name, cam in dict(found).items():
                    if not getattr(cam, "enabled", True):
                        continue
                    # A webcam that can't give a picture (an embedded web
                    # page, or a snapshot address that gave none at Klippy
                    # ready): not offered, unless already chosen (its
                    # notifications then say why there's no picture)
                    # (an RTSP stream counts whatever its service says:
                    # Mainsail has no RTSP service to pick)
                    rtsp_url = str(getattr(cam, "stream_url", "") or "") \
                        .lower().startswith(("rtsp://", "rtsps://"))
                    bad = str(name) not in chosen and str(name) in getattr(
                        self, "_bad_webcams", ())
                    if bad and rtsp_url:
                        # (its snapshot address gives nothing, its stream
                        # may: offered as that alone)
                        url = str(cam.stream_url)
                        cams[f"{name} (RTSP)"] = {"snapshot": url,
                                                  "stream": url,
                                                  "also": "rtsp"}
                        continue
                    if bad or (str(name) not in chosen and not rtsp_url
                               and str(getattr(cam, "service", "") or "")
                               .lower() in NO_PICTURE_SERVICES):
                        continue
                    snap = str(getattr(cam, "snapshot_url", "") or "")
                    stream = str(getattr(cam, "stream_url", "") or "")
                    if snap:
                        # Moonraker roots a partial URL on its own default
                        # host; a local address becomes 127.0.0.1 here
                        # (Moonraker's convert_local runs `ss`, which some
                        # printers lack: the Creality Hi)
                        try:
                            snap = await cam.get_snapshot_url(
                                convert_local=False)
                        except Exception:
                            if "://" not in snap:
                                snap = f"http://{discover.netloc(self._host)}/" + snap.lstrip("/")
                        snap = await self.eventloop.run_in_thread(
                            discover.local_url, snap, self._host)
                    rtsp = stream.lower().startswith(("rtsp://", "rtsps://"))
                    if not snap and stream:
                        # No snapshot address: a frame from the stream (an
                        # MJPEG stream; RTSP through the FFmpeg plugin;
                        # HLS and WebRTC say they can't)
                        snap = stream if "://" in stream else \
                            f"http://{discover.netloc(self._host)}/" + stream.lstrip("/")
                    cams[str(name)] = {"snapshot": snap, "stream": stream}
                    if rtsp and snap != stream:
                        # Its RTSP stream too, as a source of its own (the
                        # FFmpeg plugin reads it): chosen where preferred
                        cams[f"{name} (RTSP)"] = {"snapshot": stream,
                                                  "stream": stream,
                                                  "also": "rtsp"}
        except Exception as e:
            logging.warning("[pushraker] webcams: %s", i18n.in_english(e))
        # The printer's own, then camera servers Moonraker doesn't know
        # (found at Klippy ready): never one Moonraker already has
        try:
            extra = dict(self.printer.cameras())
        except Exception as e:
            logging.warning("[pushraker] printer cameras: %s",
                            i18n.in_english(e))
            extra = {}
        extra.update(self._found_cams)
        for name, cam in extra.items():
            if name in cams or any(
                    discover.same_url(cam.get("snapshot", ""),
                                      c.get("snapshot", ""))
                    for c in cams.values()):
                continue
            cams[name] = dict(cam)
        spoolman = ""
        try:
            sm = self.server.lookup_component("spoolman", None)
            url = str(getattr(sm, "spoolman_url", "") or "") if sm else ""
            spoolman = re.sub(r"/api(/v\d+)?/?$", "", url.rstrip("/"))
        except Exception:
            spoolman = ""
        return cfgmod.Env(cameras=cams, spoolman_url=spoolman,
                          error_index_url=self.error_index_url,
                          name=self.store.default_name if self.store
                          else self.name,
                          rows_unavailable=self.printer.rows_unavailable,
                          app_urls=list(getattr(self.printer, "app_urls",
                                                None) or []),
                          bridge_url=self._bridge_url(),
                          mute_url=self._mute_url(),
                          fault_codes=self._fault_codes(),
                          mmu_ui=self._mmu_ui(),
                          printer_host=self._probe_host() or "",
                          ui_path=str(getattr(self.printer, "web_page", "")
                                      or "").partition("{host}")[2],
                          rows_missing=self.printer.missing_rows()
                          | self._missing_services(),
                          ntfy_token=ntfy is None or ntfy.apprise_has_token(),
                          # The profile's own (the U1) or stock Klipper's
                          # (printers.Printer.generic_preprint: the Hi)
                          preprint=bool(self.printer.preprint_calibrations
                                        or getattr(self.printer,
                                                   "generic_preprint",
                                                   False)),
                          time_methods=[
                              {"id": m, "label": l, "help": h}
                              for m, (l, h) in self._time_methods().items()],
                          time_default=self.printer.time_default,
                          picture_light=bool(self.printer.light()),
                          mmu=bool(getattr(self.printer, "mmu_mods", None)),
                          own_spools=self._knows_spools(),
                          spool_notes=self.printer.spool_notes(self._status)
                          if self._knows_spools() else {},
                          known=self._printer_known)

    # The printer has said what it is, and its harness is here, since
    # Pushraker started (_on_klippy_ready)
    _printer_known = False

    def _cameras_known(self) -> bool:
        """Whether the cameras in self.env are all the printer has: it's
        connected, and they were looked for."""
        up = getattr(getattr(self.server, "client", None), "connected", None)
        return self.env.known and (up is None or up.is_set()) \
            and getattr(self, "_cams_checked", False)

    # The language the settings were last applied in: some of what is made
    # of them is text (the buttons' names, a destination's problem)
    _applied_in = ""

    async def _reload(self, why: str) -> None:
        """Read pushraker.conf and apply it. Settings that don't pass
        validation keep the last applied ones (the page shows why)."""
        if self.store is None:
            return
        env = await self._env()
        # (read and taken over with nothing in between: a save made while
        # the cameras are asked is in what is read)
        stored = self._stored()
        if stored is None:
            return
        self.env = env
        self._applied_in = i18n.language()
        # (the maker's error page: by the model as it is now)
        self._error_index_for = (None, "")
        self.settings = self._in_use(self._universal_in(stored))
        damage = self.store.damage()
        # (the camera bridge's address, by the settings and cameras just
        # read: at a start there were none when the cameras were listed,
        # and a camera that only sends RTSP got no Live Camera button)
        self.env.bridge_url = self._bridge_url(self.settings, self.env)
        self.env.mute_url = self._mute_url(self.settings)
        self.env.mmu_ui = self._mmu_ui(self.settings)
        await self._mainsail_link()
        fixes: List[Dict[str, Any]] = []
        try:
            self.settings, fixes, err = cfgmod.usable(self.settings,
                                                      self.env)
        except Exception as e:
            err = f"unreadable ({e})"
        if err and self.rows:
            logging.warning("[pushraker] settings need attention "
                            "(%s); keeping the last applied ones",
                            i18n.in_english(err))
            return
        # At a start there are no last applied ones: what's stored is
        # applied as far as it can be, never nothing
        try:
            opts = cfgmod.render_options(self.settings, self.env)
            self._apply_options(opts)
        except Exception as e:
            logging.error("[pushraker] settings not applied: %s",
                          i18n.in_english(e))
            return
        if damage and damage != self._damage_said:
            # (through what is left to send with; the page says it too)
            self._pushraker_error(
                i18n.t("srv.cmp.damaged", file=", ".join(damage)),
                i18n.t("srv.cmp.damaged.last" if all(damage.values())
                       else "srv.cmp.damaged.lost"), key="damaged")
        self._damage_said = damage
        said = "; ".join(
            f"{f['field']} can't be {f['was']!r} ({f['why']}): using "
            f"{f['now']!r}" for f in fixes)
        said = "; ".join(x for x in (said, err) if x)
        if said and said != self._stored_said:
            logging.error("[pushraker] pushraker.conf needs attention: %s",
                          i18n.in_english(said))
        self._stored_said = said
        self._stored_fixes = (fixes, getattr(self.store, "saves", 0))
        await self._history_own()
        self._maint_follow()
        logging.info("[pushraker] settings applied (%s)", i18n.in_english(why))
        await self._push_hooks()

    # (said once that the settings can't be read, until they can)
    _unread_said = False

    def _stored(self) -> Optional[Dict[str, Any]]:
        """The settings as stored; None when a file that is there can't
        be read now (too many open files, say): what was applied last
        stays, and the watcher tries again."""
        assert self.store is not None
        try:
            stored = self.store.load()
        except OSError as e:
            if not self._unread_said:
                logging.warning("[pushraker] settings not read (%s): trying "
                                "again%s", e, ", the last ones used "
                                "meanwhile" if self.settings else "")
            self._unread_said = True
            return None
        self._unread_said = False
        return stored

    async def _history_own(self) -> None:
        """Enable notification history (General): off, this printer's own
        notifications are deleted and no more are kept (the system
        notifications are kept whatever it says)."""
        own = (self.settings or {}).get("history_enabled", True) is not False
        self.history.own = own
        if not own:
            await lowprio.run(self.history.clear, "own")

    async def _mainsail_link(self) -> None:
        """Mainsail's "Push notifications" sidebar link (sidebar.py): added
        when the settings say shown (off by default), and taken out again
        when they don't.
        Written only when that changes, in Moonraker's "config" root (where
        Mainsail reads .theme from)."""
        if self.store is None:
            return
        want = (self.settings or {}).get("mainsail_link") == sidebar.SHOWN
        if want == self._sidebar_want:
            return
        if not self._on_printer:
            # (remembered only once it is so on the printer: one that
            # couldn't be reached is written at the next look)
            done, msg = await self._sidebar_write(want)
            if done:
                self._sidebar_want = want
            if msg:
                logging.info("[pushraker] %s", i18n.in_english(msg))
            return
        root = ""
        try:
            root = self.server.lookup_component("file_manager") \
                .get_directory("config")
        except Exception:
            pass
        root = root or os.path.dirname(self.store.settings_path)
        try:
            msg = await self.eventloop.run_in_thread(sidebar.apply, root,
                                                     want)
            self._sidebar_want = want
        except Exception as e:
            msg = f"Mainsail sidebar link not changed: {e}"
        if msg:
            logging.info("[pushraker] %s", i18n.in_english(msg))

    # Standalone: the plugins the user turned off for this printer
    # (Pushraker › Plugins and harnesses › Settings), from the host
    plugins_off: Callable[[], Iterable[str]] = staticmethod(lambda: ())

    def _plugins_off(self) -> frozenset:
        try:
            return frozenset(self.plugins_off() or ())
        except Exception:
            return frozenset()

    # This printer's MMU's web panel (an MMU plugin's MMU_UI: one place,
    # or the places it may be, tried in order), where it answered at
    # Klippy ready: [{"name", "port", "path"}]
    _mmu_ui_found: List[Dict[str, Any]] = []

    def _probe_host(self) -> str:
        """The printer's address on its network, as a phone there reaches
        it: standalone, the one Pushraker connects to; on the printer, its
        own (never 127.0.0.1: a panel only there can't be opened from a
        phone)."""
        if not self._on_printer:
            return str(self._host or "")
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # No packet is sent: this only picks the outgoing interface
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return ""
        finally:
            s.close()

    def _web_port(self) -> Optional[int]:
        """The printer's web page's port (the UI link's), None for 80."""
        try:
            return urllib.parse.urlsplit(
                str(self.settings.get("printer_url") or "")).port
        except ValueError:
            return None

    @staticmethod
    def _answers(url: str, name: str = "") -> bool:
        """The panel answers at url (blocking, in a thread): a login page
        counts; a page that is plainly Mainsail's or Fluidd's (their
        catch-all answering any path) doesn't, nor one without the
        panel's name when it gives one."""
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status >= 400:
                    return False
                text = r.read(65536).decode("utf-8", "replace").lower()
        except urllib.error.HTTPError as e:
            return e.code in (401, 403)
        except Exception:
            return False
        if "mainsail" in text or "fluidd" in text:
            return False
        return not name or name.lower() in text

    async def _find_mmu_ui(self) -> List[Dict[str, Any]]:
        """Each MMU plugin's web panel, at the first of its places that
        answers from this printer's network address."""
        host = self._probe_host()
        if not host:
            return []
        h = f"[{host}]" if ":" in host else host
        found = []
        for mod in getattr(self.printer, "mmu_mods", []) or []:
            ui = getattr(mod, "MMU_UI", None)
            places = ui if isinstance(ui, (list, tuple)) else \
                [ui] if isinstance(ui, dict) else []
            for place in places:
                path = str(place.get("path") or "/")
                port = place.get("port") or self._web_port()
                url = f"http://{h}{f':{port}' if port else ''}{path}"
                if await self.eventloop.run_in_thread(
                        self._answers, url, str(place.get("name") or "")):
                    # (which plugin's: its Settings can change the link)
                    found.append(dict(place, plugin=_plugin_id(mod)))
                    break
        return found

    async def _look_for_mmu_ui(self) -> None:
        """The MMU's web panel looked for until it answers (MMU_LOOKS: its
        own program may start after Klipper is ready). Found after the
        notifications were made ready: they are made ready again, with
        the MMU button."""
        me = asyncio.current_task()
        try:
            for wait in MMU_LOOKS:
                if wait:
                    await asyncio.sleep(wait)
                if self._mmu_ui_found or self._mmu_look is not me:
                    # (found, or Klipper was ready again since: that
                    # one's own looks are under way)
                    return
                found = await self._find_mmu_ui()
                if self._mmu_look is not me:
                    return          # (never over the newer look's answer)
                self._mmu_ui_found = found
                if found:
                    await self._reload("MMU panel found")
                    return
        except Exception as e:
            logging.info("[pushraker] MMU panel not looked for: %s",
                         i18n.in_english(e))

    def _mmu_ui(self, s: Optional[Dict[str, Any]] = None
                ) -> List[Dict[str, Any]]:
        """The MMU panels the MMU button can open: each that answered,
        and each whose address was typed (Button/link URLs) though it
        didn't answer when looked for (off then, or somewhere this
        pushraker can't see)."""
        out = list(self._mmu_ui_found)
        typed = ((self.settings if s is None else s) or {}).get(
            "plugin_links") or {}
        have = {str(ui.get("plugin") or "") for ui in out}
        for mod in getattr(self.printer, "mmu_mods", []) or []:
            ui = getattr(mod, "MMU_UI", None)
            places = ui if isinstance(ui, (list, tuple)) else \
                [ui] if isinstance(ui, dict) else []
            pid = _plugin_id(mod)
            if pid and places and pid in typed and pid not in have:
                out.append(dict(places[0], plugin=pid))
                have.add(pid)
        return out

    # Standalone: Pushraker's own notifications (errors, updates) are
    # Pushraker's, not a printer's: the host keeps them (universal() gives
    # them, None before they're first set) and sets them (set_universal)
    universal: Any = None
    set_universal: Any = None
    # Standalone: the first printer added's topics and recipients (a reset)
    first_channels: Any = None
    # (closed: Moonraker stopping or restarting, or its printer removed)
    _closed = False
    # What was last said about stored settings that needed repair (said
    # once, not at every reload)
    _stored_said = ""
    # The damaged settings files already told of (settings.damage)
    _damage_said: Dict[str, bool] = {}
    # What was replaced in the stored settings to make them usable, and
    # the store's count of saves then (a save writes the replacement)
    _stored_fixes: Tuple[List[Dict[str, Any]], int] = ([], 0)

    def _universal_in(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """The host's Pushraker notifications in place of this printer's
        own copy (standalone)."""
        u = self.universal() if self.universal is not None else None
        if s and u:
            cfgmod.copy_universal(u, s)
        return s

    async def _ep_universal(self, web_request: Any) -> Dict[str, Any]:
        """Pushraker › General's Pushraker notifications (where they go,
        priority, text): checked, then set for every printer (standalone:
        by the host) or this one."""
        assert self.store is not None
        # (a line just typed into the file isn't written over)
        await self._refresh()
        try:
            now = self._now()
        except OSError as e:
            raise self.server.error(str(e), 503)
        data = web_request.get_args()
        rows = data.get("rows") or {}
        tpls = data.get("templates") or {}
        chans = data.get("channels")
        if data.get("reset"):
            # Reset: on, to every destination, each with the topic or
            # recipients of the first printer added (this one, on a
            # printer): never left blank
            first = self.first_channels() \
                if self.first_channels is not None \
                else now.get("dest_channels")
            chans = dict(first or {})
            fresh = cfgmod.defaults(self.store.default_name,
                                    self.store.unavailable)
            everywhere = [d["id"] for d in
                          now.get("destinations") or []]
            rows = {r: dict(fresh["rows"][r], enabled=True,
                            to=list(everywhere))
                    for r in cfgmod.UNIVERSAL_ROWS if r in fresh["rows"]}
            tpls = {}
        if not isinstance(rows, dict) or not isinstance(tpls, dict) or \
                any(k not in cfgmod.UNIVERSAL_ROWS
                    for k in list(rows) + list(tpls)):
            raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        try:
            data2: Dict[str, Any] = {
                "rows": rows, "templates": tpls,
                "texts_language": data.get("texts_language"),
                # (what the page was opened on: merge_page)
                "page": data.get("page")}
            if chans is not None:
                # Checked as a printer's own channels are
                data2["system_channels"] = chans
            s = cfgmod.validate(data2, now, self.env)
        except cfgmod.ConfigError as e:
            raise self.server.error(str(e), 400)
        u = {"rows": {r: s["rows"][r] for r in cfgmod.UNIVERSAL_ROWS
                      if r in s["rows"]},
             "templates": {r: (s.get("templates") or {}).get(r)
                           for r in cfgmod.UNIVERSAL_ROWS}}
        if chans is not None:
            # Each destination's own channel for the system notifications
            # (checked, and of the destinations there are)
            u["channels"] = dict(s["system_channels"])
        elif now.get("system_channels"):
            u["channels"] = dict(now["system_channels"])
        if self.set_universal is not None:
            await self.set_universal(u)
        else:
            await self.take_universal(u)
        return {"ok": True}

    def plugin_links(self) -> Dict[str, Dict[str, str]]:
        """Each plugin's web page on this printer that has one (its
        Settings: the default, and what was typed in place of it). Every
        plugin on this printer that has a web page (MMU_UI) is listed,
        answering or not: where it answered, that place is the default;
        else its first place."""
        out = {}
        found = {str(ui.get("plugin") or ""): ui for ui in self._mmu_ui_found}
        for mod in getattr(self.printer, "mmu_mods", []) or []:
            ui = getattr(mod, "MMU_UI", None)
            places = ui if isinstance(ui, (list, tuple)) else \
                [ui] if isinstance(ui, dict) else []
            pid = _plugin_id(mod)
            if not pid or not places or pid in out:
                continue
            place = found.get(pid) or dict(places[0], plugin=pid)
            got = cfgmod.plugin_link(self.settings or {}, self.env, pid,
                                     [place])
            if got:
                out[pid] = got
        return out

    async def set_plugin_link(self, ext_id: str, url: str) -> None:
        """A plugin's Settings: this printer's link to its web page typed
        ("" back to the default). Saved and used at once, as any settings
        save is; only this printer's own files."""
        await self._refresh()

        def data(now: Dict[str, Any]) -> Dict[str, Any]:
            links = dict(now.get("plugin_links") or {})
            if (url or "").strip():
                links[str(ext_id)] = url.strip()
            else:
                links.pop(str(ext_id), None)
            return {"plugin_links": links}
        await self._save(data, own_only=True)

    async def _retry_lookups(self) -> None:
        """Destinations whose Telegram chat or Discord user couldn't be
        looked up: tried again; one found is saved, unmarked and sent to
        from then on (the rest stay marked)."""
        if getattr(self, "_lookups_busy", False) or self.store is None:
            return
        self._lookups_busy = True
        try:
            s = json.loads(json.dumps(self.settings))
            if self.store.shared is not None:
                s["destinations"] = self.store.shared.load()

            def state(d: Dict[str, Any]) -> Tuple[str, ...]:
                return tuple(str(d.get(k) or "") for k in (
                    "type", "secret", "telegram_chat", "discord_user"))
            # (those not found so far, by this printer's settings: the
            # shared file doesn't say)
            lost = {d["id"] for d in self.settings.get("destinations") or []
                    if d.get("lookup_failed")}
            s["destinations"] = [d for d in s.get("destinations") or []
                                 if d["id"] in lost]
            was = {d["id"]: state(d) for d in s["destinations"]}
            for d in s["destinations"]:
                d["lookup_failed"] = d.get("lookup_failed") or "?"
            await self.eventloop.run_in_thread(cfgmod.dest_lookups, s)
            # Only what the lookup found, into the settings as they are
            # NOW: a Save & Apply made while it waited (up to 15 s) stays
            # (it was overwritten before, 21 Dec review)
            found = {d["id"]: d for d in s["destinations"]
                     if not d.get("lookup_failed")}
            if not found:
                return
            now = self._now()
            changed = False
            for d in now.get("destinations") or []:
                f = found.get(d.get("id"))
                # (the same destination, not since changed by the user)
                if f is None or state(d) != was.get(d["id"]):
                    continue
                for k in ("lookup_failed", "telegram_chat", "discord_user"):
                    d[k] = f.get(k) or ""
                changed = True
            if not changed:
                return
            with i18n.own():
                cfgmod.mark_problems(now, self.env)
            self._put(now)
        except Exception as e:
            logging.info("[pushraker] looking up a destination again: %s",
                         i18n.in_english(e))
        finally:
            self._lookups_busy = False

    async def take_universal(self, src: Dict[str, Any]) -> None:
        """Pushraker's own notifications' settings (standalone: the
        host's): stored and applied here, nothing else changed."""
        assert self.store is not None
        # Its files as they are now (edited by hand, or never read: a
        # printer that isn't connected)
        stale = self.store.changed() or not self.settings
        if stale:
            await self._refresh()
        # (the host's as they are now: saved again while this waited)
        src = (self.universal() if self.universal is not None
               else None) or src
        if not stale and not cfgmod.copy_universal(
                src, json.loads(json.dumps(self.settings))):
            return
        s = self._now()
        cfgmod.copy_universal(src, s)
        # (each destination's problem, which the files don't say: one not
        # set up is never sent to)
        with i18n.own():
            cfgmod.mark_problems(s, self.env)
        self._put(s, own_only=True)

    def on_added(self, what: str, on: bool) -> None:
        """Something pushraker put on the printer (standalone: the host
        keeps a record, for removing the printer later)."""

    async def _sidebar_remote(self, want: bool) -> str:
        """Standalone: the entry in the printer's navi.json, through
        Moonraker's file API (its config root), opening this printer's
        page here (page_url)."""
        return (await self._sidebar_write(want))[1]

    async def _sidebar_write(self, want: bool) -> Tuple[bool, str]:
        """_sidebar_remote, and whether the printer's file is now as
        wanted (False: it couldn't be read or written)."""
        client = getattr(self.server, "client", None)
        if client is None:
            return True, ""
        href = self.page_url()
        if want and not href:
            return True, ("Mainsail sidebar link not added: set the "
                          "Pushraker address first")
        path = "config/.theme/navi.json"
        try:
            status, text = await client.fetch("/server/files/" + path)
            if status == 200:
                entries = json.loads(text) if text.strip() else []
            elif status == 404:
                entries = []
            else:
                return False, i18n.t("srv.cmp.sidebar.failed",
                                     why=f"HTTP {status}")
            new = sidebar.merged(entries, want, href or sidebar.HREF)
            if new == entries:
                return True, ""
            if new:
                await client.upload("config", "navi.json", (json.dumps(
                    new, indent=2) + "\n").encode(), path=".theme")
            else:
                await client.delete_file(path)
            return True, ("Mainsail sidebar link added" if want
                          else "Mainsail sidebar link removed")
        except Exception as e:
            return False, i18n.t("srv.cmp.sidebar.failed", why=e)

    async def _watch_settings(self) -> None:
        """Re-read the settings file when it is edited by hand."""
        while True:
            try:
                await asyncio.sleep(SETTINGS_POLL)
                if self.store is not None and self.store.changed() \
                        and self._ready_once:
                    await self._reload("file changed")
                if self.store is not None:
                    await lowprio.run(self.store.keep_last)
            except asyncio.CancelledError:
                return
            except Exception as e:
                logging.error("[pushraker] settings watch: %s",
                              i18n.in_english(e))

    async def _push_hooks(self) -> None:
        """Tell the Klipper print hooks what to do (SET_GCODE_VARIABLE on
        _NTFY_HOOKS, see harnesses/moonraker/pushraker.cfg): 0 nothing, 1 report, 2
        lift for the snapshot and report. Nothing to do when the macro
        file isn't included."""
        if self.store is None or not self._ready_once:
            return
        values = cfgmod.hook_values(self.settings, self.env)
        values["lift_ceiling"] = self.printer.lift_ceiling
        # The hooks report through the console line (macros version 2 on do
        # nothing else; an earlier copy is told to)
        values["via_console"] = 1
        # Another pushraker on this printer (its own and a standalone one):
        # what the hooks do is never lowered here, only raised (the other
        # may want a report or a lift this one doesn't)
        if not getattr(self.printer, "klipper", True):
            return              # no Klipper macros on this kind of printer
        others = await self._other_pushrakers()
        if not others and values == self.hook_values:
            return
        kapis: APIComp = self.server.lookup_component("klippy_apis")
        try:
            objs = await kapis.get_object_list(default=[])
            if f"gcode_macro {HOOKS_MACRO}" not in objs:
                if not self._hooks_warned:
                    self._hooks_warned = True
                    logging.warning(
                        "[pushraker] Klipper has no %s macro: "
                        "include pushraker.cfg in printer.cfg for the "
                        "print-end and cancel snapshots", HOOKS_MACRO)
                return
            # Only what Klipper doesn't have already, in one line when the
            # macro file has _NTFY_HOOKS_SET (each command shows in the
            # console, after every Klipper restart)
            res = await kapis.query_objects(
                {f"gcode_macro {HOOKS_MACRO}": None}, default={})
            have = res.get(f"gcode_macro {HOOKS_MACRO}") or {}
            if "via_console" not in have:
                # A macro file from before 0.5: no such variable, and its
                # hooks only reach the printer's own pushraker (the remote
                # method, still registered for it)
                if getattr(self.server, "console_hooks", False):
                    logging.warning(
                        "[pushraker] pushraker.cfg is from an older "
                        "pushraker: add the macros again for the "
                        "print-end and cancel snapshots")
                values = {k: v for k, v in values.items()
                          if k != "via_console"}

            def same(a: Any, b: Any) -> bool:
                try:
                    return float(a) == float(b)
                except (TypeError, ValueError):
                    return False
            if others:
                for k in ("complete", "cancelled", "fault", "lift_mm"):
                    try:
                        values[k] = max(int(values.get(k) or 0),
                                        int(float(have.get(k) or 0)))
                    except (TypeError, ValueError):
                        pass
            todo = {k: v for k, v in values.items()
                    if not same(have.get(k), v)}
            if todo and f"gcode_macro {HOOKS_MACRO}_SET" in objs:
                args = " ".join(f"{k.upper()}={v}" for k, v in todo.items())
                await kapis.run_gcode(f"{HOOKS_MACRO}_SET {args}")
            else:
                for key, value in todo.items():
                    await kapis.run_gcode(
                        f"SET_GCODE_VARIABLE MACRO={HOOKS_MACRO} "
                        f"VARIABLE={key} VALUE={value}")
            self.hook_values = values
        except Exception as e:
            logging.warning("[pushraker] print hooks not set: %s",
                            i18n.in_english(e))

    async def _other_pushrakers(self) -> List[str]:
        """Other pushrakers connected to this printer's Moonraker (its own,
        or standalone ones): their agent names."""
        client = getattr(self.server, "client", None)
        if client is None:
            return []
        # (its own names: the one in use and the saved one, which an
        # earlier connection of its own may still hold for a moment)
        mine = {getattr(client, "agent", "pushraker"),
                getattr(client, "saved_agent", "pushraker")}
        try:
            res = await client.call("server.extensions.list")
        except Exception:
            return []
        return [str(a.get("name")) for a in (res or {}).get("agents") or []
                if str(a.get("name") or "").startswith("pushraker")
                and a.get("name") not in mine]

    def _busy(self) -> bool:
        return self._status["print_stats"].get("state") in (
            "printing", "paused")

    async def _view(self) -> Dict[str, Any]:
        assert self.store is not None
        out = cfgmod.public_view(self.settings, self.env, self._busy(),
                                 __version__)
        # Each maintenance reminder's count, and whether a notification's
        # button can open them
        out["meta"]["maintenance"] = self._maint_view()
        url = self._maint_url()
        out["meta"]["maintenance_button"] = {
            "title": i18n.t("srv.set.title.maintenance"), "url": url} \
            if url else None
        guide = self.maintenance_url
        out["meta"]["maintenance_guide"] = {
            "title": i18n.t("srv.set.title.guide"), "url": guide} \
            if guide else None
        # What is being sent right now: the file's settings, the ones from
        # before a change that can't be applied, or nothing (it couldn't
        # be applied since the start)
        self._page_meta(out)
        # On the printer: addresses Moonraker leaves out (Tailscale's), for
        # Fill in; the harness reads them (Printer.own_addresses)
        out["meta"]["own_addresses"] = await self.eventloop.run_in_thread(
            self.printer.own_addresses) if self._on_printer else []
        # On the printer: its own address on the local network, for the
        # remote access IP or hostname a new (or reset) install starts
        # with, however the page was opened (by name, through a proxy)
        out["meta"]["own_ip"] = _lan_ip() if self._on_printer else ""
        out["meta"]["sending"] = "nothing" if not self.rows else \
            "previous" if out["meta"].get("stored_error") else "current"
        fixes, at = self._stored_fixes
        if fixes and at == getattr(self.store, "saves", 0) \
                and not out["meta"].get("stored_error"):
            # pushraker.conf still has the value that was replaced: the
            # page says so and saves the replacement
            f = fixes[0]
            out["meta"]["stored_error"] = f["why"]
            out["meta"]["stored_problem"] = {
                "message": f["why"], "field": f["field"], "dest": "",
                "value": str(f["was"]), "using": str(f["now"])}
            out["meta"]["sending"] = "repaired"
        if not out["meta"].get("stored_error"):
            # A Do not disturb rule typed into the file that can't be read
            # does nothing: said, not only left out
            for d in (self.settings or {}).get("destinations") or []:
                bad = cfgmod.dnd_unread(d.get(cfgmod.DND_KEY))
                if bad:
                    why = i18n.t("srv.set.dnd.unread", name=d.get("name")
                                 or i18n.t("srv.set.dest.unnamed"),
                                 rule="; ".join(bad))
                    out["meta"]["stored_error"] = why
                    out["meta"]["stored_problem"] = {
                        "message": why, "alone": True, "told": True}
                    out["meta"]["sending"] = "repaired"
                    break
        damage = self.store.damage()
        if damage and not out["meta"].get("stored_error"):
            why = i18n.t("srv.cmp.damaged.page.last"
                         if all(damage.values())
                         else "srv.cmp.damaged.page.lost",
                         file=", ".join(damage))
            out["meta"]["stored_error"] = why
            out["meta"]["stored_problem"] = {"message": why, "alone": True}
            out["meta"]["sending"] = "repaired"
        return out

    def _page_meta(self, out: Dict[str, Any]) -> None:
        """For the page's UI link: the printer profile's web page
        (Printer.web_page) and the web pages found on the machine."""
        tpl = str(getattr(self.printer, "web_page", "") or "")
        out["meta"]["web_page"] = {
            "url": tpl, "name": str(getattr(self.printer, "web_page_name",
                                            "") or "Web UI")} \
            if "{host}" in tpl else None
        out["meta"]["web_pages"] = [p for p in self._web_pages
                                    if p.get("port") != self._page_port()]
        # The harness this printer runs with (top of the page): its name
        # and version; none: the generic connector
        key = str(getattr(self.printer, "key", "") or "")
        man = extensions.REGISTRY.manifest(key) or {} \
            if key not in printers.NO_HARNESS else {}
        out["meta"]["harness"] = {
            "id": key, "name": man.get("name") or "",
            "version": man.get("version") or "",
            "generic": not man or man.get("connector") == key}
        # The page's own nginx server (python -m pushraker install
        # --page-port): not a web UI, so not the UI link
        out["meta"]["page_port"] = self._page_port()
        # The Live Camera button's address from the printer's camera, for
        # the page to show (Buttons/links)
        try:
            auto = dict(self.settings, live_camera="")
            out["meta"]["camera_auto"] = cfgmod.camera_live_url(auto,
                                                                self.env)
        except Exception:
            out["meta"]["camera_auto"] = ""
        if out["meta"]["camera_auto"].lower().startswith(("rtsp://",
                                                          "rtsps://")):
            # (nothing a browser opens, and it may hold the camera's
            # password: not for the page)
            out["meta"]["camera_auto"] = ""
        # Klipper's own things (macros, its console, Mainsail, HelixScreen):
        # not on a printer of another kind (Bambu Lab)
        out["meta"]["klipper"] = bool(getattr(self.printer, "klipper", True))
        out["meta"]["mmu_word"] = str(getattr(self.printer, "mmu_word", "MMU"))
        # The maker's app, offered by the UI link's Fill in
        out["meta"]["app_urls"] = list(getattr(self.printer, "app_urls",
                                               None) or [])
        # Buttons/links: whether the Error page button has a page here
        out["meta"]["error_page"] = bool(self.error_index_url)
        # (its address, for the page's sample of the fault button)
        out["meta"]["error_index_url"] = self.error_index_url
        # This printer's MMU's web panel, for Buttons/links ("" without)
        out["meta"]["mmu_ui"] = cfgmod.mmu_link(self.settings, self.env)[1]
        # Button/link URLs: the panel's address here (its default, and
        # what was typed in place of it) and the plugin it belongs to
        # Every plugin on this printer that has a panel is listed, its
        # panel answering or not (one that's off now still has its line,
        # which the plugin's Settings leads to); the one that answered
        # first, as the MMU button opens it
        out["meta"]["mmu_link"] = None
        links = self.plugin_links()
        found = [str(ui.get("plugin") or "") for ui in
                 getattr(self.env, "mmu_ui", None) or []]
        for pid in found + sorted(links):
            got = links.get(pid) or {}
            if got.get("default") or got.get("typed"):
                out["meta"]["mmu_link"] = dict(got, plugin=pid)
                break
        # Spoolman's page as Moonraker has it (Button/link URLs' default)
        out["meta"]["spoolman_default"] = cfgmod.spoolman_link(
            dict(self.settings, buttons={}), self.env)
        # pushraker's live view: whether there is one here, and its address
        # ("" when the pushraker address isn't set yet)
        client = getattr(self.server, "client", None)
        # Mute this print: its button's page, and the print running now
        out["meta"]["mute_url"] = self._mute_url()
        out["meta"]["mute"] = self._mute_view()
        out["meta"]["bridge"] = self.bridge() is not None
        out["meta"]["bridge_url"] = self._bridge_url()
        # The camera chosen only sends RTSP (no page of its own to open)
        out["meta"]["camera_rtsp"] = bool(self._camera_rtsp())
        # Off the printer: the printer's own address, for Fill in (this
        # page's address is the machine pushraker runs on, not the printer)
        out["meta"]["printer_host"] = "" if self._on_printer else self._host

    def _page_port(self) -> Optional[int]:
        """The page's own nginx server (install --page-port), if any."""
        if not self._on_printer:
            return None
        port = webpage.load_record(self._page_record_dir).get("port")
        return port if isinstance(port, int) else None

    async def _refresh(self) -> None:
        """Before answering the page: pick up a hand edit (and apply it,
        like the watcher would) and the printer's current webcams."""
        # (some of it is text that is kept: in Pushraker's own language,
        # whatever this request asked for)
        with i18n.own():
            await self._refresh_now()

    async def _refresh_now(self) -> None:
        assert self.store is not None
        if self.store.changed() or not self.settings or \
                self._applied_in not in ("", i18n.language()):
            if self._ready_once:
                await self._reload("file changed")
            else:
                self.env = await self._env()
                stored = self._stored()
                if stored is not None:
                    # (each destination's problem marked: not sent to)
                    self.settings = cfgmod.mark_problems(self._in_use(
                        self._universal_in(stored)), self.env)
            if not self.settings:
                # Nothing to show or to change: said as it is
                why = getattr(self.store, "_unread", None)
                if why is not None:
                    raise self.server.error(str(why), 503)
        else:
            self.env = await self._env()

    def _in_use(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """Stored settings as they are used: with what this printer fills
        in and nobody chose. self.settings is only ever made with it."""
        return self._bridged(self._own_camera(s))

    def _bridged(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """Where the Live Camera is pushraker's camera bridge (standalone,
        a connector with a live view: a Bambu Lab printer): on while a
        button is the Live Camera, from the start (cfgmod.bridge_in_use)."""
        client = getattr(self.server, "client", None)
        if s and not self._on_printer and hasattr(client, "live"):
            cfgmod.bridge_in_use(s)
        return s

    def _own_camera(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """No camera ever set: the printer's own (its harness's cameras(),
        e.g. the Creality Hi's "Printer camera"), else the first camera
        the printer's Moonraker lists that gives a picture (the Snapmaker
        U1's "case"), the same on the printer and standalone. "None"
        chosen on the page stays none. A camera found on a port is never
        chosen for the user."""
        if s and not s.get("camera") and not s.get("camera_none"):
            try:
                own = list(self.printer.cameras())
            except Exception:
                own = []
            # Only once this Klippy ready's camera check is done: never a
            # webcam that turns out to give no picture
            if not own and self.env is not None and \
                    getattr(self, "_cams_checked", False):
                found = getattr(self, "_found_cams", {}) or {}
                bad = getattr(self, "_bad_webcams", set()) or set()
                own = [n for n in (getattr(self.env, "cameras", {}) or {})
                       if n not in found and n not in bad]
            if own:
                s["camera"] = own[0]
        return s

    async def _ep_config(self, web_request: Any) -> Dict[str, Any]:
        assert self.store is not None
        await self._refresh()
        if web_request.get_action() == "GET":
            if web_request.get_args().get("problem"):
                # Why the last save was refused: the setting at fault and
                # its destination (the page outlines the field)
                return {"problem": getattr(self, "_save_problem", None)}
            return await self._view()
        data = self._camera_as_was(dict(web_request.get_args()))
        # (cleared first: a save that fails another way names no field)
        self._save_problem = None
        try:
            notes = await self._save(dict(data))
        except cfgmod.ConfigError as e:
            self._save_problem = {
                "message": str(e), "field": getattr(e, "field", "") or "",
                "dest": getattr(e, "dest", "") or ""}
            raise self.server.error(str(e), 400)
        self._save_problem = None
        with i18n.answer():
            view = await self._view()
        view["notes"] = notes
        return view

    def _camera_as_was(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """A page whose camera list stood at "None" when it opened and
        still does: nobody chose None on it (no camera answered yet, so
        the list had nothing else), and saving anything else must not
        write "camera: none", which keeps a camera from ever being picked
        once one answers. Whether None is chosen stays as stored."""
        page = data.get("page")
        was = page.get("was") if isinstance(page, dict) else None
        if data.get("camera") == "" and "camera_none" not in data and \
                isinstance(was, dict) and was.get("camera") == "":
            try:
                data["camera_none"] = bool(self._now().get("camera_none"))
            except Exception:
                pass
        return data

    # Every write goes this way: the settings as the files have them at
    # that moment (_now), only what the caller changes laid over them, and
    # written (_put), with nothing awaited in between. Anything else that
    # is saved meanwhile (another page, another printer's page, which
    # shares the destinations) is in what was read, or reads this. So no
    # lock, and nothing is ever written from self.settings, which may be
    # from before a wait.

    def _now(self) -> Dict[str, Any]:
        """The settings as stored at this moment, usable. OSError: a file
        can't be read (nothing may be written then)."""
        assert self.store is not None
        with i18n.own():
            s = self._universal_in(self.store.now())
            # (what a lookup said last is in no file)
            said = {d.get("id"): d for d in
                    (self.settings or {}).get("destinations") or []}
            for d in s.get("destinations") or []:
                had = said.get(d["id"]) or {}
                if all(d.get(k) == had.get(k) for k in ("type", "secret")):
                    d["lookup_failed"] = had.get("lookup_failed") or ""
            return cfgmod.usable(s, self.env)[0]

    def _put(self, s: Dict[str, Any], own_only: bool = False,
             check: Any = None) -> Dict[str, Any]:
        """s, made from _now(), written and applied; the settings as they
        are used from now on. check: called with the notifications'
        addresses first, to refuse them."""
        assert self.store is not None
        # (the printer's own camera is used where none is chosen, and not
        # written as if it had been; the camera bridge the same)
        live = self._in_use(json.loads(json.dumps(s)))
        live.pop(cfgmod.FORGET, None)
        opts = cfgmod.render_options(live, self.env)
        if check is not None:
            check(opts)
        self.store.save(s, own_only=own_only)
        self.settings = live
        self._maint_follow()
        try:
            self._apply_options(opts)
        except ValueError as e:
            # Saved all the same: never told as refused. Read again, as an
            # edit of the file is (_reload says what is wrong)
            logging.error("[pushraker] settings saved, not applied: %s",
                          i18n.in_english(e))
            self.store.look_again()
        return live

    def _checked(self, data: Any, then: Any = None) -> Dict[str, Any]:
        """data (_save) over the settings as stored now, validated."""
        try:
            now = self._now()
        except OSError as e:
            raise cfgmod.ConfigError(i18n.t("srv.cmp.save.nothing", why=e))
        if callable(data):
            data = data(now)
        # (a printer whose Live Camera is the camera bridge: on while a
        # button is the Live Camera, after a Reset or a request that
        # doesn't say, as at a start)
        s = self._bridged(self._universal_in(cfgmod.validate(
            data, now, self.env)))
        if then is not None:
            then(s)
        return s

    async def _save(self, data: Any, own_only: bool = False,
                    then: Any = None) -> List[str]:
        """Validate, look up what the page can't (Telegram chat, Discord
        owner), check the addresses with Apprise, store, apply live.
        data: what changes; or, for one worked out from the settings (a
        reset, a restore), a function that makes it from them (called
        more than once). then: a last change to them, validated.
        own_only: something of this printer's own changed, not the
        destinations printers share (Store.save)."""
        assert self.store is not None
        s = self._checked(data, then)
        notes: List[str] = []
        if s["enabled"] and not own_only and any(
                d["enabled"] and d["type"] in cfgmod.LOOKED_UP
                for d in s.get("destinations") or []):
            # Worked out again after the lookups (up to 15 s), by the
            # files as they are then
            asked = {d["id"]: json.dumps(d, sort_keys=True, default=str)
                     for d in s.get("destinations") or []}
            notes += await self.eventloop.run_in_thread(
                cfgmod.dest_lookups, s)
            looked = {d["id"]: d for d in s.get("destinations") or []}
            s = self._checked(data, then)
            s["destinations"] = [
                looked[d["id"]] if asked.get(d["id"]) == json.dumps(
                    d, sort_keys=True, default=str) else d
                for d in s.get("destinations") or []]
        elif own_only:
            # (nothing looked up: what wasn't found stays marked)
            cfgmod.mark_problems(s, self.env)
        # ...and its address by the camera being saved, not the one
        # before (put back if the save is refused)
        try:
            return notes + await self._save_checked(s, own_only)
        except BaseException:
            # (unless it got as far as applying them, then failed at
            # something after)
            if getattr(self, "_applied", None) is not s:
                self.env.bridge_url = self._bridge_url(self.settings,
                                                       self.env)
                self.env.mute_url = self._mute_url(self.settings)
                self.env.mmu_ui = self._mmu_ui(self.settings)
            raise

    async def _save_checked(self, s: Dict[str, Any],
                            own_only: bool = False) -> List[str]:
        """s written and applied. Nothing is awaited before it is."""
        assert self.store is not None
        notes: List[str] = []
        # (here, not before _save's lookups: a page loaded meanwhile
        # reads the cameras again, by the settings from before)
        self.env.bridge_url = self._bridge_url(self._own_camera(dict(s)),
                                               self.env)
        self.env.mute_url = self._mute_url(s)
        self.env.mmu_ui = self._mmu_ui(s)

        def check(opts: Dict[str, str]) -> None:
            for key, value in opts.items():
                if "," not in value or not value.split(",", 1)[1].strip():
                    continue
                if key in ROW_IDS or key.endswith((
                        "_email", "_webhook", ".email", ".webhook")) \
                        or key.startswith(("macro_", "custom_")):
                    # (one in use at this row already was read)
                    known = getattr(self, "_row_services", {})
                    if all((key, url) in known or apprise.Apprise().add(url)
                           for url in (
                               line.split(",", 1)[1].strip()
                               for line in value.split("\n")
                               if "," in line)):
                        continue
                    raise cfgmod.ConfigError(i18n.t(
                        "srv.cmp.save.address_email"
                        if key.endswith(("_email", ".email"))
                        else "srv.cmp.save.address_webhook"
                        if key.endswith(("_webhook", ".webhook"))
                        else "srv.cmp.save.address_push"))
        try:
            live = self._put(s, own_only, check)
        except ValueError as e:
            raise cfgmod.ConfigError(i18n.t("srv.cmp.save.invalid", why=e))
        except cfgmod.SecretsNotRestored as e:
            raise cfgmod.ConfigError(i18n.t("srv.cmp.save.unwritten", why=e))
        except OSError as e:
            # Either file failing leaves both as they were
            raise cfgmod.ConfigError(i18n.t("srv.cmp.save.nothing", why=e))
        self._applied = s
        s = live
        # (not waited for: Klipper runs it after the command it is in, a
        # heat-up or a bed mesh of minutes, and the save, already written
        # and applied, would stay on "saving" that long)
        self._spawn(self._push_hooks())
        await self._mainsail_link()
        await self._history_own()
        for v in cfgmod.push_views(s):
            if v["provider"] == "gotify":
                notes.append(i18n.t("srv.cmp.save.gotify",
                                    destination=v['dest_name']))
        if cfgmod.configured(s) and s["camera"] and \
                not cfgmod.camera(s, self.env):
            notes.append(i18n.t("srv.cmp.save.no_webcam", camera=s['camera']))
        return notes

    async def _ep_status(self, web_request: Any) -> Dict[str, Any]:
        assert self.store is not None
        await self._refresh()
        return {"version": __version__,
                "enabled": bool(self.settings.get("enabled")),
                "summary": cfgmod.summary(self.settings, self.env),
                "busy": self._busy(),
                "rows": sorted(self.rows),
                "cameras": sorted(self.env.cameras),
                "spoolman": bool(self.env.spoolman_url),
                # What the page sends with a request that changes
                # something (door.py); nothing to keep, new at each start
                "page_key": door.KEY}

    async def _ep_backup(self, web_request: Any) -> Dict[str, Any]:
        """The saved settings as a backup file (no tokens, passwords or
        webhook URL, unless a download asks for them): for the page to
        download, or sent as a file by the push service or by email (to
        the address the page gives), even with notifications off."""
        assert self.store is not None
        await self._refresh()
        args = web_request.get_args()
        how = str(args.get("how") or "download")
        try:
            # As they are stored: the ones in use have the printer's own
            # camera filled in, which nobody chose
            s = self._now()
        except OSError:
            s = self.settings
        now = datetime.datetime.now(self.tz)
        # Never tokens or passwords: no endpoint hands them out
        data = cfgmod.backup(self._maint_counted(s), __version__,
                             now.isoformat(timespec="seconds"),
                             model=self.printer.model(self._hostname),
                             env=self.env)
        name = cfgmod.backup_name(s, now.strftime("%Y-%m-%d"))
        if how == "download":
            return {"name": name, "backup": data}
        model = self.printer.model(self._hostname)
        try:
            if how == "who":
                return {"name": s.get("name") or "", "model": model}
            if how == "export":
                # This printer's chosen parts (and the destinations), for
                # the page to put in one file with the other printers'
                parts = args.get("parts") or []
                # assignments: the destinations go in the file too
                out: Dict[str, Any] = {"printer": cfgmod.backup_printer(
                    self._maint_counted(s), __version__, model, parts,
                    bool(args.get("assignments", True)), self.env)
                    if parts else None}
                if args.get("destinations"):
                    out["destinations"] = cfgmod.backup_destinations(s)
                return out
            if how == "bundle":
                printers = args.get("printers") or []
                data = cfgmod.backup_file(
                    printers, args.get("destinations"), __version__,
                    now.isoformat(timespec="seconds"),
                    args.get("pushraker"))
                name = cfgmod.backup_file_name(printers,
                                               now.strftime("%Y-%m-%d"))
                via = str(args.get("via") or "download")
                if via == "download":
                    return {"name": name, "backup": data}
                if via not in ("push", "email"):
                    raise cfgmod.ConfigError(i18n.t("srv.cmp.invalid_request"))
                return await self._send_file(
                    via, name, data, i18n.t("srv.cmp.backup.title"),
                    i18n.t("srv.cmp.backup.body"),
                    str(args.get("to") or "").strip(), "backup")
            if how == "read":
                return cfgmod.backup_read(args.get("backup"))
            if how == "map":
                # A backup's destinations matched to the ones here
                return {"ids": cfgmod.dest_map(
                    args.get("known"),
                    list(s.get("destinations") or []), by_id=False)}
            if how == "apply":
                # Restore, at once: one printer's parts from a file, and/or
                # the destinations
                ids: Dict[str, str] = {}
                notes = await self._apply_backup(
                    args.get("printer"), args.get("parts") or [],
                    args.get("destinations"), args.get("ids"),
                    args.get("known"), ids, bool(args.get("both")))
                # ids: each of the backup's destinations, as it is here
                # now (the page passes it on with each printer)
                return {"notes": notes, "ids": ids}
            if how == "reset_now":
                fresh = cfgmod.defaults(self.store.default_name,
                                        self.store.unavailable)
                keys: List[str] = []

                def cleared(now: Dict[str, Any]) -> Dict[str, Any]:
                    out2, _, keys[:] = cfgmod.reset(
                        json.loads(json.dumps(now)), fresh,
                        args.get("sections"))
                    if "destinations" in keys and \
                            not out2.get("destinations"):
                        # Nothing left to send to: notifications off (on
                        # would refuse to save)
                        out2["enabled"] = False
                    if "templates" in keys:
                        # Saving merges templates into what's stored: each
                        # edited one named, to go back to its default
                        out2["templates"] = {
                            k: None for k in (now.get("templates") or {})}
                    return cfgmod.whole_buttons(out2)

                def no_hooks(new: Dict[str, Any]) -> None:
                    # The incoming webhooks go with General (saving keeps
                    # them otherwise: their keys never pass through a form)
                    if "hooks" in keys:
                        new["hooks"] = []
                notes = await self._save(cleared, then=no_hooks)
                if "destinations" in keys and self.store.shared is None:
                    # Their tokens are gone: from the copies kept too
                    drop_copies(self.store)
                return {"notes": notes}
        except cfgmod.ConfigError as e:
            raise self.server.error(str(e), 400)
        except (TypeError, AttributeError, KeyError, ValueError):
            if how not in ("read", "map", "apply"):
                raise
            # A file with the wrong shape inside: refused, not a crash
            logging.exception("pushraker: backup not readable")
            raise self.server.error(
                i18n.t("srv.cmp.backup.unreadable"), 400)
        if how == "restore":
            return await self._restore_view(args.get("backup"))
        if how == "inspect":
            # The Restore dialog, before Restore: what doesn't fit here
            try:
                return {"notes": cfgmod.restore_notes(
                    args.get("backup"), __version__,
                    self.printer.model(self._hostname),
                    sorted(self.printer.missing_rows()))}
            except (TypeError, AttributeError, KeyError, ValueError):
                raise self.server.error(
                    i18n.t("srv.cmp.backup.unreadable"), 400)
        if how == "reset":
            # Reset…: the chosen sections as a new install has them, for
            # the page to load; Save & Apply saves it and drops the secrets
            try:
                fresh = cfgmod.defaults(self.store.default_name,
                                        self.store.unavailable)
                out, forget, keys = cfgmod.reset(s, fresh,
                                                 args.get("sections"))
            except cfgmod.ConfigError as e:
                raise self.server.error(str(e), 400)
            if self.store.shared is not None and "destinations" in keys:
                # Standalone: every printer's destinations, not this one's
                out["destinations"] = s.get("destinations") or []
                keys = [k for k in keys if k != "destinations"]
            view = cfgmod.public_view(self._in_use(out), self.env,
                                      self._busy(), __version__)
            view["meta"]["sending"] = (await self._view())["meta"]["sending"]
            # keys: the page keeps what else was changed on it and unsaved
            return {"view": view, "forget": forget, "keys": keys}
        if how in ("notification", "notification_inspect",
                   "notification_import"):
            return await self._ep_notification(how, args)
        if how not in ("push", "email"):
            raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        return await self._send_file(
            how, name, data, i18n.t("srv.cmp.backup.title_printer",
                                    printer=s['name']),
            i18n.t("srv.cmp.backup.body"), str(args.get("to") or "").strip(), "backup")

    async def _ep_macros(self, web_request: Any) -> Dict[str, Any]:
        """The print-end macros on this printer (pushraker.macros): where
        they stand (GET); add or remove them (POST action: add | remove),
        at once, only from the user's button. Macros that are part of the
        printer's firmware read as "elsewhere": nothing to add or remove."""
        client = getattr(self.server, "client", None)
        if client is None:
            raise self.server.error(i18n.t("srv.cmp.macros_connector"), 400)
        objs = list(self.printer.objects)
        # Installed on the printer, not by its firmware: any macros Klipper
        # has are this Pushraker's own (removed ones until Klipper restarts)
        own = self._on_printer and selfupdate.method() != "firmware"
        if web_request.get_action() == "GET":
            return await macros.page_status(client, objs, own_only=own)
        action = str(web_request.get_args().get("action") or "")
        try:
            if action == "add":
                out = await macros.install(client, objs, own_only=own)
                self.macros_old = None
                # In effect at once: Klipper restarted unless it prints
                # (restart false: the caller restarts later, action
                # restart)
                if web_request.get_args().get("restart", True):
                    out["restarted"] = await macros.restart_if_idle(client)
                return out
            if action == "restart":
                return {"restarted": await macros.restart_if_idle(client)}
            if action == "remove":
                self.macros_old = None
                return await macros.remove(client, objs, own_only=own)
        except RuntimeError as e:
            raise self.server.error(str(e), 400)
        raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)

    # Pushraker's macros here have been looked at since it started
    _macros_looked = False
    # An older version of them that is left to the user: {"current",
    # "latest"} (the page's banner)
    macros_old: Optional[Dict[str, Any]] = None

    async def _macros_told(self, was: int, now: int) -> None:
        """New macros available: one notification for each version."""
        reg = extensions.REGISTRY
        key = str(getattr(self, "printer_key", "printer"))
        told = await self.eventloop.run_in_thread(
            reg._read_json, "macros.json", {})
        if told.get(key) == now or not await self.macros_update(
                was, now, False):
            return
        await self._macros_note(**{"": now})

    async def _macros_note(self, **notes: Any) -> None:
        """This printer's notes in macros.json: "" the newest version it
        was told of, "failed" one Klipper couldn't start with, "kept" the
        macros from before an update Klipper hasn't started with yet
        (None: gone)."""
        key = str(getattr(self, "printer_key", "printer"))
        reg = extensions.REGISTRY

        def write() -> None:
            # (every printer's in one file: read and written in one step)
            with reg._lock:
                have = reg._read_json("macros.json", {})
                for name, value in notes.items():
                    k = f"{key}:{name}" if name else key
                    if value is None:
                        have.pop(k, None)
                    else:
                        have[k] = value
                reg._write_json("macros.json", have)
        await self.eventloop.run_in_thread(write)

    async def _macros_noted(self, name: str) -> Any:
        key = str(getattr(self, "printer_key", "printer"))
        return (await self.eventloop.run_in_thread(
            extensions.REGISTRY._read_json, "macros.json", {})).get(
                f"{key}:{name}")

    async def macros_update(self, was: int, now: int, done: bool,
                            later: bool = False) -> bool:
        """Pushraker updates, for this printer's macros: updated (done;
        later: Klipper has yet to restart), or a newer version available.
        True when it went out."""
        if "pushraker_update" not in self.rows:
            return False
        how = (i18n.t("srv.cmp.macros.later") if later else "") if done \
            else self._with_page(i18n.t("srv.cmp.macros.how"))
        event = {"what": i18n.t("srv.cmp.macros.what", printer=self.name),
                 "version": f"v{now}", "current": f"v{was}", "date": "",
                 "security": False, "updated": done, "how": how}
        return await self._send(
            "pushraker_update",
            self._title("pushraker_update", what=event["what"],
                        version=event["version"]),
            self._lines(
                f"{event['what']} updated from {event['current']} to "
                f"{event['version']}." if done else
                f"{event['what']} {event['version']} is available. You "
                f"have {event['current']}.", how),
            event=event)

    def _macros_look(self) -> None:
        """Klipper's first ready since Pushraker started: its macros,
        brought up to date where they are an earlier version."""
        if self._macros_looked or getattr(
                self.server, "client", None) is None or \
                self._on_printer and selfupdate.method() == "firmware":
            return
        self._macros_looked = True
        self._spawn(self._macros_keep_up())

    async def _macros_keep_up(self) -> None:
        client = self.server.client
        own = self._on_printer
        try:
            # (never under a print: the file isn't touched before its end)
            while not getattr(self, "_closed", False):
                st = await macros.status(
                    client, list(self.printer.objects), own_only=own)
                was, now = st["printer_version"], st["version"]
                if not st["included"] or st["elsewhere"] or \
                        st["compare"] != "older" and not st["outdated"] or \
                        await self._macros_noted("failed") == now:
                    self.macros_old = None
                    return
                if not st["outdated"] or not (self.settings or {}).get(
                        "macros_update", True):
                    # Left to the user (turned off, or edited by them):
                    # said, on the page and once by a notification
                    self.macros_old = {"current": was, "latest": now}
                    await self._macros_told(was, now)
                    return
                if not await macros.printing(client):
                    await self._macros_replace(client, st)
                    return
                await asyncio.sleep(MACROS_EVERY)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # (tried again when Klipper is ready next)
            self._macros_looked = False
            logging.info("[pushraker] %s: macros not looked at: %s",
                         self.name, i18n.in_english(e))

    async def _macros_replace(self, client: Any, st: Dict[str, Any]) -> None:
        """An earlier version replaced, the old text kept until Klipper has
        started with the new one. Klipper is restarted only when that
        costs nothing; else it has them at its next start."""
        was, now = st["printer_version"], st["version"]
        old = await client.fetch_text(
            "/server/files/config/" + macros.MACRO_FILE)
        if not old:
            raise RuntimeError("Couldn't read the macros")
        kept = {"now": now, "old": old, "new": st["macros"]}
        await self._macros_note(kept=kept)
        if await self._macros_noted("kept") != kept:
            # (a full disk: with no way back, nothing is changed)
            raise RuntimeError("Couldn't keep a copy of the older macros")
        try:
            await macros.install(client, list(self.printer.objects),
                                 own_only=self._on_printer)
        except Exception:
            # The connection can go right after they were written: the
            # older ones are kept unless they're seen to be there still
            if await client.fetch_text(
                    "/server/files/config/" + macros.MACRO_FILE) == old:
                await self._macros_note(kept=None)
            else:
                self._spawn(self._macros_watch())
            raise
        logging.info("[pushraker] %s: macros updated from version %s to %s",
                     self.name, was, now)
        self.macros_old = None
        started: Optional[bool] = None
        try:
            # (another Pushraker on this printer may have been first)
            if (await macros.running(client) or 0) < now and \
                    await macros.nothing_to_lose(client):
                await client.call("printer.restart")
                started = await self._macros_started(MACROS_START[1])
            elif (await macros.running(client) or 0) >= now:
                started = await self._macros_started(0.)
        except Exception as e:
            logging.info("[pushraker] %s: Klipper not restarted for the "
                         "macros: %s", self.name, i18n.in_english(e))
        if started is None:
            self._spawn(self._macros_watch())
        if started is not False:
            await self.macros_update(was, now, True, later=started is None)

    async def _macros_started(self, wait: float) -> Optional[bool]:
        """Klipper looked at, for `wait` seconds at most, after new macros
        were written: True, it runs them (or they're gone since); False,
        it couldn't start with them and the old ones are back; None:
        neither yet."""
        until = time.monotonic() + wait
        while not getattr(self, "_closed", False):
            try:
                got = await self._macros_look_at()
                if got is not None:
                    return got
            except Exception as e:
                # (Klipper or the printer on its way up)
                logging.debug("[pushraker] %s: macros: %s", self.name,
                              i18n.in_english(e))
            if time.monotonic() >= until:
                break
            await asyncio.sleep(MACROS_START[0])
        return None

    async def _macros_look_at(self) -> Optional[bool]:
        client = self.server.client
        kept = await self._macros_noted("kept")
        if not isinstance(kept, dict):
            return True
        info = await client.call("printer.info")
        if (info or {}).get("state") == "ready":
            runs = await macros.running(client)
            if runs is None or runs >= int(kept.get("now") or 0):
                await self._macros_note(kept=None)
                return True
            return None
        why = macros.blamed(info)
        if not why:
            return None
        back = await macros.put_back(client, str(kept.get("old") or ""),
                                     str(kept.get("new") or ""))
        await self._macros_note(kept=None, **(
            {"failed": kept.get("now")} if back else {}))
        if not back:
            return True         # changed since, by someone else
        try:
            await client.call("printer.restart")
        except Exception as e:
            logging.info("[pushraker] %s: Klipper not restarted: %s",
                         self.name, i18n.in_english(e))
        self._pushraker_error(i18n.t("srv.cmp.macros.back"), why, mine=True)
        return False

    async def _macros_watch(self) -> None:
        """New macros Klipper hasn't started with yet: looked at until it
        has, also after Pushraker itself was restarted meanwhile."""
        while not getattr(self, "_closed", False):
            await asyncio.sleep(MACROS_WATCH)
            if getattr(self.server, "client", None) is None or \
                    await self._macros_started(0.) is not None:
                return

    # An update of Pushraker is running (this process's: every printer's)
    _updating = False

    async def _ep_selfupdate(self, web_request: Any) -> Dict[str, Any]:
        """Updating pushraker itself (pushraker.selfupdate), on the
        printer: how it was installed and the newest release (GET); the
        update (POST), only from the user's button, never while printing.
        Standalone, the host does this (/api/selfupdate)."""
        if not self._on_printer:
            raise self.server.error(i18n.t("srv.cmp.upd.standalone"), 400)
        # Never looked up unasked: GET says how it's updated; POST
        # action=check asks PyPI; action=update updates
        if web_request.get_action() == "GET":
            return selfupdate.status()
        how = selfupdate.method()
        action = str(web_request.get_args().get("action") or "")
        if action == "auto" and selfupdate.checks_itself(how):
            # Check for updates automatically, from Save & Apply
            selfupdate.set_auto(cfgmod.truthy(
                web_request.get_args().get("on")))
            return selfupdate.status()
        if action == "close":
            # The banner's ✕: that version skipped
            selfupdate.close_banner(web_request.get_args().get("version"))
            return selfupdate.status()
        if how not in selfupdate.CHECKABLE or \
                action not in ("check", "update"):
            raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        try:
            new, err = (await selfupdate.check())["latest"], ""
        except Exception as e:
            new, err = "", i18n.t("srv.cmp.upd.lost", why=e)
        if action == "check":
            # Asked for: a version skipped with the banner's ✕ shows again
            selfupdate.close_banner("")
            out = selfupdate.status(new, err)
            out["plugins"] = await self._plugin_updates_now()
            return out
        if how not in ("pip", "installer"):
            raise self.server.error(i18n.t("srv.cmp.upd.not_here"), 400)
        if not new or not selfupdate.newer(new):
            raise self.server.error(err or i18n.t("srv.cmp.upd.current"), 400)
        if self._busy():
            raise self.server.error(i18n.t("srv.cmp.upd.printing"), 409)
        # One update at a time (Update pressed twice, two tabs: two pips
        # wrote the same files, and Moonraker restarted under the second)
        if PushNotifications._updating or selfupdate.installer_running():
            raise self.server.error(i18n.t("srv.cmp.upd.running"), 409)
        PushNotifications._updating = True
        try:
            if how == "installer":
                await selfupdate.start_installer(new)
                # (it runs beside this, and restarts Moonraker. When it
                # stops before that, another can be started)
                PushNotifications._updating = False
                return {"version": new, "restarting": True}
            await selfupdate.pip_install(new)
        except BaseException:
            PushNotifications._updating = False
            raise
        # (left set: Moonraker restarts)
        client = getattr(self.server, "client", None)
        if client is None:
            PushNotifications._updating = False
            return {"version": new, "restarting": False}
        # Answered first: Moonraker restarts right after
        asyncio.get_event_loop().call_later(
            1., lambda: self._spawn(self._restart_moonraker(client)))
        if self._busy():
            # (a print started while pip ran, up to 15 minutes)
            raise self.server.error(i18n.t("srv.cmp.upd.waits"), 409)
        return {"version": new, "restarting": True}

    async def _restart_moonraker(self, client: Any) -> None:
        """Moonraker restarted, never while printing: once it's over, and
        what is sent about its end is through (SENDS_WAIT at most)."""
        try:
            if self._busy():
                logging.info("[pushraker] updated: Moonraker restarts when "
                             "the print is over")
            while self._busy():
                await self._until_idle()
                until = time.monotonic() + SENDS_WAIT
                while any(g.waiting for g in self._gates.values()) and \
                        time.monotonic() < until and not self._busy():
                    await asyncio.sleep(SENDS_POLL)
            await client.call("server.restart")
        except Exception as e:
            logging.info("[pushraker] restarting Moonraker: %s",
                         i18n.in_english(e))
            # (Update can be pressed again)
            PushNotifications._updating = False

    async def _ep_resources(self, web_request: Any) -> Dict[str, Any]:
        """About: the storage Pushraker's own files take (on a printer:
        its folder and its logs, nothing of Moonraker's; standalone: its
        data folder, every printer), and standalone the memory Pushraker
        uses now. Read when asked."""
        data = self._data_path
        if self._on_printer:
            logs = self._logs_dir
            paths = [os.path.join(data, "pushraker")] + [
                os.path.join(logs, n) for n in (
                    os.listdir(logs) if os.path.isdir(logs) else [])
                if n.startswith("pushraker")]
        else:
            # <data>/printers/<id>: the host's data folder, two up
            paths = [os.path.dirname(os.path.dirname(data))]
        used = await self.eventloop.run_in_thread(
            resources.folder_size, *paths)
        return {"memory": None if self._on_printer else resources.rss(),
                "storage": used}

    async def _ep_screen(self, web_request: Any) -> Dict[str, Any]:
        """HelixScreen (plugins/helixscreen): whether the printer has it,
        and whether pushraker's screen plugin is on it (GET); add or remove
        it (POST action: add | remove), at once, only when asked."""
        client = getattr(self.server, "client", None)
        if client is None:
            # Without the Moonraker connector: nothing to offer
            return {"helixscreen": False, "added": False, "by_hand": False,
                    "current": False}

        async def exists(path: str) -> bool:
            try:
                await client.http_json(
                    "GET", "/server/files/directory?path=config/"
                    + urllib.parse.quote(path))
                return True
            except Exception:
                return False

        me = getattr(client, "agent", "pushraker")

        async def state() -> Dict[str, Any]:
            # HelixScreen's folder in the printer's config, which a fresh
            # HelixScreen may not have made yet: the plugin installed by
            # the user says they have it just as well
            folder = await exists("helixscreen")
            # (Standalone, the folder only: a plugin installed for other
            # printers says nothing about this one)
            have = folder or (self._on_printer and extensions.REGISTRY
                              .user_installed("helixscreen"))
            mark = await client.fetch_text(
                "/server/files/config/helixscreen/plugins/pushraker/"
                ".installed-by-pushraker") if folder else None
            here = await exists("helixscreen/plugins/pushraker") \
                if folder else False
            # The marker: "pushraker <version> [<agent>]" (no agent: the
            # printer's own, from before standalone could add it)
            # then the screen plugin's version (none: from before 0.5)
            words = (mark or "").split()
            by = words[2] if len(words) > 2 else "pushraker"
            mine = mark is not None and by == me
            on_printer = words[3] if len(words) > 3 else ""
            now = str((extensions.REGISTRY.manifest("helixscreen") or {})
                      .get("version") or "")
            return {"helixscreen": have, "added": mine,
                    "other": mark is not None and not mine,
                    "other_is_printers": mark is not None and not mine
                    and by == "pushraker",
                    "by_hand": here and mark is None,
                    # The version on the printer's screen ("": unknown)
                    # and whether it's the plugin's version here
                    "version": on_printer if mine else "",
                    "current": mine and (on_printer == now if on_printer
                                         else words[1:2] == [__version__])}
        if web_request.get_action() == "GET":
            return await state()
        action = str(web_request.get_args().get("action") or "")
        if action in ("add", "remove") and self._busy():
            # (as every plugin change)
            raise self.server.error(i18n.t("srv.cmp.helix.printing"), 409)
        st = await state()
        if action == "add":
            if not st["helixscreen"]:
                raise self.server.error(i18n.t("srv.cmp.helix.none"), 400)
            if st["by_hand"]:
                raise self.server.error(
                    i18n.t("srv.cmp.helix.by_hand"), 400)
            reg = extensions.REGISTRY
            if not reg.installed("helixscreen"):
                await self.eventloop.run_in_thread(reg.install,
                                                   "helixscreen", [])
            mod = reg.module("helixscreen")
            if mod is None:
                raise self.server.error(i18n.t("srv.cmp.helix.download"), 500)
            try:
                data_files = mod.files(me)
            except TypeError:
                data_files = mod.files()
            for rel, data in data_files.items():
                folder, _, name = (mod.TARGET + "/" + rel).rpartition("/")
                await client.upload("config", name, data, folder)
            ver = str((reg.manifest("helixscreen") or {}).get("version")
                      or "")
            await client.upload("config", mod.MARKER,
                                f"pushraker {__version__} {me} {ver}\n"
                                .encode(), mod.TARGET)
            self.on_added("helixscreen", True)
        elif action == "remove":
            if not st["added"]:
                raise self.server.error(i18n.t("srv.cmp.helix.nothing"),
                                        400)
            await client.http_json(
                "DELETE", "/server/files/directory?path=config/helixscreen/"
                "plugins/pushraker&force=true")
            self.on_added("helixscreen", False)
        else:
            raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        return await state()

    async def screen_follow(self, why: str, log: List[str]) -> None:
        """The HelixScreen plugin's part on this printer's touchscreen,
        once added there (the plugin's Settings), follows the plugin:
        updated with it ("update": a new version, or another version
        chosen), removed with it ("remove"). Said in `log`; a failure is
        said, never raised."""
        try:
            st = await self._ep_screen(_Request("GET", {}))
            act = ""
            if why == "update" and st.get("added") \
                    and not st.get("current"):
                act, said = "add", i18n.t("srv.cmp.helix.updated")
            elif why == "remove" and st.get("added"):
                act, said = "remove", i18n.t("srv.cmp.helix.removed")
            if act:
                await self._ep_screen(_Request("POST", {"action": act}))
                log.append(f"{self.name}: {said}")
        except Exception as e:
            log.append(f"!! {self.name}: HelixScreen: "
                       f"{getattr(e, 'message', None) or e}")

    # Download diagnostics (21 Dec): built on disk, a piece at a time, in
    # the background; the finished file is kept DIAG_KEEP for its link
    # (Pushraker › About, and the Diagnostics ready notification), then
    # deleted. On a printer it's in Moonraker's logs folder (Moonraker
    # serves it there); one at a time, a new one replacing the last
    DIAG_KEEP = 24 * 3600
    DIAG_PREFIX = "pushraker-diagnostics-"
    # Free disk needed before starting, on a printer (its logs, photos
    # and last file, with room to spare)
    DIAG_DISK_MB = 100

    async def _ep_diagnostics(self, web_request: Any) -> Dict[str, Any]:
        """Pushraker › About › Download diagnostics: logs, configuration,
        Klipper's state, the last printed file and an API check, scrubbed,
        in one .zip (the Moonraker connector's diagnostics.py). Never sent
        anywhere by pushraker.

        action: progress (how far along), cancel, start (in the background:
        the file and a Diagnostics ready notification when it's done),
        file (the finished file: name, size, url, until), delete (it, now).
        No action (an older page or caller): built, then given back as
        base64 in the answer (only: pushraker; bundled: standalone's)."""
        args = web_request.get_args()
        action = args.get("action")
        if action == "progress":
            # How far along a download in progress is (the page's bar)
            return {"percent": self._diag_percent,
                    "stage": self._diag_stage,
                    "running": bool(self._diag_running
                                    or self._diag_pending)}
        if action == "cancel":
            # Cancel, by the bar: the gathering stops at its next step
            self._diag_cancel = bool(self._diag_running
                                     or self._diag_pending)
            return {"cancelled": self._diag_cancel}
        if action == "file":
            return {"file": self._diag_info()}
        if action == "send":
            return await self._diag_send()
        if action == "send_cancel":
            up = (self._diag_file or {}).get("up")
            if up is not None:
                up.stop()
            return {"cancelled": up is not None}
        if action == "delete":
            self._diag_drop()
            return {"file": None}
        only = "pushraker" if args.get("only") == "pushraker" else ""
        if action == "start":
            if not self._on_printer:
                raise self.server.error(i18n.t("srv.cmp.diag.standalone"), 400)
            # (said now, not when the task first runs: a second press in
            # the same moment started a second one, which failed and
            # deleted the first one's file)
            if self._diag_pending:
                raise self.server.error(i18n.t("srv.cmp.diag.busy"), 409)
            # A new one replaces the last once it's done (_diag_background):
            # a run that's refused or fails leaves the last file. Only
            # without room for both does it go first (note: said)
            note = self._diag_ready_check(replace=True)
            self._diag_error = ""
            self._diag_pending = True
            self._spawn(self._diag_background(only,
                                              bool(args.get("history"))))
            return {"started": True, **({"note": note} if note else {})}
        # An older caller: built on disk, then read back once
        tmp = tempfile.mkdtemp(prefix="pushraker-diag-")
        try:
            dest = os.path.join(tmp, "out.zip")
            name = await self.diag_to_file(dest, only,
                                           bool(args.get("bundled")),
                                           bool(args.get("history")))
            data = await lowprio.run(lambda: open(dest, "rb").read())
            encoded = await lowprio.run(
                lambda: base64.b64encode(data).decode("ascii"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._trim_later()
        return {"name": name, "size": len(data), "data": encoded}

    async def _diag_send(self) -> Dict[str, Any]:
        """Send to Pushraker team: the finished download uploaded to the
        project's relay (diagsend.py), because the user pressed the
        button; the code to paste into a GitHub issue back. On a printer
        never while printing."""
        f = self._diag_file
        if not f or not os.path.isfile(f["path"]):
            raise self.server.error(i18n.t("srv.cmp.diag.none"), 404)
        if f.get("code"):
            # (sent already: the same code, not a second upload)
            return {"code": f["code"]}
        if self._on_printer and self._ps_state() in ("printing", "paused"):
            raise self.server.error(i18n.t("srv.cmp.diag.send_later"),
                                    409)
        if not diagsend.available():
            raise self.server.error(i18n.t("srv.cmp.diag.no_relay"), 502)
        up = f.setdefault("up", diagsend.Upload())
        if not up.running:
            # In the background: the page follows its percent (the file
            # action) and can stop it (send_cancel)
            up.begin()
            self._spawn(self._diag_upload(f, up))
        return {"started": True}

    def _issue_fields(self) -> Dict[str, str]:
        try:
            reg = extensions.REGISTRY
            key = str(getattr(self.printer, "key", "generic"))
            ids = sorted(e for e in dict.fromkeys(
                list(reg.catalog) + list(reg.third_party()))
                if reg.installed(e))

            def version(e: str) -> str:
                return str((reg.manifest(e) or {}).get("version") or "")
            return diagsend.issue_fields(
                diagsend.ON_PRINTER,
                [{"model": self.printer.model(self._hostname),
                  "harness": f"{key} {version(key)}".strip(),
                  "connector": "Moonraker"}],
                [((reg.manifest(e) or {}).get("name") or e, version(e))
                 for e in ids])
        except Exception:       # (never in the way of the file's info)
            return diagsend.issue_fields(diagsend.ON_PRINTER, [], [])

    async def _diag_upload(self, f: Dict[str, Any], up: Any) -> None:
        def printing() -> str:
            # (a print started meanwhile: the printer's, not the send's;
            # or closed: what this knows of the printer is old)
            return (i18n.t("srv.cmp.diag.send_stopped")
                    if self._closed or self._on_printer
                    and self._ps_state() in ("printing", "paused") else "")
        got = await lowprio.run(up.run, f["path"], printing)
        if got:
            f["code"] = got["code"]
            logging.info("[pushraker] diagnostics sent to the Pushraker "
                         "team (%s, %d part(s))", got["code"], got["parts"])
        elif up.error:
            logging.info("[pushraker] diagnostics: %s", up.error)

    def _diag_ready_check(self, replace: bool = False) -> str:
        """Before a download: not while printing, not two at once, not
        short of memory or (on a printer) of disk. Refused with why.
        replace: short of disk, the last download is deleted when that
        makes the room, and this says so ("" otherwise)."""
        if self._on_printer and self._ps_state() in ("printing", "paused"):
            # Inside Moonraker, on the printer's own small computer: never
            # while a print could be hurt by the load
            raise self.server.error(i18n.t("srv.cmp.diag.later"),
                                    409)
        if self._diag_running:
            # One at a time (a second press, the page trying again)
            raise self.server.error(i18n.t("srv.cmp.diag.busy"), 409)
        if self._on_printer:
            free = bootguard.free_mb()
            if 0 <= free < bootguard.MIN_FREE_MB:
                raise self.server.error(
                    i18n.t("srv.cmp.diag.memory", free=free), 409)
            try:
                disk = shutil.disk_usage(self._logs_dir).free // (1 << 20)
            except OSError:
                disk = -1
            if 0 <= disk < self.DIAG_DISK_MB:
                last = (self._diag_file or {}).get("size") or 0
                if replace and disk + (last >> 20) >= self.DIAG_DISK_MB:
                    self._diag_drop()
                    logging.info("[pushraker] diagnostics: only %d MB of "
                                 "disk free, the last file deleted first",
                                 disk)
                    return i18n.t("srv.cmp.diag.disk_freed")
                raise self.server.error(
                    i18n.t("srv.cmp.diag.disk", free=disk,
                           need=self.DIAG_DISK_MB), 409)
        return ""

    async def diag_to_file(self, dest: str, only: str = "",
                           bundled: bool = False,
                           history: bool = False) -> str:
        """This printer's diagnostics (only="pushraker": Pushraker's alone)
        written to `dest` a piece at a time; its file name back. bundled:
        part of standalone's download of every printer (its own log and
        memory report added once there, not here). history: with the
        notification history and its photos (asked for: they hold the
        most that is personal, and most of the size)."""
        self._diag_ready_check()
        budget = bootguard.Budget() if self._on_printer else None
        client = getattr(self.server, "client", None)
        # The connector this printer is reached through (Bambu Lab's has
        # its own diagnostics)
        mod = extensions.REGISTRY.module(
            getattr(client, "CONNECTOR", "") or CONNECTOR)
        if client is None or mod is None:
            raise self.server.error(i18n.t("srv.cmp.diag.connector"), 400)
        import importlib
        diag = importlib.import_module(mod.__name__ + ".diagnostics")
        s = self.settings or {}
        extra = {
            "pushraker": __version__, "on_printer": self._on_printer,
            "printer": {"name": self.name,
                        "model": self.printer.model(self._hostname),
                        "harness": type(self.printer).__name__,
                        "objects": len(self.printer.objects),
                        "extruders": self.printer.extruders},
            "plugins": [getattr(m, "__name__", "") for m in
                        self.printer.mmu_mods],
            "mmu": self._mmu_units(),
            "notifications_not_available_here":
                sorted(self.printer.missing_rows()),
            "settings": cfgmod.backup(s, __version__, "")["settings"]
            if s else None}
        self._diag_percent = 0
        self._diag_stage = "gathering"
        self._diag_cancel = self._closed

        def progress(pct: int, stage: str = "gathering") -> None:
            if getattr(self, "_diag_cancel", False):
                raise RuntimeError(i18n.t("srv.cmp.diag.cancelled"))
            self._diag_percent = pct
            self._diag_stage = stage
            if budget is not None:
                budget.check()
            if self._on_printer and self._ps_state() in ("printing",
                                                          "paused"):
                # A print started meanwhile: the rest left undone
                raise bootguard.TooHeavy(i18n.t("srv.cmp.diag.stopped"))
        self._diag_running = True
        try:
            if not bundled:
                # What the memory is used for (standalone's download of
                # every printer has one for the whole install instead)
                from . import memstat
                try:
                    extra["memory"] = await lowprio.run(
                        memstat.census, {self.name: self}, 40,
                        asyncio.all_tasks())
                except Exception as e:
                    extra["memory"] = {"error": str(e)}
            if only == "pushraker":
                name = await self._diag_own(client, extra, dest)
            else:
                # Its heavy work (scrubbing, zipping) at the lowest
                # priority, never on Moonraker's own loop; on disk
                import inspect
                takes = inspect.signature(diag.collect).parameters
                # (an older connector names it by the computer's clock)
                more = {"now": self._local_now()} if "now" in takes else {}
                if "literals" in takes:
                    # (names in the settings that say whose they are)
                    from . import scrub as scrubmod
                    more["literals"] = scrubmod.settings_literals(
                        self.settings)
                if "out_path" in takes:
                    name, _ = await diag.collect(
                        client, extra, __version__, self.name, lowprio.run,
                        progress, out_path=dest, **more)
                else:
                    # An older connector (its bytes): written to the file
                    name, data = await diag.collect(
                        client, extra, __version__, self.name, lowprio.run,
                        progress, **more)

                    def write(data: bytes = data) -> None:
                        with open(dest, "wb") as f:
                            f.write(data)
                    await lowprio.run(write)
                    del data
            if self._diag_cancel:
                raise RuntimeError(i18n.t("srv.cmp.diag.cancelled"))
            if history:
                # This printer's notification history, with its photos
                self._diag_room(budget)
                await lowprio.run(self._add_history, dest)
            if not self._on_printer and not bundled:
                # Standalone, this printer alone: its own log too (in a
                # download of several printers, it's added once, at the
                # end; on a printer, pushraker's lines are in Moonraker's)
                from . import scrub as scrubmod
                from .standalone import hostlog
                await lowprio.run(hostlog.add_to_file, dest,
                                  scrubmod.settings_literals(self.settings))
        except bootguard.TooHeavy as e:
            logging.error("[pushraker] diagnostics: %s", i18n.in_english(e))
            raise self.server.error(i18n.t("srv.cmp.diag.failed", why=e), 500)
        except Exception as e:
            # Cancel is the user's own doing: not an error to report
            if self._diag_cancel:
                logging.info("[pushraker] diagnostics cancelled")
            else:
                logging.exception("[pushraker] diagnostics")
            raise self.server.error(i18n.t("srv.cmp.diag.failed", why=e), 500)
        finally:
            self._diag_running = False
        return name

    async def _diag_background(self, only: str = "",
                               history: bool = False) -> None:
        """Download diagnostics, on a printer, in the background: the file
        in Moonraker's logs folder (replacing the last one), its link in
        a Diagnostics ready notification. The page needn't stay open."""
        folder = self._logs_dir
        part = os.path.join(folder, self.DIAG_PREFIX + "in-progress.part")
        # (under way until its file is the one offered: the page asks)
        self._diag_pending = True
        try:
            if not await self._diag_make(part, folder, only, history):
                return
        finally:
            self._diag_pending = False
        self._trim_later()
        await self.diagnostics_ready(self._diag_info())

    async def _diag_make(self, part: str, folder: str, only: str,
                         history: bool) -> bool:
        """The file made, then put in the last one's place. False: it
        wasn't (_diag_error says why; "" for cancelled)."""
        try:
            name = await self.diag_to_file(part, only, history=history)
        except Exception as e:
            # Cancelled is the user's own doing: nothing to report
            self._diag_error = "" if self._diag_cancel else str(
                getattr(e, "message", "") or e)
            try:
                os.remove(part)
            except OSError:
                pass
            return False
        self._diag_error = ""
        if not self._diag_cancel:
            try:
                # Its identifier: in the file and in its name (what a
                # GitHub issue is matched to, if it's sent to the team)
                name = diagsend.named(name, await lowprio.run(
                    diagsend.stamp, part))
            except Exception as e:
                logging.info("[pushraker] diagnostics: no identifier "
                             "(%s)", i18n.in_english(e))
        if self._diag_cancel:
            # Cancelled in the last stretch (history, photos): no file,
            # no notification
            try:
                os.remove(part)
            except OSError:
                pass
            return False
        final = os.path.join(folder, os.path.basename(name))
        try:
            os.replace(part, final)
        except OSError as e:
            self._diag_error = i18n.t("srv.cmp.diag.failed", why=e)
            return False
        if (self._diag_file or {}).get("path") != final:
            self._diag_drop()
        self._diag_adopt(final)
        return True

    def _diag_url(self, name: str) -> str:
        """Where the finished file downloads from, as a phone reaches it:
        Moonraker's logs folder, at the printer's UI address (the remote
        access address when set), else its address on the network."""
        import urllib.parse as up
        base = ""
        pu = (self.settings or {}).get("printer_url") or ""
        if pu and not cfgmod.is_app_url(pu):
            p = up.urlsplit(pu)
            if p.scheme and p.netloc:
                base = f"{p.scheme}://{p.netloc}"
        if not base:
            host = self._probe_host()
            port = self._web_port()
            base = f"http://{host}" + (f":{port}" if port else "") \
                if host else ""
        return base + "/server/files/logs/" + up.quote(name) if base else ""

    def _diag_adopt(self, path: str) -> None:
        """This file is the finished download: kept until DIAG_KEEP after
        it was made, then deleted."""
        try:
            made = os.path.getmtime(path)
            size = os.path.getsize(path)
        except OSError:
            return
        self._diag_file = {"path": path, "name": os.path.basename(path),
                           "size": size, "made": made,
                           # (sent before a restart: still known)
                           "code": diagsend.was_sent(path)}
        left = made + self.DIAG_KEEP - time.time()
        if self._diag_timer is not None:
            self._diag_timer.cancel()
            self._diag_timer = None
        if left <= 0:
            self._diag_drop()
            return
        try:
            self._diag_timer = asyncio.get_running_loop().call_later(
                left, self._diag_drop)
        except RuntimeError:
            pass

    def _diag_info(self) -> Optional[Dict[str, Any]]:
        """The finished download, for the page and the notification:
        name, size (bytes), url, until (when it's deleted, Unix time);
        error: why the last one failed. None when there's none."""
        f = self._diag_file
        if f and not os.path.isfile(f["path"]):
            self._diag_file = f = None
        err = {"error": self._diag_error} if self._diag_error else {}
        if not f:
            return err or None
        # (a run that failed since: said, the earlier file still offered)
        return dict({"name": f["name"], "size": f["size"],
                     # (sent to the Pushraker team: its code; whether
                     # this Pushraker has anywhere to send it)
                     "code": f.get("code") or "",
                     "can_send": diagsend.available(),
                     # (a send under way or failed: its percent, why)
                     "upload": f["up"].info() if f.get("up") else None,
                     # (what Open a GitHub issue fills in from here)
                     "issue": self._issue_fields(),
                     "url": self._diag_url(f["name"]),
                     "path": "/server/files/logs/" + f["name"],
                     "until": f["made"] + self.DIAG_KEEP}, **err)

    def _diag_drop(self) -> None:
        """The finished download deleted (Delete, its 24 hours up, or a
        new one replacing it)."""
        if self._diag_timer is not None:
            self._diag_timer.cancel()
            self._diag_timer = None
        f, self._diag_file = self._diag_file, None
        if f:
            if f.get("up"):
                f["up"].stop()
            diagsend.forget_sent(f["path"])
            try:
                os.remove(f["path"])
            except OSError:
                pass

    def _diag_find(self) -> None:
        """At start, on a printer: a download left from before Moonraker
        restarted kept for the rest of its 24 hours; older ones, and one
        cut short, deleted."""
        if not self._on_printer:
            return
        try:
            names = [n for n in os.listdir(self._logs_dir)
                     if n.startswith(self.DIAG_PREFIX)]
        except OSError:
            return
        done = sorted((n for n in names if n.endswith(".zip")),
                      key=lambda n: os.path.getmtime(
                          os.path.join(self._logs_dir, n)))
        for n in names:
            if n.endswith(".part") or (
                    done and n not in (done[-1],
                                       done[-1] + diagsend.SENT)):
                try:
                    os.remove(os.path.join(self._logs_dir, n))
                except OSError:
                    pass
        if done:
            self._diag_adopt(os.path.join(self._logs_dir, done[-1]))

    async def diagnostics_ready(self, info: Optional[Dict[str, Any]],
                                url: str = "") -> bool:
        """The Diagnostics ready notification: the file's name, size and
        link, and how long it's kept. True when it went out."""
        if not info or not info.get("name") or \
                "pushraker_diagnostics" not in self.rows:
            return False
        url = url or str(info.get("url") or "")
        size_mb = round(int(info.get("size") or 0) / 1048576, 1)
        event = {"file": info["name"], "size_mb": size_mb, "url": url,
                 "kept": tp.Duration(self.DIAG_KEEP)}
        return await self._send(
            "pushraker_diagnostics", self._title("pushraker_diagnostics"),
            self._lines(f"{info['name']} ({size_mb:g} MB) is ready.",
                        f"Download: {url}" if url else
                        "Download it from Pushraker › About.",
                        "Kept 24 hours."),
            event=event)

    def _trim_later(self) -> None:
        """On a printer, half a minute after diagnostics were sent: the
        memory they took back to the system (resources.trim), at the
        lowest priority, and not while printing. Standalone trims after
        its own download (host.h_diagnostics)."""
        if not self._on_printer:
            return

        def go() -> None:
            if self._ps_state() in ("printing", "paused"):
                return
            from . import resources
            asyncio.ensure_future(lowprio.run(resources.trim))
        try:
            asyncio.get_running_loop().call_later(30, go)
        except RuntimeError:
            pass

    # Pushraker only, on a printer: this much of Moonraker's log is read
    # for Pushraker's lines
    DIAG_OWN_LOG = 8 * 1024 * 1024

    async def _diag_own(self, client: Any, extra: Dict[str, Any],
                        dest: str) -> str:
        """Pushraker alone, written to `dest`: pushraker.json and, on a
        printer, Pushraker's lines of Moonraker's log (standalone's own
        log is added by the caller). Scrubbed as the rest is; its file
        name back."""
        import zipfile
        from . import scrub as scrubmod
        self._diag_percent, self._diag_stage = 5, "gathering"
        tmp = tempfile.mkdtemp(prefix="pushraker-diag-")
        log = ""
        try:
            if self._on_printer:
                try:
                    log = os.path.join(tmp, "log")
                    if not await client.download(
                            "/server/files/logs/moonraker.log", log,
                            self.DIAG_OWN_LOG, tail=True):
                        log = ""
                except Exception as e:
                    logging.info("[pushraker] diagnostics: Moonraker's "
                                 "log: %s", i18n.in_english(e))
                    log = ""
            self._diag_percent, self._diag_stage = 50, "anonymizing"
            settings = self.settings

            def build() -> None:
                literals = scrubmod.literals_from(extra) + \
                    scrubmod.settings_literals(settings)
                with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED,
                                     compresslevel=1) as z:
                    z.writestr("pushraker.json", json.dumps(
                        scrubmod.scrub_data(extra, literals), indent=1,
                        default=str))
                    # (the bar moves through the log, 50% to 99%)
                    size = os.path.getsize(log) if log else 0

                    def moved(done: int) -> None:
                        # (each piece of the log: Cancel and a print
                        # starting stop this one too)
                        if self._diag_cancel:
                            raise RuntimeError(i18n.t("srv.cmp.diag.cancelled"))
                        if self._on_printer and self._ps_state() in (
                                "printing", "paused"):
                            raise bootguard.TooHeavy(
                                i18n.t("srv.cmp.diag.stopped"))
                        self._diag_percent = 50 + int(
                            49 * min(done, size) / max(1, size))
                    if log:
                        self._diag_log_into(z, log, literals, moved)
                    # Debug logging on: the whole recording, a piece at a
                    # time (many MB: never all of it in memory)
                    h = debuglog.handler
                    for name in ((debuglog.NAME, debuglog.NAME + ".1")
                                 if debuglog.debug and h is not None
                                 and self._on_printer else ()):
                        path = os.path.join(
                            os.path.dirname(h.baseFilename), name)
                        if os.path.isfile(path):
                            # (the long part: Cancel and a print starting
                            # stop it here too)
                            self._diag_stream(z, "logs/" + name, path,
                                              literals, lambda: moved(size))
            await lowprio.run(build)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._diag_percent = 100
        stamp = self._local_now().strftime("%Y-%m-%d-%H%M")
        return f"pushraker-diagnostics-pushraker-only-{stamp}.zip"

    @staticmethod
    def _diag_stream(z: Any, arc: str, path: str,
                     literals: List[str],
                     check: Optional[Callable[[], None]] = None) -> None:
        """A text file into an open .zip as `arc`, scrubbed a piece of
        whole lines at a time. check(): called before each piece (it
        raises to stop: Cancel, a print starting)."""
        import zipfile
        from . import scrub as scrubmod
        info = zipfile.ZipInfo(arc, time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        with open(path, encoding="utf-8", errors="replace") as f, \
                z.open(info, "w", force_zip64=True) as out:
            for piece in scrubmod.pieces(f, 1 << 20):
                if check is not None:
                    check()
                out.write(scrubmod.scrub_text(
                    "".join(piece), literals).encode("utf-8"))

    @staticmethod
    def _diag_log_into(z: Any, path: str, literals: List[str],
                       moved: Optional[Callable[[int], None]] = None
                       ) -> None:
        """Pushraker's lines of a Moonraker log into an open .zip
        (logs/moonraker-pushraker-lines.log): each line naming it, and the
        lines under it that belong to it (a traceback), scrubbed and
        written as they're found."""
        import zipfile
        from . import scrub as scrubmod
        info = zipfile.ZipInfo("logs/moonraker-pushraker-lines.log",
                               time.localtime()[:6])
        info.compress_type = zipfile.ZIP_DEFLATED
        held: List[str] = []
        size = 0
        mine = False
        read = 0
        with open(path, encoding="utf-8", errors="replace") as f, \
                z.open(info, "w", force_zip64=True) as out:
            for line in f:
                read += len(line)
                if moved is not None and read % (1 << 16) < len(line):
                    moved(read)
                if re.match(r"\d{4}-\d\d-\d\d ", line):
                    mine = "pushraker" in line.lower()
                if mine:
                    held.append(line)
                    size += len(line)
                    if size >= 1 << 20:
                        out.write(scrubmod.scrub_text(
                            "".join(held), literals).encode("utf-8"))
                        held, size = [], 0
            if held:
                out.write(scrubmod.scrub_text(
                    "".join(held), literals).encode("utf-8"))

    @staticmethod
    def _diag_log_lines(path: str) -> str:
        """Pushraker's lines of a Moonraker log: each line naming it, and
        the lines under it that belong to it (a traceback)."""
        out: List[str] = []
        mine = False
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if re.match(r"\d{4}-\d\d-\d\d ", line):
                    mine = "pushraker" in line.lower()
                if mine:
                    out.append(line)
        return "".join(out)

    # Diagnostics on a printer: at most this much of the history's photos
    DIAG_PHOTOS_MAX = 20 * 1024 * 1024

    @staticmethod
    def _diag_room(budget: Optional[bootguard.Budget]) -> None:
        """On a printer, before the diagnostics grow again: TooHeavy when
        Moonraker has grown past its budget or the printer is short of
        memory."""
        if budget is None:
            return
        budget.check()
        free = bootguard.free_mb()
        if 0 <= free < bootguard.MIN_FREE_MB:
            raise bootguard.TooHeavy(
                i18n.t("srv.cmp.diag.stopped_memory", free=free))

    def _add_history(self, path: str) -> None:
        """The diagnostics .zip at `path` with this printer's notification
        history added: each notification's record (scrubbed) and its
        photos (as they are: the page says so; what their files say besides
        the picture left out, photo.py), copied from disk into the file. A failure stops there: what was added stays, the .zip still
        whole."""
        import zipfile
        from . import photo, scrub as scrubmod
        folder = self.history.folder
        if not os.path.isdir(folder):
            return
        literals = scrubmod.settings_literals(self.settings)
        try:
            left = self.DIAG_PHOTOS_MAX if self._on_printer else None
            with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED,
                                 compresslevel=1) as z:
                for ident in sorted(os.listdir(folder)):
                    sub = os.path.join(folder, ident)
                    if not histmod.RX_ID.match(ident) or \
                            not os.path.isdir(sub):
                        continue
                    for name in sorted(os.listdir(sub)):
                        p = os.path.join(sub, name)
                        arc = f"notification-history/{ident}/{name}"
                        if name == "entry.json":
                            with open(p, encoding="utf-8") as f:
                                text = f.read()
                            try:
                                text = json.dumps(scrubmod.scrub_data(
                                    json.loads(text), literals))
                            except (ValueError, RecursionError):
                                text = scrubmod.scrub_text(text, literals)
                            z.writestr(arc, text)
                            continue
                        if name.startswith(("rid.", "entry.json")):
                            continue    # (Pushraker's own marks)
                        size = os.path.getsize(p)
                        if size > histmod.PICTURE_MAX or (
                                left is not None and size > left):
                            continue
                        if left is not None:
                            left -= size
                        info = zipfile.ZipInfo(arc, time.localtime(
                            os.path.getmtime(p))[:6])
                        if not photo.copy(p, lambda: z.open(info, "w")):
                            logging.info("[pushraker] diagnostics: %s left "
                                         "out: not readable as a picture",
                                         arc)
        except Exception:
            logging.exception("[pushraker] diagnostics: notification "
                              "history not added")

    async def _ep_notification(self, how: str, args: Dict[str, Any]
                               ) -> Dict[str, Any]:
        """One notification in a file. notification: the editor's
        notification as a file ({kind, id or name, notification}), checked
        like a save and turned into the file, downloaded or sent (via:
        download, push, email). notification_inspect: what the Import
        dialog says about a file. notification_import: a file's
        notification, checked, for the page to put in place (Save & Apply
        saves it)."""
        s = self.settings
        model = self.printer.model(self._hostname)
        file = args.get("file") if how != "notification" else \
            args.get("notification")
        left: List[str] = []
        try:
            kind, ident, n, unused = cfgmod.notification_read(file)
            if how != "notification":
                # (somebody else's file: it doesn't choose where the
                # notification goes, or whether it is sent)
                n, left = cfgmod.notification_foreign(n)
            else:
                # (where it goes is this install's own: not in the file)
                n, left = cfgmod.notification_foreign(
                    n, cfgmod.EXPORT_NO_SETS)
            values = cfgmod.notification_values(
                s, kind, ident, n, self.env, set(self.env.cameras),
                foreign=how != "notification")
        except cfgmod.ConfigError as e:
            raise self.server.error(str(e), 400)
        lost = cfgmod.file_buttons(n.get("buttons"), s)[1]
        if how == "notification_import":
            return dict(values, kind=kind, id=ident)
        label = cfgmod.row_label(ident) if kind == "stock" else ident
        if how == "notification_inspect":
            notes = cfgmod.import_notes(file, __version__, model)
            if kind == "stock" and ident in (
                    set(self.printer.rows_unavailable)
                    | self.printer.missing_rows()):
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["hidden"],
                                    name=label))
            texts = [n.get("title", ""), n.get("contents", "")]
            if kind == "custom" and n.get("when"):
                texts.append("{{ " + str(n["when"]) + " }}")
            missing, unknown = pvalues.check(
                pvalues.referenced(str(t) for t in texts),
                getattr(self.printer, "key", "generic"),
                self.printer.objects)
            if missing:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["missing"],
                                    values=", ".join(missing)))
            if unknown:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["unknown"],
                                    values=", ".join(unknown)))
            if lost:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["buttons"],
                                    names=", ".join(lost)))
            if left:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["left_out"],
                                    names=", ".join(left)))
            if unused:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["unused"],
                                    keys=", ".join(unused)))
            return {"kind": kind, "id": ident, "label": label,
                    "notes": notes}
        data = cfgmod.notification_export(values, kind, ident, __version__,
                                          model, n.get("buttons"))
        name = cfgmod.notification_file_name(kind, ident)
        via = str(args.get("via") or "download")
        if via == "download":
            return {"name": name, "file": data, "notes": [i18n.t(
                "srv.set.export.left_out", names=", ".join(left))]
                if left else []}
        if via not in ("push", "email"):
            raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        return await self._send_file(
            via, name, data, i18n.t("srv.cmp.file.title", printer=s['name'],
                                    notification=label),
            i18n.t("srv.cmp.file.body", notification=label),
            str(args.get("to") or "").strip(), "notification")

    async def _send_file(self, how: str, name: str, data: Any, title: str,
                         body: str, to: str, what_kind: str
                         ) -> Dict[str, Any]:
        """A JSON file sent by the push service or by email (to `to`), with
        the saved settings, even with notifications off."""
        s = self.settings
        now = datetime.datetime.now(self.tz)
        targets = cfgmod.backup_targets(s)
        dest = {d["id"]: d for d in s.get("destinations") or []}
        if how == "push":
            if targets["push"]:
                raise self.server.error(targets["push"], 400)
            on = cfgmod.view(dict(s, enabled=True),
                             dict(dest[targets["push_dest"]], enabled=True))
            url = cfgmod.row_url(on, "test", "default", self.env)
            what = targets["push_label"]
        else:
            if targets["email"]:
                raise self.server.error(targets["email"], 400)
            on = cfgmod.view(dict(s, enabled=True),
                             dict(dest[targets["email_dest"]], enabled=True))
            if not cfgmod.RX_EMAIL.fullmatch(to):
                raise self.server.error(i18n.t(
                    "srv.cmp.file.to_notification"
                    if what_kind == "notification"
                    else "srv.cmp.file.to_backup"), 400)
            url = cfgmod.email_url(dict(on, email_to=to), inline=False)
            what = to
            if email_html is not None:
                body = email_html.render(title, body, [], "info", None,
                                         now, s["name"])
        ap = apprise.Apprise()
        if not ap.add(url):
            raise self.server.error(i18n.t("srv.cmp.file.address"), 400)
        answers.limit(ap)
        for srv in ap:
            srv.socket_connect_timeout = max(
                srv.socket_connect_timeout, SEND_CONNECT_TIMEOUT)
            srv.socket_read_timeout = max(
                srv.socket_read_timeout, SEND_READ_TIMEOUT)
        channel = "email" if how == "email" else url.split(":", 1)[0]
        tmp = tempfile.mkdtemp(prefix=f"pushraker-{what_kind}-")
        try:
            path = os.path.join(tmp, name)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            mine = AppriseLog.tag(ap)
            self.apprise_log.take(channel, mine)
            ok = await ap.async_notify(title=title, body=body, attach=path)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        if not ok:
            why = short_cause(self.apprise_log.take(channel, mine))
            raise self.server.error(i18n.t(
                "srv.cmp.file.unsent", to=what, why=cause_text(why)), 502)
        return {"name": name, "sent": what}

    async def _restore_view(self, backup: Any) -> Dict[str, Any]:
        """A backup file's settings for the page to load (and save with
        Save & Apply): validated like a save, so nothing in a file gets
        onto the page unchecked; the tokens and passwords stay the ones
        stored here (a "secrets" block in a file from an earlier build is
        ignored). A backup that needs a token this printer doesn't
        have (none, or one for another service) loads all the same,
        switched off for the check: saving asks for the token."""
        try:
            settings = cfgmod.backup_settings(backup)
            data = {k: v for k, v in settings.items()
                    if k not in cfgmod.SECRET_FIELDS
                    + ("secret_for", "email_password_for", "meta")
                    and not k.startswith("has_")}
            data = json.loads(json.dumps(data))
            cfgmod.whole_notes(data, self.settings, cfgmod.backup_knows(
                {"knows": backup.get("knows"), "settings": data},
                str(backup.get("version") or "")))
            other = bool(cfgmod.other_model(
                backup, self.printer.model(self._hostname)))
            if not other:
                cfgmod.old_links(data, self.settings)
            data = self._restore_clean(data, other, self.settings)
            if self.store.shared is not None:
                # Standalone: the destinations are every printer's, not
                # one printer's backup's
                data.pop("destinations", None)
            off = dict(data, enabled=False)
            s = None
            # Last: its destinations off (one whose token isn't here, or is
            # for another host): the page asks for them on saving
            tries = [data, off]
            if isinstance(off.get("destinations"), list):
                tries.append(dict(off, destinations=[
                    dict(x, enabled=False) for x in off["destinations"]
                    if isinstance(x, dict)]))
            for n, d in enumerate(tries):
                try:
                    s = cfgmod.validate(cfgmod.whole_buttons(d),
                                        self.settings, self.env)
                    break
                except cfgmod.ConfigError:
                    if n == len(tries) - 1:
                        raise
            assert s is not None
            s["enabled"] = bool(data.get("enabled", s["enabled"]))
        except cfgmod.ConfigError as e:
            raise self.server.error(i18n.t("srv.cmp.restore.bad", why=e), 400)
        except (TypeError, AttributeError, KeyError, ValueError):
            # (a file with the wrong shape inside: as _ep_backup's)
            logging.exception("pushraker: backup not readable")
            raise self.server.error(
                i18n.t("srv.cmp.backup.unreadable"), 400)
        out = cfgmod.public_view(self._in_use(s), self.env,
                                 self._busy(), __version__)
        out["meta"]["sending"] = (await self._view())["meta"]["sending"]
        self._page_meta(out)
        # Another model's backup and no UI link here: the page fills in
        # this printer's own web page (Printer.web_page)
        out["meta"]["other_model"] = bool(cfgmod.other_model(
            backup, self.printer.model(self._hostname)))
        return {"view": out}

    def _restore_clean(self, data: Dict[str, Any], other: bool,
                       now: Dict[str, Any]) -> Dict[str, Any]:
        """A backup's settings made to fit here: cameras this printer
        doesn't have, and another model's UI link, stay as here."""
        data[cfgmod.AS_STORED] = True
        # Cameras this printer doesn't have (the backup is from another
        # one): the camera chosen here stays, default and per row. While
        # it's off its cameras aren't known: the backup's are kept (one it
        # turns out not to have is marked on the page)
        cams = set(self.env.cameras)
        if not self._cameras_known():
            cams |= {data.get("camera")} | {
                t.get("camera") for t in (data.get("templates") or {}).values()
                if isinstance(t, dict)}
        gone: Set[str] = set()
        if data.get("camera") and data["camera"] not in cams:
            gone |= {data["camera"]} - {now.get("camera")}
            data["camera"] = now.get("camera", "")
            data["camera_none"] = bool(now.get("camera_none"))
        elif "camera" in data:
            # (empty and not chosen as none: the printer's own, the default)
            data["camera_none"] = bool(data.get("camera_none"))
        here_tpl = now.get("templates") or {}
        for key, tpl in (data.get("templates") or {}).items():
            if isinstance(tpl, dict) and tpl.get("camera") \
                    and tpl["camera"] not in cams:
                mine = here_tpl.get(key) if isinstance(
                    here_tpl.get(key), dict) else {}
                gone |= {tpl["camera"]} - {mine.get("camera")}
                tpl["camera"] = mine.get("camera", "")
        # (for the restore to say)
        data["_cameras_gone"] = sorted(map(str, gone))
        # Muted error codes another make writes in another way: the ones
        # that are codes here; none is: the ones muted here stay
        if data.get("mute_codes") and \
                data["mute_codes"] != now.get("mute_codes"):
            good, bad = mutemod.parse_codes(
                data["mute_codes"], str((getattr(
                    self.env, "fault_codes", None) or {}).get("pattern")
                    or ""))
            if bad:
                data["mute_codes"] = ", ".join(good) if good \
                    else now.get("mute_codes", "")
                data["_codes_gone"] = bad
        # Another printer model's backup: its UI link is that
        # printer's address; the one here stays (same model: restored).
        # While this one is off its model isn't known: by its name
        if other and not self.env.known:
            other = str(data.get("name")).casefold() != str(
                now.get("name")).casefold()
        if other:
            data["printer_url"] = now.get("printer_url", "")
            data.pop(cfgmod.UI_DEFAULT, None)
            data["remote_host"] = now.get("remote_host", "")
            self._maint_afresh(data)
        return data

    async def _apply_backup(self, printer: Any, parts: Any, dests: Any,
                            ids: Any = None, known: Any = None,
                            mapped: Optional[Dict[str, str]] = None,
                            both: bool = False) -> List[str]:
        """Restore now (no Save & Apply): the chosen parts of one printer
        from a backup file onto this one, and/or the destinations. Tokens
        and passwords stay the ones here; a restored destination with
        none here is switched off, and the notes say so.
        A backup's destinations are matched to the ones here by kind and
        name (their ids differ between installs), and the printer's
        notifications and channels follow: by `ids` ({the backup's id:
        the id here}, from restoring the destinations just before), or
        worked out from `known`, the backup's destinations. mapped: told
        the ids, for the page to pass on. both: the destinations and, in a
        call after that, a printer's settings with its topics and
        recipients: a destination that only lacks one is said by the
        second, if it still does."""
        assert self.store is not None
        off: Dict[str, str] = {}    # destinations switched off (_restored)
        all_off = False
        new_hooks: List[str] = []
        said: List[str] = []
        restored: Set[str] = set()

        def data(now: Dict[str, Any]) -> Dict[str, Any]:
            # (from the settings as they are when it is saved)
            said.clear()
            made = self._restored(now, printer, parts, dests, ids, known,
                                  mapped, said, new_hooks)
            gone = made.pop("_cameras_gone", None)
            if gone:
                said.append(i18n.t("srv.cmp.restore.cameras",
                                   names=", ".join(gone)))
            gone = made.pop("_codes_gone", None)
            if gone:
                said.append(i18n.t("srv.cmp.restore.codes",
                                   codes=", ".join(gone)))
            restored.clear()
            if dests is not None:
                restored.update(str(x.get("id")) for x in
                                made.get("destinations") or []
                                if isinstance(x, dict))
            elif both and isinstance(ids, dict):
                restored.update(str(x) for x in ids.values())
            if dests is not None:
                made["destinations"] = [
                    dict(x, enabled=False) if isinstance(x, dict)
                    and str(x.get("name") or x.get("id")).lower() in off
                    else x for x in made.get("destinations") or []]
            if all_off:
                made["enabled"] = False
            # (whole where the file's own Buttons/links are restored:
            # without them the buttons are this printer's, and follow a
            # remote access name the file brings)
            return cfgmod.whole_buttons(made) \
                if "buttons" in (parts or []) else made

        def hooks(new: Dict[str, Any]) -> None:
            if new_hooks:
                new["hooks"] = list(new.get("hooks") or []) + [
                    {"name": x, "key": secrets.token_urlsafe(30)}
                    for x in new_hooks]
        # A destination that can't be used as restored (its token,
        # password or webhook URL isn't here: a backup never holds one) is
        # switched off, and only that one; the rest stay as they were
        while True:
            try:
                saved = await self._save(data, then=hooks)
                break
            except cfgmod.ConfigError as e:
                did = str(getattr(e, "dest", "") or "")
                made = data(self.settings) if did and dests is not None \
                    else {}
                bad = next((x for x in made.get("destinations") or []
                            if isinstance(x, dict) and x.get("id") == did
                            and x.get("enabled", True)), None)
                if bad is not None:
                    name = str(bad.get("name") or did)
                    off[name.lower()] = name
                elif not all_off and data(self.settings).get("enabled"):
                    # Something else can't be used: restored with the
                    # notifications off, for the page to say what
                    all_off = True
                else:
                    raise
        notes = said + saved
        if new_hooks:
            notes.append(i18n.t("srv.cmp.restore.hooks",
                                names=", ".join(new_hooks)))
        # (one restored without what it needs is saved with its problem:
        # not sent to until that's entered)
        if off:
            notes.append(i18n.t("srv.cmp.restore.dest_off",
                                names=", ".join(off.values())))
        # Kept with a problem (not sent to until it's fixed): any problem
        # but a secret to enter, named as it is
        probs = [x for x in (self.settings or {}).get("destinations") or []
                 if x.get("problem") and str(x.get("id")) in restored
                 and str(x.get("name") or x.get("id")).lower() not in off
                 and (bool(x.get("problem_missing")) if dests is None
                      else not (both and x.get("problem_missing")))]
        # (a token, password or webhook URL to enter: the window said a
        # backup never holds one, and each is marked on the page; no line)
        wrong = [f"{x.get('name') or x.get('id')} ({x['problem']})"
                 for x in probs
                 if x.get("problem_field") not in cfgmod.SECRET_FIELDS]
        if wrong:
            notes.append(i18n.t("srv.cmp.restore.dest_bad",
                                names="; ".join(wrong)))
        if all_off:
            notes.append(i18n.t("srv.cmp.restore.off"))
        return notes

    def _restored(self, now: Dict[str, Any], printer: Any, parts: Any,
                  dests: Any, ids: Any, known: Any,
                  mapped: Optional[Dict[str, str]], notes: List[str],
                  new_hooks: List[str]) -> Dict[str, Any]:
        """The settings `now` with what _apply_backup restores in them.
        mapped, notes and new_hooks (names) are filled in."""
        data = json.loads(json.dumps(now))
        here_dests = list(now.get("destinations") or [])
        if not isinstance(ids, dict) or not all(
                isinstance(k, str) and isinstance(v, str)
                for k, v in ids.items()):
            ids = None
        if dests is not None:
            dests, ids = cfgmod.restore_destinations(dests, here_dests)
            if mapped is not None:
                mapped.clear()
                mapped.update(ids)
        elif ids is None and isinstance(known, list):
            ids = cfgmod.dest_map(known, here_dests, by_id=False)
        if printer is not None:
            if not isinstance(printer, dict) or not isinstance(
                    printer.get("settings"), dict) or not isinstance(
                    parts, list) or not parts or any(
                    x not in cfgmod.BACKUP_PARTS for x in parts):
                raise cfgmod.ConfigError(i18n.t("srv.cmp.restore.none"))
            src = {k: v for k, v in printer["settings"].items()
                   if k not in cfgmod.SECRET_FIELDS + (
                       "secret_for", "email_password_for", "meta",
                       "destinations", "hooks")
                   and not k.startswith("has_")}
            src = json.loads(json.dumps(src))
            if printer.get("assignments") is False:
                # Nothing about destinations in the file: as here
                cfgmod.keep_assignments(src, now)
                notes.append(i18n.t("srv.cmp.restore.no_dests"))
            elif ids is not None:
                # A destination of the backup's with no match here: said
                # (its notifications would go nowhere, silently)
                used = {x for r in list((src.get("rows") or {}).values())
                        + list(src.get("custom") or [])
                        if isinstance(r, dict)
                        and isinstance(r.get("to"), list)
                        for x in r["to"] if isinstance(x, str)}
                # (one with no list of its own goes by push and email being
                # on: lost where nothing of that kind is here)
                there = [d for d in known if isinstance(d, dict)
                         and isinstance(d.get("id"), str)
                         and isinstance(d.get("type"), str)
                         and not any(cfgmod.dest_kind(d["type"])
                                     == cfgmod.dest_kind(h["type"])
                                     for h in here_dests)] \
                    if isinstance(known, list) else []
                used |= {x for rid, r in list((
                    src.get("rows") or {}).items()) + [
                        ("", c) for c in src.get("custom") or []]
                    if isinstance(r, dict) and r.get("to") is None
                    for x in cfgmod.row_to({"destinations": there}, r, rid)}
                lost = sorted(used - set(ids))
                if lost and {"stock", "custom"} & set(parts):
                    names = {str(d.get("id")): str(d.get("name") or "")
                             for d in (known if isinstance(known, list)
                                       else []) if isinstance(d, dict)}
                    notes.append(i18n.t(
                        "srv.cmp.restore.no_match",
                        names=", ".join(names.get(x) or x for x in lost)))
                cfgmod.remap_destinations(src, ids)
                # A destination here that the backup doesn't know (added
                # since): its topic or recipient here stays
                for key in cfgmod.ASSIGNMENT_KEYS:
                    if isinstance(src.get(key), dict):
                        src[key] = dict({
                            k: v for k, v in
                            (now.get(key) or {}).items()
                            if k not in set(ids.values())}, **src[key])
            knows = cfgmod.backup_knows(printer)
            cfgmod.whole_notes(src, now, knows,
                               printer.get("assignments") is not False)
            here = self.printer.model(self._hostname)
            theirs = str(printer.get("model") or "")
            other = bool(theirs and here and theirs.lower() != here.lower())
            if not other:
                cfgmod.old_links(src, now)
            keys = {k for x in parts for k in cfgmod.part_keys(src, x)}
            if "general" in parts and "buttons" not in (
                    printer.get("parts") or []):
                # (a file from when an MMU's typed address was General's)
                keys.add("plugin_links")
            for k in keys:
                if k in src:
                    data[k] = src[k]
                if k == "camera" and k in src:
                    # (left out of a backup when it isn't "none")
                    data["camera_none"] = bool(src.get("camera_none"))
            if "general" not in parts and ids is not None \
                    and printer.get("assignments") is not False:
                # The notifications without General: a destination they
                # now go to that has no topic or recipients here takes
                # the backup's (it couldn't be saved without one)
                for key in cfgmod.ASSIGNMENT_KEYS:
                    for k, v in (src.get(key) or {}).items() \
                            if isinstance(src.get(key), dict) else []:
                        if v and not (data.get(key) or {}).get(k):
                            data[key] = dict(data.get(key) or {}, **{k: v})
            # A notification's custom buttons: the ones of that name here
            named = printer.get("button_names")
            had = cfgmod.button_names(now.get("buttons"))
            gone = cfgmod.restore_note_buttons(
                # (a file from before them: they are the ones here)
                data, parts, had if "buttons" not in knows
                else named if isinstance(named, dict)
                else cfgmod.button_names(src.get("buttons")), had)
            if gone:
                notes.append(i18n.t(cfgmod.IMPORT_NOTES["buttons"],
                                    names=", ".join(gone)))
            data = self._restore_clean(data, other, now)
            if "general" in parts:
                # (a printer that is off: its model isn't known)
                self._maint_restored(
                    data, printer["settings"], other and self.env.known,
                    str(printer.get("name") or "").lower()
                    != str(now.get("name") or "").lower(), notes)
        if dests is not None:
            data["destinations"] = dests
        # The backup's incoming webhooks that aren't here: made again, by
        # name, each with a new key (so a new URL): keys aren't backed up
        new_hooks.clear()
        if printer is not None and "general" in parts and isinstance(
                printer.get("hooks"), list):
            have = {h["name"].lower() for h in
                    now.get("hooks") or []}
            for name in printer["hooks"]:
                if isinstance(name, str) and name.lower() not in have \
                        and name.lower() != cfgmod.GCODE_SOURCE \
                        and cfgmod.RX_HOOK_NAME.fullmatch(name):
                    have.add(name.lower())
                    new_hooks.append(name)
        return data

    def _printer_chosen(self) -> bool:
        """Its printer chosen: standalone (added by the user), a harness
        set in moonraker.conf, firmware that brings pushraker, settings
        from before (an upgrade), or saved on Pushraker › Printer."""
        return (not self._on_printer or bool(self._config_harness)
                or selfupdate.method() == "firmware"
                or getattr(self, "_prior_settings", False)
                or os.path.exists(self._printer_set_path))

    def _printer_view(self) -> Dict[str, Any]:
        """What the Printer screen shows: the printer as detected, the
        harness chosen, and every harness one can choose instead."""
        chosen = self._printer_chosen()
        key = str(getattr(self.printer, "key", "") or "") if chosen \
            else self._detected
        reg = extensions.REGISTRY
        man = (reg.manifest(key) or reg.catalog.get(key) or {}) \
            if key and key not in printers.NO_HARNESS else {}
        # The harnesses for this printer's connector (Klipper's, for now),
        # official and third-party (added from Plugins), by name
        conn = CONNECTOR
        third = reg.third_party()
        choices = sorted((
            {"id": i, "name": m.get("name") or i,
             "experimental": bool(m.get("experimental"))
             and not m.get("models"),
             "third_party": i in third}
            for i, m in list(reg.catalog.items()) + list(third.items())
            if m.get("kind") == "harness"
            and (m.get("connector") or "moonraker") == conn
            and m.get("connector") != i), key=lambda h: h["name"].lower())
        return {
            # Shown once, on a printer install's first launch; not with
            # firmware that brings pushraker (paxx's: always that printer)
            "needed": not chosen,
            "detected": {"id": key, "name": man.get("name") or "",
                         "model": self.printer.model(self._hostname),
                         "generic": not man or man.get("connector") == key},
            "harness": self._harness, "harnesses": choices,
            "connector": conn}

    async def _ep_printer(self, web_request: Any) -> Dict[str, Any]:
        """On the printer, Pushraker › Printer: the printer as detected and
        the harnesses (GET); the harness chosen ("" to detect it,
        "moonraker" for none), kept here and used at once (POST, on Save &
        Apply)."""
        if not self._on_printer:
            raise self.server.error(i18n.t("srv.cmp.printer.standalone"), 400)
        args = web_request.get_args()
        if web_request.get_action() != "POST" and args.get("job"):
            # The Save & Apply job's progress: its lines so far, live
            return dict(self._pf_job or {"done": True, "lines": []})
        if web_request.get_action() == "POST":
            if self._busy():
                raise self.server.error(i18n.t("srv.cmp.printer.printing"), 409)
            harness = str(args.get("harness") or "").strip()
            known = {h["id"] for h in self._printer_view()["harnesses"]}
            if harness and harness not in known | set(printers.NO_HARNESS):
                raise self.server.error(i18n.t("srv.cmp.printer.no_harness",
                                               harness=harness), 400)
            os.makedirs(os.path.dirname(self._harness_path), exist_ok=True)
            with open(self._harness_path, "w", encoding="utf-8") as f:
                f.write(harness + "\n")
            with open(self._printer_set_path, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
            # Chosen with Save & Apply: the harness downloaded now (the
            # user's consent) if needed, and the printer picked again; the
            # console's lines as standalone's Add a printer says them, live
            # with job=1 (the page reads them as they come)
            self._harness = harness
            job: Dict[str, Any] = {"done": False, "lines": [], "error": ""}
            self._pf_job = job
            task = self._pf_apply(harness, job)
            if args.get("job"):
                self._spawn(task)
                return {"started": True}
            await task
            if job["error"]:
                raise self.server.error(job["error"], 500)
            view = self._printer_view()
            view["lines"] = job["lines"]
            return view
        return self._printer_view()

    async def _pf_apply(self, harness: str, job: Dict[str, Any]) -> None:
        """Pushraker › Printer's Save & Apply: the harness downloaded (its
        lines into job as they come), and the printer picked again."""
        reg = extensions.REGISTRY
        key = harness or self._detected
        lines: List[str] = job["lines"]
        try:
            if key and key not in printers.NO_HARNESS \
                    and key in reg.catalog and not reg.installed(key):
                lines.append(i18n.t("srv.cmp.printer.download", harness=key,
                                    size=extensions.download_size(key)))
                await asyncio.get_event_loop().run_in_executor(
                    lowprio.POOL, reg.install, key, lines)
            if self._busy():        # (a print started meanwhile)
                self._repick_later()
                lines.append(i18n.t("srv.cmp.printer.later"))
                return
            # (quietly, as _repick: Klipper didn't restart, so no
            # "firmware restarted")
            self._quiet_ready = True
            try:
                await self._on_klippy_ready()
            finally:
                self._quiet_ready = False
            lines.append(extensions.harness_line(
                str(getattr(self.printer, "key", "") or ""), CONNECTOR))
        except Exception as e:
            job["error"] = str(e)
        finally:
            job["view"] = self._printer_view()
            job["done"] = True

    async def _ep_agree(self, web_request: Any) -> Dict[str, Any]:
        """The no-warranty notice shown on first launch: whether it was
        agreed to (GET), and agreeing to it (POST), kept on this machine."""
        if web_request.get_action() == "POST" and \
                web_request.get_args().get("reset"):
            # Reset: asked again, as on a new install
            try:
                os.remove(self._agree_path)
            except OSError:
                pass
        elif web_request.get_action() == "POST" and \
                not os.path.exists(self._agree_path):
            os.makedirs(os.path.dirname(self._agree_path), exist_ok=True)
            with open(self._agree_path, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
        return {"agreed": os.path.exists(self._agree_path)}

    async def _ep_history(self, web_request: Any) -> Dict[str, Any]:
        """Notification history (pushraker.history): GET this printer's
        notifications, newest first, the space they take, how many are
        kept and every printer's together (totals); POST action=picture
        (id, name): one of a notification's pictures, as a data URL;
        action=clear: this printer's deleted (all: every printer's), at
        once; action=keep (keep, mb; default: this install's defaults;
        clamp: the nearest allowed): how many every printer keeps
        (Pushraker › General's Save & Apply). GET (and every answer):
        one page, ?page (from 0), per (how many to a page), filter ('',
        'sys' or 'own'): only that page's entries are read."""
        h = self.history
        if web_request.get_action() == "POST":
            args = web_request.get_args()
            action = str(args.get("action") or "")
            if action == "picture":
                path = h.picture_path(str(args.get("id") or ""),
                                      str(args.get("name") or ""))
                if path is None:
                    raise self.server.error(i18n.t("srv.cmp.no_picture"), 404)

                def read() -> str:
                    with open(path, "rb") as f:
                        return base64.b64encode(f.read()).decode()
                ext = os.path.splitext(path)[1].lower().lstrip(".")
                mime = {"jpg": "jpeg"}.get(ext, ext)
                return {"image": f"data:image/{mime};base64,"
                        + await self.eventloop.run_in_thread(read)}
            if action == "preview":
                # A smaller Keep: how many it would delete (said in red
                # under the setting, before Save & Apply)
                try:
                    n = await self.eventloop.run_in_thread(
                        histmod.would_delete,
                        histmod.check_keep(args.get("keep")),
                        histmod.check_mb(args.get("mb") or histmod.MB))
                except ValueError as e:
                    raise self.server.error(str(e), 400)
                return {"delete": n}
            if action == "clear":
                what = str(args.get("what") or "all")
                if cfgmod.truthy(args.get("all")):
                    await self.eventloop.run_in_thread(histmod.clear_all)
                elif what in ("system", "own"):
                    await self.eventloop.run_in_thread(h.clear, what)
                else:
                    await self.eventloop.run_in_thread(h.clear)
            elif action == "keep":
                # (a restore: the nearest allowed, never refused)
                # (Reset: this install's defaults)
                dflt = cfgmod.truthy(args.get("default"))
                try:
                    await self.eventloop.run_in_thread(
                        histmod.set_keep_all,
                        histmod.KEEP_DEFAULT if dflt else args.get("keep"),
                        histmod.MB_DEFAULT if dflt else args.get("mb"),
                        cfgmod.truthy(args.get("clamp")))
                except ValueError as e:
                    raise self.server.error(str(e), 400)
                except OSError as e:
                    raise self.server.error(
                        i18n.t("srv.hist.keep_unsaved", why=e), 500)
            else:
                raise self.server.error(i18n.t("srv.cmp.invalid_request"), 400)
        args = web_request.get_args()
        whose = str(args.get("filter") or "")

        def one_page() -> Dict[str, Any]:
            # Only the page shown is read (filter: '' all, 'sys' the
            # system notifications, 'own' this printer's)
            idx = h.index()
            sys_n = sum(1 for _i, rid in idx if rid in histmod.SYSTEM_ROWS)
            listed = [(i, rid, None) for i, rid in idx
                      if not whose or (rid in histmod.SYSTEM_ROWS)
                      == (whose == "sys")]
            out = histmod.page(listed, lambda _w, i: h.read(i),
                               args.get("page"), args.get("per") or 9)
            out["counts"] = {"sys": sys_n, "own": len(idx) - sys_n}
            out["size"] = h.size()
            out["totals"] = histmod.totals()
            return out
        out = await self.eventloop.run_in_thread(one_page)
        out.update({"keep": h.keep, "mb": histmod.MB, "cap": histmod.cap()})
        return out

    async def _ep_logging(self, web_request: Any) -> Dict[str, Any]:
        """Pushraker › About › Debug logging: GET the state; POST
        {debug: true/false} turns it on or off at once (standalone: for
        every printer), {mb} sets its log's maximum size."""
        if web_request.get_action() == "POST":
            args = web_request.get_args()
            if args.get("action") == "clear":
                # Reset › Log files: Pushraker's log files emptied
                await self.eventloop.run_in_thread(debuglog.clear)
                return {"debug": debuglog.debug, "mb": debuglog.debug_mb,
                        "free_mb": debuglog.free_mb()}
            if args.get("mb") == "default":
                args = dict(args, mb=debuglog.DEBUG_MB)
            if args.get("mb") is not None:
                # The log's maximum size with debug logging on
                try:
                    debuglog.set_mb(args.get("mb"))
                except ValueError as e:
                    raise self.server.error(str(e), 400)
            if "debug" in args:
                debuglog.set_debug(cfgmod.truthy(args.get("debug")))
        return {"debug": debuglog.debug, "mb": debuglog.debug_mb,
                "free_mb": debuglog.free_mb()}

    async def _ep_test(self, web_request: Any) -> Dict[str, Any]:
        """Send a test notification with the settings the page holds (not
        necessarily saved) to every destination they set up. A failure is
        shown to the user here, not sent as a pushraker error."""
        assert self.store is not None
        data = dict(web_request.get_args())
        # (the page sends the settings it holds; others only ask)
        page = "destinations" in data
        data["enabled"] = True
        # The time-left method doesn't matter to a test, and one page's
        # (another printer's) may not be this printer's
        data.pop("time_left", None)
        # One destination (its tab's Send Test), on or off; else every one
        # that's on
        only = str(data.pop("dest", "") or "")
        if only and isinstance(data.get("destinations"), list):
            data["destinations"] = [
                dict(d, enabled=True) for d in data["destinations"]
                if isinstance(d, dict) and d.get("id") == only]
        await self._refresh()
        try:
            s = cfgmod.validate(data, self.settings, self.env)
            await self.eventloop.run_in_thread(cfgmod.dest_lookups, s)
            # Its tab's Send Test, on one not set up: what's wrong with it
            # (it isn't sent to until that's fixed)
            for d in s.get("destinations") or []:
                # (what is wrong with only the System notifications' topic
                # doesn't stop it)
                if only and d.get("id") == only and d.get("problem") \
                        and not cfgmod.configured(s):
                    raise cfgmod.ConfigError(
                        str(d["problem"]), str(d.get("problem_field") or ""))

            async def quiet() -> Dict[str, Any]:
                # (its own task: the flag goes no further than the test)
                _NO_ERROR_REPORT.set(True)
                return await self._run_test(s)
            res = await asyncio.ensure_future(quiet())
            if not page and res.get("lines"):
                # The marks at a line's start are the settings page's (it
                # colours by them): anyone else shows a line as it is
                # (HelixScreen's plugin, on printers already)
                res["lines"] = [re.sub(r"^(\+\+|!!) ", "", ln)
                                for ln in res["lines"]]
            return res
        except cfgmod.ConfigError as e:
            raise self.server.error(str(e), 400)

    async def _run_test(self, s: Dict[str, Any]) -> Dict[str, Any]:
        env = self.env
        lines: List[str] = []
        title = i18n.t("srv.cmp.test.title", printer=s['name'])
        body = i18n.t("srv.cmp.test.body")
        dests: List[Tuple[str, str, Optional[str]]] = []
        who: List[Tuple[str, str]] = []     # each one's name and type
        btns = cfgmod.links(s, "test", env)
        for v in cfgmod.push_views(s):
            target = {"ntfy": f"{v['server']}/{v['topic']}",
                      "gotify": v["gotify_server"],
                      "pushover": "Pushover",
                      "telegram": i18n.t("srv.cmp.test.telegram",
                                         id=v['telegram_chat']),
                      "discord": i18n.t("srv.cmp.test.discord"),
                      "discord_dm": i18n.t("srv.cmp.test.discord_user",
                                           id=v['discord_user']),
                      **{t: v["dest_name"] for t in
                         cfgmod.LABELLED_SERVICES}}[v["provider"]]
            if target != v["dest_name"]:
                target = f"{v['dest_name']} ({target})"
            text = body
            if v["provider"] == "telegram":
                text = body + "\n \n" + " · ".join(
                    f'<a href="{html.escape(u)}">{html.escape(t)}</a>'
                    for t, u in btns)
            elif v["provider"] in ("discord", "discord_dm") and discord:
                text = body + "\n\n" + " · ".join(
                    discord.link(t, u) for t, u in btns)
            elif v["provider"] in cfgmod.LABELLED_SERVICES:
                text = services.with_links(v["provider"], body, btns)
            elif v["provider"] == "gotify":
                text = body + "\n\n" + " · ".join(
                    f"[{t}]({u})" for t, u in btns)
                lines.append(i18n.t("srv.cmp.test.gotify",
                                    destination=v['dest_name']))
            # Max priority: the test must come through however the phone's
            # notification settings treat lower priorities
            dests.append((target, cfgmod.row_url(v, "test", "max", env),
                          text.strip()))
            who.append((v["dest_name"], v["provider"]))
        for v in cfgmod.email_views(s):
            dests.append((i18n.t("srv.cmp.test.email",
                                 destination=v['dest_name'],
                                 address=v['email_to'],
                                 server=v['email_host']), cfgmod.email_url(v), None))
            who.append((v["dest_name"], "email"))
        for v in cfgmod.webhook_views(s):
            dests.append((v["dest_name"], cfgmod.webhook_url(v, "test", env),
                          body))
            who.append((v["dest_name"], "webhook"))
        if not dests:
            raise cfgmod.ConfigError(i18n.t("srv.cmp.test.no_dest"))
        # A test always goes through: where Do not disturb would hold a
        # notification back or lower it at this moment, the window says so
        words = {"lower": i18n.t("srv.cmp.test.dnd.lower"),
                 "faults": i18n.t("srv.cmp.test.dnd.faults"),
                 "off": i18n.t("srv.cmp.test.dnd.off")}
        for d in s.get("destinations") or []:
            now = cfgmod.dnd_now(d.get(cfgmod.DND_KEY), self._local_now()) \
                if any(d.get("name") == n for n, _ in who) else {}
            if now:
                lines.append(i18n.t(
                    "srv.cmp.test.dnd", destination=d["name"],
                    what=", ".join(words[w] for w in cfgmod.DND_WHAT
                                   if now.get(w))))
        cam = cfgmod.camera(s, env)
        path = None
        problem: Optional[str] = None     # the camera's line (error, age)
        if cam and cam.get("snapshot"):
            async with self._lit(cam["snapshot"], wanted=bool(
                    s.get("picture_light"))):
                path = await self.eventloop.run_in_thread(
                    self._fetch_snapshot_sync, True, cam["snapshot"])
            if getattr(path, "why", ""):
                lines.append(i18n.t(CAMERA_ERROR, why=path.why))
                body = with_camera_error(body, path)
                problem = path
                path = path or None
            else:
                lines.append(i18n.t("srv.cmp.test.picture") if path else
                             i18n.t("srv.cmp.test.no_picture"))
                if getattr(path, "note", ""):
                    # An old picture: how old, in the text and the console
                    lines.append(path.note)
                    body = with_camera_error(body, path)
                    problem = path
        elif s["camera"]:
            # Why there's no picture, in the console and the text: not
            # reaching the printer at all, or no camera of that name
            conn = getattr(getattr(self.server, "client", None),
                           "connected", None)
            why = i18n.t("srv.cmp.test.offline") if conn is not None and \
                not conn.is_set() else i18n.t("srv.cmp.test.no_camera",
                                              camera=s['camera'])
            problem = SnapshotProblem("", why)
            lines.append(i18n.t(CAMERA_ERROR, why=why))
            body = with_camera_error(body, problem)
        failed = 0
        t0 = time.monotonic()
        hist = self.history.start("test", "test", "Send Test", title, body,
                                  btns, test=True)
        plain = body
        try:
            for (target, url, text), (dname, dtype) in zip(dests, who):
                tlog: List[List[Any]] = []
                if text is not None:
                    # Push and webhook texts were made before the camera:
                    # its line goes at their end too (email is made below,
                    # from `body`, which has it)
                    text = with_camera_error(text, problem)
                if text is None and email_html is not None:
                    text = email_html.render(
                        title, body, btns, "info",
                        os.path.basename(path) if path else None,
                        datetime.datetime.now(self.tz), s["name"])
                ap = apprise.Apprise()
                if not ap.add(url):
                    lines.append("!! " + i18n.t(
                        "srv.cmp.test.address", destination=target))
                    failed += 1
                    continue
                answers.limit(ap)
                for srv in ap:
                    srv.socket_connect_timeout = max(
                        srv.socket_connect_timeout, SEND_CONNECT_TIMEOUT)
                    srv.socket_read_timeout = max(
                        srv.socket_read_timeout, SEND_READ_TIMEOUT)
                channel = services.kind_of(url) or (
                    "email" if url.startswith("mailto") else
                    "webhook" if url.startswith("json") else
                    {"pntfy": "ntfy", "ntfys": "ntfy"}.get(
                        url.split(":", 1)[0], url.split(":", 1)[0]))
                mine = AppriseLog.tag(ap)
                self.apprise_log.take(channel, mine)
                lines.append(i18n.t("srv.cmp.test.sending", destination=target))
                sends = path if self._takes_picture(channel, ap) else None
                pictured = bool(sends)
                fmt = {"body_format": "text"} \
                    if channel == services.OTHER else {}
                ok = await ap.async_notify(
                    title=title, body=text or body, attach=sends, **fmt)
                tries, why = 1, ""
                if not ok and sends:
                    why = short_cause(self.apprise_log.take(channel, mine))
                    tlog.append([time.time(), "Attempt 1: "
                                 + (why or "failed")])
                    lines.append(i18n.t("srv.cmp.test.retry"))
                    retry = (email_html.without_image(text)
                             if text and text.startswith("<!doctype html>")
                             and email_html else
                             (text or body) + "\n" + i18n.t(
                                 "srv.cmp.no_image"))
                    ok = await ap.async_notify(title=title, body=retry,
                                               **fmt)
                    tries, pictured = 2, False
                if ok:
                    if services.no_picture(mine):
                        pictured = False
                    lines.append("++ " + i18n.t(
                        "srv.cmp.test.sent", destination=target,
                        seconds=f"{time.monotonic() - t0:.0f}"))
                    tlog.append([time.time(), f"Attempt {tries}: sent"])
                else:
                    failed += 1
                    why = short_cause(
                        self.apprise_log.take(channel, mine)) or why
                    tlog.append([time.time(), f"Attempt {tries}: "
                                 + (why or "failed")])
                    lines.append("!! " + i18n.t(
                        "srv.cmp.test.undelivered", destination=target,
                        why=cause_text(why)))
                    if url.startswith("mailto"):
                        lines.extend(self._email_hint(why))
                if hist is not None:
                    pic = await self.eventloop.run_in_thread(
                        hist.picture, path) if path and pictured and ok \
                        else ""
                    hist.add({"dest": dname, "name": dname, "type": dtype,
                              "title": title, "body": plain, "picture": pic,
                              "card": None, "ok": bool(ok), "tries": tries,
                              "cause": "" if ok else why, "at": time.time(),
                              "log": tlog})
        finally:
            await self._hist_finish(hist)
            if path:
                shutil.rmtree(os.path.dirname(path), ignore_errors=True)
        if failed:
            lines.append("!! " + i18n.t(
                "srv.cmp.test.failed", failed=failed, count=len(dests)))
        else:
            lines.append("++ " + i18n.t(
                "srv.cmp.test.done"))
        return {"ok": failed == 0, "lines": lines}


    # ---- notification data (templating.py) ----------------------------------

    @staticmethod
    def _ext_index(obj: str) -> Optional[int]:
        """extruder -> 0, extruder3 -> 3; None for anything else."""
        m = RX_EXTRUDER.fullmatch(obj)
        return int(m.group(1) or 0) if m else None

    @staticmethod
    def _ext_name(ch: int) -> tp.ToolName:
        return tp.ToolName("extruder" if ch == 0 else f"extruder{ch}",
                           ch + 1)

    # ---- templates (Jinja) ----------------------------------------------

    async def _template_context(
            self, texts: Sequence[str], sample: bool = False,
            event: Optional[Dict[str, Any]] = None,
            wait: Optional[float] = None) -> Dict[str, Any]:
        """What a template reads: printer.* (one Moonraker query for the
        Klipper objects the templates name), job, extruders, event and
        machine. pushraker's values are looked up when read."""
        tokens: List[tp.Token] = []
        need: Dict[str, Any] = {}
        all_exts = False
        queue = False
        current: Optional[str] = None
        for text in texts:
            for obj, fields in jj.printer_needs(text).items():
                if obj == "*":
                    continue        # printer itself: what was asked for
                if fields is None or need.get(obj, []) is None:
                    need[obj] = None
                else:
                    cur = need.setdefault(obj, [])
                    cur.extend(f for f in fields if f not in cur)
            for root, path in jj.chains(text):
                queue = queue or root == "job" and path[:1] in ([], ["queue"])
                if root == "job" and path:
                    tokens.append(tp.Token("", tp.JOB, list(path), ""))
                elif root == "extruders":
                    path = list(path)
                    # extruders.current: the toolhead in use, as itself
                    if path and path[0] == "current":
                        if current is None:
                            current = await self._current_extruder()
                        path[0] = current
                    if not path:
                        all_exts = True
                    elif RX_EXTRUDER.fullmatch(path[0]):
                        if len(path) > 1:
                            tokens.append(tp.Token("", path[0], path[1:], ""))
                            # Klipper's own fields of it (temperature…)
                            if path[1] not in EXTRUDER_ADDED:
                                cur = need.setdefault(path[0], [])
                                if cur is not None and path[1] not in cur:
                                    cur.append(path[1])
                        else:
                            need[path[0]] = None
                            tokens.append(tp.Token("", path[0],
                                                   ["filament", "name"], ""))
                    else:
                        tokens.append(tp.Token("", tp.EXTRUDERS, path, ""))
        exts = list(self.printer.extruders)
        for t in tokens:
            f = EXTRUDERS_KLIPPER.get(t.path[0]) \
                if t.obj == tp.EXTRUDERS else None
            for ext in exts if f else ():
                cur = need.setdefault(ext, [])
                if cur is not None and f not in cur:
                    cur.append(f)
        if all_exts:
            for ext in exts:
                need[ext] = None
            tokens += [tp.Token("", ext, ["filament", "name"], "")
                       for ext in exts]
        state: Dict[str, Any] = {}
        if need:
            try:
                state = await asyncio.wait_for(self._query(need),
                                               DATA_QUERY_TIMEOUT)
            except Exception as e:
                logging.warning("[pushraker] template query: %s",
                                i18n.in_english(e))
            if not state:
                state = NoAnswer()
        if (queue or any(t.obj == tp.JOB for t in tokens)) and \
                self._job_on(sample):
            await self._read_files(queue)
            await self._job_file_need(self._file_needs(texts),
                                      JOB_FILE_WAIT if wait is None else wait)
        resolve = await self._resolver(tokens, state, sample)
        # event.time: when the notification was set off (_send marks it)
        ev = dict(event or {})
        at = ev.pop("_at", None) or time.time()
        ev.pop("_ids", None)            # (Maintenance due's own)
        ev.pop("_got", None)
        ev.pop("_held", None)
        ev = jj.prune(ev)
        ev["time"] = self._time_view(at)
        return {"printer": state,
                "job": self._job_view(resolve, sample),
                "extruders": self._extruders_view(resolve, state, sample,
                                                  current),
                "event": ev,
                "machine": self._machine(),
                "mmu": self._mmus(),
                "pushraker": self._pushraker_view()}

    # event.time: when the notification was set off, in its time zone;
    # {{ event.time }} is the clock time, its parts are fields
    TIME_FIELDS = ("hour", "minute", "date", "day", "month", "month_name",
                   "year", "weekday", "weekday_number", "timezone",
                   "timestamp")

    def _time_values(self, when: Optional[float] = None) -> Dict[str, Any]:
        tz = self._zone()
        when = time.time() if when is None else when
        at = datetime.datetime.fromtimestamp(when, tz) if tz else \
            datetime.datetime.fromtimestamp(when)
        return {"clock": tp.Clock(at, 0), "hour": at.hour,
                "minute": at.minute, "date": at.strftime("%Y-%m-%d"),
                "day": at.day, "month": at.month,
                "month_name": at.strftime("%B"), "year": at.year,
                "weekday": at.strftime("%A"),
                "weekday_number": at.isoweekday(),
                "timezone": str(tz) if tz else None,
                "timestamp": int(when)}

    def _time_view(self, when: float, name: str = "event.time") -> jj.View:
        """event.time (or another time) at `when`, read when the template
        reads it, so {% set timezone %} applies."""
        def look(path: List[str]) -> Any:
            if path == ["time"]:
                return self._time_values(when)["clock"]
            if len(path) == 2 and path[1] in self.TIME_FIELDS:
                return self._time_values(when)[path[1]]
            return None
        return jj.View(look, lambda p: p == ["time"], lambda p: None,
                       ["time"], name)

    def _job_view(self, resolve: Any, sample: bool) -> jj.View:
        def look(path: List[str]) -> Any:
            if not path:
                return None
            # job.state: Klipper's (printing, paused, complete...); job.pause:
            # the pause now, planned in the file or not
            if path == ["state"]:
                return "printing" if sample else \
                    self._ps_state() or None
            if path[0] == "pause" and len(path) == 2:
                p = SAMPLE_PAUSE if sample else self._pause_now
                return (p or {}).get(path[1])
            return resolve(tp.Token("", tp.JOB, self._job_path(path), ""))

        def branch(path: List[str]) -> bool:
            key = ".".join(path)
            return any(r.fullmatch(key) for r in JOB_BRANCHES)

        base = None

        def items(path: List[str]) -> Optional[list]:
            nonlocal base
            if path not in (["filaments"], ["queue"], ["extruders"],
                            ["pauses"]):
                return None
            if base is None:
                base = self._job_base(sample)
            if path == ["filaments"]:
                return [dict(f) for f in base.get("filaments") or []
                        if f.get("used", True)]
            if path == ["queue"]:
                return list(self._job_part(base, "queue").get("items") or [])
            if path == ["pauses"]:
                return list(self._job_part(base, "pauses").get("items") or [])
            return list(base.get("extruders") or [])
        return self._live_view(look, branch, items, "job")

    @staticmethod
    def _job_path(path: List[str]) -> List[str]:
        """Template names to the resolver's: job.queue.job2 -> queue.2."""
        if len(path) > 1 and path[0] == "queue":
            m = re.fullmatch(r"job(\d+)", path[1])
            if m:
                return ["queue", m.group(1)] + path[2:]
        return list(path)

    async def _current_extruder(self) -> str:
        """The toolhead in use (Klipper's toolhead.extruder)."""
        try:
            got = await asyncio.wait_for(
                self._query({"toolhead": ["extruder"]}), DATA_QUERY_TIMEOUT)
            name = (got.get("toolhead") or {}).get("extruder")
        except Exception:
            name = None
        return name if name and RX_EXTRUDER.fullmatch(str(name)) \
            else "extruder"

    def _extruders_view(self, resolve: Any, state: Dict[str, Any],
                        sample: bool, current: Optional[str] = None
                        ) -> jj.View:
        exts = list(self.printer.extruders)

        def here(path: List[str]) -> List[str]:
            """extruders.current.* as the toolhead it is."""
            if path and path[0] == "current":
                return [current or "extruder"] + list(path[1:])
            return path

        def look(path: List[str]) -> Any:
            path = here(path)
            if not path:
                return None
            if len(path) > 1 and RX_EXTRUDER.fullmatch(path[0]) and \
                    path[1] not in EXTRUDER_ADDED:
                return (state.get(path[0]) or {}).get(path[1]) \
                    if len(path) == 2 else None
            if RX_EXTRUDER.fullmatch(path[0]):
                return resolve(tp.Token("", path[0], path[1:], "")) \
                    if len(path) > 1 else self._ext_name(
                        self._ext_index(path[0]) or 0)
            return resolve(tp.Token("", tp.EXTRUDERS, path, ""))

        def branch(path: List[str]) -> bool:
            path = here(path)
            return bool(path) and RX_EXTRUDER.fullmatch(path[0]) is not None \
                and (len(path) == 1 or path[1:] == ["filament"])

        def items(path: List[str]) -> Optional[list]:
            if path:
                return None
            out = []
            for e in exts:
                ch = self._ext_index(e) or 0
                d = dict(state.get(e) or {})
                d.update(resolve(tp.Token("", e, ["filament"], "")) and
                         {"filament": resolve(tp.Token("", e, ["filament"], ""))}
                         or {})
                d["slot"] = resolve(tp.Token("", e, ["slot"], ""))
                d["label"] = self._toolhead(ch)
                d["name"] = self._ext_name(ch)
                out.append(d)
            return out
        return self._live_view(look, branch, items, "extruders")

    def _mmu_units(self) -> List[Dict[str, Any]]:
        return self.printer.mmu_units(self._status) \
            if self.printer is not None else []

    def _mmus(self) -> Dict[str, Any]:
        """mmu.*: every MMU by type and its own identifier (pushraker.mmu)."""
        return mmumod.values(self._mmu_units())

    def _mmu_event(self, type_: str, id_: Any, number: Any = None
                   ) -> Optional[Dict[str, Any]]:
        """event.mmu: the MMU an event is about, with that slot."""
        return mmumod.find(self._mmu_units(), type_, id_, number)

    def _machine(self) -> Dict[str, Any]:
        import socket
        from urllib.parse import urlparse
        host = ""
        try:
            host = urlparse(self.web_ui_url).hostname or ""
        except Exception:
            pass
        # The printer's own name on the network (Klipper's): standalone,
        # this computer's is the Docker host's, not the printer's
        hostname = str(getattr(self, "_hostname", "") or "")
        try:
            hostname = hostname or (socket.gethostname()
                                    if self._on_printer else "")
        except Exception:
            hostname = ""
        try:
            moonraker = self.server.get_app_args().get("software_version")
        except Exception:
            moonraker = None
        # Pushraker can reach the printer now (standalone: its connection;
        # on the printer itself, always): a webhook's notification can say
        # it's off
        client = getattr(self.server, "client", None)
        conn = getattr(client, "connected", None)
        connected = True if self._on_printer or conn is None \
            else bool(conn.is_set())
        out = {"name": self.name,
               "connected": connected,
               # The printer's model as backups record it ("Creality Hi")
               "model": self.printer.model(self._hostname),
               "hostname": hostname or None, "ip": host or None,
               "pushraker_version": __version__,
               "moonraker_version": moonraker,
               "klipper_version": self._klipper_version,
               # The cameras by name ({% set camera = "..." %} picks one),
               # and the default one
               "cameras": list((self.env.cameras if self.env else {})
                               or {}) or None,
               "camera": (self.settings or {}).get("camera") or None,
               "links": {"web_ui": self.web_ui_url or None,
                         "camera": self.camera_url or None,
                         "errors": self.error_index_url or None}}
        return out

    async def _render_template(self, text: str, sample: bool = False,
                               event: Optional[Dict[str, Any]] = None
                               ) -> str:
        """A template's text. Raises jj.TemplateError on a mistake."""
        ctx = await self._template_context([text], sample, event)
        return await self._render(text, ctx)

    async def _render(self, text: str, ctx: Dict[str, Any]) -> str:
        return (await self._render_vars(text, ctx))[0]

    def _local_now(self) -> datetime.datetime:
        """Now, in the time zone the page and ETAs use (a printer's or a
        container's own clock is often UTC)."""
        return datetime.datetime.now(self.tz)

    def _zone(self) -> Optional[datetime.tzinfo]:
        """The time zone for ETAs: a template's own, or the setting."""
        return getattr(self._tz_here, "tz", None) or self.tz

    def _render_in_zone(self, text: str, ctx: Dict[str, Any],
                        tz: Optional[datetime.tzinfo],
                        loop: Optional[asyncio.AbstractEventLoop] = None,
                        loop_thread: Optional[int] = None
                        ) -> Tuple[str, Dict[str, Any]]:
        self._tz_here.tz = tz
        # Off the loop: live values are read on it (_live)
        self._tz_here.loop = loop if loop_thread is not None and \
            threading.get_ident() != loop_thread else None
        try:
            return jj.render_vars(text, ctx)
        finally:
            self._tz_here.tz = None
            self._tz_here.loop = None

    def _live(self, fn: Callable[..., Any], *args: Any) -> Any:
        """A live value (the print job's, the toolheads'), read on
        Moonraker's event loop while a template renders in a thread, so it
        never sees the printer's state half updated. In the template's
        time zone."""
        loop = getattr(self._tz_here, "loop", None)
        if loop is None:
            return fn(*args)
        tz = getattr(self._tz_here, "tz", None)
        fut: "concurrent.futures.Future[Any]" = concurrent.futures.Future()
        spent = [0.]

        def run() -> None:
            before = getattr(self._tz_here, "tz", None)
            self._tz_here.tz = tz
            began = jj._cpu_now()
            try:
                try:
                    got = fn(*args)
                finally:
                    spent[0] = jj._cpu_now() - began
                fut.set_result(got)
            except BaseException as e:
                fut.set_exception(e)
            finally:
                self._tz_here.tz = before
        loop.call_soon_threadsafe(run)
        out = fut.result(timeout=TEMPLATE_TIMEOUT)
        # The loop's work for this template is the template's: past its
        # time, it stops
        jj.charge(spent[0])
        return out

    def _live_view(self, look: Callable[..., Any], branch: Callable[..., Any],
                   items: Callable[..., Any], name: str) -> jj.View:
        return jj.View(lambda p: self._live(look, p),
                       lambda p: self._live(branch, p),
                       lambda p: self._live(items, p), [], name)

    async def _render_vars(self, text: str, ctx: Dict[str, Any],
                           tz: Optional[datetime.tzinfo] = None
                           ) -> Tuple[str, Dict[str, Any]]:
        """Rendered off Moonraker's event loop, with a time limit: a
        template that loops for long doesn't hold up the printer. Also
        what the template set ({% set priority = ... %})."""
        try:
            loop = asyncio.get_running_loop()
            args = (self._render_in_zone, text, ctx, tz, loop,
                    threading.get_ident())
            # (the tests' stand-in runs work in place, in a set order)
            work = loop.run_in_executor(RENDER_POOL, *args) \
                if lowprio.USE_POOL else self.eventloop.run_in_thread(*args)
            return await asyncio.wait_for(work, TEMPLATE_TIMEOUT)
        except asyncio.TimeoutError:
            raise jj.TemplateBusy(
                f"wasn't done in {TEMPLATE_TIMEOUT:.0f} seconds (this "
                "computer is very busy)") from None

    @staticmethod
    def _one_line(title: str) -> str:
        """A title is one line: a template's line breaks become spaces."""
        return " ".join(t.strip() for t in title.splitlines() if t.strip())

    @staticmethod
    def _set_zone(tv: Dict[str, Any], cv: Dict[str, Any]
                  ) -> Optional[datetime.tzinfo]:
        """{% set timezone = "Europe/Warsaw" %} in a title or contents
        (what each set): both are rendered again, with the times in that
        time zone. None: not set, or there is no such one."""
        zone = str(cv.get("timezone", tv.get("timezone", "")) or "").strip()
        if not zone:
            return None
        if cfgmod.RX_TIMEZONE.fullmatch(zone):
            try:
                from zoneinfo import ZoneInfo
                return ZoneInfo(zone)
            except Exception:
                pass
        logging.info("[pushraker] no such time zone: %r", zone)
        return None

    async def _render_pair(self, title: str, contents: str,
                           ctx: Dict[str, Any]
                           ) -> Tuple[str, str, Dict[str, str]]:
        """Title and contents, and what either set for this notification:
        {% set priority = "max" %}, {% set image = "render" %} (left out:
        the row's)."""
        t, tv = await self._render_vars(title, ctx)
        c, cv = await self._render_vars(contents, ctx)
        tz = self._set_zone(tv, cv)
        if tz is not None:
            t, tv = await self._render_vars(title, ctx, tz)
            c, cv = await self._render_vars(contents, ctx, tz)
        sets: Dict[str, str] = {}
        for name, allowed in (("priority", PRIORITY_NAMES),
                              ("image", tuple(IMAGE_SET))):
            v = str(cv.get(name, tv.get(name, "")) or "").strip().lower()
            if v in allowed:
                sets[name] = v
        topic = str(cv.get("topic", tv.get("topic", "")) or "").strip()
        if cfgmod.RX_TOPIC.fullmatch(topic):
            sets["topic"] = topic
        # {% set camera = "Nozzle" %}: the picture from this camera (by
        # name, as machine.cameras lists them); one the printer doesn't
        # have: the notification's own
        cam = str(cv.get("camera", tv.get("camera", "")) or "").strip()
        if cam and cam in ((self.env.cameras if self.env else {}) or {}):
            sets["camera"] = cam
        # {% set button3 = "mmu" %}: what a button opens, or one of the
        # user's own by its name; anything else: as without it
        for name in SET_BUTTONS:
            if name in cv or name in tv:
                token = cfgmod.note_button_named(
                    self.settings or {}, cv.get(name, tv.get(name)))
                if token:
                    sets[name] = token
        # {% set destinations = ["ntfy", "Email"] %}: only these;
        # {% set skip = ["ntfy 2"] %}: not these (by name)
        for name in ("destinations", "skip"):
            v = cv.get(name, tv.get(name))
            if v is None:
                continue
            items = v.split(",") if isinstance(v, str) else (
                list(v) if isinstance(v, (list, tuple, set)) else [v])
            sets[name] = "\n".join(str(x).strip() for x in items
                                   if str(x).strip())
        # {% set send = false %}: not sent at all (logic too long for
        # "when", or a stock notification only sometimes)
        send = cv.get("send", tv.get("send"))
        if send is not None and str(send).strip().lower() in (
                "false", "no", "off", "0", "none", ""):
            sets["send"] = "false"
        # {% set card = false %}: no status card on this one
        card = cv.get("card", tv.get("card"))
        if card is not None:
            on = str(card).strip().lower()
            if on in ("true", "yes", "on", "1"):
                sets["card"] = "true"
            elif on in ("false", "no", "off", "0", "none", ""):
                sets["card"] = "false"
        return self._one_line(t), c, sets

    async def _resolver(self, tokens: Sequence[tp.Token],
                        state: Dict[str, Any], sample: bool) -> Any:
        """Klipper's values from `state`; job.* and the values pushraker
        adds to an extruder (filament, slot) computed here."""
        job = self._job_values(sample)
        spools: Dict[int, Optional[Dict[str, Any]]] = {}
        exts = list(self.printer.extruders)
        for t in tokens:
            if t.obj == tp.EXTRUDERS and t.path[0] in EXTRUDERS_ADDED:
                chans = range(len(exts))
            else:
                ch = self._ext_index(t.obj)
                chans = [ch] if ch is not None and \
                    t.path[0] in EXTRUDER_ADDED else []
            for ch in chans:
                if ch in spools:
                    continue
                sid = self._extruder_added(ch).get("spool_id")
                spools[ch] = await self._spool(int(sid)) \
                    if sid and self.spoolman_url else None

        def every(t: tp.Token) -> Any:
            """extruders.*: one value per toolhead, in toolhead order."""
            key = t.path[0]
            if key == "names":
                return [self._ext_name(ch) for ch in range(len(exts))] \
                    or None
            if key == "count":
                return len(exts)
            if key in EXTRUDERS_KLIPPER:
                return [(state.get(e) or {}).get(EXTRUDERS_KLIPPER[key])
                        for e in exts] or None
            if key in EXTRUDERS_ADDED:
                return [tp.dig(self._extruder_values(
                    ch, spools.get(ch), sample), EXTRUDERS_ADDED[key])
                    for ch in range(len(exts))] or None
            return None

        def resolve(t: tp.Token) -> Any:
            if t.obj == tp.JOB:
                return job(t.path)
            if t.obj == tp.EXTRUDERS:
                return every(t)
            ch = self._ext_index(t.obj)
            if ch is not None and t.path[0] in EXTRUDER_ADDED:
                return tp.dig(self._extruder_values(ch, spools.get(ch),
                                                    sample), t.path)
            return tp.dig(state.get(t.obj) or {}, t.path)
        return resolve

    def _extruder_added(self, ch: int) -> Dict[str, Any]:
        try:
            return self.printer.extruder_values(ch, self._printer_context())
        except Exception as e:
            logging.warning("[pushraker] extruder values: %s",
                            i18n.in_english(e))
            return {}

    def _extruder_values(self, ch: int, spool: Optional[Dict[str, Any]],
                         sample: bool) -> Dict[str, Any]:
        """What pushraker adds to extruder<ch>: the filament loaded in it
        (from the printer, Spoolman's spool name and weight left) and, with
        an MMU, the slot feeding it. The preview fills what the printer
        doesn't know with sample values."""
        vals = self._extruder_added(ch)
        fil = dict(vals.get("filament") or {})
        if spool:
            fil["name"] = self._spool_name(spool) or fil.get("name")
            fil["grams_left"] = self._remaining(spool)
            fil["grams_full"] = self._full_weight(spool)
            fil["percent_left"] = self._percent(fil["grams_left"],
                                                fil["grams_full"])
        out = {"filament": fil or None, "slot": vals.get("slot"),
               "label": self._toolhead(ch)}
        if sample and not fil:
            name, mat, vendor, colour, _, _ = \
                SAMPLE_FILAMENTS[ch % len(SAMPLE_FILAMENTS)]
            out["filament"] = {"name": name, "material": mat,
                               "vendor": vendor, "color": colour,
                               "grams_left": 640., "grams_full": 1000.,
                               "percent_left": 64.}
        if sample and out["slot"] is None and self._ace_on:
            out["slot"] = f"ACE 1 slot {ch + 1}"
        return out

    @staticmethod
    def _percent(left: Optional[float], full: Optional[float]
                 ) -> Optional[float]:
        """What's left of the spool, 0 to 100 (one decimal); None when its
        full weight isn't known."""
        if left is None or not full:
            return None
        return round(max(0., min(100., 100. * left / full)), 1)

    def _printer_context(self) -> Dict[str, Any]:
        """What the harness sees when it adds its values."""
        return {"status": self._status,
                "ptc": self._status.get("print_task_config") or {},
                "map": self._job_map, "ace": self._ace() if self._ace_on
                else {}}

    def _job_on(self, sample: bool) -> bool:
        """job.* has the live print job: running or paused, or ended in the
        last JOB_KEEP seconds. The preview shows the sample unless a print
        job is running."""
        return self._job_active or self._busy() or (
            not sample and bool(self._job_filename) and
            time.monotonic() - self._job_ended < JOB_KEEP)

    def _job_base(self, sample: bool) -> Dict[str, Any]:
        if self._job_on(sample):
            return self._job_live()
        return self._job_sample() if sample else {}

    @staticmethod
    def _job_part(base: Dict[str, Any], part: str) -> Dict[str, Any]:
        """job.queue or job.pauses, worked out the first time a template reads it: most
        never do, and a custom notification's When is looked at every few
        seconds."""
        q = base.get(part)
        if callable(q):
            q = base[part] = q()
        return q or {}

    def _job_values(self, sample: bool = False) -> Any:
        """A resolver for job.* paths: pushraker's values about the print
        job (not Klipper's). `sample`: the preview, with a sample Benchy
        when no print job is running."""
        active = self._job_on(sample)
        base = self._job_base(sample)

        def filament(n: int) -> Optional[Dict[str, Any]]:
            for f in base.get("filaments") or []:
                if f.get("index") == n - 1:
                    return f
            if sample and not active:
                return self._sample_filament(n)
            return None

        def value(path: Sequence[str]) -> Any:
            head, rest = path[0], list(path[1:])
            if head == "time" and rest == ["remaining"]:
                rest = ["remaining", "default"]
            if head == "filaments":
                fl = [f for f in base.get("filaments") or []
                      if f.get("used", True)]
                key = rest[0] if rest else "names"
                if key == "count":
                    return len(fl) if base else None
                if key == "total_grams":
                    g = [f["grams"] for f in fl if f.get("grams")]
                    return sum(g) if g else None
                field = {"names": "name", "materials": "material",
                         "colors": "color", "vendors": "vendor",
                         "grams": "grams"}.get(key)
                return [f.get(field) for f in fl] if field and fl else None
            if head == "queue":
                q = self._job_part(base, "queue")
                items = q.get("items") or []
                if not rest:
                    return q.get("remaining")
                key = rest[0]
                if key == "next" or key.isdigit():
                    n = 1 if key == "next" else int(key)
                    it = items[n - 1] if 0 < n <= len(items) else (
                        self._sample_queue_item(n) if sample and not active
                        and n > 0 else None)
                    if it is None:
                        return None
                    return tp.dig(it, rest[1:]) if rest[1:] else it["name"]
                return tp.dig(q, rest)
            if head == "extruders":
                names = base.get("extruders")
                if rest == ["count"]:
                    return len(names or []) if base else None
                return names if rest in ([], ["names"]) else None
            if head == "pauses":
                pz = self._job_part(base, "pauses")
                if not rest:
                    return pz.get("count")
                return tp.dig(pz, rest) if rest[0] != "items" else None
            m = re.fullmatch(r"pause(\d+)", head)
            if m:
                items = self._job_part(base, "pauses").get("items") or []
                n = int(m.group(1))
                # The sample job has any pause asked for, like its filaments
                it = items[n - 1] if 0 < n <= len(items) else (
                    self._sample_pauses(n)["items"][0]
                    if sample and not active and n > 0 else None)
                if it is None:
                    return None
                return tp.dig(it, rest) if rest else it.get("layer")
            m = re.fullmatch(r"filament(\d+)", head)
            if m:
                f = filament(int(m.group(1)))
                if f is None:
                    return None
                return tp.dig(f, rest) if rest else f.get("name")
            return tp.dig(base, [head] + rest)
        return value

    def _times(self, remaining: Dict[str, Optional[float]],
               default: Optional[float], elapsed: float,
               sample: bool = False, prep: float = 0.) -> Dict[str, Any]:
        rem = {m: self._dur(v) for m, v in remaining.items()}
        rem["default"] = self._dur(default)
        return {"remaining": rem,
                "elapsed": self._dur(elapsed) if elapsed else None,
                # Until printing begins, the ETA allows for the printer's
                # preparation (job.time.prep)
                "prep": self._dur(prep) if prep else None,
                # The same, only when every part of it is known: Print
                # started's "ETA to start of first layer"
                "first_layer": self._dur(prep)
                if prep and self._prep_known(sample) else None,
                "eta": self._eta(default + prep if default is not None
                                 else None, sample)}

    @property
    def error_index_url(self) -> str:
        """The printer maker's error-code index: the one the harness or
        pushraker.conf names, else the printer profile's own."""
        profile = getattr(self, "printer", None)
        if self._error_index_url:
            return self._error_index_url
        # A harness for several models whose pages differ: its
        # error_index(model), the model as pushraker shows it
        by_model = getattr(profile, "error_index", None)
        if callable(by_model):
            # (worked out once for a printer and its name: the model may
            # be read from a file)
            key = (id(profile), getattr(self, "_hostname", "") or "")
            if getattr(self, "_error_index_for", (None, ""))[0] != key:
                try:
                    url = str(by_model(profile.model(key[1])) or "")
                except Exception:
                    return ""       # (asked again the next time)
                self._error_index_for = (key, url)
            return self._error_index_for[1]
        return getattr(profile, "error_index_url", "")

    @error_index_url.setter
    def error_index_url(self, url: str) -> None:
        self._error_index_url = url

    @property
    def maintenance_url(self) -> str:
        """The maker's page about looking after this printer, from its
        harness ("": it names none)."""
        profile = getattr(self, "printer", None)
        by_model = getattr(profile, "maintenance_urls", None) or {}
        url = getattr(profile, "maintenance_url", "")
        if by_model:
            # (worked out once for a printer and its names: the model may
            # be read from a file)
            key = (id(profile), getattr(self, "_hostname", "") or "",
                   getattr(profile, "model_name", ""))
            if self._maint_model[0] != key:
                try:
                    self._maint_model = (key, str(profile.model(key[1])))
                except Exception:
                    return ""       # (asked again the next time)
            url = by_model.get(self._maint_model[1], url)
        url = str(url or "")
        return url if url.startswith("https://") else ""

    def _prep_allowance(self, sample: bool = False) -> float:
        """Seconds the printer's preparation is expected to take: the
        profile's prep_minutes (every print's, measured: as it is), plus
        each pre-print calibration chosen for this job that the profile
        times (prep_steps; a per-toolhead one once per toolhead it runs
        on) with 10% more, rounded to the minute. 0: not known."""
        base = float(self.printer.prep_minutes or 0)
        if not base:
            return 0.
        steps = getattr(self.printer, "prep_steps", None) or {}
        extra = sum(float(steps.get(f) or 0) for f, _ in
                    self._prep_chosen(sample))
        return math.floor(base + extra * 1.1 + .5) * 60.

    def _prep_chosen(self, sample: bool = False) -> List[Any]:
        """The job's chosen pre-print calibrations, (flag, toolhead)."""
        if sample:
            # The preview: every calibration the profile times, once
            steps = getattr(self.printer, "prep_steps", None) or {}
            return [(f, None) for f in steps]
        return list(getattr(self, "_pp_chosen", ()) or ())

    def _preprint_values(self, sample: bool = False) -> Any:
        """job.preprint: the calibrations chosen, each one the harness
        names by id with .enabled, .time (its estimate as counted for the
        ETA: 10% more, per toolhead) and .toolheads."""
        prof = self.printer
        cal = prof.preprint_calibrations or {}
        ids = getattr(prof, "preprint_ids", None) or {}
        steps = getattr(prof, "prep_steps", None) or {}
        tools = self._preprint_per_tool()
        if sample:
            # The preview: each one chosen, a per-toolhead one on two
            chosen = [(f, i) for f in cal for i in
                      ((2, 3) if f in tools else (None,))]
        else:
            chosen = list(getattr(self, "_pp_chosen", ()) or ())
        names = [cal[f] for f in cal if sample] if sample \
            else list(getattr(self, "_pp_names", []) or [])
        each: Dict[str, Any] = {}
        for flag, cid in ids.items():
            mine = [i for f, i in chosen if f == flag]
            on = bool(mine)
            per = [i for i in mine if i is not None]
            mins = steps.get(flag)
            each[cid] = {
                "enabled": on,
                "time": self._dur(float(mins) * 1.1 * 60.
                                  * max(1, len(per)))
                if on and mins else None,
                "toolheads": ", ".join(f"T{i}" for i in sorted(per))
                or None}
        return tp.Calibrations(names, each)

    def _preprint_per_tool(self) -> Set[str]:
        """The pre-print calibrations that run per toolhead (a toolhead
        in preprint_codes)."""
        return {f for f, i in (getattr(self.printer, "preprint_codes", None)
                               or {}).values() if i is not None}

    def _prep_known(self, sample: bool = False) -> bool:
        """Whether the whole preparation can be estimated: the profile's
        own time known, and every calibration chosen timed (one not
        timed: no estimate, job.time.first_layer empty)."""
        steps = getattr(self.printer, "prep_steps", None) or {}
        # (a printer that can't tell which calibrations a job chose: not
        # known in advance, the Creality Hi's start macro, the A1's)
        if not self.printer.preprint_calibrations:
            return False
        return bool(self.printer.prep_minutes) and all(
            steps.get(f) for f, _ in self._prep_chosen(sample))

    def _prep_left(self, printed: float) -> float:
        """Seconds of the printer's usual preparation still to come (the
        profile's prep_minutes): only before printing begins, less the
        time the print job has already been preparing."""
        allowance = self._prep_allowance()
        if not allowance or printed > 0. or not self._job_active:
            return 0.
        total = float(self._status["print_stats"].get("total_duration")
                      or 0.)
        return max(0., allowance - total)

    def _eta(self, left: Optional[float],
             sample: bool = False) -> Optional[tp.Clock]:
        # The printer's clock runs on UTC: an ETA needs the time zone
        # setting (the page fills it from the browser). The preview's
        # sample shows one anyway.
        tz = self._zone()
        if left is None or (tz is None and not sample):
            return None
        now = datetime.datetime.now(tz) if tz else \
            datetime.datetime.now()
        at = now + datetime.timedelta(seconds=max(0., left))
        return tp.Clock(at, (at.date() - now.date()).days)

    def _clock_at(self, at: Optional[Any],
                  sample: bool = False) -> Optional[tp.Clock]:
        """A moment as a clock time in the time zone: a timestamp, or a
        datetime (one without a zone is shown as written). The preview's
        sample shows one without the setting too."""
        if at is None:
            return None
        tz = self._zone()
        if isinstance(at, datetime.datetime) and at.tzinfo is None:
            today = (datetime.datetime.now(tz) if tz
                     else datetime.datetime.now()).date()
            return tp.Clock(at, (at.date() - today).days)
        if tz is None and not sample:
            return None     # the printer's clock is UTC: needs the setting
        moment = at.astimezone(tz) if isinstance(at, datetime.datetime) \
            else datetime.datetime.fromtimestamp(float(at), tz)
        now = datetime.datetime.now(tz) if tz else datetime.datetime.now()
        return tp.Clock(moment, (moment.date() - now.date()).days)

    def _started_at(self) -> Optional[float]:
        """When the print job was started: Moonraker's job history, else
        the print job's total time (pauses included) back from now."""
        try:
            hist = self.server.lookup_component("history", None)
            start = getattr(getattr(hist, "current_job", None),
                            "start_time", None)
            if start:
                return float(start)
        except Exception:
            pass
        total = self._status["print_stats"].get("total_duration")
        return time.time() - float(total) if total else None

    def _job_live(self) -> Dict[str, Any]:
        info = self._status["print_stats"].get("info") or {}
        pd = float(self._status["print_stats"].get("print_duration") or 0.)
        whole = self.printer.print_time_known(self._status)
        filename = self._job_filename
        fils = self._filaments()
        used = [f for f in fils if f.get("used")]
        return {
            "file": shown(filename), "progress": self._progress() * 100.,
            "layer": info.get("current_layer"),
            "layers": info.get("total_layer"),
            "plate": self._job_slicer.get("curr_bed_type") or None,
            # (worked out when it's asked for: _job_part)
            "queue": lambda: self._queue_values(
                filename, self._left_seconds(self._time_method())),
            "time": dict(self._times(
                {m: self._left_seconds(m) for m in self._time_methods()},
                self._left_seconds(self._time_method()), pd,
                prep=self._prep_left(pd)),
                **({} if whole else {"elapsed": None}),
                estimated=self._dur(self._estimated_time(filename) or None),
                started=self._clock_at(self._started_at()) if whole
                else None,
                sliced=self._clock_at(self._job_sliced)),
            "filaments": fils,
            # (as the queue)
            "pauses": lambda: self._pauses_values(
                self._job_pauses, self._next_pause(), self._pauses_left()),
            "objects": self._objects_values(),
            "preprint": self._preprint_values(),
            "extruders": sorted({f["extruder"] for f in used
                                 if f.get("extruder")},
                                key=lambda e: self._ext_index(e) or 0)
            or None,
        }

    def _objects_values(self) -> Dict[str, Any]:
        """The file's objects (exclude_object), as shown; the one printing
        now; whether the print job prints object by object."""
        objs = self._objects()
        cur = self._status["exclude_object"].get("current_object") or None
        gone = set(self._status["exclude_object"].get("excluded_objects")
                   or []) | getattr(self, "_excluded_seen", set())
        return {"count": len(objs) or None,
                # How many were excluded in this print job
                "excluded": len(gone) or None,
                "names": [self._object_info(o)["name"] for o in objs]
                or None,
                "current": self._object_info(cur)["name"] if cur else None,
                "by_object": bool(self._by_object)}

    def _pauses_values(self, pauses: List[Dict[str, Any]],
                       ahead: Optional[int] = None,
                       left: Callable[[int], Optional[float]] = lambda i: None,
                       sample: bool = False) -> Dict[str, Any]:
        """The file's pauses: count, layers (when every pause's layer is
        known) and each pause (layer, message, kind; for one still ahead,
        from index `ahead` on, how long until it and its clock time); next:
        the first of those."""
        items: List[Dict[str, Any]] = []
        for i, p in enumerate(pauses):
            secs = left(i) if ahead is not None and i >= ahead else None
            items.append({
                "number": p.get("number") or i + 1,
                "layer": p.get("layer") or None,
                "message": p.get("message") or None,
                "kind": p.get("kind") or "pause", "left": self._dur(secs),
                "eta": self._eta(secs, sample)})
        layers = [i["layer"] for i in items if i["layer"]]
        return {"count": len(items), "items": items,
                "next": items[ahead] if ahead is not None else None,
                "layers": layers if items and len(layers) == len(items)
                else None}

    def _sample_filament(self, n: int) -> Dict[str, Any]:
        """The sample job's filament n: four in use, any number on demand."""
        name, mat, vendor, colour, nozzle, bed = \
            SAMPLE_FILAMENTS[(n - 1) % len(SAMPLE_FILAMENTS)]
        ch = (n - 1) % max(1, len(self.printer.extruders))
        return {"index": n - 1, "used": n <= len(SAMPLE_FILAMENTS),
                "name": name, "material": mat, "vendor": vendor,
                "color": colour, "grams": round(38.5 - n * 6.3, 1)
                if n <= len(SAMPLE_FILAMENTS) else round(2. + n * 0.7, 1),
                "extruder": self._ext_name(ch),
                "slot": f"ACE 1 slot {ch + 1}" if self._ace_on else None,
                "nozzle_temperature": float(nozzle),
                "nozzle_diameter": 0.4, "bed_temperature": float(bed)}

    def _queue_item(self, name: str, seconds: float, grams: Optional[float],
                    meters: Optional[float], materials: List[str],
                    start: float, sample: bool = False) -> Dict[str, Any]:
        return {"name": name, "time": self._dur(seconds) if seconds
                else None, "grams": grams, "meters": meters,
                "materials": materials or None,
                "eta": self._eta(start + seconds, sample) if seconds
                else None}

    def _sample_queue_item(self, n: int, start: float = 0.
                           ) -> Dict[str, Any]:
        name, hours, grams, meters, mats = SAMPLE_QUEUE[(n - 1) % len(SAMPLE_QUEUE)]
        if not start:
            start = SAMPLE_LEFT + sum(
                SAMPLE_QUEUE[(i - 1) % len(SAMPLE_QUEUE)][1] * 3600.
                for i in range(1, n))
        return self._queue_item(name, hours * 3600., grams, meters, mats,
                                start, sample=True)

    def _queue_summary(self, items: List[Dict[str, Any]],
                       left: Optional[float],
                       sample: bool = False) -> Dict[str, Any]:
        secs = sum(float(i["time"]) for i in items if i.get("time"))
        grams = [i["grams"] for i in items if i.get("grams")]
        meters = [i["meters"] for i in items if i.get("meters")]
        mats: List[str] = []
        for i in items:
            for m in i.get("materials") or []:
                if m not in mats:
                    mats.append(m)
        return {"remaining": len(items), "items": items,
                "materials": mats or None,
                "list": [i["name"] for i in items] or None,
                "time": self._dur(secs) if items else None,
                "eta": self._eta((left or 0.) + secs, sample) if items
                else None,
                "grams": round(sum(grams), 1) if grams else None,
                "meters": round(sum(meters), 2) if meters else None}

    def _queue_values(self, filename: str, left: Optional[float]
                      ) -> Dict[str, Any]:
        """Moonraker's job queue after the current print job: each file's
        slicer estimate, filament and ETA (one after the other)."""
        start = left or 0.
        items = []
        for f in self._queue_files(filename):
            try:
                fm = self.server.lookup_component("file_manager")
                meta = self._meta(f, fm)
            except Exception:
                meta = {}
            secs = float(meta.get("estimated_time") or 0.)
            grams = meta.get("filament_weight_total")
            mm = meta.get("filament_total")
            mats = [m for m in tp.split_values(str(meta.get("filament_type")
                                                   or "")) if m]
            items.append(self._queue_item(
                shown(f), secs, float(grams) if grams else None,
                round(float(mm) / 1000., 2) if mm else None, mats, start))
            start += secs
        return self._queue_summary(items, left)

    def _queue_files(self, filename: str) -> List[str]:
        try:
            jq = self.server.lookup_component("job_queue", None)
            files = [str(j) for j in list(getattr(jq, "queued_jobs", {})
                                          .values())] if jq else []
        except Exception:
            return []
        # The queue starts its next job before taking it off the list
        if files and files[0] == filename:
            files = files[1:]
        return files

    def _sample_pauses(self, n: int) -> Dict[str, Any]:
        """The sample job's pauses, its n-th the only one."""
        return self._pauses_values([{
            "number": n, "layer": 42 + 30 * (n - 1),
            "message": "Insert the magnets", "kind": "filament change"}],
            0, lambda i: SAMPLE_PAUSE_LEFT * n, sample=True)

    def _job_sample(self) -> Dict[str, Any]:
        methods = self._time_methods()
        # Each method a little off the others, as on a real print
        default_m = self._time_method()
        others = sorted(m for m in methods if m != default_m)
        spread = {m: SAMPLE_LEFT + (i - 2 if i >= 2 else i - 3) * 60
                  for i, m in enumerate(others)}
        spread[default_m] = SAMPLE_LEFT
        fils = [self._sample_filament(n)
                for n in range(1, len(SAMPLE_FILAMENTS) + 1)]
        queue = [self._sample_queue_item(n)
                 for n in range(1, len(SAMPLE_QUEUE) + 1)]
        return {"file": SAMPLE_FILE, "progress": 42.3,
                "layer": 120, "layers": 285, "plate": "Textured PEI Plate",
                "queue": self._queue_summary(queue, SAMPLE_LEFT, sample=True),
                "preprint": self._preprint_values(sample=True),
                "pauses": self._sample_pauses(1),
                "objects": {"count": 3, "names": ["Base", "Lid", "Hinge"],
                            "current": "Lid", "by_object": True,
                            "excluded": 1},
                "time": dict(self._times(
                    spread, SAMPLE_LEFT, 18 * 3600 + 51 * 60, sample=True,
                    prep=self._prep_allowance(sample=True)),
                             estimated=self._dur(46 * 3600 + 3 * 60),
                             started=self._clock_at(
                                 time.time() - (18 * 3600 + 51 * 60), True),
                             sliced=self._clock_at(datetime.datetime.now(
                                 self._zone()).replace(
                                     hour=22, minute=40, second=0,
                                     microsecond=0, tzinfo=None)
                                 - datetime.timedelta(days=1))),
                "filaments": fils,
                "extruders": sorted({f["extruder"] for f in fils},
                                    key=lambda e: self._ext_index(e) or 0)}

    @staticmethod
    def _dur(seconds: Optional[float]) -> Optional[tp.Duration]:
        return tp.Duration(max(0., seconds)) if seconds is not None else None

    def _used_filaments(self, st: Dict[str, str]) -> Set[int]:
        """The slicer filaments the job prints with: the slicer's own
        per-filament usage (0 for one in the project but not printed),
        else what the printer was told to load."""
        for key in ("filament used [g]", "filament used [mm]"):
            vals = [tp.number(v) for v in tp.split_values(st.get(key, ""))]
            if vals:
                return {i for i, v in enumerate(vals) if v and v > 0}
        return set(self._job_tools)

    def _filaments(self) -> List[Dict[str, Any]]:
        """The job's filaments, in slicer order (index 0 = the slicer's
        filament 1), each as the slicer reported it, with the extruder
        that prints it. A slicer value is what was sliced with, not
        necessarily what runs: in a multi-material job one filament's bed
        temperature wins."""
        st = self._job_slicer
        ptc = self._job_ptc or {}
        used = self._used_filaments(st)
        count = max([len(tp.split_values(st.get("filament_type", ""))),
                     len(self._job_weights)] + [t + 1 for t in used])
        ctx = dict(self._printer_context(), ptc=ptc)
        out = []
        for t in range(count):
            try:
                ch = self.printer.filament_extruder(t, ctx)
            except Exception:
                ch = t
            material = tp.per_filament(st, ("filament_type",), t) or (
                self._ptc_value(ptc, "filament_type", ch)
                if ch is not None else None)
            vendor = tp.per_filament(st, ("filament_vendor",), t) or (
                self._ptc_value(ptc, "filament_vendor", ch)
                if ch is not None else None)
            name = tp.per_filament(st, ("filament_settings_id",), t) or \
                " ".join(x for x in (vendor, material) if x) or None
            slot = None
            if ch is not None:
                slot = self._extruder_added(ch).get("slot")
            out.append({
                "index": t, "used": t in used or not used,
                "name": name, "material": material, "vendor": vendor,
                "color": tp.per_filament(st, ("filament_colour",
                                              "filament_color"), t),
                "grams": self._job_weights.get(t) or tp.number(
                    tp.per_filament(st, ("filament used [g]",), t)) or None,
                "extruder": self._ext_name(ch) if ch is not None else None,
                "slot": slot,
                "nozzle_temperature": tp.number(tp.per_filament(
                    st, ("nozzle_temperature", "temperature"), t)),
                "nozzle_diameter": tp.number(tp.per_filament(
                    st, ("nozzle_diameter",), t)),
                "bed_temperature": tp.number(tp.per_filament(
                    st, tp.bed_temp_keys(st), t)),
            })
        return out

    @staticmethod
    def _ptc_value(ptc: Dict[str, Any], key: str, ch: int) -> Optional[str]:
        v = list(ptc.get(key) or [])
        val = str(v[ch]).strip() if 0 <= ch < len(v) else ""
        return val if val and val.upper() != "NONE" else None

    # -- the picker's tree --

    def _method_order(self) -> List[str]:
        """The time-left methods as the page lists them: the printer's
        default first, then alphabetically."""
        methods = self._time_methods()
        default = self.printer.time_default
        return [default] + sorted((m for m in methods if m != default),
                                  key=lambda m: methods[m][0].lower())

    async def _ep_objects(self, web_request: Any) -> Dict[str, Any]:
        """The picker's tree: the printer's objects by category, each
        entry named as Klipper (or pushraker) names it, with format
        examples from the printer's current values (and the preview's
        sample print job)."""
        kapis: APIComp = self.server.lookup_component("klippy_apis")
        try:
            objs = list(await kapis.get_object_list(default=[]))
        except Exception:
            objs = []
        extra_hidden = tuple(self.printer.hidden_objects)
        wanted = [o for o in objs if not tp.hidden(o, extra_hidden)
                  or o in self.printer.drivers or self._ext_index(o)
                  is not None]
        state: Dict[str, Any] = {}
        if wanted:
            try:
                state = await asyncio.wait_for(
                    self._query({o: None for o in wanted}),
                    DATA_QUERY_TIMEOUT)
            except Exception:
                state = {}
        hint = self.printer.hint
        placed: Set[str] = set()

        def fields(obj: str, spec: Sequence[Tuple[str, str, str, bool]]
                   ) -> List[Dict[str, Any]]:
            st = state.get(obj) or {}
            out = []
            for f, h, i, frac in spec:
                if st.get(f) is None and st:
                    continue
                node = tp.node(f, hint=tp.said(h), info=tp.said(i), token=f"{obj}.{f}",
                               formats=None if f in tp.NO_FORMATS
                               else tp.format_options(st.get(f), frac))
                if f in tp.DEGREE_FIELDS:
                    node["degree"] = True
                out.append(node)
            return out

        # Thermals
        thermals = []
        for obj in objs:
            kind = obj.partition(" ")[0]
            if kind in tp.THERMAL_TYPES and not tp.hidden(obj, extra_hidden):
                thermals.append(tp.node(
                    obj, hint=hint(obj) or tp.said(
                        tp.GENERIC_HINTS.get(obj, "")),
                    children=fields(obj, tp.THERMAL_TYPES[kind])))
                placed.add(obj)
        for obj, axis in self.printer.drivers.items():
            thermals.append(tp.node(
                obj, hint=i18n.t("srv.tree.object.driver", axis=axis),
                children=fields(obj, tp.SENSOR_FIELDS)))
            placed.add(obj)
        # Toolheads: Klipper's extruders, and what pushraker adds to them
        heads = []
        exts = sorted((o for o in objs if self._ext_index(o) is not None),
                      key=lambda o: self._ext_index(o) or 0)
        for obj in exts:
            ch = self._ext_index(obj) or 0
            kids = fields(obj, tp.EXTRUDER_FIELDS)
            try:
                kids += self.printer.extruder_catalogue(
                    obj, bool(self.spoolman_url))
            except Exception as e:
                logging.warning("[pushraker] harness catalogue: %s",
                                i18n.in_english(e))
            # Its name as the printer gives it (toolhead_labels)
            kids.append(tp.node("label",
                                info=i18n.t("srv.tree.toolhead.label"),
                                token=f"{obj}.label"))
            heads.append(tp.node(obj, hint=self._toolhead(ch).lower()
                                 if getattr(self.printer, "toolhead_labels",
                                            ()) else i18n.t("srv.tree.toolhead.number",
                                                            number=ch + 1),
                                 children=kids))
            placed.add(obj)
        if heads:
            heads.insert(0, self._extruders_node(exts, state, heads))
            heads.insert(1, self._current_node(exts, state, heads[1:]))
        # Fans
        fans = []
        for obj in objs:
            kind = obj.partition(" ")[0]
            if kind in tp.FAN_TYPES and not tp.hidden(obj, extra_hidden):
                fans.append(tp.node(
                    obj, hint=hint(obj) or tp.said(
                        tp.GENERIC_HINTS.get(obj, "")),
                    children=fields(obj, tp.FAN_TYPES[kind])))
                placed.add(obj)
        try:
            for n in self.printer.fan_catalogue(state):
                fans.append(n)
                placed.add(n["name"])
        except Exception as e:
            logging.warning("[pushraker] harness catalogue: %s",
                            i18n.in_english(e))
        # Other: everything else, as Klipper names it
        other = []
        for obj in objs:
            if obj in placed or tp.hidden(obj, extra_hidden):
                continue
            kids = tp.fields_tree(obj, state.get(obj) or {})
            if kids:
                other.append(tp.node(obj, hint=hint(obj) or "",
                                     children=kids))
        cats = [
            {"id": "thermals", "label": "🌡️ " + i18n.t(
                "srv.tree.cat.thermals"), "children": thermals},
            {"id": "toolheads",
             "label": "🔧 " + i18n.t("srv.tree.cat.toolheads"),
             "info": i18n.t("srv.tree.toolheads.tip"), "children": heads},
            {"id": "fans", "label": "🌀 " + i18n.t("srv.tree.cat.fans"),
             "children": fans},
            {"id": "job", "label": "🖨️ " + i18n.t("srv.tree.cat.job"),
             "info": i18n.t("srv.tree.job.tip"),
             "guide": "print-job-values", "children": self._job_tree()},
            {"id": "other", "label": "❔ " + i18n.t("srv.tree.cat.other"),
             "children": other},
        ]
        key = str(dict(web_request.get_args()).get("key") or "")
        if key in cfgmod.TEMPLATE or key.startswith("custom"):
            event = jj.prune(self._sample_event(key))
            # What the notification can also have, for the tree (the
            # preview shows the plain case)
            event.update(SAMPLE_EXTRA.get(key, {}))
            # Values in minutes, replaced by durations (seconds): they
            # still work in older templates, but aren't offered
            for k in OLD_MINUTES:
                event.pop(k, None)
            if isinstance(event.get("chamber"), dict):
                event["chamber"] = {k: v for k, v in event["chamber"].items()
                                    if k != "stalled_minutes"}
            tv = self._time_values()
            parts = self._value_tree("event.time", {
                k: v for k, v in tv.items() if k != "clock"})
            cats.insert(0, {"id": "event", "label": "⚡ " + i18n.t(
                "srv.tree.cat.event"),
                            "hint": "event", "info": i18n.t("srv.tree.event.tip"), "guide": "event",
                            "children": self._value_tree("event", event) + [{
                                "name": "time", "expr": "event.time",
                                "hint": i18n.t("srv.tree.event.time"),
                                "info": i18n.t("srv.tree.event.time.tip",
                                               code="{{ event.time }}"),
                                "formats": tp.format_options(tv["clock"]),
                                "children": parts}, {
                                "name": "card", "expr": "event.card",
                                "hint": i18n.t("srv.tree.yes_no"),
                                "info": i18n.t(
                                    "srv.tree.event.card.tip",
                                    code="{% if not event.card %}, ETA "
                                    "{{ job.time.eta }}{% endif %}")}]})
        cats.insert(len(cats) - 1, {
            "id": "pushraker", "label": "📣 pushraker",
            "info": i18n.t("srv.tree.pushraker.tip"),
            "guide": "pushraker-values", "children": self._pushraker_tree()})
        mm = self._mmus()
        if mm["count"]:
            cats.insert(len(cats) - 1, {
                "id": "mmu", "label": "🎛️ MMU", "guide": "mmu",
                "children": self._value_tree("mmu", jj.prune(mm))})
        cats.insert(len(cats) - 1, {"id": "machine", "label": "🖥️ " + i18n.t(
            "srv.tree.cat.machine"),
                     "children": self._value_tree(
                         "machine", jj.prune(self._machine()))})
        return {"categories": [c for c in cats if c["children"]]}

    def _pushraker_tree(self) -> List[Dict[str, Any]]:
        """pushraker.* for the Objects pane."""
        def leaf(expr: str, hint: str = "", info: str = "",
                 kids: Optional[List[Dict[str, Any]]] = None
                 ) -> Dict[str, Any]:
            out: Dict[str, Any] = {"name": expr.rsplit(".", 1)[-1],
                                   "expr": expr}
            if hint:
                out["hint"] = hint
            if info:
                out["info"] = info
            if kids:
                out["children"] = kids
            return out

        def fired(p: str) -> List[Dict[str, Any]]:
            return [
                leaf(f"{p}.fired", i18n.t("srv.tree.yes_no"), i18n.t("srv.tree.fired"), [
                         leaf(f"{p}.fired.time", i18n.t("srv.tree.fired.time"),
                              i18n.t("srv.tree.fired.time.tip")),
                         leaf(f"{p}.fired.ago", i18n.t("srv.tree.fired.ago"))]),
                leaf(f"{p}.count", i18n.t("srv.tree.count")),
                leaf(f"{p}.failed", i18n.t("srv.tree.yes_no"),
                     i18n.t("srv.tree.failed"), [
                         leaf(f"{p}.failed.count", i18n.t("srv.tree.failed.count"))])]

        def one(p: str, hint: str, custom: bool = False
                ) -> Dict[str, Any]:
            kids = [leaf(f"{p}.enabled", i18n.t("srv.tree.enabled")),
                    leaf(f"{p}.push", i18n.t("srv.tree.yes_no")),
                    leaf(f"{p}.email", i18n.t("srv.tree.yes_no")),
                    leaf(f"{p}.priority"),
                    leaf(f"{p}.image", i18n.t("srv.tree.image")),
                    leaf(f"{p}.camera")] + fired(p) + [
                leaf(f"{p}.job_count", i18n.t("srv.tree.job_count"))]
            if custom:
                kids += [leaf(f"{p}.when", i18n.t("srv.tree.when"), "", [
                    leaf(f"{p}.when.state", i18n.t("srv.tree.yes_no"),
                         i18n.t("srv.tree.when.state"))]),
                    leaf(f"{p}.evaluate", i18n.t("srv.tree.evaluate"))]
            return leaf(p, hint, "", kids)

        s = self.settings or {}
        labels = {r: cfgmod.row_label(r) for r in cfgmod.ROW_IDS}
        rows = [one(f"pushraker.{r}", labels.get(r, ""))
                for r in s.get("rows") or {}]
        custom = [one(f"pushraker.{c['name']}", i18n.t("srv.tree.custom"), True)
                  for c in s.get("custom") or []]
        return [
            leaf("pushraker.enabled", i18n.t("srv.tree.yes_no"), i18n.t("srv.tree.main")),
            leaf("pushraker.version"),
            leaf("pushraker.started", i18n.t("srv.tree.started"), "", [
                leaf("pushraker.started.ago", i18n.t("srv.tree.fired.ago"))]),
            leaf("pushraker.push", "", "", [
                leaf("pushraker.push.enabled", i18n.t("srv.tree.yes_no")),
                leaf("pushraker.push.service", i18n.t("srv.tree.service")),
                leaf("pushraker.push.server"),
                leaf("pushraker.push.topic")]),
            leaf("pushraker.email", "", "", [
                leaf("pushraker.email.enabled", i18n.t("srv.tree.yes_no")),
                leaf("pushraker.email.to", i18n.t("srv.tree.addresses"))]),
            leaf("pushraker.last", i18n.t("srv.tree.last"),
                 i18n.t("srv.tree.last.tip"),
                 [leaf("pushraker.last.name"),
                  leaf("pushraker.last.fired", i18n.t("srv.tree.yes_no"), "", [
                      leaf("pushraker.last.fired.time", i18n.t("srv.tree.fired.time")),
                      leaf("pushraker.last.fired.ago", i18n.t("srv.tree.fired.ago"))]),
                  leaf("pushraker.last.failed", i18n.t("srv.tree.yes_no"))]),
            leaf("pushraker.failed", i18n.t("srv.tree.yes_no"),
                 i18n.t("srv.tree.any_failed"), [
                     leaf("pushraker.failed.count",
                          i18n.t("srv.tree.any_failed.count"))]),
            {"name": i18n.t("srv.tree.stock"), "hint": i18n.t("srv.tree.by_name"),
             "children": rows},
        ] + ([{"name": i18n.t("srv.tree.customs"), "hint": i18n.t("srv.tree.by_name"),
               "children": custom}] if custom else [])

    def _value_tree(self, prefix: str, value: Dict[str, Any]
                    ) -> List[Dict[str, Any]]:
        """The picker's entries for a dict of values (event.*, machine.*):
        a dict opens, a value inserts; a list of dicts inserts the list
        (to loop over), with what each item has in "item"."""
        out: List[Dict[str, Any]] = []
        for k, v in value.items():
            expr = f"{prefix}.{k}" if re.fullmatch(r"[A-Za-z_]\w*", k) \
                else f"{prefix}[{k!r}]"
            if isinstance(v, dict):
                kids = self._value_tree(expr, v)
                if kids:
                    out.append({"name": k, "children": kids})
                continue
            node: Dict[str, Any] = {"name": k, "expr": expr}
            if isinstance(v, list) and v and isinstance(v[0], dict):
                node["hint"] = i18n.t("srv.tree.list")
                node["item"] = self._item_fields(v[0])
            else:
                fmts = tp.format_options(v)
                if fmts:
                    node["formats"] = fmts
            out.append(node)
        return out

    def _item_fields(self, item: Dict[str, Any], base: str = ""
                     ) -> List[str]:
        """A list item's values, as paths (together.grams)."""
        out: List[str] = []
        for k, v in item.items():
            if isinstance(v, dict):
                out += self._item_fields(v, f"{base}{k}.")
            else:
                out.append(base + k)
        return out

    def _current_node(self, exts: Sequence[str], state: Dict[str, Any],
                      heads: List[Dict[str, Any]]) -> Dict[str, Any]:
        """extruders.current: the toolhead in use, with all its values (a
        copy of its entries, named through current)."""
        active = str((state.get("toolhead") or {}).get("extruder") or "")
        i = exts.index(active) if active in exts else 0
        src = heads[i]

        def rename(n: Dict[str, Any]) -> Dict[str, Any]:
            out = dict(n)
            if out.get("expr"):
                out["expr"] = re.sub(
                    rf"^(?:extruders\.{exts[i]}|printer\.{exts[i]})"
                    r"(?=\.|$)", "extruders.current", out["expr"])
            if out.get("children"):
                out["children"] = [rename(c) for c in out["children"]]
            return out
        return tp.node("current",
                       info=i18n.t("srv.tree.current"),
                       children=[rename(c) for c in
                                 src.get("children") or []])

    def _extruders_node(self, exts: Sequence[str], state: Dict[str, Any],
                        heads: List[Dict[str, Any]]) -> Dict[str, Any]:
        """extruders.*: every toolhead's value as a list, for whatever the
        toolheads offer (Klipper's fields, the filament, the slot)."""
        n = tp.node
        names = [self._ext_name(self._ext_index(e) or 0) for e in exts]
        kids = [n("names", token="extruders.names",
                  formats=tp.format_options(names)),
                n("count", token="extruders.count")]
        for key, f in EXTRUDERS_KLIPPER.items():
            vals = [(state.get(e) or {}).get(f) for e in exts]
            if all(v is None for v in vals):
                continue
            kids.append(n(key, token=f"extruders.{key}",
                          formats=None if f in tp.NO_FORMATS
                          else tp.format_options(vals, key == "powers")))
        offered = {k["name"]: k for k in heads[0].get("children") or []}
        fil = {k["name"] for k in offered.get("filament", {}).get(
            "children") or []}
        for key, path in EXTRUDERS_ADDED.items():
            if path[0] == "filament" and path[1] not in fil or \
                    path[0] == "slot" and "slot" not in offered:
                continue
            kids.append(n(key, hint=i18n.t("srv.tree.loaded") if key == "filaments" else "",
                          token=f"extruders.{key}"))
        return n("extruders", hint=i18n.t("srv.tree.all_toolheads"), children=kids)

    def _job_tree(self) -> List[Dict[str, Any]]:
        """job.*, with format examples from the current print job, or the
        preview's sample one."""
        job = self._job_values(sample=True)
        methods = self._time_methods()
        n = tp.node

        def leaf(path: str, hint: str = "", info: str = "",
                 frac: bool = False, degree: bool = False) -> Dict[str, Any]:
            v = job(path.replace("#", "1").split("."))
            last = path.rsplit(".", 1)[-1]
            out = n(last, hint=hint, info=info, token=f"job.{path}",
                    formats=None if last in tp.NO_FORMATS
                    else tp.format_options(v, frac))
            if "#" in path:
                out["placeholder"] = True
            if degree:
                out["degree"] = True
            return out

        default_label = methods[self._time_method()][0]
        remaining = [leaf("time.remaining.default", hint=default_label,
                          info=i18n.t("srv.tree.remaining",
                                      method=default_label))]
        remaining += [leaf(f"time.remaining.{m}", info=methods[m][1])
                      for m in sorted(methods)]
        fil = [
            leaf("filament#.name"), leaf("filament#.material"),
            leaf("filament#.color"), leaf("filament#.vendor"),
            leaf("filament#.grams", info=i18n.t("srv.tree.sliced")),
            leaf("filament#.extruder", info=i18n.t("srv.tree.filament.toolhead")),
        ] + ([leaf("filament#.slot", info=i18n.t("srv.tree.filament.slot"))]
             if self._ace_on else []) + [
            leaf("filament#.nozzle_temperature", info=i18n.t("srv.tree.filament.nozzle"), degree=True),
            leaf("filament#.nozzle_diameter", info=i18n.t("srv.tree.sliced")),
            leaf("filament#.bed_temperature", info=i18n.t("srv.tree.filament.bed"),
                 degree=True),
        ]
        queued = [leaf("queue.#.name"),
                  leaf("queue.#.time", info=i18n.t("srv.tree.queue.time")),
                  leaf("queue.#.eta", info=i18n.t("srv.tree.queue.eta")),
                  leaf("queue.#.grams"), leaf("queue.#.meters"),
                  leaf("queue.#.materials")]
        nxt = [leaf("queue.next.name"),
               leaf("queue.next.time", info=i18n.t("srv.tree.queue.time")),
               leaf("queue.next.eta", info=i18n.t("srv.tree.queue.next_eta")),
               leaf("queue.next.grams"), leaf("queue.next.meters"),
               leaf("queue.next.materials")]
        return [
            leaf("file"),
            leaf("progress", info=i18n.t("srv.tree.job.progress")),
            leaf("layer"), leaf("layers"),
            leaf("plate", hint=i18n.t("srv.tree.job.plate"), info=i18n.t("srv.tree.job.plate.tip")),
            n("time", children=[
                n("remaining", children=remaining),
                leaf("time.elapsed", info=i18n.t("srv.tree.job.elapsed")),
                leaf("time.eta", info=i18n.t("srv.tree.job.eta")),
                *([leaf("time.prep", info=i18n.t("srv.tree.job.prep"))]
                  if self.printer.prep_minutes else []),
                *([leaf("time.first_layer", info=i18n.t("srv.tree.job.first_layer"))]
                  # (a printer that can't tell which calibrations a job
                  # chose never has it: the Creality Hi)
                  if self.printer.prep_minutes
                  and self.printer.preprint_calibrations else []),
                leaf("time.started", info=i18n.t("srv.tree.job.started")),
                leaf("time.sliced", info=i18n.t("srv.tree.job.sliced_at")),
            ]),
            n("filaments", hint=i18n.t("srv.tree.filaments"), children=[
                leaf("filaments.names"), leaf("filaments.materials"),
                leaf("filaments.colors"), leaf("filaments.count"),
                leaf("filaments.grams"),
                leaf("filaments.total_grams")]),
            n("filament#", hint=i18n.t("srv.tree.filament"),
              info=i18n.t("srv.tree.filament.tip"), children=fil),
            n("extruders", hint=i18n.t("srv.tree.toolheads_used"), children=[
                leaf("extruders.names"), leaf("extruders.count")]),
            n("queue", hint=i18n.t("srv.tree.queue"), children=[
                leaf("queue.remaining", info=i18n.t("srv.tree.queue.remaining")),
                leaf("queue.list"),
                n("next", children=nxt),
                n("#", hint=i18n.t("srv.tree.queue.position"), info=i18n.t("srv.tree.queue.position.tip"), children=queued),
                leaf("queue.time", info=i18n.t("srv.tree.queue.total")),
                leaf("queue.eta", info=i18n.t("srv.tree.queue.total_eta")),
                leaf("queue.materials", info=i18n.t("srv.tree.queue.materials")),
                leaf("queue.grams", info=i18n.t("srv.tree.queue.amount")),
                leaf("queue.meters", info=i18n.t("srv.tree.queue.amount")),
            ]),
            n("objects", hint=i18n.t("srv.tree.objects"), children=[
                leaf("objects.count"), leaf("objects.names"),
                leaf("objects.current", info=i18n.t("srv.tree.objects.current")),
                leaf("objects.excluded", info=i18n.t("srv.tree.objects.excluded")),
                leaf("objects.by_object", info=i18n.t("srv.tree.objects.by_object"))]),
            n("pauses", hint=i18n.t("srv.tree.pauses"), info=i18n.t("srv.tree.pauses.tip"), children=[
                  leaf("pauses.count"),
                  leaf("pauses.layers", info=i18n.t("srv.tree.pauses.layers")),
                  n("next", hint=i18n.t("srv.tree.pauses.next"),
                    info=i18n.t("srv.tree.pauses.next.tip"), children=[
                        leaf("pauses.next.eta",
                             info=i18n.t("srv.tree.pause.eta")),
                        leaf("pauses.next.left",
                             info=i18n.t("srv.tree.pause.left")),
                        leaf("pauses.next.number"),
                        leaf("pauses.next.layer"),
                        leaf("pauses.next.message"),
                        leaf("pauses.next.kind")])]),
            n("pause#", hint=i18n.t("srv.tree.pause_number"), info=i18n.t("srv.tree.pause_number.tip"), children=[
                  leaf("pause#.eta", info=i18n.t("srv.tree.pause.eta")),
                  leaf("pause#.left", info=i18n.t("srv.tree.pause.left")),
                  leaf("pause#.layer"), leaf("pause#.message",
                                             info=i18n.t("srv.tree.pause.message")),
                  leaf("pause#.kind")]),
            n("preprint", token="job.preprint",
              hint=i18n.t("srv.tree.preprint"),
              info=i18n.t("srv.tree.preprint.tip"),
              children=[n(cid, children=[
                  leaf(f"preprint.{cid}.enabled", hint=i18n.t("srv.tree.yes_no"),
                       info=i18n.t("srv.tree.preprint.enabled")),
                  *([leaf(f"preprint.{cid}.time", info=i18n.t("srv.tree.preprint.time"))]
                    if (getattr(self.printer, "prep_steps", None) or {})
                    .get(flag) else []),
                  *([leaf(f"preprint.{cid}.toolheads", hint="T2, T3",
                          info=i18n.t("srv.tree.preprint.toolheads"))]
                    if flag in self._preprint_per_tool() else [])])
                  for flag, cid in (getattr(self.printer, "preprint_ids",
                                            None) or {}).items()]),
            n("state", hint=i18n.t("srv.tree.state"), token="job.state",
              info=i18n.t("srv.tree.state.tip")),
            n("pause", hint=i18n.t("srv.tree.pause"), info=i18n.t("srv.tree.pause.tip"),
              children=[
                  n("planned", token="job.pause.planned", hint=i18n.t("srv.tree.yes_no"),
                    info=i18n.t("srv.tree.pause.planned")),
                  n("number", token="job.pause.number",
                    info=i18n.t("srv.tree.pause.number")),
                  n("layer", token="job.pause.layer"),
                  n("kind", token="job.pause.kind"),
                  n("message", token="job.pause.message")]),
        ]

    @staticmethod
    def _so_far(seconds: float) -> str:
        return format_duration(seconds) if seconds >= 60 else \
            f"{int(seconds)}s"

    async def _ep_preview(self, web_request: Any) -> Dict[str, Any]:
        """The editor's Preview: a notification's title and contents
        rendered with the printer's live values, a sample print job when
        none is running, and a sample of what the notification is about.
        A mistake comes back as error (where and what), not raised."""
        args = dict(web_request.get_args())
        key = str(args.get("key") or "started")
        title = cfgmod.clean_text(args.get("title", ""), cfgmod.TITLE_MAX)
        contents = cfgmod.clean_text(args.get("contents", ""),
                                     cfgmod.CONTENTS_MAX)
        out: Dict[str, Any] = {"title": "", "text": "", "error": None,
                               "live_job": self._job_active or self._busy(),
                               "placeholders": jj.placeholders(title)
                               + jj.placeholders(contents)}
        when = cfgmod.clean_text(args.get("when", ""), cfgmod.WHEN_MAX)
        texts = [title, contents] + ([cfgmod.when_template(when)]
                                     if when.strip() else [])
        ctx = await self._template_context(texts, True,
                                           self._sample_event(key))
        if when.strip():
            # The condition with the printer's values now (the print job's
            # values: the sample's when none is running)
            text = cfgmod.when_template(when)
            name, _, mode = key[len("custom_"):].partition("@")
            running = self._holds.get(name)
            if running is not None and running.when != when.strip():
                running = None
            at = time.monotonic()
            look = (running or jj.Holds(when)).look(at)
            try:
                if mode and jj.holds(text):
                    raise jj.TemplateError(jj.check(text, mode))
                out["when_now"] = (await self._render(
                    text, dict(ctx, **{jj.HOLDS: look}))) == "1"
                # Each "for 3 minutes": whether it's true now, and for how
                # long (saved: it has been counting)
                out["holds"] = [
                    {"time": label, "now": i in look.since,
                     "done": look.since.get(i) == -math.inf,
                     "so_far": self._so_far(at - look.since[i])
                     if running is not None and
                     look.since.get(i, -math.inf) != -math.inf else ""}
                    for i, (_s, label) in enumerate(jj.holds(text))]
            except jj.TemplateError as e:
                out["error"] = {"field": "when",
                                "message": cfgmod.when_error(str(e), when)}
            out["placeholders"] += jj.unfilled(when)[:1]
        # What the template set its buttons to, for the preview's (""
        # nothing): by name, as the page may have buttons not saved yet
        btns = out["buttons"] = [""] * cfgmod.BUTTON_SLOTS
        # As it is sent (_render_pair): first what each sets, then again in
        # the time zone set, if one is
        zones: Dict[str, Dict[str, Any]] = {"title": {}, "text": {}}
        for field, text in (("title", title), ("text", contents)):
            if "timezone" in text:
                try:
                    zones[field] = (await self._render_vars(text, ctx))[1]
                except jj.TemplateError:
                    pass            # (said below)
        tz = self._set_zone(zones["title"], zones["text"])
        for field, text in (("title", title), ("text", contents)):
            try:
                out[field], got = await self._render_vars(text, ctx, tz)
                for i, name in enumerate(SET_BUTTONS):
                    if name in got:
                        btns[i] = str(got[name]).strip()[:64]
                if field == "title":
                    out[field] = self._one_line(out[field])
            except jj.TemplateError as e:
                out["error"] = {"field": "title" if field == "title"
                                else "contents", "message": str(e)}
        return out

    def _sample_issue(self, low: bool = False) -> Dict[str, Any]:
        """A sample toolhead at risk (Toolhead 2, its refill on Toolhead
        4), as the filament checks build them."""
        name, sid, rem, col = SAMPLE_SPOOLS[1]
        bname, bsid, brem, bcol = SAMPLE_SPOOLS[3]
        need = 30. if low else 120.
        return dict(ch=1, name=name, sid=sid, rem=rem, full=1000.,
                    need=need, colour=col,
                    status="orange", refill_on=True, exact=True,
                    blockers=[], together="green", unknown_backup=False,
                    total=rem + brem,
                    backups=[dict(ch=3, sid=bsid, name=bname, rem=brem,
                                  full=1000., colour=bcol, own=0.,
                                  exact=True)])

    def _sample_event(self, key: str) -> Dict[str, Any]:
        """What the preview shows for event.*: a sample of what the
        notification is about."""
        file = SAMPLE_FILE
        fault = {"code": "0003-0521", "emoji": "🟠",
                 "title": "Nozzle clog detected",
                 "details": "Check the nozzle of Toolhead 2 and clear it.",
                 "message": "nozzle clog", "level": 2,
                 "text": "🟠 0003-0521: Nozzle clog detected\nCheck the "
                         "nozzle of Toolhead 2 and clear it."}
        if key in ("error", "warning", "shutdown"):
            return {"kind": {"error": "paused", "warning": "fault",
                             "shutdown": "shutdown"}[key],
                    "file": file, "fault": fault}
        if key == "cancelled":
            return {"kind": "cancelled", "file": file}
        if key == "power_loss":
            if self.printer.recovery:
                # Zmod, Kiln OS, the FLSUN T1: their own recovery
                return {"file": file, "z": "12.40", "duration": "1h 05m",
                        "resume": self.printer.recovery_resume()}
            return {"file": file}
        if key == "printer_on":
            return {"uptime": "1 min 12 s"}
        if key == "reconnected":
            return {"kind": "restored", "down": tp.Duration(42 * 60),
                    "down_minutes": 42,
                    "lost_priority": "high"}
        if key == ERROR_ROW:
            return {"what": i18n.t(
                "srv.cmp.unsent", title=repr(cfgmod.row_label("started")),
                destination="ntfy"),
                "cause": cause_text("connection refused"), "count": 3}
        if key == "pushraker_hardware":
            return {"plugins": ["BMCU-Klipper"],
                    "how": i18n.t("srv.cmp.hardware.how_sample")}
        if key == "pushraker_diagnostics":
            return {"file": "pushraker-diagnostics-Voron-2026-12-21-1430.zip",
                    "size_mb": 48.0,
                    "url": "http://voron.local/server/files/logs/"
                           "pushraker-diagnostics-Voron-2026-12-21-1430.zip",
                    "kept": tp.Duration(24 * 3600)}
        if key == "pushraker_update":
            return {"what": "Pushraker", "version": "0.5.1",
                    "current": "0.5.0",
                    "date": "2026-12-20", "security": False,
                    "updated": False,
                    "how": i18n.t(selfupdate.HOW["pip"])}
        if key == "maintenance":
            return {"count": 1, "tasks": [
                {"name": i18n.t("srv.cmp.maint.sample"), "printed": 304,
                 "every": 300}]}
        if key == "updates":
            return {"count": 2, "updates": [
                {"name": "klipper", "kind": "git_repo",
                 "text": "v0.13.0-120 → v0.13.0-131 ("
                         + i18n.t("srv.upd.commits", n=11) + ")",
                 "version": "v0.13.0-120", "remote": "v0.13.0-131"},
                {"name": "moonraker", "kind": "git_repo",
                 "text": "v0.9.3-40 → v0.9.3-44 ("
                         + i18n.t("srv.upd.commits", n=4) + ")",
                 "version": "v0.9.3-40", "remote": "v0.9.3-44"}],
                "problems": [
                {"name": "mainsail", "kind": "web",
                 "text": "v2.14.0 → v2.15.0", "version": "v2.14.0",
                 "remote": "v2.15.0", "why": i18n.t("srv.upd.changed")}]}
        if key == "resumed":
            return {"recovered": False}
        if key == "first_layer":
            return {"layer": 2}
        if key == "progress":
            return {"progress": 50}
        if key == "paused":
            return {"planned": False,
                    "reason": i18n.t("srv.cmp.pause.runout"),
                    "reason_source": "runout_sensor",
                    "reason_detail": "filament_sensor"}
        if key == "upcoming_pause":
            return {"layer": 39, "layers_left": 3, "layers_before": 3,
                    "pause": {"number": 1, "layer": 42}}
        if key.startswith("custom"):
            base, _, mode = key.partition("@")
            return {"name": str(base[len("custom_"):] or "my_notification"),
                    "trigger": mode if mode in CUSTOM_SAMPLES
                    else "condition", **CUSTOM_SAMPLES.get(mode, {})}
        if key == "macro":
            return {"title": "Bed ready", "message": "60 °C, levelled",
                    "priority": "default", "source": cfgmod.GCODE_SOURCE,
                    "webhook": False}
        if key == "calibration":
            return {"calibration": {"name": "Bed levelling",
                                    "result": "complete",
                                    "next": "Flow calibration"}}
        if key == "bed_cooled":
            return {"kind": "complete", "file": file, "limit": 40,
                    "temperature": 39., "cooled_in": "14m"}
        if key == "driver_hot":
            return {"limit": 105, "drivers": [
                {"name": "X", "temperature": 108., "hot": True},
                {"name": "Y", "temperature": 96., "hot": False}]}
        if key in ("chamber_waiting", "chamber_reached"):
            return {"file": file, "chamber": {"temperature": 38.,
                                              "target": 45.}}
        if key == "chamber_fault":
            return {"file": file, "chamber": {
                "kind": "stalled", "temperature": 38., "target": 45.,
                "stalled": tp.Duration(600), "stalled_minutes": 10,
                "waiting": True}}
        if key == "dryer_done":
            return {"dryer": "VDS", "chamber": "A", "temperature": 55.,
                    "humidity": 18., "minutes": 0, "left": tp.Duration(0)}
        if key == "dryer_fault":
            return {"dryer": "VDS", "chamber": "A", "temperature": 92.,
                    "humidity": 12., "minutes": 140, "left": tp.Duration(140 * 60),
                    "fault": "over temperature", "fault_code": "E004"}
        if key == "dryer_lost":
            return {"dryer": "VDS", "kind": "lost", "seconds": 30,
                    "error": "it reports a communication fault"}
        if key == "dryer_humid":
            return {"dryer": "VDS", "chamber": "B", "temperature": 24.,
                    "humidity": 46., "minutes": 0, "left": tp.Duration(0), "limit": 40}
        if key == "filament_change":
            name, sid, rem, _col = SAMPLE_SPOOLS[0]
            return {"loaded": True, "extruder": self._ext_name(0),
                    "filament": {"name": name, "grams_left": rem,
                                 "grams_full": 1000., "spool_id": sid}}
        if key in ("filament_short", "filament_low"):
            it = self._sample_issue(low=key == "filament_low")
            return {"file": file if key == "filament_short" else None,
                    "count": 1, "issues": [self._issue_event(it, None)]}
        if key == "spool_switch":
            f_name, f_sid, _r, _c = SAMPLE_SPOOLS[1]
            t_name, t_sid, t_rem, _c = SAMPLE_SPOOLS[3]
            return {"ace": False, "afc": False, "file": file,
                    "from": {"label": self._desc(1, f_name, f_sid),
                             "extruder": self._ext_name(1), "name": f_name,
                             "spool_id": f_sid},
                    "to": {"label": self._desc(3, t_name, t_sid),
                           "extruder": self._ext_name(3), "name": t_name,
                           "spool_id": t_sid, "grams_left": t_rem}}
        if key == "slot_empty":
            return {"file": file, "extruder": self._ext_name(1),
                    "slot": {"label": "ACE 1 slot 2",
                             "name": "Elegoo PETG HF Black"},
                    "next": [{"label": "ACE 1 slot 4 (Elegoo PETG HF "
                                       "Black)", "slot": "ACE 1 slot 4",
                              "name": "Elegoo PETG HF Black"}],
                    "quad_replenish": {"on": True, "where": "ACE 1"}}
        if key == "mmu_change":
            # (a Qidi Q2's, as it printed: Happy Hare, the Qidi Box)
            return {"kind": "complete", "from_tool": "T3", "to_tool": "T2",
                    "from": {"label": "QIDI-0 gate 3", "name": "95A TPU"},
                    "to": {"label": "QIDI-0 gate 2", "name": "TPU White"},
                    "number": 3, "total": 8, "seconds": 134,
                    "duration": "2m"}
        return {}

    def _sample_rows(self, key: str) -> List[Dict[str, Any]]:
        """The preview's spool picture for a notification."""
        if key == "filament_short":
            return [self._issue_row(self._sample_issue())]
        if key == "filament_low":
            return [self._low_row(self._sample_issue(low=True))]
        if key == "filament_change":
            name, _sid, rem, col = SAMPLE_SPOOLS[0]
            return [dict(toolhead=self._head_shown(0), word="",
                         status=self._loaded_status(rem, 1000.), needs="",
                         remaining=rem, full=1000., colour=col, name=name)]
        if key == "spool_switch":
            f_name, _s, f_rem, f_col = SAMPLE_SPOOLS[1]
            t_name, _s, t_rem, t_col = SAMPLE_SPOOLS[3]
            return [dict(toolhead=self._toolhead(1), word="", status="red",
                         needs="", remaining=0., full=1000., colour=f_col,
                         name=f_name, refills=[dict(
                             toolhead=self._toolhead(3), remaining=t_rem,
                             full=1000., colour=t_col, name=t_name,
                             status="green")])]
        if key == "slot_empty":
            _n, _s, _r, col = SAMPLE_SPOOLS[1]
            return [dict(toolhead="ACE 1 slot 2", word="", status="red",
                         needs="", remaining=None, full=None, colour=col,
                         name="Elegoo PETG HF Black", refills=[dict(
                             toolhead="ACE 1 slot 4", remaining=None,
                             full=None, colour=col,
                             name="Elegoo PETG HF Black", status="ink",
                             match=i18n.t("srv.pic.exact"))])]
        return []

    def _loaded_status(self, remaining: Optional[float],
                       full: Optional[float]) -> str:
        """A loaded spool's colour: orange at or under the running-low
        threshold, green above it; no colour when the amount isn't
        known."""
        if remaining is None or remaining <= 0:
            return "ink"
        return "orange" if remaining <= self._low_threshold(full) \
            else "green"

    # ---- CodeMirror ----------------------------------------------------

    def _cm_paths(self) -> Tuple[str, str]:
        return (os.path.join(self._cm_dir, CODEMIRROR["file"]),
                os.path.join(self._cm_dir, "installed.json"))

    def _cm_installed(self) -> Optional[Dict[str, Any]]:
        js, info = self._cm_paths()
        try:
            with open(info) as f:
                meta = json.load(f)
            if os.path.isfile(js):
                return meta
        except Exception:
            pass
        return None

    def _cm_status(self) -> Dict[str, Any]:
        meta = self._cm_installed()
        try:
            du = shutil.disk_usage(os.path.dirname(self._cm_dir)
                                   if os.path.isdir(os.path.dirname(
                                       self._cm_dir))
                                   else os.path.dirname(os.path.dirname(
                                       self._cm_dir)))
            free, total = du.free, du.total
        except Exception:
            free = total = None
        fmt = {"ref": cm_refs(__version__)[0], "file": CODEMIRROR["file"]}
        return {"installed": meta is not None,
                "installed_version": (meta or {}).get("version"),
                "up_to_date": bool(meta) and meta.get("sha256")
                == CODEMIRROR["sha256"],
                "version": CODEMIRROR["version"], "size": CODEMIRROR["size"],
                "free": free, "total": total,
                "licence": "MIT",
                "licence_url": CODEMIRROR["licence_url"].format(**fmt),
                "project": CODEMIRROR["project"],
                "pushraker": __version__}

    def _cm_download_sync(self, log: Optional[List[str]] = None) -> None:
        """Download this pushraker version's build, check it, put it in
        place (a failed download leaves what was there). What it did goes
        to `log`, for the page."""
        log = log if log is not None else []
        data = b""
        for ref in cm_refs(__version__):
            url = CODEMIRROR["url"].format(ref=ref, file=CODEMIRROR["file"])
            log.append(i18n.t("srv.cmp.cm.downloading", address=url))
            try:
                with urllib.request.urlopen(
                        url, timeout=CODEMIRROR_TIMEOUT) as resp:
                    data = resp.read(CODEMIRROR["size"] * 2 + 1)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    log.append(i18n.t("srv.cmp.cm.not_there"))
                    continue
                raise RuntimeError(i18n.t("srv.cmp.cm.failed", why=e)) from None
            except Exception as e:
                raise RuntimeError(i18n.t("srv.cmp.cm.failed", why=e)) from None
            if hashlib.sha256(data).hexdigest() == CODEMIRROR["sha256"]:
                break
        if not data:
            raise RuntimeError(i18n.t("srv.cmp.cm.not_found"))
        log.append(i18n.t("srv.cmp.cm.downloaded", size=len(data)))
        digest = hashlib.sha256(data).hexdigest()
        if digest != CODEMIRROR["sha256"]:
            raise RuntimeError(i18n.t("srv.cmp.cm.checksum_bad", got=digest,
                                      want=CODEMIRROR['sha256']))
        log.append(i18n.t("srv.cmp.cm.checksum_ok", got=digest[:16]))
        js, info = self._cm_paths()
        os.makedirs(self._cm_dir, exist_ok=True)
        tmp = js + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, js)
        with open(info, "w") as f:
            json.dump({"version": CODEMIRROR["version"],
                       "sha256": CODEMIRROR["sha256"],
                       "pushraker": __version__}, f)
        log.append(i18n.t("srv.cmp.cm.written", file=js))

    async def _cm_follow(self) -> None:
        """After an upgrade: an installed CodeMirror that isn't the build
        this version expects is updated."""
        meta = self._cm_installed()
        if meta and meta.get("sha256") != CODEMIRROR["sha256"]:
            try:
                await self.eventloop.run_in_thread(self._cm_download_sync)
                logging.info("[pushraker] CodeMirror updated to %s",
                             CODEMIRROR["version"])
            except Exception as e:
                logging.warning("[pushraker] CodeMirror update: %s",
                                i18n.in_english(e))

    async def _ep_codemirror(self, web_request: Any) -> Dict[str, Any]:
        """GET: whether CodeMirror is installed, its size, the printer's
        free space. POST action=install|update|remove."""
        args = dict(web_request.get_args())
        # Only a POST does anything: a GET (any link or picture address a
        # browser loads by itself) only reads
        action = str(args.get("action") or "") \
            if web_request.get_action() == "POST" else ""
        log: List[str] = []
        if web_request.get_action() == "POST":
            try:
                if action in ("install", "update"):
                    if action == "install" or not self._cm_status()[
                            "up_to_date"]:
                        await self.eventloop.run_in_thread(
                            self._cm_download_sync, log)
                    else:
                        log.append(i18n.t("srv.cmp.cm.current",
                                          version=CODEMIRROR['version'],
                                          pushraker=__version__))
                elif action == "remove":
                    shutil.rmtree(self._cm_dir, ignore_errors=True)
                    log.append(i18n.t("srv.cmp.cm.removed",
                                      folder=self._cm_dir))
                else:
                    raise RuntimeError(i18n.t("srv.cmp.unknown_action"))
            except Exception as e:
                out = self._cm_status()
                out["error"] = str(e)
                out["log"] = log
                return out
        out = self._cm_status()
        out["log"] = log
        return out

    async def _ep_extensions(self, web_request: Any) -> Dict[str, Any]:
        """The Plugins tab: GET lists the harnesses and plugins and where
        each stands on this printer. POST action=install|remove (id),
        repo (url: a third-party GitHub repository) or upload (name, data:
        a .zip, base64), the last two at the user's risk.
        What changes takes effect at once: the printer and its plugins
        are worked out again (_repick)."""
        args = dict(web_request.get_args())
        # Only a POST does anything: a GET (any link or picture address a
        # browser loads by itself) only reads
        action = str(args.get("action") or "") \
            if web_request.get_action() == "POST" else ""
        reg = extensions.REGISTRY
        log: List[str] = []
        error = ""
        # On the printer: at the lowest priority, and never while printing
        loop = asyncio.get_event_loop()

        def low(fn: Callable[..., Any], *a: Any) -> Awaitable[Any]:
            return loop.run_in_executor(lowprio.POOL, fn, *a)
        if action == "banner":
            cur = args.get("current")
            # (off the loop: the registry's lock is held through a
            # plugin's whole download)
            return {"closed": await low(
                reg.banner, cur if isinstance(cur, list) else [],
                bool(args.get("close")))}
        if action:
            versions: List[Dict[str, Any]] = []
            replaces: Optional[Dict[str, str]] = None
            try:
                ext_id = str(args.get("id") or "")
                # (its update check and link are settings, saved like the
                # rest; as standalone's)
                if self._on_printer and self._busy() and \
                        action not in ("auto", "link", "option"):
                    raise RuntimeError(i18n.t("srv.cmp.ext.printing"))
                if action == "ready":
                    # Asked before a download is announced
                    return {"ready": True}
                if action == "install":
                    await low(reg.install, ext_id, log)
                    await low(reg.hardware_decline, "printer", ext_id, False)
                elif action == "check":
                    await low(reg.check_updates)
                elif action == "update":
                    await low(reg.update, ext_id, log)
                    if ext_id == "helixscreen":
                        await self.screen_follow("update", log)
                elif action == "remove":
                    if ext_id not in reg.catalog and \
                            ext_id not in reg.third_party():
                        raise RuntimeError(i18n.t("srv.cmp.ext.not_installed",
                                                  plugin=ext_id))
                    # (named as the page names it, before it's gone)
                    shown = str((reg.manifest(ext_id) or {}).get("name")
                                or ext_id)
                    if ext_id == "helixscreen":
                        # Its part on the printer's screen goes with it
                        await self.screen_follow("remove", log)
                    await low(reg.remove, ext_id)
                    # Its data here goes with it (its typed Web UI link)
                    if ext_id in ((self.settings or {}).get("plugin_links")
                                  or {}):
                        await self.set_plugin_link(ext_id, "")
                    # (removed on purpose: its hardware coming back isn't
                    # reported as new)
                    await low(reg.hardware_decline, "printer", ext_id, True)
                    log.append(i18n.t("srv.cmp.ext.removed", plugin=shown))
                elif action == "repo":
                    got = await low(reg.install_repo,
                                    str(args.get("url") or ""), None,
                                    bool(args.get("replace")))
                    log.append(i18n.t("srv.cmp.ext.installed",
                                      names=", ".join(got)))
                elif action == "upload":
                    # A .zip the user chose (base64 in the request)
                    blob = await low(_b64_file, str(args.get("data") or ""))
                    got = await low(reg.install_upload, blob,
                                    str(args.get("name") or ""),
                                    bool(args.get("replace")))
                    log.append(i18n.t("srv.cmp.ext.installed",
                                      names=", ".join(got)))
                elif action == "versions":
                    # Settings › Install another version: the list only
                    versions = await low(reg.versions, ext_id)
                elif action == "version":
                    await low(reg.install_version, ext_id,
                              str(args.get("version") or ""), log)
                    if ext_id == "helixscreen":
                        await self.screen_follow("update", log)
                elif action == "release":
                    await low(reg.release, ext_id, log)
                    if ext_id == "helixscreen":
                        await self.screen_follow("update", log)
                elif action == "revert":
                    # Someone else's version gone, Pushraker's own back
                    if not reg.custom(ext_id):
                        raise RuntimeError(i18n.t("srv.cmp.ext.own",
                                                  plugin=ext_id))
                    await low(reg.remove, ext_id)
                    log.append(i18n.t("srv.cmp.ext.back", plugin=ext_id))
                    if ext_id == "helixscreen" and reg.installed(ext_id):
                        await self.screen_follow("update", log)
                elif action == "link":
                    # Settings › its web page on this printer, typed or
                    # back to the default
                    try:
                        await self.set_plugin_link(
                            ext_id, str(args.get("url") or ""))
                    except cfgmod.ConfigError as e:
                        raise RuntimeError(str(e))
                    log.append(i18n.t(
                        "srv.cmp.ext.link" if args.get("url")
                        else "srv.cmp.ext.link_default",
                        plugin=(reg.manifest(ext_id) or {}).get("name")
                        or ext_id))
                elif action == "option":
                    # Settings › one of the plugin's own settings (its
                    # manifest's "options"), as standalone's
                    await low(reg.set_option, ext_id,
                              str(args.get("key") or ""), args.get("value"))
                    log.append(i18n.t(
                        "srv.cmp.ext.saved",
                        plugin=(reg.manifest(ext_id) or {}).get("name")
                        or ext_id))
                elif action == "auto":
                    # Settings › Automatically check for updates (this
                    # plugin's own), as standalone's
                    await low(reg.set_auto, ext_id, bool(args.get("on")))
                    log.append(i18n.t(
                        "srv.cmp.ext.auto_on" if args.get("on")
                        else "srv.cmp.ext.auto_off",
                        plugin=(reg.manifest(ext_id) or {}).get("name")
                        or ext_id))
                else:
                    raise RuntimeError(i18n.t("srv.cmp.unknown_action"))
            except extensions.Replaces as e:
                error = str(e)
                replaces = {"id": e.ext_id, "name": e.name,
                            "current": e.current,
                            # Ours isn't on this machine: nothing is
                            # replaced, this one is used in its stead
                            "installed": reg.installed(e.ext_id)}
            except Exception as e:
                error = str(e)
        if action == "versions":
            return {"versions": versions, "error": error}
        # (a check or a setting: no plugin changed; as standalone's)
        applied = bool(action) and not error and action not in (
            "check", "auto", "link", "option") and await self._repick()
        objs = list(self.printer.objects)
        known = bool(objs)
        # A camera that needs the FFmpeg plugin: the plugin's "hardware",
        # so it's shown as detected (standalone's list does the same)
        if "rtsp_camera" not in objs and cfgmod.wants_rtsp(
                self.settings or {}, self.env):
            objs.append("rtsp_camera")
        return {"mode": "printer" if self._on_printer else "standalone",
                "printer": {"name": self.printer.name,
                            "harness": getattr(self.printer, "key",
                                               "generic")},
                "known": known,
                "extensions": reg.overview(objs, self._on_printer),
                # Plugin updates: what's newer, and when that was read;
                # each one's own automatic check, and the one for all
                # Older macros left to the user
                "macros": [dict(self.macros_old, id="", name=self.name)]
                if self.macros_old else [],
                "updates": reg.updates(), "checked": reg.checked(),
                "auto": {x["id"]: reg.auto(x["id"])
                         for x in reg.overview(objs, self._on_printer)},
                "auto_global": bool(getattr(selfupdate, "auto", True)),
                # Each plugin's web page here (Settings › Web UI)
                "links": self.plugin_links(),
                # Every official harness (no connector): here or not, its
                # version (updated from the page, never installed there)
                "harness_list": sorted(
                    ({"id": i,
                      # Someone else's version: its own name and version,
                      # and ours, which it replaces (as standalone's)
                      "name": (reg.manifest(i) or m).get("name") or i,
                      "replaces": str(m.get("name") or i)
                      if reg.custom(i) else "",
                      "installed": True,
                      "models": [x for x in m.get("models") or []
                                 if x not in (m.get("experimental") or [])],
                      "experimental": list(m.get("experimental") or []),
                      "custom": reg.custom(i), "held": bool(m.get("held")),
                      # The connector it runs on, as the page names it
                      "connector": extensions.CONNECTOR_LABELS.get(
                          str(m.get("connector") or ""), ""),
                      "version": str((reg.manifest(i) or m).get("version")
                                     or "")}
                     for i, m in reg.catalog.items()
                     if m.get("kind") == "harness" and reg.updatable(m)
                     and reg.installed(i)),
                    key=lambda x: x["name"].lower()),
                # The rest, shown under it (what's supported)
                "harness_other": reg.harnesses_other(),
                "log": log, "error": error,
                # A third-party one with an official one's id: asked first
                "replaces": replaces if action else None,
                "restart": bool(action) and not error and not applied
                and action not in ("check", "auto", "link", "option")}

    async def _ep_codemirror_js(self, web_request: Any) -> Dict[str, Any]:
        """The installed CodeMirror, for the page to load (None when it
        isn't installed)."""
        js, _info = self._cm_paths()
        if not self._cm_installed():
            return {"js": None}
        def read() -> str:
            with open(js, encoding="utf-8") as f:
                return f.read()
        return {"js": await self.eventloop.run_in_thread(read)}

    async def _ep_preview_image(self, web_request: Any) -> Dict[str, Any]:
        """The editor's image: what a notification would send (the
        sample print job's render, a snapshot from the camera, the spool
        picture of the sample), as a data: URL. None when there's
        nothing to show."""
        args = dict(web_request.get_args())
        key = str(args.get("key") or "")
        kind = str(args.get("image") or "none")
        path: Optional[str] = None
        tmp: Optional[str] = None
        if kind == "render":
            path = SAMPLE_RENDER
        elif kind == "camera":
            name = str(args.get("camera") or "")
            cams = self.env.cameras if self.env else {}
            url = (cams.get(name) or {}).get("snapshot") or \
                self.snapshot_url
            if not url:
                return {"image": None, "error": (
                    i18n.t("srv.cmp.preview.no_camera", camera=name) if name else i18n.t("srv.cmp.preview.none"))}
            # (as the page has the setting, saved or not)
            light = args.get("light")
            async with self._lit(url, wanted=None if light is None else
                                 str(light).lower() in ("true", "1")):
                tmp, why = await self.eventloop.run_in_thread(
                    self._snapshot_why, url)
            if tmp is None:
                logging.info("[pushraker] editor snapshot from %s: %s",
                             cam_shown(url), i18n.in_english(why))
                # The picture a notification would carry instead
                tmp = await self.eventloop.run_in_thread(
                    self._problem_picture, why)
                if tmp is None:
                    return {"image": None, "error": why}
            path = tmp
        elif kind == "graphic" and key in cfgmod.TEMPLATE:
            rows = self._sample_rows(key)
            if rows and str(args.get("remaining", "true")).lower() \
                    == "false":
                rows = self._no_amounts(rows)
            if rows:
                tmp = await self.eventloop.run_in_thread(
                    self._render_rows, rows)
                path = tmp
        if not path or not os.path.isfile(path):
            return {"image": None}
        try:
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
        finally:
            if tmp:
                shutil.rmtree(os.path.dirname(tmp), ignore_errors=True)
        return {"image": "data:image/jpeg;base64," + data}

    @staticmethod
    def _email_hint(why: str) -> List[str]:
        text = why or ""
        if "Unauthorized IP" in text or "Unauthorised IP" in text:
            return [i18n.t("srv.cmp.mail.ip")]
        if "535" in text or "534" in text or "authentication" in text.lower():
            return [i18n.t("srv.cmp.mail.login")]
        return []

    # ---- helpers -------------------------------------------------------

    @staticmethod
    def _option(config: ConfigHelper, key: str) -> Optional[str]:
        """An option as a template: the URLs refer to their tokens and
        passwords as {secrets.notifications.<name>}, kept in Moonraker's
        secrets file (never served or logged) by notifications-config.py."""
        if config.get(key, None) is None:
            return None
        try:
            return str(config.gettemplate(key).render()).strip()
        except Exception as e:
            raise config.error(f"[{config.get_name()}] {key}: {e}")


    def _spawn(self, coro: Awaitable) -> "asyncio.Task[Any]":
        task = self.eventloop.create_task(coro)
        self._tasks.add(task)

        def _done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                logging.error("[pushraker] task failed: %s",
                              t.exception(), exc_info=t.exception())
        task.add_done_callback(_done)
        return task

    async def _query(self, objects: Dict[str, Any]) -> Dict[str, Any]:
        kapis: APIComp = self.server.lookup_component("klippy_apis")
        try:
            return await kapis.query_objects(objects, default={})
        except Exception as e:
            logging.error("[pushraker] state query failed: %s",
                          i18n.in_english(e))
            return {}

    def _with_printer_fields(self, objects: Dict[str, Any]
                             ) -> Dict[str, Any]:
        """A subscription or query with the fields the printer's own
        adjust_status reads added."""
        out = dict(objects)
        for obj, fields in self.printer.status_fields.items():
            have = out.get(obj, [])
            if obj in out and have is None:
                continue            # already the whole object
            if fields is None:
                out[obj] = None
                continue
            out[obj] = list(dict.fromkeys(list(have or []) + list(fields)))
        return out

    def _klippy_shutdown(self) -> bool:
        return compat.klippy_shutdown(self.server)

    def _live_fault(self, ps: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The fault in print_stats, unless it's the one a resume already
        put behind us (Klipper doesn't clear it on RESUME)."""
        ex = coded(ps)
        if ex is not None and fault_key(ex) == self._stale_fault:
            return None
        return ex

    def _fault_recent(self, key: FaultKey) -> bool:
        last = self._faults_sent.get(key)
        return last is not None and \
            time.monotonic() - last < self.repeat_interval

    def _mark_fault(self, key: FaultKey) -> None:
        self._faults_sent[key] = time.monotonic()
        self._last_fault_send = time.monotonic()

    def _fault_row(self) -> Optional[str]:
        """Where a fault that ended a print is reported."""
        if "error" in self.rows:
            return "error"
        if "cancelled" in self.rows:
            return "cancelled"
        return None

    def _fetch_snapshot_sync(self, quiet: bool = False,
                             url: Optional[str] = None) -> Optional[str]:
        url = url or self.snapshot_url
        if not url:
            return None
        data, why = self._picture(url)
        if data is None:
            if not quiet:
                # (named: on standalone this runs in a thread, where the
                # log line has no printer of its own)
                logging.warning("[pushraker] %s: no snapshot from %s: %s",
                                self.name, cam_shown(url),
                                i18n.in_english(why))
            # No stand-in picture: the notification says why in its text
            return SnapshotProblem("", why)
        # (the folder too: with the temp folder full, on a printer its
        # memory, the notification goes out without its picture)
        tmpdir = ""
        try:
            tmpdir = tempfile.mkdtemp(prefix="pushraker_")
            path = os.path.join(tmpdir, "snapshot.jpg")
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
            logging.warning("[pushraker] snapshot not saved: %s",
                            i18n.in_english(e))
            return SnapshotProblem("", e.strerror or str(e))
        # A printer's own picture taken earlier (printers.Frame): how old
        taken = getattr(data, "taken", None)
        note = camera_age_line(
            time.time() - taken if taken is not None else None,
            getattr(self.printer, "frame_note", ""))
        return SnapshotPath(path, note) if note else path

    def _picture(self, url: str) -> Tuple[Optional[bytes], str]:
        """A JPEG from a camera: the printer's own ("printer:<name>",
        printers.Printer.snapshot) or an http(s) address. Blocking."""
        if url.startswith("printer:"):
            # _job_ended starts at -1e9: with no print ended since Moonraker
            # started, "since_end" is huge (the profile then goes by the
            # timelapse file's own time)
            ended = getattr(self, "_job_ended", None)
            ctx = {"state": self._status["print_stats"].get("state"),
                   "since_end": (time.monotonic() - ended)
                   if ended else None}
            try:
                return self.printer.snapshot(url[len("printer:"):], ctx)
            except Exception as e:
                return None, i18n.t("srv.cmp.cam.failed", why=e)
        if self._on_printer and url.lower().startswith(("rtsp://",
                                                        "rtsps://")):
            # FFmpeg decoding a 1080p picture takes about 23 MB more:
            # never when the printer is short of it
            free = bootguard.free_mb()
            if 0 <= free < bootguard.MIN_FREE_MB + FFMPEG_MB:
                return None, (i18n.t("srv.cmp.cam.memory", free=free))
        return self._read_picture(url)

    @staticmethod
    def _read_picture(url: str) -> Tuple[Optional[bytes], str]:
        """A JPEG from a camera address: a snapshot, the first frame of an
        MJPEG stream (an address that streams), or a PNG or WebP picture
        converted. Or why there's none. http and https only."""
        try:
            parts = urllib.parse.urlsplit(url)
            port = f":{parts.port}" if parts.port else ""
        except ValueError:
            # (a password with a / in it, for one: the error quotes it)
            return None, i18n.t("srv.cmp.cam.address")
        scheme = parts.scheme.lower()
        if scheme in ("rtsp", "rtsps"):
            # RTSP: through the FFmpeg plugin (one for every printer)
            reg = extensions.REGISTRY
            mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
            if mod is None or not mod.program():
                return None, i18n.t(NO_FFMPEG)
            try:
                return mod.snapshot(url, secret=parts.password or ""), ""
            except Exception as e:
                why = str(e)
                # (FFmpeg's own trouble, not the camera's: as it says)
                if "FFmpeg" in i18n.in_english(e):
                    return None, why
                return None, i18n.t("srv.cmp.cam.silent", why=why)
        # Video streams need a decoder or a live connection
        kind = "WebRTC" if scheme.startswith(("webrtc", "ws")) else \
            "HLS" if parts.path.lower().endswith(".m3u8") else ""
        if kind:
            return None, i18n.t("srv.cmp.cam.stream", kind=kind)
        if scheme not in ("http", "https"):
            return None, i18n.t("srv.cmp.cam.scheme")
        deadline = time.monotonic() + SNAPSHOT_TOTAL
        # A user name and password in the address (http://user:pw@cam/…):
        # sent as the login they are (urllib takes them for a port, and
        # its error then spelled the password out, into the notification,
        # the log and the history)
        req: Any = url
        secret = parts.password or ""
        if parts.username or parts.password:
            import base64
            host = parts.hostname or ""
            if ":" in host:
                host = f"[{host}]"
            req = urllib.request.Request(
                urllib.parse.urlunsplit((parts.scheme, host + port,
                                         parts.path, parts.query, "")),
                headers={"Authorization": "Basic " + base64.b64encode(
                    f"{urllib.parse.unquote(parts.username or '')}:"
                    f"{urllib.parse.unquote(secret)}".encode()).decode()})
        try:
            with urllib.request.urlopen(req, timeout=SNAPSHOT_TIMEOUT) as resp:
                buf = b""
                while len(buf) <= SNAPSHOT_MAX:
                    if time.monotonic() > deadline:
                        return None, (i18n.t("srv.cmp.cam.slow",
                                             seconds=f'{SNAPSHOT_TOTAL:.0f}'))
                    # What has arrived (read() waits for all 64 kB)
                    chunk = resp.read1(65536) if hasattr(resp, "read1") \
                        else resp.read(65536)
                    if not chunk:
                        break
                    buf += chunk
                    start = buf.find(b"\xff\xd8")
                    if start >= 0:
                        end = jpeg_end(buf, start)
                        if end:
                            return buf[start:end], ""
        except Exception as e:
            why = str(e)
            if secret:
                why = why.replace(secret, "…")
            if "@" in url.split("://", 1)[-1].partition("/")[2] or \
                    "@" in parts.query + parts.fragment:
                # An @ after the host: maybe the end of a login whose
                # password holds a / ? or #, taken for the host and path.
                # The error can quote part of it
                why = i18n.t("srv.cmp.cam.look")
            return None, i18n.t("srv.cmp.cam.silent", why=why)
        if len(buf) > SNAPSHOT_MAX:
            return None, i18n.t("srv.cmp.cam.none")
        start = buf.find(b"\xff\xd8")
        if start >= 0:
            return buf[start:], ""
        try:
            import io
            img = _rgb(buf)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=90)
            return out.getvalue(), ""
        except Exception:
            head = buf[:40].decode("latin-1", "replace").strip()
            return None, i18n.t("srv.cmp.cam.not_picture", start=repr(head)) \
                if head else i18n.t("srv.cmp.cam.nothing")

    @staticmethod
    def _problem_picture(why: str) -> Optional[str]:
        """In place of a camera picture that couldn't be read: a picture
        saying why, so the notification shows what went wrong."""
        if images is None:
            return None
        try:
            tmpdir = tempfile.mkdtemp(prefix="pushraker_")
        except OSError as e:
            logging.warning("[pushraker] problem picture: %s",
                            i18n.in_english(e))
            return None
        try:
            return images.problem(i18n.t("srv.cmp.cam.title"), why,
                                  os.path.join(tmpdir, "snapshot.jpg"))
        except Exception as e:
            logging.warning("[pushraker] problem picture: %s",
                            i18n.in_english(e))
            shutil.rmtree(tmpdir, ignore_errors=True)
            return None

    def _snapshot_why(self, url: str) -> Tuple[Optional[str], str]:
        """A snapshot for the editor, or why there's none."""
        data, why = self._picture(url)
        if data is None:
            return None, why
        try:
            tmpdir = tempfile.mkdtemp(prefix="pushraker_")
            path = os.path.join(tmpdir, "snapshot.jpg")
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            return None, e.strerror or str(e)
        return path, ""

    async def _fetch_snapshot(self, quiet: bool = False,
                              key: str = "", url: Optional[str] = None,
                              rush: bool = False) -> Optional[str]:
        """A snapshot from the notification's camera (`key`: its template)
        or the printer's; `url`: another camera's (one a template chose).
        `rush`: the printer is about to park (_lit)."""
        url = url if url is not None else self.snapshot_urls.get(key)
        try:
            async with self._lit(url or self.snapshot_url, rush):
                return await self.eventloop.run_in_thread(
                    self._fetch_snapshot_sync, quiet, url)
        except Exception as e:
            # Whatever a picture fails with, its notification is sent
            logging.warning("[pushraker] %s: no snapshot: %s", self.name,
                            i18n.in_english(e))
            return SnapshotProblem("", str(e)) if url or self.snapshot_url \
                else None

    # ---- the light on for pictures (lights.py) --------------------------

    @contextlib.asynccontextmanager
    async def _lit(self, url: Optional[str], rush: bool = False,
                   wanted: Optional[bool] = None) -> AsyncIterator[None]:
        """What is inside with the printer's light on: for a picture of the
        printer's own camera, with "Turn on light for pictures" at Yes
        (`wanted`: as the page has it, not saved yet)."""
        if not url or not self._light_wanted(wanted) or \
                not await self._own_picture(url, rush):
            yield
            return
        async with self._light.on(rush):
            yield

    def _light_wanted(self, wanted: Optional[bool] = None) -> bool:
        if wanted is None:
            wanted = bool((self.settings or {}).get("picture_light"))
        return wanted and bool(self.printer.light()) and \
            not getattr(self, "_closed", False) and self._light_ready()

    def _light_ready(self) -> bool:
        """Klipper takes commands (while Pushraker closes too: the light
        is put back then)."""
        if not self._ready_once:
            return False
        client = getattr(self.server, "client", None)
        up = getattr(client, "connected", None)
        return (up is None or up.is_set()) and \
            compat.klippy_ready(self.server)

    async def _own_picture(self, url: str, rush: bool = False) -> bool:
        """Whether this camera is the printer's own: read from its harness,
        or at the printer's address."""
        if url.startswith("printer:"):
            return True
        try:
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
        except ValueError:
            return False
        # (an address on the printer itself has been made 127.0.0.1)
        if host in ("127.0.0.1", "localhost", "::1") or \
                host == self._host.lower():
            return True
        if self._on_printer or not host:
            return False
        # (looked up ahead, _light_look; a picture waits a moment at most)
        look = self._host_look(host)
        if not look.done():
            await asyncio.wait({look}, timeout=0 if rush else HOST_WAIT)
        return look.done() and not look.cancelled() and \
            look.exception() is None and bool(look.result())

    def _host_look(self, host: str) -> "asyncio.Task[Optional[bool]]":
        """Whether this name is the printer's: asked once after each start
        of Klipper, again when DNS had no answer."""
        old = self._same_host.get(host)
        if old is None or old.done() and (
                old.cancelled() or old.exception() is not None
                or old.result() is None):
            self._same_host[host] = self._spawn(self.eventloop.run_in_thread(
                discover.same_host, host, self._host))
        return self._same_host[host]

    async def _light_ask(self, name: str) -> Any:
        return (await self._query({name: ["color_data"]})
                ).get(name, {}).get("color_data")

    async def _light_config(self, name: str) -> Any:
        """Read once after each start of Klipper (ahead: _light_look): the
        whole configuration comes with it."""
        if name not in self._light_section:
            got = ((await self._query({"configfile": ["settings"]})
                    ).get("configfile") or {}).get("settings")
            if not isinstance(got, dict) or name.lower() not in got:
                return None
            self._light_section[name] = got[name.lower()]
        return self._light_section[name]

    async def _light_send(self, name: str, want: lights.Colors) -> None:
        client = getattr(self.server, "client", None)
        if self.printer.light_direct and self._light_request and \
                client is not None:
            try:
                for path, data in self.printer.light_requests(name, want):
                    got = await client.http_json("POST", path, json=data)
                    if isinstance(got, dict) and got.get("state") == "error":
                        raise RuntimeError(str(got.get("message") or got))
                return
            except Exception as e:
                if getattr(e, "code", 0) != 404:
                    raise
                self._light_request = False
        await self.server.lookup_component("klippy_apis").run_gcode(
            lights.script(name, want))

    async def _light_free(self) -> None:
        # (an empty script: Klipper runs it in its turn, and it isn't shown
        # in the console)
        await self.server.lookup_component("klippy_apis").run_gcode("")

    def _light_look(self) -> None:
        """Look up what the light for pictures needs to know, once after
        each start of Klipper, as soon as the setting is at Yes: the
        cameras' names, the light's colours and its own request. Never for
        a picture."""
        if not self._light_wanted():
            return
        self._spawn(self._light_config(self.printer.light()))
        for url in {self.snapshot_url, *self.snapshot_urls.values()} - {None}:
            self._spawn(self._own_picture(url, rush=True))
        if not self._light_looked and self.printer.light_direct:
            self._light_looked = True
            self._spawn(self._light_probe())

    async def _light_probe(self) -> None:
        """Whether this firmware has the light's own request: Snapmaker's
        published Klipper has it, the U1's 2.2.0 doesn't. Asked with a
        method Moonraker has for no request: refused (405) before anything
        runs where the address exists, 404 where it doesn't."""
        client = getattr(self.server, "client", None)
        name = self.printer.light()
        if client is None:
            return
        asks = self.printer.light_requests(name, [lights.ALL_FOUR])
        try:
            if asks:
                await client.http_json("PUT", asks[0][0])
        except Exception as e:
            self._light_request = getattr(e, "code", 0) == 405
        logging.info("[pushraker] the light for pictures: %s, by %s", name,
                     "its own request" if self._light_request else "SET_LED")

    async def _light_keep(self, rec: Optional[Dict[str, Any]]) -> None:
        await self.eventloop.run_in_thread(lights.save, self._light_path,
                                           rec)

    def _light_ahead(self) -> None:
        """Print complete's picture is taken before the printer parks, when
        nothing may wait: the light goes on shortly before the end."""
        # (its picture already taken: nothing to light, and nothing would
        # end it before LIGHT_AHEAD_MAX)
        if self._ahead is not None or self._job_done_sent:
            return
        row = self.rows.get("complete")
        if not self._light_wanted():
            self._ahead_say("not wanted, or Klipper isn't ready")
            return
        if row is None or row[0] != "snapshot":
            self._ahead_say("Print complete is off or has no camera picture")
            return
        self._ahead_say("waiting for the print's end")
        # Never at a print's start: there the file is read ahead of the
        # print, and every estimate can say seconds
        if self._progress() < .5 or float(self._status["print_stats"].get(
                "print_duration") or 0.) < LIGHT_AHEAD:
            return
        # (by how far the file is, sure near its end whichever estimate is
        # chosen; on the last layer, the chosen one too)
        left = self._left_seconds("file")
        chosen = None
        if self._ahead_next is None:
            info = self._status["print_stats"].get("info") or {}
            with contextlib.suppress(TypeError, ValueError):
                if 0 < int(info.get("total_layer") or 0) <= \
                        int(info.get("current_layer") or 0):
                    chosen = self._left_seconds(self._time_method())
        near = LIGHT_AHEAD if self._ahead_next is None else self._ahead_next
        if not any(x is not None and x <= near for x in (left, chosen)):
            return
        self._ahead_say(f"on now (within {near:.0f} s)")
        self._ahead = asyncio.Event()
        self._spawn(self._light_ahead_run(self._ahead))

    async def _light_ahead_run(self, over: asyncio.Event) -> None:
        async with self._lit(self.snapshot_urls.get("complete")
                             or self.snapshot_url):
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(over.wait(), LIGHT_AHEAD_MAX)
        if not over.is_set() and self._ahead is over:
            # The print goes on: again when it is half as far from its end
            # as now, by the file
            left = self._left_seconds("file")
            self._ahead_next = min(LIGHT_AHEAD, max(0., left or 0.) / 2)
            self._ahead = None
            self._ahead_say("the print goes on")

    def _light_ahead_over(self) -> None:
        if self._ahead is not None and not self._ahead.is_set():
            self._ahead_say("over")
            self._ahead.set()

    def _ahead_say(self, what: str) -> None:
        """In the debug log, once for each change: what the light ahead of
        the print's end does, and from which numbers."""
        if what == self._ahead_said:
            return
        self._ahead_said = what

        def s(x: Optional[float]) -> str:
            return "-" if x is None else f"{x:.1f} s"
        with contextlib.suppress(Exception):
            sd, ps = (self._status[k] for k in
                      ("virtual_sdcard", "print_stats"))
            method = self._time_method()
            logging.debug(
                "[pushraker] light ahead of the print's end: %s; at %s of "
                "%s, printed %s, left %s (file), %s (%s), layers %s", what,
                sd.get("file_position"), self._gcode_bytes,
                s(float(ps.get("print_duration") or 0.)),
                s(self._left_seconds("file")),
                s(self._left_seconds(method)), method, ps.get("info"))

    async def _wait_for_snapshot(self, timeout: float, key: str = "",
                                 url: Optional[str] = None
                                 ) -> Optional[str]:
        """Snapshot, waiting up to `timeout` for the camera to come up."""
        deadline = time.monotonic() + timeout
        own = url if url is not None else self.snapshot_urls.get(key)
        # (the light on once for the whole wait, not on and off with each
        # try; from the first try Klipper is ready for)
        async with contextlib.AsyncExitStack() as held:
            lit = False
            while True:
                if not lit and self._light_wanted():
                    lit = True
                    await held.enter_async_context(
                        self._lit(own or self.snapshot_url))
                last = time.monotonic() + PL_CAMERA_POLL >= deadline
                path = await self._fetch_snapshot(quiet=not last, key=key,
                                                  url=url)
                if (path and not getattr(path, "why", "")) or last:
                    return path
                await asyncio.sleep(PL_CAMERA_POLL)

    def _meta(self, filename: str, fm: Any = None) -> Dict[str, Any]:
        """Moonraker's metadata for a file, with what the file's own
        comments say where Moonraker has nothing (pushraker.gmeta: an
        older Moonraker doesn't know the Orca family of slicers), as far
        as they were read (_read_meta, _read_files): this never reads the
        file, it is asked on Moonraker's event loop."""
        if fm is None:
            fm = self.server.lookup_component("file_manager")
        meta = fm.get_metadata_storage().get(filename, {}) or {}
        key = self._gmeta_key(filename, fm)
        return gmeta.merged(meta, self._gmeta_cache.get(key) or {}) \
            if key else dict(meta)

    @staticmethod
    def _gmeta_key(filename: str, fm: Any) -> Optional[Tuple[str, int, int]]:
        """This version of the file, None when it isn't here."""
        if not filename:
            return None
        try:
            path = os.path.join(fm.get_directory("gcodes"), filename)
            st = os.stat(path)
        except Exception:
            return None
        return (path, st.st_size, st.st_mtime_ns)

    def _read_meta(self, filename: str, fm: Any = None) -> Dict[str, Any]:
        """_meta, the file's own comments read first (once per version of
        the file). Blocking, half a megabyte read and searched: only in a
        thread."""
        if fm is None:
            fm = self.server.lookup_component("file_manager")
        key = self._gmeta_key(filename, fm)
        if key is not None and key not in self._gmeta_cache:
            own = gmeta.from_file(key[0])
            with self._gmeta_lock:
                self._gmeta_cache[key] = own
                # (the oldest go, never all of them: a long queue was read
                # again and again)
                while len(self._gmeta_cache) > GMETA_KEPT:
                    self._gmeta_cache.pop(next(iter(self._gmeta_cache)))
        return self._meta(filename, fm)

    async def _read_files(self, queue: bool) -> None:
        """Before a template that names the print job: its file's own
        comments read in a thread, where they weren't yet (changed since
        the job started). queue: it names the job queue: its files' too,
        those Moonraker's metadata doesn't know enough of."""
        job = self._job_filename
        files = self._queue_files(job)[:QUEUE_READ] if queue else []

        def read() -> None:
            fm = self.server.lookup_component("file_manager")
            self._read_meta(job, fm)
            for f in files:
                if self._closed:
                    return
                meta = fm.get_metadata_storage().get(f, {}) or {}
                if not all(meta.get(k) for k in QUEUE_FIELDS):
                    self._read_meta(f, fm)
        try:
            if not files and self._gmeta_key(job, self.server.lookup_component(
                    "file_manager")) in self._gmeta_cache:
                return
            await self.eventloop.run_in_thread(read)
        except Exception as e:
            logging.warning("[pushraker] print job's files: %s",
                            i18n.in_english(e))

    def _thumbnail(self, filename: str) -> Optional[str]:
        """The file's picture, as a file. Blocking (it may be read from
        the G-code file): in a thread."""
        try:
            fm = self.server.lookup_component("file_manager")
            meta = self._read_meta(filename, fm)
            root = fm.get_directory("gcodes")
        except Exception as e:
            logging.warning("[pushraker] metadata lookup failed: %s",
                            i18n.in_english(e))
            return None
        thumbs = [t for t in meta.get("thumbnails") or []
                  if t.get("relative_path")]
        if thumbs:
            best = max(thumbs, key=lambda t: t.get("width", 0) or 0)
            rel = best["relative_path"]
            for path in (os.path.join(root, os.path.dirname(filename), rel),
                         os.path.join(root, rel)):
                if os.path.isfile(path):
                    return path
        # None from Moonraker (an older one doesn't know the Orca family of
        # slicers): the file's own thumbnail block
        with self._thumb_lock:
            return self._header_thumbnail(os.path.join(root, filename))

    def _header_thumbnail(self, gcode: str) -> Optional[str]:
        """The G-code file's own thumbnail (pushraker.thumbs), kept in
        <data>/pushraker/thumbs per file version (the newest 30)."""
        try:
            st = os.stat(gcode)
        except OSError:
            return None
        key = hashlib.sha1(f"{gcode}|{st.st_size}|{st.st_mtime_ns}"
                           .encode("utf-8")).hexdigest()[:16]
        for ext in (".png", ".jpg"):
            cached = os.path.join(self._thumb_dir, key + ext)
            if os.path.isfile(cached):
                return cached
        found = thumbs.extract(gcode)
        if found is None:
            return None
        data, ext = found
        try:
            os.makedirs(self._thumb_dir, exist_ok=True)
            path = os.path.join(self._thumb_dir, key + ext)
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
            kept = sorted((os.path.join(self._thumb_dir, n)
                           for n in os.listdir(self._thumb_dir)),
                          key=lambda p: os.path.getmtime(p), reverse=True)
            for old in kept[30:]:
                os.remove(old)
        except OSError as e:
            logging.warning("[pushraker] thumbnail: %s", i18n.in_english(e))
            return None
        return path

    async def _language_follow(self) -> None:
        """Before a notification: the settings applied again when the
        language changed since (the buttons' names are text)."""
        if self._applied_in in ("", i18n.language()):
            return
        try:
            await self._reload("language changed")
        except Exception as e:
            logging.warning("[pushraker] settings not applied again: %s",
                            i18n.in_english(e))

    async def _send(
        self, rid: str, title: str, body: Text,
        filename: str = "", snapshot: Optional[str] = None,
        snapshot_ready: bool = False, delay: float = 0.,
        camera_wait: float = 0., event: Optional[Dict[str, Any]] = None,
        key: Optional[str] = None,
        sets: Optional[Dict[str, str]] = None,
        append: str = "",
        skip: Optional["Destination"] = None,
        plain: bool = False,
        again: bool = False,
    ) -> bool:
        """Send one notification to each of its destinations; images are
        optional and never block it. `plain`: the title and text as given,
        without the template or the status card (about a print that isn't
        the printer's any more: a template's job values are another's).

        `delay` postpones the snapshot (e.g. until the head has moved away
        after a pause). `body` can be a function: worked out once the
        template has waited for what it reads. Each channel sends one notification at a time, in
        the order they happened, so one that is retrying or delayed is not
        overtaken (e.g. resumed arriving before paused). `camera_wait`
        gives the camera that long to come up (e.g. right after boot).
        `again`: repeated until dealt with (_remind_run), which keeps to "at
        most one every" itself and never uses it up for the next one.
        """
        if getattr(self, "_closed", False):
            # (a printer removed, or Pushraker stopping: nothing more)
            return False
        # A Telegram chat or Discord user not found when saved: looked up
        # again (in the background) each time, until it's found
        if any(d.get("lookup_failed") and d.get("enabled") for d in
               (self.settings or {}).get("destinations") or []):
            self._spawn(self._retry_lookups())
        await self._language_follow()
        row = self.rows.get(rid)
        if row is None:
            return False
        key = key or rid
        if self._muted(rid, event):
            # Mute this print: not sent, not counted as sent
            self._drop_picture(snapshot if snapshot_ready else None)
            await self._mute_skipped(rid, key, title, body)
            return False
        if not again:
            self._remind_begin(key, title, body, filename, event)
        # "At most one every N minutes" (the notification's limit): one
        # within it is dropped, not delayed
        try:
            limit = int(self._template(key).get("limit") or 0)
        except (TypeError, ValueError):
            limit = 0
        lim: Optional[Tuple[str, float, float]] = None
        if key in ("reconnected", "dryer_lost") and \
                (event or {}).get("kind") in ("restored", "back"):
            # The limit is Connection lost's: the "restored" (or a dryer's
            # "answers again") of one that was sent always follows it
            limit = 0
        if limit and not again:
            lim = self._limit_turn(key, limit)
            if lim is None:
                self._drop_picture(snapshot if snapshot_ready else None)
                return False
        # event.time: this moment, even when the sending waits
        event = dict(event or {}, _at=time.time())
        await self._parity(key, title, body, event)
        image, dests = row
        if skip is not None:
            # (pushraker errors: not through the destination that failed)
            dests = [d for d in dests if (d.channel, d.name, d.email) !=
                     (skip.channel, skip.name, skip.email)]
            if not dests:
                self._limit_done(lim, False)
                return False
        # Take a place in each channel's queue now, before any waiting
        tickets = [self._reserve(f"{d.channel}:{d.name}", rid, d)
                   for d in dests]
        try:
            if delay:
                await asyncio.sleep(delay)
            given = sets or {}
            built_title, built_body = title, body
            if plain:
                title, body, sets = title, built(body), {}
            else:
                title, body, sets = await self._compose(key, title, body,
                                                        event)
            # What the G-code itself added: at the end; what it set wins
            # over the template's
            if append:
                body = self._lines(body, append)
            sets = dict(sets, **given)
            # The status card (Discord, email): the text rendered again
            # with event.card, so it leaves out what the card shows; a
            # template can turn the card off ({% set card = false %})
            card, ctitle, cbody = None, title, body
            if rid not in NO_CARD_ROWS and not plain and \
                    any(self._takes_card(d) for d in dests) and \
                    self._card_on(key, sets):
                ctitle, cbody, csets = await self._compose(
                    key, built_title, built_body, dict(event, card=True))
                if append:
                    cbody = self._lines(cbody, append)
                if self._card_on(key, dict(csets, **given)):
                    card = await self._status_card(rid)
                if card is None:
                    ctitle, cbody = title, body
            topic = sets.get("topic") or self._template(key).get("topic") \
                or ""
            swap = self._error_swap(rid, event)
            ERROR_PAGE.set(swap)
            # (the Mute this print button: this print's own link)
            mute = self._mute_swap()
            MUTE_PAGE.set(mute)
            btns = self._set_buttons(rid, sets)
            if rid == "maintenance":
                btns = self._maint_button(event, sets, btns)
            if mute is None:
                btns = self._no_mute(rid, btns)
            own = dests
            if sets.get("priority") or topic or swap or mute or \
                    btns is not None:
                dests = self._at_priority(rid, dests, sets.get("priority"),
                                          topic, swap, btns, mute)
            # Each destination's Do not disturb, after everything the
            # template set: a lower priority, or not sent (never later)
            dests, quiet = self._quieted(rid, own, dests,
                                         sets.get("priority"), topic, swap,
                                         btns, event)
            for i, what in quiet.items():
                self._dnd_log(rid, dests[i], what)
            # The destinations a template named (or left out), by name
            keep = self._picked(dests, sets)
            held: List[Tuple[Destination, str]] = []
            if keep is not None or quiet:
                left = [i for i, d in enumerate(dests)
                        if keep is None or d in keep]
                held = [(dests[i], quiet[i]) for i in left if i in quiet]
                if "_held" in event:
                    event["_held"] += [d.name for d, _ in held]
                left = [i for i in left if i not in quiet]
                for i, t in enumerate(tickets):
                    if i not in left:
                        await t.gate.done(t.ticket)
                dests = [dests[i] for i in left]
                tickets = [tickets[i] for i in left]
                if not dests and held:
                    # Do not disturb at every destination: said in the
                    # history, and done with (its limit used, as if sent)
                    self._drop_picture(snapshot if snapshot_ready else None)
                    hist = self.history.start(
                        rid, key, self._hist_label(rid, key), title, body,
                        self._links(rid))
                    self._hist_held(hist, held, title, body)
                    await self._hist_finish(hist)
                    self._limit_done(lim, True)
                    event.get("_nobody", []).append(True)
                    return True
                if not dests:
                    # {% set send = false %} (or nothing left to send
                    # to): not sent, so not counted as sent either
                    self._limit_done(lim, False)
                    if not again:
                        self._remind_unwanted(key)
                    self._drop_picture(snapshot if snapshot_ready else None)
                    return REFUSED      # type: ignore[return-value]
            # The image a template set (a spool picture only where the
            # notification draws one)
            if sets.get("image") and IMAGE_SET[sets["image"]] != "spool":
                image = IMAGE_SET[sets["image"]]
            chosen = str(((self.env.cameras or {}).get(sets["camera"])
                          or {}).get("snapshot") or "") \
                if sets.get("camera") and self.env else ""
            path: Optional[str] = None
            try:
                if chosen and image == "snapshot" and \
                        chosen != (self.snapshot_urls.get(key)
                                   or self.snapshot_url or ""):
                    # The camera the template chose (another than the
                    # notification's own): its picture, with the same wait
                    # for a camera coming up; one already taken dropped
                    self._drop_picture(snapshot if snapshot_ready else None)
                    snapshot, snapshot_ready = None, False
                    path = await self._wait_for_snapshot(camera_wait, key,
                                                         chosen) \
                        if camera_wait else await self._fetch_snapshot(
                            key=key, url=chosen)
                elif camera_wait and image == "snapshot" and \
                        not snapshot_ready:
                    path = await self._wait_for_snapshot(camera_wait, key)
                else:
                    path = await self._image(image, filename, snapshot,
                                             snapshot_ready, key)
            except Exception as e:
                # Pictures never block a notification: the text goes out
                logging.warning("[pushraker] %s: sent without its picture: "
                                "%s", key, i18n.in_english(e))
            # A camera picture that was asked for and failed: sent all the
            # same, with the print's render if it has one, the text saying
            # why
            body = with_camera_error(body, path)
            cbody = with_camera_error(cbody, path)
            attach = path or None
            run = self.eventloop.run_in_thread
            named = None
            try:
                if getattr(path, "why", "") and filename:
                    attach = await run(self._thumbnail, filename)
                named = await run(self._named_copy, attach, title, filename)
            except Exception as e:
                logging.warning("[pushraker] %s: sent without its picture: "
                                "%s", key, i18n.in_english(e))
                attach = None
            hist = self.history.start(rid, key, self._hist_label(rid, key),
                                      title, body, self._links(rid))
            self._hist_held(hist, held, title, body)
            if hist is not None:
                got = self._hist_received(rid, event)
                if got:
                    hist.data["received"] = got
                src = hist_source(event)
                if src:
                    hist.data["source"] = src
                # A coded fault's code, to copy (Mute error codes)
                fault = event.get("fault")
                if isinstance(fault, dict) and fault.get("code"):
                    hist.data["code"] = str(fault["code"])

            def drop() -> None:
                # Only the copy's own folder: never the original's (a
                # Moonraker thumbnail, the render cache)
                if named is not None and named not in (path, attach):
                    shutil.rmtree(os.path.dirname(named), ignore_errors=True)
                if path and image == "snapshot":
                    shutil.rmtree(os.path.dirname(path), ignore_errors=True)
                if snapshot_ready and snapshot and snapshot != path:
                    # Taken ahead, then the template chose another image
                    self._drop_picture(snapshot)
            # (from here on the tickets are the sending's own)
            given_to = functools.partial(
                self._as_sent, rid, sets.get("priority"), topic, swap, btns,
                mute, event)
            tickets = [t._replace(given=given_to) for t in tickets]
            going, tickets = self._send_off(rid, event["_at"], [
                (d, t, [(ctitle, cbody, named)], card)
                if card and self._takes_card(d) else
                (d, t, [(title, body, named)], None)
                for d, t in zip(dests, tickets)], hist, drop, lim), []
        finally:
            for t in tickets:
                await t.gate.done(t.ticket)
        return await going

    def _send_off(
        self, rid: str, at: float,
        sends: List[Tuple[Destination, Ticket,
                          List[Tuple[str, str, Optional[str]]],
                          Optional[Dict[str, Any]]]],
        hist: Optional[histmod.Entry], drop: Callable[[], None],
        lim: Optional[Tuple[str, float, float]] = None
    ) -> Awaitable[bool]:
        """The sending itself, the same for every notification: to each
        destination (it, its place in its line, its messages, its status
        card) by itself, so none waits for another. What it answers:
        _went_out. `at`: when the notification happened; drop(): removes
        its pictures (called more than once); lim: its "at most one
        every" (_limit_turn)."""
        got: "asyncio.Future[bool]" = \
            asyncio.get_running_loop().create_future()
        report: List[Dict[str, Any]] = []
        left = [len(sends)]
        limited = [0]       # destinations "at most one every" kept it from
        if lim is not None:
            sends = [(d, t._replace(limit=lim), msgs, card)
                     for d, t, msgs, card in sends]
        # A destination with a line already (it is down, or far behind):
        # the text alone, so the pictures of those that wait for it don't
        # pile up. The pictures go once the destinations that get them
        # are done
        most = [LINE_PICTURES if t.gate.failing else BURST_PICTURES
                for _d, t, _msgs, _card in sends]
        bare = [t.gate.ahead(t.ticket) >= n
                for (_d, t, _msgs, _card), n in zip(sends, most)]
        pictures = [sum(1 for (_d, _t, msgs, _c), b in zip(sends, bare)
                        if not b and any(m[2] for m in msgs))]

        async def one(d: Destination, t: Ticket,
                      msgs: List[Tuple[str, str, Optional[str]]],
                      card: Optional[Dict[str, Any]], bare: bool,
                      most: int) -> bool:
            # Its place in this destination's order is given up as soon
            # as this destination is done: one that is still retrying
            # elsewhere never holds it up
            pictured = not bare and any(m[2] for m in msgs)
            note = ""
            mine: List[Dict[str, Any]] = []
            if bare and any(m[2] for m in msgs):
                msgs = [(title, body, None) for title, body, _ in msgs]
                note = "Without its picture: %d or more notifications " \
                    "waiting for this destination" % most
            try:
                ok = await self._deliver(rid, d, t, msgs, mine, card, hist,
                                         **({"note": note} if note else {}))
                if ok and not got.done():
                    # The first destination has it: it counts as sent
                    # from now, not when the slowest one is through
                    got.set_result(True)
                    self._limit_done(lim, True)
                    self._mark_sent(rid, at, True)
                if not ok and any(x.get("cause") == LIMITED for x in mine):
                    limited[0] += 1
            finally:
                report.extend(mine)
                await t.gate.done(t.ticket)
                pictures[0] -= pictured
                if not pictures[0]:
                    drop()
            left[0] -= 1
            if left[0]:
                # In the history as far as it has got: another
                # destination may be tried for minutes yet
                await self._hist_finish(hist, False)
            return ok

        async def rest() -> bool:
            try:
                if getattr(self, "_closed", False):
                    # A printer removed, or Pushraker stopping, while this
                    # was put together: close() no longer stops it
                    return False
                if not pictures[0]:
                    drop()
                results = self._outcomes(
                    rid, [x[0] for x in sends], await asyncio.gather(
                        *(one(*x, b, n) for x, b, n in zip(sends, bare, most)),
                        return_exceptions=True))
                if not any(results):
                    self._limit_done(lim, False)
                if results.count(False) > limited[0]:
                    self._mark_sent(rid, at, False, any(results))
                self._console_report(report)
                await self._hist_finish(hist)
                return any(results)
            except asyncio.CancelledError:
                # Pushraker stopping: what is known goes in the history
                # (a few lines, written here: no thread outlives this)
                self.history.finish(hist, False)
                raise
            finally:
                drop()
                for x in sends:
                    await x[1].gate.done(x[1].ticket)
        return self._went_out(got, self._spawn(rest()))

    def _limit_turn(self, key: str, limit: int
                    ) -> Optional[Tuple[str, float, float]]:
        """"At most one every": None when one was sent within the limit
        (this one is dropped); else what _limit_done and the sending
        need. The limit counts from when one destination has a
        notification. While one is on its way and nobody has it yet, the
        next ones aren't dropped: they wait behind it in each line, and
        the first of them all that gets through is the one that is sent
        (_stale drops the others within the limit), so a destination that
        is down for a while doesn't lose every one."""
        # (monotonic: a clock set back would hold it for as long)
        now = time.monotonic()
        last = self._last_sent.get(key)
        if last is not None and now - last < limit * 60:
            logging.info("[pushraker] %s: not sent, sent %d s ago "
                         "(at most one every %d min)", key, int(now - last),
                         limit)
            return None
        return key, now, limit * 60.

    def _limit_done(self, lim: Optional[Tuple[str, float, float]],
                    sent: bool) -> None:
        """"At most one every": this one reached a destination (it counts),
        or nobody will get it (it doesn't: the next one is sent)."""
        if lim is not None and sent:
            key, mine, _limit = lim
            self._last_sent[key] = max(mine, self._last_sent.get(key, mine))

    @staticmethod
    async def _went_out(got: "asyncio.Future[bool]",
                        sending: "asyncio.Task[bool]") -> bool:
        """What a send answers: True once one destination has the
        notification, False once none will get it. The sending goes on by
        itself, so nobody who waits for a send waits for a destination that
        is slow or is tried again for minutes: the others get SEND_TOGETHER
        to be done as well (they nearly always are), no more."""
        await asyncio.wait({got, sending},
                           return_when=asyncio.FIRST_COMPLETED)
        if not sending.done():
            await asyncio.wait({sending}, timeout=SEND_TOGETHER)
        if sending.done():
            return bool(sending.result())
        return True

    def _row_priority(self, rid: str) -> str:
        """The priority a notification has in the settings ("": unknown)."""
        s = self.settings or {}
        rid = "progress" if rid == LIVE_ROW else rid
        if rid.startswith("macro_"):
            return rid[len("macro_"):]
        if rid.startswith("custom_"):
            return next((str(c.get("priority") or "")
                         for c in s.get("custom") or []
                         if cfgmod.custom_rid(c["name"]) == rid), "")
        row = (s.get("rows") or {}).get(cfgmod.OPTION_KEYS.get(rid, rid))
        return str((row or {}).get("priority") or "")

    def _dnd_at(self, event: Optional[Dict[str, Any]]) -> datetime.datetime:
        """When a notification happened, by the clock of the time zone
        the page and ETAs use (Do not disturb's times are in it)."""
        at = (event or {}).get("_at")
        return datetime.datetime.fromtimestamp(at, self.tz) if at \
            else self._local_now()

    def _dnd(self, rid: str, d: Destination, prio: Optional[str],
             event: Optional[Dict[str, Any]]) -> Tuple[str, str]:
        """What a destination's Do not disturb does with a notification
        at the moment it happened: ("", "") nothing; ("off", "") or
        ("faults", ""): not sent; ("lower", <priority>): sent at that
        priority. prio: the one its template set."""
        rules = next((x.get(cfgmod.DND_KEY)
                      for x in (self.settings or {}).get("destinations")
                      or [] if x.get("name") == d.name), "") \
            if d.name else ""
        if not rules:
            return "", ""
        now = cfgmod.dnd_now(rules, self._dnd_at(event))
        if now.get("off"):
            return "off", ""
        prio = prio or self._row_priority(rid)
        if now.get("faults"):
            # (Connection lost is a fault; Connection restored isn't)
            fault = cfgmod.dnd_fault(rid, prio) and not (
                rid == "reconnected"
                and (event or {}).get("kind") != "lost")
            if not fault:
                return "faults", ""
        if now.get("lower") and prio:
            low = cfgmod.dnd_lowered("email" if d.email else d.channel,
                                     prio)
            if low != prio:
                return "lower", low
        return "", ""

    def _dnd_holds(self, rid: str) -> List[bool]:
        """Each of a row's destinations: whether its Do not disturb
        would hold the row's notification back now."""
        return [self._dnd(rid, d, None, None)[0] in ("off", "faults")
                for d in (self.rows.get(rid) or ("", []))[1]]

    def _quiet_one(self, rid: str, own: List[Destination], i: int,
                   prio: Optional[str], topic: str,
                   swap: Optional[Tuple[str, str]],
                   buttons: Optional[List[Tuple[str, str, str]]],
                   event: Optional[Dict[str, Any]],
                   lower: Dict[str, List[Destination]]
                   ) -> Tuple[Optional[Destination], str]:
        """One of a row's destinations (own: the row's, as they are kept)
        after its Do not disturb: (the destination at a lowered priority,
        "") or (None, "off" or "faults": held back) or (None, ""):
        as it was. lower: the row at each lowered priority, made once."""
        d = own[i]
        what, low = self._dnd(rid, d, prio, event)
        if what == "lower":
            if low not in lower:
                lower[low] = self._at_priority(rid, own, low, topic, swap,
                                               buttons, MUTE_PAGE.get())
            moved = lower[low]
            # (its address at that priority; one that couldn't be made
            # goes as it was: never lost)
            if len(moved) == len(own) and (
                    moved[i] is not d or low == self._row_priority(rid)):
                return moved[i]._replace(
                    quiet="Do not disturb: priority "
                    f"{prio or self._row_priority(rid)} lowered to "
                    f"{low}"), ""
            return None, ""
        return None, what

    @staticmethod
    def _dnd_log(rid: str, d: Destination, what: str) -> None:
        logging.info("[pushraker] %s: not sent to %s, Do not disturb (%s)",
                     rid, d.name or d.channel, "disabled" if what == "off"
                     else "only faults and errors")

    def _quieted(self, rid: str, own: List[Destination],
                 dests: List[Destination], prio: Optional[str], topic: str,
                 swap: Optional[Tuple[str, str]],
                 buttons: Optional[List[Tuple[str, str, str]]],
                 event: Optional[Dict[str, Any]]
                 ) -> Tuple[List[Destination], Dict[int, str]]:
        """A row's destinations after each one's Do not disturb: those
        whose priority it lowers, at that priority; and those it holds
        back, by their place ("off" or "faults"). own: the row's, as
        they are kept; dests: as its template left them."""
        held: Dict[int, str] = {}
        out = list(dests)
        lower: Dict[str, List[Destination]] = {}
        for i in range(len(own)):
            moved, what = self._quiet_one(rid, own, i, prio, topic, swap,
                                          buttons, event, lower)
            if moved is not None:
                out[i] = moved
            elif what:
                held[i] = what
        return out, held

    @staticmethod
    def _hist_held(hist: Optional[histmod.Entry],
                   held: List[Tuple[Destination, str]], title: str,
                   body: str) -> None:
        """Notification history: the destinations a notification wasn't
        sent to because of their Do not disturb (held: "off", the
        destination disabled then, or "faults", only faults and errors)."""
        if hist is None:
            return
        for d, what in held:
            hist.add({
                "dest": d.name or d.channel, "name": d.name or "",
                "type": "email" if d.email else d.channel,
                "title": title, "body": body, "picture": "", "card": None,
                "ok": False, "held": what, "tries": 0,
                "cause": "Do not disturb", "at": time.time(), "log": [[
                    time.time(), "Not sent: Do not disturb ("
                    + ("destination disabled" if what == "off"
                       else "only faults and errors") + ")"]]})

    # ---- repeated until dealt with ---------------------------------------
    # One at a time for a printer: a pause and the fault behind it, or two
    # notifications about one pause, are never two series.

    def _remind_every(self, key: str) -> float:
        """Seconds between the notification's repeats, 0: not repeated.
        "At most one every" holds for them too."""
        if key not in self.rows:
            return 0.
        t = self._template(key)
        every = cfgmod.clean_remind(t.get("remind")) or 0
        return 60. * max(every, cfgmod.clean_limit(t.get("limit")) or 0) \
            if every else 0.

    def _remind_begin(self, key: str, title: str, body: Text, filename: str,
                      event: Optional[Dict[str, Any]]) -> None:
        """A notification about something that waits for a person: repeated
        from now on, if it is set to (it can be turned on meanwhile)."""
        if key not in cfgmod.REMIND_KEYS:
            return
        event = dict(event or {})
        about = self._remind_about(key, event)
        if not about:
            return
        now = time.monotonic()
        since, n, was = now, 0, self._remind
        ago = event.get("ended_ago")
        if isinstance(ago, (int, float)):
            since -= float(ago)
        if was is not None:
            # One that isn't repeated never ends one that is (an error, then
            # the pause it causes): that ends by itself
            if self._remind_every(was["key"]) and not self._remind_every(key):
                return
            if was["about"] == about == "pause" and \
                    was["print"] == self._print_id():
                since, n = was["since"], was["n"]   # told of twice
        self._remind_go({
            "key": key, "about": about, "since": since, "last": now, "n": n,
            "title": title, "body": built(body), "filename": filename,
            "event": event, "every": self._remind_every(key),
            "file": str(self._status["print_stats"].get("filename") or ""),
            "print": self._print_id(), "place": None, "seen": now})

    def _remind_go(self, c: Dict[str, Any]) -> None:
        c.setdefault("due", c["last"] + c["every"])
        self._remind = c
        self._remind_keep()
        self._spawn(self._remind_run(c))

    def _remind_about(self, key: str, event: Dict[str, Any]) -> str:
        """What has to be over before the notification is dealt with:
        "pause", "error" (the print failed), "shutdown", "fault" (one the
        printer still reports); "" when that couldn't be told."""
        if key == "shutdown":
            return "shutdown"
        kind = event.get("kind")
        if key == "paused" or kind == "paused":
            return "pause"
        if kind == "error" and not event.get("mmu"):
            return "error"
        state = self._ps_state()
        if state == "paused" or self._remind is not None and \
                self._remind["about"] == "pause":
            return "pause"
        if state == "error":
            return "error"
        return "fault" if self._fault_there(event) else ""

    def _fault_there(self, event: Dict[str, Any]) -> bool:
        """The printer (or its MMU) still reports this fault."""
        if event.get("mmu"):
            return any(name == event["mmu"] and str(err.get("message") or "")
                       == event.get("message")
                       for name, err in self._mmu_errors())
        try:
            return bool(self.printer.fault_there(
                event.get("fault") or {}, self._status))
        except Exception:
            return False

    def _remind_on(self, c: Dict[str, Any], got: Dict[str, Any],
                   asked: bool = True) -> Optional[bool]:
        """Whether it still waits, by the printer's status; None when that
        can't be told now (it can't be reached, or was only just)."""
        ps = got.get("print_stats") or {}
        place = [(got.get("virtual_sdcard") or {}).get("file_position"),
                 (ps.get("info") or {}).get("current_layer")]
        state = compat.klippy_state(self.server)
        if state not in ("ready", "shutdown", ""):
            return None
        if c["about"] == "shutdown":
            return state == "shutdown" if state else None
        if state == "shutdown":
            return False                    # (which has its own)
        if not ps.get("state") or not self.printer.objects:
            return None
        if c["about"] == "fault":
            return self._fault_there(c["event"])
        if c["print"] != self._print_id():
            return False                    # (another print's)
        # (the same pause: the print is where it was)
        if c["place"] is None and asked:
            c["place"] = place
            self._remind_keep()
        return ps["state"] == {"pause": "paused"}.get(
            c["about"], c["about"]) and c["place"] in (None, place) and \
            str(ps.get("filename") or "") == c["file"]

    async def _remind_run(self, c: Dict[str, Any]) -> None:
        while self._remind is c:
            await asyncio.sleep(REMIND_POLL)
            if self._remind is not c:
                return
            if not self._ready_once and not self.rows:
                # (Pushraker just started: the settings aren't read yet,
                # and no setting read isn't "not repeated")
                continue
            now = time.monotonic()
            on = self._remind_on(c, self._status, False)
            if on is False or on and (c["place"] is None or
                                      c["every"] and now >= c["due"]):
                # (asked, before anything is sent or given up)
                on = self._remind_on(c, await self._query({
                    "print_stats": ["state", "filename", "info"],
                    "virtual_sdcard": ["file_position"]}))
                if self._remind is not c:
                    return
            if on is None and now - c["seen"] < REMIND_LOST:
                continue
            if not on:
                self._remind_over()
                return
            c["seen"] = now
            every = self._remind_every(c["key"])
            if every != c["every"]:
                # Set (or turned on) meanwhile: from now on
                c["due"] = now + every if not c["every"] else max(
                    c["last"] + every, now + REMIND_RESTART)
                c["every"] = every
                self._remind_keep()
            if not every or now < c["due"]:
                continue
            held = self._dnd_holds(c["key"])
            if self._muted(c["key"], c["event"]) or held and (
                    all(held) or any(held) and c["n"] + 1 >= REMIND_MOST):
                # Nobody would get it now (Do not disturb, Mute this
                # print): it isn't one of the REMIND_MOST, and goes out
                # when somebody can, saying how long it has waited. The
                # last one waits for every destination, so that one held
                # back all night still hears of it
                c["due"] = now + min(every, REMIND_HELD)
                continue
            c["n"] += 1
            c["last"], c["due"] = now, now + every
            # (kept first: a restart while it is sent doesn't send it twice)
            self._remind_keep()
            REMINDER.set((c, c["n"]))
            event = dict(c["event"], repeat={
                "number": c["n"], "last": c["n"] >= REMIND_MOST,
                "waiting": tp.Duration(now - c["since"])})
            await self._send(
                c["key"], c["title"], c["body"], filename=c["filename"],
                event=event, append=self._remind_line(c, event), again=True)
            if self._remind is c and c["n"] >= REMIND_MOST:
                # (_remind_wanted: a destination that is tried again
                # still gets this last one)
                c["ended"] = True
                self._remind_over()
            elif time.monotonic() > c["due"]:
                # (it took that long: no internet)
                c["due"] = time.monotonic() + every

    def _remind_line(self, c: Dict[str, Any], event: Dict[str, Any]) -> str:
        """How long it has waited, under the text (unless that says it, by
        event.repeat), and that this was the last one."""
        t = self._template(c["key"])
        if any(root == "event" and path[:1] == ["repeat"]
               for f in ("title", "contents")
               for root, path in jj.chains(str(t.get(f) or ""))):
            return ""
        line = i18n.t({"pause": "srv.cmp.remind.paused",
                       "shutdown": "srv.cmp.remind.shutdown"}.get(
                           c["about"], "srv.cmp.remind.error"),
                      time=format_duration(event["repeat"]["waiting"]))
        return line + (" " + i18n.t("srv.cmp.remind.last")
                       if event["repeat"]["last"] else "")

    async def _remind_wanted(self, c: Dict[str, Any], n: int) -> bool:
        """Whether repeat `n` that waited for its turn or another attempt
        is still to be sent: not one that was dealt with, or that a newer
        repeat has overtaken. The last repeat ends the repeating before
        every destination has it: it is still wanted while the printer
        waits as it did (asked, as _remind_run does before it gives
        up)."""
        if c is self._remind:
            return n == c["n"]
        if not c.get("ended") or n != c["n"] or self._remind is not None:
            return False
        on = self._remind_on(c, self._status, False)
        if on is False:
            on = self._remind_on(c, await self._query({
                "print_stats": ["state", "filename", "info"],
                "virtual_sdcard": ["file_position"]}), False)
        return on is not False

    def _remind_unwanted(self, key: str) -> None:
        """Its template didn't want it sent: nothing to repeat."""
        if self._remind is not None and self._remind["key"] == key and \
                not self._remind["n"]:
            self._remind_over()

    def _remind_over(self) -> None:
        self._remind = None
        self._remind_keep()

    def _remind_keep(self) -> None:
        """For a restart of Pushraker, only while it is repeated."""
        c, kept = self._remind, None
        if c is not None and c["every"]:
            wall = time.time() - time.monotonic()
            kept = dict(c, since=c["since"] + wall, last=c["last"] + wall)
            try:
                kept = json.loads(json.dumps(kept))
            except (TypeError, ValueError):
                kept = None
        if kept or self._remind_kept:
            self._low_load()
            self._remind_kept = kept
            self._low_save()

    def remind_restore(self) -> None:
        """What was repeated when Pushraker stopped: carried on with, if it
        still waits, and never several at once."""
        self._low_load()
        kept, wall = self._remind_kept, time.time() - time.monotonic()
        if kept is None or self._remind is not None:
            return
        try:
            now = time.monotonic()
            c = {k: kept[k] for k in (
                "key", "about", "n", "title", "body", "filename", "event",
                "every", "file", "print", "place")}
            c.update(since=min(now, float(kept["since"]) - wall),
                     last=min(now, float(kept["last"]) - wall), seen=now)
            c["due"] = max(c["last"] + float(c["every"]),
                           now + REMIND_RESTART)
            ago = (c["event"] or {}).get("ended_ago") \
                if isinstance(c["event"], dict) else None
            if isinstance(ago, (int, float)):
                # (kept as a number: "12m" again, not "720.0")
                c["event"]["ended_ago"] = tp.Duration(ago)
            if c["key"] not in cfgmod.REMIND_KEYS or \
                    now - c["last"] > REMIND_LOST:
                raise ValueError("too old")
        except (KeyError, TypeError, ValueError):
            self._remind_over()
            return
        self._remind_go(c)

    @staticmethod
    def _picked(dests: List[Destination],
                sets: Dict[str, str]) -> Optional[List[Destination]]:
        """What {% set destinations = [...] %} / {% set skip = [...] %}
        leave (by name, any case); None: neither was set. {% set send =
        false %}: none."""
        if sets.get("send") == "false":
            return []
        if "destinations" not in sets and "skip" not in sets:
            return None
        def names(key: str) -> Set[str]:
            return {n.casefold() for n in sets.get(key, "").split("\n")
                    if n}
        only, skip = names("destinations"), names("skip")
        return [d for d in dests
                if ("destinations" not in sets or d.name.casefold() in only)
                and d.name.casefold() not in skip]

    def _error_swap(self, rid: str, event: Dict[str, Any]
                    ) -> Optional[Tuple[str, str]]:
        """(error list, the fault's own page) when the printer has a page
        for this fault's code."""
        index = self.error_index_url
        fault = event.get("fault")
        if rid not in FAULT_ROWS or not index or not isinstance(fault, dict):
            return None
        page_of = getattr(getattr(self, "printer", None), "error_page", None)
        try:
            page = page_of(str(fault.get("code") or "")) if page_of else ""
        except Exception:
            page = ""
        return (index, page) if page and page != index else None

    def _set_buttons(self, rid: str, sets: Dict[str, str]
                     ) -> Optional[List[Tuple[str, str, str]]]:
        """The (kind, title, url) of a notification's buttons where its
        template set one, over the editor's choice (None: it set none);
        kept for the links in the text (_links)."""
        picks = {i: sets[name] for i, name in enumerate(SET_BUTTONS)
                 if sets.get(name)}
        items = None
        if picks:
            items = [x for x in cfgmod.button_slots(
                self.settings or {}, rid, self.env, picks) if x]
        NOTE_BUTTONS.set(None if items is None else (rid, items))
        return items

    def _at_priority(self, rid: str, dests: List[Destination],
                     prio: Optional[str] = None,
                     topic: str = "",
                     swap: Optional[Tuple[str, str]] = None,
                     buttons: Optional[List[Tuple[str, str, str]]] = None,
                     mute: Optional[Tuple[str, str]] = None
                     ) -> List[Destination]:
        """The push destinations of a row at the priority and topic a
        template or the editor set, with the buttons a template set
        (email and the webhook have none of them in their address).
        A topic the service doesn't have is left out."""
        base = self.priority_urls.get(rid)
        url = None
        if prio:
            url = self.priority_urls.get(
                f"macro_{prio}" if rid.startswith("macro_")
                else f"{rid}@{prio}")
        url = url or base
        if not url:
            return dests
        # One address a push destination, in their order
        urls = url.split("\n")
        if buttons is not None:
            urls = [cfgmod.with_buttons(u, buttons) for u in urls]
        # A fault's own page in place of the error list, and the Mute
        # this print page with the running print's key (the button's
        # address as written, and percent-encoded in a query)
        for old, new in (x for x in (swap, mute) if x):
            urls = [cfgmod.swap_address(u, old, new) for u in urls]
        if topic:
            moved = [cfgmod.with_topic(u, topic) for u in urls]
            if None in moved:
                logging.info("[pushraker] %s: topic %r isn't one every "
                             "service takes; those send to their own", rid,
                             topic)
            urls = [m or u for m, u in zip(moved, urls)]
        if "\n".join(urls) == base:
            return dests
        # (the row's own: a Pushraker error that leaves out the
        # destination that failed has fewer, each still with its address)
        whole = [d for d in (self.rows.get(rid) or ("", []))[1]
                 if not d.email and d.channel != "webhook"]
        push = [d for d in dests if not d.email and d.channel != "webhook"]
        if len(urls) != len(whole) or not all(
                any(d is w for w in whole) for d in push):
            whole = push
        if len(urls) != len(whole):
            return dests
        swap: Dict[int, Destination] = {}
        for d, u in zip(whole, urls):
            if not any(d is x for x in push):
                continue
            ap = apprise.Apprise()
            if not ap.add(u):
                continue
            answers.limit(ap)
            for srv in ap:
                srv.socket_read_timeout = max(srv.socket_read_timeout,
                                              SEND_READ_TIMEOUT)
                srv.socket_connect_timeout = max(
                    srv.socket_connect_timeout, SEND_CONNECT_TIMEOUT)
            swap[id(d)] = Destination(d.channel, ap, d.email, d.name, u)
        return [swap.get(id(d), d) for d in dests]

    @staticmethod
    def _outcomes(rid: str, dests: List[Destination],
                  results: List[Any]) -> List[bool]:
        """gather(return_exceptions=True) hands back exception objects,
        which are truthy: a delivery that crashed is logged and counts as
        failed, not sent."""
        out = []
        for d, r in zip(dests, results):
            if isinstance(r, BaseException):
                logging.error("[pushraker] %s (%s): send crashed: "
                              "%r", rid, d.channel, r, exc_info=r)
                out.append(False)
            else:
                out.append(bool(r))
        return out

    def _image_name(self, title: str, filename: str, ext: str) -> str:
        """File name for a notification's picture, so saved or exported
        images say what they were: time, printer, notification, file, e.g.
        2026-10-22_17-05-03_U1-martha_50pct_Benchy.jpg. Letters, digits,
        . _ - only (it is also the email's inline image reference)."""
        now = datetime.datetime.now(self._zone()) if self._zone() \
            else \
            datetime.datetime.now()
        # The notification as its title says it, without the emoji and the
        # printer's name ("⏳ U1-martha 50%" -> "50%")
        event = title.split(" ", 1)[1] if " " in title else title
        if event.startswith(self.name + " "):
            event = event[len(self.name) + 1:]
        event = event.replace("%", "pct")

        def clean(text: str, cap: int) -> str:
            text = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")
            return text[:cap].rstrip("-.")
        parts = [now.strftime("%Y-%m-%d_%H-%M-%S"), clean(self.name, 32),
                 clean(event, 48), clean(shown(filename), 64)]
        return "_".join(p for p in parts if p) + ext

    def _named_copy(
        self, path: Optional[str], title: str, filename: str = ""
    ) -> Optional[str]:
        """A copy of the picture under its descriptive name, in its own
        temporary folder (the original may be a Moonraker thumbnail, or
        shared with another notification). The original on failure."""
        if path is None:
            return None
        try:
            name = self._image_name(title, filename or self._job_filename,
                                    os.path.splitext(path)[1] or ".jpg")
            tmpdir = tempfile.mkdtemp(prefix="pushraker_")
            dest = os.path.join(tmpdir, name)
            shutil.copyfile(path, dest)
            return dest
        except Exception as e:
            logging.warning("[pushraker] image name: %s", i18n.in_english(e))
            return path

    def _reserve(self, channel: str, rid: str,
                 dest: Optional[Destination] = None) -> Ticket:
        """Place in a destination's send order, taken when the
        notification happens. One line for each destination: one that is
        down holds up only its own notifications."""
        gate = self._gates.setdefault(channel, ChannelGate())
        place = gate.ticket(rid in URGENT_ROWS)
        if gate.crowded(LINE_MOST):
            self._spawn(gate.wake())
        ident = next((str(d.get("id") or "") for d in
                      (self.settings or {}).get("destinations") or []
                      if d.get("name") == dest.name), "") if dest else ""
        return Ticket(gate, place, time.monotonic(), dest=dest, ident=ident)

    def _dest_now(self, rid: str, t: Ticket,
                  dest: Destination) -> Optional[Destination]:
        """Where a notification that waited (for its turn, for another
        attempt) goes, as the settings are now: `dest` while its
        destination's address is what it was; the new address once it was
        changed (corrected, another topic), under a new name too; None
        when the notification no longer goes there (the destination
        removed or disabled, the notification unticked). A new address is
        the row's own (Ticket.given gives it what this notification
        has)."""
        was = t.dest
        if was is None:
            return dest
        name = was.name
        if t.ident:
            names = {str(d.get("id") or ""): str(d.get("name") or "")
                     for d in (self.settings or {}).get("destinations") or []}
            if t.ident not in names:
                return None
            name = names[t.ident]
        now = [d for d in (self.rows.get(rid) or ("", []))[1]
               if d.name == name and d.email == was.email]
        if not now:
            return None
        if any(d.url == was.url if was.url else d.ap is was.ap for d in now):
            return dest
        return now[0]

    def _as_sent(self, rid: str, prio: Optional[str], topic: str,
                 swap: Optional[Tuple[str, str]],
                 buttons: Optional[List[Tuple[str, str, str]]],
                 mute: Optional[Tuple[str, str]],
                 event: Dict[str, Any], dest: Destination) -> Destination:
        """One of the row's destinations as they are now (_dest_now), with
        what its template set, its own Mute this print link and its Do not
        disturb, as when the notification was put together."""
        own = (self.rows.get(rid) or ("", []))[1]
        at = next((i for i, d in enumerate(own) if d is dest), None)
        if at is None:
            return dest
        base = getattr(self.env, "mute_url", "") if self.env else ""
        if mute is not None:
            # (this print's key, at the page's address as it is now)
            mute = (base, base + mute[1][len(mute[0]):]) if base else None
        moved = own
        if prio or topic or swap or mute or buttons is not None:
            moved = self._at_priority(rid, own, prio, topic, swap, buttons,
                                      mute)
        token = MUTE_PAGE.set(mute)
        try:
            return self._quieted(rid, own, moved, prio, topic, swap,
                                 buttons, event)[0][at]
        finally:
            MUTE_PAGE.reset(token)

    def _prepare(
        self, rid: str, dest: Destination, title: str, body: str,
        path: Optional[str], card: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str, Dict[str, str]]:
        """Title, text and (email) headers for one destination: the same for
        every kind of notification. Email: HTML card and thread headers;
        Telegram: escaped HTML and named links; Discord: escaped Markdown and
        links."""
        if dest.email:
            return self._email_prepare(rid, title, body, path, card)
        body = self._fit_body(dest.channel, body)
        if dest.channel == "telegram":
            title, body = self._telegram_prepare(rid, title, body)
        elif dest.channel == "gotify":
            body = self._gotify_markdown(body.strip() or title)
            body, rest = self._update_changes(
                rid, body, self._md_escape,
                lambda t, u: f"[{self._md_escape(t)}]({u})")
            links = " · ".join(f"[{self._md_escape(t)}]({u})"
                               for t, u in self._links(rid, False) + rest)
            if links:
                body += "\n\n" + links
        elif dest.channel == "discord" and discord is not None:
            body = discord.escape(body.strip() or title)
            body, rest = self._update_changes(rid, body, discord.escape,
                                              discord.link)
            links = " · ".join(discord.link(t, u)
                               for t, u in self._links(rid, False) + rest)
            if links:
                body += "\n\n" + links
        elif dest.channel in services.TEXT_LINKS:
            esc = services.escape_for(dest.channel)
            body, rest = self._update_changes(
                rid, esc(body.strip() or title), esc,
                services.link_for(dest.channel))
            body = services.with_links(dest.channel, body,
                                       self._links(rid, False) + rest)
        return title, body, {}

    def _fit_body(self, channel: str, body: str) -> str:
        """Cut a body (with its data) to the service's limit, leaving room
        for the links some services get in the text."""
        limit = BODY_LIMITS.get(channel)
        if limit is None or self._fits(channel, body):
            return body
        chars, n = limit
        room = max(64, n - 200)
        if chars:
            return body[:room - 1].rstrip() + "…"
        return body.encode()[:room - 3].decode("utf-8", "ignore").rstrip() + "…"

    @staticmethod
    def _md_escape(text: str) -> str:
        return re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", text)

    def _gotify_markdown(self, text: str) -> str:
        """Gotify shows Markdown: escape it, and keep line breaks (a single
        newline is a space in Markdown)."""
        return "\n\n".join(
            "  \n".join(self._md_escape(line) for line in para.split("\n"))
            for para in text.split("\n\n"))

    def _email_prepare(
        self, rid: str, title: str, body: str, path: Optional[str] = None,
        card: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, str, Dict[str, str]]:
        """Emails about one print go in one thread: the same subject
        (printer and file name; the notification's title moves into the
        email) and References to the same thread id. Others keep their
        title as subject. Sent as an HTML card (email_html)
        with the image inline. The headers are set right before each attempt
        (the channel sends one at a time)."""
        thread = self._thread_for(rid)
        errors = thread is None and rid == "pushraker_error"
        if thread is None:
            # Not about a print: the printer's one general thread.
            # Pushraker's errors: a thread of their own, under their
            # own subject (not every one is a printer's)
            # One thread for all of them, whichever printer's
            thread = {"id": "errors.pushraker" if errors else
                      "general." + hashlib.sha1(self.name.encode(
                          "utf-8", "replace")).hexdigest()[:12],
                      "file": ""}
        headers: Dict[str, str] = {}
        # Gmail hides text a thread already showed ("•••"), so a repeated
        # notification (same fault twice) would look empty: the time at the
        # top and bottom keeps every email distinct.
        now = datetime.datetime.now(self._zone()) if self._zone() \
            else \
            datetime.datetime.now()
        subject = title
        if thread is not None:
            subject = f"{self.name}: {shown(thread['file'])}" \
                if thread["file"] else str(self.name)
            if errors:
                subject = "Pushraker error"
            ref = f"<{thread['id']}@push-notifications.u1>"
            headers = {"In-Reply-To": ref, "References": ref}
        text = body.strip() or title
        if card and card.get("file"):
            # The card shows the file: not in the text as well
            names = {str(card["file"]), str(card["file"]).rsplit("/", 1)[-1]}
            text = "\n".join(ln for ln in text.split("\n")
                             if ln.strip() not in names).strip("\n") or title
        if email_html is not None:
            page = email_html.render(
                title, text, self._links(rid), NOTIFY_TYPES.get(rid, "info"),
                os.path.basename(path) if path else None, now, self.name,
                card=card)
            return subject, page, headers
        body = self._lines(text, "", *(f"{t}: {u}" for t, u in
                                       self._links(rid)))
        if thread is not None:
            body = self._lines(f"{title} · {now:%H:%M}", "", body, "",
                               f"Sent {now:%Y-%m-%d %H:%M:%S}")
        return subject, body, headers

    def _thread_for(self, rid: str) -> Optional[Dict[str, str]]:
        self._low_load()          # restores the thread after a restart
        th = self._thread
        if th is None:
            return None
        # Never a print's: Pushraker's own (its errors, its updates) and
        # the filament dryers'
        if rid in cfgmod.UNIVERSAL_ROWS or rid.startswith("dryer"):
            return None
        # The print's thread: everything from Print started to Print
        # complete or cancelled (loads, runouts, incoming webhooks and
        # errors too), and what names it afterwards (Bed cooled)
        if self._job_active or rid in THREAD_END_ROWS:
            return th
        if rid == "power_loss":
            return th if self._pl_file and \
                self._pl_file == os.path.basename(th["file"]) else None
        # The error that ended it can come a moment after it stopped
        if rid in cfgmod.ERROR_ROWS and (
                time.monotonic() - self._job_ended < THREAD_FAULT_WINDOW):
            return th
        return None

    def _thread_start(self, filename: str, recovered: bool) -> None:
        self._low_load()
        if recovered and self._thread and self._thread["file"] == filename:
            return              # power-loss recovery: same thread
        self._thread = {"id": f"{int(time.time())}.{os.getpid()}."
                              f"{abs(hash(filename)) % 100000}",
                        "file": filename}
        self._low_save()

    def _telegram_prepare(
        self, rid: str, title: str, body: str
    ) -> Tuple[str, str]:
        """Telegram is sent as HTML: the text is escaped, and the links
        are added as named links. Apprise joins blank lines in HTML, so a
        blank line is kept as a line with a space."""
        def esc(t: str) -> str:
            return html.escape(t, quote=False)
        def a(t: str, u: str) -> str:
            return f'<a href="{html.escape(u)}">{esc(t)}</a>'
        text = esc(body.strip() or title)
        text, rest = self._update_changes(rid, text, esc, a)
        links = " · ".join(a(t, u) for t, u in self._links(rid, False)
                           + rest)
        if links:
            text += "\n\n" + links
        return esc(title), text.replace("\n\n", "\n \n")

    def _update_changes(
        self, rid: str, text: str, esc: Callable[[str], str],
        link: Callable[[str, str], str]
    ) -> Tuple[str, List[Tuple[str, str]]]:
        """Software updates, where the text has links: each entry's
        "(+3 commits)" (or its version text, with no commit count) links
        what the update changes. `text` is already escaped with `esc`;
        `link(label, url)` makes a link. Returns the text and the
        (name, url) of the entries whose line wasn't found (a custom
        template), for the links at the end."""
        rest: List[Tuple[str, str]] = []
        if rid != "updates":
            # (another notification sent while Software updates is on
            # its way: not its links)
            return text, rest
        for u in self._update_links:
            url = str(u.get("url") or "")
            if not url:
                continue
            shown_text = str(u.get("text") or "")
            m = re.search(r"\(\+\d+ commits?\)$", shown_text)
            head, part = (shown_text[:m.start()], m.group(0)) if m \
                else ("", shown_text)
            line = re.compile(r"(?m)^" + re.escape(
                esc(f"{u['name']}: {shown_text}")) + r"(?=[ \t]*$)")
            new = esc(f"{u['name']}: {head}") + link(part, url)
            text, n = line.subn(lambda _m: new, text, count=1)
            if not n:
                rest.append((f"{u['name']} changes", url))
        return text, rest

    def _links(self, rid: str, changes: bool = True
               ) -> List[Tuple[str, str]]:
        """(name, url) of the links added to emails and Telegram. changes:
        with the software updates' links (those in the text don't need
        them)."""
        out: List[Tuple[str, str]] = []
        now = NOTE_BUTTONS.get()
        own = self.settings or {}
        if now and now[0] == rid:
            # (its template set them)
            out = [(t, u) for _, t, u in now[1]]
        elif own.get("buttons") and any(cfgmod.note_buttons(
                own, cfgmod.OPTION_KEYS.get(rid, rid))):
            # The notification's own choice, in its editor
            out = [(t, u) for _, t, u in cfgmod.button_items(
                own, rid, self.env)]
        elif isinstance(self.buttons, dict):
            out = [(str(b[1]), str(b[2])) for b in
                   self.buttons.get("slots") or [] if len(b) >= 3]
            f = self.buttons.get("fault")
            if rid in FAULT_ROWS and f and len(f) >= 3 \
                    and f[2] not in (u for _, u in out):
                # After the others, or in place of the third
                out = out[:2] + [(str(f[1]), str(f[2]))]
        else:
            if self.web_ui_url:
                out.append((self.web_ui_label
                            or i18n.t("srv.set.title.ui"), self.web_ui_url))
            if self.camera_url:
                out.append((i18n.t("srv.set.title.camera"),
                            self.camera_url))
            if rid in FAULT_ROWS and self.error_index_url:
                out.append((i18n.t("srv.set.title.error"),
                            self.error_index_url))
        swap = ERROR_PAGE.get()
        if swap and rid in FAULT_ROWS:
            out = [(t, swap[1] if u == swap[0] else u) for t, u in out]
        mute = MUTE_PAGE.get()
        if mute:
            out = [(t, mute[1] if u == mute[0] else u) for t, u in out]
        if rid == "updates" and changes:
            # What each update changes (on GitHub), as Mainsail links it
            out.extend((i18n.t("srv.cmp.updates.changes", name=u["name"]),
                        u["url"])
                       for u in self._update_links if u.get("url"))
        return out

    @staticmethod
    def _drop_picture(path: Optional[str]) -> None:
        """A picture taken or saved ahead for a notification that then
        isn't sent with it: its folder removed (they're only ever in a
        pushraker_ folder of their own in the temp folder, often the
        printer's memory)."""
        folder = os.path.dirname(str(path)) if path else ""
        if os.path.basename(folder).startswith("pushraker_"):
            shutil.rmtree(folder, ignore_errors=True)

    async def _image(
        self, image: str, filename: str, snapshot: Optional[str],
        snapshot_ready: bool, key: str = ""
    ) -> Optional[str]:
        if image == "snapshot":
            return snapshot if snapshot_ready else \
                await self._fetch_snapshot(key=key)
        if image == "render" and filename:
            return await self.eventloop.run_in_thread(self._thumbnail,
                                                      filename)
        return None

    async def _deliver(
        self, rid: str, dest: Destination, t: Ticket,
        msgs: List[Tuple[str, str, Optional[str]]],
        report: Optional[List[Dict[str, Any]]] = None,
        card: Optional[Dict[str, Any]] = None,
        hist: Optional[histmod.Entry] = None,
        note: str = ""
    ) -> bool:
        """Send one or more messages (title, text, image) to one
        destination, in its channel's turn. Doesn't remove the images
        (shared by destinations). Each outcome goes in `report`, for the
        console, and in `hist` (Notification history). `card`: the status
        card (Discord, email). `note`: first in its history's log."""
        ok = True
        # Email draws the card into its page; Discord adds it to the embed
        # (carried to discord.py by each attempt)
        email_card = card if dest.email else None
        card = card if not dest.email and dest.channel == "discord" \
            and discord is not None else None
        for shown_title, body, path in msgs:
            said = body     # for Notification history: the text, not email's page
            title, body, headers = self._prepare(rid, dest, shown_title,
                                                 body, path, email_card)
            result: Dict[str, Any] = dict(title=shown_title,
                                          channel=dest.channel)
            if note:
                result["log"] = [[time.time(), note]]
            try:
                ok = await self._attempts(rid, dest, t, title, body, headers,
                                          path, result, card) and ok
            except Exception as e:
                # Reported on the console as a failure too (the caller
                # logs it with its traceback)
                result.update(ok=False, cause=f"error: {type(e).__name__}",
                              attempts=result.get("attempts")
                              or 1 + len(SEND_RETRY_DELAYS))
                if report is not None:
                    report.append(result)
                raise
            finally:
                if hist is not None:
                    await self._hist_add(hist, dest, shown_title,
                                         said if dest.email else body, path,
                                         email_card or card, result)
            if report is not None:
                report.append(result)
        return ok

    async def _hist_add(self, hist: histmod.Entry, dest: Destination,
                        title: str, body: str, path: Optional[str],
                        card: Optional[Dict[str, Any]],
                        result: Dict[str, Any]) -> None:
        """One destination's send, for Notification history: what it got
        (its picture only if it went with it) and how the send went."""
        try:
            pic = ""
            if path and result.get("picture"):
                pic = await self.eventloop.run_in_thread(hist.picture, path)
            hist.add({
                "dest": dest.name or dest.channel, "name": dest.name or "",
                "type": "email" if dest.email else dest.channel,
                "title": title, "body": body, "picture": pic,
                "card": card if card is not None else None,
                "ok": bool(result.get("ok")),
                "tries": int(result.get("attempts") or 1),
                "cause": str(result.get("cause") or "") if not
                result.get("ok") else "",
                "at": time.time(),
                "log": ([[time.time(), dest.quiet]] if dest.quiet else [])
                + list(result.get("log") or [])})
        except Exception as e:
            logging.warning("[pushraker] notification history: %s",
                            i18n.in_english(e))

    @staticmethod
    def _hist_received(rid: str, event: Dict[str, Any]
                       ) -> Optional[Dict[str, Any]]:
        """For Notification history: what Pushraker received to send, from
        G-code or an incoming webhook (an external notification, or a
        custom one called by name, with its values)."""
        src = event.get("source")
        if not src:
            return None
        frm = f"Incoming webhook: {src}" if event.get("webhook") \
            else "G-code"
        if rid.startswith("macro_"):
            return {"from": frm, "title": event.get("title") or "",
                    "message": event.get("message") or "",
                    "priority": event.get("priority") or ""}
        values = {k: v for k, v in event.items() if k not in (
            "name", "trigger", "source", "webhook") and not k.startswith("_")}
        return {"from": frm, "values": values}

    def _hist_label(self, rid: str, key: str) -> str:
        """The notification's name on the page, for the history."""
        if rid.startswith("custom_"):
            return rid[len("custom_"):]
        if rid.startswith("macro_"):
            return HIST_LABELS.get("macro", "Incoming notification")
        if rid.startswith("progress_"):
            return HIST_LABELS.get("progress", "Progress")
        return HIST_LABELS.get(key, HIST_LABELS.get(rid, rid))

    async def _hist_finish(self, hist: Optional[histmod.Entry],
                           done: bool = True) -> None:
        if hist is None:
            return
        try:
            await self.eventloop.run_in_thread(self.history.finish, hist,
                                               done)
        except Exception as e:
            logging.warning("[pushraker] notification history: %s",
                            i18n.in_english(e))

    @staticmethod
    def _takes_picture(channel: str, ap: Any) -> bool:
        """Whether a destination can carry a picture at all: Gotify's and
        Bark's messages can't, and an "Other" service that Apprise says
        can't isn't tried with one."""
        if channel in ("gotify", "gotifys", "bark"):
            return False
        return channel != services.OTHER or any(
            getattr(srv, "attachment_support", True) for srv in ap)

    @staticmethod
    def _takes_card(dest: Destination) -> bool:
        """Discord and email show the status card; the others have no
        room for it."""
        return bool(dest.email) or dest.channel == "discord"

    def _card_on(self, key: str, sets: Dict[str, str]) -> bool:
        """The status card for this notification: its setting (on unless
        turned off), or what its template set."""
        if sets.get("card") in ("true", "false"):
            return sets["card"] == "true"
        return bool(self._template(key).get("card", True))

    async def _status_card(self, rid: str) -> Optional[Dict[str, Any]]:
        """The printer's state for the status card (Discord:
        discord.card_embed; email: email_html); None when it can't be
        read. A notification that means a state Klipper may not show yet
        (complete, cancelled, paused, an error) sets it."""
        try:
            ps = self._status["print_stats"]
            state = CARD_ROW_STATE.get(rid) or str(ps.get("state") or "")
            ext = str(self._status["toolhead"].get("extruder")
                      or "extruder")
            got = await self._query({ext: ["temperature", "target"],
                                     "heater_bed": ["temperature",
                                                    "target"]})
            card: Dict[str, Any] = {"state": state, "name": self.name}
            # Several toolheads: the one in use, by name
            m = RX_EXTRUDER.fullmatch(ext)
            if m and len(list(self.printer.extruders)) > 1:
                card["extruder_label"] = self._toolhead(int(m.group(1) or 0))
            for key, obj in (("extruder", ext), ("bed", "heater_bed")):
                h = got.get(obj) or {}
                if h.get("temperature") is not None:
                    card[key] = (float(h["temperature"]),
                                 float(h.get("target") or 0.))
            # The chamber, when this print heats it (a target is set)
            try:
                ch_target, ch_temp, _ = self._chamber_now()
                if ch_target > 0 and ch_temp is not None:
                    card["chamber"] = (float(ch_temp), float(ch_target))
            except Exception:
                pass
            filename = self._job_filename or str(ps.get("filename") or "")
            if not filename:
                return card
            card["file"] = shown(filename)
            whole = self.printer.print_time_known(self._status)
            if state in ("printing", "paused"):
                pd = float(ps.get("print_duration") or 0.)
                card["progress"] = self._progress()
                if whole:
                    card["print_time"] = format_duration(pd)
                left = self._left_seconds(self._time_method())
                if left is not None:
                    card["eta"] = time.time() + max(0., left)
                    # Email: the clock time in the printer's time zone
                    # (Discord shows each reader's own)
                    card["eta_text"] = self._clock(max(0., left))
                info = ps.get("info") or {}
                card["layer"] = info.get("current_layer")
                card["layers"] = info.get("total_layer")
            total = float(ps.get("total_duration") or 0.)
            if total and whole:
                card["total_time"] = format_duration(total)
            return card
        except Exception as e:
            logging.warning("[pushraker] status card: %s", i18n.in_english(e))
            return None

    # -- console --

    def _console(self, line: str) -> None:
        # The console setting: every line, only the failures ("!!"), or
        # none
        mode = getattr(self, "console_mode", "all")
        if mode == "none" or (mode == "failures"
                              and not line.startswith("!!")):
            return
        # pushraker's own line: not a console message to evaluate custom
        # notifications at (one sent at every line would answer itself)
        self._own_lines.append(line)
        try:
            self.server.send_event("server:gcode_response", line)
        except Exception as e:
            logging.debug("[pushraker] console: %s", i18n.in_english(e))

    @staticmethod
    def _services(channels: List[str]) -> str:
        seen = sorted(set(channels), key=lambda c: CHANNEL_ORDER.index(c)
                      if c in CHANNEL_ORDER else len(CHANNEL_ORDER))
        return ", ".join(CHANNEL_NAMES.get(c, c) for c in seen)

    def _console_join(self, key: Tuple[Any, ...], channel: str) -> None:
        """A line that others like it (same notification, cause, attempt)
        may join for CONSOLE_GROUP seconds before it's printed."""
        first = key not in self._console_pending
        self._console_pending.setdefault(key, []).append(channel)
        if first:
            self._spawn(self._console_flush(key))

    async def _console_flush(self, key: Tuple[Any, ...]) -> None:
        await asyncio.sleep(CONSOLE_GROUP)
        channels = self._console_pending.pop(key, [])
        if key[0] == "wait":
            self._console(f"Waiting up to {INTERNET_WAIT / 60:.0f} minutes "
                          f"for the internet to return, to send notification "
                          f"\"{key[1]}\"")
            return
        _kind, title, cause, attempt, attempts, retry = key
        self._console(f"!! Failed to send notification \"{title}\" to "
                      f"{self._services(channels)} ({cause}), attempt "
                      f"{attempt}/{attempts}, will retry in {retry} seconds")

    def _console_report(self, report: List[Dict[str, Any]]) -> None:
        """After a notification's sends: what went where, then what
        failed for good (one line per cause)."""
        titles: List[str] = []
        for r in report:
            if r["title"] not in titles:
                titles.append(r["title"])
        for title in titles:
            mine = [r for r in report if r["title"] == title]
            sent = [r for r in mine if r.get("ok")]
            if sent:
                pic = [r["channel"] for r in sent if r.get("picture")]
                text = [r["channel"] for r in sent if not r.get("picture")]
                parts = []
                if pic:
                    parts.append(f"{self._services(pic)}, with picture")
                if text:
                    parts.append(self._services(text))
                self._console(f"Sent notification \"{title}\" to "
                              + ", and to ".join(parts))
            causes: Dict[Tuple[str, int], List[str]] = {}
            for r in mine:
                if not r.get("ok") and r.get("attempts"):
                    causes.setdefault((r.get("cause") or "failed",
                                       r["attempts"]), []).append(r["channel"])
            for (cause, n), channels in causes.items():
                self._console(f"!! Failed to send notification \"{title}\" "
                              f"to {self._services(channels)} ({cause}), "
                              f"attempt {n}/{n}")

    def _expired(self, rid: str, t: Ticket) -> bool:
        return rid in EXPIRING_ROWS and \
            time.monotonic() - t.created > STATUS_EXPIRY

    async def _attempts(
        self, rid: str, dest: Destination, t: Ticket, title: str, body: str,
        headers: Dict[str, str], path: Optional[str],
        result: Optional[Dict[str, Any]] = None,
        card: Optional[Dict[str, Any]] = None
    ) -> bool:
        """One message with retries: those of the first minute
        (SEND_RETRY_DELAYS), then, for a notification that doesn't expire,
        one every SEND_LATER_EVERY until SEND_LATER_FOR after it happened.
        The channel is busy only during an attempt, but this notification's
        ticket keeps the channel's later (non-fault) notifications waiting
        until it is sent or given up, so they arrive in order; a fault can
        go ahead between attempts."""
        what = f"{rid} ({dest.channel})"
        ap = dest.ap
        body = body.strip() or title
        if not self._takes_picture(dest.channel, ap):
            path = None
        fmt = self._format(dest)
        ok = False
        attempts = 1 + len(SEND_RETRY_DELAYS)
        kind = NOTIFY_TYPES.get(rid, "info")
        result = {} if result is None else result
        shown_title = result.get("title", title)
        # Each attempt, for Notification history
        log = result.setdefault("log", [])
        pictured = False
        attempt, again, final, told = 0, False, False, False
        # Its turn came only after it would have been given up (a long
        # line at a destination that is down): one attempt, so that the
        # line empties faster than it fills
        late = False
        # The server refused the send that had the picture (4xx: no
        # attachments allowed, too large, its quota full): the text at
        # once, not a minute of the same picture again, and text from
        # then on
        refused = at_once = False
        # The seconds it asked to wait (Retry-After)
        asked = 0.

        def trying() -> bool:
            # The first minute's attempts failed: whether there are more
            return not (late or rid in EXPIRING_ROWS or
                        getattr(self, "_closed", False) or time.monotonic()
                        + SEND_LATER_EVERY > t.created + SEND_LATER_FOR)

        def not_yet() -> None:
            # Not failed yet: said as that, and until when it is tried
            logging.warning("[pushraker] %s: not sent after %d attempts, "
                            "still trying", what, attempts)
            left = t.created + SEND_LATER_FOR - time.monotonic()
            clock = self._clock(left)
            if rid != ERROR_ROW:
                self._pushraker_error(
                    i18n.t("srv.cmp.not_yet", title=repr(shown_title),
                           destination=dest.name or dest.channel),
                    result.get("cause") or "failed", dest, mine=True,
                    key=f"trying:{dest.channel}:{dest.name}",
                    more=i18n.t("srv.cmp.trying", time=clock) if clock else
                    i18n.t("srv.cmp.trying_for", time=format_duration(
                        math.ceil(left / 60) * 60)))

        def unsent() -> None:
            # Said once, through the other destinations
            if not final:
                logging.error("[pushraker] %s: send failed after %d "
                              "attempts", what, min(attempt, attempts),
                              extra=REPORTED)
            if rid != ERROR_ROW:
                self._pushraker_error(
                    i18n.t("srv.cmp.unsent", title=repr(shown_title),
                           destination=dest.name or dest.channel),
                    result.get("cause") or "failed", dest, mine=True)
        while True:
            if attempt and not again and not at_once:
                pause = SEND_RETRY_DELAYS[attempt - 1] \
                    if attempt < attempts else SEND_LATER_EVERY
                # (longer when the server says so, as far as it is tried
                # at all)
                await asyncio.sleep(max(pause, min(
                    asked, t.created + SEND_LATER_FOR - time.monotonic())))
            at_once, asked = False, 0.
            if attempt >= attempts and getattr(self, "_closed", False):
                break
            await t.gate.acquire(t.ticket)
            try:
                why = await self._stale(rid, t)
                now = None if why else self._dest_now(rid, t, dest)
                if not why and now is None:
                    why = ("no longer one of its destinations",
                           "no longer one of its destinations",
                           "destination removed")
                if why:
                    self._skip(what, why[1])
                    log.append([time.time(), "Not sent: " + why[0]])
                    result.update(cause=why[2])
                    if t.ticket in t.gate.dropped:
                        # (one Pushraker error for all of them: the same
                        # error is said once in ERROR_EVERY)
                        self._pushraker_error(
                            i18n.t("srv.cmp.dropped",
                                   destination=dest.name or dest.channel),
                            i18n.t("srv.cmp.cause.waiting", most=LINE_MOST),
                            dest, mine=True)
                    return False
                if now is not dest:
                    # Its address was changed since (corrected, perhaps):
                    # to the new one, not the old one for 10 minutes. The
                    # priority and the buttons are part of an address
                    log.append([time.time(), "The settings were changed: "
                                "sent with the new ones"])
                    t = t._replace(dest=now)
                    dest = t.given(now) if t.given else now
                    ap = dest.ap
                    fmt = self._format(dest)
                    if not self._takes_picture(dest.channel, ap):
                        path = None
                if not attempt and time.monotonic() - t.created > \
                        max(SEND_LATER_FOR, INTERNET_WAIT) \
                        + sum(SEND_RETRY_DELAYS):
                    late = True
                    log.append([time.time(), "Waited %s for its turn: one "
                                "attempt" % format_duration(
                                    time.monotonic() - t.created)])
                gap = SEND_GAP.get(dest.channel, 0.)
                if gap:
                    # Holding the channel: the next one waits behind this
                    wait = t.gate.last_sent + gap - time.monotonic()
                    if wait > 0:
                        await asyncio.sleep(wait)
                if dest.email:
                    # Thread headers for email only: a webhook's own
                    # +Header parameters would be wiped
                    for srv in ap:
                        if hasattr(srv, "headers"):
                            srv.headers = dict(headers)
                if dest.channel == "discord" and discord is not None:
                    # (this attempt's: a fault sent between two of them
                    # has a card of its own)
                    discord.carry_card(ap, card)
                # Each attempt waits for the server's answer before the next
                # is scheduled. The last one of the first minute is text
                # only, in case the image is what the server rejects (e.g.
                # no attachments allowed).
                mine = AppriseLog.tag(ap)
                self.apprise_log.take(dest.channel, mine)
                if path is None or not (refused or attempt == attempts - 1):
                    pictured = path is not None
                    ok = await self._notify(ap, body=body, title=title,
                                            attach=path, notify_type=kind,
                                            **fmt)
                else:
                    pictured = False
                    if email_html is not None and email_html.is_page(body):
                        last = email_html.without_image(body)
                    else:
                        last = body + "\n" + i18n.t("srv.cmp.no_image")
                    ok = await self._notify(ap, body=last, title=title,
                                            notify_type=kind, **fmt)
            finally:
                t.gate.last_sent = time.monotonic()
                await t.gate.release(t.ticket)
            timed, ok = ok is None, bool(ok)
            t.gate.failing = not ok
            if ok:
                if services.no_picture(mine):
                    pictured = False
                late = "" if attempt < attempts else ", %s late" % \
                    format_duration(time.monotonic() - t.created)
                log.append([time.time(), f"Attempt {attempt + 1}: sent"
                            + ("" if pictured or path is None
                               else " (without the picture)") + late])
                result.update(attempts=attempt + 1)
                break
            why_not = self.apprise_log.take(dest.channel, mine)
            cause, asked = short_cause(why_not), answers.wait_of(why_not)
            if timed:
                cause = "timed out"
            log.append([time.time(), f"Attempt {attempt + 1}: "
                        f"{cause or 'failed'}"])
            result.update(cause=cause, attempts=attempt + 1 if late
                          else max(attempts, attempt + 1))
            if cause.startswith(AUTH_CAUSES) or (
                    cause[:3] in REFUSED_CAUSES.get(dest.channel, ())
                    # (400 may be about the picture)
                    and not (pictured and cause.startswith("400"))) \
                    or services.is_final(cause) or (
                    # What a push service refuses as text alone, it
                    # refuses each time: its later notifications don't
                    # wait behind this one. A webhook's the same (not
                    # email, whose 4xx mean "later")
                    not pictured and not dest.email
                    and RX_REFUSED.match(cause)):
                # A wrong password or token: retrying can't fix it
                final = True
                result.update(attempts=attempt + 1)
                logging.error("[pushraker] %s: %s, not retried", what, cause,
                              extra=REPORTED)
                break
            if not again and cause in UNREACHABLE_CAUSES and \
                    not dest_is_local(dest) and \
                    time.monotonic() < t.created + INTERNET_WAIT and \
                    not await self.eventloop.run_in_thread(has_internet):
                # No internet: this attempt again once it's back
                log.append([time.time(), "No internet: waiting for it"])
                again = await self._wait_internet(
                    what, shown_title, t.created + INTERNET_WAIT)
                if again:
                    continue
            again = False
            if pictured and RX_REFUSED.match(cause):
                refused = at_once = True
                log.append([time.time(), "Sent again without the picture"])
                logging.warning("[pushraker] %s: %s with the image, sent "
                                "again without", what, cause)
            elif attempt < attempts - 1:
                self._console_join(
                    ("fail", shown_title, cause, attempt + 1, attempts,
                     SEND_RETRY_DELAYS[attempt]), dest.channel)
                logging.warning(
                    "[pushraker] %s: attempt %d failed, "
                    "retrying in %ds%s", what, attempt + 1,
                    SEND_RETRY_DELAYS[attempt],
                    " without the image"
                    if attempt == attempts - 2 and path is not None
                    else "")
            attempt += 1
            if attempt == attempts:
                if trying():
                    # Tried on: a destination that is back in a few
                    # minutes still gets it
                    not_yet()
                else:
                    told = True
                    unsent()
            if not at_once and (late or attempt >= attempts and (
                    rid in EXPIRING_ROWS or time.monotonic()
                    + SEND_LATER_EVERY > t.created + SEND_LATER_FOR)):
                if attempt > attempts:
                    logging.warning("[pushraker] %s: given up", what)
                break
        if ok:
            logging.info("[pushraker] %s: sent%s", what, "" if
                         attempt < attempts else ", late")
        elif not told:
            unsent()
        result.update(ok=bool(ok), picture=bool(ok) and pictured)
        return bool(ok)

    async def _stale(self, rid: str,
                     t: Ticket) -> Optional[Tuple[str, str, str]]:
        """Why a notification that waited for its turn or another attempt
        isn't sent any more (for the history, the log, the cause); None:
        it is. One that left a line that was too long, a repeat that was
        dealt with or that a newer repeat has overtaken, one within "at
        most one every" of one that got through after all, and a status
        notification older than STATUS_EXPIRY."""
        if t.ticket in t.gate.dropped:
            return ("more than %d notifications waiting for this "
                    "destination" % LINE_MOST, "too many waiting for its "
                    "destination", "too many waiting")
        about = REMINDER.get()
        if about is not None and not await self._remind_wanted(*about):
            return ("dealt with meanwhile", "dealt with meanwhile",
                    "dealt with")
        if t.limit is not None:
            # (one from before it, within the limit, that got through
            # after this one happened. Not itself, at another destination)
            key, mine, limit = t.limit
            last = self._last_sent.get(key)
            if last is not None and last < mine and mine - last < limit:
                return ("at most one every: one before it was sent late",
                        "one before it was sent (at most one every)",
                        LIMITED)
        if self._expired(rid, t):
            return ("too old", "too old (sent more than %d min after it "
                    "happened)" % (STATUS_EXPIRY // 60), "too old")
        return None

    @staticmethod
    def _format(dest: Destination) -> Dict[str, Any]:
        """An "Other" address: Apprise turns the text into what its
        service shows (HTML, Markdown)."""
        return {"body_format": "text"} \
            if dest.channel == services.OTHER else {}

    @staticmethod
    async def _notify(ap: Any, **kw: Any) -> Optional[bool]:
        """One send through Apprise, SEND_LIMIT at most for each of its
        servers. None: it never ended (the attempt failed, "timed out")."""
        try:
            return bool(await asyncio.wait_for(
                ap.async_notify(**kw),
                SEND_LIMIT * max(1, sum(1 for _ in ap))))
        except asyncio.TimeoutError:
            return None

    async def _wait_internet(self, what: str, title: str,
                             until: float) -> bool:
        """No internet: wait for it, until `until` at most (INTERNET_WAIT
        after the notification happened, however many attempts wait). True
        once it's back."""
        logging.info("[pushraker] %s: no internet, waiting up to %ds",
                     what, until - time.monotonic())
        if title:
            self._console_join(("wait", title), "")
        while time.monotonic() < until:
            await asyncio.sleep(INTERNET_POLL)
            if await self.eventloop.run_in_thread(has_internet):
                logging.info("[pushraker] %s: internet is back", what)
                return True
        logging.warning("[pushraker] %s: still no internet", what)
        return False

    @staticmethod
    def _skip(what: str, why: str) -> None:
        logging.info("[pushraker] %s: not sent, %s", what,
                     i18n.in_english(why))

    def _clock(self, seconds_from_now: float) -> str:
        tz = self._zone()
        if tz is None:
            return ""
        # (added in UTC: on a zone's own times it would be by the clock on
        # the wall, an hour off over a night the clock changes)
        utc = datetime.datetime.now(datetime.timezone.utc)
        now = utc.astimezone(tz)
        at = (utc + datetime.timedelta(
            seconds=seconds_from_now)).astimezone(tz)
        days = (at.date() - now.date()).days
        return at.strftime("%H:%M") if days == 0 else \
            f"+{days}d {at.strftime('%H:%M')}"

    # ---- the Progress message that updates itself -----------------------
    # (progress_update, Discord and Telegram: progressmsg.py). One record
    # for each print, on disk too: {"file", "print" (_print_id), "at" (when
    # it began here), "topic" (Telegram's, if it has one of its own), "end" ("", or how it ended), "ended", "total" (seconds), "sent":
    # {place (progressmsg.key): {"id", "file", "name", "pic"}}}; a place
    # that is over with for this print has "over" (why) in place of an id.
    # None of it takes a turn in the send order: an update that fails is
    # left out, and the next one says it all.

    def _onemsg_load(self) -> None:
        """The records from before a restart (once)."""
        if self._onemsg_read:
            return
        self._onemsg_read = True
        try:
            with open(self._onemsg_path, encoding="utf-8") as f:
                got = json.load(f)
            for rec in got.get("prints") or []:
                if isinstance(rec, dict) and isinstance(
                        rec.get("sent"), dict) and "file" in rec and \
                        time.time() - float(rec.get("ended") or rec["at"]) \
                        < LIVE_KEPT:
                    self._onemsgs.append(dict(rec, back=True))
        except FileNotFoundError:
            pass
        except Exception as e:
            logging.warning("[pushraker] progress messages from before: %s",
                            i18n.in_english(e))

    async def _onemsg_save(self) -> None:
        keep = [{k: v for k, v in rec.items() if k in (
            "file", "print", "at", "end", "ended", "total", "topic", "done",
            "sent")}
            for rec in self._onemsgs if rec["sent"]]
        text = json.dumps({"prints": keep})
        if text == self._onemsg_saved or (
                not keep and self._onemsg_saved is None
                and not os.path.exists(self._onemsg_path)):
            return
        self._onemsg_saved = text

        def write() -> None:
            tmp = self._onemsg_path + ".tmp"
            os.makedirs(os.path.dirname(tmp), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self._onemsg_path)
        try:
            if self._onemsg_file is None:
                self._onemsg_file = asyncio.Lock()
            async with self._onemsg_file:
                await self.eventloop.run_in_thread(write)
        except OSError as e:
            logging.warning("[pushraker] can't save %s: %s",
                            self._onemsg_path, i18n.in_english(e))

    def _onemsg_now(self) -> Optional[Dict[str, Any]]:
        """The running print's record."""
        return next((r for r in reversed(self._onemsgs) if not r["end"]), None)

    def _onemsg_begin(self, filename: str) -> None:
        """A print began, or goes on after a power loss: then its message
        does too."""
        self._onemsg_load()
        pid = self._print_id()
        was = next((r for r in reversed(self._onemsgs)
                    if pid and r.get("print") == pid), None)
        for rec in list(self._onemsgs):
            if rec is not was and rec.get("done"):
                self._onemsgs.remove(rec)
            elif rec is not was and not rec["end"]:
                self._onemsg_end("ended", None, rec)
        if was is None:
            was = {"file": filename, "print": pid, "at": time.time(),
                   "sent": {}}
            self._onemsgs.append(was)
        was.update(end="", back=False, done=False)
        self._onemsg_due = 0.

    def _onemsg_settle(self, ps: Dict[str, Any]) -> None:
        """Klipper is ready: the record from before a restart (or a lost
        connection) goes on with its print, or is brought to its end."""
        self._onemsg_load()
        rec = self._onemsg_now()
        filename = str(ps.get("filename") or "")
        if ps.get("state") in ("printing", "paused"):
            if rec is not None and rec.get("print") == self._print_id():
                rec["back"] = False
                self._onemsg_due = 0.
            else:
                self._onemsg_begin(filename)
        elif rec is not None:
            state = str(ps.get("state"))
            mine = rec.get("print") == self._print_id() and \
                state in LIVE_ENDS and self._print_is(ps)
            self._onemsg_end(state if mine else "ended", ps if mine
                             else None, rec)
        for rec in self._onemsgs:
            # An end that hadn't got through before the restart
            if rec["end"] and rec.pop("back", False) and \
                    not rec.get("done"):
                self._spawn(self._onemsg_finish(rec))

    def _onemsg_tick(self) -> None:
        """At each status update: time for the next one? (Nothing runs
        while the printer says nothing: what's there stays.)"""
        if time.monotonic() < self._onemsg_due or LIVE_ROW not in self.rows \
                or progressmsg is None \
                or self._ps_state() not in ("printing", "paused"):
            return
        rec = self._onemsg_now()
        if rec is None:
            return
        if not rec["sent"]:
            # The first one: once it is printing (Print started has said
            # that it is about to)
            info = self._status["print_stats"].get("info") or {}
            if self._ps_state() != "printing" or not (
                    int(info.get("current_layer") or 0) >= 1
                    or self._progress() >= .01):
                return
        try:
            limit = int(self._template("progress").get("limit") or 0)
        except (TypeError, ValueError):
            limit = 0
        self._onemsg_due = time.monotonic() + max(LIVE_EVERY, limit * 60.)
        self._spawn(self._onemsg_update(rec))

    def _onemsg_changed(self, paused: bool) -> None:
        """Paused or resumed: said at once (the text only)."""
        rec = self._onemsg_now()
        if rec is not None and rec["sent"] and LIVE_ROW in self.rows:
            self._spawn(self._onemsg_update(rec, False, paused))

    def _onemsg_lock(self, rec: Dict[str, Any]) -> asyncio.Lock:
        """One update of a message at a time, in their order."""
        lock = rec.get("lock")
        if lock is None:
            lock = rec["lock"] = asyncio.Lock()
        return lock

    async def _onemsg_update(self, rec: Dict[str, Any],
                           picture: bool = True,
                           paused: Optional[bool] = None) -> None:
        """paused: what the printer just said (None: its state)."""
        lock = self._onemsg_lock(rec)
        if picture and lock.locked():
            return              # (one is on its way still)
        async with lock:
            if not rec["end"] and not self._closed:
                await self._onemsg_update_run(rec, picture, paused)

    def _onemsg_places(self, dests: List[Destination]
                     ) -> List[Tuple[Destination, progressmsg.Address, str]]:
        """The destinations with their addresses, each place once."""
        out: Dict[str, Any] = {}
        for d in dests:
            a = progressmsg.address(d.url)
            if a is not None:
                k = progressmsg.key(a)
                out.setdefault(k, (d, a, k))
        return list(out.values())

    async def _onemsg_update_run(self, rec: Dict[str, Any], picture: bool,
                               paused: Optional[bool]) -> None:
        await self._language_follow()
        row = self.rows.get(LIVE_ROW)
        if row is None:
            return
        image, dests = row
        now = time.time()
        pct = int(self._progress() * 100.)
        event: Dict[str, Any] = {"progress": pct, "_at": now}
        if paused is None:
            paused = self._ps_state() == "paused"
        built_title = self._title("progress", pct=pct)
        built_body = self._lines(shown(rec["file"]), self._time_left())
        title, body, sets = await self._compose("progress", built_title,
                                                built_body, event)
        card, ctitle, cbody = None, title, body
        if any(self._takes_card(d) for d in dests) and \
                self._card_on("progress", sets):
            ctitle, cbody, csets = await self._compose(
                "progress", built_title, built_body, dict(event, card=True))
            if self._card_on("progress", csets):
                card = await self._status_card(LIVE_ROW)
                if card is not None:
                    card["state"] = "paused" if paused else "printing"
            if card is None:
                ctitle, cbody = title, body
        if paused:
            # (the card has it in its Status)
            sign, text, _colour = discord.CARD_STATES["paused"] \
                if discord is not None else ("⏸️", "srv.cmp.card.paused", 0)
            body = self._lines(f"{sign} {i18n.t(text)}", body)
        btns = self._set_buttons(LIVE_ROW, sets)
        topic = sets.get("topic") or \
            self._template("progress").get("topic") or ""
        rec["topic"] = topic if str(topic).isdecimal() else ""
        mute = self._mute_swap()
        MUTE_PAGE.set(mute)
        if mute is None:
            btns = self._no_mute(LIVE_ROW, btns)
        if sets.get("priority") or topic or mute or btns is not None:
            dests = self._at_priority(LIVE_ROW, dests, sets.get("priority"),
                                      topic, None, btns, mute)
        # Do not disturb and Mute this print: a message isn't begun then (it
        # is once that is over); one that is there goes on, without a sound
        dests, quiet = self._quieted(LIVE_ROW, row[1], dests,
                                     sets.get("priority"), topic, None,
                                     btns, event)
        held = {id(dests[i]) for i in quiet}
        muted = self._muted("progress", event)
        keep = self._picked(dests, sets)
        places = [p for p in self._onemsg_places(
            dests if keep is None else keep)
            if (p[2] in rec["sent"] or not (muted or id(p[0]) in held))
            and not (rec["sent"].get(p[2]) or {}).get("over")
            and time.monotonic() >= self._onemsg_wait.get(p[2], 0.)]
        if not places:
            return
        first = any(p[2] not in rec["sent"] for p in places)
        path, why, mine = await self._onemsg_picture(
            rec, image, sets, first, picture and not paused)
        report: List[Dict[str, Any]] = []
        hist = None
        try:
            # (the print ended, or another began, while this was made: it
            # would say the new one's progress)
            if rec["end"] or rec is not self._onemsg_now():
                return
            if first:
                hist = self.history.start(
                    LIVE_ROW, "progress", self._hist_label(
                        LIVE_ROW, "progress"), title, body,
                    self._links(LIVE_ROW))

            async def one(d: Destination, a: progressmsg.Address,
                          k: str) -> None:
                on = card if self._takes_card(d) else None
                t, b = (ctitle, cbody) if on else (title, body)
                b = with_camera_error(b, why)
                await self._onemsg_send(rec, d, a, k, t, b, on, path, report,
                                      hist)
            await asyncio.gather(*(one(*p) for p in places))
            self._console_report(report)
            if report:
                self._mark_sent(LIVE_ROW, now,
                                all(r.get("ok") for r in report))
            if hist is not None and hist.data["sends"]:
                await self._hist_finish(hist)
                rec["hist"] = hist
        finally:
            if mine:
                self._drop_picture(path)
        await self._onemsg_save()

    async def _onemsg_picture(
        self, rec: Dict[str, Any], image: str, sets: Dict[str, str],
        first: bool, wanted: bool
    ) -> Tuple[Optional[str], Any, bool]:
        """(the picture for this update or None, why the camera gave none,
        whether the file is ours to remove). A new one with each update; where
        the light goes on for it, only every LIVE_LIT; the print's render
        once."""
        if sets.get("image") and IMAGE_SET[sets["image"]] != "spool":
            image = IMAGE_SET[sets["image"]]
        if image == "render":
            return (await self.eventloop.run_in_thread(
                self._thumbnail, rec["file"]) if first else None), "", False
        if image != "snapshot" or not (first or wanted):
            return None, "", False
        url = str(((self.env.cameras or {}).get(sets["camera"]) or {})
                  .get("snapshot") or "") \
            if sets.get("camera") and self.env else ""
        url = url or self.snapshot_urls.get("progress") or \
            self.snapshot_url or ""
        if not first and time.monotonic() < self._onemsg_lit and \
                self._light_wanted() and await self._own_picture(url):
            return None, "", False
        self._onemsg_lit = time.monotonic() + LIVE_LIT
        got = await self._fetch_snapshot(quiet=not first, key="progress",
                                         url=url or None)
        if got:
            return got, got, True
        if not first:
            return None, "", False      # (the one that is there stays)
        return await self.eventloop.run_in_thread(
            self._thumbnail, rec["file"]), got, False

    async def _onemsg_send(
        self, rec: Dict[str, Any], d: Destination, a: progressmsg.Address,
        k: str, title: str, body: str, card: Optional[Dict[str, Any]],
        path: Optional[str], report: List[Dict[str, Any]],
        hist: Optional[histmod.Entry]
    ) -> bool:
        """The message sent to one place, or the one there changed."""
        m = rec["sent"].get(k) or {}
        what = f"progress message ({d.channel})"
        shown_title = title
        ready, text, _ = self._prepare(LIVE_ROW, d, title, body, None)
        if d.channel == "telegram" and (path or m.get("pic")):
            # (a picture's text is shorter than a message's)
            over = progressmsg.visible(ready + "\n" + text) \
                - progressmsg.CAPTION_MAX
            if over > 0:
                body = body[:max(0, len(body) - over - 1)].rstrip() + "…"
                ready, text, _ = self._prepare(LIVE_ROW, d, title, body,
                                               None)
        got = await self.eventloop.run_in_thread(functools.partial(
            progressmsg.send, a, ready, text, card=card, path=path,
            message=str(m.get("id") or ""), file=str(m.get("file") or ""),
            name=str(m.get("name") or "image.jpg"),
            pictured=bool(m.get("pic"))))
        if got.wait:
            self._onemsg_wait[k] = time.monotonic() + got.wait
        if got.ok:
            new = {"id": got.id, "file": got.file,
                   "pic": got.pictured or bool(m.get("pic")),
                   "name": progressmsg._picture(path)[0] if got.pictured
                   else str(m.get("name") or "")}
            rec["sent"][k] = new
            self._onemsg_failed.discard(k)
        elif got.gone or (got.refused and m):
            # Deleted: whoever did wants no more of it, so no new one
            # for this print
            rec["sent"][k] = {"over": got.cause}
        if m:
            n = rec.setdefault("count", {}).setdefault(k, [d.name, 0, 0, ""])
            n[1 if got.ok else 2] += 1
            if not got.ok:
                n[3] = got.cause
            (logging.debug if got.ok else logging.info)(
                "[pushraker] %s: %s", what, "updated" if got.ok
                else f"not updated: {got.cause}")
            return got.ok
        result = dict(title=shown_title, channel=d.channel, ok=got.ok,
                      picture=got.pictured, attempts=1, cause=got.cause,
                      log=[[time.time(), "Sent" if got.ok else
                            f"Not sent: {got.cause}"]])
        if got.ok:
            logging.info("[pushraker] %s: sent", what)
        else:
            logging.warning("[pushraker] %s: not sent: %s", what, got.cause,
                            extra=REPORTED)
            if k in self._onemsg_failed:
                return False    # (said already; the next update tries again)
            self._onemsg_failed.add(k)
            if got.refused:
                rec["sent"][k] = {"over": got.cause}
                self._pushraker_error(
                    i18n.t("srv.cmp.unsent", title=repr(shown_title),
                           destination=d.name or d.channel), got.cause, d,
                    mine=True)
        report.append(result)
        if hist is not None:
            await self._hist_add(hist, d, shown_title, text, path, card,
                                 result)
        return got.ok

    def _onemsg_end(self, state: str, ps: Optional[Dict[str, Any]] = None,
                  rec: Optional[Dict[str, Any]] = None) -> None:
        """The print is over: its message is brought to its end. What it
        says is taken now: another print can begin before it's sent."""
        rec = rec or self._onemsg_now()
        if rec is None:
            return
        rec.update(end=state, ended=time.time(), back=False,
                   total=int(self._print_time(ps or {})))
        self._spawn(self._onemsg_finish(rec))

    async def _onemsg_finish(self, rec: Dict[str, Any]) -> None:
        """Tried again after a while, on its own (nothing waits for it):
        a message that says 95 % for good would be wrong."""
        done: Set[str] = set()
        ended = rec["ended"]
        for wait in (0.,) + LIVE_END_RETRY:
            await asyncio.sleep(wait)
            async with self._onemsg_lock(rec):
                if rec["end"] == "" or rec["ended"] != ended:
                    return      # (the same print goes on: power loss)
                await self._onemsg_save()
                row = self.rows.get(LIVE_ROW)
                topic = rec.get("topic") or ""
                dests = row[1] if row else []
                # (with a topic of its own, or without: whichever it is in)
                both = dests + (self._at_priority(LIVE_ROW, dests, None,
                                                  topic) if topic else [])
                left = [p for p in self._onemsg_places(both)
                        if p[2] not in done
                        and (rec["sent"].get(p[2]) or {}).get("id")]
                if left:
                    title, body, card = self._onemsg_end_text(rec)
                    for (_d, _a, k), ok in zip(left, await asyncio.gather(*(
                            self._onemsg_send(
                                rec, d, a, k, title,
                                shown(rec["file"]) if card and
                                self._takes_card(d) else body,
                                card if self._takes_card(d) else None,
                                None, [], None) for d, a, k in left))):
                        if ok or rec["sent"][k].get("over"):
                            done.add(k)
            if all(p[2] in done for p in left):
                break
        await self._onemsg_hist(rec)
        if rec["end"] == "ended" and rec["ended"] == ended and \
                rec is self._onemsgs[-1]:
            # Kept until the next print: after a power loss that is this
            # one again
            rec["done"] = True
            await self._onemsg_save()
            return
        if rec in self._onemsgs and rec["end"]:
            self._onemsgs.remove(rec)
        await self._onemsg_save()

    def _onemsg_end_text(self, rec: Dict[str, Any]
                       ) -> Tuple[str, str, Optional[Dict[str, Any]]]:
        """The end state: title, text, and the status card for Discord."""
        state, file = rec["end"], shown(rec["file"])
        title = {"complete": i18n.t("srv.tpl.complete.title",
                                    name=self.name),
                 "cancelled": i18n.t("srv.tpl.cancelled.title",
                                     name=self.name),
                 "error": i18n.t("srv.cmp.progress.error", name=self.name)}.get(
            state) or i18n.t("srv.cmp.progress.ended", name=self.name)
        took = format_duration(rec["total"]) if rec.get("total") else ""
        body = self._lines(file, i18n.t("srv.tpl.complete.time", time=took)
                           if took else "")
        card = None
        if state in LIVE_ENDS and self._card_on("progress", {}):
            card = {"state": state, "name": self.name, "file": file}
            if took:
                card["total_time"] = took
        return title, body, card

    async def _onemsg_hist(self, rec: Dict[str, Any]) -> None:
        """Notification history: how the message's updates went, added to
        its entry once the print is over."""
        hist = rec.pop("hist", None)
        if hist is None or not os.path.isdir(hist.folder):
            return
        for name, good, bad, cause in rec.get("count", {}).values():
            for send in hist.data["sends"]:
                if send.get("name") == name and send.get("ok"):
                    send["log"].append([time.time(), f"Updated {good} times"])
                    if bad:
                        send["log"].append([
                            time.time(), f"{bad} updates failed: {cause}"])
        await self._hist_finish(hist)

    # ---- time left -------------------------------------------------------

    def _time_method(self) -> str:
        """The method in use: the setting, else the printer's default."""
        m = {"first_layer": "slicer_first_layer"}.get(
            self.time_left_method, self.time_left_method)
        return m if m in self._time_methods() else self.printer.time_default

    def _time_methods(self) -> Dict[str, Tuple[str, str]]:
        """id -> (label, help), the generic ones and the printer's own."""
        out = {k: (i18n.t(label), i18n.t(tip))
               for k, (label, tip) in TIME_METHODS.items()}
        out.update(self.printer.time_methods)
        return out

    def _left_seconds(self, method: str) -> Optional[float]:
        """Seconds of printing left by one method, None when it can't be
        computed now (no estimate, nothing printed yet, done).

        slicer       the slicer's estimate minus the print time so far
        first_layer  the same, counting from when layer 1 began (the
                     pre-print routine isn't in the slicer's estimate)
        file         print time so far / file progress, minus print time
                     (Fluidd's and Mainsail's "file" estimate)
        filament     the same by filament used / filament total
        blend        KlipperScreen's "auto": the slicer (from the first
                     layer) until 30 % of the file, then a weighted mix of
                     slicer, filament and file, leaning on file as the
                     print goes on
        m73          the slicer's own M73 R markers in the file, at the
                     current position (interpolated); blend without them
        The harness may add methods (Printer.time_methods / left_seconds).
        """
        ps = self._status["print_stats"]
        pd = float(ps.get("print_duration") or 0.)
        p = self._progress()
        if p >= 1.:
            return None
        est = self._estimated_time(self._job_filename)
        pd1 = pd - (self._layer1_pd or 0.)     # print time since layer 1
        if method == "slicer":
            return est - pd if est > 0 else None
        if method == "slicer_first_layer":
            return est - pd1 if est > 0 else None
        if method == "file":
            return pd / p - pd if pd > 0 and p > 0 else None
        if method == "filament":
            used = float(ps.get("filament_used") or 0.)
            total = self._filament_total(self._job_filename)
            return pd / (used / total) - pd \
                if pd > 0 and total > 0 and 0 < used < total else None
        if method == "m73":
            left = self._m73_left()
            return left if left is not None else self._left_seconds("blend")
        if method == "blend":
            if est > 0 and p <= BLEND_ABOVE:
                left = est - pd1
                # Already past the slicer's estimate: the pace is all
                # there is
                return left if left > 0 or not (pd > 0 and p > 0) \
                    else pd / p - pd
            total_file = pd / p if pd > 0 and p > 0 else 0.
            used = float(ps.get("filament_used") or 0.)
            ftot = self._filament_total(self._job_filename)
            total_fil = pd / (used / ftot) if pd > 0 and ftot > 0 and \
                0 < used < ftot else 0.
            if not total_file:
                return est - pd1 if est > 0 else None
            # The slicer's total, placed on the first-layer clock
            slicer_total = est + (self._layer1_pd or 0.)
            w_s = 1. + BLEND_ABOVE - p if est > 0 and pd < slicer_total \
                else 0.
            w_f = min(p - BLEND_ABOVE, 0.33) if total_fil and pd < total_fil \
                else 0.
            w_p = p - BLEND_ABOVE
            if w_s + w_f + w_p <= 0:
                # Exactly at BLEND_ABOVE with no slicer estimate: nothing
                # to weigh yet
                return total_file - pd
            total = (slicer_total * w_s + total_fil * w_f + total_file * w_p) \
                / (w_s + w_f + w_p)
            return total - pd
        try:
            return self.printer.left_seconds(method, {
                "estimated": est, "print_duration": pd, "progress": p,
                "sd_progress": float(
                    self._status["virtual_sdcard"].get("progress") or 0.),
                "layer1_pd": self._layer1_pd})
        except Exception as e:
            logging.warning("[pushraker] time left (%s): %s", method,
                            i18n.in_english(e))
            return None

    def _m73_left(self) -> Optional[float]:
        """Minutes-left markers around the current file position, read as
        seconds (interpolated between the marker before and after)."""
        marks = self._job_m73
        pos = self._status["virtual_sdcard"].get("file_position")
        if not marks or pos is None:
            return None
        pos = int(pos)
        before = None
        for off, mins in marks:
            if off <= pos:
                before = (off, mins)
            else:
                if before is None:
                    return mins * 60.
                frac = (pos - before[0]) / max(1, off - before[0])
                return (before[1] + (mins - before[1]) * frac) * 60.
        return before[1] * 60. if before else None

    def _filament_total(self, filename: str) -> float:
        try:
            fm = self.server.lookup_component("file_manager")
            meta = self._meta(filename, fm)
            return float(meta.get("filament_total") or 0.)
        except Exception:
            return 0.

    def _time_left(self, method: Optional[str] = None) -> str:
        """"~41m left, ETA 21:52" by the method in use (or `method`); ""
        when nothing can be said yet."""
        left = self._left_seconds(method or self._time_method())
        if left is None:
            return ""
        left = max(0., left)
        clock = self._clock(left)
        # "~": time left is an estimate (the slicer estimate is labelled)
        return f"~{format_duration(left)} left" + (f", ETA {clock}" if clock
                                                   else "")

    def _estimated_time(self, filename: str) -> float:
        try:
            fm = self.server.lookup_component("file_manager")
            meta = self._meta(filename, fm)
            return float(meta.get("estimated_time") or 0.)
        except Exception:
            return 0.

    def _slicer_estimate(self, filename: str) -> str:
        est = self._estimated_time(filename)
        if est <= 0.:
            return ""
        # Before printing begins the ETA allows for the printer's usual
        # preparation, and says "~" (job.time.prep)
        prep = self._prep_left(float(
            self._status["print_stats"].get("print_duration") or 0.))
        clock = self._clock(est + prep)
        return f"Estimated print time {format_duration(est)}" + (
            f", ETA {'~' if prep else ''}{clock}" if clock else "")

    def _first_layer_line(self) -> str:
        """Print started: "ETA to start of first layer ~6 min", when all
        of the printer's preparation can be estimated (job.time
        .first_layer)."""
        prep = self._prep_left(float(
            self._status["print_stats"].get("print_duration") or 0.))
        if not prep or not self._prep_known():
            return ""
        return f"ETA to start of first layer ~{format_duration(prep)}"

    def _custom(self, rid: str) -> Optional[Dict[str, Any]]:
        """A custom notification's settings, by the component's name for
        it (custom_<name>)."""
        for c in (self.settings or {}).get("custom") or []:
            if cfgmod.custom_rid(c["name"]) == rid:
                return c
        return None

    def _template(self, key: str) -> Dict[str, Any]:
        """A notification's template as set (its edits over the
        default)."""
        if key.startswith("custom_"):
            return dict(self._custom(key) or {})
        if key not in cfgmod.TEMPLATE:
            return {}
        return cfgmod.template(self.settings or {}, key)

    async def _compose(self, key: str, title: str, body: Text,
                       event: Optional[Dict[str, Any]]
                       ) -> Tuple[str, str, Dict[str, str]]:
        """The notification's title and text from its template. An edited
        template that fails sends the default's text, with what went
        wrong; the default failing (it shouldn't) sends what was built
        here."""
        tpl = self._template(key)
        if not tpl:
            return title, built(body), {}
        d = dflt.default(key)
        try:
            ctx = await self._template_context(
                [tpl["title"], tpl["contents"]], False, event)
            return await self._render_pair(tpl["title"], tpl["contents"],
                                           ctx)
        except jj.TemplateError as e:
            body = built(body)
            if d is None and not key.startswith("custom_"):
                return title, body, {}
            edited = d is None or (tpl["title"], tpl["contents"]) != d
            logging.warning("[pushraker] %s template: %s", key,
                            i18n.in_english(e))
            if key != ERROR_ROW:
                self._pushraker_error(
                    i18n.t("srv.cmp.template", notification=key),
                    e.args[0] if e.args else str(e), mine=True)
            if not edited:
                return title, body, {}
            if d is None:       # a custom notification: no default
                return title, self._lines(
                    body, "⚠️ " + i18n.t("srv.cmp.template_error",
                                         why=e)), {}
            try:
                ctx = await self._template_context(list(d), False, event)
                t, c, sets = await self._render_pair(d[0], d[1], ctx)
                return t, self._lines(c, "⚠️ " + i18n.t(
                    "srv.cmp.template_default", why=e)), \
                    sets
            except jj.TemplateError:
                return title, self._lines(
                    body, "⚠️ " + i18n.t("srv.cmp.template_default",
                                         why=e)), {}

    async def _parity(self, key: str, title: str, body: Text,
                      event: Optional[Dict[str, Any]]) -> None:
        """Moving to templates: with PUSHRAKER_PARITY set (the tests), the
        notification's default template must give what was built here."""
        if not os.environ.get("PUSHRAKER_PARITY") or \
                key.startswith(("_", "custom_")):
            return
        d = dflt.default(key)
        if d is None:
            PARITY_LOG.append((key, "missing", "", ""))
            return
        try:
            ctx = await self._template_context(list(d), False, event)
            got = (await self._render_pair(d[0], d[1], ctx))[:2]
            # (and put together as in another language: the same words)
            pieces = dflt.translated(key, "en")
            again = (await self._render_pair(pieces[0], pieces[1], ctx))[:2]
            if again != got:
                PARITY_LOG.append((key, "pieces differ", "\n".join(got),
                                   "\n".join(again)))
                return
        except Exception as e:
            PARITY_LOG.append((key, "error", f"{title}\n{built(body)}",
                               str(e)))
            return
        want = (title, built(body))
        PARITY_LOG.append((key, "ok" if got == want else "differs",
                           "\n".join(want), "\n".join(got)))

    @staticmethod
    def _lines(*parts: str) -> str:
        return "\n".join(p for p in parts if p)

    def _title(self, key: str, **kw: Any) -> str:
        if key == "error" and kw.get("kind") == "error":
            key = "error_plain"
        return TITLES[key].format(name=self.name, **kw)

    # ---- job events ----------------------------------------------------

    async def _on_job_event(
        self, job_event: JobEvent, prev_stats: Dict[str, Any],
        new_stats: Dict[str, Any], found: bool = False
    ) -> None:
        # (found: it happened while the printer couldn't be reached, or
        # Pushraker was restarting)
        ps = new_stats
        filename = ps.get("filename") or ""
        self._maint_job(job_event, prev_stats, ps)
        ex = self._live_fault(ps)
        if job_event in (JobEvent.STARTED, JobEvent.RESUMED) or \
                job_event.finished:
            self._remind_over()
        if job_event == JobEvent.STARTED:
            self._stale_fault = None
            was, was_mute = self._print, self._mute
            self._print_begin(ps)
            self._job_gen += 1
            gen = self._job_gen
            progress = await self._start_job(filename)
            if gen != self._job_gen:
                # It ended while being seeded (every end says so itself;
                # the print started since is another's to say)
                return
            # Snapmaker resumes a power-loss print as a new job, part-way
            # into the file with its print time kept. A small file's start
            # G-code alone is past 1 %, so the print time decides there.
            recovered = bool(self.printer.power_loss_env_paths) and \
                progress >= RECOVERY_MIN_PROGRESS and (
                    float(ps.get("print_duration") or 0.) > RECOVERY_MIN_TIME
                    or progress >= RECOVERY_SURE_PROGRESS)
            if recovered:
                self._print_goes_on(was, was_mute)
            self._thread_start(filename, recovered)
            self._onemsg_begin(filename)
            self._preprint_seed(recovered)
            if recovered:
                # Snapmaker resumes a power-loss print as a new job
                left = self._time_left()
                self._spawn(self._send(
                    "resumed", self._title("recovered"),
                    lambda: self._lines(shown(filename), left,
                                        self._next_pause_line()),
                    event={"recovered": True}))
            else:
                self._spawn(self._send(
                    "started", self._title("started"),
                    self._started_text(filename),
                    filename=filename))
            # After the started notification has taken its place in the
            # queues, so filament warnings always arrive after it
            self._start_filament_watch(filename, progress, check_start=True)
        elif job_event == JobEvent.PAUSED:
            self._light_ahead_over()
            self._spawn(self._note_pause((self._job_number, self._resumes)))
            # This pause: whether it is told (None: not decided yet), for
            # Print resumed to go by
            rec = self._pause_rec = {
                "at": time.monotonic(), "over": False, "told": None,
                "decided": asyncio.Event()}
            if ex is not None and self._refill_expected(ex, found):
                self._pause_decided(rec, True)
                self._mark_fault(fault_key(ex))
                self._tell("paused", self._runout_hold(filename, ex,
                                                          found))
            elif ex is not None and "error" in self.rows:
                self._pause_decided(rec, True)
                self._mark_fault(fault_key(ex))
                self._tell("paused", self._send(
                    "error", self._title("error", kind="paused"),
                    f"{shown(filename)}\n{self._fault_text(ex)}",
                    delay=PAUSE_SNAPSHOT_DELAY,
                    event={"kind": "paused", "file": shown(filename),
                           "fault": self._fault_event(ex)}))
            elif "paused" in self.rows:
                self._tell("paused", self._file_pause_alert(filename, rec))
            else:
                # (who else tells of it goes by why it paused)
                self._tell("paused",
                           self._unplanned_pause(filename, rec=rec))
        elif job_event == JobEvent.RESUMED:
            self._print_told("printing")
            rec, self._pause_rec = self._pause_rec, None
            if rec is not None:
                rec["over"] = True
            self._pause_now = None
            self._ahead = self._ahead_next = None
            self._resumes += 1
            if ex is not None:
                self._stale_fault = fault_key(ex)
            self._status["print_stats"].update(
                {k: ps[k] for k in ("print_duration",) if k in ps})
            left = self._time_left()
            self._spawn(self._resumed(
                rec, self._title("resumed"),
                lambda: self._lines(shown(filename), left,
                                    self._next_pause_line())))
        elif job_event == JobEvent.ERROR:
            # A Klipper shutdown ends the job with an error too: that goes
            # to the shutdown row (the exception handler would otherwise
            # find it already reported here)
            self._light_ahead_over()
            shutdown = self._klippy_shutdown()
            # (Klipper shutdown turned off: the print it ended is still
            # an Error)
            if shutdown and "shutdown" not in self.rows:
                shutdown = False
            rid = "shutdown" if shutdown else "error"
            if self._job_done_sent or \
                    (ex is not None and self._fault_recent(fault_key(ex))):
                self._skip(rid, "already reported")
                self._tell("error")
            elif rid not in self.rows:
                self._tell("error")
            else:
                event: Dict[str, Any] = {"kind": "error",
                                         "file": shown(filename)}
                if ex is not None:
                    self._mark_fault(fault_key(ex))
                    detail = f"{self._fault_text(ex)}"
                    event["fault"] = self._fault_event(ex)
                else:
                    detail = ps.get("message") or "Print failed"
                    event["message"] = detail
                if shutdown:
                    self._last_fault_send = time.monotonic()
                self._tell("error", self._send(
                    rid, self._title("shutdown") if shutdown
                    else self._title("error", kind="error"),
                    f"{shown(filename)}\n{detail}", event=event),
                    shutdown)
        elif job_event in (JobEvent.COMPLETE, JobEvent.CANCELLED):
            ended = "complete" if job_event == JobEvent.COMPLETE \
                else "cancelled"
            if self._job_done_sent:
                self._light_ahead_over()
                self._skip(str(job_event), "already reported by the print hook")
                self._tell(ended)
            else:
                # The print hooks did not report it (e.g. no PRINT_END)
                logging.info("[pushraker] %s: no print hook "
                             "report, sending from the job event", job_event)
                self._tell(ended, self._report_end(ended, ps))
        if job_event.finished:
            if self._pause_rec is not None:
                self._pause_rec["over"] = True
                self._pause_rec = None
            self._print_over()
            self._mute_end()
            self._pause_now = None
            self._onemsg_end("complete" if job_event == JobEvent.COMPLETE
                           else "error" if job_event == JobEvent.ERROR
                           else "cancelled", ps)
            self._job_active = False
            self._job_ended = time.monotonic()
            self._job_gen += 1
            # Any end of a print: Bed cooled starts waiting
            self._spawn(self._watch_bed(
                "complete" if job_event == JobEvent.COMPLETE
                else "error" if job_event == JobEvent.ERROR
                else "cancelled", ps.get("filename") or ""))
            self._filament_job += 1

    # The pause the print is in (_on_job_event), None: not paused
    _pause_rec: Optional[Dict[str, Any]] = None

    def _pause_decided(self, rec: Optional[Dict[str, Any]],
                       told: bool) -> None:
        if rec is not None and rec["told"] is None:
            rec["told"] = told
            rec["decided"].set()
            if told and not rec["over"]:
                # The Progress message says "paused" once the pause is
                # told: one that isn't (a timelapse, at every layer)
                # changes nothing
                self._onemsg_changed(True)

    async def _resumed(self, rec: Optional[Dict[str, Any]], title: str,
                       body: Text) -> None:
        """Print resumed, unless its pause wasn't told (one that nothing
        explained and that was over within moments: a timelapse parking
        the head pauses and resumes at every layer)."""
        if rec is not None and rec["told"] is None:
            # Still being looked into: after it, so in its order too
            try:
                await asyncio.wait_for(rec["decided"].wait(),
                                       PAUSE_DECIDE_WAIT)
            except asyncio.TimeoutError:
                pass
        if rec is not None and rec["told"] is False:
            self._skip("resumed", "its pause wasn't told (over within "
                       "moments, nothing saying why)")
            return
        # What a resume starts afresh, for a pause that was told only: a
        # hot driver may warn again, "again after a pause", the Progress
        # message
        self._driver_hot_sent = False
        self._resumes_told += 1
        self._onemsg_changed(False)
        await self._send("resumed", title, body, event={"recovered": False})

    def _started_text(self, filename: str) -> Callable[[], str]:
        """Print started's text as it is now, but for the file's pauses:
        those are still being looked for."""
        before = (shown(filename), self._slicer_estimate(filename),
                  self._first_layer_line(),
                  self._queue_line(filename, starting=True))
        return lambda: self._lines(*before, self._pauses_line(),
                                   self._preprint_line())

    async def _start_job(self, filename: str, query: bool = True) -> float:
        """Reset per-job state. Progress already made (power-loss resume,
        Moonraker restart) is treated as already notified. The job is only
        marked active once seeded, so status updates arriving meanwhile
        can't report old progress."""
        self._job_active = False
        self._job_done_sent = False
        self._light_ahead_over()
        self._ahead = self._ahead_next = None
        self._ahead_said = ""
        self._job_number += 1
        mine = (self._job_number, self._job_gen)
        self._pause_now = None
        if query:
            state = await self._query(self._with_printer_fields(
                {"print_stats": ["info"], "virtual_sdcard": ["file_position"],
                 **({"print_task_config": PREPRINT_FIELDS}
                    if self.printer.preprint_calibrations else {})}))
            for obj in self._status:
                self._status[obj].update(state.get(obj) or {})
            self.printer.adjust_status(state, self._status)
        # The file's own metadata, where Moonraker has none, read in a thread
        # (a fraction of a second on a slow printer), then cached
        try:
            await self.eventloop.run_in_thread(self._read_meta, filename)
        except Exception as e:
            logging.warning("[pushraker] file metadata: %s",
                            i18n.in_english(e))
        if mine != (self._job_number, self._job_gen):
            # It ended (or the next one began) while its file was read:
            # nothing of this one set up over what is there now
            return self._progress()
        self._gcode_bytes = self._get_gcode_bytes(filename)
        self._job_filename = filename
        # Which print this is, for after a time the printer couldn't be
        # reached (_same_print)
        self._job_hist = self._history_id()
        layer = ((self._status["print_stats"].get("info") or {})
                 .get("current_layer") or 0)
        self._first_layer_sent = int(layer) > self.layers_complete
        self._layer_started_sent = int(layer) >= 1
        self._driver_hot_sent = False
        # Chamber: a job joined past its first layer has no wait to report
        self._ch = {"phase": "done" if int(layer) >= 1 else "none",
                    "target": 0., "source": "", "ref": None, "ref_time": 0.,
                    "stall_sent": False, "used": False, "faults": set(),
                    "fault": None, "connected": None,
                    "wait_start": 0., "announced": False, "gen": 0}
        # (joined past layer 1: when it began isn't known. Not "now": the
        # time left would start over from the slicer's whole estimate)
        self._layer1_pd = 0. if int(layer) >= 1 else None
        self._pace_from = None
        self._pauses_seen = set()
        self._pause_last = -1
        await self._scan_job_file(filename, int(layer))
        if mine != (self._job_number, self._job_gen):
            return self._progress()
        self._obj_start = {}
        self._obj_first_sent = set()
        self._obj_cur = self._status["exclude_object"].get("current_object")
        if self._obj_cur:
            # Joined part-way through this object (power loss, Moonraker
            # restart): its layers so far are unknown, so don't report them
            self._obj_start[self._obj_cur] = -10 ** 6
            self._obj_first_sent.add(self._obj_cur)
        if self._by_object:
            logging.info("[pushraker] %s is printed by object",
                         shown(filename))
        pct = self._progress() * 100.
        # Custom notifications' events: only what happens from now on
        self._ev_layer = int(layer)
        self._ev_pct = int(pct)
        self._ev_tool = str(self._status["toolhead"].get("extruder") or "")
        self._ev_excluded = set(
            self._status["exclude_object"].get("excluded_objects") or [])
        self._excluded_seen = set(self._ev_excluded)
        self._milestone_vals = cfgmod.progress_values(self.settings)
        self._milestones_sent = {
            m for m, v in self._milestone_vals.items() if v <= pct}
        self._report_next = None
        if self._first_layer_sent or self._milestones_sent:
            self._skip("progress", f"job already at layer {layer}, {pct:.0f}%")
        self._runout_at.clear()
        self._job_active = True
        return pct / 100.

    # ---- print hooks ---------------------------------------------------

    async def _on_remote(self, event: str = "", **_kw: Any) -> None:
        if event in ("complete", "cancelled"):
            if self._job_done_sent:
                # A CANCEL_PRINT that runs PRINT_END: both hooks report.
                # (_hook_mid_print clears it for one that came mid-print)
                self._skip(event, "already reported by the print hook")
                return
            self._job_done_sent = True
            at = self._reading()
            state = await self._query({"print_stats": None})
            ps = state.get("print_stats") or {}
            ex = self._live_fault(ps)
            reported = ex is not None and self._fault_recent(fault_key(ex))
            if event == "cancelled" and ex is not None and not reported:
                # Mark now, so the job 'error' event that follows a
                # fault-cancel is not reported a second time
                self._mark_fault(fault_key(ex))
            self._tell(event, self._report_end(event, ps, from_hook=True,
                                               fault_reported=reported))
            self._spawn(self._hook_mid_print(event, self._job_number, at))
        else:
            logging.warning("[pushraker] unknown hook event: %s",
                            event)

    def _reading(self) -> Optional[int]:
        """Where a print job that is printing is in its file, else None."""
        if self._status["print_stats"].get("state") != "printing":
            return None
        pos = self._status["virtual_sdcard"].get("file_position")
        return int(pos) if isinstance(pos, (int, float)) else None

    async def _hook_mid_print(self, event: str, job: int,
                              at: Optional[int]) -> None:
        """The print hook's line can also be in the middle of a G-code
        file (a shared file, a slicer snippet). A print job that goes on
        reading its file after the hook (`at`: where it was then) hasn't
        ended: its real end is then reported as if the hook had never
        come. (PRINT_END holds the file where it is until it's done, so
        a real end never reads on while it is still printing.)"""
        reading = self._reading
        try:
            if at is None:
                return
            # Where it was at the first look, not at the hook: the status
            # the hook found may be an update old, and PRINT_END (a long
            # unload, say) holds the file where it is while it runs
            prev: Optional[int] = None
            for wait in HOOK_RECHECK:
                await asyncio.sleep(wait)
                if job != self._job_number or not self._job_done_sent:
                    return
                now = reading()
                if now is None:
                    return
                if prev is None or now - prev < HOOK_READ_ON:
                    prev = now
                    continue
                # ...and still moving a moment later, so the last comment
                # lines of a file being read as it ends aren't taken for
                # a print going on
                await asyncio.sleep(HOOK_RECHECK[0] / 3.)
                again = reading()
                if again is not None and again > now \
                        and job == self._job_number:
                    self._job_done_sent = False
                    self._print_told("printing")
                    logging.warning(
                        "[pushraker] the print hook said %s, but the "
                        "print job is going on (a pushraker_hook line "
                        "in the G-code file?): its end will be reported",
                        event)
                return
        except Exception as e:
            logging.debug("[pushraker] print hook check: %s",
                          i18n.in_english(e))

    # ---- after a time the printer couldn't be reached -------------------
    #
    # Standalone loses the connection to a printer (Wi-Fi, a computer
    # asleep) and the print goes on. At Klipper's ready (_on_klippy_ready)
    # the print as it was last heard of is compared with the print now:
    #   which print (_same_print): the file, the printer's job history's
    #     id, and the print time, which never goes back within a print;
    #   the same print (_caught_up): paused or resumed meanwhile is told
    #     now; the layers and progress marks it passed are not, they are
    #     over;
    #   another print (_catch_up): the one that was followed has ended,
    #     told from the job history with how long ago; the one printing
    #     now is followed from where it is.
    # A print that ended with nothing after it: _report_unseen_end.
    #
    # After a restart of Pushraker (on a printer: of Moonraker) the same,
    # at its first look at the printer: what was last told about the print
    # is in its record on disk (whichprint's "told", written by _tell once
    # the notification is out; _kept_print). With no such record (the
    # first start, a printer just added, a record of a version that kept
    # none) there is nothing to compare with, and nothing is told.
    # Klipper's shutdown the same way: _klipper_told, _handle_shutdown.

    # The printer's job history's id of the print being followed ("":
    # not known)
    _job_hist = ""
    # The progress marks' percentages _milestones_sent goes by
    _milestone_vals: Optional[Dict[int, int]] = None

    def _history_id(self, last: bool = False) -> str:
        """The job history's id of the print in progress; `last`: of its
        newest job, for a print that is over. "": not known."""
        try:
            hist = self.server.lookup_component("history", None)
            cur = getattr(hist, "current_job_id", None)
            if cur is None and last:
                ids = list(getattr(hist, "cached_job_ids", None) or [])
                cur = ids[-1] if ids else None
            return str(cur) if cur is not None else ""
        except Exception:
            return ""

    # ---- which print it is (pushraker.whichprint) ------------------------

    def _print_id(self) -> str:
        """The followed print's own id: what goes on with a print keeps
        it, and is over once this is another."""
        return str((self._print or {}).get("id") or "")

    def _print_facts(self, ps: Dict[str, Any]) -> Dict[str, Any]:
        """What the printer says about the print it has (whichprint)."""
        running = ps.get("state") in ("printing", "paused")
        klipper = getattr(self.printer, "klipper", True)
        ids = {str(k): str(v) for k, v in
               self.printer.print_ids(self._status).items() if v}
        start = None if klipper else ids.pop("start", None)
        job = self._history_id(not running)
        if job:
            # (without Klipper it is Pushraker's own count, which starts
            # over with each start of Pushraker: never kept on disk)
            ids["job" if klipper else "_job"] = job
        out: Dict[str, Any] = {
            "file": str(ps.get("filename") or ""), "ids": ids, "start": None,
            "running": running, "total": None, "pct": None}
        for key, value, times in (
                ("start", self._print_start(ps) if klipper and running
                 else start, 1.),
                ("total", ps.get("total_duration") if klipper else None, 1.),
                ("pct", self._status["virtual_sdcard"].get("progress"),
                 100.)):
            try:
                out[key] = float(value) * times
            except (TypeError, ValueError):
                pass
        return out

    def _print_is(self, ps: Dict[str, Any]) -> bool:
        """Whether the print in print_stats is the followed one, as far as
        that can be told."""
        return whichprint.same(self._print, self._print_facts(ps)) \
            is not False

    def _print_keep(self) -> None:
        self._print_saved = time.monotonic()
        whichprint.save(self._print_path, self._print)

    def _print_begin(self, ps: Dict[str, Any]) -> None:
        """A print began. (One that the printer itself says is the one
        from before, by its ids, goes on: a Bambu Lab printer's after a
        power loss.)"""
        now = self._print_facts(ps)
        if self._print is not None and \
                whichprint.same(self._print, now) is True:
            self._print_told("printing")
            self._mute_follow()
            return
        # (its progress and time can still be the last one's)
        if now["start"] is None and getattr(self.printer, "klipper", True):
            now["start"] = time.time()
        self._print = whichprint.new(dict(now, pct=None, total=None))
        self._print_keep()
        self._mute_follow()

    def _print_join(self, ps: Dict[str, Any], other: bool,
                    told: str = "printing") -> None:
        """A print found running: the one that was followed, or another
        (`other`: known to be). `told`: what counts as told about one
        that wasn't followed (as it is found, unless that is told now)."""
        now = self._print_facts(ps)
        if other or whichprint.same(self._print, now) is False:
            self._print = whichprint.new(now, told)
        elif self._print is not None:
            self._print.update(ids=dict(self._print["ids"], **now["ids"]))
            if self._print.get("told") not in ("printing", "paused"):
                self._print["told"] = told
        self._print_keep()
        self._mute_follow()

    def _print_goes_on(self, was: Optional[Dict[str, Any]],
                       mute: Optional[Dict[str, Any]]) -> None:
        """The print that began is the one from before a power loss, in a
        new job of the printer's: it stays the print it was."""
        if was is None or self._print is None or was.get("over") or \
                was["file"] != self._print["file"]:
            return
        self._print["id"] = was["id"]
        self._print_keep()
        if mute is not None and mute.get("print") == was["id"]:
            self._mute = mute
            self._mute_follow()

    def _print_tick(self, ps: Dict[str, Any]) -> None:
        """How far it is, every few seconds; on disk only where that is
        what may have to tell two prints apart."""
        now = time.monotonic()
        if self._print is None or now - self._print_seen < PRINT_LOOK or \
                ps.get("state") not in ("printing", "paused"):
            return
        self._print_seen = now
        f = self._print_facts(ps)
        if f["file"] != self._print["file"]:
            return
        new = set(f["ids"]) - set(self._print["ids"])
        self._print.update(ids=dict(self._print["ids"], **f["ids"]),
                           total=f["total"], pct=f["pct"])
        if not getattr(self.printer, "klipper", True):
            self._print["start"] = f["start"]
        if new - {"_job"} or now - self._print_saved >= PRINT_KEEP and (
                f["start"] is None
                or not getattr(self.printer, "klipper", True)):
            self._print_keep()

    def _print_time(self, rec: Dict[str, Any]) -> float:
        """The whole print's time, from print_stats or a record of the job
        history (seconds); 0: not known, so not told."""
        known = rec.get("print_time_known")
        if known is None:
            known = self.printer.print_time_known(self._status)
        return float(rec.get("print_duration") or 0.) if known else 0.

    def _print_over(self) -> None:
        """Its end was seen: nothing goes on with it."""
        if self._print is not None and not self._print["over"]:
            self._print["over"] = True
            self._print_keep()

    # ---- what was told about the print, kept for a restart ---------------

    def _print_told(self, state: str, pid: Optional[str] = None,
                    n: Optional[int] = None) -> None:
        """`state` (whichprint.TOLD) is what was last told about the
        followed print. `pid`: only while it is still that print; `n`
        (_tell's): only when nothing that happened later was told since."""
        if n is None:
            self._told_n += 1
            n = self._told_n
        rec = self._print
        if rec is None or n < self._told_done or \
                pid is not None and rec["id"] != pid or \
                getattr(self, "_closed", False):
            # (stopping: its send was refused, so nobody was told, and
            # the next start tells it)
            return
        self._told_done = n
        if rec.get("told") != state:
            rec["told"] = state
            self._print_keep()

    def _tell(self, state: str, telling: Optional[Awaitable] = None,
              shutdown: bool = False) -> None:
        """What happened to the print is told by `telling` (None: it was
        told already, or isn't to be): run, and once it is out, kept as
        told. Kept after the send, not before: Pushraker stopped in between
        tells it again when it is back, rather than never. `shutdown`: it
        tells of Klipper's shutdown as well."""
        self._told_n += 1
        earlier = [t for t in self._tellings if not t.done()]
        task = self._spawn(self._tell_run(
            state, telling, shutdown, self._print_id(), self._told_n,
            earlier))
        self._tellings.add(task)
        task.add_done_callback(self._tellings.discard)

    async def _tell_run(self, state: str, telling: Optional[Awaitable],
                        shutdown: bool, pid: str, n: int,
                        earlier: List["asyncio.Task[Any]"]) -> None:
        if telling is not None:
            await telling
        # (and whatever else tells of it is out: what happened before it,
        # the fault behind it)
        if earlier:
            await asyncio.wait(earlier)
        while self._faults_pending:
            await asyncio.sleep(TOLD_POLL)
        self._print_told(state, pid, n)
        if shutdown:
            await self._shutdown_told()

    def _print_gone(self) -> None:
        """The printer has no print any more, and the followed one's end
        was never seen (Klipper restarted, the printer was switched off):
        there is nothing left to tell about it."""
        if self._print is not None and not whichprint.settled(self._print):
            self._print_told("gone")

    def _kept_print(self, ps: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Pushraker's first look at the printer since it started: the
        print it followed before, set up from its record as one followed
        over a lost connection is, for _catch_up to compare. Its
        print_stats as last told of; None: nothing was kept (or the
        printer didn't say what it has: at the next look, then)."""
        if not self._kept_due or not ps.get("state"):
            return None
        self._kept_due = False
        rec = self._print
        was = None if self._job_active else whichprint.before(rec)
        if rec is None or was is None:
            return None
        if not getattr(self.printer, "klipper", True) and \
                whichprint.settled(rec) and ps["state"] in whichprint.ENDS:
            # (Bambu Lab: the kept print's end was told, and this one is
            # over too. Once over, a print can go by another name there, and
            # there is no job history to say whether it is the same: never
            # told a second time)
            return None
        self._job_active = True
        self._job_filename = rec["file"]
        self._job_hist = str(rec["ids"].get("job") or "")
        self._job_done_sent = whichprint.settled(rec)
        return was

    def _same_print(self, before: Dict[str, Any],
                    restarted: bool = False) -> bool:
        """Whether the print the printer has now is the one being
        followed (`before`: its print_stats when last heard of;
        `restarted`: by its record, _kept_print)."""
        ps = self._status["print_stats"]
        kept = dict(self._print or {"ids": {}}, file=self._job_filename,
                    over=False)
        if restarted:
            kept["over"] = bool((self._print or {}).get("over"))
        if self._job_hist:
            kept["ids"] = dict(kept["ids"], **{
                "job" if getattr(self.printer, "klipper", True)
                else "_job": self._job_hist})
        now = self._print_facts(ps)
        if now["total"] is not None:
            try:
                kept["total"] = float(before["total_duration"])
            except (KeyError, TypeError, ValueError):
                pass
        return whichprint.same(kept, now) is not False

    async def _catch_up(self, before: Dict[str, Any],
                        first_ready: bool, restarted: bool = False) -> bool:
        """At Klipper's ready, with a print being followed: when the
        printer has another print now (or had, and it is over too), the
        followed one's end is told from the job history, and it is let
        go. True then. `restarted`: followed before Pushraker restarted
        (_kept_print)."""
        ps = self._status["print_stats"]
        tracked = self._job_active
        same = tracked and self._same_print(before, restarted)
        if tracked or ps.get("state") in ("printing", "paused"):
            logging.info(
                "[pushraker] Klipper ready%s: was %s %s at %s s; now %s %s "
                "at %s s, layer %s; %s", " (first)" if first_ready else "",
                before.get("state"), before.get("filename") or "-",
                before.get("total_duration"), ps.get("state"),
                ps.get("filename") or "-", ps.get("total_duration"),
                (ps.get("info") or {}).get("current_layer"),
                "still tracking it" if same else
                "another print, the one tracked is over" if tracked else
                "tracked from here")
        ended = ps.get("state") in ("complete", "cancelled", "error")
        if not tracked or same or \
                not (ended or ps.get("state") in ("printing", "paused")):
            # (no print there now, as after Klipper restarted: its
            # shutdown has been told, or the printer was switched off)
            return False
        old, old_id, told = self._job_filename, self._job_hist, \
            self._job_done_sent
        # (after a restart, without the job history's id: only its record
        # of a print that began when this one did, never an earlier print
        # of the same file)
        began = (self._print or {}).get("start") or 0. \
            if restarted and not old_id else None
        if ended:
            # Over too: told by _report_unseen_end (which lets the job
            # go), as the print it is
            self._job_filename = ps.get("filename") or ""
            self._job_hist = self._history_id(True)
            self._job_done_sent = False
        else:
            self._job_active = False
            self._pause_now = None
            self._job_gen += 1
        muted = bool((self._mute or {}).get("muted"))
        if ended:
            # (the print the printer shows was never followed)
            self._print = self._mute = None
            whichprint.save(self._print_path, None)
            mutemod.save(self._mute_path, None)
        if told:
            self._onemsg_end("ended")
            return True
        # (over too, the same file and no id: the newest record is the
        # print the printer shows, the one before it the one followed)
        job = await self._history_end(old_id, old, ended and not old_id
                                      and old == (ps.get("filename") or ""),
                                      began)
        self._onemsg_end({"completed": "complete", "cancelled": "cancelled"}
                         .get(str((job or {}).get("status")), "ended"), job)
        if job is None:
            logging.info("[pushraker] %s ended while the printer couldn't "
                         "be reached; its job history doesn't say how: "
                         "not told", old)
        elif muted and job.get("status") in ("completed", "cancelled"):
            self._skip("complete" if job["status"] == "completed"
                       else "cancelled", "that print was muted")
        else:
            self._spawn(self._report_gone(old, job))
        return True

    async def _history_end(self, job_id: str, filename: str,
                           second: bool = False,
                           began: Optional[float] = None
                           ) -> Optional[Dict[str, Any]]:
        """The job history's record of a print that is over: by its id,
        else the newest of that file (`second`: the one before it;
        `began`: only one that began then, epoch s)."""
        try:
            hist = self.server.lookup_component("history", None)
            ids = [str(i) for i in
                   list(getattr(hist, "cached_job_ids", None) or [])[-5:]]
            for i in [job_id] if job_id else reversed(ids):
                job = await hist.get_job(i)
                if isinstance(job, dict) and \
                        str(job.get("filename") or "") == filename and \
                        job.get("status") not in (None, "", "in_progress"):
                    if began is not None and not self._began_then(job, began):
                        continue
                    if not second:
                        return job
                    second = False
        except Exception as e:
            logging.debug("[pushraker] job history: %s", i18n.in_english(e))
        return None

    @staticmethod
    def _began_then(job: Dict[str, Any], began: float) -> bool:
        try:
            return abs(float(job["start_time"]) - began) \
                < whichprint.START_SLACK
        except (KeyError, TypeError, ValueError):
            return False

    async def _report_gone(self, filename: str, job: Dict[str, Any]) -> None:
        """Print complete, cancelled or error for a print that ended while
        the printer couldn't be reached and isn't the printer's last any
        more: from its job history record, without a camera picture (the
        camera shows the next print)."""
        ago = None
        try:
            if job.get("end_time"):
                ago = max(0., time.time() - float(job["end_time"]))
        except (TypeError, ValueError):
            pass
        status = str(job.get("status") or "")
        event: Dict[str, Any] = {}
        if status == "completed":
            rid, title = "complete", self._title("complete")
            took = self._print_time(job)
            body = self._lines(
                shown(filename), f"Print time: {format_duration(took)}"
                if took else "")
        elif status == "cancelled":
            rid, title = "cancelled", self._title("cancelled")
            body = shown(filename)
            event = {"kind": "cancelled", "file": shown(filename)}
        else:
            rid, title = "error", self._title("error", kind="error")
            body = f"{shown(filename)}\nPrint failed"
            event = {"kind": "error", "file": shown(filename),
                     "message": "Print failed"}
        if rid not in self.rows:
            return
        await self._send(rid, title, self._lines(body, self._ended_line(ago)),
                         filename=filename, snapshot=None,
                         snapshot_ready=True, plain=True,
                         event=dict(event, **self._ended_event(ago)))

    def _began_unseen(self, ps: Dict[str, Any]) -> bool:
        """Whether the print the printer has began while Pushraker
        couldn't reach it or was restarting: certainly another than the
        one it knows of (whichprint), so never one that was told. (Not one
        the printer goes on with after a power loss, a new job of its
        own.)"""
        now, rec = self._print_facts(ps), self._print
        if not now["running"]:
            return False
        if rec is None:
            return True
        if whichprint.same(rec, now) is not False:
            return False
        return not (rec["file"] == now["file"] and not rec.get("over") and
                    (self.printer.power_loss_env_paths or
                     self.printer.recovery))

    async def _started_unseen(self, filename: str, start: Optional[float],
                              job: int) -> None:
        """Print started for a print that began while the printer couldn't
        be reached: now, with how long ago."""
        ago = None if start is None else max(0., time.time() - start)
        if ago is None or ago < STARTED_JUST:
            # (its own start may still be on its way here: that tells it)
            await asyncio.sleep(STARTED_JUST - (ago or 0.))
            if job != self._job_number:
                return
        if "started" not in self.rows:
            return
        known = ago is not None and ago >= 60
        line = (f"Started {format_duration(ago)} ago, while Pushraker "
                "couldn't reach the printer." if known else
                "Started while Pushraker couldn't reach the printer.")
        text = self._started_text(filename)
        await self._send(
            "started", self._title("started"),
            lambda: self._lines(text(), line), filename=filename,
            event={"unseen": True,
                   "started_ago": tp.Duration(ago) if known else ""})

    async def _caught_up(self, before: Dict[str, Any]) -> None:
        """The same print after Klipper's ready: what it passed while the
        printer couldn't be reached isn't told (it is over), that it
        paused or resumed is."""
        ps = self._status["print_stats"]
        try:
            gap = float(ps["total_duration"]) - float(before["total_duration"])
        except (KeyError, TypeError, ValueError):
            gap = 0.
        if gap > GAP_PAST:
            self._mark_past()
        was, state = before.get("state"), ps.get("state")
        if was == "printing" and state == "paused":
            await self._on_job_event(JobEvent.PAUSED, before, dict(ps),
                                     found=True)
        elif was == "paused" and state == "printing":
            await self._on_job_event(JobEvent.RESUMED, before, dict(ps))

    def _mark_past(self) -> None:
        """The layers, objects and progress marks the print is past count
        as told, as for a job joined part-way (_start_job)."""
        layer = int((self._status["print_stats"].get("info") or {})
                    .get("current_layer") or 0)
        if layer > self.layers_complete:
            self._first_layer_sent = True
        if layer >= 1:
            self._layer_started_sent = True
            if self._layer1_pd is None:
                self._layer1_pd = 0.
        cur = self._status["exclude_object"].get("current_object")
        if cur and cur != self._obj_cur:
            self._obj_cur = cur
            self._obj_start[cur] = -10 ** 6
            self._obj_first_sent.add(cur)
        pct = self._progress() * 100.
        self._ev_layer = max(self._ev_layer, layer)
        self._ev_pct = max(self._ev_pct, int(pct))
        self._ev_tool = str(self._status["toolhead"].get("extruder") or "")
        self._ev_excluded = set(
            self._status["exclude_object"].get("excluded_objects") or [])
        self._excluded_seen |= self._ev_excluded
        self._milestones_sent |= {
            m for m, v in cfgmod.progress_values(self.settings).items()
            if v <= pct}
        self._skip("progress", f"back at layer {layer}, {pct:.0f}%: what "
                   "the print passed meanwhile isn't told")

    async def _report_unseen_end(self, ps: Dict[str, Any]) -> None:
        """A print job that ended while the printer couldn't be reached:
        Print complete, Print cancelled or Print error now, saying how
        long ago (Moonraker's job history has its end)."""
        ago = None
        try:
            hist = self.server.lookup_component("history", None)
            ids = list(getattr(hist, "cached_job_ids", None) or [])
            job = await hist.get_job(ids[-1]) if ids else None
            if isinstance(job, dict) and job.get("end_time") and \
                    str(job.get("filename") or "") == \
                    str(ps.get("filename") or ""):
                ago = max(0., time.time() - float(job["end_time"]))
        except Exception as e:
            logging.debug("[pushraker] job history: %s", i18n.in_english(e))
        logging.info("[pushraker] %s ended (%s) while the printer couldn't "
                     "be reached", ps.get("filename"), ps.get("state"))
        gen, pid = self._job_gen, self._print_id()
        if ps.get("state") == "error" and "message" not in ps:
            # (why it failed isn't among what is subscribed)
            said = (await self._query({"print_stats": ["message"]})).get(
                "print_stats") or {}
            if said.get("message"):
                ps = dict(ps, message=said["message"])
        try:
            await self._report_unseen(ps, ago)
            self._print_told(str(ps.get("state")), pid)
        finally:
            # (only while it's still that job: a send can take minutes
            # (retries, no internet), and the next print job, started
            # meanwhile, was switched off when this one's send finished)
            if self._job_gen == gen:
                self._job_active = False
                self._pause_now = None

    # An MMU plugin's last error, by plugin (mmu_error(status)): the one
    # already there when Pushraker started isn't news
    _mmu_err: Dict[str, Optional[str]] = {}

    # MMU errors a fault notification already carried (its message is the
    # MMU's): the MMU's own notification isn't sent again
    _mmu_covered: Dict[str, float] = {}

    def _mmu_errors(self) -> List[Tuple[str, Dict[str, Any]]]:
        out = []
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            if not callable(getattr(mod, "mmu_error", None)):
                continue
            try:
                err = mod.mmu_error(self._status)
            except Exception:
                continue
            if isinstance(err, dict) and err.get("key"):
                out.append((str(getattr(mod, "MMU_TYPE", "") or
                                getattr(mod, "__name__", "")), err))
        now = time.monotonic()
        out.extend((name, err) for at, name, err in self._mmu_console
                   if now - at <= PAUSE_CONSOLE_WAIT)
        return out

    def _fault_text(self, ex: Dict[str, Any]) -> str:
        """A fault's text for a notification. A fault an MMU raised (its
        message is the MMU's last error): the MMU plugin's words, sent
        once."""
        msg = str(ex.get("message") or "").strip()
        if msg:
            for _name, err in self._mmu_errors():
                if str(err.get("details") or "").strip() == msg:
                    self._cover_mmu_error(str(err["key"]))
                    return str(err.get("message") or msg)
            said = self._mmu_plain(msg)
            if said:
                return said
        return describe(ex, self.printer.exception_text_paths)

    def _console_mmu_error(self, response: str) -> None:
        """An MMU error its plugin finds in the console (Happy Hare outside
        a print; AFC, whose status shows it only once the messages before
        it are cleared): Error, once per repeat interval."""
        if "!!" not in response or "error" not in self.rows:
            return
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            f = getattr(mod, "console_error", None)
            if not callable(f):
                continue
            try:
                err = f(response)
            except Exception:
                err = None
            if not isinstance(err, dict) or not err.get("key"):
                continue
            name = str(getattr(mod, "MMU_TYPE", "") or "")
            key = ("mmu", name, str(err["key"]))
            # One the MMU's status has too: its pause or fault may say it
            both = callable(getattr(mod, "mmu_error", None))
            if both:
                self._mmu_console.append((time.monotonic(), name, err))
                self._mmu_heard.add((name, str(err["key"])))
            if self._fault_recent(key):
                self._skip("error", f"{name} error already reported")
                return
            self._faults_sent[key] = time.monotonic()
            event = {"kind": str(err.get("kind") or name),
                     "message": str(err.get("message") or ""),
                     "code": str(err.get("code") or ""),
                     "where": str(err.get("where") or ""), "mmu": name}
            if both:
                self._spawn(self._send_mmu_error(str(err["key"]), event))
                return
            self._spawn(self._send(
                "error", self._title("error", kind=event["kind"]),
                self._lines(event["message"]), event=event))
            return

    def _cover_mmu_error(self, key: str) -> None:
        if self._mmu_covered is PushNotifications._mmu_covered:
            self._mmu_covered = {}
        self._mmu_covered[key] = time.monotonic()

    def _mmu_said(self, mmu_type: str, hook: str, text: str) -> str:
        """One MMU plugin's words for its own text (hook: plain_text,
        pause_text), or ""."""
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            if getattr(mod, "MMU_TYPE", None) != mmu_type:
                continue
            f = getattr(mod, hook, None)
            try:
                return str(f(text) or "") if callable(f) else ""
            except Exception:
                return ""
        return ""

    def _mmu_plain(self, text: str) -> str:
        """An MMU plugin's plain words for a text it wrote (a pause reason,
        a fault on the screen), or "" when none claims it."""
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            f = getattr(mod, "plain_text", None)
            if not callable(f):
                continue
            try:
                said = f(text)
            except Exception:
                said = None
            if said:
                return str(said)
        return ""

    def _fault_event(self, ex: Dict[str, Any]) -> Dict[str, Any]:
        """event.fault, its text as _fault_text writes it."""
        ev = fault_event(ex, self.printer.exception_text_paths)
        ev["text"] = self._fault_text(ex)
        return ev

    def _track_mmu_error(self, mod: Any) -> None:
        name = str(getattr(mod, "MMU_TYPE", "") or getattr(mod, "__name__",
                                                            ""))
        try:
            err = mod.mmu_error(self._status)
        except Exception as e:
            logging.debug("[pushraker] %s: mmu_error: %s", name,
                          i18n.in_english(e))
            return
        key = err.get("key") if isinstance(err, dict) else None
        if self._mmu_err is PushNotifications._mmu_err:
            self._mmu_err = {}
        if name not in self._mmu_err:
            self._mmu_err[name] = key
            return
        if key == self._mmu_err[name]:
            return
        self._mmu_err[name] = key
        if not key or "error" not in self.rows:
            return
        if (name, str(key)) in self._mmu_heard:
            self._mmu_heard.discard((name, str(key)))
            return                  # sent when the console said it
        # (one that comes and goes, a loose cable: once per repeat interval)
        sent = ("mmu", name, str(key))
        if self._fault_recent(sent):
            self._skip("error", f"{name} error already reported")
            return
        self._faults_sent[sent] = time.monotonic()
        event = {"kind": str(err.get("kind") or name),
                 "message": str(err.get("message") or ""),
                 "code": str(err.get("code") or ""),
                 "where": str(err.get("where") or ""), "mmu": name}
        self._spawn(self._send_mmu_error(str(key), event))

    async def _send_mmu_error(self, key: str, event: Dict[str, Any]) -> None:
        # An MMU error the printer also raises as a fault (a pause, an
        # error on the screen): one notification, in the MMU's words.
        # Wait for that one first.
        await asyncio.sleep(self.settle_time + 2.)
        # (covered by a fault sent just now: the same error days later,
        # with no fault beside it, is its own notification again)
        at = self._mmu_covered.pop(key, None)
        if at is not None and time.monotonic() - at < self.settle_time + 30.:
            self._skip("error", f"{event['mmu']} error sent with the fault")
            return
        await self._send("error", self._title("error", kind=event["kind"]),
                         self._lines(event["message"]), event=event)

    async def _report_unseen(self, ps: Dict[str, Any],
                             ago: Optional[float]) -> None:
        state = str(ps.get("state"))
        if state in ("complete", "cancelled"):
            await self._report_end(state, ps, ended_ago=ago)
            return
        self._job_done_sent = True
        if "error" not in self.rows:
            return
        filename = ps.get("filename") or ""
        detail = ps.get("message") or "Print failed"
        event: Dict[str, Any] = {"kind": "error", "file": shown(filename),
                                 "message": detail}
        await self._send("error", self._title("error", kind="error"),
                         self._lines(f"{shown(filename)}\n{detail}",
                                     self._ended_line(ago)),
                         event=dict(event, **self._ended_event(ago)))

    @staticmethod
    def _ended_line(ago: Optional[float]) -> str:
        """For a job that ended while the printer couldn't be reached
        (under a minute ago: not said how long, "0m ago" says nothing)."""
        if ago is None or ago < 60:
            return "Ended while Pushraker couldn't reach the printer."
        return (f"Ended {format_duration(ago)} ago, while Pushraker "
                "couldn't reach the printer.")

    @staticmethod
    def _ended_event(ago: Optional[float]) -> Dict[str, Any]:
        """event.unseen, event.ended_ago (a duration: seconds), and
        event.ended_minutes (kept for older templates)."""
        return {"unseen": True,
                "ended_ago": tp.Duration(ago)
                if ago is not None and ago >= 60 else "",
                "ended_minutes": int(ago // 60) if ago is not None else None}

    async def _report_end(
        self, event: str, ps: Dict[str, Any], from_hook: bool = False,
        fault_reported: bool = False, ended_ago: Any = False
    ) -> None:
        """`fault_reported`: the fault behind this cancel was already sent
        with its pause, so this is a plain cancel that names it.
        `ended_ago`: seconds (None: unknown) since a job ended while the
        printer couldn't be reached; False: it ended now."""
        try:
            await self._report_end_run(event, ps, from_hook, fault_reported,
                                       ended_ago)
        finally:
            self._light_ahead_over()

    async def _report_end_run(self, event: str, ps: Dict[str, Any],
                              from_hook: bool, fault_reported: bool,
                              ended_ago: Any) -> None:
        self._job_done_sent = True
        filename = ps.get("filename") or ""
        ex = self._live_fault(ps)
        # The print time as the hook saw it (job.time.elapsed)
        self._status["print_stats"].update(
            {k: ps[k] for k in ("print_duration",) if k in ps})
        if event == "complete":
            rid, title = "complete", self._title("complete")
            took = self._print_time(ps)
            body = self._lines(
                shown(filename),
                f"Print time: {format_duration(took)}" if took else "",
                self._queue_line(filename, starting=False))
            # (a bed that is cool already gets no Bed cooled: not
            # announced then. event.bed_cold, for the template)
            cold = await self._bed_cold()
            via = "" if cold else self._bed_cooled_via()
            if via:
                body += f"\n\nNotification will be sent via {via} when " \
                    "bed has cooled"
            event: Dict[str, Any] = {"bed_cold": True} if cold else {}
        elif ex is not None and fault_reported:
            rid, title = "cancelled", self._title("cancelled")
            body = f"{shown(filename)}\nAfter: {self._fault_text(ex)}"
            event = {"kind": "cancelled", "file": shown(filename),
                     "fault": self._fault_event(ex), "after_fault": True}
        elif ex is not None:
            rid = self._fault_row()
            if rid is None:
                return
            if self._fault_recent(fault_key(ex)) and rid == "error" \
                    and not from_hook:
                self._skip("error", f"{format_code(ex)} already reported")
                return
            self._mark_fault(fault_key(ex))
            title = self._title("error", kind="cancelled") \
                if rid == "error" else self._title("cancelled")
            body = f"{shown(filename)}\n{self._fault_text(ex)}"
            event = {"kind": "cancelled", "file": shown(filename),
                     "fault": self._fault_event(ex)}
        else:
            rid, title, body = "cancelled", self._title("cancelled"), shown(filename)
            event = {"kind": "cancelled", "file": shown(filename)}
        row = self.rows.get(rid)
        if row is None:
            return
        if ended_ago is not False:
            body = self._lines(body, self._ended_line(ended_ago))
            event = dict(event, **self._ended_event(ended_ago))
        # Grab the snapshot right away: the hook reports once the toolhead
        # has lifted, and the stock macro keeps raising it from there
        snapshot = None
        if self._muted(rid, event):
            # Asked before the picture: while that is taken, the next
            # print of a queue can start, and its mute is another
            self._light_ahead_over()
            await self._mute_skipped(rid, rid, title, body)
            return
        if row[0] == "snapshot":
            snapshot = await (self._fetch_snapshot(key=rid, rush=True)
                              if from_hook else self._fetch_snapshot(key=rid))
        self._light_ahead_over()
        await self._send(rid, title, body, snapshot=snapshot,
                         snapshot_ready=True, event=event)

    async def _bed_cold(self) -> bool:
        """Whether Bed cooled won't come because the bed is below its
        temperature already, or there is no heated bed (_watch_bed_run).
        Not known: no."""
        try:
            kapis: APIComp = self.server.lookup_component("klippy_apis")
            state = await kapis.query_objects(
                {"heater_bed": ["temperature"]})
            temp = (state.get("heater_bed") or {}).get("temperature")
            return temp is None or float(temp) < self.bed_cool
        except Exception:
            return False

    def _bed_cooled_via(self) -> str:
        """How Bed cooled will be sent (push & email, push, email), for
        Print complete to say; empty when it won't be."""
        v = self._pushraker_values()
        bed = v.get("bed_cooled") or {}
        push = bed.get("push") and v["push"]["enabled"]
        email = bed.get("email") and v["email"]["enabled"]
        return " & ".join(m for m, on in (("push", push), ("email", email))
                          if on)

    async def _watch_bed(self, ended: str, filename: str,
                         ended_ago: float = 0.) -> None:
        """Bed cooled: after a print ends (complete, cancelled or failed), once
        the bed is below the set temperature. Not when it already was (an
        unheated bed), when a new print job starts, or after
        BED_COOL_MAX. `ended_ago`: seconds since the end, for a watch
        resumed after a restart (_resume_bed_watch). One watch at a time:
        a newer print job's takes over from the last one's (refused, as it
        was, a job that started and ended inside the older watch's wait
        got no Bed cooled at all)."""
        if "bed_cooled" not in self.rows:
            return
        self._bed_gen = gen = getattr(self, "_bed_gen", 0) + 1
        self._bed_watching = True
        try:
            await self._watch_bed_run(ended, filename, ended_ago, gen)
        finally:
            if self._bed_gen == gen:
                self._bed_watching = False

    async def _resume_bed_watch(self) -> None:
        """After Moonraker restarted (an update, a crash) the bed watch of a
        print that just ended is gone: resumed when Klipper reports the job
        ended (complete, cancelled, error), Moonraker's job history has its
        end within BED_COOL_MAX, and it is the same file. Sent once; the
        watch itself skips a bed already cool."""
        if "bed_cooled" not in self.rows or self._bed_watching:
            return
        ps = self._status.get("print_stats") or {}
        ended = {"complete": "complete", "cancelled": "cancelled",
                 "error": "error"}.get(str(ps.get("state") or ""))
        if not ended:
            return
        try:
            hist = self.server.lookup_component("history", None)
            ids = list(getattr(hist, "cached_job_ids", None) or [])
            job = await hist.get_job(ids[-1]) if ids else None
        except Exception as e:
            logging.debug("[pushraker] bed_cooled resume: %s",
                          i18n.in_english(e))
            job = None
        if not isinstance(job, dict) or not job.get("end_time"):
            return
        filename = str(job.get("filename") or "")
        if filename != str(ps.get("filename") or ""):
            return
        ago = time.time() - float(job["end_time"])
        if not 0 <= ago < BED_COOL_MAX:
            return
        logging.info("[pushraker] bed_cooled: resuming the watch for %s "
                     "(ended %s ago)", filename, format_duration(ago))
        await self._watch_bed(ended, filename, ended_ago=ago)

    async def _watch_bed_run(self, ended: str, filename: str,
                             ended_ago: float, gen: int = 0) -> None:
        job, start = self._job_number, time.monotonic() - ended_ago
        limit = self.bed_cool
        first = True
        while time.monotonic() - start < BED_COOL_MAX:
            if gen and getattr(self, "_bed_gen", gen) != gen:
                return          # a newer watch has taken over
            if self._job_number != job:
                self._skip("bed_cooled", "a new print job started")
                return
            try:
                state = await self._query({"heater_bed": ["temperature"]})
            except Exception as e:
                logging.info("[pushraker] bed_cooled: %s", i18n.in_english(e))
                state = {}
            bed = state.get("heater_bed")
            if first and not bed:
                self._skip("bed_cooled", "no heated bed")
                return
            temp = (bed or {}).get("temperature")
            if temp is not None and float(temp) < limit:
                if first:
                    self._skip("bed_cooled", f"the bed was already below "
                               f"{limit:.0f} °C")
                    return
                if self._job_number != job:
                    return
                took = format_duration(time.monotonic() - start)
                await self._send(
                    "bed_cooled",
                    self._title("bed_cooled", limit=f"{limit:.0f}"),
                    f"{shown(filename)}\nBed {float(temp):.0f} °C, {took} "
                    "after the print "
                    + {"complete": "finished",
                       "error": "failed"}.get(ended, "was cancelled"),
                    filename=filename,
                    event={"kind": ended, "file": shown(filename),
                           "limit": limit, "temperature": float(temp),
                           "cooled_in": took})
                return
            first = False
            await asyncio.sleep(BED_COOL_POLL)
        self._skip("bed_cooled", f"the bed stayed over {limit:.0f} °C for "
                   f"{format_duration(BED_COOL_MAX)}")

    # ---- job queue -----------------------------------------------------

    def _queue_line(self, filename: str, starting: bool) -> str:
        """Moonraker's job queue, if it has jobs: what is still waiting. At
        print start "5 more prints in queue (total 9h 12m)", without the
        print that just started; when a print ends, _queue_end_lines.
        Nothing when the queue is empty."""
        try:
            jq = self.server.lookup_component("job_queue", None)
        except Exception:
            jq = None
        if jq is None:
            return ""
        if not starting:
            return self._queue_end_lines(filename)
        files = [str(j) for j in list(getattr(jq, "queued_jobs", {})
                                      .values())]
        state = getattr(jq, "queue_state", "")
        # The queue starts its next job before taking it off the list
        if starting and files and state in ("loading", "starting") and \
                files[0] == filename:
            files = files[1:]
        if not files:
            return ""
        total = sum(self._estimated_time(f) for f in files)
        n = len(files)
        line = f"{n} more print{'s' if n != 1 else ''} in queue"
        return line + (f" (total {format_duration(total)})" if total > 0
                       else "")

    def _queue_end_lines(self, filename: str) -> str:
        """When a print ends: "1 print remaining in queue", or "3 prints
        remaining in queue (Estimated print time: 5h 10m, Materials:
        PLA/PETG, Filament: 212 g)", then "Next job: <file>"."""
        q = self._queue_values(filename, None)
        n = q["remaining"]
        if not n:
            return ""
        line = f"{n} print{'s' if n != 1 else ''} remaining in queue"
        if n > 1:
            parts = []
            if q["time"]:
                parts.append("Estimated print time: "
                             + tp.fmt_value(q["time"], ""))
            if q["materials"]:
                parts.append("Materials: " + "/".join(q["materials"]))
            if q["grams"]:
                parts.append(f"Filament: {int(q['grams'] + 0.5)} g")
            if parts:
                line += " (" + ", ".join(parts) + ")"
        return line + "\nNext job: " + q["items"][0]["name"]

    # ---- exceptions ----------------------------------------------------

    # Event handlers must return quickly; do the waiting in a task.
    def _on_gcode_response(self, response: str) -> None:
        """Notifications from G-code and macros: a console line
        "notify <title> || <message> || <priority>" (RESPOND
        PREFIX=notify MSG=...). The title is everything before the first
        " || ", the priority the last field if it is one of min..max, the
        message everything in between. On printers without this component
        the line is only console output."""
        self._console_mmu_error(str(response or ""))
        if "Cannot pause while in an excluded region" in str(response or ""):
            self._pause_skipped()
        for line in str(response or "").splitlines():
            if self._ppw is not None and not self._pp_sent:
                self._ppw.console(line)
            if line in self._own_lines:
                self._own_lines.remove(line)
            elif line.strip() and not line.startswith(
                    (CUSTOM_PREFIX, MACRO_PREFIX, PAUSE_PREFIX,
                     HOOK_PREFIX)):
                self._custom_fire("console", {"message": line.strip()})
                if line.startswith("!! "):
                    self._console_errors.append(
                        (time.monotonic(), line[3:].strip()))
            if line.startswith(HOOK_PREFIX):
                self._spawn(self._on_remote(
                    event=line[len(HOOK_PREFIX):].strip()))
                continue
            if line.startswith(PAUSE_PREFIX):
                why = line[len(PAUSE_PREFIX):].strip()
                self._pause_said = (time.monotonic(), why) if why else None
                continue
            if line.startswith((CUSTOM_PREFIX, MACRO_PREFIX)) and \
                    not self.external_gcode:
                self._skip("macro", "G-code and macros may not send "
                           "notifications (settings)")
                continue
            if line.startswith(CUSTOM_PREFIX):
                rest = line[len(CUSTOM_PREFIX):].strip()
                m = RX_CUSTOM_CALL.fullmatch(rest)
                customs = (self.settings or {}).get("custom") or []
                if m is None:
                    word = rest.split(" ", 1)[0]
                    hint = f"; did you mean MSG=pushraker.{word}?" if any(
                        c["name"].lower() == word.lower()
                        for c in customs) else ""
                    logging.info("[pushraker] notify_custom: %r is not "
                                 "pushraker.<name>%s", rest[:60], hint)
                    continue
                name, extra = m.group(1).lower(), (m.group(2) or "").strip()
                c = next((c for c in customs
                          if c["name"].lower() == name), None)
                if c is None:
                    # No such custom notification: the external
                    # notification, so the message isn't lost
                    logging.info("[pushraker] notify_custom: no custom "
                                 "notification named %s", name)
                    rid = f"macro_{self.macro_priority}"
                    if rid in self.rows:
                        self._spawn(self._macro(rid, name, extra,
                                                self.macro_priority))
                    continue
                self._spawn(self._send_custom(
                    c, "gcode", extra,
                    {"source": cfgmod.GCODE_SOURCE, "webhook": False}))
                continue
            if not line.startswith(MACRO_PREFIX):
                continue
            parts = line[len(MACRO_PREFIX):].split(MACRO_SEP)
            priority = self.macro_priority
            if len(parts) > 1 and parts[-1].strip().lower() in MACRO_LEVELS:
                priority = parts.pop().strip().lower()
            title = parts[0].strip()
            message = MACRO_SEP.join(parts[1:]).strip()
            rid = f"macro_{priority}"
            if not title or rid not in self.rows:
                if title:
                    self._skip("macro", f"{priority} notifications are off")
                continue
            self._spawn(self._macro(rid, title, message, priority))

    # ---- custom notifications ------------------------------------------

    async def _send_custom(self, c: Dict[str, Any], trigger: str,
                           extra: str = "",
                           values: Optional[Dict[str, Any]] = None,
                           before: Optional[Tuple[Any, Any]] = None) -> None:
        """Send a custom notification (its condition turned true, or
        G-code asked for it). `extra`: text the G-code added, put at the
        end (see _gcode_values). `before`: its repeat marks from before
        the caller set them."""
        rid = cfgmod.custom_rid(c["name"])
        name = c["name"]
        if before is None:
            before = (self._custom_sent.get(name), self._custom_job.get(name))
        if rid not in self.rows:
            self._skip(rid, "off")
            return
        mark = self._custom_sent[name] = time.monotonic()
        self._custom_job[name] = (self._job_number, self._resumes_told)
        event = {"name": c["name"], "trigger": trigger, **(values or {})}
        added: str = ""
        sets: Dict[str, str] = {}
        if extra:
            # Plain text put at the end, the values it names filled in.
            # The notification's own template (written on the page) is
            # the only template here
            added = await self._gcode_values(
                extra.replace("\\n", "\n"), event)
        sent = await self._send(
            rid, f"🔔 {self.name} {c['name']}", "",
            filename=self._job_filename if self._job_active else "",
            event=event, sets=sets, append=added)
        if not sent and self._custom_sent.get(name) == mark:
            # Not sent (its template said not to, the print is muted,
            # nobody could be reached): "once per print job" and "every
            # N minutes" aren't used up by it
            for kept, was in zip((self._custom_sent, self._custom_job),
                                 before):
                if was is None:
                    kept.pop(name, None)
                else:
                    kept[name] = was

    def _custom_due(self, c: Dict[str, Any]) -> bool:
        """Whether a condition that just turned true (or is true at its
        event) may send now: never within a minute of the last one (10
        seconds for an event); once per print job, or at most every N
        minutes, when asked."""
        name = c["name"]
        last = self._custom_sent.get(name)
        now = time.monotonic()
        gap = CUSTOM_GAP if c.get("evaluate", "poll") == "poll" \
            else CUSTOM_EVENT_GAP
        if last is not None and now - last < gap:
            return False
        if c["repeat"] == "job":
            return self._custom_job.get(name, (None,))[0] != \
                self._job_number
        if c["repeat"] == "job_pause":
            return self._custom_job.get(name) != (self._job_number,
                                                  self._resumes_told)
        if c["repeat"] == "minutes" and last is not None:
            return now - last >= c["repeat_minutes"] * 60.
        return True

    def _custom_waits(self, c: Dict[str, Any]) -> bool:
        """Whether a condition the computer was too busy for still waits
        for its next look (a changed one doesn't)."""
        when, until, _wait = self._custom_wait.get(c["name"], ("", 0., 0.))
        return when == c["when"] and time.monotonic() < until

    async def _printer_answers(self) -> bool:
        """Whether the printer answers a query at all."""
        try:
            return bool(await asyncio.wait_for(
                self._query({"print_stats": ["state"]}), DATA_QUERY_TIMEOUT))
        except Exception:
            return False

    async def _custom_check(self) -> None:
        """One look at every custom notification's condition: one query
        for all of them; one that turns true (false before) is sent."""
        # One whose When ran too long waits until its When is changed
        items = [c for c in (self.settings or {}).get("custom") or []
                 if c["when"] and c.get("evaluate", "poll") == "poll"
                 and cfgmod.custom_rid(c["name"]) in self.rows
                 and self._custom_stuck.get(c["name"]) != c["when"]]
        live = {c["name"] for c in items}
        for name in list(self._custom_was):
            if name not in live:
                del self._custom_was[name]
        if self.settings is not None:
            self._holds_prune({c["name"]: c["when"] for c in items})
        items = [c for c in items if not self._custom_waits(c)]
        if not items:
            return
        texts = [cfgmod.when_template(c["when"]) for c in items]
        # One that reads the file's pauses while they're still being looked
        # for: at a later look (0 pauses isn't true yet)
        if self._job_active:
            ready = [(c, t) for c, t in zip(items, texts)
                     if await self._job_file_need(self._file_needs([t]), 0.)]
            if not ready:
                return
            items, texts = [c for c, _ in ready], [t for _, t in ready]
        ctx = await self._template_context(texts)
        reads = [any(root in ("printer", "extruders")
                     for root, _path in jj.chains(t)) for t in texts]
        if not ctx["printer"] and any(reads) and not await \
                self._printer_answers():
            # The printer didn't answer (Klipper restarting, a lost
            # connection): its values are missing, not false. A condition
            # that reads them waits for the next look
            left = [(c, t) for c, t, r in zip(items, texts, reads) if not r]
            items, texts = [c for c, _ in left], [t for _, t in left]
        at = time.monotonic()
        away = isinstance(ctx["printer"], NoAnswer) or \
            not compat.klippy_ready(self.server)
        for c, text in zip(items, texts):
            name = c["name"]
            look = None
            if jj.holds(text):
                if away:
                    # "not ... for 3 minutes" isn't true because nobody
                    # answers: this look says nothing (Holds.gap)
                    continue
                look = self._holds_of(c).look(at)
            try:
                now = (await self._render(text, dict(
                    ctx, event=dict(ctx["event"], name=name,
                                    trigger="condition"),
                    **{jj.HOLDS: look}))
                ) == "1"
            except jj.TemplateTimeout as e:
                self._custom_stuck[name] = c["when"]
                logging.warning("[pushraker] ⚠️ custom notification %s, "
                                "When: %s; not checked again until its When "
                                "is changed", name, i18n.in_english(e))
                continue
            except jj.TemplateError as e:
                if isinstance(e, jj.TemplateBusy):
                    # Looked at again later, and later each time: not
                    # more work every 5 seconds for a computer that's busy
                    was = self._custom_wait.get(name)
                    wait = min(was[2] * 2, CUSTOM_BUSY_MAX) \
                        if was and was[0] == c["when"] else CUSTOM_BUSY
                    self._custom_wait[name] = (
                        c["when"], time.monotonic() + wait, wait)
                if self._custom_err.get(name) != str(e):
                    logging.warning("[pushraker] custom notification %s, "
                                    "When: %s", name, i18n.in_english(e))
                    self._custom_err[name] = str(e)
                continue
            self._custom_err.pop(name, None)
            self._custom_wait.pop(name, None)
            if look is not None:
                self._holds_of(c).take(look)
            # The first look only learns the state: a condition already
            # true when pushraker starts isn't news
            was = self._custom_was.get(name)
            self._custom_was[name] = now
            self._custom_state[name] = bool(now)
            if now and was is False and self._custom_due(c):
                self._spawn(self._send_custom(c, "condition"))
        self._holds_save()

    # "for 3 minutes" in a When (engine.Holds)

    def _holds_load(self) -> Dict[str, Tuple[str, List[int]]]:
        """What the file had, until a notification's first look takes it."""
        if self._holds_kept is None:
            self._holds_kept = {}
            try:
                with open(self._holds_path) as f:
                    for name, h in json.load(f).items():
                        self._holds_kept[str(name)] = (
                            str(h["when"]), [int(i) for i in h["held"]])
            except FileNotFoundError:
                pass
            except Exception as e:
                logging.info("[pushraker] can't read %s: %s",
                             self._holds_path, i18n.in_english(e))
            self._holds_disk = dict(self._holds_kept)
        return self._holds_kept

    def _holds_of(self, c: Dict[str, Any]) -> jj.Holds:
        """A custom notification's times: new ones once its When changed."""
        name, when = c["name"], c["when"]
        holds = self._holds.get(name)
        if holds is None or holds.when != when:
            was, done = self._holds_load().pop(name, ("", []))
            holds = self._holds[name] = jj.Holds(
                when, done if was == when else ())
        return holds

    def _holds_prune(self, live: Dict[str, str]) -> None:
        """Forget those of notifications that are off, gone or changed."""
        kept = self._holds_load()
        for name in list(self._holds):
            if self._holds[name].when != live.get(name):
                del self._holds[name]
        for name in list(kept):
            if kept[name][0] != live.get(name):
                del kept[name]
        self._holds_save()

    def _holds_save(self) -> None:
        now = dict(self._holds_load())
        now.update((name, (h.when, h.done()))
                   for name, h in self._holds.items() if h.done())
        at, last = time.monotonic(), self._holds_saved_at
        if now == self._holds_disk or (
                last is not None and at - last < HOLDS_SAVE_EVERY):
            return
        self._holds_saved_at = at
        try:
            os.makedirs(os.path.dirname(self._holds_path), exist_ok=True)
            tmp = self._holds_path + ".tmp"
            with open(tmp, "w") as f:
                json.dump({n: {"when": w, "held": i}
                           for n, (w, i) in now.items()}, f)
            os.replace(tmp, self._holds_path)
            self._holds_disk = now
        except Exception as e:
            logging.warning("[pushraker] can't save %s: %s",
                            self._holds_path, i18n.in_english(e))

    def _custom_sleep(self) -> float:
        """Seconds to the next look at the conditions: sooner than
        CUSTOM_INTERVAL when a "for 3 minutes" is up before then."""
        now = time.monotonic()
        left = [due - now for due in (h.due() for h in self._holds.values())
                if due is not None and due > now]
        return max(.2, min([CUSTOM_INTERVAL] + left))

    def _mark_sent(self, rid: str, at: float, ok: bool,
                   counted: bool = False) -> None:
        """pushraker.*: a notification that happened at `at` was sent. With
        ok when its first destination has it; without, once the others
        are through, when it didn't get through to every one (counted: it
        was said with ok before)."""
        # By its row: progress_25 is Progress, macro_high the G-code one
        row = cfgmod.OPTION_KEYS.get(rid, rid)
        st = self._sent.setdefault(row, {"count": 0, "failed_count": 0})
        if not counted:
            if st.get("job") != self._job_number:
                st["job"], st["job_count"] = self._job_number, 0
            st["count"] += 1
            st["job_count"] += 1
            if at >= st.get("at", 0):
                st["at"], st["failed"] = at, False
            if at >= self._sent_last_at:
                # (by when they happened: an older one that a dead
                # destination kept for minutes isn't the last)
                self._sent_last, self._sent_last_at = row, at
        if not ok:
            st["failed_count"] += 1
            if st.get("at") == at:
                st["failed"] = True

    async def _note_pause(self, job: Tuple[int, int]) -> None:
        """job.pause: whether this pause was written into the file.
        `job`: the job and its resumes at the pause."""
        if jobfile.PAUSES in self._job_read:
            await self._job_file_need({jobfile.PAUSES}, JOB_FILE_PAUSED)
        try:
            state = await self._query({"virtual_sdcard": ["file_position"]})
        except Exception:
            state = {}
        pos = (state.get("virtual_sdcard") or {}).get("file_position")
        if self._ps_state() not in ("paused", "printing") or \
                not self._job_active or \
                (self._job_number, self._resumes) != job:
            return                  # resumed or ended meanwhile
        self._pause_at = pos
        self._pause_known()

    def _pause_known(self) -> None:
        """job.pause from where the print paused and the file's pauses (as
        far as they've been looked for: nothing may need them)."""
        i = self._file_pause(self._pause_at) if self._job_pauses else None
        if i is None:
            self._pause_now = {"planned": False}
            return
        p = self._job_pauses[i]
        self._pause_last = i
        self._pause_now = {"planned": True, "number": i + 1,
                           "layer": p["layer"] or None,
                           "kind": p["kind"] or "pause",
                           "message": p["message"] or None}

    def _pushraker_values(self) -> Dict[str, Any]:
        """pushraker.*: its settings and what each notification sent since
        it started. A dict's "" is the value of the name itself (fired is
        yes/no and has .time and .ago)."""
        s = self.settings or {}
        now = time.time()
        rows = s.get("rows") or {}

        def stats(row: str) -> Dict[str, Any]:
            return self._sent.get(row) or {}

        def sent(st: Dict[str, Any], name: str) -> Dict[str, Any]:
            at = st.get("at")
            return {
                "fired": {"": bool(at),
                          "time": self._time_view(at, f"{name}.fired.time")
                          if at else None,
                          "ago": int(now - at) if at else None},
                "count": st.get("count", 0),
                "job_count": st.get("job_count", 0)
                if st.get("job") == self._job_number else 0,
                "failed": {"": bool(st.get("failed")),
                           "count": st.get("failed_count", 0)}}

        def settings(r: Dict[str, Any], tpl: Dict[str, Any]
                     ) -> Dict[str, Any]:
            push, email = bool(r.get("enabled")), bool(r.get("email"))
            return {"enabled": push or email, "push": push, "email": email,
                    "priority": r.get("priority") or "default",
                    "image": tpl.get("image") or None,
                    "camera": tpl.get("camera") or None}

        out: Dict[str, Any] = {}
        for row in rows:
            key = row if row in cfgmod.TEMPLATE else next(
                (k for k, t in cfgmod.TEMPLATE.items() if t[1] == row), None)
            tpl = cfgmod.template(s, key) if key else {}
            out[row] = dict(settings(rows[row], tpl),
                            **sent(stats(row), f"pushraker.{row}"))
        custom: Dict[str, Any] = {}
        for c in s.get("custom") or []:
            rid = cfgmod.custom_rid(c["name"])
            name = f"pushraker.{c['name']}"
            custom[c["name"]] = dict(
                settings(c, c), **sent(stats(rid), name),
                when={"": c.get("when") or None,
                      "state": self._custom_state.get(c["name"])},
                evaluate=c.get("evaluate") or "poll")
        last_st = self._sent.get(self._sent_last or "") or {}
        last = self._sent_last
        if last and last.startswith("custom_"):
            last = last[len("custom_"):]
        on = bool(s.get("enabled"))

        def safe(f: Callable[[Dict[str, Any]], Any], default: Any) -> Any:
            # Settings not (yet) whole: as if not set up
            try:
                return f(s)
            except (KeyError, TypeError):
                return default
        pv, ev = safe(cfgmod.push_views, []), safe(cfgmod.email_views, [])
        out.update({
            "enabled": on,
            "version": __version__,
            "started": {"": self._time_values(self._boot_at)["clock"],
                        "ago": int(now - self._boot_at)},
            # The first push and email destinations that are on
            "push": {"enabled": on and bool(pv),
                     "service": cfgmod.PROVIDER_LABELS.get(
                         pv[0]["provider"]) if pv else None,
                     "server": (pv[0]["server"] or None) if pv else None,
                     "topic": (pv[0]["topic"] or None) if pv else None},
            "email": {"enabled": on and bool(ev),
                      "to": cfgmod.recipients(ev[0]) if ev else []},
            "last": dict({"": last, "name": last},
                         **sent(last_st, "pushraker.last"))
            if last else None,
            "failed": {"": bool(last_st.get("failed")),
                       "count": sum(v.get("failed_count", 0)
                                    for v in self._sent.values())}})
        # Custom ones by their name (pushraker.benchy_detected, as in
        # G-code); a built-in one keeps a name both have
        for name, v in custom.items():
            out.setdefault(name, v)
        return out

    def _pushraker_view(self) -> jj.View:
        """pushraker.* for a template: read when the template reads it, on
        Moonraker's event loop (what was sent changes under a render)."""
        values: Optional[Dict[str, Any]] = None

        def node(path: List[str]) -> Any:
            nonlocal values
            if values is None:
                values = self._pushraker_values()
            cur: Any = values
            for p in path:
                if not isinstance(cur, dict) or p == "":
                    return None
                cur = cur.get(p)
            return cur

        def look(path: List[str]) -> Any:
            v = node(path)
            return v.get("") if isinstance(v, dict) else v

        def branch(path: List[str]) -> bool:
            return isinstance(node(path), dict)

        def items(path: List[str]) -> Optional[list]:
            v = node(path)
            return v if isinstance(v, list) else None
        return self._live_view(look, branch, items, "pushraker")

    def _ps_state(self) -> str:
        return str(self._status["print_stats"].get("state") or "")

    def _custom_events(self, data: Dict[str, Any]) -> None:
        """A status update during a print job: the events custom
        notifications can be evaluated at. An object excluded counts while
        paused too; the rest only while printing, and a tool change only
        from the first layer (the U1 switches toolheads to calibrate)."""
        ex = data.get("exclude_object") or {}
        if "excluded_objects" in ex:
            now = set(ex.get("excluded_objects") or [])
            for name in sorted(now - self._ev_excluded):
                self._custom_fire("excluded",
                                  {"object": self._object_info(name)})
            self._ev_excluded = now
            self._excluded_seen |= now
        printing = self._ps_state() == "printing"
        layer = int(((self._status["print_stats"].get("info") or {})
                     .get("current_layer")) or 0)
        tool = (data.get("toolhead") or {}).get("extruder")
        if tool is not None and str(tool) != self._ev_tool:
            prev, self._ev_tool = self._ev_tool, str(tool)
            if printing and layer >= 1 and prev:
                self._custom_fire("tool", {"toolhead": str(tool),
                                           "previous_toolhead": prev})
        if not printing:
            return
        if layer >= 1 and layer != self._ev_layer:
            prev, self._ev_layer = self._ev_layer, layer
            self._custom_fire("layer", {"layer": layer,
                                        "previous_layer": prev or None})
        pct = int(self._progress() * 100.)
        if pct > self._ev_pct:
            self._ev_pct = pct
            self._custom_fire("progress", {"progress": pct})

    def _custom_fire(self, kind: str, values: Dict[str, Any]) -> None:
        """An event happened: the custom notifications evaluated at it
        (none: nothing to do, which is most of the time)."""
        items = [c for c in (self.settings or {}).get("custom") or []
                 if c.get("evaluate") == kind
                 and cfgmod.custom_rid(c["name"]) in self.rows
                 and self._custom_stuck.get(c["name"]) != c["when"]]
        if not items:
            return
        if self._ev_busy >= CUSTOM_EVENT_PENDING:
            if not self._ev_dropped:
                logging.warning("[pushraker] ⚠️ events are coming faster "
                                "than custom notifications' When can be "
                                "evaluated; some are skipped")
            self._ev_dropped = True
            return
        self._ev_dropped = False
        self._ev_busy += 1
        self._spawn(self._custom_event(kind, items, values))

    async def _custom_event(self, kind: str, items: List[Dict[str, Any]],
                            values: Dict[str, Any]) -> None:
        """Evaluate each one's When at this event (empty: always true);
        one that's true, and due, is sent."""
        try:
            await self._custom_event_run(kind, items, values)
        finally:
            self._ev_busy -= 1

    async def _custom_event_run(self, kind: str,
                                items: List[Dict[str, Any]],
                                values: Dict[str, Any]) -> None:
        texts = [cfgmod.when_template(c["when"]) for c in items if c["when"]]
        ctx = await self._template_context(texts, wait=JOB_FILE_PAUSED) \
            if texts else {}
        for c in items:
            name = c["name"]
            if c["when"]:
                try:
                    true = (await self._render(
                        cfgmod.when_template(c["when"]), dict(
                            ctx, event=dict(ctx["event"], name=name,
                                            trigger=kind, **values)))
                            ) == "1"
                except jj.TemplateTimeout as e:
                    self._custom_stuck[name] = c["when"]
                    logging.warning("[pushraker] ⚠️ custom notification "
                                    "%s, When: %s; not evaluated again "
                                    "until its When is changed", name,
                                    i18n.in_english(e))
                    continue
                except jj.TemplateError as e:
                    if self._custom_err.get(name) != str(e):
                        logging.warning("[pushraker] custom notification "
                                        "%s, When: %s", name,
                                        i18n.in_english(e))
                        self._custom_err[name] = str(e)
                    continue
                self._custom_err.pop(name, None)
                self._custom_state[name] = true
                if not true:
                    continue
            if not self._custom_due(c):
                continue
            # Marked now: the next event may come before the send starts
            before = (self._custom_sent.get(name), self._custom_job.get(name))
            self._custom_sent[name] = time.monotonic()
            self._custom_job[name] = (self._job_number, self._resumes_told)
            self._spawn(self._send_custom(c, kind, values=values,
                                          before=before))

    async def _custom_watch(self) -> None:
        """Custom notifications' conditions, every CUSTOM_INTERVAL
        seconds while Klipper is up, and when a "for 3 minutes" is up."""
        while True:
            await asyncio.sleep(self._custom_sleep())
            try:
                # (nor while it's starting: its temperatures read 0 then)
                if not self._ready_once or self._klippy_shutdown() or \
                        compat.klippy_starting(self.server):
                    continue
                await self._custom_check()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.warning("[pushraker] custom notifications: %s",
                                i18n.in_english(e))

    async def _gcode_values(self, text: str,
                            event: Optional[Dict[str, Any]] = None) -> str:
        """Text from G-code (which may come from a file someone shared),
        with the values it names filled in: {{ job.layer }},
        {{ printer.extruder.temperature }}, {{ extruders[0].material }}.
        Only a value by its name. Nothing that works anything out (no
        filter, sum, call, {% if %}, {% for %} or {% set %}): that stays in
        the text as written. So G-code can't make a template that takes
        the printer's memory or time, whatever the template limits miss."""
        # (pushraker's values only: printer.*, job.*... Not Jinja's own
        # names, range or self, which would be written out as Python
        # writes them; nor the whole of printer or printer.configfile)
        found = [m for m in RX_GCODE_VALUE.finditer(text)
                 if m.group(1).split(".")[0].split("[")[0] in jj.ROOTS
                 and re.search(r"[.\[]", m.group(1))
                 and not re.fullmatch(r"printer[.\[][\w\"' ]+\]?",
                                      m.group(1))][:GCODE_VALUES]
        if not found:
            return text
        asks = ["{{ " + m.group(1) + " }}" for m in found]
        try:
            ctx = await self._template_context(asks, event=event)
        except Exception:
            return text
        out, at = [], 0
        for m, ask in zip(found, asks):
            out.append(text[at:m.start()])
            try:
                got = await self._render(ask, ctx)
                # (a method's name, job.file.upper: how Python writes a
                # function, never a value)
                out.append(m.group(0) if got.startswith("<") and
                           got.endswith(">") and " at 0x" in got else got)
            except jj.TemplateError:
                out.append(m.group(0))
            at = m.end()
        out.append(text[at:])
        return "".join(out)

    async def _macro(self, rid: str, title: str, message: str,
                     priority: str, image: Optional[str] = None,
                     picture: Optional[str] = None,
                     source: str = "") -> None:
        """A notification from G-code: plain text, with the values it
        names filled in ({{ job.layer }}; see _gcode_values). Never run
        as a template: no {% %}, no filters, nothing set from it. From an
        incoming webhook (source): plain text as it came (the
        notification's own template has it as event.title and
        event.message)."""
        # \n in a G-code message: a line break
        title, message = title.replace("\\n", " "), \
            message.replace("\\n", "\n")
        if not source:
            title = await self._gcode_values(title)
            message = await self._gcode_values(message)
        sets: Dict[str, str] = {}
        # From the API: its image choice wins; a picture it sent is the
        # camera picture
        if image:
            sets["image"] = image
        if picture:
            sets["image"] = "camera"
        # A priority set in it: that priority's row (each has its own
        # services, and may be off)
        want = sets.pop("priority", None)
        if want:
            if f"macro_{want}" not in self.rows:
                self._skip("macro", f"{want} notifications are off")
                if picture:
                    shutil.rmtree(os.path.dirname(picture),
                                  ignore_errors=True)
                return
            rid, priority = f"macro_{want}", want
        await self._send(
            rid, self._title("macro", title=title), message,
            filename=self._job_filename if self._job_active else "",
            snapshot=picture, snapshot_ready=bool(picture),
            key="macro", event={"title": title, "message": message or None,
                                "priority": priority,
                                "source": source or cfgmod.GCODE_SOURCE,
                                "webhook": bool(source)}, sets=sets)

    def _hook_for(self, key: str) -> Optional[Dict[str, str]]:
        """The incoming webhook a key belongs to (compared in constant
        time), or None."""
        found = None
        for h in (self.settings or {}).get("hooks") or []:
            if hmac.compare_digest(h["key"].encode(), key.encode()):
                found = h
        return found

    async def _ep_hook(self, web_request: Any) -> Dict[str, Any]:
        """POST /server/pushraker/hook?key=<key>: a notification from
        another program, through its incoming webhook. Either {title,
        message, priority, image}, sent as an external notification, or
        {notification: <name>, values: {...}} to send one of the custom
        notifications (an unknown name: the external notification
        instead). event.source is the webhook's name. Answers whether it
        was queued, and if not, why."""
        args = dict(web_request.get_args())
        hook = self._hook_for(str(args.pop("key", "") or ""))
        if hook is None:
            raise self.server.error("unknown key", 401)
        source = hook["name"]
        # At most HOOK_RATE a minute from one webhook
        now = time.monotonic()
        times = [t for t in self._hook_times.get(source, []) if now - t < 60]
        if len(times) >= HOOK_RATE:
            raise self.server.error(
                f"too many: at most {HOOK_RATE} a minute", 429)
        times.append(now)
        self._hook_times[source] = times
        name = str(args.get("notification") or "").strip()
        if name:
            customs = (self.settings or {}).get("custom") or []
            c = next((c for c in customs
                      if c["name"].lower() == name.lower()), None)
            values = args.get("values") or {}
            if not isinstance(values, dict):
                raise self.server.error("values must be an object", 400)
            if c is not None:
                rid = cfgmod.custom_rid(c["name"])
                if rid not in self.rows:
                    return {"queued": False, "notification": rid,
                            "why": "this notification is off"}
                self._spawn(self._send_custom(
                    c, "webhook", values=dict(values, source=source,
                                              webhook=True)))
                return {"queued": True, "notification": rid}
            # Unknown: the external notification, titled with the name
            args.setdefault("title", name)
        title = str(args.get("title") or "").strip()
        if not title:
            raise self.server.error("a title is required", 400)
        message = str(args.get("message") or "")
        priority = str(args.get("priority") or self.macro_priority
                       ).strip().lower()
        if priority not in MACRO_LEVELS:
            raise self.server.error(
                "priority: one of " + ", ".join(MACRO_LEVELS), 400)
        rid = f"macro_{priority}"
        if rid not in self.rows:
            return {"queued": False, "notification": rid,
                    "why": "Not sent: notifications are disabled"
                    if not (self.settings or {}).get("enabled")
                    else "Not sent: no destination ticked for Incoming "
                         "(external) notifications"}
        image = str(args.get("image") or "").strip()
        choice, picture = None, None
        if image in ("camera", "none"):
            choice = image
        elif image:
            try:
                picture = await self.eventloop.run_in_thread(
                    self._api_picture, image)
            except ValueError as e:
                raise self.server.error(f"image: {e}", 400)
        self._spawn(self._macro(rid, title, message, priority,
                                image=choice, picture=picture,
                                source=source))
        return {"queued": True, "notification": rid}

    async def _ep_hooks(self, web_request: Any) -> Dict[str, Any]:
        """The incoming webhooks, for the settings page: GET lists them
        (name, key); POST {add: name} makes one with a new random key,
        {delete: name} removes one. Kept in pushraker.secrets."""
        assert self.store is not None
        if web_request.get_action() == "POST":
            # The settings as they are stored now: the save below writes
            # them all, and would bring back a removed destination's topic
            # or undo an edit made by hand
            await self._refresh()
            try:
                now = self._now()
            except OSError as e:
                raise self.server.error(
                    i18n.t("srv.cmp.hooks.unsaved", why=e), 500)
        else:
            now = self.settings or {}
        hooks = list(now.get("hooks") or [])
        if web_request.get_action() == "POST":
            args = dict(web_request.get_args())
            add = str(args.get("add") or "").strip()
            drop = str(args.get("delete") or "").strip()
            if add:
                if not cfgmod.RX_HOOK_NAME.fullmatch(add):
                    raise self.server.error(
                        i18n.t("srv.cmp.hooks.name"), 400)
                if add.lower() == cfgmod.GCODE_SOURCE or any(
                        h["name"].lower() == add.lower() for h in hooks):
                    raise self.server.error(
                        i18n.t("srv.cmp.hooks.taken", name=add), 400)
                hooks.append({"name": add,
                              "key": secrets.token_urlsafe(30)})
            elif drop:
                hooks = [h for h in hooks
                         if h["name"].lower() != drop.lower()]
            else:
                raise self.server.error(i18n.t("srv.cmp.hooks.nothing"),
                                        400)
            try:
                # (its own files only: not the shared destinations)
                self._put(dict(now, hooks=hooks), own_only=True)
            except (OSError, ValueError) as e:
                raise self.server.error(
                    i18n.t("srv.cmp.hooks.unsaved", why=e), 500)
        return {"path": HOOK_ENDPOINT,
                "hooks": [dict(h) for h in hooks]}

    @staticmethod
    def _api_picture(data: str) -> str:
        """A picture another program sent (base64, optionally as a data:
        URL), saved as a JPEG for sending. Blocking."""
        if data.startswith("data:"):
            data = data.split(",", 1)[1] if "," in data else ""
        if len(data) > API_PICTURE_MAX * 3 // 2:
            # Before it's decoded (base64 is a third longer)
            raise ValueError(f"over {API_PICTURE_MAX // (1024 * 1024)} MB")
        try:
            raw = base64.b64decode("".join(data.split()), validate=True)
        except (ValueError, TypeError):
            raise ValueError("not base64, camera or none")
        if not raw:
            raise ValueError("empty")
        if len(raw) > API_PICTURE_MAX:
            raise ValueError(f"over {API_PICTURE_MAX // (1024 * 1024)} MB")
        try:
            import io
            try:
                img = _rgb(raw)
            except ValueError as e:
                if "too large" in str(e):
                    raise _TooLarge(str(e))
                raise
            out = io.BytesIO()
            img.save(out, "JPEG", quality=90)
            raw = out.getvalue()
        except ImportError:
            if not raw.startswith(b"\xff\xd8"):
                raise ValueError("only JPEG on this printer")
        except _TooLarge as e:
            raise ValueError(str(e))
        except Exception:
            raise ValueError("not a picture")
        tmpdir = tempfile.mkdtemp(prefix="pushraker_")
        path = os.path.join(tmpdir, "snapshot.jpg")
        with open(path, "wb") as f:
            f.write(raw)
        return path

    def _cal_name(self, state: Any) -> str:
        """A machine state's calibration by name, "" when it is none. A
        printer that names its other states (msm_other) has every state
        that isn't one of those, idle or abnormal taken for a calibration:
        one its maker adds later comes through as plain "Calibration"."""
        p = self.printer
        if state in p.calibrations:
            return str(p.calibrations[state])
        if p.msm_other and state is not None and state not in (
                p.msm_idle, p.msm_abnormal) + tuple(p.msm_other):
            return i18n.t("srv.cmp.calibration")
        return ""

    def _track_calibration(self) -> None:
        """Manual calibrations (touchscreen: bed levelling, XYZ offset,
        flow, input shaper), one row: "<which> complete" when its machine
        state ends (idle, or straight into the next queued calibration),
        and "user intervention needed" when it reaches a step that waits
        for a person. The bed mesh inside a print job's start routine sets
        the same state, so nothing is reported while a print job is
        active."""
        if "calibration" not in self.rows:
            return
        msm = self._status["machine_state_manager"]
        try:
            state = int(msm.get("main_state"))
            action = int(msm.get("action_code") or 0)
        except (TypeError, ValueError):
            return
        if self._job_active:
            self._calibrating = self._cal_action = None
            return
        if state != self._calibrating:
            done, self._calibrating = self._calibrating, None
            self._cal_action = None
            self._cal_hold += 1
            name = self._cal_name
            if done is not None and state == self.printer.msm_abnormal:
                self._spawn(self._send(
                    "calibration",
                    self._title("calibration_failed",
                                what=name(done)),
                    "The printer reports an abnormal state; check the "
                    "screen.", camera_wait=0., event={"calibration": {
                        "name": name(done), "result": "failed"}}))
            elif done is not None and (state == self.printer.msm_idle
                                       or name(state)):
                self._spawn(self._send(
                    "calibration",
                    self._title("calibration", what=name(done)),
                    "Printer is idle." if state == self.printer.msm_idle else
                    f"{name(state)} starts next.", camera_wait=0.,
                    event={"calibration": {
                        "name": name(done), "result": "complete",
                        "next": name(state) or None}}))
            if name(state):
                self._calibrating = state
            else:
                return
        if action == self._cal_action:
            return
        self._cal_action = action
        self._cal_hold += 1
        what = self._cal_name(state) or i18n.t("srv.cmp.calibration")
        if action in self.printer.manual_clean:
            self._spawn(self._send(
                "calibration", self._title("intervention"),
                self._lines(what, f"Brush the nozzle of Toolhead "
                            f"{self.printer.manual_clean[action]}, then "
                            "tap the screen."),
                camera_wait=0., event={"calibration": {
                    "name": what, "result": "intervention",
                    "waiting_for": "brush",
                    "extruder": self._ext_name(
                        self.printer.manual_clean[action] - 1)}}))
        elif action == 0:
            self._spawn(self._intervention_hold(self._cal_hold, what))

    # ---- chamber temperature -------------------------------------------

    def _chamber_now(self) -> Tuple[float, Optional[float], str]:
        """(target, chamber temperature, source) right now: the first
        heater_generic with a target, else Snapmaker's chamber wait while it
        runs. No target: (0, None, "")."""
        for h in self._ch_heaters:
            st = self._status.get(h) or {}
            try:
                target = float(st.get("target") or 0.)
                temp = st.get("temperature")
                if target > 0:
                    return target, (None if temp is None else float(temp)), h
            except (TypeError, ValueError):
                continue
        pur = self._status.get("purifier") or {}
        msm = self._status["machine_state_manager"]
        try:
            target = float(pur.get("desired_chamber_temp") or 0.)
            action = int(msm.get("action_code") or 0)
        except (TypeError, ValueError):
            return 0., None, ""
        if pur.get("power_detected") and target > 0:
            temp = (self._status.get(self.printer.chamber_sensor)
                    or {}).get("temperature")
            waiting = action == self.printer.action_preheat_chamber
            return target, (None if temp is None else float(temp)), \
                "purifier" if waiting else "purifier_idle"
        return 0., None, ""

    def _track_chamber(self) -> None:
        """Before the first layer: waiting / reached / timed out / not
        heating. Through the whole job: DragonBreath faults and losing it."""
        ch = self._ch
        ps = self._status["print_stats"]
        filename = shown(ps.get("filename") or self._job_filename)
        layer = (ps.get("info") or {}).get("current_layer")
        try:
            layer = int(layer or 0)
        except (TypeError, ValueError):
            layer = 0
        target, temp, source = self._chamber_now()
        if source == DRAGONBREATH or source.endswith(" " + DRAGONBREATH):
            ch["used"] = True
        now = time.monotonic()
        deg = lambda t: f"{t:.0f} °C"
        state = lambda t, T: f"Chamber {deg(t)}, target {deg(T)}."
        if ch["phase"] == "waiting" and temp is None and target <= 0 \
                and ch["source"] in self._ch_heaters:
            # The heater's target was taken away during the wait (M141 S0,
            # a macro, the user): the printer waits for nothing any more
            last = (self._status.get(ch["source"]) or {}).get("temperature")
            if ch["announced"] and last is not None:
                T, last = ch["target"], float(last)
                if last >= T - CHAMBER_TOLERANCE:
                    self._chamber_send("chamber_reached", "chamber_reached",
                                       filename, state(last, T), "Printing…",
                                       event=dict(temperature=last, target=T))
                else:
                    self._chamber_send(
                        "chamber_fault", "chamber_off", filename,
                        f"Chamber {deg(last)}, target was {deg(T)}.",
                        event=dict(kind="off", temperature=last, target=T))
            ch["phase"] = "done"
        if ch["phase"] in ("none", "waiting") and temp is not None:
            if layer >= 1 or self._chamber_printing(ch, ps, source, now):
                if ch["phase"] == "waiting" and ch["announced"]:
                    T = ch["target"]
                    if temp >= T - CHAMBER_TOLERANCE:
                        self._chamber_send("chamber_reached", "chamber_reached",
                                           filename, state(temp, T),
                                           "Printing…", event=dict(
                                               temperature=temp, target=T))
                    else:
                        self._chamber_send("chamber_fault", "chamber_timeout",
                                           filename, state(temp, T),
                                           "Printing below target chamber "
                                           "temperature…", event=dict(
                                               kind="timeout",
                                               temperature=temp, target=T))
                ch["phase"] = "done"
            elif ch["phase"] == "none" and target > 0 and \
                    source != "purifier_idle" and (
                        temp < target if source == "purifier"
                        else temp < target - CHAMBER_TOLERANCE):
                ch.update(phase="waiting", target=target, source=source,
                          ref=temp, ref_time=now, wait_start=now,
                          announced=False, gen=ch["gen"] + 1)
                self._spawn(self._chamber_announce(ch["gen"], filename))
            elif ch["phase"] == "waiting":
                if target > 0 and source != "purifier_idle":
                    ch["target"] = target
                T = ch["target"]
                purifier_done = ch["source"] == "purifier" and \
                    source != "purifier"
                if temp >= T or purifier_done:
                    if not ch["announced"]:
                        pass    # over before it counted as a wait: silent
                    elif temp >= T:
                        self._chamber_send("chamber_reached",
                                           "chamber_reached", filename,
                                           state(temp, T), "Printing…",
                                           event=dict(temperature=temp,
                                                      target=T))
                    else:
                        # Snapmaker's wait gave up (no rise for its TIMEOUT)
                        self._chamber_send("chamber_fault", "chamber_timeout",
                                           filename, state(temp, T),
                                           "Printing below target chamber "
                                           "temperature…", event=dict(
                                               kind="timeout",
                                               temperature=temp, target=T))
                    ch["phase"] = "done"
                elif ch["ref"] is None or \
                        temp >= ch["ref"] + CHAMBER_STALL_RISE:
                    ch.update(ref=temp, ref_time=now)
                elif not ch["stall_sent"] and \
                        now - ch["ref_time"] >= CHAMBER_STALL_TIME:
                    ch["stall_sent"] = True
                    self._chamber_send(
                        "chamber_fault", "chamber_stalled", filename,
                        f"No rise in {format_duration(CHAMBER_STALL_TIME)}.",
                        f"Printer still waiting for {deg(T)} "
                        f"(currently {deg(temp)})…", event=dict(
                            kind="stalled", temperature=temp, target=T,
                            stalled=tp.Duration(CHAMBER_STALL_TIME),
                            # (kept for older templates)
                            stalled_minutes=round(CHAMBER_STALL_TIME / 60)))
        if not self._ch_device:
            return
        dev = self._status.get(DRAGONBREATH) or {}
        if not ch["used"]:
            ch["connected"] = dev.get("connected")
            return

        def heater_t() -> Optional[float]:
            t = (self._status.get(f"heater_generic {DRAGONBREATH}") or {}) \
                .get("temperature")
            return temp if t is None else float(t)

        def fault_event(kind: str, **kw: Any) -> Dict[str, Any]:
            return dict(kind=kind, waiting=ch["phase"] == "waiting",
                        target=ch.get("target"), temperature=temp,
                        heater_temperature=heater_t(), **kw)

        def next_line() -> str:
            t = heater_t()
            if ch["phase"] == "waiting":
                return (f"Printer still waiting for {deg(ch['target'])}"
                        + (f" (currently {deg(t)})…" if t is not None
                           else "…"))
            return ("Print job continuing"
                    + (f", chamber {deg(t)}…" if t is not None else "…"))
        connected = dev.get("connected")
        if ch["connected"] and connected is False:
            self._chamber_send(
                "chamber_fault", "chamber_disconnected", filename,
                "DragonBreath heater not responding, should shut off when "
                "disconnected from printer.", next_line(),
                event=fault_event("disconnected"))
        ch["connected"] = connected
        reason = str(dev.get("fault_reason") or "fault").strip()
        if dev.get("fault"):
            if ch["fault"] != reason and reason not in ch["faults"]:
                ch["faults"].add(reason)
                self._chamber_send(
                    "chamber_fault", "chamber_fault", filename,
                    f"DragonBreath heater fault: {reason}.", next_line(),
                    event=fault_event("fault", reason=reason))
            ch["fault"] = reason
        else:
            ch["fault"] = None

    def _chamber_printing(self, ch: Dict[str, Any], ps: Dict[str, Any],
                          source: str, now: float) -> bool:
        """Printing has begun in a print job whose slicer reports no
        layers (no layer count: the first layer never shows): filament has
        come out, and the file is being read on (CHAMBER_MOVING). Not
        during Snapmaker's own chamber wait, which says when it ends."""
        if (ps.get("info") or {}).get("total_layer") is not None or \
                source.startswith("purifier") or (
                    ch["phase"] == "waiting"
                    and str(ch["source"]).startswith("purifier")):
            return False
        try:
            pos = self._status["virtual_sdcard"].get("file_position")
            out = float(ps.get("print_duration") or 0.) > 0. and \
                ps.get("state") == "printing"
            pos = None if pos is None else float(pos)
        except (TypeError, ValueError):
            return False
        if pos is None or not out:
            ch["pos"] = pos
            ch["moving"] = None
            return False
        if ch.get("pos") is not None and pos > ch["pos"]:
            if ch.get("moving") is None or \
                    now - ch["moved"] > CHAMBER_STILL:
                ch["moving"] = now
            ch["moved"] = now
        ch["pos"] = pos
        return ch.get("moving") is not None and \
            now - ch["moved"] <= CHAMBER_STILL and \
            ch["moved"] - ch["moving"] >= CHAMBER_MOVING

    async def _chamber_announce(self, gen: int, filename: str) -> None:
        """"Waiting for chamber temperature", once the wait has lasted
        CHAMBER_WAIT_MIN (a wait that ended sooner sends nothing)."""
        # (this job's wait: a job cancelled in its wait and started
        # again counts from 0 again, and the old one's announcement came
        # early, then the new one's too)
        mine, job = self._ch, self._job_gen
        await asyncio.sleep(CHAMBER_WAIT_MIN)
        ch = self._ch
        if not self._job_active or ch is not mine or \
                self._job_gen != job or ch.get("gen") != gen or \
                ch["phase"] != "waiting":
            return
        target, temp, _source = self._chamber_now()
        if temp is None and target <= 0 and ch["source"] in self._ch_heaters:
            ch["phase"] = "done"    # the heater's target was taken away
            return
        ch["announced"] = True
        if temp is None:
            temp = ch["ref"] or 0.
        self._chamber_send("chamber_waiting", "chamber_waiting", filename,
                           f"Chamber {temp:.0f} °C, target "
                           f"{ch['target']:.0f} °C.", "Printer waiting…",
                           event=dict(temperature=temp, target=ch["target"]))

    def _idle_heater_faults(self) -> None:
        """The DragonBreath heater outside a print job: a fault, or losing it
        while it was heating, are safety notices at any time."""
        idle = self._db_idle
        dev = self._status.get(DRAGONBREATH) or {}
        heater = self._status.get(f"heater_generic {DRAGONBREATH}") or {}
        t = heater.get("temperature")
        target = float(heater.get("target") or 0.)
        deg = lambda x: f"{x:.0f} °C"
        now_line = "Not printing" + (f", heater {deg(float(t))}." if t
                                     is not None else ".")
        connected = dev.get("connected")
        if idle.get("connected") and connected is False and \
                idle.get("target", 0.) > 0:
            self._chamber_send(
                "chamber_fault", "chamber_disconnected", "",
                "DragonBreath heater not responding, should shut off when "
                "disconnected from printer.", now_line,
                event=dict(kind="disconnected", waiting=False, idle=True,
                           target=idle.get("target"), temperature=None,
                           heater_temperature=t))
        idle["connected"], idle["target"] = connected, target
        reason = str(dev.get("fault_reason") or "fault").strip()
        if dev.get("fault"):
            if reason not in idle.setdefault("faults", set()):
                idle["faults"].add(reason)
                self._chamber_send(
                    "chamber_fault", "chamber_fault", "",
                    f"DragonBreath heater fault: {reason}.", now_line,
                    event=dict(kind="fault", reason=reason, waiting=False,
                               idle=True,
                               target=target, temperature=None,
                               heater_temperature=t))
        else:
            idle["faults"] = set()

    def _chamber_send(self, rid: str, title: str, filename: str,
                      *lines: str,
                      event: Optional[Dict[str, Any]] = None) -> None:
        if rid not in self.rows:
            return
        self._spawn(self._send(rid, self._title(title),
                               self._lines(filename, *lines),
                               event={"chamber": event or {},
                                      "file": filename}))

    # ---- filament loaded / unloaded ----------------------------------

    def _track_filament_change(self) -> None:
        ptc = self._status["print_task_config"]
        exist = [bool(x) for x in (ptc.get("filament_exist") or [])]
        if not exist:
            return
        for ch in range(len(exist)):
            name = self._printer_filament(ptc, ch)
            if name:
                self._exist_names[ch] = name
        if self._exist_seen is None or len(self._exist_seen) != len(exist):
            self._exist_seen = exist        # seed: nothing to report yet
            return
        for ch, (was, now) in enumerate(zip(self._exist_seen, exist)):
            if was != now:
                # (a count per toolhead: one shared, a second toolhead
                # changing within the wait cancelled the first's report)
                self._exist_gen += 1
                self._exist_gens[ch] = self._exist_gen
                self._spawn(self._filament_change(ch, now, self._exist_gen))

    async def _filament_change(self, ch: int, now: bool, gen: int) -> None:
        await asyncio.sleep(FILAMENT_CHANGE_SETTLE)
        if gen != self._exist_gens.get(ch, gen):
            return      # changed again meanwhile: the newer wait reports
        ptc = self._status["print_task_config"]
        exist = [bool(x) for x in (ptc.get("filament_exist") or [])]
        if ch >= len(exist) or exist[ch] != now or self._exist_seen is None:
            return
        if self._exist_seen[ch] == now:
            return      # already reported (e.g. the same change twice)
        self._exist_seen[ch] = now
        if self._has_feeder(ch):
            # The sensor is at the feeder's inlet: its feeder says when
            # the filament is loaded into the extruder, or unloaded
            return
        await self._report_filament_change(ch, now)

    def _track_feed(self, obj: str, values: Dict[str, Any]) -> None:
        """A feeder's toolheads: a load or unload from the screen ending."""
        for key, v in (values or {}).items():
            ch = self._ext_index(key)
            if ch is None or not isinstance(v, dict) or \
                    "channel_state" not in v:
                continue
            state = str(v.get("channel_state") or "")
            was = self._feed_state.get((obj, key))
            self._feed_state[(obj, key)] = state
            if was is None or was == state:
                continue        # the first look only learns the state
            logging.info("[pushraker] %s %s: %s -> %s", obj, key, was, state)
            # Loaded is fed into the extruder: load_finish. Filament going
            # into or coming back out of the feeder (preload_*, wait_insert)
            # is neither loaded nor unloaded. An unload ends in
            # unload_finish, or, with the filament pulled out before the
            # feeder gets there, goes straight on to wait_insert
            if state == "unload_finish" or (
                    state == "wait_insert" and was.startswith("unload_")
                    and was != "unload_finish"):
                self._spawn(self._feed_change(ch, False))
            elif state == "load_finish":
                self._spawn(self._feed_change(ch, True))

    def _has_feeder(self, ch: int) -> bool:
        return any(self._ext_index(key) == ch
                   for _obj, key in self._feed_state)

    async def _feed_change(self, ch: int, now: bool) -> None:
        # The printer's filament info arrives shortly after
        await asyncio.sleep(FILAMENT_CHANGE_SETTLE)
        await self._report_filament_change(ch, now)

    async def _report_filament_change(self, ch: int, now: bool) -> None:
        said = self._fil_said.get(ch)
        if said and said[0] == now and \
                time.monotonic() - said[1] < FILAMENT_CHANGE_SAME:
            return      # the feeder and the sensor saw the same change
        self._fil_said[ch] = (now, time.monotonic())
        ptc = self._status["print_task_config"]
        if self._job_active or "filament_change" not in self.rows or \
                ("loaded" if now else "unloaded") \
                not in self.filament_change_events:
            return      # a print job's runouts and refills say it instead
        # Loaded: the printer's filament info arrives shortly after the
        # sensor; unloaded: what it had (the info may be cleared by now)
        ids = list(ptc.get("filament_spool_id") or [])
        sid = ids[ch] if ch < len(ids) else 0
        spool = await self._spool(sid) if now and self._spoolman_active() \
            else None
        remaining = self._remaining(spool)
        # Unloaded: what it had. Loaded: never the last filament's name
        # ...by the name it was loaded under, so the two match
        name = self._spool_name(spool) \
            or ("" if now else self._exist_names.get(ch, "")) \
            or self._printer_filament(ptc, ch)
        if now and name:
            self._exist_names[ch] = name
        elif not now:
            self._exist_names.pop(ch, None)
        # Loaded with nothing known about it (e.g. its tag wasn't read)
        title = self._title(
            "filament_unloaded" if not now else
            "filament_loaded" if name else "filament_loaded_unknown")
        full = self._full_weight(spool)
        left = ""
        if remaining is not None and remaining > 0:
            # 161/1000 g left: of the spool's full weight, when known
            left = f"{remaining:.0f}/{full:.0f} g left" if full else \
                f"{remaining:.0f} g left"
        body = self._lines(
            f"{self._toolhead(ch)}: {name}" if name else self._toolhead(ch),
            left)
        # The spool picture: its colour from Spoolman or the printer, the
        # amount only when Spoolman knows it
        row = dict(toolhead=self._head_shown(ch), word="",
                   status=self._loaded_status(remaining,
                                              self._full_weight(spool)),
                   needs="", remaining=remaining, full=self._full_weight(spool),
                   colour=self._spool_colour(spool, ch), name=name)
        await self._send_parts("filament_change", [(title, body, [row])],
                               event={"loaded": now,
                                      "extruder": self._ext_name(ch),
                                      "filament": {
                                          "name": name or None,
                                          "grams_left": remaining
                                          if remaining and remaining > 0
                                          else None,
                                          "grams_full": full or None,
                                          "spool_id": sid or None}})

    async def _intervention_hold(self, hold: int, what: str) -> None:
        start = time.monotonic()
        while True:
            now = time.monotonic()
            if self._status["idle_timeout"].get("state") == "Printing":
                self._cal_busy_at = now
            due = max(start, self._cal_busy_at) + INTERVENTION_HOLD
            if now >= due:
                break
            await asyncio.sleep(min(due - now, 1.))
            if hold != self._cal_hold or self._job_active:
                return      # the calibration moved on (or ended) meanwhile
        await self._send("calibration", self._title("intervention"),
                         self._lines(what, "The screen is waiting for you."),
                         camera_wait=0., event={"calibration": {
                             "name": what, "result": "intervention",
                             "waiting_for": "screen"}})

    async def _on_exception(self, excep: Dict[str, Any]) -> None:
        if fault_key(excep) == self._stale_fault:
            self._stale_fault = None    # it happened again
        self._refill_failed(excep)
        self._spawn(self._handle_exception(dict(excep)))

    async def _on_klippy_shutdown(self) -> None:
        # (found: Klipper was shut down already when the printer was
        # reached, harnesses/moonraker/shim.py)
        self._spawn(self._handle_shutdown(
            bool(getattr(self.server, "shutdown_found", False))))

    async def _on_klippy_started(self, state: Any = None, *_a: Any) -> None:
        """On a printer, Moonraker found Klipper shut down when it
        started (or connected to it again): it sends no shutdown event
        then, so this is where that is seen. `state`: what Klipper was in
        when it was found ("shutdown" up to 2023, Moonraker's KlippyState
        since). A shutdown during this very event gets Moonraker's
        shutdown event, and is told by that."""
        found = str(getattr(state, "name", state) or "").lower()
        if found == "shutdown" and self._klippy_shutdown():
            self._spawn(self._handle_shutdown(True))

    def _klipper_keep(self, state: str, message: str = "") -> None:
        """Klipper as it was last told of, kept for a restart (written
        only when it changes)."""
        if getattr(self, "_closed", False):
            # (stopping: a send that was refused for it told nobody)
            return
        self._low_load()
        told = {"state": state, "message": message} if message \
            else {"state": state}
        if told != self._klipper_told:
            self._klipper_told = told
            self._low_save()

    @staticmethod
    def _shutdown_line(webhooks: Dict[str, Any]) -> str:
        msg = str(webhooks.get("state_message") or "").strip()
        return msg.splitlines()[0] if msg else "Klipper shutdown"

    async def _shutdown_told(self) -> None:
        """Klipper's shutdown has been told: kept, so that it isn't told
        again when it is found after a restart or a lost connection."""
        wh = (await self._query({"webhooks": None})).get("webhooks") or {}
        if wh.get("state") == "shutdown":
            self._klipper_keep("shutdown", self._shutdown_line(wh))

    async def _settings_early(self) -> None:
        """Klipper found shut down by a Pushraker that has just started:
        the settings, read at Klipper's ready otherwise, are read now, so
        that its shutdown is told and goes on being repeated."""
        if self._ready_once or self.store is None:
            return
        try:
            if self.store.exists():
                await self._reload("Klipper is shut down")
        except Exception as e:
            logging.error("[pushraker] settings: %s", i18n.in_english(e))

    async def _handle_exception(self, excep: Dict[str, Any]) -> None:
        key = fault_key(excep)
        # Mute error codes: no notification of its own (a pause or a
        # cancel it causes is still told, and names it)
        code = self._code_muted(excep)
        if code:
            await self._code_skipped(excep, code)
            return
        # Not a fault after all, as this printer reports it (a backup spool
        # taken over): that notification instead
        try:
            other = self.printer.fault_row(excep)
        except Exception:
            other = None
        if other:
            other, extra = other
            if other in self.rows and not self._fault_recent(key):
                self._mark_fault(key)
                state = await self._query({"print_stats": None})
                ps = state.get("print_stats") or {}
                filename = ps.get("filename") or ""
                msg = str(excep.get("message") or "").strip()
                await self._send(other, self._title(other),
                                 self._lines(shown(filename), msg),
                                 event=dict({"kind": other,
                                             "file": shown(filename),
                                             "fault": self._fault_event(excep)},
                                            **extra))
            return
        level = int(excep.get("level") or 0)
        if level < self.min_level:
            return
        try:
            why = self.printer.fault_skip(excep)
        except Exception:
            why = None
        if why:
            self._skip("fault", f"{format_code(excep)}: {why}")
            return
        # The same fault on several indexes at once (one per toolhead):
        # one notification
        same = ("same", excep.get("id"), excep.get("code"),
                str(excep.get("message") or "").strip())
        if key in self._faults_pending or self._fault_recent(key) or \
                same in self._faults_pending or self._fault_recent(same):
            self._skip("fault", f"{format_code(excep)} already reported")
            return
        self._faults_pending.add(key)
        self._faults_pending.add(same)
        try:
            # Let a pause/cancel caused by this fault report it first
            await asyncio.sleep(self.settle_time)
            if self._fault_recent(key):
                self._skip("fault", f"{format_code(excep)} reported with the pause or cancel")
                return
            state = await self._query({"print_stats": None, "webhooks": None})
            ps = state.get("print_stats") or {}
            shutdown = (state.get("webhooks") or {}).get("state") == "shutdown"
            if shutdown:
                rid, title = "shutdown", self._title("shutdown")
            elif level <= 1:
                rid, title = "warning", self._title("warning")
            else:
                rid, title = "error", self._title("error", kind="fault")
            if rid not in self.rows:
                return
            details = self._fault_text(excep)
            filename = ps.get("filename") or ""
            if filename and ps.get("state") in ("printing", "paused"):
                details = f"{shown(filename)}\n{details}"
            else:
                filename = ""
            self._mark_fault(key)
            self._faults_sent[same] = time.monotonic()
            await self._send(rid, title, details.strip(), event={
                "kind": "fault", "file": shown(filename),
                "fault": self._fault_event(excep)})
            if shutdown:
                await self._shutdown_told()
        finally:
            self._faults_pending.discard(key)
            self._faults_pending.discard(same)

    async def _handle_shutdown(self, found: bool = False) -> None:
        """Fallback for shutdowns that never produced a coded exception.
        `found`: Klipper was shut down already when the printer was
        reached (while the connection was away, or Pushraker restarted):
        told now, unless it was told before, or Pushraker has never seen
        this printer's Klipper running (the first start, a printer just
        added: one that has stood like that for days isn't news)."""
        if found:
            await self._settings_early()
        if "shutdown" not in self.rows:
            return
        if not found:
            await asyncio.sleep(self.settle_time + 2.)
            if time.monotonic() - self._last_fault_send \
                    < self.settle_time + 10.:
                self._skip("shutdown", "already reported with its error code")
                return
        if found and self._last_fault_send and time.monotonic() \
                - self._last_fault_send < self.settle_time + 10.:
            # (a shutdown was heard as it happened a moment ago, and may
            # be this one, on its way: looked at once that is kept as told)
            await asyncio.sleep(self.settle_time + 10.)
        state = await self._query({"print_stats": None, "webhooks": None})
        wh = state.get("webhooks") or {}
        if wh.get("state") != "shutdown":
            return
        ps = state.get("print_stats") or {}
        msg = self._shutdown_line(wh)
        if found:
            self._low_load()
            was = self._klipper_told
            if was is None or (was.get("state"), was.get("message")) == \
                    ("shutdown", msg):
                self._skip("shutdown", "found shut down: " + (
                    "told before" if was else "not seen running before"))
                self._klipper_keep("shutdown", msg)
                return
        # print_stats keeps the last file name after the job: name it only
        # if the shutdown interrupted it
        filename = (ps.get("filename") or "") \
            if ps.get("state") in ("printing", "paused") else ""
        self._last_fault_send = time.monotonic()
        await self._send("shutdown", self._title("shutdown"),
                         f"{shown(filename)}\n{msg}" if filename else msg,
                         event={"kind": "shutdown", "file": shown(filename),
                                "message": msg})
        self._klipper_keep("shutdown", msg)

    # ---- print progress ------------------------------------------------

    async def _on_klippy_ready(self) -> None:
        # Standalone, the printer was switched off and on while this host
        # kept running: its first ready all the same (harnesses/moonraker/shim.py)
        first_ready = not self._ready_once or \
            bool(getattr(self.server, "new_boot", False))
        self._ready_once = True
        self._low_load()
        # Whether Pushraker has seen this printer before (a print that
        # began meanwhile is news then)
        met = self._klipper_told is not None
        self._klipper_keep("ready")
        # Klipper restarted: its macro variables are back at their defaults,
        # and macros Pushraker removed are gone from it
        self.hook_values = {}
        client = getattr(self.server, "client", None)
        if getattr(client, "macros_removed", False):
            client.macros_removed = False
        kapis: APIComp = self.server.lookup_component("klippy_apis")
        chamber = {}
        try:
            objs = await kapis.get_object_list(default=[])
        except Exception:
            objs = []
        # The harness and plugins this printer needs (downloaded once, at
        # this version: pushraker.extensions), then which printer it is
        # On a printer install, until its printer is chosen (Pushraker ›
        # Printer, Save & Apply): nothing downloaded; a plain Klipper
        # printer, and the harness that would match only named
        chosen = self._printer_chosen()
        self._detected = next((i for i in extensions.REGISTRY.wanted(
            objs, self._on_printer) if extensions.REGISTRY.catalog[i].get(
                "kind") == "harness"), "")
        try:
            plain = self._harness in printers.NO_HARNESS or not chosen
            extra = [self._harness] if self._harness and not plain else []
            # Never long: without the network, the printer is read with
            # what's here, the download carrying on (and retried) behind
            fetch = asyncio.ensure_future(self.eventloop.run_in_thread(
                functools.partial(extensions.REGISTRY.ensure, objs,
                                  self._on_printer, None, extra,
                                  harnesses=not plain)))
            try:
                await asyncio.wait_for(asyncio.shield(fetch), EXT_WAIT)
            except asyncio.TimeoutError:
                logging.info("[pushraker] harnesses and plugins: still "
                             "downloading; carrying on without them")
                fetch.add_done_callback(self._late_extensions)
            if not self._on_printer:
                # Off the printer, what a harness needs there (the Hi's
                # WebRTC library); normally already installed with the
                # harness when the printer was added
                self._spawn(self.eventloop.run_in_thread(
                    extensions.REGISTRY.ensure_requirements, objs, False,
                    extra))
        except Exception as e:
            logging.error("[pushraker] harnesses and plugins: %s",
                          i18n.in_english(e))
        with extensions.excluding(self._plugins_off()):
            self.printer = guarded(printers.detect(
                objs, self._on_printer,
                self._harness if chosen else "moonraker"))
        if not self._on_printer:
            self.printer.remote_host = self._host
        self._printer_known = not self._ext_missing(objs)
        if not self._ext_retrying and self._ext_missing(objs):
            # Not downloaded (no network yet): tried again in the
            # background, and the printer picked again when it arrives
            self._ext_retrying = True
            self._spawn(self._retry_extensions(list(objs)))
        # Zmod, Kiln OS, the FLSUN T1: their own print recovery (makes the
        # Power loss recovery row available)
        await self.printer.find_recovery(self._query)
        await self.printer.find_model(self._query)
        self._status_seen = False
        try:
            info = await kapis.get_klippy_info()
            self._klipper_version = (info or {}).get("software_version")
            self._hostname = str((info or {}).get("hostname") or "")
        except Exception:
            self._klipper_version = None
        self._spawn(self._discover_cameras())
        # New supported hardware: after the plugins are sorted out (ensure),
        # in the background (a send never holds up the start)
        self._spawn(self._hardware_check(list(objs)))
        # A light switched on for a picture before a restart: put back
        self._light_request = self._light_looked = False
        self._same_host = {}
        self._light_section = {}
        self._spawn(self._light.recover())
        self._light_look()
        if first_ready:
            logging.info("[pushraker] printer: %s (drivers: %s, "
                         "extruders: %d)", self.printer.name,
                         ", ".join(self.printer.drivers) or "none",
                         len(self.printer.extruders))
        if self.store is not None:
            # The printer, its webcams and Spoolman are known now
            self.store.unavailable = tuple(self.printer.rows_unavailable)
            try:
                if not self.store.exists():
                    # A settings file to edit by hand from the start: the
                    # older setup's settings when the harness names them,
                    # else this printer's defaults
                    self.store.save(self._first_settings())
                    logging.info("[pushraker] wrote %s",
                                 self.store.settings_path)
                await self._reload("klippy ready")
            except Exception as e:
                logging.error("[pushraker] settings: %s", i18n.in_english(e))
        if first_ready:
            self._taken_back_late()
        # (its setting is read by now)
        self._macros_look()
        for obj in list(self.printer.drivers) + self.printer.extruders:
            self._status.setdefault(obj, {})
        # multiACE: its plugin (plugins/ace) reads it
        self._ace_on = self.printer.ace_mod is not None
        await self.printer.find_mmu(self._query)
        # The MMU's web panel: where it answers, looked for in the
        # background (never holding up Klipper's ready)
        self._mmu_ui_found = []
        if getattr(self.printer, "mmu_mods", None):
            me = self._mmu_look = asyncio.ensure_future(
                self._look_for_mmu_ui())
            self._tasks.add(me)
            me.add_done_callback(self._tasks.discard)
        self._runout_sensors = self.printer.runout_sensors()
        for obj in self._runout_sensors:
            self._status.setdefault(obj, {})
        self._runout_state, self._runout_at = {}, {}
        self._afc_on = "AFC" in objs
        self._hh_on = "mmu" in objs
        # Happy Hare's filament changes and loads (_track_hh): what it was
        # at the last update, and the change under way
        self._hh_op: Optional[str] = None
        self._hh_fil: Optional[str] = None
        self._hh_gate: Optional[int] = None
        self._hh_change: Optional[Dict[str, Any]] = None
        # AFC lanes (plugins/afc): subscribed through the printer's
        # status_fields
        self._afc_lanes = list(self.printer.afc_lanes)
        for obj in ([self.printer.afc_mod.OBJECT] if self._afc_lanes
                    else []) + \
                self._afc_lanes:
            self._status.setdefault(obj, {})
        self._feeds = [o for o in objs if o.startswith(FEED_PREFIX)]
        for obj in self._feeds:
            self._status.setdefault(obj, {})
        # MMUs' objects (plugins: pushraker.mmu)
        for obj in self.printer.status_fields:
            self._status.setdefault(obj, {})
        # Subscribed whether or not their rows are on: the rows can be
        # turned on from the page at any time (the objects are cheap)
        if True:
            self._ch_heaters = self.printer.chamber_heaters()
            self._ch_sensor = bool(self.printer.chamber_sensor) and \
                self.printer.chamber_sensor in objs
            self._ch_purifier = "purifier" in objs
            self._ch_device = DRAGONBREATH in objs
            chamber = dict(
                {h: ["temperature", "target"] for h in self._ch_heaters},
                **({self.printer.chamber_sensor: ["temperature"]}
                   if self._ch_sensor else {}),
                **({"purifier": ["power_detected", "desired_chamber_temp"]}
                   if self._ch_purifier else {}),
                **({DRAGONBREATH: ["fault", "fault_reason", "connected"]}
                   if self._ch_device else {}))
            for obj in chamber:
                self._status.setdefault(obj, {})
        with extensions.excluding(self._plugins_off()):
            self._dryers = [dryers.DryerWatch(a)
                            for a in dryers.find(objs)]
        for w in self._dryers:
            for obj in dryers.subscriptions(w.adapter):
                self._status.setdefault(obj, {})
        try:
            status = await kapis.subscribe_objects(self._with_printer_fields(
                dict({"print_stats": ["state", "filename", "info",
                                      "print_duration", "total_duration",
                                      "filament_used"],
                      "virtual_sdcard": ["progress", "file_position"],
                      "exclude_object": ["objects", "current_object",
                                         "excluded_objects"],
                      **{d: ["temperature"] for d in self.printer.drivers},
                      # Always: the runout hold and the backup-spool switch
                      # read the toolhead map and the refill settings from
                      # it, with or without Spoolman
                      **({"print_task_config": PTC_FIELDS}
                         if self.printer.toolhead_map else {}),
                      **{e: NOZZLE_FIELDS for e in self.printer.extruders}},
                     **({"machine_state_manager": ["main_state",
                                                   "action_code"]}
                        if "machine_state_manager" in objs else {}),
                     **{"idle_timeout": ["state"]},
                     **{"toolhead": ["extruder"]},
                     **{f: None for f in self._feeds},
                     **{r: ["filament_detected", "enabled"]
                        for r in self._runout_sensors},
                     **{o: f for w in self._dryers
                        for o, f in dryers.subscriptions(w.adapter).items()},
                     **chamber)),
                *((self._on_status_update,) if self._status_cb else ()),
                default={})
        except Exception as e:
            logging.error("[pushraker] subscribe failed: %s",
                          i18n.in_english(e))
            status = {}
        # The print as it was when last heard of (_catch_up)
        before = dict(self._status["print_stats"])
        for obj in self._status:
            self._status[obj].update(status.get(obj) or {})
        self.printer.adjust_status(status, self._status)
        # Each runout sensor as it is now: Moonraker only sends what
        # changes, so the first thing heard of a loaded sensor is that its
        # filament is gone
        for obj in self._runout_sensors:
            self._track_runout(obj, self._status[obj].get(
                "filament_detected"))
        # Klipper restarted: the calibration it was in is over, unsaid. A
        # calibration still running (subscribed again after a save) is
        # kept, for its end to be told
        # (from this reply only: what was known before the restart says
        # nothing about now)
        try:
            still = int((status.get("machine_state_manager") or {}).get(
                "main_state"))
        except (TypeError, ValueError, AttributeError):
            still = None
        if still is None or still != self._calibrating:
            self._calibrating = self._cal_action = None
        self._ace_src = self._ace_sources()
        if self.printer.afc:
            self.printer.afc.seed(self._status)
        # Each MMU's error as it stands now: what later updates are
        # compared with (left to the first update, that update's own
        # error was taken as the starting point and never sent)
        self._mmu_err = {}
        self._mmu_heard.clear()
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            if callable(getattr(mod, "mmu_error", None)):
                self._track_mmu_error(mod)
        if self._hh_mod() is not None:
            # Happy Hare as it is now: what later updates are compared with
            m = self._status.get("mmu") or {}
            self._hh_op = str(m.get("operation") or "")
            self._hh_fil = str(m.get("filament") or "")
            try:
                g = int(m.get("gate"))
            except (TypeError, ValueError):
                g = -1
            self._hh_gate = g if g >= 0 else None
        self._exist_seen = None
        self._exist_gen += 1
        self._exist_gens = {}
        self._track_filament_change()
        # What the dryers say now isn't news (their first reading)
        for w in list(self._dryers):
            try:
                w.update(dryers.reading(w.adapter, self._status),
                         self.dryer_humidity)
            except Exception as e:
                self._dryer_raised(w, e)
        self._feed_state.clear()
        for obj in self._feeds:
            self._track_feed(obj, self._status[obj])
        self._cal_hold += 1
        ps = self._status["print_stats"]
        # What happened to the print while the printer couldn't be reached
        # (standalone): told once, here
        # ...or while Pushraker restarted: the print it followed before, by
        # its record on disk, compared the same way
        kept = self._kept_print(ps)
        if kept is not None:
            before = kept
        began = met and self._began_unseen(ps)
        other = await self._catch_up(before, first_ready, kept is not None)
        if ps.get("state") in ("printing", "paused"):
            fn = ps.get("filename") or ""
            if self._job_active and kept is None:
                # The same job, Klipper back mid-print (a FIRMWARE_RESTART
                # of an MCU, a reconnect): its tracking carries on (job
                # number, layer times, pauses, time left)
                await self._caught_up(before)
            else:
                # Started before Moonraker: track it without re-notifying
                # It waits for someone now, and nobody was told (at
                # Pushraker's own start only of a printer it followed
                # before: one found paused for the first time isn't news)
                paused = ps.get("state") == "paused" and \
                    (not first_ready or kept is not None) and \
                    (other or before.get("state") != "paused")
                self._print_join(ps, other, "printing" if paused
                                 else str(ps["state"]))
                await self._start_job(fn, query=False)
                # (its emails: this file's thread if it has one from
                # before a restart, never the print before's)
                self._thread_start(fn, not began)
                if began and not paused:
                    self._spawn(self._started_unseen(
                        fn, self._print_facts(ps)["start"],
                        self._job_number))
                self._start_filament_watch(fn, self._progress(),
                                           check_start=False)
                if paused and self._job_active:
                    await self._on_job_event(JobEvent.PAUSED, before,
                                             dict(ps), found=True)
                elif kept is not None and not other and self._job_active \
                        and before.get("state") == "paused" \
                        and ps.get("state") == "printing":
                    # (resumed while Pushraker restarted)
                    await self._on_job_event(JobEvent.RESUMED, before,
                                             dict(ps))
        elif ps.get("state"):
            if self._job_active and not self._job_done_sent and \
                    ps.get("state") in ("complete", "cancelled", "error"):
                # It ended while the printer couldn't be reached
                # (standalone): reported now, with how long ago (the job's
                # values kept for it until then)
                self._spawn(self._report_unseen_end(dict(ps)))
            else:
                self._job_active = False
            # (a print that ended while Pushraker wasn't looking: its
            # Mute this print link is good for nothing more)
            if ps["state"] in LIVE_ENDS and self._print_is(ps):
                self._print_over()
            elif ps["state"] not in LIVE_ENDS:
                self._print_gone()
            self._mute_end()
        if ps.get("state"):
            # (no answer: whether something prints isn't known, so nothing
            # that belongs to the print is brought to its end)
            self._onemsg_settle(ps)
        self._maint_look = True
        self._maint_poke()
        # A print that ended just before a restart: its Bed cooled
        self._spawn(self._resume_bed_watch())
        # Not while a print job runs: nothing is waiting to be resumed
        # then (Zmod's record is there during every print job, and read
        # as "interrupted" when Moonraker restarts soon after a boot)
        if first_ready and "power_loss" in self.rows and \
                ps.get("state") not in ("printing", "paused") and \
                self._booted_recently():
            if self.printer.power_loss_env_paths:
                self._spawn(self._check_power_loss())
            elif self.printer.recovery:
                self._spawn(self._check_interrupted())
        if first_ready:
            self._spawn(self._check_printer_on())
        elif getattr(self.server, "same_klipper", False) or \
                self._quiet_ready:
            # Standalone, back after losing the connection: Klipper itself
            # didn't restart (harnesses/moonraker/shim.py); or the harness arrived
            # late (_retry_extensions)
            pass
        elif "klipper_restart" in self.rows:
            self._spawn(self._send(
                "klipper_restart", self._title("klipper_restart"),
                "The printer is ready again."))

    async def _repick(self) -> bool:
        """A plugin installed or removed: the printer and its plugins
        worked out again now, as at Klipper's ready but quietly (no
        "Klipper restarted"). False when Klipper isn't running: its next
        start does it; or when a print is: done once it's over (it starts
        the runout sensors, the macros' values and the MMU's state over)."""
        if not self.printer.objects or compat.klippy_shutdown(self.server):
            return False
        if self._busy():
            self._repick_later()
            return False
        self._quiet_ready = True
        try:
            await self._on_klippy_ready()
        except Exception as e:
            logging.warning("[pushraker] plugins: %s", i18n.in_english(e))
            return False
        finally:
            self._quiet_ready = False
        return True

    def _repick_later(self) -> None:
        if not self._repick_waits:
            self._repick_waits = True
            logging.info("[pushraker] the printer is picked again when the "
                         "print is over")
            self._spawn(self._repick_after())

    async def _until_idle(self) -> None:
        """Waits until the print is over (seen twice in a row)."""
        free = 0
        while free < 2:
            await asyncio.sleep(REPICK_POLL)
            free = 0 if self._busy() else free + 1

    async def _repick_after(self) -> None:
        try:
            await self._until_idle()
        finally:
            self._repick_waits = False
        await self._repick()

    def _ext_harnesses(self) -> bool:
        """Whether a harness may be downloaded: only once the printer is
        chosen, and not when the user chose none (the generic connector).
        Nothing else is put on the machine without the user's consent."""
        return self._printer_chosen() and \
            self._harness not in printers.NO_HARNESS

    def _ext_missing(self, objs: Sequence[str]) -> List[str]:
        """What this printer needs and doesn't have, of what may be
        downloaded now (no harness before the printer is chosen)."""
        reg = extensions.REGISTRY
        ok = self._ext_harnesses()
        return [i for i in reg.missing(objs, self._on_printer)
                if ok or reg.catalog[i].get("kind") != "harness"]

    def _late_extensions(self, fetch: "asyncio.Future") -> None:
        """Klipper ready's download, finished after it carried on: the
        printer picked again with what arrived."""
        if fetch.cancelled() or fetch.exception() is not None or \
                not fetch.result():
            return
        self._ext_retrying = False      # (_retry_extensions stops)
        self._spawn(self._ready_again(fetch.result()))

    async def _ready_again(self, done: List[str]) -> None:
        logging.info("[pushraker] downloaded %s: picking the printer again",
                     ", ".join(done))
        await self._repick()

    async def _retry_extensions(self, objs: List[str]) -> None:
        """A harness or plugin this printer needs that couldn't be
        downloaded at Klippy ready: tried again, less and less often; once
        it's here, Klippy ready runs again (no Klipper restarted sent;
        after the print, when there's one)."""
        self._ext_retrying = True
        try:
            for n, delay in enumerate(EXT_RETRY):
                await asyncio.sleep(delay)
                done = await self.eventloop.run_in_thread(functools.partial(
                    extensions.REGISTRY.ensure, objs, self._on_printer,
                    harnesses=self._ext_harnesses()))
                if not self._ext_retrying:
                    return              # (the late download did it)
                # (one running on its earlier copy works: tried again,
                # nothing to report)
                left = [i for i in self._ext_missing(objs)
                        if not extensions.REGISTRY.stale(i)]
                if n == 0 and left:
                    # Still not here a minute on (not just a slow boot)
                    self._pushraker_error(
                        i18n.t("srv.cmp.undownloaded",
                               names=", ".join(left)),
                        i18n.t("srv.cmp.undownloaded.why"), key="ext:" + ",".join(left))
                # (nothing missing any more: another printer's download
                # brought it)
                if (done or not self._ext_missing(objs)) and \
                        not compat.klippy_shutdown(self.server):
                    logging.info("[pushraker] downloaded %s: picking the "
                                 "printer again", ", ".join(done) or "already")
                    await self._repick()
                    return
                if not self._ext_missing(objs):
                    return
        finally:
            self._ext_retrying = False

    def _chosen_cameras(self) -> Set[str]:
        """The cameras the settings use (the default and per notification):
        always offered, whatever they give."""
        s = getattr(self, "settings", None) or {}
        out = {str(s.get("camera") or "")}
        for tpl in (s.get("templates") or {}).values():
            if isinstance(tpl, dict) and tpl.get("camera"):
                out.add(str(tpl["camera"]))
        out.discard("")
        return out

    async def _check_webcams(self) -> None:
        """Moonraker's webcams whose snapshot address gives no JPEG or PNG
        (the same probe as discovery), once per Klippy ready: not offered
        (_env). Only an explicit snapshot address is asked; one made from a
        stream (an MJPEG stream's first frame) is left alone."""
        bad: Set[str] = set()
        try:
            wc = self.server.lookup_component("webcam", None)
            found = wc.get_webcams() if wc is not None else {}
            if inspect.isawaitable(found):
                found = await found
            for name, cam in dict(found).items():
                snap = str(getattr(cam, "snapshot_url", "") or "")
                if not snap or not getattr(cam, "enabled", True):
                    continue
                try:
                    url = await cam.get_snapshot_url(convert_local=False)
                except Exception:
                    url = snap if "://" in snap else \
                        f"http://{discover.netloc(self._host)}/" + snap.lstrip("/")
                url = await self.eventloop.run_in_thread(
                    discover.local_url, url, self._host)
                if not await self.eventloop.run_in_thread(PROBE_IMAGE, url):
                    bad.add(str(name))
        except Exception as e:
            logging.warning("[pushraker] webcam check: %s", i18n.in_english(e))
            return
        self._bad_webcams = bad
        if bad:
            logging.info("[pushraker] webcams with no snapshot picture, not "
                         "offered unless chosen: %s", ", ".join(sorted(bad)))

    async def _discover_cameras(self) -> None:
        """Camera servers Moonraker doesn't know (pushraker.discover), once
        per Klippy ready: they appear in the camera choices; none is ever
        chosen for the user."""
        self._found_cams = {}
        self._cams_checked = False
        await self._check_webcams()
        try:
            known = [c.get("snapshot", "") for c in
                     (await self._env()).cameras.values()]
            found = await self.eventloop.run_in_thread(
                FIND_CAMERAS, known) if self._on_printer else \
                await self.eventloop.run_in_thread(
                    functools.partial(FIND_CAMERAS, known, host=self._host))
        except Exception as e:
            logging.warning("[pushraker] camera discovery: %s",
                            i18n.in_english(e))
            found = {}
        self._found_cams = found
        if found:
            self.env = await self._env()
            logging.info("[pushraker] cameras Moonraker doesn't list: %s",
                         ", ".join(f"{n} ({cam_shown(c['snapshot'])})"
                                   for n, c in found.items()))
        self._cams_checked = True
        if self.settings is not None:
            was = self.settings.get("camera")
            self.settings = self._in_use(self.settings)
            if found or self.settings.get("camera") != was:
                # The settings were applied while the cameras were still
                # looked for (Klipper's ready), without these: a found
                # camera somebody chose, or the default one, gave no
                # pictures until the next save
                await self._reload("cameras found")
        await self._discover_web_pages()

    async def _discover_web_pages(self) -> None:
        """The printer's web pages (pushraker.discover.web_pages), once per
        Klippy ready, leaving out Moonraker's port and the cameras'."""
        skip = set()
        try:
            skip.add(int(self.server.get_host_info().get("port") or 7125))
        except Exception:
            skip.add(7125)
        for cam in self.env.cameras.values():
            m = re.match(r":(\d+)", str(cam.get("stream") or ""))
            if m:
                skip.add(int(m.group(1)))
        try:
            self._web_pages = await self.eventloop.run_in_thread(
                FIND_WEB_PAGES, sorted(skip)) if self._on_printer else \
                await self.eventloop.run_in_thread(functools.partial(
                    FIND_WEB_PAGES, sorted(skip), host=self._host))
        except Exception as e:
            logging.warning("[pushraker] web page discovery: %s",
                            i18n.in_english(e))
            return
        if self._web_pages:
            logging.info("[pushraker] web pages: %s", ", ".join(
                f"{p['name']} (port {p['port']})" for p in self._web_pages))

    async def _on_status_event(self, data: Dict[str, Any],
                               *_: Any) -> None:
        """server:status_update (older Moonraker): every object any
        component subscribed to; ours are picked out like a callback's."""
        if isinstance(data, dict) and self._ready_once:
            await self._on_status_update(data, None)

    async def _on_status_update(
        self, data: Dict[str, Any], _eventtime: Optional[float]
    ) -> None:
        if not self._status_seen:
            # Once per Klippy ready: proof the subscription works, and which
            # way this Moonraker delivers it
            self._status_seen = True
            logging.info("[pushraker] status updates arriving (%s): %s",
                         "callback" if self._status_cb
                         else "server:status_update",
                         ", ".join(sorted(o for o in data
                                          if o in self._status)) or "-")
        for obj, values in data.items():
            if obj in self._status and isinstance(values, dict):
                self._status[obj].update(values)
        self.printer.adjust_status(data, self._status)
        if self._ppw is not None and not self._pp_sent:
            self._ppw.status(data)
        ps = self._status["print_stats"]
        if "print_task_config" in data and self._job_active:
            self._check_spool_switch()
        idle = (data.get("idle_timeout") or {}).get("state")
        if idle == "Printing" or (idle == "Ready" and self._idle_was == "Printing"):
            # Busy, or busy until just now: the intervention hold counts
            # from the moment Klipper went idle
            self._cal_busy_at = time.monotonic()
        if idle:
            self._idle_was = idle
        if "machine_state_manager" in data:
            self._track_calibration()
            self._track_preprint()
        if "filament_exist" in (data.get("print_task_config") or {}):
            self._track_filament_change()
        for obj in self._feeds:
            if obj in data:
                self._track_feed(obj, data[obj])
        for obj in self._runout_sensors:
            if "filament_detected" in (data.get(obj) or {}):
                self._track_runout(obj, data[obj]["filament_detected"])
        if ACE_OBJECT in data:
            self._track_ace()
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            if getattr(mod, "OBJECT", None) in data and \
                    callable(getattr(mod, "mmu_error", None)):
                self._track_mmu_error(mod)
        if self.printer.afc and (self.printer.afc_mod.OBJECT in data or any(
                o in data for o in self._afc_lanes)):
            self._track_afc()
        if "mmu" in data and self._hh_mod() is not None:
            self._track_hh()
        for w in list(self._dryers):
            try:
                if any(o in data for o in dryers.subscriptions(w.adapter)):
                    self._track_dryer(w)
            except Exception as e:
                self._dryer_raised(w, e)
        if self._job_active and self._ch:
            self._track_chamber()
        elif self._ch_device and (DRAGONBREATH in data or
                                  f"heater_generic {DRAGONBREATH}" in data):
            # Not printing (drying, a preheat): its faults all the same
            self._idle_heater_faults()
        if self._job_active:
            self._custom_events(data)
            self._print_tick(ps)
            self._onemsg_tick()
        # Hot drivers: at any time (a calibration or a macro runs them too),
        # once, then again after they've cooled DRIVER_COOL below the limit
        if "driver_hot" in self.rows and \
                any(d in data for d in self.printer.drivers):
            self._check_drivers(ps)
        if not self._job_active or ps.get("state") != "printing":
            return
        self._light_ahead()
        filename = ps.get("filename") or ""
        if "upcoming_pause" in self.rows and self._job_pauses:
            self._upcoming_pause(filename)
        if self._by_object and not self._objects():
            # No EXCLUDE_OBJECT markers (label objects off): nothing to
            # track per object, so it's reported like a by-layer job
            self._by_object = False
            logging.info("[pushraker] no object markers in %s: "
                         "reported as one job", shown(filename))
        if self._layer1_pd is None:
            # Before anything sent at layer 1, so its text and its
            # template's job.time see the same time left
            layer = (ps.get("info") or {}).get("current_layer")
            if layer is not None and int(layer) >= 1:
                self._layer1_pd = float(ps.get("print_duration") or 0.)
        if self._pace_from is None and self._job_pauses:
            here, layer = self._here()
            if here is not None and self._begun(here, layer):
                self._pace_from = (
                    float(ps.get("print_duration") or 0.), here)
        if not self._pp_sent:
            # Layer 1 began: the start routine is over, even if a chosen
            # calibration was skipped (a toolhead already calibrated)
            layer = (ps.get("info") or {}).get("current_layer")
            if layer is not None and int(layer) >= 1:
                self._preprint_done(filename)
        # (passed while the notification is off: it has been, and turning
        # it on later in the print doesn't send it)
        if not self._layer_started_sent:
            # Layer 1 begins once the start routine (homing, bed mesh,
            # flow calibration) is over: time to watch the first layer
            layer = (ps.get("info") or {}).get("current_layer")
            if layer is not None and int(layer) >= 1:
                self._layer_started_sent = True
                if "layer_started" in self.rows:
                    self._spawn(self._send(
                        "layer_started", self._title("layer_started"),
                        self._lines(shown(filename), self._time_left())))
        if self._by_object:
            self._track_objects(filename)
        elif not self._first_layer_sent:
            layer = (ps.get("info") or {}).get("current_layer")
            if layer is not None and int(layer) > self.layers_complete:
                self._first_layer_sent = True
                if "first_layer" in self.rows:
                    self._spawn(self._send(
                        "first_layer", self._title(
                            "first_layer",
                            ordinal=ORDINALS[self.layers_complete]),
                        self._lines(shown(filename), self._time_left()),
                        event={"layer": self.layers_complete}))
        pct = self._progress() * 100.
        # Each mark slot (named 25, 50, 75) at its own percentage
        vals = cfgmod.progress_values(self.settings)
        if vals != self._milestone_vals:
            # A mark's percentage changed during the print: sent when the
            # print reaches it, never for a moment already past
            for m, v in vals.items():
                if v != (self._milestone_vals or {}).get(m):
                    if v <= pct:
                        self._milestones_sent.add(m)
                    else:
                        self._milestones_sent.discard(m)
            self._milestone_vals = vals
        crossed = [m for m in MILESTONES
                   if vals[m] <= pct and m not in self._milestones_sent]
        if crossed:
            # Only report the highest one if several were crossed at once
            self._milestones_sent.update(crossed)
            for m in sorted(crossed, key=lambda x: vals[x], reverse=True):
                if f"progress_{m}" in self.rows:
                    self._spawn(self._send(
                        f"progress_{m}", self._title("progress", pct=vals[m]),
                        self._lines(shown(filename), self._time_left()),
                        event={"progress": vals[m]}, key="progress"))
                    break
        if "status_report" in self.rows:
            self._status_report(filename, pct)

    def _status_report(self, filename: str, pct: float) -> None:
        """Every report_interval minutes of print time (print_duration,
        which Klipper stops while paused), the first one an interval after
        the job started; none at the very end."""
        pd = float(self._status["print_stats"].get("print_duration") or 0.)
        if self._report_next is None:
            self._report_next = pd + self.report_interval * 60.
            return
        if pd < self._report_next or pct >= 100.:
            return
        self._report_next = pd + self.report_interval * 60.
        info = self._status["print_stats"].get("info") or {}
        layer, total = info.get("current_layer"), info.get("total_layer")
        parts = [f"{pct:.0f}% complete"]
        if self._by_object and self._obj_cur:
            parts.append(self._object_info(self._obj_cur)["name"])
        if layer:
            parts.append(f"layer {int(layer)}"
                         + (f" of {int(total)}" if total else ""))
        self._spawn(self._send(
            "status_report", self._title("status_report"),
            self._lines(shown(filename), ", ".join(parts) + ".",
                        self._time_left())))

    def _sliced_at(self, filename: str) -> Optional[datetime.datetime]:
        """When the slicer wrote the file (its header): in UTC when the
        slicer says so, else as written (the slicer's own clock). Runs in a
        thread: it reads the file."""
        if not filename:
            return None
        try:
            fm = self.server.lookup_component("file_manager")
            path = os.path.join(fm.get_directory("gcodes"), filename)
            with open(path, "rb") as f:
                m = RX_SLICED.search(f.read(HEADER_HEAD))
            if m is None:
                return None
            hms = m.group(2).decode()
            at = datetime.datetime.strptime(
                m.group(1).decode() + " " + hms,
                "%Y-%m-%d %H:%M:%S" if hms.count(":") == 2
                else "%Y-%m-%d %H:%M")
            return at.replace(tzinfo=datetime.timezone.utc) \
                if m.group(3) else at
        except Exception as e:
            logging.warning("[pushraker] could not read %s: %s",
                            shown(filename), i18n.in_english(e))
            return None

    async def _scan_job_file(self, filename: str, layer: int) -> None:
        """What the job's file says: by object, slicer; and the search of
        all of it for M73 and pauses begun, when something needs them.
        Nothing waits for that here."""
        # The last job's search ends; nothing of that file is left
        self._job_file_stop.set()
        self._job_file_stop = threading.Event()
        self._job_file, self._job_read = None, {}
        self._job_m73, self._job_pauses = [], jobfile.Pauses()
        self._upcoming_sent = set()
        run = self.eventloop.run_in_thread
        if not self._on_printer:
            # Standalone: the file is still being downloaded; read once
            # it's here (_on_file_ready), not before
            try:
                fm = self.server.lookup_component("file_manager")
                if not os.path.exists(os.path.join(
                        fm.get_directory("gcodes"), filename)):
                    # Nothing of the last job's file until this one's is
                    # here (or for good, if it never arrives)
                    self._by_object = False
                    self._job_sliced = None
                    self._job_slicer = {}
                    return
            except Exception:
                pass
        self._by_object = await run(self._is_by_object, filename)
        self._job_sliced = await run(self._sliced_at, filename)
        self._job_slicer = await run(self._slicer_settings, filename)
        if filename:
            stop = self._job_file_stop
            # (in a thread: every text is parsed, the first time)
            needs = await run(self._file_needs, self._file_texts())
            if stop is not self._job_file_stop:
                return              # another print job began meanwhile
            self._job_file = (filename, layer)
            self._job_file_read(needs | self._file_settings())

    @staticmethod
    def _file_needs(texts: Sequence[str]) -> Set[str]:
        """What these templates read that only the whole file says."""
        out: Set[str] = set()
        for text in texts:
            if "job" not in text:
                continue
            for root, path in jj.chains(text):
                if root != "job":
                    continue
                # (job itself, or a key worked out: anything)
                if not path or RX_NEEDS_PAUSES.fullmatch(path[0]):
                    out.add(jobfile.PAUSES)
                if not path or path[:3] == ["time", "remaining", "m73"]:
                    out.add(jobfile.M73)
            # ...or it may read the M73 one, by a key worked out, a loop
            if jobfile.M73 not in out and "time" in text and \
                    jj.open_ended(text, "job", ["time", "remaining"]):
                out.add(jobfile.M73)
        return out

    def _file_wants(self) -> Set[str]:
        """What the notifications that are on, and the settings, need from
        the whole file."""
        return self._file_needs(self._file_texts()) | self._file_settings()

    def _file_settings(self) -> Set[str]:
        out: Set[str] = set()
        if {"paused", "upcoming_pause"} & set(self.rows):
            out.add(jobfile.PAUSES)
        # Every time left there is, the status card's too
        if self._time_method() == "m73":
            out.add(jobfile.M73)
        return out

    def _file_texts(self) -> List[str]:
        """The texts and conditions of the notifications that are on."""
        texts: List[str] = []
        live = {cfgmod.OPTION_KEYS.get(r, r) for r in self.rows}
        for key, t in cfgmod.TEMPLATE.items():
            if t[1] in live or key in live:
                tpl = self._template(key)
                texts += [str(tpl.get("title") or ""),
                          str(tpl.get("contents") or "")]
        for c in (self.settings or {}).get("custom") or []:
            if cfgmod.custom_rid(c["name"]) in live:
                texts += [str(c.get("title") or ""),
                          str(c.get("contents") or "")]
                if c.get("when"):
                    texts.append(cfgmod.when_template(c["when"]))
        return texts

    def _job_file_read(self, want: Set[str]) -> None:
        """Search the job's file for these, unless that's been done or is
        going on: one pass for all of them."""
        want = {w for w in want if w not in self._job_read}
        if not want or self._job_file is None:
            return
        task = self._spawn(self._job_file_scan(
            frozenset(want), *self._job_file, self._job_file_stop))
        self._job_read_at = time.monotonic()
        for w in want:
            self._job_read[w] = task

    async def _job_file_scan(self, want: FrozenSet[str], filename: str,
                             layer: int, stop: threading.Event) -> None:
        began = time.monotonic()
        try:
            fm = self.server.lookup_component("file_manager")
            path = os.path.join(fm.get_directory("gcodes"), filename)
            marks, pauses = await self.eventloop.run_in_thread(
                jobfile.scan, path, want, stop.is_set)
        except Exception as e:
            logging.warning("[pushraker] could not read %s: %s",
                            shown(filename), i18n.in_english(e))
            return
        if stop.is_set():
            return                  # another print job's turn
        logging.info("[pushraker] %s searched for %s in %.1f s",
                     shown(filename), " and ".join(sorted(want)),
                     time.monotonic() - began)
        if jobfile.M73 in want:
            self._job_m73 = marks
        if jobfile.PAUSES not in want:
            return
        self._job_pauses = pauses
        if pauses:
            logging.info("[pushraker] %s has %d pause(s) in the "
                         "file: %s", shown(filename), len(pauses),
                         ", ".join(f"layer {p['layer']} @{p['offset']}"
                                   for p in pauses))
        # Upcoming pause: a job joined part-way (Moonraker restarted) has
        # already had the ones it is past or inside the window of
        self._upcoming_sent |= {
            i for i, p in enumerate(pauses)
            if p["layer"] and layer >= 1
            and layer >= p["layer"] - self.upcoming_layers}
        if self._pause_now is not None:
            self._pause_known()     # paused before anything needed them

    async def _job_file_need(self, want: Set[str], wait: float) -> bool:
        """These from the job's file, searched for now if they weren't at
        its start (a setting changed since). False: not done `wait` seconds
        after it began (so two waits aren't twice as long); it goes on."""
        self._job_file_read(want)
        tasks = {t for w, t in self._job_read.items()
                 if w in want and not t.done()}
        if not tasks:
            return True
        _done, left = await asyncio.wait(tasks, timeout=max(
            0., self._job_read_at + wait - time.monotonic()))
        return not left

    async def _on_file_ready(self, filename: str) -> None:
        """Standalone: the job's file arrived after the job started (its
        first print here): read it now for the rest of the job."""
        if not self._job_active or filename != self._job_filename:
            return
        job = self._job_number
        try:
            await self.eventloop.run_in_thread(self._read_meta, filename)
            if job != self._job_number or not self._job_active:
                return      # over, or the next print: not this file's
            self._gcode_bytes = self._get_gcode_bytes(filename)
            layer = int((self._status["print_stats"].get("info") or {})
                        .get("current_layer") or 0)
            sent = set(self._upcoming_sent)
            await self._scan_job_file(filename, layer)
            self._upcoming_sent |= sent
            tasks = set(self._job_read.values())
            if tasks:
                await asyncio.wait(tasks)
            logging.info("[pushraker] %s read after its download",
                         shown(filename))
        except Exception as e:
            logging.warning("[pushraker] reading %s: %s", shown(filename),
                            i18n.in_english(e))

    def _is_by_object(self, filename: str) -> bool:
        """Whether the slicer's config block (at the end of the file) says
        the print job is by object. Runs in a thread: it reads the file."""
        if not filename:
            return False
        try:
            fm = self.server.lookup_component("file_manager")
            path = os.path.join(fm.get_directory("gcodes"), filename)
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - CONFIG_TAIL))
                return RX_BY_OBJECT.search(f.read()) is not None
        except Exception as e:
            logging.warning("[pushraker] could not read %s: %s",
                            shown(filename), i18n.in_english(e))
            return False

    def _slicer_settings(self, filename: str) -> Dict[str, str]:
        """The slicer's "; key = value" settings at the end of the file.
        Runs in a thread: it reads the file."""
        if not filename:
            return {}
        try:
            fm = self.server.lookup_component("file_manager")
            path = os.path.join(fm.get_directory("gcodes"), filename)
            with open(path, "rb") as f:
                f.seek(max(0, os.path.getsize(path) - CONFIG_TAIL))
                return tp.slicer_settings(f.read())
        except Exception as e:
            logging.warning("[pushraker] could not read %s: %s",
                            shown(filename), i18n.in_english(e))
            return {}

    # ---- pre-print calibrations ----------------------------------------

    def _preprint_seed(self, recovered: bool) -> None:
        """At the job's start: which pre-print calibrations were chosen
        (print_task_config), and so which runs to wait for."""
        self._pp_names, self._pp_pending = [], set()
        self._pp_chosen: List[Any] = []
        self._pp_running, self._pp_sent = None, True
        self._ppw = None
        if getattr(self.printer, "generic_preprint", False) and \
                not recovered:
            # What runs isn't known in advance: watched until layer 1
            self._ppw = preprint.PreprintWatch(self.printer.objects)
            self._pp_sent = False
            return
        cal = self.printer.preprint_calibrations
        if not cal or recovered:
            return
        ptc = self._status["print_task_config"]
        used = list(ptc.get("extruders_used") or [])
        which = list(ptc.get("flow_calib_extruders") or [])
        for flag, name in cal.items():
            if not ptc.get(flag):
                continue
            self._pp_names.append(name)
            per_tool = sorted({i for c, (f, i) in
                               self.printer.preprint_codes.items()
                               if f == flag and i is not None})
            if not per_tool:
                self._pp_pending.add((flag, None))
                continue
            for i in per_tool:
                if (i >= len(which) or which[i]) and \
                        (i >= len(used) or used[i]):
                    self._pp_pending.add((flag, i))
        # (all chosen at the start, for the ETA's allowance; pending
        # empties as they run)
        self._pp_chosen = sorted(self._pp_pending, key=str)
        self._pp_sent = not self._pp_names

    def _preprint_line(self) -> str:
        if not self._pp_names:
            return ""
        # A blank line before it unless the pauses line has one
        return ("" if self._job_pauses else "\n") + \
            "📐 Pre-print calibrations selected: " + \
            ", ".join(self._pp_names) + "."

    def _track_preprint(self) -> None:
        """During the job's start routine: each chosen calibration's
        action_code while it runs, back to idle when done; when none is
        left, they are complete (also when layer 1 begins first)."""
        if self._pp_sent or not self._job_active:
            return
        try:
            action = int(self._status["machine_state_manager"]
                         .get("action_code") or 0)
        except (TypeError, ValueError):
            return
        step = self.printer.preprint_codes.get(action)
        if step is not None:
            self._pp_running = step
            return
        if self._pp_running is None or action != 0:
            return
        self._pp_pending.discard(self._pp_running)
        self._pp_running = None
        if not self._pp_pending:
            self._preprint_done(self._job_filename)

    def _preprint_done(self, filename: str) -> None:
        self._pp_sent = True
        if self._ppw is not None:
            # The generic watch: what ran, with how long; nothing ran,
            # nothing to say
            self._ppw.first_layer()
            self._pp_names = self._ppw.ran()
            self._ppw = None
            if not self._pp_names:
                return
        if cfgmod.PREPRINT_ROW not in self.rows:
            return
        done = ", ".join(self._pp_names)
        self._spawn(self._send(
            cfgmod.PREPRINT_ROW, self._title("preprint_done"),
            self._lines(shown(filename),
                        f"{done} done. Starting the print job.",
                        self._time_left()),
            filename=filename))

    # -- when the file's pauses come

    def _printed_at(self, offset: Any, est: float) -> Optional[float]:
        """The slicer's seconds of printing before this place in the job's
        file: by its markers (jobfile.Clock), else the same share of its
        estimate (est) as of the G-code's bytes."""
        if offset is None:
            return None
        at = self._job_pauses.clock.at(int(offset), est)
        if at is not None:
            return at
        start, end = self._gcode_bytes
        if est <= 0. or start is None or end is None or end <= start:
            return None
        return est * min(1., max(0., (int(offset) - start) / (end - start)))

    def _file_place(self, position: Any, layer: int) -> Optional[int]:
        """Where in the job's file the print is: Klipper's position; on a
        printer that doesn't say (Bambu Lab), where its layer begins, or
        the pause it was at in that layer."""
        if getattr(self.printer, "klipper", True):
            return None if position is None else int(position)
        starts = self._job_pauses.clock.layers
        if not 1 <= layer <= len(starts):
            return None
        at = starts[layer - 1]
        if 0 <= self._pause_last < len(self._job_pauses):
            at = max(at, self._job_pauses[self._pause_last]["offset"])
        return at

    def _here(self) -> Tuple[Optional[int], int]:
        """(_file_place, layer) now."""
        layer = int((self._status["print_stats"].get("info") or {})
                    .get("current_layer") or 0)
        return self._file_place(self._status["virtual_sdcard"].get(
            "file_position"), layer), layer

    def _begun(self, here: Optional[int], layer: int) -> bool:
        """Layer 1 has begun; by the file where the printer doesn't count
        layers."""
        starts = self._job_pauses.clock.layers
        first = starts[0] if starts else self._gcode_bytes[0]
        return layer >= 1 or (here is not None and first is not None
                              and here > first)

    def _next_pause(self) -> Optional[int]:
        """The first of the file's pauses still ahead, by index."""
        here, layer = self._here()
        if not getattr(self.printer, "klipper", True) and layer < 1:
            here = None             # (its layer isn't known: from the start)
        for i in range(self._pause_last + 1, len(self._job_pauses)):
            if here is None or self._job_pauses[i]["offset"] > here:
                return i
        return None

    def _pace(self, here: int, est: float) -> float:
        """How much longer the print takes than the slicer thought: since
        layer 1, trusted more the longer that is."""
        if self._pace_from is None:
            return 1.
        printed, place = self._pace_from
        was = self._printed_at(place, est)
        now = self._printed_at(here, est)
        took = float(self._status["print_stats"].get("print_duration")
                     or 0.) - printed
        if was is None or now is None or now - was < 60. or took <= 0.:
            return 1.
        planned = now - was
        off = min(3., max(1 / 3., took / planned)) - 1.
        return 1. + off * planned / (planned + PACE_TRUST)

    def _pauses_left(self) -> Callable[[int], Optional[float]]:
        """Seconds until a pause of the file (by index), as things are now;
        None when that can't be told, or it is behind."""
        est = self._estimated_time(self._job_filename)
        here, layer = self._here()
        begun = self._begun(here, layer)
        now = self._printed_at(here, est)
        # Before layer 1: the slicer's clock from the print's start, and
        # the printer's preparation, as the ETA has it
        printed = float(self._status["print_stats"].get(
            "print_duration") or 0.)
        prep = 0. if begun else self._prep_left(printed)
        pace = self._pace(here, est) if begun and here is not None else 1.

        def left(i: int) -> Optional[float]:
            offset = self._job_pauses[i]["offset"]
            at = self._printed_at(offset, est)
            if at is None or not self._job_active:
                return None
            if not begun:
                return max(0., at - printed) + prep
            if now is None or here is None or offset <= here:
                return None
            return max(0., at - now) * pace
        return left

    def _next_pause_line(self, first: bool = False) -> str:
        """Print started's and Print resumed's "Next planned pause: ~4:30"."""
        i = self._next_pause()
        left = None if i is None else self._pauses_left()(i)
        clock = "" if left is None else self._clock(left)
        return f"{'First' if first else 'Next'} planned pause: ~{clock}" \
            if clock else ""

    def _pauses_line(self) -> str:
        """For the started notification: how many pauses the file has."""
        ps = self._job_pauses
        if not ps:
            return ""
        layers = [p["layer"] for p in ps if p["layer"]]
        where = ""
        if len(layers) == len(ps):
            where = (f" (layer {layers[0]})" if len(layers) == 1 else
                     " (layers " + ", ".join(str(n) for n in layers) + ")")
        line = ("\n⏸️ Print job contains a pause" if len(ps) == 1 else
                f"\n⏸️ Print job contains {len(ps)} pauses") + where + "."
        return self._lines(line, self._next_pause_line(first=True))

    def _upcoming_pause(self, filename: str) -> None:
        """Upcoming pause: once per pause in the file whose layer is
        known, when the print is this many layers before it (or at layer 1,
        when the pause comes sooner than that)."""
        layer = int(((self._status["print_stats"].get("info") or {})
                     .get("current_layer")) or 0)
        if layer < 1:
            return
        n = len(self._job_pauses)
        for i, p in enumerate(self._job_pauses):
            at = p["layer"]
            if not at or i in self._upcoming_sent:
                continue
            if layer >= at:
                # Already at it: the pause itself is reported
                self._upcoming_sent.add(i)
                continue
            left = at - layer
            if left > self.upcoming_layers:
                continue
            self._upcoming_sent.add(i)
            layers = f"{left} layer" + ("" if left == 1 else "s")
            line = ("Upcoming pause" + (f" {i + 1} of {n}" if n > 1 else "")
                    + f" at layer {at}, in {layers}.")
            self._spawn(self._send(
                "upcoming_pause", self._title("upcoming_pause", left=layers),
                self._lines(shown(filename), line),
                event={"layer": layer, "layers_left": left,
                       "layers_before": self.upcoming_layers,
                       "pause": {"number": i + 1, "layer": at}}))

    def _pause_skipped(self) -> None:
        """Klipper refused a pause because the nozzle was inside an
        excluded object ("Cannot pause while in an excluded region"): the
        planned pause didn't happen and the print carries on. Said once
        for each, by Upcoming pause (the notification about pauses that
        are planned)."""
        if not self._job_active:
            return
        now = time.monotonic()
        if now - getattr(self, "_pause_skip_at", -60.) < 30.:
            return
        self._pause_skip_at = now
        rid = "upcoming_pause"      # its template words both
        if rid not in self.rows:
            return
        layer = int(((self._status["print_stats"].get("info") or {})
                     .get("current_layer")) or 0)
        # The file's pause nearest this layer, when the file was read
        at = min((p["layer"] for p in self._job_pauses if p.get("layer")),
                 key=lambda x: abs(x - layer), default=0)
        if not (at and abs(at - layer) <= 3):
            at = 0
        where = f"The pause at layer {at}" if at else "A pause"
        filename = self._job_filename or ""
        self._spawn(self._send(
            rid, self._title("pause_skipped"),
            self._lines(shown(filename) if filename else "",
                        f"{where} didn't happen: the printer can't pause "
                        "while the nozzle is inside an excluded object.",
                        "The print carries on."),
            event={"layer": layer, "pause": {"layer": at or None,
                                             "skipped": True}}))

    def _file_pause(self, position: Any) -> Optional[int]:
        """Index of the file's pause the print job stopped at, if the file
        position is just past one of them and it hasn't been reported."""
        if not getattr(self.printer, "klipper", True):
            # No file position (Bambu Lab): the file's pause at this layer,
            # unless the printer says why it paused
            try:
                own = self.printer.pause_reason(self._status)
                if own and own[1] != "user":
                    return None
            except Exception:
                pass
            layer = int(((self._status["print_stats"].get("info") or {})
                         .get("current_layer")) or 0)
            for i, p in enumerate(self._job_pauses):
                if i not in self._pauses_seen and p["layer"] and \
                        layer - 1 <= p["layer"] <= layer + 1:
                    return i
            return None
        try:
            pos = int(position)
        except (TypeError, ValueError):
            return None
        for i, p in enumerate(self._job_pauses):
            if i not in self._pauses_seen and \
                    p["offset"] <= pos <= p["offset"] + PAUSE_WINDOW:
                return i
        return None

    def _track_runout(self, sensor: str, detected: Any) -> None:
        """A runout sensor's filament_detected: when it goes from filament
        to none, the time (a pause soon after is "Filament ran out")."""
        was = self._runout_state.get(sensor)
        now = detected if isinstance(detected, bool) else None
        if was is True and now is False:
            self._runout_at[sensor] = time.monotonic()
        self._runout_state[sensor] = now

    async def _pause_reason(self) -> Dict[str, str]:
        """Why the print job paused, when something says so: event.reason
        (empty when unknown), .reason_source and .reason_detail. The first
        that answers: what a macro said just before (notify_pause), an
        MMU's own reason (Happy Hare, AFC), a runout sensor that lost its
        filament just before, a Klipper error in the console just
        before."""
        now = time.monotonic()
        out = {"reason": "", "reason_source": "", "reason_detail": ""}

        def found(reason: str, source: str, detail: str = ""
                  ) -> Dict[str, str]:
            reason = " ".join(str(reason).split()).rstrip(". ")
            if len(reason) > PAUSE_REASON_MAX:
                reason = reason[:PAUSE_REASON_MAX - 1].rstrip() + "…"
            return {"reason": reason, "reason_source": source,
                    "reason_detail": detail}
        said, self._pause_said = self._pause_said, None
        if said is not None and now - said[0] <= PAUSE_REASON_WAIT:
            return found(said[1], "macro")
        # The printer's own reason (Bambu Lab: its stage, HMS, print error)
        try:
            own = self.printer.pause_reason(self._status)
        except Exception:
            own = None
        if own:
            return found(own[0], own[1])
        objs: Dict[str, Any] = {
            s: ["filament_detected", "enabled"] for s in self._runout_sensors}
        if self._afc_on:
            objs["AFC"] = ["message", "error_state"]
        if self._hh_on:
            objs["mmu"] = ["reason_for_pause", "pause_hint", "is_paused",
                           "print_state"]
        state = await self._query(objs) if objs else {}
        # Happy Hare says why it paused, in words for people
        mmu = state.get("mmu") or {}
        why = str(mmu.get("reason_for_pause") or "").strip()
        if why and (mmu.get("is_paused") or str(
                mmu.get("print_state") or "").startswith("pause")):
            hint = str(mmu.get("pause_hint") or "").strip()
            said = self._mmu_said("happy_hare", "pause_text",
                                  f"{why}\n{hint}" if hint else why)
            return found(said or (f"{why}. {hint}" if hint else why),
                         "happy_hare")
        afc = state.get("AFC") or {}
        msg = afc.get("message")
        text = str((msg or {}).get("message") or "") \
            if isinstance(msg, dict) else str(msg or "")
        kind = str((msg or {}).get("type") or "") \
            if isinstance(msg, dict) else ""
        # AFC shows its oldest message until it's cleared: an error still
        # there from before isn't why it pauses now. The console has each
        just = [line for at, line in reversed(self._console_errors)
                if now - at <= PAUSE_CONSOLE_WAIT and line]
        shows = text.strip().split("\n")[0].strip()
        if afc.get("error_state") and just and shows not in just:
            text, kind = just[0], "error"
        if text and (kind == "error" or not kind and afc.get("error_state")) \
                and (afc.get("error_state") is not False or shows in just):
            # The same error's own notification (mmu_error) stands down
            shows, said = text.strip().split("\n")[0].strip(), None
            for _name, err in self._mmu_errors():
                if str(err.get("details") or "").split(
                        "\n")[0].strip() == shows:
                    self._cover_mmu_error(str(err["key"]))
                    said = str(err.get("message") or "")
            return found(said or self._mmu_said("afc", "plain_text", text)
                         or text, "afc")
        # A runout sensor that went from filament to none just before (the
        # latest first), and is still on and still empty
        for s, at in sorted(self._runout_at.items(), key=lambda x: -x[1]):
            st = state.get(s) or self._status.get(s) or {}
            if now - at <= RUNOUT_PAUSE_WINDOW and \
                    st.get("enabled", True) and \
                    st.get("filament_detected") is False:
                return found(i18n.t("srv.cmp.pause.runout"), "runout_sensor",
                             s.split(" ", 1)[1])
        for at, line in reversed(self._console_errors):
            if now - at <= PAUSE_CONSOLE_WAIT and line:
                return found(line, "console")
        return out

    async def _unplanned_pause(self, filename: str,
                               why: Optional[Dict[str, str]] = None,
                               rec: Optional[Dict[str, Any]] = None) -> None:
        """Print paused, not planned in the file: with why, when known.
        `rec`: the pause (_on_job_event). One that nothing explains and
        that is over when its picture would be taken isn't told, nor its
        resume: a timelapse that parks the head pauses and resumes the
        print at every layer."""
        try:
            why = why or await self._pause_reason()
        except BaseException:
            self._pause_decided(rec, True)
            raise
        delay = PAUSE_SNAPSHOT_DELAY
        if rec is not None:
            if not why["reason"]:
                wait = rec["at"] + PAUSE_SNAPSHOT_DELAY - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                if rec["over"]:
                    self._pause_decided(rec, False)
                    self._skip("paused", "over within "
                               f"{PAUSE_SNAPSHOT_DELAY:.0f} s, nothing "
                               "saying why (a timelapse parking the head?)")
                    return
            delay = max(0., rec["at"] + PAUSE_SNAPSHOT_DELAY
                        - time.monotonic())
            self._pause_decided(rec, True)
        line = ""
        if why["reason"]:
            line = f"Why: {why['reason']}" + (
                f" ({why['reason_detail']})" if why["reason_detail"]
                else "") + "."
        event = {"planned": False, **why}
        if why["reason_source"] == "runout_sensor":
            # Filament ran out: the empty spool instead of the camera
            await self._ran_out_alert(filename, why["reason"], None,
                                      why["reason_detail"])
            return
        await self._send("paused", self._title("paused"),
                         self._lines(shown(filename), line),
                         delay=delay, event=event)

    async def _ran_out_alert(self, filename: str, reason: str,
                             ch: Optional[int], detail: str = "") -> None:
        """Print paused because filament ran out, on toolhead `ch` (None:
        the one in use)."""
        line = f"Why: {reason}" + (f" ({detail})" if detail else "") + "."
        row = await self._runout_row(ch)
        await self._send_parts("paused", [(
            self._title("paused"), self._lines(shown(filename), line),
            [row])], event={"planned": False, "reason": reason,
                            "reason_source": "runout_sensor",
                            "reason_detail": detail}, spool_instead=True)

    async def _runout_row(self, ch: Optional[int] = None) -> Dict[str, Any]:
        """The toolhead (the one in use), drawn as an empty spool in its
        filament's colour, with its name when known."""
        if ch is None:
            m = RX_EXTRUDER.fullmatch(await self._current_extruder())
            ch = int(m.group(1) or 0) if m else 0
        ptc = self._status.get("print_task_config") or {}
        ids = list(ptc.get("filament_spool_id") or [])
        sid = ids[ch] if ch < len(ids) else 0
        spool = await self._spool(sid) if sid and self._spoolman_active() \
            else None
        name = self._spool_name(spool) or self._printer_filament(ptc, ch)
        return dict(toolhead=self._head_shown(ch), word="Ran out.",
                    status="red", needs="", remaining=0., full=None,
                    colour=self._spool_colour(spool, ch), name=name)

    async def _file_pause_alert(self, filename: str,
                                rec: Optional[Dict[str, Any]] = None) -> None:
        try:
            await self._file_pause_alert_run(filename, rec)
        finally:
            # (however it went: Print resumed isn't kept waiting)
            self._pause_decided(rec, True)

    async def _file_pause_alert_run(self, filename: str,
                                    rec: Optional[Dict[str, Any]]) -> None:
        if not await self._job_file_need({jobfile.PAUSES}, 0.):
            # The file is still being searched. A pause with a reason isn't
            # the file's: told now (the reason is only there for a while)
            job = (self._job_number, self._resumes)
            why = await self._pause_reason()
            if why["reason"]:
                await self._unplanned_pause(filename, why, rec)
                return
            if rec is not None:
                # Over before its picture, with nothing saying why (a
                # timelapse parking the head): not told, whatever the
                # file's search says later
                wait = rec["at"] + PAUSE_SNAPSHOT_DELAY - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                if rec["over"]:
                    await self._unplanned_pause(filename, why, rec)
                    return
            await self._job_file_need({jobfile.PAUSES}, JOB_FILE_PAUSED)
            if not self._job_active or \
                    (self._job_number, self._resumes) != job:
                return              # resumed or ended meanwhile
        if not self._job_pauses:
            await self._unplanned_pause(filename, rec=rec)
            return
        state = await self._query({"virtual_sdcard": ["file_position"]})
        pos = (state.get("virtual_sdcard") or {}).get("file_position")
        i = self._file_pause(pos)
        if i is None:
            await self._unplanned_pause(filename, rec=rec)
            return
        self._pause_decided(rec, True)
        self._pauses_seen.add(i)
        self._pause_last = i
        p = self._job_pauses[i]
        n = len(self._job_pauses)
        what = (f"Pause {i + 1} of {n}" if n > 1 else "Pause") + (
            f" at layer {p['layer']}" if p["layer"] else "") + (
            " for a filament change" if p["kind"] else "")
        line = f"{what}, as planned in the print job."
        if p["message"]:
            line += f' "{p["message"]}"'
        # Print paused, planned: its default template sends it at the
        # highest priority (the file wants something from you)
        await self._send("paused", self._title("file_pause"),
                         self._lines(shown(filename), line,
                                     "Waiting for you to resume…"),
                         delay=PAUSE_SNAPSHOT_DELAY,
                         event={"planned": True, "pause": {
                             "number": i + 1, "layer": p["layer"] or None,
                             "kind": p["kind"] or "pause",
                             "message": p["message"] or None}})

    def _objects(self) -> List[str]:
        return [str(o.get("name") or "") for o in
                self._status["exclude_object"].get("objects") or []]

    def _object_line(self, name: str) -> str:
        """'Object 2 of 3: Assembly' for a notification body."""
        o = self._object_info(name)
        where = f"Object {o['number']} of {o['count']}" if o["number"] \
            else "Object"
        return f"{where}: {o['name']}"

    def _object_info(self, name: str) -> Dict[str, Any]:
        """An object's name as shown (Orca's <model>_id_<n>_copy_<m> as the
        model, numbered when it's on the plate more than once), its number
        and how many objects there are."""
        objects = self._objects()
        n = objects.index(name) + 1 if name in objects else 0
        # Orca names objects <model>_id_<n>_copy_<m>; show the model, and
        # a number when the same model is on the plate more than once
        pretty = name
        m = RX_OBJECT_NAME.match(name)
        if m:
            base = m.group(1)
            same = [o for o in objects
                    if (RX_OBJECT_NAME.match(o) or m).group(1) == base]
            pretty = f"{base} #{same.index(name) + 1}" if len(same) > 1 \
                else base
        return {"name": pretty, "number": n or None, "count": len(objects)}

    def _track_objects(self, filename: str) -> None:
        """Print-by-object: report an object's first layers and its
        completion. Layer numbers run on across the objects (Orca), so an
        object's layer is counted from the layer it began on; a new object
        beginning means the previous one is complete."""
        ex = self._status["exclude_object"]
        cur = ex.get("current_object") or None
        layer = int((self._status["print_stats"].get("info") or {})
                    .get("current_layer") or 0)
        if cur and cur != self._obj_cur:
            prev = self._obj_cur
            self._obj_cur = cur
            if cur not in self._obj_start and \
                    self._ps_state() == "printing":
                self._custom_fire("object", {
                    "object": self._object_info(cur),
                    "previous_object": self._object_info(prev)
                    if prev else None})
            self._obj_start.setdefault(cur, layer)
            if prev is not None and prev != cur and \
                    prev not in (ex.get("excluded_objects") or []):
                self._object_done(prev, filename)
        cur = self._obj_cur
        if not cur or cur in self._obj_first_sent or \
                cur in (ex.get("excluded_objects") or []):
            return
        if self.first_layer_objects != "each" and self._first_layer_sent:
            return
        if layer - self._obj_start.get(cur, layer) >= self.layers_complete:
            self._obj_first_sent.add(cur)
            self._first_layer_sent = True
            if "first_layer" not in self.rows:
                return
            self._spawn(self._send(
                "first_layer",
                self._title("first_layer",
                            ordinal=ORDINALS[self.layers_complete]),
                self._lines(shown(filename), self._object_line(cur),
                            self._time_left()),
                event={"layer": self.layers_complete,
                       "object": self._object_info(cur)}))

    def _object_done(self, name: str, filename: str) -> None:
        if "complete" not in self.rows or self.complete_objects != "each":
            return
        self._spawn(self._send(
            "complete", self._title("object_complete"),
            self._lines(shown(filename), self._object_line(name),
                        self._time_left()),
            event={"object": self._object_info(name)}))

    def _get_gcode_bytes(self, filename: str) -> Tuple[Any, Any]:
        if not filename:
            return (None, None)
        try:
            fm = self.server.lookup_component("file_manager")
            meta = self._meta(filename, fm)
            return (meta.get("gcode_start_byte"), meta.get("gcode_end_byte"))
        except Exception as e:
            logging.warning("[pushraker] metadata lookup failed: %s",
                            i18n.in_english(e))
            return (None, None)

    def _progress(self) -> float:
        # Same calculation as Fluidd's default ("file relative"), which is
        # also what the Snapmaker app shows.
        sd = self._status["virtual_sdcard"]
        start, end = self._gcode_bytes
        pos = sd.get("file_position")
        if start is not None and end is not None and pos is not None:
            if pos <= start:
                return 0.
            if pos >= end:
                return 1.
            if end > start:
                return (pos - start) / (end - start)
        return float(sd.get("progress") or 0.)

    # ---- power loss ----------------------------------------------------

    # ---- software updates -------------------------------------------------

    # ---- maintenance reminders (maintenance.py) ---------------------------

    def _maint_items(self) -> List[Dict[str, Any]]:
        return list((self.settings or {}).get("reminders") or [])

    def _maint_ps(self) -> Tuple[str, float, bool]:
        ps = self._status["print_stats"]
        try:
            pd = float(ps.get("print_duration") or 0.)
        except (TypeError, ValueError):
            pd = 0.
        return str(ps.get("filename") or ""), pd, self._busy()

    def _maint_follow(self) -> None:
        """The list as it is in the settings now."""
        was = self._maint.on
        self._maint.follow(self._maint_items(), *self._maint_ps())
        if self._maint.on and not was:
            self._maint_look = True
        self._maint_save()
        self._maint_not_before = 0.
        self._maint_poke()

    def _maint_poke(self) -> None:
        if self._maint_wake is not None:
            self._maint_wake.set()

    def _maint_save(self) -> None:
        if not self._maint.on and not os.path.exists(self._maint.path):
            return
        try:
            self._maint.save()
        except OSError as e:
            logging.warning("[pushraker] can't save %s: %s",
                            self._maint.path, e)

    def _maint_view(self) -> Dict[str, Any]:
        return self._maint.view(self._maint_items())

    def _maint_counted(self, s: Dict[str, Any]) -> Dict[str, Any]:
        """Settings for a backup: each reminder with its count today."""
        if not s.get("reminders"):
            return s
        return dict(s, reminders=[
            dict(i, used=min(self._maint.count(i), maintenance.EVERY_MAX))
            for i in s["reminders"]])

    def _maint_restored(self, data: Dict[str, Any], file: Dict[str, Any],
                        other: bool, renamed: bool,
                        notes: List[str]) -> None:
        """A backup's reminders on this printer: with the hours they had,
        or from 0 when they are another printer's (another model's, or
        under another name while this one has counted hours of its own).
        Under another name on an install that never counted any it is taken
        for the same printer, installed again. Said wherever the hours
        aren't certain to be meant. file: the settings as the backup has
        them."""
        had = [i for i in file.get("reminders") or []
               if isinstance(i, dict) and maintenance.number(i.get("used"))
               and str(i.get("id")) not in self._maint.marks]
        if not other and renamed and self._maint.marks:
            other = True
        if other:
            self._maint_afresh(data)
        if had and (other or renamed):
            notes.append(i18n.t("srv.cmp.restore.maint_zero" if other
                                else "srv.cmp.restore.maint_kept"))

    @staticmethod
    def _maint_afresh(data: Dict[str, Any]) -> None:
        for i in data.get("reminders") or []:
            if isinstance(i, dict):
                i["used"] = 0

    def _maint_job(self, event: Any, prev: Dict[str, Any],
                   ps: Dict[str, Any]) -> None:
        """A print job started or ended."""
        if not self._maint.on:
            return
        if event == JobEvent.STARTED:
            self._maint.begin(str(ps.get("filename") or ""),
                              ps.get("print_duration"))
        elif event.finished:
            self._maint_live(dict(prev, **ps))
        else:
            return
        self._maint_save()
        self._maint_look = True
        self._maint_poke()

    def _maint_live(self, ps: Optional[Dict[str, Any]] = None) -> None:
        """What the job printed since the last look at it."""
        file, pd, active = self._maint_ps()
        if ps is not None:
            file, pd = str(ps.get("filename") or file), ps.get(
                "print_duration", pd)
            active = False
        # A printer without a print time of its own (Bambu Lab: worked out
        # from its state): its end wasn't seen when it couldn't be reached
        # meanwhile, so no more than was left then
        gap = time.monotonic() - self._maint_at
        left = max(0., self._maint_left) if not active \
            and self._maint_left is not None and gap > MAINT_EVERY * 5 \
            and not getattr(self.printer, "klipper", True) else None
        self._maint.live(file, pd, active, left)
        self._maint_at = time.monotonic()
        if active:
            try:
                self._maint_left = self._left_seconds(self._time_method())
            except Exception:
                self._maint_left = None

    async def _maint_past(self) -> bool:
        """Moonraker's job history since the last look: what was printed
        while Pushraker wasn't there. False: not answered (tried again)."""
        client = getattr(self.server, "client", None)
        if client is None or not getattr(self.printer, "klipper", True):
            return True         # (none: only what is seen is counted)
        if self._maint.clock_behind():
            return False
        jobs: List[Dict[str, Any]] = []
        floor = self._maint.floor
        if floor is None:
            r = await client.call("server.history.list",
                                  {"limit": 5, "order": "desc"})
            jobs = list((r or {}).get("jobs") or [])
        else:
            for _ in range(MAINT_PAGES):
                r = await client.call("server.history.list", {
                    "limit": MAINT_JOBS, "order": "asc", "since": floor})
                got = [j for j in (r or {}).get("jobs") or []
                       if isinstance(j, dict)]
                jobs += got
                last = max([maintenance.number(j.get("start_time"))
                            for j in got] or [0.])
                if len(got) < MAINT_JOBS or last <= floor:
                    break
                floor = last
        # (nothing awaited since the answer: the job as it is now)
        return self._maint.past(jobs, *self._maint_ps())

    async def _maint_watch(self) -> None:
        """Counts, and tells what is due: every MAINT_EVERY, and when a
        print ends or the list changes."""
        self._maint_wake = asyncio.Event()
        self._maint_wake.set()
        while True:
            try:
                await asyncio.wait_for(self._maint_wake.wait(), MAINT_EVERY)
                self._maint_wake.clear()
                await asyncio.sleep(MAINT_SETTLE)
            except asyncio.TimeoutError:
                pass
            try:
                await self._maint_check()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.warning("[pushraker] maintenance reminders: %s",
                                i18n.in_english(e))

    async def _maint_check(self) -> bool:
        """One look. True when a notification went out."""
        if self._maint.again():
            # (the counts couldn't be read before: now they are)
            self._maint_follow()
        if not self._maint.on or not self._ready_once or \
                self._klippy_shutdown() or not self._maint_reached():
            return False
        if self._maint_look:
            try:
                if await self._maint_past():
                    self._maint_look = False
            except Exception as e:
                # (no job history on this printer, or no answer)
                logging.debug("[pushraker] job history: %s",
                              i18n.in_english(e))
                self._maint_look = "not found" not in str(e).lower()
            self._maint_live()
            self._maint_save()
        else:
            self._maint_live()
            if self._maint.save_due():
                self._maint_save()
        if self._busy():
            return False                # told after the print
        items = self._maint_items()
        due = self._maint.to_tell(items)
        if "maintenance" not in self.rows:
            return False
        # Told, but held back from a destination by its Do not disturb:
        # it gets what is still due once that is over
        names = [d.name for d in self.rows["maintenance"][1]]
        owed = self._maint_owed = {
            n: ids & {i["id"] for i in items if self._maint.due(i)}
            for n, ids in self._maint_owed.items() if n in names}
        only = ""
        if not due:
            awake = [n for n, held in zip(
                names, self._dnd_holds("maintenance"))
                if not held and owed.get(n)]
            if not awake:
                return False
            only = awake[0]         # (the next one at the next look)
            due = [i for i in items if i["id"] in owed[only]]
        if time.monotonic() < self._maint_not_before:
            return False
        tasks = [{"name": i["name"], "printed": self._maint.count(i),
                  "every": i["every"]} for i in due]
        held: List[str] = []
        got = await self._send(
            "maintenance", self._title("maintenance"),
            self._lines(*(
                f"{t['name']}: {t['printed']} of {t['every']} hour"
                f"{'s' if t['every'] != 1 else ''}"
                for t in tasks)),
            event={"count": len(tasks), "tasks": tasks,
                   "_ids": [i["id"] for i in due], "_held": held},
            sets={"destinations": only} if only else None)
        # (one destination that got it is enough: sent again for the
        # others, it would arrive twice there)
        if got:
            self._maint.told(due)
            self._maint_save()
            self._maint_not_before, self._maint_wait = 0., MAINT_RETRY[0]
            if only not in held:
                owed.pop(only, None)
            for n in held:
                owed.setdefault(n, set()).update(i["id"] for i in due)
        else:
            self._maint_not_before = time.monotonic() + self._maint_wait
            self._maint_wait = min(self._maint_wait * 2, MAINT_RETRY[1])
        return bool(got)

    def _maint_reached(self) -> bool:
        """The printer answers (standalone: it can be off)."""
        on = getattr(getattr(self.server, "client", None), "connected", None)
        return bool(on.is_set()) if hasattr(on, "is_set") else True

    def _maint_url(self) -> str:
        """The list, on this printer's page as a phone reaches it; "" when
        the page's address isn't known. Opening it changes nothing:
        messaging apps open links by themselves, for a preview."""
        if self._on_printer:
            m = re.match(r"(https?://[^/?#]+)", str(
                (self.settings or {}).get("printer_url") or ""))
            base = m.group(1) + PAGE_ENDPOINT if m else ""
        else:
            base = self.page_url()
        return base + "#maintenance" if base else ""

    def _maint_button(self, event: Dict[str, Any], sets: Dict[str, str],
                      items: Optional[List[Tuple[str, str, str]]]
                      ) -> Optional[List[Tuple[str, str, str]]]:
        """Maintenance due's buttons: the third opens the list, the second
        the maker's page about maintenance (where the harness has one),
        each unless that button was chosen (in its editor or by its
        template; the second on the Buttons/links tab too, where the
        Live Camera is the default)."""
        s = self.settings or {}
        own = cfgmod.note_buttons(s, "maintenance")
        url = "" if sets.get(SET_BUTTONS[2]) or own[2] else self._maint_url()
        tab = (s.get("buttons") or cfgmod.DEFAULT_BUTTONS).get("slots") or []
        guide = self.maintenance_url if not sets.get(SET_BUTTONS[1]) \
            and not own[1] and len(tab) > 1 \
            and cfgmod.button_kind(tab[1], 1) == "camera" else ""
        if not url and not guide:
            return items
        slots = cfgmod.button_slots(s, "maintenance", self.env, {
            i: sets[name] for i, name in enumerate(SET_BUTTONS)
            if sets.get(name)})
        if guide:
            slots[1] = ("guide", i18n.t("srv.set.title.guide"), guide)
        if url:
            ids = ",".join(event.get("_ids") or [])
            slots[2] = ("maintenance", i18n.t("srv.set.title.maintenance"),
                        url + (f"={ids}" if ids else ""))
        items = [x for x in slots if x]
        NOTE_BUTTONS.set(("maintenance", items))
        return items

    async def _ep_maintenance(self, web_request: Any) -> Dict[str, Any]:
        """The reminders' counts; POST {id, action: done|undo}: its count
        starts over at once, or goes back to what it was. (Never by GET.)"""
        if web_request.get_action() != "GET":
            args = web_request.get_args()
            what = {"done": self._maint.done, "undo": self._maint.undo}.get(
                str(args.get("action") or ""))
            if what is None or not self._maint.on:
                raise self.server.error(i18n.t("srv.cmp.invalid_request"),
                                        400)
            if self._ready_once and self._maint_reached():
                # (up to this moment; not before the printer was read: what
                # it printed since the last look would be passed over)
                self._maint_live()
            if not what(str(args.get("id") or "")):
                raise self.server.error(i18n.t("srv.cmp.maint.gone"), 404)
            self._maint_save()
        return {"maintenance": self._maint_view()}

    async def _update_watch(self) -> None:
        """Check Moonraker's update manager at the times set (the Software
        updates row): at each wake, whether a scheduled time passed since
        the last one. Woken at least every UPDATE_WAKE, so a changed
        schedule or time zone takes effect without a restart. A time
        missed while Moonraker was down, or skipped by the clock jumping
        (set after boot), isn't made up; one that comes while printing is
        tried again every UPDATE_BUSY_RETRY until the print job is over."""
        def clock() -> datetime.datetime:
            return datetime.datetime.now(self.tz).astimezone(self.tz)
        last = clock()
        retry: Optional[datetime.datetime] = None
        while True:
            try:
                due = updmod.next_run(last, self.update_times,
                                      self.update_days)
                wait = (min(due, retry) if retry else due) - clock()
                await asyncio.sleep(min(UPDATE_WAKE, max(
                    0.01, wait.total_seconds())))
                now = clock()
                if "updates" not in self.rows:
                    last, retry = now, None
                    continue
                jumped = abs((now - last).total_seconds()) > \
                    UPDATE_WAKE * 3
                if (not jumped and now >= due) or (
                        retry is not None and now >= retry):
                    if self._busy():
                        retry = now + datetime.timedelta(
                            seconds=UPDATE_BUSY_RETRY)
                    else:
                        retry = None
                        await self._check_updates()
                last = now
            except asyncio.CancelledError:
                return
            except Exception as e:
                logging.error("[pushraker] update check: %s",
                              i18n.in_english(e))
                last = clock()
                await asyncio.sleep(UPDATE_WAKE)

    def _missing_services(self) -> Set[str]:
        """Rows for Moonraker components this one doesn't have: Software
        updates needs [update_manager]. Connection restored is standalone's
        only (on the printer it is never cut off from it). Pushraker
        updates: not where the firmware brings Pushraker."""
        try:
            um = self.server.lookup_component("update_manager", None)
        except Exception:
            um = None
        out = set() if getattr(um, "present", False) else {"updates"}
        if self._on_printer:
            out.add("reconnected")
        return out

    def _camera_rtsp(self) -> str:
        """The chosen camera's address when it only sends RTSP ("" for
        any other camera; cfgmod.camera_rtsp)."""
        if not self.settings or self.env is None:
            return ""
        return cfgmod.camera_rtsp(self.settings, self.env)

    def bridge(self) -> Any:
        """What pushraker's live view of this printer's camera (the
        camera bridge) reads from, None when it has none: standalone, a
        connector with a live view of its own (Bambu Lab's), or a camera
        that only sends RTSP, which no browser opens (rtsplive.py)."""
        if self._on_printer:
            # (video only, and only where Moonraker can serve a stream)
            if not getattr(self, "_live_routes", False) or \
                    not self._camera_rtsp():
                return None
            if getattr(self, "_rtsp_live", None) is None:
                self._rtsp_live = rtsplive.RtspLive(self._camera_rtsp,
                                                    self._memory_short)
            return self._rtsp_live
        client = getattr(self.server, "client", None)
        if hasattr(client, "live"):
            return client
        if not self._camera_rtsp():
            return None
        if getattr(self, "_rtsp_live", None) is None:
            self._rtsp_live = rtsplive.RtspLive(self._camera_rtsp)
        return self._rtsp_live

    @staticmethod
    def _memory_short(running: bool) -> str:
        """Why the camera bridge can't start on this printer, or go on
        (running): the printer is short of memory ("": it isn't). One that
        runs has its own memory already, and goes on until much less is
        left, so that it doesn't stop and start."""
        free = bootguard.free_mb()
        need = bootguard.MIN_FREE_MB // 2 if running else \
            bootguard.MIN_FREE_MB + FFMPEG_MB
        return i18n.t("srv.cmp.cam.memory", free=free) \
            if 0 <= free < need else ""

    # ---- Mute this print, Mute error codes (pushraker.mute) ---------------

    def _mute_url(self, s: Optional[Dict[str, Any]] = None) -> str:
        """The Mute this print button's page as a phone reaches it, ""
        when that address isn't known. On the printer: beside Moonraker's
        own addresses at the UI link's address (as the camera bridge);
        standalone: under the printer's page at the pushraker address."""
        if self._on_printer:
            st = self.settings if s is None else s
            m = re.match(r"(https?://[^/?#]+)", str(
                (st or {}).get("printer_url") or ""))
            return m.group(1) + MUTE_PAGE_ENDPOINT if m else ""
        base = self.page_url()
        return base + MUTE_PAGE_ENDPOINT.lstrip("/") if base else ""

    def _fault_codes(self) -> Dict[str, str]:
        """This printer's fault codes, for Mute error codes (settings.Env's
        fault_codes): empty when its faults have none."""
        example = str(getattr(self.printer, "fault_code_example", "") or "")
        if not example:
            return {}
        return {"example": example, "pattern": str(getattr(
            self.printer, "fault_code_pattern", "") or "")}

    def _print_start(self, ps: Dict[str, Any]) -> Optional[float]:
        """When the print in print_stats began (epoch s), None when the
        printer doesn't say how long it has been going."""
        try:
            total = float(ps.get("total_duration"))
        except (TypeError, ValueError):
            return None
        return time.time() - total if total > 0 else None

    def _mute_follow(self) -> None:
        """The print that goes on keeps its key and its mute; another has
        a key of its own and isn't muted."""
        m, pid = self._mute, self._print_id()
        if m is not None and m.get("print") == pid:
            if m.get("ended"):
                m["ended"] = False
                mutemod.save(self._mute_path, m)
            return
        self._mute = {"key": mutemod.new_key(), "print": pid,
                      "file": str((self._print or {}).get("file") or ""),
                      "muted": False, "ended": False}
        self._mute_told = set()
        mutemod.save(self._mute_path, self._mute)

    def _mute_end(self) -> None:
        """The print ended: its key is good for nothing more. A muted
        one's own end isn't told either (mute.END_ROWS), so that is kept
        until the next print begins; one whose end wasn't seen may go on
        (after a power loss)."""
        m = self._mute
        if m is None or m.get("ended"):
            return
        if m.get("muted") or not (self._print or {}).get("over", True):
            m["ended"] = True
            mutemod.save(self._mute_path, m)
        else:
            self._mute = None
            mutemod.save(self._mute_path, None)

    def _mute_running(self) -> Optional[Dict[str, Any]]:
        """The running print's mute (its key), None when nothing prints."""
        m = self._mute
        if m is None or m.get("ended") or not self._busy():
            return None
        return m

    def _mute_set(self, on: bool) -> bool:
        """Mute or unmute the running print; False when nothing prints."""
        m = self._mute_running()
        if m is None:
            return False
        if bool(m.get("muted")) != on:
            m["muted"] = on
            self._mute_told = set()
            mutemod.save(self._mute_path, m)
            logging.info("[pushraker] %s: this print %s", self.name,
                         "muted" if on else "unmuted")
        return True

    def _mute_view(self) -> Dict[str, Any]:
        """For the page and other programs: whether a print is running,
        whether it is muted, and its Mute this print link."""
        m = self._mute_running()
        base = self._mute_url()
        return {"printing": m is not None,
                "muted": bool(m and m.get("muted")),
                "file": shown(str(m.get("file") or "")) if m else "",
                "link": f"{base}?k={m['key']}" if m and base else ""}

    def _mute_swap(self) -> Optional[Tuple[str, str]]:
        """(the Mute this print button's page, the same with the running
        print's key): what a notification sent now carries."""
        m = self._mute_running()
        base = getattr(self.env, "mute_url", "") if self.env else ""
        if m is None or not base:
            return None
        return (base, f"{base}?k={m['key']}")

    def _no_mute(self, rid: str,
                 btns: Optional[List[Tuple[str, str, str]]]
                 ) -> Optional[List[Tuple[str, str, str]]]:
        """A notification's buttons (btns: the ones its template set, None:
        none set) while nothing prints: without Mute this print, whose page
        would only say that the print has ended."""
        if self.env is None or not getattr(self.env, "mute_url", ""):
            return btns
        items = cfgmod.button_items(self.settings or {}, rid, self.env) \
            if btns is None else btns
        left = [x for x in items if x[0] != "mute"]
        if len(left) == len(items):
            return btns
        NOTE_BUTTONS.set((rid, left))
        return left

    def _muted(self, rid: str, event: Optional[Dict[str, Any]]) -> bool:
        """Whether Mute this print keeps this notification back."""
        m = self._mute
        if m is None or not m.get("muted"):
            return False
        if m.get("ended"):
            return rid in mutemod.END_ROWS
        base = cfgmod.OPTION_KEYS.get(rid, rid)
        row = cfgmod.ROW.get(base)
        if row is None and not rid.startswith("custom_"):
            # (not one of a printer's notifications: Pushraker's own)
            return False
        return mutemod.muted_row(rid, row[6] if row else "",
                                 bool((event or {}).get("webhook")))

    async def _mute_skipped(self, rid: str, key: str, title: Any,
                            body: Any) -> None:
        """A notification Mute this print kept back: logged, and in
        Notification history once for each kind of notification."""
        self._skip(rid, "this print is muted")
        if rid in self._mute_told:
            return
        self._mute_told.add(rid)
        await self._hist_unsent(rid, key, title, body, {"why": "mute"})

    async def _hist_unsent(self, rid: str, key: str, title: Any, body: Any,
                           why: Dict[str, Any]) -> None:
        """Notification history's entry for a notification that wasn't
        sent anywhere, and why ({"why": "mute"}, {"why": "mute_code",
        "code"})."""
        try:
            hist = self.history.start(
                rid, key, self._hist_label(rid, key),
                title if isinstance(title, str) else "",
                body if isinstance(body, str) else "", [])
            if hist is not None:
                hist.data.update(why)
                await self._hist_finish(hist)
        except Exception as e:
            logging.warning("[pushraker] notification history: %s",
                            i18n.in_english(e))

    def _code_muted(self, excep: Dict[str, Any]) -> str:
        """The code as written when this fault's is in Mute error codes
        ("" when it isn't)."""
        keys = mutemod.code_keys((self.settings or {}).get("mute_codes"))
        code = format_code(excep)
        return code if mutemod.code_muted(keys, code) else ""

    async def _code_skipped(self, excep: Dict[str, Any], code: str) -> None:
        """A fault whose code is muted: logged, and in Notification
        history (once per repeat interval for a code that keeps coming)."""
        self._skip("fault", f"{code} is in Mute error codes")
        last = self._code_told.get(code)
        if last is not None and \
                time.monotonic() - last < max(self.repeat_interval, 60.):
            return
        self._code_told[code] = time.monotonic()
        level = int(excep.get("level") or 0)
        rid = "warning" if level <= 1 else "error"
        if rid not in self.rows:
            return
        await self._hist_unsent(
            rid, rid, self._title("warning") if rid == "warning"
            else self._title("error", kind="fault"),
            self._fault_text(excep), {"why": "mute_code", "code": code})

    async def _ep_mute(self, web_request: Any) -> Dict[str, Any]:
        """GET /server/pushraker/mute: {printing, muted, file, link}.
        POST {mute: true|false}: mutes or unmutes the print that is
        running (409 when nothing prints). Behind Moonraker's login (the
        password, standalone); the page's own, and a Home Assistant's or
        a phone shortcut's."""
        if web_request.get_action() == "POST":
            want = (web_request.get_args() or {}).get("mute", True)
            on = str(want).strip().lower() not in ("false", "0", "no", "off")
            if not self._mute_set(on):
                raise self.server.error(i18n.t("srv.mute.none"), 409)
        return self._mute_view()

    async def _ep_mute_page(self, web_request: Any) -> str:
        """GET /server/pushraker/mute_print?k=<the print's key>: the page
        a notification's Mute this print button opens. Opening it changes
        nothing (services fetch a link by themselves, for a preview)."""
        m = self._mute_for((web_request.get_args() or {}).get("k"))
        if m is None:
            return mutemod.page_over()
        return mutemod.page(self.name, shown(str(m.get("file") or "")),
                            str(m["key"]), bool(m.get("muted")))

    async def _ep_mute_press(self, web_request: Any) -> Dict[str, Any]:
        """POST /server/pushraker/mute_press {key, mute}: the page's
        button. 410 when the key isn't the running print's."""
        args = web_request.get_args() or {}
        m = self._mute_for(args.get("key"))
        if m is None:
            raise self.server.error(i18n.t("srv.mute.page.over"), 410)
        self._mute_set(args.get("mute") is not False
                       and str(args.get("mute")).lower() != "false")
        return {"muted": bool(m.get("muted"))}

    def _mute_for(self, key: Any) -> Optional[Dict[str, Any]]:
        """The running print's mute when `key` is its key (compared in
        constant time), else None."""
        m = self._mute_running()
        key = str(key or "")
        if m is None or not mutemod.RX_KEY.fullmatch(key) or \
                not hmac.compare_digest(str(m["key"]).encode(),
                                        key.encode()):
            return None
        return m

    def _bridge_url(self, s: Optional[Dict[str, Any]] = None,
                    env: Any = None) -> str:
        """pushraker's live view of this printer's camera (bridge()), ""
        when it has none or the pushraker address isn't set. s, env:
        the settings and cameras to go by where they aren't the ones in
        use yet (a start, a save: the camera may be another)."""
        if self._on_printer:
            # On the printer itself: beside Moonraker's own addresses,
            # which the web UI's server passes on (/server/…), at the
            # UI link's address. Only an RTSP camera has one
            if not getattr(self, "_live_routes", False):
                return ""
            st = self.settings if s is None else s
            ev = self.env if env is None else env
            if not cfgmod.camera_rtsp(st, ev):
                return ""
            m = re.match(r"(https?://[^/?#]+)", str(
                (st or {}).get("printer_url") or ""))
            return m.group(1) + "/server/pushraker/live" if m else ""
        base = self.page_url()
        if not base:
            return ""
        if s is None or env is None:
            return base + "live" if self.bridge() is not None else ""
        client = getattr(self.server, "client", None)
        has = hasattr(client, "live") or bool(cfgmod.camera_rtsp(s, env))
        return base + "live" if has else ""

    async def _on_reconnected(self, seconds: float = 0., *_a: Any) -> None:
        """Connection lost / restored, restored: the printer answers again
        after this pushraker couldn't reach it for `seconds`; sent only
        when its Connection lost was sent (not for an outage under
        reconnect_minutes, nor one whose Connection lost the hourly limit
        held back)."""
        lost = getattr(self, "_lost_task", None)
        if lost is not None:
            lost.cancel()
            self._lost_task = None
        announced = getattr(self, "_lost_announced", False)
        self._lost_announced = False
        if "reconnected" not in self.rows or not announced or \
                seconds < self.reconnect_minutes * 60:
            return
        down = format_duration(seconds)
        await self._send("reconnected", self._title("reconnected"),
                         f"Unreachable for {down}.",
                         # event.down: a duration (seconds; reads "42m");
                         # down_minutes: kept for older templates
                         event={"kind": "restored",
                                "down": tp.Duration(seconds),
                                "down_minutes": int(seconds // 60),
                                "lost_priority": self._lost_priority()})

    async def _on_connection_lost(self, *_a: Any) -> None:
        """The printer stopped answering (standalone): Connection lost if
        it still doesn't after reconnect_minutes."""
        if self._job_active and not self._job_hist:
            # (as the printer's job history had it when last read: at
            # the print's start Moonraker may not have listed it yet)
            self._job_hist = self._history_id()
        if getattr(self, "_lost_task", None) is None and \
                not getattr(self, "_closed", False):
            self._lost_task = asyncio.ensure_future(self._connection_lost())

    async def _connection_lost(self) -> None:
        wait = self.reconnect_minutes * 60
        await asyncio.sleep(wait)
        self._lost_task = None
        if "reconnected" not in self.rows:
            return
        # At most one Connection lost an hour by default (the
        # notification's own "at most one every N minutes" if it has one):
        # a printer that keeps dropping doesn't send one each time
        try:
            every = int(self._template("reconnected").get("limit") or 0) \
                or LOST_EVERY_MINUTES
        except (TypeError, ValueError):
            every = LOST_EVERY_MINUTES
        last = getattr(self, "_lost_sent_at", None)
        if last is not None and time.monotonic() - last < every * 60:
            logging.info("[pushraker] Connection lost: not sent, sent %d s "
                         "ago", int(time.monotonic() - last))
            return
        up = self._lost_priority()
        down = format_duration(wait)
        # (said before the send, which can take a while: a printer that
        # answers meanwhile gets its Connection restored)
        self._lost_announced = True
        sent = await self._send(
            "reconnected", self._title("reconnected_lost"),
            f"No answer for {down}.",
            event={"kind": "lost", "down": tp.Duration(wait),
                   "down_minutes": int(wait // 60), "lost_priority": up})
        # The hour starts, and Connection restored will follow, only when
        # it went out
        if sent:
            self._lost_sent_at = time.monotonic()
        else:
            self._lost_announced = False

    def _lost_priority(self) -> str:
        """Connection lost's priority (event.lost_priority, set by its
        template): one step above the row's."""
        levels = list(PRIORITY_NAMES)
        base = self.reconnected_priority if \
            self.reconnected_priority in levels else "default"
        return levels[min(levels.index(base) + 1, len(levels) - 1)]

    def _pushraker_error(self, what: str, cause: str,
                         dest: Optional["Destination"] = None,
                         key: Optional[str] = None,
                         mine: bool = False, more: str = "") -> None:
        """pushraker errors: `what` failed, `cause` why. Through the
        destinations other than `dest` (the one that failed); the same
        error (`key`: where it comes from) at most once in ERROR_EVERY,
        shared by every printer here. mine: this printer's own (one of
        its notifications or templates), so the text starts with its
        name (the title is Pushraker's, no printer's: an error that's
        Pushraker's alone names none). more: a sentence after the cause
        (that Pushraker is still trying). On the event loop."""
        plain = i18n.in_english(what)       # (the log's, in English)
        if mine and self.name:
            what, plain = f"{self.name}: {what}", f"{self.name}: {plain}"
        logging.error("[pushraker] pushraker error: %s: %s", plain,
                      i18n.in_english(cause), extra=REPORTED)
        cause = cause_text(cause)
        if ERROR_ROW not in self.rows or _NO_ERROR_REPORT.get():
            return
        if ErrorLog.installed is not None:
            ErrorLog.installed.loop = asyncio.get_running_loop()
        where = key or (f"dest:{dest.channel}:{dest.name}"
                        if dest is not None else what)
        now = time.monotonic()
        seen = _ERRORS_SEEN.get((where, cause))
        if seen is not None and now - seen[0] < ERROR_EVERY:
            seen[1] += 1
            return
        count = int(seen[1]) + 1 if seen is not None else 1
        _ERRORS_SEEN[(where, cause)] = [now, 0]
        if more:
            cause = f"{cause}. {more}"
        body = f"{what}: {cause}." + (
            f"\n{count} times since the last report." if count > 1 else "")
        async def send() -> None:
            # What goes wrong while sending this one isn't reported again
            _NO_ERROR_REPORT.set(True)
            # (raised while a repeat was sent: not that repeat, which
            # _stale would drop as dealt with)
            REMINDER.set(None)
            await self._send(ERROR_ROW, self._title(ERROR_ROW), body,
                             event={"what": what, "cause": cause,
                                    "count": count}, skip=dest)
        asyncio.ensure_future(send())

    def _updates_load(self) -> List[str]:
        sent = self._updates_kept().get("sent")
        return [str(x) for x in sent] if isinstance(sent, list) else []

    def _updates_kept(self) -> Dict[str, Any]:
        try:
            with open(self._updates_path) as f:
                kept = json.load(f)
            return kept if isinstance(kept, dict) else {}
        except Exception:
            return {}

    # An update's notification that a destination's Do not disturb held
    # back is sent there at the next check that finds the update still
    # there: "owed" in the file, by what it is about ("updates" for
    # Software updates, "pushraker", a plugin's id): [its version, the
    # destinations' names].

    def _update_owed(self, what: str, version: str) -> List[str]:
        """The destinations that are owed it and can have it now."""
        owed = (self._updates_kept().get("owed") or {}).get(what)
        if not isinstance(owed, list) or len(owed) != 2 or \
                owed[0] != version:
            return []
        rid = "updates" if what == "updates" else "pushraker_update"
        return [d.name for d, held in zip(
            (self.rows.get(rid) or ("", []))[1], self._dnd_holds(rid))
            if not held and d.name in owed[1]]

    async def _update_send(self, what: str, version: str, title: str,
                           body: str, event: Dict[str, Any],
                           only: Sequence[str] = ()) -> bool:
        """An update's notification (`only`: to these destinations, which
        were owed it). False too when Do not disturb held it back
        everywhere: it wasn't told, and is new at the next check."""
        held: List[str] = []
        nobody: List[bool] = []
        sent = await self._send(
            "updates" if what == "updates" else "pushraker_update",
            title, body, event=dict(event, _held=held, _nobody=nobody),
            sets={"destinations": "\n".join(only)} if only else None)
        if not sent or nobody:
            return False
        owed = dict(self._updates_kept().get("owed") or {})
        was = owed.get(what)
        if only:
            held += [n for n in was[1] if n not in only]
        if held:
            owed[what] = [version, held]
        else:
            owed.pop(what, None)
        if owed.get(what) != was:
            self._updates_save(self._updates_load(), owed)
        return True

    def _updates_save(self, sent: List[str],
                      owed: Optional[Dict[str, Any]] = None) -> None:
        try:
            os.makedirs(os.path.dirname(self._updates_path), exist_ok=True)
            tmp = self._updates_path + ".tmp"
            if owed is None:
                owed = self._updates_kept().get("owed")
            with open(tmp, "w") as f:
                json.dump({"sent": sent, **({"owed": owed} if owed
                                            else {})}, f)
            os.replace(tmp, self._updates_path)
        except Exception as e:
            logging.warning("[pushraker] can't save %s: %s",
                            self._updates_path, i18n.in_english(e))

    async def _check_updates(self) -> bool:
        """Look for updates and send what there is: with notify on
        changes, only when the list differs from the last one sent.
        True when a notification went out."""
        return (await self._update_check())["sent"]

    async def _update_check(self, manual: bool = False) -> Dict[str, Any]:
        """The check itself. manual (Check now on the page): sent even
        when the list is the same as the last one, so a test always
        brings a notification. Returns what was found: updates,
        problems, whether it was sent, and why not."""
        out: Dict[str, Any] = {"updates": [], "problems": [], "sent": False,
                               "reason": ""}
        vinfo = await compat.update_status(self.server, refresh=True)
        if vinfo is None:
            out["reason"] = i18n.t("srv.cmp.updates.none")
            self._skip("updates", i18n.in_english(out["reason"]))
            return out
        ups, problems = updmod.pending(vinfo, self.update_ignore)
        out["updates"], out["problems"] = ups, problems
        # (stored: in English, so a change of language isn't an update)
        sig = updmod.signature(*updmod.pending(
            vinfo, self.update_ignore, i18n.ENGLISH))
        last = self._updates_load()
        if not sig:
            if last:
                self._updates_save([], {
                    k: v for k, v in (self._updates_kept().get("owed")
                                      or {}).items() if k != "updates"})
            out["reason"] = i18n.t("srv.cmp.updates.current")
            self._skip("updates", i18n.in_english(out["reason"]))
            return out
        only: List[str] = []
        if not manual and self.update_notify == "changes" and sig == last:
            only = self._update_owed("updates", "")
        if not manual and self.update_notify == "changes" and \
                sig == last and not only:
            out["reason"] = i18n.t("srv.cmp.updates.same")
            self._skip("updates", i18n.in_english(out["reason"]))
            return out
        self._update_links = ups
        try:
            sent = await self._update_send(
                "updates", "", self._title("updates"),
                updmod.body(ups, problems),
                {"count": len(ups), "updates": ups,
                 "problems": problems}, only)
        finally:
            self._update_links = []
        if sent:
            self._updates_save(sig)
        else:
            quiet = self._dnd_holds("updates")
            out["reason"] = i18n.t("srv.cmp.updates.quiet"
                                   if quiet and all(quiet)
                                   else "srv.cmp.updates.unsent")
        out["sent"] = bool(sent)
        return out

    async def _update_loop(self) -> None:
        """Check for updates automatically (on a printer; standalone, the
        host does it): a while after start, then once a day. Pushraker
        itself only where it updates itself; plugins and harnesses
        everywhere (a firmware image's Pushraker too)."""
        if not self._on_printer:
            return
        await asyncio.sleep(selfupdate.AUTO_FIRST)
        # (by now the installer has written why)
        selfupdate.back_due = True
        if self.update_taken_back() is not None:
            selfupdate.back_said()
        while True:
            if selfupdate.auto:
                try:
                    if selfupdate.checks_itself():
                        await self.pushraker_update(await selfupdate.check())
                except Exception as e:
                    logging.info("[pushraker] update check: %s",
                                 i18n.in_english(e))
                try:
                    if not self._busy():
                        await self.plugin_updates_check()
                except Exception as e:
                    logging.info("[pushraker] plugin update check: %s",
                                 i18n.in_english(e))
            await asyncio.sleep(selfupdate.AUTO_EVERY)

    def update_taken_back(self) -> Optional[bool]:
        """An update that didn't work was taken back, and the version
        before runs (selfupdate.taken_back): said once, as a Pushraker
        error. False: nothing to say, or not by this printer (it has
        Pushraker errors off). None: this printer's settings aren't read
        yet (they are at Klipper's first ready), so it can't tell: it
        asks again then (_taken_back_late)."""
        if not selfupdate.back_due:
            return False
        what, why = selfupdate.taken_back()
        if not what:
            selfupdate.back_said()
            return False
        if not self._ready_once and not self.rows:
            return None
        if ERROR_ROW not in self.rows:
            return False
        selfupdate.back_said()
        self._pushraker_error(what, why, key="update")
        return True

    def _taken_back_late(self) -> None:
        """At this printer's first ready: an update that was taken back
        and that nobody could say yet (no printer had its settings read
        when it was time to)."""
        if self.update_taken_back() is False and self._on_printer:
            selfupdate.back_said()

    async def pushraker_update(self, info: Dict[str, Any]) -> bool:
        """Pushraker updates: a newer release than this one, not notified
        before. Default priority; high for a security update (its
        template). True when it went out."""
        new = str(info.get("latest") or "")
        if not new or not selfupdate.newer(new) or \
                "pushraker_update" not in self.rows:
            return False
        only: List[str] = []
        if selfupdate.notified() == new:
            only = self._update_owed("pushraker", new)
            if not only:
                return False
        how = selfupdate.method()
        event = {"what": "Pushraker", "version": new,
                 "current": __version__.split("+")[0],
                 "date": str(info.get("date") or ""),
                 "security": bool(info.get("security")), "updated": False,
                 "how": i18n.t(selfupdate.HOW[how])
                 if how in selfupdate.HOW else ""}
        event["how"] = self._with_page(event["how"])
        sent = await self._update_send(
            "pushraker", new,
            self._title("pushraker_update", what="Pushraker", version=new),
            self._lines(
                f"Pushraker {new}"
                + (f" ({event['date']})" if event["date"] else "")
                + f" is available. You have {event['current']}.",
                "This is a security update." if event["security"] else "",
                event["how"]), event, only)
        if sent:
            # (only then: a failed send is tried again at the next check)
            selfupdate.mark_notified(new)
        return sent

    def _with_page(self, how: str) -> str:
        """An update notification's last line, with Pushraker's own page
        where its address is known (standalone, the Pushraker address
        set)."""
        try:
            url = self.page_url()
        except Exception:
            url = ""
        return "\n".join(x for x in (how, url) if x)

    async def plugin_owed(self) -> None:
        """The plugin updates told already that a destination's Do not
        disturb held back: to that one now, if it can have them."""
        for u in extensions.REGISTRY.updates():
            only = self._update_owed(str(u["id"]), str(u["latest"]))
            if only and not u["held"]:
                await self.plugin_update(u, only)

    async def plugin_update(self, u: Dict[str, Any],
                            only: Sequence[str] = ()) -> bool:
        """Pushraker updates, for a plugin (extensions.Registry.updates's
        entry): once for each update (the registry keeps which). True
        when it went out. `only`: _update_send."""
        if "pushraker_update" not in self.rows:
            return False
        how = i18n.t("srv.cmp.plugin.how") if u.get("ok") else \
            i18n.t("srv.cmp.plugin.needs", version=u.get("requires"))
        how = self._with_page(how)
        event = {"what": str(u["name"]), "version": str(u["latest"]),
                 "current": str(u["current"]), "date": "",
                 "security": False, "updated": False, "how": how}
        return await self._update_send(
            str(u["id"]), event["version"],
            self._title("pushraker_update", what=event["what"],
                        version=event["version"]),
            self._lines(f"{event['what']} {event['version']} is available. "
                        f"You have {event['current']}.", how),
            event, only)

    async def _rtsp_only(self) -> bool:
        """Whether a camera here needs the FFmpeg plugin (what offers it):
        cfgmod.wants_rtsp."""
        try:
            env = await self._env()
        except Exception:
            return False
        return cfgmod.wants_rtsp(self.settings or {}, env)

    async def _hardware_check(self, objs: Sequence[str]) -> None:
        """Klipper ready: hardware a plugin supports that this printer
        didn't have before (the registry keeps what it had; a printer seen
        for the first time is only recorded: onboarding asked about it),
        its plugin not on here: New supported hardware detected."""
        if not objs:
            return          # (not read: nothing said about its hardware)
        reg = extensions.REGISTRY
        key = str(getattr(self, "printer_key", "printer"))
        # A camera that's RTSP only (Moonraker's webcams): the FFmpeg
        # plugin's "hardware" (a Bambu printer reports it itself)
        if "rtsp_camera" not in objs and await self._rtsp_only():
            objs = list(objs) + ["rtsp_camera"]

        # A printer that says what it has only once it's connected (a
        # Bambu Lab printer: added by its serial number, nothing read
        # first), with an RTSP camera its harness doesn't tell of (a
        # model with no harness of its own): adding it couldn't ask about
        # the FFmpeg plugin, so it's told the first time too
        unasked: List[str] = []
        if not getattr(self.printer, "klipper", True) \
                and "rtsp_camera" in objs:
            man = reg.manifest(str(getattr(self.printer, "key", ""))) or {}
            if "rtsp_camera" not in (man.get("hardware") or []):
                unasked = ["ffmpeg"]

        def look() -> Any:
            # (checksums: off the event loop)
            found = reg.suggestions(list(objs), self._on_printer)
            return found, reg.hardware_new(key, [x["id"] for x in found],
                                           unasked)
        try:
            found, new_ids = await self.eventloop.run_in_thread(look)
        except Exception as e:
            logging.info("[pushraker] new hardware check: %s",
                         i18n.in_english(e))
            return
        new = set(new_ids)
        # Never one removed from this printer on purpose: standalone, off
        # for it (removed, or not added when asked); on a printer,
        # removed from Plugins
        off = set(self._plugins_off()) | set(reg.hardware_declined(key))
        todo = [x for x in found
                if x["id"] in new and not x["installed"]
                and x["id"] not in off]
        if todo:
            await self.hardware_found([x["name"] for x in todo])

    async def hardware_found(self, names: List[str]) -> bool:
        """New supported hardware detected (a System notification, its
        text not editable): the plugins that support it, together."""
        if "pushraker_hardware" not in self.rows:
            return False
        how = self._with_page(i18n.t("srv.cmp.hardware.how_several"
                                     if len(names) > 1
                                     else "srv.cmp.hardware.how_one"))
        event = {"plugins": names, "how": how}
        which = " and ".join([", ".join(names[:-1]), names[-1]]
                             if len(names) > 1 else names)
        return await self._send(
            "pushraker_hardware", self._title("pushraker_hardware"),
            self._lines(f"{self.name} has hardware the {which} plugin"
                        f"{'s' if len(names) > 1 else ''} support"
                        f"{'' if len(names) > 1 else 's'}.", how),
            event=event)

    async def _plugin_updates_now(self) -> List[str]:
        """About's Check for updates: the plugins and harnesses too.
        "<name> <version>" of each with an update ([] when the list
        can't be read: Pushraker's own answer still stands)."""
        try:
            ups = await self.eventloop.run_in_thread(
                extensions.REGISTRY.check_updates)
            return [f"{u['name']} {u['latest']}" for u in ups or []]
        except Exception as e:
            logging.info("[pushraker] plugin update check: %s",
                         i18n.in_english(e))
            return []

    async def plugin_updates_check(self) -> None:
        """The daily check, for plugins (on a printer; standalone, the
        host): read the newest list, notify each new update once."""
        reg = extensions.REGISTRY
        if not any(reg.auto(i) and reg.installed(i) and reg.updatable(e)
                   for i, e in reg.catalog.items()):
            return
        await self.eventloop.run_in_thread(reg.check_updates)
        await self.plugin_owed()
        for u in reg.unnotified():
            if await self.plugin_update(u):
                # (off the loop: the registry's lock is held through a
                # plugin's whole download)
                await self.eventloop.run_in_thread(
                    reg.mark_notified, u["id"], u["latest"])

    async def _ep_updates_check(self, web_request: Any) -> Dict[str, Any]:
        """Check now (the Software updates row on the page): look for
        updates at once and send them, as at a scheduled time but even
        when nothing changed since the last notification."""
        if "updates" not in self.rows:
            raise self.server.error(
                i18n.t("srv.cmp.updates.off"), 400)
        if self._busy():
            raise self.server.error(
                i18n.t("srv.cmp.updates.printing"), 409)
        return await self._update_check(manual=True)

    @staticmethod
    def _uptime() -> Optional[float]:
        try:
            with open(UPTIME_PATH) as f:
                return float(f.read().split()[0])
        except Exception:
            return None

    def _booted_recently(self) -> bool:
        up = self._uptime()
        return up is not None and up < BOOT_WINDOW

    @staticmethod
    def _boot_id() -> str:
        """This boot's ID (a new one at every boot), "" where there is
        none."""
        try:
            with open(BOOT_ID_PATH) as f:
                return f.read().strip()
        except Exception:
            return ""

    async def _check_printer_on(self) -> None:
        """Printer on: Klipper's first ready after the printer was
        switched on. A Moonraker that starts later (a restart, an update)
        is not the printer coming on; nor is one that restarts soon after
        boot, when this boot had its notification already."""
        up = self._uptime()
        if up is None or up >= BOOT_WINDOW:
            return
        bid = self._boot_id()
        self._low_load()
        if bid:
            if bid == self._boot_seen:
                return
            self._boot_seen = bid
            self._low_save()
        if "printer_on" not in self.rows:
            return
        ago = uptime_text(up)
        await self._send("printer_on", self._title("printer_on"),
                         f"The printer booted {ago} ago.",
                         event={"uptime": ago})

    # The boot whose power-loss notification was sent
    _pl_boot = ""

    def _pl_told(self) -> bool:
        """Whether this boot's power-loss notification was sent already
        (Moonraker, or standalone Pushraker, restarting soon after the
        boot while the record is still there); noted when not."""
        bid = self._boot_id()
        self._low_load()
        if not bid:
            return False
        if bid == self._pl_boot:
            self._skip("power_loss", "already sent since this boot")
            return True
        self._pl_boot = bid
        self._low_save()
        return False

    async def _check_power_loss(self) -> None:
        # pl_env_valid is set once the MCUs have reported their saved
        # state, which can take a while after klippy_ready.
        deadline = time.monotonic() + PL_WAIT_TIME
        while time.monotonic() < deadline:
            result = await self._query({"virtual_sdcard": ["pl_env_valid"]})
            if (result.get("virtual_sdcard") or {}).get("pl_env_valid"):
                break
            await asyncio.sleep(2.)
        else:
            return
        filename = ""
        env_path = next((p for p in self.printer.power_loss_env_paths
                         if os.path.isfile(p)), None)
        if env_path is not None:
            try:
                with open(env_path, "r") as f:
                    filename = os.path.basename(
                        json.load(f).get("file_path") or "")
            except Exception as e:
                logging.warning("[pushraker] power-loss file "
                                "unreadable: %s", i18n.in_english(e))
        if not filename and not self._on_printer:
            # Standalone: a record in Moonraker's config folder through its
            # file API; otherwise the print job its history last started
            filename = await self._remote_pl_file()
            if not filename:
                filename = await self._last_job_file()
        self._pl_file = filename
        if self._pl_told():
            return
        details = "Print interrupted by power loss. " \
            "Resume is available on the touchscreen."
        await self._send("power_loss", self._title("power_loss"),
                         f"{shown(filename)}\n{details}" if filename else details,
                         camera_wait=PL_CAMERA_WAIT,
                         event={"file": shown(filename)})

    async def _remote_pl_file(self) -> str:
        """Standalone: the power-loss record's file, for records kept in
        Moonraker's config folder (read through its file API)."""
        client = getattr(self.server, "client", None)
        if client is None or self.printer is None:
            return ""
        marker = "/printer_data/config/"
        for p in self.printer.power_loss_env_paths:
            if marker not in p:
                continue
            rel = p.split(marker, 1)[1]
            try:
                status, text = await client.fetch(
                    "/server/files/config/" + rel)
                if status == 200:
                    return os.path.basename(
                        json.loads(text).get("file_path") or "")
            except Exception as e:
                logging.info("[pushraker] power-loss record: %s",
                             i18n.in_english(e))
        return ""

    async def _last_job_file(self) -> str:
        """The file of the print job Moonraker's history started last."""
        try:
            hist = self.server.lookup_component("history")
            ids = list(getattr(hist, "cached_job_ids", []) or [])
            if not ids:
                return ""
            job = await hist.get_job(ids[-1])
            return os.path.basename(str((job or {}).get("filename") or ""))
        except Exception as e:
            logging.info("[pushraker] job history: %s", i18n.in_english(e))
            return ""

    async def _check_interrupted(self) -> None:
        """Zmod, Kiln OS, the FLSUN T1: the print job a power cut (or a
        crash) interrupted, from the firmware's own record, and how to
        resume it there."""
        try:
            info = await self.printer.interrupted_print(self._query)
        except Exception as e:
            logging.warning("[pushraker] print recovery record "
                            "unreadable: %s", i18n.in_english(e))
            return
        if not info:
            return
        filename = info["file"]
        self._pl_file = filename
        if self._pl_told():
            return
        z = "%.2f" % info["z"] if info.get("z") is not None else ""
        took = format_duration(info["duration"]) \
            if info.get("duration") else ""
        details = "Print interrupted by power loss or a crash" + \
            (f" at Z {z} mm" if z else "") + \
            (f" after {took}" if took else "") + \
            f". {info['resume']} Don't move the bed or the toolhead first."
        await self._send("power_loss", self._title("power_loss"),
                         f"{shown(filename)}\n{details}" if filename
                         else details,
                         camera_wait=PL_CAMERA_WAIT,
                         event={"file": shown(filename), "z": z,
                                "duration": took,
                                "resume": info["resume"]})

    def _own_errors(self, handler: Callable[..., Any]
                    ) -> Callable[..., Any]:
        """An endpoint whose every error is Moonraker's own kind, with
        what went wrong in it: any other exception reaches the page as a
        bare "Internal Server Error" (and Moonraker logs a traceback as
        its own fault)."""
        kind = type(self.server.error("", 500))

        @functools.wraps(handler)
        async def run(web_request: Any) -> Any:
            try:
                # (?lang=: a page opened as ?klingon; i18n.asked)
                lang = await i18n.prepare(
                    (web_request.get_args() or {}).pop("lang", None))
                with i18n.asked(lang, web_request.get_action() == "GET"):
                    # Another site's page, in a browser that reaches this
                    # printer, changes nothing here (door.py)
                    # Standalone, host.py has looked at whoever asks
                    # over the web already, and the rest is the
                    # connector's (HelixScreen through the printer's
                    # Moonraker), whatever its version calls a request
                    ours = door.allowed(web_request)    # (takes the key out)
                    if self._on_printer and not ours:
                        raise self.server.error(
                            i18n.t("srv.host.door.site"), door.REFUSED)
                    return await handler(web_request)
            except kind:
                raise
            except Exception as e:
                logging.exception("[pushraker] %s failed",
                                  getattr(handler, "__name__", "endpoint"))
                raise self.server.error(
                    f"{type(e).__name__}: {e}" if str(e)
                    else type(e).__name__, 500) from None
        return run

    # ---- Spoolman: filament checks ----------------------------------------
    #
    # Toolheads are numbered 1-4 for people; channels are 0-3. The slicer's
    # filaments (T0..) are mapped to channels by print_task_config's
    # extruder_map_table, and each channel's Spoolman spool is in
    # filament_spool_id. Only toolheads the print uses are checked.
    #
    #  * filament_short: a toolhead has not enough filament for the rest of
    #    the print (red), or only just enough (orange, within FILAMENT_CLOSE).
    #    Checked at print start (one notification for all toolheads at risk)
    #    and every FILAMENT_POLL during the print (only when a toolhead gets
    #    worse than already reported). Nothing is sent when all is fine.
    #  * filament_low: a spool is down to filament_low_percent of a full
    #    spool or filament_low_grams, whichever comes first. Once per spool
    #    (remembered across restarts) until it is refilled or replaced.
    #  * spool_switch: the printer refilled from another toolhead.

    def _knows_spools(self) -> bool:
        """The printer itself says what is left on its spools: then that
        is what the two notifications go by, never Spoolman as well."""
        return getattr(self.printer, "own_spools", None) is not None

    def _spoolman_active(self) -> bool:
        return bool(self.spoolman_url) and any(
            r in self.rows for r in SPOOLMAN_ROWS)

    def _start_filament_watch(
        self, filename: str, progress: float, check_start: bool
    ) -> None:
        self._job_map = list(
            self._status["print_task_config"].get("extruder_map_table") or [])
        self._job_ptc = dict(self._status["print_task_config"])
        self._job_tools = set()
        self._job_weights = {}
        self._switched_to = set()
        self._slot_empty_sent = set()
        self._job_progress0 = progress
        self._spool_start = {}
        self._spool_now = {}
        self._spool_before = {}
        self._tool_spools = {}
        self._filament_job += 1
        self._spawn(self._filament_watch(
            self._filament_job, filename, progress, check_start))

    async def _spool(self, spool_id: int) -> Optional[Dict[str, Any]]:
        if not spool_id:
            return None
        try:
            http = self.server.lookup_component("http_client")
            resp = await http.get(
                f"{self.spoolman_url}/api/v1/spool/{spool_id}",
                enable_cache=False)
            if resp.status_code == 200:
                return resp.json()
            logging.warning("[pushraker] Spoolman spool %d: HTTP "
                            "%s", spool_id, resp.status_code)
        except Exception as e:
            logging.warning("[pushraker] Spoolman spool %d: %s",
                            spool_id, i18n.in_english(e))
        return None

    @staticmethod
    def _remaining(spool: Optional[Dict[str, Any]]) -> Optional[float]:
        r = (spool or {}).get("remaining_weight")
        return float(r) if isinstance(r, (int, float)) else None

    @staticmethod
    def _full_weight(spool: Optional[Dict[str, Any]]) -> Optional[float]:
        """A full spool's filament weight: the spool's own initial weight,
        else the filament's net weight."""
        sp = spool or {}
        for w in (sp.get("initial_weight"),
                  (sp.get("filament") or {}).get("weight")):
            if isinstance(w, (int, float)) and w > 0:
                return float(w)
        return None

    def _toolhead(self, channel: int) -> str:
        """A toolhead as the printer names it (its harness's
        toolhead_labels: "Right nozzle"), else "Toolhead 2"."""
        labels = tuple(getattr(getattr(self, "printer", None),
                               "toolhead_labels", ()) or ())
        if 0 <= channel < len(labels) and labels[channel]:
            return str(labels[channel])
        return i18n.t("srv.cmp.toolhead", number=channel + 1)

    def _head_shown(self, channel: int) -> str:
        """...over its spool in a picture: "" for a printer's only
        toolhead, which has no name of its own."""
        if len(self.printer.extruders) == 1 and not \
                self.printer.toolhead_labels:
            return ""
        return self._toolhead(channel)

    @staticmethod
    def _spool_name(spool: Optional[Dict[str, Any]]) -> str:
        fil = (spool or {}).get("filament") or {}
        vendor = (fil.get("vendor") or {}).get("name") or ""
        material = str(fil.get("material") or "").strip()
        fname = str(fil.get("name") or "").strip() or material
        # Spoolman filament names often already start with the vendor (the
        # whole word: "Prusa" isn't the start of "Prusament")
        starts = bool(vendor) and re.match(
            re.escape(vendor) + r"(?![A-Za-z0-9])", fname, re.I) is not None
        if starts:
            vendor = ""
        # ...and often leave the material out ("transparent"): said, right
        # after the vendor ("Alma HIPS transparent")
        if material and not re.search(
                r"(?<![A-Za-z0-9])" + re.escape(material) + r"(?![A-Za-z0-9])",
                fname, re.I):
            if not vendor and fname.lower() != material.lower():
                # The name began with the vendor: the material after it
                v = (fil.get("vendor") or {}).get("name") or ""
                if starts and v:
                    return " ".join(x for x in (
                        v, material, fname[len(v):].strip()) if x)
            return " ".join(x for x in (vendor, material, fname) if x)
        return " ".join(x for x in (vendor, fname) if x)

    def _spool_colour(self, spool: Optional[Dict[str, Any]],
                      ch: int) -> Any:
        """The filament's colour for the picture: one RGB, or a list of
        them for a multi-colour filament (Spoolman's multi_color_hexes,
        else the printer's filament_color_multi), falling back to the
        single colour (Spoolman's color_hex, the printer's rgba)."""
        if images is None:
            return None
        fil = (spool or {}).get("filament") or {}
        multi = [images.parse_hex(v) for v in
                 str(fil.get("multi_color_hexes") or "").split(",") if v]
        multi = [c for c in multi if c]
        if len(multi) > 1:
            return multi
        single = images.parse_hex(fil.get("color_hex"))
        if single:
            return single
        if multi:
            return multi[0]
        # (the print's filaments only during the print: one loaded after
        # it isn't drawn in the colour the toolhead had then)
        ptc = (self._job_ptc if self._job_active else None) \
            or self._status["print_task_config"]
        pm = list(ptc.get("filament_color_multi") or [])
        if ch < len(pm) and isinstance(pm[ch], dict):
            cols = [images.parse_hex(v) for v in (pm[ch].get("colors") or [])]
            cols = [c for c in cols if c]
            if len(cols) > 1:
                return cols
            if cols:
                return cols[0]
        cols = list(ptc.get("filament_color_rgba") or [])
        if ch < len(cols):
            return images.parse_hex(cols[ch])
        return None

    @staticmethod
    def _cap(text: str, cap: Optional[int]) -> str:
        if cap is None or len(text) <= cap:
            return text
        return text[:max(1, cap - 1)].rstrip() + "…"

    @staticmethod
    def _printer_filament(ptc: Dict[str, Any], ch: int) -> str:
        """The filament as the printer knows it (no Spoolman): vendor and
        type, e.g. "Elegoo PLA"."""
        parts = []
        for k in ("filament_vendor", "filament_type"):
            v = list(ptc.get(k) or [])
            val = str(v[ch]).strip() if ch < len(v) else ""
            if val and val.upper() != "NONE":
                parts.append(val)
        return " ".join(parts)

    def _feeding(self, ch: int) -> Optional[Dict[str, Any]]:
        """The MMU slot feeding toolhead `ch` (event.mmu's shape, its slot
        as "slot"), or None: multiACE's head_source, AFC's loaded lane for
        that extruder, Happy Hare's loaded gate (one extruder)."""
        src = self._ace_head(ch)
        if src is not None:
            return self._mmu_event("ace", src[0] + 1, src[1] + 1)
        afc = self.printer.afc_mod if self.printer else None
        if afc and self._afc_lanes:
            load = (self._status.get(afc.OBJECT) or {}).get("current_load")
            obj = afc.lane_object(self._afc_lanes, load) if load else ""
            ext = afc.extruder(self._status, obj) if obj else ""
            if obj and (ext == self._ext_name(ch) or (not ext and ch == 0)):
                return self._afc_mmu(obj)
        if ch == 0:
            for u in self._mmu_units():
                if u["type"] == "happy_hare" and u["active_slot"] is not None:
                    return mmumod.find([u], u["type"], u["id"],
                                       u["active_slot"])
        return None

    def _fed_by(self, it: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """The MMU slot a checked spool is in: the one the check found it
        in (a spool the print job uses later isn't the one loaded now),
        else the one feeding its toolhead."""
        return it["mmu"] if "mmu" in it else self._feeding(it["ch"])

    def _low_desc(self, ch: int, name: str, sid: int,
                  cap: Optional[int] = None,
                  it: Optional[Dict[str, Any]] = None) -> str:
        """A running-low spool by where it is: its MMU slot ("QIDI-0 slot
        2", with the toolhead when there are several), else the
        toolhead."""
        f = self._fed_by(it) if it is not None else self._feeding(ch)
        inner = ", ".join(x for x in (self._cap(name, cap),
                                      i18n.t("srv.cmp.spool", id=sid)
                                      if sid else "") if x)
        if not f or not f.get("slot"):
            # The printer's only toolhead needn't be named
            if inner and not self.printer.toolhead_map and \
                    len(self.printer.extruders) == 1 and \
                    not self.printer.toolhead_labels:
                return inner
            return self._desc(ch, name, sid, cap)
        where = f["slot"]["label"]
        if len(self.printer.extruders) > 1 and not (it or {}).get(
                "any_head"):
            where = i18n.t("srv.cmp.slot_on", slot=where,
                           toolhead=self._toolhead(ch))
        return f"{where} ({inner})" if inner else where

    def _desc(self, ch: int, name: str, sid: int,
              cap: Optional[int] = None) -> str:
        inner = ", ".join(x for x in (self._cap(name, cap),
                                      i18n.t("srv.cmp.spool", id=sid)
                                      if sid else "") if x)
        return f"{self._toolhead(ch)} ({inner})" if inner \
            else self._toolhead(ch)

    def _needed_grams(self, filename: str) -> Dict[int, float]:
        """Slicer filament weight per slicer filament (T0..)."""
        try:
            fm = self.server.lookup_component("file_manager")
            meta = self._meta(filename, fm)
        except Exception:
            return {}
        weights = meta.get("filament_weight")
        if isinstance(weights, (int, float)):
            weights = [weights]
        if not isinstance(weights, list):
            # (Moonraker's own name for the list; the U1's has the one
            # above, as do the file's comments read here)
            weights = meta.get("filament_weights")
        if not isinstance(weights, list):
            total = meta.get("filament_weight_total")
            weights = [total] if total else []
        return {i: float(w) for i, w in enumerate(weights)
                if isinstance(w, (int, float)) and w > 0}

    def _nozzle(self, ch: int) -> Tuple[Any, Any]:
        ex = self.printer.extruders
        st = self._status.get(ex[ch] if ch < len(ex) else "") or {}
        return st.get("nozzle_diameter"), st.get("nozzle_volume_type")

    @staticmethod
    def _colour_multi(src: Dict[str, Any], c: int) -> Any:
        """The printer compares colours on filament_color_multi (the whole
        set, for multi-colour filaments); older firmware has only
        filament_color_rgba."""
        multi = list(src.get("filament_color_multi") or [])
        if c < len(multi) and isinstance(multi[c], dict) and multi[c]:
            return multi[c]
        rgba = list(src.get("filament_color_rgba") or [])
        return {"colors": [str(rgba[c])[:6].upper()]} if c < len(rgba) \
            else None

    def _refill_check(self, ptc: Dict[str, Any], ch: int, c: int,
                      src: Dict[str, Any]) -> Tuple[bool, str]:
        """Whether the printer may refill `ch` from `c`, as
        print_task_config.py (cmd_INNER_AUTO_REPLENISH_FILAMENT) decides
        it, and if not, why, in words for the notification ("" when `c`
        isn't even the same material, which isn't worth a line)."""
        def field(d: Dict[str, Any], k: str, i: int) -> str:
            v = list(d.get(k) or [])
            return str(v[i]).strip() if i < len(v) else ""
        exist = list(ptc.get("filament_exist") or [])
        if c < len(exist) and not exist[c]:
            return False, ""
        same_type = field(ptc, "filament_type", c).lower() == \
            field(src, "filament_type", ch).lower() != ""
        nd, nv = self._nozzle(ch)
        cd, cv = self._nozzle(c)
        if nd is not None and cd is not None and (nd != cd or nv != cv):
            if not same_type:
                return False, ""
            return False, i18n.t(
                "srv.cmp.refill.nozzle_size", theirs=cd, own=nd) \
                if nd != cd else i18n.t(
                    "srv.cmp.refill.nozzle_kind",
                    theirs=cv or i18n.t("srv.cmp.refill.nozzle_other"),
                    own=nv or i18n.t("srv.cmp.refill.nozzle_other"))
        if field(ptc, "filament_vendor", c).upper() in ("", "NONE"):
            return False, (i18n.t("srv.cmp.refill.no_info")
                           if same_type else "")
        for k, what in (("filament_vendor", "srv.cmp.refill.vendor"),
                        ("filament_type", "srv.cmp.refill.type"),
                        ("filament_sub_type", "srv.cmp.refill.sub_type")):
            if field(ptc, k, c).lower() != field(src, k, ch).lower():
                none = i18n.t("srv.cmp.refill.none")
                return False, (i18n.t(what, theirs=field(ptc, k, c) or none,
                                      own=field(src, k, ch) or none)
                               if same_type else "")
        if not ptc.get("replenish_ignore_color") and \
                self._colour_multi(ptc, c) != self._colour_multi(src, ch):
            return False, i18n.t("srv.cmp.refill.colour")
        return True, ""

    def _backups(self, ptc: Dict[str, Any], ch: int,
                 attrs_from: Optional[Dict[str, Any]] = None) -> List[int]:
        """Channels the printer can refill `ch` from, in the order it would
        use them (each one refilled from in turn as the one before runs
        out). `attrs_from` gives `ch`'s own filament (e.g. as it was at
        print start, before it ran out).

        print_task_config.py (cmd_INNER_AUTO_REPLENISH_FILAMENT): same
        nozzle, a vendor set (not NONE), vendor, type and sub-type equal.
        Of those, the first exact colour match (filament_color_multi) in
        toolhead order; else, with "ignore colour", the nearest first
        colour (Rec. 601 weighted RGB distance). When that spool runs out,
        the next is chosen the same way from it."""
        if not ptc.get("auto_replenish_filament"):
            return []
        ignore = bool(ptc.get("replenish_ignore_color"))

        def first_colour(src: Dict[str, Any], c: int) -> str:
            m = self._colour_multi(src, c) or {}
            cols = list(m.get("colors") or [])
            return str(cols[0]).upper()[:6] if cols else ""

        def distance(a: str, b: str) -> float:
            try:
                d = [int(a[i:i + 2], 16) - int(b[i:i + 2], 16)
                     for i in (0, 2, 4)]
            except ValueError:
                return float("inf")
            return ((0.299 * d[0]) ** 2 + (0.587 * d[1]) ** 2
                    + (0.114 * d[2]) ** 2) ** 0.5
        ids = list(ptc.get("filament_spool_id") or [])
        src = attrs_from or ptc
        relaxed = dict(ptc, replenish_ignore_color=True)
        left = [c for c in range(len(ids)) if c != ch
                and self._refill_check(relaxed, ch, c, src)[0]]
        order: List[int] = []
        cur_src, cur = src, ch
        while left:
            exact = [c for c in left if self._colour_multi(ptc, c)
                     == self._colour_multi(cur_src, cur)]
            if exact:
                pick = exact[0]
            elif ignore:
                tc = first_colour(cur_src, cur)
                pick = min(left, key=lambda c: (
                    distance(first_colour(ptc, c), tc), c))
            else:
                break
            order.append(pick)
            left.remove(pick)
            cur_src, cur = ptc, pick
        return order

    def _refill_blockers(self, ptc: Dict[str, Any], ch: int,
                         attrs_from: Optional[Dict[str, Any]] = None
                         ) -> List[Tuple[int, str]]:
        """Toolheads with the same material as `ch` that the printer will
        not refill from, and why: the moment to fix it is now."""
        src = attrs_from or ptc
        ids = list(ptc.get("filament_spool_id") or [])
        out = []
        for c in range(len(ids)):
            if c == ch:
                continue
            ok, why = self._refill_check(ptc, ch, c, src)
            if not ok and why:
                out.append((c, why))
        return out

    @staticmethod
    def _status_of(remaining: float, need: float,
                   tolerance: float = 0.) -> str:
        """red: not enough; orange: enough, but only just; green: fine.
        tolerance: how far off `remaining` can be (a share)."""
        if remaining < need * (1. - tolerance):
            return "red"
        if remaining < need + max(FILAMENT_CLOSE_G, need * FILAMENT_CLOSE):
            return "orange"
        return "green"

    def _seen(self, sid: int, remaining: Optional[float]) -> None:
        """Spoolman's weight for a spool, as read during the job."""
        if not sid or remaining is None or remaining <= 0:
            return
        self._spool_start.setdefault(sid, remaining)
        self._spool_now[sid] = remaining

    def _used(self) -> Optional[Dict[int, float]]:
        """Grams each spool lost since the job started, or None if Spoolman
        isn't tracking usage (nothing used yet well into the print)."""
        used = {sid: max(0., g - self._spool_now.get(sid, g))
                for sid, g in self._spool_start.items()}
        if sum(used.values()) < USAGE_MIN_G and \
                self._progress() > USAGE_GRACE:
            return None
        return used

    def _need_now(self, ch: int) -> Optional[float]:
        """Grams the rest of the print job still needs from channel `ch`:
        the slicer's total for the slicer filaments on it now, minus what
        their spools (including refill spools they moved from) used since
        the job started, per Spoolman. None when that can't be measured:
        no slicer weights, Spoolman not tracking usage, or the watch began
        partway through the job (e.g. power-loss recovery)."""
        if not self._job_weights or \
                self._job_progress0 > RECOVERY_MIN_PROGRESS:
            return None
        used = self._used()
        if used is None:
            return None
        emap = self._job_map or []
        tools = [t for t in self._job_weights
                 if (emap[t] if t < len(emap) else t) == ch]
        if not tools:
            return None
        total = sum(self._job_weights[t] for t in tools)
        spools: Set[int] = set()
        for t in tools:
            spools |= self._tool_spools.get(t, set())
        return max(0., total - sum(
            used.get(sid, 0.) + self._spool_before.get(sid, 0.)
            for sid in spools))

    # -- low-spool memory (once per spool until it is refilled) --

    def _low_load(self) -> Dict[str, float]:
        if self._low_sent is None:
            if (not os.path.exists(self._low_path)
                    and os.path.exists(self._old_low_path)):
                try:
                    os.replace(self._old_low_path, self._low_path)
                except OSError:
                    pass
            try:
                with open(self._low_path) as f:
                    data = json.load(f)
                self._low_sent = {str(k): float(v) for k, v in
                                  (data.get("low_sent") or {}).items()}
                self._boot_seen = str(data.get("boot") or "")
                self._pl_boot = str(data.get("pl_boot") or "")
                if isinstance(data.get("remind"), dict):
                    self._remind_kept = data["remind"]
                kl = data.get("klipper")
                if isinstance(kl, dict) and \
                        kl.get("state") in ("ready", "shutdown"):
                    self._klipper_told = {str(k): str(v)
                                          for k, v in kl.items()}
                th = data.get("thread")
                if self._thread is None and isinstance(th, dict) and \
                        th.get("id") and "file" in th:
                    self._thread = {"id": str(th["id"]),
                                    "file": str(th["file"])}
            except Exception:
                self._low_sent = {}
        return self._low_sent

    def _low_save(self) -> None:
        try:
            tmp = self._low_path + ".tmp"
            state = {"low_sent": self._low_sent or {}}
            if self._thread:
                state["thread"] = self._thread
            if self._boot_seen:
                state["boot"] = self._boot_seen
            if self._pl_boot:
                state["pl_boot"] = self._pl_boot
            if self._remind_kept:
                state["remind"] = self._remind_kept
            if self._klipper_told:
                state["klipper"] = self._klipper_told
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, self._low_path)
        except Exception as e:
            logging.warning("[pushraker] can't save %s: %s",
                            self._low_path, i18n.in_english(e))

    def _low_threshold(self, full: Optional[float]) -> float:
        """Whichever comes first: % of a full spool, or grams."""
        pct = (self.filament_low_percent / 100. * full
               if self.filament_low_percent and full else 0.)
        return max(pct, self.filament_low_grams or 0.)

    def _low_mark(self, sid: int) -> None:
        self._low_load()[str(sid)] = time.time()
        self._low_save()

    async def _check_low(
        self, ptc: Dict[str, Any], ch: int, sid: int,
        spool: Optional[Dict[str, Any]], remaining: float,
        needs: Dict[int, float], at_start: bool = False
    ) -> Optional[Dict[str, Any]]:
        """The spool if it just went below the running-low threshold (sent
        together with the others from the same check, see _low_alert). At
        the start of a print job, also a spool that was reported before:
        it may not have been in the printer, or printed with, for weeks."""
        if remaining <= 0:
            return None         # amount unknown
        sent = self._low_load()
        thr = self._low_threshold(self._full_weight(spool))
        key = str(sid)
        if at_start and thr and remaining <= thr:
            self._low_mark(sid)
            if "filament_low" not in self.rows:
                return None
            return await self._issue(ptc, ch, sid, spool, remaining,
                                     needs.get(ch) or 0., needs)
        if (spool or {}).get("own") and thr < remaining <= thr + \
                OWN_SPOOLS_SLACK * (self._full_weight(spool) or 0.):
            return None
        if key in sent and (not thr or remaining > thr):
            # Refilled, re-weighed or replaced: may alert again later
            del sent[key]
            self._low_save()
            return None
        if not thr or remaining > thr or key in sent:
            return None
        self._low_mark(sid)
        if "filament_low" not in self.rows:
            return None
        # With refill on, the spools the printer would refill it from
        return await self._issue(ptc, ch, sid, spool, remaining,
                                 needs.get(ch) or 0., needs)

    @staticmethod
    def _enough(it: Dict[str, Any]) -> bool:
        return it["rem"] >= it["need"]

    def _low_need_line(self, it: Dict[str, Any]) -> str:
        """Running low isn't running out: say whether this print fits."""
        return (f"This print needs ~{it['need']:.0f} g: "
                + ("enough is left for it." if self._enough(it)
                   else "more than is left."))

    def _low_text(self, it: Dict[str, Any], cap: Optional[int]) -> str:
        left = (f"{it['rem']:.0f} of {it['full']:.0f} g left" if it["full"]
                else f"{it['rem']:.0f} g left")
        lines = [f"{self._low_desc(it['ch'], it['name'], it['sid'], cap, it)}"
                 f": {left}.",
                 self._low_need_line(it) if it["need"] else ""]
        for n, b in enumerate(it["backups"]):
            if b.get("ace"):
                lines.append(self._quad_line(n, self._bdesc(b, cap)))
                continue
            lines.append(
                ("Then" if n else "Refill is on. Next")
                + f": {self._bdesc(b, cap)}"
                + (f", {b['rem']:.0f} g left" if b["rem"] > 0
                   else ", amount left unknown")
                + f", {self._match_text(b)}.")
        if not it["backups"] and it["refill_on"]:
            lines.append("Refill is on. " + (
                "No exact match spool for refill found on printer."
                if it["exact"] else
                "No compatible spool for refill found on printer."))
        if not it["backups"]:
            lines.extend(self._ace_none_lines(it["ch"]))
        lines.extend(self._blocker_lines(it))
        return self._lines(*lines)

    @staticmethod
    def _quad_line(n: int, slot: str) -> str:
        """Quad Replenish's slot for a toolhead, the `n`th from 0."""
        return f"Then: {slot}, an exact match." if n else \
            f"Quad Replenish is on: {slot} is an exact match."

    @staticmethod
    def _match_text(b: Dict[str, Any]) -> str:
        return ("an exact match" if b.get("exact") else
                "an inexact match (same filament, different colour)")

    def _blocker_lines(self, it: Dict[str, Any]) -> List[str]:
        return [f"Won't refill from {self._toolhead(c)}: {why}."
                for c, why in it.get("blockers") or []]

    def _low_row(self, it: Dict[str, Any]) -> Dict[str, Any]:
        """Like the not-enough picture (with the refill spool, or a note
        that there is none), worded as running low."""
        row = self._issue_row(dict(it, status="orange"))
        row.update(word=i18n.t("srv.pic.low"),
                   needs=i18n.t("srv.pic.needs_enough" if self._enough(it)
                                else "srv.pic.needs_more",
                                grams=f"{it['need']:.0f}")
                   if it["need"] else "")
        for r in row.get("refills") or []:
            r["status"] = "ink" if not it["need"] else r["status"]
        return row

    async def _low_alert(self, items: List[Optional[Dict[str, Any]]]) -> None:
        """Spools that went below the threshold in the same check: one
        notification, in toolhead order (split only if the service's
        length limit requires it)."""
        lows = sorted((it for it in items if it), key=lambda i: i["ch"])
        if not lows:
            return
        title = self._title("filament_low") if len(lows) == 1 else \
            self._title("filament_lows", n=len(lows))
        await self._send_parts("filament_low", None, packer=(
            title, "", lows, self._low_text, self._low_row),
            event_fn=self._issues_event("", len(lows)))

    # -- not enough filament --

    async def _issue(
        self, ptc: Dict[str, Any], ch: int, sid: int,
        spool: Optional[Dict[str, Any]], remaining: float, need: float,
        needs: Dict[int, float]
    ) -> Dict[str, Any]:
        """Everything a not-enough notification says about one toolhead,
        including the spools the printer could refill it from."""
        ids = list(ptc.get("filament_spool_id") or [])
        it: Dict[str, Any] = dict(
            ch=ch, sid=sid, name=self._spool_name(spool), rem=remaining,
            full=self._full_weight(spool), colour=self._spool_colour(spool, ch),
            need=need, status=self._status_of(remaining, need),
            refill_on=bool(ptc.get("auto_replenish_filament")),
            exact=not ptc.get("replenish_ignore_color"), backups=[])
        unknown_backup = False
        total = max(0., remaining)

        own_colour = self._colour_multi(self._job_ptc or ptc, ch)
        it["blockers"] = self._refill_blockers(ptc, ch, self._job_ptc or None) \
            if it["refill_on"] else []
        for c in self._backups(ptc, ch, self._job_ptc or None):
            b_sid = ids[c] if c < len(ids) else 0
            b = await self._spool(b_sid)
            b_rem = self._remaining(b)
            if b_rem is None:
                continue
            own = needs.get(c, 0.)
            if b_rem <= 0:
                # Loaded, but Spoolman thinks it's empty: amount unknown
                unknown_backup = True
            elif b_rem - own <= 0:
                # The print needs all of it itself: nothing to spare
                continue
            else:
                total += b_rem - own
            it["backups"].append(dict(
                ch=c, sid=b_sid, name=self._spool_name(b), rem=b_rem,
                full=self._full_weight(b), colour=self._spool_colour(b, c),
                own=own, exact=self._colour_multi(ptc, c) == own_colour))
        # multiACE: the slots Quad Replenish would reload from, before the
        # other toolheads (quad_first, the default) or after them. Their
        # amounts are not known here.
        ace_backups = self._ace_backups(ch)
        if ace_backups:
            unknown_backup = True
            it["backups"] = (ace_backups + it["backups"]
                             if self._ace().get("quad_first", True)
                             else it["backups"] + ace_backups)
        it["total"] = total
        it["together"] = self._status_of(total, need)
        it["unknown_backup"] = unknown_backup
        if unknown_backup and it["together"] != "green":
            it["together"] = "orange"
        if remaining <= 0:
            it["status"] = "unknown"
        if (spool or {}).get("own"):
            self._own_issue(it, spool or {})
        return it

    def _issue_text(self, it: Dict[str, Any], cap: Optional[int]) -> str:
        desc = self._low_desc(it['ch'], it['name'], it['sid'], cap, it)
        if it["status"] == "unknown":
            lines = [f"{desc}: amount of filament left is unknown (Spoolman "
                     f"shows {it['rem']:.0f} g). Needs ~{it['need']:.0f} g."]
        else:
            what = ("not enough filament." if it["status"] == "red"
                    else "remaining filament may be insufficient.")
            lines = [f"{desc}: {what} Needs ~{it['need']:.0f} g, "
                     f"{it['rem']:.0f} g left."]
        if it["backups"]:
            for n, b in enumerate(it["backups"]):
                if b.get("ace"):
                    lines.append(self._quad_line(n, self._bdesc(b, cap)))
                    continue
                lines.append(
                    ("Then" if n else "Refill is on. Next")
                    + f": {self._bdesc(b, cap)}"
                    + (f", {b['rem']:.0f} g left" if b["rem"] > 0
                       else ", amount left unknown")
                    + f", {self._match_text(b)}." + (
                        f" This print also needs ~{b['own']:.0f} g from it."
                        if b["own"] and b["rem"] > 0 else ""))
            unknown = it["unknown_backup"] or it["status"] == "unknown"
            if unknown and it["together"] == "green":
                lines.append(f"Together at least {it['total']:.0f} g: "
                             "enough for this print.")
            elif unknown:
                lines.append(f"Together {it['total']:.0f} g plus an unknown "
                             "amount: may be insufficient.")
            else:
                lines.append(f"Together {it['total']:.0f} g: " + {
                    "green": "enough for this print.",
                    "orange": "may be insufficient.",
                    "red": "still not enough."}[it["together"]])
        elif it["refill_on"]:
            lines.append("Refill is on. " + (
                "No exact match spool for refill found on printer."
                if it["exact"] else
                "No compatible spool for refill found on printer."))
        if not it["backups"]:
            lines.extend(self._ace_none_lines(it["ch"]))
        lines.extend(self._blocker_lines(it))
        return "\n".join(lines)

    def _check_drivers(self, ps: Dict[str, Any]) -> None:
        temps = {axis: (self._status.get(d) or {}).get("temperature")
                 for d, axis in self.printer.drivers.items()}
        known = [float(t) for t in temps.values() if t is not None]
        if self._driver_hot_sent:
            if known and max(known) < self.driver_hot - DRIVER_COOL:
                self._driver_hot_sent = False
            return
        hot = [a for a, t in temps.items()
               if t is not None and float(t) >= self.driver_hot]
        if not hot:
            return
        self._driver_hot_sent = True
        printing = self._job_active and ps.get("state") == "printing"
        filename = (ps.get("filename") or "") if printing else ""
        self._spawn(self._send(
            "driver_hot", self._title("driver_hot"),
            self._lines(shown(filename) if filename else "", *(
                f"{a} driver: {temps[a]:.0f} °C"
                + (f" (alert at {self.driver_hot:.0f} °C)" if a in hot
                   else "")
                for a in self.printer.drivers.values()
                if temps[a] is not None)),
            event={"limit": self.driver_hot, "drivers": [
                {"name": a, "temperature": float(temps[a]),
                 "hot": a in hot}
                for a in self.printer.drivers.values()
                if temps[a] is not None]}))

    def _issue_row(self, it: Dict[str, Any]) -> Dict[str, Any]:
        slot = (it.get("mmu") or {}).get("slot") or {}
        row = dict(toolhead=slot.get("label") or self._head_shown(it["ch"]),
                   word=i18n.t({"red": "srv.pic.short",
                                "orange": "srv.pic.close",
                                "unknown": "srv.pic.amount"}[it["status"]]),
                   status=it["status"],
                   needs=i18n.t("srv.pic.needs", grams=f"{it['need']:.0f}"),
                   remaining=it["rem"], full=it["full"], colour=it["colour"],
                   name=it["name"], unknown=it["status"] == "unknown")
        if it["backups"]:
            # The whole chain, in the order the printer would use it
            row["refills"] = [dict(
                toolhead=self._blabel(b), remaining=b["rem"],
                full=b["full"], colour=b["colour"], name=b["name"],
                status=it["together"],
                unknown=b["rem"] is not None and b["rem"] <= 0,
                match=i18n.t("srv.pic.exact" if b.get("exact")
                             else "srv.pic.inexact"),
                inexact=not b.get("exact"))
                for b in it["backups"]]
        elif it["refill_on"]:
            blockers = it.get("blockers") or []
            if blockers:
                c, why = blockers[0]
                row["note"] = [i18n.t("srv.pic.refill_on"),
                               i18n.t("srv.pic.wont",
                                      toolhead=self._toolhead(c)), why]
            else:
                row["note"] = [i18n.t("srv.pic.refill_on"),
                               *i18n.t("srv.pic.no_exact" if it["exact"]
                                       else "srv.pic.no_match").split("\n")]
        elif self._ace_head(it["ch"]) is not None:
            row["note"] = self._ace_none_lines(it["ch"])
        return row

    def _issue_event(self, it: Dict[str, Any],
                     cap: Optional[int]) -> Dict[str, Any]:
        """One toolhead in event.issues: the spool, what the print job
        needs, the backups the printer would refill from (in order) and
        what together they hold. label: as the notification writes it."""
        feeding = self._fed_by(it)
        return {
            "label": self._low_desc(it["ch"], it["name"], it["sid"], cap,
                                    it),
            "extruder": None if it.get("any_head")
            else self._ext_name(it["ch"]),
            "slot": feeding["slot"]["label"]
            if feeding and feeding.get("slot") else None,
            "mmu": feeding,
            "name": it["name"] or None, "spool_id": it["sid"] or None,
            "status": it["status"], "grams_left": it["rem"],
            "grams_full": it.get("full"), "grams_needed": it.get("need"),
            "enough": self._enough(it) if it.get("need") else None,
            "refill": bool(it.get("refill_on")),
            "refill_exact": bool(it.get("exact")),
            "backups": [{
                "label": self._bdesc(b, cap), "ace": bool(b.get("ace")),
                "extruder": None if b.get("ace") or b.get("label")
                else self._ext_name(b["ch"]),
                "slot": self._ace_label(*b["ace"]) if b.get("ace")
                else b.get("label"),
                "name": b["name"] or None, "spool_id": b.get("sid") or None,
                "grams_left": b["rem"], "grams_full": b.get("full"),
                "also_needed": b["own"] if b.get("own") and b["rem"]
                and b["rem"] > 0 else None,
                "exact": bool(b.get("exact"))}
                for b in it.get("backups") or []],
            "together": {
                "grams": it.get("total"), "status": it.get("together"),
                "unknown": bool(it.get("unknown_backup")
                                or it["status"] == "unknown")},
            "quad_replenish": self._qr_event(it["ch"])
            if not it.get("backups") else None,
            "blockers": [{"extruder": self._ext_name(c), "reason": why}
                         for c, why in it.get("blockers") or []]}

    def _issues_event(self, file: str, count: int) -> Any:
        def make(items: List[Dict[str, Any]], caps: List[Optional[int]],
                 head: str, part: Optional[int], parts: int
                 ) -> Dict[str, Any]:
            return {"file": head or file or None, "count": count,
                    "issues": [self._issue_event(it, cap)
                               for it, cap in zip(items, caps)],
                    "part": part, "parts": parts if part else None}
        return make

    def _short_title(self, issues: List[Dict[str, Any]]) -> str:
        if len(issues) == 1:
            return self._title({"red": "filament_short",
                                "orange": "filament_close",
                                "unknown": "filament_unknown"}[
                                    issues[0]["status"]])
        return self._title("filament_problems", n=len(issues))

    async def _short_alert(
        self, filename: str, issues: List[Dict[str, Any]]
    ) -> None:
        """One notification (or as few as the service's length limit
        allows) for all toolheads at risk, in toolhead order."""
        issues = sorted(issues, key=lambda i: i["ch"])
        title = self._short_title(issues)
        await self._send_parts("filament_short", None, packer=(
            title, shown(filename), issues, self._issue_text,
            self._issue_row), event_fn=self._issues_event(
                shown(filename), len(issues)))

    async def _filament_watch(
        self, job: int, filename: str, progress: float, check_start: bool
    ) -> None:
        ptc = (await self._query({"print_task_config": PTC_FIELDS})
               ).get("print_task_config") or {}
        self._status["print_task_config"].update(ptc)
        self._job_ptc = dict(ptc)
        ids = list(ptc.get("filament_spool_id") or [])
        emap = list(ptc.get("extruder_map_table") or [])
        self._job_map = emap
        weights = self._needed_grams(filename)
        self._job_weights = weights
        self._job_tools = set(weights) or {
            t for t, c in enumerate(emap[:len(ids)]) if isinstance(c, int)}
        if self._knows_spools():
            if any(r in self.rows for r in cfgmod.SPOOLMAN_ONLY):
                await self._watch_known(job, filename, check_start)
            return
        if not self._spoolman_active():
            return      # seeded for the runout hold and the backup switch
        if not self.printer.toolhead_map:
            await self._watch_known(job, filename, check_start)
            return
        need: Dict[int, float] = {}
        for tool, grams in weights.items():
            ch = emap[tool] if tool < len(emap) else tool
            if isinstance(ch, int) and 0 <= ch < len(ids):
                # Started partway (power-loss recovery): what's left of the
                # job can't be measured, so only the spools are watched
                need[ch] = need.get(ch, 0.) + (
                    grams if progress <= RECOVERY_MIN_PROGRESS else 0.)
                if ids[ch]:
                    self._tool_spools.setdefault(tool, set()).add(ids[ch])
        if not need:
            used = list(ptc.get("extruders_used") or [])
            need = {ch: 0. for ch, u in enumerate(used) if u}
        # channel -> {sid, reported: 0 nothing, 1 orange, 2 red}
        track: Dict[int, Dict[str, Any]] = {}
        issues = []
        spools: Dict[int, Tuple[Optional[Dict[str, Any]], float]] = {}
        # Toolheads whose spool couldn't be read (Spoolman offline): asked
        # for again at every look
        missing: Set[int] = set()
        for ch in sorted(need):
            sid = ids[ch] if ch < len(ids) else 0
            if not sid:
                self._skip(f"filament ({self._toolhead(ch)})",
                           "no Spoolman spool assigned")
                continue
            spool = await self._spool(sid)
            remaining = self._remaining(spool)
            if spool is None:
                missing.add(ch)
                self._skip(f"filament (spool #{sid})", "Spoolman didn't "
                           "give it; asked again every "
                           f"{FILAMENT_POLL:.0f} s")
                continue
            if remaining is None:
                self._skip(f"filament (spool #{sid})",
                           "Spoolman has no remaining weight for it")
                continue
            track[ch] = dict(sid=sid, reported=0)
            spools[ch] = (spool, remaining)
            self._seen(sid, remaining)
            # Spoolman at 0 g (or less) for a loaded spool: amount unknown
            if remaining <= 0 and not self.filament_unknown:
                continue
            if need[ch] > 0 and (remaining <= 0 or self._status_of(
                    remaining, need[ch]) != "green"):
                it = await self._issue(ptc, ch, sid, spool, remaining,
                                       need[ch], need)
                # Unknown amounts are only reported at print start
                track[ch]["reported"] = RANK.get(it["status"], 0)
                issues.append(it)
        warned: Set[int] = set()
        if issues and check_start and "filament_short" in self.rows:
            # One warning at print start: a spool that is not enough (or
            # only just) is not also reported as running low
            for it in issues:
                self._low_mark(it["sid"])
                warned.add(it["sid"])
            await self._short_alert(filename, issues)
        await self._low_alert([
            await self._check_low(ptc, ch, track[ch]["sid"], spool,
                                  remaining, need, at_start=check_start)
            for ch, (spool, remaining) in spools.items()
            if track[ch]["sid"] not in warned])
        if not track and not missing:
            return
        logging.info("[pushraker] filament: watching %s", ", ".join(
            f"{self._toolhead(ch)} spool #{t['sid']}"
            for ch, t in track.items()) or "for Spoolman")
        while True:
            await asyncio.sleep(FILAMENT_POLL)
            if job != self._filament_job or not self._job_active:
                return
            if self._status["print_stats"].get("state") != "printing":
                continue
            try:
                await self._poll_spools(filename, track)
                if missing:
                    await self._late_spools(filename, track, missing, need,
                                            check_start)
            except Exception as e:
                # (one look that fails never ends the watch)
                logging.warning("[pushraker] filament: %s",
                                i18n.in_english(e))

    async def _poll_spools(
        self, filename: str, track: Dict[int, Dict[str, Any]]
    ) -> None:
        ptc = self._status["print_task_config"]
        ids = list(ptc.get("filament_spool_id") or [])
        # Toolheads the printer switched to (refill) are watched too
        for ch in self._switched_to - set(track):
            if ch < len(ids) and ids[ch]:
                track[ch] = dict(sid=ids[ch], reported=0)
        fetched: Dict[int, Tuple[int, Optional[Dict[str, Any]],
                                 Optional[float]]] = {}
        for ch, t in track.items():
            sid = ids[ch] if ch < len(ids) and ids[ch] else t["sid"]
            spool = await self._spool(sid)
            remaining = self._remaining(spool)
            self._seen(sid, remaining)
            fetched[ch] = (sid, spool, remaining)
        needs = {ch: self._need_now(ch) or 0. for ch in track}
        issues = []
        lows = []
        for ch, t in track.items():
            sid, spool, remaining = fetched[ch]
            if remaining is None:
                continue
            if sid != t["sid"]:
                logging.info("[pushraker] filament: %s now spool "
                             "#%d (%.0f g)", self._toolhead(ch), sid,
                             remaining)
                t.update(sid=sid, reported=0)
            need = needs.get(ch) or 0.
            if remaining <= 0:
                continue        # amount unknown: nothing to compare
            status = self._status_of(remaining, need) if need > 0 \
                else "green"
            # Only when it got worse than already reported; then it isn't
            # also reported as running low
            if RANK[status] > t["reported"] and "filament_short" in self.rows:
                t["reported"] = RANK[status]
                issues.append(await self._issue(
                    ptc, ch, sid, spool, remaining, need, needs))
                self._low_mark(sid)
            else:
                lows.append(await self._check_low(ptc, ch, sid, spool,
                                                  remaining, needs))
        if issues:
            await self._short_alert(filename, issues)
        await self._low_alert(lows)

    async def _late_spools(self, filename: str,
                           track: Dict[int, Dict[str, Any]],
                           missing: Set[int], need: Dict[int, float],
                           check_start: bool) -> None:
        """The spools that couldn't be read when the print started: once
        Spoolman gives one, it is checked as at the start, for what the
        print still needs, and watched from then on."""
        ptc = self._status["print_task_config"]
        ids = list(ptc.get("filament_spool_id") or [])
        issues, lows = [], []
        printed = self._printed_grams(filename)
        needs = {ch: max(0., g - printed) for ch, g in need.items()}
        for ch in sorted(missing):
            sid = ids[ch] if ch < len(ids) else 0
            spool = await self._spool(sid)
            if spool is None and sid:
                continue
            missing.discard(ch)
            remaining = self._remaining(spool)
            if remaining is None or ch in track:
                continue
            for tool, c in enumerate(self._job_map or []):
                if c == ch and tool in self._job_weights:
                    self._tool_spools.setdefault(tool, set()).add(sid)
            # What this toolhead used until now isn't known: at most all
            # that was printed, so never a false "not enough"
            self._spool_before[sid] = printed
            left = needs.get(ch, 0.)
            track[ch] = dict(sid=sid, reported=0)
            self._seen(sid, remaining)
            if remaining <= 0 and not self.filament_unknown:
                continue
            if left > 0 and "filament_short" in self.rows and (
                    remaining <= 0 or
                    self._status_of(remaining, left) != "green"):
                it = await self._issue(ptc, ch, sid, spool, remaining, left,
                                       needs)
                track[ch]["reported"] = RANK.get(it["status"], 0)
                if check_start:
                    issues.append(it)
                    self._low_mark(sid)
                    continue
            lows.append(await self._check_low(
                ptc, ch, sid, spool, remaining, needs, at_start=check_start))
        if issues:
            await self._short_alert(filename, issues)
        await self._low_alert(lows)

    def _printed_grams(self, filename: str) -> float:
        """What the print has used so far, by its length; infinite when
        that can't be told."""
        length = self._filament_total(filename)
        try:
            done = float(self._status["print_stats"].get(
                "filament_used") or 0.)
        except (TypeError, ValueError):
            done = 0.
        if length <= 0:
            return float("inf")
        return sum(self._job_weights.values()) * min(1., done / length)

    # -- a printer without a toolhead map of its own --
    #
    # Which spool a print job draws from is known there in two ways:
    #  * an MMU's software says which spool is behind each of the slicer's
    #    tools (its plugin's tool_spools: AFC's lanes, Happy Hare's gates),
    #    on one toolhead or several;
    #  * else, with one toolhead, Moonraker's active spool ([spoolman]'s
    #    spool_id).
    # Several toolheads and neither: nothing says which spool is on which,
    # and nothing is sent. What the job needs of a spool is said only where
    # the file gives it for that spool: a false "not enough filament" is
    # worse than none.

    async def _active_spool(self) -> Tuple[bool, int]:
        """Moonraker's active spool: (whether it could be asked, its id;
        0 with none chosen)."""
        try:
            sm = self.server.lookup_component("spoolman", None)
            if sm is None:
                return False, 0
            if hasattr(sm, "spool_id"):
                sid = sm.spool_id
            else:
                # Off the printer: asked of the printer's Moonraker
                client = getattr(self.server, "client", None)
                if client is None:
                    return False, 0
                sid = (await client.call("server.spoolman.get_spool_id")
                       or {}).get("spool_id")
        except Exception as e:
            logging.info("[pushraker] filament: Moonraker's active spool "
                         "not known: %s", i18n.in_english(e))
            return False, 0
        return True, sid if isinstance(sid, int) and sid > 0 else 0

    def _mmu_spools(self) -> Optional[Dict[int, Dict[str, Any]]]:
        """Slicer tool -> {sid (0: no spool chosen), ch: its toolhead, mmu:
        its slot (event.mmu's shape), active: loaded now}, from the MMU
        plugins that know (tool_spools). None: no plugin here does."""
        out: Optional[Dict[int, Dict[str, Any]]] = None
        twice: Set[int] = set()
        ex = self.printer.extruders
        for mod in getattr(self.printer, "mmu_mods", None) or []:
            known = getattr(mod, "tool_spools", None)
            if known is None:
                continue
            try:
                rows = list(known(self._status, self.printer.objects) or [])
            except Exception as e:
                logging.warning("[pushraker] %s: spools not read: %s",
                                getattr(mod, "MMU_TYPE", "MMU"),
                                i18n.in_english(e))
                continue
            out = {} if out is None else out
            units = self._mmu_units()
            for r in rows:
                try:
                    tool = int(r["tool"])
                    sid = int(r.get("spool_id") or 0)
                except (KeyError, TypeError, ValueError):
                    continue
                name = str(r.get("extruder") or "")
                if name in ex:
                    ch = ex.index(name)
                elif len(ex) == 1:
                    ch = 0
                else:
                    continue    # which toolhead it feeds isn't known
                if tool in out:
                    twice.add(tool)
                out[tool] = dict(
                    sid=max(0, sid), ch=ch, active=bool(r.get("active")),
                    mmu=mmumod.find(units, getattr(mod, "MMU_TYPE", ""),
                                    r.get("unit"), r.get("slot")))
        for tool in twice:
            (out or {}).pop(tool, None)
        return out

    def _file_grams(self, filename: str) -> Tuple[
            Dict[int, float], Optional[Set[int]], float, bool]:
        """What the file says of its filament: grams for each slicer tool
        ({} when it gives no list: Bambu Studio's files, an older
        Moonraker), the tools it uses (None when it doesn't say), the
        grams in all, and whether it has filament changes."""
        try:
            meta = self._meta(filename)
        except Exception:
            meta = {}

        def number(v: Any) -> float:
            return float(v) if isinstance(v, (int, float)) \
                and not isinstance(v, bool) and v > 0 else 0.
        split = meta.get("filament_weight")
        if not isinstance(split, list):
            split = meta.get("filament_weights")
        grams = {i: number(w) for i, w in enumerate(split)
                 if number(w)} if isinstance(split, list) else {}
        total = number(meta.get("filament_weight_total")) or \
            number(meta.get("filament_weight")) or sum(grams.values())
        tools: Optional[Set[int]] = None
        ref = meta.get("referenced_tools")
        if isinstance(ref, list) and ref and all(
                isinstance(t, int) and t >= 0 for t in ref):
            tools = set(ref)
        return grams, tools, total, bool(number(
            meta.get("filament_change_count")))

    async def _watch_known(self, job: int, filename: str,
                           check_start: bool) -> None:
        """The filament checks on a printer without a toolhead map: at
        the start of the print job and every FILAMENT_POLL after it. A
        spool that shows up later (chosen after the start, loaded by the
        MMU, Spoolman back) is checked when it does."""
        own = self._knows_spools()
        if not own and not getattr(self.printer, "klipper", True):
            return      # (no Moonraker: no active spool to ask for)
        grams, tools, total, changes = self._file_grams(filename)
        single = not own and self._mmu_spools() is None
        watch: Dict[str, Any] = dict(
            single=single, track={}, met=set(), tools=None, grams={},
            own=own)
        if own:
            pass        # (_own_units: what the file says can come later)
        elif single:
            if len(self.printer.extruders) != 1:
                self._skip("filament", "several toolheads, and nothing "
                           "says which spool is on which")
                return
            # The file's weight is this spool's only when the job prints
            # from one spool: one filament in its list; or no list, and
            # neither several tools, filament changes nor an MMU
            mmu = bool(getattr(self.printer, "mmu_mods", None)) or any(
                o in self.printer.objects for o in ("AFC", "mmu"))
            if grams:
                one = next(iter(grams.values())) if len(grams) == 1 else 0.
            else:
                one = total if not mmu and not changes \
                    and len(tools or ()) <= 1 else 0.
            if one:
                watch["grams"] = {0: one}
            else:
                self._skip("not enough filament", "the file doesn't say "
                           "what it needs of one spool")
        elif grams:
            watch.update(grams=grams, tools=set(grams))
        else:
            watch["tools"] = tools
            if tools and len(tools) == 1 and total:
                watch["grams"] = {next(iter(tools)): total}
        first = True
        while True:
            if not first:
                await asyncio.sleep(min(FILAMENT_POLL, OWN_SPOOLS_POLL)
                                    if own else FILAMENT_POLL)
                if job != self._filament_job or not self._job_active:
                    return
                if self._status["print_stats"].get("state") != "printing":
                    continue
            try:
                await self._check_known(filename, watch, first, check_start)
            except Exception:
                logging.exception("[pushraker] filament check failed")
            first = False

    def _own_units(self, filename: str, watch: Dict[str, Any]
                   ) -> Dict[int, Dict[str, Any]]:
        """_known_units from the printer's own data (Printer.own_spools),
        by slot: those this print takes filament from, the one in use now,
        and those met before. Two of the slicer's filaments can come from
        one slot: what the print needs of it is both."""
        rows = {r["key"]: r for r in
                self.printer.own_spools(self._status) or []}
        grams = self._file_grams(filename)[0]
        need = {k: sum(grams.get(t, 0.) for t in r["tools"])
                for k, r in rows.items()}
        watch["grams"] = {k: g for k, g in need.items() if g}
        units = self._mmu_units()
        ex = self.printer.extruders
        out: Dict[int, Dict[str, Any]] = {}
        for k, r in rows.items():
            mine = bool(need[k]) if grams else bool(r["tools"])
            if r["left"] is None or not r["id"] or not (
                    mine or r["active"] or k in watch["track"]):
                continue
            head = r["nozzle"]
            known = head is not None and head < len(ex)
            backups = [self._own_backup(rows[b], units, need[b], watch)
                       for b in r["backups"] if b in rows]
            out[k] = dict(
                sid=r["id"], ch=head if known else 0,
                mmu=mmumod.find(units, r["mmu"], r["unit"], r["slot"]),
                spool=dict(self._own_spool(r), own=dict(
                    exact=r["exact"], tolerance=r["tolerance"],
                    refill=bool(r["refill"]), backups=backups,
                    any_head=not known)))
        return out

    @staticmethod
    def _own_spool(r: Dict[str, Any]) -> Dict[str, Any]:
        """One of the printer's own spools, as Spoolman would have it."""
        return {"remaining_weight": r["left"], "initial_weight": r["full"],
                "filament": {
                    "name": r["name"], "vendor": {"name": r["vendor"]},
                    "color_hex": r["color"],
                    "multi_color_hexes": ",".join(r["colors"])}}

    def _own_backup(self, r: Dict[str, Any], units: List[Dict[str, Any]],
                    need: float, watch: Dict[str, Any]) -> Dict[str, Any]:
        """A spool the printer goes on from by itself, as _issue has them:
        "own": what the print still needs of it for itself."""
        spool = self._own_spool(r)
        at = mmumod.find(units, r["mmu"], r["unit"], r["slot"]) or {}
        t = watch["track"].get(r["key"])
        used = max(0., self._spool_start.get(r["id"], 0.)
                   - self._spool_now.get(r["id"], 0.)) if t else 0.
        return dict(
            ch=0, sid=0, label=(at.get("slot") or {}).get("label") or "",
            name=self._spool_name(spool), rem=r["left"] or 0.,
            full=r["full"], colour=self._spool_colour(spool, -1),
            own=max(0., need - used), exact=True, sure=r["exact"]
            and r["left"] is not None)

    def _own_issue(self, it: Dict[str, Any], spool: Dict[str, Any]) -> None:
        """_issue's, for one of the printer's own spools: no number, the
        AMS's slots to go on from in place of toolheads."""
        own = spool["own"]
        backups = [b for b in own["backups"]
                   if b["rem"] <= 0 or b["rem"] > b["own"]]
        total = it["rem"] + sum(max(0., b["rem"] - b["own"])
                                for b in backups)
        it.update(
            sid=0, any_head=own["any_head"], refill_on=own["refill"],
            exact=True, backups=backups, total=total,
            status=self._status_of(it["rem"], it["need"], own["tolerance"]),
            together=self._status_of(total, it["need"], own["tolerance"]),
            unknown_backup=any(b["rem"] <= 0 for b in backups))

    def _own_rank(self, spool: Dict[str, Any], remaining: float,
                  need: float) -> int:
        """How short one of the printer's own spools is (RANK). 0 when the
        spools it goes on from by itself have enough, or when what is on
        one of them isn't known well enough to say."""
        own = spool["own"]
        if not all(b["sure"] for b in own["backups"]):
            return 0
        total = remaining + sum(max(0., b["rem"] - b["own"])
                                for b in own["backups"])
        return RANK[self._status_of(total, need, own["tolerance"])]

    async def _known_units(self, watch: Dict[str, Any]
                           ) -> Dict[int, Dict[str, Any]]:
        """What to check now, by slicer tool (0 with Moonraker's active
        spool): the tools the file uses; where it doesn't say which, the
        one loaded now and those met before."""
        if watch["single"]:
            ok, sid = await self._active_spool()
            return {0: dict(sid=sid, ch=0)} if ok else {}
        tools = watch["tools"]
        return {t: u for t, u in (self._mmu_spools() or {}).items()
                if (t in tools if tools is not None
                    else u["active"] or t in watch["track"])}

    def _known_need(self, filename: str, key: int, t: Dict[str, Any],
                    watch: Dict[str, Any]) -> float:
        """Grams the rest of the print job needs of this tool's spool; 0
        when that can't be measured. With one spool for the whole job:
        the file's weight, less the part of its length Klipper has
        printed. Else less what Spoolman says the tool's spools lost
        since the start, when they were read from the start."""
        grams = watch["grams"].get(key) or 0.
        if not grams or self._job_progress0 > RECOVERY_MIN_PROGRESS:
            return 0.
        if watch["single"]:
            length = self._filament_total(filename)
            if length > 0:
                done = float(self._status["print_stats"].get(
                    "filament_used") or 0.)
                return grams * min(1., max(0., 1. - done / length))
        if not t["measured"]:
            return 0.
        used = self._used()
        if used is None:
            return 0.
        return max(0., grams - sum(used.get(sid, 0.) for sid in t["spools"]))

    async def _check_known(self, filename: str, watch: Dict[str, Any],
                           first: bool, check_start: bool) -> None:
        track: Dict[int, Dict[str, Any]] = watch["track"]
        units = self._own_units(filename, watch) if watch["own"] \
            else await self._known_units(watch)
        read: Dict[int, Tuple[Optional[Dict[str, Any]], float]] = {}
        for key in sorted(units):
            sid = units[key]["sid"]
            t = track.get(key)
            if not sid:
                if first:
                    self._skip("filament", "no Spoolman spool chosen")
                continue
            spool = units[key]["spool"] if watch["own"] \
                else await self._spool(sid)
            remaining = self._remaining(spool)
            if remaining is None:
                # Spoolman not reached, or no weight there: looked at again
                # at the next check
                if first:
                    self._skip(f"filament (spool #{sid})",
                               "Spoolman has no remaining weight for it")
                continue
            if t is None:
                # measured: read from the start, so what it loses is what
                # the job used
                t = track[key] = dict(sid=sid, ranks={}, spools={sid},
                                      measured=first)
                logging.info("[pushraker] filament: watching spool #%s "
                             "(%.0f g)", sid, remaining)
            elif sid != t["sid"]:
                # Another spool took over: what the one before lost to
                # its end is read once more
                if not watch["own"]:
                    before = await self._spool(t["sid"])
                    self._seen(t["sid"], self._remaining(before))
                logging.info("[pushraker] filament: spool #%s after #%s "
                             "(%.0f g)", sid, t["sid"], remaining)
                t["sid"] = sid
                t["spools"].add(sid)
            self._seen(sid, remaining)
            read[key] = (spool, remaining)
        issues = []
        lows = []
        short_on = "filament_short" in self.rows
        for key, (spool, remaining) in read.items():
            t, u = track[key], units[key]
            sid, ch = t["sid"], u["ch"]
            where = {"mmu": u["mmu"]} if "mmu" in u else {}
            need = self._known_need(filename, key, t, watch)
            if watch["own"] and not (spool or {})["own"]["exact"]:
                need = 0.       # (a rough amount: nothing to compare)
            # A spool's first check in a print job watched from its start
            # is its start: one that is low is said again there
            new = sid not in watch["met"]
            watch["met"].add(sid)
            if remaining <= 0:
                # Spoolman at 0 g (or less) for a spool in use: amount
                # unknown, said only at print start
                if first and check_start and need > 0 and short_on and \
                        self.filament_unknown:
                    it = await self._issue({}, ch, sid, spool, remaining,
                                           need, {ch: need})
                    it.update(where)
                    issues.append(it)
                    self._low_mark(sid)
                continue
            rank = 0 if need <= 0 else self._own_rank(
                spool or {}, remaining, need) if watch["own"] else \
                RANK[self._status_of(remaining, need)]
            if first and not check_start:
                # Watched from partway (Pushraker started during the print
                # job): what was so before isn't said again
                t["ranks"][sid] = rank
            # Only when it got worse than already reported; then it isn't
            # also reported as running low
            if rank > t["ranks"].get(sid, 0) and short_on:
                t["ranks"][sid] = rank
                it = await self._issue({}, ch, sid, spool, remaining, need,
                                       {ch: need})
                it.update(where)
                issues.append(it)
                self._low_mark(sid)
                continue
            low = await self._check_low({}, ch, sid, spool, remaining,
                                        {ch: need},
                                        at_start=check_start and new)
            if low:
                low.update(where)
                lows.append(low)
        if issues:
            await self._short_alert(filename, issues)
        await self._low_alert(lows)

    def _refilling(self) -> bool:
        """The printer says that it is refilling from a backup spool."""
        code = self.printer.action_refilling
        return code is not None and self._status[
            "machine_state_manager"].get("action_code") == code

    def _refill_expected(self, ex: Dict[str, Any],
                         found: bool = False) -> bool:
        """A filament runout on a toolhead with a backup spool the printer
        will refill from by itself. Only when something says so in place of
        the error (Print paused, or Switched to backup spool): nothing at
        all would make the refill invisible. `found`: a pause found when
        the printer was back, however old: the printer has to say that it
        is refilling (an ACE doesn't: that one is waited for)."""
        if not ("paused" in self.rows or
                "error" in self.rows and "spool_switch" in self.rows):
            return False
        ch = self._runout_ch(ex)
        ptc = self._status["print_task_config"]
        if found and not self._refilling() and \
                not self._ace_candidates(ch):
            return False
        return ch >= 0 and bool(
            self._backups(ptc, ch, self._job_ptc or None)
            or self._ace_candidates(ch) or self._feeder_backup(ch))

    def _runout_ch(self, ex: Dict[str, Any]) -> int:
        """The toolhead that ran out, by the printer's fault; -1: the fault
        is another."""
        try:
            # 523 is the whole toolhead module (tangles, pickup and park
            # failures too); code 0 with "runout" is the runout itself
            if self.printer.runout_exception_id is not None and \
                    int(ex.get("id", -1)) == \
                    self.printer.runout_exception_id and \
                    int(ex.get("code", -1)) == 0 and \
                    "runout" in str(ex.get("message", "")).lower():
                return int(ex.get("index", -1))
        except (TypeError, ValueError):
            pass
        return -1

    def _feeder_backup(self, ch: int) -> bool:
        """A new spool already in the same toolhead's feeder: the printer
        loads it by itself (print_task_config.py,
        cmd_INNER_AUTO_REPLENISH_FILAMENT). Not where an ACE feeds the
        toolhead: the feeder's sensor is the ACE's slot then."""
        if not self._status["print_task_config"].get(
                "auto_replenish_filament") or self._ace_head(ch) is not None:
            return False
        for obj in self._feeds:
            f = (self._status.get(obj) or {}).get(f"extruder{ch}")
            if isinstance(f, dict):
                return f.get("filament_detected") is True and \
                    f.get("module_exist") is True and \
                    f.get("disable_auto") is False
        return False

    # The runout whose refill is waited for (_runout_hold), None: none; and
    # the last one the printer reported as a fault, and when
    _runout_held: Optional[Dict[str, Any]] = None
    _runout_raised: Tuple[Optional[FaultKey], float] = (None, 0.)

    def _refill_failed(self, excep: Dict[str, Any]) -> None:
        """A fault the printer reports while a runout's refill is waited
        for: the runout itself (it couldn't refill), or one of a toolhead's
        or a feeder's of the toolheads concerned (the refill went wrong).
        The error waits no longer, and says this one."""
        if self._runout_ch(excep) >= 0:
            self._runout_raised = (fault_key(excep), time.monotonic())
        held = self._runout_held
        try:
            if held is None or held["failed"] is not None or \
                    int(excep.get("level") or 0) < 2 or \
                    int(excep.get("id", -1)) not in \
                    self.printer.refill_fault_ids and \
                    self._runout_ch(excep) < 0 or \
                    int(excep.get("index", -1)) not in held["heads"]:
                return
        except (TypeError, ValueError):
            return
        held["failed"] = dict(excep)
        self._mark_fault(fault_key(excep))      # (told by the hold)

    async def _runout_hold(self, filename: str, ex: Dict[str, Any],
                           found: bool = False) -> None:
        """A runout with a backup spool: Print paused says so at once, the
        error only when the refill fails (_refill_failed) or doesn't
        come."""
        refills = self._refills
        ch = self._runout_ch(ex)
        ace = self._ace_head(ch) is not None
        ptc = self._status["print_task_config"]
        held: Dict[str, Any] = {"failed": None, "heads": {
            ch, *self._backups(ptc, ch, self._job_ptc or None)}}
        raised, at = self._runout_raised
        start = time.monotonic()
        if raised == fault_key(ex) and start - at < REFILL_REFUSED:
            held["failed"] = ex     # (its word came before the pause)
        calm = None
        if held["failed"] is None and "paused" in self.rows and (
                self._refilling() or not found):
            calm = self._spawn(self._ran_out_alert(
                filename, i18n.t("srv.cmp.pause.refilling"), ch))
        self._runout_held = held
        if ace:
            self._ace_runouts.add(ch)
        try:
            while held["failed"] is None:
                await asyncio.sleep(0.5)
                state = self._status["print_stats"].get("state")
                if state == "printing":
                    # Refilled, or resumed by hand: over, and Print resumed
                    # has said so. Not "Error: paused, tap play" after it
                    self._skip("error", "runout refilled from a backup spool"
                               if self._refills != refills
                               else "the runout's pause is over")
                    return
                if state != "paused":
                    break   # ended without a refill being seen
                begun = self._refills != refills or self._refilling()
                if time.monotonic() - start >= (
                        REFILL_MOST if begun else
                        ACE_REFILL_WAIT if ace else REFILL_WAIT):
                    break
        finally:
            self._ace_runouts.discard(ch)
            if self._runout_held is held:
                self._runout_held = None
        ex = held["failed"] or ex
        if "error" in self.rows:
            await self._send("error", self._title("error", kind="paused"),
                             f"{shown(filename)}\n{self._fault_text(ex)}",
                             event={"kind": "paused", "file": shown(filename),
                                    "fault": self._fault_event(ex)})
        elif self._status["print_stats"].get("state") == "paused":
            # (Error is off: Print paused said that it was refilling)
            await self._ran_out_alert(
                filename, i18n.t("srv.cmp.pause.not_refilled"), ch)
        if calm is not None:
            await asyncio.wait([calm])

    def _check_spool_switch(self) -> None:
        """A slicer filament moved to another toolhead mid-print: the
        printer refilled from a backup spool."""
        ptc = self._status["print_task_config"]
        new = list(ptc.get("extruder_map_table") or [])
        old = self._job_map or []
        if not new or new == old:
            return
        self._job_map = new
        if not old:
            return
        logging.info("[pushraker] filament: toolhead map changed "
                     "%s -> %s", old[:4], new[:4])
        # The printer refills while the print job is paused (it pauses on
        # the runout, swaps the map, then resumes), and resets the map when
        # the job ends: only a change during the job counts, and only one
        # that looks like a refill: every moved slicer filament leaves the
        # same (empty) toolhead, for a toolhead the printer is allowed to
        # refill it from. The reset comes ~10 s after the print-end hook,
        # while print_stats still says "printing", so the hook report
        # counts as the end too.
        if (self._job_done_sent or self._status["print_stats"].get("state")
                not in ("printing", "paused")):
            return
        moved = [t for t in range(min(len(old), len(new)))
                 if old[t] != new[t] and t in self._job_tools]
        if not moved or len(set(old[t] for t in moved)) != 1:
            return
        for tool in moved:
            if new[tool] not in self._backups(ptc, old[tool],
                                              self._job_ptc or None):
                logging.info("[pushraker] filament: toolhead %d -> "
                             "%d is not a refill, ignored",
                             old[tool] + 1, new[tool] + 1)
                continue
            self._switched_to.add(new[tool])
            self._refills += 1
            ids = list(ptc.get("filament_spool_id") or [])
            if new[tool] < len(ids) and ids[new[tool]]:
                self._tool_spools.setdefault(tool, set()).add(ids[new[tool]])
            if "spool_switch" in self.rows:
                self._spawn(self._switch_alert(tool, old[tool], new[tool]))

    async def _switch_alert(self, tool: int, frm: int, to: int) -> None:
        ptc = self._status["print_task_config"]
        ids = list(ptc.get("filament_spool_id") or [])
        f_sid = ids[frm] if frm < len(ids) else 0
        t_sid = ids[to] if to < len(ids) else 0
        if not f_sid:
            # The emptied toolhead's spool is unassigned on runout (SpoolLink
            # clears it before the refill): name the spool it had at start
            start = list((self._job_ptc or {}).get("filament_spool_id") or [])
            f_sid = start[frm] if frm < len(start) else 0
        f_spool, t_spool = await self._spool(f_sid), await self._spool(t_sid)
        f_rem = self._remaining(f_spool) or 0.
        t_rem = self._remaining(t_spool)
        need = self._need_now(to)
        filename = self._status["print_stats"].get("filename") or ""
        f_name = self._spool_name(f_spool) or \
            self._printer_filament(self._job_ptc or ptc, frm)
        t_name = self._spool_name(t_spool) or self._printer_filament(ptc, to)
        body = self._lines(
            shown(filename),
            f"From {self._desc(frm, f_name, f_sid)}.",
            f"To {self._desc(to, t_name, t_sid)}"
            + (f", {t_rem:.0f} g left" if t_rem is not None else "") + ".")
        row = dict(toolhead=self._toolhead(frm), word="Switched to refill.",
                   status="red", needs="", remaining=f_rem,
                   full=self._full_weight(f_spool),
                   colour=self._spool_colour(f_spool, frm), name=f_name,
                   refills=[dict(
                       toolhead=self._toolhead(to), remaining=t_rem or 0.,
                       full=self._full_weight(t_spool),
                       colour=self._spool_colour(t_spool, to), name=t_name,
                       status=(self._status_of(t_rem, need)
                               if need and t_rem is not None else "ink"))])
        await self._send_parts("spool_switch", [(
            self._title("spool_switch"), body, [row])], event={
                "ace": False, "file": shown(filename),
                "from": {"label": self._desc(frm, f_name, f_sid),
                         "extruder": self._ext_name(frm),
                         "name": f_name or None, "spool_id": f_sid or None},
                "to": {"label": self._desc(to, t_name, t_sid),
                       "extruder": self._ext_name(to),
                       "name": t_name or None, "spool_id": t_sid or None,
                       "grams_left": t_rem}})

    # -- multiACE --
    #
    # klipper/extras/ace.py exposes an `ace` object: head_source (the ACE
    # and slot feeding each head), aces[].slots[] (status, material,
    # brand, colour), mode, head_ace, quad_replenish, quad_first. Quad
    # Replenish (ace.py _quad_replenish_candidate) reloads a head that ran
    # out from the first slot whose gate has filament and whose declared
    # material equals the head's (colour too, when both declare one):
    # head mode, the other slots of the head's own ACE in slot order;
    # otherwise the same slot of the other ACEs. Nothing in the status
    # says "refilled": head_source changing while the runout is held is
    # the signal. Indices are 0-based, shown 1-based as multiACE does.

    # multiACE (plugins/ace): what the ACE says; the notifications are
    # made here (Spoolman, the settings)
    def _ace(self) -> Dict[str, Any]:
        return self._status.get(ACE_OBJECT) or {}

    def _ace_sources(self) -> Dict[str, Tuple[int, int]]:
        m = self.printer.ace_mod
        return m.sources(self._ace()) if m else {}

    def _ace_head(self, ch: int) -> Optional[Tuple[int, int]]:
        return self._ace_sources().get(str(ch))

    def _ace_slot(self, a: int, s: int) -> Dict[str, Any]:
        m = self.printer.ace_mod
        return m.slot_of(self._ace(), a, s) if m else {}

    def _ace_ident(self, a: int, s: int) -> Optional[Tuple[str, str]]:
        m = self.printer.ace_mod
        return m.ident(self._ace(), a, s) if m else None

    def _ace_candidates(self, ch: int) -> List[Tuple[int, int]]:
        m = self.printer.ace_mod
        return m.candidates(self._ace(), ch) if m else []

    @staticmethod
    def _ace_label(a: int, s: int) -> str:
        return f"ACE {a + 1} slot {s + 1}"

    def _ace_name(self, a: int, s: int, ch: int) -> str:
        m = self.printer.ace_mod
        return m.name(self._ace(), a, s, ch) if m else ""

    def _ace_colour(self, a: int, s: int, ch: int) -> Any:
        m = self.printer.ace_mod
        if images is None or not m:
            return None
        return images.parse_hex(m.colour_hex(self._ace(), a, s, ch))

    def _ace_backups(self, ch: int) -> List[Dict[str, Any]]:
        """Quad Replenish's slots for head `ch` as backup entries (like
        _issue's toolhead backups; amounts unknown)."""
        return [dict(ch=ch, ace=(a, s), sid=0, name=self._ace_name(a, s, ch),
                     rem=None, full=None, colour=self._ace_colour(a, s, ch),
                     own=0., exact=True)
                for a, s in self._ace_candidates(ch)]

    def _ace_none_lines(self, ch: int) -> List[str]:
        """Why Quad Replenish has nothing for head `ch` (an ACE-fed head
        only)."""
        qr = self._qr_event(ch)
        if qr is None:
            return []
        if not qr["on"]:
            return [i18n.t("srv.pic.quad_off")]
        return [i18n.t("srv.pic.quad_on"),
                i18n.t("srv.pic.no_slot", where=qr["where"])]

    def _qr_event(self, ch: int) -> Optional[Dict[str, Any]]:
        """event.*.quad_replenish for an ACE-fed head: on, and where it
        looks for a matching slot ("ACE 1", or "the other ACEs")."""
        m = self.printer.ace_mod
        return m.quad_replenish(self._ace(), ch) if m else None

    def _next_event(self, ch: int) -> List[Dict[str, Any]]:
        """The slots Quad Replenish would load next for head `ch`."""
        return [{"label": self._bdesc(b), "slot": self._ace_label(*b["ace"]),
                 "name": b["name"] or None}
                for b in self._ace_backups(ch)] \
            if self._ace_candidates(ch) else []

    def _blabel(self, b: Dict[str, Any]) -> str:
        return self._ace_label(*b["ace"]) if b.get("ace") \
            else b.get("label") or self._toolhead(b["ch"])

    def _bdesc(self, b: Dict[str, Any], cap: Optional[int] = None) -> str:
        if b.get("ace"):
            name = self._cap(b["name"], cap)
            return f"{self._ace_label(*b['ace'])} ({name})" if name \
                else self._ace_label(*b["ace"])
        if b.get("label"):
            name = self._cap(b["name"], cap)
            return f"{b['label']} ({name})" if name else b["label"]
        return self._desc(b["ch"], b["name"], b["sid"], cap)

    def _job_channels(self) -> Set[int]:
        emap = self._job_map or []
        chs = {emap[t] for t in self._job_tools
               if t < len(emap) and isinstance(emap[t], int)}
        return chs or set(range(len(self.printer.extruders)))

    # ---- filament dryers (pushraker.dryers) -----------------------------

    def _track_dryer(self, w: "dryers.DryerWatch") -> None:
        """A dryer's status changed: drying done, a new fault, humidity
        over the limit, the connection lost (after dryers.LOST_WAIT) and
        back."""
        st = dryers.reading(w.adapter, self._status)
        gen = w.offline_gen
        events = w.update(st, self.dryer_humidity)
        if w.offline_gen != gen and "dryer_lost" in self.rows:
            self._spawn(self._dryer_lost(w, w.offline_gen))
        for kind, chamber, info in events:
            rid = {"done": "dryer_done", "fault": "dryer_fault",
                   "humid": "dryer_humid", "back": "dryer_lost"}[kind]
            if rid not in self.rows:
                continue
            self._spawn(self._dryer_send(w, kind, chamber, info))

    def _dryer_raised(self, w: "dryers.DryerWatch", e: Exception) -> None:
        """A plugin's dryer that raises (plugins are updated apart from
        Pushraker): left alone until Klipper is next ready, said once
        through Pushraker errors, and nothing else goes with it."""
        self._dryers = [x for x in self._dryers if x is not w]
        name = str(getattr(w.adapter, "name", "") or type(w.adapter).__name__)
        if name not in _DRYER_FAILED:
            _DRYER_FAILED.add(name)
            logging.error("[pushraker] the %s dryer's readings failed; "
                          "not watched until the printer next starts",
                          name, exc_info=e)

    @staticmethod
    def _dryer_reading(info: Dict[str, Any]) -> str:
        """"55 °C, 18 % humidity" (what is known of it)."""
        parts = []
        if info.get("temperature") is not None:
            parts.append(f"{info['temperature']:.0f} °C")
        if info.get("humidity") is not None:
            parts.append(f"{info['humidity']:.0f} % humidity")
        return ", ".join(parts)

    async def _dryer_send(self, w: "dryers.DryerWatch", kind: str,
                          chamber: str, info: Dict[str, Any]) -> None:
        name = w.adapter.name
        event: Dict[str, Any] = {"dryer": name}
        if chamber:
            event["chamber"] = chamber
        for k in ("temperature", "humidity", "minutes"):
            if info.get(k) is not None:
                event[k] = info[k]
        # Time left, a duration (seconds); event.minutes kept for older
        # templates
        if info.get("minutes") is not None:
            event["left"] = tp.Duration(float(info["minutes"]) * 60.)
        reading = self._dryer_reading(info)
        # A dryer with one chamber (the Qidi Box's): no chamber said
        where = f"{name} chamber {chamber}" if chamber else name
        if kind == "done":
            text = (f"Chamber {chamber}" + (f": {reading}" if reading
                                            else "") if chamber else reading)
            await self._send(
                "dryer_done", self._title("dryer_done", where=where),
                text + "." if text else "", event=event)
        elif kind == "fault":
            fault, code = info.get("fault") or "fault", \
                info.get("fault_code") or ""
            event.update(fault=fault, fault_code=code)
            await self._send(
                "dryer_fault", self._title("dryer_fault", dryer=name),
                (f"Chamber {chamber}: {fault}" if chamber
                 else fault[:1].upper() + fault[1:])
                + (f" ({code})" if code else "") + ".",
                event=event)
        elif kind == "humid":
            event["limit"] = round(self.dryer_humidity)
            await self._send(
                "dryer_humid", self._title(
                    "dryer_humid", where=where,
                    humidity=f"{info['humidity']:.0f}"),
                f"At or over the {self.dryer_humidity:.0f} % limit, not "
                "drying.", event=event)
        elif kind == "back":
            event["kind"] = "back"
            await self._send(
                "dryer_lost", self._title("dryer_back", dryer=name),
                f"The {name} answers again.", event=event)

    async def _dryer_lost(self, w: "dryers.DryerWatch", gen: int) -> None:
        """The connection went: sent if it hasn't come back after
        dryers.LOST_WAIT."""
        await asyncio.sleep(dryers.LOST_WAIT)
        # (Klipper ready again since: that dryer is watched anew)
        if w not in self._dryers or not w.still_offline(gen) or \
                "dryer_lost" not in self.rows:
            return
        w.lost_sent = True
        why = w.adapter.error(dryers.reading(w.adapter, self._status))
        name = w.adapter.name
        event: Dict[str, Any] = {"dryer": name, "kind": "lost",
                                 "seconds": round(dryers.LOST_WAIT)}
        if why:
            event["error"] = why
        await self._send(
            "dryer_lost", self._title("dryer_lost", dryer=name),
            f"No answer for {dryers.LOST_WAIT:.0f} s"
            + (f": {why}" if why else "") + ".", event=event)

    def _track_ace(self) -> None:
        """head_source changing for a head whose runout is being held: a
        Quad Replenish reload (the print job resumes by itself). A slot
        feeding a toolhead of the job going empty: the toolhead is on the
        last of that spool (the filament path between the ACE and the
        nozzle), reported once per slot."""
        new = self._ace_sources()
        old, self._ace_src = self._ace_src, new
        state = self._status["print_stats"].get("state")
        if not self._job_active or state not in ("printing", "paused"):
            return
        for h in list(self._ace_runouts):
            o, n = old.get(str(h)), new.get(str(h))
            if n is not None and n != o:
                self._ace_runouts.discard(h)
                self._refills += 1
                logging.info("[pushraker] filament: Toolhead %d "
                             "reloaded from %s", h + 1, self._ace_label(*n))
                if "spool_switch" in self.rows:
                    self._spawn(self._ace_switch_alert(h, o, n))
        if "slot_empty" not in self.rows or state != "printing":
            return
        for h, (a, s) in new.items():
            ch = int(h)
            if ch not in self._job_channels() or (a, s) in self._slot_empty_sent:
                continue
            if self._ace_slot(a, s).get("status") == "empty":
                self._slot_empty_sent.add((a, s))
                self._spawn(self._slot_empty_alert(ch, a, s))

    def _ace_next_lines(self, ch: int, runs_out: str) -> List[str]:
        nxt = self._ace_candidates(ch)
        if nxt:
            return [f"{'Then' if n else 'Next'}: {self._bdesc(b)}, an "
                    "exact match."
                    for n, b in enumerate(self._ace_backups(ch))]
        none = self._ace_none_lines(ch)
        if none:
            none[-1] = none[-1].rstrip(".") + f": {runs_out}"
        return none

    def _ace_row(self, ch: int, a: int, s: int, word: str,
                 remaining: Optional[float], status: str,
                 refills: List[Dict[str, Any]]) -> Dict[str, Any]:
        row = dict(toolhead=self._ace_label(a, s), word=word, status=status,
                   needs="", remaining=remaining, full=None,
                   colour=self._ace_colour(a, s, ch),
                   name=self._ace_name(a, s, ch))
        if refills:
            row["refills"] = [dict(
                toolhead=self._blabel(b), remaining=None, full=None,
                colour=b["colour"], name=b["name"], status="ink",
                match=i18n.t("srv.pic.exact")) for b in refills]
        elif self._ace_none_lines(ch):
            row["note"] = self._ace_none_lines(ch)
        return row

    async def _slot_empty_alert(self, ch: int, a: int, s: int) -> None:
        filename = self._status["print_stats"].get("filename") or ""
        th = self._toolhead(ch)
        body = self._lines(
            shown(filename),
            f"{self._ace_label(a, s)} ({self._ace_name(a, s, ch)}), feeding "
            f"{th}, has run out. {th} is printing what is left in the "
            "filament path.",
            *self._ace_next_lines(
                ch, f"the print job will pause when {th} runs out."))
        row = self._ace_row(ch, a, s, "Ran empty.", 0., "red",
                            self._ace_backups(ch))
        await self._send_parts("slot_empty", [(
            self._title("slot_empty"), body, [row])], event={
                "file": shown(filename), "extruder": self._ext_name(ch),
                "slot": {"label": self._ace_label(a, s),
                         "name": self._ace_name(a, s, ch) or None},
                "mmu": self._mmu_event("ace", a + 1, s + 1),
                "next": self._next_event(ch),
                "quad_replenish": self._qr_event(ch)})

    async def _ace_switch_alert(self, ch: int, old: Optional[Tuple[int, int]],
                                new: Tuple[int, int]) -> None:
        filename = self._status["print_stats"].get("filename") or ""
        frm = (f"{self._ace_label(*old)} ({self._ace_name(*old, ch)})"
               if old else "an empty slot")
        body = self._lines(
            shown(filename),
            f"From {frm} on {self._toolhead(ch)}.",
            f"To {self._ace_label(*new)} ({self._ace_name(*new, ch)}).",
            *self._ace_next_lines(
                ch, f"the print job will pause when it runs out."))
        row = self._ace_row(ch, *(old or new), "Switched to refill.", 0.,
                            "red", [dict(ace=new, ch=ch,
                                         name=self._ace_name(*new, ch),
                                         colour=self._ace_colour(*new, ch))]
                            + self._ace_backups(ch))
        await self._send_parts("spool_switch", [(
            self._title("spool_switch"), body, [row])], event={
                "ace": True, "file": shown(filename),
                "extruder": self._ext_name(ch),
                "from": {"label": frm if old else None,
                         "slot": self._ace_label(*old) if old else None,
                         "name": self._ace_name(*old, ch) if old else None},
                "to": {"label": f"{self._ace_label(*new)} "
                                f"({self._ace_name(*new, ch)})",
                       "slot": self._ace_label(*new),
                       "name": self._ace_name(*new, ch) or None},
                "mmu": self._mmu_event("ace", new[0] + 1, new[1] + 1),
                "next": self._next_event(ch),
                "quad_replenish": self._qr_event(ch)})

    # -- AFC --
    #
    # printers/afc.py says what changed on AFC's objects; the
    # notifications are made here (Spoolman, the settings).

    def _afc_ch(self, obj: str) -> int:
        """The toolhead the lane feeds (its extruder), 0 when not known."""
        afc = self.printer.afc_mod
        ext = afc.extruder(self._status, obj)
        return self.printer.extruders.index(ext) \
            if ext in self.printer.extruders else 0

    async def _afc_spool(self, obj: str) -> Dict[str, Any]:
        """The lane's spool: name, grams left and full, colour, Spoolman
        id; Spoolman's when the lane has a spool and Spoolman is in use,
        else what AFC knows (material, colour, weight)."""
        lane = self._status.get(obj) or {}
        try:
            sid = int(lane.get("spool_id") or 0)
        except (TypeError, ValueError):
            sid = 0
        spool = await self._spool(sid) if self._spoolman_active() else None
        name = self._spool_name(spool) or str(lane.get("material") or "")
        remaining = self._remaining(spool)
        if remaining is None:
            w = lane.get("weight")
            remaining = float(w) if isinstance(w, (int, float)) and w > 0 \
                else None
        colour = self._spool_colour(spool, self._afc_ch(obj)) if spool \
            else None
        if colour is None and images is not None:
            colour = images.parse_hex(lane.get("color"))
        return dict(sid=sid, name=name.strip(), remaining=remaining,
                    full=self._full_weight(spool), colour=colour)

    def _afc_row(self, obj: str, sp: Dict[str, Any], word: str,
                 status: str) -> Dict[str, Any]:
        afc = self.printer.afc_mod
        return dict(toolhead=afc.label(self._status, obj), word=word,
                    status=status, needs="", remaining=sp["remaining"],
                    full=sp["full"], colour=sp["colour"], name=sp["name"])

    def _track_afc(self) -> None:
        """What changed on AFC's objects (printers/afc.py): a backup lane
        taking over, a lane loaded or unloaded outside a print job."""
        state = self._status["print_stats"].get("state")
        busy = self._job_active or state in ("printing", "paused")
        for kind, obj, to in self.printer.afc.changes(self._status):
            if kind == "switch":
                if "spool_switch" in self.rows:
                    self._refills += 1
                    self._spawn(self._afc_switch_alert(obj, to))
            # During a print job every filament change loads and unloads: only
            # what is done outside one counts
            elif not busy and "filament_change" in self.rows and \
                    kind in self.filament_change_events:
                self._spawn(self._afc_change_alert(obj, kind == "loaded"))

    # ---- Happy Hare: filament changes, loads and unloads ------------------

    def _hh_mod(self) -> Any:
        """Happy Hare's plugin, when it reports filament changes here."""
        return next((m for m in getattr(self.printer, "mmu_mods", [])
                     if getattr(m, "MMU_TYPE", "") == "happy_hare"
                     and getattr(m, "FILAMENT_CHANGES", False)), None)

    def _hh_slot(self, gate: Any) -> Dict[str, Any]:
        """A gate as the slot it is: event.mmu (its unit, the slot), and its
        label and filament for the text."""
        hh = self._hh_mod()
        where = hh.gate_slot(self._status, gate) if hh else None
        ev = mmumod.find(self._mmu_units(), "happy_hare", where[0],
                         where[1]) if where else None
        sl = (ev or {}).get("slot") or {}
        return {"mmu": ev, "label": sl.get("label") or (
                    f"gate {int(gate) + 1}" if isinstance(gate, int)
                    and gate >= 0 else "?"),
                "name": sl.get("name") or "", "slot": sl}

    def _track_hh(self) -> None:
        """Happy Hare's mmu object changed (the sequence: plugins/
        happy_hare): a filament change starting or done during a print
        job (Filament change started / complete), or filament loaded or
        unloaded outside one (Filament loaded / unloaded)."""
        hh = self._hh_mod()
        m = self._status.get("mmu") or {}
        op, fil = str(m.get("operation") or ""), str(m.get("filament") or "")
        prev_op, prev_fil = self._hh_op, self._hh_fil
        self._hh_op, self._hh_fil = op, fil
        try:
            gate = int(m.get("gate"))
        except (TypeError, ValueError):
            gate = -1
        if fil == "Loaded" and gate >= 0:
            last_gate = gate
        else:
            last_gate = self._hh_gate
        if prev_op is None:
            # The first look: nothing to compare with
            self._hh_gate = last_gate
            return
        if op == "toolchange" and prev_op != "toolchange":
            to_gate = hh.tool_gate(self._status, m.get("next_tool"))
            self._hh_change = {"at": time.monotonic(), "from_tool":
                               m.get("tool"), "to_tool": m.get("next_tool"),
                               "from_gate": gate if gate >= 0
                               else self._hh_gate, "to_gate": to_gate}
            if self._job_active and "mmu_change" in self.rows:
                self._spawn(self._hh_change_alert("started",
                                                  dict(self._hh_change)))
        elif prev_op == "toolchange" and op != "toolchange":
            ch, self._hh_change = self._hh_change, None
            # Done ("" again); an MMU pause ("pause") says why itself
            if op == "" and ch and self._job_active and \
                    "mmu_change" in self.rows:
                ch["to_gate"] = gate if gate >= 0 else ch.get("to_gate")
                self._spawn(self._hh_change_alert("complete", ch))
        state = self._status["print_stats"].get("state")
        busy = self._job_active or state in ("printing", "paused") or \
            op == "toolchange"
        if fil != prev_fil and fil in ("Loaded", "Unloaded") and \
                prev_fil and not busy and "filament_change" in self.rows:
            now = fil == "Loaded"
            if ("loaded" if now else "unloaded") in \
                    self.filament_change_events:
                self._spawn(self._hh_load_alert(
                    gate if now else self._hh_gate, now))
        self._hh_gate = last_gate

    async def _hh_change_alert(self, kind: str, ch: Dict[str, Any]) -> None:
        hh = self._hh_mod()
        m = self._status.get("mmu") or {}

        def tool(t: Any) -> str:
            try:
                return f"T{int(t)}" if int(t) >= 0 else "?"
            except (TypeError, ValueError):
                return "?"
        frm, to = self._hh_slot(ch.get("from_gate")), \
            self._hh_slot(ch.get("to_gate"))
        try:
            number = int(m.get("num_toolchanges") or 0)
        except (TypeError, ValueError):
            number = 0
        if kind == "started":
            number += 1
        seconds = time.monotonic() - ch["at"]
        total = hh.change_total(self._status) if hh else None
        ft, tt = tool(ch.get("from_tool")), tool(ch.get("to_tool"))
        side = lambda s: s["label"] + (f" ({s['name']})" if s["name"] else "")
        if kind == "started":
            title = self._title("mmu_change_started", frm=ft, to=tt)
            body = f"{side(frm)} → {side(to)}."
        else:
            title = self._title("mmu_change_done", to=tt)
            body = (f"Now {to['label']}" + (f": {to['name']}" if to["name"]
                                            else "") +
                    f". Took {format_duration(seconds)}.")
        if total:
            body = self._lines(body, f"Change {number} of {total}.")
        await self._send("mmu_change", title, body, event={
            "kind": kind, "from_tool": ft, "to_tool": tt,
            "from": {"label": frm["label"], "name": frm["name"] or None},
            "to": {"label": to["label"], "name": to["name"] or None},
            "mmu": to["mmu"], "number": number, "total": total,
            "seconds": int(seconds) if kind == "complete" else None,
            "duration": format_duration(seconds)
            if kind == "complete" else None})

    async def _hh_load_alert(self, gate: Optional[int], now: bool) -> None:
        sl = self._hh_slot(gate)
        slot = sl["slot"]
        name = sl["name"]
        remaining = slot.get("grams_left")
        m = self._status.get("mmu") or {}
        try:
            full = float(m.get("gate_initial_weight")[int(gate)])
            full = full if full > 0 else None
        except (TypeError, ValueError, IndexError, KeyError):
            full = None
        colour = images.parse_hex(slot.get("color")) \
            if images is not None and slot.get("color") else None
        title = self._title(
            "filament_unloaded" if not now else
            "filament_loaded" if name else "filament_loaded_unknown")
        left = ""
        if remaining:
            left = f"{remaining:.0f}/{full:.0f} g left" if full \
                else f"{remaining:.0f} g left"
        body = self._lines(f"{sl['label']}: {name}" if name else sl["label"],
                           left)
        row = dict(toolhead=sl["label"], word="", needs="",
                   status=self._loaded_status(remaining, full),
                   remaining=remaining, full=full, colour=colour, name=name)
        await self._send_parts(
            "filament_change", [(title, body, [row])],
            event={"loaded": now, "extruder": self._ext_name(0),
                   "lane": {"label": sl["label"], "name": None},
                   "mmu": sl["mmu"],
                   "filament": {"name": name or None,
                                "grams_left": remaining or None,
                                "grams_full": full,
                                "spool_id": slot.get("spool_id")}})

    def _afc_mmu(self, obj: str) -> Optional[Dict[str, Any]]:
        """event.mmu for a lane: its AFC unit, with the lane as the slot."""
        name = self.printer.afc_mod.short(obj) if obj else ""
        for u in self._mmu_units():
            if u["type"] == "afc" and any(
                    x["number"] == name for x in u["slots"]):
                return mmumod.find([u], "afc", u["id"], name)
        return None

    async def _afc_change_alert(self, obj: str, now: bool) -> None:
        afc = self.printer.afc_mod
        sp = await self._afc_spool(obj)
        name = sp["name"]
        title = self._title(
            "filament_unloaded" if not now else
            "filament_loaded" if name else "filament_loaded_unknown")
        left = ""
        if sp["remaining"] is not None and sp["remaining"] > 0:
            left = f"{sp['remaining']:.0f}/{sp['full']:.0f} g left" \
                if sp["full"] else f"{sp['remaining']:.0f} g left"
        label = afc.label(self._status, obj)
        body = self._lines(f"{label}: {name}" if name else label, left)
        await self._send_parts(
            "filament_change", [(title, body, [self._afc_row(
                obj, sp, "", self._loaded_status(sp["remaining"],
                                                 sp["full"]))])],
            event={"loaded": now, "extruder": self._ext_name(
                       self._afc_ch(obj)),
                   "lane": {"label": label,
                            "name": afc.short(obj) or None},
                   "mmu": self._afc_mmu(obj),
                   "filament": {
                       "name": name or None,
                       "grams_left": sp["remaining"]
                       if sp["remaining"] and sp["remaining"] > 0
                       else None,
                       "grams_full": sp["full"] or None,
                       "spool_id": sp["sid"] or None}})

    async def _afc_switch_alert(self, frm: str, to: str) -> None:
        afc = self.printer.afc_mod
        filename = self._status["print_stats"].get("filename") or ""
        f_sp, t_sp = await self._afc_spool(frm), await self._afc_spool(to)

        def desc(obj: str, sp: Dict[str, Any]) -> str:
            label = afc.label(self._status, obj) if obj \
                else i18n.t("srv.cmp.afc.lane")
            inner = ", ".join(x for x in (
                sp["name"], i18n.t("srv.cmp.spool", id=sp["sid"])
                if sp["sid"] else "") if x)
            return f"{label} ({inner})" if inner else label
        t_rem = t_sp["remaining"]
        body = self._lines(
            shown(filename),
            f"From {desc(frm, f_sp)}.",
            f"To {desc(to, t_sp)}"
            + (f", {t_rem:.0f} g left" if t_rem is not None else "") + ".")
        row = self._afc_row(frm, f_sp, "Switched to refill.", "red") \
            if frm else self._afc_row(to, t_sp, "Switched to refill.", "red")
        row["remaining"] = 0.
        row["refills"] = [dict(
            toolhead=afc.label(self._status, to), remaining=t_rem or 0.,
            full=t_sp["full"], colour=t_sp["colour"], name=t_sp["name"],
            status="ink")]
        to_ev = {"label": desc(to, t_sp),
                 "extruder": self._ext_name(self._afc_ch(to)),
                 "lane": afc.short(to),
                 "name": t_sp["name"] or None,
                 "spool_id": t_sp["sid"] or None}
        if t_rem is not None:
            to_ev["grams_left"] = t_rem
        await self._send_parts("spool_switch", [(
            self._title("spool_switch"), body, [row])], event={
                "ace": False, "afc": True, "file": shown(filename),
                "mmu": self._afc_mmu(to),
                "from": {"label": desc(frm, f_sp),
                         "extruder": self._ext_name(self._afc_ch(frm)),
                         "lane": afc.short(frm) or None,
                         "name": f_sp["name"] or None,
                         "spool_id": f_sp["sid"] or None},
                "to": to_ev})

    # -- sending, split to fit the service --

    @staticmethod
    def _fits(channel: str, text: str) -> bool:
        limit = BODY_LIMITS.get(channel)
        if limit is None:
            return True
        chars, n = limit
        return (len(text) if chars else len(text.encode())) <= n

    def _pack(
        self, channel: str, header: str, issues: List[Dict[str, Any]],
        text_fn: Any
    ) -> List[Tuple[List[int], str]]:
        """Split the issues into as few messages as fit the channel. One
        toolhead's text is never split: if it doesn't fit on its own, the
        file name and then the spool names are shortened (all names to the
        same length, just enough). self._pack_used: per part, the header
        and each issue's name cap."""
        def body(head: str, blocks: List[str]) -> str:
            return "\n\n".join([head + "\n" + blocks[0]] + blocks[1:]) \
                if head else "\n\n".join(blocks)

        caps: Dict[int, Optional[int]] = {}

        def fitted(i: int) -> Tuple[str, str]:
            caps[i] = None
            for head in (header, self._cap(header, FILE_CAP)):
                block = text_fn(issues[i], None)
                if self._fits(channel, body(head, [block])):
                    return head, block
            head = self._cap(header, FILE_CAP)
            longest = max([len(issues[i]["name"])] +
                          [len(b["name"]) for b in issues[i]["backups"]])
            lo, hi = NAME_CAP_MIN, max(NAME_CAP_MIN, longest)
            while lo < hi:      # longest cap that fits
                mid = (lo + hi + 1) // 2
                if self._fits(channel, body(head, [text_fn(issues[i], mid)])):
                    lo = mid
                else:
                    hi = mid - 1
            caps[i] = lo
            return head, text_fn(issues[i], lo)

        out: List[Tuple[List[int], str]] = []
        used: List[Tuple[str, Dict[int, Optional[int]]]] = []
        idx: List[int] = []
        blocks: List[str] = []
        head_cur = header
        for i in range(len(issues)):
            head, block = fitted(i)
            if idx:
                for h in (head_cur, self._cap(header, FILE_CAP)):
                    if self._fits(channel, body(h, blocks + [block])):
                        head_cur = h
                        idx.append(i)
                        blocks.append(block)
                        break
                else:
                    out.append((idx, body(head_cur, blocks)))
                    used.append((head_cur, {j: caps[j] for j in idx}))
                    idx, blocks, head_cur = [i], [block], head
            else:
                idx, blocks, head_cur = [i], [block], head
        if idx:
            out.append((idx, body(head_cur, blocks)))
            used.append((head_cur, {j: caps[j] for j in idx}))
        self._pack_used = used
        return out

    def _render_rows(self, rows: List[Dict[str, Any]]) -> Optional[str]:
        if images is None:
            return None
        tmpdir = ""
        try:
            # (a temp folder that is full or read-only: the text alone)
            tmpdir = tempfile.mkdtemp(prefix="pushraker_")
            return images.render(rows, os.path.join(tmpdir, "spools.jpg"))
        except Exception as e:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
            logging.warning("[pushraker] spool image failed: %s",
                            i18n.in_english(e))
            return None

    async def _send_parts(self, rid: str, *args: Any, **kw: Any) -> bool:
        """_send_parts_now, within the notification's "at most one every
        N minutes" as _send has it (these rows accepted the limit and
        never applied it). One that sends nothing (its template said not
        to, no destination left) or reaches nobody doesn't use the limit
        up."""
        if rid in self.rows and self._muted(rid, kw.get("event")):
            # Mute this print
            packer = kw.get("packer")
            first = (args[0] or [None])[0] if args and args[0] else None
            await self._mute_skipped(
                rid, rid, first[0] if first else packer[0] if packer
                else "", first[1] if first else "")
            return False
        try:
            limit = int(self._template(rid).get("limit") or 0) \
                if rid in self.rows else 0
        except (TypeError, ValueError):
            limit = 0
        if rid in self.rows and args and args[0]:
            title, body = args[0][0][:2]
            self._remind_begin(rid, title, body, "", kw.get("event"))
        lim = None
        if limit:
            lim = self._limit_turn(rid, limit)
            if lim is None:
                return False
        sent = False
        try:
            sent = await self._send_parts_now(rid, *args, lim=lim, **kw)
        finally:
            if sent is REFUSED:
                self._remind_unwanted(rid)
            # (not counted when nobody got it, or nothing was to be sent;
            # one destination of two failing still counts as sent)
            self._limit_done(lim, bool(sent))
        return sent

    async def _send_parts_now(
        self, rid: str,
        messages: Optional[List[Tuple[str, str, List[Dict[str, Any]]]]],
        packer: Optional[Tuple[Any, ...]] = None,
        event: Optional[Dict[str, Any]] = None,
        event_fn: Any = None,
        spool_instead: bool = False,
        lim: Optional[Tuple[str, float, float]] = None,
    ) -> bool:
        """Send one or more messages, each with its own spool picture, to
        each of the row's destinations, in their channels' turn. Either
        fixed `messages` (title, body, image rows), or `packer` = (title,
        header, issues, text_fn, row_fn), split per channel to fit.
        spool_instead: the spool picture where the row would carry the
        camera or the render, unless its template set the image."""
        await self._language_follow()
        row = self.rows.get(rid)
        if row is None:
            return False
        kind, dests = row
        tickets = [self._reserve(f"{d.channel}:{d.name}", rid, d)
                   for d in dests]
        paths: Dict[Tuple[int, ...], Optional[str]] = {}
        shared_by: Dict[str, Optional[str]] = {}

        async def shared(k: str) -> Optional[str]:
            """The render or snapshot, once for all destinations."""
            if k not in shared_by:
                shared_by[k] = await self._image(
                    k, self._job_filename if self._job_active else "",
                    None, False, rid)
            return shared_by[k]

        def made() -> List[Optional[str]]:
            return list(paths.values()) + (
                [shared_by["snapshot"]] if "snapshot" in shared_by else [])
        try:
            remaining = self._template(rid).get("remaining", True)
            per_dest: List[List[Tuple[str, str, Optional[str]]]] = []
            sent_to: List[Destination] = []
            # What the template set, for choosing the destinations
            picked_by: Dict[str, str] = {}
            btns: Optional[List[Tuple[str, str, str]]] = None
            quiet: Dict[int, str] = {}
            # (when it happened: one moment for every destination)
            when = dict(event or {}, _at=time.time())
            for d in dests:
                prio: Optional[str] = None
                d_topic = ""
                d_kind = kind
                if packer is None:
                    msgs = []
                    for t, b, rows in messages or []:
                        await self._parity(rid, t, b, event)
                        t, b, sets = await self._compose(rid, t, b, event)
                        picked_by.update(sets)
                        prio = prio or sets.get("priority")
                        d_topic = d_topic or sets.get("topic", "")
                        if spool_instead and not sets.get("image") and \
                                d_kind in ("render", "snapshot"):
                            d_kind = "spool"
                        d_kind = IMAGE_SET.get(sets.get("image", ""), d_kind)
                        msgs.append((t, b, rows))
                    keyed = [((k,), m) for k, m in enumerate(msgs)]
                else:
                    title, header, issues, text_fn, row_fn = packer
                    parts = self._pack(d.channel, header, issues, text_fn)
                    used = self._pack_used
                    keyed = []
                    for n, (idx, body) in enumerate(parts, 1):
                        t = title if len(parts) == 1 \
                            else f"{title} ({n}/{len(parts)})"
                        if event_fn is not None:
                            head, caps = used[n - 1]
                            ev = event_fn(
                                [issues[i] for i in idx],
                                [caps[i] for i in idx], head,
                                n if len(parts) > 1 else None, len(parts))
                            await self._parity(rid, t, body, ev)
                            t, body, sets = await self._compose(
                                rid, t, body, ev)
                            picked_by.update(sets)
                            prio = prio or sets.get("priority")
                            d_topic = d_topic or sets.get("topic", "")
                            d_kind = IMAGE_SET.get(sets.get("image", ""),
                                                   d_kind)
                        keyed.append((tuple(idx), (
                            t, body, [row_fn(issues[i]) for i in idx])))
                out = []
                for key, (t, b, rows) in keyed:
                    path = await shared(d_kind) if d_kind in (
                        "render", "snapshot") else None
                    # A camera that gave no picture, or an old one: the
                    # text says so; no picture ("") is never attached
                    b = with_camera_error(b, path)
                    if getattr(path, "why", "") and self._job_active \
                            and self._job_filename:
                        path = await self.eventloop.run_in_thread(
                            self._thumbnail, self._job_filename)
                    path = path or None
                    if d_kind == "spool":
                        if key not in paths:
                            if not remaining:
                                rows = self._no_amounts(rows)
                            drawn = await self.eventloop.run_in_thread(
                                self._render_rows, rows)
                            paths[key] = await self.eventloop.run_in_thread(
                                self._named_copy, drawn, t)
                            if drawn and paths[key] != drawn:
                                shutil.rmtree(os.path.dirname(drawn),
                                              ignore_errors=True)
                        path = paths[key]
                    out.append((t, b, path))
                per_dest.append(out)
                # The priority and topic a template set, for this
                # destination
                topic = d_topic or self._template(rid).get("topic") or ""
                btns = self._set_buttons(rid, picked_by)
                mute = self._mute_swap()
                MUTE_PAGE.set(mute)
                if mute is None:
                    btns = self._no_mute(rid, btns)
                # (asked of the whole row: the addresses are kept one a
                # push destination, in their order)
                moved = self._at_priority(rid, dests, prio, topic, None,
                                          btns, mute) \
                    if prio or topic or mute or btns is not None else dests
                at = dests.index(d)
                tickets[at] = tickets[at]._replace(given=functools.partial(
                    self._as_sent, rid, prio, topic, None, btns, mute, when))
                sent_to.append(moved[at] if len(moved) == len(dests) else d)
                # Its Do not disturb, after what the template set
                lowered, what = self._quiet_one(rid, dests, at, prio, topic,
                                                None, btns, when, {})
                if lowered is not None:
                    sent_to[-1] = lowered
                elif what:
                    quiet[at] = what
                    self._dnd_log(rid, d, what)
            # The destinations a template named (or left out), by name;
            # {% set send = false %}: none
            keep = self._picked(dests, picked_by)
            held: List[Tuple[Destination, str]] = []
            said = next((m[0] for m in per_dest if m), None)
            if keep is not None or quiet:
                left = [i for i, d in enumerate(dests)
                        if keep is None or d in keep]
                held = [(dests[i], quiet[i]) for i in left if i in quiet]
                left = [i for i in left if i not in quiet]
                for i, t in enumerate(tickets):
                    if i not in left:
                        await t.gate.done(t.ticket)
                dests = [dests[i] for i in left]
                sent_to = [sent_to[i] for i in left]
                tickets = [tickets[i] for i in left]
                per_dest = [per_dest[i] for i in left]
                if not dests and held:
                    # Do not disturb at every destination: said in the
                    # history, and done with (never sent later)
                    hist = self.history.start(
                        rid, rid, self._hist_label(rid, rid),
                        said[0] if said else "", said[1] if said else "",
                        self._links(rid))
                    self._hist_held(hist, held, said[0] if said else "",
                                    said[1] if said else "")
                    await self._hist_finish(hist)
                    return True
                if not dests:
                    # (nothing was to be sent: the limit isn't used up)
                    return REFUSED      # type: ignore[return-value]
            first = next((m[0] for m in per_dest if m), None)
            hist = self.history.start(
                rid, rid, self._hist_label(rid, rid),
                first[0] if first else "", first[1] if first else "",
                self._links(rid)) if first else None
            self._hist_held(hist, held, first[0] if first else "",
                            first[1] if first else "")
            # (from here on the tickets and pictures are the sending's own)
            going, tickets = self._send_off(
                rid, when["_at"], [
                    (d, t, msgs, None)
                    for d, t, msgs in zip(sent_to, tickets, per_dest)],
                hist, functools.partial(self._drop_drawn, made()), lim), []
            paths.clear()
            shared_by.clear()
        finally:
            for t in tickets:
                await t.gate.done(t.ticket)
            self._drop_drawn(made())
        return await going

    @staticmethod
    def _drop_drawn(pictures: List[Optional[str]]) -> None:
        for p in pictures:
            if p:
                shutil.rmtree(os.path.dirname(p), ignore_errors=True)

    @staticmethod
    def _no_amounts(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The spool picture without how much is left (the template's
        "filament remaining" off): spools drawn full, no colours."""
        def plain(sp: Dict[str, Any]) -> Dict[str, Any]:
            sp = dict(sp, remaining=None, unknown=False, status="ink",
                      needs="")
            if sp.get("refills"):
                sp["refills"] = [plain(r) for r in sp["refills"]]
            return sp
        return [plain(r) for r in rows]


class _HostedConfig:
    """Moonraker's config for [pushraker], with the stand-in server
    (harnesses/moonraker/shim.py) as the server."""

    def __init__(self, config: Any, server: Any) -> None:
        self._config = config
        self._server = server

    def get_server(self) -> Any:
        return self._server

    def __getattr__(self, name: str) -> Any:
        return getattr(self._config, name)


def drop_copies(store: Any) -> None:
    """The copies a settings store kept of its secrets, deleted: after a
    reset of the destinations no token is left behind."""
    for path in store.copies():
        if ".secrets" in os.path.basename(path):
            try:
                os.remove(path)
            except OSError as e:
                logging.warning("[pushraker] %s not deleted: %s", path, e)


def _b64_file(data: str) -> bytes:
    """An uploaded file sent as base64, at most extensions' size limit."""
    if len(data) > extensions.MAX_REPO_BYTES * 4 // 3 + 8:
        raise RuntimeError(i18n.t("srv.ext.file_big"))
    try:
        return base64.b64decode(data, validate=True)
    except ValueError:
        raise RuntimeError(i18n.t("srv.ext.file_none")) from None


def _fetch_quietly(reg: Any, ext_id: str) -> None:
    try:
        lowprio.lower_this_thread()
        reg.install(ext_id, [])
    except Exception as e:
        logging.warning("[pushraker] downloading %s: %s", ext_id,
                        i18n.in_english(e))


def _live_key(cls: Any) -> Any:
    """The connector's MoonrakerClient, its api_key read from Moonraker's
    authorization component at each request (`_key_from`)."""
    class LiveKeyClient(cls):     # type: ignore[misc, valid-type]
        _key_from: Any = None

        @property
        def api_key(self) -> str:
            auth = self._key_from
            return str(getattr(auth, "api_key", "") or "") if auth else ""

        @api_key.setter
        def api_key(self, value: str) -> None:
            pass        # (set by the connector's __init__; read live)
    return LiveKeyClient


def _load(config: ConfigHelper, server: Any, app_args: Dict[str, Any],
          data_path: str, guard: Any) -> Any:
    """start.load_component, once this start is counted."""
    reg = extensions.REGISTRY
    reg.configure(app_args.get("pushraker_extensions")
                  or os.path.join(data_path, "pushraker", "extensions"))
    if not reg.installed(CONNECTOR):
        # (It comes in the package: only an odd install is without it.)
        # Moonraker's start never waits on the network: downloaded in the
        # background; meanwhile an earlier version's copy, or, with none,
        # Pushraker paused until the next start
        earlier = reg.use_earlier(CONNECTOR) and \
            reg.module(CONNECTOR) is not None
        threading.Thread(target=_fetch_quietly, args=(reg, CONNECTOR),
                         daemon=True).start()
    else:
        earlier = True
    if not earlier:
        guard.stopped()     # not a failed start
        return Paused(config, guard,
                      "Pushraker is downloading what it needs (it needs "
                      "the internet once). When that's done, turn it back "
                      "on.", key="srv.paused.download",
                      lang_dir=data_path)
    mr = reg.module(CONNECTOR)
    if mr is None:
        raise config.error(
            f"pushraker: the {CONNECTOR} connector didn't load "
            f"({reg._failed.get(CONNECTOR) or 'see the log'})")
    info = server.get_host_info()
    address = str(info.get("address") or "")
    if address in ("", "0.0.0.0", "::", "all"):
        address = "127.0.0.1"
    # Moonraker's API key, for a Moonraker that doesn't trust 127.0.0.1:
    # read at each request, not now. Moonraker loads its real key after
    # loading Pushraker (on some printers, e.g. the FLSUN T1), so a key
    # copied now is a stand-in that's thrown away ("Invalid API Key")
    auth = server.lookup_component("authorization", None)
    client = _live_key(mr.MoonrakerClient)(
        f"http://{discover.netloc(address)}:{info.get('port') or 7125}", "")
    client._key_from = auth
    shim = mr.Shim("printer", client, data_path, {}, host=server)
    return PushNotifications(_HostedConfig(config, shim))
