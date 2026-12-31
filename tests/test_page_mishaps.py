#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings pages in a real browser, when something goes wrong on the
way: an answer that is slow or lost, another printer opened meanwhile, a
window left by the keyboard or the mouse.

    python3 tests/test_page_mishaps.py [part of a test's name]

Needs Playwright and a Chrome or Chromium, as test_settings_page.py does;
skipped, and said so, without them."""

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pages import settle  # noqa: E402
import test_page_saves as S  # noqa: E402
import test_quiet_page as Q  # noqa: E402
import test_settings_page as P  # noqa: E402
from test_page_saves import CONFIG, page, save, tab  # noqa: E402
from test_settings_page import check  # noqa: E402

# Requests whose address and body have these words wait so many ms
SLOW = """([words, ms]) => { const f = window.fetch;
    window.fetch = (u, o) => words.every(w => (String(u) + ' '
        + ((o || {}).method || 'GET') + ' ' + ((o || {}).body || ''))
        .includes(w)) ? new Promise(r => setTimeout(r, ms))
        .then(() => f(u, o)) : f(u, o); }"""
UNSAVED = "() => document.getElementById('pr-unsaved').style.display !== 'none'"


def go(pg, pid, wait=1300):
    pg.click(f"[data-printer-dot='{pid}']")
    settle(pg, wait)


def discard(pg):
    pg.click("#pr-close")
    pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
    pg.click("#pr-discard-yes")
    settle(pg, 600)


def fresh(pg, url, pid="alpha"):
    pg.goto(url + f"p/{pid}/")
    settle(pg, 2300)


def says(route, body, status=200):
    route.fulfill(status=status, json=body)


def press(pg, key, times=1):
    for _ in range(times):
        pg.keyboard.press(key)
        pg.wait_for_timeout(120)


# ---- on a printer --------------------------------------------------------
def test_typed_stays(b, url, errors):
    """What is typed on Stock notifications, when the rows are drawn
    again: after Obico's Connect, and after a save that failed."""
    print("Numbers typed on Stock notifications, the rows drawn again")
    pg = page(b, url, errors)
    now = """() => ['nt-driver-hot', 'nt-layers', 'nt-report-interval']
        .map(i => document.getElementById(i).value)"""
    typed = ["90", "3", "45"]
    tab(pg, "stock")
    pg.fill("#nt-driver-hot", "90")
    pg.select_option("#nt-layers", "3")
    pg.fill("#nt-report-interval", "45")
    pg.evaluate("window.PushrakerPage.rowsNow()")
    settle(pg, 800)
    got = pg.evaluate(now), pg.evaluate(UNSAVED), pg.evaluate(
        """() => document.getElementById('nt-driver-hot').closest('tr')
        .classList.contains('nt-chg')""")
    check("read again (Connect): as typed, unsaved, its row marked",
          got == (typed, True, True), got)
    tab(pg, "stock")
    pg.fill("#nt-driver-hot", "")
    pg.evaluate("window.PushrakerPage.rowsNow()")
    settle(pg, 800)
    got = pg.input_value("#nt-driver-hot"), "nt-live-bad" in (
        pg.get_attribute("#nt-driver-hot", "class"))
    check("...an emptied one: still empty, and outlined", got == ("", True),
          got)
    pg.fill("#nt-driver-hot", "90")
    tab(pg, "plugins")
    settle(pg, 600)
    pg.locator(".px-row", has_text="Obico").first.locator(
        "button", has_text="Settings").click()
    pg.click(".px-en .dn-sw")
    pg.click("#pr-danger-yes")
    settle(pg, 400)
    pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/config"),
             lambda r: says(r, {"error": {"message": "No space left"}}, 503)
             if r.request.method == "POST" else r.continue_())
    text = save(pg)
    pg.unroute_all()
    # (Moonraker of December 2026 drops an error's text: it comes as an
    # answer then, and only where the page asked for it)
    pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/config"),
             lambda r: says(r, {"result": {"pushraker_error": {
                 "code": 507, "message": "The disk is full"}}})
             if r.request.method == "POST" and "errors=said"
             in r.request.url else r.continue_())
    said = save(pg)
    pg.unroute_all()
    check("a save refused, said in an answer: with its reason",
          "The disk is full" in said, said)
    got = pg.evaluate(now)
    check("a save refused, a plugin's switch with it: as typed",
          "No space left" in text and got == typed, (text, got))
    text = save(pg)
    got = pg.evaluate(CONFIG, "")
    check("...saved again: that is what is stored",
          (got["driver_temp"], got["layers_complete"], got["report_interval"])
          == (90, 3, 45), text)
    pg.close()


def test_progress_over(b, url, errors):
    print("Progress: Prints over ... minutes")
    pg = page(b, url, errors)
    tab(pg, "stock")
    got = pg.input_value("#nt-progress-over"), pg.evaluate("""() => {
        const a = document.getElementById('nt-progress-over'),
            b = document.getElementById('nt-pm-25');
        return !!(a.compareDocumentPosition(b) & 4); }""")
    check("30 by default, before the percentages", got == ("30", True), got)
    pg.fill("#nt-progress-over", "")
    pg.click("#pr-save")
    settle(pg, 600)
    check("empty: outlined, and not saved", "nt-live-bad" in (
        pg.get_attribute("#nt-progress-over", "class")) and
        pg.evaluate(CONFIG, "")["progress_over"] == 30)
    pg.fill("#nt-progress-over", "0")
    text = save(pg)
    check("0 is kept", pg.evaluate(CONFIG, "")["progress_over"] == 0, text)
    for width in (360, 375):
        pg.set_viewport_size({"width": width, "height": 700})
        settle(pg, 400)
        got = pg.evaluate("""() => [25, 50, 75].map(m => Math.round(
            document.getElementById('nt-pv-' + m)
            .getBoundingClientRect().top))""")
        check(f"{width} wide: the three percentages on one line",
              len(set(got)) == 1, got)
    own = """() => document.querySelector('tr[data-row="progress"]')
        .classList.contains('nt-over-own')"""
    check("Prints over fits beside Edit: it stays there", not pg.evaluate(own))
    pg.evaluate("""() => { document.querySelector(
        'tr[data-row="progress"] td.nt-data').style.width = '150px'; }""")
    settle(pg, 400)
    check("...where it doesn't, it has a line of its own", pg.evaluate(own))
    pg.close()


