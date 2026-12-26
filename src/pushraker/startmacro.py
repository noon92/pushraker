# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Which calibrations a print on a Klipper printer will certainly run, told
before it runs them: for Print started's "Pre-print calibrations selected".

Read: the G-code at the top of the job's file (its start macro with this
print's temperatures), and the macros as Klipper loaded them (configfile's
"config"). The macros are followed as Klipper runs them, line by line,
without running anything: what isn't known stands for "could be anything"
(UNKNOWN), and a condition that hangs on it is followed both ways. A
calibration is listed only when it comes whichever way it goes. So a mesh
behind "if the bed is hot" isn't listed, one behind MESH=1 in the file's own
start line is, and one that both a condition's sides run is.

A list with something false in it is worse than none:
- What a macro variable is worth is only believed when nothing this print
  runs can change it (or the change itself was followed): when Pushraker
  asks, the start macro may be running already.
- A command nobody here knows does nothing that is listed: Creality's K1
  has one that measures the bed only when the last mesh is off.
- Homing isn't a calibration, nor what a G28 macro does along the way.
- Anything not understood (a template too long, a Jinja block Klipper's
  macros hardly use) lists nothing from there.
"""

from __future__ import annotations

import re
from typing import (Any, Callable, Collection, Dict, Iterable, List, Optional,
                    Sequence, Set, Tuple)

import jinja2
from jinja2 import nodes

from .preprint import BED_MESH, GANTRY, Z_TILT

# Klipper's own commands, and the object the printer has when it knows them
COMMANDS = {"BED_MESH_CALIBRATE": (BED_MESH, "bed_mesh"),
            "Z_TILT_ADJUST": (Z_TILT, "z_tilt"),
            "QUAD_GANTRY_LEVEL": (GANTRY, "quad_gantry_level")}
HOMING = ("G28",)
# A way that ends the print (no filament, say) is no way this print goes
OVER = "\0over"
ENDS = ("CANCEL_PRINT", "M112")
# Klipper's own commands that leave the bed mesh as it is; any other one can
# load a mesh
RX_STOCK = re.compile(
    r"[GMT]\d+(\.\d+)?|SET_\w+|SAVE_VARIABLE|UPDATE_DELAYED_GCODE|RESPOND"
    r"|TEMPERATURE_WAIT|(SAVE|RESTORE)_GCODE_STATE|CLEAR_PAUSE"
    r"|EXCLUDE_OBJECT\w*|ACTIVATE_EXTRUDER|SYNC_EXTRUDER_MOTION|STATUS")
MAX_STEPS = 40000       # nodes looked at, for one print
MAX_DEPTH = 12          # macros within macros
MAX_LOOP = 100
MAX_TEXT = 4000         # a value built up in a macro
MAX_NUMBER = 10 ** 15
# The start G-code: this much of the file, this many commands of it
HEAD_BYTES = 2 * 1024 * 1024
HEAD_LINES = 400

RX_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
RX_LAYER = re.compile(rb"^;[ \t]*(?:LAYER_CHANGE\b|LAYER:|CHANGE_LAYER\b"
                      rb"|BEFORE_LAYER_CHANGE\b|AFTER_LAYER_CHANGE\b"
                      rb"|layer \d)", re.I)
RX_PARAM = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
                      r"(\"[^\"]*\"|'[^']*'|[^\s;#]*)")
RX_LETTER = re.compile(r"([A-Za-z])([^\s;]*)")
RX_SET = re.compile(r"\b(SET_GCODE_VARIABLE|SAVE_VARIABLE|SET_PIN"
                    r"|BED_MESH_PROFILE|BED_MESH_CLEAR)\b([^\n]*)", re.I)
LATER = "UPDATE_DELAYED_GCODE"
HOLE = "\0"             # where something unknown stands in a line


class _Unknown:
    def __repr__(self) -> str:
        return "UNKNOWN"


UNKNOWN: Any = _Unknown()


class Lost(Exception):
    """Something here can't be followed."""


class Spent(Exception):
    """Too much to look at while a print starts."""


class _Either:
    """What a template gives where a condition isn't known: one of these."""
    __slots__ = ("ways",)

    def __init__(self, ways: List[List[Any]]) -> None:
        self.ways = ways


class _Namespace:
    def __init__(self, values: Dict[str, Any]) -> None:
        self.values = values


class _Printer:
    pass


class _Object:
    def __init__(self, name: str) -> None:
        self.name = name


class _Sections:
    """printer.configfile.settings and .config"""

    def __init__(self, raw: bool) -> None:
        self.raw = raw


class _Section:
    def __init__(self, options: Dict[str, Any], raw: bool) -> None:
        self.options, self.raw = options, raw


class _Params(dict):  # type: ignore[type-arg]
    """A macro's parameters; `open`: there can be more than these."""
    open = False


# The macro language, as Klipper sets it up (extras/gcode_macro.py)
_ENV = jinja2.Environment(
    "{%", "%}", "{", "}", extensions=["jinja2.ext.do",
                                      "jinja2.ext.loopcontrols"])
_FILTERS = frozenset((
    "abs", "capitalize", "count", "d", "default", "first", "float", "int",
    "join", "last", "length", "list", "lower", "max", "min", "replace",
    "round", "sort", "string", "sum", "title", "trim", "unique", "upper"))
