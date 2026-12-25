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


def row(pg, name="Obico"):
    return pg.locator(".px-row", has_text=name).first


def settings(pg, name="Obico"):
    row(pg, name).locator("button", has_text="Settings").click()
    pg.wait_for_selector(".px-gear-auto")
    pg.wait_for_timeout(300)


def done(pg):
    pg.evaluate("""() => { const c = document.getElementById('cf-yes');
        (c && document.getElementById('cf').classList.contains('open')
         ? c : document.getElementById('pr-danger-yes')).click(); }""")
    pg.wait_for_timeout(400)


def connect(pg, wait="Connected"):
    pg.click("#px-con-go")
    pg.wait_for_function("""t => { const e = document.getElementById(
        'px-con-said'); return e && !e.textContent.startsWith('Connecting')
        && e.textContent && (!t || e.textContent === t); }""", arg=wait,
        timeout=20000)
    pg.wait_for_timeout(300)
    return pg.inner_text("#px-con-said")


def by_plugins(pg):
    """The rows under Created by plugins, with their headings."""
    return pg.evaluate("""() => [...document.querySelectorAll(
        '#nt-plrows tr')].map(t => t.dataset.row || t.textContent)""")


def switch(pg):
    return pg.locator(".px-en .dn-sw")


BOTH = ["Obico", "print_failure", "obico_unwatched"]


def edit_title(pg, title):
    """Possible print failure's title changed in its editor, and saved."""
    pg.evaluate("""() => { const t = [...document.querySelectorAll(
        '[data-tab]')].find(e => e.dataset.tab === 'custom');
        t.closest('.tb-acc').classList.add('open'); t.click(); }""")
    pg.wait_for_timeout(500)
    pg.locator("#nt-plrows tr[data-row=print_failure] button",
               has_text="Edit").click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(900)
    pg.fill("#pr-t-title", title)
    pg.wait_for_timeout(900)
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(600)
    save(pg)


def titled(pg, base):
    return pg.evaluate("""at => fetch(at + '/server/pushraker/config')
        .then(r => r.json()).then(d => (((d.result || d).templates || {})
        .print_failure || {}).title || '')""", base)


def uninstall(pg, plugins, delete=False):
    """Obico uninstalled: what the box said, and its tick boxes (how
    many, the first one ticked)."""
    tab(pg, plugins)
    settings(pg)
    pg.locator(".px-gear-rm a").click()
    done(pg)
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    first = pg.inner_text("#pr-danger")
    pictures(pg, "uninstall")
    ticks = pg.locator("#pr-danger .sw-tick input")
    said = (ticks.count(), ticks.count() and ticks.first.is_checked())
    if delete:
        ticks.first.check()
    pg.click("#pr-danger-yes")
    pg.wait_for_selector("#pr-run-close:enabled", timeout=30000)
    pg.click("#pr-run-close")
    pg.wait_for_timeout(1500)
    return first, said


def uninstalling(pg, base, plugins):
    get = titled(pg, base)
    check("not changed yet", get == "", get)
    edit_title(pg, "Mine")
    check("its title is changed", titled(pg, base) == "Mine")
    # (it can't be installed twice here, so one way on the printer and the
    # other standalone)
    first, ticks = uninstall(pg, plugins, delete=bool(base))
    check("the box: what goes, and a tick box naming the changed one",
          "tokens" in first and "you changed: 🕵️ Possible print failure"
          in first and "are kept for when" in first, first)
    check("...one, not ticked", ticks == (1, False), ticks)
    got = titled(pg, base)
    if base:
        check("ticked: its text is gone too", got == "", got)
    else:
        check("not ticked: the text is still there", got == "Mine", got)
    check("its section is gone at once", by_plugins(pg) == [], by_plugins(pg))