def test_not_loaded(b, url, errors):
    """The settings come late, then not at all; an incoming webhook whose
    answer is lost; a plugin uninstalled."""
    print("Settings that don't load, and an answer that is lost")
    pg = page(b, url, errors)
    config = (lambda u: u.split("?")[0].endswith("/server/pushraker/config"))
    look = """() => [getComputedStyle(document.getElementById('pr-off-all'))
        .display !== 'none', getComputedStyle(
        document.getElementById('pr-loading'), '::before').display]"""
    held = []
    pg.route(config, lambda r: held.append(r))
    pg.reload()
    pg.wait_for_timeout(1500)
    early = pg.evaluate(look)
    pg.click("#pr-save", force=True)
    pg.wait_for_timeout(300)
    check("the settings aren't here yet: not said to be disabled, and the "
          "wheel turns", early == [False, "block"], early)
    for r in held:
        says(r, {"error": {"message": "Gone"}}, 502)
    pg.wait_for_timeout(1500)
    late = pg.evaluate(look), pg.inner_text("#pr-loading")
    check("...they can't be loaded: said, still not disabled, no wheel",
          late[0] == [False, "none"] and "Gone" in late[1], late)
    pg.unroute_all()
    pg.reload()
    settle(pg, 2300)
    tab(pg, "plugins")
    settle(pg, 600)
    row = pg.locator(".px-row", has_text="Obico").first
    row.locator("button", has_text="Settings").click()
    pg.click(".px-en .dn-sw")
    pg.click("#pr-danger-yes")
    settle(pg, 400)
    row.locator("button", has_text="Settings").click()
    pg.evaluate("""() => [...document.querySelectorAll('a, button')].find(
        x => x.offsetParent && /^Uninstall/.test(x.textContent.trim()))
        .click()""")
    settle(pg, 300)
    if pg.locator("#pr-danger-yes").is_visible():
        pg.click("#pr-danger-yes")
    settle(pg, 400)
    said = row.inner_text()
    check("a plugin turned off, then uninstalled: marked as removed, and "
          "only that", "Removed when you save" in said
          and "Changed when you save" not in said, said)
    pg.close()


def test_reset_running(b, url, errors):
    """The Reset window while the reset runs."""
    print("Reset, while it runs")
    pg = page(b, url, errors)
    tab(pg, "backup")
    pg.evaluate(SLOW, [["reset_now"], 3000])
    pg.click("#rs-open")
    pg.wait_for_selector("#rs-modal.open")
    pg.locator("#rs-what [data-c=custom]").check()
    pg.wait_for_selector("#rs-yes:enabled", timeout=9000)
    pg.click("#rs-yes")
    settle(pg, 300)
    pg.evaluate("document.querySelector('#rs-what [data-c=stock]').click()")
    pg.evaluate("document.getElementById('rs-no').click()")
    pg.keyboard.press("Escape")
    settle(pg, 200)
    got = (pg.is_visible("#rs-modal"), pg.is_disabled("#rs-yes"),
           pg.is_disabled("#rs-no"), pg.inner_text("#rs-yes"))
    check("it says so; Cancel, a tick and Escape do nothing",
          got == (True, True, True, "Resetting…"), got)
    pg.wait_for_selector("#bk-done.open", timeout=9000)
    check("...then Reset complete, the window gone",
          not pg.is_visible("#rs-modal"))
    pg.close()


def test_lost_upload_answer(b, url, errors):
    """Send to Pushraker team: one answer about the upload lost."""
    print("Send to Pushraker team, one answer lost")
    pg = page(b, url, errors)
    seen = {"sent": 0, "asked": 0}

    def diag(route):
        act = json.loads(route.request.post_data or "{}").get("action")
        seen["sent"] += act == "send"
        if act == "file":
            if seen["sent"]:
                seen["asked"] += 1
                if seen["asked"] in (2, 3):
                    return route.abort()
            f = {"name": "x.zip", "path": "/x", "size": 1e6, "until": 2e9,
                 "can_send": True, "upload": {"running": True, "percent": 40}
                 if seen["sent"] else None}
            if seen["asked"] > 5:
                f["code"] = "ABC-123"
            return says(route, {"result": {"file": f}})
        return says(route, {"result": {}})
    pg.route("**/server/pushraker/diagnostics*", diag)
    tab(pg, "about")
    pg.wait_for_selector("#ab-send:visible")
    pg.click("#ab-send")
    pg.wait_for_selector("#ds-send:enabled", timeout=9000)
    pg.click("#ds-send")
    for _ in range(20):
        pg.wait_for_timeout(400)
        if seen["asked"] > 3 or not pg.is_visible("#ds-modal"):
            break
    check("the box stays", seen["asked"] > 3 and pg.is_visible("#ds-modal"),
          seen)
    settle(pg, 2500)
    check("...and shows the identifier",
          pg.is_visible("#ds-code") and pg.inner_text("#ds-code") == "ABC-123")
    pg.close()


