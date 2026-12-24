#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker's language files (src/pushraker/locales), kept in step.

    python3 tools/locales.py check     what is wrong, if anything (exit 1)
    python3 tools/locales.py sync      every language file brought up to
                                       the source file

The English source is locales/pushraker.pot. A language is locales/<code>.po.
Each harness and plugin has the same in a locales folder of its own
(harnesses/<id>/locales/<id>.pot and <code>.po); both commands cover them.

check finds: a key the code uses that the source file doesn't have; a key
in the source file nothing uses; a key twice; a language file with a key
the source doesn't have, or whose {names} aren't the source's (one that
is missing too); a default notification text that couldn't be used
(defaults.py); a translation with no "fuzzy" flag whose English has changed since.

For a harness or plugin it also finds: a text whose English in the code (or
in its manifest) isn't the source file's; a key that doesn't start with its
id; a key the code doesn't write out.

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

import ast
import json
import os
import re
import sys
from typing import Any, Dict, Iterator, List, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(HERE, "..", "src", "pushraker")
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import defaults, i18n  # noqa: E402

MACHINE = "Machine translated."
RX_NAMES = re.compile(r"\{([a-z_][a-z0-9_]*)\}")
# How the code names a key: {t:key} in a page, T('key' / TH('key' in its
# script, t("key" in Python
RX_USES = (i18n.RX_TOKEN,
           re.compile(r"\bTH?\(\s*['\"]([a-z0-9][a-z0-9_.-]*)['\"]"),
           re.compile(r"\bi18n\.t\(\s*['\"]([a-z0-9][a-z0-9_.-]*)['\"]"),
           # (a table of texts by key, looked up when one is shown:
           # "srv...." in Python, and default_texts.py's [[srv.tpl....]])
           re.compile(r"[\"\[:](srv\.[a-z0-9_-]+\.[a-z0-9_.-]*[a-z0-9])"
                      r"[\"\]]"))
# A HelixScreen plugin's T("key", "the English" (Lua)
RX_LUA = re.compile(r'\bT\("([a-z0-9_.-]+)",\s*"([^"\\]*)"')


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
    return wrong + _check_languages(folder, by_key, i18n.SOURCE)


def _check_languages(folder: str, by_key: Dict[str, i18n.Entry],
                     source: str) -> List[str]:
    """What's wrong with each language file beside a source file."""
    wrong: List[str] = []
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
                wrong.append(f"{name}: {e.key} isn't in {source}")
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
                names = set(RX_NAMES.findall(form))
                if names - want_names:
                    wrong.append(f"{name}: {e.key}: a {{name}} the English "
                                 "doesn't have")
                # ({n} may be left out of a text that counts: "a file")
                if form and want_names - names - (
                        {"n"} if src.source_plural else set()):
                    wrong.append(f"{name}: {e.key}: a {{name}} of the "
                                 "English is missing")
                if form and e.key.startswith("srv.tpl."):
                    bad = defaults.problem(
                        form + (" {n}" if src.source_plural else ""),
                        src.source + (" {n}" if src.source_plural else ""))
                    if bad:
                        wrong.append(f"{name}: {e.key}: {bad}")
            if (MACHINE in e.comment) and not e.fuzzy:
                wrong.append(f"{name}: {e.key}: says machine translated "
                             "but isn't flagged fuzzy")
        wrong += [f"{name}: {k} is missing (run sync)"
                  for k in sorted(set(by_key) - seen)]
    return wrong


# ---- harnesses and plugins ------------------------------------------------

def extension_folders(root: str = ROOT) -> Iterator[Tuple[str, str]]:
    """(id, folder) of every harness and plugin in the repository."""
    for kind, manifest in (("harnesses", "harness.json"),
                           ("plugins", "plugin.json")):
        top = os.path.join(root, kind)
        for name in sorted(os.listdir(top)) if os.path.isdir(top) else ():
            if os.path.isfile(os.path.join(top, name, manifest)):
                yield name, os.path.join(top, name)


