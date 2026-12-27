# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Set preview conditions, in the notification editor: the values one notification uses
(values()), and a render with some of them set by the user (Values).

A value goes by its path, as the template names it. A list of things has
one path for each field of its items, whichever item it is: the materials
in {% for f in job.filaments %}{{ f.material }}{% endfor %}, in
job.filaments[0].material and in job.filaments.materials are all
job.filaments[].material, and are set together ("PLA, PETG").

Read from the template as Jinja parses it, by following what each name
stands for ({% set %}, loops, filters, macros). A value read through a
name that is worked out ({{ job[x] }}) can't be known: it isn't listed.

What the user sets comes from the page and is data, never a template's
text. It is only taken for a path that values() found, as the kind of
value that is there. It is put into copies: nothing here changes what the
printer, a print or a notification that is really sent goes by.
"""

import datetime
import math
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import jinja2
from jinja2 import nodes

from . import engine as jj
from . import i18n
from . import templating as tp

ITEM = "[]"             # each item of the list before it
CLOCK = "event.time"    # the date and time: every clock of the render
Path = Tuple[str, ...]

MOST = 60               # values listed for one notification
LONGEST = 500           # characters in a value set
ITEMS = 40              # items in a list set
LARGEST = 1e9           # a number set, either way

# The same value under two names: the one that is listed
SAME = {
    ("job", "time", "remaining", "default"): ("job", "time", "remaining"),
    ("job", "queue"): ("job", "queue", "remaining"),
    ("job", "queue", "next"): ("job", "queue", "next", "name"),
    ("job", "pauses"): ("job", "pauses", "count"),
    ("job", "filaments", "names"): ("job", "filaments", ITEM, "name"),
    ("job", "filaments", "materials"): ("job", "filaments", ITEM, "material"),
    ("job", "filaments", "colors"): ("job", "filaments", ITEM, "color"),
    ("job", "filaments", "vendors"): ("job", "filaments", ITEM, "vendor"),
    ("job", "filaments", "grams"): ("job", "filaments", ITEM, "grams"),
    ("job", "filaments"): ("job", "filaments", ITEM, "name"),
    ("job", "extruders"): ("job", "extruders", "names"),
    ("extruders",): ("extruders", "names"),
}
# Not listed: Pushraker's own mark that a destination gets the status card
# (each destination's, when it is sent), and what is the same every time:
# the notification's name, the printer's (all of machine.* but whether it
# answers), web addresses, Pushraker's settings
LEFT_OUT = {("event", "card"), ("event", "name"), ("event", "url"),
            ("obico", "url"), ("obico", "printer")}
_SETTINGS = frozenset(("enabled", "push", "email", "priority", "image",
                       "camera", "version", "evaluate", "when"))


def _same_every_time(path: Path) -> bool:
    if path in LEFT_OUT or path[0] == "machine" and \
            path[1:2] not in (("connected",), ("cost",)):
        return True
    return path[0] == "pushraker" and (
        path[1] in _SETTINGS or len(path) > 2 and path[2] in _SETTINGS
        and path[-1] != "state")

# What a value can be, where only some are possible (else: what the
# template compares it with, as suggestions)
CHOICES: Dict[str, Sequence[str]] = {
    "job.state": ("standby", "printing", "paused", "complete", "cancelled",
                  "error"),
}
# What a value is when there is none to tell by, by its last name
_NUMBERS = frozenset((
    "temperature", "target", "power", "speed", "rpm", "humidity", "count",
    "number", "layer", "layers", "progress", "grams", "grams_left",
    "grams_full", "grams_needed", "also_needed", "percent_left", "meters",
    "limit", "seconds", "score", "excluded", "remaining", "total_grams",
    "nozzle_temperature", "nozzle_diameter", "bed_temperature",
    "heater_temperature", "previous_layer", "layers_left", "part", "parts",
    "filament_grams", "total", "printed", "every", "level", "z",
    "cost", "cost_filament", "cost_electricity",
    "week", "week_prints", "week_unknown"))
_SPANS = frozenset(("elapsed", "estimated", "prep", "prep_took",
                    "prep_usual", "first_layer", "left",
                    "down", "ended_ago", "started_ago", "waiting", "stalled",
                    "ago", "kept"))
_CLOCKS = frozenset(("eta", "started", "sliced"))
_YES_NO = frozenset((
    "enabled", "planned", "waiting_for_user", "recovered", "unseen",
    "after_fault", "bed_cold", "by_object", "loaded", "updated", "security",
    "connected", "active", "alert", "watching", "last", "hot", "exact",
    "ace", "afc", "enough", "refill", "refill_exact", "on", "webhook",
    "skipped", "idle", "fired", "failed", "push", "email"))

# Filters whose answer is the value itself, or items of it
_KEEPS = frozenset(("default", "d", "round", "int", "float", "string",
                    "list", "sort", "reverse", "unique", "select", "reject",
                    "abs", "trim", "lower", "upper", "title", "capitalize"))
_ITEMS_OF = frozenset(("first", "last", "min", "max", "random"))
# ...and those that read a field of each item, by its name
_FIELD_AT = {"map": None, "selectattr": 0, "rejectattr": 0, "groupby": 0,
             "sum": 0, "sort": 2, "join": 1, "unique": 1, "min": 1, "max": 1}
_TESTED_AS = {"divisibleby": "number", "odd": "number", "even": "number"}
# What a template sets that is read once it has run
_SETS = frozenset(("priority", "image", "topic", "camera", "destinations",
                   "skip", "send", "card", "timezone", "button1", "button2",
                   "button3"))


def text_of(path: Path) -> str:
    """A path as text, the values' id on the page."""
    out = path[0]
    for p in path[1:]:
        out += p if p == ITEM else f".{p}" if re.fullmatch(r"\w+", p) \
            else f'["{p}"]'
    return out


