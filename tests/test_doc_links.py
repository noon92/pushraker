#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Every link to the docs, in the software and in the docs themselves,
goes to a page and a heading that are there (GitHub's names for headings:
test_docs.anchors), and to this build's branch. Whether a section is about
what the link stands beside is for a person to judge: SECTIONS below holds
the ones that were wrong once. No network.

  python3 tests/test_doc_links.py          # the test
  python3 tests/test_doc_links.py --list   # every link, and where it is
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

import test_old_addresses as old  # noqa: E402
from pushraker import codemirror, extensions, services  # noqa: E402

PAGE = "src/pushraker/web/index.html"
HOME = "src/pushraker/standalone/home.html"
# github.com/<repo>/blob/<branch>/<path>, raw.githubusercontent.com/<repo>/
# <branch>/<path>: (branch, path#heading)
RX_ANY = re.compile(
    r"(?:github\.com/" + old.REPO + r"/(?:blob|raw|tree)|"
    r"raw\.githubusercontent\.com/" + old.REPO + r")/(?:refs/heads/)?"
    r"([\w.-]+)/([\w./-]+(?:#[\w-]*)?)")
TEXT = (".py", ".html", ".md", ".json", ".cfg", ".conf", ".sh", ".lua",
        ".xml", ".yml", ".toml", ".pot", ".po", ".js", ".txt")
# Not read: what this version doesn't link to by itself (the history has
# every earlier version's)
SKIP = {"extensions-history.json", "codemirror/pushraker-codemirror.js"}
# Links that went to the wrong place: what each has to be about
SECTIONS = {
    "editor": "templates.md#the-editor",
    "custom-notifications": "custom-notifications.md",
    "images": "templates.md#image",
    "obico": "values.md#obico-obico",
    "debug-logging": "troubleshooting.md#debug-logging",
    "discord_dm": "destinations.md#as-a-direct-message",
    "discord": "destinations.md#in-a-server-channel",
}

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}: {str(detail)[:3000]}")


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def files():
    """Everything that is shipped or shown, from the repository's top."""
    for top in old.WHERE:
        full = os.path.join(ROOT, top)
        for p in [full] if os.path.isfile(full) else glob.glob(
                os.path.join(full, "**", "*"), recursive=True) + glob.glob(
                os.path.join(full, "*", ".*")):
            rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
            if os.path.isfile(p) and rel not in SKIP and (
                    p.endswith(TEXT) or os.path.basename(p) == "Dockerfile"):
                yield rel


def guide_at(html):
    block = re.search(r"const GUIDE_AT = \{(.*?)\};", html, re.S).group(1)
    return {a or b: to for a, b, to in re.findall(
        r"(?:'([\w-]+)'|(\w+)): *'([^']+)'", block)}


def guide_names(html):
    """Every name the page looks up (guideHref), from its own code and
    from what the program sends it."""
    names = set(re.findall(r'data-guide="([\w-]+)"', html))
    for args in re.findall(r"guide(?:Href|Link)\(([^)]*)\)", html):
        names.update(re.findall(r"'([\w-]+)'", args))
    tips = re.search(r"const TYPE_TIPS = \{(.*?)\n    \};", html, re.S)
    names.update(re.findall(r"\), '([\w-]+)'\]", tips.group(1)))
    # (a tip's Guide link is its type's: setTypeTip, updateService)
    names.update(services.describe())
    names.update(old.guide_names(read("src/pushraker/component.py")))
    return names


def links():
    """(where, branch or "", path#heading) of every link."""
    out = []
    for f in files():
        for ref, to in RX_ANY.findall(read(f)):
            out.append((f, ref, to.rstrip(".")))
    html = read(PAGE)
    at = guide_at(html)
    for name in sorted(guide_names(html)):
        out.append((f"{PAGE}: {name}", "",
                    "docs/" + at.get(name, "guide.md#" + name)))
    out += [(f"{PAGE}: {n}", "", "docs/" + to) for n, to in at.items()]
    for page in (PAGE, HOME):
        text = read(page)
        out += [(page, "", "docs/" + to) for to in re.findall(
            r"\$\{(?:\w+\.)?DOCS\}([\w./#-]+)", text) + re.findall(
            r"\bDOCS \+ '([\w./#-]+)'", text)]
    for f in glob.glob(os.path.join(ROOT, "plugins", "*", "plugin.json")) + \
            glob.glob(os.path.join(ROOT, "harnesses", "*", "harness.json")):
        with open(f, encoding="utf-8") as h:
            docs = json.load(h).get("docs")
        if docs:
            out.append((os.path.relpath(f, ROOT), "", "docs/" + docs))
    for x in json.loads(read("src/pushraker/extensions.json"))["extensions"]:
        if x.get("docs"):
            out.append((f"the catalogue: {x['id']}", "", "docs/" + x["docs"]))
    out.append(("codemirror.py", "", codemirror.LICENCE))
    # Between the docs: also as HTML (pictures), which test_docs.py skips
    for f in files():
        if not f.endswith(".md"):
            continue
        text = re.sub(r"```.*?```", "", read(f), flags=re.S)
        for to in re.findall(r"\]\(([^)\s]+)\)", text) + re.findall(
                r'(?:href|src)="([^"]+)"', text):
            if re.match(r"[a-z]+:", to):
                continue
            path, hash_, heading = to.partition("#")
            out.append((f, "", (os.path.normpath(os.path.join(
                os.path.dirname(f), path)) if path else f)
                + hash_ + heading))
    return out


