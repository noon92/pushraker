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

from pushraker import extensions, mute, printers  # noqa: E402
from pushraker import selfupdate, settings, webpage  # noqa: E402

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
    other = read("docs", "install-klipper.md")
    block = re.search(r"```nginx\n(.*?)```", other, re.S)
    check("nginx's lines by hand are the ones install writes",
          block is not None and block.group(1) == webpage.page_location(),
          block and block.group(1))
    said = re.search(r"\. ([^.]+) have no printers to add", " ".join(
        read("docs", "plugins.md").split()))
    every = [m["name"] for m in (json.load(open(f, encoding="utf-8"))
             for f in glob.glob(os.path.join(ROOT, "plugins", "*",
                                             "plugin.json")))
             if m.get("global")]
    check("plugins: every one with no printers to add is named",
          said is not None and all(n in said.group(1) for n in every)
          and " and " in said.group(1), said and said.group(1))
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
    page = read("docs", "third-party.md").lower()
    pips = re.findall(r'^    "([A-Za-z0-9-]+)', read("pyproject.toml").split(
        "\ndependencies = [")[1].split("]")[0], re.M) + ["aiohttp", "tornado"]
    for f in glob.glob(os.path.join(ROOT, "*", "*", "*.json")):
        pips += re.findall(r'"pip": "([A-Za-z0-9-]+)', open(
            f, encoding="utf-8").read())
    missing = sorted({p for p in pips if f"| [{p.lower()} " not in page})
    check("third-party software: every library Pushraker installs",
          len(set(pips)) >= 8 and not missing, (sorted(set(pips)), missing))
    # Every connector that talks to a printer in its own way says what it
    # sends (docs/design.md)
    own = [os.path.dirname(f) for f in glob.glob(os.path.join(
        ROOT, "harnesses", "*", "harness.json"))
        if json.load(open(f, encoding="utf-8")).get("connector")
        == os.path.basename(os.path.dirname(f))
        and os.path.basename(os.path.dirname(f)) != "moonraker"]
    silent = [os.path.basename(d) for d in own if not os.path.isfile(
        os.path.join(d, "NOTICE.md")) or "\n## Requests sent\n" not in
        read("harnesses", os.path.basename(d), "NOTICE.md")]
    check("every connector's NOTICE.md lists the requests it sends",
          len(own) >= 5 and not silent, (own, silent))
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
    sections = re.split(r"^(##+) (.+)$", ntfy, flags=re.M)
    steps = {"discord_dm": "As a direct message",
             "discord": "In a server channel", "email": "Email",
             "homeassistant": "Home Assistant", "ntfy": "ntfy",
             "telegram": "Telegram", "webhook": "Webhook", "bark": "Bark",
             "gotify": "Gotify", "matrix": "Matrix", "mqtt": "MQTT", "pushover": "Pushover",
             "signal": "Signal", "slack": "Slack",
             "apprise": "Other (Apprise address)"}
    check("destinations: every type has its section",
          set(steps) == set(settings.DEST_TYPES),
          sorted(set(steps) ^ set(settings.DEST_TYPES)))
    body = {n: " ".join(t.split())
            for n, t in zip(sections[2::3], sections[3::3])}

    def saved(text):
        # Right after the first Send Test, not somewhere in the section
        # (Discord's direct messages are saved without a test)
        _, test, after = text.partition("**Send Test**")
        return "**Save & Apply**" in (after[:120] if test else text)
    unsaved = sorted(n for n in [*steps.values(), "ntfy server"]
                     if not saved(body.get(n, "")))
    check("destinations: every type's steps end in Save & Apply (Send Test "
          "saves nothing)", not unsaved, unsaved)
    # Telegram, to a group: what the page says of a saved destination
    asked = []
    find = settings.telegram_find_chat
    try:
        def group(v):
            if v["provider"] == "telegram" and not v["telegram_chat"]:
                asked.append(v["dest_id"])
                v["telegram_chat"] = "-100222"
            return ""
        settings.telegram_find_chat = group
        dest = {"type": "telegram", "enabled": True,
                "secret": "123456789:" + "A" * 35}
        now = settings.validate({"enabled": True, "destinations": [
            dict(dest, id="old", name="Old", telegram_chat="111"),
            dict(dest, id="new", name="New")],
            "dest_channels": {"old": "", "new": ""}},
            settings.defaults("U1", []), None)
        settings.dest_lookups(now)
    finally:
        settings.telegram_find_chat = find
    check("Telegram: an emptied Channel isn't looked up again, a new "
          "destination's is", asked == ["new"]
          and "doesn't make Pushraker look for the group" in body["Telegram"],
          asked)
    updates = read("docs", "updates.md")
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


