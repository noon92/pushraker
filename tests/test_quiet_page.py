#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_settings_page.py): the notifications a new destination starts with, and "No
notifications chosen." above the buttons.

  python3 tests/test_quiet_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_settings_page as P  # noqa: E402

check, browser = P.check, P.browser
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
ALWAYS = "mon,tue,wed,thu,fri,sat,sun"


def shot(pg, name, sel=""):
    if SHOTS:
        (pg.locator(sel) if sel else pg).screenshot(
            path=os.path.join(SHOTS, f"show-{name}.png"))


def opened(b, url, width=1280, height=900, before=None):
    pg = b.new_page(viewport={"width": width, "height": height})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append((e.stack or str(e))[:400]))
    # (nothing leaves this computer)
    pg.route(lambda u: "127.0.0.1" not in u and not u.startswith(
        ("data:", "blob:")), lambda r: r.abort())
    if before:
        before(pg)
    pg.goto(url)
    pg.wait_for_timeout(2500)
    if pg.locator("[data-a=agree]").count():
        pg.click("[data-a=agree]")
        pg.wait_for_timeout(900)
    return pg


def add_dest(pg, kind, name):
    pg.evaluate("document.querySelector('#ds-body .ds-add').click()")
    pg.wait_for_timeout(300)
    pg.select_option("#ds-type", kind)
    pg.fill("#ds-name", name)
    pg.wait_for_timeout(300)


def save(pg, danger=False):
    pg.click("#pr-save")
    if danger:
        pg.click("#pr-danger-yes")
    pg.wait_for_timeout(3500)
    text = pg.inner_text("#pr-console")
    pg.click("#pr-run-close")
    pg.wait_for_timeout(700)
    if pg.locator("#en-modal.open").count():
        pg.click("#en-no")
        pg.wait_for_timeout(300)
    return text


CONFIG = """pid => fetch((pid ? `/p/${pid}` : '') +
    '/server/pushraker/config').then(r => r.json()).then(d => d.result)"""
# With one destination, the Stock notifications tab has a checkbox for
# each notification: the ones ticked
TICKED = """[...document.querySelectorAll('#nt-rows tr[data-row]')]
    .filter(tr => tr.querySelector('td[data-st] input:checked'))
    .map(tr => tr.dataset.row).sort()"""
SHOWN = """[...document.querySelectorAll('#nt-rows tr[data-row]')]
    .map(tr => tr.dataset.row)"""


def defaults(pg, kind, pid=""):
    """The stock notifications the page shows that are on by default (by
    email: email's)."""
    shown = pg.evaluate(SHOWN)
    c = pg.evaluate(CONFIG, pid)
    return sorted(m["id"] for m in c["meta"]["rows"] if m["id"] in shown
                  and m["default"]["email" if kind == "email"
                                   else "enabled"])


def tick(pg, row):
    pg.evaluate("r => document.querySelector(`#nt-rows tr[data-row='${r}'] "
                "td[data-st] input[type=checkbox]`).click()", row)
    pg.wait_for_timeout(150)


def open_dest(pg, name):
    pg.evaluate("n => [...document.querySelectorAll('#ds-body [data-dest]')]"
                ".find(b => b.textContent === n).click()", name)
    pg.wait_for_timeout(400)


def bulk(pg, which, row=0):
    """A destination's table, a printer's Notifications button: Add to
    all (0) or Remove from all (1)."""
    pg.locator("#dp-table td[data-dp-printer] .st-btn").nth(row).click()
    pg.locator("#dp-table .st-menu .mn-i").nth(which).click()
    pg.wait_for_timeout(200)


def goes(pg, pid, did):
    c = pg.evaluate(CONFIG, pid)
    # (those the page shows: not of hardware the printer lacks, nor
    # Spoolman's without Spoolman)
    return sorted(m["id"] for m in c["meta"]["rows"]
                  if did in c["rows"][m["id"]]["to"] and not m["hidden"]
                  and not (m["group"] == "spoolman"
                           and not c["meta"]["spoolman"])
                  and not m["id"].startswith("pushraker"))