class Found:
    """One value a template uses."""
    __slots__ = ("path", "options", "kind")

    def __init__(self, path: Path) -> None:
        self.path = path
        self.options: List[str] = []    # what it is compared with
        self.kind = ""                  # what the template takes it for


class _Reader:
    """One look through a template: what each expression stands for
    (paths), noting a path where its value is used."""

    def __init__(self) -> None:
        self.found: Dict[Path, Found] = {}
        self.macros: Dict[str, nodes.Macro] = {}
        self.names: List[Dict[str, List[Path]]] = [{}]
        self.steps = 0

    # -- names

    def look(self, name: str) -> List[Path]:
        for scope in reversed(self.names):
            if name in scope:
                return scope[name]
        return [(name,)] if name in jj.ROOTS else []

    def give(self, name: str, paths: List[Path]) -> None:
        # ({% set %} in an if doesn't hide what the name was before)
        had = self.names[-1].get(name, [])
        self.names[-1][name] = had + [p for p in paths if p not in had]

    def bind(self, target: nodes.Node, paths: List[Path]) -> None:
        if isinstance(target, nodes.Name):
            self.give(target.name, paths)
        elif isinstance(target, nodes.NSRef):
            self.give(f"{target.name}.{target.attr}", paths)
        elif isinstance(target, (nodes.Tuple, nodes.List)):
            for t in target.items:
                self.bind(t, [])

    # -- a value used

    def use(self, paths: List[Path], kind: str = "",
            options: Sequence[Any] = ()) -> None:
        for p in paths:
            f = self.found.setdefault(p, Found(p))
            f.kind = f.kind or kind
            for o in options:
                if isinstance(o, str) and o and o not in f.options:
                    f.options.append(o)

    @staticmethod
    def under(paths: List[Path], key: str) -> List[Path]:
        return [p + (key,) for p in paths]

    # -- expressions

    def read(self, node: Optional[nodes.Node], kind: str = "",
             options: Sequence[Any] = ()) -> None:
        """An expression whose value is used here."""
        if node is not None:
            self.use(self.expr(node), kind, options)

    def expr(self, node: nodes.Node) -> List[Path]:
        self.steps += 1
        if self.steps > 20000:
            return []
        do = getattr(self, "on_" + type(node).__name__, None)
        if do is not None:
            return do(node)
        # (anything else makes a value of its own from what is in it)
        for child in node.iter_child_nodes():
            self.read(child)
        return []

    def on_Name(self, node: nodes.Name) -> List[Path]:
        return self.look(node.name)

    def on_Getattr(self, node: nodes.Getattr) -> List[Path]:
        if isinstance(node.node, nodes.Name):
            own = self.look(f"{node.node.name}.{node.attr}")
            if own:
                return own              # (a namespace's)
        return self.under(self.expr(node.node), node.attr)

    def on_Getitem(self, node: nodes.Getitem) -> List[Path]:
        on = self.expr(node.node)
        if isinstance(node.arg, nodes.Slice):
            for part in (node.arg.start, node.arg.stop, node.arg.step):
                self.read(part)
            return on                   # (some of the list: the list)
        if isinstance(node.arg, nodes.Const):
            key = node.arg.value
            return self.under(on, ITEM if isinstance(key, int)
                              else str(key))
        self.read(node.arg)
        return []                       # (a key that is worked out)

    def on_Call(self, node: nodes.Call) -> List[Path]:
        of = node.node
        args = list(node.args) + [k.value for k in node.kwargs]
        if isinstance(of, nodes.Name) and of.name in self.macros and \
                len(self.names) < 5:
            macro = self.macros[of.name]
            given = {a.name: self.expr(v)
                     for a, v in zip(macro.args, node.args)}
            given.update((k.key, self.expr(k.value)) for k in node.kwargs)
            self.names.append(given)
            self.body(macro.body)
            self.names.pop()
            return []
        if isinstance(of, nodes.Getattr):
            on = self.expr(of.node)
            if of.attr == "get" and args and isinstance(
                    args[0], nodes.Const) and isinstance(args[0].value, str):
                for a in args[1:]:
                    self.read(a)
                return self.under(on, args[0].value)
            if of.attr not in ("items", "keys", "values"):
                self.use(on)            # (a method: of a text, mostly)
        for a in args:
            self.read(a)
        return []

    def on_Filter(self, node: nodes.Filter) -> List[Path]:
        on = self.expr(node.node) if node.node is not None else []
        name, args = node.name, list(node.args)
        named = {k.key: k.value for k in node.kwargs}
        field = named.get("attribute")
        at = _FIELD_AT.get(name)
        if field is None and at is not None and len(args) > at:
            field = args[at]
        for a in args + list(named.values()):
            if a is not field:
                self.read(a)
        if name in _FIELD_AT and isinstance(field, nodes.Const) and \
                isinstance(field.value, str):
            inner = self.under(on, ITEM)
            for part in field.value.split("."):
                inner = self.under(inner, ITEM if part.isdigit() else part)
            options = [a.value for a in args[2:3]
                       if name in ("selectattr", "rejectattr")
                       and isinstance(a, nodes.Const)]
            self.use(inner, "number" if name == "sum" else "", options)
            if name == "map":
                # (a list of that field: its items are what is there)
                return [p[:-1] + (p[-1],) for p in inner]
            return on if name not in ("sum", "join", "groupby") else []
        if name == "attr" and args and isinstance(args[0], nodes.Const):
            return self.under(on, str(args[0].value))
        if name in _ITEMS_OF:
            return self.under(on, ITEM)
        kind = {"duration": "span", "clock": "clock", "round": "number",
                "int": "number", "float": "number", "pct": "number",
                "ordinal": "number", "plural": "number"}.get(name, "")
        if name in _KEEPS:
            if kind:
                self.use(on, kind)
            return on
        self.use(on, kind)
        return []

    def on_Compare(self, node: nodes.Compare) -> List[Path]:
        sides = [node.expr] + [o.expr for o in node.ops]
        said: List[Any] = []
        for s in sides:
            for c in ([s] if isinstance(s, nodes.Const) else s.items
                      if isinstance(s, (nodes.List, nodes.Tuple)) else []):
                if isinstance(c, nodes.Const):
                    said.append(c.value)
        kind = "number" if any(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            for v in said) else ""
        # ("benchy" in job.file: a part of it, not what it can be)
        part = any(o.op in ("in", "notin") and not isinstance(
            o.expr, (nodes.List, nodes.Tuple)) for o in node.ops)
        for s in sides:
            paths = self.expr(s)
            self.use(paths, kind, [] if part and not any(
                p[-1] in ("materials", "material") for p in paths) else said)
        return []

    def on_Test(self, node: nodes.Test) -> List[Path]:
        self.read(node.node, _TESTED_AS.get(node.name, ""))
        if node.name != jj.HOLD_TEST:
            for a in node.args:
                self.read(a)
        return []

    def on_CondExpr(self, node: nodes.CondExpr) -> List[Path]:
        self.read(node.test)
        return self.expr(node.expr1) + (
            self.expr(node.expr2) if node.expr2 is not None else [])

    def on_Or(self, node: nodes.Or) -> List[Path]:
        left, right = self.expr(node.left), self.expr(node.right)
        self.use(left)
        self.use(right)
        return left + right

    on_And = on_Or

    # -- statements

    def body(self, items: Sequence[nodes.Node]) -> None:
        for n in items:
            self.statement(n)

    def statement(self, node: nodes.Node) -> None:
        if isinstance(node, nodes.ExprStmt):
            return          # (a "for 3 minutes" again: engine._Parser)
        if isinstance(node, nodes.Output):
            for n in node.nodes:
                self.read(n)
        elif isinstance(node, nodes.If):
            self.read(node.test)
            for part in (node.body, node.elif_, node.else_):
                self.body(part)
        elif isinstance(node, nodes.For):
            each = self.under(self.expr(node.iter), ITEM)
            self.names.append({})
            self.bind(node.target, each)
            self.give("loop", [])
            self.read(node.test)
            self.body(node.body)
            self.names.pop()
            self.body(node.else_)
        elif isinstance(node, nodes.Assign):
            if isinstance(node.node, nodes.Call) and isinstance(
                    node.node.node, nodes.Name) and \
                    node.node.node.name == "namespace":
                for k in node.node.kwargs:
                    self.give(f"{getattr(node.target, 'name', '')}.{k.key}",
                              self.expr(k.value))
                return
            paths = self.expr(node.node)
            self.bind(node.target, paths)
            if getattr(node.target, "name", "") in _SETS:
                self.use(paths)
        elif isinstance(node, nodes.Macro):
            self.macros[node.name] = node
        elif isinstance(node, (nodes.With, nodes.Scope)):
            self.names.append({})
            for t, v in zip(getattr(node, "targets", ()),
                            getattr(node, "values", ())):
                self.bind(t, self.expr(v))
            self.body(node.body)
            self.names.pop()
        elif hasattr(node, "body"):
            for f in ("call", "filter"):
                n = getattr(node, f, None)
                if n is not None:
                    self.read(n)
            self.body(node.body)


