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
(X-Language-Name), which way it reads (X-Text-Direction: ltr or rtl) and
how it counts (X-Plural-Rule, one of PLURALS below; Plural-Forms is there
too, for the tools).

A language whose header has X-Url-Argument (Klingon's: klingon) isn't in
the language list and can't be made Pushraker's language. A page opened
with that argument in its address (.../?klingon) is served in it, that
once, for that browser only.

In a page a text is written [[t:key]]; the page is filled in when it is
served (localize()), so it never shows empty or half-translated. The
page's script has T('key', {name: ...}) for the texts it builds itself
(TH for one put into HTML). In Python it is t("key", name=...).

A text may hold <b>...</b> and nothing else of HTML: everything else in
a translation is shown as written, never run.
"""

from __future__ import annotations

import html
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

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

# How a language counts: the form's place in msgstr[...] for n
PLURALS: Dict[str, Callable[[int], int]] = {
    # (one form for every number)
    "other": lambda n: 0,
    # 1 file, 2 files
    "one-other": lambda n: 0 if n == 1 else 1,
    # Polish: 1 plik, 2 pliki, 5 plików
    "polish": lambda n: 0 if n == 1 else (
        1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2),
}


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


def _unquote(s: str) -> str:
    s = s.strip()
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        raise ValueError(f"not a quoted text: {s!r}")
    return json.loads(s)


def quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def parse_po(text: str) -> Tuple[Dict[str, str], List[Entry]]:
    """A .po or .pot file: its header and its entries, in the file's
    order. Raises ValueError on a line that isn't gettext's."""
    entries: List[Entry] = []
    cur, field, index = Entry(), "", 0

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

    def close() -> None:
        nonlocal cur, field
        if field:
            entries.append(cur)
        cur, field = Entry(), ""
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        try:
            if not line:
                close()
            elif line.startswith("#."):
                cur.note.append(line[2:].strip())
            elif line.startswith("#,"):
                cur.fuzzy = cur.fuzzy or "fuzzy" in [
                    f.strip() for f in line[2:].split(",")]
            elif line.startswith("#|"):
                m = re.match(r'#\|\s*msgid\s+(".*")$', line)
                if m:
                    cur.previous = _unquote(m.group(1))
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
                    close()
                field, index = m.group(1), int(m.group(2) or 0)
                put(_unquote(m.group(3)))
        except ValueError as e:
            raise ValueError(f"line {n}: {e}")
    close()
    header: Dict[str, str] = {}
    if entries and not entries[0].key and not entries[0].source:
        for line in "".join(entries[0].text).splitlines():
            name, _, value = line.partition(":")
            if value:
                header[name.strip()] = value.strip()
        entries = entries[1:]
    return header, entries


class Language:
    """A language's file, read: its name, direction, counting and texts."""

    def __init__(self, code: str, header: Dict[str, str],
                 entries: List[Entry]) -> None:
        self.code = code
        self.name = header.get("X-Language-Name") or code
        self.direction = "rtl" if header.get(
            "X-Text-Direction", "").lower() == "rtl" else "ltr"
        rule = header.get("X-Plural-Rule", "one-other")
        self.plural_rule = rule if rule in PLURALS else "one-other"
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
                    self.texts[e.key] = list(forms)
            else:
                text = e.text[0] if e.text and code != ENGLISH else (
                    e.source if code == ENGLISH else "")
                if text:
                    self.texts[e.key] = text


_cache: Dict[str, Tuple[int, Language]] = {}
_current = ENGLISH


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
        with open(path, encoding="utf-8") as f:
            header, entries = parse_po(f.read())
    except (OSError, ValueError):
        return None
    if code == ENGLISH:
        header = dict(header, **{"X-Language-Name": "English",
                                 "X-Plural-Rule": "one-other"})
    lang = Language(code, header, entries)
    _cache[code] = (stamp, lang)
    return lang


_heads: Dict[str, Tuple[int, Optional[Language]]] = {}


def _head(code: str) -> Optional[Language]:
    """A language's header alone: its name, direction and argument, not
    its texts. The list of languages needs no more, and reading every
    language's thousands of texts for it would cost a printer time and
    memory. None: not a gettext file."""
    path = _path(code)
    try:
        stamp = os.stat(path).st_mtime_ns
        had = _heads.get(code)
        if had is not None and had[0] == stamp:
            return had[1]
        lines: List[str] = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    if lines:
                        break
                    continue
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
    their own names: [{"code", "name", "dir"}]."""
    out = [{"code": lang.code, "name": lang.name, "dir": lang.direction}
           for lang in _all() if not lang.url_argument]
    out.sort(key=lambda x: x["name"].lower())
    return [{"code": ENGLISH, "name": "English", "dir": "ltr"}] + out


def known(code: Any) -> str:
    """`code` if it is a language there is, else English."""
    code = str(code or "")
    return code if code != ENGLISH and load(code) is not None else ENGLISH


def set_language(code: Any) -> str:
    """This Pushraker's language from now on (English if there's no such
    language). What it was set to."""
    global _current
    code = known(code)
    lang = _head(code) if code != ENGLISH else None
    # (a language only for ?<argument> pages is never Pushraker's own)
    _current = ENGLISH if lang is None or lang.url_argument else code
    # Its texts are read on a low-priority thread now, so that the first
    # message or page to need them doesn't read them on Moonraker's event
    # loop
    try:
        lowprio.POOL.submit(_texts, _current)
    except RuntimeError:        # (shutting down)
        pass
    return _current


def language() -> str:
    return _current


# Every key's text in a language, English where it has none, as long as
# neither file changes: t() is called for every message, and putting two
# thousand texts together each time costs milliseconds on a printer
_merged: Dict[str, Tuple[Any, Any, Dict[str, Any]]] = {}


def _texts(code: str) -> Dict[str, Any]:
    """texts(), not to be changed by whoever asks."""
    english, lang = load(ENGLISH), load(code)
    had = _merged.get(code)
    if had is not None and had[0] is english and had[1] is lang:
        return had[2]
    out = dict(english.texts) if english is not None else {}
    if lang is not None and lang.code != ENGLISH:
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
    code = known(_lang if _lang is not None else _current)
    text = _texts(code).get(key, key)
    if isinstance(text, list):
        lang = load(code)
        rule = lang.plural_rule if lang is not None and isinstance(
            lang.texts.get(key), list) else "one-other"
        try:
            at = PLURALS[rule](abs(int(values.get("n", 0))))
        except (TypeError, ValueError):
            at = len(text) - 1
        text = text[min(at, len(text) - 1)]
    return _fill(text, values)


def safe_html(text: str) -> str:
    """A text for putting into HTML: escaped, its <b>...</b> kept."""
    return html.escape(text, quote=True).replace(
        "&lt;b&gt;", "<b>").replace("&lt;/b&gt;", "</b>")


def fill(page: str, code: Optional[str] = None) -> str:
    """Every [[t:key]] in `page` filled in."""
    all_texts = _texts(known(code if code is not None else _current))

    def one(m: "re.Match[str]") -> str:
        text = all_texts.get(m.group(1), m.group(1))
        if isinstance(text, list):
            text = text[-1]
        return safe_html(text)
    return RX_TOKEN.sub(one, page)


# The page's own T('key', {name: ...}): the same rules as t() above. TH
# is T for putting into HTML (escaped, <b> kept)
SCRIPT = r"""
(function () {
    var I = window.PUSHRAKER_I18N;
    var PLURAL = {
        'other': function (n) { return 0; },
        'one-other': function (n) { return n === 1 ? 0 : 1; },
        'polish': function (n) { return n === 1 ? 0 : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? 1 : 2); }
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
    function fill(s, vars, as) {
        return s.replace(/\{([a-z_][a-z0-9_]*)\}/g, function (m, k) { return vars && k in vars ? as(vars[k] == null ? '' : vars[k]) : m; });
    }
    window.T = function (key, vars) { return fill(form(key, vars), vars, String); };
    // (the text's own <b> is kept; one in a value, a printer's name, is
    // shown as it is written)
    window.TH = function (key, vars) {
        return fill(esc(form(key, vars)).replace(/&lt;b&gt;/g, '<b>').replace(/&lt;\/b&gt;/g, '</b>'), vars, esc);
    };
})();
"""


def localize(page: str, code: Optional[str] = None,
             only: Optional[str] = None) -> str:
    """A page as it is served: every [[t:key]] filled in (escaped for
    HTML), the page's language and direction set, and the texts, the list
    of languages and T() handed to its script (window.PUSHRAKER_I18N).

    only: a small page served apart from the settings page (the login,
    the camera's page): its script gets the texts whose keys start with
    this, and no list of languages; "" for a page without texts in its
    script, which gets no script at all."""
    code = known(code if code is not None else _current)
    lang = load(code)
    page = fill(page, code)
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
    return page.replace("<head>", "<head>" + boot, 1) \
        if "<head>" in page else boot + page


# On a printer, the language is kept in a file of its own beside
# Pushraker's other data (standalone keeps it in standalone.json)
FILE = "pushraker.language"


def read_file(folder: str) -> str:
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8") as f:
            return known(f.read(32).strip())
    except OSError:
        return ENGLISH


def write_file(folder: str, code: str) -> None:
    tmp = os.path.join(folder, FILE + ".part")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(known(code) + "\n")
    os.replace(tmp, os.path.join(folder, FILE))
