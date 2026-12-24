# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The defaults of the versions that wrote every setting into their files
(up to 0.5.0b2 and the builds after it: settings.SETTINGS_FORMAT before 3).
A value in such a file that is one of these was never chosen, so it follows
today's default. 0.4.6, 0.5.0b1 and 0.5.0b2 had the same ones.

A record of the past: NEVER changed with a new default. A setting made
since isn't here: the files that have it say themselves what was chosen."""

from __future__ import annotations

from typing import Any, Dict, Tuple

PLAIN: Dict[str, Any] = {
    "filament_unknown": True,
    "external_gcode": True,
    "history_enabled": True,
    "camera": "",
    "first_layer_objects": "each",
    "filament_change_events": "loaded,unloaded",
    "complete_objects": "each",
    "progress_marks": "25,50,75",
    "progress_values": "25,50,75",
    "time_left": "",
    "console": "all",
    "mainsail_link": "hidden",
    "update_times": "09:00",
    "update_days": "daily",
    "update_notify": "changes",
    "update_ignore": "",
    "layers_complete": 2,
    "filament_low_percent": 10,
    "filament_low_grams": 50,
    "driver_temp": 105,
    "report_interval": 30,
    "bed_cool_temp": 40,
    "upcoming_pause_layers": 3,
    "dryer_humidity": 40,
    "reconnect_minutes": 10,
    "countdown": 3,
}

# A notification: on, its priority, to email accounts
ROWS: Dict[str, Tuple[bool, str, bool]] = {
    "started": (True, "default", False),
    "preprint_done": (True, "default", False),
    "paused": (True, "default", False),
    "upcoming_pause": (True, "high", False),
    "resumed": (False, "default", False),
    "layer_started": (False, "default", False),
    "first_layer": (False, "default", False),
    "progress": (False, "low", False),
    "status_report": (False, "low", False),
    "complete": (True, "default", False),
    "cancelled": (True, "default", False),
    "bed_cooled": (True, "default", False),
    "calibration": (True, "high", False),
    "filament_change": (False, "low", False),
    "mmu_change": (False, "low", False),
    "filament_short": (True, "high", True),
    "filament_low": (True, "default", False),
    "spool_switch": (True, "default", False),
    "slot_empty": (True, "default", False),
    "printer_on": (False, "high", False),
    "klipper_restart": (False, "default", False),
    "updates": (False, "default", False),
    "dryer_done": (False, "default", False),
    "dryer_fault": (False, "high", True),
    "dryer_lost": (False, "default", False),
    "dryer_humid": (False, "default", False),
    "chamber_waiting": (True, "default", False),
    "chamber_reached": (True, "default", False),
    "chamber_fault": (True, "high", True),
    "error": (True, "max", True),
    "warning": (True, "max", True),
    "shutdown": (True, "max", True),
    "power_loss": (True, "max", True),
    "driver_hot": (True, "max", True),
    "reconnected": (False, "default", False),
    "pushraker_error": (True, "high", True),
    "pushraker_update": (True, "default", False),
    "pushraker_hardware": (True, "default", True),
    "pushraker_diagnostics": (True, "default", True),
    "macro": (True, "default", False),
}

# A custom notification
CUSTOM: Dict[str, Any] = {
    "enabled": True,
    "priority": "default",
    "email": False,
    "title": "🔔 {{ machine.name }} {{ event.name }}",
    "contents": "",
    "image": "camera",
    "camera": "",
    "topic": "",
    "card": True,
    "limit": 0,
    "buttons": ",,",
    "repeat": "change",
    "repeat_minutes": 10,
    "evaluate": "poll",
}

DESTINATION: Dict[str, Any] = {
    "auth": "none", "email_port": 587, "email_security": "starttls"}

# The kinds each button's place was given by default ("auto" until 0.5.0b2)
SLOTS: Tuple[Tuple[str, ...], ...] = (
    ("auto", "ui"), ("auto", "camera"), ("auto",))
FAULT: Tuple[str, ...] = ("auto", "error")

# Kept in files of their own: notification history (how many, MB; on a
# printer, standalone), the debug log's MB, and the seconds before a
# confirmation's red button works (standalone's pushraker.conf)
HISTORY = {"printer": 27, "standalone": 50}
HISTORY_MB = 5
DEBUG_MB = 150
COUNTDOWN = 3
