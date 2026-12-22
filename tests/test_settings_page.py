#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The printer's settings page in a real browser: the page served as a
printer serves it (tests/serve_page.py: the real component on a stand-in
U1), opened in Chrome or Chromium through Playwright, every tab opened,
no script error anywhere. The checks the other tests can't make: a page
that only breaks when it runs (the History tab once asked standalone's
address on every printer, 21 Dec).

Needs Playwright (pip install playwright) and a Chrome or Chromium
(playwright install chromium, or one already installed); skipped, and
said so, without them."""

import os
import shutil
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def browser(p):
    """Chrome or Chromium: Playwright's own, else one installed here."""
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception:
        for name in ("google-chrome", "chromium", "chromium-browser"):
            path = shutil.which(name)
            if path:
                return p.chromium.launch(executable_path=path,
                                         args=["--no-sandbox"])
        raise


def test_page(url, p):
    print("The printer's settings page, in a browser")
    b = browser(p)
    errors = []
    try:
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        # (a script error anywhere: the page's own, not a request the
        # stand-in printer refuses)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url)
        pg.wait_for_timeout(2500)
        check("the page opens with no script error", not errors, errors)
        # The first visit's notice (no warranty): agreed to
        agree = pg.locator("div[role=dialog] button", has_text="Agree")
        if agree.count() and agree.first.is_visible():
            agree.first.click()
            pg.wait_for_timeout(1500)
        check("...past the first visit's notice, no script error",
              not errors, errors)
        tabs = pg.eval_on_selector_all(
            "button[data-tab]", "els => els.filter(e => e.offsetParent"
            " !== null).map(e => e.dataset.tab)")
        check("its tabs are there", {"general", "stock", "plugins",
                                     "history", "about"} <= set(tabs), tabs)
        for tab in tabs:
            before = len(errors)
            pg.click(f"button[data-tab='{tab}']")
            pg.wait_for_timeout(700)
            check(f"tab {tab}: opens with no script error",
                  len(errors) == before, errors[before:])
        pg.click("button[data-tab='history']")
        pg.wait_for_timeout(1500)
        text = pg.inner_text("body")
        check("History on a printer: its own history loads (not "
              "standalone's address)", "Couldn't load the history" not in
              text, text[:300])
        pg.click("button[data-tab='plugins']")
        pg.wait_for_timeout(1500)
        check("Plugins and harnesses: the other harnesses listed",
              pg.locator("#hx-more summary").inner_text()
              .startswith("Other harnesses ("))
        check("...FFmpeg among the plugins",
              "FFmpeg" in pg.inner_text("body"))
        # One height throughout: every button, every text box and
        # drop-down, on every tab, on a desktop and on a phone (Add custom
        # notification and Import were shorter than every other button).
        # Not the marks inside a line of text: ? and ✕, a link-sized Edit
        for width in (1280, 390):
            pg.set_viewport_size({"width": width, "height": 900})
            odd, uneven = [], []
            for tab in tabs + ["editor"]:
                if tab == "editor":
                    # (a notification's editor, with its own buttons)
                    pg.evaluate("document.querySelector(\"button[data-tab="
                                "'custom']\").click()")
                    pg.wait_for_timeout(500)
                    pg.evaluate("document.getElementById('nt-add-custom')"
                                ".click()")
                    pg.wait_for_timeout(1500)
                else:
                    pg.evaluate("document.querySelector(\"button[data-tab="
                                f"'{tab}']\").click()")
                    pg.wait_for_timeout(700)
                odd += pg.evaluate("""tab => [...document.querySelectorAll(
                    '.btn:not(.nt-mini), .st-btn, input.nt-input, select.nt-input')]
                    .filter(e => e.offsetParent !== null && !['checkbox',
                        'radio', 'file', 'hidden'].includes(e.type))
                    .map(e => [tab, e.id || e.textContent.trim().slice(0, 24),
                        Math.round(e.getBoundingClientRect().height)])
                    .filter(x => x[2] !== 36)""", tab)
                # ...and those on one line sit level (Import sat 1 px
                # below Add custom notification: text baselines, which an
                # emoji moves, and only with the reader's own emoji font,
                # so the rule itself is checked too)
                uneven += pg.evaluate("""tab => {
                    const c = [...document.querySelectorAll(
                        '.btn:not(.nt-mini), .st-btn, input.nt-input, select.nt-input')]
                        .filter(e => e.offsetParent !== null && !['checkbox',
                            'radio', 'file', 'hidden'].includes(e.type));
                    const r = c.map(e => e.getBoundingClientRect()), out = [];
                    const name = e => e.id || e.textContent.trim().slice(0, 24);
                    const up = (e, n) => { const l = [];
                        for (let p = e.parentElement; p && l.length < n;
                             p = p.parentElement) l.push(p); return l; };
                    c.forEach(e => { if (getComputedStyle(e).verticalAlign
                        !== 'middle') out.push([tab, name(e), 'not by its middle']); });
                    for (let i = 0; i < c.length; i++)
                        for (let j = i + 1; j < c.length; j++) {
                            const shared = up(c[i], 2).find(p => up(c[j], 2).includes(p));
                            if (!shared || ['TR', 'TBODY', 'TABLE'].includes(shared.tagName))
                                continue;
                            const over = Math.min(r[i].bottom, r[j].bottom)
                                - Math.max(r[i].top, r[j].top);
                            if (over > 18 && Math.abs(r[i].top - r[j].top) > 0.5)
                                out.push([tab, name(c[i]), name(c[j]),
                                          +(r[j].top - r[i].top).toFixed(1)]);
                        }
                    return out; }""", tab)
            check(f"every button, text box and drop-down is 36 px high, on "
                  f"every tab and in the editor ({width} px wide)", not odd,
                  odd[:12])
            check(f"...and those on one line sit level ({width} px wide)",
                  not uneven, uneven[:12])
        pg.set_viewport_size({"width": 1280, "height": 900})
    finally:
        b.close()


def must_run():
    """In CI (Python 3.10+, where Playwright is installed) a skip is a
    failure: the page would go untested without anyone noticing."""
    if os.environ.get("CI") and sys.version_info >= (3, 10):
        print("FAIL  skipped in CI")
        sys.exit(1)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        must_run()
        return
    port = free_port()
    srv = subprocess.Popen([sys.executable, os.path.join(
        HERE, "serve_page.py"), str(port)], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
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
                must_run()
                return
            test_page(url, p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