# Each harness as the docs name it (a regular expression). A new harness
# is added here, and then to every list it belongs in
CENTAURI_2 = r"Centauri (?:Carbon )?2|Elegoo Centauri(?! Carbon)"
CENTAURI = r"Centauri(?! (?:Carbon )?2)"
NAMED = {
    "snapmaker_u1": "Snapmaker U1", "creality": "Creality Hi",
    "qidi": "Qidi Q2", "flashforge": "Flashforge", "flsun_t1": "FLSUN",
    "elegoo_neptune4": "Neptune 4", "elegoo_centauri": CENTAURI,
    "elegoo_centauri2": CENTAURI_2, "bambu_a1": "Bambu Lab",
    "bambu_p1": "Bambu Lab", "bambu_p2s": "Bambu Lab",
    "bambu_x1": "Bambu Lab", "bambu_x2d": "Bambu Lab",
    "bambu_h2": "Bambu Lab", "anycubic_kobra3": "Anycubic Kobra",
    "anycubic_kobra4": "Anycubic Kobra",
    "anycubic_kobra_s1": "Anycubic Kobra", "marlin_generic": "Marlin",
    "prusa_coreone": "Prusa", "prusa_mk4": "Prusa", "prusa_xl": "Prusa",
    "prusa_mini": "Prusa"}
# A harness whose answer depends on what the printer has: a printer with it
FIXTURES = {"flashforge": "objects-flashforge-creator5-zmod.json",
            "flsun_t1": "objects-flsun-t1-pro.json"}


def harnesses():
    """{id: a printer of that harness}, every harness there is."""
    extensions.REGISTRY.install_dir = None
    out = {}
    for ext_id in sorted(os.listdir(os.path.join(ROOT, "harnesses"))):
        cls = extensions.REGISTRY.harness_class(ext_id)
        if cls is None:
            continue
        objects = []
        if ext_id in FIXTURES:
            got = json.loads(read("tests", "fixtures", FIXTURES[ext_id]))
            objects = got.get("objects", got) if isinstance(got, dict) else got
            objects = list(objects)
        out[ext_id] = cls(objects)
    return out


def between(text, start, end):
    m = re.search(re.escape(start) + r"(.*?)" + re.escape(end), text, re.S)
    return " ".join(m.group(1).split()) if m else ""


def run_names_tests(found):
    print("Docs: the notifications' names in the tables")
    rows = {r[0]: (r[2], r[1]) for r in settings.ROWS}
    # The page calls an MMU what the printer's owners call it (mmuWord)
    words = sorted({p.mmu_word for p in found.values() if p.humidity_object})
    humid = {rows["mmu_humid"][1].replace("MMU", w) for w in words}
    names = {label: icon for icon, label in rows.values()}
    names.update({n: rows["mmu_humid"][0] for n in humid})
    said, wrong = set(), []
    for line in read("docs", "notifications.md").split("\n"):
        cell = line.split("|")[1].strip() if line.startswith("| ") else ""
        icon, _, rest = cell.partition(" ")
        if not rest or icon.isascii():
            continue
        for name in re.sub(r" \(off\)$", "", rest).split(", or "):
            said.add(name)
            if names.get(name) != icon:
                wrong.append(f"{icon} {name}")
    check("every one in a table of notifications.md is the page's", not wrong,
          wrong)
    missing = sorted(label for rid, (_, label) in rows.items()
                     if rid != "mmu_humid" and label not in said)
    check("...and every notification is in one", not missing, missing)
    check(f"...the humidity one by each printer's name for it ({words})",
          len(humid) > 0 and humid <= said, sorted(humid - said))
    listed = dict(re.findall(r"^\| `(\w+)` \| ([^|(]+?)(?: \([^)]*\))? \|",
                             read("docs", "notification-files.md"), re.M))
    wrong = {rid: listed[rid] for rid, (_, label) in rows.items()
             if rid in listed and listed[rid] != label}
    check("notification files: the names beside the ids",
          "started" in listed and not wrong, wrong)


