# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Notification templates: stock Jinja, the language Klipper macros use,
sandboxed, with Klipper's values (printer.*), pushraker's (job, extruders,
event, machine) and a few filters of pushraker's own.

    {{ printer.extruder1.temperature|round(0) }}
    {% if job.queue.remaining %}...{% endif %}
    {# a comment #}

A missing value reads "n/a" and is false in an {% if %}. A line holding only
{% %} tags leaves nothing behind (no blank line from a false if); blank
lines written in the template stay.

A custom notification's When can also say how long something has to stay
true, which stock Jinja can't:

    printer.heater_bed.temperature > 60 for 3 minutes
    (job.state == "paused" and job.progress > 50) for 10 minutes

(_Parser reads it, Holds keeps the time.)
"""

import ast
import functools
import inspect
import math
import os
import re
import string
import sys
import threading
import time
import types
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, \
    Set, Tuple

import jinja2
import jinja2.compiler
from jinja2 import nodes
from jinja2.lexer import Token, TokenStream
from jinja2.parser import Parser
from jinja2.sandbox import SandboxedEnvironment
from jinja2.utils import Namespace

from . import i18n
from . import templating as tp

# The names a template starts from
ROOTS = ("printer", "job", "extruders", "event", "machine", "mmu", "obico",
         "pushraker")
MAX_OUTPUT = 20000          # characters: a runaway loop stops here
MAX_RANGE = 1000            # range() in a template (Jinja's own: 100000)
MAX_POWER = 100             # the largest exponent ** takes
# A template can come from a G-code file someone shared: nothing it does may
# hold up Moonraker or use up the printer's memory
# Seconds of the processor's time, not of the clock: a loop that runs too
# long uses the processor, while a template that merely waits its turn on
# a slow or busy computer (a Raspberry Pi Zero anonymizing a download)
# uses none, and isn't stopped for it. The longest stock template takes
# about 6 ms on a desktop, a few hundred on a Pi Zero
RENDER_SECONDS = 3.         # then the render stops itself


def _cpu_now() -> float:
    """This thread's processor time (the clock where a system has no
    such count)."""
    try:
        return time.thread_time()
    except (AttributeError, OSError):
        return time.monotonic()


def _too_long() -> str:
    return (i18n.t("srv.tmpl.too_long", seconds=f'{RENDER_SECONDS:g}'))
MAX_SIZE = 100000           # a string or list built: characters / items
MAX_ARG = 100000            # a number passed to a filter or method
MAX_BITS = 4096             # an integer computed (about 1200 digits)
MAX_WIDTH = 1000            # a width or precision in a format string


class NA(jinja2.ChainableUndefined):
    """A value that isn't there: reads "n/a", is false, compares false,
    and stays n/a through arithmetic and further attributes."""
    __slots__ = ()

    def __str__(self) -> str:
        return tp.NA

    def _same(self, *_a: Any, **_k: Any) -> "NA":
        return self

    def _false(self, *_a: Any) -> bool:
        return False

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _same
    __truediv__ = __rtruediv__ = __floordiv__ = __rfloordiv__ = _same
    __mod__ = __rmod__ = __pow__ = __rpow__ = __neg__ = __pos__ = _same
    __lt__ = __le__ = __gt__ = __ge__ = _false
    __round__ = __abs__ = _same


def raw(value: Any) -> Any:
    """A View's value; None for n/a; anything else as is."""
    if isinstance(value, View):
        return value._value()
    if isinstance(value, jinja2.Undefined):
        return None
    return value


# How many of pushraker's values one render may read. Each is worked out
# on Moonraker's own thread when a notification renders: that work counts
# towards the render's 3 seconds (charge()), but the trips there and back
# don't
MAX_LOOKS = 20000


def _looked() -> None:
    if getattr(_RUN, "deadline", None) is None:
        return
    n = getattr(_RUN, "looks", 0) + 1
    _RUN.looks = n
    if n > MAX_LOOKS:
        raise _limit(i18n.t("srv.tmpl.looks", max=MAX_LOOKS))


class View:
    """pushraker's values under a name (job, extruders): looked up when a
    template reads them, so a notification computes only what its template
    uses. A path can be a value and have values under it at once:
    {{ job.time.remaining }} and {{ job.time.remaining.blend }}."""
    __slots__ = ("_look", "_branch", "_items", "_path", "_name")

    def __init__(self, look: Callable[[List[str]], Any],
                 branch: Callable[[List[str]], bool],
                 items: Callable[[List[str]], Optional[list]],
                 path: List[str], name: str) -> None:
        if items is not None and not getattr(items, "counted", False):
            # (a list of pushraker's values read whole, extruders[0] or a
            # loop over it, is a read like any other: MAX_LOOKS)
            inner = items

            def items(*a: Any, **k: Any) -> Any:
                _looked()
                return inner(*a, **k)
            items.counted = True    # type: ignore[attr-defined]
        self._look, self._branch, self._items = look, branch, items
        self._path, self._name = path, name

    def _value(self) -> Any:
        if not self._path:
            return None
        _looked()
        return self._look(self._path)

    def _child(self, key: str) -> Any:
        _looked()
        path = self._path + [key]
        name = f"{self._name}.{key}"
        if self._branch(path):
            return View(self._look, self._branch, self._items, path, name)
        value = self._look(path)
        if value is None:
            return NA(name=name)
        return value

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        return self._child(key)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            seq = self._items(self._path)
            if seq is None:
                value = self._value()
                seq = value if isinstance(value, (list, tuple)) else None
            if seq is not None and -len(seq) <= key < len(seq):
                return seq[key]
            return NA(name=f"{self._name}[{key}]")
        return self._child(str(key))

    def __iter__(self) -> Iterator[Any]:
        seq = self._items(self._path)
        if seq is None:
            value = self._value()
            seq = value if isinstance(value, (list, tuple)) else []
        return iter(seq)

    def __len__(self) -> int:
        return len(list(self.__iter__()))

    def __bool__(self) -> bool:
        value = self._value()
        if isinstance(value, tp.Duration):
            return True         # 0m left is still something to say
        if value is None:
            return self._items(self._path) is not None and \
                bool(self._items(self._path))
        return bool(value)

    def __str__(self) -> str:
        return tp.fmt_value(self._value(), "")

    # Comparisons and arithmetic work on the value; n/a when there's none
    def _op(self, other: Any, fn: Callable[[Any, Any], Any],
            missing: Any) -> Any:
        a, b = self._value(), raw(other)
        if a is None or (b is None and not isinstance(other, (str,))
                         and other is not None):
            return missing
        try:
            return fn(a, b)
        except TypeError:
            return missing

    def __eq__(self, other: Any) -> bool:   # type: ignore[override]
        return self._value() == raw(other)

    def __ne__(self, other: Any) -> bool:   # type: ignore[override]
        return self._value() != raw(other)

    __hash__ = None  # type: ignore[assignment]

    def __lt__(self, o: Any) -> bool:
        return self._op(o, lambda a, b: a < b, False)

    def __le__(self, o: Any) -> bool:
        return self._op(o, lambda a, b: a <= b, False)

    def __gt__(self, o: Any) -> bool:
        return self._op(o, lambda a, b: a > b, False)

    def __ge__(self, o: Any) -> bool:
        return self._op(o, lambda a, b: a >= b, False)

    def __add__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a + b, NA(name=self._name))

    def __radd__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: b + a, NA(name=self._name))

    def __sub__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a - b, NA(name=self._name))

    def __rsub__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: b - a, NA(name=self._name))

    def __mul__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a * b, NA(name=self._name))

    __rmul__ = __mul__

    def __truediv__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a / b, NA(name=self._name))

    def __rtruediv__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: b / a, NA(name=self._name))

    def __floordiv__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a // b, NA(name=self._name))

    def __mod__(self, o: Any) -> Any:
        return self._op(o, lambda a, b: a % b, NA(name=self._name))

    def __neg__(self) -> Any:
        value = self._value()
        return -value if isinstance(value, (int, float)) else \
            NA(name=self._name)

    def __abs__(self) -> Any:
        value = self._value()
        return abs(value) if isinstance(value, (int, float)) else \
            NA(name=self._name)

    def __contains__(self, item: Any) -> bool:
        return raw(item) in list(self.__iter__())

    def __int__(self) -> int:
        return int(self._value() or 0)

    def __float__(self) -> float:
        return float(self._value() or 0.)

    def __round__(self, n: int = 0) -> Any:
        value = self._value()
        return round(value, n) if isinstance(value, (int, float)) else \
            NA(name=self._name)


# ---- filters: pushraker's own (Jinja's own work as in Klipper) --------------

def _nothing(value: Any) -> bool:
    """Whether there is no value: n/a, or a name that has others under it
    (job.time.remaining, with .blend) and none of its own now."""
    return isinstance(value, NA) or isinstance(value, View) and \
        value._value() is None and value._items(value._path) is None


def _default(value: Any, default_value: Any = "", boolean: bool = False
             ) -> Any:
    """Jinja's |default, also for a name with others under it."""
    return default_value if _nothing(value) else \
        jinja2.filters.do_default(value, default_value, boolean)


