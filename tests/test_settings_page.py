#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The printer's settings page in a real browser: the page served as a
printer serves it (tests/serve_page.py: the real component on a stand-in
U1), opened in Chrome or Chromium through Playwright, every tab opened,
no script error anywhere. The checks the other tests can't make: a page
that only breaks when it runs (the History tab once asked standalone's
address on every printer, 21 Dec).

Needs Playwright (pip install playwright) and a Chrome or Chromium
(playwright install chromium, or one already installed); skipped, and
said so, without them.

    python3 tests/test_settings_page.py [test_two_pages ...]

All of it takes several minutes (most of it waiting, as a user would);
with names, only those parts."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def browser(p, *more, **kw):
    """Chrome or Chromium: Playwright's own, else one installed here."""
    try:
        return p.chromium.launch(args=["--no-sandbox", *more], **kw)
    except Exception:
        for name in ("google-chrome", "chromium", "chromium-browser"):
            path = shutil.which(name)
            if path:
                return p.chromium.launch(executable_path=path,
                                         args=["--no-sandbox", *more], **kw)
        raise


def test_page(url, p):
    print("The printer's settings page, in a browser")
    b = browser(p)
    errors = []
    try:
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        # (a script error anywhere: the page's own, not a request the
        # stand-in printer refuses)
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(url)
        pg.wait_for_timeout(2500)
        check("the page opens with no script error", not errors, errors)
        # (the notice open: a wheel over it leaves the page where it is)
        pg.mouse.move(640, 860)
        pg.mouse.wheel(0, 600)
        pg.wait_for_timeout(300)
        locked = pg.evaluate("[getComputedStyle(document.body).overflowY,"
                             " scrollY, !!document.querySelector("
                             "'div[role=dialog] [data-a=agree]')]")
        check("the first visit's notice: the page behind it doesn't "
              "scroll", locked == ["hidden", 0, True], locked)
        # The first visit's notice (no warranty): agreed to
        agree = pg.locator("div[role=dialog] button", has_text="Agree")
        if agree.count() and agree.first.is_visible():
            agree.first.click()
            pg.wait_for_timeout(1500)
        check("...past the first visit's notice, no script error",
              not errors, errors)
        check("...and the page scrolls again", pg.evaluate(
            "getComputedStyle(document.body).overflowY") != "hidden")
        tabs = pg.eval_on_selector_all(
            "button[data-tab]", "els => els.filter(e => e.offsetParent"
            " !== null).map(e => e.dataset.tab)")
        check("its tabs are there", {"general", "stock", "plugins",
                                     "history", "about"} <= set(tabs), tabs)
        for tab in tabs:
            before = len(errors)
            pg.click(f"button[data-tab='{tab}']")
            pg.wait_for_timeout(700)
            check(f"tab {tab}: opens with no script error",
                  len(errors) == before, errors[before:])
        pg.click("button[data-tab='history']")
        pg.wait_for_timeout(1500)
        text = pg.inner_text("body")
        check("History on a printer: its own history loads (not "
              "standalone's address)", "Couldn't load the history" not in
              text, text[:300])
        pg.click("button[data-tab='plugins']")
        pg.wait_for_timeout(1500)
        check("Plugins and harnesses: the other harnesses listed",
              pg.locator("#hx-more summary").inner_text()
              .startswith("Other harnesses ("))
        check("...FFmpeg among the plugins",
              "FFmpeg" in pg.inner_text("body"))
        # One height throughout: every button, every text box and
        # drop-down, on every tab, on a desktop and on a phone (Add custom
        # notification and Import were shorter than every other button).
        # Not the marks inside a line of text: ? and ✕, a link-sized Edit
        for width in (1280, 390):
            pg.set_viewport_size({"width": width, "height": 900})
            odd, uneven = [], []
            for tab in tabs + ["editor"]:
                if tab == "editor":
                    # (a notification's editor, with its own buttons)
                    pg.evaluate("document.querySelector(\"button[data-tab="
                                "'custom']\").click()")
                    pg.wait_for_timeout(500)
                    pg.evaluate("document.getElementById('nt-add-custom')"
                                ".click()")
                    pg.wait_for_timeout(1500)
                else:
                    pg.evaluate("document.querySelector(\"button[data-tab="
                                f"'{tab}']\").click()")
                    pg.wait_for_timeout(700)
                odd += pg.evaluate("""tab => [...document.querySelectorAll(
                    '.btn:not(.nt-mini), .st-btn, input.nt-input, select.nt-input')]
                    .filter(e => e.offsetParent !== null && !['checkbox',
                        'radio', 'file', 'hidden'].includes(e.type))
                    .map(e => [tab, e.id || e.textContent.trim().slice(0, 24),
                        Math.round(e.getBoundingClientRect().height)])
                    .filter(x => x[2] !== 36)""", tab)
                # ...and those on one line sit level (Import sat 1 px
                # below Add custom notification: text baselines, which an
                # emoji moves, and only with the reader's own emoji font,
                # so the rule itself is checked too)
                uneven += pg.evaluate("""tab => {
                    const c = [...document.querySelectorAll(
                        '.btn:not(.nt-mini), .st-btn, input.nt-input, select.nt-input')]
                        .filter(e => e.offsetParent !== null && !['checkbox',
                            'radio', 'file', 'hidden'].includes(e.type));
                    const r = c.map(e => e.getBoundingClientRect()), out = [];
                    const name = e => e.id || e.textContent.trim().slice(0, 24);
                    const up = (e, n) => { const l = [];
                        for (let p = e.parentElement; p && l.length < n;
                             p = p.parentElement) l.push(p); return l; };
                    c.forEach(e => { if (getComputedStyle(e).verticalAlign
                        !== 'middle') out.push([tab, name(e), 'not by its middle']); });
                    for (let i = 0; i < c.length; i++)
                        for (let j = i + 1; j < c.length; j++) {
                            const shared = up(c[i], 2).find(p => up(c[j], 2).includes(p));
                            if (!shared || ['TR', 'TBODY', 'TABLE'].includes(shared.tagName))
                                continue;
                            const over = Math.min(r[i].bottom, r[j].bottom)
                                - Math.max(r[i].top, r[j].top);
                            if (over > 18 && Math.abs(r[i].top - r[j].top) > 0.5)
                                out.push([tab, name(c[i]), name(c[j]),
                                          +(r[j].top - r[i].top).toFixed(1)]);
                        }
                    return out; }""", tab)
            check(f"every button, text box and drop-down is 36 px high, on "
                  f"every tab and in the editor ({width} px wide)", not odd,
                  odd[:12])
            check(f"...and those on one line sit level ({width} px wide)",
                  not uneven, uneven[:12])
        pg.set_viewport_size({"width": 1280, "height": 900})
        test_buttons_tab(pg, errors, url)
    finally:
        b.close()


def test_buttons_tab(pg, errors, url):
    """Buttons/links: the drop-downs in a row under the sample
    notification's buttons, Button/link URLs under them, the user's own
    buttons added, chosen and deleted, and what Save & Apply sends."""
    # (a fresh page: the editor from the checks before is still open)
    pg.reload()
    pg.wait_for_timeout(2500)
    before = len(errors)
    pg.evaluate("document.querySelector(\"button[data-tab='buttons']\")"
                ".click()")
    pg.wait_for_timeout(700)
    edges = pg.evaluate("""() => {
        const x = q => [...document.querySelectorAll(q)].map(e => {
            const r = e.getBoundingClientRect();
            return [Math.round(r.left), Math.round(r.right), Math.round(r.top)]; });
        return [x('#bt-chips .bt-chip'), x('#bt-set select')]; }""")
    check("Buttons/links: the sample notification has three buttons, each "
          "drop-down under its own, in one row",
          len(edges[1]) == 3 and len({t for _, _, t in edges[1]}) == 1
          and [e[:2] for e in edges[0]] == [e[:2] for e in edges[1]], edges)
    opt = lambda q: pg.eval_on_selector_all(  # noqa: E731
        q + " option", "els => els.map(e => e.textContent)")
    tips = pg.evaluate("""() => ['#bt-set .bt-col:nth-child(1)',
        '#bt-set .bt-col:nth-child(2)', '#bt-set .bt-col:nth-child(3)',
        '#bt-frow'].map(q => { const b = document.querySelector(
            q + ' .pr-info'); return b ? b.dataset.info : ''; })""")
    check("...buttons 1 and 2 are the Web UI and the Live Camera, with no "
          "Automatic and no ?; button 3 has Automatic; the fault button "
          "the MFG error page, no Automatic",
          pg.input_value("#bt-s0-kind") == "ui"
          and pg.input_value("#bt-s1-kind") == "camera"
          and pg.input_value("#bt-s2-kind") == "auto"
          and pg.input_value("#bt-f-kind") == "error"
          and "Automatic" not in opt("#bt-s0-kind") + opt("#bt-s1-kind")
          + opt("#bt-f-kind") and "Automatic" in opt("#bt-s2-kind"),
          [opt("#bt-s0-kind"), opt("#bt-f-kind")])
    links = pg.evaluate("""() => ['#bt-chips .bt-chip:nth-child(1)',
        '#bt-fchip', '#bu-row-ui .bu-name'].map(q => { const e =
            document.querySelector(q); return [e.tagName, e.getAttribute(
            'href') || '', e.target || '']; })""")
    host = pg.evaluate("document.getElementById('nt-remote-host').value")
    check("...the samples open what the buttons open, in a new tab: the "
          "first button and the Web UI's name the printer's page, the "
          "fault button the maker's error page",
          links[0] == ["A", f"http://{host}/", "_blank"]
          and links[2] == links[0]
          and links[1][0] == "A" and links[1][1].startswith("https://wiki."),
          links)
    check("...the tooltips: button 3's and Fault's, a few words each",
          tips == ["", "", "Automatic: Mute this print while "
                   "printing, else Spoolman.",
                   "Replaces button 3."], tips)
    text = pg.inner_text(".tb-panel[data-panel='buttons']")
    check("...Button/link URLs under them, with the link to the printer's "
          "remote access IP or hostname; no MFG error page line",
          "Button/link URLs" in text
          and "Change printer remote access IP/hostname" in text
          and pg.locator("#bu-row-ui .bu-name").inner_text() == "Web UI"
          and pg.locator("#bu-row-camera .bu-name").inner_text()
          == "Live Camera" and pg.locator("#bu-row-error").count() == 0
          and pg.locator(".bu-sep").count() == 0, text[-300:])
    check("...the address it starts with is shown and can't be typed over; "
          "Reset greyed at the default",
          pg.locator("#bu-row-ui .bu-fix").inner_text().startswith("http://")
          and pg.locator("#bu-row-ui .bu-reset").is_disabled())
    pg.fill("#bu-ui", ":4408/")
    check("...a changed address: the samples open the new one at once",
          pg.get_attribute("#bt-chips .bt-chip:nth-child(1)", "href")
          == f"http://{host}:4408/" and pg.get_attribute(
              "#bu-row-ui .bu-name", "href") == f"http://{host}:4408/")
    check("...changed: Reset can be pressed, and puts the default back",
          pg.locator("#bu-row-ui .bu-reset").is_enabled())
    was = pg.input_value("#bu-ui")
    pg.click("#bu-row-ui .bu-reset")
    check("...Reset: the default again", pg.input_value("#bu-ui") != was
          and pg.locator("#bu-row-ui .bu-reset").is_disabled(),
          pg.input_value("#bu-ui"))
    pg.fill("#bu-ui", ":4408/")
    pg.fill("#bu-ui", ":99999/")
    check("...a port out of range: said under its row",
          "1 to 65535" in pg.inner_text("#bu-row-ui"))
    pg.fill("#bu-ui", ":4408/")
    # The user's own buttons
    for n, (name, url) in enumerate([
            ("Bed camera", "http://192.168.1.50:8081/bed"),
            ("Shop", "https://example.com/"), ("C", "http://c/"),
            ("D", "http://d/")], 1):
        pg.click("#bu-add")
        pg.fill(f"#bu-c{n}-name", name)
        pg.fill(f"#bu-c{n}-url", url)
    opts = pg.eval_on_selector_all("#bt-s2-kind option",
                                   "els => els.map(e => e.textContent)")
    check("custom buttons: named ones offered in every drop-down, Custom "
          "URL no longer; a dashed line above the first; four at most",
          opts[-5:] == ["Bed camera", "Shop", "C", "D", "Automatic"]
          and "Custom URL" not in opts
          and pg.locator(".bu-sep").count() == 1
          and pg.locator("#bu-add").is_disabled(), opts)
    pg.select_option("#bt-s2-kind", "custom:c1")
    pg.select_option("#bt-f-kind", "custom:c3")
    chips = pg.eval_on_selector_all("#bt-chips .bt-chip",
                                    "els => els.map(e => e.textContent)")
    check("...chosen: the sample notification's button has its name and "
          "opens its address, and the fault button's own sample beside "
          "its drop-down",
          chips[2] == "Bed camera" and len(chips) == 3
          and pg.inner_text("#bt-fchip") == "C"
          and pg.get_attribute("#bt-chips .bt-chip:nth-child(3)", "href")
          == "http://192.168.1.50:8081/bed", chips)
    pg.fill("#bu-c1-name", "Bed cam")
    check("...renamed: the sample and the drop-down follow",
          pg.eval_on_selector_all("#bt-chips .bt-chip", "els => els.map("
                                  "e => e.textContent)")[2] == "Bed cam"
          and pg.input_value("#bt-s2-kind") == "custom:c1")
    pg.click("#bu-row-c3 .bu-x")
    check("...deleted at once, no box: its line gone, its place None, "
          "Add custom button back",
          pg.locator("#bu-row-c3").count() == 0
          and pg.input_value("#bt-f-kind") == "none"
          and pg.locator("#bu-add").is_enabled()
          and pg.locator(".pr-modal.open").count() == 0)
    pg.fill("#bu-c4-url", "")
    check("...a name without an address: said",
          "Enter the address" in pg.inner_text("#bu-row-c4"))
    pg.click("#bu-row-c4 .bu-x")
    for width in (1280, 390):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(300)
        rows = pg.evaluate("""() => [...document.querySelectorAll('.bu-row')]
            .map(r => [...r.children].filter(c => !c.matches(
                '.bu-note, .nt-live-msg')).map(c => {
                    const b = c.getBoundingClientRect();
                    return [Math.round(b.top + b.height / 2),
                            Math.round(b.height), Math.round(b.right)]; }))""")
        fits = pg.evaluate("document.querySelector('.tb-panel[data-panel="
                           "\"buttons\"]').getBoundingClientRect().right")
        check(f"each line of Button/link URLs: name, address and Reset or "
              f"Delete level, 36 px high, on one line ({width} px wide)",
              all(len(r) == 3 and len({m for m, _, _ in r}) == 1
                  and all(h == 36 for _, h, _ in r)
                  and r[2][2] <= fits + 1 for r in rows), rows)
    names = pg.evaluate("""() => [...document.querySelectorAll('.bu-name')]
        .map(n => [n.textContent || n.querySelector('input').value,
                   n.scrollWidth <= n.clientWidth])""")
    check("...no button name cut off on a phone",
          all(ok for _, ok in names), names)
    stacked = pg.evaluate("""() => [...document.querySelectorAll(
        '#bt-set select')].map(e => Math.round(e.getBoundingClientRect().top))""")
    check("...and the drop-downs one under another on a phone",
          len(set(stacked)) == 3, stacked)
    over = pg.evaluate("""() => [...document.querySelectorAll('#bt-set .bt-col')]
        .map(c => { const l = c.querySelector('.bt-lab').getBoundingClientRect(),
            s = c.querySelector('select').getBoundingClientRect(),
            cs = getComputedStyle(c); return [l.bottom <= s.top,
            Math.round(l.left) === Math.round(s.left), cs.borderTopWidth]; })
        .concat([[getComputedStyle(document.getElementById('bt-frow'))
            .borderTopStyle]])""")
    check("...each button's name over its drop-down, no lines between "
          "them, a dashed line above Fault",
          all(a and b2 and w == "0px" for a, b2, w in over[:3])
          and over[3] == ["dashed"], over)
    for width in (390, 1280):
        pg.set_viewport_size({"width": width, "height": 900})
        pg.wait_for_timeout(300)
        f = pg.evaluate("""() => ['#bt-fchip', '#bt-f-kind'].map(q => {
            const r = document.querySelector(q).getBoundingClientRect();
            return [Math.round(r.top + r.height / 2), Math.round(r.height),
                    Math.round(r.left), Math.round(r.right)]; }).concat([[
            document.querySelectorAll('#bt-chips .bt-chip').length,
            Math.round(document.getElementById('bt-set')
                .getBoundingClientRect().bottom)]])""")
        check(f"the fault button on a line of its own under the three: its "
              f"sample, then its drop-down, level and 36 px high ({width} "
              f"px wide)", f[0][0] == f[1][0] and f[0][1] == f[1][1] == 36
              and f[0][3] < f[1][2] and f[2][0] == 3
              and f[0][0] > f[2][1], f)
    pg.set_viewport_size({"width": 1280, "height": 900})
    # What Save & Apply sends
    sent = []
    pg.on("request", lambda r: sent.append(r.post_data) if r.method == "POST"
          and r.url.split("?")[0].endswith("/server/pushraker/config") else None)
    pg.evaluate("document.getElementById('pr-save').click()")
    pg.wait_for_timeout(2500)
    bt = (json.loads(sent[0]) if sent else {}).get("buttons") or {}
    check("Save & Apply sends them: the places, each kind's address, the "
          "user's own buttons",
          bt.get("slots") == [{"kind": "ui"}, {"kind": "camera"},
                              {"kind": "custom", "id": "c1"}]
          and bt.get("fault") == {"kind": "none"}
          and bt.get("urls") == {"ui": ":4408/"}
          and bt.get("custom") == [
              {"id": "c1", "name": "Bed cam",
               "url": "http://192.168.1.50:8081/bed"},
              {"id": "c2", "name": "Shop", "url": "https://example.com/"}],
          bt)
    check("...the tab used with no script error", len(errors) == before,
          errors[before:])
    test_buttons_hardware(pg, errors)
    test_buttons_review(pg, errors)
    test_diagnostics_send(pg, errors)
    test_editor_and_save_checks(pg, errors)
    test_note_buttons(pg, errors)
    test_small_fixes(pg, errors)
    test_done_at_once(pg, errors)
    test_language(pg, errors, url)
    test_script_texts(pg, errors)


