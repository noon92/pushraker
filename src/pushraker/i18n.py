# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker in other languages.

Every text a user sees has a key ("about.send"). The English for each key
is in locales/pushraker.pot, the source file; a language is one gettext
.po file beside it (locales/pl.po) with the same keys. Nothing is shared
between two places just because the English is the same: "Off" for a
printer and "Off" for a notification are two keys.

The files are gettext's, so translators' tools (Poedit, Weblate) open
them as they are:

    #. Where it is and what it does (for the translator)
    #, fuzzy
    msgctxt "about.send"
    msgid "Send to Pushraker team"
    msgstr "..."

"#, fuzzy" is gettext's flag for a translation nobody has reviewed. Here
it marks every machine translation no speaker of the language has read
(with the comment "Machine translated."); a reviewer takes both off. A
flagged translation is still shown: only a missing one falls back to
English, key by key.

A language file's header says what the language is called in itself
(X-Language-Name) and in English (X-Language-Name-English), which way it
reads (X-Text-Direction: ltr or rtl) and how it counts (X-Plural-Rule, one
of PLURALS below; Plural-Forms is there too, for the tools). A file as a
translator makes it, in Poedit from the source file, has no direction and
no rule: they are worked out (right_to_left(), counting()) until
tools/locales.py sync writes them.

A language whose header has X-Url-Argument (Klingon's: klingon) isn't in
the language list and can't be made Pushraker's language. A page opened
with that argument in its address (.../?klingon) is served in it, that
once, for that browser only; what the page then asks the server for is
said in it too (?lang=<code>; asked(), below).

In a page a text is written [[t:key]]; the page is filled in when it is
served (localize()), so it never shows empty or half-translated. The
page's script has T('key', {name: ...}) for the texts it builds itself
(TH for one put into HTML). In Python it is t("key", name=...).

A text may hold <b>...</b> and nothing else of HTML: everything else in
a translation is shown as written, never run.

A harness or plugin brings its own texts, in a locales folder of its own
(extension(), below).
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import html
import io
import itertools
import json
import logging
import os
import re
import threading
import unicodedata
from typing import (Any, Callable, Dict, Iterable, Iterator, List, Optional,
                    Tuple)

from . import lowprio

LOCALES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "locales")
SOURCE = "pushraker.pot"
ENGLISH = "en"
# Keys only Python uses (messages, labels, notification texts): not sent
# to the page
SERVER = "srv."
RX_TOKEN = re.compile(r"\[\[t:([a-z0-9][a-z0-9_.-]*)\]\]")
RX_CODE = re.compile(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})?")

# How a language counts: the form's place in msgstr[...] for n. The names
# are what a language file's X-Plural-Rule says; PLURAL_FORMS below has the
# same rules as gettext writes them
PLURALS: Dict[str, Callable[[int], int]] = {
    # (one form for every number)
    "other": lambda n: 0,
    # 1 file, 2 files
    "one-other": lambda n: 0 if n == 1 else 1,
    # (0 counts as 1 does)
    "french": lambda n: 0 if n <= 1 else 1,
    # Polish: 1 plik, 2 pliki, 5 plików
    "polish": lambda n: 0 if n == 1 else (
        1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2),
    # (1, 21, 31... count alike; 2-4, 22-24...; the rest)
    "russian": lambda n: 0 if n % 10 == 1 and n % 100 != 11 else (
        1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2),
    "czech": lambda n: 0 if n == 1 else 1 if 2 <= n <= 4 else 2,
    "romanian": lambda n: 0 if n == 1 else (
        1 if n == 0 or 1 <= n % 100 <= 19 else 2),
    "lithuanian": lambda n: 2 if 11 <= n % 100 <= 19 or n % 10 == 0 else (
        0 if n % 10 == 1 else 1),
    "latvian": lambda n: 0 if n % 10 == 0 or 11 <= n % 100 <= 19 else (
        1 if n % 10 == 1 else 2),
    # (one, two, then the rest: Inuktitut, the Sami languages)
    "one-two-other": lambda n: {1: 0, 2: 1}.get(n, 2),
    "slovenian": lambda n: {1: 0, 2: 1, 3: 2, 4: 2}.get(n % 100, 3),
    "arabic": lambda n: n if n <= 2 else (
        3 if 3 <= n % 100 <= 10 else 4 if n % 100 >= 11 else 5),
}

