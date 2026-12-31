#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_quiet_page.py): Pushraker's Do not
disturb tab, on a printer and on standalone with two printers.

  python3 tests/test_dnd_page.py [--shots=folder]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
from pages import settle  # noqa: E402
import test_quiet_page as Q  # noqa: E402

P = Q.P
check, opened, shot, save = Q.check, Q.opened, Q.shot, Q.save
ALWAYS = "mon,tue,wed,thu,fri,sat,sun"
# (a 24-hour clock)
CLOCK = dict(env=dict(os.environ, LANGUAGE="en_GB"))


def tab(pg):
    pg.evaluate("""() => { const t = document.querySelector("[data-tab='dnd']");
        t.closest('.tb-acc').classList.add('open'); t.click(); }""")
    settle(pg, 250)


def times(pg, pid=""):
    """As saved, without the ids the page gives them."""
    return [re.sub(r" id=\S+", "", x)
            for x in pg.evaluate(Q.CONFIG, pid)["do_not_disturb"]]


def schedule(pg):
    """A new one, on a schedule: the first in the list, open."""
    pg.click("#dn-add")
    pg.locator(".dn-rule").nth(0).locator("[data-now='']").click()


def unfold(pg):
    """Every one open."""
    for x in pg.locator(".dn-open[aria-expanded=false]").all()[::-1]:
        x.click()


def line(pg, n):
    return pg.locator(".dn-open").nth(n).inner_text().split("\n")


def discard(pg):
    pg.click("#pr-close")
    settle(pg, 300)
    if pg.locator("#pr-discard-yes").is_visible():
        settle(pg, 5400)
        pg.click("#pr-discard-yes")
        settle(pg, 900)


def pictures(pg, name):
    """The tab at 390 and 1200 px, whole."""
    for width in (390, 1200):
        pg.set_viewport_size({"width": width, "height": 1300})
        pg.evaluate("scrollTo(0, 0)")
        settle(pg, 300)
        shot(pg, f"dnd-{name}-{width}")
    pg.set_viewport_size({"width": 1280, "height": 900})
    settle(pg, 200)


def all_there(pg, one):
    """Nothing of an entry past the page's edge."""
    return pg.evaluate("""n => [...n.querySelectorAll('*')].filter(x =>
        x.checkVisibility() && x.getBoundingClientRect().right
        > innerWidth).length === 0 && document.documentElement.scrollWidth
        <= innerWidth""", one.element_handle())