_TESTS = frozenset((
    "boolean", "defined", "divisibleby", "eq", "equalto", "even", "false",
    "float", "ge", "greaterthan", "gt", "in", "integer", "iterable", "le",
    "lessthan", "lower", "lt", "mapping", "ne", "none", "number", "odd",
    "sequence", "string", "true", "undefined", "upper", "==", "!=", ">",
    ">=", "<", "<="))
_METHODS = {str: frozenset(("lower", "upper", "strip", "lstrip", "rstrip",
                            "split", "startswith", "endswith", "replace",
                            "title", "capitalize", "find", "count",
                            "isdigit")),
            dict: frozenset(("get", "keys", "values", "items")),
            _Params: frozenset(("get", "keys", "values", "items"))}


def _has_unknown(value: Any, depth: int = 0) -> bool:
    if value is UNKNOWN or isinstance(
            value, (_Printer, _Object, _Sections, _Section, _Namespace)):
        return True
    if isinstance(value, _Params) and value.open:
        return True
    if depth > 6:
        return True
    if isinstance(value, dict):
        return any(_has_unknown(v, depth + 1) for v in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_has_unknown(v, depth + 1) for v in value)
    return False


def _same(a: Any, b: Any) -> bool:
    if a is b:
        return True
    if _has_unknown(a) or _has_unknown(b) or type(a) is not type(b):
        return False
    if isinstance(a, jinja2.Undefined):
        return True
    try:
        return bool(a == b)
    except Exception:
        return False


def _literal(text: Any) -> Any:
    """A variable_x or VALUE= as Klipper reads it."""
    import ast
    try:
        return ast.literal_eval(str(text).strip())
    except Exception:
        return UNKNOWN


class State:
    """What is known of the printer's changing values: macro variables,
    saved variables, pins used as switches, the saved meshes. {object:
    {name: value}}; not there: unknown."""

    def __init__(self, values: Optional[Dict[str, Dict[str, Any]]] = None
                 ) -> None:
        self.values = values or {}

    def copy(self) -> "State":
        return State({o: dict(v) for o, v in self.values.items()})

    def get(self, obj: str, name: str) -> Any:
        return self.values.get(obj, {}).get(name, UNKNOWN)

    def forget(self) -> None:
        self.values = {}

    def change(self, obj: Optional[str], name: Optional[str],
               value: Any = UNKNOWN) -> None:
        """None: which one isn't known, so any of them; HOLE at its end:
        any that begins like it."""
        def meant(which: Optional[str], one: str) -> bool:
            return which is None or one == which or \
                which.endswith(HOLE) and one.startswith(which[:-1])
        if value is not UNKNOWN and obj and name and \
                not (obj + name).count(HOLE):
            self.values.setdefault(obj, {})[name] = value
            return
        for o, have in self.values.items():
            if meant(obj, o):
                for k in [k for k in have if meant(name, k)]:
                    del have[k]

    def meet(self, others: Sequence["State"]) -> None:
        """Only what is so whichever way it went."""
        first, rest = others[0], others[1:]
        self.values = {
            o: {k: v for k, v in kept.items()
                if all(_same(v, s.get(o, k)) for s in rest)}
            for o, kept in first.values.items()}


SAVED = "save_variables"
Change = Tuple[Optional[str], Optional[str]]


def _changes(text: str) -> Set[Change]:
    """The variables a text's commands set, (object, name); None for one
    that isn't said, a HOLE for the part that is worked out as it runs."""
    out: Set[Change] = set()
    for m in RX_SET.finditer(text):
        p = {k.upper(): v.strip("\"'") for k, v in
             RX_PARAM.findall(m.group(2))}

        def said(key: str) -> Optional[str]:
            v = p.get(key)
            return re.sub(r"[{\0].*", HOLE, v) if v else None
        name = said("VARIABLE")
        command = m.group(1).upper()
        if command == "SAVE_VARIABLE":
            out.add((SAVED, name))
        elif command == "SET_PIN":
            pin = said("PIN")
            out.add((None if pin is None else "output_pin " + pin, "value"))
        elif command.startswith("BED_MESH_"):
            out.add(("bed_mesh", "profile_name"))
            if command == "BED_MESH_PROFILE" and (
                    not p or set(p) - {"LOAD"}):
                out.add(("bed_mesh", "profiles"))
        else:
            macro = said("MACRO")
            out.add((None if macro is None else "gcode_macro " + macro,
                     name))
    return out


class _Macro:
    __slots__ = ("section", "text", "variables", "words", "changes")

    def __init__(self, section: str, text: str, variables: Set[str],
                 words: Set[str], changes: Set[Change]) -> None:
        self.section, self.text = section, text
        self.variables = variables
        self.words, self.changes = words, changes