# The same rules as a language file's Plural-Forms has them (how many
# forms, and which one for n): what Poedit and Weblate go by, as Poedit
# writes them. The page's script counts by them too (SCRIPT)
PLURAL_FORMS: Dict[str, Tuple[int, str]] = {
    "other": (1, "0"),
    "one-other": (2, "n != 1"),
    "french": (2, "n > 1"),
    "polish": (3, "n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<12 || n%100>14)"
                  " ? 1 : 2"),
    "russian": (3, "n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && "
                   "(n%100<12 || n%100>14) ? 1 : 2"),
    "czech": (3, "n==1 ? 0 : n>=2 && n<=4 ? 1 : 2"),
    "romanian": (3, "n==1 ? 0 : n==0 || (n!=1 && n%100>=1 && n%100<=19) "
                    "? 1 : 2"),
    "lithuanian": (3, "n%10==1 && (n%100<11 || n%100>19) ? 0 : n%10>=2 && "
                      "n%10<=9 && (n%100<11 || n%100>19) ? 1 : 2"),
    "latvian": (3, "n%10==0 || (n%100>=11 && n%100<=19) ? 0 : n%10==1 && "
                   "n%100!=11 ? 1 : 2"),
    "one-two-other": (3, "n==1 ? 0 : n==2 ? 1 : 2"),
    "slovenian": (4, "n%100==1 ? 0 : n%100==2 ? 1 : n%100>=3 && n%100<=4 "
                     "? 2 : 3"),
    "arabic": (6, "n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 "
                  "? 3 : n%100>=11 && n%100<=99 ? 4 : 5"),
}


def right_to_left(texts: Iterable[str]) -> bool:
    """Whether a language is written right to left, by the letters of its
    own texts: for a file that doesn't say. Its name in itself is enough."""
    right = left = 0
    for text in texts:
        for c in text:
            way = unicodedata.bidirectional(c)
            right += way in ("R", "AL")
            left += way == "L"
    return right > left

# More forms than any language has
FORMS_MAX = 10


class Entry:
    """One text of a .po file."""

    def __init__(self) -> None:
        self.key = ""
        self.source = ""
        self.source_plural = ""
        self.text: List[str] = []
        self.fuzzy = False
        self.note: List[str] = []       # "#." for the translator
        self.comment: List[str] = []    # "#" the translator's own
        self.previous = ""              # "#| msgid": the English it was
        #                                 translated from, since changed


# gettext's escapes in a quoted text (\uXXXX is quote()'s own, for the
# control characters gettext has no letter for)
RX_ESCAPE = re.compile(r"((?:\\[0-7]{1,3}|\\x[0-9A-Fa-f]{1,2})+)"
                       r"|((?:\\u[0-9A-Fa-f]{4})+)|\\(.)|(\\|\")", re.S)
RX_BYTE = re.compile(r"\\(?:x([0-9A-Fa-f]{1,2})|([0-7]{1,3}))")
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\",
           "a": "\a", "b": "\b", "f": "\f", "v": "\v", "/": "/"}


def _escape(m: "re.Match[str]") -> str:
    if m.group(1):          # bytes of the file's UTF-8
        return bytes(int(x, 16) if x else int(o, 8) & 255 for x, o
                     in RX_BYTE.findall(m.group(1))).decode("utf-8")
    if m.group(2):
        return str(json.loads(f'"{m.group(2)}"'))
    if m.group(3) in ESCAPES:
        return ESCAPES[m.group(3)]
    raise ValueError(f"not an escape: {m.group(0)!r}")


def _unquote(s: str) -> str:
    s = s.strip()
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        raise ValueError(f"not a quoted text: {s!r}")
    out = s[1:-1]
    if "\\" in out or '"' in out:
        out = RX_ESCAPE.sub(_escape, out)
        # (half of a character: it can't be sent or shown. ValueError)
        out.encode("utf-8")
    return out


def quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def parse_po(text: str) -> Tuple[Dict[str, str], List[Entry]]:
    """A .po or .pot file: its header and its entries, in the file's
    order. Raises ValueError on a line that isn't gettext's."""
    header, entries = read_po(io.StringIO(text))
    return header, list(entries)


