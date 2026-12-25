#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The docs against the program: what they give to copy or look up is what
the code has (nginx's lines, the installers' options, the notifications'
ids, a harness's attributes), every page has its breadcrumb line, and
every link between them leads somewhere. No network, no printer.

  python3 tests/test_docs.py
"""

import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, HERE)

from pushraker import printers, selfupdate, settings, webpage  # noqa: E402

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def pages():
    return sorted(glob.glob(os.path.join(ROOT, "docs", "**", "*.md"),
                            recursive=True))


def anchors(text):
    """The anchors GitHub gives a page's headings, and its own <a id>."""
    out = set(re.findall(r'<a id="([^"]+)"', text))
    for h in re.findall(r"^#{1,6} +(.+?) *$", re.sub(
            r"```.*?```", "", text, flags=re.S), re.M):
        h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h).replace("`", "")
        slug = re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-")
        n, name = 0, slug
        while name in out:
            n += 1
            name = f"{slug}-{n}"
        out.add(name)
    return out


def run_pages_tests():
    print("Docs: every page")
    bad = [os.path.relpath(p, ROOT) for p in pages()
           if os.path.basename(p) != "design.md"
           and not re.match(r"\[Pushraker\]\((\.\./)+README\.md\) › ",
                            open(p, encoding="utf-8").read())]
    check("a breadcrumb line first (docs/design.md, Docs)", not bad, bad)
    broken = []
    for p in pages() + [os.path.join(ROOT, "README.md"),
                        os.path.join(ROOT, "CONTRIBUTING.md")]:
        text = open(p, encoding="utf-8").read()
        for to in re.findall(r"\]\(([^)\s]+)\)", re.sub(
                r"```.*?```", "", text, flags=re.S)):
            if re.match(r"[a-z]+:", to):
                continue
            path, _, at = to.partition("#")
            full = os.path.normpath(os.path.join(os.path.dirname(p), path)) \
                if path else p
            if not os.path.exists(full) or (
                    at and full.endswith(".md") and at not in anchors(
                        open(full, encoding="utf-8").read())):
                broken.append(f"{os.path.relpath(p, ROOT)}: {to}")
    check("every link between them leads somewhere", not broken, broken)


def run_facts_tests():
    print("Docs: what they say is what the program has")
    other = read("docs", "printers", "other-klipper.md")
    block = re.search(r"```nginx\n(.*?)```", other, re.S)
    check("nginx's lines by hand are the ones install writes",
          block is not None and block.group(1) == webpage.page_location(),
          block and block.group(1))
    # An option only `python -m pushraker install` has, said without it
    one = set(re.findall(r'add_argument\("(--[\w-]+)"',
                         read("install", "install.py")))
    said = set(re.findall(r"^- Add `(--[\w-]+)", other, re.M))
    check("an option to \"add\" is one the one-command installer has too",
          said <= one, sorted(said - one))
    files = read("docs", "notification-files.md")
    ids = set(re.findall(r"^\| `(\w+)` \| ", files, re.M))
    check("notification files: every notification's id",
          set(settings.ROW_IDS) <= ids, sorted(set(settings.ROW_IDS) - ids))
    guide = read("docs", "porting-guide.md")
    names = [n for n in vars(printers.Printer) if not n.startswith("_")
             and n not in ("MMU_SENSORS", "ace_mod")]
    missing = [n for n in names if not re.search(rf"\b{n}\b", guide)]
    check("porting guide: every attribute a harness can set", not missing,
          missing)
    values = read("docs", "printers", "bambu-lab.md")
    check("Bambu Lab: the external spool by the name templates have",
          "`printer.external_spool`" in values
          and "mmu.ams.external" not in values)
    ntfy = read("docs", "destinations.md")
    check("ntfy: every command for its container runs in it", not re.search(
        r"(?<!exec -it ntfy )\bntfy (user|access|token) ", ntfy))
    updates = read("docs", "guide.md")
    check("Updates: an install that never checks has its row",
          "source" not in selfupdate.CHECKABLE
          and "| A plugin of Zmod, Kiln OS or the FLSUN T1 |" in updates)


def english(key):
    m = re.search(r'msgctxt "' + re.escape(key) + r'"\nmsgid "(.*)"\n',
                  read("src", "pushraker", "locales", "pushraker.pot"))
    return m.group(1).replace('\\"', '"') if m else ""


def run_page_tests():
    print("Docs: the settings page's names and defaults")
    guide = read("docs", "guide.md")
    menu = guide.split("## The settings page")[1].split("\n## ")[0]
    tabs = [english("nav.tab." + k) for k in (
        "general", "printer", "plugins", "history", "about",
        "printer_general", "buttons", "stock", "custom")]
    said = [re.sub(r"\s+", " ", x) for x in re.findall(
        r"\*\*([^*]+)\*\*", menu)]
    missing = [x for x in tabs if x not in said]
    check("the guide's list of the menu has every tab",
          all(tabs) and not missing, missing or tabs)
    contents = guide.split("\n## In this guide\n\n")[1].split("\n\n")[0]
    heads = [h for h in re.findall(r"^## (.+)$", guide, re.M)
             if h not in ("In this guide", "Standalone (off the printer)",
                          "Sections on other pages")]
    links = set(re.findall(r"\]\(#([\w-]+)\)", contents))
    missing = [h for h in heads if not anchors("## " + h) & links]
    check("the guide's contents line has every section after it",
          not missing, missing)
    notes = read("docs", "notifications.md")
    # (Printer: every row but those named in its text is off)
    part = notes.split("\n## Printer\n")[1].split("\n### ")[0]
    text = part.split("\n|")[0]
    on = [r[1] for r in settings.ROWS if r[6] == "printer" and r[3]]
    off = [r[1] for r in settings.ROWS if r[6] == "printer" and not r[3]]
    check("Printer: what is on by default isn't said to be off",
          on and all(f"**{n}**" in text and f"{n} (off)" not in part
                     for n in on)
          and all(f"{n} (off)" in part for n in off), text)
    for page in ("configuration-file.md", "notification-files.md"):
        line = next((x for x in read("docs", page).splitlines()
                     if re.match(r"\| `_?buttons` \|", x)), "")
        missing = [k for k in settings.NOTE_BUTTON_KINDS
                   if f"`{k}`" not in line]
        check(f"{page}: everything a notification's button can open",
              line and not missing, missing)
    tip = english("edit.js1.set.button")
    missing = [k for k in settings.NOTE_BUTTON_KINDS
               if not re.search(rf"\b{k}\b", tip)]
    check("...and the editor's ?", tip and not missing, missing)
    code = "0002-0532-0000-0001"
    titles = json.loads(read("harnesses", "snapmaker_u1",
                             "exception_en-GB.json"))
    title = titles[code[5:]].split("_")[0]
    check("the example of an error code has that code's text",
          f"`{code}: {title}`" in re.sub(r"\s+", " ", notes))


if __name__ == "__main__":
    run_pages_tests()
    run_facts_tests()
    run_page_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