def test_editor_slow(b, url, errors):
    """The editor, when its preview or its other parts are slow."""
    print("The editor on a slow connection")
    pg = page(b, url, errors)
    edit = "document.querySelector('[data-tpl=\"complete\"]').click()"
    pg.evaluate(SLOW, [["/preview"], 4000])
    pg.evaluate(edit)
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)", timeout=20000)
    for w in (1280, 360):
        pg.set_viewport_size({"width": w, "height": 740})
        spin = pg.locator("#pr-prev-in .mini-spin")
        got = spin.count() and spin.bounding_box()
        check(f"no preview yet: a wheel, not an empty box ({w} px)",
              bool(got) and got["width"] > 20, got)
        shot(pg, f"preview-{w}")
    pg.wait_for_selector("#pr-prev .pr-pt", timeout=15000)
    check("...then the preview", not pg.locator("#pr-prev-in .mini-spin")
          .count() or "Print" in pg.inner_text("#pr-prev-in"))
    pg.close()
    pg = page(b, url, errors)
    pg.evaluate(SLOW, [["/pushraker/codemirror"], 60000])
    pg.evaluate(edit)
    settle(pg, 700)
    check("loading: its placeholder", pg.locator(
        "#pr-data.open.pr-ed-loading").count() == 1)
    pg.keyboard.press("Escape")
    settle(pg, 300)
    got = pg.is_visible("#pr-data"), pg.evaluate(
        "document.body.classList.contains('pr-locked')")
    check("Escape closes it", got == (False, False), got)
    pg.evaluate(edit)
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)", timeout=20000)
    got = pg.input_value("#pr-t-title")
    check("opened again, no answer ever: usable within seconds",
          bool(got) and pg.is_visible("#pr-data-cancel"), got)
    settle(pg, 8500)       # (the first opening's wait is over)
    check("...and it stays open", pg.is_visible("#pr-data-cancel"))
    pg.close()


def test_custom_editor(b, url, errors):
    """Load example by keyboard; a value put before a text that starts
    with a tag; a deleted one's name."""
    print("Custom notifications: by keyboard, and a name still taken")
    pg = page(b, url, errors)
    tab(pg, "custom")
    pg.focus("#nt-example")
    press(pg, "ArrowDown", 2)
    settle(pg, 500)
    got = pg.is_visible("#pr-data"), pg.input_value("#nt-example")
    check("Load example, the arrow keys: nothing opens, one is shown",
          not got[0] and got[1], got)
    press(pg, "Enter")
    ready = "#pr-data.open:not(.pr-ed-loading)"
    pg.wait_for_selector(ready, timeout=20000)
    name = pg.input_value("#pr-cname")
    check("...Enter: that one, in the editor", bool(name), name)
    pg.fill("#pr-cname", "again")
    pg.fill("#pr-data-text", "{% if job.file %}printing{% endif %}")
    pg.focus("#pr-data-text")
    pg.evaluate("document.getElementById('pr-data-text')"
                ".setSelectionRange(0, 0)")
    pg.evaluate("""() => document.querySelector(
        '#pr-pick [data-expr]:not([data-ph])').click()""")
    settle(pg, 300)
    got = pg.input_value("#pr-data-text")
    check("a value put before a text that starts with a tag: in braces",
          got.startswith("{{ ") and "}}{% if job.file %}" in got, got)
    pg.fill("#pr-data-text", "Hello")
    pg.click("#pr-data-ok")
    pg.wait_for_selector("#pr-data.open", state="hidden", timeout=9000)
    save(pg)
    pg.locator("#nt-crows [data-cdel]:visible").last.click()
    pg.click("#nt-add-custom")
    pg.wait_for_selector(ready, timeout=20000)
    pg.fill("#pr-cname", "again")
    settle(pg, 1500)
    got = pg.inner_text("#pr-cname-wrap + .nt-live-msg")
    check("a deleted one's name: said that it is free after saving",
          "until you save" in got, got)
    pg.close()


def test_mouse_and_keys(b, url, errors):
    """A plugin's Settings: text selected past the window's edge, and
    Uninstall and Install another version by keyboard."""
    print("A plugin's Settings, by mouse and by keyboard")
    pg = page(b, url, errors)
    tab(pg, "plugins")
    settle(pg, 700)

    def settings():
        pg.locator(".px-row", has_text="Obico").first.locator(
            "button", has_text="Settings").click()
        pg.wait_for_selector("#pr-danger.open")
        settle(pg, 300)
    settings()
    box = pg.locator("#pr-danger-title").bounding_box()
    pg.mouse.move(box["x"] + 20, box["y"] + 8)
    pg.mouse.down()
    pg.mouse.move(8, box["y"] + 8, steps=6)
    pg.mouse.up()
    settle(pg, 300)
    check("pressed inside, let go outside: still open",
          pg.is_visible("#pr-danger"))
    if not pg.is_visible("#pr-danger"):
        settings()
    pg.focus(".px-gear-rm a")
    was = pg.inner_text(".px-gear-rm")
    press(pg, "Enter")
    gone = pg.inner_text(".px-gear-rm")
    press(pg, "Space")
    check("Uninstall: Enter, and Space takes it back",
          gone != was and pg.inner_text(".px-gear-rm") == was, (was, gone))
    stops = []
    for _ in range(14):
        press(pg, "Tab")
        stops.append(pg.evaluate("document.activeElement.className"))
    check("Tab stops at Install another version",
          any("pr-left" in x for x in stops), stops)
    # Install another version: in the same window, never a moment without
    # one, though the list takes a while
    pg.route("**/server/pushraker/extensions*", lambda r: (
        time.sleep(.6), r.continue_())[1])
    pg.evaluate("""() => { window.away = 0; const b = document
        .getElementById('pr-danger'), look = () => { if (!b.classList
        .contains('open')) window.away++; requestAnimationFrame(look); };
        requestAnimationFrame(look); }""")
    pg.click("#pr-danger a.pr-left")
    pg.wait_for_selector(".px-ver-list select", timeout=9000)
    pg.unroute_all()
    pg.wait_for_timeout(200)
    shot(pg, "another-version")
    lines = pg.eval_on_selector_all(".px-ver-list select option",
                                    "x => x.map(o => o.text)")
    check("Install another version: a drop-down, in place of Settings at "
          "once", len(lines) > 2 and pg.evaluate("window.away") == 0
          and pg.is_disabled("#pr-danger-yes"),
          (lines[:4], pg.evaluate("window.away")))
    old = pg.evaluate("""[...document.querySelectorAll('.px-ver-list option')]
        .find(o => !o.disabled).value""")
    pg.select_option(".px-ver-list select", old)
    pg.click("#pr-danger-yes")
    pg.wait_for_timeout(400)
    check("...one chosen: Settings is back, and it waits for Save & Apply",
          pg.is_visible("#pr-danger") and pg.is_visible("#pr-unsaved"))
    pg.mouse.click(8, 8)
    settle(pg, 300)
    check("a click outside closes it, as before",
          not pg.is_visible("#pr-danger"))
    pg.close()


