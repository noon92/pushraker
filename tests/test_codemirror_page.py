#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_dnd_page.py): Install CodeMirror and
Enable CodeMirror in the notification editor, with something typed in it,
on a printer and on standalone.

  python3 tests/test_codemirror_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import asyncio
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
from pages import settle  # noqa: E402
import test_obico_page as O  # noqa: E402
import test_quiet_page as Q  # noqa: E402

P = Q.P
check, opened, save = Q.check, Q.opened, Q.save
SHOTS = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1][:1] != "-" else ""
WIDTHS = ((320, 568), (390, 800), (1200, 850))
TYPED = "Hello {{ printer.name }}, half a li"
LINK = """() => { const l = document.getElementById('pr-cm-link');
    return l.checkVisibility() ? l.textContent : ''; }"""
WINDOW = "() => document.getElementById('pr-cm').classList.contains('open')"
CM_TEXT = """() => { const c = document.querySelector(
    '#pr-cm-host .cm-content');
    return c && c.checkVisibility() && !document.getElementById(
    'pr-data-text').checkVisibility() ? c.innerText : null; }"""
WIDE = """() => { const b = document.querySelector('.pr-modal.open#pr-cm '
    + '.pr-modal-box') || document.querySelector('#pr-data .pr-modal-box');
    return b.scrollWidth - b.clientWidth; }"""
ONE_LINE = """() => { const r = document.querySelector('#pr-contents-lbl')
    .closest('.pr-lblrow'); return r.getBoundingClientRect().height < 30; }"""


def shot(pg, name, line=True):
    """The state at each width; nothing cut off or wrapped at any."""
    was, wide, one = pg.viewport_size, [], []
    for w, h in WIDTHS:
        pg.set_viewport_size({"width": w, "height": h})
        if line:
            pg.evaluate("""() => document.getElementById('pr-contents-lbl')
                .scrollIntoView({block: 'center'})""")
        settle(pg, 250)
        wide.append(pg.evaluate(WIDE))
        one.append(pg.evaluate(ONE_LINE))
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, f"cm-{name}-{w}.png"))
    pg.set_viewport_size(was)
    check(f"({name}: fits at 320, 390 and 1200, Contents and its links on "
          "one line)", max(wide) <= 0 and all(one), (wide, one))


def printing(pg, on):
    pg.evaluate("on => fetch('/test/printing?on=' + on).then(r => r.text())",
                1 if on else "")


def editor(pg, key="started"):
    P.open_editor(pg, key)
    settle(pg, 500)


def typed(pg):
    pg.fill("#pr-t-title", "My title")
    pg.fill("#pr-data-text", TYPED)
    pg.evaluate("document.getElementById('pr-data-text')"
                ".setSelectionRange(5, 5)")
    settle(pg, 200)


def error(pg):
    pg.wait_for_selector("#pr-cm-msg:visible", timeout=15000)
    return pg.inner_text("#pr-cm-msg")


def kept(pg):
    """Editor open, CodeMirror in it, what was typed there."""
    pg.wait_for_function(CM_TEXT, timeout=20000)
    settle(pg, 300)
    return pg.is_visible("#pr-data") and pg.evaluate(CM_TEXT) == TYPED \
        and pg.input_value("#pr-t-title") == "My title" \
        and not pg.evaluate(WINDOW)


def switch(pg, plugins):
    O.tab(pg, plugins)
    O.settings(pg, "CodeMirror")
    O.switch(pg).click()
    O.done(pg)
    save(pg)


