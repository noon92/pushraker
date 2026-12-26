# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The words of the default notification texts, for other languages.

The default texts are templates/<notification>.j2, in English, their
logic (Jinja) with them. This table says which pieces of each are words:
in another language those pieces are replaced (defaults.py) and the rest
of the template stays as it is, so a translator only ever sees sentences
with {names} in them, never Jinja.

A piece is (what goes there, {name: the Jinja it stands for}) or, where a
sentence is put together differently than in English, (what goes there,
names, the English piece it replaces). In "what goes there":

  [[key]]     the key's text, its {names} filled in from the names
  [[s:key]]   the same as a quoted text inside a tag ("Toolhead #")
  [[n:key]]   a text that counts, as the arguments of |plural

A name's Jinja may hold keys too: a part of the sentence that is only
there sometimes. tests/test_default_texts.py checks that every piece is
in its template, that no words are left out, and that these pieces filled
in with English read exactly as the template does.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

Part = Tuple[Any, ...]
_NAME = {"name": "{{ machine.name }}"}
_HEAD = "{{ event.extruder|toolhead([[s:%s]]) }}"


def _left(both: str, only: str, cond: str = " and not event.card") -> Part:
    """"~41m left, ETA 21:52", or without the ETA."""
    en = ("~{{ job.time.remaining }} left{% if job.time.eta" + cond
          + " %}, ETA {{ job.time.eta }}{% endif %}")
    return ("{% if job.time.eta" + cond + " %}[[" + both + "]]{% else %}[["
            + only + "]]{% endif %}",
            {"left": "{{ job.time.remaining }}",
             "eta": "{{ job.time.eta }}"}, en)


def _ended(ago: str, plain: str, what: str = "ended") -> Part:
    when = f"event.{what}_ago"
    return ("{% if " + when + " %}[[" + ago + "]]{% else %}[[" + plain
            + "]]{% endif %}", {"time": "{{ " + when + " }}"},
            what.capitalize() + " {% if " + when + " %}{{ " + when
            + " }} ago, {% endif %}while Pushraker couldn't reach the "
            "printer.")


def _next(first: str, then: str) -> Part:
    """The slots Quad Replenish would load, in order."""
    return ("{% if loop.first %}[[" + first + "]]{% else %}[[" + then
            + "]]{% endif %}", {"slot": "{{ n.label }}"},
            "{% if loop.first %}Next{% else %}Then{% endif %}: "
            "{{ n.label }}, an exact match.")


def _refill(p: str) -> List[Part]:
    """Refill and Quad Replenish, in Spool running low and Not enough
    filament."""
    texts: Dict[str, Dict[str, str]] = {
        "low": {
            "quad": "[[srv.tpl.filament_low.quad_match]]",
            "quad_then": "[[srv.tpl.filament_low.quad_then]]",
            "then": "[[srv.tpl.filament_low.then_left]]",
            "then_unknown": "[[srv.tpl.filament_low.then_unknown]]",
            "exact": "[[srv.tpl.filament_low.exact]]",
            "inexact": "[[srv.tpl.filament_low.inexact]]",
            "left": "[[srv.tpl.filament_low.refill_left]]",
            "unknown": "[[srv.tpl.filament_low.refill_unknown]]",
            "no_exact": "[[srv.tpl.filament_low.no_exact]]",
            "no_match": "[[srv.tpl.filament_low.no_match]]",
            "on": "[[srv.tpl.filament_low.quad_on]]",
            "no_slot": "[[srv.tpl.filament_low.no_slot]]",
            "off": "[[srv.tpl.filament_low.quad_off]]",
            "blocker": "[[srv.tpl.filament_low.blocker]]",
            "head": "[[s:srv.tpl.filament_low.toolhead]]"},
        "short": {
            "quad": "[[srv.tpl.filament_short.quad_match]]",
            "quad_then": "[[srv.tpl.filament_short.quad_then]]",
            "then": "[[srv.tpl.filament_short.then_left]]",
            "then_unknown": "[[srv.tpl.filament_short.then_unknown]]",
            "exact": "[[srv.tpl.filament_short.exact]]",
            "inexact": "[[srv.tpl.filament_short.inexact]]",
            "left": "[[srv.tpl.filament_short.refill_left]]",
            "unknown": "[[srv.tpl.filament_short.refill_unknown]]",
            "no_exact": "[[srv.tpl.filament_short.no_exact]]",
            "no_match": "[[srv.tpl.filament_short.no_match]]",
            "on": "[[srv.tpl.filament_short.quad_on]]",
            "no_slot": "[[srv.tpl.filament_short.no_slot]]",
            "off": "[[srv.tpl.filament_short.quad_off]]",
            "blocker": "[[srv.tpl.filament_short.blocker]]",
            "head": "[[s:srv.tpl.filament_short.toolhead]]"}}
    x = texts[p]
    return [
        ("{% if loop.first %}" + x["quad"] + "{% else %}"
         + x["quad_then"] + "{% endif %}", {"spool": "{{ b.label }}"},
         "{% if loop.first %}Quad Replenish is on: {{ b.label }} is an "
         "exact match.{% else %}Then: {{ b.label }}, an exact match."
         "{% endif %}"),
        ("{% if loop.first %}{% if b.grams_left > 0 %}" + x["left"]
         + "{% else %}" + x["unknown"] + "{% endif %}{% elif "
         "b.grams_left > 0 %}" + x["then"] + "{% else %}"
         + x["then_unknown"] + "{% endif %}",
         {"spool": "{{ b.label }}", "grams": "{{ b.grams_left|round|int }}",
          "match": "{% if b.exact %}" + x["exact"] + "{% else %}"
                   + x["inexact"] + "{% endif %}"},
         "{% if loop.first %}Refill is on. Next{% else %}Then{% endif %}: "
         "{{ b.label }}{% if b.grams_left > 0 %}, "
         "{{ b.grams_left|round|int }} g left{% else %}, amount left "
         "unknown{% endif %}, {% if b.exact %}an exact match{% else %}an "
         "inexact match (same filament, different colour){% endif %}."),
        ("{% if i.refill_exact %}" + x["no_exact"] + "{% else %}"
         + x["no_match"] + "{% endif %}", {},
         "Refill is on. No {% if i.refill_exact %}exact match{% else %}"
         "compatible{% endif %} spool for refill found on printer."),
        (x["on"], {}),
        (x["no_slot"], {"where": "{{ i.quad_replenish.where }}"}),
        (x["off"], {}),
        (x["blocker"], {"toolhead": "{{ b.extruder|toolhead(" + x["head"]
                                    + ") }}", "why": "{{ b.reason }}"}),
    ]