def shot(pg, name):
    out = os.environ.get("PICTURES")
    if out:
        pg.screenshot(path=os.path.join(out, name + ".png"))


# ---- standalone, two printers --------------------------------------------
def test_dnd_discard(pg, url):
    """Do not disturb turned on from Beta's page, then Discard on Alpha's."""
    print("Standalone: Do not disturb, and Discard on another printer's page")
    fresh(pg, url)
    go(pg, "beta")
    tab(pg, "dnd")
    pg.click("#dn-add")
    settle(pg, 300)
    pg.fill(".dn-name", "Guests")
    pg.click(".dn-rule .dn-sw")
    settle(pg, 900)
    go(pg, "alpha")
    tab(pg, "general")
    pg.fill("#nt-name", "Alpha 2")
    discard(pg)
    tab(pg, "dnd")
    got = pg.locator(".dn-rule").count()
    stored = """() => fetch('/p/alpha/server/pushraker/do_not_disturb')
        .then(r => r.json()).then(d => d.result.times)"""
    # (and the one a new install has)
    check("still listed", got == 2 and "Guests" in pg.inner_text(
        "#dn-rules"), got)
    pg.click("#dn-add")
    settle(pg, 200)
    pg.locator(".dn-name:visible").first.fill("Night")
    save(pg)
    got = pg.evaluate(stored)
    check("...another added and saved: both stored",
          "Guests" in str(got) and "Night" in str(got), got)


def test_fill_in(pg, url):
    """Fill in, its answer after another printer was opened."""
    print("Standalone: Fill in, another printer opened meanwhile")

    asked = []

    def info(route):
        asked.append(route.request.url)
        ip = "10.0.0.11" if "/p/alpha/" in route.request.url else "10.0.0.22"
        says(route, {"result": {"system_info": {"network": {"eth0": {
            "ip_addresses": [{"family": "ipv4", "address": ip}]}}}}})
    pg.route("**/machine/system_info*", info)
    fresh(pg, url)
    tab(pg, "general")
    pg.evaluate(SLOW, [["/p/alpha/machine/system_info"], 2500])
    pg.click("#rh-fill")
    go(pg, "beta")       # (its General: the tab that is open stays)
    settle(pg, 2500)
    check("Alpha's addresses don't open on Beta",
          not pg.is_visible("#rh-fill-menu"))
    if pg.is_visible("#rh-fill-menu"):
        pg.click("#rh-fill")
    asked.clear()
    pg.click("#rh-fill")
    for _ in range(10):
        pg.wait_for_timeout(400)
        if pg.is_visible("#rh-fill-menu"):
            break
    got = pg.inner_text("#rh-fill-menu")
    check("...pressed there: Beta's own",
          "10.0.0.22" in got and "10.0.0.11" not in got, (got, asked))
    pg.unroute_all()


def test_late_answer(pg, url):
    """A printer's slow answer, come once another printer's page is open:
    what is saved there is that printer's."""
    print("Standalone: a slow answer for the printer just left")
    fresh(pg, url)
    tab(pg, "general")
    pg.evaluate(SLOW, [["/p/alpha/machine/system_info"], 2000])
    pg.click("#rh-fill")
    go(pg, "beta")
    settle(pg, 2000)
    was = pg.evaluate(CONFIG, "/p/alpha")["name"]
    pg.fill("#nt-name", "Beta 2")
    text = save(pg)
    got = [pg.evaluate(CONFIG, "/p/" + x)["name"] for x in ("alpha", "beta")]
    check("saved on Beta's page: stored in Beta, Alpha as it was",
          got == [was, "Beta 2"], (got, text))


