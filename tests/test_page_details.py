#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings pages in a real browser, as a person uses them: the first
press in the editor, a new custom notification's destinations, windows that
don't open over each other, names for a screen reader, and what one printer
answers never shown as another's.

    python3 tests/test_page_details.py [part of a test's name]

DETAILS_SHOTS=<folder>: pictures of each, at 1280 and 360 pixels. Needs
Playwright and a Chrome or Chromium, as test_settings_page.py does; skipped,
and said so, without them."""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
import test_page_saves as V  # noqa: E402
from test_quiet_page import add_dest, bulk  # noqa: E402
from test_settings_page import check  # noqa: E402
from pushraker import extensions  # noqa: E402

SHOTS = os.environ.get("DETAILS_SHOTS", "")
CROW = """[...document.querySelectorAll('#nt-crows tr[data-crow]')].map(
    tr => tr.querySelector('.nt-name').textContent.replace('✕', '') + ' '
    + (tr.querySelector('.st-lab') || {textContent:
       tr.querySelector('td[data-st] input').checked}).textContent)"""


def shot(pg, name, sel=""):
    """What is on the screen, at both sizes (sel: scrolled to)."""
    if not SHOTS:
        return
    was = pg.viewport_size
    for w, h in ((1280, 900), (360, 740)):
        pg.set_viewport_size({"width": w, "height": h})
        pg.wait_for_timeout(300)
        if sel:
            pg.locator(sel).first.evaluate(
                "e => e.scrollIntoView({block: 'center'})")
            pg.wait_for_timeout(200)
        pg.screenshot(path=os.path.join(SHOTS, f"show-{name}-{w}.png"))
    pg.set_viewport_size(was)
    pg.wait_for_timeout(300)


def new_custom(pg, name):
    V.tab(pg, "custom")
    pg.click("#nt-add-custom")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    pg.wait_for_timeout(1200)
    pg.fill("#pr-cname", name)
    pg.fill("#pr-when", "printer.heater_bed.temperature > 50")
    pg.wait_for_timeout(1000)
    pg.evaluate("document.getElementById('pr-data-ok').click()")
    pg.wait_for_selector("#pr-data:not(.open)", state="attached")
    pg.wait_for_timeout(300)


# ---- on a printer ------------------------------------------------------
def test_custom_destinations(b, url, errors):
    print("A new custom notification's destinations")
    pg = V.page(b, url, errors)
    add_dest(pg, "ntfy", "Phone")
    pg.fill("#nt-server", "http://127.0.0.1:9")
    pg.fill("#dp-table input[data-chan-dest]", "topic")
    new_custom(pg, "hot_bed")
    got = pg.evaluate(CROW)
    check("one destination, with its starting ticks: ticked",
          got == ["hot_bed true"], got)
    shot(pg, "2-custom", "#nt-crows")
    add_dest(pg, "email", "Mail")
    add_dest(pg, "ntfy", "Faults")
    bulk(pg, 1)
    V.tab(pg, "stock")
    pg.evaluate("document.querySelector(\"#nt-rows tr[data-row='error'] "
                ".st-btn\").click()")
    pg.locator(".st-menu label", has_text="Faults").locator("input").check()
    new_custom(pg, "cold_bed")
    pg.evaluate("[...document.querySelectorAll('#nt-crows .st-btn')].pop()"
                ".click()")
    got = pg.evaluate("[...document.querySelectorAll('.st-menu label')].map("
                      "l => [l.textContent.trim(), l.firstChild.checked])")
    check("an ordinary one and an email account (by what email gets) are, "
          "one kept for a few things isn't", got == [
              ["Phone", True], ["Mail", True], ["Faults", False]], got)
    shot(pg, "2-custom-three", "#nt-crows")
    pg.close()


def test_do_nothing_times(b, url, errors):
    print("Do not disturb: a set of times that does nothing")
    pg = V.page(b, url, errors)
    pg.evaluate("document.querySelector(\"[data-tab='dnd']\").click()")
    pg.click("#dn-add")
    pg.click("#dn-rules [data-now='']")
    box = {w: pg.locator(f"#dn-rules [data-what={w}]")
           for w in ("lower", "faults", "off")}
    says = "(document.querySelector('.dn-idle') || {}).textContent"
    check("a new set: nothing said", not pg.evaluate(says), pg.evaluate(says))

    def ticked():
        return [w for w in box if box[w].is_checked()]
    box["off"].check()
    box["off"].uncheck()
    check("Send nothing ticked and unticked: the priority is lowered again",
          ticked() == ["lower"], ticked())
    box["faults"].check()
    box["lower"].uncheck()
    box["off"].check()
    box["off"].uncheck()
    check("...or what was ticked before it", ticked() == ["faults"], ticked())
    box["faults"].uncheck()
    check("nothing ticked: said", pg.evaluate(says) == "Does nothing: none "
          "of the three boxes is ticked",
          pg.evaluate(says))
    shot(pg, "idea1-nothing-chosen", ".dn-rule")
    box["lower"].check()
    for day in pg.locator("#dn-rules .dn-day").all():
        day.click()
    check("no day: said", pg.evaluate(says) == "Does nothing: no day chosen",
          pg.evaluate(says))
    shot(pg, "idea2-no-day", ".dn-rule")
    pg.locator("#dn-rules .dn-day").first.click()
    check("a day chosen: gone", not pg.evaluate(says), pg.evaluate(says))
    pg.close()


def test_names(b, url, errors):
    print("Names for a screen reader")
    pg = V.page(b, url, errors)
    add_dest(pg, "ntfy", "Phone")
    row = pg.get_by_role("textbox", name="Topic")
    names = [n for n in row.evaluate_all(
        "x => x.filter(e => e.matches('#dp-table *')).map(e => "
        "e.getAttribute('aria-labelledby').split(' ').map(i => "
        "document.getElementById(i)).map(e => e.getAttribute('aria-label') "
        "|| e.textContent).join(' '))")]
    check("a destination's topic boxes: whose, and Topic", len(names) == 2
          and names[1] == "System notifications Topic"
          and names[0].endswith(" Topic") and len(names[0]) > 8, names)
    V.tab(pg, "stock")
    n = pg.get_by_role("checkbox", name="Print complete Phone").count()
    check("one destination: each notification's checkbox is named by the "
          "notification and the destination", n == 1, n)
    add_dest(pg, "ntfy", "Tablet")
    V.tab(pg, "stock")
    n = pg.get_by_role("button", name="Print complete All").count()
    check("two: the drop-down by the notification and what it says", n == 1,
          n)
    V.tab(pg, "general")
    n = pg.get_by_role("textbox", name="Phone Topic").count()
    check("a printer's Destinations table: the same", n == 1, n)
    pg.close()


def test_many_lines(b, url, errors):
    print("Destinations not set up: many lines")
    pg = V.page(b, url, errors)
    for i in range(3):
        add_dest(pg, "ntfy", f"D{i}")
    V.save(pg)
    pg.set_viewport_size({"width": 360, "height": 740})
    pg.wait_for_timeout(300)
    text = "document.getElementById('pr-dest-bad').innerText"
    got = pg.evaluate(text)
    check("three on a phone: a line for each",
          got.count("check configuration") == 3 and "D0" in got, got)
    pg.set_viewport_size({"width": 1280, "height": 900})
    for i in range(3, 5):
        add_dest(pg, "ntfy", f"D{i}")
    V.save(pg)
    got = pg.evaluate(text)
    check("five on a computer: a line for each",
          got.count("check configuration") == 5, got)
    pg.set_viewport_size({"width": 360, "height": 740})
    pg.wait_for_timeout(300)
    got = pg.evaluate(text)
    check("five on a phone: one line",
          got == "5 destinations disabled, check configuration", got)
    V.tab(pg, "general")
    shot(pg, "idea4-many-lines")
    pg.locator("#pr-dest-bad a:visible").click()
    pg.wait_for_timeout(300)
    got = pg.input_value("#ds-name"), pg.locator(
        "#ds-form .nt-live-bad, #dp-table .nt-live-bad").count()
    check("...its link opens the first, what it needs outlined",
          got[0] == "D0" and got[1] > 0, got)
    pg.close()


def test_guide_links(b, url, errors):
    print("The editor's Guide link: beside the name, to the section about it")
    ref = extensions.catalog_ref() or "main"
    docs = f"https://github.com/noon92/pushraker/blob/{ref}/docs/"
    pg = V.page(b, url, errors)
    new_custom(pg, "a_chamber_that_stays_hot_40_min")
    V.tab(pg, "stock")
    look = """() => { const g = document.getElementById('pr-guide'),
        box = document.querySelector('#pr-data .pr-modal-box'),
        like = getComputedStyle(document.getElementById('px-guide-small')),
        is = getComputedStyle(g), t = document.getElementById(
        'pr-data-title').getBoundingClientRect(), a = g.getBoundingClientRect(),
            grid = document.querySelector('.pr-data-grid')
                .getBoundingClientRect(), w = box.getBoundingClientRect();
        return { gap: Math.round(a.left - t.right), same: a.top < t.bottom
            && a.bottom > t.top, above: a.bottom <= grid.top,
            inside: a.right <= w.right && box.scrollWidth <= box.clientWidth,
            look: ['fontSize', 'fontWeight', 'color'].every(
                k => is[k] === like[k]), href: g.href,
            links: document.querySelectorAll('#pr-guide').length }; }"""
    for key, row, to in (
            ("complete", "[data-tpl='complete']", "templates.md#the-editor"),
            ("custom", "#nt-crows [data-ctpl]",
             "templates.md#custom-notifications")):
        for w, h in ((1200, 900), (390, 844), (320, 568)):
            pg.set_viewport_size({"width": w, "height": h})
            pg.evaluate("s => document.querySelector(s).click()", row)
            pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
            pg.wait_for_timeout(500)
            got = pg.evaluate(look)
            check(f"{key}, {w} px: right of the name, in the window's "
                  "heading, as Plugins and harnesses has it",
                  got["same"] and got["gap"] == 10 and got["above"]
                  and got["inside"] and got["look"] and got["links"] == 1,
                  got)
            check(f"...to {to}", got["href"] == docs + to, got["href"])
            if SHOTS:
                pg.screenshot(path=os.path.join(
                    SHOTS, f"guide-{key}-{w}.png"))
            pg.evaluate("document.getElementById('pr-data-cancel').click()")
            pg.wait_for_selector("#pr-data:not(.open)", state="attached")
    pg.set_viewport_size({"width": 1280, "height": 900})
    # A destination's Guide: its type's section
    heading = "document.getElementById('ds-guide-link').href"
    for kind, to in (("ntfy", "ntfy"), ("discord", "in-a-server-channel"),
                     ("discord_dm", "as-a-direct-message"),
                     ("homeassistant", "home-assistant")):
        add_dest(pg, kind, "To " + kind)
        got = pg.evaluate(heading)
        check(f"a {kind} destination's Guide", got
              == docs + "destinations.md#" + to, got)
    got = pg.evaluate("""() => [...document.querySelectorAll('a[href]')]
        .map(a => a.href).filter(h => h.includes('noon92/pushraker/blob/'))""")
    check("every link to the docs on the page: this build's branch",
          len(got) > 25 and all(f"/blob/{ref}/" in h for h in got),
          [h for h in got if f"/blob/{ref}/" not in h])


# ---- standalone, two printers --------------------------------------------
def to(pg, pid):
    pg.click(f"[data-printer-dot='{pid}']")
    pg.wait_for_timeout(1200)


def test_editor_first_press(pg, url):
    print("The editor: the first press on a button at its end")
    pg.goto(url + "p/beta/")
    pg.wait_for_timeout(2500)
    pg.set_viewport_size({"width": 1366, "height": 768})
    V.tab(pg, "stock")
    for button in ("#pr-data-cancel", "#pr-data-ok"):
        pg.evaluate("document.querySelector(\"[data-tpl='complete']\")"
                    ".click()")
        pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
        pg.wait_for_timeout(1500)
        top = "document.querySelector('#pr-data .pr-modal-box').scrollTop"
        # (the pointer beside the boxes that scroll themselves)
        x = pg.locator("#pr-data .pr-modal-box").bounding_box()["x"] + 8
        pg.mouse.move(x, 400)
        pg.mouse.wheel(0, 3000)
        pg.wait_for_timeout(500)
        was = pg.evaluate(top)
        at = pg.locator(button).bounding_box()
        pg.mouse.click(at["x"] + at["width"] / 2, at["y"] + at["height"] / 2)
        pg.wait_for_timeout(700)
        check(f"scrolled to its end, {button} closes it at once", was > 20
              and not pg.locator("#pr-data.open").count(),
              (was, pg.evaluate(top)))
        if pg.locator("#pr-data.open").count():
            pg.evaluate("document.getElementById('pr-data-cancel').click()")
            pg.wait_for_timeout(500)
    pg.set_viewport_size({"width": 1280, "height": 900})


def test_add_title(pg, url):
    print("Standalone: + Add destination from a printer's tab")
    pg.goto(url + "p/beta/")
    pg.wait_for_timeout(2500)
    V.tab(pg, "stock")
    look = """[document.querySelector('h1 > span').textContent,
        document.getElementById('pr-off-all').checkVisibility()]"""
    was = pg.evaluate(look)
    pg.evaluate("document.querySelector('#ds-body .ds-add').click()")
    pg.wait_for_timeout(400)
    got = pg.evaluate(look)
    check("no printer's name in the title, nor its red line",
          was == ["Pushraker - Beta", True] and got == ["Pushraker", False],
          (was, got))
    shot(pg, "3-add-destination")


def test_enable_ask(pg, url):
    print("Standalone: Notifications disabled, and a console")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    add_dest(pg, "ntfy", "Phone")
    pg.fill("#nt-server", "http://127.0.0.1:9")
    for who in ("Alpha", "Beta"):
        pg.fill(f"#dp-table input[data-chan-of='{who}']", "topic")
    held = []
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-run-close:enabled", timeout=30000)
    pg.route("**/api/printers", lambda r: held.append(r))
    pg.click("#pr-run-close")
    pg.wait_for_timeout(300)
    # (another console before the answer: here Send Test's)
    pg.evaluate("document.getElementById('ds-test').click()")
    pg.wait_for_selector("#pr-run.open")
    for r in held:
        r.continue_()
    pg.wait_for_timeout(1000)
    pg.unroute("**/api/printers")
    over = pg.locator("#en-modal.open").count()
    check("asked late, a console open: not over it", held and not over,
          (len(held), over))
    if over:
        pg.click("#en-no")
    pg.wait_for_selector("#pr-run-close:enabled", timeout=60000)
    pg.click("#pr-run-close")
    pg.wait_for_timeout(1000)
    n = pg.locator("#en-modal.open").count()
    check("...but once that is closed", n == 1, n)
    if n:
        pg.click("#en-no")


def told(pid, **meta):
    """That printer's settings as they come, with these in meta."""
    def answer(route):
        if route.request.method != "GET":
            return route.continue_()
        r = route.fetch()
        d = r.json()
        d["result"]["meta"].update(meta)
        d["result"]["reminders"] = [{"id": "aa11", "name": f"Clean {pid}",
                                     "every": 50, "used": 60}]
        return route.fulfill(response=r, json=d)
    return answer


def test_other_printer(pg, url):
    print("Standalone: one printer's answers on another's page")
    count = {"aa11": {"count": 60, "done": 0, "undo": False}}
    zero = {"aa11": {"count": 0, "done": time.time(), "undo": True}}
    prints = {"printing": True, "muted": False, "file": "alpha.gcode",
              "link": ""}
    held = []
    pg.route("**/p/alpha/server/pushraker/config", told(
        "alpha", mute=prints, maintenance=count))
    pg.route("**/p/beta/server/pushraker/config", told(
        "beta", mute=None, maintenance=count))
    pg.route("**/p/alpha/server/pushraker/mute", lambda r:
             held.append(r) if r.request.method == "POST"
             else r.fulfill(status=500, body="{}"))
    pg.route("**/p/*/server/pushraker/maintenance", lambda r: r.fulfill(
        json={"result": {"maintenance": zero}}))
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    V.tab(pg, "general")
    here = pg.inner_text("#mp-row")
    pg.click("#mp-btn")
    pg.wait_for_timeout(200)
    to(pg, "beta")
    for r in held:
        r.fulfill(json={"result": dict(prints, muted=True)})
    pg.wait_for_timeout(500)
    got = pg.is_visible("#mp-row"), pg.is_disabled("#mp-btn")
    check("Mute this print, answered once another printer is open: not "
          "shown there", "alpha.gcode" in here and held
          and got == (False, False), (here, got))
    to(pg, "alpha")
    got = pg.inner_text("#mp-btn")
    check("...but on its own page, come back to", got == "Unmute", got)
    # A reminder's Done, on a page just loaded
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    V.tab(pg, "general")
    say = "document.querySelector('.mr-count').textContent"
    was = pg.evaluate(say)
    pg.click("[data-mr-done]")
    pg.wait_for_timeout(400)
    done = pg.evaluate(say)
    to(pg, "beta")
    to(pg, "alpha")
    got = pg.evaluate(say)
    check("a reminder's Done: still done when the printer is come back to",
          "60" in was and done.startswith("0 of") and got == done,
          (was, done, got))
    # Deleted on both: the window names each printer
    pg.click("[data-mr-del]")
    to(pg, "beta")
    pg.click("[data-mr-del]")
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger.open")
    got = pg.inner_text("#pr-danger")
    check("the window at Save & Apply names each reminder's printer, the "
          "open one's too", "Clean alpha (Alpha)" in got
          and "Clean beta (Beta)" in got, got)
    shot(pg, "idea3-window")
    pg.click("#pr-danger-no")
    # Done, then Discard changes
    pg.click("#pr-close")
    pg.click("#pr-discard-yes")
    pg.wait_for_timeout(500)
    pg.click("[data-mr-done]")
    pg.wait_for_timeout(400)
    pg.fill("#nt-name", "Beta 2")
    pg.click("#pr-close")
    pg.click("#pr-discard-yes")
    pg.wait_for_timeout(500)
    got = pg.evaluate(say)
    check("...and after Discard changes", got.startswith("0 of"), got)
    pg.unroute_all()


if __name__ == "__main__":
    V.ONE = [test_custom_destinations, test_do_nothing_times, test_names,
             test_many_lines, test_guide_links]
    V.TWO = [test_editor_first_press, test_add_title, test_other_printer,
             test_enable_ask]
    V.main()
    print(f"\n{V.P._passes} passed, {V.P._failures} failed")
    sys.exit(1 if V.P._failures else 0)
