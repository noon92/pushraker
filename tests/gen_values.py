#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Writes, from the Objects tree (the template editor's picker):
  docs/values.md               every value a template can use, and on
                               which of the Snapmaker U1, the Creality Hi
                               and other Klipper printers it has data
  src/pushraker/values_map.py  the same availability, for the Import
                               dialog's notices
The component runs against the tests' stand-in Moonraker with each
printer's Klipper objects (tests/fixtures/objects-*.json), without and with
Spoolman; examples come from the editor preview's sample print job.

  python3 tests/gen_values.py          write them
  python3 tests/gen_values.py --check  exit 1 when they differ (the test)
"""

import asyncio
import importlib.util
import io
import json
import os
import re
import sys
from contextlib import redirect_stdout
from typing import Any, Dict, List, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PRINTERS = (("snapmaker_u1", "Snapmaker U1", "objects-snapmaker-u1.json"),
            ("creality", "Creality Hi", "objects-creality-hi.json"),
            ("generic", "Other Klipper", "objects-generic.json"))
# (the tree's group, the heading, what stands above its table)
CATEGORIES = (
    ("job", "Print job (`job.*`)", """\
<a id="print-job-values"></a>

These values are about the print that is running or paused, and stay for
5 minutes after it has ended. `job.state` stays until the next print
starts or Pushraker restarts.

- **Several of a kind.** `job.filaments` is a list, for a loop:
  `{% for f in job.filaments %}{{ f.name }} {% endfor %}`. One of them is
  `job.filament1.name`: numbers start at 1, and 1 is the first filament in
  the slicer. `job.pauses` (`job.pause1`) and the queue's `job.queue.list`
  (`job.queue.job1`) work in the same way.
- **Where they come from.** What is said of each filament is read from the
  slicer's settings in the file. OrcaSlicer, Snapmaker Orca, Bambu Studio
  and PrusaSlicer write them.
