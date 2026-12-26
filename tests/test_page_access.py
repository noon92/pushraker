#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings pages on a small screen, from the keyboard and for a
screen reader: windows keep the keyboard and give it back, nothing the
keyboard reaches is under the Save & Apply bar, every setting has a name,
long addresses and long printer names fit, grey text can be read, and what
shares a line is level. On a printer's page and on standalone's, in
Chrome or Chromium through Playwright; skipped, and said so, without them
(as tests/test_settings_page.py)."""

import asyncio
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
from pages import settle  # noqa: E402
import test_settings_page as S  # noqa: E402

check = S.check
LONG = "Donaudampfschifffahrtsgesellschaftsprinter in the back workshop"

# What can be used and has no name (a placeholder alone isn't one)
NAMELESS = """() => [...document.querySelectorAll(
    'input:not([type=hidden]):not([type=file]), select, textarea')]
    .filter(e => e.checkVisibility({visibilityProperty: true})
        && e.getClientRects().length)
    .filter(e => {
        const by = (e.getAttribute('aria-labelledby') || '').split(' ')
            .map(i => document.getElementById(i)).filter(Boolean)
            .map(x => x.textContent).join('');
        const own = [...(e.labels || [])].map(x => x.textContent).join('');
        return !(e.getAttribute('aria-label') || by.trim() || own.trim());
    }).map(e => e.id || e.outerHTML.slice(0, 80))"""

# Grey text too close to what is behind it (WCAG AA: 4.5 to 1). Dimmed
# parts (off, not for use) aren't counted
PALE = """() => {
    const nums = s => s.match(/[\\d.]+/g).map(Number);
    const lum = c => { const f = c.map(v => { v /= 255; return v <= .03928
        ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
        return .2126 * f[0] + .7152 * f[1] + .0722 * f[2]; };
    const out = new Set();
    for (const e of document.querySelectorAll('.container *')) {
        if (!e.checkVisibility() || !e.getClientRects().length) continue;
        if (![...e.childNodes].some(n => n.nodeType === 3
            && /\\w{2}/.test(n.textContent))) continue;
        const c = nums(getComputedStyle(e).color);
        if (Math.max(c[0], c[1], c[2]) - Math.min(c[0], c[1], c[2]) > 20)
            continue;
        let dim = false, bg = null;
        for (let p = e; p; p = p.parentElement) {
            const s = getComputedStyle(p);
            if (+s.opacity < 1) dim = true;
            const b = nums(s.backgroundColor);
            if (!bg && (b.length < 4 || b[3] === 1)) bg = b;
        }
        if (dim || !bg) continue;
        const a = lum(c.slice(0, 3)), b = lum(bg.slice(0, 3));
        const k = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
        if (k < 4.5) out.add(k.toFixed(2) + ' ' + (e.id || e.className
            || e.tagName) + ' ' + e.textContent.trim().slice(0, 30));
    }
    return [...out]; }"""

# Past the side of the screen (what a box scrolls sideways counts too)
WIDE = """() => {
    const out = [], w = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth > w)
        out.push('page ' + document.documentElement.scrollWidth);
    const m = [...document.querySelectorAll('.pr-modal.open')].pop();
    for (const e of (m || document).querySelectorAll(
        'button, input, select, a, td, b, table')) {
        if (!e.checkVisibility() || !e.getClientRects().length) continue;
        const r = e.getBoundingClientRect();
        if (r.right > w + 1 || r.left < -1)
            out.push((e.id || e.className || e.tagName) + ' '
                     + Math.round(r.right));
    }
    return out; }"""

# The middle of a control's own words, and of the control
MIDDLES = """(sel) => [...document.querySelectorAll(sel)].filter(
    e => e.getClientRects().length).map(e => {
    const n = [...e.childNodes].find(x => x.nodeType === 3
        && x.textContent.trim());
    const r = document.createRange(); r.selectNodeContents(n);
    const t = r.getBoundingClientRect();
    const b = (e.querySelector('input') || e).getBoundingClientRect();
    return Math.abs(t.top + t.height / 2 - b.top - b.height / 2); })"""


def opened(b, url, w=390, h=844):
    touch = w < 700
    pg = b.new_context(viewport={"width": w, "height": h},
                       has_touch=touch, is_mobile=touch).new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)[:300]))
    pg.goto(url)
    pg.wait_for_selector("button[data-tab=stock]", state="attached")
    settle(pg, 1500)
    if pg.locator("[data-a=agree]").count():
        pg.click("[data-a=agree]")
        settle(pg, 700)
    return pg


def tab(pg, name):
    pg.evaluate("t => document.querySelector(`button[data-tab='${t}']`)"
                ".click()", name)
    settle(pg, 500)


def press(pg, sel):
    pg.evaluate("s => document.querySelector(s).focus()", sel)
    pg.keyboard.press("Enter")
    settle(pg, 700)


def window_test(pg, name, opener, window, shut=None, back=None):
    """Opened with the keyboard: it holds it, and gives it back."""
    press(pg, opener)
    # (the editor: once it's there)
    pg.wait_for_function("w => { const m = document.getElementById(w);"
                         " return m.classList.contains('open')"
                         " && !m.classList.contains('pr-ed-loading'); }",
                         arg=window)
    inside = "w => document.getElementById(w).contains(document"\
             ".activeElement) && document.activeElement !== document.body"
    first = pg.evaluate(inside, window)
    left = 0
    for i in range(40):
        pg.keyboard.press("Shift+Tab" if i > 25 else "Tab")
        left += not pg.evaluate(inside, window)
    check(f"{name}: the keyboard goes in, and 40 Tabs never leave it",
          first and not left
          and pg.get_attribute("#" + window, "aria-modal") == "true",
          (first, left))
    if shut:
        press(pg, shut)
    else:
        pg.keyboard.press("Escape")
        settle(pg, 300)
    at = pg.evaluate("s => [!document.querySelector('.pr-modal.open'),"
                     " document.activeElement === document.querySelector(s),"
                     " document.activeElement.id]", back or opener)
    check(f"{name}: {'its button' if shut else 'Escape'} closes it, the "
          "keyboard back on what opened it", at[0] and at[1], at)


def test_windows(b, url):
    print("Windows and the keyboard")
    pg = opened(b, url)
    tab(pg, "stock")
    edit = "[data-tpl=started]"
    window_test(pg, "the editor", edit, "pr-data")
    window_test(pg, "the editor", edit, "pr-data", "#pr-data-cancel")
    # Windows over the editor: Escape closes the one in front only
    press(pg, edit)
    press(pg, "#pr-obj-open")
    held = pg.evaluate("document.getElementById('pr-obj').contains("
                       "document.activeElement)")
    pg.keyboard.press("Escape")
    settle(pg, 200)
    now = pg.evaluate("[...document.querySelectorAll('.pr-modal.open')]"
                      ".map(m => m.id).concat(document.activeElement.id)")
    check("Objects over the editor: the keyboard in it, Escape closes "
          "Objects alone", held and now == ["pr-data", "pr-obj-open"], now)
    pg.fill("#pr-t-title", "Something else")
    pg.keyboard.press("Escape")
    settle(pg, 300)
    now = pg.evaluate("[...document.querySelectorAll('.pr-modal.open')]"
                      ".map(m => m.id).concat(document.activeElement.id)")
    check("Escape with changes: asked first, on Keep editing",
          now == ["pr-data", "pr-reset", "pr-reset-no"], now)
    pg.keyboard.press("Escape")
    settle(pg, 200)
    now = pg.evaluate("[...document.querySelectorAll('.pr-modal.open')]"
                      ".map(m => m.id)")
    check("...and Escape there keeps editing",
          now == ["pr-data"]
          and pg.input_value("#pr-t-title") == "Something else", now)
    pg.reload()
    settle(pg, 1500)
    tab(pg, "backup")
    window_test(pg, "Reset", "#rs-open", "rs-modal")
    pg.click("#bk-send")
    window_test(pg, "Download a backup", "[data-bk=download]", "bk-out",
                back="#bk-send")
    tab(pg, "about")
    window_test(pg, "Download diagnostics", "#ab-diag", "dg-modal")
    tab(pg, "general")
    pg.fill("#nt-name", "Changed")
    settle(pg, 200)
    window_test(pg, "Discard changes", "#pr-close", "pr-discard")
    # A field that can't be saved, after a window: found and said
    pg.fill("#nt-remote-host", "not a host !")
    pg.evaluate("document.getElementById('nt-remote-host').blur()")
    settle(pg, 200)
    bad = "document.getElementById('nt-remote-host')"\
          ".getAttribute('aria-invalid')"
    was = pg.evaluate(bad)
    pg.fill("#nt-remote-host", "printer.lan")
    pg.evaluate("document.getElementById('nt-remote-host').blur()")
    settle(pg, 200)
    check("a field outlined in red is said to be wrong, until it's right",
          was == "true" and pg.evaluate(bad) is None
          and pg.get_attribute("#pr-error", "role") == "alert",
          (was, pg.evaluate(bad)))
    check("no script error", not pg.errors, pg.errors)
    pg.context.close()


def test_objects(b, url):
    print("The editor's Objects from the keyboard")
    pg = opened(b, url, 1024, 800)
    tab(pg, "stock")
    press(pg, "[data-tpl=started]")
    pg.wait_for_selector("#pr-pick .pr-cat")
    was = pg.input_value("#pr-data-text")
    reached = False
    pg.focus("#pr-t-title")
    for _ in range(40):
        pg.keyboard.press("Tab")
        if pg.evaluate("document.activeElement.matches('.pr-cat')"):
            reached = True
            break
    pg.keyboard.press("Enter")
    row = "document.activeElement.getAttribute('aria-expanded')"
    wide = pg.evaluate(row)
    for _ in range(12):
        pg.keyboard.press("Tab")
        if pg.evaluate("document.activeElement.matches('.pr-leaf')"):
            break
    leaf = pg.evaluate("document.activeElement.className")
    pg.keyboard.press("Space")
    settle(pg, 200)
    text = pg.input_value("#pr-data-text")
    check("a group opens and an object goes in, with keys only",
          reached and wide == "true" and "pr-leaf" in leaf
          and "{{" in text and len(text) > len(was),
          (reached, wide, leaf, text[:80]))
    pg.context.close()


def test_under_bar(b, url):
    print("Tab through Stock notifications")
    for w, h in ((1024, 700), (390, 844)):
        pg = opened(b, url, w, h)
        tab(pg, "stock")
        pg.evaluate("document.activeElement.blur(); scrollTo(0, 0)")
        n, under = 0, []
        for _ in range(100):
            pg.keyboard.press("Tab")
            # (scrolled to by the next frame)
            r = pg.evaluate("""() => new Promise(done =>
                requestAnimationFrame(() => requestAnimationFrame(() => {
                const e = document.activeElement;
                if (!e || e === document.body
                    || e.closest('.pr-actions, .tb-nav')) return done(null);
                const r = e.getBoundingClientRect(), top = document
                    .querySelector('.pr-actions').getBoundingClientRect().top;
                done([e.id || e.className, r.top >= top - 1
                      || r.bottom < 0]); })))""")
            if r:
                n += 1
                if r[1]:
                    under.append(r[0])
        check(f"{w}x{h}: nothing with the focus is under the Save & Apply "
              "bar", n > 30 and not under, (n, under[:5]))
        pg.context.close()


def test_page(b, url, name):
    """Every tab: names, contrast, nothing past the side at 320 px."""
    print(f"Every tab, {name}")
    pg = opened(b, url, 320, 568)
    tabs = list(dict.fromkeys(pg.eval_on_selector_all(
        "button[data-tab]", "e => e.map(x => x.dataset.tab)")))
    nameless, pale, wide = {}, {}, {}
    for t in tabs:
        tab(pg, t)
        for out, js in ((nameless, NAMELESS), (pale, PALE), (wide, WIDE)):
            found = pg.evaluate(js)
            if found:
                out[t] = found[:6]
    check("every setting has a name", len(tabs) > 6 and not nameless,
          nameless)
    check("no grey text under 4.5 to 1", not pale, pale)
    check("nothing past the side of a 320 px screen", not wide, wide)
    tab(pg, "general")
    off = pg.evaluate(MIDDLES, "label.nt-hist-on, .nt-chk")
    check("a checkbox and its words are level", off and max(off) <= 1.5, off)
    # A tap 3 px beside a ?
    q = pg.evaluate("""() => { const e = [...document.querySelectorAll(
        '.nt-field .pr-info')].find(x => x.getClientRects().length);
        e.scrollIntoView({block: 'center'});
        const r = e.getBoundingClientRect();
        return [r.right + 3, r.top + r.height / 2]; }""")
    hit = pg.evaluate("p => document.elementFromPoint(...p).className", q)
    check("a tap 3 px beside a ? is on it", "pr-info" in hit, hit)
    check("no script error", not pg.errors, pg.errors)
    return pg


def test_printer(b, url):
    pg = test_page(b, url, "a printer")
    for host in ("192.168.100.215", "snapmaker-u1.tail12ab34.ts.net"):
        tab(pg, "general")
        pg.fill("#nt-remote-host", host)
        settle(pg, 300)
        tab(pg, "buttons")
        for w in (320, 390, 768):
            pg.set_viewport_size({"width": w, "height": 844})
            room = pg.evaluate("""() => [...document.querySelectorAll(
                '.bu-box input')].filter(i => i.getClientRects().length)
                .map(i => { const r = i.getBoundingClientRect(),
                    q = i.parentElement.getBoundingClientRect();
                    return Math.round(Math.min(r.right, q.right)
                                      - Math.max(r.left, q.left)); })""")
            check(f"Buttons/links, {host} at {w}: room to type in every "
                  "address", len(room) >= 2 and min(room) >= 60, room)
    look = "i => getComputedStyle(document.getElementById(i)"\
           ".closest('.bu-box')).borderColor"
    was = pg.evaluate(look, "bu-mmu")
    pg.focus("#bu-mmu")
    check("an address box shows that it has the focus",
          pg.evaluate(look, "bu-mmu") != was, was)
    # The editor's own fields
    pg.set_viewport_size({"width": 390, "height": 844})
    tab(pg, "custom")
    press(pg, "#nt-add-custom")
    pg.wait_for_selector("#pr-data:not(.pr-ed-loading)")
    settle(pg, 300)
    found = pg.evaluate(NAMELESS)
    check("every field of the editor has a name", not found, found)
    pg.context.close()
    # What is said for Edit: the notification's name too
    pg = opened(b, url, 1024, 700)
    tab(pg, "stock")
    tree = pg.context.new_cdp_session(pg).send(
        "Accessibility.getFullAXTree")["nodes"]
    said = [x["name"]["value"] for x in tree if not x.get("ignored")
            and x["role"]["value"] == "button" and x.get("name")]
    check("Edit is said with the notification it edits",
          "Edit" not in said and "Edit Print started" in said, said[:8])
    empty = [x["role"]["value"] for x in tree if not x.get("ignored")
             and x["role"]["value"] in ("textbox", "combobox", "spinbutton")
             and not x.get("name", {}).get("value")]
    check("...and every box with its line", not empty, empty)
    pg.context.close()


def test_long_names(b, url):
    pg = test_page(b, url, "standalone, a printer with a very long name")
    tab(pg, "backup")
    for opener, name, shut in (("#rs-open", "Reset", "#rs-no"),
                               ("[data-bk=download]", "Download a backup",
                                "#bk-cancel")):
        if "bk" in opener:
            pg.click("#bk-send")
        press(pg, opener)
        found = pg.evaluate(WIDE)
        check(f"{name}: every printer's boxes on a 320 px screen",
              not found, found)
        press(pg, shut)
    tab(pg, "hm-plugins")
    press(pg, ".px-gear")
    found = pg.evaluate(WIDE) + pg.evaluate(
        "[...document.querySelectorAll('.px-gear-list')].filter(e => "
        "e.scrollWidth > e.clientWidth + 1).map(e => e.scrollWidth)")
    check("a plugin's Settings: every printer's button", not found, found)
    pg.keyboard.press("Escape")
    pg.set_viewport_size({"width": 744, "height": 900})
    tab(pg, "printers")
    wide = pg.evaluate("document.querySelector('.tb-nav').offsetWidth")
    check("on a tablet the side menu keeps its width", wide == 190, wide)
    off = pg.evaluate(MIDDLES, ".hm-prow .btn")
    check("Settings and Remove: their words are level",
          len(off) >= 4 and max(off) <= 0.6, off)
    pg.context.close()


def serve_standalone():
    """Standalone with three printers, one with a very long name."""
    import test_standalone as SA
    from aiohttp.test_utils import TestClient, TestServer
    from pushraker.standalone import host

    async def run():
        client = TestClient(TestServer(host.Host(
            tempfile.mkdtemp()).app()))
        await client.start_server()
        for name in ("Alpha", LONG, "Snapmaker_U1_back_workshop"):
            m = TestServer(SA.FakeMoonraker().app())
            await m.start_server()
            await SA.add_printer(client, address=f"127.0.0.1:{m.port}",
                                 name=name)
        print(client.make_url("/"), flush=True)
        await parts.pause(3600)
    asyncio.run(run())


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        S.must_run()
        return
    with sync_playwright() as p:
        try:
            b = S.browser(p)
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            S.must_run()
            return
        for args, tests in (
                ([os.path.join(HERE, "serve_page.py"), str(S.free_port())],
                 (test_windows, test_objects, test_under_bar, test_printer)),
                ([os.path.abspath(__file__), "--standalone"],
                 (test_long_names,))):
            if not any(parts.named(t.__name__) for t in tests):
                continue
            srv = subprocess.Popen([sys.executable] + args,
                                   stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True)
            try:
                url = srv.stdout.readline().strip()
                time.sleep(0.5)
                for t in tests:
                    if parts.wanted(t.__name__):
                        t(b, url)
            finally:
                srv.terminate()
                srv.wait(10)
        b.close()


if __name__ == "__main__":
    if "--standalone" in sys.argv:
        serve_standalone()
    main()
    print(f"{S._passes} passed, {S._failures} failed")
    sys.exit(1 if S._failures else 0)