def test_script_texts(pg, errors):
    """The page's script in a made-up language (every text starts with ¤):
    it goes by codes, never by a text's words; nothing translated is
    saved; and Pushraker's language in Backup and Restore."""
    before = len(errors)
    here = pg.url.split("#")[0].split("?")[0]

    def page(route):
        r = route.fetch()
        body = r.text().replace(
            '"languages": [', '"languages": [{"code": "zz", "name": "Zz", '
            '"dir": "ltr"}, ', 1).replace('"chosen": "en"',
                                          '"chosen": "zz"', 1)
        at = body.rindex("<script>")
        route.fulfill(response=r, body=body[:at] + """<script>
            for (const [k, v] of Object.entries(PUSHRAKER_I18N.texts))
                PUSHRAKER_I18N.texts[k] = Array.isArray(v)
                    ? v.map(x => '¤' + x) : '¤' + v;</script>""" + body[at:])

    def is_page(u):
        return u.split("#")[0].split("?")[0] == here
    posts, sent = [], []

    def lang(route):
        posts.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"result": {"language": "zz"}}))

    # (the page is English on a Pushraker that isn't: it asks with ?lang=)
    def is_lang(u):
        return u.split("?")[0].endswith("/server/pushraker/language")

    def note(r):
        if r.method == "POST" and r.url.split("?")[0].endswith(
                "/server/pushraker/config"):
            sent.append(json.loads(r.post_data))
    pg.route(is_page, page)
    pg.route(is_lang, lang)
    pg.on("request", note)
    try:
        pg.goto(here + "?words#general")
        pg.wait_for_timeout(2500)
        pg.click("button[data-tab='general']")
        was = pg.input_value("#nt-name")
        pg.fill("#nt-name", "Words")
        got = pg.evaluate("document.querySelector('#pr-unsaved')"
                          ".textContent")
        check("the script's texts in another language: an unsaved change "
              "said in it", got == "¤Unsaved changes", got)
        pg.click("#pr-save")
        pg.wait_for_function("!document.querySelector('#pr-run-close')"
                             ".disabled")
        got = pg.evaluate("""() => ({ok: [...document.querySelectorAll('#pr-console .ok')].map(x => x.textContent),
            top: document.querySelector('#pr-run-msg').textContent, said: document.querySelector('#pr-status').textContent})""")
        check("...Save & Apply works in it: its last line green, the end "
              "said", got == {"ok": ["¤Settings saved and applied."],
                              "top": "¤Done",
                              "said": "¤Saved and applied"}, got)
        check("...nothing of the language is in what is saved",
              sent and "¤" not in json.dumps(sent, ensure_ascii=False),
              [k for k, v in (sent[-1] if sent else {}).items()
               if "¤" in json.dumps(v, ensure_ascii=False)])
        pg.click("#pr-run-close")
        pg.fill("#nt-name", was)
        got = pg.evaluate("document.querySelector('#pr-status')"
                          ".textContent")
        check("...\"Saved and applied\" goes with the next change",
              got == "", got)
        # A backup picked with that change unsaved: refused, and what it
        # said goes once there's nothing unsaved
        pg.set_input_files("#bk-file", {
            "name": "b.json", "mimeType": "application/json",
            "buffer": b'{"pushraker_backup": 2, "printers": []}'})
        pg.wait_for_timeout(300)
        # (on General it would be beside its button)
        said_there = "document.querySelector('#pr-status').textContent"
        a = pg.evaluate(said_there)
        pg.fill("#nt-name", "Words")
        b = pg.evaluate(said_there)
        check("...\"Save or discard your changes first\" goes once nothing "
              "is unsaved", a == "¤⚠️ Save or discard your changes first"
              and b == "", (a, b))
        pg.fill("#nt-name", was)
        pg.click("#pr-save")
        pg.wait_for_function("!document.querySelector('#pr-run-close')"
                             ".disabled")
        pg.click("#pr-run-close")
        # Backup: the language is in it
        pg.evaluate("""() => { document.querySelector('#bk-send').click();
            document.querySelector('[data-bk="download"]').click(); }""")
        own = pg.evaluate("document.querySelector('#bk-what')"
                          ".textContent")
        with pg.expect_download() as d:
            pg.evaluate("document.querySelector('#bk-go').click()")
        with open(d.value.path(), encoding="utf-8") as f:
            data = json.load(f)
        check("Backup: Pushraker's language is in it, named under General "
              "once there are languages to choose from; nothing else in "
              "the file is translated",
              data["pushraker"].get("language") == "zz"
              and "¤Language, notification history size" in own
              and "¤" not in json.dumps(data, ensure_ascii=False),
              (data["pushraker"].get("language"), own[:200]))

        def restore(code):
            """What a backup of Pushraker's own settings with this
            language did: the console, what was sent to /language."""
            del posts[:]
            pg.goto(here + "?words=" + code + "#backup")
            pg.wait_for_timeout(2000)
            mine = {"language": code, "updates":
                    data["pushraker"].get("updates") or {"auto": True}}
            pg.set_input_files("#bk-file", {
                "name": "b.json", "mimeType": "application/json",
                "buffer": json.dumps(dict(data, printers=[],
                                          destinations=None,
                                          pushraker=mine)).encode()})
            pg.wait_for_function("(b => b && b.offsetParent && !b.disabled)"
                                 "(document.querySelector('#bk-yes'))")
            pg.click("#bk-yes")
            pg.wait_for_function("document.querySelector('#pr-run')"
                                 ".classList.contains('open') && !document"
                                 ".querySelector('#pr-run-close').disabled")
            return pg.evaluate("[...document.querySelectorAll('#pr-console "
                               "div')].map(x => x.textContent)")
        lines = restore("zz")
        check("Restore: the language is Pushraker's again, last",
              posts == [{"language": "zz"}]
              and lines[-1:] == ["✓ ¤¤Language: restored"], (posts, lines))
        lines = restore("qq")
        check("...one this Pushraker doesn't have is passed over",
              posts == [] and not any("Language" in x for x in lines),
              (posts, lines))
        check("...with no script error", len(errors) == before,
              errors[before:])
    finally:
        pg.remove_listener("request", note)
        pg.unroute(is_page)
        pg.unroute(is_lang)


def test_language(pg, errors, url):
    """Pushraker › General's language list (first in the tab), and the
    page in another language."""
    before = len(errors)
    posts = []

    def lang(route):
        posts.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"result": {"language": "tlh"}}))
    pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/language"), lang)
    pg.evaluate("document.querySelector(\"button[data-tab='backup']\")"
                ".click()")
    pg.wait_for_timeout(500)
    got = pg.evaluate("""() => { const p = document.querySelector('.tb-panel[data-panel="backup"]'), s = document.querySelector('#lang-pick');
        return {first: p.firstElementChild.contains(s), label: document.querySelector('label[for="lang-pick"]').textContent,
                names: [...s.options].map(o => o.textContent), codes: [...s.options].map(o => o.value), now: s.value,
                lang: document.documentElement.lang, dir: document.documentElement.dir, raw: document.body.innerHTML.includes('[[t:'), hidden: document.querySelector('#lang-row').hidden}; }""")
    check("...the language list isn't shown while English is the only one",
          got["hidden"] or len(got["codes"]) > 1, got)
    pg.evaluate("document.querySelector('#lang-row').hidden = false")
    check("Pushraker › General: the language list is first in the tab, "
          "each language named in itself, English chosen; the page says "
          "its language and direction; no text left unfilled",
          got["first"] and got["label"] == "🌐 Language"
          and got["codes"][0] == "en" and got["names"][0] == "English"
          and "tlh" not in got["codes"] and got["now"] == "en"
          and got["lang"] == "en" and got["dir"] == "ltr"
          and not got["raw"], got)
    # Choosing one applies at once: saved, and the page opens again
    # (a second language to choose, put in for the check: the list that
    # ships has English alone so far)
    pg.evaluate("""() => { const o = document.createElement('option'); o.value = 'zz'; o.textContent = 'Zz';
        document.querySelector('#lang-pick').appendChild(o); }""")
    with pg.expect_navigation():
        pg.select_option("#lang-pick", "zz")
    pg.wait_for_timeout(800)
    check("...choosing a language saves it at once and opens the page "
          "again (no Save & Apply)", posts == [{"language": "zz"}], posts)
    pg.unroute(lambda u: u.split("?")[0].endswith("/server/pushraker/language"))
    # The page opened again at each tab: its script runs to the end
    here = pg.url.split("#")[0].split("?")[0]
    for tab in ("backup", "general", "stock", "custom", "history",
                "about", "plugins"):
        n = len(errors)
        pg.goto(here + "?again#" + tab)
        pg.wait_for_timeout(1200)
        check(f"the page opened at the tab {tab}: no script error",
              len(errors) == n, errors[n:])
    # Klingon isn't in the list: a page opened with ?klingon is in it,
    # the script's texts too (English where a language has no translation:
    # tests/test_i18n.py)
    here = pg.url.split("#")[0].split("?")[0]
    pg.goto(here + "?klingon")
    pg.wait_for_timeout(2500)
    agree = pg.locator("div[role=dialog] button", has_text="Agree")
    if agree.count() and agree.first.is_visible():
        agree.first.click()
    got = pg.evaluate("""() => ({lang: document.documentElement.lang, pick: document.querySelector('#lang-pick').value,
        label: document.querySelector('label[for="lang-pick"]').textContent,
        send: document.querySelector('#ab-send').textContent, del: document.querySelector('#ab-file-del').textContent,
        ask: document.querySelector('#ds-ask').textContent, logs: document.querySelector('.ab-list li').innerHTML,
        wait: T('send.send_wait', {seconds: 3}), th: TH('about.diag.has.logs'), none: T('no.such'),
        raw: document.body.innerHTML.includes('[[t:')})""")
    check("the page opened with ?klingon: translated texts (markup and "
          "script), the list still showing Pushraker's own language, "
          "bold kept, nothing unfilled",
          got["lang"] == "tlh" and got["pick"] == "en"
          and got["label"] == "🌐 Hol"
          and got["send"] == "Pushraker ghomvaD yIngeH"
          and got["del"] == "yIQaw'"
          and got["ask"].startswith("pojmeH De' QonoS je")
          and got["logs"] == "<b>QonoS:</b> wej jaj Qav"
          and got["wait"] == "yIngeH (3)"
          and got["th"] == "<b>QonoS:</b> wej jaj Qav"
          and got["none"] == "no.such" and not got["raw"], got)
    check("...with no script error", len(errors) == before, errors[before:])


def test_buttons_hardware(pg, errors):
    """Button/link URLs on a printer with a camera bridge, an MMU with a
    web panel and Spoolman (the stand-in printer has none: told so in
    what the page is sent)."""
    before = len(errors)

    def with_hardware(route):
        r = route.fetch()
        d = r.json()
        res = d.get("result", d)
        res["meta"].update(
            bridge=True, bridge_url="http://192.168.1.20:4665/p/u1/live",
            mmu_ui="MMU", mmu_link={
                "plugin": "happy_hare", "name": "MMU", "typed": "",
                "default": "http://" + (res.get("remote_host")
                                        or "127.0.0.1") + ":8291/"},
            spoolman=True, spoolman_default="http://192.168.0.199:7912/",
            spoolman_link="http://192.168.0.199:7912/")
        res["plugin_links"] = {"other": "http://10.0.0.9/x"}
        route.fulfill(response=r, json=d)
    def config(u):
        return u.split("?")[0].endswith("/server/pushraker/config")
    pg.route(config, lambda route: with_hardware(route)
             if route.request.method == "GET" else route.continue_())
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.evaluate("document.querySelector(\"button[data-tab='buttons']\")"
                ".click()")
    pg.wait_for_timeout(700)
    names = pg.eval_on_selector_all(".bu-row .bu-name",
                                    "els => els.map(e => e.textContent)")
    chips = lambda: pg.eval_on_selector_all(  # noqa: E731
        "#bt-chips .bt-chip", "els => els.map(e => e.textContent)")
    check("a camera bridge, an MMU's panel and Spoolman: a line each",
          # (then the two custom buttons saved by the checks before)
          names[:4] == ["Web UI", "Live Camera", "MMU", "Spoolman"]
          and len(names) == 6, names)
    cam_choice = lambda: pg.eval_on_selector(  # noqa: E731
        "#bt-s1-kind option[value=camera]", "e => e.textContent")
    check("...the Live Camera: a drop-down, Pushraker camera bridge first, "
          "then Custom URL; Reset greyed; the sample's button says Live "
          "Camera, its choice in the drop-downs that it goes through the "
          "bridge; the MMU's panel offered",
          pg.eval_on_selector_all("#bu-cam-mode option",
                                  "els => els.map(e => e.textContent)")
          == ["Pushraker camera bridge", "Custom URL"]
          and pg.locator("#bu-row-camera .bu-reset").is_disabled()
          and chips()[:2] == ["Web UI", "Live Camera"]
          and pg.get_attribute("#bt-chips .bt-chip:nth-child(2)", "href")
          == "http://192.168.1.20:4665/p/u1/live"
          and pg.get_attribute("#bu-row-mmu .bu-name", "href")
          .endswith(":8291/")
          and pg.get_attribute("#bu-row-spoolman .bu-name", "href")
          == "http://192.168.0.199:7912/"
          and cam_choice() == "Live Camera (bridge)"
          and "MMU" in pg.eval_on_selector_all(
              "#bt-s0-kind option", "els => els.map(e => e.textContent)"),
          chips())
    pg.select_option("#bu-cam-mode", "custom")
    pg.wait_for_timeout(200)
    check("...Custom URL: the drop-down becomes a box for the address, an "
          "arrow at its right to go back",
          pg.locator("#bu-cam-url").count() == 1
          and pg.locator("#bu-cam-mode").count() == 0
          and pg.locator("#bu-row-camera .bu-chev select").count() == 1
          and chips()[1] == "Live Camera"
          and cam_choice() == "Live Camera")
    check("...left empty: said", pg.evaluate(
        "(() => { const i = document.getElementById('bu-cam-url');"
        " i.dispatchEvent(new Event('input', {bubbles: true}));"
        " return document.getElementById('bu-row-camera').innerText; })()"
    ).count("Enter the address") == 1)
    pg.fill("#bu-cam-url", "http://192.168.0.60:8080/stream")
    check("...a local address: said in one line under it",
          "Local address: may not work away from printer's network."
          in pg.inner_text("#bu-row-camera")
          and pg.locator("#bu-row-camera .bu-reset").is_enabled())
    pg.select_option("#bu-row-camera .bu-chev select", "bridge")
    pg.wait_for_timeout(200)
    check("...the arrow: back to the bridge",
          pg.locator("#bu-cam-mode").count() == 1
          and cam_choice() == "Live Camera (bridge)")
    pg.select_option("#bu-cam-mode", "custom")
    pg.fill("#bu-cam-url", "http://192.168.0.60:8080/stream")
    check("the MMU's panel: the printer's address fixed, its port typed; "
          "Spoolman's whole address, local, said so",
          pg.locator("#bu-row-mmu .bu-fix").inner_text().startswith("http://")
          and pg.input_value("#bu-mmu") == ":8291/"
          and pg.input_value("#bu-spoolman") == "http://192.168.0.199:7912/"
          and "Local address" in pg.inner_text("#bu-row-spoolman")
          and pg.locator("#bu-row-mmu .bu-reset").is_disabled()
          and pg.locator("#bu-row-spoolman .bu-reset").is_disabled())
    pg.fill("#bu-mmu", ":8292/")
    pg.fill("#bu-spoolman", "http://100.64.0.7:7912/")
    check("...Spoolman somewhere reachable: the line about it goes",
          "Local address" not in pg.inner_text("#bu-row-spoolman")
          and pg.locator("#bu-row-spoolman .bu-reset").is_enabled())
    sent = []
    pg.on("request", lambda r: sent.append(r.post_data) if r.method == "POST"
          and r.url.split("?")[0].endswith("/server/pushraker/config") else None)
    pg.evaluate("document.getElementById('pr-save').click()")
    pg.wait_for_timeout(2500)
    d = json.loads(sent[0]) if sent else {}
    host = pg.evaluate("document.getElementById('nt-remote-host').value")
    check("Save & Apply sends them: the Live Camera's address, Spoolman's, "
          "and the MMU's panel with the other plugins' links kept",
          (d.get("buttons") or {}).get("urls", {}).get("camera")
          == "http://192.168.0.60:8080/stream"
          and d["buttons"]["urls"].get("spoolman")
          == "http://100.64.0.7:7912/"
          and d.get("live_camera") == "http://192.168.0.60:8080/stream"
          and d.get("plugin_links") == {
              "other": "http://10.0.0.9/x",
              "happy_hare": f"http://{host}:8292/"},
          [d.get("buttons"), d.get("live_camera"), d.get("plugin_links")])
    pg.unroute(config)
    check("...with no script error", len(errors) == before, errors[before:])