def run_printer_lists_tests(found):
    print("Docs: the lists of printers are what the harnesses say")
    check("every harness has its name here", set(found) == set(NAMED),
          sorted(set(found) ^ set(NAMED)))
    quiet = read("docs", "quiet.md")
    general = read("docs", "printer-settings.md")
    light = between(general, "| Printer | The light |\n|---|---|\n", "\n\n")
    light = " / ".join(re.findall(r"\| ([^|]+) \| [^|]+ \|(?: |$)", light))

    def has_light(p):
        return bool(p.picture_light or p.light_by_client)

    lists = (
        ("Buttons/links: MFG error page", next((
            x for x in read("docs", "buttons-links.md").split("\n")
            if x.startswith("| MFG error page |")), ""),
         lambda p: bool(p.error_index_url or hasattr(p, "error_index"))),
        ("Maintenance guide", between(
            read("docs", "notifications.md"),
            "on printers whose maker has such a page:", "If you have"),
         lambda p: bool(p.maintenance_url or p.maintenance_urls)),
        ("Mute error codes", between(
            quiet, "Some printers give faults a code:", "On these printers"),
         lambda p: bool(p.fault_code_example)),
        ("the light table", light, has_light),
        ("printers without macros", between(
            read("docs", "print-end-macros.md"),
            "Printers\nwithout Klipper", "don't use macros"),
         lambda p: not p.klipper),
        ("maintenance hours without history", between(
            general, "clearing that history changes nothing.", "don't give"),
         lambda p: not p.klipper),
    )
    for title, text, has in lists:
        wrong = {i: ("left out" if has(p) else "named, without it")
                 for i, p in found.items()
                 if i in NAMED and has(p) != bool(re.search(NAMED[i], text))}
        check(title, bool(text) and not wrong, wrong or "not found")
    codes = quiet.split("\n## Mute error codes\n")[1]
    missing = {i: p.fault_code_example for i, p in found.items()
               if p.fault_code_example
               and f"`{p.fault_code_example}`" not in codes}
    check("Mute error codes: an example of each printer's code", not missing,
          missing)
    table = read("docs", "installation.md")
    table = "\n".join(x for x in table.split("\n") if x.startswith("| ["))
    missing = [i for i, n in NAMED.items() if not re.search(n, table)]
    check("installation.md: a row for every harness's printer", not missing,
          missing)
    # Compare printers: rows that a harness's own settings decide
    columns = {
        "Snapmaker U1": ["snapmaker_u1"], "Creality Hi": ["creality"],
        "Qidi Q2": ["qidi"], "Flashforge": ["flashforge"],
        "FLSUN T1": ["flsun_t1"], "Elegoo Neptune 4": ["elegoo_neptune4"],
        "Other Klipper printers": [], "Marlin": ["marlin_generic"],
        "Elegoo Centauri": ["elegoo_centauri", "elegoo_centauri2"],
        "Anycubic Kobra": [i for i in found if i.startswith("anycubic_")],
        "Prusa": [i for i in found if i.startswith("prusa_")],
        "Bambu Lab": [i for i in found if i.startswith("bambu_")]}
    check("Compare printers: every harness is in a column",
          sorted(sum(columns.values(), [])) == sorted(found),
          sorted(set(found) - set(sum(columns.values(), []))))
    # {row: (its table's columns, its cells)}
    rows, head = {}, []
    for line in read("docs", "printers.md").split("\n"):
        if not line.startswith("| "):
            continue
        first, *got = [c.strip() for c in line.split("|")[1:-1]]
        if not first:
            head = [re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", c) for c in got]
        else:
            rows[first] = (head, got)
    for row, has in (
            ("Turn on light for pictures", has_light),
            ("AMS or ACE humidity high", lambda p: bool(p.humidity_object)),
            ("On the printer itself", lambda p: p.klipper),
            ("**MFG error page** button", lambda p: bool(
                p.error_index_url or hasattr(p, "error_index"))),
            ("**Maintenance guide** button", lambda p: bool(
                p.maintenance_url or p.maintenance_urls)),
            ("Mute error codes", lambda p: bool(p.fault_code_example))):
        head, got = rows.get(row, ([], []))
        # (other Klipper printers have no harness: Klipper's own is ✅)
        wrong = [c for c, cell in zip(head, got) if cell.startswith(
            ("✅", "🔌")) != (any(has(found[i]) for i in columns.get(c, []))
                            or (c, row) == ("Other Klipper printers",
                                            "On the printer itself"))]
        check(f"Compare printers: {row}",
              len(got) == len(head) and set(head) == set(columns)
              and not wrong, wrong or got)
    # Mute this print through the printer's Moonraker: standalone is never
    # "pushraker" there (that name is the printer's own)
    mute_from = read("docs", "incoming.md")
    check("Mute this print: standalone's name on the printer's Moonraker",
          '"agent": "pushraker"' not in mute_from
          and "/server/extensions/list" in mute_from
          and "`pushraker-`" in mute_from)


def run_mute_tests():
    print("Docs: what a muted print still sends")
    # Each fault as the guide's sentence has it
    said = {"error": "errors", "warning": "warnings", "shutdown": "shutdowns",
            "power_loss": "**Power loss recovery**",
            "print_failure": "**Possible print failure**",
            "disk_full": "**Disk almost full**",
            "driver_hot": "hot stepper driver", "chamber_fault": "chamber",
            "dryer_fault": "dryer heating fault",
            "reconnected": "lost connection"}
    passes = {r[0] for r in settings.ROWS
              if r[6] == "fault" or r[0] in mute.PASS_ROWS}
    text = between(read("docs", "quiet.md"), "Faults still arrive:",
                   "own notifications (its errors")
    missing = sorted(r for r in passes
                     if r not in said or said[r] not in text)
    check("every fault that passes is in Mute this print's list", not missing,
          missing)


if __name__ == "__main__":
    run_pages_tests()
    run_facts_tests()
    run_page_tests()
    FOUND = harnesses()
    run_names_tests(FOUND)
    run_printer_lists_tests(FOUND)
    run_mute_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