def test_printer(url, p):
    print("The Obico plugin's Settings: on a printer")
    s = fake.Server(token="s3cret-t0ken")
    s.add(1, "Snapmaker").start(7)
    s.add(2, "Old one")
    b = Q.browser(p, "--lang=en-GB")
    pg = opened(b, url)
    check("without it: no section for plugins", by_plugins(pg) == []
          and not pg.locator("#nt-plnotes").evaluate(
              "e => e.style.display !== 'none'"))
    tab(pg, "plugins")
    check("not connected: a red dot", row(pg).locator(".px-dot").count() == 1
          and row(pg).locator(".px-dot.on").count() == 0)
    settings(pg)
    check("a server, a token and Connect; no printers yet; no Same "
          "computer on a printer", pg.inner_text("#px-con-go") == "Connect"
          and pg.locator(".px-pairs select").count() == 0
          and pg.locator("#px-con-same").count() == 0
          and pg.get_attribute("#px-con-secret", "type") == "password")
    pg.fill("#px-con-server", s.url + "/printers/")
    pg.fill("#px-con-secret", "wrong-token")
    said = connect(pg, "")
    check("a wrong token: said beside the button, in red", "didn't accept"
          in said and "bad" in pg.get_attribute("#px-con-said", "class"),
          said)
    pg.fill("#px-con-secret", s.token)
    connect(pg)
    check("connected at once: Reconnect, and the printers",
          pg.inner_text("#px-con-go") == "Reconnect"
          and pg.input_value("#px-con-server") == s.url
          and pg.input_value("#px-con-secret") == ""
          and pg.get_attribute("#px-con-secret", "placeholder") == "Stored")
    sel = pg.locator(".px-pairs select")
    check("Associate printers: Not in Obico to start",
          sel.count() == 1 and sel.input_value() == ""
          and sel.locator("option").all_inner_texts() == [
              "Not in Obico", "Snapmaker", "Old one"]
          and "Associate printers" in pg.inner_text(".px-pairs")
          and "No printer is associated yet." in pg.inner_text(".px-pairs"),
          pg.inner_text(".px-pairs"))
    sel.select_option(label="Snapmaker")
    check("...the line goes once one is", "No printer" not in
          pg.inner_text(".px-pairs"))
    done(pg)
    check("a green dot in the list", row(pg).locator(".px-dot.on").count()
          == 1)
    text = save(pg)
    check("one Save & Apply, said once", text.count("Obico") == 1
          and "saved" in text, text)
    pg.reload()
    pg.wait_for_timeout(2500)
    check("both notifications, on Custom notifications under Obico",
          by_plugins(pg) == BOTH and pg.evaluate("""() => document
          .querySelectorAll('#nt-rows [data-row=print_failure]').length""")
          == 0, by_plugins(pg))
    Q.add_dest(pg, "ntfy", "Phone")
    pg.fill("#nt-server", "http://127.0.0.1:9")
    pg.fill("#dp-table input[data-chan-of]", "topic")
    save(pg)
    check("a new destination gets them too, as the others", pg.evaluate(
        """() => [...document.querySelectorAll('#nt-plrows td[data-st]')]
        .map(t => t.textContent.trim()).length""") == 2)
    tab(pg, "custom")
    pictures(pg, "custom-tab", "#nt-plnotes")
    check("...with the detective", pg.locator(
        "#nt-plrows .nt-icon").all_inner_texts() == ["🕵️"] * 2)
    P.open_editor(pg, "print_failure")
    pg.wait_for_timeout(1500)
    check("its editor: no Obico button to an address that only works on "
          "this computer (tests/test_obico.py: the others)",
          "Obico" not in pg.inner_text("#nb-chips"),
          pg.inner_html("#nb-chips"))
    P.close_editor(pg)
    said = pg.evaluate("""() => fetch('/server/pushraker/extensions')
        .then(r => r.text())""")
    check("no key or token in what the page is given", fake.AGENT_KEY
          not in said and s.token not in said)
    # Enable plugin
    tab(pg, "plugins")
    settings(pg)
    check("Enable plugin: on", switch(pg).get_attribute("aria-checked")
          == "true")
    switch(pg).click()
    check("...off greys the rest", pg.evaluate("""() => document
        .querySelector('.px-gear-auto').inert"""))
    done(pg)
    text = save(pg)
    check("...saved with the rest", "Obico: disabled" in text, text)
    tab(pg, "plugins")
    check("Disabled in place of the dot", "Disabled" in row(pg).inner_text()
          and row(pg).locator(".px-dot").count() == 0)
    pg.reload()
    pg.wait_for_timeout(2500)
    check("its section is gone", by_plugins(pg) == [], by_plugins(pg))
    tab(pg, "plugins")
    settings(pg)
    switch(pg).click()
    done(pg)
    save(pg)
    pg.reload()
    pg.wait_for_timeout(2500)
    check("on again: all of it back", by_plugins(pg) == BOTH
          and pg.evaluate("""() => fetch('/server/pushraker/extensions')
          .then(r => r.json()).then(d => (d.result || d).extensions
          .find(x => x.id === 'obico').options.find(o => o.id ===
          'printers').value)""") == {"printer": 1}, by_plugins(pg))
    uninstalling(pg, "", "plugins")
    check("no errors on the page", pg.errors == [], pg.errors)
    b.close()
    s.close()