def test_first_answer_lost(pg, url):
    """Pushraker's own settings not read as the page opens."""
    print("Standalone: Pushraker's settings unread at first")
    lost = []

    def once(route):
        if not lost:
            lost.append(1)
            return route.abort()
        route.continue_()
    pg.route(lambda u: u.split("?")[0].endswith("/api/printers"), once)
    fresh(pg, url)
    tab(pg, "general")
    check("nothing unsaved", lost and not pg.evaluate(UNSAVED))
    pg.fill("#nt-name", "Alpha 3")
    pg.click("#pr-save")
    settle(pg, 800)
    ran = pg.is_visible("#pr-run")
    if ran:
        S.close_run(pg)
    got = pg.evaluate(CONFIG, "/p/alpha")["name"]
    check("a printer's setting can be saved", ran and got == "Alpha 3",
          (got, pg.inner_text("#pr-status")))
    fresh_port = "document.getElementById('hm-port').value"
    pg.wait_for_function(fresh_port, timeout=9000)
    check("...and they are read again", int(pg.evaluate(fresh_port)) > 0)
    pg.unroute_all()


def test_add_next(pg, url):
    """Printers added one after another: what was chosen for one isn't
    the next one's; and the job's answer lost once."""
    print("Standalone: Add printer, one after another")
    fresh(pg, url)
    tab(pg, "printers")
    pg.route("**/api/probe*", lambda r: says(r, {
        "found": True, "model": "Voron 2.4", "harness": "",
        "macros_present": True, "plugins": []}))
    form = """() => [document.getElementById('hm-kind').value,
        document.getElementById('hm-harness').value]"""

    def add(ip, name, harness="", **more):
        if harness:
            pg.select_option("#hm-harness", harness)
        pg.fill("#hm-addr", ip)
        pg.fill("#hm-name", name)
        for k, v in more.items():
            pg.fill("#hm-" + k, v)
        pg.click("#hm-add")
        settle(pg, 900)
        return pg.evaluate(form), pg.inner_text("#hm-addout")
    first = pg.evaluate("""() => [...document.getElementById('hm-harness')
        .options].find(o => o.dataset.conn === 'moonraker'
        && !['', 'moonraker'].includes(o.value)).value""")
    got = add("10.0.0.7", "One", first)
    check("a harness chosen for one: the next one's is detected",
          got[0] == ["", ""], got)
    got = add("10.0.0.5", "Lab", "bambu", serial="01P00A000000001",
              code="12345678")
    check("after a Bambu Lab printer: the form as new", got[0] == ["", ""],
          got)
    got = add("10.0.0.6", "Octo", "marlin", okey="k" * 32)
    check("after OctoPrint: the form as new", got[0] == ["", ""], got)
    got = add("10.0.0.8", "Two")
    check("a Klipper printer then: no serial number asked for",
          "serial" not in got[1].lower(), got)
    sent, asked = [], []

    def apply(route):
        sent.append(json.loads(route.request.post_data))
        says(route, {"job": "j1"})

    def job(route):
        asked.append(1)
        if len(asked) == 2:
            return route.abort()
        done = len(asked) > 3
        says(route, {"lines": ["working"], "done": done, "result": [
            {"name": q["name"], "ok": False, "error": "test"}
            for q in sent[0]["printers"]] if done else None})
    pg.route("**/api/apply", apply)
    pg.route("**/api/jobs/j1", job)
    pg.click("#pr-save")
    for _ in range(12):
        pg.wait_for_timeout(800)
        if sent and pg.is_enabled("#pr-run-close"):
            break
        for q in ("#hm-mq-no", "#pr-modal-no"):
            if pg.is_visible(q):
                pg.click(q)
    got = {q["name"]: q["harness"] for q in sent[0]["printers"]} \
        if sent else {}
    check("sent with it: each its own harness", got == {
        "One": first, "Lab": "bambu", "Octo": "marlin", "Two": ""}, got)
    text = S.close_run(pg)
    check("one answer about it lost: asked again until it was done",
          len(asked) == 4 and "Failed to fetch" not in text,
          (len(asked), text))
    asked.clear()
    got = pg.evaluate("""() => window.Onboard.add([{ kind: 'marlin',
        name: 'R', address: '10.0.0.9' }], async () => false, () => {})
        .then(r => r.length, e => String(e))""")
    check("...Restore's list too", got == len(sent[0]["printers"]), got)
    pg.unroute_all()


def test_macros_of(pg, url):
    """Print-end macros, with another printer opened meanwhile."""
    print("Standalone: Print-end macros, and the other printer")
    calls = []
    base = {"file": True, "included": True, "current": True, "version": 6,
            "printer_version": 6, "compare": "same"}

    def macros(route):
        pid = route.request.url.split("/api/printers/")[1].split("/")[0]
        calls.append((route.request.method, pid))
        says(route, base if pid == "beta" else dict(
            base, current=False, printer_version=2, compare="older")
            if old else base)
    pg.route("**/api/printers/*/macros", macros)
    old = True
    fresh(pg, url)
    tab(pg, "general")
    settle(pg, 500)
    text = pg.inner_text("#mx-status")
    go(pg, "beta")
    got = pg.inner_text("#mx-status"), pg.is_visible("#mx-btn")
    check("Alpha's are old: said on Alpha's page, not on Beta's",
          text and got == ("", True), (text, got))
    old = False
    fresh(pg, url)
    tab(pg, "general")
    pg.evaluate(SLOW, [["/p/beta/server/pushraker/config", "GET"], 3000])
    pg.evaluate(SLOW, [["/api/printers/alpha/macros", "DELETE"], 2500])
    go(pg, "beta", 300)
    pg.click("#mx-btn")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    settle(pg, 1500)
    here = pg.evaluate("window.PUSHRAKER_PRINTER")
    calls.clear()
    pg.click("#pr-danger-yes")
    settle(pg, 200)
    check("Beta answers with Alpha's Remove open: Alpha's page stays",
          here == "alpha", here)
    go(pg, "beta", 4500)
    got = pg.evaluate("window.PUSHRAKER_PRINTER"), pg.inner_text(
        "#mx-status"), pg.is_enabled("#mx-btn")
    check("...confirmed: Alpha's are removed",
          [c for c in calls if c[0] == "DELETE"] == [("DELETE", "alpha")],
          calls)
    check("...and Beta, opened before it was done, says nothing of it",
          got == ("beta", "", True), got)
    pg.unroute_all()