def by_hand(pg, ids):
    """One that is turned on by hand: its switch works at once, and what
    is left of its hours is Pushraker's to know, not the page's."""
    was = times(pg)
    pg.click("#dn-add")
    one = pg.locator(".dn-rule").nth(0)
    check("a new one: turned on by hand, 8 hours, off",
          one.locator("[data-now='1']").get_attribute("aria-checked")
          == "true" and one.locator(".dn-hours").input_value() == "8"
          and one.locator(".dn-sw").get_attribute("aria-checked") == "false"
          and not one.locator(".dn-days").is_visible()
          and line(pg, 0) == ["For 8 hours", "Lower the priority by 1"],
          line(pg, 0))
    one.locator(".dn-name").fill("Movie #2, 50% off")
    one.locator("[data-what=faults]").check()
    pictures(pg, "by-hand")
    save(pg)
    mine = ("now 8h lower,faults to=* on=*",
            "name=Movie %232, 50%25 off")
    check("saved: off, and first in the list",
          times(pg) == [" ".join(mine)] + was, times(pg))
    # On
    before = time.time()
    one.locator(".dn-sw").click()
    settle(pg, 900)
    got = times(pg)[0]
    until = re.search(r"until=(\d+)", got)
    check("its switch: on at once, for 8 hours, nothing unsaved",
          until and abs(int(until[1]) - before - 8 * 3600) < 5
          and not pg.locator("#pr-unsaved").is_visible()
          and one.locator(".dn-sw").get_attribute("aria-checked") == "true",
          got)
    at = time.strftime("%H:%M", time.localtime(int(until[1])))
    said = line(pg, 0)
    check("...says until when and how much is left", said[0]
          == "Movie #2, 50% off" and said[1] in (
              f"On until {at} · 8 h left", f"On until {at} · 7 h 59 min left"),
          (said, at))
    check("...and the moons are there",
          pg.locator(".tb-moon").count() == 3 or pg.locator(
              ".tb-moon").count() > 0)
    pictures(pg, "by-hand-on")
    # An hour later on Pushraker's clock
    pg.evaluate("t => { const d = Date.now; Date.now = () => d() + t; }",
                3600 * 1000)
    one.locator(".dn-open").click()
    check("an hour on: less is left, the 8 in the box stays",
          line(pg, 0)[1] in (f"On until {at} · 7 h left",
                             f"On until {at} · 6 h 59 min left")
          and one.locator(".dn-hours").input_value() == "8", line(pg, 0))
    pg.reload()
    settle(pg, 2500)
    tab(pg)
    check("the page closed and opened: still on, to the same moment",
          times(pg)[0] == got and one.locator(".dn-sw").get_attribute(
              "aria-checked") == "true" and f"until {at}" in line(pg, 0)[1])
    # Something else unsaved while the switch is used
    unfold(pg)
    two = pg.locator(".dn-rule").nth(2)
    two.locator(".dn-name").fill("Nights")
    one.locator(".dn-sw").click()
    settle(pg, 900)
    check("off by its switch; what else is changed stays unsaved",
          times(pg) == [" ".join(mine)] + was
          and pg.locator("#pr-unsaved").is_visible()
          and two.locator(".dn-name").input_value() == "Nights"
          and "dn-is-off" in one.get_attribute("class"), times(pg))
    two.locator(".dn-sw").click()
    settle(pg, 900)
    check("a schedule turned off: kept, with what was changed in it",
          times(pg)[2] == was[1] + " paused name=Nights"
          and not pg.locator("#pr-unsaved").is_visible(), times(pg))
    # Turned on elsewhere, then saved here from a page that is older
    pg.evaluate("""l => fetch('/server/pushraker/do_not_disturb', {method:
        'POST', headers: {'Content-Type': 'application/json'}, body:
        JSON.stringify({switch: {line: l, was: l, on: true}})})""",
                pg.evaluate(Q.CONFIG, "")["do_not_disturb"][0])
    settle(pg, 500)
    one.locator(".dn-stay").check()
    save(pg)
    check("turned on elsewhere: a save here doesn't turn it off; until it "
          "is turned off, now", times(pg)[0] == " ".join(
              ("now stay lower,faults to=* on=* until=on", mine[1])),
          times(pg))
    settle(pg, 500)
    check("...and it says so", line(pg, 0)[1] == "On until I turn it off",
          line(pg, 0))
    # As it was
    one.locator(".dn-del").click()
    two = pg.locator(".dn-rule").nth(1)
    two.locator(".dn-name").fill("")
    two.locator(".dn-sw").click()
    settle(pg, 900)
    save(pg)
    check("(as before)", times(pg) == was, times(pg))


