#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser, standalone, what going through the pages by a list
found on 26 Dec 2026: another access code or API key for a printer that is
added already, printers that couldn't be added, a destination's name, the
name Test fills in.

  python3 tests/test_check_page.py [part of a test's name] [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import asyncio
import logging
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
SHOTS = next((a[8:] for a in sys.argv[1:] if a.startswith("--shots=")), "")
sys.argv = [a for a in sys.argv if not a.startswith("--shots=")]


async def serve():
    """Pushraker with a Klipper printer (Alpha, whose page is never saved),
    OctoPrint (Ender, and its key changes to "N…"), and two more to add:
    what the page asks /where for."""
    import test_marlin as tm
    import test_prusa as tpr
    import prusa_printer as pp
    import test_standalone as ts
    from pushraker import extensions
    from pushraker.standalone import host as hostmod
    logging.disable(logging.CRITICAL)
    extensions.REGISTRY.install_dir = None
    octo = tm.Octo()
    await octo.start()
    prusa = pp.PrusaLink(ts.web, ts.TestServer)
    await prusa.start()
    klip = [ts.TestServer(ts.FakeMoonraker().app()) for _ in range(2)]
    for k in klip:
        await k.start_server()
    with tempfile.TemporaryDirectory() as data:
        host = hostmod.Host(data)
        app = host.app()

        async def where(request):
            if request.query.get("key"):
                tm.KEY = request.query["key"]
                for ws in list(octo.socks):
                    await ws.close()
            return ts.web.json_response({
                "prusa": f"127.0.0.1:{prusa.port}",
                "klip": f"127.0.0.1:{klip[1].port}",
                "ender": {k: v for k, v in host.printers[
                    "ender"].component.store.load().items()
                    if k in ("bed_cool_temp", "name")},
                "zones": {p.id: p.component.settings.get("browser_timezone")
                          for p in host.printers.values()}})
        app.router.add_get("/login/where", where)
        hostmod.OPEN = __import__("re").compile(
            hostmod.OPEN.pattern + r"|^/login/where$")
        client = ts.TestClient(ts.TestServer(app))
        await client.start_server()
        await ts.add_printer(client, name="Alpha",
                             address=f"127.0.0.1:{klip[0].port}")
        await ts.add_printer(client, name="Ender", kind="marlin",
                             address=f"127.0.0.1:{octo.srv.port}",
                             api_key=tm.KEY)
        await ts.wait_for(lambda: all(p.component._ready_once
                                      for p in host.printers.values()), 20)
        print(str(client.make_url("/")), flush=True)
        await asyncio.sleep(3600)


if "--serve" in sys.argv:
    asyncio.run(serve())

import test_page_saves as S  # noqa: E402

P = S.P
check = P.check


def shot(pg, name, sel=""):
    """The part concerned, on a phone and on a computer."""
    if not SHOTS:
        return
    for width in (360, 1280):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(400)
        if sel:
            pg.locator(sel).first.evaluate(
                "e => e.scrollIntoView({block: 'center'})")
            pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, f"show-{name}-{width}.png"))


def where(pg, url, key=""):
    return pg.evaluate("u => fetch(u).then(r => r.json())",
                       url + "login/where" + (f"?key={key}" if key else ""))


def to(pg, url, pid, tab="general"):
    pg.goto(url + f"p/{pid}/")
    pg.wait_for_timeout(2500)
    S.tab(pg, tab)


def test_zone(pg, url):
    print("A time zone for the printers whose own page was never saved")
    want = pg.evaluate("Intl.DateTimeFormat().resolvedOptions().timeZone")
    got = where(pg, url)["zones"]
    check("the page was only opened: every printer has the browser's",
          got == {"alpha": want, "ender": want}, got)


def test_new_key(pg, url):
    print("OctoPrint's API key changed: typed on the printer's General tab")
    to(pg, url, "alpha")
    check("a Klipper printer without a login: no box",
          not pg.is_visible("#nt-login-field"))
    to(pg, url, "ender")
    check("OctoPrint: a box, empty, and it says that one is saved",
          pg.is_visible("#nt-login") and pg.input_value("#nt-login") == ""
          and "Saved" in pg.get_attribute("#nt-login", "placeholder")
          and pg.get_attribute("#nt-login", "type") == "password")
    shot(pg, "key", "#nt-login-field")
    where(pg, url, "N" * 32)
    pg.fill("#nt-name", "Ender 3")
    pg.fill("#nt-login", "W" * 32)
    said = S.save(pg)
    check("a wrong one: said in the console, nothing else saved",
          "OctoPrint refused this API key" in said
          and where(pg, url)["ender"]["name"] == "Ender", said)
    check("...what was typed is still there, and unsaved",
          pg.input_value("#nt-login") == "W" * 32
          and pg.is_visible("#pr-unsaved") and pg.is_visible("#nt-login"))
    # (another printer opened and back: still as typed)
    pg.fill("#nt-login", "N" * 32)
    shot(pg, "key-typed", "#nt-login-field")
    said = S.save(pg)
    check("the right one: connected and saved",
          "Connected" in said and where(pg, url)["ender"]["name"]
          == "Ender 3", said)
    check("...the box is empty again, nothing unsaved",
          pg.input_value("#nt-login") == ""
          and not pg.is_visible("#pr-unsaved"),
          pg.input_value("#nt-login"))