def test_menu_keys(pg, url):
    """Add to all / Remove from all by keyboard."""
    print("Standalone: a destination's printers, by keyboard")
    fresh(pg, url)
    Q.add_dest(pg, "ntfy", "Phone")
    b = pg.locator("#dp-table .st-btn").first
    b.focus()
    press(pg, "Enter")
    press(pg, "Tab")
    got = pg.evaluate("document.activeElement.className")
    check("Tab goes into the menu", "mn-i" in got, got)
    for w in (1280, 360):
        pg.set_viewport_size({"width": w, "height": 740})
        settle(pg, 200)
        shot(pg, f"menu-{w}")
        got = pg.evaluate("""() => { const r = document.querySelector(
            '.st-menu').getBoundingClientRect();
            return [r.left >= 0, r.right <= innerWidth]; }""")
        check(f"...which fits ({w} px)", got == [True, True], got)
    pg.set_viewport_size({"width": 1280, "height": 900})
    press(pg, "Escape")
    got = pg.locator(".st-menu").count(), pg.evaluate(
        "document.activeElement.className")
    check("Escape closes it, back on its button",
          got == (0, "st-btn"), got)
    press(pg, "Enter")
    press(pg, "Tab")
    press(pg, "Enter")
    got = pg.locator("#dp-table .st-btn").first.inner_text()
    check("Enter on Add to all adds them", got.startswith("All"), got)
    discard(pg)


def test_editor_left(b, url, errors):
    """The editor on a slow printer: left while it loads; a phone's back
    button; the camera only when the notification uses it."""
    print("The editor, left while it loads, and a phone's back button")
    asked = []

    def slow(r):
        time.sleep(4)
        r.continue_()

    def one(r):
        got = r.fetch()
        d = got.json()
        cams = d["result"]["meta"]["cameras"]
        d["result"]["meta"]["cameras"] = {"case": cams["case"]}
        d["result"]["camera"] = "case"
        r.fulfill(response=got, json=d)
    pg = page(b, url, errors)
    pg.route("**/server/pushraker/config*", lambda r: one(r)
             if r.request.method == "GET" else r.continue_())
    pg.on("request", lambda q: "preview_image" in q.url and asked.append(
        json.loads(q.post_data or "{}").get("image")))
    pg.reload()
    settle(pg, 2500)
    tab(pg, "general")
    pg.fill("#nt-name", "changed-1")
    tab(pg, "stock")
    where = pg.url

    def opened():
        return pg.evaluate("document.querySelectorAll('.pr-modal.open')"
                           ".length")
    for how in ("a click beside it", "the back button", "Escape"):
        pg.route("**/server/pushraker/objects*", slow)
        pg.evaluate("document.querySelector(\"[data-tpl='bed_cooled']\")"
                    ".click()")
        pg.wait_for_selector("#pr-data.pr-ed-loading")
        if how == "a click beside it":
            pg.mouse.click(4, 4)
        elif how == "Escape":
            pg.keyboard.press("Escape")
        else:
            pg.evaluate("history.back()")
        pg.wait_for_timeout(300)
        check(f"while it loads, {how}: back on the page, what was changed "
              "still there", not opened() and pg.url == where
              and pg.input_value("#nt-name") == "changed-1", pg.url)
        pg.unroute("**/server/pushraker/objects*")
        pg.wait_for_timeout(4500 if how == "Escape" else 200)
    check("...and it doesn't open by itself later", not opened())
    # Loaded: the camera isn't asked for a picture, and back closes it
    del asked[:]
    pg.evaluate("document.querySelector(\"[data-tpl='bed_cooled']\").click()")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    settle(pg, 900)
    tile = "#pr-imgs [data-img=camera] .pr-th"
    pic = ("s => getComputedStyle(document.querySelector(s))"
           ".backgroundImage")
    check("a notification without the camera: an emoji, no picture taken",
          pg.inner_text(tile) == "📷" and "camera" not in asked,
          (pg.inner_text(tile), asked))
    pg.click("#pr-imgs [data-img=camera]")
    pg.wait_for_function(f"s => ({pic})(s) !== 'none'", arg=tile)
    check("clicked: its picture, in the tile too", asked.count("camera") == 1,
          asked)
    check("one camera, which is the default: nothing to choose",
          not pg.locator("#pr-cam, #pr-cams").count())
    pg.click("#pr-imgs [data-img=none]")
    settle(pg, 300)
    check("another picture chosen: the tile keeps the camera's",
          pg.evaluate(pic, tile) != "none" and asked.count("camera") == 1,
          asked)
    pg.evaluate("history.back()")
    pg.wait_for_timeout(300)
    check("back with a change in the editor: asks, as Close does",
          pg.is_visible("#pr-reset") and pg.is_visible("#pr-data"))
    pg.evaluate("history.back()")
    pg.wait_for_timeout(300)
    check("...back again: the question goes, the editor stays",
          not pg.is_visible("#pr-reset") and pg.is_visible("#pr-data"))
    pg.click("#pr-data-ok")
    pg.wait_for_selector("#pr-data.open", state="hidden", timeout=9000)
    was = pg.url
    pg.evaluate("history.back()")
    pg.wait_for_timeout(1200)
    check("no window open: one press leaves the page, or asks to",
          pg.url != was or pg.is_visible("body"), pg.url)
    pg.close()