def _missing_kept(f: Callable[..., Any]) -> Callable[..., Any]:
    """Jinja's |int and |float, for a value that isn't there: n/a (or the
    default, when one is given), not a mistake that loses the
    notification."""
    @functools.wraps(f)
    def run(value: Any, *args: Any, **kwargs: Any) -> Any:
        if _nothing(value):
            return args[0] if args else kwargs.get(
                "default", value if isinstance(value, NA)
                else NA(name=value._name))
        return f(value, *args, **kwargs)
    return run


def _duration(value: Any, pattern: str = "") -> str:
    """57h 22m, or a pattern of D/H/M: |duration("H:MM") -> 57:22.
    A plain number is seconds."""
    v = raw(value)
    if isinstance(v, (int, float)) and not isinstance(v, (bool, tp.Duration)):
        v = tp.Duration(v)
    return tp.fmt_value(v, pattern)


def _clock(value: Any, pattern: str = "") -> str:
    """A clock time (an ETA): |clock("H:MM") -> 9:05, "+1d " tomorrow."""
    return tp.fmt_value(raw(value), pattern)


def _toolhead(value: Any, pattern: str = "Toolhead #") -> str:
    """A toolhead name (extruder1), or a list of them, by number from 1:
    |toolhead("T#") -> T2."""
    return tp.fmt_value(raw(value), pattern)


def _pct(value: Any, decimals: int = 0) -> str:
    """A 0-1 fraction as a percentage: 0.42 -> 42% (each, for a list)."""
    v = raw(value)
    if isinstance(v, (list, tuple)):
        return ", ".join(_pct(x, decimals) for x in v if x is not None)
    try:
        return f"{float(v) * 100.:.{int(decimals)}f}%"
    except (TypeError, ValueError):
        return tp.NA


def _plural(value: Any, one: str, *many: str, rule: str = "") -> str:
    """|plural("a pause", "pauses"): 1 -> a pause, 3 -> 3 pauses. With a
    rule (i18n.PLURALS), a text for each form of a language that has
    other ones, {n} in it the number:
    |plural("{n} plik", "{n} pliki", "{n} plików", rule="polish")."""
    if not rule and len(many) != 1:
        raise TypeError("plural takes two texts: one, and more")
    v = raw(value)
    try:
        n = int(v)
    except (TypeError, ValueError):
        return tp.NA
    if rule:
        forms = (one,) + many
        at = i18n.PLURALS.get(str(rule), i18n.PLURALS["one-other"])(abs(n))
        return str(forms[min(at, len(forms) - 1)]).replace("{n}", str(n))
    return one if n == 1 else f"{n} {many[0]}"


def _ordinal(value: Any) -> str:
    """2 -> 2nd."""
    v = raw(value)
    try:
        n = int(v)
    except (TypeError, ValueError):
        return tp.NA
    return i18n.t("srv.tmpl.ordinal_th" if 10 <= n % 100 <= 20 else {
        1: "srv.tmpl.ordinal_st", 2: "srv.tmpl.ordinal_nd",
        3: "srv.tmpl.ordinal_rd"}.get(n % 10, "srv.tmpl.ordinal_th"),
        number=n)


def _lines(value: Any) -> str:
    """A list, one item per line."""
    return tp.fmt_value(raw(value) if isinstance(value, View)
                        else list(value) if not isinstance(value, str)
                        else value, "line")


FILTERS = {"duration": _duration, "clock": _clock, "toolhead": _toolhead,
           "pct": _pct, "plural": _plural, "ordinal": _ordinal,
           "lines": _lines}


def _finalize(value: Any) -> Any:
    """How a value reads when printed: pushraker's formats (57h 22m, 220
    for 220.0, lists with commas); n/a for nothing."""
    if isinstance(value, (str, jinja2.Undefined, View)):
        return value
    # (a list of lists is written out whole: refused before, not after)
    return tp.fmt_value(_sized_deep(value), "")


def _limit(text: str) -> jinja2.exceptions.SecurityError:
    return jinja2.exceptions.SecurityError(text)


def _deep(value: Any, left: int, skip: Any = (), depth: int = 0) -> int:
    """What's left of a budget of `left` characters and items after
    `value`, lists inside lists counted too (the same list a thousand
    times over is a thousand lists once it's written out); under 0: too
    big. Stops counting there, so it never costs more than the limit.
    skip: the ids of values counted as one item each (what the render was
    given: a template that keeps a printer's value keeps a reference).
    Lists a hundred deep (or holding themselves) are too big."""
    if skip and id(value) in skip:
        return left - 1
    if depth > 100:
        return -1
    if isinstance(value, (str, bytes, bytearray)):
        return left - len(value)
    if isinstance(value, Namespace):
        # (what a namespace holds: written out with it)
        value = getattr(value, "_Namespace__attrs", {})
    elif isinstance(value, _VIEWS):
        value = list(value)
    if isinstance(value, (list, tuple, set, frozenset)):
        left -= len(value)
        for v in value:
            if left < 0:
                break
            if isinstance(v, _COUNTED):
                left = _deep(v, left, skip, depth + 1)
        return left
    if isinstance(value, dict):
        left -= len(value)
        for k, v in value.items():
            if left < 0:
                break
            if isinstance(k, str):
                left -= len(k)
            if isinstance(v, _COUNTED):
                left = _deep(v, left, skip, depth + 1)
        return left
    return left


_VIEWS = (type({}.keys()), type({}.values()), type({}.items()))
_BOXES = (list, tuple, dict, set, frozenset, Namespace) + _VIEWS
_COUNTED = (str, bytes, bytearray) + _BOXES


# What one render may build up in all, in characters and items: every
# text or list it puts into a list, a dict or a namespace is counted as
# it goes in (each one small, a loop adding them had no limit but its
# time: gigabytes in three seconds). Far above anything a notification
# needs; counting costs what's added, never what was already there
BUILD_MAX = 2000000
# Texts shorter than this aren't counted (names, numbers, short lines)
BUILD_FREE = 200


def _built(value: Any, free: int = BUILD_FREE) -> None:
    """`value` goes into something the template keeps: counted (what
    the render was given, as one item: it's there already)."""
    if isinstance(value, str):
        n = len(value)
        if n < free:
            return
        if n >= BUILD_FREE and id(value) in getattr(_RUN, "given", ()):
            n = 1
    elif isinstance(value, _BOXES):
        n = _count(value)
    else:
        return
    _charge(n)


def _count(value: Any) -> int:
    """The characters and items in `value`, counted up to BUILD_MAX."""
    return BUILD_MAX + 1 - max(0, _deep(
        value, BUILD_MAX + 1, getattr(_RUN, "given", ())))


# ...and how much the memory in use may grow meanwhile, whatever isn't counted
# (a short text each time, kept by a macro at every depth: 825 MB)
GROWTH_MAX = 60 * 1024 * 1024
LINES_LOOK = 16             # template lines between two looks at it