def test_tab(url, p):
    print("Do not disturb: Pushraker's tab, on a printer")
    b = Q.browser(p, "--lang=en-GB", **CLOCK)
    try:
        pg = opened(b, url)
        for name in ("Phone", "Tablet"):
            Q.add_dest(pg, "ntfy", name)
            pg.fill("#nt-server", "http://127.0.0.1:9")
            pg.fill("#dp-table input[data-chan-of]", name.lower())
        check("a destination's tab: nothing of it while no times apply",
              not pg.locator("#ds-dnd").is_visible())
        save(pg)
        ids = {d["name"]: d["id"] for d in
               pg.evaluate(Q.CONFIG, "")["destinations"]}
        tab(pg)
        check("a new install: one that is ready, turned off", pg.locator(
            ".dn-rule").count() == 1 and line(pg, 0) == [
                "Do not disturb for 8 hours",
                "For 8 hours · Only faults and errors", "All destinations"]
            and not pg.locator("#pr-unsaved").is_visible(), line(pg, 0))
        pictures(pg, "first")
        unfold(pg)
        pg.locator(".dn-del").first.click()
        save(pg)
        check("deleted, and saved: only Add new, and nothing unsaved",
              pg.locator(".dn-rule").count() == 0
              and pg.locator("#dn-add").is_visible()
              and not pg.locator("#pr-unsaved").is_visible())
        pictures(pg, "empty")
        schedule(pg)
        one = pg.locator(".dn-rule").nth(0)
        boxes = """n => [...n.querySelectorAll('.dn-who label')].map(l =>
            [l.textContent.replace('?', '').trim(),
             l.querySelector('input').checked,
             l.querySelector('input').disabled])"""
        check("new times: every night, the priority by 1, for every "
              "destination and Pushraker's own; the others ticked and "
              "greyed, no list of printers with only one", one.evaluate(
                  boxes) == [["All destinations", True, False],
                             ["Phone", True, True], ["Tablet", True, True],
                             ["Pushraker's own notifications", True, False]]
              and one.locator(".dn-day.on").count() == 7
              and one.locator(".dn-by").input_value() == "1",
              one.evaluate(boxes))
        for width in (390, 360):
            pg.set_viewport_size({"width": width, "height": 844})
            settle(pg, 200)
            at = one.evaluate(
                """n => [...n.querySelectorAll('.dn-time > *')].map(x => {
                const r = x.getBoundingClientRect();
                return [Math.round(r.top + r.height / 2), r.right]; })""")
            check(f"{width} px: All day, From, to and the next day on one "
                  "line, nothing cut off", len(at) == 4
                  and max(y for y, _ in at) - min(y for y, _ in at) <= 2
                  and all_there(pg, one), at)
        pictures(pg, "one")
        # Red text beside Only faults and errors
        red = one.locator(".dn-max")
        hidden = not red.is_visible()
        one.locator("[data-what=faults]").check()
        check("what counts as an error: only while the box is ticked",
              hidden and red.inner_text() == "Custom notifications: max "
              "priority treated as errors.")
        check("the tooltip: some types have no priority",
              "Some notification types have no priority." in
              one.locator(".dn-what .nt-i").nth(0)
              .get_attribute("data-info"))
        # The number
        by = one.locator(".dn-by")
        got = []
        for typed in ("3", "9", "", "2"):
            by.fill(typed)
            by.blur()
            got.append(by.input_value())
        check("the number: 3, no more than 4, emptied as it was, 2",
              got == ["3", "4", "4", "2"], got)
        one.locator("[data-what=lower]").uncheck()
        off = by.is_disabled()
        one.locator("[data-what=lower]").check()
        check("...greyed while its box isn't ticked, and kept",
              off and by.is_enabled() and by.input_value() == "2")
        # The second: Saturday, nothing at all, Tablet only
        schedule(pg)
        # (a new one goes first)
        one, two = (pg.locator(".dn-rule").nth(n) for n in (1, 0))
        for day in ("mon", "tue", "wed", "thu", "fri", "sun"):
            two.locator(f"[data-day={day}]").click()
        two.locator(".dn-all").check()
        colour = "n => getComputedStyle(n.querySelector('.dn-next')).color"
        check("All day: the times and their words grey, not gone",
              two.locator(".dn-from").is_visible()
              and two.locator(".dn-from").is_disabled()
              and two.locator(".dn-to").is_disabled()
              and two.evaluate(colour) != one.evaluate(colour))
        two.locator("[data-what=off]").check()
        check("Send nothing unticks and greys the others", [
            (two.locator(f"[data-what={w}]").is_checked(),
             two.locator(f"[data-what={w}]").is_disabled())
            for w in ("lower", "faults", "off")]
            == [(False, True), (False, True), (True, False)])
        two.locator("[data-all=dests]").uncheck()
        two.locator(f"[data-of=dests][value={ids['Phone']}]").uncheck()
        two.locator(f"[data-of=dests][value={ids['Tablet']}]").uncheck()
        idle = two.locator(".dn-idle")
        check("no destination ticked: in red that it does nothing",
              idle.inner_text() == "Does nothing: no destination chosen"
              and two.evaluate("n => getComputedStyle(n.querySelector("
                               "'.dn-idle')).color") == red.evaluate(
                                   "n => getComputedStyle(n).color"),
              idle.inner_text())
        two.locator(f"[data-of=dests][value={ids['Tablet']}]").check()
        two.locator(".dn-own").uncheck()
        check("...one ticked: nothing said", idle.inner_text() == "")
        pictures(pg, "two")
        said = save(pg)
        want = [f"sat 00:00-24:00 off to={ids['Tablet']} on=printer",
                f"{ALWAYS} 22:00-07:00 lower,by2,faults to=* on=*"]
        check("Save & Apply: only that", times(pg) == want
              and "Settings saved and applied." in said
              and not pg.locator("#pr-unsaved").is_visible(),
              (times(pg), said))
        pg.reload()
        settle(pg, 2500)
        tab(pg)
        check("the page opened again shows them, nothing unsaved",
              pg.locator(".dn-rule").count() == 2
              and pg.locator(".dn-by").nth(1).input_value() == "2"
              and pg.locator(".dn-all").nth(0).is_checked()
              and not pg.locator("[data-all=dests]").nth(0).is_checked()
              and not pg.locator("#pr-unsaved").is_visible())
        check("...each closed to its lines", not pg.locator(
            ".dn-body").nth(0).is_visible() and [line(pg, 0), line(pg, 1)]
            == [["Sat All day", "Send nothing", "Tablet"],
                ["Every day, 22:00 to 07:00", "Lower the priority by 2 · "
                 "Only faults and errors", "All destinations"]],
            [line(pg, 0), line(pg, 1)])
        pictures(pg, "closed")
        Q.open_dest(pg, "Tablet")
        said = pg.inner_text("#ds-dnd")
        Q.open_dest(pg, "Phone")
        check("each destination's tab: the times that apply to it",
              (said, pg.inner_text("#ds-dnd")) == (
                  "Do not disturb: Sat All day, 22:00 to 07:00",
                  "Do not disturb: 22:00 to 07:00"),
              (said, pg.inner_text("#ds-dnd")))
        shot(pg, "dnd-destination-1200")
        pg.click("#ds-dnd a")
        settle(pg, 300)
        check("...with the way to the tab",
              pg.locator("#dn-add").is_visible())
        unfold(pg)
        pg.locator(".dn-del").nth(1).click()
        check("Delete takes one away, unsaved",
              pg.locator(".dn-rule").count() == 1
              and pg.locator("#pr-unsaved").is_visible())
        discard(pg)
        tab(pg)
        check("Discard changes: as saved",
              pg.locator(".dn-rule").count() == 2 and times(pg) == want)
        # Send Test with times that aren't saved yet
        unfold(pg)
        for day in ("mon", "tue", "wed", "thu", "fri", "sun"):
            pg.locator(".dn-rule").nth(0).locator(
                f"[data-day={day}]").click()
        Q.open_dest(pg, "Tablet")
        pg.click("#ds-test")
        settle(pg, 5000)
        said = pg.inner_text("#pr-console")
        check("Send Test, applying now (unsaved): sent all the same, and "
              "the window says so", "Do not disturb applies to Tablet now "
              "(nothing is sent). The test is sent anyway." in said
              and "Sending to Tablet" in said, said)
        pg.click("#pr-run-close")
        discard(pg)
        # Its only destination removed: never for all
        Q.open_dest(pg, "Tablet")
        pg.click("#ds-remove")
        tab(pg)
        check("its destination being removed: does nothing, in red",
              pg.locator(".dn-idle").nth(0).inner_text()
              == "Does nothing: no destination chosen")
        settle(pg, 200)
        pg.click("#pr-save")
        pg.wait_for_function("!document.getElementById('pr-danger-yes')"
                             ".disabled", timeout=9000)
        pg.click("#pr-danger-yes")
        settle(pg, 3500)
        pg.click("#pr-run-close")
        settle(pg, 700)
        if pg.locator("#en-modal.open").count():
            pg.click("#en-no")
        check("...saved: for no destination", times(pg) == [
            "sat 00:00-24:00 off to=- on=printer", want[1]], times(pg))
        # A destination and times for it, new on the same save
        Q.add_dest(pg, "ntfy", "New")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        pg.fill("#dp-table input[data-chan-of]", "new")
        tab(pg)
        unfold(pg)
        two = pg.locator(".dn-rule").nth(0)
        two.locator("[data-of=dests]").nth(1).check()
        save(pg)
        new = {d["name"]: d["id"] for d in
               pg.evaluate(Q.CONFIG, "")["destinations"]}["New"]
        check("times for a destination added on the same save",
              times(pg)[0] == f"sat 00:00-24:00 off to={new} on=printer",
              (times(pg), new))
        by_hand(pg, ids)
        # The moon, as the server says
        moons = {"second": 60, "printers": {}, "dests": {}}

        def answer(route):
            if route.request.method != "GET":
                return route.fallback()
            route.fulfill(json={"result": moons})
        pg.route("**/server/pushraker/do_not_disturb*", answer)
        pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        settle(pg, 600)
        none = pg.locator(".tb-moon").count()
        until = {"time": "07:00", "day": None}
        moons.update(printers={"printer": until}, dests={
            ids["Phone"]: until, new: {"time": "00:00", "day": 0}})
        settle(pg, 2500)
        said = pg.evaluate("[...document.querySelectorAll('.tb-moon')].map("
                           "m => [m.previousSibling.textContent, "
                           "m.firstChild.title, "
                           "m.firstChild.getAttribute('aria-label')])")
        a, z = "Do not disturb until 07:00", "Do not disturb until Mon 00:00"
        check("the moon comes by itself, beside the names, and says until "
              "when", none == 0 and sorted(said) == sorted([
                  ["New", z, z], ["Phone", a, a],
                  [pg.inner_text("#me-head"), a, a]]), (none, said))
        place = """[...document.querySelectorAll('.tb-moon')].filter(m =>
            m.offsetParent).map(m => { const b = m.firstChild
            .getBoundingClientRect(), l = m.previousSibling, r =
            document.createRange(); r.selectNodeContents(l);
            const w = l.querySelector('.tb-moon-room')
            .getClientRects()[0],
            n = document.getElementById('tb-navin').getBoundingClientRect();
            return [b.right - 5 - w.right + (l.matches('.tb-acc-head') ? 16 : 0), Math.abs(b.top + b.height / 2 -
            w.top - w.height / 2), n.right - b.right]; })"""
        for width in (1200, 390):
            pg.set_viewport_size({"width": width, "height": 900})
            settle(pg, 300)
            if width == 390:
                pg.click("#tb-menu")
            pg.evaluate("""document.querySelectorAll('#ds-acc, #me-acc')
                .forEach(a => a.classList.add('open'))""")
            settle(pg, 300)
            at = pg.evaluate(place)
            check(f"{width} px: right after each name, on its line",
                  len(at) == 3 and all(abs(x) <= 1 and y <= 2 and r >= 0
                                       for x, y, r in at), at)
            shot(pg, f"dnd-moon-{width}")
            # A name as wide as its line, letter by letter: the moon wraps
            # rather than lie over the arrow
            over = pg.evaluate("""() => { const h = document.getElementById(
                'me-head'), was = h.firstChild.textContent, bad = [];
                for (let n = 8; n < 60; n++) {
                h.firstChild.textContent = 'Printer '.repeat(9).slice(0, n)
                    .replace(/ $/, 'x');
                const m = [...h.querySelector('.tb-moon-room')
                    .getClientRects()].pop(), e = h.getBoundingClientRect(),
                    s = getComputedStyle(h);
                if (m.right > e.right - parseFloat(s.paddingRight) + 1)
                    bad.push(n); }
                h.firstChild.textContent = was; return bad; }""")
            check(f"{width} px: a name of any length: never over the arrow",
                  over == [], over)
        pg.evaluate("document.querySelector(\"[data-tab='general']\")"
                    ".click()")
        pg.click("#tb-menu")
        pg.locator(".tb-moon button").first.click()
        settle(pg, 300)
        check("pressed: the Do not disturb tab, the phone's menu closed",
              pg.locator("#dn-add").is_visible() and not pg.evaluate(
                  "document.getElementById('tb-nav').classList"
                  ".contains('open')"))
        pg.set_viewport_size({"width": 1280, "height": 900})
        moons.update(printers={}, dests={})
        settle(pg, 2500)
        check("...and it goes by itself",
              pg.locator(".tb-moon").count() == 0)
        pg.unroute("**/server/pushraker/do_not_disturb*")
        # How many
        tab(pg)
        while pg.locator("#dn-add").is_visible():
            pg.click("#dn-add")
        check("eight, and no button for more",
              pg.locator(".dn-rule").count() == 8)
        discard(pg)
        many = [f"{ALWAYS} 0{n}:00-0{n}:30 off to=* on=*"
                for n in range(9)] + ["mon 7-8 off"]
        pg.evaluate("t => fetch('/server/pushraker/do_not_disturb', {method:"
                    " 'POST', headers: {'Content-Type': 'application/json'},"
                    " body: "
                    "JSON.stringify({times: t})})", many)
        settle(pg, 500)
        pg.reload()
        settle(pg, 2500)
        tab(pg)
        check("nine there, and one that can't be read: all on the page",
              pg.locator(".dn-rule").count() == 10
              and "can't be read, and do nothing: mon 7-8 off"
              in pg.locator(".dn-rule").nth(9).inner_text()
              and not pg.locator("#dn-add").is_visible(),
              pg.locator(".dn-rule").count())
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_dark(url, p):
    print("Do not disturb: Dark mode")
    b = Q.browser(p, "--lang=en-GB", **CLOCK)
    try:
        pg = opened(b, url)
        pg.evaluate("t => fetch('/server/pushraker/do_not_disturb', {method:"
                    "'POST', headers: {'Content-Type': 'application/json'},"
                    "body: JSON.stringify({times: t})})",
                    [ALWAYS + " 22:00-07:00 lower to=* on=* name=Night"])
        pg.reload()
        settle(pg, 2500)

        def light(to):
            pg.evaluate("document.querySelector(\"[data-tab='general']\")"
                        ".click()")
            pg.select_option("#nt-light", to)
            tab(pg)
        light("no")
        unfold(pg)
        one = pg.locator(".dn-rule").nth(0)
        box = one.locator("[data-what=dark]")
        check("Turn on light for pictures at No: greyed", box.is_disabled()
              and "dn-grey" in one.locator("label:has([data-what=dark])")
              .get_attribute("class"))
        tip = one.locator("label:has([data-what=dark]) .nt-i")
        tip.click()
        settle(pg, 200)
        check("...its ? works, and says why", pg.get_by_text(
            "Disables Turn on light for pictures. Not available while that "
            "setting is off.", exact=True).is_visible())
        shot(pg, "dark-greyed-1200")
        tip.click()
        light("yes")
        check("at Yes, not saved yet: it can be ticked", box.is_enabled()
              and tip.get_attribute("data-info")
              == "Disables Turn on light for pictures.")
        box.check()
        one.locator("[data-what=off]").check()
        check("Send nothing, the last box: unticks and greys it too",
              not box.is_checked() and box.is_disabled() and one.evaluate(
                  "n => [...n.querySelectorAll('[data-what]')].map(x =>"
                  "x.dataset.what)") == ["lower", "faults", "dark", "off"])
        shot(pg, "dark-off-1200", ".dn-rule")
        one.locator("[data-what=off]").uncheck()
        check("...unticked: as before", box.is_checked()
              and box.is_enabled())
        one.locator("[data-what=lower]").uncheck()
        idle = one.locator(".dn-idle")
        check("alone: it does something", idle.inner_text() == ""
              and line(pg, 0)[1].endswith("· Dark mode"), line(pg, 0))
        for width in (390, 1200):
            pg.set_viewport_size({"width": width, "height": 1000})
            settle(pg, 200)
            check(f"{width} px: nothing cut off", all_there(pg, one))
            shot(pg, f"dark-{width}", ".dn-rule")
        save(pg)
        want = [ALWAYS + " 22:00-07:00 dark to=* on=* name=Night"]
        check("saved", times(pg) == want, times(pg))
        pg.reload()
        settle(pg, 2500)
        tab(pg)
        unfold(pg)
        check("...and there after a reload", box.is_checked()
              and box.is_enabled() and not pg.locator("#pr-unsaved")
              .is_visible())
        light("no")
        check("the light at No: greyed, not ticked, and said in red",
              box.is_disabled() and not box.is_checked() and idle.inner_text()
              == "Does nothing: Turn on light for pictures is off",
              idle.inner_text())
        shot(pg, "dark-nothing-1200", ".dn-rule")
        save(pg)
        light("yes")
        check("...at Yes again: ticked as before", box.is_checked()
              and idle.inner_text() == "" and times(pg) == want, times(pg))
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()


