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
said so, without them."""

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


def browser(p):
    """Chrome or Chromium: Playwright's own, else one installed here."""
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception:
        for name in ("google-chrome", "chromium", "chromium-browser"):
            path = shutil.which(name)
            if path:
                return p.chromium.launch(executable_path=path,
                                         args=["--no-sandbox"])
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
        # The first visit's notice (no warranty): agreed to
        agree = pg.locator("div[role=dialog] button", has_text="Agree")
        if agree.count() and agree.first.is_visible():
            agree.first.click()
            pg.wait_for_timeout(1500)
        check("...past the first visit's notice, no script error",
              not errors, errors)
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
        test_buttons_tab(pg, errors)
    finally:
        b.close()


def test_buttons_tab(pg, errors):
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
          tips == ["", "", "Automatic: changes by notification.",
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
          and r.url.endswith("/server/pushraker/config") else None)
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
    test_language(pg, errors, url)


def test_language(pg, errors, url):
    """Pushraker › General's language list (first in the tab), and the
    page in another language."""
    before = len(errors)
    posts = []

    def lang(route):
        posts.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"result": {"language": "tlh"}}))
    pg.route(lambda u: u.endswith("/server/pushraker/language"), lang)
    pg.evaluate("document.querySelector(\"button[data-tab='backup']\")"
                ".click()")
    pg.wait_for_timeout(500)
    got = pg.evaluate("""() => { const p = document.querySelector('.tb-panel[data-panel="backup"]'), s = document.querySelector('#lang-pick');
        return {first: p.firstElementChild.contains(s), label: document.querySelector('label[for="lang-pick"]').textContent,
                names: [...s.options].map(o => o.textContent), codes: [...s.options].map(o => o.value), now: s.value,
                lang: document.documentElement.lang, dir: document.documentElement.dir, raw: document.body.innerHTML.includes('[[t:')}; }""")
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
    pg.unroute(lambda u: u.endswith("/server/pushraker/language"))
    # Klingon isn't in the list: a page opened with ?klingon is in it,
    # translated where there is a translation, English where there is
    # none, and the script's texts too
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
          "English where Klingon has none, bold kept, nothing unfilled",
          got["lang"] == "tlh" and got["pick"] == "en"
          and got["label"] == "🌐 Hol"
          and got["send"] == "Pushraker ghomvaD yIngeH"
          and got["del"] == "yIQaw'"
          and got["ask"].startswith("Diagnostics and logs are anonymized")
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
                "plugin": "bmcu", "name": "MMU", "typed": "",
                "default": "http://" + (res.get("remote_host")
                                        or "127.0.0.1") + ":8291/"},
            spoolman=True, spoolman_default="http://192.168.0.199:7912/",
            spoolman_link="http://192.168.0.199:7912/")
        res["plugin_links"] = {"other": "http://10.0.0.9/x"}
        route.fulfill(response=r, json=d)
    def config(u):
        return u.endswith("/server/pushraker/config")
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
          and cam_choice() == "Live Camera (via Pushraker bridge)"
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
          and cam_choice() == "Live Camera (via Pushraker bridge)")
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
          and r.url.endswith("/server/pushraker/config") else None)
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
              "bmcu": f"http://{host}:8292/"},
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
        return u.endswith("/server/pushraker/config")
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
        "plugin": "bmcu", "name": "MMU", "typed": "",
        "default": f"http://{host()}:8291/"}, spoolman=True,
        spoolman_default="http://192.168.0.199:7912/",
        spoolman_link="http://192.168.0.199:7912/"),
        dict(plain, urls={"ui": ":4408/"}),
        {"bmcu": f"http://{host()}:8292/x", "other": "http://10.0.0.9/x"})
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
    pg.route(lambda u: u.endswith("/server/pushraker/diagnostics"), diag)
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
    pg.unroute(lambda u: u.endswith("/server/pushraker/diagnostics"))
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
            test_page(url, p)
            test_live_page(p)
    finally:
        srv.terminate()
        srv.wait(10)


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
