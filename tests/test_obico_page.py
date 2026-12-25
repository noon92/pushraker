#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_dnd_page.py): the Obico plugin's
Settings, on a printer and on standalone with two printers, against a
stand-in Obico server (obico_server.py).

  python3 tests/test_obico_page.py [folder for pictures]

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
import obico_server as fake  # noqa: E402
import test_quiet_page as Q  # noqa: E402

P = Q.P
check, opened, save = Q.check, Q.opened, Q.save
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


def pictures(pg, name, sel=""):
    """At 390 and 1200 px."""
    if not SHOTS:
        return
    was = pg.viewport_size
    for width in (390, 1200):
        pg.set_viewport_size({"width": width, "height": 800})
        pg.wait_for_timeout(300)
        if sel:
            pg.locator(sel).first.evaluate(
                "e => e.scrollIntoView({block: 'center'})")
            pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(SHOTS, f"obico-{name}-{width}.png"))
    pg.set_viewport_size(was)


def tab(pg, name):
    pg.evaluate("""n => { const t = document.querySelector(
        `[data-tab='${n}']`); t.closest('.tb-acc').classList.add('open');
        t.click(); }""", name)
    pg.wait_for_timeout(700)


def row(pg):
    return pg.locator(".px-row", has_text="Obico").first


def settings(pg):
    row(pg).locator("button", has_text="Settings").click()
    pg.wait_for_selector("#px-opt-server")
    pg.wait_for_timeout(300)


def done(pg):
    pg.evaluate("""() => { const c = document.getElementById('cf-yes');
        (c && document.getElementById('cf').classList.contains('open')
         ? c : document.getElementById('pr-danger-yes')).click(); }""")
    pg.wait_for_timeout(400)


def connect(pg, s, token):
    settings(pg)
    pg.fill("#px-opt-server", s.url + "/printers/")
    pg.fill("#px-opt-token", token)
    done(pg)


def rows_shown(pg):
    return pg.evaluate("""() => ['print_failure', 'obico_unwatched'].filter(
        r => document.querySelector(`tr[data-row=${r}]`))""")


def test_printer(url, p):
    print("The Obico plugin's Settings: on a printer")
    s = fake.Server(token="s3cret-t0ken")
    a = s.add(1, "Snapmaker")
    s.add(2, "Old one")
    a.start(7)
    b = Q.browser(p, "--lang=en-GB")
    pg = opened(b, url)
    check("without it: neither notification", rows_shown(pg) == [])
    tab(pg, "plugins")
    settings(pg)
    check("a server and a token, no printers to choose yet",
          pg.locator(".px-opt select").count() == 0
          and pg.get_attribute("#px-opt-token", "type") == "password"
          and pg.input_value("#px-opt-server") == "")
    pictures(pg, "settings-empty")
    done(pg)
    connect(pg, s, "wrong-token")
    text = save(pg)
    check("a wrong token: said in the console", "didn't accept the access "
          "token" in text, text)
    tab(pg, "plugins")
    check("...and in the list", "didn't accept the access token"
          in row(pg).inner_text(), row(pg).inner_text())
    pictures(pg, "wrong-token", ".px-note.bad")
    settings(pg)
    check("the address without the page that was pasted with it",
          pg.input_value("#px-opt-server") == s.url)
    check("the token isn't sent to the page", pg.input_value("#px-opt-token")
          == "" and pg.get_attribute("#px-opt-token", "placeholder")
          == "Stored" and "wrong-token" not in pg.content())
    pg.fill("#px-opt-token", s.token)
    done(pg)
    text = save(pg)
    check("another name in Obico: asked which one it is",
          "Choose which of Obico's printers" in text, text)
    tab(pg, "plugins")
    settings(pg)
    sel = pg.locator(".px-opt select").first
    check("the choices", sel.locator("option").all_inner_texts() == [
        "Choose…", "Snapmaker", "Old one", "Not in Obico"],
        sel.locator("option").all_inner_texts())
    pictures(pg, "choose-printer")
    sel.select_option(label="Snapmaker")
    done(pg)
    check("waits for Save & Apply", "Obico: Connected" in save(pg))
    tab(pg, "plugins")
    settings(pg)
    check("connected, and the one that was chosen", "Connected"
          in pg.inner_text(".px-opt-status")
          and pg.locator(".px-opt select").first.input_value() == "1",
          pg.inner_text(".px-opt-status"))
    pictures(pg, "settings-connected")
    done(pg)
    pg.wait_for_timeout(300)
    pg.reload()
    pg.wait_for_timeout(2500)
    check("both notifications are there now", rows_shown(pg)
          == ["print_failure", "obico_unwatched"], rows_shown(pg))
    tab(pg, "stock")
    pictures(pg, "notifications", "tr[data-row=print_failure]")
    pictures(pg, "notifications-watching", "tr[data-row=obico_unwatched]")
    P.open_editor(pg, "print_failure")
    pg.wait_for_timeout(1500)
    check("its editor: the third button opens the printer in Obico",
          pg.locator("#nb-chips a").last.get_attribute("href")
          == s.url + "/printers/1/control/",
          pg.inner_html("#nb-chips"))
    pictures(pg, "editor", "#nb-chips")
    said = pg.evaluate("""() => fetch('/server/pushraker/extensions')
        .then(r => r.text())""")
    check("no key or token in what the page is given", fake.AGENT_KEY
          not in said and s.token not in said)
    check("no errors on the page", pg.errors == [], pg.errors)
    b.close()
    s.close()


