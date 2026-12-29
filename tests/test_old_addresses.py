#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What released versions open on GitHub's main branch is still in this
tree: the installers' commands, the guide links of their settings pages
(with their headings), the files their programs download. Read from every
v* tag (without the tags there is nothing to compare: skipped). No network.

  python3 tests/test_old_addresses.py          # the test
  python3 tests/test_old_addresses.py --list   # every address, and its tags
"""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from test_docs import anchors  # noqa: E402

REPO = r"noon92/pushraker"
# github.com/<repo>/blob/main/<path>, raw.githubusercontent.com/<repo>/main/<path>
RX_MAIN = re.compile(
    r"(?:github\.com/" + REPO + r"/(?:blob|raw|tree)|"
    r"raw\.githubusercontent\.com/" + REPO + r")/(?:refs/heads/)?"
    r"(?:main|HEAD)/([\w./-]+(?:#[\w-]+)?)")
# What reads or shows addresses: not the tests
WHERE = ("README.md", "CONTRIBUTING.md", "Dockerfile", "install.py", "docs",
         "install", "bespok3d", "packaging", "harnesses", "plugins", "shims",
         "src", ".github")

# Gone for good, on purpose: a review's notes, a folder of the build, a
# picture of a page that no longer looks like that
NOT_KEPT = {"docs/review-0.5.md", "bespok3d",
            "docs/screenshots/notifications.png",
            # The BMCU-Klipper plugin (26 Dec 2026: AFC runs the BMCU)
            "plugins/bmcu/__init__.py", "plugins/bmcu/plugin.json",
            # The Moonraker connector's web client, now Pushraker's own
            # (src/pushraker/webclient.py). 0.5.0b1 and b2 download it from
            # their own tag; b3 has it in its package
            "harnesses/moonraker/tornado_http.py"}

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


def git(*args):
    r = subprocess.run(["git", "-C", ROOT] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


def page_links(html):
    """The guide links a settings page puts together itself."""
    out = set()
    # Its headings' names, and the page each is on (0.5: GUIDE_AT)
    at = re.search(r"const GUIDE_AT = \{(.*?)\};", html, re.S)
    pages = {a or b: to for a, b, to in re.findall(
        r"(?:'([\w-]+)'|(\w+)): *'([^']+)'", at.group(1))} if at else {}
    names = re.findall(r'data-guide="([\w-]+)"', html)
    names += re.findall(r"guide(?:Link|Href)\('([\w-]+)'", html)
    names += re.findall(r"\bGUIDE(?: \+ '|\})#([\w-]+)", html)
    own = re.search(r"const PROVIDER_GUIDE = \{(.*?)\};", html, re.S)
    if own:
        names += re.findall(r"\['([\w-]+)'", own.group(1))
    for name in set(names) | set(pages):
        out.add("docs/" + pages.get(name, "guide.md#" + name))
    out.update("docs/" + to for to in re.findall(
        r"\$\{(?:\w+\.)?DOCS\}([\w./#-]+)", html))
    out.update("docs/" + to for to in re.findall(
        r"\bDOCS \+ '([\w./#-]+)'", html))
    # (guide.md#' + one of two names)
    for two in re.findall(r"guide\.md#'\s*\+ \([^?;]*\? ([^;]*)\);", html):
        out.update("docs/" + pages.get(n, "guide.md#" + n)
                   for n in re.findall(r"'([\w-]+)'", two))
    return out


def guide_names(code):
    """The headings the program names for the page's value list."""
    return re.findall(r'"guide": "([\w-]+)"', code)


def doc_links(tag):
    """What the docs link to among themselves: read on main then, and
    kept in bookmarks and posts since."""
    out = set()
    for page in git("ls-tree", "-r", "--name-only", tag, "README.md",
                    "docs/").splitlines():
        if not page.endswith(".md") or page in NOT_KEPT:
            continue
        for to in re.findall(r"\]\(([^)\s]+)\)", git(
                "show", f"{tag}:{page}")):
            path, hash_, heading = to.partition("#")
            if not re.match(r"[a-z]+:", to):
                out.add((os.path.normpath(os.path.join(
                    os.path.dirname(page), path)) if path else page)
                    + hash_ + heading)
    return out - NOT_KEPT


def addresses(tag):
    """The paths on main (with a heading) this release can open."""
    out = doc_links(tag)
    for line in git("grep", "-hE", r"noon92/pushraker/", tag, "--",
                    *WHERE).splitlines():
        out.update(RX_MAIN.findall(line))
    # (the standalone page is put together with this one)
    html = git("show", tag + ":src/pushraker/web/index.html") + \
        git("show", tag + ":src/pushraker/standalone/home.html")
    code = git("show", tag + ":src/pushraker/component.py")
    # (the page looks these up as it does its own)
    out |= page_links(html + "".join(
        f'\ndata-guide="{n}"' for n in guide_names(code)))
    if "/codemirror/" in code or '"codemirror/{file}"' in code:
        out.update(["codemirror/pushraker-codemirror.js",
                    "codemirror/LICENSE.txt"])
    listed = git("show", tag + ":src/pushraker/extensions.json")
    if listed:
        out.add("src/pushraker/extensions.json")
        ext = git("show", tag + ":src/pushraker/extensions.py")
        if "extensions-history.json" in ext:
            out.add("extensions-history.json")
        for x in json.loads(listed)["extensions"]:
            folder = {"harness": "harnesses", "plugin": "plugins"}[x["kind"]]
            out.update(f"{folder}/{x['id']}/{f}" for f in x["files"])
            if x.get("docs"):
                out.add("docs/" + x["docs"])
    return {a.rstrip(".") for a in out if not a.endswith("/")} - NOT_KEPT


def is_here(address):
    path, _, heading = address.partition("#")
    full = os.path.join(ROOT, path)
    if not os.path.exists(full):
        return False
    if not heading:
        return True
    with open(full, encoding="utf-8") as f:
        return heading in anchors(f.read())


def main():
    print("Old addresses: what the released versions open on main")
    tags = git("tag", "--list", "v*").split()
    if not tags:
        print("  skipped: no tags here (git fetch --tags)")
        return 0
    asked = {}
    for tag in tags:
        for a in addresses(tag):
            asked.setdefault(a, []).append(tag)
    if "--list" in sys.argv:
        for a in sorted(asked):
            print(f"{'  ' if is_here(a) else '! '}{a}  "
                  f"({asked[a][0]} to {asked[a][-1]})")
        return 0
    # (found at all: a reader that finds nothing passes everything)
    for a in ("install.py", "install/install.py", "docs/guide.md#templates",
              "docs/guide.md#ntfy-server", "docs/plugins.md#helixscreen",
              "docs/pushraker-values.md#mmu", "extensions-history.json",
              "codemirror/pushraker-codemirror.js"):
        check(f"read from the tags: {a}", a in asked)
    gone = {a: f"{t[0]} to {t[-1]}" for a, t in sorted(asked.items())
            if not is_here(a)}
    check(f"all {len(asked)} are in this tree", not gone, gone)
    print(f"{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