def read_po(lines: Iterable[str]) -> Tuple[Dict[str, str], Iterator[Entry]]:
    """The same from a file's lines, one entry at a time as they are asked
    for: a printer never holds a whole language file (its notes and its
    English are most of it)."""
    entries = _entries(lines)
    header: Dict[str, str] = {}
    first = next(entries, None)
    if first is None:
        return header, iter(())
    if first.key or first.source:
        return header, itertools.chain([first], entries)
    for line in "".join(first.text).splitlines():
        name, _, value = line.partition(":")
        if value:
            header[name.strip()] = value.strip()
    return header, entries


def _entries(lines: Iterable[str]) -> Iterator[Entry]:
    cur, field, index, was = Entry(), "", 0, ""

    def put(value: str, more: bool = False) -> None:
        if field == "msgctxt":
            cur.key = cur.key + value if more else value
        elif field == "msgid":
            cur.source = cur.source + value if more else value
        elif field == "msgid_plural":
            cur.source_plural = cur.source_plural + value if more else value
        elif field == "msgstr":
            while len(cur.text) <= index:
                cur.text.append("")
            cur.text[index] = cur.text[index] + value if more else value

    for n, raw in enumerate(lines, 1):
        line = raw.strip()
        done: Optional[Entry] = None
        try:
            if not line:
                done = cur if field else None
                cur, field = Entry(), ""
            elif line.startswith("#."):
                cur.note.append(line[2:].strip())
            elif line.startswith("#,"):
                cur.fuzzy = cur.fuzzy or "fuzzy" in [
                    f.strip() for f in line[2:].split(",")]
            elif line.startswith("#|"):
                # (a long one goes on over more lines; its key and its
                # plural aren't kept)
                m = re.match(r'#\|\s*(?:(\w+)\s+)?(".*")$', line)
                if m:
                    was = m.group(1) or was
                    if was == "msgid":
                        cur.previous += _unquote(m.group(2))
            elif line.startswith("#:"):
                pass
            elif line.startswith("#"):
                cur.comment.append(line[1:].strip())
            elif line.startswith('"'):
                put(_unquote(line), True)
            else:
                m = re.match(r"(msgctxt|msgid_plural|msgid|msgstr)"
                             r"(?:\[(\d+)\])?\s+(\".*\")$", line)
                if not m:
                    raise ValueError("not understood")
                if m.group(1) in ("msgctxt", "msgid") and field == "msgstr":
                    done, cur = cur, Entry()
                field, index = m.group(1), int(m.group(2) or 0)
                if index >= FORMS_MAX:
                    # (each form before it would be made: msgstr[999999999]
                    # took all the memory)
                    raise ValueError("too many forms")
                put(_unquote(m.group(3)))
        except ValueError as e:
            raise ValueError(f"line {n}: {e}")
        if done is not None:
            yield done
    if field:
        yield cur


def counting(header: Dict[str, str]) -> Tuple[str, List[int]]:
    """How a language file counts: its rule (PLURALS) and, for each of the
    rule's forms, its place in the file. A file with no X-Plural-Rule goes
    by its Plural-Forms, as Poedit writes it: for some languages Poedit has
    the same forms in the other order. ("", []): no rule there is."""
    rule = header.get("X-Plural-Rule", "")
    if rule in PLURALS:
        return rule, list(range(PLURAL_FORMS[rule][0]))
    m = re.match(r"\s*nplurals\s*=\s*(\d+)\s*;\s*plural\s*=([^;]+)",
                 header.get("Plural-Forms", ""))
    if rule or not m:
        return "", []
    import gettext      # (only for a file fresh from its translator)
    try:
        theirs = gettext.c2py(m.group(2).strip())
        said = [int(theirs(n)) for n in range(200)]
    except Exception:   # (whatever is wrong with it: no rule)
        return "", []
    for name, (count, _which) in PLURAL_FORMS.items():
        places: Dict[int, int] = {}
        if count == int(m.group(1)) and all(
                places.setdefault(PLURALS[name](n), at) == at
                for n, at in enumerate(said)) \
                and sorted(places.values()) == list(range(count)):
            return name, [places[form] for form in range(count)]
    return "", []


