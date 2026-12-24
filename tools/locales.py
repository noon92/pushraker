#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker's language files (src/pushraker/locales), kept in step.

    python3 tools/locales.py check     what is wrong, if anything (exit 1)
    python3 tools/locales.py sync      every language file brought up to
                                       the source file

The English source is locales/pushraker.pot. A language is locales/<code>.po.

check finds: a key the code uses that the source file doesn't have; a key
in the source file nothing uses; a key twice; a language file with a key
the source doesn't have, or whose {names} aren't the source's; a
translation with no "fuzzy" flag whose English has changed since.

sync, for every language file: adds the keys it lacks (empty, so English
shows); drops the keys the source dropped; and where a key's English
changed, flags the translation "fuzzy" and keeps the English it was made
from ("#| msgid"), so a reviewer sees what moved. It never writes a
translation.

A machine translation nobody has reviewed carries "#, fuzzy" and the
comment "Machine translated." (i18n.py). mark() below is how a tool or an
assistant that fills a translation in flags it.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Dict, List, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src", "pushraker")
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import i18n  # noqa: E402

MACHINE = "Machine translated."
RX_NAMES = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
# How the code names a key: {t:key} in a page, T('key' / TH('key' in its
# script, t("key" in Python
RX_USES = (i18n.RX_TOKEN,
           re.compile(r"\bTH?\(\s*['\"]([a-z0-9][a-z0-9_.-]*)['\"]"),
           re.compile(r"\bi18n\.t\(\s*['\"]([a-z0-9][a-z0-9_.-]*)['\"]"))


def used_keys(root: str = SRC) -> Set[str]:
    out: Set[str] = set()
    for folder, _dirs, files in os.walk(root):
        if "__pycache__" in folder or folder.endswith("locales"):
            continue
        for name in files:
            if not name.endswith((".py", ".html", ".js")) \
                    or name == "i18n.py":
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                text = f.read()
            for rx in RX_USES:
                out.update(rx.findall(text))
    return out


def read(path: str) -> Tuple[Dict[str, str], List[i18n.Entry]]:
    with open(path, encoding="utf-8") as f:
        return i18n.parse_po(f.read())


def write(path: str, header: Dict[str, str], entries: List[i18n.Entry],
          source: bool = False) -> None:
    out = ['msgid ""', 'msgstr ""']
    out += [i18n.quote(f"{k}: {v}\n") for k, v in header.items()]
    for e in entries:
        out.append("")
        out += [f"#. {n}" for n in e.note]
        if not source:
            out += [f"# {c}" for c in e.comment]
            if e.fuzzy:
                out.append("#, fuzzy")
            if e.previous:
                out.append(f"#| msgid {i18n.quote(e.previous)}")
        out.append(f"msgctxt {i18n.quote(e.key)}")
        out.append(f"msgid {i18n.quote(e.source)}")
        if e.source_plural:
            out.append(f"msgid_plural {i18n.quote(e.source_plural)}")
            forms = e.text if not source else ["", ""]
            out += [f"msgstr[{i}] {i18n.quote(s)}"
                    for i, s in enumerate(forms or ["", ""])]
        else:
            out.append("msgstr " + i18n.quote(
                e.text[0] if e.text and not source else ""))
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    os.replace(tmp, path)


def mark(entry: i18n.Entry) -> None:
    """This entry's translation is a machine's, not yet reviewed."""
    entry.fuzzy = True
    if MACHINE not in entry.comment:
        entry.comment.append(MACHINE)


def language_files(folder: str = i18n.LOCALES_DIR) -> List[str]:
    return sorted(os.path.join(folder, n) for n in os.listdir(folder)
                  if n.endswith(".po"))


def check(folder: str = i18n.LOCALES_DIR, root: str = SRC) -> List[str]:
    wrong: List[str] = []
    _h, source = read(os.path.join(folder, i18n.SOURCE))
    by_key: Dict[str, i18n.Entry] = {}
    for e in source:
        if e.key in by_key:
            wrong.append(f"{i18n.SOURCE}: {e.key} is there twice")
        if not e.key or not e.source:
            wrong.append(f"{i18n.SOURCE}: an entry without a key or a text")
        by_key[e.key] = e
    used = used_keys(root)
    wrong += [f"{k}: used in the code, not in {i18n.SOURCE}"
              for k in sorted(used - set(by_key))]
    wrong += [f"{k}: in {i18n.SOURCE}, used nowhere"
              for k in sorted(set(by_key) - used)]
    for path in language_files(folder):
        name = os.path.basename(path)
        try:
            header, entries = read(path)
        except ValueError as e:
            wrong.append(f"{name}: {e}")
            continue
        for want in ("Language", "X-Language-Name", "X-Text-Direction",
                     "X-Plural-Rule"):
            if not header.get(want):
                wrong.append(f"{name}: its header has no {want}")
        if header.get("X-Plural-Rule") not in i18n.PLURALS:
            wrong.append(f"{name}: no such X-Plural-Rule")
        seen: Set[str] = set()
        for e in entries:
            src = by_key.get(e.key)
            if src is None:
                wrong.append(f"{name}: {e.key} isn't in {i18n.SOURCE}")
                continue
            if e.key in seen:
                wrong.append(f"{name}: {e.key} is there twice")
            seen.add(e.key)
            if e.source != src.source and not e.fuzzy \
                    and any(e.text):
                wrong.append(f"{name}: {e.key}: the English changed and "
                             "the translation isn't flagged (run sync)")
            want_names = set(RX_NAMES.findall(
                src.source + src.source_plural))
            for form in e.text:
                if form and set(RX_NAMES.findall(form)) - want_names:
                    wrong.append(f"{name}: {e.key}: a {{name}} the English "
                                 "doesn't have")
            if (MACHINE in e.comment) and not e.fuzzy:
                wrong.append(f"{name}: {e.key}: says machine translated "
                             "but isn't flagged fuzzy")
        wrong += [f"{name}: {k} is missing (run sync)"
                  for k in sorted(set(by_key) - seen)]
    return wrong


def sync(folder: str = i18n.LOCALES_DIR) -> List[str]:
    """Every language file brought up to the source. What changed."""
    said: List[str] = []
    _h, source = read(os.path.join(folder, i18n.SOURCE))
    for path in language_files(folder):
        name = os.path.basename(path)
        header, entries = read(path)
        had = {e.key: e for e in entries}
        out: List[i18n.Entry] = []
        for src in source:
            e = had.pop(src.key, None)
            if e is None:
                e = i18n.Entry()
                e.key = src.key
                said.append(f"{name}: + {src.key}")
            elif (e.source, e.source_plural) != (src.source,
                                                 src.source_plural):
                if any(e.text):
                    e.previous = e.source
                    e.fuzzy = True
                    said.append(f"{name}: ~ {src.key} (English changed)")
            e.source, e.source_plural = src.source, src.source_plural
            e.note = list(src.note)
            out.append(e)
        said += [f"{name}: - {k}" for k in had]
        write(path, header, out)
    return said


def main(argv: List[str]) -> int:
    what = argv[1] if len(argv) > 1 else "check"
    if what == "sync":
        for line in sync():
            print(line)
        return 0
    if what == "check":
        wrong = check()
        for line in wrong:
            print(line)
        return 1 if wrong else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