def test_new_destination(url, p):
    print("A new destination starts with the notifications that are on "
          "by default")
    b = browser(p)
    try:
        pg = opened(b, url)
        add_dest(pg, "ntfy", "Phone")
        want = defaults(pg, "push")
        got = pg.evaluate(TICKED)
        check("a push destination, its type chosen: those, ticked, before "
              "anything is saved", got == want and len(want) > 10
              and "complete" in want and "progress" not in want,
              (got, want))
        check("...its Notifications button says how many",
              pg.inner_text("#dp-table .st-btn").startswith(
                  f"{len(want)} of "), pg.inner_text("#dp-table"))
        pg.select_option("#ds-type", "email")
        pg.wait_for_timeout(300)
        mail = defaults(pg, "email")
        got = pg.evaluate(TICKED)
        check("the type changed to email, nothing ticked by hand: email's "
              "defaults (the faults)", got == mail and "error" in mail
              and "complete" not in mail, (got, mail))
        pg.select_option("#ds-type", "ntfy")
        pg.wait_for_timeout(300)
        tick(pg, "complete")
        tick(pg, "progress")
        mine = pg.evaluate(TICKED)
        pg.select_option("#ds-type", "gotify")
        pg.wait_for_timeout(300)
        check("ticks changed by hand stay when the type changes again",
              pg.evaluate(TICKED) == mine
              and "complete" not in mine and "progress" in mine, mine)
        pg.select_option("#ds-type", "ntfy")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        pg.fill("#dp-table input[data-chan-dest]", "topic")
        shot(pg, "new-destination-1280")
        save(pg)
        c = pg.evaluate(CONFIG, "")
        did = c["destinations"][0]["id"]
        check("saved as they were on the page", goes(pg, "", did) == mine,
              (goes(pg, "", did), mine))
        # A second one: the first doesn't change
        add_dest(pg, "ntfy", "Tablet")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        pg.fill("#dp-table input[data-chan-dest]", "tablet")
        check("a second destination starts with them too, as its table "
              "says", pg.inner_text("#dp-table .st-btn").startswith(
                  f"{len(want)} of "), pg.inner_text("#dp-table"))
        save(pg)
        c = pg.evaluate(CONFIG, "")
        ids = {d["name"]: d["id"] for d in c["destinations"]}
        check("...saved so, and the first is as it was",
              goes(pg, "", ids["Phone"]) == mine
              and goes(pg, "", ids["Tablet"]) == want,
              goes(pg, "", ids["Tablet"]))
        # An existing one, its type changed: nothing ticked for it
        open_dest(pg, "Phone")
        before = pg.inner_text("#dp-table .st-btn")
        pg.select_option("#ds-type", "gotify")
        pg.wait_for_timeout(300)
        check("a saved destination's type changed: its notifications "
              "don't", pg.inner_text("#dp-table .st-btn") == before
              and before.startswith(f"{len(mine)} of "), before)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_types_and_banner(url, p):
    print("The Type list, a type's limit, the banner about macros, a "
          "custom notification's Delete")
    b = browser(p)
    try:
        seen = {"macros": [{"id": "", "name": "u1-martha", "current": 2,
                            "latest": 3}]}
        pg = opened(b, url, 1200, before=lambda q: q.route(
            "**/server/pushraker/extensions", lambda r: _with(r, seen)))
        text = pg.inner_text("#px-banner")
        check("the banner names the printer, then Macros v3",
              "⬆️ u1-martha: Macros v3 is available. Show macros" in text
              and pg.locator("#px-banner-text b").first.inner_text()
              == "u1-martha: Macros v3", text)
        shot(pg, "banner-macros-1200", "#px-banner")
        pg.evaluate("document.querySelector('#ds-body .ds-add').click()")
        pg.wait_for_timeout(300)
        groups = pg.evaluate(
            "[...document.querySelectorAll('#ds-type optgroup')].map(g => "
            "[g.label, [...g.children].map(o => o.textContent)])")
        check("two groups, each by name, Other last", groups == [
            ["Popular", ["Discord (direct message)",
                         "Discord (server channel)", "Email",
                         "Home Assistant", "ntfy", "Telegram", "Webhook"]],
            ["More", ["Bark", "Gotify", "Matrix", "Mattermost",
                      "Pushbullet", "Pushover", "Rocket.Chat", "Signal",
                      "Slack", "Other (Apprise address)"]]], groups)
        gap = """() => { const w = document.querySelector(
            '#nt-provider-hint .nt-public');
            return w && w.checkVisibility() ? [w.textContent,
            w.getBoundingClientRect().top - document.querySelector('#ds-type')
            .getBoundingClientRect().bottom] : null; }"""
        got = {}
        for kind in ("pushbullet", "gotify", "bark", "matrix", "apprise",
                     "email", "webhook", "ntfy"):
            pg.select_option("#ds-type", kind)
            pg.wait_for_timeout(150)
            got[kind] = pg.evaluate(gap)
        check("Pushbullet's limit",
              (got["pushbullet"] or [""])[0]
              == "Free accounts: up to 500 notifications per month.", got)
        check("each limit right under the drop-down, and only where there "
              "is one", all(got[k] and 0 <= got[k][1] <= 8 for k in (
                  "pushbullet", "gotify", "bark", "matrix", "apprise"))
              and not any(got[k] for k in ("email", "webhook", "ntfy")), got)
        colours = pg.evaluate("""['pr-data-delete', 'pr-data-reset',
            'nx-send', 'pr-data-cancel'].map(i => { const n =
            document.getElementById(i), was = n.style.display;
            n.style.display = ''; const c = getComputedStyle(n);
            const out = c.backgroundColor + c.color; n.style.display = was;
            return out; })""")
        check("Delete has the colour of the buttons beside it",
              len(set(colours)) == 1, colours)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def _with(route, more):
    """The printer's own answer, with this in it."""
    import json
    r = route.fetch()
    data = r.json()
    data["result"].update(more)
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(data))