class Language:
    """A language's file, read: its names, direction, counting and
    texts."""

    def __init__(self, code: str, header: Dict[str, str],
                 entries: Iterable[Entry]) -> None:
        self.code = code
        self.name = header.get("X-Language-Name") or code
        # (nothing shows this one yet)
        self.english_name = header.get("X-Language-Name-English") or self.name
        rule, order = counting(header)
        self.plural_rule = rule or "one-other"
        # Not listed: only for a page asked for with ?<this> in its address
        arg = header.get("X-Url-Argument", "").strip().lower()
        self.url_argument = arg if re.fullmatch(r"[a-z][a-z0-9-]*",
                                                arg) else ""
        # key -> its text, or its forms where it counts
        self.texts: Dict[str, Any] = {}
        for e in entries:
            if not e.key:
                continue
            if e.source_plural:
                forms = e.text if code != ENGLISH else [e.source,
                                                        e.source_plural]
                if forms and all(forms):
                    self.texts[e.key] = [forms[at] for at in order] if len(
                        order) == len(forms) else list(forms)
            else:
                text = e.text[0] if e.text and code != ENGLISH else (
                    e.source if code == ENGLISH else "")
                if text:
                    self.texts[e.key] = text
        said = (header.get("X-Text-Direction") or "").lower()
        self.direction = "rtl" if said == "rtl" or not said \
            and (right_to_left([self.name]) or right_to_left(
                x for x in itertools.islice(self.texts.values(), 200)
                if isinstance(x, str))) else "ltr"


# code -> (its file's time, the language; None: a file that can't be read,
# not tried again until it changes)
_cache: Dict[str, Tuple[int, Optional[Language]]] = {}
_current = ENGLISH
# One thread reads a language file; another that needs it meanwhile waits
# for it instead of reading it a second time
_lock = threading.RLock()


def _path(code: str) -> str:
    return os.path.join(LOCALES_DIR,
                        SOURCE if code == ENGLISH else code + ".po")


def load(code: str) -> Optional[Language]:
    """The language `code`, read again when its file changed. None: no
    such language, or its file can't be read as gettext's."""
    if code != ENGLISH and not RX_CODE.fullmatch(code or ""):
        return None
    path = _path(code)
    try:
        stamp = os.stat(path).st_mtime_ns
        had = _cache.get(code)
        if had and had[0] == stamp:
            return had[1]
        with _lock:
            had = _cache.get(code)
            if had and had[0] == stamp:
                return had[1]
            lang = _read(code, path)
            _cache[code] = (stamp, lang)
            return lang
    except OSError:
        return None


def _read(code: str, path: str) -> Optional[Language]:
    """A language's file, line by line into its keys and texts."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            header, entries = read_po(f)
            return Language(code, header, entries)
    except ValueError as e:
        logging.warning("[pushraker] %s can't be read, English is used: %s",
                        path, e)
        return None


_heads: Dict[str, Tuple[int, Optional[Language]]] = {}


def _head(code: str) -> Optional[Language]:
    """A language's header alone: its name, direction and argument, not
    its texts. The list of languages needs no more, and reading every
    language's thousands of texts for it would cost a printer time and
    memory. None: not a gettext file."""
    if not RX_CODE.fullmatch(code or ""):
        return None
    path = _path(code)
    try:
        stamp = os.stat(path).st_mtime_ns
        had = _heads.get(code)
        if had is not None and had[0] == stamp:
            return had[1]
        lines: List[str] = []
        said = False        # (a comment above the header isn't it yet)
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                if said and not line.strip():
                    break
                said = said or line.startswith("msgstr")
                lines.append(line)
        header, _none = parse_po("".join(lines))
        lang: Optional[Language] = Language(code, header, [])
    except OSError:
        return None
    except ValueError:
        lang = None
    _heads[code] = (stamp, lang)
    return lang


def _all() -> List[Language]:
    """Every language there is (their headers: no texts)."""
    try:
        names = sorted(os.listdir(LOCALES_DIR))
    except OSError:
        names = []
    out = []
    for n in names:
        if n.endswith(".po"):
            lang = _head(n[:-3]) if RX_CODE.fullmatch(n[:-3]) else None
            if lang is not None:
                out.append(lang)
    return out


def by_argument(args: Any) -> str:
    """The language a page's address asks for (?klingon), "" none: one
    of the languages that are only offered this way."""
    try:
        asked = {str(a).lower() for a in args}
    except TypeError:
        return ""
    if not asked:
        return ""
    for lang in _all():
        if lang.url_argument and lang.url_argument in asked:
            return lang.code
    return ""


def languages() -> List[Dict[str, str]]:
    """Every language in the language list, English first, the rest by
    their own names: [{"code", "name", "english", "dir"}]. "english": the
    language's name in English."""
    listing = [lang for lang in _all() if not lang.url_argument]
    listing.sort(key=lambda lang: lang.name.lower())
    listing.insert(0, _head(ENGLISH) or Language(ENGLISH, {}, []))
    return [{"code": lang.code, "name": lang.name,
             "english": lang.english_name, "dir": lang.direction}
            for lang in listing]