def test_no_spool_limits(pg, url):
    print("Spool running low's limits, on a printer without it")
    for pid, want in (("ender", False), ("alpha", True)):
        to(pg, url, pid, "stock")
        row = pg.locator('#nt-rows tr[data-row="filament_low"]').count() > 0
        seen = pg.is_visible("#nt-fl-percent")
        check(f"{pid}: the row {'and its limits' if want else 'nor them'}",
              row == seen == want, (row, seen))
        if pid == "ender":
            shot(pg, "no-spool-limits",
                 '#nt-table')


def test_dest_name(pg, url):
    print("A destination's name with ' and #")
    to(pg, url, "alpha")
    pg.evaluate("document.querySelector('.ds-add').click()")
    pg.wait_for_timeout(400)
    pg.select_option("#ds-type", "email")
    pg.wait_for_timeout(300)
    names = pg.evaluate("""['nt-email-port', 'nt-email-security'].map(
        i => document.getElementById(i).getAttribute('aria-label'))""")
    check("Email: the port and the encryption have names",
          names == ["Port", "Encryption"], names)
    pg.fill("#ds-name", "Dad's phone # 2")
    said = S.save(pg)
    pg.reload()
    pg.wait_for_timeout(2500)
    menu = pg.inner_text("#ds-body")
    check("saved, once, as it is", "Destination name" not in said
          and "Dad's phone # 2" in menu, (said, menu))


def test_added_and_not(pg, url):
    print("Two printers added at once, and one can't be")
    at = where(pg, url)
    to(pg, url, "alpha", "printers")
    pg.select_option("#hm-pick", "manual")
    # (what answers there: a stand-in each)
    said = {"model": "Elegoo Centauri Carbon"}
    pg.route("**/api/probe", lambda r: r.fulfill(json=dict(
        said, found=True, kind="moonraker", url="http://" + at["klip"])))
    for address, model in (("127.0.0.1:1", "Elegoo Centauri Carbon"),
                           ("127.0.0.1:2", "Snapmaker U1"),
                           ("127.0.0.1:3", "")):
        said["model"] = model
        pg.fill("#hm-addr", address)
        pg.click("#hm-test")
        pg.wait_for_timeout(700)
        check(f"Test: the name of what is there ({model or 'none'})",
              pg.input_value("#hm-name") == model,
              pg.input_value("#hm-name"))
    pg.fill("#hm-name", "Beta")
    said["model"] = "Snapmaker U1"
    pg.click("#hm-test")
    pg.wait_for_timeout(700)
    check("...a name that was typed stays",
          pg.input_value("#hm-name") == "Beta")
    pg.unroute("**/api/probe")
    pg.fill("#hm-addr", at["klip"])
    pg.click("#hm-add")
    pg.wait_for_selector("text=Added when you save")
    pg.select_option("#hm-pick", "manual")
    pg.fill("#hm-addr", at["prusa"])
    pg.click("#hm-test")
    pg.wait_for_timeout(1500)
    pg.fill("#hm-name", "Robin")
    pg.fill("#hm-ppass", "Pr1saL1nkPw77")
    pg.click("#hm-add")
    pg.wait_for_timeout(1500)
    # (its password changes before it is added)
    pg.route("**/api/apply", lambda r: r.continue_(
        post_data=r.request.post_data.replace("Pr1saL1nkPw77", "other")))
    asked = []
    pg.on("dialog", lambda d: (asked.append(d.type), d.accept()))
    pg.click("#pr-save")
    for _ in range(60):
        pg.wait_for_timeout(500)
        for no in ("#pr-modal-no", "#hm-mq-no"):
            if pg.is_visible(no):
                pg.click(no)
        if pg.locator("#pr-run-close:enabled").is_visible():
            break
    said = pg.inner_text("#pr-console")
    check("one added, one not", "Beta" in said and "Robin" in said
          and "password" in said, said)
    pg.click("#pr-run-close")
    pg.wait_for_timeout(3500)
    S.tab(pg, "printers")
    left = pg.inner_text("#hm-list")
    check("closed: not the browser's own Leave site?", asked == [], asked)
    check("...and the one that failed is still listed, with why",
          "Robin" in left and "Added when you save" in left
          and "password" in left and "Beta" in left, left)
    shot(pg, "not-added", "#hm-list .hm-pending")
    held = pg.evaluate("Object.keys(sessionStorage)")
    check("...what was typed is kept nowhere",
          "pushraker-failed" not in held, held)


TWO = (test_zone, test_new_key, test_no_spool_limits, test_dest_name,
       test_added_and_not)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    with sync_playwright() as p:
        try:
            P.browser(p).close()
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            P.must_run()
            return
        S.run([t for t in TWO if want in t.__name__], p,
              [os.path.abspath(__file__), "--serve"], False)


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