def test_buttons_review(pg, errors):
    """What the 23 Dec reviews found on the Buttons/links tab: the Live
    Camera's address kept whatever the printer has now, emptied boxes,
    links only to web addresses, and a save that always says its
    addresses."""
    before = len(errors)
    state = {"meta": {}, "buttons": None, "plugin_links": {}}

    def shaped(route, post=False):
        if post:
            # (nothing saved: what would be sent is what's checked, and
            # the page is answered with the settings as they are)
            sent.append(json.loads(route.request.post_data))
        r = route.fetch(method="GET", post_data=None) if post \
            else route.fetch()
        d = r.json()
        res = d.get("result", d)
        res["meta"].update(state["meta"])
        if state["buttons"] is not None:
            res["buttons"] = state["buttons"]
        res["plugin_links"] = state["plugin_links"]
        res["live_camera"] = state.get("live_camera", "")
        route.fulfill(response=r, json=d)

    def config(u):
        return u.split("?")[0].endswith("/server/pushraker/config")
    sent = []
    pg.route(config, lambda route: shaped(
        route, route.request.method != "GET"))
    plain = {"slots": [{"kind": "ui"}, {"kind": "camera"}, {"kind": "auto"}],
             "fault": {"kind": "error"}}

    def load(meta, buttons, links=None, live_camera=""):
        state.update(meta=meta, buttons=buttons, plugin_links=links or {},
                     live_camera=live_camera)
        del sent[:]
        pg.reload()
        pg.wait_for_timeout(2500)
        pg.evaluate("document.querySelector(\"button[data-tab='buttons']\")"
                    ".click()")
        pg.wait_for_timeout(600)

    def save():
        pg.evaluate("document.getElementById('pr-save').click()")
        pg.wait_for_timeout(1200)
        return sent[-1] if sent else {}
    host = lambda: pg.evaluate(  # noqa: E731
        "document.getElementById('nt-remote-host').value")
    off = dict(bridge=False, bridge_url="", mmu_link=None, mmu_ui="",
               spoolman=False, camera_auto="", camera_rtsp=False)
    # A Custom URL saved, the camera bridge away now (the printer off)
    load(off, dict(plain, urls={"camera": "http://10.0.0.60:8080/stream"}))
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("a Custom URL for the Live Camera, the camera bridge not there "
          "now: still shown whole, and kept by a save",
          pg.locator("#bu-cam-url").count() == 1
          and d.get("buttons", {}).get("urls", {}).get("camera")
          == "http://10.0.0.60:8080/stream"
          and d.get("live_camera") == "http://10.0.0.60:8080/stream",
          [d.get("buttons"), d.get("live_camera")])
    check("...every save says its addresses and custom buttons, empty too",
          d.get("buttons", {}).get("custom") == []
          and "urls" in d.get("buttons", {}), d.get("buttons"))
    load(off, dict(plain, urls={"camera": "http://10.0.0.60:8080/stream"}))
    pg.click("#bu-row-camera .bu-reset")
    pg.wait_for_timeout(200)
    row = pg.locator("#bu-cam").count()
    d = save()
    check("...Reset: the camera's own port and path again, nothing saved "
          "for it", row == 1 and "camera" not in d["buttons"]["urls"]
          and d.get("live_camera") == "", [d.get("buttons"), row])
    # A port and path saved, the printer with a camera bridge
    load(dict(off, bridge=True,
              bridge_url="http://192.168.1.20:4665/p/u1/live"),
         dict(plain, urls={"camera": ":8080/stream"}))
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("a port and path saved on a printer with a camera bridge: the "
          "address it opens, as a Custom URL (once dropped by the next "
          "save)",
          pg.locator("#bu-cam-url").count() == 1
          and pg.input_value("#bu-cam-url") == f"http://{host()}:8080/stream"
          and d["buttons"]["urls"].get("camera") == ":8080/stream"
          and d.get("live_camera") == f"http://{host()}:8080/stream",
          [d.get("buttons"), d.get("live_camera")])
    load(dict(off, bridge=True,
              bridge_url="http://192.168.1.20:4665/p/u1/live"),
         dict(plain, urls={"camera": ":8080/stream"}))
    pg.evaluate("(() => { const i = document.getElementById("
                "'nt-remote-host'); i.value = 'u1.tail.ts.net';"
                " i.dispatchEvent(new Event('input', {bubbles: true}));"
                " i.dispatchEvent(new Event('change', {bubbles: true})); })()")
    pg.wait_for_timeout(300)
    box = pg.input_value("#bu-cam-url")
    d = save()
    check("...and the remote access name changed before saving: the "
          "address goes with it (it was made from the port and path), "
          "in the box as in what's saved",
          box == "http://u1.tail.ts.net:8080/stream"
          and d.get("remote_host") == "u1.tail.ts.net"
          and d["buttons"]["urls"].get("camera") == ":8080/stream"
          and d.get("live_camera") == "http://u1.tail.ts.net:8080/stream",
          [d.get("remote_host"), d.get("buttons"), d.get("live_camera")])
    # The Live Camera link's own scheme stays (an https camera server
    # beside a plain http web page, or the other way round)
    load(dict(off, bridge=True,
              bridge_url="http://192.168.1.20:4665/p/u1/live"),
         dict(plain, urls={"camera": ":8080/stream"}),
         live_camera=f"https://{host()}:8080/stream")
    box = pg.input_value("#bu-cam-url")
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("...the Live Camera link's own scheme is kept (https here, "
          "the web page's http)", box == f"https://{host()}:8080/stream"
          and d.get("live_camera") == box
          and d["buttons"]["urls"].get("camera") == ":8080/stream",
          [box, d.get("live_camera")])
    # The name deleted a letter at a time, to nothing
    load(dict(off, bridge=True,
              bridge_url="http://192.168.1.20:4665/p/u1/live"),
         dict(plain, urls={"camera": ":8080/stream"}))
    at_load = pg.input_value("#bu-cam-url")
    pg.evaluate("(() => { const i = document.getElementById("
                "'nt-remote-host'); while (i.value) { i.value = "
                "i.value.slice(0, -1); i.dispatchEvent(new Event('input',"
                " {bubbles: true})); } })()")
    pg.wait_for_timeout(300)
    check("...the name deleted letter by letter: the address as it was "
          "when the page opened, not at what was left of the name",
          pg.input_value("#bu-cam-url") == at_load
          and at_load.endswith(":8080/stream"),
          [at_load, pg.input_value("#bu-cam-url")])
    # ...but not on a printer with no web address of its own (a Bambu
    # Lab one, restored from a Klipper printer's backup): the bridge stays
    load(dict(off, bridge=True, klipper=False,
              bridge_url="http://192.168.1.20:4665/p/u1/live"),
         dict(plain, urls={"camera": ":8080/stream"}))
    row = pg.locator("#bu-cam-mode").count()
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("a port and path on a printer that has no web address of its "
          "own: the camera bridge stays, nothing made up from it",
          row == 1 and "camera" not in d["buttons"]["urls"]
          and d.get("live_camera") == "bridge",
          [d.get("buttons"), d.get("live_camera"), row])
    # The camera at another address than the printer's
    other = "http://192.168.77.20:8080/stream"
    load(dict(off, camera_auto=other),
         dict(plain, urls={"camera": ":8080/stream"}))
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("a camera at another address, a port and path saved for the "
          "button: the button's own address kept (its path alike, it "
          "was dropped: the button then opened the camera's)",
          d["buttons"]["urls"].get("camera") == ":8080/stream"
          and d.get("live_camera") == f"http://{host()}:8080/stream",
          [d.get("buttons"), d.get("live_camera")])
    load(dict(off, camera_auto=other), dict(plain))
    pg.fill("#bu-ui", ":4409/")
    d = save()
    check("...nothing saved: the camera's whole address shown, Reset "
          "grey, nothing saved for it",
          pg.input_value("#bu-cam-url") == other
          and pg.locator("#bu-row-camera .bu-reset").is_disabled()
          and "camera" not in d["buttons"]["urls"]
          and d.get("live_camera") == "", [d.get("buttons"),
                                           d.get("live_camera")])
    # Emptied boxes
    load(dict(off, mmu_ui="MMU", mmu_link={
        "plugin": "happy_hare", "name": "MMU", "typed": "",
        "default": f"http://{host()}:8291/"}, spoolman=True,
        spoolman_default="http://192.168.0.199:7912/",
        spoolman_link="http://192.168.0.199:7912/"),
        dict(plain, urls={"ui": ":4408/"},
             slots=plain["slots"][:2] + [{"kind": "spoolman"}]),
        {"happy_hare": f"http://{host()}:8292/x", "other": "http://10.0.0.9/x"})
    was = pg.input_value("#bu-mmu")
    pg.fill("#bu-ui", "")
    pg.fill("#bu-mmu", "")
    pg.fill("#bu-spoolman", "javascript:alert(1)")
    pg.wait_for_timeout(200)
    href = pg.get_attribute("#bu-row-spoolman .bu-name", "href")
    chip = pg.eval_on_selector("#bt-chips .bt-chip:nth-child(3)",
                               "e => e.tagName")
    check("an address that isn't a web address is no link (the name at "
          "its left, the sample's button)", href is None and chip == "DIV",
          (href, chip))
    pg.fill("#bu-spoolman", "http://100.64.0.7:7912/")
    d = save()
    check("the Web UI's box emptied: the printer's own page; the MMU's "
          "emptied: its default (once saved as the bare address)",
          was == ":8292/x" and d["buttons"]["urls"].get("ui") == "/"
          and d.get("plugin_links") == {"other": "http://10.0.0.9/x"},
          [d.get("buttons"), d.get("plugin_links")])
    pg.unroute(config)
    pg.reload()
    pg.wait_for_timeout(1500)
    check("...with no script error", len(errors) == before, errors[before:])


def test_editor_and_save_checks(pg, errors):
    """The notification editor (Close, Export, its layout on a phone, the
    objects' pop-up) and a save refused over a field on another tab."""
    print("The notification editor, and a save with a field that can't "
          "be saved")
    before = len(errors)
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.click("button[data-tab='stock']")
    pg.wait_for_timeout(500)
    pg.locator("[data-tpl='complete']").first.click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    check("the editor: Close (not Cancel), a plain Export with no menu",
          pg.inner_text("#pr-data-cancel") == "Close"
          and pg.inner_text("#nx-send") == "Export"
          and pg.locator("#nx-menu").count() == 0)
    order = pg.evaluate("""() => ['pr-topicwrap', 'pr-priowrap',
        'pr-cardwrap', 'pr-limitwrap'].map(c => { const r =
        document.querySelector('.' + c).getBoundingClientRect();
        return [Math.round(r.left), Math.round(r.top)]; })""")
    check("...Topic left of Priority, Status card left of At most one "
          "every, each pair on a line",
          order[0][1] == order[1][1] and order[0][0] < order[1][0]
          and order[2][1] == order[3][1] and order[2][0] < order[3][0]
          and order[2][1] > order[0][1], order)
    # Close with nothing changed: at once
    pg.click("#pr-data-cancel")
    pg.wait_for_timeout(300)
    check("Close with nothing changed: closed at once, nothing asked",
          not pg.is_visible("#pr-data") and not pg.is_visible("#pr-reset"))
    # Close with a change: asked first; Keep editing keeps it
    pg.locator("[data-tpl='complete']").first.click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    pg.click("#pr-t-title")
    pg.keyboard.press("End")
    pg.keyboard.type(" changed")
    typed = pg.input_value("#pr-t-title")
    pg.click("#pr-data-cancel")
    pg.wait_for_timeout(300)
    check("Close with a change: Discard all changes to this notification? "
          "A red Discard on the countdown, a green Keep editing",
          pg.is_visible("#pr-reset")
          and "Discard all changes to this notification?"
          in pg.inner_text("#pr-reset-text")
          and pg.inner_text("#pr-reset-yes").startswith("Discard")
          and pg.is_disabled("#pr-reset-yes")
          and pg.inner_text("#pr-reset-no") == "Keep editing",
          pg.inner_text("#pr-reset"))
    pg.click("#pr-reset-no")
    pg.wait_for_timeout(200)
    check("...Keep editing: the editor still open, the change still there",
          pg.is_visible("#pr-data")
          and pg.input_value("#pr-t-title") == typed)
    # Export: downloaded at once
    with pg.expect_download(timeout=8000) as dl:
        pg.click("#nx-send")
    check("Export: the file downloaded at once, no box",
          dl.value.suggested_filename.endswith(".json")
          and not pg.is_visible("#nx-modal"), dl.value.suggested_filename)
    # Discard, after the countdown
    pg.click("#pr-data-cancel")
    pg.wait_for_function(
        "() => !document.getElementById('pr-reset-yes').disabled",
        timeout=9000)
    pg.click("#pr-reset-yes")
    pg.wait_for_timeout(300)
    check("...Discard: closed, the change gone",
          not pg.is_visible("#pr-data"))
    pg.locator("[data-tpl='complete']").first.click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    check("...opened again: the title as it was",
          pg.input_value("#pr-t-title") != typed)
    pg.click("#pr-data-cancel")
    pg.wait_for_timeout(300)
    # A phone (iPhone SE, and 360 wide)
    for width in (375, 360):
        pg.set_viewport_size({"width": width, "height": 800})
        pg.locator("[data-tpl='complete']").first.click()
        pg.wait_for_selector("#pr-data.open")
        pg.wait_for_timeout(1500)
        got = pg.evaluate("""() => { const top = q => Math.round(
            document.querySelector(q).getBoundingClientRect().top);
            const bs = [...document.querySelectorAll('#pr-data .pr-buttons '
            + '> .btn')].filter(b => b.offsetParent).map(b =>
            b.getBoundingClientRect());
            const box = document.querySelector('#pr-data .pr-modal-box');
            return { ed: top('.pr-ed'), prev: top('.pr-prevwrap'),
                img: top('.pr-imgwrap'), topic: top('.pr-topicwrap'),
                prio: top('.pr-priowrap'), card: top('.pr-cardwrap'),
                limit: top('.pr-limitwrap'),
                rows: new Set(bs.map(r => Math.round(r.top))).size,
                n: bs.length, right: Math.round(Math.max(...bs.map(r =>
                r.right))), wide: box.scrollWidth > box.clientWidth,
                side: !!document.querySelector('.pr-data-grid .pr-side')
                .offsetParent, obj: !!document.getElementById(
                'pr-obj-open').offsetParent }; }""")
        check(f"{width} wide: contents, preview, image, Topic | Priority, "
              "Status card | At most one every, in that order",
              got["ed"] < got["prev"] < got["img"] < got["topic"]
              == got["prio"] < got["card"] == got["limit"], got)
        check(f"...Save, Close, Reset and Export on one line, nothing "
              "wider than the screen", got["rows"] == 1 and got["n"] >= 4
              and got["right"] <= width and not got["wide"], got)
        check("...the objects not on the page: a Objects button on "
              "the Contents line", not got["side"] and got["obj"], got)
        pg.click("#pr-obj-open")
        pg.wait_for_timeout(300)
        check("...Objects: a pop-up with if / for each and the objects",
              pg.is_visible("#pr-obj") and pg.is_visible("#pr-obj #pr-jj")
              and pg.is_visible("#pr-obj #pr-pick"))
        was = pg.evaluate("() => document.querySelector("
                          "'#pr-data-text').value")
        pg.locator("#pr-obj [data-j='if']").click()
        pg.wait_for_timeout(300)
        check("...if: put in the contents, the pop-up closed",
              not pg.is_visible("#pr-obj"))
        pg.click("#pr-data-cancel")
        pg.wait_for_timeout(300)
        if pg.is_visible("#pr-reset"):
            pg.wait_for_function(
                "() => !document.getElementById('pr-reset-yes').disabled",
                timeout=9000)
            pg.click("#pr-reset-yes")
            pg.wait_for_timeout(300)
    pg.set_viewport_size({"width": 1280, "height": 900})
    # A number emptied on one tab, Save & Apply pressed on another
    pg.click("button[data-tab='stock']")
    pg.wait_for_timeout(400)
    box = pg.locator("#nt-driver-hot")
    if box.count() and box.is_visible():
        kept = box.input_value()
        box.fill("")
        pg.click("button[data-tab='general']")
        pg.wait_for_timeout(300)
        posts = []
        pg.on("request", lambda r: posts.append(r.url)
              if r.method == "POST" and "/settings" in r.url else None)
        pg.click("#pr-save")
        pg.wait_for_timeout(900)
        check("a number emptied on another tab: Save & Apply saves "
              "nothing", not posts, posts)
        check("...that tab opened, the box outlined in red and focused",
              box.is_visible() and "nt-live-bad" in (
                  box.get_attribute("class") or "")
              and pg.evaluate("() => document.activeElement.id")
              == "nt-driver-hot")
        check("...and said: Not saved", "Not saved"
              in pg.inner_text("#pr-error"), pg.inner_text("#pr-error"))
        box.fill(kept)
    else:
        check("the driver temperature box is there to test with", False)
    check("the editor and the save checks: no script error",
          len(errors) == before, errors[before:])