def _memory() -> int:
    """This program's memory, in bytes (0: not known here)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        return 0


def _charge(n: int) -> None:
    total = getattr(_RUN, "built", 0) + n
    _RUN.built = total
    if total > BUILD_MAX:
        raise _limit(i18n.t("srv.tmpl.build", millions=BUILD_MAX // 1000000))


def _sized_deep(value: Any) -> Any:
    """A list or dict no bigger than MAX_SIZE with what's inside it
    counted: for what a template builds (list * n) and what it writes
    out (printed, joined, made a text). Not for every value it touches:
    the printer's own values (printer.configfile.settings, read with
    .get()) are as big as they are."""
    if isinstance(value, _BOXES) and _deep(value, MAX_SIZE) < 0:
        raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
    return value


def _sized(value: Any) -> Any:
    """A string, list or dict no longer than MAX_SIZE."""
    if isinstance(value, (bytes, bytearray)):
        raise _limit(i18n.t("srv.tmpl.bytes"))
    if isinstance(value, (str, list, tuple, dict, set)) and \
            len(value) > MAX_SIZE:
        raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
    if isinstance(value, int) and not isinstance(value, bool) and \
            value.bit_length() > MAX_BITS:
        raise _limit(i18n.t("srv.tmpl.number"))
    return value


def _arg(value: Any) -> None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) \
            and abs(value) > MAX_ARG:
        raise _limit(i18n.t("srv.tmpl.filter_size", max=MAX_ARG))


# What makes its result as big as a number it's given
SIZE_METHODS = ("ljust", "rjust", "center", "zfill", "expandtabs")
SIZE_FILTERS = ("center", "indent", "tojson", "slice", "batch")
# What makes bytes, or a text by a table of the template's own
REFUSED_METHODS = ("encode", "to_bytes", "translate", "maketrans")
# What puts its arguments into the list, dict or set it's called on
KEEP_METHODS = ("append", "insert", "extend", "update", "setdefault", "add")
# What makes a new list or dict of the one it's called on
NEW_METHODS = ("copy", "fromkeys", "keys", "values", "items")
# What makes a text of everything inside the list or dict it's given
TEXT_FILTERS = ("join", "string", "tojson", "pprint", "format", "replace",
                "urlencode", "indent", "wordwrap", "center", "trim",
                "upper", "lower", "title", "capitalize", "e", "escape",
                "striptags", "truncate", "lines", "duration", "clock",
                "toolhead", "safe", "forceescape", "urlize", "wordcount")


def _replace_ok(text: Any, old: Any, new: Any) -> None:
    if not isinstance(old, (str, type(None))):
        old = str(old)      # (as the filter does)
    if not isinstance(new, (str, type(None))):
        new = str(new)
    if isinstance(text, str) and isinstance(old, str) and \
            isinstance(new, str):
        n = text.count(old) if old else len(text) + 1
        if len(text) + n * max(0, len(new) - len(old)) > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))


def _join_ok(sep: Any, items: Any) -> None:
    if isinstance(items, str):
        # (a text is joined letter by letter)
        if len(items) * (1 + len(str(sep))) > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
    elif isinstance(items, (list, tuple)) and sum(
            len(i) if isinstance(i, str) else 1 for i in items) + \
            len(str(sep)) * len(items) > MAX_SIZE:
        raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))


def _bare_format(value: Any) -> bool:
    """A text's own format or format_map, as Python has it: it reads any
    attribute of what it's given (_private ones too). Jinja's sandbox puts
    its own in its place when a template calls it; one handed on to be
    called by something else (list.sort(key=...)) was never replaced on a
    Jinja older than 3.1.5."""
    # (an escaped text's, "..."|e, is a method written in Python: both
    # kinds, as Jinja itself tells a format by)
    return isinstance(value, (types.MethodType, types.BuiltinMethodType)) \
        and isinstance(getattr(value, "__self__", None), str) and \
        getattr(value, "__name__", "") in ("format", "format_map")


def _no_bare_format(values: Any) -> None:
    for v in values:
        if _bare_format(v):
            raise _limit(i18n.t("srv.tmpl.not_here", name=v.__name__))


def _call_ok(obj: Any, args: List[Any], kwargs: List[Any]) -> None:
    """Only what can blow up is bounded: not every number passed."""
    name = getattr(obj, "__name__", "")
    owner = getattr(obj, "__self__", None)
    _no_bare_format(args + kwargs)
    if isinstance(owner, (bytes, bytearray)) or name in REFUSED_METHODS:
        raise _limit(i18n.t("srv.tmpl.not_here", name=name or 'this'))
    if isinstance(owner, str):
        if name in SIZE_METHODS:
            for v in args + kwargs:
                _arg(v)
            if name == "expandtabs" and args and \
                    isinstance(args[0], int) and \
                    owner.count("\t") * args[0] > MAX_SIZE:
                raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
        elif name == "replace" and len(args) >= 2:
            _replace_ok(owner, args[0], args[1])
        elif name == "join" and args:
            _join_ok(owner, args[0])
    elif isinstance(owner, (list, dict, set)) and args and \
            name in ("extend", "update"):
        try:
            more = len(args[0])
        except TypeError:
            return
        if len(owner) + more > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))


_PCT_FLAGS = "-+ #0"
_DIGITS = "0123456789"


def _percent_specs(text: str) -> int:
    """How many values a % format writes; its widths checked on the way
    (read left to right, once: "%%" is a percent sign, braces are only
    text, as in a JSON body)."""
    n = 0
    i = text.find("%")
    end = len(text)
    while i >= 0:
        j = i + 1
        if j < end and text[j] == "%":
            i = text.find("%", j + 1)
            continue
        if j < end and text[j] == "(":
            close = text.find(")", j)
            name = text[j + 1:close] if close >= 0 else None
            if name is None or len(name) > 64 or "(" in name or \
                    "%" in name:
                raise _limit(i18n.t("srv.tmpl.format_name"))
            j = close + 1
        while j < end and text[j] in _PCT_FLAGS:
            j += 1
        for _part in (0, 1):
            if j < end and text[j] == "*":
                raise _limit(i18n.t("srv.tmpl.width_number"))
            k = j
            while k < end and text[k] in _DIGITS:
                k += 1
            if k - j > 4 or (k > j and int(text[j:k]) > MAX_WIDTH):
                raise _limit(i18n.t("srv.tmpl.width", max=MAX_WIDTH))
            j = k
            if _part or j >= end or text[j] != ".":
                break
            j += 1
        n += 1
        i = text.find("%", j)
    return n


RX_NUMBER = re.compile(r"\d+")


def _brace_specs(text: str) -> int:
    """The same for a .format() text ("%" is only text there)."""
    n = 0
    try:
        for _lit, field, spec, _conv in string.Formatter().parse(text):
            if field is None:
                continue
            n += 1
            if spec and "{" in spec:
                raise _limit(i18n.t("srv.tmpl.width_number"))
            for digits in RX_NUMBER.findall(spec or ""):
                if len(digits) > 4 or int(digits) > MAX_WIDTH:
                    raise _limit(i18n.t("srv.tmpl.width", max=MAX_WIDTH))
    except ValueError:
        pass            # (not a format .format() will take: its error)
    return n


def _longest(values: Any) -> int:
    """The longest text among the values a format is given."""
    if isinstance(values, dict):
        values = list(values.values())
    elif not isinstance(values, (list, tuple)):
        values = [values]
    return max([len(v) for v in values if isinstance(v, str)] or [0])


def _format_ok(text: Any, braces: bool = False,
               values: Any = ()) -> None:
    """braces: a text for .format() ("{:>{}}" takes its width from a
    value there; in a % format, braces are only text: a JSON body).
    values: what it's given to write, each as many times as the text
    names it."""
    if not isinstance(text, str):
        return
    n = _brace_specs(text) if braces else _percent_specs(text)
    if len(text) + n * _longest(values) > MAX_SIZE:
        raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))


class _CodeGenerator(jinja2.compiler.CodeGenerator):
    """Jinja's, with ~ going through the sandbox's concat."""

    def buffer(self, frame: Any) -> None:
        frame.buffer = self.temporary_identifier()
        self.writeline(f"{frame.buffer} = environment.buffer()")

    def visit_Concat(self, node: Any, frame: Any) -> None:
        self.write("environment.concat((")
        for arg in node.nodes:
            self.visit(arg, frame)
            self.write(", ")
        self.write("))")

    def visit_Getitem(self, node: Any, frame: Any) -> None:
        # (Jinja writes a slice, t[1:], past the sandbox: a new text each)
        if not isinstance(node.arg, nodes.Slice):
            return super().visit_Getitem(node, frame)
        self.write("environment.made(")
        super().visit_Getitem(node, frame)
        self.write(")")

    # [a, a], {"k": a}, (a, a): what a template nests is counted (forty
    # lines of {% set a = [a, a] %} are a list of a trillion)
    def visit_List(self, node: Any, frame: Any) -> None:
        self.write("environment.literal(")
        super().visit_List(node, frame)
        self.write(")")

    def visit_Dict(self, node: Any, frame: Any) -> None:
        self.write("environment.literal(")
        super().visit_Dict(node, frame)
        self.write(")")

    def visit_Tuple(self, node: Any, frame: Any) -> None:
        if getattr(node, "ctx", "load") != "load":
            return super().visit_Tuple(node, frame)
        self.write("environment.literal(")
        super().visit_Tuple(node, frame)
        self.write(")")


# The render under way in this thread: when it must be done by
_RUN = threading.local()


def _tick() -> None:
    """Past the render's time: stopped here too (a chain of filters over
    a long list runs for seconds without reaching the template's next
    line, where the tracer looks)."""
    deadline = getattr(_RUN, "deadline", None)
    if deadline is not None and _cpu_now() > deadline:
        raise TemplateTimeout(_too_long())


def charge(seconds: float) -> None:
    """Work done for this render in another thread (a live value read on
    Moonraker's event loop): counted as the render's own."""
    deadline = getattr(_RUN, "deadline", None)
    if deadline is not None and seconds > 0:
        _RUN.deadline = deadline - seconds
        _tick()


class _Namespace(Namespace):
    """namespace(): what a loop builds up in it stays within MAX_SIZE."""

    def __setitem__(self, name: str, value: Any) -> None:
        # Counted as it grows: a text built up line by line (ns.t = ns.t
        # ~ line) by what each step adds, a list or dict where it was
        # added to (+, append); anything new, whole
        new = raw(value)
        try:
            old = getattr(self, name, None)
        except Exception:
            old = None
        if isinstance(new, str) and isinstance(old, str):
            if len(new) - len(old) >= BUILD_FREE:
                _built(new[len(old):])
        elif isinstance(new, (list, tuple, dict, set)) and \
                type(raw(old)) is type(new):
            # (what's inside was counted where it was made or added: a
            # list written out, +, append. Here only how much longer)
            _charge(max(0, len(new) - len(raw(old))))
        elif old is None or type(old) is not type(new):
            _built(new)
        super().__setitem__(name, _sized(value))


class _Buffer(list):     # type: ignore[type-arg]
    """What a {% set %} block, a macro or a {% call %} writes before
    it's made one text: within MAX_SIZE as it's written, like every
    other text a template makes."""
    size = 0

    def append(self, piece: Any) -> None:
        self.size += len(piece) if isinstance(piece, str) else 1
        if self.size > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
        super().append(piece)

    def extend(self, pieces: Any) -> None:
        for piece in pieces:
            self.append(piece)


# ---- "for 3 minutes" -------------------------------------------------------

HOLD_TEST = "held for"      # (the space: no template can name it itself)
HOLDS = "held for"          # a render's Holds look, among its context
HOLD_UNITS = {
    1.: ("second", "seconds", "sec", "secs", "s"),
    60.: ("minute", "minutes", "min", "mins", "m"),
    3600.: ("hour", "hours", "hr", "hrs", "h")}
HOLD_MAX = 24 * 3600.
_HOLD_SECONDS = {word: n for n, words in HOLD_UNITS.items()
                 for word in words}


def _hold_tokens(stream: Iterator[Token]) -> Iterator[Token]:
    """The "for" before a number is a token of its own kind, "for": as a
    plain name, "x is defined for 3 minutes" would be read as a test
    "defined" given a value called "for"."""
    held: Optional[Token] = None
    for token in stream:
        if held is not None:
            yield Token(held.lineno, "for", held.value) \
                if token.type in ("integer", "float") else held
            held = None
        if token.test("name:for"):
            held = token
        else:
            yield token
    if held is not None:
        yield held


class _Parser(Parser):
    """Jinja's, with "<condition> for <number> <seconds, minutes or
    hours>". It belongs to the comparison (or the not) before it, or to
    what is in brackets before it. After an "and" or "or" without brackets
    it could mean the last part or all of them: that is refused.

    Each one also goes to the top of the template, so that it is looked at
    every time: Jinja leaves out the rest of "a and b" when a is false, and
    the time b has been true would be lost."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.stream = TokenStream(_hold_tokens(iter(self.stream)),
                                  self.name, self.filename)
        self.holds: List[nodes.Test] = []
        # At this level of brackets: whether a part before had no time of
        # its own, and whether a "not" is being read
        self._loose = self._in_not = False

    def parse(self) -> nodes.Template:
        tree = super().parse()
        if self.holds:
            tree.body[:0] = [nodes.ExprStmt(h, lineno=h.lineno)
                             for h in self.holds]
            tree.set_environment(self.environment)
        return tree

    def parse_or(self) -> nodes.Expr:
        # (where every expression begins, one in brackets too)
        was = self._loose, self._in_not
        self._loose = self._in_not = False
        try:
            return super().parse_or()
        finally:
            self._loose, self._in_not = was

    def parse_not(self) -> nodes.Expr:
        if self._in_not:
            return super().parse_not()
        self._in_not = True
        try:
            node = super().parse_not()
        finally:
            self._in_not = False
        if not self.stream.current.test_any("for", "name:for"):
            self._loose = True
            return node
        line = next(self.stream).lineno
        number, unit = self.stream.current, self.stream.look()
        n = _HOLD_SECONDS.get(str(unit.value).lower()) \
            if unit.type == "name" else None
        if number.type not in ("integer", "float") or n is None:
            self.fail(i18n.t("srv.tmpl.hold_how"), line)
        if self._loose:
            self.fail(i18n.t("srv.tmpl.hold_brackets"), line)
        seconds = float(number.value) * n
        if not 1 <= seconds <= HOLD_MAX:
            self.fail(i18n.t("srv.tmpl.hold_range"), line)
        next(self.stream)
        next(self.stream)
        node = nodes.Test(node, HOLD_TEST, [
            nodes.Const(len(self.holds), lineno=line),
            nodes.Const(seconds, lineno=line),
            nodes.Const(f"{number.value:g} {unit.value}", lineno=line)],
            [], None, None, lineno=line)
        self.holds.append(node)
        return node

    def parse_primary(self, *args: Any, **kwargs: Any) -> nodes.Expr:
        # (what it's given differs by Jinja's version)
        if self.stream.current.test("for"):
            self.fail(i18n.t("srv.tmpl.hold_empty"),
                      self.stream.current.lineno)
        return super().parse_primary(*args, **kwargs)