def test_others(url, p):
    print("Enable plugin: the other plugins, and nothing is lost")
    b = Q.browser(p, "--lang=en-GB")
    pg = opened(b, url)
    get = """() => fetch('/server/pushraker/config').then(r => r.json())
        .then(d => { const c = d.result || d; return JSON.stringify(
        [c.rows.slot_empty, c.templates.slot_empty || null]); })"""
    tab(pg, "stock")
    P.open_editor(pg, "slot_empty")
    pg.wait_for_timeout(1000)
    pg.select_option("#pr-prio", "max")
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(400)
    save(pg)
    before = pg.evaluate(get)
    check("(a notification of multiACE's changed)", '"max"' in before, before)
    tab(pg, "plugins")
    settings(pg, "multiACE")
    switch(pg).click()
    done(pg)
    save(pg)
    # A save of something else meanwhile
    pg.reload()
    pg.wait_for_timeout(2500)
    P.open_editor(pg, "started")
    pg.wait_for_timeout(1000)
    pg.select_option("#pr-prio", "low")
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(400)
    save(pg)
    tab(pg, "plugins")
    pictures(pg, "list-disabled", ".px-off")
    settings(pg, "multiACE")
    switch(pg).click()
    done(pg)
    save(pg)
    check("off, another save, on: as it was", pg.evaluate(get) == before,
          (before, pg.evaluate(get)))
    tab(pg, "plugins")
    settings(pg, "Automated Filament")
    check("AFC has the switch", switch(pg).count() == 1)
    pictures(pg, "afc-window")
    done(pg)
    settings(pg, "HelixScreen")
    check("HelixScreen doesn't", switch(pg).count() == 0)
    done(pg)
    settings(pg, "FFmpeg")
    pg.click(".px-en .nt-i")
    check("FFmpeg says what stops", "no pictures and no live video"
          in pg.inner_text(".px-en .nt-tip"))
    done(pg)
    check("no errors on the page", pg.errors == [], pg.errors)
    b.close()


def banner(pg):
    """The banner about a plugin that a printer lacks: not for one that is
    turned off."""
    on = [True]

    def lists(route):
        got = route.fetch()
        data = got.json()
        for x in data.get("plugins") or []:
            if x["id"] == "afc":
                x["enabled"] = on[0]
                x["printers"] = [{"id": "beta", "name": "Beta",
                                  "fits": True, "on": False}]
        route.fulfill(response=got, json=data)
    pg.route("**/api/plugins", lists)
    said = []
    for on[0] in (True, False):
        pg.reload()
        pg.wait_for_timeout(3000)
        said.append("Automated Filament" in pg.evaluate("""() => {
            const b = document.getElementById('px-banner');
            return b && !b.hidden ? b.textContent : ''; }"""))
    check("the banner offers a plugin for a printer, not a disabled one",
          said == [True, False], said)
    pg.unroute("**/api/plugins")


def pulses(pg):
    """Just installed: its Settings pulses, scrolled to. (Every plugin of a
    checkout counts as installed: the list is changed on its way here.)"""
    there = [False]

    def lists(route):
        if route.request.method == "POST" and '"install"' in (
                route.request.post_data or ""):
            there[0] = True
            route.fulfill(json=dict(route.fetch(method="GET").json(),
                                    lines=["Obico installed"], error=""))
            return
        got = route.fetch()
        data = got.json()
        for x in data.get("plugins") or []:
            if x["id"] == "obico":
                x["installed"] = there[0]
        route.fulfill(response=got, json=data)
    pg.route("**/api/plugins", lists)
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.evaluate("""() => { window.glowed = []; new MutationObserver(l =>
        l.forEach(m => { const t = m.target; if (t.classList.contains(
        'pr-flash') && t.dataset.id) { window.glowed.push(t.dataset.id);
        setTimeout(() => { const r = t.getBoundingClientRect();
        window.seen = r.top >= 0 && r.bottom <= innerHeight; }, 900); } }))
        .observe(document.body, {subtree: true, attributes: true,
        attributeFilter: ['class']}); }""")
    tab(pg, "hm-plugins")
    row(pg).locator("button", has_text="Install").click()
    pg.evaluate("scrollTo(0, 0)")
    save(pg)
    pg.wait_for_timeout(2500)
    check("just installed: its Settings pulses, in view", pg.evaluate(
        "() => [glowed.includes('obico'), window.seen]") == [True, True],
        pg.evaluate("() => [glowed, window.seen]"))
    pg.unroute("**/api/plugins")
    pg.reload()
    pg.wait_for_timeout(2500)