def run_links_tests(found):
    print("Docs links: a page and a heading that are there")
    told = {(to) for _, _, to in found}
    # (found at all: a reader that finds nothing passes everything)
    for to in ("docs/templates.md#the-editor", "docs/plugins.md#obico",
               "docs/values.md#obico-obico", "docs/troubleshooting.md#debug-logging",
               "docs/destinations.md#slack", "docs/plugins.md#helixscreen",
               "docs/printers/anycubic-kobra.md#lan-mode",
               "docs/screenshots/buttons-links.png", "install/install.py",
               "docs/porting-guide.md", "docs/adding-support.md"):
        check(f"found: {to}", to in told)
    gone = sorted({f"{f}: {to}" for f, _, to in found
                   if to.endswith("#") or not old.is_here(to)})
    check(f"all {len(told)} are there", not gone, gone)
    at = guide_at(read(PAGE))
    wrong = {n: at.get(n, "guide.md#" + n) for n, to in SECTIONS.items()
             if at.get(n, "guide.md#" + n) != to}
    check("the ones that were wrong once: the section about that thing",
          not wrong, wrong)
    # A link put together in a way this file can't read isn't checked
    html = read(PAGE)
    odd = [a for a in re.findall(r"guideHref\(([^;]*?)\)[;}\"]", html)
           if not re.search(r"'[\w-]+'", a) and a not in (
               "btn.dataset.guide", "anchor")]
    check("every guideHref() names its section", not odd, odd)


def run_branch_tests(found):
    print("Docs links: this build's branch")
    ref = extensions.catalog_ref()
    other = sorted({f"{f}: {r}/{to}" for f, r, to in found
                    if r not in ("", "main", ref)})
    check("none names another branch (after a release: none but main)",
          not other, other)
    # Only docs_address() decides the branch
    own = [f for f in files() if f.startswith("src/") and f.endswith(".py")
           and re.search(r"github\.com/" + old.REPO + r"/(blob|tree)/",
                         read(f))]
    check("the program has main's address in one place",
          own == ["src/pushraker/extensions.py"], own)
    pages = read(PAGE) + read(HOME)
    made = re.findall(r"github\.com/noon92/pushraker/(?:blob|tree)/"
                      r"(?!main/)[^\"'` ]*", pages)
    check("the pages have only main's, which the server puts right",
          not made, made)
    real = extensions.catalog_ref
    try:
        for branch in ("some-branch", ""):
            extensions.catalog_ref = lambda path=None: branch
            reg = extensions.Registry()
            want = "https://github.com/noon92/pushraker/blob/" \
                f"{branch or 'main'}/"
            sent = {x["id"]: x["docs"] for x in reg.overview([])
                    if x["docs"]}
            check(f"{branch or 'a release'}: every plugin's Guide",
                  sent.get("obico") == want + "docs/plugins.md#obico"
                  and all(d.startswith(want) for d in sent.values()), sent)
            got = reg.suggestions(["mmu", "mmu_machine"])
            check("...Learn more, when a printer is added",
                  [x["docs"] for x in got]
                  == [want + "docs/plugins.md#happy-hare"], got)
            got = codemirror.status(reg)["licence_url"]
            check("...CodeMirror's licence", got == want
                  + "plugins/codemirror/LICENSE.txt", got)
            html = extensions.docs_links(pages)
            refs = set(re.findall(
                r"github\.com/noon92/pushraker/blob/([\w-]+)/", html))
            check("...every link in the pages",
                  refs == {branch or "main"}, refs)
    finally:
        extensions.catalog_ref = real


if __name__ == "__main__":
    FOUND = links()
    if "--list" in sys.argv:
        for where, branch, address in sorted(set(FOUND)):
            print(f"{'  ' if old.is_here(address) else '! '}{address}  "
                  f"({where})")
        sys.exit(0)
    run_links_tests(FOUND)
    run_branch_tests(FOUND)
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