def test_dark_standalone(p):
    """The other printer's light counts too, by what is saved."""
    print("Do not disturb: Dark mode, two printers")
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = Q.browser(p, "--lang=en-GB", **CLOCK)
    try:
        url = srv.stdout.readline().strip()
        lit = [None]

        def answer(route):
            if route.request.method != "GET":
                return route.fallback()
            r = route.fetch()
            d = r.json()
            asked.append(d["result"]["lit"])
            if lit[0] is not None:
                d["result"]["lit"] = lit[0]
            route.fulfill(response=r, json=d)
        asked = []
        pg = opened(b, url + "p/alpha/", before=lambda q: q.route(
            "**/server/pushraker/do_not_disturb*", answer))
        settle(pg, 500)
        check("the server says whose light is on for pictures: nobody's",
              asked and asked[0] == [], asked)
        pg.evaluate("""async () => { const at =
            '/p/alpha/server/pushraker/config', c = (await (await
            fetch(at)).json()).result; c.picture_light = true;
            const r = await fetch(at, {method: 'POST', headers:
            {'Content-Type': 'application/json'}, body: JSON.stringify(c)});
            if (!r.ok) throw new Error(await r.text()); }""")
        pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        settle(pg, 900)
        check("...saved at Yes on Alpha, which has no light: still nobody's",
              asked[-1] == [], asked[-1])
        lit[0] = ["beta"]
        pg.reload()
        settle(pg, 2500)
        pg.select_option("#nt-light", "no", force=True)
        tab(pg)
        unfold(pg)
        box = pg.locator(".dn-rule").nth(0).locator("[data-what=dark]")
        check("another printer's: it can be ticked", box.is_enabled())
        pg.locator("[data-all=printers]").first.uncheck()
        pg.locator("[data-of=printers][value=beta]").first.uncheck()
        check("...for times without that printer too", box.is_enabled())
        for w in ("lower", "faults"):
            pg.locator(f"[data-what={w}]").first.uncheck()
        box.check()
        says = pg.locator(".dn-idle").first
        check("......alone: said in red that it does nothing there",
              says.inner_text() == "Does nothing: Turn on light for pictures "
              "is off", says.inner_text())
        pg.locator("[data-of=printers][value=alpha]").first.uncheck()
        check("...no printer ticked: that is said", says.inner_text()
              == "Does nothing: no printer chosen", says.inner_text())
        pg.locator("[data-of=printers][value=beta]").first.check()
        check("...with it: nothing said", says.inner_text() == "")
        lit[0] = []
        pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        settle(pg, 900)
        check("no printer's: greyed, and its ? says so", box.is_disabled()
              and not box.is_checked() and pg.locator(
                  "label:has([data-what=dark]) .nt-i").first.get_attribute(
                  "data-info") == "Disables Turn on light for pictures. Not "
              "available while that setting is off on every printer.")
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        srv.kill()