def known(code: Any) -> str:
    """`code` if it is a language there is, else English."""
    code = str(code or "")
    if code == ENGLISH or _head(code) is None:
        return ENGLISH
    # (by its header: its texts are read when one is needed. One already
    # found to be unreadable further down is no language)
    had = _cache.get(code)
    return ENGLISH if had and had[1] is None and load(code) is None \
        else code


def listed(code: Any) -> str:
    """The same, for what can be made Pushraker's own language: never one
    that is only for ?<argument> pages."""
    code = known(code)
    lang = _head(code) if code != ENGLISH else None
    return ENGLISH if lang is None or lang.url_argument else code


def set_language(code: Any) -> str:
    """This Pushraker's language from now on (English if there's no such
    language). What it was set to."""
    global _current
    _current = listed(code)
    warm()
    return _current


def language() -> str:
    return _current


def direction() -> str:
    """Which way this Pushraker's language reads: "ltr" or "rtl"."""
    lang = _head(_current) if _current != ENGLISH else None
    return lang.direction if lang is not None else "ltr"


# ---- a request's own language (?lang=) -------------------------------------
# A page opened with a language's argument (?klingon) sends lang=<code> with
# its requests, and the texts of their answers are said in it. It holds for
# the request's own task and the threads it waits for (carried()), nothing
# else: a task the request starts, a timer, a notification sent meanwhile
# all speak Pushraker's own language, as does anything done inside own().

class _Asked:
    """One request's language, while it is answered."""
    __slots__ = ("code", "who", "on")

    def __init__(self, code: str, on: bool) -> None:
        self.code, self.who, self.on = code, _me(), on


_asked: "contextvars.ContextVar[Optional[_Asked]]" = contextvars.ContextVar(
    "pushraker_asked", default=None)


def _me() -> Any:
    """The task running now, else the thread."""
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    return task if task is not None else threading.get_ident()


def _asking() -> str:
    """The language asked for by the request this is part of, "" none."""
    a = _asked.get()
    return a.code if a is not None and a.on and a.who == _me() else ""


def saying() -> str:
    """The language texts are said in here and now: the request's, else
    Pushraker's own (language())."""
    return _asking() or _current


async def prepare(code: Any) -> str:
    """A request's lang=, ready for asked(): "" for none, and for any that
    isn't a language with an argument. Its texts are read on a
    low-priority thread."""
    return await lowprio.run(_prepare, str(code)) if code else ""


def _prepare(code: str) -> str:
    lang = _head(code)
    if lang is None or not lang.url_argument or load(code) is None:
        return ""
    _texts(code)
    return code


@contextlib.contextmanager
def asked(code: str, reads: bool = True) -> Iterator[None]:
    """A request's texts in `code` (prepare()'s answer; "": as always).
    reads: the request only reads. One that changes something does so in
    Pushraker's own language, so that nothing in another is kept or sent;
    only what is made inside answer() is in `code`."""
    if not code:
        yield
        return
    mine = _Asked(code, reads)
    token = _asked.set(mine)
    try:
        yield
    finally:
        _asked.reset(token)
        # (whatever the request started holds a copy of this)
        mine.on, mine.who = False, None


@contextlib.contextmanager
def answer() -> Iterator[None]:
    """In a request that changes something: from here, it only makes its
    answer."""
    a = _asked.get()
    if a is None or a.who != _me():
        yield
        return
    was, a.on = a.on, True
    try:
        yield
    finally:
        a.on = was


@contextlib.contextmanager
def own() -> Iterator[None]:
    """Texts that are kept, sent or shown to others: in Pushraker's own
    language, whatever the request asked for."""
    token = _asked.set(None)
    try:
        yield
    finally:
        _asked.reset(token)


def carried(fn: Callable[..., Any]) -> Callable[..., Any]:
    """fn for a thread the request waits for: its texts are the request's
    too."""
    code = _asking()
    if not code:
        return fn

    def run(*args: Any, **kwargs: Any) -> Any:
        with asked(code):
            return fn(*args, **kwargs)
    return run


# (lowprio.py's own ways into a thread take it along)
lowprio.carry = carried     # type: ignore[attr-defined]