def _held(value: Any, index: int, seconds: float, label: str) -> bool:
    look = getattr(_RUN, "holds", None)
    if look is None:
        raise TemplateError(i18n.t("srv.tmpl.hold_only_when"))
    return look.held(index, bool(value), seconds)


class HoldsLook:
    """One look at a When: what Holds takes over once it went well."""

    def __init__(self, holds: "Holds", now: float) -> None:
        self.now = now
        self._was, self._at = holds.since, holds.at
        self.since: Dict[int, float] = {}
        self.seconds: Dict[int, float] = {}

    def held(self, index: int, true: bool, seconds: float) -> bool:
        self.seconds[index] = seconds
        if not true:
            self.since.pop(index, None)
            return False
        since = self._was.get(index, self.now)
        if since != -math.inf and self._at is not None and \
                self.now - self._at > Holds.gap(seconds):
            since = self.now        # not looked at for too long
        done = self.now - since >= seconds
        self.since[index] = -math.inf if done else since
        return done


class Holds:
    """How long each "for 3 minutes" of one When has been true, by the
    clock given to look(). One that has been true for its time stays so
    until it's false (its start is then -inf), also when nobody could look
    for a while: that isn't news again."""

    def __init__(self, when: str, done: Sequence[int] = ()) -> None:
        self.when = when
        self.at: Optional[float] = None         # the last look
        self.since: Dict[int, float] = {i: -math.inf for i in done}
        self.seconds: Dict[int, float] = {}

    @staticmethod
    def gap(seconds: float) -> float:
        """The longest nobody may have looked for the time to go on."""
        return max(15., min(60., seconds / 2.))

    def look(self, now: float) -> HoldsLook:
        return HoldsLook(self, now)

    def take(self, look: HoldsLook) -> None:
        self.at, self.since, self.seconds = \
            look.now, look.since, look.seconds

    def done(self) -> List[int]:
        return sorted(i for i, t in self.since.items() if t == -math.inf)

    def due(self) -> Optional[float]:
        """When the next one has been true for its time, if it stays so."""
        return min((t + self.seconds[i] for i, t in self.since.items()
                    if t != -math.inf and i in self.seconds), default=None)