def test_update_arrow(b, url, errors):
    """An update is available: the arrow left of About, and what glows as
    About is opened."""
    print("An update is available: the arrow beside About")
    says = {}

    def answer(r):
        got = {"checkable": True, "auto_offered": True, "auto": True,
               "method": "pip", "can_update": True, "newer": True,
               "latest": "9.9.9", "date": "", "closed": "9.9.9"}
        r.fulfill(json={"result": dict(got, **says), **dict(got, **says)})
    glow = """() => { window.glowed = [];
        new MutationObserver(l => l.forEach(m => {
            if (m.target.classList.contains('pr-flash')
                && !window.glowed.includes(m.target.id))
                window.glowed.push(m.target.id);
        })).observe(document.body, {subtree: true, attributes: true,
                                    attributeFilter: ['class']}); }"""
    pg = page(b, url, errors)
    pg.route("**/selfupdate*", answer)
    for what, now, want in (
            ("one that installs itself", {}, ["up-go"]),
            ("one that is installed another way",
             {"can_update": False, "method": "docker"}, ["up-check"]),
            ("none", {"newer": False}, [])):
        says.clear()
        says.update(now)
        pg.reload()
        settle(pg, 1500)
        tab(pg, "general")
        pg.evaluate(glow)
        there = pg.locator("[data-tab=about] .tb-new:visible").count()
        x = pg.evaluate("""() => { const r = document.createRange();
            const of = k => { const t = document.querySelector(
                `.tb-tab[data-tab=${k}]`).lastChild; r.selectNodeContents(t);
                return r.getBoundingClientRect().left; };
            return of('about') - of('history'); }""")
        at = """(() => { const a = document.querySelector('.tb-new');
            return a && [a.getBoundingClientRect().right, a.closest('.tb-tab')
                .getBoundingClientRect().left]; })()"""
        before = pg.evaluate(at)
        pg.click("[data-tab=about]")
        pg.wait_for_timeout(900)
        check("...the arrow is left of the open tab's line, and doesn't "
              "move", not want or (pg.evaluate(at) == before
                                   and before[0] <= before[1]), before)
        got = pg.evaluate("window.glowed.filter(x => x.startsWith('up-'))")
        check(f"{what}: the arrow, its banner closed, and the button that "
              "glows", (there, got) == (int(bool(want)), want), (there, got))
        check("...About stays in line with the others", abs(x) < .6, x)
        if os.environ.get("ARROW_SHOTS") and want:
            pg.screenshot(path=os.path.join(
                os.environ["ARROW_SHOTS"], f"arrow-{want[0]}.png"))
        if want == ["up-go"]:
            tab(pg, "general")
            name = pg.input_value("#nt-name")
            pg.fill("#nt-name", "Not saved")
            tab(pg, "about")
            pg.click("#up-go")
            settle(pg, 300)
            said = pg.inner_text("#up-status")
            asked = pg.locator("#pr-danger-yes").is_visible()
            tab(pg, "general")
            pg.fill("#nt-name", name)
            settle(pg, 600)
            check("Update with unsaved changes: says to save them first, "
                  "until they are", "Save or discard" in said and not asked
                  and "Save or discard" not in pg.evaluate(
                      "document.getElementById('up-status').textContent"),
                  (said, asked))
            pg.click("[data-tab=general]")
            check("...and the arrow stays", pg.locator(
                "[data-tab=about] .tb-new:visible").count() == 1)
    pg.unroute_all()


def glows_install(pg, what):
    """Hardware detected, its plugin not installed: the banner's link opens
    Plugins, and Install glows, to its end."""
    def needs(r):
        got = r.fetch()
        d = got.json()
        whole = d.get("result", d)
        for x in whole.get("extensions") or []:
            if x["id"] == "afc":
                x.update(installed=False, needed=True)
        for x in whole.get("plugins") or []:
            if x["id"] == "afc":
                x.update(installed=False, in_use=["Alpha"])
        # (a printer takes its time)
        time.sleep(.5)
        r.fulfill(response=got, json=d)
    for path in ("**/server/pushraker/extensions*", "**/api/plugins"):
        pg.route(path, lambda r: needs(r) if r.request.method == "GET"
                 else r.fulfill(json={"result": {"closed": []},
                                      "closed": []}))
    pg.reload()
    settle(pg, 2500)
    for when in ("the first time", "with the list there already",
                 "with Plugins open", "with Plugins open, once more",
                 "pressed again while it glows"):
        if when[0] == "p":
            pg.click("#px-banner-go")
            pg.wait_for_timeout(1000)
        elif "open" not in when:
            tab(pg, "about")
        pg.wait_for_selector("#px-banner-go")
        pg.click("#px-banner-go")
        pg.wait_for_timeout(2200)
        got = pg.evaluate("""() => [...document.querySelectorAll(
            '[data-px-act=install][data-px-id=afc]')].filter(
            b => b.offsetParent).map(b => b.classList.contains('pr-flash'))""")
        check(f"{what}, {when}: Install glows in the list as it is in the "
              "end", got == [True], got)
    pg.unroute_all()


def test_banner_install(b, url, errors):
    print("The banner about hardware found: Install glows")
    glows_install(page(b, url, errors), "on a printer")


def test_banner_install_alone(pg, url):
    print("Standalone: the banner about hardware found, and Install glows")
    fresh(pg, url)
    glows_install(pg, "standalone")