def open_editor(pg, key):
    """A notification's editor, once its preview is drawn."""
    pg.evaluate("k => document.querySelector(`[data-tpl='${k}']`).click()",
                key)
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_function("() => document.querySelector('#pr-prev .pr-pt')",
                         timeout=15000)
    pg.wait_for_timeout(300)


def close_editor(pg):
    """Closed, its changes discarded if it asks. Whether it asked."""
    pg.click("#pr-data-cancel")
    pg.wait_for_timeout(300)
    asked = pg.is_visible("#pr-reset")
    if asked:
        pg.wait_for_function(
            "() => !document.getElementById('pr-reset-yes').disabled",
            timeout=9000)
        pg.click("#pr-reset-yes")
        pg.wait_for_timeout(300)
    return asked


def test_note_buttons(pg, errors):
    """A notification's own buttons: in the preview's box, each one's
    drop-down under it."""
    print("A notification's own buttons, in its editor")
    before = len(errors)
    mmu = "http://192.168.1.5:8291/"

    def config(u):
        return u.split("?")[0].endswith("/server/pushraker/config")

    def with_hardware(route):
        if route.request.method != "GET":
            return route.continue_()
        r = route.fetch()
        d = r.json()
        res = d.get("result", d)
        res.update(remote_host="192.168.1.5", plugin_links={},
                   printer_url="http://192.168.1.5/")
        res["meta"].update(
            camera_auto="http://192.168.1.5/webcam/", mmu_ui="MMU",
            # (there once the printer's address is known)
            mute_url="http://192.168.1.5/server/pushraker/mute",
            mmu_link={"plugin": "happy_hare", "name": "MMU", "typed": "",
                      "default": mmu})
        res["buttons"] = {"slots": [{"kind": "ui"}, {"kind": "camera"},
                                    {"kind": "auto"}],
                          "fault": {"kind": "error"}, "urls": {},
                          "custom": [{"id": "c1", "name": "Shop cam",
                                      "url": "http://10.0.0.7/cam"}]}
        route.fulfill(response=r, json=d)
    pg.unroute_all()
    pg.route(config, with_hardware)
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.click("button[data-tab='stock']")
    chips = lambda: pg.eval_on_selector_all(  # noqa: E731
        "#pr-prev .nb-chips > *", "els => els.map(e => [e.textContent.trim(),"
        " e.getAttribute('href'), e.target, e.className])")
    names = lambda: [c[0] for c in chips()]  # noqa: E731

    def choose(slot, value):
        # (as a finger or the mouse does: the list pressed first)
        pg.dispatch_event(f"[data-nb='{slot}']", "pointerdown")
        pg.select_option(f"[data-nb='{slot}']", value)
    picked = lambda: pg.eval_on_selector_all(  # noqa: E731
        "#nb-sel select", "els => els.map(e => e.value)")
    for width in (1280, 375, 360):
        pg.set_viewport_size({"width": width, "height": 900})
        for key in ("complete", "error"):
            open_editor(pg, key)
            got = pg.evaluate("""() => {
                const r = q => [...document.querySelectorAll(q)].map(e =>
                    e.getBoundingClientRect());
                const [box] = r('#pr-prev'), chips = r('.nb-chips > *'),
                    sel = r('#nb-sel select'), arrows = r('#nb-under svg'),
                    [lab] = r('#nb-under .pr-lbl'), [img] = r('.pr-imgwrap '
                    + '> .pr-lbl'), [imgs] = r('#pr-imgs');
                const m = document.querySelector('#pr-data .pr-modal-box');
                return { inside: chips.every(c => c.left > box.left
                        && c.right < box.right && c.bottom < box.bottom),
                    under: lab.top - box.bottom, left: lab.left - box.left,
                    off: chips.map((c, i) => [sel[i].left - c.left,
                        sel[i].width - c.width]).flat(),
                    n: [chips.length, sel.length, arrows.length],
                    arrow: arrows[0].left + arrows[0].width / 2
                        - sel[1].left - sel[1].width / 2,
                    level: arrows[0].top > lab.top
                        && arrows[0].bottom < lab.bottom,
                    gap: sel[0].top - lab.bottom, igap: imgs.top - img.bottom,
                    wide: m.scrollWidth - m.clientWidth,
                    size: ['#nb-under', '.pr-imgwrap'].map(q =>
                        getComputedStyle(document.querySelector(q
                        + ' > .pr-lbl, ' + q + ' .pr-lbl')).fontSize) }; }""")
            check(f"{key}, {width} wide: three buttons in the preview's box, "
                  "each drop-down exactly under its own",
                  got["inside"] and got["n"] == [3, 3, 1]
                  and all(abs(x) < 0.05 for x in got["off"]), got)
            check("...Buttons at the left, 3 px under the box, as large as "
                  "Image; the one arrow over the middle drop-down",
                  abs(got["under"] - 3) < 0.05 and abs(got["left"]) < 0.05
                  and got["size"][0] == got["size"][1]
                  and abs(got["arrow"]) <= 0.5 and got["level"], got)
            check("...as far from its drop-downs as Image from its first "
                  "picture; nothing wider than the screen",
                  abs(got["gap"] - got["igap"]) < 0.05
                  and got["wide"] <= 0, got)
            check("...nothing asked on Close", not close_editor(pg))
    pg.set_viewport_size({"width": 1280, "height": 900})
    open_editor(pg, "complete")
    check("the preview's buttons: the default, each opening its address in "
          "a new tab", [c[:3] for c in chips()[:2]] == [
              ["Web UI", "http://192.168.1.5/", "_blank"],
              ["Live Camera", "http://192.168.1.5/webcam/", "_blank"]]
          and "bt-none" in chips()[2][3], chips())
    opts = pg.eval_on_selector_all("#nb-sel select:first-child option",
                                   "els => els.map(e => e.textContent)")
    check("...a drop-down: Default, what this printer has (no Spoolman "
          "here), the custom buttons, None", opts == [
              "Default", "Web UI", "Live Camera", "MFG error page", "MMU",
              "Mute this print", "Shop cam", "None"], opts)
    choose(2, "mmu")
    choose(0, "custom:c1")
    choose(1, "none")
    check("another chosen: the preview's button is that one",
          [c[:2] for c in chips()] == [["Shop cam", "http://10.0.0.7/cam"],
                                       ["", None], ["MMU", mmu]], chips())
    with pg.expect_download(timeout=8000) as dl:
        pg.click("#nx-send")
    with open(dl.value.path(), encoding="utf-8") as f:
        sent = json.load(f)["notification"].get("buttons")
    check("...exported with it, the custom button by name",
          sent == "custom:Shop cam,none,mmu", sent)
    check("...Close asks after such a change", close_editor(pg))
    open_editor(pg, "complete")
    check("...discarded: Default again", picked() == ["", "", ""], picked())
    choose(2, "mmu")
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(300)
    check("...saved in the editor: an unsaved change on the page",
          pg.is_visible("#pr-unsaved"))
    open_editor(pg, "complete")
    check("...opened again: as chosen", picked() == ["", "", "mmu"]
          and names()[2] == "MMU", (picked(), names()))
    # The template wins over the drop-down, in the preview too
    pg.evaluate("""() => { const t = document.getElementById('pr-t-title');
        t.value = '{% set button1 = "SHOP CAM" %}{% set button3 = "none" %}'
            + '{% set button2 = "toaster" %}x';
        t.dispatchEvent(new Event('input', { bubbles: true })); }""")
    pg.wait_for_function("() => document.querySelector('.nb-chips > *')"
                         ".textContent === 'Shop cam'", timeout=9000)
    check("a template that sets buttons: the preview shows its own, the "
          "drop-downs stay", names() == ["Shop cam", "Live Camera", ""]
          and picked() == ["", "", "mmu"], (names(), picked()))
    close_editor(pg)
    # Saved for good, and Reset
    posts = []
    pg.on("request", lambda r: posts.append(r.post_data_json) if
          r.method == "POST" and config(r.url) else None)
    pg.evaluate("document.getElementById('pr-save').click()")
    pg.wait_for_timeout(2500)
    kept = [((p.get("templates") or {}).get("complete") or {}).get("buttons")
            for p in posts]
    check("Save & Apply sends it", ",,mmu" in kept, (kept, pg.inner_text(
        "#pr-error")))
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.click("button[data-tab='stock']")
    open_editor(pg, "complete")
    check("...there after a reload", picked() == ["", "", "mmu"], picked())
    pg.click("#pr-data-reset")
    pg.wait_for_function(
        "() => !document.getElementById('pr-reset-yes').disabled",
        timeout=9000)
    pg.click("#pr-reset-yes")
    pg.wait_for_timeout(500)
    check("Reset: Default again", picked() == ["", "", ""]
          and names()[2] == "", (picked(), names()))
    close_editor(pg)
    # An error notification
    open_editor(pg, "error")
    third = chips()[2]
    check("an error notification: its third button the maker's error page, "
          "not red, and it can be changed", third[0] == "Error page"
          and str(third[1]).startswith("https://")
          and "bt-fault" not in third[3]
          and pg.locator("[data-nb='2']").is_enabled(), third)
    choose(2, "mmu")
    check("...changed", names()[2] == "MMU", names())
    close_editor(pg)
    # Pushraker's own (its text locked)
    pg.click("button[data-tab='general']")
    if pg.locator("[data-tpl='pushraker_error']").count():
        open_editor(pg, "pushraker_error")
        choose(1, "mmu")
        check("Pushraker's own notification: its buttons can be chosen",
              names()[1] == "MMU", names())
        close_editor(pg)
    else:
        check("Pushraker errors has an editor", False)
    # A custom notification, and its custom button deleted
    pg.click("button[data-tab='custom']")
    pg.wait_for_timeout(300)
    pg.click("#nt-add-custom")
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    pg.fill("#pr-cname", "door_open")
    choose(0, "custom:c1")
    pg.wait_for_timeout(800)
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(500)
    row = pg.locator("#nt-crows [data-ctpl]").last
    row.click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    check("a custom notification: chosen, kept, opened again",
          picked() == ["custom:c1", "", ""] and names()[0] == "Shop cam",
          (picked(), names()))
    close_editor(pg)
    pg.click("button[data-tab='buttons']")
    pg.wait_for_timeout(300)
    pg.click("#bu-list [data-del='c1']")
    pg.click("#bu-add")
    pg.fill("#bu-c1-name", "Another")
    pg.fill("#bu-c1-url", "http://10.0.0.9/")
    pg.click("button[data-tab='custom']")
    pg.locator("#nt-crows [data-ctpl]").last.click()
    pg.wait_for_selector("#pr-data.open")
    pg.wait_for_timeout(1500)
    check("its custom button deleted on Buttons/links: Default again, not "
          "the next button added", picked() == ["", "", ""]
          and names()[0] == "Web UI", (picked(), names()))
    close_editor(pg)
    check("a notification's own buttons: no script error",
          len(errors) == before, errors[before:])


def test_small_fixes(pg, errors):
    """From the code review: a destination added and removed, the plugins
    redrawn before their list has come, the destinations' table at 320."""
    print("Small page fixes")
    before = len(errors)
    pg.unroute_all()
    # The plugins' list still on its way: a printer that never answers
    held = []
    pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/extensions"),
             lambda r: held.append(r))
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.evaluate("document.querySelector(\"button[data-tab='plugins']\")"
                ".click()")
    pg.wait_for_timeout(500)
    pg.fill("#px-url", "https://github.com/someone/their-plugin")
    pg.evaluate("document.getElementById('px-add').click()")
    pg.wait_for_timeout(500)
    check("a third-party plugin added before the plugins' list has come: "
          "listed as waiting, no script error", len(errors) == before
          and "someone/their-plugin" in pg.inner_text("#px-list"),
          (errors[before:], pg.inner_text("#px-list")[:200]))
    for r in held:
        try:
            r.continue_()
        except Exception:
            pass        # (its page was reloaded since)
    held.clear()
    pg.unroute_all()
    pg.reload()
    pg.wait_for_timeout(2500)
    clean = not pg.is_visible("#pr-unsaved")
    pg.evaluate("document.getElementById('ds-add-first').click()")
    pg.wait_for_timeout(300)
    pg.select_option("#ds-type", "ntfy")
    pg.wait_for_timeout(300)
    for box in pg.locator("#dp-table input").all():
        box.fill("elsewhere")
    pg.wait_for_timeout(200)
    asked = pg.is_visible("#pr-unsaved")
    # (narrow, with a destination in the table)
    for width in (320, 360):
        pg.set_viewport_size({"width": width, "height": 800})
        for tab, table in (("general", "gd-table"), ("dest", "dp-table")):
            pg.evaluate("t => { const b = [...document.querySelectorAll("
                        "'[data-tab]')].filter(x => x.dataset.tab === t);"
                        " b[b.length - 1].click(); }", tab)
            pg.wait_for_timeout(300)
            got = pg.evaluate("""id => { const t = document.getElementById(
                id); if (!t.offsetParent) return null;
                return [t.getBoundingClientRect().right
                    - t.parentElement.getBoundingClientRect().right,
                    document.documentElement.scrollWidth
                    - innerWidth]; }""", table)
            check(f"#{table} at {width} wide: within the page",
                  got is not None and got[0] <= 0.5 and got[1] <= 0, got)
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.evaluate("document.getElementById('ds-remove').click()")
    pg.wait_for_timeout(400)
    check("a destination added, its topic typed, then removed: nothing "
          "unsaved", clean and asked and not pg.is_visible("#pr-unsaved"),
          (clean, asked))
    check("the small fixes: no script error", len(errors) == before,
          errors[before:])