class _Sandbox(SandboxedEnvironment):
    """Jinja's sandbox (no _attributes, no unsafe callables, str.format
    checked), with limits on what a template can make: range() up to
    MAX_RANGE, ** up to MAX_POWER, strings, lists and dicts up to MAX_SIZE
    (also as a template adds to them), integers up to MAX_BITS, sizes
    given to what pads or repeats up to MAX_ARG, format widths up to
    MAX_WIDTH. Other numbers passed to a call are free (a timestamp)."""
    intercepted_binops = frozenset(["**", "*", "%", "+"])
    code_generator_class = _CodeGenerator

    def _parse(self, source: str, name: Optional[str],
               filename: Optional[str]) -> nodes.Template:
        return _Parser(self, source, name, filename).parse()

    @staticmethod
    def concat(parts: Any) -> str:
        """a ~ b: within MAX_SIZE like everything else a template makes
        (a text joined to itself a few times over was 100 MB)."""
        _tick()
        # (a list of lists is counted before it's made a text, not after)
        # (written as the value itself writes: pushraker's own formats)
        out = []
        for p in parts:
            if not isinstance(p, str):
                _sized_deep(raw(p))
                p = str(p)
            out.append(p)
        n = sum(len(p) for p in out)
        if n > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
        if n > MAX_OUTPUT:
            # Longer than any message: a new text each time (kept by a
            # macro at every depth, they were 770 MB). A message built
            # line by line stays under this and isn't counted
            _charge(n)
        return "".join(out)

    buffer = _Buffer

    @staticmethod
    def made(value: Any) -> Any:
        """A new text or list a template made (a slice, +, %): counted."""
        _tick()
        if isinstance(value, (str, list, tuple)) and \
                len(value) >= BUILD_FREE:
            _charge(len(value))
        return value

    @staticmethod
    def literal(value: Any) -> Any:
        """A list, dict or tuple written in the template: the lists and
        dicts put inside it counted towards all the render builds."""
        for v in (value.values() if isinstance(value, dict) else value):
            if isinstance(v, _BOXES):
                _built(v)
        return value

    def call_binop(self, context: Any, operator: str, left: Any,
                   right: Any) -> Any:
        _tick()
        a, b = raw(left), raw(right)
        if isinstance(a, (bytes, bytearray)) or \
                isinstance(b, (bytes, bytearray)):
            raise _limit(i18n.t("srv.tmpl.bytes"))
        if operator == "+":
            if isinstance(a, (str, list, tuple)) and \
                    isinstance(b, (str, list, tuple)) and \
                    len(a) + len(b) > MAX_SIZE:
                raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
            if isinstance(a, (list, tuple)):
                _built(b)       # (a list grown by + in a loop)
            return self.made(super().call_binop(context, operator, left,
                                                right))
        if operator == "**":
            try:
                if abs(float(b)) > MAX_POWER:
                    raise _limit(i18n.t("srv.tmpl.power", max=MAX_POWER))
            except (TypeError, ValueError):
                pass
            if isinstance(a, int) and isinstance(b, int) and b > 0 and \
                    a.bit_length() * b > MAX_BITS:
                raise _limit(i18n.t("srv.tmpl.number"))
            return _sized(a ** b)
        if operator == "*":
            for seq, n in ((a, b), (b, a)):
                if isinstance(seq, (str, list, tuple)) and \
                        isinstance(n, int) and len(seq) * n > MAX_SIZE:
                    raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
            if isinstance(a, int) and isinstance(b, int) and \
                    a.bit_length() + b.bit_length() > MAX_BITS:
                raise _limit(i18n.t("srv.tmpl.number"))
            # (a list of lists times a number: what's inside counts)
            out = _sized_deep(_sized(super().call_binop(
                context, operator, left, right)))
            if isinstance(out, (str, list, tuple)) and \
                    len(out) >= BUILD_FREE:
                _charge(len(out))   # (a new text or list each time)
            return out
        if operator == "%" and isinstance(a, str):
            _format_ok(a, values=b)
            # (a list of lists written into the text: counted first)
            _sized_deep(b)
            return self.made(_sized(super().call_binop(
                context, operator, left, right)))
        return super().call_binop(context, operator, left, right)

    def _own_format(self, value: Any) -> Any:
        """A text's format as a template gets it, whichever way it asks
        (value.format, value["format"], |map(attribute=...)): the checked
        one, never Python's own. Jinja does this from 3.1.5 on; before, it
        replaced Python's only where the template itself called it, and
        one handed on to be called by something else read the program's
        own values."""
        if not _bare_format(value):
            return value
        text = value.__self__
        _format_ok(text, braces=True)

        def checked(*args: Any, **kwargs: Any) -> Any:
            given = [raw(v) for v in args] + \
                [raw(v) for v in kwargs.values()]
            if len(given) == 1 and isinstance(given[0], dict):
                given = list(given[0].values())     # (format_map)
            _format_ok(text, braces=True, values=given)
            # (the sandbox's call puts Jinja's own format in its place)
            return self.call(None, value, *args, **kwargs)
        return checked

    def getattr(self, obj: Any, attribute: str) -> Any:
        return self._own_format(super().getattr(obj, attribute))

    def getitem(self, obj: Any, argument: Any) -> Any:
        return self._own_format(super().getitem(obj, argument))

    def call(__self, __context: Any, __obj: Any, *args: Any,
             **kwargs: Any) -> Any:
        _tick()
        _call_ok(__obj, [raw(v) for v in args],
                 [raw(v) for v in kwargs.values()])
        owner = getattr(__obj, "__self__", None)
        name = getattr(__obj, "__name__", "")
        if isinstance(owner, list) and name == "sort" and \
                kwargs.get("key") is not None:
            # What a template hands a list to sort by is called by Python,
            # once for each item: through here, like every other call of
            # a template's (its limits, its time, no format of Python's)
            by = kwargs["key"]
            kwargs["key"] = lambda item: __self.call(__context, by, item)
        writes = isinstance(owner, str) or name in ("format", "format_map")
        keeps = isinstance(owner, (list, dict, set)) and \
            name in KEEP_METHODS
        makes = any(__obj is t for t in (dict, list, tuple, set))
        if makes or keeps or isinstance(owner, str):
            # (what |select or |map hands on, taken in here: counted
            # as it comes, and stopped in time. A list extended by a
            # filter of itself never ended)
            args = tuple(_taken(v) if isinstance(v, _LAZY) else v
                         for v in args)
        if makes:
            # A copy holds what the first one held, not more of it:
            # its items counted, what's inside them not again
            for v in args:
                v = raw(v)
                if isinstance(v, _BOXES):
                    _charge(len(v))
            for v in kwargs.values():
                _built(raw(v))
        if writes or keeps:
            for v in list(args) + list(kwargs.values()):
                v = raw(v)
                # A list or dict handed to a text's method (", ".join(x),
                # "{}".format(x)) is written out whole: counted first
                if writes:
                    _sized_deep(v)
                # What's put into a list or dict (append, update,
                # dict(a=...)): counted towards all the render builds
                if keeps:
                    _built(v, 0)
        out = super().call(__context, __obj, *args, **kwargs)
        if isinstance(owner, (list, dict, set)):
            _sized(owner)       # what a loop adds to it
        if isinstance(out, (list, tuple, dict)) and (
                isinstance(owner, str) or name in NEW_METHODS):
            # (a list made: copy, fromkeys; split, of new texts too)
            # (a text's pieces are new texts too: split kept at every
            # depth of a macro was hundreds of MB, and of a text just
            # under the longest message over a GB. Counted for any text
            # big enough to count at all; a short one's are a few bytes)
            _charge(len(out) + (
                sum(len(p) for p in out
                    if isinstance(p, str) and p is not owner)
                if isinstance(owner, str) and len(owner) >= BUILD_FREE
                else 0))
        if isinstance(out, str) and len(out) >= BUILD_FREE:
            _built(out)         # big texts made one after another
        return _sized(out)

    def wrap_str_format(self, value: Any) -> Any:
        """"{:9999}".format(): its widths checked when it's read."""
        if getattr(value, "__name__", "") not in ("format", "format_map"):
            return super().wrap_str_format(value)
        text = getattr(value, "__self__", None)
        _format_ok(text, braces=True)
        inner = super().wrap_str_format(value)
        if inner is None:
            return inner

        def checked(*args: Any, **kwargs: Any) -> Any:
            given = [raw(v) for v in args] + \
                [raw(v) for v in kwargs.values()]
            if len(given) == 1 and isinstance(given[0], dict):
                given = list(given[0].values())     # (format_map)
            _format_ok(text, braces=True, values=given)
            return inner(*args, **kwargs)
        return checked


def _range(*args: int) -> range:
    r = range(*args)
    if len(r) > MAX_RANGE:
        raise jinja2.exceptions.SecurityError(
            i18n.t("srv.tmpl.range", max=MAX_RANGE))
    return r


# (optimized off: Jinja would work out {{ "x"|center(99999)|list }} as
# it reads the template, before any limit is set)
ENV = _Sandbox(undefined=NA, keep_trailing_newline=False,
               autoescape=False, finalize=_finalize, optimized=False)
ENV.globals["range"] = _range
ENV.globals["namespace"] = _Namespace
ENV.globals.pop("lipsum", None)


# The filters given a value's name, or a path of names (a.b.c)
PATH_FILTERS = ("map", "selectattr", "rejectattr", "sort", "unique",
                "groupby", "sum", "min", "max", "join", "attr", "select",
                "reject")
# Where each takes the value's name when it isn't given as attribute=
PATH_PLACE = {"selectattr": 0, "rejectattr": 0, "groupby": 0, "attr": 0,
              "sum": 0, "sort": 2, "join": 1, "unique": 1, "min": 1,
              "max": 1}
# What |map, |select, |batch and their like hand on
_LAZY = (types.GeneratorType, map, filter, zip)
# The filters that pass such a thing on without taking it all in
LAZY_FILTERS = ("map", "select", "reject", "selectattr", "rejectattr",
                "batch", "unique", "first")


def _taken(items: Any) -> List[Any]:
    out = []
    for v in items:
        _tick()
        _built(raw(v))
        out.append(v)
        if len(out) > MAX_SIZE:
            raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
    return out


def _guarded(name: str, f: Callable[..., Any]) -> Callable[..., Any]:
    """A filter that can't blow up: the sizes of those that pad or split
    within MAX_ARG, what replace and join make within MAX_SIZE, a format
    string's widths within MAX_WIDTH."""
    skip = 2 if getattr(f, "jinja_pass_arg", None) else 1

    @functools.wraps(f)
    def run(*args: Any, **kwargs: Any) -> Any:
        _tick()
        rest = [raw(v) for v in args[skip:]]
        _no_bare_format(rest + list(kwargs.values()))
        if name in SIZE_FILTERS:
            for v in rest + [raw(v) for v in kwargs.values()]:
                _arg(v)
        value = raw(args[skip - 1]) if len(args) >= skip else None
        if name in PATH_FILTERS:
            # (the value's name only: a.b.c. Not a text the filter is
            # given to look for or join with, which is as long as it is)
            # (given by name, or in its place: sort's third, join's,
            # unique's, min's and max's second, the others' first)
            names = [kwargs.get("attribute")]
            at = PATH_PLACE.get(name)
            if at is not None and len(rest) > at:
                names.append(rest[at])
            if any(isinstance(v, str) and len(v) > 200 for v in names):
                raise _limit(i18n.t("srv.tmpl.filter_name"))
        if isinstance(value, _LAZY) and name not in LAZY_FILTERS:
            # What a chain of |map and |batch hands on is made one item
            # at a time: counted as this filter takes it all in
            value = _taken(value)
            args = args[:skip - 1] + (value,) + args[skip:]
        if name == "join" and (len(rest) > 1 or "attribute" in kwargs):
            # (only one value of each item is written: those counted)
            attr = rest[1] if len(rest) > 1 else kwargs["attribute"]
            try:
                value = [ENV.getitem(v, attr) for v in value]
            except Exception:
                value = None
        elif name == "sum":
            # Numbers; or lists put end to end (sum(start=[])), which
            # is one long list: within MAX_SIZE, counted before it's made
            start = raw(rest[1] if len(rest) > 1 else kwargs.get("start", 0))
            if isinstance(start, (list, tuple)):
                attr = kwargs.get("attribute") or (rest[0] if rest else None)
                try:
                    parts = [raw(ENV.getitem(v, attr)) if attr else raw(v)
                             for v in (value or [])]
                except Exception:
                    parts = []
                n = len(start) + sum(len(v) for v in parts
                                     if isinstance(v, (list, tuple)))
                if n > MAX_SIZE:
                    raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
                _charge(n)
            elif not isinstance(start, (int, float)):
                raise _limit(i18n.t("srv.tmpl.sum"))
        elif name == "round":
            places = rest[0] if rest else kwargs.get("precision", 0)
            if isinstance(places, (int, float)) and abs(places) > 20:
                raise _limit(i18n.t("srv.tmpl.round"))
        elif name == "indent" and isinstance(value, str):
            width = rest[0] if rest else kwargs.get("width", 4)
            n = len(width) if isinstance(width, str) else width
            if isinstance(n, int) and \
                    n * (value.count("\n") + 1) > MAX_SIZE:
                raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
        elif name == "tojson":
            n = rest[0] if rest else kwargs.get("indent")
            if isinstance(n, int) and n > 16:
                raise _limit(i18n.t("srv.tmpl.tojson"))
        elif name == "wordwrap" and isinstance(value, str):
            wrap = rest[3] if len(rest) > 3 else kwargs.get("wrapstring")
            if isinstance(wrap, str) and len(value) * len(wrap) > MAX_SIZE:
                raise _limit(i18n.t("srv.tmpl.size", max=MAX_SIZE))
        if name in TEXT_FILTERS:
            # (what the filter writes out, counted before it's written)
            _sized_deep(value)
            for v in rest:
                _sized_deep(v)
        if name == "format":
            _format_ok(value, values=rest or list(
                raw(v) for v in kwargs.values()))
        elif name == "replace":
            old = rest[0] if rest else kwargs.get("old")
            new = rest[1] if len(rest) > 1 else kwargs.get("new")
            _replace_ok(str(value), raw(old), raw(new))
        elif name == "join":
            _join_ok(rest[0] if rest else kwargs.get("d", ""), value)
        elif name == "pct":
            for v in rest + [raw(v) for v in kwargs.values()]:
                if isinstance(v, (int, float)) and abs(v) > MAX_WIDTH:
                    raise _limit(i18n.t("srv.tmpl.width", max=MAX_WIDTH))
        out = f(*args, **kwargs)
        # What one filter made, before the next makes more of it
        if isinstance(out, str):
            if len(out) >= BUILD_FREE:
                _built(out)     # (one per item under |map: all kept)
            return _sized(out)
        if isinstance(out, (list, tuple, dict)):
            _charge(len(out))   # (a list made: |list, |sort, |slice)
        return out
    return run

