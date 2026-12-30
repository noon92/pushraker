#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Forms left empty or filled in wrong, in a real browser: every field that
is missing or wrong is outlined at once, each with its own text right under
it (docs/design.md).

    python3 tests/test_page_forms.py [part of a test's name]

SHOTS=<folder>: screenshots at 1280 and 375 px. Needs Playwright and a
Chrome or Chromium; skipped, and said so, without them."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_page_saves as V  # noqa: E402
import test_settings_page as P  # noqa: E402
from test_settings_page import check  # noqa: E402

SHOTS = os.environ.get("SHOTS", "")
# What is outlined and seen: [the box, the text it is described by, whether
# that text is right under it and inside the page's width]
RED = """root => [...document.querySelectorAll(root + ' .nt-live-bad, '
    + root + ' .pr-bad')].map(f => f.matches('input, select, textarea') ? f
        : f.querySelector('input, textarea') || f)
    .filter((f, i, all) => f.getClientRects().length && all.indexOf(f) === i)
    .map(f => { const m = document.getElementById(
        f.getAttribute('aria-describedby') || '-');
        // (a topic or recipients: under the whole table)
        const chan = f.dataset.chanOf !== undefined;
        const a = (chan ? f.closest('table') : f)
            .getBoundingClientRect(), b = m
            && m.getBoundingClientRect();
        return [chan ? 'chan:' + f.dataset.chanOf
            : f.id || f.className.split(' ')[1], m ? m.textContent : '',
            !!m && b.top >= a.bottom - 2 && b.top - a.bottom < 60
            && b.right <= innerWidth && b.left >= 0]; })"""
FOCUS = "document.activeElement.id || document.activeElement.className"


def shot(pg, name):
    if not SHOTS:
        return
    os.makedirs(SHOTS, exist_ok=True)
    for width in (1280, 375):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(300)
        pg.screenshot(path=os.path.join(SHOTS, f"{name}-{width}.png"))
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.wait_for_timeout(200)


def red(pg, root="body"):
    """What is outlined: {box: its text}. (chan: a printer's topic or
    recipients; the only printer's is without its name)"""
    one = pg.evaluate("window.PUSHRAKER_PRINTER ? '' : 'chan:' + document"
                      ".getElementById('nt-name').value")
    return {"chan:" if x[0] == one else x[0]: x[1]
            for x in pg.evaluate(RED, root)}


def all_under(pg, root="body"):
    """Each has a text, right under it, at both widths; nothing is wider
    than the page."""
    out = []
    for width in (1280, 375):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(200)
        out += [(width, x) for x in pg.evaluate(RED, root)
                if not x[1] or not x[2]]
        if pg.evaluate("document.documentElement.scrollWidth > innerWidth"):
            out.append((width, "wider than the page"))
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.wait_for_timeout(200)
    return out


def add(pg, kind):
    pg.click(".ds-add")
    pg.wait_for_timeout(300)
    pg.select_option("#ds-type", kind)
    pg.wait_for_timeout(200)


# Each type saved with nothing filled in: what is outlined
EMPTY = {
    "ntfy": ["nt-server", "chan:"],
    "gotify": ["nt-gt-server", "nt-gt-token"],
    "pushover": ["nt-po-user", "nt-po-token"],
    "telegram": ["nt-tg-token"],
    "discord": ["nt-dc-hook"],
    "discord_dm": ["nt-dc-token"],
    "email": ["nt-email-username", "nt-email-password", "nt-email-from", "chan:"],
    "webhook": ["nt-wh-url"],
    "slack": ["nt-sv-secret", "chan:"],
    "matrix": ["nt-sv-server", "nt-sv-secret", "chan:"],
    "signal": ["nt-sv-server", "nt-sv-user", "chan:"],
    "homeassistant": ["nt-sv-server", "nt-sv-secret", "chan:"],
    "bark": ["nt-sv-secret"],
    "mqtt": ["nt-sv-server", "chan:"],
    "sms": ["nt-sv-server", "nt-sv-secret", "nt-sv-key-name",
            "nt-sv-to-name", "nt-sv-text-name", "chan:"]}


def test_every_type(b, url, errors):
    print("Each destination type, saved with nothing filled in")
    pg = V.page(b, url, errors)
    pg.click(".ds-add")
    pg.wait_for_timeout(300)
    types = pg.evaluate("[...document.querySelectorAll('#ds-type option')]"
                        ".map(o => o.value).filter(Boolean)")
    check("every type is in this test", sorted(types) == sorted(EMPTY),
          types)
    for t in types:
        if pg.locator("#ds-type").is_hidden():
            pg.click(".ds-add")
        pg.select_option("#ds-type", t)
        pg.wait_for_timeout(200)
        check(f"{t}: nothing is outlined while it is new", not red(pg),
              red(pg))
        V.save(pg)
        pg.wait_for_timeout(300)
        # (chan:*system: with no topic of the printer's to follow)
        got = red(pg, "#ds-form")
        got.pop("chan:*system", None)
        check(f"{t}: all of it outlined", sorted(got) == sorted(EMPTY[t]),
              got)
        bad = all_under(pg, "#ds-form")
        check("...each with its text right under it", not bad, bad)
        focus = pg.evaluate(FOCUS)
        check("...the first has the focus", focus == EMPTY[t][0], focus)
        if t in ("mqtt", "matrix", "email", "ntfy", "sms"):
            shot(pg, f"empty-{t}")
        # The next type in place of it
        pg.evaluate("window.scrollTo(0, 0)")
    pg.click("#ds-remove")
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    pg.click("#pr-danger-yes")
    V.close_run(pg)
    pg.close()


def test_sms_number(b, url, errors):
    print("SMS: the + of a phone number is there, and stays")
    pg = V.page(b, url, errors)
    add(pg, "sms")
    box = "#dp-table input[data-chan-of]"
    first = pg.locator(box).first
    check("it is there", first.input_value() == "+", first.input_value())
    first.focus()
    for _ in range(3):
        pg.keyboard.press("Backspace")
    check("Backspace doesn't take it", first.input_value() == "+")
    pg.keyboard.type("15551234567")
    check("what is typed comes after it",
          first.input_value() == "+15551234567", first.input_value())
    first.fill("+15551234567, +15557654321")
    check("a second number keeps its own", first.input_value()
          == "+15551234567, +15557654321", first.input_value())
    for typed in ("15551234567", "++15551234567", " +15551234567"):
        first.fill(typed)
        check(f"pasted, {typed!r}", first.input_value() == "+15551234567",
              first.input_value())
    pg.keyboard.press("Home")
    pg.keyboard.press("Delete")
    check("Delete before it doesn't take it", first.input_value()
          == "+15551234567", first.input_value())
    pg.click("#nt-sv-balance-check")
    check("Check balance with no address: it is asked for",
          "nt-sv-balance" in red(pg), red(pg))
    pg.close()


def test_put_right(b, url, errors):
    print("MQTT: one put right, the others stay; wrong ones after a save")
    pg = V.page(b, url, errors)
    add(pg, "mqtt")
    V.save(pg)
    pg.wait_for_timeout(300)
    line, side = pg.inner_text("#pr-dest-bad"), "#ds-body [data-dest]"
    check("the line above the buttons is as it was", "MQTT disabled" in line
          and "check configuration" in line, line)
    check("...and the menu's line is red", pg.evaluate(
        "s => getComputedStyle(document.querySelector(s))"
        ".getPropertyValue('--ds-line')", side).strip() == "#e5484d")
    broker = red(pg)["nt-sv-server"]
    pg.fill("#nt-sv-server", "192.168.1.30")
    pg.wait_for_timeout(100)
    got = red(pg)
    check("the broker typed: its outline goes, the topic's stays",
          "nt-sv-server" not in got and "chan:" in got and broker
          not in pg.inner_text("#ds-form"), got)
    pg.fill("#nt-sv-server", "")
    pg.wait_for_timeout(100)
    check("...emptied again: outlined again", "nt-sv-server" in red(pg))
    # Only a password: the broker, the user name, the topic
    pg.fill("#nt-sv-secret", "FAKE-pass")
    V.save(pg)
    pg.wait_for_timeout(300)
    got = red(pg)
    got.pop("chan:*system", None)
    check("a password alone: the rest", sorted(got)
          == ["chan:", "nt-sv-server", "nt-sv-user"], got)
    # Wrong ones, of each kind at once
    pg.fill("#nt-sv-server", "not an address")
    topic = "#dp-table input[data-chan-dest] >> nth=0"
    pg.fill(topic, "a/#")
    V.save(pg)
    pg.wait_for_timeout(300)
    got = red(pg)
    got.pop("chan:*system", None)
    check("a wrong broker, no user name and a wrong topic: all three",
          sorted(got) == ["chan:", "nt-sv-server", "nt-sv-user"], got)
    check("...each with what is wrong with it",
          "broker" in got.get("nt-sv-server", "")
          and "user name" in got.get("nt-sv-user", "")
          and "+ or #" in got.get("chan:", ""), got)
    bad = all_under(pg)
    check("...right under it", not bad, bad)
    shot(pg, "wrong-mqtt")
    # The page opened again: the same
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.click("#pr-dest-bad a")
    pg.wait_for_timeout(400)
    again = red(pg)
    again.pop("chan:*system", None)
    check("the page opened again, by the line's link: the same",
          again == got, again)
    pg.fill("#nt-sv-server", "192.168.1.30")
    pg.fill("#nt-sv-user", "me")
    # (a password typed for another server is asked for again)
    pg.fill("#nt-sv-secret", "FAKE-pass")
    pg.fill(topic, "home/printer")
    # (filled in with the wrong one, and saved: its own from then on)
    pg.fill("#dp-table input[data-chan-of='*system']", "home/printer")
    pg.wait_for_timeout(100)
    V.save(pg)
    pg.wait_for_timeout(300)
    check("all put right and saved: nothing is outlined, nothing said",
          not red(pg) and not pg.is_visible("#pr-dest-bad"), red(pg))
    pg.close()


def test_blocked(b, url, errors):
    """Fields that can't be saved, on several tabs: nothing is saved, all
    are outlined, the first one's tab opens."""
    print("Settings that can't be saved, on several tabs")
    pg = V.page(b, url, errors)
    V.tab(pg, "general")
    pg.fill("#nt-name", "")
    pg.fill("#nt-remote-host", "http://x/")
    pg.click("#co-open")
    pg.fill("#co-currency", "no spaces")
    pg.fill("#co-list .co-price >> nth=0", "cheap")
    pg.fill("#co-watts", "lots")
    V.tab(pg, "backup")
    pg.fill("#hk-keep", "x")
    pg.fill("#hk-mb", "0")
    posts = []
    pg.on("request", lambda r: posts.append(r.url)
          if r.method == "POST" else None)
    # (at a tab that has none of them)
    V.tab(pg, "history")
    posts.clear()
    pg.click("#pr-save")
    pg.wait_for_timeout(700)
    sent = [x for x in posts if "config" in x or "history" in x]
    check("nothing is saved", not sent, sent)
    check("...said", "outlined in red" in pg.inner_text("#pr-error"))
    got = red(pg)
    check("the first one's tab is open, all of its fields outlined",
          sorted(got) == ["co-currency", "co-name", "co-price", "co-watts",
                          "nt-name", "nt-remote-host"], got)
    check("...the first has the focus", pg.evaluate(FOCUS) == "nt-name")
    bad = all_under(pg)
    check("...each text right under its field", not bad, bad)
    pg.locator("#co-sec").scroll_into_view_if_needed()
    shot(pg, "blocked-general")
    V.tab(pg, "backup")
    got = red(pg)
    check("...and those of another tab", sorted(got) == ["hk-keep", "hk-mb"],
          got)
    shot(pg, "blocked-history-kept")
    pg.close()


def test_small_forms(b, url, errors):
    print("Maintenance reminder, custom button, webhook, the editor")
    pg = V.page(b, url, errors)
    V.tab(pg, "general")
    pg.click("#mr-add")
    pg.fill("#mr-used", "1.5")
    pg.click("#mr-ok")
    got = red(pg, "#mr-modal")
    check("a reminder: the job, how often, and the hours", sorted(got)
          == ["mr-every", "mr-job", "mr-used"], got)
    bad = all_under(pg, "#mr-modal")
    check("...each text under its box", not bad, bad)
    check("...the first has the focus", pg.evaluate(FOCUS) == "mr-job")
    shot(pg, "reminder")
    pg.click("#mr-cancel")
    pg.click("#nt-hook-addbtn")
    pg.wait_for_timeout(100)
    check("an incoming webhook without a name", list(red(pg))
          == ["nt-hook-name"], red(pg))
    V.tab(pg, "custom")
    pg.click("#nt-add-custom")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    pg.wait_for_timeout(1000)
    pg.fill("#pr-when", "{{ ")
    pg.fill("#pr-t-title", "{% if %}")
    pg.fill("#pr-data-text", "{{ nope( }}")
    pg.select_option("#pr-repeat", "minutes")
    pg.fill("#pr-rmin", "")
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(1500)
    got = red(pg, "#pr-data")
    check("a custom notification: name, condition, title, contents and "
          "minutes", sorted(got) == ["pr-cname", "pr-data-text", "pr-rmin",
                                     "pr-t-title", "pr-when"], got)
    bad = all_under(pg, "#pr-data")
    check("...each text under its box", not bad, bad)
    check("...the first has the focus", pg.evaluate(FOCUS) == "pr-cname",
          pg.evaluate(FOCUS))
    shot(pg, "editor")
    pg.fill("#pr-cname", "mine")
    pg.wait_for_timeout(900)
    got = red(pg, "#pr-data")
    check("...the name put right: its text goes, the others stay",
          len(got) == 4 and "pr-cname" not in got, got)
    pg.close()


def test_two_printers(pg, url):
    print("Two printers: every topic, and what Pushraker itself needs")
    add(pg, "mqtt")
    V.save(pg)
    pg.wait_for_timeout(500)
    got = red(pg)
    check("the broker and both printers' topics",
          {"nt-sv-server", "chan:Alpha", "chan:Beta"} <= set(got), got)
    bad = all_under(pg)
    check("...each text under its box, in the table too", not bad, bad)
    pg.locator("#dp-table").scroll_into_view_if_needed()
    shot(pg, "two-printers-mqtt")
    pg.fill("#dp-table input[data-chan-of='Beta']", "home/beta")
    pg.wait_for_timeout(100)
    got = red(pg)
    check("one typed: only its own goes", "chan:Beta" not in got
          and {"nt-sv-server", "chan:Alpha"} <= set(got), got)
    pg.fill("#dp-table input[data-chan-of='Alpha']", "home/alpha")
    pg.fill("#nt-sv-server", "192.168.1.30")
    V.save(pg)
    # Beta's topic missing: said on both printers' pages, opened from the
    # menu, and about Beta
    def there():
        return (pg.inner_text("#pr-dest-bad").strip(),
                pg.locator("[data-dest].ds-line").first.get_attribute(
                    "title") or "")

    def to(name):
        pg.locator(".tb-acc-head", has_text=name).first.click()
        pg.wait_for_timeout(1500)
    pg.fill("#dp-table input[data-chan-of='Beta']", "")
    V.save(pg)
    here = there()
    check("a topic missing for Beta is said", "Beta" in here[0]
          and "Alpha" not in here[0], here)
    to("Beta")
    got = there()
    check("...on Beta's page, opened from the menu, too", "disabled" in got[0],
          got)
    to("Alpha")
    check("...back on Alpha's: as before", there() == here, there())
    pg.locator("[data-dest]").first.click()
    pg.wait_for_timeout(500)
    pg.fill("#dp-table input[data-chan-of='Beta']", "home/beta")
    V.save(pg)
    # Email: From isn't a recipient
    add(pg, "email")
    pg.select_option("#nt-email-preset", "brevo")
    pg.fill("#nt-email-username", "u@example.com")
    pg.fill("#nt-email-password", "pw ")
    pg.fill("#nt-email-from", "noreply@example.com")
    pg.fill("#dp-table input[data-chan-of='Alpha']", "me@example.com")
    V.save(pg)
    pg.wait_for_timeout(500)
    got = red(pg)
    check("email: no recipients for Beta: outlined, never mailed at From",
          set(got) == {"chan:Beta"} and pg.input_value(
              "#dp-table input[data-chan-of='Beta']") == "", got)
    pg.fill("#dp-table input[data-chan-of='Beta']", "me@example.com")
    V.save(pg)
    # Pushraker's own: address, port, password, the site number
    V.tab(pg, "hm-about") if pg.locator(
        ".tb-tab[data-tab='hm-about']").count() else V.tab(pg, "backup")
    pg.fill("#hm-own-addr", "http://x")
    if pg.is_enabled("#hm-port"):
        pg.fill("#hm-port", "80")
    pg.check("#hm-pwuse")
    pg.click("#pr-save")
    pg.wait_for_timeout(700)
    got = red(pg)
    want = {"hm-own-addr", "hm-pw"} | (
        {"hm-port"} if pg.is_enabled("#hm-port") else set())
    check("address, port and password: all outlined", set(got) == want, got)
    bad = all_under(pg)
    check("...each with its text", not bad, bad)
    shot(pg, "own-settings")
    pg.click("#pr-close")
    pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
    pg.click("#pr-discard-yes")
    pg.wait_for_timeout(500)
    check("discarded: nothing is outlined", not red(pg), red(pg))


def test_add_printer(pg, url):
    print("Add printer: each kind with nothing filled in")
    V.tab(pg, "printers")
    kinds = {"bambu": ["hm-addr", "hm-code", "hm-serial"],
             "prusa": ["hm-addr", "hm-ppass"],
             "marlin": ["hm-addr", "hm-okey"], "": ["hm-addr"]}
    for kind, want in kinds.items():
        pg.evaluate("""k => { const s = document.getElementById(
            'hm-harness'), o = [...s.options].find(x => k ? x.dataset.conn
            === k : x.value === ''); s.value = o.value;
            s.dispatchEvent(new Event('change', {bubbles: true})); }""",
                    kind)
        pg.wait_for_timeout(200)
        pg.click("#hm-add")
        pg.wait_for_timeout(300)
        got = red(pg)
        check(f"{kind or 'Klipper'}: all of it", sorted(got) == want, got)
        bad = all_under(pg)
        check("...each text under its box", not bad, bad)
        check("...the first has the focus",
              pg.evaluate(FOCUS) == "hm-addr", pg.evaluate(FOCUS))
        if kind == "bambu":
            pg.locator("#hm-add").scroll_into_view_if_needed()
            shot(pg, "add-bambu")
            pg.fill("#hm-code", "12345678")
            pg.wait_for_timeout(100)
            check("...one typed: only its own goes", sorted(red(pg))
                  == ["hm-addr", "hm-serial"], red(pg))
            pg.fill("#hm-code", "")


V.ONE = (test_every_type, test_sms_number, test_put_right, test_blocked, test_small_forms)
V.TWO = (test_two_printers, test_add_printer)


if __name__ == "__main__":
    V.main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
