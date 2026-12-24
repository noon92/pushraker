#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings pages in languages unlike English: one written right to
left, one with longer words. Both are made up here, from the English
source file, each time the test runs: no real language's file is needed.

    python3 tests/test_page_languages.py

The right-to-left one forces the letters of each word to run backwards
(Unicode's override), so a browser treats them as it does the letters of
such a script. Names, numbers and {values} stay as they are, as in a real
translation. The longer one adds 40 % to every word.

Needs Playwright and a Chrome or Chromium for the part in a browser, as
test_settings_page.py does."""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, HERE)
import test_settings_page as P  # noqa: E402
from pushraker import email_html, i18n  # noqa: E402

check = P.check
WEB = os.path.join(HERE, "..", "src", "pushraker", "web", "index.html")
HOME = os.path.join(HERE, "..", "src", "pushraker", "standalone",
                    "home.html")
KEPT = {"Pushraker", "Klipper", "Moonraker", "GitHub", "ntfy", "MB"}


def made_up(text, rtl, longer):
    """`text` in the made-up language."""
    def word(m):
        w = m.group(0)
        if w in KEPT:
            return w
        if longer and len(w) > 1:
            w += w[:max(1, round(len(w) * .4))].lower()
        return f"\u200f\u202e{w}\u202c\u200f" if rtl else w
    parts = re.split(r"(\{[a-z_][a-z0-9_]*\}|</?b>)", text)
    return "".join(p if n % 2 else re.sub(
        r"(?<![\w/.@#])[A-Za-z][A-Za-z']*(?![\w/@])", word, p)
        for n, p in enumerate(parts))


def write_languages(folder):
    """zxx: right to left; zxl: longer words; zxb: both."""
    shutil.copy(os.path.join(i18n.LOCALES_DIR, i18n.SOURCE), folder)
    with open(os.path.join(folder, i18n.SOURCE), encoding="utf-8") as f:
        _header, entries = i18n.parse_po(f.read())
    for code, rtl, longer in (("zxx", True, False), ("zxl", False, True),
                              ("zxb", True, True)):
        out = ['msgid ""\nmsgstr ""\n'
               f'"X-Language-Name: Mirror {code}\\n"\n'
               f'"X-Text-Direction: {"rtl" if rtl else "ltr"}\\n"\n'
               '"X-Plural-Rule: one-other\\n"\n']
        for e in entries:
            q = i18n.quote
            if e.source_plural:
                out.append(
                    f"msgctxt {q(e.key)}\nmsgid {q(e.source)}\n"
                    f"msgid_plural {q(e.source_plural)}\n"
                    f"msgstr[0] {q(made_up(e.source, rtl, longer))}\n"
                    f"msgstr[1] {q(made_up(e.source_plural, rtl, longer))}\n")
            else:
                out.append(f"msgctxt {q(e.key)}\nmsgid {q(e.source)}\n"
                           f"msgstr {q(made_up(e.source, rtl, longer))}\n")
        with open(os.path.join(folder, code + ".po"), "w",
                  encoding="utf-8") as f:
            f.write("\n".join(out))


# What has a left or right of its own in the pages' styles is written as
# start and end, so a page turns round with its language
RX_SIDED = re.compile(
    r"(?:margin|padding|border)-(?:left|right)\b[^;}]*"
    r"|text-align:\s*(?:left|right)|(?<![\w-])(?:left|right):[^;}]*")


def sided(style):
    """The rules with a left or right that isn't in a [dir=rtl] rule, a
    console's or a centring one."""
    style = re.sub(r"/\*.*?\*/", "", style, flags=re.S)
    out = []
    for rule in re.findall(r"[^{}]+\{[^{}]*\}", style):
        name = rule.split("{")[0].strip()
        if "[dir=rtl]" in name or name.startswith(".pr-console, "):
            continue
        out += [f"{name}: {m}" for m in RX_SIDED.findall(rule)
                if "50%" not in m]
        for what, value in re.findall(
                r"(?<![\w-])(margin|padding):\s*([^;}]+)", rule):
            v = re.findall(r"[^\s(]+(?:\([^)]*\))?", value)
            if len(v) == 4 and v[1] != v[3]:
                out.append(f"{name}: {what}: {value}")
    return out


def test_styles():
    print("The pages' styles")
    for path in (WEB, HOME):
        with open(path, encoding="utf-8") as f:
            page = f.read()
        style = page[page.index("<style>") + 7:page.index("</style>")]
        got = sided(style)
        check(f"{os.path.basename(path)}: start and end, not left and "
              "right (margin-inline-start, text-align: start, "
              "inset-inline-end)", got == [], got[:6])
        inline = re.findall(r'style="[^"]*(?:margin|padding)-(?:left|right)'
                            r'[^"]*"', page)
        check("...in the markup too", inline == [], inline[:4])
    check("(the check itself finds one)", sided(
        "a { margin-left: 2px } b { padding: 0 1px 2px 3px }") == [
            "a: margin-left: 2px ", "b: padding: 0 1px 2px 3px "],
        sided("a { margin-left: 2px } b { padding: 0 1px 2px 3px }"))


def test_email():
    print("An email")
    when = datetime.datetime(2026, 12, 24, 9, 15)
    card = {"state": "printing", "file": "a (final).gcode",
            "extruder": [219.7, 220]}

    def page():
        return email_html.render("Done (a)", "x\ny", [], "info", None, when,
                                 "Martha", card)
    try:
        i18n.set_language("en")
        page_en = page()
        i18n.set_language("zxl")
        long_ = page()
        i18n.set_language("zxx")
        rtl = page()
    finally:
        i18n.set_language("en")
    check("left to right: nothing about direction in it",
          "dir=" not in page_en and "dir=" not in long_, page_en[:200])
    check("right to left: the page and its outer table say so; a title, a "
          "file's name and a temperature read their own way",
          '<html dir="rtl">' in rtl and '<table dir="rtl"' in rtl
          and '<span dir="auto">a (final).gcode</span>' in rtl
          and '<span dir="auto">220°C / 220°C</span>' in rtl
          and re.search(r'<td dir="auto"[^>]*>Done \(a\)', rtl), rtl[:300])


WIDE = """() => { const d = document.scrollingElement; const out = [];
    if (d.scrollWidth > d.clientWidth) for (const e of document.querySelectorAll('.container *')) {
        const r = e.getBoundingClientRect();
        if (e.checkVisibility() && r.width && (r.right > d.clientWidth + 1 || r.left < -1)) out.push(e.id || e.className); }
    return [d.scrollWidth - d.clientWidth, out.slice(0, 4)]; }"""


def open_page(b, url, code, width, errors):
    """The page in the made-up language `code`, past its first questions."""
    pg = b.new_page(viewport={"width": width, "height": 900})
    pg.on("pageerror", lambda e: errors.append(str(e)))
    with open(WEB, encoding="utf-8") as f:
        body = i18n.localize(f.read(), code)
    pg.route(lambda u: u.split("#")[0].split("?")[0] == url,
             lambda r: r.fulfill(status=200, content_type="text/html",
                                 body=body))
    pg.goto(url)
    pg.wait_for_timeout(2500)
    if pg.locator("[data-a=agree]").count():
        pg.click("[data-a=agree]")
        pg.wait_for_timeout(1200)
    return pg


def go(pg, tab):
    pg.evaluate("t => document.querySelector(`button[data-tab='${t}']`)"
                ".click()", tab)
    pg.wait_for_timeout(500)


def tabs_of(pg):
    return pg.eval_on_selector_all(
        "button[data-tab]", "els => els.filter(e => e.style.display !== "
        "'none').map(e => e.dataset.tab)")


def test_narrow(b, url, errors):
    print("The narrowest phone (360 px), 40 % longer words")
    for code, way in (("zxl", "left to right"), ("zxb", "right to left")):
        pg = open_page(b, url, code, 360, errors)
        for tab in tabs_of(pg):
            go(pg, tab)
            got = pg.evaluate(WIDE)
            check(f"{way}, tab {tab}: nothing wider than the screen",
                  got[0] <= 0, got)
        go(pg, "custom")
        pg.evaluate("document.getElementById('nt-add-custom').click()")
        pg.wait_for_timeout(1500)
        got = pg.evaluate("""() => { const m = document.querySelector('#pr-data .pr-modal-box');
            return m.scrollWidth - m.clientWidth; }""")
        check(f"{way}: the notification editor neither", got <= 0, got)
        pg.close()


def test_right_to_left(b, url, errors):
    print("Right to left, on a desktop")
    pg = open_page(b, url, "zxx", 1280, errors)
    go(pg, "general")
    got = pg.evaluate("""() => {
        const r = q => document.querySelector(q).getBoundingClientRect(), css = q => getComputedStyle(document.querySelector(q));
        const on = css('.tb-tab.on');
        return { dir: document.documentElement.dir, side: r('.tb-navin').left > r('.tb-main').right,
            line: [parseFloat(on.borderRightWidth), parseFloat(on.borderLeftWidth)], text: on.textAlign,
            box: r('#nt-enabled').left - r('.nt-enable-main').left > r('.nt-enable-main').width / 2,
            save: r('#pr-save').left > r('#pr-close').right,
            arrow: css('.tb-acc-head').direction }; }""")
    check("the tab list is on the right, the open tab's line at its "
          "right, a box right of its words, Save & Apply right of Discard "
          "changes", got["dir"] == "rtl" and got["side"] and got["box"]
          and got["save"] and got["line"] == [3, 0], got)
    # The chevron is at the left end now, and a click on it is a click
    # on it
    shut = pg.evaluate("""() => { const a = document.getElementById('me-acc'), h = document.getElementById('me-head'), r = h.getBoundingClientRect();
        const at = x => { h.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: r.top + 5 })); return a.classList.contains('open'); };
        const was = a.classList.contains('open'), then = at(r.left + 10); at(r.left + 10); return [was, then, a.classList.contains('open')]; }""")
    check("...an accordion's arrow, at the left end: a click on it closes "
          "it, another opens it", shut == [True, False, True], shut)
    pg.evaluate("document.querySelector('.tb-panel[data-panel=general] "
                ".nt-field .pr-info').click()")
    tip = pg.evaluate("""() => { const t = [...document.querySelectorAll('.pr-tip')].find(e => e.style.display === 'block').getBoundingClientRect(),
        b = document.querySelector('.tb-panel[data-panel=general] .nt-field .pr-info').getBoundingClientRect();
        return [Math.round(t.right - b.right), t.left >= 0]; }""")
    check("...a ? explains itself under it, towards the left",
          tip == [0, True], tip)
    pg.evaluate("document.body.click()")
    got = pg.evaluate("""() => Object.fromEntries(['nt-server', 'nt-topic', 'nt-remote-host', 'pr-t-title', 'pr-data-text', 'pr-cname', 'pr-console', 'nt-name'].map(
        i => [i, getComputedStyle(document.getElementById(i)).direction]))""")
    check("addresses, templates and a console stay left to right; a "
          "printer's name reads its own way", got.pop("nt-name") == "rtl"
          and set(got.values()) == {"ltr"} and pg.evaluate(
              "getComputedStyle(document.getElementById('nt-name'))"
              ".unicodeBidi") == "plaintext", got)
    said = pg.evaluate("[T('live.none').length > 0, T.apart('Garage (new)'),"
                       " T.apart('12'), T('hist.js2.clear.failed', {error:"
                       " 'refused (111)'})]")
    check("a value in a sentence is set apart from it (its brackets stay "
          "with it), a number isn't", said[1] == "\u2068Garage (new)\u2069"
          and said[2] == "12" and "\u2068refused (111)\u2069" in said[3],
          said)
    go(pg, "stock")
    pg.evaluate("document.querySelector(\"[data-tpl='complete']\").click()")
    pg.wait_for_timeout(1500)
    got = pg.evaluate("""() => { const e = document.getElementById('pr-prev-in');
        return [getComputedStyle(e).direction, getComputedStyle(document.querySelector('#pr-pick .pr-ar')).transform,
                getComputedStyle(document.querySelector('.pr-j')).direction]; }""")
    check("the editor: the preview of an English text left to right, the "
          "objects' arrows the other way, code buttons left to right",
          got == ["ltr", "matrix(-1, 0, 0, 1, 0, 0)", "ltr"], got)
    pg.close()
    pg = open_page(b, url, "en", 1280, errors)
    got = pg.evaluate("[document.documentElement.dir, T.apart('a (b)'),"
                      " T('hist.js2.clear.failed', {error: 'x'})]")
    check("English: nothing is put round a value", got[0] == "ltr"
          and got[1] == "a (b)" and "\u2068" not in got[2], got)
    pg.close()


def main():
    folder, real = tempfile.mkdtemp(), i18n.LOCALES_DIR
    server = None
    try:
        write_languages(folder)
        i18n.LOCALES_DIR = folder
        i18n._cache.clear()
        i18n._heads.clear()
        test_styles()
        test_email()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("skipped: the pages in a browser (Playwright isn't "
                  "installed)")
            P.must_run()
            return P._failures
        port = P.free_port()
        server = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "serve_page.py"),
             str(port)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True)
        server.stdout.readline()
        errors = []
        with sync_playwright() as p:
            try:
                b = P.browser(p)
            except Exception:
                print("skipped: the pages in a browser (no Chrome or "
                      "Chromium)")
                P.must_run()
                return P._failures
            url = f"http://127.0.0.1:{port}/"
            test_right_to_left(b, url, errors)
            test_narrow(b, url, errors)
            b.close()
        check("no script error in any of them", errors == [],
              json.dumps(errors)[:400])
    finally:
        if server:
            server.kill()
        i18n.LOCALES_DIR = real
        i18n._cache.clear()
        i18n._heads.clear()
        i18n.set_language("en")
        shutil.rmtree(folder, ignore_errors=True)
    return P._failures


if __name__ == "__main__":
    failed = main()
    print(f"\n{P._passes} passed, {failed} failed")
    sys.exit(1 if failed else 0)