def test_diagnostics_send(pg, errors):
    """About › Diagnostics: the notification history left out unless
    ticked, and Send to Pushraker team (only where there's somewhere to
    send to): asked first, then the identifier and the way to GitHub."""
    before = len(errors)
    state = {"file": None, "posts": []}

    def diag(route):
        body = json.loads(route.request.post_data or "{}")
        state["posts"].append(body)
        act = body.get("action")
        if act == "file":
            out = {"file": state["file"]}
        elif act == "send":
            # In the background: the file action reports its percent
            state["file"] = dict(state["file"], upload={
                "running": True, "percent": 42, "error": ""})
            out = {"started": True}
        elif act == "send_cancel":
            state["file"] = dict(state["file"], upload={
                "running": False, "percent": 42, "error": ""})
            out = {"cancelled": True}
        elif act == "progress":
            out = {"percent": 100, "stage": "gathering", "running": False}
        else:
            out = {"started": True}
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"result": out}))
    pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/diagnostics"), diag)
    issue = {"version": "0.5.0b2", "printer": "Snapmaker U1",
             "install": "Pushraker 0.5.0b2, on the printer\n"
                        "Printer: Snapmaker U1; harness: snapmaker_u1 1.2; "
                        "connector: Moonraker\nInstalled: FFmpeg 1.2.5"}
    f = {"issue": issue,
         "name": "pushraker-diagnostics-20261223-1200.zip", "size": 3 << 20,
         "path": "/server/files/logs/x.zip", "url": "",
         "until": time.time() + 80000, "code": "", "can_send": False}
    state["file"] = f
    pg.reload()
    pg.wait_for_timeout(2000)
    pg.evaluate("document.querySelector(\"button[data-tab='about']\")"
                ".click()")
    pg.wait_for_timeout(1200)
    check("diagnostics: the notification history isn't ticked, and isn't "
          "among what's always included",
          pg.is_checked("#ab-history") is False
          and "Notification history" not in pg.inner_text(".ab-list"))
    check("...nowhere to send to: no Send button",
          pg.is_visible("#ab-file") and not pg.is_visible("#ab-send")
          and not pg.is_visible("#ab-sent"))
    def download():
        pg.click("#ab-diag")
        pg.wait_for_timeout(600)
        if pg.is_visible("#dg-go"):         # (what to include: as offered)
            pg.click("#dg-go")
        pg.wait_for_timeout(2500)
    download()
    start = [b for b in state["posts"] if b.get("action") == "start"]
    pg.check("#ab-history")
    download()
    start2 = [b for b in state["posts"] if b.get("action") == "start"]
    check("...a download says whether the history is wanted: not by "
          "default, yes when ticked",
          start and start[0].get("history") is False
          and start2[-1].get("history") is True, (start, start2[-1:]))
    state["file"] = dict(f, can_send=True)
    pg.reload()
    pg.wait_for_timeout(2000)
    pg.evaluate("document.querySelector(\"button[data-tab='about']\")"
                ".click()")
    pg.wait_for_timeout(1200)
    shown = pg.is_visible("#ab-send")
    del state["posts"][:]
    pg.click("#ab-send")
    pg.wait_for_timeout(500)
    under = pg.evaluate("""() => { const r = e => document.querySelector(e).getBoundingClientRect();
        return r('#ab-send').top >= r('#ab-file-link').bottom && Math.abs(r('#ab-send').left - r('#ab-file-link').left) < 4; }""")
    check("...Send to Pushraker team is on the line under the file's link",
          under)
    asked = pg.inner_text("#ds-modal")
    POP = """() => { const y = document.querySelector('#ds-send'), n = document.querySelector('#ds-cancel');
        return {yes: y.textContent, off: y.disabled, green: y.classList.contains('btn-keep'),
                no: n.textContent, dark: n.classList.contains('btn-secondary')}; }"""
    pop = pg.evaluate(POP)
    pg.click("#ds-send", force=True)
    pg.wait_for_timeout(300)
    early = [b for b in state["posts"] if b.get("action") == "send"]
    pg.wait_for_timeout(3200)
    ready = pg.evaluate(POP)
    pg.click("#ds-cancel")
    pg.wait_for_timeout(500)
    sends = lambda: [b for b in state["posts"] if b.get("action") == "send"]
    check("somewhere to send to: Send to Pushraker team opens a box with "
          "the two sentences, a green Send that waits 3 seconds (pressed "
          "early: nothing) and a dark Cancel, which sends nothing and "
          "closes it", shown and "Diagnostics and logs are anonymized, but "
          "may still contain identifying information. These files will "
          "never be made public." in asked
          and pop == {"yes": "Send (3)", "off": True, "green": True,
                      "no": "Cancel", "dark": True}
          and not early and ready["yes"] == "Send" and not ready["off"]
          and not sends() and not pg.is_visible("#ds-modal"),
          (asked, pop, ready))
    pg.click("#ab-send")
    pg.wait_for_timeout(3600)
    pg.click("#ds-send")
    pg.wait_for_timeout(1600)
    going = pg.evaluate("""() => ({bar: document.querySelector('#ds-bar').value,
        text: document.querySelector('#ds-pct').textContent,
        send: document.querySelector('#ds-send').hidden,
        cancel: document.querySelector('#ds-cancel').textContent})""")
    check("...Send: the upload's percent in a bar, in the same box, with "
          "Cancel", len(sends()) == 1 and pg.is_visible("#ds-going")
          and going == {"bar": 42, "text": "Uploading 42%", "send": True,
                        "cancel": "Cancel"}, going)
    pg.click("#ds-cancel")
    pg.wait_for_timeout(900)
    check("...Cancel while it uploads: the upload stopped, the box closed",
          [b for b in state["posts"] if b.get("action") == "send_cancel"]
          and not pg.is_visible("#ds-modal"))
    # A send that failed: the reason, Try again
    state["file"] = dict(f, can_send=True)
    pg.click("#ab-send")
    pg.wait_for_timeout(3600)
    pg.click("#ds-send")
    pg.wait_for_timeout(900)
    state["file"] = dict(state["file"], upload={
        "running": False, "percent": 10,
        "error": "Not sent: the relay is full"})
    pg.wait_for_timeout(1200)
    failed = pg.inner_text("#ds-modal")
    check("...a send that failed: why, Try again and Close",
          "the relay is full" in failed and "Try again" in failed
          and pg.inner_text("#ds-cancel") == "Close", failed)
    pg.click("#ds-send")
    pg.wait_for_timeout(900)
    state["file"] = dict(f, can_send=True, code="K7M2QX", upload={
        "running": False, "percent": 100, "error": ""})
    pg.wait_for_timeout(1200)
    done = pg.inner_text("#ds-modal")
    links = pg.evaluate("""() => [...document.querySelectorAll('.ds-id a')].map(a => [a.textContent, a.href])""")
    asked_for = dict(urllib.parse.parse_qsl(
        urllib.parse.urlsplit(links[0][1]).query)) if links else {}
    row = pg.evaluate("""() => { const r = e => document.querySelector(e).getBoundingClientRect();
        const c = r('#ds-code'), b = r('#ds-copy'), g = r('#ds-issue');
        return {gap: Math.round(b.left - c.right), right: g.left > b.right, line: Math.abs(g.top - b.top) < 4}; }""")
    ok_color = pg.evaluate("getComputedStyle(document.querySelector('.ds-ok')).color")
    base = "https://github.com/noon92/pushraker/issues/new?template="
    check("...sent: a green Upload complete with its tick, the "
          "identifier with Copy a little apart from it and Open a GitHub "
          "issue to the right of Copy, which opens the issue form with "
          "the identifier and this install's details filled in",
          "✓ Upload complete" in done and "Sent" not in done
          and ok_color == "rgb(63, 185, 80)"
          and pg.inner_text("#ds-code") == "K7M2QX"
          and pg.is_visible("#ds-copy")
          and len(links) == 1 and links[0][0] == "Open a GitHub issue"
          and links[0][1].startswith(base + "issue.yml&identifier=K7M2QX&")
          and asked_for == dict(issue, template="issue.yml",
                                identifier="K7M2QX")
          and row["gap"] >= 16 and row["right"] and row["line"],
          (done, links, ok_color, row))
    with pg.context.expect_page() as opened:
        pg.click("#ds-issue")
    opened.value.close()
    pg.wait_for_timeout(600)
    check("...opening an issue closes the box; nothing about it is left "
          "by Download diagnostics, and the button opens the box at the "
          "identifier again (no second upload)",
          not pg.is_visible("#ds-modal")
          and "Sent" not in pg.inner_text("#ab-status")
          and pg.is_visible("#ab-send") and len(sends()) == 3, sends())
    pg.click("#ab-send")
    pg.wait_for_timeout(700)
    check("...(again)", pg.is_visible("#ds-done") and len(sends()) == 3)
    pg.click("#ds-cancel")
    pg.unroute(lambda u: u.split("?")[0].endswith("/server/pushraker/diagnostics"))
    check("...with no script error", len(errors) == before, errors[before:])


def test_live_page(p):
    """The camera bridge's page (standalone): a wheel while the camera
    loads, gone at the first picture; no picture, the reason instead."""
    sys.path.insert(0, os.path.join(HERE, "..", "src"))
    from pushraker import livepage
    page_html = livepage.page("Test <printer>")
    video_only = livepage.page("Test <printer>", pictures=False)
    png = bytes.fromhex(
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
        "0000000d4944415478da6364f8cf500f0003860180e2d4b1ad0000000049454e44"
        "ae426082")
    b = browser(p)
    try:
        def run(picture, why):
            pg = b.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))

            def serve(route):
                u = route.request.url
                if u.endswith("/live"):
                    route.fulfill(status=200, content_type="text/html",
                                  body=page_html)
                elif u.endswith("/live.mp4"):
                    route.fulfill(status=404, body="no video")
                elif u.endswith("/live.mjpeg"):
                    if picture == "late":
                        time.sleep(1.5)
                    if picture == "empty":
                        route.fulfill(
                            status=200, body="", content_type="multipart/"
                            "x-mixed-replace; boundary=frame")
                    elif picture:
                        route.fulfill(status=200, content_type="image/png",
                                      body=png)
                    else:
                        route.fulfill(status=503, body="")
                elif u.endswith("/live.why"):
                    route.fulfill(status=200, content_type="text/plain",
                                  body=why)
                else:
                    route.fulfill(status=404, body="")
            pg.route("**/*", serve)
            pg.goto("http://bridge.test/p/x/live", wait_until="commit")
            # (the wheel is looked for itself: seen attached, not counted
            # a moment after something was)
            try:
                pg.wait_for_selector("#wait", state="attached", timeout=1200)
                first = 1
            except Exception:
                first = 0
            pg.wait_for_timeout(6000 if picture == "empty" else 3000)
            out = (first, pg.locator("#wait").count(),
                   pg.locator("p").inner_text() if pg.locator("p").count()
                   else "", errors)
            pg.close()
            return out
        first, after, said, errors = run("late", "")
        check("the camera bridge's page: a wheel while the camera loads, "
              "gone once the picture is there",
              first == 1 and after == 0 and said == "" and not errors,
              (first, after, said, errors))
        first, after, said, errors = run("", "No picture from the camera: "
                                         "LAN Mode Liveview is off")
        check("...no picture: the wheel goes and the reason is said",
              after == 0 and said == "No picture from the camera: "
              "LAN Mode Liveview is off" and not errors, (after, said,
                                                          errors))
        first, after, said, errors = run("empty", "No picture from the "
                                         "camera: this camera needs the "
                                         "FFmpeg plugin")
        check("...pictures that end before the first one (the FFmpeg "
              "plugin missing): the reason within seconds, not after the "
              "long wait", after == 0 and "FFmpeg plugin" in said
              and not errors, (after, said, errors))
        first, after, said, errors = run("", "")
        check("...no reason known: it says there's no picture",
              after == 0 and said == "No picture from the camera"
              and not errors, (after, said, errors))
    finally:
        b.close()


def test_done_at_once(pg, errors):
    """The editor's Done pressed before the preview of the last words."""
    print("The editor: Done right after typing")
    before = len(errors)
    pg.unroute_all()
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.click("button[data-tab='stock']")
    pg.wait_for_timeout(400)
    open_editor(pg, "complete")
    title = pg.input_value("#pr-t-title")
    now = """v => { const t = document.getElementById('pr-t-title');
        t.value = v; t.dispatchEvent(new Event('input', {bubbles: true}));
        document.getElementById('pr-data-ok').click(); }"""
    pg.evaluate(now, title + " {% if %}")
    pg.wait_for_timeout(1500)
    check("a mistake typed and Done pressed at once: the editor stays "
          "open and says why", pg.is_visible("#pr-data")
          and pg.is_visible("#pr-block-pop"))
    pg.evaluate(now.replace(".click(); }", ".click(); document"
                            ".getElementById('pr-data-ok').click(); }"),
                title + " {% if %} ")
    pg.wait_for_timeout(1500)
    check("...pressed twice at once: the same", pg.is_visible("#pr-data")
          and pg.is_visible("#pr-block-pop"))
    pg.evaluate(now, title + " x")
    pg.wait_for_timeout(1500)
    check("...put right and Done pressed at once: closed",
          not pg.is_visible("#pr-data"))
    open_editor(pg, "complete")
    check("...with what was typed last",
          pg.input_value("#pr-t-title") == title + " x")
    close_editor(pg)
    pg.reload()
    pg.wait_for_timeout(2000)
    check("Done at once: no script error", len(errors) == before,
          errors[before:])


def test_odd_name(url, p):
    """The page opened by a name that can't be a remote access hostname
    (http://my_printer/), with none saved."""
    print("The page opened as http://my_printer/")
    port = urllib.parse.urlparse(url).port
    args = ["--no-sandbox", "--host-resolver-rules=MAP my_printer 127.0.0.1"]
    b = None
    for path in (None, *map(shutil.which, ("google-chrome", "chromium",
                                          "chromium-browser"))):
        try:
            b = p.chromium.launch(executable_path=path, args=args)
            break
        except Exception:
            continue
    try:
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        own = {"ip": ""}

        def config(route):
            r = route.fetch(url=route.request.url.replace(
                "my_printer", "127.0.0.1"))
            d = r.json()
            if "result" not in d:
                return route.fulfill(response=r)
            d["result"]["remote_host"] = d["result"]["printer_url"] = ""
            d["result"]["meta"]["own_ip"] = own["ip"]
            route.fulfill(response=r, json=d)
        pg.route(lambda u: u.split("?")[0].endswith("/server/pushraker/config"), config)
        for ip in ("", "192.168.1.20"):
            own["ip"] = ip
            pg.goto(f"http://my_printer:{port}/")
            pg.wait_for_timeout(2500)
            if pg.locator("[data-a=agree]").count():
                pg.click("[data-a=agree]")
                pg.wait_for_timeout(800)
            pg.click("button[data-tab='general']")
            pg.fill("#nt-name", "Odd " + (ip or "one"))
            posts = []
            pg.on("request", lambda r: posts.append(r.url)
                  if r.method == "POST" and "/config" in r.url else None)
            pg.click("#pr-save")
            pg.wait_for_timeout(1500)
            check("its own IP " + (ip or "not known") + ": the box "
                  + ("has it" if ip else "is empty")
                  + ", and another setting can be saved",
                  pg.input_value("#nt-remote-host") == ip and posts,
                  (pg.input_value("#nt-remote-host"), posts,
                   pg.inner_text("#pr-error")))
    finally:
        b.close()


def serve_standalone():
    """Standalone with two printers (stand-in Moonrakers), its address
    printed: this file started with --standalone, by test_two_printers."""
    import asyncio
    import tempfile
    sys.path.insert(0, HERE)
    import codemirror_files
    import test_standalone as S
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker.standalone import host
    codemirror_files.apart(host.extensions.REGISTRY,
                           codemirror_files.github())

    async def run():
        client = TestClient(TestServer(host.Host(tempfile.mkdtemp()).app()))
        await client.start_server()
        for name in ("Alpha", "Beta"):
            m = TestServer(S.FakeMoonraker().app())
            await m.start_server()
            await S.add_printer(client, address=f"127.0.0.1:{m.port}",
                                name=name)
        print(client.make_url("/"), flush=True)
        await asyncio.sleep(3600)
    asyncio.run(run())