def _own(path: Path) -> Optional[Path]:
    """A path as it is listed; None: it isn't."""
    if len(path) < 2 and path not in SAME:
        return None                     # (a whole family: printer, event)
    if len(path) > 1 and _same_every_time(path):
        return None
    if path[:2] == ("event", "time"):
        return ("event", "time")
    if path[:2] == ("job", "filaments") and path[2:3] == (ITEM,) and \
            len(path) == 3:
        return SAME[("job", "filaments")]
    if path[:2] in (("job", "queue"), ("job", "pauses")) and \
            len(path) == 3 and path[2] == ITEM:
        return path[:2] + (ITEM, "name" if path[1] == "queue" else "layer")
    if len(path) == 2 and path[0] == "job":
        if re.fullmatch(r"filament\d+", path[1]):
            return path + ("name",)
        if re.fullmatch(r"pause\d+", path[1]):
            return path + ("layer",)
    if path[-1] == ITEM and len(path) > 3 and path[:-1] in SAME:
        return SAME[path[:-1]]          # (a loop over the materials)
    return SAME.get(path, path)


def values(texts: Sequence[str]) -> List[Found]:
    """The values the templates use, in the order they first do. A text
    Jinja can't read has none (the preview says what's wrong with it)."""
    out: Dict[Path, Found] = {}
    for text in texts:
        try:
            tree = jj.ENV.parse(jj._tag_lines(text or ""))
        except (jinja2.TemplateSyntaxError, RecursionError, MemoryError,
                SyntaxError):
            continue
        reader = _Reader()
        try:
            reader.body(tree.body)
        except RecursionError:
            continue
        for path, f in reader.found.items():
            own = _own(path)
            if own is None:
                continue
            f.path = own
            had = out.setdefault(own, f)
            if had is not f:
                had.kind = had.kind or f.kind
                had.options += [o for o in f.options if o not in had.options]
    return list(out.values())