def test_none_chosen(url, p):
    print("Notifications enabled, none chosen")
    b = browser(p)
    try:
        pg = opened(b, url)
        said = "() => getComputedStyle(document.getElementById('pr-none'))" \
               ".display === 'none' ? '' : " \
               "document.getElementById('pr-none').innerText"
        pg.evaluate("document.querySelector(\"#me-acc [data-tab='general']"
                    "\").click()")
        pg.wait_for_timeout(300)
        if not pg.is_checked("#nt-enabled"):
            pg.evaluate("document.getElementById('nt-enabled').click()")
        check("some chosen: nothing said", pg.evaluate(said) == "",
              pg.evaluate(said))
        for name in ("Phone", "Tablet"):
            open_dest(pg, name)
            bulk(pg, 1)
        check("none: \"No notifications chosen.\" in red above the "
              "buttons, with a link", pg.evaluate(said)
              == "No notifications chosen. Choose"
              and pg.evaluate("getComputedStyle(document.getElementById("
                              "'pr-none')).color") == "rgb(255, 107, 107)",
              pg.evaluate(said))
        shot(pg, "none-chosen-1280")
        pg.set_viewport_size({"width": 360, "height": 740})
        pg.wait_for_timeout(300)
        shot(pg, "none-chosen-360")
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.click("#pr-none-go")
        pg.wait_for_timeout(600)
        check("the link opens Stock notifications", pg.evaluate(
            "document.querySelector('.tb-tab.on[data-tab]').dataset.tab")
            == "stock")
        pg.evaluate("document.getElementById('nt-enabled').click()")
        pg.wait_for_timeout(200)
        check("notifications disabled: that is said, not this",
              pg.evaluate(said) == "")
        pg.evaluate("document.getElementById('nt-enabled').click()")
        save(pg)
        check("saved with none chosen: still said after the save",
              pg.evaluate(said) == "No notifications chosen. Choose",
              pg.evaluate(said))
        open_dest(pg, "Phone")
        bulk(pg, 0)
        check("some chosen again: gone", pg.evaluate(said) == "")
        save(pg)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_history(url, p):
    print("Notification history: held back by Do not disturb")
    b = browser(p)
    try:
        pg = opened(b, url)
        now = time.time()
        entries = [
            {"id": "1", "time": now, "rid": "paused", "key": "paused",
             "label": "Print paused", "title": "Paused", "body": "x",
             "pictures": [], "sends": [
                 {"name": "Tablet", "type": "ntfy", "ok": False,
                  "held": "off", "tries": 0, "cause": "Do not disturb",
                  "at": now, "log": []},
                 {"name": "Mail", "type": "email", "ok": False,
                  "held": "faults", "tries": 0, "at": now, "log": []}]},
            {"id": "2", "time": now, "rid": "paused", "key": "paused",
             "label": "Print paused", "title": "Paused", "body": "x",
             "pictures": [], "sends": [
                 {"name": "Tablet", "type": "ntfy", "ok": False,
                  "held": "off", "tries": 0, "at": now, "log": []},
                 {"name": "Phone", "type": "ntfy", "ok": True, "tries": 1,
                  "at": now, "log": []}]}]
        pg.route("**/server/pushraker/history?*", lambda r: r.fulfill(json={
            "result": {"entries": entries, "page": 0, "pages": 1,
                       "count": 2, "size": 10, "keep": 27, "mb": 5,
                       "counts": {"own": 2}, "totals": {"count": 2,
                                                        "size": 10}}}))
        pg.evaluate("document.querySelector(\"[data-tab='history']\")"
                    ".click()")
        pg.wait_for_timeout(1200)
        flags = pg.evaluate("[...document.querySelectorAll('#hi-grid .hi-n')]"
                            ".map(n => [(n.querySelector('.hi-flag') || {})"
                            ".textContent || '', !!n.querySelector("
                            "'.hi-flag.bad')])")
        check("held back everywhere: \"Do not disturb\" on it, not \"not "
              "sent\" in red; sent to another: nothing on it",
              flags == [["Do not disturb", False], ["", False]], flags)
        shot(pg, "history-1280")
        pg.click("#hi-grid .hi-n")
        pg.wait_for_timeout(400)
        text = pg.inner_text("#hi-sends")
        check("opened: each destination says why",
              "Not sent: Do not disturb" in text
              and "Not sent: Do not disturb, only faults and errors"
              in text and "Failed" not in text, text)
        shot(pg, "history-opened-1280")
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_two_printers(p):
    print("Standalone: a new destination's notifications, on every "
          "printer")
    # (QUIET_STANDALONE: one that runs already, with Alpha and Beta)
    srv = None if os.environ.get("QUIET_STANDALONE") else subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip() if srv \
            else os.environ["QUIET_STANDALONE"]
        pg = opened(b, url + "p/alpha/")
        add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "topic")
        want = defaults(pg, "push", "alpha")
        counts = pg.evaluate("[...document.querySelectorAll('#dp-table "
                             "td[data-dp-printer] .st-btn')].map(b => "
                             "b.textContent)")
        check("ticked on both printers, as the destination's table shows",
              len(counts) == 2 and all(
                  x.startswith(f"{len(want)} of ") for x in counts), counts)
        shot(pg, "new-destination-two-printers-1280")
        # One unticked on the open printer; the other printer opened, and
        # another unticked there
        tick(pg, "started")
        pg.click("[data-printer-dot='beta']")
        pg.wait_for_timeout(1200)
        check("the other printer's page, opened: ticked there too",
              pg.evaluate(TICKED) == want, pg.evaluate(TICKED))
        tick(pg, "cancelled")
        said = save(pg)
        did = pg.evaluate(CONFIG, "alpha")["destinations"][0]["id"]
        got = goes(pg, "alpha", did), goes(pg, "beta", did)
        check("saved once: the defaults on both, but what was unticked "
              "on each", got == (
                  [r for r in want if r != "started"],
                  [r for r in want if r != "cancelled"]), (got, said))
        # A second destination, the other printer never opened
        pg.reload()
        pg.wait_for_timeout(2500)
        add_dest(pg, "ntfy", "Tablet")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "tablet")
        save(pg)
        ids = {d["name"]: d["id"] for d in pg.evaluate(
            CONFIG, "alpha")["destinations"]}
        got = [goes(pg, x, ids["Tablet"]) for x in ("alpha", "beta")]
        check("a destination added from one printer's page, the other "
              "never opened: the defaults on both", got == [want, want],
              got)
        check("...and the first destination as it was",
              (goes(pg, "alpha", ids["Phone"]),
               goes(pg, "beta", ids["Phone"])) == (
                  [r for r in want if r != "started"],
                  [r for r in want if r != "cancelled"]))
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        if srv:
            srv.kill()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    # (QUIET_PAGE: a tests/serve_page.py that runs already, never saved to)
    port = P.free_port()
    srv = None if os.environ.get("QUIET_PAGE") else subprocess.Popen(
        [sys.executable, os.path.join(HERE, "serve_page.py"), str(port)],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        url = srv.stdout.readline().strip() if srv \
            else os.environ["QUIET_PAGE"]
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
            # (in this order: each goes on from what the one before saved)
            test_new_destination(url, p)
            test_none_chosen(url, p)
            test_history(url, p)
            test_types_and_banner(url, p)
            test_two_printers(p)
    finally:
        if srv:
            srv.terminate()
            srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