def test_two_printers(p):
    """Standalone's page with two printers: leaving one with a field that
    can't be saved, and what is checked before anything is sent."""
    print("Standalone, two printers on one page")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors, posts, asked = [], [], []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))
        pg.on("request", lambda r: (asked.append(r.url), posts.append(
            r.url.split("?")[0]) if r.method == "POST" else None))

        def tab(name):
            pg.evaluate("t => document.querySelector(`button[data-tab='${t}"
                        "']`).click()", name)
            pg.wait_for_timeout(300)

        def to(pid):
            pg.click(f"[data-printer-dot='{pid}']")
            pg.wait_for_timeout(900)

        def here():
            return pg.evaluate("window.PUSHRAKER_PRINTER")

        def held(box):
            """Refused: still here, the box outlined, in view, focused."""
            return pg.is_visible(box) and "bad" in (
                pg.get_attribute(box, "class")) and pg.evaluate(
                    "'#' + document.activeElement.id") == box

        def save_sends():
            posts.clear()
            pg.click("#pr-save")
            pg.wait_for_timeout(900)
            return [u for u in posts if "/preview" not in u]
        pg.goto(url)
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        box = "#nt-report-interval"
        to("alpha")
        # Beta's settings slow to come the first time: typing goes on
        wait = []
        pg.route("**/p/beta/server/pushraker/config*",
                 lambda r: wait.append(r))
        pg.click("[data-printer-dot='beta']")
        pg.wait_for_timeout(300)
        tab("stock")
        pg.fill(box, "45")
        wait[0].continue_()
        pg.unroute_all()
        pg.wait_for_timeout(900)
        there = here()
        to("alpha")
        tab("stock")
        check("typed while another printer's page was loading: kept",
              there == "beta" and pg.input_value(box) == "45",
              (there, pg.input_value(box)))
        for bad in ("", "3"):
            pg.fill(box, bad)
            tab("general")
            to("beta")
            check(f"a number that can't be saved ({bad or 'empty'}): "
                  "another printer doesn't open, the box is shown, "
                  "outlined and focused, and said", here() == "alpha"
                  and held(box) and pg.inner_text("#pr-error")
                  == "Fix what is outlined in red first.",
                  (here(), pg.inner_text("#pr-error")))
        pg.fill(box, "50")
        tab("general")
        name = pg.input_value("#nt-name")
        pg.fill("#nt-name", "")
        to("beta")
        check("...nor with the printer's name empty", here() == "alpha"
              and held("#nt-name"))
        pg.fill("#nt-name", name)
        to("beta")
        check("...put right: the other printer opens, nothing outlined, "
              "nothing said", here() == "beta"
              and not pg.locator(".nt-live-bad").count()
              and not pg.is_visible("#pr-error"))
        # The times Software updates are looked for at: checked here too,
        # by the server's rule
        tab("stock")
        times = "#nt-upd-times"
        kept, said = pg.input_value(times), []
        for t in ("", "9", "25:00", "09:60", "09:00 x", "9:00,21:30",
                  "09:00 21:30", "09:00, 21:00"):
            pg.fill(times, t)
            said.append("nt-live-bad" in pg.get_attribute(times, "class"))
        check("the update times: a wrong one is outlined, a right one "
              "isn't", said == [True] * 5 + [False] * 3, said)
        pg.fill(times, "25:00")
        tab("general")
        sent = save_sends()
        check("...saving with a wrong one: nothing sent, its tab opened, "
              "the box focused", not sent and held(times), sent)
        pg.fill(times, kept)
        # Pushraker's port, with another change waiting
        tab("general")
        pg.fill("#nt-name", "Beta 2")
        for bad in ("", "80"):
            pg.evaluate("v => { const e = document.getElementById('hm-port')"
                        "; e.value = v; e.dispatchEvent(new Event('input',"
                        " {bubbles: true})); }", bad)
            sent = save_sends()
            check(f"the port {bad or 'empty'}: nothing at all is sent, "
                  "its box shown, outlined and focused", not sent
                  and held("#hm-port") and "1024 to 65535"
                  in pg.inner_text("#pr-status"),
                  (sent, pg.inner_text("#pr-status")))
        # (the port as it was)
        pg.evaluate("window.PushrakerHome.reload()")
        pg.wait_for_timeout(800)
        # Two clicks in one moment
        posts.clear()
        pg.evaluate("() => { const b = document.getElementById('pr-save');"
                    " b.click(); b.click(); }")
        pg.wait_for_timeout(2500)
        sent = [u for u in posts if u.endswith("/p/beta/server/pushraker/"
                                               "config")]
        check("Save & Apply clicked twice: saved once", len(sent) == 1, sent)
        pg.click("#pr-run-close")
        pg.wait_for_timeout(800)
        # A plugin change refused (a printer prints): still waiting
        tab("hm-plugins")
        pg.wait_for_timeout(800)

        def refuse(route):
            if route.request.method != "POST":
                return route.continue_()
            route.fulfill(status=400, json={"error": {
                "message": "Not while a printer prints"}})
        pg.route("**/api/plugins*", refuse)
        pg.fill("#hm-px-url", "https://github.com/someone/their-plugin")
        pg.click("#hm-px-add")
        waiting = pg.evaluate("window.PushrakerHome.anyChange()")
        sent = save_sends()
        pg.wait_for_timeout(1500)
        pg.click("#pr-run-close")
        check("a plugin change that was refused stays, to save again",
              waiting and any(u.endswith("/api/plugins") for u in sent)
              and pg.evaluate("window.PushrakerHome.anyChange()")
              and pg.is_visible("#pr-unsaved"), (waiting, sent))
        pg.unroute_all()
        # Removing a printer when what Pushraker added there can't be
        # looked up: said, and never taken for "nothing to take off"
        pg.route("**/api/printers/beta/removal", lambda r: r.fulfill(
            status=500, json={"error": {"message": "no idea"}}))
        pg.evaluate("""() => { window.rmLeft = 'waiting';
            window.PushrakerHome.unhookSteps({id: 'beta', name: 'Beta'})
                .then(v => { window.rmLeft = v; }); }""")
        pg.wait_for_timeout(800)
        said = pg.inner_text("#hm-rm")
        first = pg.evaluate("window.rmLeft")
        shown = pg.is_visible("#hm-rm-retry")
        if shown:
            pg.click("#hm-rm-retry")
            pg.wait_for_timeout(500)
            pg.click("#hm-rm-go", timeout=10000)
            pg.wait_for_timeout(300)
        left = pg.evaluate("window.rmLeft")
        check("removing a printer, the check failed: Cancel, Try again or "
              "Remove anyway, and what may be left is in the report",
              first == "waiting" and shown and "Couldn't check Beta" in said
              and "no idea" in said
              and left == ["whatever Pushraker added"], (first, said, left))
        pg.unroute_all()
        check("an English page asks for no language",
              not [u for u in asked if "lang=" in u])
        # The Tailscale tab with the longest addresses there are
        pg.evaluate("window.PushrakerHome.discard()")
        rows = [{"id": i, "name": n, "ip": ip, "on": True, "port": 80,
                 "route": f"fd7a:115c:a1e0:b1a:0:ffff:c0a8:{h}/128",
                 "via": ip.replace(".", "-") + "-via-65535"}
                for i, n, ip, h in (
                    ("alpha", "Snapmaker U1", "192.168.100.215", "64d7"),
                    ("beta", "Creality Hi", "192.168.0.20", "14"))]
        pg.route("**/api/tailscale*", lambda r: r.fulfill(json={
            "site": 65535, "socket": False, "printers": rows,
            "command_rest": "tailscale set", "advertised": []}))
        pg.reload()
        pg.wait_for_timeout(2500)
        tab("hm-tailscale")
        pg.set_viewport_size({"width": 320, "height": 800})
        pg.wait_for_timeout(400)
        got = pg.evaluate("""() => [document.documentElement.scrollWidth
            - innerWidth, ...[...document.querySelectorAll('.ts-table,"""
                          """ .ts-approve')].map(t =>
            t.getBoundingClientRect().right - t.closest('.tb-panel')
            .getBoundingClientRect().right)]""")
        check("Tailscale at 320 wide: names and routes within the page",
              len(got) == 3 and max(got) <= 0.5, got)
        pg.unroute_all()
        # A page in a language of its own
        pg.set_viewport_size({"width": 1280, "height": 900})
        asked.clear()
        pg.goto(url + "p/alpha/?klingon")
        pg.wait_for_timeout(2500)
        to("beta")
        mine = [u for u in asked if "/api/" in u
                or "/server/pushraker/" in u]
        check("?klingon: every request asks for that language, and the "
              "address keeps it on another printer", len(mine) > 5
              and all("lang=tlh" in u.split("?")[-1] for u in mine)
              and "lang=" not in pg.url and pg.url.endswith(
                  "/p/beta/?klingon"), (pg.url, [
                      u for u in mine if "lang=tlh" not in u][:5]))
        pg.evaluate("document.getElementById('ds-add-first').click()")
        pg.wait_for_timeout(400)
        check("...a new destination's name too", pg.inner_text(
            "#ds-heading") not in ("", "New destination"),
            pg.inner_text("#ds-heading"))
        check("two printers: no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_mac_findings(p):
    """What clicking through standalone with two printers found."""
    print("Standalone, found by clicking through it")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900},
                        timezone_id="Europe/Athens")
        errors = []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))

        def tab(name):
            pg.evaluate("t => document.querySelector(`button[data-tab='${t}"
                        "']`).click()", name)
            pg.wait_for_timeout(400)

        def to(pid):
            pg.click(f"[data-printer-dot='{pid}']")
            pg.wait_for_timeout(1000)

        def save(wait=2000):
            pg.click("#pr-save")
            pg.wait_for_timeout(wait)

        def lines():
            """The console's lines, then closed."""
            got = pg.evaluate("[...document.querySelectorAll('#pr-console "
                              "div')].map(x => [x.className, x.textContent])")
            pg.click("#pr-run-close")
            pg.wait_for_timeout(700)
            if pg.locator("#en-modal.open").count():
                pg.click("#en-no")
            return got
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        pg.reload()
        pg.wait_for_timeout(1500)
        tab("history")
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        got = pg.evaluate("""() => [document.querySelector(
            '#tb-navin .tb-tab.on').dataset.tab, ...[...document
            .querySelectorAll('#tb-navin > .tb-acc')].map(a =>
            a.classList.contains('open'))]""")
        check("opened at History: no script error, Pushraker's section open, "
              "the printers' closed", not errors and got[:2] == [
                  "history", True] and got[-2:] == [False, False],
              (errors, got))
        # A destination with nothing in it but its type
        pg.evaluate("document.getElementById('ds-add-first').click()")
        pg.select_option("#ds-type", "ntfy")
        pg.fill("input[data-chan-of='*system']:visible", "")
        tab("general")
        pg.fill("#gd-table input[data-chan-dest]", "alphas")
        save()
        got = lines()
        # (both printers now: a new destination starts with each one's
        # default notifications; an empty line sets the printers apart)
        check("an unfinished destination: saved as it is, every printer's "
              "line green, and one red line says it isn't finished",
              [t for c, t in got if t and c != "ok"]
              == ["ntfy: not finished, nothing is sent there."]
              and sum(c == "ok" for c, _t in got) >= 3, got)
        check("...and said above the buttons, with the link to it",
              "check configuration" in pg.inner_text("#pr-dest-bad"),
              pg.inner_text("#pr-dest-bad"))
        # The System notifications' topic: filled in with the first
        # printer's, theirs once it is saved
        sent = []
        pg.on("request", lambda r: sent.append((r.url, r.post_data_json))
              if r.method == "POST" and ("/config" in r.url
                                         or "/universal" in r.url) else None)
        pg.click("[data-dest]")
        pg.wait_for_timeout(500)
        theirs = "input[data-chan-of='*system']:visible"
        his = "#dp-table input[data-chan-of='Alpha']"
        first = pg.input_value(theirs)
        pg.fill(his, "alphas2")
        then = pg.input_value(theirs)
        pg.fill(theirs, "x")
        pg.fill(theirs, "alphas")
        pg.fill(his, "alphas")
        pg.wait_for_timeout(200)
        check("System notifications' topic: filled in with the printer's, "
              "and once saved it stays", (first, then,
                                          pg.input_value(theirs))
              == ("alphas", "alphas", "alphas")
              and not pg.is_visible("#pr-unsaved"),
              (first, then, pg.input_value(theirs)))
        pg.fill(theirs, "pushrakers")
        save()
        lines()
        uni = [b for u, b in sent if "/universal" in u]
        check("...one typed: saved as theirs", uni and list(
            uni[-1]["channels"].values()) == ["pushrakers"], uni[-1:])
        pg.click("[data-dest]")
        pg.wait_for_timeout(500)
        was = pg.input_value(theirs)
        pg.fill(theirs, "")
        sent.clear()
        save()
        lines()
        pg.click("[data-dest]")
        pg.wait_for_timeout(500)
        uni = [b for u, b in sent if "/universal" in u]
        check("...emptied: filled in with the printer's again",
              was == "pushrakers" and uni
              and list(uni[-1]["channels"].values()) == ["alphas"]
              and pg.input_value(theirs) == "alphas",
              (was, uni[-1:], pg.input_value(theirs)))
        tab("general")
        # Two printers saved together
        pg.fill("#nt-name", "Alpha 1")
        to("beta")
        pg.fill("#nt-name", "Beta 1")
        save(2600)
        got = [x for x in lines() if x[1]]
        check("two printers saved: each one's last line green", [
            c for c, t in got if "saved and applied" in t] == ["ok", "ok"],
            got)
        to("alpha")
        # A custom notification deleted
        tab("custom")
        pg.evaluate("document.getElementById('nt-add-custom').click()")
        pg.wait_for_timeout(1500)
        low = pg.evaluate("[...document.querySelectorAll('#pr-check,"
                          " #pr-repeat')].map(e => e.offsetHeight)")
        check("the editor's When and Send lists: as high as the others",
              low == [36, 36], low)
        got = pg.evaluate("""() => { const at = i => document
            .getElementById(i); return at('pr-topic').placeholder; }""")
        check("...Topic: the default named is this printer's own",
              "alphas" in got, got)
        pg.fill("#pr-cname", "mine")
        pg.click("#pr-data-ok")
        pg.wait_for_timeout(1000)
        save()
        lines()
        gone = "document.querySelector('#nt-crows .nt-x').click()"

        def one_only(route):
            r = route.fetch()
            d = r.json()
            if "meta" in d.get("result", {}):
                d["result"]["meta"]["custom_max"] = 1
            route.fulfill(response=r, json=d)
        pg.route("**/server/pushraker/config*", one_only)
        pg.reload()
        pg.wait_for_timeout(2500)
        tab("custom")
        add = "#nt-add-custom"
        full = pg.locator(add).count()
        pg.evaluate(gone)
        pg.wait_for_timeout(300)
        check("as many custom notifications as there can be: no Add; one "
              "deleted, before saving: Add", full == 0
              and pg.locator(add).count() == 1, full)
        pg.unroute_all()
        pg.click("[data-cundo]")
        pg.wait_for_timeout(300)
        pg.reload()
        pg.wait_for_timeout(2500)
        tab("custom")
        pg.evaluate(gone)
        pg.wait_for_timeout(300)
        check("deleted: nothing asked, struck out, with Undo",
              not pg.is_visible("#pr-reset")
              and pg.locator(".nt-gone [data-cundo]").count() == 1
              and pg.is_visible("#pr-unsaved"))
        pg.click("[data-cundo]")
        pg.wait_for_timeout(300)
        check("...Undo: as it was, nothing unsaved",
              not pg.locator(".nt-gone").count()
              and not pg.is_visible("#pr-unsaved"))
        pg.evaluate(gone)
        to("beta")
        to("alpha")
        tab("custom")
        check("...still struck out after opening another printer",
              pg.locator(".nt-gone").count() == 1)
        to("beta")
        save(400)
        check("...Save & Apply, from another printer's page: confirmed, "
              "named with its printer", "mine (Alpha 1)"
              in pg.inner_text("#pr-danger"), pg.inner_text("#pr-danger"))
        pg.wait_for_function("!document.getElementById('pr-danger-yes')"
                             ".disabled", timeout=9000)
        pg.click("#pr-danger-yes")
        pg.wait_for_timeout(2000)
        lines()
        to("alpha")
        check("...then gone", not pg.locator("#nt-crows [data-crow]").count())
        # Import into another printer: that printer's notes
        asked = []

        def inspect(route):
            body = route.request.post_data_json or {}
            if body.get("how") != "notification_inspect":
                return route.continue_()
            who = "beta" if "/p/beta/" in route.request.url else "alpha"
            asked.append(who)
            route.fulfill(json={"result": {
                "kind": "stock", "id": "complete", "label": "Print complete",
                "notes": ["not on " + who]}})
        pg.route("**/server/pushraker/backup*", inspect)
        tab("backup")
        pg.set_input_files("#bk-file", {
            "name": "n.json", "mimeType": "application/json",
            "buffer": b'{"pushraker_notification": 1}'})
        pg.wait_for_selector("#nx-modal.open")
        first = pg.inner_text("#nx-in-fit"), pg.inner_text("#nx-yes")
        pg.select_option("#nx-into", "beta")
        pg.wait_for_timeout(500)
        check("Import into: what doesn't fit is the chosen printer's, the "
              "countdown 3 seconds", first == ("not on alpha", "Import (3)")
              and pg.inner_text("#nx-in-fit") == "not on beta"
              and asked == ["alpha", "beta"],
              (first, pg.inner_text("#nx-in-fit"), asked))
        pg.click("#nx-no")
        pg.unroute_all()
        # Not a backup: red
        pg.set_input_files("#bk-file", {
            "name": "x.json", "mimeType": "application/json",
            "buffer": b'{"a": 1}'})
        pg.wait_for_timeout(800)
        check("a file that isn't a backup: said in red", pg.evaluate(
            "getComputedStyle(document.querySelector('#bk-status')).color "
            "=== getComputedStyle(document.querySelector('#pr-error')).color"),
            pg.inner_text("#bk-status"))
        # The day in a backup's name: this browser's
        pg.clock.set_fixed_time("2026-12-24T22:30:00Z")
        pg.evaluate("""() => { document.querySelector('#bk-send').click();
            document.querySelector('[data-bk="download"]').click(); }""")
        pg.wait_for_timeout(300)
        got = pg.inner_text(".pr-modal.open")
        check("a backup's file name after midnight: today's date here",
              "2026-12-25" in got and "2026-12-24" not in got, got[:300])
        pg.reload()
        pg.wait_for_timeout(2000)
        # An address tested, then another: only the last one's answer
        tab("printers")
        held = []
        pg.route("**/api/probe*", lambda r: held.append(r))
        pg.fill("#hm-addr", "10.9.9.9")
        pg.click("#hm-test")
        pg.wait_for_timeout(1300)
        said = pg.inner_text("#hm-addout")
        pg.fill("#hm-addr", "10.9.9.8")
        empty = pg.inner_text("#hm-addout")
        pg.click("#hm-test")
        pg.wait_for_timeout(300)
        held[1].fulfill(json={"found": True, "model": "Snapmaker U1",
                              "harness": "snapmaker_u1"})
        pg.wait_for_timeout(300)
        held[0].fulfill(json={"found": False, "error": "No answer"})
        pg.wait_for_timeout(500)
        check("Test connection: a percentage; another address: the first "
              "one's answer isn't shown", "%" in said and empty == ""
              and pg.inner_text("#hm-addout") == ""
              and pg.input_value("#hm-name") == "Snapmaker U1",
              (said, empty, pg.inner_text("#hm-addout")))
        # Both buttons wait while an address is looked at, and both work
        # after, whichever was pressed and however it ends
        grey = "['hm-test', 'hm-add'].map(i => document.getElementById(i)" \
            ".disabled)"
        seen = []
        for press in ("#hm-test", "#hm-add"):
            held.clear()
            pg.click(press)
            pg.wait_for_timeout(300)
            seen.append(pg.evaluate(grey))
            held[0].fulfill(json={"found": False, "error": "No answer"})
            pg.wait_for_timeout(300)
            seen.append(pg.evaluate(grey))
        held.clear()
        pg.click("#hm-test")
        pg.wait_for_timeout(300)
        pg.fill("#hm-addr", "10.9.9.7")
        seen.append(pg.evaluate(grey))
        held[0].abort()
        check("Test connection and Add printer: greyed together while one "
              "looks, neither after", seen == [
                  [True, True], [False, False]] * 2 + [[False, False]], seen)
        pg.unroute_all()
        # Pushraker not answering
        pg.route("**/api/plugins*", lambda r: r.abort())
        pg.reload()
        pg.wait_for_timeout(1500)
        tab("hm-plugins")
        pg.wait_for_timeout(600)
        check("the plugins can't be read: said in words, no wheel left "
              "turning", pg.inner_text("#hm-px-list")
              == "No answer from Pushraker" and not pg.locator(
                  ".tb-panel[data-panel='hm-plugins'] .pr-loading").count(),
              pg.inner_text("#hm-px-list"))
        pg.unroute_all()
        for width in (375, 360, 320):
            pg.set_viewport_size({"width": width, "height": 800})
            tab("general")
            got = pg.evaluate("""() => { const box = document.getElementById(
                'nt-eta').getBoundingClientRect().right; return [document
                .documentElement.scrollWidth - innerWidth, ...[...document
                .querySelectorAll('#nt-eta-opts .nt-i')].map(i =>
                i.getBoundingClientRect().right - box)]; }""")
            check(f"General at {width} wide: the estimation methods within "
                  "their box", max(got) <= 0, got)
            tab("backup")
            got = pg.evaluate("['hm-own-addr', 'hm-port'].map(i => document"
                              ".getElementById(i).getBoundingClientRect()"
                              ".top)")
            check("...Address and Port on one line", got[0] == got[1], got)
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_mac_cycle3(p):
    """What the checks on the Mac found on 24 Dec, the page's part."""
    print("Standalone: found on the Mac, third round")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors, posts = [], []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))
        pg.on("request", lambda r: posts.append(r.url.split("?")[0])
              if r.method == "POST" and "/preview" not in r.url else None)

        def tab(name):
            pg.evaluate("t => document.querySelector(`button[data-tab='${t}"
                        "']`).click()", name)
            pg.wait_for_timeout(300)

        def to(pid):
            pg.click(f"[data-printer-dot='{pid}']")
            pg.wait_for_timeout(900)

        def save(danger=False):
            pg.click("#pr-save")
            if danger:
                pg.wait_for_function("!document.getElementById("
                                     "'pr-danger-yes').disabled",
                                     timeout=9000)
                pg.click("#pr-danger-yes")
            pg.wait_for_timeout(2500)
            got = pg.evaluate("[...document.querySelectorAll('#pr-console "
                              "div')].map(x => [x.className, x.textContent])")
            pg.click("#pr-run-close")
            pg.wait_for_timeout(700)
            if pg.locator("#en-modal.open").count():
                pg.click("#en-no")
            return [x for x in got if x[1]]

        def add(server):
            pg.click(".ds-add")
            pg.wait_for_timeout(300)
            pg.select_option("#ds-type", "ntfy")
            pg.fill("#nt-server", server)
            pg.wait_for_timeout(300)

        def topics():
            return pg.evaluate("Object.fromEntries([...document"
                               ".querySelectorAll('#dp-table input')].map(i "
                               "=> [i.dataset.chanOf, i.value]))")

        def unsaved():
            return pg.is_visible("#pr-unsaved")
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        add("https://ntfy.example.com")
        none = {"Alpha": "", "Beta": "", "*system": ""}
        seen = topics()
        save()
        pg.reload()
        pg.wait_for_timeout(2000)
        pg.click("[data-dest]")
        pg.wait_for_timeout(1500)
        check("a new ntfy destination, no topic typed: none anywhere, "
              "saved or not, and it is said", seen == none
              and topics() == none and "check configuration"
              in pg.inner_text("#pr-dest-bad"), (seen, topics()))
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "old" + who)
        save()
        pg.click("[data-dest]")
        pg.wait_for_timeout(1200)
        had = topics()
        pg.click("#ds-remove")
        pg.wait_for_timeout(300)
        save(danger=True)
        pg.wait_for_timeout(800)
        add("https://ntfy2.example.com")
        check("a destination removed and saved, a new one added on the same "
              "page: no printer's old topic in it", had["Beta"] == "oldBeta"
              and topics() == none, (had, topics()))
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "testtopic")
        got = save()
        pg.wait_for_timeout(800)
        check("...saved: nothing says it is disabled for one of them",
              not pg.is_visible("#pr-dest-bad"),
              pg.inner_text("#pr-dest-bad"))
        # The Channel boxes on the smallest phone
        pg.set_viewport_size({"width": 320, "height": 700})
        tab("general")
        cut = pg.evaluate("[...document.querySelectorAll('#gd-table input')]"
                          ".map(i => i.scrollWidth - i.clientWidth)")
        check("320 px: the whole of \"testtopic\" in its box",
              cut and max(cut) <= 0, cut)
        pg.set_viewport_size({"width": 1280, "height": 900})
        # Pushraker's own address
        tab("general")
        pg.fill("#nt-name", "Alpha 1")
        for wrong in ("bad addr!", "a_b", "1.2.3.4:80"):
            pg.evaluate("v => { const e = document.getElementById("
                        "'hm-own-addr'); e.value = v; e.dispatchEvent(new "
                        "Event('input', {bubbles: true})); }", wrong)
            tab("general")
            posts.clear()
            pg.click("#pr-save")
            pg.wait_for_timeout(600)
            check(f"Pushraker's address {wrong!r}: nothing is sent, its box "
                  "shown, outlined and focused", not posts
                  and pg.is_visible("#hm-own-addr") and "bad"
                  in pg.get_attribute("#hm-own-addr", "class")
                  and pg.evaluate("document.activeElement.id")
                  == "hm-own-addr", posts)
        for right in ("192.168.1.20", "fd00::1", "[fd00::1]", "my-host.lan"):
            pg.fill("#hm-own-addr", right)
            check(f"...{right}: taken", "bad" not in (
                pg.get_attribute("#hm-own-addr", "class")))
        pg.fill("#hm-own-addr", "")
        tab("general")
        pg.fill("#nt-name", "Alpha")
        check("(nothing unsaved)", not unsaved())
        # An emptied number
        tab("stock")
        box = "#nt-report-interval"
        was = pg.input_value(box)
        pg.fill(box, "")
        check("a number emptied: Unsaved changes", unsaved())
        pg.click("#pr-close")
        pg.wait_for_function("!document.getElementById('pr-discard-yes')"
                             ".disabled", timeout=9000)
        pg.click("#pr-discard-yes")
        pg.wait_for_timeout(500)
        check("...discarded: as it was, no outline", not unsaved()
              and pg.input_value(box) == was
              and not pg.locator(".nt-live-bad").count())
        # An edited notification, saved; another printer and back
        pg.evaluate("""() => { document.querySelector(
            '[data-tpl="complete"]').click(); }""")
        pg.wait_for_timeout(1500)
        pg.fill("#pr-t-title", "Mine")
        pg.click("#pr-data-ok")
        pg.wait_for_timeout(1200)
        save()
        to("beta")
        to("alpha")
        tab("stock")
        got = pg.evaluate("[...document.querySelectorAll('tr.nt-chg')]"
                          ".map(x => x.dataset.row)")
        check("an edited notification saved, another printer opened and "
              "back: not marked as changed", not got and not unsaved(), got)
        # Import over a notification; what it said goes with the change
        pg.route("**/server/pushraker/backup*", lambda r: r.fulfill(json={
            "result": {"kind": "stock", "id": "complete",
                       "label": "Print complete", "notes": []}
            if (r.request.post_data_json or {}).get("how")
            == "notification_inspect" else {
                "kind": "stock", "id": "complete", "options": {},
                "row": {"enabled": True, "priority": "high", "email": False},
                "template": {"title": "From a file"}}}))
        tab("backup")
        pg.set_input_files("#bk-file", {
            "name": "n.json", "mimeType": "application/json",
            "buffer": b'{"pushraker_notification": 1}'})
        pg.wait_for_selector("#nx-modal.open")
        title = pg.inner_text("#nx-title")
        pg.wait_for_function("!document.getElementById('nx-yes').disabled",
                             timeout=9000)
        pg.click("#nx-yes")
        pg.wait_for_timeout(900)
        said = pg.inner_text("#bk-status")
        pg.unroute_all()
        pg.click("#pr-close")
        pg.wait_for_function("!document.getElementById('pr-discard-yes')"
                             ".disabled", timeout=9000)
        pg.click("#pr-discard-yes")
        pg.wait_for_timeout(500)
        check("Import over a notification: a warning in the title; "
              "\"Imported on this page\" goes when it is discarded",
              title.startswith("\u26a0") and "Save & Apply" in said
              and pg.inner_text("#bk-status") == "",
              (title, said, pg.inner_text("#bk-status")))
        # Only another printer's change
        tab("general")
        pg.fill("#nt-name", "Alpha 2")
        to("beta")
        got = save()
        check("only another printer's change saved: its lines name it",
              got and all("Alpha 2" in t for _c, t in got), got)
        tab("hm-plugins")
        pg.wait_for_timeout(800)
        pg.route("**/api/plugins*", lambda r: r.fulfill(json={"result": {
            "lines": ["Downloading it", "Installed it 1.2"]}, "lines": [
                "Downloading it", "Installed it 1.2"]})
            if r.request.method == "POST" else r.continue_())
        pg.fill("#hm-px-url", "https://github.com/someone/their-plugin")
        pg.click("#hm-px-add")
        got = save()
        pg.unroute_all()
        check("a plugin installed: the line that says so is green", [
            c for c, t in got if t.endswith("Installed it 1.2")] == ["ok"]
            and [c for c, t in got if t.endswith("Downloading it")] == [""],
            got)
        cls = pg.get_attribute("#rs-no", "class")
        check("Reset's Cancel: green, as Restore's", "btn-keep" in cls, cls)
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_two_pages(p):
    """The same settings open in two browsers: what one adds isn't
    deleted by the other's save (its page never had it)."""
    print("Two pages of the same install")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        errors = []

        def ask(pg, pid, body=None):
            return pg.evaluate("""([pid, body]) => fetch(
                `/p/${pid}/server/pushraker/config`, body ? {method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(body)} : {}).then(r => r.json())
                .then(d => d.result)""", [pid, body])

        def opened():
            pg = b.new_context(viewport={"width": 1280, "height": 900}
                               ).new_page()
            pg.on("pageerror", lambda e: errors.append(
                (e.stack or str(e))[:400]))
            pg.goto(url + "p/alpha/")
            pg.wait_for_timeout(2500)
            if pg.locator("[data-a=agree]").count():
                pg.click("[data-a=agree]")
                pg.wait_for_timeout(600)
            return pg

        def save(pg):
            pg.click("#pr-save")
            pg.wait_for_selector("#pr-run-close:not([disabled])")
            pg.wait_for_timeout(1500)
            close(pg)

        def close(pg):
            pg.click("#pr-run-close")
            pg.wait_for_timeout(600)
            no = pg.locator("#en-modal button", has_text="Continue without "
                            "enabling")
            if no.count() and no.first.is_visible():
                no.first.click()

        def add(pg, name):
            pg.evaluate("document.getElementById('ds-add-first').click()")
            pg.wait_for_timeout(300)
            pg.select_option("#ds-type", "ntfy")
            pg.fill("#ds-name", name)
            pg.fill("#nt-server", "https://ntfy.example.com")
            pg.wait_for_timeout(200)

        def names(pg, pid="alpha"):
            return sorted(d["name"] for d in ask(pg, pid)["destinations"])
        one, two = opened(), opened()
        add(two, "Phone")
        save(two)
        got = ask(two, "alpha")
        did = got["destinations"][0]["id"]
        custom = dict(got["meta"]["custom_default"], name="made", when="1",
                      title="T", to=[did])
        ask(two, "alpha", {"custom": [custom], "dest_channels": {
            did: "phone-topic"}, "rows": {"started": {"to": [did]}}})
        # The first page, from before all that, with a change of its own
        # and a destination of its own
        add(one, "Tablet")
        one.evaluate("""() => { const e = document.getElementById(
            'nt-name'); e.value = 'Alpha 2'; e.dispatchEvent(
            new Event('input', {bubbles: true})); }""")
        save(one)
        got = ask(one, "alpha")
        check("the other page's destination and custom notification are "
              "still there, and this page's changes are saved",
              names(one) == ["Phone", "Tablet"] and got["name"] == "Alpha 2"
              and [c["name"] for c in got["custom"]] == ["made"],
              (names(one), got["name"], got["custom"]))
        check("...with what goes to it",
              got["dest_channels"].get(did) == "phone-topic"
              and did in got["rows"]["started"]["to"]
              and did in got["custom"][0]["to"], got["dest_channels"])
        check("...and on this page now", one.locator(
            "#ds-body", has_text="Phone").count() == 1)
        # Removed here, now that it's on the page: gone
        one.evaluate("[...document.querySelectorAll('#ds-body *')].find("
                     "e => e.textContent.trim() === 'Phone').click()")
        one.wait_for_timeout(400)
        one.click("#ds-remove")
        one.click("#pr-save")
        one.click("#pr-danger-yes")        # (waits for the countdown)
        one.wait_for_selector("#pr-run-close:not([disabled])")
        one.wait_for_timeout(1500)
        check("removed on a page that has it: gone",
              names(one) == ["Tablet"], names(one))
        close(one)
        # The second browser still shows it
        add(two, "Watch")
        save(two)
        check("...and stays gone when a page that still shows it saves",
              names(two) == ["Tablet", "Watch"] and two.locator(
                  "#ds-body", has_text="Phone").count() == 0, names(two))
        # Another printer's page, opened after the other browser added one
        one.wait_for_timeout(300)
        one.click("[data-printer-dot='beta']")
        one.wait_for_timeout(1200)
        one.evaluate("""() => { const e = document.getElementById(
            'nt-name'); e.value = 'Beta 2'; e.dispatchEvent(
            new Event('input', {bubbles: true})); }""")
        save(one)
        check("added while this page was open, then another printer opened "
              "and saved: still there",
              "Watch" in names(one, "beta")
              and ask(one, "beta")["name"] == "Beta 2", names(one, "beta"))
        # What was changed on the other page and not on this one
        two.goto(url + "p/alpha/")
        two.wait_for_timeout(2000)
        one.goto(url + "p/alpha/")
        one.wait_for_timeout(2000)

        def put(pg, box, value):
            pg.evaluate("""([b, v]) => { const e = document.getElementById(b);
                e.value = v; e.dispatchEvent(new Event('input',
                {bubbles: true})); }""", [box, value])
        put(one, "nt-name", "Renamed")
        save(one)
        put(two, "nt-report-interval", "45")
        save(two)
        got = ask(two, "alpha")
        check("a printer renamed on one page, another setting saved on the "
              "other: both stay", (got["name"], got["report_interval"])
              == ("Renamed", 45), (got["name"], got["report_interval"]))
        check("...and the page shows the new name",
              two.input_value("#nt-name") == "Renamed")
        # A destination added on one page, on the other after its save: as
        # it is for the other printer too
        two.evaluate("document.querySelector('[data-dest]').click()")
        two.wait_for_timeout(1200)
        ask(one, "alpha", {"destinations": [
            {k: d[k] for k in ("id", "type", "name", "enabled", "server",
                               "topic")} for d in got["destinations"]] + [
            {"id": "zz9", "type": "ntfy", "name": "Later", "enabled": True,
             "server": "https://ntfy.example.com"}]})
        ask(one, "beta", {"rows": {"started": {"to": ["zz9"]}}})
        put(two, "nt-report-interval", "50")
        save(two)
        two.evaluate("[...document.querySelectorAll('#ds-body *')].find("
                     "e => e.textContent.trim() === 'Later').click()")
        two.wait_for_timeout(1500)
        shown = two.evaluate("[...document.querySelectorAll('#dp-table tr')]"
                             ".find(r => r.textContent.includes('Beta'))"
                             ".querySelector('.st-btn').textContent")
        check("a destination added on another page: how many of the other "
              "printer's notifications go there", shown.startswith("1 of"),
              shown)
        check("two pages: no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_mac_cycle4(p):
    """What the fourth round on the Mac found, the page's part."""
    print("Standalone: found on the Mac, fourth round")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))

        def ask(path, body=None):
            return pg.evaluate("""([path, body]) => fetch(path, body ? {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify(body)} : {}).then(r => r.json())
                .then(d => d.result)""", ["/p/alpha/server/pushraker/" + path,
                                          body])

        def tab(name):
            pg.evaluate("t => document.querySelector(`button[data-tab='${t}"
                        "']`).click()", name)
            pg.wait_for_timeout(300)

        def save():
            pg.click("#pr-save")
            pg.wait_for_timeout(2500)
            pg.click("#pr-run-close")
            pg.wait_for_timeout(700)
            if pg.locator("#en-modal.open").count():
                pg.click("#en-no")

        def ui():
            s = ask("config")
            return ((s["buttons"].get("urls") or {}).get("ui"),
                    s["printer_url"])

        def outlined():
            return pg.evaluate("[...document.querySelectorAll('#dp-table "
                               "input.nt-live-bad')].map(i => i.dataset"
                               ".chanOf)")
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        # A save that doesn't touch Buttons/links
        pg.fill("#nt-remote-host", "192.168.7.7")
        pg.fill("#nt-name", "Alpha 1")
        save()
        first = ui()
        pg.fill("#nt-name", "Alpha")
        save()
        check("saving something else: the Web UI's default address isn't "
              "written as one that was chosen", first[0] is None
              and ui()[0] is None and "192.168.7.7" in first[1],
              (first, ui()))
        tab("buttons")
        shown = pg.input_value("#bu-ui")
        pg.fill("#bu-ui", ":8123/x")
        save()
        check("...one typed is, and is used", ui() == (
            ":8123/x", "http://192.168.7.7:8123/x"), ui())
        pg.reload()
        pg.wait_for_timeout(2000)
        tab("buttons")
        check("...and is there after a reload",
              pg.input_value("#bu-ui") == ":8123/x")
        pg.click("[data-reset='ui']")
        save()
        check("...its default again: nothing chosen is left",
              ui()[0] is None and ":8123" not in ui()[1]
              and pg.input_value("#bu-ui") == shown, (ui(), shown))
        # Two printers and the System notifications without a topic
        pg.click(".ds-add")
        pg.wait_for_timeout(300)
        pg.select_option("#ds-type", "ntfy")
        pg.fill("#nt-server", "https://ntfy.example.com")
        for i in range(2):
            pg.locator("#dp-table .st-btn").nth(i).click()
            pg.locator("text=Add to all").locator("visible=true").first\
                .click()
            pg.keyboard.press("Escape")
            pg.wait_for_timeout(200)
        save()
        pg.click("[data-dest]")
        pg.wait_for_timeout(1200)
        got = outlined()
        check("no topic for either printer: both are outlined",
              {"Alpha", "Beta"} <= set(got), got)
        pg.fill("#dp-table input[data-chan-of='Beta']", "topicb")
        save()
        pg.goto(url + "p/beta/")
        pg.wait_for_timeout(2500)
        pg.click("[data-dest]")
        pg.wait_for_timeout(1200)
        got = outlined()
        check("...one of them, seen from the other printer's page after a "
              "reload: outlined, the other not", "Alpha" in got
              and "Beta" not in got, got)
        pg.fill("#dp-table input[data-chan-of='Alpha']", "topica")
        check("...typed: its outline goes", "Alpha" not in outlined())
        save()
        # A notification exported and imported as it is
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        pg.evaluate("""() => { document.querySelector(
            '[data-tpl="complete"]').click(); }""")
        pg.wait_for_timeout(1500)
        # (below the window's edge: scrolling to it, the mouse can miss)
        with pg.expect_download() as d:
            pg.evaluate("document.getElementById('nx-send').click()")
        with open(d.value.path(), "rb") as f:
            file = f.read()
        pg.evaluate("document.getElementById('pr-data-cancel').click()")
        pg.wait_for_timeout(500)
        tab("backup")
        pg.set_input_files("#bk-file", {
            "name": "n.json", "mimeType": "application/json",
            "buffer": file})
        pg.wait_for_selector("#nx-modal.open")
        pg.wait_for_function("!document.getElementById('nx-yes').disabled",
                             timeout=9000)
        pg.click("#nx-yes")
        pg.wait_for_timeout(900)
        said = pg.inner_text("#bk-status")
        check("the same notification imported over itself: nothing to save, "
              "and it says so", not pg.is_visible("#pr-unsaved")
              and "The same" in said and "Save & Apply" not in said, said)
        tab("general")
        pg.fill("#nt-name", "Alpha 3")
        check("...gone with the next change",
              pg.evaluate("document.getElementById('bk-status').textContent")
              == "")
        pg.fill("#nt-name", "Alpha")
        # Restore: what worked is green, as every other result
        with open(os.path.join(HERE, "..", "src", "pushraker", "web",
                               "index.html"), encoding="utf-8") as f:
            page = f.read()
        body = page[page.index("function showConsole(lines) {"):]
        body = body[:body.index("\n    }\n") + 7]
        got = pg.evaluate("""body => { const box = document.createElement(
            'div'), el = () => box, esc = x => x;
            new Function('el', 'esc', body + ';showConsole(["✓ Restored", '
                + '"++ Saved", "!! No", "Restoring",'
                + '"\u26a0\ufe0f Failed"])')(el, esc);
            return [...box.children].map(x => x.className); }""", body)
        check("Restore's \"✓\" lines are green in the console",
              got == ["ok", "ok", "err", "", "err"], got)
        # A wrong number of notifications kept: why, once
        tab("history")
        if not pg.is_visible("#hk-keep"):
            tab("backup")
        pg.fill("#hk-keep", "x")
        pg.click("#pr-save")
        pg.wait_for_timeout(500)
        why = pg.inner_text(".hi-top ~ .nt-live-msg")
        ring = pg.evaluate("""() => { const e = document.getElementById(
            'hk-keep'); e.focus(); const s = getComputedStyle(e),
            x = document.createElement('i'); x.style.color = 'var(--error)';
            document.body.append(x); const c = getComputedStyle(x).color;
            x.remove(); return [s.outlineStyle, s.outlineColor === c]; }""")
        check("...outlined in red with the focus in it too",
              ring == ["solid", True], ring)
        check("a wrong number of notifications kept: said once", why
              and pg.inner_text("#pr-error") and pg.inner_text("#pr-error")
              != why, (why, pg.inner_text("#pr-error")))
        pg.fill("#hk-keep", "27")
        check("...put right: no longer said",
              not pg.is_visible("#pr-error"))
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_language_texts(p):
    """A page opened in another language than Pushraker's: the default
    texts in it, and nothing of it stored but what is typed."""
    print("Standalone: the notifications' texts, a page in Klingon")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 1400})
        errors = []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))

        def stored():
            return pg.evaluate("""() => fetch(
                '/p/alpha/server/pushraker/config').then(r => r.json())
                .then(d => [d.result.templates, d.result.name])""")

        def save():
            pg.evaluate("document.getElementById('pr-save').click()")
            pg.wait_for_timeout(2500)
            pg.click("#pr-run-close")
            pg.wait_for_timeout(700)

        def edit():
            # (once its preview is drawn: under its placeholder for longer
            # than a fixed wait on a busy computer)
            open_editor(pg, "complete")
        pg.goto(url + "p/alpha/?klingon")
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        edit()
        title = pg.input_value("#pr-t-title")
        seen = pg.inner_text("#pr-data")
        check("the editor: the default title in the page's language, and "
              "the preview's too", "rInta'" in title
              and "\u2705 Printer: rInta'" in seen, (title, seen[:300]))
        pg.evaluate("document.getElementById('pr-data-cancel').click()")
        pg.wait_for_timeout(500)
        pg.fill("#nt-name", "Alpha 9")
        save()
        got = stored()
        check("another setting saved: no text stored",
              got == [{}, "Alpha 9"], got)
        edit()
        pg.fill("#pr-t-title", "Mine {{ job.file }}")
        pg.evaluate("document.getElementById('pr-data-ok').click()")
        pg.wait_for_timeout(1200)
        save()
        got = stored()[0]
        check("one title edited and saved: that, as typed, and nothing else",
              {k: v for k, v in got.get("complete", {}).items()
               if k != "title_language"} == {"title": "Mine {{ job.file }}"}
              and list(got) == ["complete"], got)
        # What is sent for an edited one: the edit, not the default texts
        # the page was opened with (another default since an update)
        sent = []
        pg.on("request", lambda r: sent.append(r.post_data_json)
              if r.method == "POST" and "/pushraker/config" in r.url
              else None)
        pg.fill("#nt-name", "Alpha 8")
        save()
        tpl = ((sent or [{}])[-1].get("templates") or {}).get("complete") or {}
        check("the next save sends the title, and nothing for what is at its "
              "default", {k for k, v in tpl.items() if v is not None}
              <= {"title", "title_language"} and tpl.get("title")
              == "Mine {{ job.file }}" and "contents" in tpl, tpl)
        # To another printer's page and back, something unsaved here
        pg.fill("#nt-name", "Alpha 7")
        for who in ("beta", "alpha"):
            pg.click(f"[data-printer-dot='{who}']")
            pg.wait_for_timeout(2500)
        edit()
        text = pg.evaluate("""() => (document.querySelector(
            '#pr-data .cm-content') || {}).innerText
            || document.getElementById('pr-data-text').value""")
        check("the editor after another printer's page: the title edited, "
              "the message the default",
              pg.input_value("#pr-t-title") == "Mine {{ job.file }}"
              and "{{" in text, (pg.input_value("#pr-t-title"), text[:80]))
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_added_on_page(p):
    """Two new printers, one Save & Apply: a destination added on the page
    goes where it was ticked, on both; and what one printer's save stored
    is what the page goes by next, the other's having failed."""
    print("Standalone: a new destination, two printers, one save")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--standalone"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))

        def config(pid):
            return pg.evaluate("""pid => fetch(
                `/p/${pid}/server/pushraker/config`).then(r => r.json())
                .then(d => d.result)""", pid)

        def tick(row):
            pg.evaluate("r => document.querySelector(`tr[data-row='${r}'] "
                        "td[data-st] input[type=checkbox]`).click()", row)
            pg.wait_for_timeout(150)

        def save(danger=False):
            pg.click("#pr-save")
            if danger:
                pg.click("#pr-danger-yes")
            pg.wait_for_timeout(3500)
            text = pg.inner_text("#pr-console")
            pg.click("#pr-run-close")
            pg.wait_for_timeout(700)
            if pg.locator("#en-modal.open").count():
                pg.click("#en-no")
            return text

        def goes(pid, did):
            # (those the page has: not of hardware the printer lacks)
            c = config(pid)
            return sorted(m["id"] for m in c["meta"]["rows"]
                          if did in c["rows"][m["id"]]["to"]
                          and not m["hidden"]
                          and not m["id"].startswith("pushraker"))
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1000)
        pg.click(".ds-add")
        pg.wait_for_timeout(300)
        pg.select_option("#ds-type", "ntfy")
        pg.fill("#ds-name", "Phone")
        pg.fill("#nt-server", "https://ntfy.example.com")
        pg.wait_for_timeout(300)
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "topic")
        # (a new destination starts with the notifications that are on by
        # default, on both: cleared here, to tick one by hand)
        for n in range(2):
            pg.locator("#dp-table td[data-dp-printer] .st-btn").nth(n).click()
            pg.locator("#dp-table .st-menu .mn-i").nth(1).click()
            pg.wait_for_timeout(150)
        tick("complete")
        tick("pushraker_update")
        pg.click("[data-printer-dot='beta']")
        pg.wait_for_timeout(1200)
        tick("complete")
        said = save()
        did = config("alpha")["destinations"][0]["id"]
        got = goes("alpha", did), goes("beta", did)
        check("ticked for Print complete on both, saved once: that, and "
              "nothing else, on both", got == (["complete"], ["complete"]),
              (got, said))
        rows = config("alpha")["rows"]
        check("...unticked for Pushraker updates: stays off, the other "
              "System notifications on",
              did not in rows["pushraker_update"]["to"]
              and did in rows["pushraker_error"]["to"],
              {k: r["to"] for k, r in rows.items() if "pushraker" in k})
        # The open printer's save fails, the other's stores a destination
        pg.evaluate("document.querySelector('.ds-add').click()")
        pg.wait_for_timeout(300)
        pg.select_option("#ds-type", "ntfy")
        pg.fill("#ds-name", "Later")
        pg.fill("#nt-server", "https://ntfy.example.com")
        pg.fill("#dp-table input[data-chan-of='Alpha']", "later")
        pg.wait_for_timeout(200)
        mine = "**/p/beta/server/pushraker/config"
        pg.route(mine, lambda r: r.fulfill(status=500, json={
            "error": {"message": "no answer"}})
            if r.request.method == "POST" else r.continue_())
        said = save()
        there = [d["name"] for d in config("alpha")["destinations"]]
        pg.unroute_all()
        pg.click("#ds-remove")
        pg.wait_for_timeout(300)
        save(danger=True)
        after = [d["name"] for d in config("alpha")["destinations"]]
        check("stored with one printer, the open one's save having failed, "
              "then removed: gone", "no answer" in said
              and there == ["Phone", "Later"] and after == ["Phone"],
              (said, there, after))
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.kill()


