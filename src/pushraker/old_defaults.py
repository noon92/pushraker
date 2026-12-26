# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The defaults of the versions that wrote every setting into their files
(up to 0.5.0b2 and the builds after it: settings.SETTINGS_FORMAT before 3).
A value in such a file that is one of these was never chosen, so it follows
today's default. 0.4.6, 0.5.0b1 and 0.5.0b2 had the same ones.

A record of the past: NEVER changed with a new default (OLD_TEXTS, at the
end, is added to). A setting made since isn't here: the files that have it
say themselves what was chosen."""

from __future__ import annotations

import hashlib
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

# The default titles and contents there have been since 0.4 (the first
# with notification files) that aren't today's: old_text() of each. A
# notification's file has its texts written out, so that is how one nobody
# edited is known (settings.follow_old_texts). The settings and a backup
# have edited texts only: theirs follow by themselves. The one part of this
# file that grows: a default text that is changed is added here
OLD_TEXTS: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "bed_cooled": {
        "contents": (
            "acfa8e18a9688408",)},
    "calibration": {
        "contents": (
            "5d92a5c50f0ac711",)},
    "cancelled": {
        "title": (
            "35ffbc61e50b818a",),
        "contents": (
            "fbcc87d2152bd277", "b3f449b021233886",)},
    "chamber_fault": {
        "title": (
            "fc6b2d071a48b790",),
        "contents": (
            "887d5610e145c1a5", "db0a88c37c984755", "f2966f2b3728455b",)},
    "complete": {
        "title": (
            "55b006a63b1279df",),
        "contents": (
            "192fe62c2589a744", "0132dbbd6754ee88", "817c5a607e7ebe23",
            "edf9461af3a30f7b",)},
    "driver_hot": {
        "contents": (
            "8072f703ae3e7adb",)},
    "error": {
        "title": (
            "ac305ce9017f94a1",),
        "contents": (
            "21b49a873abad927",)},
    "filament_change": {
        "title": (
            "dac80568728ab512",),
        "contents": (
            "f4ac8184b0106b08",)},
    "filament_low": {
        "title": (
            "2579de4dfb6c55a0",),
        "contents": (
            "77e495aa4b8e4b62", "cdfb831d8e91e3d1", "f72e824d6740b02d")},
    "filament_short": {
        "contents": (
            "24dadf8556404f0c", "b69ae89886da6af4", "edd8676caf389a2c")},
    "first_layer": {
        "contents": (
            "5d0e0ecf532db5f1",)},
    "klipper_restart": {
        "title": (
            "3f6f0cf50d0b0a76",),
        "contents": (
            "df4fc69f8e22633d",)},
    "layer_started": {
        "contents": (
            "d2535db6f1367dc3",)},
    "paused": {
        "title": (
            "af714bd92974c5b4",),
        "contents": (
            "7aa296004b75fa6d",)},
    "power_loss": {
        "contents": (
            "ea0815bc655c367a",)},
    "progress": {
        "contents": (
            "d2535db6f1367dc3",)},
    "pushraker_error": {
        "title": (
            "ec4e190ca758128e",)},
    "pushraker_update": {
        "title": (
            "432003d9d9cee260",),
        "contents": (
            "1842605cb168bfbd",)},
    "reconnected": {
        "contents": (
            "6eb60e8e021acc1d",)},
    "resumed": {
        "title": (
            "2c1d3ec2d232aba4",),
        "contents": (
            "d2535db6f1367dc3", "e188351335761546",)},
    "shutdown": {
        "title": (
            "ea7948362000d3fb",)},
    "slot_empty": {
        "title": (
            "4dd8d77fd8c68417",),
        "contents": (
            "2630c5c621ff4e86", "7df740f1c20995e0")},
    "spool_switch": {
        "contents": (
            "a0d3febb98ce94db", "27f47b638f2d37f4")},
    "started": {
        "title": (
            "a01ca81f6b9f1c05",),
        "contents": (
            "d0ad3410b61eb253", "3f65d1b16dc0b4c4", "c13c23e41e558c4f",
            "3c0c0dbe13e0b6d3", "9101024575b34407", "3b78f557c34a08c7",)},
    "status_report": {
        "contents": (
            "7048accb70c24730",)},
    "upcoming_pause": {
        "title": (
            "3cdb602edf4ed929",),
        "contents": (
            "f6d3f0e406e99b4c", "d9263caf9254a7a9",)},
}


def old_text(text: str) -> str:
    """A default text as OLD_TEXTS has it."""
    return hashlib.sha256(text.strip("\n").rstrip().encode(
        "utf-8", "surrogatepass")).hexdigest()[:16]