def diagnostics_ready(pg, what, alone):
    """The file is made while About is open, or another tab is."""
    now = {"left": -1, "file": None, "new": "new.zip"}

    def info():
        return dict(name=now["file"], path="/made.zip", size=1e6,
                    until=now.get("until", 2e9),
                    can_send=False) if now["file"] else None

    def step():
        now["left"] -= 1
        if now["left"] == 0 and now["new"]:
            now["file"] = now["new"]
        return now["left"] > 0

    def answer(r):
        url, how = r.request.url.split("?")[0], r.request.method
        body = json.loads(r.request.post_data or "{}")
        if url.endswith("/api/diagnostics/info"):
            out = {"file": info(), "job": "j" if now["left"] > 0 else ""}
        elif "/api/jobs/" in url:
            out = {"done": not step(), "error": "", "progress": {"done": 50}}
        elif url.endswith("/api/diagnostics") and how == "POST":
            now["left"], out = 3, {"job": "j"}
        elif body.get("action") == "start":
            now["left"], out = 3, {}
        elif body.get("action") == "progress":
            out = {"running": now["left"] > 0 and step(), "percent": 50}
        else:
            out = {"file": info()}
        r.fulfill(json=out if alone else {"result": out})
    for path in ("**/server/pushraker/diagnostics*", "**/api/diagnostics*",
                 "**/api/diagnostics/info*", "**/api/jobs/*"):
        pg.route(path, answer)
    pg.route("**/made.zip", lambda r: r.fulfill(
        body="zip", headers={"Content-Disposition": "attachment"}))
    got = []
    pg.on("download", lambda d: got.append(d.suggested_filename))
    banner = "#dg-banner:not([hidden])"

    def make(leave="", back=False):
        del got[:]
        tab(pg, "about")
        pg.click("#ab-diag")
        if pg.locator("#dg-modal.open").count():
            pg.click("#dg-go")
        pg.wait_for_timeout(600)
        if leave:
            tab(pg, leave)
        if back:
            tab(pg, "about")
        pg.wait_for_selector("#ab-diag:enabled", state="attached",
                             timeout=9000)
        pg.wait_for_timeout(900)
        return list(got), pg.locator(banner).count()
    pg.reload()
    settle(pg, 2500)
    check(f"{what}: no file, no banner", not pg.locator(banner).count())
    was = make()
    check("...About open as it is ready: downloaded once, and the banner",
          was == (["new.zip"], 1), was)
    now["new"] = "new2.zip"
    was = make("general", True)
    check("...About opened again meanwhile: the same",
          was == (["new2.zip"], 1), was)
    now["new"] = "new3.zip"
    was = make("general")
    check("...another tab open: only the banner", was == ([], 1), was)
    pg.click("#dg-banner-go")
    pg.wait_for_timeout(500)
    check("...its Download downloads it, and it is gone",
          got == ["new3.zip"] and not pg.locator(banner).count(), got)
    pg.reload()
    settle(pg, 2500)
    check("...and stays gone for that file", not pg.locator(banner).count())
    now["new"] = "new4.zip"
    make("general")
    pg.click("#dg-banner-x")
    check("...✕ closes it", not pg.locator(banner).count())
    # Its 24 hours are over with the page open
    now["new"], now["until"] = "new5.zip", time.time() + 6
    make("general")
    there = pg.locator(banner).count()
    now["file"] = None
    pg.wait_for_timeout(9000)
    check("...gone with the file", there == 1
          and not pg.locator(banner).count(), there)
    now["until"], now["file"] = 2e9, "new5.zip"
    # Another device cancels it: the file from before is still there
    now["new"] = ""
    was = make()
    check("...cancelled elsewhere: the earlier file isn't downloaded",
          was[0] == [], was)
    pg.unroute_all()


def test_diagnostics_ready(b, url, errors):
    print("The diagnostics file is ready")
    diagnostics_ready(page(b, url, errors), "on a printer", False)


def test_diagnostics_ready_alone(pg, url):
    print("Standalone: the diagnostics file is ready")
    fresh(pg, url)
    diagnostics_ready(pg, "standalone", True)


def test_address_after_switch(pg, url):
    """Back and Forward after another printer was opened: the address is
    the open printer's."""
    print("Standalone: Back and Forward after switching printers")
    fresh(pg, url)

    def window():
        tab(pg, "general")
        pg.click(".tb-panel[data-panel=general] .nt-i >> nth=0")
        tab(pg, "custom")
        pg.click("#nt-add-custom")
        pg.wait_for_selector(".pr-modal.open")
        settle(pg, 800)

    def where():
        return pg.evaluate("[location.pathname, window.PUSHRAKER_PRINTER]")
    go(pg, "alpha")
    window()
    pg.evaluate("history.back()")
    settle(pg, 600)
    go(pg, "beta")
    pg.evaluate("history.forward()")
    settle(pg, 600)
    got = where()
    check("Forward: the address is the open printer's",
          got == ["/p/beta/", "beta"], got)
    go(pg, "alpha")
    window()
    pg.keyboard.press("Escape")
    settle(pg, 400)
    go(pg, "beta")
    pg.reload()
    settle(pg, 2500)
    pg.evaluate("history.back()")
    settle(pg, 900)
    got = where()
    check("Back after a reload: the same", got[0] == f"/p/{got[1]}/", got)


ONE = (test_editor_left, test_update_arrow, test_banner_install,
       test_diagnostics_ready, test_typed_stays, test_progress_over,
       test_not_loaded,
       test_reset_running, test_lost_upload_answer,
       test_editor_slow, test_custom_editor, test_mouse_and_keys)
TWO = (test_first_answer_lost, test_banner_install_alone,
       test_diagnostics_ready_alone, test_address_after_switch,
       test_dnd_discard, test_late_answer,
       test_fill_in, test_add_next, test_macros_of, test_menu_keys)


if __name__ == "__main__":
    S.ONE, S.TWO = ONE, TWO
    S.main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