def backup(pg, s):
    """In a backup without its token; restored onto the printers here by
    their names."""
    def go():
        pg.evaluate("document.querySelector(\"[data-tab='backup']\")"
                    ".click()")
    go()
    with pg.expect_download() as f:
        pg.evaluate("document.querySelector('[data-bk=download]').click()")
        pg.wait_for_timeout(500)
        pg.click("#bk-go")
    path = os.path.join(tempfile.mkdtemp(), "b.json")
    f.value.save_as(path)
    with open(path) as fh:
        text = fh.read()
    mine = next(x for x in json.loads(text)["pushraker"]["plugins"][
        "plugins"] if x["id"] == "obico")["options"]
    check("in a backup: the server, and which is which by name; no token",
          mine == {"server": s.url, "printers": {"Beta": 2}}
          and s.token not in text, mine)
    post = """b => fetch('/api/plugins', {method: 'POST', headers:
        {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
        .then(r => r.json())"""
    pg.evaluate(post, {"action": "option", "id": "obico", "key": "server",
                       "value": ""})
    go()
    with pg.expect_file_chooser() as c:
        pg.click("#bk-restore")
    c.value.set_files(path)
    pg.wait_for_function("(document.getElementById('bk-yes') || "
                         "{disabled: true}).disabled === false",
                         timeout=20000)
    pg.click("#bk-yes")
    pg.wait_for_function("!document.getElementById('pr-run-close')"
                         ".disabled", timeout=30000)
    got = pg.evaluate("() => fetch('/api/plugins').then(r => r.json())")
    o = next(x for x in got["plugins"] if x["id"] == "obico")
    check("restored, and asks for the token", [
        x["value"] for x in o["options"]] == [s.url, "", {"beta": 2}]
        and "enter the access token" in o["status"]["text"],
        ([x["value"] for x in o["options"]], o["status"],
         pg.inner_text("#pr-console")))


def test_standalone(p):
    print("The Obico plugin's Settings: standalone, two printers")
    s = fake.Server()
    s.add(1, "Alpha").start(7)
    s.add(2, "The other")
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = Q.browser(p, "--lang=en-GB")
    try:
        url = srv.stdout.readline().strip()
        pg = opened(b, url + "p/alpha/")
        tab(pg, "hm-plugins")
        connect(pg, s, s.token)
        text = save(pg)
        check("one is found by its name, the other asked about",
              text.rstrip().find("printers this is: Beta") > 0, text)
        tab(pg, "hm-plugins")
        settings(pg)
        sel = pg.locator(".px-opt select")
        check("both printers", sel.count() == 2
              and sel.nth(0).input_value() == "1"
              and sel.nth(1).input_value() == "", sel.count())
        sel.nth(1).select_option(label="The other")
        pictures(pg, "standalone-settings")
        done(pg)
        text = save(pg)
        check("connected", "Obico: Connected" in text, text)
        conf = pg.evaluate("() => fetch('/api/plugins').then(r => r.text())")
        o = next(x for x in json.loads(conf)["plugins"]
                 if x["id"] == "obico")
        check("kept", o["options"][2]["value"] == {"beta": 2}
              and o["status"]["ok"] and s.token not in conf, o)
        backup(pg, s)
        check("no errors on the page", pg.errors == [], pg.errors)
    finally:
        b.close()
        srv.terminate()
        srv.wait(10)
        s.close()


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