class Macros:
    """The printer's macros, as far as they matter here."""

    def __init__(self, config: Dict[str, Any], objects: Collection[str],
                 commands: Optional[Dict[str, str]] = None) -> None:
        """`config`: configfile's "config", every section as written.
        `commands`: the maker's own calibration commands (upper case) and
        what each one is (Printer.preprint_commands)."""
        self.objects = set(objects)
        self.sections = {str(k).lower() for k in config}
        # (a homing of the owner's own can load one too)
        home = "\n".join(
            str(v.get("gcode") or "") for k, v in config.items()
            if str(k).lower() == "homing_override" and isinstance(v, dict))
        self.homes = "BED_MESH" in home.upper()
        self._ends = {c: name for c, (name, obj) in COMMANDS.items()
                      if obj in self.objects}
        self._ends.update({c.upper(): n for c, n in (commands or {}).items()})
        # Which macro each command is: as Klipper registers them. Those
        # that take over a command (rename_existing) come last, each
        # moving what the command was to its new name
        self._is: Dict[str, Tuple[str, str]] = {}
        macros: Dict[str, _Macro] = {}
        renames: List[Tuple[str, str, str]] = []
        names = {self._name(k) for k in config if self._name(k)}
        names |= {str(k).split()[1].upper() for k in config
                  if str(k).lower().startswith("delayed_gcode ")
                  and len(str(k).split()) == 2}
        for key, options in config.items():
            options = options if isinstance(options, dict) else {}
            name = self._name(key)
            late = str(key).lower().startswith("delayed_gcode ")
            if not name and not (late and len(str(key).split()) == 2):
                continue
            text = str(options.get("gcode") or "")
            words = {w.upper() for w in RX_WORD.findall(text)}
            macros[str(key)] = _Macro(
                str(key), text,
                {str(o)[9:].lower() for o in options
                 if str(o).lower().startswith("variable_")},
                {w for w in words if w in names or w in self._ends
                 or w in HOMING}, _changes(text))
            if late:
                self._is.setdefault(
                    "\0" + str(key).split()[1].upper(), ("macro", str(key)))
                continue
            was = str(options.get("rename_existing") or "").strip().upper()
            if was:
                renames.append((name, was, str(key)))
            else:
                self._is[name] = ("macro", str(key))
        for name, was, key in renames:
            self._is[was] = self._is.get(name, ("command", name))
            self._is[name] = ("macro", key)
            for m in macros.values():
                if re.search(rf"\b{re.escape(was)}\b", m.text, re.I):
                    m.words.add(was)
        # Those that lead to a calibration keep their text; of the others
        # only what they change
        keep: Set[str] = set()
        for key in macros:
            if any(self._what(w)[0] == "command" and
                   self._what(w)[1] in self._ends
                   for w in self._reach(macros, macros[key].words)):
                keep.add(key)
        for key, m in macros.items():
            if key not in keep:
                m.text = ""
        self._macros, self._keep = macros, keep
        # What homing changes besides: the owner's own homing sets
        # variables and runs macros like any other G-code
        self._home: Set[Change] = _changes(home) | self._changed_by(
            w.upper() for w in RX_WORD.findall(home))
        # The configuration's sections those read
        texts = " ".join(macros[k].text for k in keep).lower()
        self.config: Dict[str, Dict[str, Any]] = {
            str(k): dict(v) for k, v in config.items()
            if isinstance(v, dict) and "configfile" in texts
            and not str(k).lower().startswith(("gcode_macro ",
                                               "delayed_gcode "))
            and str(k).lower() in texts}
        # What to ask for as a print starts
        self.needs: Dict[str, Any] = {
            key: sorted(m.variables) for key, m in macros.items()
            if m.variables and key.split(None, 1)[1].lower() in texts}
        if SAVED in texts and SAVED in self.objects:
            self.needs[SAVED] = ["variables"]
        for obj in ("z_tilt", "quad_gantry_level"):
            if obj in self.objects and obj in texts:
                self.needs[obj] = ["applied"]
        for obj in self.objects:
            if obj.lower().startswith("output_pin ") and \
                    obj.split(None, 1)[1].lower() in texts:
                self.needs[obj] = ["value"]
        mesh = [f for f in ("profiles", "profile_name") if f in texts]
        if "bed_mesh" in self.objects and mesh:
            self.needs["bed_mesh"] = mesh
        # What runs by itself, over and over, can change something any time
        self._always: Set[Change] = set()
        for key, m in macros.items():
            options = config.get(key) or {}
            if key.lower().startswith("delayed_gcode ") and str(
                    options.get("initial_duration") or "0").strip(
                        "0. ") and LATER in str(
                            options.get("gcode") or "").upper():
                self._always |= self._changed_by(m.words) | m.changes

    @staticmethod
    def _name(key: Any) -> str:
        words = str(key).split()
        return words[1].upper() if len(words) == 2 and \
            words[0].lower() == "gcode_macro" else ""

    def _what(self, command: str) -> Tuple[str, str]:
        return self._is.get(command, ("command", command))

    def _reach(self, macros: Dict[str, _Macro], words: Iterable[str]
               ) -> Set[str]:
        """Every command these can come to, through every macro named."""
        seen: Set[str] = set()
        todo = list(words)
        while todo:
            w = todo.pop()
            if w in seen:
                continue
            seen.add(w)
            for name in (w, "\0" + w):
                kind, key = self._what(name)
                if kind == "macro" and key in macros:
                    todo += macros[key].words
        return seen

    def _changed_by(self, words: Iterable[str]) -> Set[Change]:
        out: Set[Change] = set()
        for w in self._reach(self._macros, words):
            for name in (w, "\0" + w):
                kind, key = self._what(name)
                if kind == "macro" and key in self._macros:
                    out |= self._macros[key].changes
                elif key in HOMING:
                    out |= getattr(self, "_home", set())
        return out

    def of_use(self) -> bool:
        """Whether a print can come to a calibration at all."""
        return bool(self._ends)

    def first(self, lines: Sequence[Tuple[int, str]]) -> Optional[int]:
        """Where in the file the first of these that is a macro stands."""
        return next((at for at, line in lines if self._what(
            re.split(r"[\s;]", line, maxsplit=1)[0].upper())[0]
            == "macro"), None)

    def ahead(self, start: str, status: Dict[str, Any],
              known: Optional[Dict[str, Dict[str, Any]]] = None,
              fresh: bool = False) -> List[str]:
        """The calibrations this start G-code certainly runs, in order.
        `status`: the objects in `needs` as they are now. `fresh`: none of
        its macros had begun then; else the start macro may be running
        already, and what it changes itself isn't believed. `known`: what
        the harness knows of them as they were when the print began."""
        words = {w.upper() for w in RX_WORD.findall(start)}
        state = State()
        for obj in self.needs:
            now = status.get(obj)
            if not isinstance(now, dict):
                continue
            if obj == SAVED:
                now = now.get("variables")
                if not isinstance(now, dict):
                    continue
            if obj in ("z_tilt", "quad_gantry_level"):
                # (levelled: until the motors go off, which the start
                # macro can do; not levelled: until it levels it)
                now = {"applied": False} \
                    if now.get("applied") is False else {}
            if obj == "bed_mesh":
                # (which ones there are, not what was measured)
                now = dict(now)
                if isinstance(now.get("profiles"), dict):
                    now["profiles"] = {str(k): {"": UNKNOWN}
                                       for k in now["profiles"]}
            state.values[obj] = {str(k): v for k, v in now.items()}
        for obj, name in self._always | (
                set() if fresh else
                self._changed_by(words) | _changes(start)):
            state.change(obj, name)
        for obj, values in (known or {}).items():
            for k, v in values.items():
                state.change(obj, k, v)
        try:
            found = _Run(self, state).text([start], state, 0)
            return [] if OVER in found else found
        except (Lost, Spent, RecursionError):
            return []