# Every key's text in a language, English where it has none, as long as
# neither file changes: t() is called for every message, and putting two
# thousand texts together each time costs milliseconds on a printer
_merged: Dict[str, Tuple[Any, Any, Dict[str, Any]]] = {}


# The thread reading the texts as Pushraker starts, while it does
_reading: Optional[threading.Thread] = None


def warm() -> None:
    """The texts of Pushraker's language read now, on a thread of their
    own: the first message would otherwise read some 3,000 of them on
    Moonraker's event loop. At normal priority, unlike everything else: a
    message that needs one meanwhile waits for it, and at nice 19 on a
    busy printer it could wait far longer than the reading takes."""
    global _reading
    if _reading is not None or (_current in _merged and ENGLISH in _cache):
        return

    def read() -> None:
        global _reading
        try:
            _texts(_current)
        except Exception as e:
            logging.warning("[pushraker] languages: %s", e)
        finally:
            _reading = None
    thread = threading.Thread(target=read, name="pushraker texts",
                              daemon=True)
    _reading = thread
    try:
        thread.start()
    except RuntimeError:        # (shutting down, or no thread to be had)
        _reading = None


async def ready(code: Any) -> str:
    """The language `code` about to be Pushraker's (listed()'s answer): its
    texts read first, at low priority, while the one before is still said."""
    code = listed(code)
    await lowprio.run(_texts, code)
    return code


def _texts(code: str) -> Dict[str, Any]:
    """texts(), not to be changed by whoever asks."""
    reading = _reading
    if reading is not None and reading is not threading.current_thread():
        try:
            reading.join()      # (not read a second time, here)
        except RuntimeError:    # (just about to start)
            pass
    english, lang = load(ENGLISH), load(code)
    had = _merged.get(code)
    if had is not None and had[0] is english and had[1] is lang:
        return had[2]
    if english is not None and (lang is None or lang is english):
        out = english.texts
    else:
        out = dict(english.texts) if english is not None else {}
        if lang is not None:
            out.update(lang.texts)
    _merged[code] = (english, lang, out)
    return out


def texts(code: Optional[str] = None) -> Dict[str, Any]:
    """Every key's text in `code` (this Pushraker's language if not said),
    English where the language has none."""
    return dict(_texts(known(code if code is not None else _current)))


def state(code: Optional[str] = None) -> Tuple[Any, ...]:
    """What a page served in `code` depends on, besides the page: the same
    as before, and a page filled in earlier is still right."""
    code = known(code if code is not None else _current)

    def stamp(path: str) -> int:
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return 0
    # (the folder's own time: a language added or removed)
    return (code, _current, stamp(_path(ENGLISH)), stamp(_path(code)),
            stamp(LOCALES_DIR))


def _fill(text: str, values: Dict[str, Any]) -> str:
    return re.sub(r"\{([a-z_][a-z0-9_]*)\}",
                  lambda m: str(values[m.group(1)])
                  if m.group(1) in values else m.group(0), text)


def t(key: str, _lang: Optional[str] = None, **values: Any) -> str:
    """The text for `key`, with {name} filled in from `values`. A text
    that counts takes n=. A key nothing has a text for comes back as the
    key (tools/locales.py check keeps that from shipping)."""
    code = known(_lang if _lang is not None else saying())
    text = _texts(code).get(key, key)
    if isinstance(text, list):
        lang = load(code)
        rule = lang.plural_rule if lang is not None and isinstance(
            lang.texts.get(key), list) else "one-other"
        text = _counted(text, rule, values)
    if code == ENGLISH:
        return _fill(text, values)
    out = Text(_fill(text, values))
    out.english = t(key, ENGLISH, **{k: in_english(v)
                                     for k, v in values.items()})
    return out


def _counted(forms: List[str], rule: str, values: Dict[str, Any]) -> str:
    """The form of a text that counts, for the number in values["n"]."""
    try:
        at = PLURALS[rule](abs(int(values.get("n", 0))))
    except (TypeError, ValueError):
        at = len(forms) - 1
    return forms[min(at, len(forms) - 1)]


# ---- a harness's or plugin's own texts -----------------------------------
# A harness or plugin is downloaded on its own, and may run on a Pushraker
# older or newer than the one it was made with. So its texts come with it:
# <its folder>/locales/<its id>.pot (the English source, for translators
# and tools/locales.py) and one <language>.po per language, keys starting
# with its id ("afc.offline"). Its code has each text's English beside
# its key, and that is what is said when there is no translation, no
# locales folder, or a language file that can't be read:
#
#     T = i18n.extension("afc")
#     T("afc.offline", "AFC went offline.")
#     T("afc.tries", "{n} try", "{n} tries", n=3)
#
# On a Pushraker from before this the import fails, and the plugin uses a
# few lines of its own instead (docs/writing-plugins.md).