def test_picture_light(url, p, shots=""):
    """Turn on light for pictures: beside Default camera, on General."""
    print("Turn on light for pictures")
    b = browser(p)
    try:
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))
        hide, sent = [False], []

        def config(route):
            r = route.fetch()
            d = r.json()
            v = d.get("result") or {}
            if route.request.method == "POST":
                sent.append(route.request.post_data_json)
            if hide[0] and "meta" in v:
                v["meta"]["picture_light"] = False
            route.fulfill(response=r, json=d)
        pg.route(lambda u: u.split("?")[0].endswith(
            "/server/pushraker/config"), config)

        def boxes(*ids):
            return [pg.evaluate("""id => { const r = document
                .getElementById(id).getBoundingClientRect();
                return [r.left, r.top, r.height, r.width]
                    .map(Math.round); }""", i) for i in ids]

        def opened():
            pg.goto(url)
            pg.wait_for_timeout(2500)
            agree = pg.locator("div[role=dialog] button", has_text="Agree")
            if agree.count() and agree.first.is_visible():
                agree.first.click()
                pg.wait_for_timeout(1500)

        def save():
            pg.click("#pr-save")
            pg.wait_for_function("!document.querySelector('#pr-run-close')"
                                 ".disabled")
            pg.click("#pr-run-close")
            pg.wait_for_timeout(300)
        opened()
        name, console, cam, light, tz = boxes(
            "nt-name", "nt-console", "nt-camera", "nt-light", "nt-tz")
        check("Reports to Klipper console where the camera was, the camera "
              "on the next line, the light to its right",
              console[1] == name[1] and console[0] > name[0]
              and cam[0] == name[0] and cam[1] > name[1]
              and light[1] == cam[1] and light[0] == console[0]
              and tz[1] > cam[1], (name, console, cam, light, tz))
        check("...the same height and width", light[2:] == cam[2:],
              (light, cam))
        check("No to start with; Yes and No", pg.input_value("#nt-light")
              == "no" and pg.locator("#nt-light option").all_inner_texts()
              == ["Yes", "No"])
        if shots:
            pg.screenshot(path=shots + "-desktop.png")
        pg.set_viewport_size({"width": 375, "height": 900})
        pg.wait_for_timeout(300)
        at = boxes("nt-console", "nt-camera", "nt-light", "nt-tz")
        check("on a phone, one under the other in that order",
              [x[1] for x in at] == sorted({x[1] for x in at})
              and len({x[0] for x in at}) == 1, at)
        if shots:
            pg.screenshot(path=shots + "-phone.png")
        pg.set_viewport_size({"width": 1280, "height": 900})
        pg.select_option("#nt-light", "yes")
        pg.wait_for_timeout(200)
        waits = pg.is_visible("#pr-unsaved")
        save()
        opened()
        check("Yes: unsaved, saved, and there after a reload", waits
              and sent and sent[-1].get("picture_light") is True
              and pg.input_value("#nt-light") == "yes", (waits, sent[-1:]))
        pg.select_option("#nt-light", "no")
        save()
        hide[0] = True
        opened()
        check("a printer without a light: not shown",
              not pg.is_visible("#nt-light")
              and boxes("nt-camera")[0][1] == boxes("nt-tz")[0][1])
        check("no script error", not errors, errors)
    finally:
        b.close()


