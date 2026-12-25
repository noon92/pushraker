#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""In a real browser (as tests/test_import_page.py): the notification
editor's Conditions (the window Set preview conditions) and Test, at three
widths. What they do underneath: tests/test_conditions.py.

  python3 tests/test_conditions_page.py [folder for pictures]

Needs Playwright and a Chrome or Chromium; skipped, and said so, without
them."""

import http.server
import os
import subprocess
import sys
import threading
import time
from urllib.parse import unquote_plus

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_import_page as I  # noqa: E402

P, Q, check, browser, shot = I.P, I.Q, I.check, I.browser, I.shot
BOX = """i => { const r = document.querySelector(i).getBoundingClientRect();
    return [r.left, r.top, r.right, r.bottom].map(Math.round); }"""
PREVIEW = "document.getElementById('pr-prev-in').innerText"
WHEN = 'job.state == "paused" and printer.heater_bed.temperature > 60'


class Ntfy(http.server.BaseHTTPRequestHandler):
    got, status = [], 200

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        # (with a picture, the text is in the address)
        Ntfy.got.append(unquote_plus(self.path) + str(self.headers)
                        + body[:3000].decode("utf-8", "replace"))
        self.send_response(Ntfy.status)
        self.end_headers()
        self.wfile.write(b"{}")
    do_PUT = do_POST

    def log_message(self, *_a):
        pass


def row(pg, name):
    return pg.locator(".wi-row").filter(has=pg.locator(
        f"[data-wi][aria-label={name!r}]"))


def put(pg, name, value):
    c = row(pg, name).locator("[data-wi]")
    if c.evaluate("n => n.tagName") == "SELECT":
        c.select_option(value)
    else:
        c.fill(value)
    pg.wait_for_timeout(900)


def edit(pg, key):
    pg.evaluate("k => document.querySelector(`[data-tpl='${k}']`).click()",
                key)
    ready(pg)


def ready(pg):
    pg.wait_for_function("document.querySelector('#pr-data.open') && "
                         "!document.querySelector('#pr-data.pr-ed-loading')")
    pg.wait_for_timeout(900)


def conditions(pg):
    pg.click("#wi-open")
    pg.wait_for_selector(".wi-row")
    pg.wait_for_timeout(300)


def press_test(pg):
    del Ntfy.got[:]
    pg.click("#pr-data-test")
    pg.wait_for_function("!document.getElementById('pr-data-test').disabled")
    return pg.inner_text("#pr-said")


def close(pg):
    pg.click("#pr-data-cancel")
    pg.wait_for_timeout(400)
    if pg.locator("#pr-reset.open").count():
        pg.wait_for_function("!document.getElementById('pr-reset-yes')"
                             ".disabled")
        pg.click("#pr-reset-yes")
        pg.wait_for_timeout(400)


def layout(pg, width):
    ids = ["#pr-data-ok", "#pr-data-test", "#pr-data-cancel"] + (
        ["#pr-data-reset"] if pg.locator("#pr-data-reset").is_visible()
        else ["#pr-data-delete"]) + ["#nx-send"]
    boxes = [pg.evaluate(BOX, i) for i in ids]
    check(f"{width} px: Save, Test, Close and the rest on one line, all on "
          "the screen", len({b[1] for b in boxes}) == 1
          and boxes[0][0] >= 0 and boxes[-1][2] <= width
          and all(a[2] < b[0] for a, b in zip(boxes, boxes[1:])), boxes)
    before, after = boxes[1][0] - boxes[0][2], boxes[2][0] - boxes[1][2]
    check("...Test centred between Save and Close, further off than the "
          "others are", before == after
          and before > boxes[4][0] - boxes[3][2], boxes)
    pg.mouse.move(1, 1)
    pg.wait_for_timeout(300)
    check("...blue, not Save's green", pg.evaluate(
        "getComputedStyle(document.getElementById('pr-data-test'))"
        ".backgroundColor") == "rgb(79, 195, 247)")


def flow(pg, width):
    print(f"-- {width} px, a stock notification")
    pg.set_viewport_size({"width": width, "height": 568 if width == 320
                          else 844 if width == 390 else 900})
    I.tab(pg, "stock")
    edit(pg, "complete")
    actual = pg.evaluate(PREVIEW)
    pg.locator("#pr-data-ok").scroll_into_view_if_needed()
    layout(pg, width)
    a, b = pg.evaluate(BOX, "#wi-lbl"), pg.evaluate(BOX, "#wi-open")
    check("Conditions on the Preview's line", pg.inner_text("#wi-open") ==
          "Conditions" and a[1] < b[3] and b[1] < a[3] and b[0] > a[2],
          (a, b))
    shot(pg, f"1-editor-{width}")
    conditions(pg)
    names = pg.evaluate("[...document.querySelectorAll('.wi-row [data-wi]')]"
                        ".map(n => n.getAttribute('aria-label'))")
    check("the window lists the values, the printer's name after the "
          "print's", "Filaments: grams" in names and "ETA" in names
          and names.index("Printer name") > names.index("File"), names)
    check("...by its title", pg.inner_text("#wi-title").startswith(
        "Set preview conditions"))
    put(pg, "File", "Vase")
    put(pg, "Filaments: label", "Toolhead 3 (ASA), Four")
    put(pg, "Time elapsed", "2h 05m")
    text = pg.evaluate(PREVIEW)
    check("the preview shows them at once", "Vase" in text
          and "2h 05m" in text and "Toolhead 3 (ASA)" in text
          and "Toolhead 1" not in text, text)
    check("...three rows are marked, with what they are", pg.locator(
        ".wi-row.on").count() == 3 and "18h 51m" in row(
        pg, "Time elapsed").inner_text())
    win, prev = pg.evaluate(BOX, "#pr-wi .pr-modal-box"), \
        pg.evaluate(BOX, "#pr-prev-in")
    check("the preview's text is not under the window",
          prev[1] >= 0 and (prev[2] <= win[0] or prev[1] + 60 <= win[1]),
          (win, prev))
    check("the window is on the screen, its rows scroll in it",
          win[0] >= 0 and win[2] <= width and win[1] >= 0 and pg.evaluate(
              "(n => n.scrollHeight > n.clientHeight)(document"
              ".getElementById('wi-rows'))")
          and pg.evaluate("(n => n.scrollWidth <= n.clientWidth)(document"
                          ".getElementById('wi-rows'))"), win)
    pg.evaluate("document.getElementById('wi-rows').scrollTop = 0")
    shot(pg, f"2-window-{width}")
    put(pg, "Time elapsed", "soon")
    check("one that can't be: outlined, with why, and not used",
          "such as 1h 20m" in row(pg, "Time elapsed").inner_text()
          and "18h 51m" in pg.evaluate(PREVIEW), pg.evaluate(PREVIEW))
    row(pg, "Time elapsed").locator(".wi-was button").click()
    pg.wait_for_timeout(900)
    check("Back to actual: that one alone", pg.locator(
        ".wi-row.on").count() == 2 and row(pg, "Time elapsed").locator(
        "[data-wi]").input_value() == "18h 51m")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    check("Escape closes the window, not the editor", not pg.locator(
        "#pr-wi.open").count() and pg.locator("#pr-data.open").count())
    label = pg.inner_text("#wi-lbl")
    check("the label says what the preview goes by", "you set" in label
          and "not the printer" in label and pg.locator(
              "#wi-undo").is_visible(), label)
    shot(pg, f"3-marked-{width}")
    text = pg.evaluate(PREVIEW)
    said = press_test(pg)
    sent = Ntfy.got[0] if Ntfy.got else ""
    check("Test: sent as the preview shows it, and said so", "Sent to Phone"
          in said and len(Ntfy.got) == 1 and "Vase" in sent
          and "Toolhead 3 (ASA)" in sent, (said, Ntfy.got, text))
    a, b = pg.evaluate(BOX, "#pr-said"), pg.evaluate(BOX, "#pr-data-test")
    check("...right above the button, both in view", 0 <= b[1] - a[3] < 30
          and b[3] <= pg.viewport_size["height"], (a, b))
    shot(pg, f"4-sent-{width}")
    pg.click("#wi-undo")
    pg.wait_for_timeout(900)
    check("Undo: the actual ones again", pg.evaluate(PREVIEW) == actual
          and pg.inner_text("#wi-lbl") == "Preview"
          and not pg.locator("#wi-undo").is_visible(), pg.evaluate(PREVIEW))
    # A change that isn't saved
    pg.fill("#pr-t-title", "Not saved {{ job.layer }}")
    said = press_test(pg)
    check("an unsaved change is in the test", "Sent" in said
          and any("Not saved 120" in str(g) for g in Ntfy.got), Ntfy.got)
    pg.fill("#pr-t-title", "Broken {{ job.layer ")
    said = press_test(pg)
    check("a mistake: said, nothing sent", not Ntfy.got and "Sent" not in
          said and said, said)
    Ntfy.status = 403
    pg.fill("#pr-t-title", "Fine")
    said = press_test(pg)
    Ntfy.status = 200
    check("the real error", "Phone" in said and "403" in said, said)
    conditions(pg)
    put(pg, "File", "Vase")
    pg.click("#wi-x")
    close(pg)
    edit(pg, "complete")
    check("closed without saving: the text and the conditions are gone",
          "Vase" not in pg.evaluate(PREVIEW) and "Fine" not in
          pg.evaluate(PREVIEW) and pg.inner_text("#wi-lbl") == "Preview",
          pg.evaluate(PREVIEW))
    close(pg)
    # (the custom one of the width before is unsaved, as it should be)
    check("nothing is unsaved by it", width != 1200 or not pg.evaluate(
        "document.getElementById('pr-unsaved').offsetParent"))


def custom(pg, width):
    print(f"-- {width} px, a custom one with a When")
    I.tab(pg, "custom")
    pg.click("#nt-add-custom")
    ready(pg)
    name = f"hot_{width}"
    pg.fill("#pr-cname", name)
    pg.fill("#pr-when", f"({WHEN}) for 3 minutes")
    pg.fill("#pr-t-title", "Hot bed")
    pg.fill("#pr-data-text", "{{ job.filaments.materials }}, "
            "{{ event.time.weekday }} {{ event.time }}")
    pg.wait_for_timeout(900)
    check("false now", "false" in pg.inner_text("#pr-now").lower(),
          pg.inner_text("#pr-now"))
    conditions(pg)
    layout_ = pg.evaluate(BOX, "#pr-wi .pr-modal-box")
    check("the window fits", layout_[0] >= 0 and layout_[2] <= width,
          layout_)
    put(pg, "Print state", "paused")
    put(pg, "Heater bed temperature", "75")
    put(pg, "Filaments: material", "ASA, PLA")
    put(pg, "Date and time", "2027-01-02T03:04")
    text = pg.evaluate(PREVIEW)
    check("the preview: materials, weekday and time", "ASA, PLA, Saturday "
          "03:04" in text, text)
    check("...said in the window as well", "true" in pg.inner_text(
        "#wi-now").lower(), pg.inner_text("#wi-now"))
    check("the condition is true with them, for 3 minutes too",
          "true" in pg.inner_text("#pr-now").lower(),
          pg.inner_text("#pr-now"))
    pg.evaluate("document.getElementById('wi-rows').scrollTop = 0")
    shot(pg, f"5-custom-window-{width}")
    pg.click("#wi-x")
    said = press_test(pg)
    check("Test, never saved", "Sent" in said and any(
        "Saturday" in str(g) for g in Ntfy.got), (said, Ntfy.got))
    pg.locator("#pr-data-ok").scroll_into_view_if_needed()
    layout(pg, width)
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(1200)
    check("Save keeps the notification", not pg.locator(
        "#pr-data.open").count() and name in " ".join(pg.evaluate(I.NAMES)),
        pg.inner_text("#pr-block-pop"))
    held = pg.evaluate("JSON.stringify(window.fetch ? 1 : 0)")
    pg.evaluate("n => [...document.querySelectorAll('#nt-crows tr')].find("
                "r => r.textContent.includes(n)).querySelector('[data-ctpl]')"
                ".click()", name)
    ready(pg)
    check("...without the conditions", held and "Saturday 03:04" not in
          pg.evaluate(PREVIEW) and "false" in pg.inner_text(
              "#pr-now").lower(), pg.evaluate(PREVIEW))
    close(pg)


def test_all(url, p, address):
    b = browser(p)
    try:
        pg = I.opened(b, url, 1200)
        Q.add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", address)
        pg.fill("#dp-table input[data-chan-of]", "u1")
        Q.save(pg)
        for width in (1200, 390, 320):
            flow(pg, width)
            custom(pg, width)
        check("no errors on the page", not pg.errors, pg.errors)
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    ntfy = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
    threading.Thread(target=ntfy.serve_forever, daemon=True).start()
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
                browser(p).close()
            except Exception as e:
                print(f"skipped: no Chrome or Chromium ({e})")
                P.must_run()
                return
            test_all(url, p, f"http://127.0.0.1:{ntfy.server_address[1]}")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
