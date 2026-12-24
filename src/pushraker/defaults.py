# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The default templates: templates/<notification>.title.j2 and
templates/<notification>.j2 (the contents), in English.

In another language their words are replaced piece by piece
(default_texts.py says which), the Jinja around them staying as it is. A
notification with a text the language doesn't have, or one that can't be
used (a {name} missing, a brace that would be read as Jinja), is in
English as a whole: never half and half, and never one that fails."""

import functools
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import default_texts, i18n

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
RX_PIECE = re.compile(r"\[\[(?:([sn]):)?(srv\.tpl\.[a-z0-9_.-]+)\]\]")
RX_NAME = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


@functools.lru_cache(maxsize=None)
def english(key: str) -> Optional[Tuple[str, str]]:
    """(title, contents) for a notification in English, or None when it
    has none."""
    try:
        with open(os.path.join(HERE, f"{key}.title.j2"),
                  encoding="utf-8") as f:
            title = f.read().strip("\n")
        with open(os.path.join(HERE, f"{key}.j2"), encoding="utf-8") as f:
            body = f.read().rstrip("\n")
    except OSError:
        return None
    return title, body


def default(key: str, code: Optional[str] = None
            ) -> Optional[Tuple[str, str]]:
    """(title, contents) for a notification in `code` (Pushraker's own
    language if not said), or None when it has none. Each is made once
    (forget() when a language file was changed)."""
    code = i18n.language() if code is None else code
    return english(key) if code == i18n.ENGLISH else _in(key, code)


@functools.lru_cache(maxsize=512)
def _in(key: str, code: str) -> Optional[Tuple[str, str]]:
    plain = english(key)
    if plain is None or i18n.known(code) == i18n.ENGLISH:
        return plain
    try:
        return translated(key, code)
    except Untranslated as e:
        # (a text there isn't yet: nothing wrong)
        logging.debug("[pushraker] %s in %s: English (%s)", key, code, e)
    except Exception as e:
        logging.warning("[pushraker] %s in %s: English (%s)", key, code, e)
    return plain


def forget() -> None:
    """The templates and texts are read again."""
    english.cache_clear()
    _in.cache_clear()


class Untranslated(Exception):
    """The language has no text for this one."""


def problem(entry_text: str, english_text: str) -> str:
    """What makes a translation unusable in a template ("" nothing): it
    has to hold every {name} the English has, once or more, and no other
    brace."""
    want, got = set(RX_NAME.findall(english_text)), set(
        RX_NAME.findall(entry_text))
    if want - got:
        return "{%s} is missing" % sorted(want - got)[0]
    if got - want:
        return "{%s} isn't in the English" % sorted(got - want)[0]
    if re.search(r"[{}]", RX_NAME.sub("", entry_text)):
        return "a { or } that isn't part of a {name}"
    if "#" in english_text and "#" not in entry_text:
        return "# (the toolhead's number) is missing"
    if "\n" in entry_text:
        return "a line break"
    return ""


def _forms_problem(forms: List[str], source: List[str]) -> str:
    """The same, of a text that counts: {n} may be left out (a word for
    the number: "a pause")."""
    for f in forms:
        bad = problem(f + " {n}", source[-1] + " {n}")
        if bad:
            return bad
    return ""


def _quoted(text: str) -> str:
    """A text as Jinja's (and Python's) quoted string."""
    return json.dumps(text, ensure_ascii=False)


def fill(piece: str, names: Dict[str, str], lang: i18n.Language,
         source: i18n.Language) -> str:
    """What a piece of default_texts gives in `lang`: its keys' texts,
    their {names} as the Jinja they stand for."""
    def one(m: "re.Match[str]") -> str:
        how, key = m.group(1), m.group(2)
        was, text = source.texts.get(key), lang.texts.get(key)
        if was is None:
            raise KeyError(f"{key}: no such text")
        if text is None:
            raise Untranslated(key)
        if how == "n":
            if not isinstance(text, list) or not isinstance(was, list):
                raise ValueError(f"{key}: not a text that counts")
            wrong = _forms_problem(text, was)
            if wrong:
                raise ValueError(f"{key}: {wrong}")
            return ", ".join(_quoted(f) for f in text) \
                + f', rule="{lang.plural_rule}"'
        if isinstance(text, list) or isinstance(was, list):
            raise ValueError(f"{key}: a text that counts")
        wrong = problem(text, was)
        if wrong:
            raise ValueError(f"{key}: {wrong}")
        return _quoted(text) if how == "s" else RX_NAME.sub(
            lambda n: fill(names[n.group(1)], names, lang, source), text)
    return RX_PIECE.sub(one, piece)


def words(template: str, parts: List[default_texts.Part],
          source: i18n.Language) -> List[Tuple[int, int, str, Dict[str, str]]]:
    """Where each piece is in an English template: (from, to, what goes
    there, its names), in order. ValueError for one that isn't there, or
    that overlaps another."""
    out: List[Tuple[int, int, str, Dict[str, str]]] = []
    comments = [m.span() for m in re.finditer(r"\{#.*?#\}", template, re.S)]
    for part in parts:
        text, names = part[0], part[1]
        old = part[2] if len(part) > 2 else fill(text, names, source, source)
        at, seen = template.find(old), 0
        while at >= 0:
            end = at + len(old)
            if not any(a <= at < b for a, b in comments):
                seen += 1
                out.append((at, end, text, names))
            at = template.find(old, end)
        if not seen:
            raise ValueError(f"not in the template: {old!r}")
    out.sort(key=lambda x: x[0])
    for a, b in zip(out, out[1:]):
        if b[0] < a[1]:
            raise ValueError(f"two pieces in one place: {a[2]!r}, {b[2]!r}")
    return out


def translated(key: str, code: str) -> Tuple[str, str]:
    """A notification's default in `code`. Raises when a text is missing
    or can't be used, or when what comes out isn't a template."""
    from . import engine
    plain = english(key)
    lang, source = i18n.load(code), i18n.load(i18n.ENGLISH)
    if plain is None or lang is None or source is None:
        raise Untranslated("no such language")
    made: List[str] = []
    for template, parts in zip(plain, default_texts.TEXTS[key]):
        out, at = [], 0
        for start, end, text, names in words(template, parts, source):
            out += [template[at:start], fill(text, names, lang, source)]
            at = end
        made.append("".join(out) + template[at:])
        bad = engine.check(made[-1])
        if bad:
            raise ValueError(bad)
    return made[0], made[1]


def edited(key: str, tpl: Dict[str, Any]) -> bool:
    """Whether a notification's words (title or contents) are the user's
    own, not a default's."""
    return (tpl.get("title"), tpl.get("contents")) != default(key)