# ---- what each one is now --------------------------------------------------

def _under(box: Any, key: str) -> Any:
    """What a value has under a name, as a template reads it."""
    if isinstance(box, jj.View):
        got = box._child(key)
        return None if isinstance(got, jinja2.Undefined) else got
    if isinstance(box, dict):
        return box.get(key)
    if isinstance(box, tp.Calibrations):
        return getattr(box, key, None)
    return None


def _items(box: Any) -> List[Any]:
    if isinstance(box, jj.View):
        return list(box)
    return list(box) if isinstance(box, (list, tuple)) else []


def read(box: Any, path: Sequence[str]) -> Any:
    """The value at a path now (None: there is none). One through a list:
    what each item has, as a list; of a list inside a list, the first
    item's that has any."""
    for i, key in enumerate(path):
        if key == ITEM:
            items = _items(box)
            rest = path[i + 1:]
            if not rest:
                return [jj.raw(v) for v in items]
            each = [read(v, rest) for v in items]
            if ITEM in rest:
                return next((v for v in each if v), [])
            return each
        box = _under(box, key)
        if box is None:
            return None
    return jj.raw(box)


class Row:
    """A value as the window lists it."""
    __slots__ = ("id", "path", "kind", "many", "value", "options",
                 "whole")

    def __init__(self, path: Path, kind: str, many: bool, value: Any,
                 options: List[str], whole: bool) -> None:
        self.id = text_of(path)
        self.path = path
        self.kind = kind        # number, text, yes_no, span, clock,
        #                         toolhead, any (a number or a text), there
        self.many = many        # a list of them
        self.value = value
        self.options = options
        self.whole = whole      # (numbers without decimals)


def _kind_of(value: Any) -> str:
    if isinstance(value, bool):
        return "yes_no"
    if isinstance(value, tp.Duration):
        return "span"
    if isinstance(value, tp.Clock):
        return "clock"
    if isinstance(value, tp.ToolName):
        return "toolhead"
    if isinstance(value, (int, float)):
        return "number"
    return "text" if isinstance(value, str) else ""


def _guess(path: Path, clue: str, sample: Any) -> str:
    """The kind of a value that isn't there."""
    name = path[-1]
    for v in sample if isinstance(sample, list) else [sample]:
        if _kind_of(v):
            return _kind_of(v)
    if clue:
        return clue
    if name == "extruder":
        return "toolhead"
    if name == "waiting" and "repeat" not in path:
        return "yes_no"
    for names, kind in ((_NUMBERS, "number"), (_SPANS, "span"),
                        (_CLOCKS, "clock"), (_YES_NO, "yes_no")):
        if name in names:
            return kind
    return "any"


