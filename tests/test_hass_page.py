#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_obico_page.py): the Home Assistant
plugin's Settings, on a printer and on standalone with two printers,
against a stand-in MQTT broker (mqtt_broker.py).

  python3 tests/test_hass_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mqtt_broker as fake  # noqa: E402
import test_obico_page as O  # noqa: E402

Q, P = O.Q, O.P
check, opened, save, tab, done = O.check, O.opened, O.save, O.tab, O.done
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
NAME = "Home Assistant"


def pictures(pg, name):
    """At 360 and 1280 px."""
    if not SHOTS:
        return
    was = pg.viewport_size
    for width in (360, 1280):
        pg.set_viewport_size({"width": width, "height": 800})
        pg.wait_for_timeout(400)
        pg.screenshot(path=os.path.join(SHOTS, f"show-{name}-{width}.png"))
    pg.set_viewport_size(was)


def fill(pg, server, user="ha", password="let-me-in"):
    pg.fill("#px-con-server", server)
    pg.fill("#px-con-login", user)
    pg.fill("#px-con-secret", password)


def until(cond, limit=10.):
    end = time.monotonic() + limit
    while not cond() and time.monotonic() < end:
        time.sleep(.05)
    return cond()


def names(b):
    return sorted(json.loads(p)["device"]["name"] for t, p in list(
        b.retained.items()) if t.endswith("/config"))


def test_printer(url, p):
    print("The Home Assistant plugin's Settings: on a printer")
    s, b = fake.Broker(), Q.browser(p, "--lang=en-GB")
    pg = opened(b, url)
    tab(pg, "plugins")
    O.settings(pg, NAME)
    check("broker, user name, password and Connect, nothing else",
          pg.inner_text("#px-con-go") == "Connect"
          and pg.get_attribute("#px-con-secret", "type") == "password"
          and pg.locator("#px-con-same").count() == 0
          and not pg.is_visible("#px-con-trust")
          and pg.locator(".px-pairs select").count() == 0)
    fill(pg, s.address, password="wrong")
    said = O.connect(pg, "")
    check("a wrong password: said beside the button, in red",
          "doesn't accept" in said and "bad" in pg.get_attribute(
              "#px-con-said", "class"), said)
    fill(pg, s.address)
    O.connect(pg)
    check("connected at once: Reconnect", pg.inner_text("#px-con-go")
          == "Reconnect" and pg.input_value("#px-con-login") == "ha"
          and pg.input_value("#px-con-secret") == ""
          and pg.get_attribute("#px-con-secret", "placeholder") == "Stored")
    check("...and the printer is there, without Save & Apply",
          until(lambda: len(names(s)) == 1), names(s))
    done(pg)
    check("a green dot in the list", O.row(pg, NAME).locator(
        ".px-dot.on").count() == 1)
    check("no packet was wrong", not s.wrong, s.wrong)
    said = pg.evaluate("""() => fetch('/server/pushraker/extensions')
        .then(r => r.text())""")
    check("no password in what the page is given", "let-me-in" not in said)
    check("no errors on the page", pg.errors == [], pg.errors)
    b.close()
    s.stop()


def test_standalone(p):
    print("The Home Assistant plugin's Settings: standalone, two printers")
    try:
        cert = fake.certificate(tempfile.mkdtemp())
    except (OSError, subprocess.CalledProcessError):
        cert = None
    s, tls = fake.Broker(), fake.Broker(cert=cert) if cert else None
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = Q.browser(p, "--lang=en-GB")
    try:
        url = srv.stdout.readline().strip()
        pg = opened(b, url + "p/alpha/")
        tab(pg, "hm-plugins")
        pictures(pg, "list")
        O.settings(pg, NAME)
        pictures(pg, "settings")
        if tls:
            at = "mqtts://" + tls.address
            fill(pg, at)
            said = O.connect(pg, "")
            check("a certificate that nobody signed: asked", "certificate"
                  in said and pg.is_visible("#px-con-trust"), said)
            pictures(pg, "certificate")
            pg.check("#px-con-trust input")
            fill(pg, at)
            O.connect(pg)
            check("trusted: connected, and not asked again",
                  not pg.is_visible("#px-con-trust"))
        fill(pg, s.address)
        O.connect(pg)
        pictures(pg, "connected")
        check("both printers", until(lambda: len(names(s)) == 2), names(s))
        check("...and gone from the broker before", not tls
              or not names(tls), tls and tls.retained)
        done(pg)
        tab(pg, "hm-plugins")
        pictures(pg, "list-connected")
        O.settings(pg, NAME)
        pg.locator(".px-gear-rm a").click()
        done(pg)
        pg.click("#pr-save")
        pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
        pg.click("#pr-danger-yes")
        pg.wait_for_selector("#pr-run-close:enabled", timeout=30000)
        check("uninstalled: nothing left at the broker",
              until(lambda: not s.retained), s.retained)
        pg.click("#pr-run-close")
        check("no errors on the page", pg.errors == [], pg.errors)
    finally:
        b.close()
        srv.terminate()
        srv.wait(10)
        s.stop()
        if tls:
            tls.stop()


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
                Q.browser(p).close()
            except Exception as e:
                print(f"skipped: no Chrome or Chromium ({e})")
                P.must_run()
                return
            test_printer(url, p)
            test_standalone(p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