def test_printer(url, p):
    print("On a printer")
    b = Q.browser(p, "--lang=en-GB")
    try:
        pg = opened(b, url)
        saves = []
        pg.on("request", lambda r: saves.append(r.url) if r.method == "POST"
              and r.url.split("?")[0].endswith("/config") else None)
        editor(pg)
        check("not installed: the link", pg.evaluate(LINK)
              == "Install CodeMirror", pg.evaluate(LINK))
        shot(pg, "link-install")
        typed(pg)
        pg.click("#pr-cm-link")
        pg.wait_for_function(WINDOW)
        text = pg.inner_text("#pr-cm")
        check("its window: what it is, size, licence, Install and Cancel",
              "stripped-down version" in text and "made for Pushraker"
              in text and " KB · MIT licence" in text and text.split()[-2:]
              == ["Install", "Cancel"], text)
        shot(pg, "window-install", False)
        printing(pg, True)
        pg.click("#pr-cm-yes")
        said = error(pg)
        check("during a print: refused, in the window", said
              == "Not while printing", said)
        check("...nothing downloaded", pg.evaluate("""() =>
            fetch('/server/pushraker/codemirror').then(r => r.json())
            .then(d => (d.result || d).installed)""") is False)
        shot(pg, "window-printing", False)
        pg.keyboard.press("Escape")
        settle(pg, 200)
        check("Escape closes only the window", not pg.evaluate(WINDOW)
              and pg.is_visible("#pr-data")
              and pg.input_value("#pr-data-text") == TYPED)
        printing(pg, False)
        pg.click("#pr-cm-link")
        pg.wait_for_function(WINDOW)
        pg.click("#pr-cm-yes")
        pg.wait_for_function("document.getElementById('pr-cm-bar').value > 0",
                             timeout=15000)
        check("while it downloads: how far it is", pg.is_visible(
            "#pr-cm-bar") and pg.inner_text("#pr-cm-pct").endswith("%")
            and pg.inner_text("#pr-cm-no") == "Close"
            and pg.is_disabled("#pr-cm-yes"), pg.inner_text("#pr-cm"))
        if SHOTS:
            pg.screenshot(path=os.path.join(SHOTS, "cm-window-going-1280"
                                            ".png"))
        check("installed: the editor still open, its boxes CodeMirror's, "
              "what was typed there", kept(pg), pg.evaluate(CM_TEXT))
        check("...no link any more", pg.evaluate(LINK) == "")
        shot(pg, "installed")
        pg.set_viewport_size({"width": 390, "height": 800})
        ends = pg.evaluate("""() => ['pr-obj-open', 'wi-open'].map(i =>
            document.getElementById(i).getBoundingClientRect().right)""")
        check("...on a phone Objects is at the edge, as the link below it",
              abs(ends[0] - ends[1]) < 1, ends)
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.click("#pr-cm-host .cm-content")
        pg.keyboard.press("Control+End")
        pg.keyboard.type("ne")
        settle(pg, 900)
        check("...and typing goes on", pg.evaluate(CM_TEXT) == TYPED + "ne"
              and "half a line" in pg.inner_text("#pr-prev"),
              pg.inner_text("#pr-prev"))
        check("nothing was saved for it", saves == [], saves)
        P.close_editor(pg)
        O.tab(pg, "plugins")
        row = O.row(pg, "CodeMirror").inner_text()
        check("in the list of plugins: installed, and what it is",
              "Installed 1.0.0" in row and "stripped-down" in row, row)
        if SHOTS:
            for w, h in WIDTHS:
                pg.set_viewport_size({"width": w, "height": h})
                O.row(pg, "CodeMirror").evaluate(
                    "e => e.scrollIntoView({block: 'center'})")
                settle(pg, 250)
                pg.screenshot(path=os.path.join(
                    SHOTS, f"cm-list-{w}.png"))
            pg.set_viewport_size({"width": 1280, "height": 900})
        switch(pg, "plugins")
        # (without the page being loaded again)
        editor(pg)
        check("turned off: the plain boxes, and Enable CodeMirror",
              pg.evaluate(LINK) == "Enable CodeMirror"
              and pg.evaluate(CM_TEXT) is None
              and pg.is_visible("#pr-data-text"), pg.evaluate(LINK))
        shot(pg, "link-enable")
        typed(pg)
        printing(pg, True)
        pg.click("#pr-cm-link")
        said = error(pg)
        check("...during a print: refused, in the window",
              said == "Not while printing" and pg.inner_text("#pr-cm-title")
              == "Enable CodeMirror" and pg.inner_text("#pr-cm-yes")
              == "Enable", said)
        shot(pg, "window-enable-printing", False)
        pg.click("#pr-cm-no")
        printing(pg, False)
        pg.click("#pr-cm-link")
        check("...pressed: on at once, no window, what was typed kept",
              kept(pg) and pg.evaluate(LINK) == "", pg.evaluate(CM_TEXT))
        P.close_editor(pg)
        # Waiting in the list, then installed from the editor
        uninstall(pg)
        O.row(pg, "CodeMirror").locator("button", has_text="Install").click()
        settle(pg, 300)
        waits = pg.is_visible("#pr-unsaved")
        editor(pg)
        check("uninstalled: the link again, the plain boxes",
              pg.evaluate(LINK) == "Install CodeMirror"
              and pg.is_visible("#pr-data-text"))
        typed(pg)
        pg.click("#pr-cm-link")
        pg.wait_for_function(WINDOW)
        pg.click("#pr-cm-yes")
        check("(installed)", kept(pg))
        P.close_editor(pg)
        settle(pg, 500)
        check("one that waited in the list for Save & Apply waits no more",
              waits and not pg.is_visible("#pr-unsaved"), waits)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def uninstall(pg):
    O.tab(pg, "plugins")
    O.settings(pg, "CodeMirror")
    pg.locator(".px-gear-rm a").click()
    O.done(pg)
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    pg.click("#pr-danger-yes")
    pg.wait_for_selector("#pr-run-close:enabled", timeout=30000)
    pg.click("#pr-run-close")
    settle(pg, 1500)