def rows(found: Sequence[Found], context: Dict[str, Any],
         sample: Optional[Dict[str, Any]] = None) -> List[Row]:
    """The values found, each as it is in this context. sample: event.*
    values the notification has only sometimes."""
    paths = [f.path for f in found]
    out: List[Row] = []
    for f in found:
        path, clue = f.path, f.kind
        value = read(context.get(path[0]), path[1:])
        if path[-1] == ITEM:
            # (the items themselves: the list)
            path = path[:-1]
        if any(r.path == path for r in out):
            continue
        deeper = any(p != path and p[:len(path)] == path
                     and p[len(path):] != (ITEM,) for p in paths)
        many = ITEM in path or isinstance(value, (list, tuple))
        of = next((v for v in value if v is not None), None) \
            if isinstance(value, (list, tuple)) else value
        if isinstance(of, dict) or isinstance(of, (list, tuple)):
            if deeper or ITEM in path:
                continue                # (what is in it is listed)
            kind, many = "there", False
        elif deeper and of is None:
            continue
        elif path[-2:] == ("event", "time") or path == ("event", "time"):
            kind = "clock"
        else:
            kind = _kind_of(of)
            if not kind:
                extra = read(sample, path[1:]) \
                    if sample and path[0] == "event" else None
                many = many or isinstance(extra, list)
                kind = _guess(path, clue, extra)
        options = list(CHOICES.get(text_of(path)) or f.options)
        if kind not in ("text", "any"):
            options = []
        numbers = [v for v in (value if isinstance(value, (list, tuple))
                               else [value]) if isinstance(v, (int, float))]
        out.append(Row(path, kind, many, value, options, bool(numbers) and
                       all(isinstance(v, int) for v in numbers)))
    return out[:MOST]


# ---- as text, there and back -----------------------------------------------

def _one(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, tp.Clock):
        return value.at.strftime("%Y-%m-%dT%H:%M")
    if isinstance(value, tp.Duration):
        s = int(value)
        return f"{s}s" if 0 < s < 60 else tp.format_duration(s)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return tp.fmt_value(value, "") if isinstance(value, (int, float)) \
        else str(value)


def _quoted(text: str) -> str:
    text = " ".join(text.split("\n"))
    return '"' + text.replace('"', '""') + '"' \
        if "," in text or '"' in text else text


def said(row: Row, value: Any) -> str:
    """A value as its box on the page has it (typed the same way)."""
    if row.kind == "there":
        return "yes" if value else "no"
    if row.many:
        # (what a value of one item reads as when it isn't there: nothing)
        items = [_quoted(_one(v)) for v in value or []]
        return ", ".join(items) if any(items) else ""
    return _one(value)


class Wrong(ValueError):
    """What was typed isn't such a value: the message says what is."""


_RX_SPAN = re.compile(
    r"(?:(\d{1,4})\s*d)?\s*(?:(\d{1,5})\s*h)?\s*(?:(\d{1,6})\s*m(?:in)?)?"
    r"\s*(?:(\d{1,7})\s*s)?", re.I)
_RX_LIST = re.compile(r'\s*(?:"((?:[^"]|"")*)"|([^,]*?))\s*(?:,|$)')


def _number(text: str, whole: bool = False) -> Any:
    try:
        n = float(text.replace(",", "."))
    except ValueError:
        raise Wrong(i18n.t("srv.conditions.number")) from None
    if not math.isfinite(n) or abs(n) > LARGEST:
        raise Wrong(i18n.t("srv.conditions.number"))
    # (a number without decimals stays one: "layer 5", not 5.0)
    return int(n) if n == int(n) and (
        whole or re.fullmatch(r"[-+]?\d+", text)) else n


def _span(text: str) -> tp.Duration:
    m = re.fullmatch(r"(\d{1,5}):([0-5]\d)", text)
    if m:
        return tp.Duration(int(m[1]) * 3600 + int(m[2]) * 60)
    if re.fullmatch(r"\d{1,6}", text):
        return tp.Duration(int(text) * 60)      # (minutes)
    m = _RX_SPAN.fullmatch(text)
    if not text or not m or not any(m.groups()):
        raise Wrong(i18n.t("srv.conditions.span"))
    d, h, mins, s = (int(x or 0) for x in m.groups())
    return tp.Duration(((d * 24 + h) * 60 + mins) * 60 + s)


def moment(text: str, zone: Optional[datetime.tzinfo]) -> datetime.datetime:
    """A date and time as the page's box has it, in the time zone."""
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)[T ](\d\d):(\d\d)(?::\d\d)?",
                     text)
    try:
        if not m or not 2000 <= int(m[1]) <= 2100:
            raise ValueError
        at = datetime.datetime(*(int(x) for x in m.groups()))
        return at.replace(tzinfo=zone) if zone else at
    except ValueError:
        raise Wrong(i18n.t("srv.conditions.clock")) from None


