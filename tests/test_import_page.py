#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_quiet_page.py): Import… on Custom
notifications, with unsaved changes on the page too, and where what it
says is seen; the state of a condition in the editor.

  python3 tests/test_import_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_quiet_page as Q  # noqa: E402

P = Q.P
check, browser, opened, shot = Q.check, Q.browser, Q.opened, Q.shot
CUSTOM = {"pushraker_notification": 1, "kind": "custom", "name": "Every5th",
          "notification": {"evaluate": "layer",
                           "when": "job.layer % 5 == 0",
                           "title": "Layer {{ job.layer }}"}}
STOCK = {"pushraker_notification": 1, "kind": "stock", "id": "complete",
         "notification": {"title": "Imported title", "priority": "high"}}
NAMES = """[...document.querySelectorAll('#nt-crows tr[data-crow] .nt-name')]
    .map(n => n.textContent.replace('✕', '').trim())"""
# What the page says about an import, where it can be seen
SAID = """[...document.querySelectorAll('#bk-status, #nt-import-said, '
    + '#pr-status')].filter(n => n.offsetParent && n.textContent)
    .map(n => [n.id, n.textContent])"""
IMPORTED = "✓ Imported on this page: check the notification, then Save & Apply"


def tab(pg, name):
    pg.evaluate("n => document.querySelector(`.tb-tab[data-tab='${n}']`)"
                ".click()", name)
    pg.wait_for_timeout(250)


def pick(pg, data, name="file.json", button="#nt-import-custom"):
    """Import…, and this file."""
    with pg.expect_file_chooser(timeout=3000) as f:
        pg.click(button)
    f.value.set_files({"name": name, "mimeType": "application/json",
                       "buffer": data if isinstance(data, bytes)
                       else json.dumps(data).encode()})
    pg.wait_for_timeout(700)


def yes(pg):
    pg.wait_for_function("!document.getElementById('nx-yes').disabled",
                         timeout=8000)
    pg.click("#nx-yes")
    pg.wait_for_timeout(1200)


def unsaved(pg):
    """Changes of several kinds, none saved."""
    tab(pg, "general")
    pg.fill("#nt-name", "Renamed")
    tab(pg, "stock")
    Q.tick(pg, "started")


def there(pg):
    return pg.evaluate("""() => [document.getElementById('nt-name').value,
        document.querySelector("#nt-rows tr[data-row='started'] "
        + "td[data-st] input[type=checkbox]").checked,
        document.getElementById('pr-unsaved').offsetParent !== null]""")