def backup(pg, s):
    """In a backup without its token; restored onto the printers here by
    their names, disabled as it was."""
    def go():
        pg.evaluate("document.querySelector(\"[data-tab='backup']\")"
                    ".click()")
    post = """b => fetch('/api/plugins', {method: 'POST', headers:
        {'Content-Type': 'application/json'}, body: JSON.stringify(b)})
        .then(r => r.json())"""
    pg.evaluate(post, {"action": "enable", "id": "afc", "on": False})
    go()
    with pg.expect_download() as f:
        pg.evaluate("document.querySelector('[data-bk=download]').click()")
        pg.wait_for_timeout(500)
        pg.click("#bk-go")
    path = os.path.join(tempfile.mkdtemp(), "b.json")
    f.value.save_as(path)
    with open(path) as fh:
        text = fh.read()
    had = {x["id"]: x for x in json.loads(text)["pushraker"]["plugins"][
        "plugins"]}
    mine = had["obico"]["options"]
    check("in a backup: the server, and which is which by name; no token",
          mine["server"] == s.url and mine["printers"] == {"Beta": 2}
          and s.token not in text and had["obico"]["enabled"] is True
          and had["afc"]["enabled"] is False, had)
    pg.evaluate(post, {"action": "option", "id": "obico", "key": "server",
                       "value": ""})
    pg.evaluate(post, {"action": "enable", "id": "afc", "on": True})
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
    got = {x["id"]: x for x in pg.evaluate(
        "() => fetch('/api/plugins').then(r => r.json())")["plugins"]}
    o = {x["id"]: x["value"] for x in got["obico"]["options"]}
    check("restored, and asks for the token", o["server"] == s.url
          and o["printers"] == {"beta": 2}
          and "enter the access token" in got["obico"]["status"]["text"]
          and got["afc"]["enabled"] is False,
          (o, got["obico"]["status"], pg.inner_text("#pr-console")))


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
        check("a red dot", row(pg).locator(".px-dot").count() == 1
              and row(pg).locator(".px-dot.on").count() == 0)
        settings(pg)
        pictures(pg, "before-connecting")
        check("Same computer as Pushraker is offered",
              pg.locator("#px-con-same").count() == 1)
        pg.fill("#px-con-server", "http://127.0.0.1:9")
        pg.fill("#px-con-secret", s.token)
        said = connect(pg, "")
        check("nothing there: said", "doesn't answer" in said, said)
        pictures(pg, "connect-failed")
        pg.check("#px-con-same")
        check("ticked: greyed, with an address or none, never localhost",
              pg.is_disabled("#px-con-server") and "localhost" not in
              pg.input_value("#px-con-server"))
        pg.uncheck("#px-con-same")
        check("...cleared: what was typed", pg.input_value("#px-con-server")
              == "http://127.0.0.1:9")
        pg.fill("#px-con-server", s.url)
        pg.fill("#px-con-secret", s.token)
        connect(pg)
        sel = pg.locator(".px-pairs select")
        check("both printers, neither guessed, though one has that name",
              sel.count() == 2 and sel.nth(0).input_value() == ""
              and sel.nth(1).input_value() == "", sel.count())
        sel.nth(1).select_option(label="The other")
        pictures(pg, "connected")
        done(pg)
        check("a green dot", row(pg).locator(".px-dot.on").count() == 1)
        text = save(pg)
        check("saved once", text.count("Obico") == 1, text)
        conf = pg.evaluate("() => fetch('/api/plugins').then(r => r.text())")
        o = next(x for x in json.loads(conf)["plugins"]
                 if x["id"] == "obico")
        check("kept", {x["id"]: x["value"] for x in o["options"]}[
            "printers"] == {"beta": 2} and o["status"]["ok"]
            and s.token not in conf, o)
        # Associated by something other than this page's Save & Apply (what
        # version 1.0 had matched, taken over at the first look): there at
        # once after Connect
        pg.goto(url + "p/beta/")
        pg.wait_for_timeout(2500)
        change = """v => fetch('/api/plugins', {method: 'POST', headers:
            {'Content-Type': 'application/json'}, body: JSON.stringify(
            {action: 'option', id: 'obico', key: 'printers',
             value: {beta: v}})}).then(r => r.json())"""
        pg.evaluate(change, "")
        pg.reload()
        pg.wait_for_timeout(2500)
        check("(not associated: no section)", by_plugins(pg) == [])
        pg.evaluate(change, 2)
        tab(pg, "hm-plugins")
        settings(pg)
        connect(pg)
        pg.wait_for_timeout(500)
        check("connected: the section is there without a reload",
              by_plugins(pg) == BOTH, by_plugins(pg))
        pg.goto(url + "p/beta/")
        pg.wait_for_timeout(2500)
        check("the associated printer has the section", by_plugins(pg)
              == BOTH, by_plugins(pg))
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        check("...the other doesn't", by_plugins(pg) == [], by_plugins(pg))
        banner(pg)
        pulses(pg)
        backup(pg, s)
        pg.goto(url + "p/beta/")
        pg.wait_for_timeout(2500)
        tab(pg, "hm-plugins")
        settings(pg)
        pg.fill("#px-con-secret", s.token)
        connect(pg)
        done(pg)
        pg.goto(url + "p/beta/")
        pg.wait_for_timeout(2500)
        uninstalling(pg, "/p/beta", "hm-plugins")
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
            test_others(url, p)
            test_standalone(p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