class _Run:
    def __init__(self, macros: Macros, state: State) -> None:
        self.m = macros
        self.steps = 0
        # Each macro's text is taken apart once, however often it runs
        self._trees: Dict[str, Optional[nodes.Template]] = {}

    # ---- G-code lines

    def text(self, stream: Sequence[Any], state: State, depth: int,
             open_end: bool = False) -> List[str]:
        """The calibrations these lines certainly run, in order. A stream:
        text, UNKNOWN and _Either, as a template gave it. `open_end`: its
        last line goes on after it."""
        found: List[str] = []

        def add(names: Iterable[str]) -> None:
            found.extend(n for n in names if n not in found)
        line = ""
        muddled = False     # (what comes before on this line isn't known)
        for i, item in enumerate(stream):
            if item is UNKNOWN:
                line += HOLE
                continue
            if isinstance(item, str):
                parts = item.split("\n")
                for part in parts[:-1]:
                    add(self.line(line + part, muddled, state, depth))
                    line, muddled = "", False
                line += parts[-1]
                continue
            tails = [self._tail(w) for w in item.ways]
            if muddled or line.strip():
                if not any(self._breaks(w) for w in item.ways):
                    # (part of a line: a parameter)
                    line += HOLE if line.strip() else ""
                    muddled = muddled or not line.strip()
                    continue
                # The line may end here, or go on
                add(self.line(line + HOLE, muddled, state, depth))
                state.forget()
                line, muddled = "", True
                continue
            goes_on = self._goes_on(stream[i + 1:], open_end)
            states, ways = [], []
            for w in item.ways:
                states.append(state.copy())
                ways.append(self.text(w, states[-1], depth, goes_on))
            on = [i for i, w in enumerate(ways) if OVER not in w] or \
                list(range(len(ways)))
            state.meet([states[i] for i in on])
            add(n for n in ways[on[0]]
                if all(n in ways[i] for i in on[1:]))
            line, muddled = "", any(tails)
        if line.strip() or muddled:
            if open_end:
                state.forget()
            else:
                add(self.line(line, muddled, state, depth))
        return found

    def _breaks(self, stream: Sequence[Any]) -> bool:
        return any("\n" in x if isinstance(x, str) else
                   isinstance(x, _Either) and any(map(self._breaks, x.ways))
                   for x in stream)

    def _tail(self, stream: Sequence[Any]) -> bool:
        """Whether something stands on its last line."""
        for x in reversed(stream):
            if x is UNKNOWN:
                return True
            if isinstance(x, str):
                last = x.rsplit("\n", 1)
                if last[-1].strip():
                    return True
                if len(last) > 1:
                    return False
            elif any(self._tail(w) for w in x.ways):
                return True
            elif self._breaks([x]):
                return False
        return False

    def _goes_on(self, rest: Sequence[Any], open_end: bool) -> bool:
        """Whether what follows is glued to the word before it."""
        for x in rest:
            if not isinstance(x, str):
                return True
            if x:
                return not (x[0].isspace() or x[0] == ";")
        return open_end

    def line(self, line: str, muddled: bool, state: State, depth: int
             ) -> List[str]:
        """One line of G-code."""
        self._step()
        text = line.split(";", 1)[0].strip()
        if muddled:
            if text or HOLE in line:
                state.forget()
            return []
        if not text or text.startswith("#"):
            return []
        word = re.split(r"\s", text, maxsplit=1)[0]
        if HOLE in word:
            # A command that is worked out: any
            state.forget()
            return []
        command, rest = word.upper(), text[len(word):]
        kind, key = self.m._what(command)
        if command in ENDS or key in ENDS:
            return [OVER]
        if kind == "macro":
            found = self.macro(key, command, rest, state, depth)
            return [] if command in HOMING else found
        if key in HOMING:
            if self.m.homes:
                state.change("bed_mesh", "profile_name")
            for obj, name in self.m._home:
                state.change(obj, name)
            return []
        if key in self.m._ends:
            name = self.m._ends[key]
            if name in (Z_TILT, GANTRY):
                state.change("z_tilt", None)
                state.change("quad_gantry_level", None)
            else:
                state.change("bed_mesh", None)
            return [name]
        if key == LATER:
            # (what it starts runs beside the rest, at some moment)
            p = {k.upper(): v for k, v in RX_PARAM.findall(rest)}
            which = p.get("ID", HOLE)
            if HOLE in which:
                state.forget()
            else:
                for obj, name in self.m._changed_by([which.upper()]):
                    state.change(obj, name)
        elif key == "BED_MESH_CLEAR":
            state.change("bed_mesh", "profile_name", "")
        elif RX_SET.match(key):
            for obj, what in _changes(text):
                value: Any = UNKNOWN
                p = {k.upper(): v for k, v in RX_PARAM.findall(rest)}
                if key in ("SET_GCODE_VARIABLE", "SAVE_VARIABLE") and \
                        obj and what and HOLE not in p.get("VALUE", HOLE):
                    raw = p["VALUE"]
                    value = _literal(
                        raw[1:-1] if raw[:1] in ("\"", "'") else raw)
                state.change(obj, what, value)
        elif not RX_STOCK.fullmatch(key):
            state.change("bed_mesh", "profile_name")
        return []

    # ---- macros

    def macro(self, key: str, command: str, rest: str, state: State,
              depth: int) -> List[str]:
        m = self.m._macros[key]
        if key not in self.m._keep:
            for obj, name in self.m._changed_by([command]) | m.changes:
                state.change(obj, name)
            return []
        if depth >= MAX_DEPTH:
            raise Lost(command)
        params = _Params()
        if re.fullmatch(r"[A-Z]\d+", command):      # (M109 S200)
            given = RX_LETTER.findall(rest)
        else:
            given = RX_PARAM.findall(rest)
        for k, v in given:
            if v[:1] in ("\"", "'") and v[-1:] == v[:1] and len(v) > 1:
                v = v[1:-1]
            params[k.upper()] = UNKNOWN if HOLE in v else v
        left = RX_PARAM.sub("", rest)
        # (something unknown on the line that is no parameter's value can
        # be parameters: not known which)
        params.open = HOLE in left
        scope: Dict[str, Any] = {
            "printer": _Printer(), "params": params,
            "rawparams": UNKNOWN if HOLE in rest else rest.strip()}
        section = m.section
        for v in m.variables:
            scope[v] = state.get(section, v)
        try:
            if key not in self._trees:
                self._trees[key] = None     # (one that can't be: once)
                self._trees[key] = _ENV.parse(m.text)
            tree = self._trees[key]
            if tree is None:
                raise Lost(command)
            out: List[Any] = []
            self.body(tree.body, scope, out, state)
        except (Lost, jinja2.TemplateError):
            # Not one that can be followed: it can do anything
            state.forget()
            return []
        return self.text(out, state, depth + 1)

    def _step(self) -> None:
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise Spent()

    # ---- the macro language

    def body(self, body: Sequence[nodes.Node], scope: Dict[str, Any],
             out: List[Any], state: State) -> None:
        for n in body:
            self._step()
            if isinstance(n, nodes.Output):
                for x in n.nodes:
                    if isinstance(x, nodes.TemplateData):
                        out.append(x.data)
                        continue
                    v = self.value(x, scope, state)
                    out.append(UNKNOWN if _has_unknown(v) else str(v))
            elif isinstance(n, nodes.If):
                self._if(n, [*n.elif_], scope, out, state)
            elif isinstance(n, nodes.For):
                self._for(n, scope, out, state)
            elif isinstance(n, nodes.Assign):
                self._assign(n.target, self.value(n.node, scope, state),
                             scope)
            elif isinstance(n, nodes.AssignBlock):
                self._assign(n.target, UNKNOWN, scope)
            elif isinstance(n, nodes.ExprStmt):
                self.value(n.node, scope, state)
            else:
                raise Lost(type(n).__name__)

    def _if(self, n: nodes.If, more: List[nodes.If], scope: Dict[str, Any],
            out: List[Any], state: State) -> None:
        test = self.truth(self.value(n.test, scope, state))

        def other(scope: Dict[str, Any], out: List[Any]) -> None:
            if more:
                nxt = nodes.If(more[0].test, more[0].body, [], n.else_)
                self._if(nxt, more[1:], scope, out, state)
            else:
                self.body(n.else_, scope, out, state)
        if test is True:
            self.body(n.body, scope, out, state)
        elif test is False:
            other(scope, out)
        else:
            a, b = _copied(scope), _copied(scope)
            one: List[Any] = []
            two: List[Any] = []
            self.body(n.body, a, one, state)
            other(b, two)
            _met(scope, a, b)
            out.append(_Either([one, two]))

    def _for(self, n: nodes.For, scope: Dict[str, Any], out: List[Any],
             state: State) -> None:
        if any(n.find_all((nodes.Break, nodes.Continue))) or n.recursive:
            raise Lost("break")
        over = self.value(n.iter, scope, state)
        if isinstance(over, dict) and not _has_unknown(over):
            over = list(over)
        if n.test is None and isinstance(over, (list, tuple, range, str)) \
                and len(over) <= MAX_LOOP:
            for x in over:
                inner = dict(scope)
                inner["loop"] = UNKNOWN
                self._assign(n.target, x, inner)
                self.body(n.body, inner, out, state)
            if not len(over):
                self.body(n.else_, scope, out, state)
            return
        # How often isn't known: what it sets isn't either
        def unsure(names: Dict[str, Any]) -> None:
            for ref in n.find_all(nodes.NSRef):
                ns = names.get(ref.name)
                if isinstance(ns, _Namespace):
                    ns.values[ref.attr] = UNKNOWN
        unsure(scope)
        inner = _copied(scope)
        inner["loop"] = UNKNOWN
        for name in n.find_all(nodes.Name):
            if name.ctx == "store":
                inner[name.name] = UNKNOWN
        once: List[Any] = []
        self.body(n.body, inner, once, state)
        unsure(scope)
        out.append(_Either([once, []]))
        if n.else_:
            rest: List[Any] = []
            self.body(n.else_, _copied(scope), rest, state)
            out.append(_Either([rest, []]))

    def _assign(self, target: nodes.Node, value: Any, scope: Dict[str, Any]
                ) -> None:
        if isinstance(target, nodes.Name):
            scope[target.name] = value
        elif isinstance(target, nodes.NSRef):
            ns = scope.get(target.name)
            if isinstance(ns, _Namespace):
                ns.values[target.attr] = value
        elif isinstance(target, nodes.Tuple):
            each: Sequence[Any] = value if isinstance(
                value, (list, tuple)) and len(value) == len(target.items) \
                else [UNKNOWN] * len(target.items)
            for t, v in zip(target.items, each):
                self._assign(t, v, scope)
        else:
            raise Lost("assignment")

    def truth(self, value: Any) -> Optional[bool]:
        """None: not known."""
        if isinstance(value, _Params) and (value or not value.open):
            return bool(value)
        if isinstance(value, (list, tuple, dict)) and \
                not isinstance(value, _Params):
            return bool(value)
        if _has_unknown(value):
            return None
        try:
            return bool(value)
        except Exception:
            return None

    def value(self, n: nodes.Node, scope: Dict[str, Any], state: State
              ) -> Any:
        self._step()
        try:
            v = self._value(n, scope, state)
        except (Lost, Spent):
            raise
        except Exception:
            # (Klipper would stop with an error here, or this isn't it)
            return UNKNOWN
        if isinstance(v, (str, list, tuple)) and len(v) > MAX_TEXT:
            return UNKNOWN
        if isinstance(v, int) and abs(v) > MAX_NUMBER:
            return UNKNOWN
        return v

    def _value(self, n: nodes.Node, scope: Dict[str, Any], state: State
               ) -> Any:
        def ev(x: nodes.Node) -> Any:
            return self.value(x, scope, state)
        if isinstance(n, nodes.Const):
            return n.value
        if isinstance(n, nodes.TemplateData):
            return n.data
        if isinstance(n, nodes.Name):
            if n.name in scope:
                return scope[n.name]
            if n.name in ("range", "namespace", "dict", "lipsum", "cycler",
                          "joiner") or n.name.startswith("action_"):
                return UNKNOWN
            return jinja2.Undefined(name=n.name)
        if isinstance(n, (nodes.List, nodes.Tuple)):
            items = [ev(x) for x in n.items]
            return items if isinstance(n, nodes.List) else tuple(items)
        if isinstance(n, nodes.Dict):
            return {ev(p.key): ev(p.value) for p in n.items}
        if isinstance(n, nodes.Getattr):
            return self._item(ev(n.node), n.attr, state)
        if isinstance(n, nodes.Getitem):
            if isinstance(n.arg, nodes.Slice):
                return UNKNOWN
            return self._item(ev(n.node), ev(n.arg), state)
        if isinstance(n, nodes.And):
            a, b = ev(n.left), ev(n.right)
            ta = self.truth(a)
            if ta is None:
                return False if self.truth(b) is False else UNKNOWN
            return b if ta else a
        if isinstance(n, nodes.Or):
            a, b = ev(n.left), ev(n.right)
            ta = self.truth(a)
            if ta is None:
                return True if self.truth(b) is True else UNKNOWN
            return a if ta else b
        if isinstance(n, nodes.Not):
            t = self.truth(ev(n.node))
            return UNKNOWN if t is None else not t
        if isinstance(n, nodes.CondExpr):
            t = self.truth(ev(n.test))
            a = ev(n.expr1)
            b = ev(n.expr2) if n.expr2 is not None else jinja2.Undefined()
            if t is None:
                return a if _same(a, b) else UNKNOWN
            return a if t else b
        if isinstance(n, nodes.Compare):
            return self._compare(n, ev)
        if isinstance(n, nodes.Concat):
            parts = [ev(x) for x in n.nodes]
            return UNKNOWN if any(map(_has_unknown, parts)) \
                else "".join(map(str, parts))
        if isinstance(n, nodes.BinExpr):
            a, b = ev(n.left), ev(n.right)
            return UNKNOWN if _has_unknown(a) or _has_unknown(b) \
                else _sum(type(n), a, b)
        if isinstance(n, (nodes.Neg, nodes.Pos)):
            a = ev(n.node)
            return UNKNOWN if _has_unknown(a) else \
                -a if isinstance(n, nodes.Neg) else +a
        if isinstance(n, nodes.Filter) and n.node is not None:
            return self._filter(n, ev)
        if isinstance(n, nodes.Test):
            return self._test(n, ev)
        if isinstance(n, nodes.Call):
            return self._call(n, scope, ev)
        return UNKNOWN

    def _compare(self, n: nodes.Compare, ev: Callable[[nodes.Node], Any]
                 ) -> Any:
        a, sure = ev(n.expr), True
        for op in n.ops:
            b = ev(op.expr)
            got = self._holds(op.op, a, b)
            if got is False:
                return False
            sure = sure and got is True
            a = b
        return True if sure else UNKNOWN

    def _holds(self, op: str, a: Any, b: Any) -> Optional[bool]:
        """None: not known."""
        if op in ("in", "notin"):
            got: Optional[bool] = None
            if _has_unknown(a):
                return None
            if isinstance(b, _Printer):
                got = self._object(a) is not None
            elif isinstance(b, _Sections):
                got = str(a) in self.m.config or \
                    (str(a).lower() in self.m.sections if not b.raw
                     or str(a) == str(a).lower() else None)
            elif isinstance(b, _Section):
                got = True if str(a).lower() in b.options else \
                    False if b.raw else None
            elif isinstance(b, dict):
                got = True if a in b else None \
                    if isinstance(b, _Params) and b.open else False
            elif isinstance(b, (list, tuple)):
                got = True if any(_same(a, x) or a == x for x in b
                                  if not _has_unknown(x)) else \
                    None if _has_unknown(b) else False
            elif isinstance(b, jinja2.Undefined):
                got = False
            elif not _has_unknown(b):
                got = a in b
            return got if got is None or op == "in" else not got
        nothing = (jinja2.Undefined, type(None))
        there = (_Object, _Section, _Sections, _Printer)
        if op in ("eq", "ne") and (
                isinstance(a, nothing) and isinstance(b, there) or
                isinstance(b, nothing) and isinstance(a, there)):
            # (printer["gcode_macro X"] != null: whether there is one)
            return op == "ne"
        if _has_unknown(a) or _has_unknown(b):
            return None
        return bool({"eq": lambda: a == b, "ne": lambda: a != b,
                     "lt": lambda: a < b, "lteq": lambda: a <= b,
                     "gt": lambda: a > b, "gteq": lambda: a >= b}[op]())

    def _object(self, name: Any) -> Optional[_Object]:
        name = str(name).strip()
        return _Object(name) if name in self.m.objects else None

    def _item(self, of: Any, key: Any, state: State) -> Any:
        if key is UNKNOWN or of is UNKNOWN:
            return UNKNOWN
        if isinstance(of, _Printer):
            return self._object(key) or jinja2.Undefined(name=str(key))
        if isinstance(of, _Object):
            if of.name == "configfile":
                return _Sections(key == "config") \
                    if key in ("settings", "config") else UNKNOWN
            if of.name == SAVED:
                if key != "variables":
                    return UNKNOWN
                return _Object("\0" + SAVED)
            if of.name == "\0" + SAVED:
                return state.get(SAVED, str(key))
            m = self.m._macros.get(of.name)
            if m is not None and str(key) not in m.variables:
                return jinja2.Undefined(name=str(key))
            return state.get(of.name, str(key))
        if isinstance(of, _Sections):
            for k, v in self.m.config.items():
                if str(key) == (k if of.raw else k.lower()):
                    return _Section({str(o).lower(): x
                                     for o, x in v.items()}, of.raw)
            return UNKNOWN if str(key).lower() in self.m.sections else \
                jinja2.Undefined(name=str(key))
        if isinstance(of, _Section):
            if str(key) not in of.options:
                return jinja2.Undefined(name=str(key)) if of.raw else UNKNOWN
            v = of.options[str(key)]
            if of.raw:
                return str(v)
            try:
                return float(v)     # (as a number or a list: not known)
            except (TypeError, ValueError):
                return UNKNOWN
        if isinstance(of, _Namespace):
            return of.values.get(str(key), jinja2.Undefined(name=str(key)))
        if isinstance(of, _Params) and of.open and key not in of:
            return UNKNOWN
        if isinstance(of, dict):
            return of[key] if key in of else jinja2.Undefined(name=str(key))
        if isinstance(of, (list, tuple, str)) and isinstance(key, int):
            return of[key]
        if isinstance(of, jinja2.Undefined):
            raise jinja2.UndefinedError(str(key))
        return UNKNOWN

    def _filter(self, n: nodes.Filter, ev: Callable[[nodes.Node], Any]
                ) -> Any:
        of = ev(n.node)
        args = [ev(a) for a in n.args]
        kw = {k.key: ev(k.value) for k in n.kwargs}
        if n.name in ("default", "d") and not _has_unknown(args) and \
                not _has_unknown(kw) and isinstance(
                    of, (_Params, _Object, _Section, _Sections)):
            return of
        if n.name not in _FILTERS or n.dyn_args or n.dyn_kwargs or \
                _has_unknown(of) or _has_unknown(kw):
            return UNKNOWN
        if n.name in ("default", "d"):
            # (what it would be is only needed when it is)
            unset = isinstance(of, jinja2.Undefined) or (
                bool((args[1:] or [kw.get("boolean")])[0]) and not of)
            return (args or [kw.get("default_value", "")])[0] \
                if unset else of
        if _has_unknown(args):
            return UNKNOWN
        got = _ENV.call_filter(n.name, of, args, kw)
        return got if isinstance(got, (str, int, float, bool, list, tuple,
                                       jinja2.Undefined, type(None))) \
            else list(got)

    def _test(self, n: nodes.Test, ev: Callable[[nodes.Node], Any]) -> Any:
        of = ev(n.node)
        if n.name in ("defined", "undefined"):
            if of is UNKNOWN:
                return UNKNOWN
            return isinstance(of, jinja2.Undefined) == \
                (n.name == "undefined")
        args = [ev(a) for a in n.args]
        if n.name == "in" and len(args) == 1:
            got = self._holds("in", of, args[0])
            return UNKNOWN if got is None else got
        if n.name not in _TESTS or _has_unknown(of) or _has_unknown(args) \
                or n.kwargs or n.dyn_args or n.dyn_kwargs:
            return UNKNOWN
        return bool(_ENV.call_test(n.name, of, args))

    def _call(self, n: nodes.Call, scope: Dict[str, Any],
              ev: Callable[[nodes.Node], Any]) -> Any:
        args = [ev(a) for a in n.args]
        kw = {k.key: ev(k.value) for k in n.kwargs}
        if n.dyn_args or n.dyn_kwargs:
            return UNKNOWN
        if isinstance(n.node, nodes.Name) and n.node.name not in scope:
            name = n.node.name
            if name in ("action_raise_error", "action_emergency_stop"):
                return "\nM112\n"
            if name.startswith("action_"):
                return ""           # (says something)
            if name == "namespace":
                return _Namespace(kw) if not args else UNKNOWN
            if name == "range" and not _has_unknown(args):
                r = range(*args)
                return list(r) if len(r) <= MAX_LOOP else UNKNOWN
            if name == "dict" and not args:
                return kw
            return UNKNOWN
        if not isinstance(n.node, nodes.Getattr):
            return UNKNOWN
        of, name = ev(n.node.node), n.node.attr
        if name in _METHODS.get(type(of), ()):
            if name == "get" and isinstance(of, dict):
                if not args or _has_unknown(args[0]):
                    return UNKNOWN
                if args[0] in of:
                    return of[args[0]]
                if isinstance(of, _Params) and of.open:
                    return UNKNOWN
                return args[1] if len(args) > 1 else None
            if _has_unknown(of) or _has_unknown(args) or _has_unknown(kw):
                return UNKNOWN
            got = getattr(of, name)(*args, **kw)
            return list(got) if isinstance(of, dict) else got
        # A list added to, a dict changed: what it is now isn't known
        root = n.node.node
        while isinstance(root, (nodes.Getattr, nodes.Getitem)):
            root = root.node
        if isinstance(root, nodes.Name) and isinstance(
                scope.get(root.name), (list, dict, _Namespace)):
            was = scope[root.name]
            for k, v in list(scope.items()):
                if v is was:
                    scope[k] = UNKNOWN
        return UNKNOWN