def test_upgraded(url, p):
    print("After an upgrade, without a network")
    b = Q.browser(p, "--lang=en-GB")
    try:
        pg = opened(b, url)
        editor(pg)
        check("CodeMirror as before, no link", pg.evaluate(CM_TEXT)
              and pg.evaluate(LINK) == "", pg.evaluate(LINK))
        P.close_editor(pg)
        uninstall(pg)
        editor(pg)
        typed(pg)
        pg.click("#pr-cm-link")
        pg.wait_for_function(WINDOW)
        pg.click("#pr-cm-yes")
        said = error(pg)
        check("a download that fails: said in the window, and it can be "
              "tried again", said.startswith("Download failed")
              and pg.is_enabled("#pr-cm-yes") and not pg.is_visible(
                  "#pr-cm-bar"), said)
        shot(pg, "window-failed", False)
        pg.click("#pr-cm-no")
        check("...what was typed stays", pg.input_value("#pr-data-text")
              == TYPED)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def serve_standalone():
    """Two printers; a file named by CM_PRINTING: Alpha prints."""
    import codemirror_files
    import test_standalone as S
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker.standalone import host
    codemirror_files.apart(host.extensions.REGISTRY,
                           codemirror_files.github())

    async def run():
        h = host.Host(tempfile.mkdtemp())
        h.printing = lambda but="": ["Alpha"] if os.path.exists(
            os.environ["CM_PRINTING"]) else []
        client = TestClient(TestServer(h.app()))
        await client.start_server()
        for name in ("Alpha", "Beta"):
            m = TestServer(S.FakeMoonraker().app())
            await m.start_server()
            await S.add_printer(client, address=f"127.0.0.1:{m.port}",
                                name=name)
        print(client.make_url("/"), flush=True)
        await parts.pause(3600)
    asyncio.run(run())


def test_standalone(url, p, flag):
    print("Standalone")
    b = Q.browser(p, "--lang=en-GB")
    try:
        pg = opened(b, url + "p/beta/")
        editor(pg)
        typed(pg)
        with open(flag, "w"):
            pass
        pg.click("#pr-cm-link")
        pg.wait_for_function(WINDOW)
        pg.click("#pr-cm-yes")
        said = error(pg)
        check("while another printer prints: refused, with its name",
              said == "Not while Alpha is printing", said)
        os.remove(flag)
        pg.click("#pr-cm-yes")
        check("installed from one printer's editor", kept(pg),
              pg.evaluate(CM_TEXT))
        P.close_editor(pg)
        pg.click("[data-printer-dot='alpha']")
        settle(pg, 1500)
        editor(pg)
        check("...it is every printer's", pg.evaluate(CM_TEXT)
              and pg.evaluate(LINK) == "")
        P.close_editor(pg)
        switch(pg, "hm-plugins")
        editor(pg)
        check("turned off in the list: Enable CodeMirror", pg.evaluate(LINK)
              == "Enable CodeMirror", pg.evaluate(LINK))
        typed(pg)
        pg.click("#pr-cm-link")
        check("...on again", kept(pg))
        P.close_editor(pg)
        O.tab(pg, "hm-plugins")
        row = O.row(pg, "CodeMirror").inner_text()
        check("...the list says so", "Disabled" not in row
              and "Installed 1.0.0" in row and "stripped-down" in row, row)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    flag = os.path.join(tempfile.mkdtemp(), "printing")
    page = [os.path.join(HERE, "serve_page.py")]
    with sync_playwright() as p:
        try:
            Q.browser(p).close()
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            P.must_run()
            return
        for args, env, test, more in (
                (page, {"SERVE_SLOW": "0.12"}, test_printer, ()),
                (page, {"SERVE_CODEMIRROR": "before"}, test_upgraded, ()),
                ([os.path.abspath(__file__), "--standalone"],
                 {"CM_PRINTING": flag}, test_standalone, (flag,))):
            if not parts.wanted(test.__name__):
                continue
            srv = subprocess.Popen(
                [sys.executable] + args + (
                    [str(P.free_port())] if args is page else []),
                env=dict(os.environ, **env), stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True)
            try:
                url = srv.stdout.readline().strip()
                if not url.startswith("http"):
                    check("the test server started", False, url)
                    continue
                time.sleep(0.5)
                test(url, p, *more)
            finally:
                srv.terminate()
                srv.wait(10)


if __name__ == "__main__":
    if "--standalone" in sys.argv:
        serve_standalone()
    sys.stdout.reconfigure(line_buffering=True)
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
