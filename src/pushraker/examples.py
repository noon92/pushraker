# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Load example, on the Custom notifications tab: custom notifications to
start from, and to learn from (docs/templates.md goes through them).

The words are texts like any other (srv.example.*); the Jinja is here, so
a translation can't break it: a {name} in a text is one of its values."""

import json
from typing import Any, Dict, List

from . import i18n

T = i18n.t
NAME = "{{ machine.name }}"
# What a text can't hold: it would be read as Jinja
JINJA = ("{{", "}}", "{%", "%}", "{#", "#}")


def _say(key: str, **values: str) -> str:
    """A text for a template, its values Jinja; in English when a
    translation has Jinja of its own."""
    lang = i18n.ENGLISH if any(x in T(key) for x in JINJA) else None
    return str(T(key, lang, **values))


def _note(key: str) -> str:
    return "{# " + _say(key) + " #}"


def _whole(value: str) -> str:
    return "{{ " + value + "|round|int }}"


def examples(chamber: str = "", known: bool = True, obico: bool = False
             ) -> List[Dict[str, Any]]:
    """In the drop-down's order: id, label (its line there), off (why it
    can't be used here, or ""), and set: what the new notification has
    that a blank one hasn't. chamber: this printer's chamber sensor, as
    the printer names it; known: the printer has said what it has; obico:
    the Obico plugin watches it."""
    left = "{{ job.time.remaining }}"
    eta = "{{ job.time.eta }}"
    sensor = f"printer[{json.dumps(chamber or 'temperature_sensor chamber')}]"
    bed = "printer.heater_bed"
    nozzle = "extruders.current"
    out = [
        ("layer_done", T("srv.example.layer_done"), {
            "name": "Layer_120_done", "evaluate": "layer", "repeat": "job",
            "when": "event.previous_layer <= 120 and event.layer > 120",
            "title": _say("srv.example.layer_done.title", printer=NAME,
                          layer="{{ event.previous_layer }}"),
            "contents": [
                _note("srv.example.layer_done.note"),
                "{{ job.file }}",
                _say("srv.example.left", time=left, eta=eta)]}),
        ("every_50", T("srv.example.every_50"), {
            "name": "Every_50_layers", "evaluate": "layer",
            "priority": "low",
            "when": "event.layer % 50 == 0",
            "title": _say("srv.example.every_50.title", printer=NAME,
                          layer="{{ event.layer }}",
                          layers="{{ job.layers }}"),
            "contents": [
                _note("srv.example.every_50.note"),
                "{{ job.file }}",
                _say("srv.example.left", time=left, eta=eta)]}),
        ("time_left", T("srv.example.time_left"), {
            "name": "Thirty_minutes_left", "repeat": "job",
            "when": 'job.state == "printing" and job.time.remaining '
                    "<= 30 * 60 and not job.time.estimated < 30 * 60",
            "title": _say("srv.example.time_left.title", printer=NAME,
                          time=left),
            "contents": [
                _note("srv.example.time_left.note"),
                "{{ job.file }}",
                _say("srv.example.time_left.text", eta=eta)]}),
        ("paused", T("srv.example.paused"), {
            "name": "Still_paused", "priority": "high",
            "when": 'job.state == "paused" for 20 minutes',
            "title": _say("srv.example.paused.title", printer=NAME),
            "contents": [
                _note("srv.example.paused.note"),
                "{{ job.file }}"]}),
        ("chamber", T("srv.example.chamber"), {
            "name": "Chamber_hot", "priority": "high",
            "when": f"{sensor}.temperature > 60 for 3 minutes",
            "title": _say("srv.example.chamber.title", printer=NAME,
                          temperature=_whole(f"{sensor}.temperature")),
            "contents": [_note("srv.example.chamber.note")]}),
        ("bed_hot", T("srv.example.bed_hot"), {
            "name": "Bed_still_hot", "priority": "high",
            "when": '(job.state == "complete" and '
                    f"{bed}.temperature > 50) for 30 minutes",
            "title": _say("srv.example.bed_hot.title", printer=NAME,
                          temperature=_whole(f"{bed}.temperature")),
            "contents": [
                _note("srv.example.bed_hot.note"),
                "{% if " + bed + ".target %}",
                _say("srv.example.bed_hot.text",
                     target=_whole(f"{bed}.target")),
                "{% endif %}"]}),
        ("asa", T("srv.example.asa"), {
            "name": "ASA_print_started", "repeat": "job",
            "when": 'job.state == "printing" and "ASA" in '
                    "job.filaments.materials",
            "title": _say("srv.example.asa.title", printer=NAME),
            "contents": [
                _note("srv.example.asa.note"),
                "{{ job.file }}",
                _say("srv.example.asa.text")]}),
        ("long", T("srv.example.long"), {
            "name": "Long_print_started", "repeat": "job",
            "when": 'job.state == "printing" and job.time.estimated '
                    "> 10 * 60 * 60",
            "title": _say("srv.example.long.title", printer=NAME),
            "contents": [
                _note("srv.example.long.note"),
                "{{ job.file }}",
                _say("srv.example.long.text", eta=eta,
                     time="{{ job.time.estimated }}")]}),
        ("night", T("srv.example.night"), {
            "name": "Finished_at_night", "repeat": "job",
            "priority": "low",
            "when": 'job.state == "complete"',
            "title": _say("srv.example.night.title", printer=NAME),
            "contents": [
                _note("srv.example.night.note"),
                "{% if event.time.hour >= 7 and event.time.hour < 23 %}",
                "{% set send = false %}",
                "{% endif %}",
                "{{ job.file }}",
                _say("srv.example.night.text",
                     time="{{ job.time.elapsed }}")]}),
        ("nozzle", T("srv.example.nozzle"), {
            "name": "Nozzle_too_cold", "priority": "high",
            "when": '(job.state == "printing" and job.layer >= 1 and '
                    f"{nozzle}.temperature < {nozzle}.target - 10) "
                    "for 1 minute",
            "title": _say("srv.example.nozzle.title", printer=NAME),
            "contents": [
                _note("srv.example.nozzle.note"),
                "{{ job.file }}",
                _say("srv.example.nozzle.text",
                     temperature=_whole(f"{nozzle}.temperature"),
                     target=_whole(f"{nozzle}.target"))]}),
        ("obico", T("srv.example.obico"), {
            "name": "Obico_score_high", "priority": "high",
            "when": "obico.score > 0.6 for 3 minutes",
            "title": _say("srv.example.obico.title", printer=NAME),
            "contents": [
                _note("srv.example.obico.note"),
                "{{ job.file }}",
                _say("srv.example.obico.text", score="{{ obico.score }}")]})]
    off = {} if chamber else {"chamber": T(
        "srv.example.no_chamber" if known else "srv.example.unknown")}
    if not obico:
        off["obico"] = T("srv.example.no_obico")
    return [{"id": i, "label": label, "off": off.get(i, ""),
             "set": dict(s, contents="\n".join(s["contents"]))}
            for i, label, s in out]