- **Another method for the time left.** `job.time.remaining` goes by the
  [method you chose](printer-settings.md#time-left-and-eta). The values
  under it, such as `job.time.remaining.blend`, each go by one method."""),
    ("event", "This notification (`event.*`)", """\
<a id="event"></a>

These values are about what the notification tells you, so each
notification has its own. In the editor, **⚡ This notification** lists the
ones that the open notification has. The table names the notifications by
their ids, which [Share a notification](notification-files.md#a-stock-notifications-settings)
lists with their names.

- `event.issues`, `event.tasks` and the other values of the kind "list"
  hold several things, for a loop:
  `{% for t in event.tasks %}{{ t.name }} {% endfor %}`.
- `event.repeat` is empty the first time a notification is sent, and not in
  a [repeat](notifications.md#repeat-until-dealt-with):
  `{% if event.repeat %}Repeat {{ event.repeat.number }}{% endif %}`.
- `event.mmu` is the multi-material unit that a notification is about.
- A program that sends a custom notification through an
  [incoming webhook](incoming.md#send-one-of-your-own-notifications) can add
  values of its own.

<a id="eventtime"></a>

`event.time` is the time of the notification, and its parts can be used in
a condition. This example lowers the priority at night:

```jinja
{% if event.time.hour < 7 %}
{% set priority = "low" %}
{% endif %}
```"""),
    ("toolheads", "Toolheads (`extruders.*`, `printer.extruder*.*`)", """\
<a id="toolheads"></a>

`extruders.*` has every toolhead of the printer, in order.

- All of them, as a list: `extruders.temperatures`.
- One of them: `extruders.extruder.temperature` is the first toolhead,
  `extruders.extruder1.temperature` the second.
- The one in use: `extruders.current.temperature`. For example, this
  condition is true when its spool is nearly empty:
  `extruders.current.filament.percent_left < 10`.
- A loop: `{% for e in extruders %}{{ e.name }}: {{ e.temperature }} {% endfor %}`.

`printer.extruder.*` are Klipper's own values for the same toolheads."""),
    ("pushraker", "Pushraker (`pushraker.*`)", """\
<a id="pushraker-values"></a>

These values are Pushraker's settings, and what it has sent since it
started. What was sent is forgotten when Pushraker restarts.

Each notification is there by its id, for example `pushraker.complete`, and
a custom notification by its name:

| Value | About |
|---|---|
| `pushraker.complete.enabled` `.push` `.email` | Yes when it is sent at all, to a push service, by email. |
| `pushraker.complete.priority` `.image` `.camera` | As set in its editor. |
| `pushraker.complete.fired` | Yes when it has been sent. `.fired.time` is when, `.fired.ago` how many seconds ago. |
| `pushraker.complete.count` `.job_count` | How many times it was sent, and how many times in this print. |
| `pushraker.complete.failed` | Yes when it couldn't be sent the last time. `.failed.count` is how many times that happened. |
| `pushraker.<name>.when` `.when.state` `.evaluate` | Of a custom notification: its condition, whether that is true, and when it is checked. |

In a system notification, such as **Pushraker errors**, the values of Do not
disturb go by the times that apply to Pushraker's own notifications."""),
    ("obico", "Obico (`obico.*`)", """\
Obico is a program that watches prints for failures. These values are there
with the [Obico plugin](plugins.md#obico). A value that isn't known, because
Obico can't be reached or isn't watching, is empty and never 0."""),
    ("machine", "Printer (`machine.*`)", """\
<a id="machine"></a>

These values are about the printer itself. The table leaves out
`machine.ip`, `machine.moonraker_version`, `machine.klipper_version`,
`machine.links.web_ui` and `machine.links.camera`, whose names say what they
are, and two more: `machine.cameras` has the printer's cameras by name, for
`{% set camera = "…" %}`, and `machine.camera` is the default one."""),
    ("thermals", "Temperatures (`printer.*`)", """\
These are Klipper's own values. Every `printer.<object>.<field>` in
[Klipper's list ↗](https://www.klipper3d.org/Status_Reference.html) works.
The table has the ones that the editor offers. The names of the sensors
differ from printer to printer."""),
    ("fans", "Fans (`printer.*`)", "These are Klipper's own values too."),
)
MMU = """\
## Multi-material units (`mmu.*`)

<a id="mmu"></a>

An MMU (multi-material unit) feeds a printer from several spools. `mmu.*`
has each unit and its slots.

| Unit | Name | One unit, for example | Needs |
|---|---|---|---|
| AFC | `afc` | `mmu.afc.Turtle_1` | The [AFC plugin](plugins.md#afc) |
| Anycubic ACE on a Kobra printer | `ace` | `mmu.ace['1']` | Nothing |
| Anycubic ACE on a Snapmaker U1 | `ace` | `mmu.ace['1']` | The [multiACE plugin](plugins.md#multiace) |
| Bambu Lab AMS | `ams` | `mmu.ams['0']` | Nothing |
| Elegoo Canvas | `canvas` | the units in `mmu.list` | Nothing |
| Happy Hare | `happy_hare` | `mmu.happy_hare.unit0` | The [Happy Hare plugin](plugins.md#happy-hare) |

`mmu.list` has all units, and `mmu.count` says how many there are. This
example lists what is in each slot:

```jinja
{% for s in mmu.happy_hare.unit0.slots %}
{{ s.label }}: {{ s.material or "empty" }}
{% endfor %}
```

| Of a unit | About |
|---|---|
| `.name` `.model` | What the unit is called, and which model it is. |
| `.slot_count` `.slots` `.active_slot` | How many slots it has, the slots, and the one in use. |
| `.slot_word` | What the unit calls a slot: `lane` for AFC, `gate` for Happy Hare, `slot` for the AMS and the ACE. |
| `.auto_refill` | Bambu Lab's AMS only: whether AMS auto refill is on. |

| Of a slot | About |
|---|---|
| `.number` | The slot's number, counted from 1. |
| `.label` | The slot in the unit's own words and numbers, for example "Turtle_1 lane 1". Happy Hare counts its gates from 0. |
| `.status` | `loaded`, `ready`, `empty` or `unknown`. |
| `.active` | Yes for the slot in use. |
| `.material` `.color` `.vendor` `.name` | The filament in it. |
| `.spool_id` | The spool's number in Spoolman. |
| `.grams_left` | How many grams are left. On a Bambu Lab printer, only for Bambu Lab's own spools. |

The spool on a Bambu Lab printer's own holder isn't in an MMU. It is
`printer.external_spool`, with `.status`, `.material`, `.color`, `.brand`,
`.grams` and `.active`.
"""
TOP = """\
[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › [Edit a notification](templates.md) › Values

# Values for templates

<!-- Generated by tests/gen_values.py; don't edit by hand. -->

A value is a piece of information that Pushraker fills in when it sends a
notification, such as the time left: write `{{ job.time.remaining }}` in the
notification's text and it says "1h 12m". This page lists every value that a
notification's title, contents or condition can use.
[Edit a notification](templates.md) explains how to use them.

- [The ones used most](#the-ones-used-most)
- [How to read the tables](#how-to-read-the-tables)
- [Print job](#print-job-job): file, layer, time left, filaments, pauses, queue, cost
- [This notification](#this-notification-event): what happened, and when
- [Toolheads](#toolheads-extruders-printerextruder): temperatures, and the filament in each
- [Multi-material units](#multi-material-units-mmu): the slots and what is in them
- [Printer](#printer-machine): name, model, addresses, the week's cost
- [Temperatures](#temperatures-printer) and [fans](#fans-printer)
- [Pushraker](#pushraker-pushraker): what was sent, Do not disturb
- [Obico](#obico-obico): how much the print looks like a failure

## The ones used most

| Value | What it shows |
|---|---|
| `machine.name` | The printer's name |
| `job.file` | The name of the print file |
| `job.time.remaining` | The time left |
| `job.time.eta` | The time the print should finish |
| `job.time.elapsed` | How long the print has run |
| `job.time.estimated` | How long the slicer said the print takes |
| `job.progress` | How much is done, from 0 to 100 |
| `job.layer`, `job.layers` | The layer being printed, and how many there are |
| `job.state` | `standby`, `printing`, `paused`, `complete`, `cancelled` or `error` |
| `job.filaments.materials` | The materials the print uses |
| `extruders.current.temperature` | The temperature of the toolhead in use |
| `printer.heater_bed.temperature` | The temperature of the bed |
| `event.reason` | In **Print paused**: why the print paused |
| `event.fault.title` | In **Error**: what went wrong |
| `event.cost_text` | In **Print complete**: what the print cost |

## How to read the tables

- **A value that isn't there** shows as `n/a` and counts as false in an
  `{% if %}`. That is so when nothing is printing, and on a printer that
  doesn't have the part.
- **Kind.** A "duration" is a number of seconds that is shown as "42m". It
  can be compared and added: `job.time.remaining < 30 * 60` is true in the
  last 30 minutes. A "list" holds several things, for a loop.
- **A `#` in a name** stands for a number: `job.filament#.name` is
  `job.filament1.name`, `job.filament2.name` and so on.
- **"Has data on:"** This page is made by asking Pushraker about three
  printers: a Snapmaker U1, a Creality Hi and a Klipper printer with one
  toolhead and no harness of its own. Where a value has data on only some of
  them, its line says on which. "With Spoolman" means that it needs
  [Spoolman](notifications.md#spoolman). Other printers aren't covered: the
  list in the editor shows what yours has.
- **Older values in minutes** (`event.down_minutes`, `event.ended_minutes`,
  `event.minutes`, `event.chamber.stalled_minutes`) still work in templates
  that use them. The editor doesn't offer them any more.
"""
BY_PRINTER = """\
[Pushraker](../README.md) › [Guide](guide.md) › [Notifications](notifications.md) › [Edit a notification](templates.md) › [Values](values.md) › By printer

# Values and notifications by printer

This page has moved. What was here is on two other pages:

- **Values:** [Values for templates](values.md) lists every value. Where a
  value has data on only some printers, its line says "Has data on:" with
  their names. A value with no such note has data on every printer that was
  checked.
- **Notifications:** [Compare printers](printers.md) shows which
  notifications each printer can send.
"""
# In no list of the editor (values.ALSO), or there under another name
# (.default), but the first ones anybody looks for
LISTED_TOO = {"job.time.estimated": "job.file",
              "job.time.remaining": "job.time.remaining.default"}
# Seconds to Pushraker, a time of day to the reader
CLOCK = re.compile(r"^event\.time$|\.eta$|^job\.time\.(started|sliced)$")
# Examples that change from run to run (clock times, versions) or are the
# machine's own: not shown
NO_EXAMPLE = re.compile(r"^(event\.time|pushraker\.(started|version|last)|"
                        r"machine\.|obico\.|job\.time\.(eta|started|sliced|end|"
                        r"clock))")
RX_CLOCK = re.compile(r"(^|\s)(\+\d+d )?\d{1,2}:\d{2}($|\s)|\d{4}-\d{2}-\d{2}")


def harness():
    spec = importlib.util.spec_from_file_location(
        "pushraker_test_harness", os.path.join(HERE, "test_pushraker.py"))
    mod = importlib.util.module_from_spec(spec)
    argv = sys.argv
    sys.argv = [argv[0]]
    try:
        with redirect_stdout(io.StringIO()):
            spec.loader.exec_module(mod)
    finally:
        sys.argv = argv
    return mod


def flatten(nodes: List[Dict[str, Any]], out: List[Dict[str, Any]]) -> None:
    for n in nodes:
        if n.get("expr"):
            out.append(n)
        flatten(n.get("children") or [], out)


def kind_of(n: Dict[str, Any]) -> str:
    if "item" in n:
        return "list"
    fmts = n.get("formats") or []
    fs = [f.get("fmt", "") for f in fmts]
    if any(re.fullmatch(r"[dDhHmM:\" ]+", f or "x") for f in fs) and \
            any(re.search(r"\d+[dhm]", f.get("label", "")) for f in fmts):
        return "duration"
    if any(":" in f.get("label", "") for f in fmts):
        return "clock time"
    if any(f in ("0", "1", "2", "3", "pct") for f in fs):
        return "number"
    return ""


async def tree(h, key: str, objects: List[str], spoolman: bool,
               hostname: str = "") -> Tuple[Dict[str, List[Dict[str, Any]]], Any]:
    h.reset_world()
    h.STATE.clear()
    for o in objects:
        h.STATE[o] = {}
    h.STATE["print_stats"] = h.ps("standby")
    h.STATE["webhooks"] = {"state": "ready"}
    server, c = h.make({"spoolman_url": "http://spoolman:7912"}
                       if spoolman else {}, {})
    await server.handlers["server:klippy_ready"]()
    # (the Obico plugin's values: the same on every printer that has it)
    c._obico.here = lambda: True
    if hostname:
        # (a harness that tells its model by the printer's name)
        c._hostname = hostname
        c._error_index_for = (None, "")
    cats: Dict[str, List[Dict[str, Any]]] = {}
    for k in key:
        res = await c._ep_objects(h.WebRequest("GET", {"key": k}))
        for cat in res["categories"]:
            out: List[Dict[str, Any]] = []
            flatten(cat["children"], out)
            if cat["id"] == "event":
                for n in out:
                    n["_key"] = k
            cats.setdefault(cat["id"], []).extend(out)
    return cats, c


async def collect():
    h = harness()
    import pushraker.component as pn
    from pushraker import settings as cfg, values
    keys = [t[0] for t in cfg.TEMPLATES] + ["custom"] + [
        "custom@" + e for e in cfg.CUSTOM_EVALUATES if e != "poll"]
    # value -> {"node", "printers": {key: "yes"|"spoolman"}, "cat",
    # "events": set of notifications}
    vals: Dict[str, Dict[str, Any]] = {}
    rows: Dict[str, Dict[str, str]] = {}
    examples: Dict[str, str] = {}
    for pkey, _label, fixture in PRINTERS:
        with open(os.path.join(HERE, "fixtures", fixture)) as f:
            objects = json.load(f)
        for spoolman in (False, True):
            cats, c = await tree(h, keys, objects, spoolman,
                                 "Creality Hi-0000"
                                 if _label == "Creality Hi" else "")
            for cid, nodes in cats.items():
                if cid == "other":
                    continue
                for n in nodes:
                    expr = n["expr"]
                    v = vals.setdefault(expr, {"node": n, "printers": {},
                                               "cat": cid, "events": set()})
                    if "_key" in n:
                        v["events"].add(n["_key"])
                    if spoolman and pkey not in v["printers"]:
                        v["printers"][pkey] = "spoolman"
                    elif not spoolman:
                        v["printers"][pkey] = "yes"
            if not spoolman:
                p = c.printer
                gone = set(p.rows_unavailable) | set(p.missing_rows())
                for r in cfg.ROWS:
                    rid = r[0]
                    rows.setdefault(rid, {})[pkey] = (
                        "no" if rid in gone else "spoolman"
                        if rid in cfg.SPOOLMAN_ONLY else "yes")
                if pkey == "snapmaker_u1":
                    for expr, v in vals.items():
                        if v["cat"] not in ("job", "event") or \
                                NO_EXAMPLE.match(expr) or expr in examples:
                            continue
                        key = sorted(v["events"])[0] if v["events"] \
                            else "complete"
                        r = await c._ep_preview(h.WebRequest("POST", {
                            "key": key, "title": "",
                            "contents": "{{ " + expr + " }}"}))
                        text = (r.get("text") or "").strip()
                        if text and text != "n/a" and "\n" not in text \
                                and len(text) <= 60 \
                                and not RX_CLOCK.search(text):
                            examples[expr] = text
            for t in list(c._tasks):
                t.cancel()
    if "job.time.remaining.default" in examples:
        examples["job.time.remaining"] = examples[
            "job.time.remaining.default"]
    return vals, rows, examples, cfg, values


def md_escape(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def custom_keys(events: Set[str]) -> List[str]:
    """The notifications' ids, a custom one's checks as one when all."""
    checks = {e for e in events if e.startswith("custom@")}
    return [f"`{e}`" if "@" not in e else
            f"custom (evaluate `{e.split('@')[1]}`)"
            for e in sorted(events)
            if not ("custom" in events and e in checks)]


def printers_of(v: Dict[str, Any]) -> str:
    """Said only of a value that not all the printers have."""
    has = v["printers"]
    if all(has.get(p[0]) == "yes" for p in PRINTERS):
        return ""
    names = {"generic": "a Klipper printer without a harness"}
    return " Has data on: " + ", ".join(
        names.get(k, "the " + label)
        + (" with Spoolman" if has[k] == "spoolman" else "")
        for k, label, _ in PRINTERS if has.get(k)) + "."


def write_values_md(vals, examples) -> str:
    from pushraker import value_texts
    out = [TOP]
    vals = dict(vals)
    for expr, like in LISTED_TOO.items():
        vals.setdefault(expr, dict(vals[like], node={
            "expr": expr, "info": value_texts.about(expr, "", "-"),
            "formats": vals["job.time.remaining.default"]["node"].get(
                "formats")}))
    every = set().union(*(v["events"] for v in vals.values()))
    for cid, title, intro in CATEGORIES:
        items = sorted((e, v) for e, v in vals.items() if v["cat"] == cid)
        if not items:
            continue
        out += [f"## {title}", "", intro, "",
                "| Value | Kind | Example | About |", "|---|---|---|---|"]
        for expr, v in items:
            n = v["node"]
            # (what it is in its own sentences; what stands beside it in
            # the list only where there are none)
            about = n.get("info") or n.get("hint", "")
            # (the method this run's stand-in printer has)
            about = re.sub(r" \(now: [^)]*\)", "", about)
            if expr == "job.time.remaining.default":
                about = "The same as `job.time.remaining`."
            if "item" in n:
                about += (" " if about else "") + "Each item has: " + \
                    ", ".join(f"`{i}`" for i in n["item"]) + "."
            by: Dict[str, List[str]] = {}
            for e in sorted(v["events"]):
                by.setdefault(value_texts.about(expr, e), []).append(e)
            if cid == "event" and len(by) > 1:
                # (not the same in every notification)
                about = " ".join(
                    ("In " if i == 0 else "<br>In ") + ", ".join(
                        f"`{e.split('@')[0]}`" for e in dict.fromkeys(
                            x.split("@")[0] for x in evs)) + f": {text}"
                    for i, (text, evs) in enumerate(by.items()))
            elif cid == "event" and v["events"]:
                less = custom_keys(every - v["events"])
                about += (" " if about else "") + (
                    "In every notification" + (
                        " but " + ", ".join(less) if less else "")
                    if len(less) < 8 else
                    "In: " + ", ".join(custom_keys(v["events"]))) + "."
            if cid in ("job", "toolheads", "machine", "pushraker"):
                about += printers_of(v)
            ex = examples.get(expr, "")
            kind = "time" if CLOCK.search(expr) else kind_of(n)
            out.append(f"| `{md_escape(expr)}` | {kind} | "
                       f"{('`' + md_escape(ex) + '`') if ex else ''} | "
                       f"{md_escape(about)} |")
        out.append("")
        if cid == "toolheads":
            out.append(MMU)
    return "\n".join(out).rstrip() + "\n"


def write_map(vals, values) -> str:
    table: Dict[str, Set[str]] = {}
    for expr, v in vals.items():
        path = values.referenced(["{{ " + expr + " }}"])
        key = values.norm(path[0]) if path else values.norm(expr)
        table.setdefault(key, set()).update(
            p for p, s in v["printers"].items() if s)
    lines = ['# SPDX-License-Identifier: GPL-3.0-or-later',
             "# Generated by tests/gen_values.py from the Objects tree; "
             "don't edit by hand.",
             '"""Each template value pushraker knows, as values.norm() '
             'writes it, and the',
             'printer profiles that have data for it (with or without '
             'Spoolman)."""', "",
             "from typing import Dict, Tuple", "",
             "VALUES: Dict[str, Tuple[str, ...]] = {"]
    for k in sorted(table):
        lines.append(f"    {k!r}: {tuple(sorted(table[k]))!r},")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> int:
    sys.path.insert(0, os.path.join(ROOT, "src"))
    vals, rows, examples, cfg, values = asyncio.run(collect())
    files = {
        os.path.join(ROOT, "docs", "values.md"): write_values_md(
            vals, examples),
        os.path.join(ROOT, "docs", "values-by-printer.md"):
            BY_PRINTER,
        os.path.join(ROOT, "src", "pushraker", "values_map.py"): write_map(
            vals, values),
    }
    check = "--check" in sys.argv
    bad = []
    for path, text in files.items():
        try:
            with open(path, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        if same:
            continue
        if check:
            bad.append(os.path.relpath(path, ROOT))
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            print("wrote", os.path.relpath(path, ROOT))
    if bad:
        print("out of date (run python3 tests/gen_values.py): "
              + ", ".join(bad))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