def must_run():
    """In CI (Python 3.10+, where Playwright is installed) a skip is a
    failure: the page would go untested without anyone noticing."""
    if os.environ.get("CI") and sys.version_info >= (3, 10):
        print("FAIL  skipped in CI")
        sys.exit(1)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        must_run()
        return
    port = free_port()
    srv = subprocess.Popen([sys.executable, os.path.join(
        HERE, "serve_page.py"), str(port)], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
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
                must_run()
                return
            want = [a for a in sys.argv[1:] if not a.startswith("-")]
            for part, args in (
                    (test_page, (url, p)), (test_picture_light, (url, p)),
                    (test_odd_name, (url, p)), (test_live_page, (p,)),
                    (test_two_printers, (p,)), (test_mac_findings, (p,)),
                    (test_mac_cycle3, (p,)), (test_two_pages, (p,)),
                    (test_mac_cycle4, (p,)), (test_added_on_page, (p,)),
                    (test_language_texts, (p,))):
                if want and part.__name__ not in want:
                    continue
                began = time.time()
                part(*args)
                print(f"  ({part.__name__}: {time.time() - began:.0f} s)")
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    if "--standalone" in sys.argv:
        serve_standalone()
    # (each line as it comes, into a file or a pipe too: it runs for
    # minutes, and one that was stopped showed nothing at all)
    sys.stdout.reconfigure(line_buffering=True)
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