# A harness's or plugin's language file, at most (someone else's could be
# any size, and a printer's memory is small)
EXTENSION_MAX = 512 * 1024
_folders: Dict[str, str] = {}
# id -> (language, file's time, its texts): the language in use, no other
# is kept. None: a file that can't be read (not tried again at every text)
_extension_cache: Dict[str, Tuple[str, int, Optional[Language]]] = {}
# The same for the language a request asked for (?lang=)
_extension_asked: Dict[str, Tuple[str, int, Optional[Language]]] = {}


class Text(str):
    """A translated text that still knows its English (in_english: logs
    are in English)."""
    english: str = ""


def in_english(said: Any) -> str:
    """A text, or an exception raised with one, in English: for a log."""
    if isinstance(said, BaseException) and len(said.args) == 1 \
            and isinstance(said.args[0], Text):
        said = said.args[0]
    return said.english if isinstance(said, Text) else str(said)


def register(ext_id: str, folder: str) -> None:
    """Where a harness or plugin is, whose texts are in its locales
    folder (extensions.py, before its code is loaded)."""
    if _folders.get(ext_id) != folder:
        release(ext_id)
        _folders[ext_id] = folder


def release(ext_id: str) -> None:
    """A harness or plugin removed or replaced: its texts let go."""
    _folders.pop(ext_id, None)
    _extension_cache.pop(ext_id, None)
    _extension_asked.pop(ext_id, None)


def _extension_language(ext_id: str, code: str) -> Optional[Language]:
    folder = _folders.get(ext_id)
    if not folder:
        return None
    cache = _extension_cache if code == _current else _extension_asked
    path = os.path.join(folder, "locales", code + ".po")
    try:
        st = os.stat(path)
    except OSError:
        cache.pop(ext_id, None)
        return None
    had = cache.get(ext_id)
    if had and had[:2] == (code, st.st_mtime_ns):
        return had[2]
    lang = None
    try:
        if st.st_size <= EXTENSION_MAX:
            with open(path, encoding="utf-8-sig") as f:
                lang = Language(code, *read_po(f))
    except Exception:
        # (someone else's file: whatever is wrong with it, English)
        lang = None
    cache[ext_id] = (code, st.st_mtime_ns, lang)
    return lang


def extension(ext_id: str) -> Callable[..., str]:
    """T(key, english, english plural, **values) for one harness or
    plugin: the text in Pushraker's language, else the English given. A
    missing or broken translation never raises."""
    def text(_key: str, _english: str, _many: str = "",
             **values: Any) -> str:
        said = _counted([_english, _many], "one-other", values) \
            if _many else _english
        code = saying()
        if code == ENGLISH:
            return _fill(said, values)
        english = _fill(said, {k: in_english(v) for k, v in values.items()})
        try:
            lang = _extension_language(ext_id, code)
            got = lang.texts.get(_key) if lang is not None else None
            if lang is None or not got:
                return _fill(said, values)
            if isinstance(got, list):
                got = _counted(got, lang.plural_rule, values)
            out = Text(_fill(got, values))
        except Exception:
            return english
        out.english = english
        return out
    return text


def safe_html(text: str) -> str:
    """A text for putting into HTML: escaped, its <b>...</b> kept."""
    return html.escape(text, quote=True).replace(
        "&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")


def _bytewise(text: str) -> str:
    """A text as UTF-8, each byte as one character."""
    return text.encode("utf-8").decode("latin-1")


def fill(page: str, code: Optional[str] = None,
         as_bytes: bool = False) -> str:
    """Every [[t:key]] in `page` filled in. as_bytes: the page is UTF-8
    read as latin-1 (see _bytewise), and so is what comes back."""
    all_texts = _texts(known(code if code is not None else _current))

    def one(m: "re.Match[str]") -> str:
        text = all_texts.get(m.group(1), m.group(1))
        if isinstance(text, list):
            text = text[-1]
        text = safe_html(text)
        return _bytewise(text) if as_bytes else text
    return RX_TOKEN.sub(one, page)