class Values:
    """What the user set, for one render: put over copies of what a
    template reads. `errors`: what couldn't be taken, by id."""

    def __init__(self, listed: Sequence[Row], given: Dict[str, Any],
                 zone: Optional[datetime.tzinfo],
                 sample: Optional[Dict[str, Any]] = None) -> None:
        self.rows = {r.id: r for r in listed}
        self.sample = sample or {}
        self.errors: Dict[str, str] = {}
        self.at: Optional[float] = None         # the render's clock
        self.set: Dict[Path, Any] = {}
        self._zone = zone
        # (the date and time first: the others' "+1d" goes by it)
        for ident in sorted(given, key=lambda i: i != CLOCK):
            row, text = self.rows.get(ident), given[ident]
            if row is None:
                continue            # (not in the notification any more)
            try:
                value = self._parse(row, text)
            except Wrong as e:
                self.errors[ident] = str(e)
                continue
            if ident != CLOCK:
                self.set[row.path] = value
            elif value is not None:
                self.at = value.at.timestamp()
        self._sizes: Dict[Path, int] = {}
        for path, value in self.set.items():
            if ITEM in path:
                at = len(path) - path[::-1].index(ITEM)
                self._sizes[path[:at]] = max(
                    self._sizes.get(path[:at], 0), len(value or []))

    def __bool__(self) -> bool:
        return bool(self.set) or self.at is not None

    # -- what was typed

    def _parse(self, row: Row, text: Optional[str]) -> Any:
        if row.many:
            if not (text or "").strip():
                return []
            parts, at = [], 0
            text = str(text)
            while at < len(text):
                m = _RX_LIST.match(text, at)
                if m is None or m.end() == at:
                    raise Wrong(i18n.t("srv.conditions.list"))
                parts.append(m[1].replace('""', '"') if m[1] is not None
                             else m[2])
                at = m.end()
            if len(parts) > ITEMS:
                raise Wrong(i18n.t("srv.conditions.many", max=ITEMS))
            return [self._item(row, p) for p in parts]
        return self._item(row, text)

    def _item(self, row: Row, text: Optional[str]) -> Any:
        text = "" if text is None else text
        if row.kind != "text":
            text = text.strip()
        if not text:
            return None             # (the value isn't there)
        if row.kind == "number":
            return _number(text, row.whole)
        if row.kind == "span":
            return _span(text)
        if row.kind == "clock":
            at = moment(text, self._zone)
            now = datetime.datetime.fromtimestamp(self.at, self._zone) \
                if self.at is not None else datetime.datetime.now(self._zone)
            return tp.Clock(at, (at.date() - now.date()).days)
        if row.kind in ("yes_no", "there"):
            if text.lower() not in ("yes", "no"):
                raise Wrong(i18n.t("srv.conditions.yes_no"))
            return text.lower() == "yes"
        if row.kind == "toolhead":
            m = re.fullmatch(r"extruder(\d{0,3})", text)
            return tp.ToolName(text, int(m[1] or 0) + 1) if m else text
        if row.kind == "any" and re.fullmatch(r"[-+]?\d+(\.\d+)?", text):
            return _number(text)
        return text

    # -- put in place

    def _put(self, box: Any, path: Path, value: Any, here: Path) -> None:
        """value at `path` inside `box` (its own copy); here: where the
        box is itself."""
        key, rest = path[0], path[1:]
        full = here + (key,)
        if key == ITEM or not isinstance(box, dict):
            return
        if not rest:
            row = self.rows.get(text_of(full))
            if row is not None and row.kind == "there":
                if value and not box.get(key):
                    box[key] = _copied(read(self.sample, full[1:])
                                       or {"set": True})
                elif not value:
                    box.pop(key, None)
            elif value is None:
                box.pop(key, None)
            else:
                box[key] = value
            return
        if rest[0] == ITEM:
            items = box.get(key)
            box[key] = self._column(
                items if isinstance(items, list) else [], rest[1:], value,
                full + (ITEM,))
            return
        if not isinstance(box.get(key), dict):
            if value is None:
                return
            other = read(self.sample, full[1:])
            box[key] = _copied(other) if isinstance(other, dict) else {}
        self._put(box[key], rest, value, full)

    def _column(self, items: List[Any], field: Path, value: Any,
                here: Path) -> List[Any]:
        """One field of each item of a list. As many items as the longest
        list set for it has: new ones are like the ones before."""
        if ITEM not in field:
            n = self._sizes.get(here, 0)
            had = items or [{}]
            items = [items[i] if i < len(items) else _copied(
                had[i % len(had)]) for i in range(n)]
        for i, item in enumerate(items):
            if ITEM in field:
                self._put(item, field, value, here)     # (each one's list)
            elif i < len(value):
                self._put(item, field, value[i], here)
        return items

    def over(self, root: str, box: Any) -> Any:
        """A family of values that is a dict (printer, event, machine...)
        with what was set, as a copy."""
        mine = {p: v for p, v in self.set.items() if p[0] == root}
        if not mine or not isinstance(box, dict):
            return box
        out = _copied(box)
        for path, value in sorted(mine.items(), key=lambda x: _depth(x[0])):
            self._put(out, path[1:], value, (root,))
        # Something whose values were all taken away is itself not there
        for path in {p[:i] for p in mine for i in range(2, len(p))}:
            if ITEM in path:
                continue
            inside = [r.path for r in self.rows.values()
                      if r.path[:len(path)] == path]
            if all(read(out, p[1:]) in (None, []) for p in inside):
                box = read(out, path[1:-1]) if len(path) > 2 else out
                if isinstance(box, dict):
                    box.pop(path[-1], None)
        return out

    def job(self, base: Dict[str, Any]) -> Dict[str, Any]:
        """The print job's own data (component._job_live) with what was
        set in its lists and times; the rest is answered by look()."""
        base = _copied({k: v() if callable(v) else v
                        for k, v in base.items()})
        for path, value in self.set.items():
            if path[0] != "job":
                continue
            at = path[1:]
            if at == ("time", "remaining"):
                at += ("default",)
            if at[:2] == ("filaments", ITEM):
                base["filaments"] = self._filaments(
                    base.get("filaments") or [], at[2:], value, path[:3])
                continue
            if at[:2] in (("queue", ITEM), ("pauses", ITEM)):
                part = base.get(at[0]) or {}
                part["items"] = items = self._column(
                    part.get("items") or [], at[2:], value, path[:3])
                part["remaining" if at[0] == "queue" else "count"] = \
                    len(items)
                base[at[0]] = part
            elif at[:1] == ("preprint",):
                self._calibrations(base, at[1:], value)
            else:
                self._put(base, at, value, ("job",))
        return base

    def _filaments(self, items: List[Dict[str, Any]], field: Path,
                   value: Any, here: Path) -> List[Dict[str, Any]]:
        """The print job's filaments: those it prints with; one more has
        the next number."""
        used = [f for f in items if f.get("used", True)]
        out = self._column(used, field, value, here)
        top = max([int(f.get("index") or 0) for f in used] or [-1])
        for i, f in enumerate(out[len(used):], 1):
            f.update(index=top + i, used=True)
        return out

    @staticmethod
    def _calibrations(base: Dict[str, Any], at: Path, value: Any) -> None:
        old = base.get("preprint")
        each = _copied(getattr(old, "_each", None) or {})
        names = list(old or [])
        if len(at) == 2:
            each.setdefault(at[0], {"enabled": False, "time": None,
                                    "toolheads": None})[at[1]] = value
        elif not at:
            names = list(value or [])
        base["preprint"] = tp.Calibrations(names, each)

    def look(self, root: str, path: Sequence[str]) -> Tuple[bool, Any]:
        """(whether this very value was set, what to)."""
        full = (root,) + tuple(path)
        full = _own(full) or full
        if full in self.set:
            return True, self.set[full]
        return False, None

    def view(self, root: str, view: jj.View) -> jj.View:
        """A family of values that are looked up when they're read (job,
        extruders, pushraker) with what was set."""
        if not any(p[0] == root for p in self.set):
            return view

        def look(path: List[str]) -> Any:
            there, value = self.look(root, path)
            return value if there else view._look(path)

        def branch(path: List[str]) -> bool:
            n = len(path) + 1
            return view._branch(path) or any(
                len(p) > n and p[:n] == (root,) + tuple(path)
                for p in self.set)

        def items(path: List[str]) -> Optional[list]:
            got = view._items(path)
            here = (root,) + tuple(path) + (ITEM,)
            if root == "job" or got is None:
                return got              # (job(): in its data already)
            for p, value in self.set.items():
                if p[:len(here)] == here:
                    got = self._column(_copied(list(got)), p[len(here):],
                                       value, here)
            return got
        return jj.View(look, branch, items, [], root)

    def holds(self) -> "Passed":
        return Passed()