# A line holding only {% %} tags and {# #} comments (and spaces)
RX_TAG_LINE = re.compile(
    r"[ \t]*(?:(?:\{%(?:(?!%\}).)*%\}|\{#(?:(?!#\}).)*#\})[ \t]*)+")


RX_RAW = re.compile(r"\{%-?\s*raw\s*-?%\}")
RX_ENDRAW = re.compile(r"\{%-?\s*endraw\s*-?%\}")
# What a line can leave open for the next one, and where that ends
RX_OPENED = re.compile(r"(?P<raw>" + RX_RAW.pattern + r")|\{[#%{]")
RX_CLOSED = {"raw": RX_ENDRAW, "{#": re.compile(r"#\}"),
             "{%": re.compile(r"%\}"), "{{": re.compile(r"\}\}")}


def _left_open(line: str, inside: str) -> str:
    """What is open at the end of a line that began inside `inside`: "raw",
    "{#" (a comment), "{%", "{{", or "" (plain text)."""
    at = 0
    while True:
        m = (RX_CLOSED[inside] if inside else RX_OPENED).search(line, at)
        if m is None:
            return inside
        at = m.end()
        inside = "" if inside else "raw" if m.lastgroup == "raw" \
            else m.group()


def _tag_lines(text: str) -> str:
    """A line holding only tags leaves nothing behind: its spaces go and its
    line break moves into a comment (so error line numbers still match).
    Tags in a line with text keep the line as written."""
    lines = (text or "").split("\n")
    out = []
    inside = ""
    for i, line in enumerate(lines):
        last = i == len(lines) - 1
        began, inside = inside, _left_open(line, inside)
        if began == "{#":
            # In a comment of several lines: tags in it are only text (a
            # comment put after one would end the comment there)
            out.append(line + ("" if last else "\n"))
            continue
        # {% raw %} ... {% endraw %}: kept exactly as written
        if began == "raw" or RX_RAW.search(line):
            # A line of only {% raw %} / {% endraw %} leaves no blank line:
            # the tag takes the line break before / after it
            only = line.strip()
            if RX_RAW.fullmatch(only) and "{%-" not in only:
                line = only.replace("{%", "{%-", 1)
            elif RX_ENDRAW.fullmatch(only) and "-%}" not in only:
                line = only[:-2].rstrip() + " -%}"
            out.append(line + ("" if last else "\n"))
            continue
        if RX_TAG_LINE.fullmatch(line):
            out.append(line.strip() + ("" if last else "{#\n#}"))
        else:
            out.append(line + ("" if last else "\n"))
    return "".join(out)
@jinja2.pass_environment
def _attr(environment: Any, obj: Any, name: Any) -> Any:
    """|attr("name"): the value's attribute, through the sandbox like
    value.name. Jinja's own filter, before 3.1.6, handed a text's format
    out as Python has it, and that reads any attribute of what it is given:
    a template read the program's own values with it (CVE-2025-27516).
    Pushraker runs with the Jinja a printer already has, so its own."""
    name = str(name)
    try:
        # (as Jinja 3.1.6: getattr of the sandbox falls back to obj[name],
        # which |attr never did; so whether it has one is looked at first)
        inspect.getattr_static(obj, name)
    except AttributeError:
        if not hasattr(obj, name):
            return environment.undefined(obj=obj, name=name)
    return environment.getattr(obj, name)   # (a format: the checked one)


FILTERS["attr"] = _attr


