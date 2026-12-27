#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser: standalone's own page, before its first printer: an
update of Pushraker (the arrow, the banner, what glows). And a destination's
password with a space at its end, on a printer's page.

  python3 tests/test_home_page.py [--shots=<folder>]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import asyncio
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_quiet_page as Q  # noqa: E402
from pages import settle, watched  # noqa: E402
from pushraker.standalone import host as host_mod  # noqa: E402

P, check, shot = Q.P, Q.check, Q.shot


def serve(port, data):
    """Standalone with no printer, in a thread."""
    loop = asyncio.new_event_loop()

    async def start():
        from aiohttp import web
        h = host_mod.Host(data)
        runner = web.AppRunner(h.app())
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
    ready = threading.Event()

    def run():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(start())
        ready.set()
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    ready.wait(20)


def test_update(pg, url):
    print("No printer yet: an update of Pushraker")
    says, asked = {}, []

    def answer(r):
        if r.request.method == "POST":
            asked.append(r.request.post_data_json)
        r.fulfill(json=dict({"checkable": True, "method": "pip",
                             "can_update": True, "newer": True,
                             "version": "0.5.0", "latest": "9.9.9",
                             "date": "", "closed": ""}, **says))
    pg.route("**/api/selfupdate", answer)
    arrow = "[data-tab=hm-info] .tb-new:visible"
    for width in (1280, 375):
        says.clear()
        pg.set_viewport_size({"width": width, "height": 800})
        pg.goto(url)
        settle(pg, 1500)
        if width == 1280:
            pg.get_by_role("button", name="Agree").click()
            settle(pg, 500)
        text = pg.inner_text("#hm-up-banner")
        check("the banner says so", pg.is_visible("#hm-up-banner")
              and "Pushraker 9.9.9 is available." in text, text)
        check("nothing wider than the page", pg.evaluate(
            "document.documentElement.scrollWidth - innerWidth") <= 0)
        shot(pg, f"home-update-{width}")
        if width == 375:
            pg.click("#tb-menu")
        check("the arrow is beside About", pg.locator(arrow).count() == 1)
        shot(pg, f"home-menu-{width}")
        if width == 375:
            pg.click("#tb-menu")
        pg.click("#hm-up-banner-go")
        pg.wait_for_timeout(150)
        check("Update, in the banner: About, its button glowing",
              pg.is_visible("#hm-up-go.pr-flash"))
    pg.set_viewport_size({"width": 1280, "height": 800})
    pg.click("[data-tab=printers]")
    settle(pg, 500)
    pg.click("#hm-up-banner-x")
    settle(pg, 500)
    check("closed: it goes, and Pushraker is told which version",
          not pg.is_visible("#hm-up-banner")
          and asked == [{"action": "close", "version": "9.9.9"}], asked)
    check("...the arrow stays", pg.locator(arrow).count() == 1)
    pg.click("[data-tab=hm-info]")
    pg.wait_for_timeout(150)
    check("...and About's button glows as it is opened",
          pg.is_visible("#hm-up-go.pr-flash"))
    says.update(security=True)
    pg.reload()
    settle(pg, 1500)
    check("a security update is called one", "Security update"
          in pg.inner_text("#hm-up-banner"))
    says.update(newer=False)
    pg.reload()
    settle(pg, 1500)
    check("none: no banner, no arrow", not pg.is_visible("#hm-up-banner")
          and pg.locator(arrow).count() == 0)


def test_spaces(pg):
    print("A password with a space at its end")
    for kind, box, auth in (("mqtt", "#nt-sv-secret", ""),
                            ("ntfy", "#nt-secret", "basic"),
                            ("email", "#nt-email-password", "")):
        Q.add_dest(pg, kind, "S" + kind)
        if auth:
            pg.select_option("#nt-auth", auth)
        note = f"[data-of={box[1:]}]"
        for typed, want in (("pw ", "Password ends with a space"),
                            (" pw", "Password starts with a space"),
                            ("p w", ""), ("  ", "")):
            pg.fill(box, typed)
            settle(pg, 300)
            check(f"{kind}, {typed!r}: {want or 'nothing'}",
                  pg.inner_text(note) == want, pg.inner_text(note))
        pg.fill(box, "pw ")
        settle(pg, 300)
        shot(pg, f"space-{kind}")
    pg.select_option("#nt-email-preset", "gmail")
    Q.add_dest(pg, "ntfy", "Token")
    pg.select_option("#nt-auth", "token")
    pg.fill("#nt-secret", "tk_abc ")
    settle(pg, 300)
    check("a token: nothing, the space goes",
          pg.inner_text("[data-of=nt-secret]") == "")


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    with sync_playwright() as p, tempfile.TemporaryDirectory() as data:
        try:
            b = watched(P.browser(p))
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            P.must_run()
            return
        port = P.free_port()
        serve(port, data)
        pg = b.new_page()
        test_update(pg, f"http://127.0.0.1:{port}/")
        b.close()
        import test_logins_page as L
        L.run(p, [os.path.join(HERE, "serve_page.py"), str(P.free_port())],
              (test_spaces,))


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.stdout.flush()
    os._exit(1 if P._failures else 0)