# notification: (its title's pieces, its contents')
TEXTS: Dict[str, Tuple[List[Part], List[Part]]] = {
    "bed_cooled": (
        [("[[srv.tpl.bed_cooled.title]]",
          dict(_NAME, limit="{{ event.limit|round|int }}"))],
        [("{% if event.kind == \"complete\" %}"
          "[[srv.tpl.bed_cooled.finished]]{% elif event.kind == \"error\" %}"
          "[[srv.tpl.bed_cooled.failed]]{% else %}"
          "[[srv.tpl.bed_cooled.cancelled]]{% endif %}",
          {"temperature": "{{ event.temperature|round|int }}",
           "time": "{{ event.cooled_in }}"},
          "Bed {{ event.temperature|round|int }} °C, {{ event.cooled_in }} "
          "after the print {% if event.kind == \"complete\" %}finished"
          "{% elif event.kind == \"error\" %}failed{% else %}was cancelled"
          "{% endif %}")]),
    "calibration": (
        [("[[srv.tpl.calibration.title_needed]]", _NAME),
         ("[[srv.tpl.calibration.title_failed]]",
          dict(_NAME, calibration="{{ event.calibration.name }}")),
         ("[[srv.tpl.calibration.title_complete]]",
          dict(_NAME, calibration="{{ event.calibration.name }}"))],
        [("[[srv.tpl.calibration.failed]]", {}),
         ("[[srv.tpl.calibration.next]]",
          {"calibration": "{{ event.calibration.next }}"}),
         ("[[srv.tpl.calibration.idle]]", {}),
         ("[[srv.tpl.calibration.brush]]",
          {"toolhead": "{{ event.calibration.extruder|toolhead("
                       "[[s:srv.tpl.calibration.toolhead]]) }}"}),
         ("[[srv.tpl.calibration.waiting]]", {})]),
    "cancelled": (
        [("[[srv.tpl.cancelled.title]]", _NAME)],
        [("{% if event.after_fault %}[[srv.tpl.cancelled.after]]{% else %}"
          "{{ event.fault.text }}{% endif %}",
          {"fault": "{{ event.fault.text }}"},
          "{% if event.after_fault %}After: {% endif %}"
          "{{ event.fault.text }}"),
         ("[[srv.tpl.complete.used]]", {"grams": "{{ event.filament_grams }}"}),
         ("[[srv.tpl.complete.used_each]]",
          {"filament": "{{ f.label }}", "grams": "{{ f.grams|round|int }}"}),
         _ended("srv.tpl.cancelled.ended_ago", "srv.tpl.cancelled.ended")]),
    "chamber_fault": (
        [("[[srv.tpl.chamber_fault.title]]", dict(
            _NAME, what="{% if event.chamber.kind == \"timeout\" %}"
            "[[srv.tpl.chamber_fault.title_timeout]]"
            "{% elif event.chamber.kind == \"off\" %}"
            "[[srv.tpl.chamber_fault.title_off]]"
            "{% elif event.chamber.kind == \"stalled\" %}"
            "[[srv.tpl.chamber_fault.title_stalled]]"
            "{% elif event.chamber.kind == \"disconnected\" %}"
            "[[srv.tpl.chamber_fault.title_disconnected]]"
            "{% else %}[[srv.tpl.chamber_fault.title_fault]]{% endif %}"))],
        [("[[srv.tpl.chamber_fault.now]]",
          {"temperature": "{{ event.chamber.temperature|round|int }}",
           "target": "{{ event.chamber.target|round|int }}"}),
         ("[[srv.tpl.chamber_fault.below]]", {}),
         ("[[srv.tpl.chamber_fault.was]]",
          {"temperature": "{{ event.chamber.temperature|round|int }}",
           "target": "{{ event.chamber.target|round|int }}"}),
         ("[[srv.tpl.chamber_fault.no_rise]]",
          {"time": "{{ event.chamber.stalled }}"}),
         ("[[srv.tpl.chamber_fault.still_waiting]]",
          {"target": "{{ event.chamber.target|round|int }}",
           "temperature": "{{ event.chamber.temperature|round|int }}"}),
         ("[[srv.tpl.chamber_fault.lost]]", {}),
         ("[[srv.tpl.chamber_fault.fault]]",
          {"reason": "{{ event.chamber.reason }}"}),
         ("{% if event.chamber.heater_temperature is not none %}"
          "[[srv.tpl.chamber_fault.idle_heater]]{% else %}"
          "[[srv.tpl.chamber_fault.idle]]{% endif %}",
          {"temperature":
           "{{ event.chamber.heater_temperature|round|int }}"},
          "Not printing{% if event.chamber.heater_temperature is not none "
          "%}, heater {{ event.chamber.heater_temperature|round|int }} °C."
          "{% else %}.{% endif %}"),
         ("{% if event.chamber.heater_temperature is defined %}"
          "[[srv.tpl.chamber_fault.waiting_now]]{% else %}"
          "[[srv.tpl.chamber_fault.waiting]]{% endif %}",
          {"target": "{{ event.chamber.target|round|int }}",
           "temperature":
           "{{ event.chamber.heater_temperature|round|int }}"},
          "Printer still waiting for {{ event.chamber.target|round|int }} "
          "°C{% if event.chamber.heater_temperature is defined %} "
          "(currently {{ event.chamber.heater_temperature|round|int }} °C)…"
          "{% else %}…{% endif %}"),
         ("{% if event.chamber.heater_temperature is defined %}"
          "[[srv.tpl.chamber_fault.goes_on_now]]{% else %}"
          "[[srv.tpl.chamber_fault.goes_on]]{% endif %}",
          {"temperature":
           "{{ event.chamber.heater_temperature|round|int }}"},
          "Print job continuing{% if event.chamber.heater_temperature is "
          "defined %}, chamber {{ event.chamber.heater_temperature|round"
          "|int }} °C…{% else %}…{% endif %}")]),
    "chamber_reached": (
        [("[[srv.tpl.chamber_reached.title]]", _NAME)],
        [("[[srv.tpl.chamber_reached.now]]",
          {"temperature": "{{ event.chamber.temperature|round|int }}",
           "target": "{{ event.chamber.target|round|int }}"}),
         ("[[srv.tpl.chamber_reached.printing]]", {})]),
    "chamber_waiting": (
        [("[[srv.tpl.chamber_waiting.title]]", _NAME)],
        [("[[srv.tpl.chamber_waiting.now]]",
          {"temperature": "{{ event.chamber.temperature|round|int }}",
           "target": "{{ event.chamber.target|round|int }}"}),
         ("[[srv.tpl.chamber_waiting.waiting]]", {})]),
    "complete": (
        [("[[srv.tpl.complete.title_object]]", _NAME),
         ("[[srv.tpl.complete.title]]", _NAME)],
        [("[[srv.tpl.complete.object]]",
          {"number": "{{ event.object.number }}",
           "count": "{{ event.object.count }}",
           "object": "{{ event.object.name }}"}),
         _left("srv.tpl.complete.left_eta", "srv.tpl.complete.left"),
         ("[[srv.tpl.complete.time]]",
          {"time": "{{ job.time.elapsed }}"}),
         ("[[srv.tpl.complete.used]]", {"grams": "{{ event.filament_grams }}"}),
         ("[[srv.tpl.complete.used_each]]",
          {"filament": "{{ f.label }}", "grams": "{{ f.grams|round|int }}"}),
         ("{{ job.objects.excluded|plural([[n:srv.tpl.complete.excluded]])"
          " }}", {},
          '{{ job.objects.excluded|plural("1 object", "objects") }} '
          "excluded"),
         ("{{ job.queue.remaining|plural([[n:srv.tpl.complete.queue]]) }}",
          {}, '{{ job.queue.remaining|plural("1 print", "prints") }} '
          "remaining in queue"),
         ("[[srv.tpl.complete.queue_time]]", {"time": "{{ job.queue.time }}"}),
         ("[[srv.tpl.complete.queue_materials]]",
          {"materials": '{{ job.queue.materials|join("/") }}'}),
         ("[[srv.tpl.complete.queue_filament]]",
          {"grams": "{{ job.queue.grams|round|int }}"}),
         ("[[srv.tpl.complete.next]]", {"job": "{{ job.queue.next.name }}"}),
         ("{% if pushraker.push.enabled and pushraker.bed_cooled.push and "
          "pushraker.email.enabled and pushraker.bed_cooled.email %}"
          "[[srv.tpl.complete.bed_both]]{% elif pushraker.push.enabled and "
          "pushraker.bed_cooled.push %}[[srv.tpl.complete.bed_push]]"
          "{% else %}[[srv.tpl.complete.bed_email]]{% endif %}", {},
          "Notification will be sent via {% if pushraker.push.enabled and "
          "pushraker.bed_cooled.push and pushraker.email.enabled and "
          "pushraker.bed_cooled.email %}push & email{% elif "
          "pushraker.push.enabled and pushraker.bed_cooled.push %}push"
          "{% else %}email{% endif %} when bed has cooled"),
         _ended("srv.tpl.complete.ended_ago", "srv.tpl.complete.ended")]),
    "disk_full": (
        [("{% if event.computer %}[[srv.tpl.disk_full.title_computer]]"
          "{% else %}[[srv.tpl.disk_full.title]]{% endif %}", _NAME,
          "💾 {% if event.computer %}Pushraker's computer: disk almost full"
          "{% else %}{{ machine.name }} disk almost full{% endif %}")],
        [("[[srv.tpl.disk_full.left]]",
          {"free": "{{ event.free }}", "total": "{{ event.total }}"}),
         ("[[srv.tpl.disk_full.delete]]", {}),
         ("[[srv.tpl.disk_full.history]]", {})]),
    "driver_hot": (
        [("[[srv.tpl.driver_hot.title]]", _NAME)],
        [("{% if d.hot %}[[srv.tpl.driver_hot.hot]]{% else %}"
          "[[srv.tpl.driver_hot.driver]]{% endif %}",
          {"driver": "{{ d.name }}",
           "temperature": "{{ d.temperature|round|int }}",
           "limit": "{{ event.limit|round|int }}"},
          "{{ d.name }} driver: {{ d.temperature|round|int }} °C"
          "{% if d.hot %} (alert at {{ event.limit|round|int }} °C)"
          "{% endif %}")]),
    "dryer_done": (
        [("{% if event.chamber %}[[srv.tpl.dryer_done.title_chamber]]"
          "{% else %}[[srv.tpl.dryer_done.title]]{% endif %}",
          dict(_NAME, dryer="{{ event.dryer }}",
               chamber="{{ event.chamber }}"),
          "💨 {{ machine.name }} {{ event.dryer }}{% if event.chamber %} "
          "chamber {{ event.chamber }}{% endif %} done drying")],
        [("[[srv.tpl.dryer_done.chamber]]",
          {"chamber": "{{ event.chamber }}"}),
         ("[[srv.tpl.dryer_done.humidity]]",
          {"humidity": "{{ event.humidity|round|int }}"})]),
    "dryer_fault": (
        [("[[srv.tpl.dryer_fault.title]]",
          dict(_NAME, dryer="{{ event.dryer }}"))],
        [("[[srv.tpl.dryer_fault.chamber]]",
          {"chamber": "{{ event.chamber }}", "fault": "{{ event.fault }}"})]),
    "dryer_humid": (
        [("{% if event.chamber %}[[srv.tpl.dryer_humid.title_chamber]]"
          "{% else %}[[srv.tpl.dryer_humid.title]]{% endif %}",
          dict(_NAME, dryer="{{ event.dryer }}",
               chamber="{{ event.chamber }}",
               humidity="{{ event.humidity|round|int }}"),
          "💧 {{ machine.name }} {{ event.dryer }}{% if event.chamber %} "
          "chamber {{ event.chamber }}{% endif %} humidity "
          "{{ event.humidity|round|int }} %")],
        [("[[srv.tpl.dryer_humid.over]]", {"limit": "{{ event.limit }}"})]),
    "dryer_lost": (
        [("{% if event.kind == \"back\" %}[[srv.tpl.dryer_lost.title_back]]"
          "{% else %}[[srv.tpl.dryer_lost.title]]{% endif %}",
          dict(_NAME, dryer="{{ event.dryer }}"),
          "🔌 {{ machine.name }} {{ event.dryer }} {% if event.kind == "
          "\"back\" %}responding again{% else %}not responding{% endif %}")],
        [("[[srv.tpl.dryer_lost.back]]", {"dryer": "{{ event.dryer }}"}),
         ("{% if event.error %}[[srv.tpl.dryer_lost.why]]{% else %}"
          "[[srv.tpl.dryer_lost.none]]{% endif %}",
          {"seconds": "{{ event.seconds }}", "why": "{{ event.error }}"},
          "No answer for {{ event.seconds }} s{% if event.error %}: "
          "{{ event.error }}{% endif %}.")]),
    "error": (
        [("{% if event.kind == \"error\" %}[[srv.tpl.error.title_plain]]"
          "{% else %}[[srv.tpl.error.title]]{% endif %}",
          dict(_NAME, kind="{{ event.kind }}"),
          "⚠️ {{ machine.name }} {% if event.kind == \"error\" %}error"
          "{% else %}Error: {{ event.kind }}{% endif %}")],
        [_ended("srv.tpl.error.ended_ago", "srv.tpl.error.ended")]),
    "filament_change": (
        [("[[srv.tpl.filament_change.title]]", dict(
            _NAME, what="{% if not event.loaded %}"
            "[[srv.tpl.filament_change.title_unloaded]]"
            "{% elif event.filament.name %}"
            "[[srv.tpl.filament_change.title_loaded]]{% else %}"
            "[[srv.tpl.filament_change.title_unknown]]{% endif %}"))],
        [("[[s:srv.tpl.filament_change.toolhead]]", {}),
         ("{% if event.filament.grams_full %}"
          "[[srv.tpl.filament_change.left_of]]{% else %}"
          "[[srv.tpl.filament_change.left]]{% endif %}",
          {"grams": "{{ event.filament.grams_left|round|int }}",
           "full": "{{ event.filament.grams_full|round|int }}"},
          "{{ event.filament.grams_left|round|int }}"
          "{% if event.filament.grams_full %}/"
          "{{ event.filament.grams_full|round|int }}{% endif %} g left")]),
    "filament_low": (
        [("[[srv.tpl.filament_low.title]]", dict(
            _NAME, what="{% if event.count > 1 %}{{ event.count|plural("
            "[[n:srv.tpl.filament_low.title_several]]) }}{% else %}"
            "[[srv.tpl.filament_low.title_one]]{% endif %}"),
          "🧵 {{ machine.name }} {% if event.count > 1 %}{{ event.count }} "
          "spools running low{% else %}spool running low{% endif %}")],
        [("{% if i.grams_full %}[[srv.tpl.filament_low.left_of]]{% else %}"
          "[[srv.tpl.filament_low.left]]{% endif %}",
          {"spool": "{{ i.label }}", "grams": "{{ i.grams_left|round|int }}",
           "full": "{{ i.grams_full|round|int }}"},
          "{{ i.label }}: {{ i.grams_left|round|int }}{% if i.grams_full %} "
          "of {{ i.grams_full|round|int }}{% endif %} g left."),
         ("{% if i.enough %}[[srv.tpl.filament_low.enough]]{% else %}"
          "[[srv.tpl.filament_low.more]]{% endif %}",
          {"need": "{{ i.grams_needed|round|int }}"},
          "This print needs ~{{ i.grams_needed|round|int }} g: "
          "{% if i.enough %}enough is left for it.{% else %}more than is "
          "left.{% endif %}")] + _refill("low")),
    "filament_short": (
        [("[[srv.tpl.filament_short.title]]", dict(
            _NAME, what="{% if event.count > 1 %}{{ event.count|plural("
            "[[n:srv.tpl.filament_short.title_several]]) }}"
            "{% elif event.issues[0].status == \"red\" %}"
            "[[srv.tpl.filament_short.title_red]]"
            "{% elif event.issues[0].status == \"orange\" %}"
            "[[srv.tpl.filament_short.title_orange]]{% else %}"
            "[[srv.tpl.filament_short.title_unknown]]{% endif %}"),
          "🧵 {{ machine.name }} {% if event.count > 1 %}filament problems on "
          "{{ event.count }} toolheads{% elif event.issues[0].status == "
          "\"red\" %}not enough filament{% elif event.issues[0].status == "
          "\"orange\" %}filament may be insufficient{% else %}filament "
          "amount unknown{% endif %}")],
        [("[[srv.tpl.filament_short.unknown]]",
          {"spool": "{{ i.label }}", "grams": "{{ i.grams_left|round|int }}",
           "need": "{{ i.grams_needed|round|int }}"}),
         ("{% if i.status == \"red\" %}[[srv.tpl.filament_short.not_enough]]"
          "{% else %}[[srv.tpl.filament_short.maybe]]{% endif %}",
          {"spool": "{{ i.label }}", "grams": "{{ i.grams_left|round|int }}",
           "need": "{{ i.grams_needed|round|int }}"},
          "{{ i.label }}: {% if i.status == \"red\" %}not enough filament."
          "{% else %}remaining filament may be insufficient.{% endif %} "
          "Needs ~{{ i.grams_needed|round|int }} g, "
          "{{ i.grams_left|round|int }} g left."),
         ("[[srv.tpl.filament_short.also]]",
          {"need": "{{ b.also_needed|round|int }}"}),
         ("[[srv.tpl.filament_short.together_least]]",
          {"grams": "{{ i.together.grams|round|int }}"}),
         ("[[srv.tpl.filament_short.together_unknown]]",
          {"grams": "{{ i.together.grams|round|int }}"}),
         ("{% if i.together.status == \"green\" %}"
          "[[srv.tpl.filament_short.together_enough]]"
          "{% elif i.together.status == \"orange\" %}"
          "[[srv.tpl.filament_short.together_maybe]]{% else %}"
          "[[srv.tpl.filament_short.together_not]]{% endif %}",
          {"grams": "{{ i.together.grams|round|int }}"},
          "Together {{ i.together.grams|round|int }} g: "
          "{% if i.together.status == \"green\" %}enough for this print."
          "{% elif i.together.status == \"orange\" %}may be insufficient."
          "{% else %}still not enough.{% endif %}")] + _refill("short")),
    "first_layer": (
        [("[[srv.tpl.first_layer.title]]",
          dict(_NAME, layer="{{ event.layer|ordinal }}"))],
        [("[[srv.tpl.first_layer.object]]",
          {"number": "{{ event.object.number }}",
           "count": "{{ event.object.count }}",
           "object": "{{ event.object.name }}"}),
         _left("srv.tpl.first_layer.left_eta", "srv.tpl.first_layer.left")]),
    "klipper_restart": (
        [("[[srv.tpl.klipper_restart.title]]", _NAME)],
        [("[[srv.tpl.klipper_restart.ready]]", {})]),
    "layer_started": (
        [("[[srv.tpl.layer_started.title]]", _NAME)],
        [_left("srv.tpl.layer_started.left_eta",
               "srv.tpl.layer_started.left")]),
    "macro": ([], []),
    "mmu_humid": (
        [("{% if event.humidity %}[[srv.tpl.mmu_humid.title]]"
          "{% else %}[[srv.tpl.mmu_humid.title_level]]{% endif %}",
          dict(_NAME, unit="{{ event.unit }}", level="{{ event.level }}",
               humidity="{{ event.humidity|round|int }}"),
          "💧 {{ machine.name }} {{ event.unit }} humidity "
          "{% if event.humidity %}{{ event.humidity|round|int }} %"
          "{% else %}level {{ event.level }}{% endif %}")],
        [("[[srv.tpl.mmu_humid.text]]", {})]),
    "mmu_change": (
        [("{% if event.kind == \"started\" %}[[srv.tpl.mmu_change.title]]"
          "{% else %}[[srv.tpl.mmu_change.title_done]]{% endif %}",
          dict(_NAME, old="{{ event.from_tool }}",
               new="{{ event.to_tool }}"),
          "🔀 {{ machine.name }} {% if event.kind == \"started\" %}filament "
          "change {{ event.from_tool }} → {{ event.to_tool }}{% else %}"
          "filament change done: {{ event.to_tool }}{% endif %}")],
        [("[[srv.tpl.mmu_change.now]]",
          {"slot": "{{ event.to.label }}{% if event.to.name %}: "
                   "{{ event.to.name }}{% endif %}",
           "time": "{{ event.duration }}"}),
         ("[[srv.tpl.mmu_change.number]]",
          {"number": "{{ event.number }}", "total": "{{ event.total }}"})]),
    "obico_unwatched": (
        [("[[srv.tpl.obico_unwatched.title]]", _NAME)], []),
    "paused": (
        [("[[srv.tpl.paused.title_planned]]", _NAME),
         ("[[srv.tpl.paused.title]]", _NAME)],
        [("[[srv.tpl.paused.planned]]",
          {"which": "{% if job.pauses.count > 1 %} "
                    "[[srv.tpl.paused.which]]{% endif %}",
           "where": "{% if event.pause.layer %} [[srv.tpl.paused.where]]"
                    "{% endif %}",
           "why": "{% if event.pause.kind == \"filament change\" %} "
                  "[[srv.tpl.paused.for_filament]]{% endif %}",
           "number": "{{ event.pause.number }}",
           "count": "{{ job.pauses.count }}",
           "layer": "{{ event.pause.layer }}"}),
         ("[[srv.tpl.paused.resume]]", {}),
         ("[[srv.tpl.paused.reason]]",
          {"reason": "{{ event.reason }}{% if event.reason_detail %} "
                     "({{ event.reason_detail }}){% endif %}"})]),
    "power_loss": (
        [("[[srv.tpl.power_loss.title]]", _NAME)],
        [("[[srv.tpl.power_loss.how]]",
          {"where": "{% if event.z %} [[srv.tpl.power_loss.where]]"
                    "{% endif %}",
           "when": "{% if event.duration %} [[srv.tpl.power_loss.when]]"
                   "{% endif %}",
           "z": "{{ event.z }}", "time": "{{ event.duration }}",
           "resume": "{{ event.resume }}"}),
         ("[[srv.tpl.power_loss.screen]]", {})]),
    "preprint_done": (
        [("[[srv.tpl.preprint_done.title]]", _NAME)],
        [("[[srv.tpl.preprint_done.done]]",
          {"calibrations": "{{ job.preprint }}"}),
         _left("srv.tpl.preprint_done.left_eta",
               "srv.tpl.preprint_done.left", "")]),
    "print_failure": (
        [("[[srv.tpl.print_failure.title]]", _NAME)],
        [("[[srv.tpl.print_failure.paused]]", {}),
         ("[[srv.tpl.print_failure.running]]", {}),
         ("[[srv.tpl.print_failure.score]]",
          {"percent": "{{ (event.score * 100)|round|int }}"}),
         ("[[srv.tpl.print_failure.progress]]",
          {"percent": "{{ job.progress|round|int }}"}),
         ("{% if job.layer %}, {% if job.layers %}"
          "[[srv.tpl.print_failure.layer_of]]{% else %}"
          "[[srv.tpl.print_failure.layer]]{% endif %}{% endif %}",
          {"layer": "{{ job.layer }}", "layers": "{{ job.layers }}"},
          "{% if job.layer %}, layer {{ job.layer }}{% if job.layers %} of "
          "{{ job.layers }}{% endif %}{% endif %}")]),
    "printer_on": (
        [("[[srv.tpl.printer_on.title]]", _NAME)],
        [("[[srv.tpl.printer_on.booted]]", {"time": "{{ event.uptime }}"})]),
    "progress": (
        [],
        [_left("srv.tpl.progress.left_eta", "srv.tpl.progress.left")]),
    "pushraker_diagnostics": (
        [("[[srv.tpl.pushraker_diagnostics.title]]", {})],
        [("[[srv.tpl.pushraker_diagnostics.ready]]",
          {"file": "{{ event.file }}", "size": "{{ event.size_mb }}"}),
         ("[[srv.tpl.pushraker_diagnostics.link]]",
          {"address": "{{ event.url }}"}),
         ("[[srv.tpl.pushraker_diagnostics.where]]", {}),
         ("[[srv.tpl.pushraker_diagnostics.kept]]", {})]),
    "pushraker_error": (
        [("[[srv.tpl.pushraker_error.title]]", {})],
        [("{{ event.count|plural([[n:srv.tpl.pushraker_error.times]]) }}",
          {}, "{{ event.count }} times since the last report.")]),
    "pushraker_hardware": (
        [("[[srv.tpl.pushraker_hardware.title]]", _NAME)],
        [("[[srv.tpl.pushraker_hardware.several]]", dict(
            _NAME, plugins="{{ event.plugins[:-1] | join(\", \") }}",
            last="{{ event.plugins[-1] }}")),
         ("[[srv.tpl.pushraker_hardware.one]]",
          dict(_NAME, plugin="{{ event.plugins[0] }}"))]),
    "pushraker_update": (
        [("{% if event.updated %}[[srv.tpl.pushraker_update.title_updated]]"
          "{% else %}[[srv.tpl.pushraker_update.title]]{% endif %}",
          {"what": '{{ event.what or "Pushraker" }}',
           "version": "{{ event.version }}"},
          '⬆️ {{ event.what or "Pushraker" }} {% if event.updated %}updated to {{ event.version }}{% else %}{{ event.version }} available{% endif %}')],
        [("[[srv.tpl.pushraker_update.updated]]",
          {"what": '{{ event.what or "Pushraker" }}',
           "version": "{{ event.version }}",
           "current": "{{ event.current }}"}),
         ("[[srv.tpl.pushraker_update.available]]",
          {"what": '{{ event.what or "Pushraker" }}',
           "version": "{{ event.version }}{% if event.date %} "
                      "({{ event.date }}){% endif %}",
           "current": "{{ event.current }}"}),
         ("[[srv.tpl.pushraker_update.security]]", {})]),
    "reconnected": (
        [("{% if event.kind == \"lost\" %}[[srv.tpl.reconnected.title_lost]]"
          "{% else %}[[srv.tpl.reconnected.title]]{% endif %}", _NAME,
          "🔗 {{ machine.name }} {% if event.kind == \"lost\" %}unreachable"
          "{% else %}reachable again{% endif %}")],
        [("[[srv.tpl.reconnected.lost]]", {"time": "{{ event.down }}"}),
         ("[[srv.tpl.reconnected.back]]", {"time": "{{ event.down }}"})]),
    "resumed": (
        [("{% if event.recovered %}[[srv.tpl.resumed.title_power]]{% else %}"
          "[[srv.tpl.resumed.title]]{% endif %}", _NAME,
          "▶️ {{ machine.name }} {% if not event.recovered %}print {% endif %}"
          "resumed{% if event.recovered %} after power loss{% endif %}")],
        [_left("srv.tpl.resumed.left_eta", "srv.tpl.resumed.left"),
         ("[[srv.tpl.resumed.next_pause]]",
          {"time": "{{ job.pauses.next.eta }}"})]),
    "shutdown": ([("[[srv.tpl.shutdown.title]]", _NAME)], []),
    "slot_empty": (
        [("[[srv.tpl.slot_empty.title]]", _NAME)],
        [("[[srv.tpl.slot_empty.empty]]",
          {"slot": "{{ event.slot.label }} ({{ event.slot.name }})",
           "toolhead": _HEAD % "srv.tpl.slot_empty.toolhead"}),
         _next("srv.tpl.slot_empty.next", "srv.tpl.slot_empty.then"),
         ("[[srv.tpl.slot_empty.quad_on]]", {}),
         ("[[srv.tpl.slot_empty.no_slot]]",
          {"where": "{{ event.quad_replenish.where }}",
           "toolhead": _HEAD % "srv.tpl.slot_empty.toolhead"}),
         ("[[srv.tpl.slot_empty.quad_off]]",
          {"toolhead": _HEAD % "srv.tpl.slot_empty.toolhead"})]),
    "spool_switch": (
        [("[[srv.tpl.spool_switch.title]]", _NAME)],
        [("[[srv.tpl.spool_switch.ace_from]]",
          {"slot": "{{ event.from.label|default("
                   "[[s:srv.tpl.spool_switch.empty]]) }}",
           "toolhead": _HEAD % "srv.tpl.spool_switch.toolhead"}),
         ("[[srv.tpl.spool_switch.ace_to]]",
          {"slot": "{{ event.to.label }}"}),
         _next("srv.tpl.spool_switch.next", "srv.tpl.spool_switch.then"),
         ("[[srv.tpl.spool_switch.quad_on]]", {}),
         ("[[srv.tpl.spool_switch.no_slot]]",
          {"where": "{{ event.quad_replenish.where }}"}),
         ("[[srv.tpl.spool_switch.quad_off]]", {}),
         ("[[srv.tpl.spool_switch.from]]",
          {"spool": "{{ event.from.label }}"}),
         ("{% if event.to.grams_left is defined %}"
          "[[srv.tpl.spool_switch.to_left]]{% else %}"
          "[[srv.tpl.spool_switch.to]]{% endif %}",
          {"spool": "{{ event.to.label }}",
           "grams": "{{ event.to.grams_left|round|int }}"},
          "To {{ event.to.label }}{% if event.to.grams_left is defined %}, "
          "{{ event.to.grams_left|round|int }} g left{% endif %}.")]),
    "started": (
        [("[[srv.tpl.started.title]]", _NAME)],
        [("{% if job.time.eta and not event.card %}"
          "[[srv.tpl.started.estimate_eta]]{% else %}"
          "[[srv.tpl.started.estimate]]{% endif %}",
          {"time": "{{ job.time.estimated }}",
           "eta": "{% if job.time.prep %}~{% endif %}{{ job.time.eta }}"},
          "Estimated print time {{ job.time.estimated }}{% if job.time.eta "
          "and not event.card %}, ETA {% if job.time.prep %}~{% endif %}"
          "{{ job.time.eta }}{% endif %}"),
         ("[[srv.tpl.started.first_layer]]",
          {"time": "{{ job.time.first_layer }}"}),
         ("{{ job.queue.remaining|plural([[n:srv.tpl.started.queue]]) }}",
          {}, '{{ job.queue.remaining|plural("1 more print", "more prints") '
          "}} in queue"),
         ("[[srv.tpl.started.queue_total]]",
          {"time": "{{ job.queue.time }}"}),
         ("⏸️ {{ job.pauses.count|plural([[n:srv.tpl.started.pauses]]) }}"
          "{% if job.pauses.layers %} ({{ job.pauses.count|plural("
          "[[n:srv.tpl.started.layers]]) }} {{ job.pauses.layers }})"
          "{% endif %}.", {},
          '⏸️ Print job contains {{ job.pauses.count|plural("a pause", '
          '"pauses") }}{% if job.pauses.layers %} (layer'
          "{% if job.pauses.count > 1 %}s{% endif %} "
          "{{ job.pauses.layers }}){% endif %}."),
         ("[[srv.tpl.started.first_pause]]",
          {"time": "{{ job.pauses.next.eta }}"}),
         ("[[srv.tpl.started.preprint]]",
          {"calibrations": "{{ job.preprint }}"}),
         _ended("srv.tpl.started.started_ago", "srv.tpl.started.unseen",
                "started")]),
    "status_report": (
        [("[[srv.tpl.status_report.title]]", _NAME)],
        [("[[srv.tpl.status_report.progress]]",
          {"percent": "{{ job.progress|round|int }}"}),
         ("{% if job.layer %}, {% if job.layers %}"
          "[[srv.tpl.status_report.layer_of]]{% else %}"
          "[[srv.tpl.status_report.layer]]{% endif %}{% endif %}",
          {"layer": "{{ job.layer }}", "layers": "{{ job.layers }}"},
          "{% if job.layer %}, layer {{ job.layer }}{% if job.layers %} of "
          "{{ job.layers }}{% endif %}{% endif %}"),
         _left("srv.tpl.status_report.left_eta",
               "srv.tpl.status_report.left")]),
    "upcoming_pause": (
        [("[[srv.tpl.upcoming_pause.title_skipped]]", _NAME),
         ("[[srv.tpl.upcoming_pause.title_time]]",
          dict(_NAME, minutes="{{ event.minutes_left|plural("
               "[[n:srv.tpl.upcoming_pause.title_minutes]]) }}"),
          "🔜 {{ machine.name }} pause in {{ event.minutes_left }} minute"
          "{% if event.minutes_left != 1 %}s{% endif %}"),
         ("[[srv.tpl.upcoming_pause.title]]",
          dict(_NAME, layers="{{ event.layers_left|plural("
               "[[n:srv.tpl.upcoming_pause.title_layers]]) }}"),
          "🔜 {{ machine.name }} pause in {{ event.layers_left }} layer"
          "{% if event.layers_left != 1 %}s{% endif %}")],
        [("{% if event.pause.layer %}[[srv.tpl.upcoming_pause.skipped_at]]"
          "{% else %}[[srv.tpl.upcoming_pause.skipped]]{% endif %}",
          {"layer": "{{ event.pause.layer }}"},
          "{% if event.pause.layer %}The pause at layer "
          "{{ event.pause.layer }}{% else %}A pause{% endif %} didn't "
          "happen: the printer can't pause while the nozzle is inside an "
          "excluded object."),
         ("[[srv.tpl.upcoming_pause.goes_on]]", {}),
         ("[[srv.tpl.upcoming_pause.coming_time]]",
          {"minutes": "{{ event.minutes_left|plural("
                      "[[n:srv.tpl.upcoming_pause.minutes]]) }}"},
          "Upcoming pause or filament change in about "
          "{{ event.minutes_left }} minute{% if event.minutes_left != 1 %}s"
          "{% endif %}."),
         ("{% if job.pauses.count > 1 %}"
          "[[srv.tpl.upcoming_pause.coming_of]]{% else %}"
          "[[srv.tpl.upcoming_pause.coming]]{% endif %}",
          {"number": "{{ event.pause.number }}",
           "count": "{{ job.pauses.count }}",
           "layer": "{{ event.pause.layer }}",
           "layers": "{{ event.layers_left|plural("
                     "[[n:srv.tpl.upcoming_pause.layers]]) }}"},
          "Upcoming pause{% if job.pauses.count > 1 %} "
          "{{ event.pause.number }} of {{ job.pauses.count }}{% endif %} at "
          "layer {{ event.pause.layer }}, in {{ event.layers_left }} layer"
          "{% if event.layers_left != 1 %}s{% endif %}.")]),
    "maintenance": (
        [("[[srv.tpl.maintenance.title]]", _NAME)],
        [("[[srv.tpl.maintenance.hours]]",
          {"task": "{{ t.name }}", "count": "{{ t.printed }}",
           "every_hours": "{{ t.every|plural("
                          "[[n:srv.tpl.maintenance.every_hours]]) }}"},
          "{{ t.name }}: {{ t.printed }} of "
          '{{ t.every|plural("1 hour", "hours") }}')]),
    "updates": (
        [("[[srv.tpl.updates.title]]", _NAME)],
        [("[[srv.tpl.updates.blocked]]",
          {"what": "{{ p.name }}: {{ p.text }}", "why": "{{ p.why }}"})]),
    "warning": ([("[[srv.tpl.warning.title]]", _NAME)], []),
}