def test_import(url, p):
    print("Import… on Custom notifications")
    b = browser(p)
    try:
        pg = opened(b, url)
        Q.add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        pg.fill("#dp-table input[data-chan-of]", "topic")
        Q.save(pg)
        tab(pg, "custom")
        pick(pg, CUSTOM)
        yes(pg)
        check("nothing unsaved: imported, and said beside the button",
              "Every5th" in " ".join(pg.evaluate(NAMES))
              and pg.evaluate(SAID) == [["nt-import-said", IMPORTED]],
              (pg.evaluate(NAMES), pg.evaluate(SAID)))
        # With unsaved changes: this one itself, and others
        unsaved(pg)
        was = there(pg)
        check("unsaved changes are there", was[0] == "Renamed" and was[2],
              was)
        tab(pg, "custom")
        pick(pg, dict(CUSTOM, name="Second"))
        yes(pg)
        names = " ".join(pg.evaluate(NAMES))
        check("a custom one with unsaved changes: imported beside the one "
              "that isn't saved yet", "Every5th" in names
              and "Second" in names, names)
        check("...every other change still there, unsaved",
              there(pg) == was, (was, there(pg)))
        check("...and said beside the button", pg.evaluate(SAID) == [
            ["nt-import-said", IMPORTED]], pg.evaluate(SAID))
        shot(pg, "import-1200")
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(200)
        box = pg.evaluate("""['nt-import-custom', 'nt-import-said'].map(i =>
            document.getElementById(i).getBoundingClientRect())
            .map(r => [r.left, r.right, r.bottom])""")
        check("...on a phone too, all of it", box[1][0] >= 0
              and box[1][1] <= 390 - 16, box)
        shot(pg, "import-390")
        pg.set_viewport_size({"width": 1280, "height": 900})
        pick(pg, STOCK)
        yes(pg)
        names = " ".join(pg.evaluate(NAMES))
        check("a stock one: imported, the custom ones and the other changes "
              "stay", there(pg) == was and "Every5th" in names
              and "Second" in names and pg.evaluate(SAID)
              == [["nt-import-said", IMPORTED]],
              (there(pg), names, pg.evaluate(SAID)))
        pick(pg, {"pushraker_backup": 1, "printers": {}}, "backup.json")
        check("a backup: only once they are saved, said beside the button",
              pg.evaluate(SAID) == [["nt-import-said",
                                     "⚠️ Save or discard your changes "
                                     "first"]]
              and not pg.evaluate("!!document.querySelector("
                                  "'.pr-modal.open')"), pg.evaluate(SAID))
        shot(pg, "import-backup-unsaved-1200")
        # Picked on a tab with no place of its own: by Save & Apply
        tab(pg, "stock")
        pg.set_input_files("#bk-file", {
            "name": "b.json", "mimeType": "application/json",
            "buffer": b'{"pushraker_backup": 2, "printers": []}'})
        pg.wait_for_timeout(400)
        check("...on another tab: beside Save & Apply", pg.evaluate(SAID)
              == [["pr-status", "⚠️ Save or discard your changes first"]],
              pg.evaluate(SAID))
        tab(pg, "custom")
        for data, name, want in (
                (b"no json", "a.json", "a.json"),
                (b'{"pushraker_notification": 1, "x": "' + b"y" * 200001
                 + b'"}', "big.json", "too big for a notification file"),
                (b" " * 2000001, "huge.json", "too big for a backup"),
                (dict(STOCK, id="nonsense"), "odd.json",
                 "Can't import odd.json")):
            pick(pg, data, name)
            got = pg.evaluate(SAID)
            check(f"{name}: why not, beside the button", len(got) == 1
                  and got[0][0] == "nt-import-said" and want in got[0][1],
                  got)
        # From General: there
        tab(pg, "pk-general" if pg.locator(
            ".tb-tab[data-tab='pk-general']").count() else "general")
        pg.evaluate("document.querySelector('#bk-restore')"
                    ".closest('[data-panel]').dataset.panel")
        tab(pg, pg.evaluate("document.querySelector('#bk-restore')"
                            ".closest('[data-panel]').dataset.panel"))
        pick(pg, dict(CUSTOM, name="Third"), button="#bk-restore")
        yes(pg)
        check("the button on General: said there", pg.evaluate(SAID)
              == [["bk-status", IMPORTED]], pg.evaluate(SAID))
        text = Q.save(pg)
        c = pg.evaluate(Q.CONFIG, "")
        check("saved: all of it", [x["name"] for x in c["custom"]]
              == ["Every5th", "Second", "Third"] and c["name"] == "Renamed"
              and c["templates"]["complete"]["title"] == "Imported title"
              and c["rows"]["complete"]["priority"] == "high"
              and bool(c["rows"]["started"]["to"]) == was[1],
              (text, c["custom"]))
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_state_line(url, p):
    print("The editor: a condition's state and its \"for 3 minutes\"")
    b = browser(p)
    try:
        for width in (1200, 390):
            pg = opened(b, url, width)
            tab(pg, "custom")
            pg.click("#nt-add-custom")
            pg.wait_for_timeout(500)
            pg.fill("#pr-cname", "Warm")
            pg.evaluate("""() => { const c = document.querySelector(
                '#pr-cm-when .cm-content'); if (c) c.focus();
                else document.getElementById('pr-when').focus(); }""")
            pg.keyboard.type("bed.temperature > 500 for 3 minutes")
            pg.wait_for_timeout(1800)
            at = pg.evaluate("""[...document.querySelectorAll('#pr-now > *')]
                .map(n => { const r = n.getBoundingClientRect();
                return [n.textContent, r.left, r.right, r.top]; })""")
            check(f"{width} px: the state, then the time to its right on the "
                  "same line, apart", len(at) == 2 and at[0][0] == (
                      "State: False") and "3 minutes" in at[1][0]
                  and at[0][3] == at[1][3] and at[1][1] - at[0][2] >= 20
                  and at[1][2] <= width, at)
            pg.locator("#pr-custom").scroll_into_view_if_needed()
            shot(pg, f"state-line-{width}", "#pr-custom")
            check("no script error", not pg.errors, pg.errors)
            pg.close()
    finally:
        b.close()


def test_other_printer(p):
    print("Standalone: imported onto another printer, with unsaved changes "
          "on both")
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = opened(b, url + "p/alpha/")

        def go(pid):
            pg.click(f"[data-printer-dot='{pid}']")
            pg.wait_for_timeout(1200)
        for pid, name in (("beta", "OnBeta"), ("alpha", "OnAlpha")):
            go(pid)
            tab(pg, "custom")
            pick(pg, dict(CUSTOM, name=name))
            yes(pg)
        pick(pg, dict(CUSTOM, name="Across"))
        pg.select_option("#nx-into", "beta")
        pg.wait_for_timeout(900)
        yes(pg)
        names = pg.evaluate(NAMES)
        said = pg.evaluate(SAID)
        check("on the other printer, beside its own unsaved one",
              pg.evaluate("window.PUSHRAKER_PRINTER") == "beta"
              and [n.split(".")[-1] for n in names] == ["OnBeta", "Across"],
              names)
        check("...and said where it can be seen", len(said) == 1
              and said[0][1] == IMPORTED, said)
        go("alpha")
        tab(pg, "custom")
        check("...the first printer's unsaved one stays there",
              [n.split(".")[-1] for n in pg.evaluate(NAMES)] == ["OnAlpha"],
              pg.evaluate(NAMES))
        # A stock one onto the other printer
        pick(pg, STOCK)
        pg.select_option("#nx-into", "beta")
        pg.wait_for_timeout(900)
        yes(pg)
        Q.save(pg)
        a, z = (pg.evaluate(Q.CONFIG, x) for x in ("alpha", "beta"))
        check("saved: each on its own printer",
              [[x["name"] for x in c["custom"]] for c in (a, z)]
              == [["OnAlpha"], ["OnBeta", "Across"]]
              and z["templates"]["complete"]["title"] == "Imported title"
              and "complete" not in a["templates"],
              (a["custom"], z["custom"], a["templates"], z["templates"]))
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        srv.kill()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "serve_page.py"),
         str(P.free_port())],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        url = srv.stdout.readline().strip()
        if not url.startswith("http"):
            print("FAIL  the test server didn't start")
            sys.exit(1)
        time.sleep(0.5)
        with sync_playwright() as p:
            try:
                browser(p).close()
            except Exception as e:
                print(f"skipped: no Chrome or Chromium ({e})")
                P.must_run()
                return
            test_import(url, p)
            test_state_line(url, p)
            test_other_printer(p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