def test_standalone(p):
    print("Do not disturb: standalone, two printers")
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = Q.browser(p, "--lang=en-GB", **CLOCK)
    try:
        url = srv.stdout.readline().strip()
        pg = opened(b, url + "p/alpha/")

        def go(pid):
            pg.click(f"[data-printer-dot='{pid}']")
            settle(pg, 1200)
        Q.add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "topic")
        save(pg)
        tab(pg)
        check("under Pushraker, not under a printer", pg.evaluate(
            """() => { const t = document.querySelector("[data-tab='dnd']"),
            h = t.closest('.tb-acc').querySelector('.tb-acc-head');
            return h.textContent + '|' + [...t.parentNode.children]
            .map(x => x.textContent).join(',')
            .includes('Do not disturb,Tailscale,'); }""")
            == "Pushraker|true")
        # (the one a new install has)
        unfold(pg)
        pg.locator(".dn-del").first.click()
        schedule(pg)
        who = """[...document.querySelectorAll('.dn-who > div')].map(d =>
            [d.querySelector('small').textContent,
             ...[...d.querySelectorAll('label')].map(l =>
             l.textContent.replace('?', '').trim())])"""
        check("Applies to: destinations and printers, Pushraker among them",
              pg.evaluate(who) == [
                  ["Destinations", "All destinations", "Phone"],
                  ["Printers", "All printers", "Alpha", "Beta",
                   "Pushraker"]], pg.evaluate(who))
        pg.locator("[data-all=printers]").uncheck()
        pg.locator("[data-of=printers][value=alpha]").uncheck()
        pictures(pg, "standalone")
        # The other printer opened: still there, unsaved
        go("beta")
        tab(pg)
        check("the other printer opened: the unsaved times stay",
              pg.locator(".dn-rule").count() == 1
              and pg.locator("#pr-unsaved").is_visible())
        save(pg)
        want = [f"{ALWAYS} 22:00-07:00 lower to=* on=beta+@pushraker"]
        check("saved once, for every printer",
              (times(pg, "alpha"), times(pg, "beta")) == (want, want),
              (times(pg, "alpha"), times(pg, "beta")))
        go("alpha")
        tab(pg)
        check("...the first printer, opened again: as saved, nothing "
              "unsaved", pg.locator(".dn-rule").count() == 1
              and not pg.locator("#pr-unsaved").is_visible()
              and not pg.locator("[data-of=printers][value=alpha]")
              .is_checked())
        # Something else changed and discarded: not the times from before
        pg.evaluate("document.querySelector(\"[data-tab='general']\")"
                    ".click()")
        pg.fill("#nt-name", "Other")
        discard(pg)
        tab(pg)
        check("...another change discarded: still as saved",
              pg.locator(".dn-rule").count() == 1
              and not pg.locator("#pr-unsaved").is_visible())
        # The moons, by what is saved: Beta and Phone
        moon = """[...document.querySelectorAll('.tb-moon')].map(m =>
            [m.previousSibling.textContent, m.firstChild.title])"""
        schedule(pg)
        pg.locator(".dn-all").nth(0).check()
        settle(pg, 300)
        before = pg.evaluate(moon)
        pg.locator("[data-all=printers]").nth(0).uncheck()
        pg.locator("[data-of=printers][value=alpha]").nth(0).uncheck()
        save(pg)
        settle(pg, 800)
        got = pg.evaluate(moon)
        check("the moon: beside the printer and the destination it applies "
              "to, once it is saved", ["Alpha"] not in [x[:1] for x in before]
              and got == [["Phone", "Do not disturb"],
                          ["Beta", "Do not disturb"]], (before, got))
        go("beta")
        check("...from the other printer's page too",
              pg.evaluate(moon) == got, pg.evaluate(moon))
        shot(pg, "dnd-moon-standalone-1200")
        go("alpha")
        tab(pg)
        unfold(pg)
        pg.locator(".dn-del").nth(0).click()
        save(pg)
        # Backup and Restore
        pg.evaluate("document.querySelector(\"[data-tab='backup']\")"
                    ".click()")
        with pg.expect_download() as f:
            pg.evaluate("document.querySelector('[data-bk=download]')"
                        ".click()")
            settle(pg, 500)
            pg.click("#bk-go")
        path = os.path.join(tempfile.mkdtemp(), "b.json")
        f.value.save_as(path)
        with open(path) as fh:
            data = json.load(fh)
        data["do_not_disturb"]["times"] = [re.sub(
            r" id=\S+", "", x) for x in data["do_not_disturb"]["times"]]
        check("in a backup, with the printers' names",
              data.get("do_not_disturb") == {
                  "times": want, "printers": {"alpha": "Alpha",
                                              "beta": "Beta"}},
              data.get("do_not_disturb"))
        # (made on another install: other ids)
        text = json.dumps(data["do_not_disturb"]).replace(
            "beta", "b7").replace("to=*", "to=old")
        data["do_not_disturb"] = json.loads(text)
        was = data["destinations"][0]["id"]
        with open(path, "w") as fh:
            json.dump(json.loads(json.dumps(data).replace(
                f'"{was}"', '"old"')), fh)
        tab(pg)
        unfold(pg)
        pg.locator(".dn-del").click()
        save(pg)
        check("(taken away)", times(pg, "alpha") == [])
        pg.evaluate("document.querySelector(\"[data-tab='backup']\")"
                    ".click()")
        with pg.expect_file_chooser() as c:
            pg.click("#bk-restore")
        c.value.set_files(path)
        pg.wait_for_function("(document.getElementById('bk-yes') || "
                             "{disabled: true}).disabled === false",
                             timeout=20000)
        note = pg.inner_text("#bk-map")
        pg.click("#bk-yes")
        pg.wait_for_function("!document.getElementById('pr-run-close')"
                             ".disabled", timeout=30000)
        said = pg.inner_text("#pr-console")
        got = times(pg, "alpha")
        check("restored, by the names here", got == [
            want[0].replace("to=*", f"to={was}")]
            and "Do not disturb: restored" in said
            and "Do not disturb here is replaced" in note,
            (got, said, note))
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        srv.kill()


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
            if parts.wanted("test_tab"):
                test_tab(url, p)
            if parts.wanted("test_dark"):
                test_dark(url, p)
                test_dark_standalone(p)
            if parts.wanted("test_standalone"):
                test_standalone(p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