class Passed:
    """A When's "for 3 minutes" under values the user set: passed as soon
    as its condition is true (engine.HoldsLook otherwise)."""

    def __init__(self) -> None:
        self.since: Dict[int, float] = {}

    def held(self, index: int, true: bool, seconds: float) -> bool:
        if true:
            self.since[index] = -math.inf
        return true


def _depth(path: Path) -> Tuple[int, int]:
    """Outer lists before what is inside them."""
    return path.count(ITEM), len(path)


def _copied(value: Any) -> Any:
    """Its own dicts and lists; what they hold never changes."""
    if isinstance(value, tp.Calibrations):
        return tp.Calibrations(list(value), _copied(value._each))
    if isinstance(value, dict):
        return {k: _copied(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_copied(v) for v in value]
    return value


# ---- on the page -----------------------------------------------------------

UNITS = {
    "temperature": "°C", "target": "°C", "nozzle_temperature": "°C",
    "bed_temperature": "°C", "heater_temperature": "°C", "grams": "g",
    "grams_left": "g", "grams_full": "g", "grams_needed": "g",
    "also_needed": "g", "total_grams": "g", "filament_grams": "g",
    "meters": "m", "progress": "%", "humidity": "%", "percent_left": "%",
    "seconds": "s", "nozzle_diameter": "mm", "size_mb": "MB",
    "printed": "h", "every": "h", "z": "mm"}
MATERIALS = ("PLA", "PETG", "TPU", "ABS", "ASA", "PA", "PC", "PVA")


def label(path: Path) -> str:
    """A value's name in words, from the names the Objects list has."""
    if path == ("event", "time"):
        return i18n.t("srv.conditions.time")
    if path == ("job", "state"):
        return i18n.t("srv.conditions.state")
    words: List[str] = []
    for p in path[1:]:
        if p == ITEM:
            words[-1:] = [w if w.endswith(":") else w + ":"
                          for w in words[-1:]]
            continue
        m = re.fullmatch(r"\w+ (.+)", p)        # ("temperature_sensor x")
        words += re.sub(r"(?<=[a-z])(\d+)$", r" \1",
                        (m[1] if m else p).replace("_", " ")).split()
    if path[0] == "pushraker":
        words.insert(0, "pushraker")
    if path[1:] == ("time", "eta"):
        del words[0]
    if path[1:3] in (("pauses", "next"), ("queue", "next")):
        # (next pause: ETA)
        words[:2] = ["next", path[1][:5] + ":"]
    if path[:2] == ("extruders", "current"):
        words[0:1] = ["toolhead"]
    said_ = " ".join({"eta": "ETA", "mmu": "MMU", "id": "ID",
                      "url": "URL", "rpm": "RPM"}.get(w, w) for w in words)
    return said_[:1].upper() + said_[1:]


def listed(before: Sequence[Row], what: Values, now: Dict[str, Any],
           toolheads: Sequence[Tuple[str, str]] = (),
           about: Callable[[str], str] = lambda path: ""
           ) -> List[Dict[str, Any]]:
    """The rows for the page: each value, as it is and as it is in the
    preview. now: the context of the preview's render. toolheads: each
    one's name in Klipper, and as the printer's owner knows it. about:
    what a value is, for its ?."""
    out = []
    for r in before:
        name = r.path[-1]
        options = list(r.options)
        if name in ("material", "materials"):
            options += [m for m in MATERIALS if m not in options]
        row: Dict[str, Any] = {
            "id": r.id, "name": label(r.path), "about": about(r.id), "kind": r.kind,
            "many": r.many, "actual": said(r, r.value),
            "value": said(r, read(now.get(r.path[0]), r.path[1:])),
            "changed": r.path in what.set
            or r.id == CLOCK and what.at is not None}
        if r.kind in ("number", "any") and name in UNITS:
            row["unit"] = UNITS[name]
        if r.kind == "toolhead" and toolheads:
            row["choices"] = [list(t) for t in toolheads]
        elif r.id in CHOICES:
            row["choices"] = options
        elif options:
            if not r.many and row["actual"] and \
                    row["actual"] not in options:
                options.insert(0, row["actual"])
            row["options"] = options[:20]
        if r.id in what.errors:
            row["error"] = what.errors[r.id]
        out.append(row)
    return out


def used(given_: Dict[str, Any], texts: Sequence[str]) -> Dict[str, Any]:
    """The values set that the texts still use (all of them where a text
    can't be read: nothing is lost by a mistake in it)."""
    if not given_:
        return {}
    for text in texts:
        try:
            jj.compile_template(text or "")
        except jj.TemplateError:
            return dict(given_)
    paths = [f.path for f in values(texts)]
    ids = {text_of(p) for p in paths} | {
        text_of(p[:-1]) for p in paths if p[-1] == ITEM}
    return {k: v for k, v in given_.items() if k in ids}


def given(value: Any) -> Dict[str, Optional[str]]:
    """The page's {id: text} checked: how many, how long, texts only.
    Raises ValueError."""
    if value in (None, "", {}):
        return {}
    if not isinstance(value, dict) or len(value) > MOST:
        raise ValueError(i18n.t("srv.set.invalid_request"))
    out: Dict[str, Optional[str]] = {}
    for k, v in value.items():
        if not isinstance(k, str) or len(k) > 200 or \
                not isinstance(v, (str, type(None))):
            raise ValueError(i18n.t("srv.set.invalid_request"))
        if v is not None and len(v) > LONGEST:
            raise ValueError(i18n.t("srv.conditions.long", max=LONGEST))
        out[k] = None if v is None else "".join(
            c for c in v if c == "\n" or c.isprintable())
    return out