def _ticked(f: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(f)
    def run(*args: Any, **kwargs: Any) -> Any:
        _tick()
        return f(*args, **kwargs)
    return run


ENV.tests[HOLD_TEST] = _held
# (a test runs once per item under |select and |reject: each a look at
# the time, or a hundred thousand slow ones ran on unseen)
for _name in list(ENV.tests):
    ENV.tests[_name] = _ticked(ENV.tests[_name])
ENV.filters.update(FILTERS)
ENV.filters["default"] = ENV.filters["d"] = _default
for _name in ("int", "float"):
    ENV.filters[_name] = _missing_kept(ENV.filters[_name])
for _name in list(ENV.filters):
    ENV.filters[_name] = _guarded(_name, ENV.filters[_name])


class TemplateError(Exception):
    """A template that can't be read or run: the message says where."""


# (kept: a condition is looked at every few seconds. A text with a
# mistake isn't: its message comes in the language of the moment)
@functools.lru_cache(maxsize=64)
def compile_template(text: str) -> jinja2.Template:
    try:
        tpl = ENV.from_string(_tag_lines(text))
    except jinja2.TemplateSyntaxError as e:
        raise TemplateError(i18n.t("srv.tmpl.line", line=e.lineno,
                                   mistake=e.message)) from None
    except (RecursionError, MemoryError, SyntaxError):
        # (Python's own limits, reading what Jinja made of it)
        raise TemplateError(i18n.t("srv.tmpl.nested")) from None
    return tpl


def forget() -> None:
    """Every template and text read is let go (low RAM mode)."""
    for kept in (compile_template, _holds, _chains, _open_ended):
        kept.cache_clear()


# A value still holding the # placeholder (job.filament#.name): the
# number is to be typed in. Not a # inside a filter's text (|toolhead('T#')).
RX_PLACEHOLDER = re.compile(r"(?<![\w'\"#])[a-z_]+\d*(?:\.\w+)*#[\w.]*")
_RX_TAGS = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.S)
_RX_QUOTED = re.compile(r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*\"""", re.S)


def unfilled(expression: str) -> List[str]:
    """The # placeholders left in an expression. Not in its quoted text
    ("tool#2", a link's #top): that is the user's own."""
    return [m.group(0) for m in RX_PLACEHOLDER.finditer(
        _RX_QUOTED.sub("''", expression))]


def placeholders(text: str) -> List[str]:
    """The # placeholders left in a title's or a message's text: only
    inside {{ }} and {% %} (plain words like "job#12", or a link ending
    in #top, are the user's own text)."""
    return [x for tag in _RX_TAGS.findall(text or "")
            for x in unfilled(tag)]


def _tag_end(text: str, at: int, close: str) -> int:
    """Where the {% or {{ opened before `at` closes (the place after its
    %} or }}), as Jinja reads it: not inside a quoted text, nor inside
    brackets. -1: it doesn't."""
    depth = 0
    n = len(text)
    while at < n:
        ch = text[at]
        if ch in "'\"":
            at += 1
            while at < n and text[at] != ch:
                at += 2 if text[at] == "\\" else 1
        elif ch in "([{":
            depth += 1
        elif ch in ")]}" and depth:
            depth -= 1
        elif not depth and text.startswith(close, at):
            return at + 2
        at += 1
    return -1


_RX_SET = re.compile(r"[-+]?\s*set\b(?P<rest>.*)", re.S)
_RX_ENDSET = re.compile(r"[-+]?\s*endset\b")
_RX_RAW_IN = re.compile(r"[-+]?\s*raw\s*[-+]?")
_RX_NAME = re.compile(r"(?<![\w.])[A-Za-z_]\w*")


def _tags(text: str) -> List[Tuple[int, int, str]]:
    """The template's {% %} tags: (where each starts, where it ends, what
    is between). Not those in a comment, a {% raw %} block or a quoted
    text. Raises ValueError for one left open."""
    out: List[Tuple[int, int, str]] = []
    at = 0
    while True:
        at = text.find("{", at)
        if at < 0 or at + 1 >= len(text):
            return out
        two = text[at:at + 2]
        if two == "{#":
            end = text.find("#}", at + 2)
            end = end + 2 if end >= 0 else -1
        elif two == "{{":
            end = _tag_end(text, at + 2, "}}")
        elif two == "{%":
            end = _tag_end(text, at + 2, "%}")
            if end >= 0:
                inside = text[at + 2:end - 2]
                if _RX_RAW_IN.fullmatch(inside):
                    m = RX_ENDRAW.search(text, end)
                    end = m.end() if m else -1
                else:
                    out.append((at, end, inside))
        else:
            at += 1
            continue
        if end < 0:
            raise ValueError("left open")
        at = end


def _sets(tree: nodes.Template, names: Sequence[str]) -> Set[str]:
    """Which of the names the template sets ({% set %} in either form; a
    macro of that name counts, as it is handed on the same way)."""
    found: Set[str] = set()
    for n in tree.find_all((nodes.Assign, nodes.AssignBlock)):
        found.update(t.name for t in n.target.find_all(nodes.Name))
        if isinstance(n.target, nodes.Name):
            found.add(n.target.name)
    found.update(m.name for m in tree.find_all(nodes.Macro))
    for n in tree.find_all((nodes.Import, nodes.FromImport)):
        found.add(getattr(n, "target", ""))
        found.update(x[1] if isinstance(x, tuple) else x
                     for x in getattr(n, "names", ()))
    return found & set(names)


_EXPORT_CALLS = ("add", "update", "discard")


def exports(text: str) -> Set[str]:
    """The names a template hands back when it runs (render_vars: what a
    notification then reads as its own topic, destinations...), whatever
    in it does the setting. Read off the program Jinja itself makes of the
    template: the same one a send runs, on whichever Jinja this is.
    Raises TemplateError for a text Jinja can't read, and where that
    program names them in a way not known here (so never a guess)."""
    try:
        tree = ast.parse(ENV.compile(_tag_lines(text), raw=True))
    except jinja2.TemplateSyntaxError as e:
        raise TemplateError(i18n.t("srv.tmpl.line", line=e.lineno,
                                   mistake=e.message)) from None
    except (RecursionError, MemoryError, SyntaxError, ValueError):
        raise TemplateError(i18n.t("srv.tmpl.nested")) from None
    names: Set[str] = set()
    known: Set[int] = set()
    try:
        every = list(ast.walk(tree))
    except RecursionError:
        raise TemplateError(i18n.t("srv.tmpl.nested")) from None
    for node in every:
        # context.exported_vars.add('a'), .update(('a', 'b')), .discard('a')
        f = node.func if isinstance(node, ast.Call) else None
        if not isinstance(f, ast.Attribute) or f.attr not in _EXPORT_CALLS \
                or not isinstance(f.value, ast.Attribute) \
                or f.value.attr != "exported_vars" \
                or node.keywords or len(node.args) != 1:
            continue
        arg = node.args[0]
        given = arg.elts if f.attr == "update" and isinstance(
            arg, (ast.Tuple, ast.List, ast.Set)) else [arg]
        if not all(isinstance(g, ast.Constant) and isinstance(g.value, str)
                   for g in given):
            continue
        known.add(id(f.value))
        if f.attr != "discard":
            names.update(g.value for g in given)
    for node in every:
        if (isinstance(node, ast.Attribute) and id(node) not in known
                and node.attr == "exported_vars") or (
                isinstance(node, ast.Name) and node.id == "exported_vars"):
            raise TemplateError(i18n.t("srv.tmpl.nested"))
    return names


def without_sets(text: str, names: Sequence[str]
                 ) -> Tuple[str, List[str]]:
    """A template without its {% set name = ... %} lines for these names
    (the block form too, up to its {% endset %}), and which of them it
    had. For a notification that comes from somebody else's file: what a
    template sets is read as the notification's own settings when it is
    sent (its topic, its destinations, whether it is sent at all).
    Raises TemplateError where one can't be taken out for certain; a text
    Jinja can't read is handed back as it is (a save says what's wrong,
    and whoever takes a file refuses it: exports())."""
    if not text or "{%" not in text:
        return text, []
    try:
        had = _sets(ENV.parse(_tag_lines(text)), names) | (
            exports(text) & set(names))
    except (jinja2.TemplateSyntaxError, RecursionError, MemoryError,
            SyntaxError, TemplateError):
        return text, []
    if not had:
        return text, []
    try:
        tags = _tags(text)
    except ValueError:
        raise TemplateError(i18n.t("srv.tmpl.nested")) from None
    cut: List[Tuple[int, int, str]] = []
    i = 0
    while i < len(tags):
        start, end, inside = tags[i]
        i += 1
        m = _RX_SET.fullmatch(inside)
        if not m:
            continue
        rest = m.group("rest")
        eq = -1
        depth = 0
        for k, ch in enumerate(rest):
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch in "'\"":
                break
            elif ch == "=" and not depth:
                eq = k
                break
        block = eq < 0
        target = rest[:eq] if not block else rest.split("|")[0]
        if not set(_RX_NAME.findall(target)) & set(names):
            continue
        if block:
            # (up to its own endset: a block set inside it has its own)
            open_ = 1
            while i < len(tags) and open_:
                _s, end, inner = tags[i]
                i += 1
                m2 = _RX_SET.fullmatch(inner)
                if m2 and "=" not in m2.group("rest"):
                    open_ += 1
                elif _RX_ENDSET.match(inner):
                    open_ -= 1
            if open_:
                raise TemplateError(i18n.t("srv.tmpl.nested"))
        cut.append((start, end, text[start:end]))
    out = text
    for start, end, tag in reversed(cut):
        before, after = out[:start], out[end:]
        # ({%- and -%} took the blank space beside them along)
        if tag.startswith("{%-"):
            before = before.rstrip()
        if tag.endswith("-%}"):
            after = after.lstrip()
        # A line that held nothing else goes with it: a line of tags
        # leaves no empty line in the message, an empty line does
        a = before.rfind("\n") + 1
        b = after.find("\n")
        b = len(after) if b < 0 else b
        if not before[a:].strip() and not after[:b].strip() \
                and "\n" not in tag:
            if b < len(after):
                after = after[b + 1:]
                before = before[:a]
            else:
                before = before[:max(a - 1, 0)]
                after = ""
        out = before + after
    # Certain, or not at all: what is left sets none of them
    try:
        left = _sets(ENV.parse(_tag_lines(out)), names) | (
            exports(out) & set(names))
    except (jinja2.TemplateSyntaxError, RecursionError, MemoryError,
            SyntaxError, TemplateError):
        left = set(names)
    if left:
        raise TemplateError(i18n.t(
            "srv.tmpl.sets", names=", ".join(sorted(left))))
    return out, sorted(had)


# (a quick look first: nearly no template has one)
_RX_HOLD = re.compile(r"\bfor\s+[\d.]")


def holds(text: str) -> List[Tuple[float, str]]:
    """Each "for 3 minutes" of a template, in order: its seconds, and as
    it is written ("3 minutes")."""
    try:
        return list(_holds(text)) if _RX_HOLD.search(text or "") else []
    except RecursionError:
        return []       # (nested too deep to read from here: as chains())


@functools.lru_cache(maxsize=256)
def _holds(text: str) -> Tuple[Tuple[float, str], ...]:
    try:
        tree = ENV.parse(_tag_lines(text))
    except jinja2.TemplateSyntaxError:
        return ()
    found = {}
    for t in tree.find_all(nodes.Test):
        if t.name == HOLD_TEST:
            index, seconds, label = (a.value for a in t.args)
            found[index] = (seconds, label)
    return tuple(found[i] for i in sorted(found))


def check(text: str, evaluate: str = "") -> Optional[str]:
    """None, or what's wrong with a template (for the page and on save).
    evaluate: a custom notification's When, and when it's evaluated: only
    one looked at every few seconds (poll) can say "for 3 minutes"."""
    try:
        compile_template(text)
    except TemplateError as e:
        return str(e)
    if evaluate != "poll" and holds(text):
        return i18n.t("srv.tmpl.hold_poll" if evaluate
                      else "srv.tmpl.hold_only_when")
    return None


def render(text: str, context: Dict[str, Any],
           seconds: float = RENDER_SECONDS) -> str:
    """The template's text. Raises TemplateError on a mistake."""
    return render_vars(text, context, seconds)[0]


class TemplateTimeout(TemplateError):
    """A template that ran past its time."""


class TemplateBusy(TemplateError):
    """A render that didn't get its turn in time: the computer's doing,
    not the template's (so nothing is held against the template)."""


class TemplateMemory(TemplateError):
    """The memory in use grew too much during a render. Nobody can say that
    it was the template: rendered once more before it is held against it."""


def _deadline_tracer() -> Callable[..., Any]:
    """A trace function stopping the template's own code (its lines, not
    the Python it calls) once the render's deadline passes (charge()
    brings it nearer), or the memory in use has grown by GROWTH_MAX."""
    before, lines = _memory(), 0

    def line(frame: Any, event: str, _arg: Any) -> Any:
        nonlocal lines
        if event == "line":
            _tick()
            lines += 1
            if before and lines % LINES_LOOK == 0 and \
                    _memory() - before > GROWTH_MAX:
                raise TemplateMemory(i18n.t("srv.tmpl.memory"))
        return line

    def call(frame: Any, event: str, _arg: Any) -> Any:
        if frame.f_code.co_filename == "<template>":
            return line
        return None
    return call


def _own(value: Any, given: Optional[Set[int]] = None) -> Any:
    """given: the ids of the copy's lists, dicts and longer texts."""
    if isinstance(value, dict):
        value = {k: _own(v, given) for k, v in value.items()}
    elif isinstance(value, list):
        value = [_own(v, given) for v in value]
    elif not (isinstance(value, (str, tuple)) and len(value) >= BUILD_FREE):
        return value
    if given is not None:
        given.add(id(value))
    return value


def whole_text(text: str) -> str:
    """Without the halves of characters that a file name in another encoding
    leaves (from an old .zip): no message can be made of one."""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", "replace").decode("utf-8")


def render_vars(text: str, context: Dict[str, Any],
                seconds: float = RENDER_SECONDS
                ) -> Tuple[str, Dict[str, Any]]:
    """The template's text, and the variables it set at its top level
    ({% set priority = "max" %}, also inside an if). Raises TemplateError
    on a mistake; TemplateTimeout when it runs past `seconds`.
    context[HOLDS]: the look at a When's times (HoldsLook)."""
    tpl = compile_template(text)
    look = context.get(HOLDS)
    if look is None and holds(text):
        raise TemplateError(i18n.t("srv.tmpl.hold_only_when"))
    # A template can change lists and dicts: its own copy of the values
    given: Set[int] = set()
    ctx = tpl.new_context({k: _own(v, given) for k, v in context.items()
                           if k != HOLDS})
    was_given = getattr(_RUN, "given", ())
    _RUN.given = given
    before = sys.gettrace()
    was = getattr(_RUN, "deadline", None)
    was_built = getattr(_RUN, "built", 0)
    _RUN.deadline = _cpu_now() + seconds
    _RUN.built = 0
    was_looks = getattr(_RUN, "looks", 0)
    _RUN.looks = 0
    was_holds = getattr(_RUN, "holds", None)
    _RUN.holds = look
    sys.settrace(_deadline_tracer())
    try:
        out: List[str] = []
        size = 0
        try:
            for piece in tpl.root_render_func(ctx):
                out.append(piece)
                size += len(piece)
                if size > MAX_OUTPUT:
                    raise TemplateError(
                        i18n.t("srv.tmpl.long", max=MAX_OUTPUT))
        except TemplateError:
            raise
        except Exception:
            # Jinja's own: the error as raised at the template's line
            tpl.environment.handle_exception()
        text = "".join(out)
    except TemplateError:
        raise
    except jinja2.TemplateError as e:
        raise TemplateError(_at_line(e, e)) from None
    except Exception as e:
        raise TemplateError(_at_line(e, f"{type(e).__name__}: {e}")) \
            from None
    finally:
        sys.settrace(before)
        _RUN.deadline = was
        _RUN.built = was_built
        _RUN.looks = was_looks
        _RUN.holds = was_holds
        _RUN.given = was_given
    # (read as settings of the notification afterwards: priority,
    # topic... Short things: a list of lists of lists the template kept
    # for itself isn't one, and making a text of it could take minutes)
    return whole_text(text.strip("\n")), {
        k: ctx.vars[k] for k in ctx.exported_vars
        if k in ctx.vars and _deep(raw(ctx.vars[k]), MAX_OUTPUT) >= 0}


def _at_line(e: BaseException, said: Any) -> str:
    """A mistake, with the template's line it's on (where that's known)."""
    tb = e.__traceback__
    line = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<template>":
            line = tb.tb_lineno
        tb = tb.tb_next
    return i18n.t("srv.tmpl.line", line=line, mistake=said) if line \
        else str(said)


def prune(value: Any) -> Any:
    """Data for a template: None values left out, so they read n/a, are
    false and take |default()."""
    if isinstance(value, dict):
        return {k: prune(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [prune(v) for v in value]
    return value


# ---- what a template reads --------------------------------------------------

def chains(text: str) -> List[Tuple[str, List[str]]]:
    """The names a template reads, as (root, path) with fixed keys:
    printer.extruder1.temperature -> ("printer", ["extruder1",
    "temperature"]); printer["temperature_sensor cavity"].temperature ->
    ("printer", ["temperature_sensor cavity", "temperature"]). A name
    read with a computed key ends where the key is computed."""
    try:
        return [(root, list(path)) for root, path in _chains(text)]
    except RecursionError:
        # Nested so deep that Python gives up reading it from here (how
        # deep that is depends on who asks): it reads nothing, and the
        # render says what's wrong. Not kept: asked again next time
        return []


# (kept: a condition is looked at every few seconds, every text at a
# print's start)
@functools.lru_cache(maxsize=256)
def _chains(text: str) -> Tuple[Tuple[str, Tuple[str, ...]], ...]:
    try:
        ast = ENV.parse(_tag_lines(text))
    except jinja2.TemplateSyntaxError:
        return ()
    found: List[Tuple[str, List[str]]] = []
    seen: Set[int] = set()

    def walk(node: nodes.Node) -> None:
        if isinstance(node, nodes.ExprStmt):
            return          # (a "for 3 minutes" again: _Parser.parse)
        if isinstance(node, (nodes.Getattr, nodes.Getitem)) and \
                id(node) not in seen:
            path: List[str] = []
            cur: nodes.Node = node
            while isinstance(cur, (nodes.Getattr, nodes.Getitem)):
                seen.add(id(cur))
                if isinstance(cur, nodes.Getattr):
                    path.insert(0, cur.attr)
                elif isinstance(cur.arg, nodes.Const):
                    path.insert(0, str(cur.arg.value))
                else:
                    path = []           # a computed key: from here on
                    walk(cur.arg)
                cur = cur.node
            if isinstance(cur, nodes.Name) and cur.name in ROOTS:
                found.append((cur.name, path))
            else:
                walk(cur)
            return
        if isinstance(node, nodes.Name) and node.name in ROOTS and \
                node.ctx == "load":
            found.append((node.name, []))
            return
        for child in node.iter_child_nodes():
            walk(child)

    walk(ast)
    return tuple((root, tuple(path)) for root, path in found)


# Where a value is only read: written out, compared, reckoned with
_READ_IN = (nodes.Output, nodes.Compare, nodes.Operand, nodes.If, nodes.Test,
            nodes.Not, nodes.BinExpr, nodes.Concat)
_READ_FILTERS = ("duration", "round", "int", "float", "string")


def open_ended(text: str, root: str, path: List[str]) -> bool:
    """Whether a template does more with root.path (or what it is in) than
    read its value: gives it a name, loops over it, calls a method of it,
    takes a key that is worked out. Which of its fields are read can't be
    told then. When in doubt, True."""
    try:
        return _open_ended(text, root, tuple(path))
    except RecursionError:
        return True     # (nested too deep to read from here: in doubt)


@functools.lru_cache(maxsize=256)
def _open_ended(text: str, root: str, path: Tuple[str, ...]) -> bool:
    try:
        ast = ENV.parse(_tag_lines(text))
    except jinja2.TemplateSyntaxError:
        return False

    def walk(node: nodes.Node, parent: Optional[nodes.Node]) -> bool:
        keys: List[Optional[str]] = []
        cur, args = node, []
        while isinstance(cur, (nodes.Getattr, nodes.Getitem)):
            if isinstance(cur, nodes.Getattr):
                keys.insert(0, cur.attr)
            elif isinstance(cur.arg, nodes.Const):
                keys.insert(0, str(cur.arg.value))
            else:
                keys.insert(0, None)
                args.append(cur.arg)
            cur = cur.node
        if isinstance(cur, nodes.Name) and cur.name == root:
            n = min(len(keys), len(path))
            if all(k is None or k == p for k, p in zip(keys, path)):
                if None in keys[:len(path) + 1]:
                    return True
                if len(keys) > n:       # one field of it
                    if isinstance(parent, nodes.Call):
                        return True
                elif not (isinstance(parent, _READ_IN) and not isinstance(
                        parent, (nodes.And, nodes.Or)) or isinstance(
                        parent, nodes.Filter) and
                        parent.name in _READ_FILTERS):
                    return True
            return any(walk(a, None) for a in args)
        if cur is not node:
            return walk(cur, node) or any(walk(a, None) for a in args)
        return any(walk(c, node) for c in node.iter_child_nodes())
    return walk(ast, None)


def printer_needs(text: str) -> Dict[str, Optional[List[str]]]:
    """The Klipper objects (and fields) a template reads from printer.*:
    one Moonraker query fills them. None: the whole object."""
    need: Dict[str, Optional[List[str]]] = {}
    for root, path in chains(text):
        if root != "printer":
            continue
        if not path:
            need["*"] = None            # printer itself, iterated
            continue
        obj = path[0]
        if len(path) == 1:
            need[obj] = None
            continue
        fields = need.setdefault(obj, [])
        if fields is not None and path[1] not in fields:
            fields.append(path[1])
    return need


def comments(text: str) -> List[str]:
    """The template's {# comments #}, for the page."""
    return [m.strip() for m in re.findall(r"\{#(.*?)#\}", text or "", re.S)]