def _sum(op: type, a: Any, b: Any) -> Any:
    if op is nodes.Mod and isinstance(a, str):
        return UNKNOWN if len(a) > 500 or "*" in a or re.search(
            r"%[^a-zA-Z%]*\d{3}", a) else a % b
    if op is nodes.Mul and not all(isinstance(x, (int, float))
                                   for x in (a, b)):
        return UNKNOWN
    if op is nodes.Pow:
        return UNKNOWN
    return {nodes.Add: lambda: a + b, nodes.Sub: lambda: a - b,
            nodes.Mul: lambda: a * b, nodes.Div: lambda: a / b,
            nodes.FloorDiv: lambda: a // b,
            nodes.Mod: lambda: a % b}[op]()


def _copied(scope: Dict[str, Any]) -> Dict[str, Any]:
    return {k: _Namespace(dict(v.values)) if isinstance(v, _Namespace)
            else v for k, v in scope.items()}


def _met(scope: Dict[str, Any], a: Dict[str, Any], b: Dict[str, Any]
         ) -> None:
    """The names after a condition that went one way or the other."""
    for k in set(a) | set(b):
        x, y = a.get(k, UNKNOWN), b.get(k, UNKNOWN)
        have = scope.get(k)
        if isinstance(have, _Namespace) and isinstance(x, _Namespace) and \
                isinstance(y, _Namespace):
            have.values = {
                i: x.values[i] if i in x.values and i in y.values and
                _same(x.values[i], y.values[i]) else UNKNOWN
                for i in set(x.values) | set(y.values)}
        elif isinstance(x, (_Printer, _Params)) and x is y:
            scope[k] = x
        else:
            scope[k] = x if _same(x, y) else UNKNOWN


def head(path: str) -> List[Tuple[int, str]]:
    """The G-code before the file's first layer: its commands, and where in
    the file each one stands, without the comments (the pictures and
    settings a slicer writes there). Runs in a thread. (From the file's
    first byte: Moonraker's gcode_start_byte is the first G or M command,
    and a start macro can stand before it.)"""
    out: List[Tuple[int, str]] = []
    at = 0
    with open(path, "rb") as f:
        while at < HEAD_BYTES and len(out) < HEAD_LINES:
            line = f.readline(65536)
            if not line:
                break
            here, at = at, at + len(line)
            if line[:1] == b";":
                if RX_LAYER.match(line):
                    break
                continue
            text = line.split(b";", 1)[0].strip()
            if text and not text.upper().startswith(b"EXCLUDE_OBJECT_"):
                out.append((here, text.decode("utf-8", "replace")))
    return out