# The page's own T('key', {name: ...}): the same rules as t() above. TH
# is T for putting into HTML (escaped, <b> kept)
SCRIPT = r"""
(function () {
    var I = window.PUSHRAKER_I18N;
    var PLURAL = {
        /*PLURALS*/
    };
    function esc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function form(key, vars) {
        var s = I.texts[key];
        if (s === undefined) return key;
        if (Array.isArray(s)) {
            var n = Math.abs(parseInt(vars && vars.n, 10) || 0);
            var rule = PLURAL[I.plurals[key] || 'one-other'];
            s = s[Math.min(rule(n), s.length - 1)];
        }
        return s;
    }
    // In a language written right to left, a value put into a text (a
    // printer's name, an address) is set apart with Unicode's isolates: it
    // reads its own way, and the sentence round it keeps its order
    function apart(s) { return I.dir === 'rtl' && /[^\d\s]/.test(s) ? '\u2068' + s + '\u2069' : String(s); }
    function fill(s, vars, as) {
        return s.replace(/\{([a-z_][a-z0-9_]*)\}/g, function (m, k, at) {
            if (!vars || !(k in vars)) return m;
            // (a sentence that starts with a value is still one of this
            // language's: a mark first, for where the text decides)
            return (at || I.dir !== 'rtl' ? '' : '\u200f') + apart(as(vars[k] == null ? '' : vars[k]));
        });
    }
    window.T = function (key, vars) { return fill(form(key, vars), vars, String); };
    window.T.apart = apart;
    // (the text's own <b> is kept; one in a value, a printer's name, is
    // shown as it is written)
    window.TH = function (key, vars) {
        return fill(esc(form(key, vars)).replace(/&lt;b&gt;/g, '<b>').replace(/&lt;\/b&gt;/g, '</b>'), vars, esc);
    };
})();
""".replace("/*PLURALS*/", ",\n        ".join(
    f"'{name}': function (n) {{ return Number({rule}); }}"
    for name, (_forms, rule) in PLURAL_FORMS.items()))


def localize(page: str, code: Optional[str] = None,
             only: Optional[str] = None, as_bytes: bool = False) -> str:
    """A page as it is served: every [[t:key]] filled in (escaped for
    HTML), the page's language and direction set, and the texts, the list
    of languages and T() handed to its script (window.PUSHRAKER_I18N).

    only: a small page served apart from the settings page (the login,
    the camera's page): its script gets the texts whose keys start with
    this, and no list of languages; "" for a page without texts in its
    script, which gets no script at all.

    as_bytes: as fill's (for a large page: a quarter of the memory)."""
    code = known(code if code is not None else _current)
    lang = load(code)
    page = fill(page, code, as_bytes)
    direction = lang.direction if lang is not None else "ltr"
    page = re.sub(r"<html lang=\"[^\"]*\"( dir=\"[^\"]*\")?>",
                  f'<html lang="{code}" dir="{direction}">', page, count=1)
    if only == "":
        return page
    own = lang.texts if lang is not None else {}
    # (what only Python says stays here: keys "srv.")
    sent = {k: v for k, v in _texts(code).items()
            if (k.startswith(only) if only else not k.startswith(SERVER))}
    rule = lang.plural_rule if lang is not None else "one-other"
    boot = "<script>window.PUSHRAKER_I18N=%s;%s</script>" % (json.dumps({
        "language": code, "dir": direction,
        # (Pushraker's own language: what the language list shows, when
        # this page was asked for in another with ?<argument>)
        "chosen": _current,
        "languages": [] if only else languages(),
        "texts": sent,
        # (a text that counts, shown in English for want of a
        # translation, counts as English does)
        "plurals": {k: rule if isinstance(own.get(k), list) else "one-other"
                    for k, v in sent.items() if isinstance(v, list)},
    }, ensure_ascii=False).replace("</", "<\\/"), SCRIPT)
    if as_bytes:
        boot = _bytewise(boot)
    return page.replace("<head>", "<head>" + boot, 1) \
        if "<head>" in page else boot + page


# On a printer, the language is kept in a file of its own beside
# Pushraker's other data (standalone keeps it in standalone.json)
FILE = "pushraker.language"


def read_file(folder: str) -> str:
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8") as f:
            return known(f.read(32).strip())
    except (OSError, ValueError):   # (ValueError: a damaged file)
        return ENGLISH


def write_file(folder: str, code: str) -> None:
    tmp = os.path.join(folder, FILE + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(known(code) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(folder, FILE))
