#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): Load example on
Custom notifications. What each one sends: tests/test_examples.py.

  python3 tests/test_example_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_import_page as I  # noqa: E402

P, check, browser, opened, shot = I.P, I.check, I.browser, I.opened, I.shot
OPTIONS = """[...document.querySelectorAll('#nt-example option')].map(o =>
    [o.value, o.textContent, o.disabled])"""
# The editor: its name, condition, title and contents, and the preview's
# error if it has one
EDITOR = """() => [document.getElementById('pr-cname').value,
    document.getElementById('pr-when').value,
    document.getElementById('pr-t-title').value,
    document.getElementById('pr-data-text').value,
    document.getElementById('pr-repeat').value,
    [...document.querySelectorAll('#pr-data .pr-bad')].length]"""
ROW = """['nt-add-custom', 'nt-import-custom', 'nt-example'].map(i => {
    const r = document.getElementById(i).getBoundingClientRect();
    return [r.left, r.right, r.top, r.bottom].map(Math.round); })"""


def load(pg, ident):
    pg.select_option("#nt-example", ident)
    pg.wait_for_function("document.querySelector('#pr-data.open') && "
                         "!document.querySelector('#pr-data.pr-ed-loading')")
    pg.wait_for_timeout(900)


def close(pg, button="#pr-data-cancel"):
    pg.click(button)
    pg.wait_for_timeout(700)


def names(pg):
    return [n.split("✕")[0] for n in pg.evaluate(I.NAMES)]


def test_u1(url, p):
    print("Load example, a printer with a chamber sensor")
    b = browser(p)
    try:
        pg = opened(b, url, 1200)
        I.tab(pg, "custom")
        shot(pg, "examples-tab-1200")
        got = pg.evaluate(OPTIONS)
        check("Load example, then the ten, and Obico's greyed out without its plugin",
              got[0][1] == "Load example" and len(got) == 12
              and [o[0] for o in got if o[2]] == ["obico"], got)
        got = [o for o in got if not o[2]]
        a, i, x = pg.evaluate(ROW)
        check("the three on one line, level, Load example last and a bit "
              "apart", abs(a[2] - x[2]) <= 1 and abs(a[3] - x[3]) <= 1
              and a[1] < i[0] and i[2] == a[2]
              and i[0] - a[1] < x[0] - i[1] < 40, (a, i, x))
        for ident, label, _off in got[1:]:
            load(pg, ident)
            name, when, title, text, _r, bad = pg.evaluate(EDITOR)
            check(f"{label}: the editor, filled in, no error", name
                  and when and "machine.name" in title
                  and text.startswith("{# ") and not bad,
                  (name, when, title, text, bad))
            shot(pg, f"example-{ident}-1200")
            if ident == "chamber":
                check("...with this printer's own sensor",
                      'printer["temperature_sensor cavity"]' in when, when)
            close(pg)
        check("closed without saving: nothing is added, nothing unsaved",
              names(pg) == [] and not pg.evaluate(
                  "document.getElementById('pr-unsaved').offsetParent"),
              names(pg))
        for _ in range(2):
            load(pg, "every_50")
            close(pg, "#pr-data-ok")
        check("saved in the editor, twice: two names", names(pg) == [
            "Every_50_layers", "Every_50_layers_2"], names(pg))
        check("...the drop-down says Load example again", pg.evaluate(
            "document.getElementById('nt-example').value") == "")
        pg.set_viewport_size({"width": 390, "height": 844})
        pg.wait_for_timeout(300)
        boxes = pg.evaluate(ROW)
        check("at 390 px: all of each on the screen, none over another",
              all(r[0] >= 0 and r[1] <= 390 for r in boxes) and all(
                  m[1] <= n[0] or m[3] <= n[2]
                  for m, n in zip(boxes, boxes[1:])), boxes)
        shot(pg, "examples-tab-390")
        for width in (390, 360):
            pg.set_viewport_size({"width": width, "height": 844})
            pg.wait_for_timeout(200)
            a, i, x = pg.evaluate(ROW)
            edge = pg.evaluate("document.querySelector('.nt-add')"
                               ".getBoundingClientRect().right")
            check(f"at {width} px: one line, Load example at the right",
                  abs(a[2] - x[2]) <= 1 and i[2] == a[2] and i[1] < x[0]
                  and edge - x[1] < 16, (a, i, x, edge))
        pg.set_viewport_size({"width": 390, "height": 844})
        load(pg, "nozzle")
        shot(pg, "example-nozzle-390")
        close(pg)
        # At the limit: gone, as + Add is
        for _ in range(18):
            load(pg, "paused")
            close(pg, "#pr-data-ok")
        check("20 custom notifications: neither + Add nor Load example",
              len(names(pg)) == 20 and not pg.locator(
                  "#nt-example, #nt-add-custom").count(), len(names(pg)))
        check("no errors on the page", not pg.errors, pg.errors)
    finally:
        b.close()


def test_p1s(url, p):
    print("Load example, a Bambu Lab P1S (no chamber sensor)")
    b = browser(p)
    try:
        pg = opened(b, url, 1200)
        I.tab(pg, "custom")
        off = [o for o in pg.evaluate(OPTIONS) if o[2] and o[0] != "obico"]
        check("only the chamber's is greyed out, with why", off == [[
            "chamber", "The chamber has been above 60° for 3 minutes "
            "(no chamber sensor)", True]], off)
        load(pg, "nozzle")
        check("another one opens, no error", not pg.evaluate(EDITOR)[5],
              pg.evaluate(EDITOR))
        pg.set_viewport_size({"width": 390, "height": 844})
        shot(pg, "example-nozzle-p1s-390")
        close(pg)
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    for kind, test in (("", test_u1), ("bambu", test_p1s)):
        srv = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "serve_page.py"),
             str(P.free_port())], env=dict(os.environ, SERVE_PRINTER=kind),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            url = srv.stdout.readline().strip()
            if not url.startswith("http"):
                print("FAIL  the test server didn't start")
                sys.exit(1)
            with sync_playwright() as p:
                try:
                    browser(p).close()
                except Exception as e:
                    print(f"skipped: no Chrome or Chromium ({e})")
                    P.must_run()
                    return
                test(url, p)
        finally:
            srv.terminate()
            srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