def manifest_of(folder: str) -> Dict[str, Any]:
    for name in ("harness.json", "plugin.json"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    return {}


def manifest_texts(ext_id: str, man: Dict[str, Any]) -> Dict[str, str]:
    """A manifest's texts by key (extensions.Registry.text looks them up).
    Not its name, maker and models: names, the same in every language."""
    out = {k: man.get(k) for k in ("description", "installed_note")}
    covers = man.get("covers") or {}
    out["covers.name"] = covers.get("name")
    for n, m in enumerate(covers.get("models") or [], 1):
        out[f"covers.models.{n}"] = m
    for o in man.get("options") or []:
        for k in ("label", "info"):
            out[f"options.{o.get('id')}.{k}"] = o.get(k)
    return {f"{ext_id}.manifest.{k}": str(v) for k, v in out.items() if v}


def _calls(tree: ast.AST) -> Iterator[Tuple[int, List[ast.expr]]]:
    """Every T(...) and partial(T, ...): its line and T's arguments."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) \
                or not isinstance(node.func, ast.Name):
            continue
        args = node.args
        if node.func.id == "T":
            yield node.lineno, args
        elif node.func.id == "partial" and args and \
                isinstance(args[0], ast.Name) and args[0].id == "T":
            yield node.lineno, args[1:]


def extension_said(ext_id: str, folder: str
                   ) -> Tuple[Dict[str, Tuple[str, str]], List[str]]:
    """The texts a harness or plugin says, key -> (English, its plural or
    ""), from its code and manifest, and what's wrong with them there."""
    out: Dict[str, Tuple[str, str]] = {}
    wrong: List[str] = []

    def add(key: str, text: Tuple[str, str], where: str) -> None:
        if not key.startswith(ext_id + ".") or \
                not i18n.RX_TOKEN.fullmatch(f"[[t:{key}]]"):
            wrong.append(f"{where}: {key}: not a key starting with "
                         f"{ext_id}.")
        if out.setdefault(key, text) != text:
            wrong.append(f"{where}: {key} has two different texts")
    for key, english in manifest_texts(ext_id, manifest_of(folder)).items():
        add(key, (english, ""), f"{ext_id}: its manifest")
    for at, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in ("__pycache__",
                                                      "locales"))
        for name in sorted(names):
            path = os.path.join(at, name)
            where = f"{ext_id}/{os.path.relpath(path, folder)}"
            if name.endswith(".lua"):
                with open(path, encoding="utf-8") as f:
                    for key, english in RX_LUA.findall(f.read()):
                        add(key, (english, ""), where)
            if not name.endswith(".py"):
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for line, args in _calls(tree):
                said = [a.value for a in args if isinstance(a, ast.Constant)
                        and isinstance(a.value, str)]
                if len(said) != len(args) or len(said) not in (2, 3):
                    wrong.append(f"{where}:{line}: T() needs its key and its "
                                 "English written out")
                    continue
                add(said[0], (said[1], said[2] if len(said) > 2 else ""),
                    f"{where}:{line}")
    return out, wrong


def check_extension(ext_id: str, folder: str) -> List[str]:
    said, wrong = extension_said(ext_id, folder)
    here = os.path.join(folder, "locales")
    name = f"{ext_id}.pot"
    by_key: Dict[str, i18n.Entry] = {}
    try:
        for e in read(os.path.join(here, name))[1]:
            if e.key in by_key:
                wrong.append(f"{name}: {e.key} is there twice")
            if not e.note:
                wrong.append(f"{name}: {e.key} has no note for the "
                             "translator")
            by_key[e.key] = e
    except FileNotFoundError:
        # (it says nothing in other languages, and that's allowed)
        return wrong + ([f"{ext_id}: no locales/{name}"] if said else [])
    except ValueError as e:
        return wrong + [f"{name}: {e}"]
    for key in sorted(set(said) | set(by_key)):
        if key not in by_key:
            wrong.append(f"{key}: used by {ext_id}, not in {name}")
        elif key not in said:
            wrong.append(f"{key}: in {name}, used nowhere")
        elif said[key] != (by_key[key].source, by_key[key].source_plural):
            wrong.append(f"{key}: {name} says {by_key[key].source!r}, "
                         f"{ext_id} says {said[key][0]!r}")
    return wrong + [f"{ext_id}: {w}" for w in
                    _check_languages(here, by_key, name)]


def check_extensions(root: str = ROOT) -> List[str]:
    return [w for ext_id, folder in extension_folders(root)
            for w in check_extension(ext_id, folder)]


def translations(ext_id: str, folder: str) -> Dict[str, Dict[str, str]]:
    """The manifest's texts in each language it has: {code: {key: text}},
    for the catalogue (tools/catalog.py), which lists harnesses and
    plugins that aren't downloaded yet."""
    here = os.path.join(folder, "locales")
    keys = set(manifest_texts(ext_id, manifest_of(folder)))
    out: Dict[str, Dict[str, str]] = {}
    for path in language_files(here) if os.path.isdir(here) else ():
        texts = {e.key: e.text[0] for e in read(path)[1]
                 if e.key in keys and e.text and e.text[0]}
        if texts:
            out[os.path.basename(path)[:-3]] = texts
    return out


def sync_extensions(root: str = ROOT) -> List[str]:
    out: List[str] = []
    for ext_id, folder in extension_folders(root):
        here = os.path.join(folder, "locales")
        if os.path.isfile(os.path.join(here, f"{ext_id}.pot")):
            out += [f"{ext_id}: {s}" for s in sync(here, f"{ext_id}.pot")]
    return out


def sync(folder: str = i18n.LOCALES_DIR,
         source_name: str = i18n.SOURCE) -> List[str]:
    """Every language file brought up to the source. What changed."""
    said: List[str] = []
    _h, source = read(os.path.join(folder, source_name))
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
        for line in sync() + sync_extensions():
            print(line)
        return 0
    if what == "check":
        wrong = check() + check_extensions()
        for line in wrong:
            print(line)
        return 1 if wrong else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
