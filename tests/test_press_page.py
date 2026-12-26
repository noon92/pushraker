#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): Mute this print (the
third button unless another is chosen) and Stop reminding in a
notification's editor, and the pages those buttons open. What they stop: tests/test_mute.py, tests/test_pauses.py and
tests/test_maintenance.py.

  python3 tests/test_press_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "src")]
import test_import_page as I  # noqa: E402
from pushraker import mute as mm  # noqa: E402

P, Q, check, browser = I.P, I.Q, I.check, I.browser
AT = "http://192.168.1.5/server/pushraker/"
KEY = "0123456789abcdef" * 2


def reached(pg):
    """Pushraker's address is known (the buttons need it)."""
    def answer(route):
        r = route.fetch()
        d = r.json()
        d["result"]["meta"]["mute_url"] = AT + "mute_print"
        route.fulfill(response=r, json=d)
    pg.route(lambda u: "/server/pushraker/config" in u, answer)


def choices(pg):
    return pg.eval_on_selector_all(
        "#nb-sel select:first-child option", "o => o.map(x => x.value)")


def chips(pg):
    return pg.eval_on_selector_all(
        "#nb-chips > *", "a => a.map(x => [x.textContent.trim(), x.href "
        "|| ''])")


def edit(pg, key):
    pg.evaluate("k => document.querySelector(`[data-tpl=${k}]`).click()", key)
    pg.wait_for_timeout(1200)


def close(pg):
    pg.evaluate("() => { const b = [...document.querySelectorAll('button')]"
                ".find(x => x.offsetParent && x.textContent.trim() === "
                "'Close'); if (b) b.click(); }")
    pg.wait_for_timeout(400)


def test_editor(url, p):
    print("Chosen in a notification's editor")
    b = browser(p)
    try:
        for width in (1280, 360):
            pg = I.opened(b, url, width, before=reached)
            I.tab(pg, "stock")
            edit(pg, "complete")
            check(f"at {width} px, Print complete: no Mute this print by "
                  "itself, no Stop reminding to choose",
                  "Mute this print" not in [x[0] for x in chips(pg)]
                  and "stop" not in choices(pg), (chips(pg), choices(pg)))
            close(pg)
            edit(pg, "paused")
            check("Print paused: the third is Mute this print, unless chosen",
                  chips(pg)[2] == ["Mute this print", AT + "mute_print"]
                  and {"mute", "stop"} <= set(choices(pg)), chips(pg))
            if Q.SHOTS:
                pg.locator("#nb-sel").evaluate(
                    "n => n.scrollIntoView({block: 'center'})")
                pg.wait_for_timeout(300)
                I.shot(pg, f"show-editor-mute-{width}")
            pg.select_option("#pr-remind", "10")
            pg.wait_for_timeout(200)
            check("...repeated: Stop reminding", chips(pg)[2] == [
                "Stop reminding", AT + "stop_reminding"], chips(pg))
            pg.locator("#nb-sel select").nth(0).select_option("stop")
            pg.wait_for_timeout(200)
            got = [x[0] for x in chips(pg)]
            check("...chosen for another button: not twice", got[0]
                  == "Stop reminding" and got[2] != "Stop reminding", got)
            pg.locator("#nb-sel select").nth(0).select_option("")
            pg.wait_for_timeout(200)
            if Q.SHOTS:
                pg.locator("#nb-sel").evaluate(
                    "n => n.scrollIntoView({block: 'center'})")
                pg.wait_for_timeout(300)
                I.shot(pg, f"show-editor-stop-{width}")
            check("no errors on the page", not pg.errors, pg.errors)
            pg.close()
    finally:
        b.close()


def test_pages(url, p):
    print("The pages they open")
    b = browser(p)
    try:
        for kind, about, before, after, undo in (
                ("stop", "Print paused · Benchy", "Stop reminding",
                 "Reminders stopped.", "Remind me again"),
                ("mute", "Benchy", "Mute this print", "This print is muted.",
                 "Unmute")):
            pg = b.new_page(viewport={"width": 360, "height": 640})
            asked = []

            def serve(route):
                if route.request.method == "POST":
                    asked.append(json.loads(route.request.post_data))
                    if len(asked) > 2:
                        return route.fulfill(status=410, json={})
                    return route.fulfill(json={"result": {
                        "on": asked[-1][kind]}})
                return route.fulfill(
                    content_type="text/html; charset=utf-8",
                    body=mm.page("U1", about, KEY, False, kind))
            pg.route("**/*", serve)
            pg.goto(AT + mm.PAGES[kind] + "?k=" + KEY)
            btn, state = pg.locator("#go"), pg.locator("#state")
            check(f"{before}: nothing pressed by opening it", not asked
                  and btn.text_content() == before and state.is_hidden())
            if Q.SHOTS:
                I.shot(pg, f"show-{kind}-page")
            btn.click()
            pg.wait_for_timeout(200)
            check("...pressed", asked == [{"key": KEY, kind: True}]
                  and btn.text_content() == undo
                  and state.text_content() == after, asked)
            if Q.SHOTS:
                I.shot(pg, f"show-{kind}-page-pressed")
            btn.click()
            pg.wait_for_timeout(200)
            check("...undone at the same place", asked[-1] == {
                "key": KEY, kind: False} and btn.text_content() == before,
                  asked)
            btn.click()
            pg.wait_for_timeout(200)
            check("...over meanwhile: said, and no button",
                  not btn.count() and state.is_visible(),
                  state.text_content())
            pg.close()
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "serve_page.py"),
         str(P.free_port())], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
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
            test_editor(url, p)
            test_pages(url, p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
