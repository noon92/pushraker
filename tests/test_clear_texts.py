#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The texts reworded on 25 Dec because they were wrong or misleading:
that they are said where they should be and only there, and that a title or
contents nobody edited follows them (an upgrade, a notification's file from
an earlier version) while an edited one stays.

    python3 tests/test_clear_texts.py [--shots=folder/show]

The page's part needs Playwright and a browser (test_settings_page.py)."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
from pages import settle  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_settings_page as page  # noqa: E402
from pushraker import defaults, engine, i18n, macros  # noqa: E402
from pushraker import old_defaults, settings as st  # noqa: E402

check = page.check
SHOTS = next((a.split("=", 1)[1] for a in sys.argv
              if a.startswith("--shots=")), "")
CALL = ("This printer has no PRINT_END or END_PRINT macro: add "
        "_PUSHRAKER_PRINT_END at the start of the end G-code in your "
        "slicer.")
# As 0.4 to 0.5.0b2 had them
WERE = {"started": "▶️ {{ machine.name }} started",
        "cancelled": "🚫 {{ machine.name }} cancelled",
        "resumed": "▶️ {{ machine.name }} resumed{% if event.recovered %} "
                   "after power loss{% endif %}",
        "shutdown": "🛑 {{ machine.name }} Error: shutdown",
        "error": "⚠️ {{ machine.name }} Error: {{ event.kind }}"}


def test_titles():
    print("Titles: the print, not the printer; an error without a kind")

    def title(key, **event):
        return engine.render(defaults.english(key)[0], engine.prune(
            {"machine": {"name": "Martha"}, "event": event}))
    got = [title(k) for k in ("started", "complete", "cancelled", "paused",
                              "resumed", "shutdown")]
    check("as agreed", got == [
        "▶️ Martha print started", "✅ Martha print complete",
        "🚫 Martha print cancelled", "⏸️ Martha print paused",
        "▶️ Martha print resumed",
        "🛑 Martha stopped: Klipper shut down"], got)
    check("resumed after power loss, an object: as they were",
          (title("resumed", recovered=True), title("complete", object={
              "number": 1})) == ("▶️ Martha resumed after power loss",
                                 "📦 Martha object complete"))
    check("an error's kind is said where it has one",
          (title("error", kind="error"), title("error", kind="paused"))
          == ("⚠️ Martha error", "⚠️ Martha Error: paused"))
    for n, time, want in ((1, None, "1 more print in queue"),
                          (3, "4h 10m", "3 more prints in queue (total "
                                        "4h 10m)")):
        said = engine.render(defaults.english("started")[1], engine.prune({
            "job": {"file": "a", "queue": {"remaining": n, "time": time}}}))
        check(f"the queue, {n} waiting", said == "a\n" + want, said)


def test_page_texts():
    print("The page's boxes and ?s say what the program does")
    t = i18n.t
    said = [t("gen.js1.macros.remove_text"), t("gen.js1.macros.add_text")]
    # Without the macros the two still have a picture, a later one
    check("macros: both boxes are about when the picture is taken",
          all(x[3] == "camera" for x in st.TEMPLATES
              if x[0] in ("complete", "cancelled")) and said == [
              "Pictures of completed and cancelled prints are taken after "
              "the print head parks.",
              "For a picture before the print head parks. Printer may "
              "restart."], said)
    title = engine.render(defaults.english("complete")[0], engine.prune(
        {"machine": {"name": "Martha"}, "event": {}})).strip()
    tip = t("gen.js2.name.tip", name="Martha")
    check("a printer's name: the example is today's title",
          f'"{title}"' in tip, tip)
    tip = t("dest.js2.count.tip")
    check("nothing about where a new custom notification goes",
          "custom" not in tip, tip)
    tip = t("gen.js2.dest.channel.tip")
    check("channels: the services named are examples",
          "for example" in tip, tip)


def importing(data, here=None):
    kind, ident, n, _ = st.notification_read(json.loads(json.dumps(data)))
    return st.notification_values(here or st.defaults("X"), kind, ident,
                                  n)["template"]


def test_files():
    print("A notification's file: texts nobody edited follow, others stay")

    def file(key, version="0.5.0b2", **n):
        return {"pushraker_notification": 1, "kind": "stock", "id": key,
                "from": {"pushraker": version, "printer": "U1"},
                "notification": n}
    bad = [k for k, t in WERE.items() if importing(file(k, title=t))]
    check("from an earlier version: its default title is today's", not bad,
          bad)
    got = importing(file("started", title="Go!", contents="Mine"))
    check("...an edited one stays", got == {"title": "Go!",
                                            "contents": "Mine"}, got)
    got = importing(file("started", title=WERE["started"], contents="Mine"))
    check("...each of the two for itself", got == {"contents": "Mine"}, got)
    by_hand = file("started", title=WERE["started"])
    del by_hand["from"]
    check("written by hand: as written",
          importing(by_hand) == {"title": WERE["started"]})
    # Typed in here: chosen, though it was the default once
    s = st.validate({"templates": {"started": {"title": WERE["started"]}}},
                    st.defaults("X"), None)
    check("the old title typed in on the page is kept",
          s["templates"] == {"started": {"title": WERE["started"]}},
          s["templates"])
    vals = st.notification_values(s, "stock", "started",
                                  {"title": WERE["started"]})
    out = st.notification_export(vals, "stock", "started", "1", "U1")
    check("...and comes back from its own file", out["own"] == ["title"]
          and importing(out) == {"title": WERE["started"]}, out.get("own"))
    bad = [k for k, was in old_defaults.OLD_TEXTS.items()
           for field, t in zip(st.WORD_FIELDS, defaults.english(k))
           if old_defaults.old_text(t) in was.get(field, ())]
    check("no default of today is listed as an old one", not bad, bad)


def test_upgrade():
    print("An upgrade: settings with other edits")
    folder = tempfile.mkdtemp()
    with open(os.path.join(folder, st.CONF_NAME), "w",
              encoding="utf-8") as f:
        f.write("[pushraker]\nname: U1\nstarted_contents: Mine\n"
                "paused_title: Wait!\n")
    s = st.Store(folder, folder, "U1").load()
    got = [st.template(s, k)[f] for k, f in (
        ("started", "title"), ("started", "contents"), ("paused", "title"),
        ("complete", "title"))]
    check("titles nobody edited are the new ones, edited texts stay",
          got[0] == defaults.english("started")[0] and "print" in got[0]
          and got[1:3] == ["Mine", "Wait!"]
          and got[3] == defaults.english("complete")[0], got)


class Printer:
    """Klipper's answers about its macros."""

    def __init__(self, state="standby", **config):
        self.config, self.state, self.asked = config, state, 0

    async def fetch_text(self, path):
        return None

    async def call(self, _method, params=None):
        if "configfile" in ((params or {}).get("objects") or {}):
            self.asked += 1
            return {"status": {"configfile": {"config": {
                f"gcode_macro {k}": {"gcode": v}
                for k, v in self.config.items()}}}}
        return {"objects": [],
                "status": {"print_stats": {"state": self.state}}}


def test_macros():
    print("What is left to the owner once the macros are added")

    def left(**k):
        config = asyncio.run(macros.klipper_config(Printer(**k)))
        return macros.uncovered(config, macros.wants(config))
    end, cancel = "_PUSHRAKER_PRINT_END\nPARK", "  _pushraker_cancel_print"
    check("the printer's macros run the hooks themselves: nothing",
          left(print_end=end, cancel_print=cancel) == [])
    check("...by their older names, with older macros", left(
        my_end="_PRINT_END_NTFY", _print_end_ntfy="x") == []
        and left(my_end="_PRINT_END_NTFY") == ["end"])
    check("a PRINT_END that doesn't: nothing either, Pushraker runs "
          "before it", left(print_end="PARK", cancel_print="G28") == [])
    check("no macro for the end of a print (the hook in a comment, or "
          "only in Pushraker's own, isn't one): the end", left(
              cancel_print="# " + end) == ["end"] and left(
              _print_end_ntfy=end, _cancel_print_ntfy=cancel) == ["end"])
    p = Printer("printing", print_end="")
    check("printing: Klipper isn't asked for its configuration",
          asyncio.run(macros.page_status(p)).get("missing") is None
          and not p.asked)


def test_start_line():
    print("Standalone's first line: an address that opens")
    from pushraker.standalone import host
    got = [host.open_at(b, 4665) for b in ("0.0.0.0", "192.168.1.5", "::1")]
    check("listening everywhere, on one address, on an IPv6 one", got == [
        "http://<this computer's address>:4665/", "http://192.168.1.5:4665/",
        "http://[::1]:4665/"], got)


def shot(pg, name, target=None):
    if not SHOTS:
        return
    for width in (1280, 360):
        pg.set_viewport_size({"width": width, "height": 800})
        settle(pg, 250)
        if target:
            pg.locator(target).first.scroll_into_view_if_needed()
        pg.screenshot(path=f"{SHOTS}-{name}-{width}.png")
    pg.set_viewport_size({"width": 1280, "height": 900})
    settle(pg, 150)


def opened(pg, url):
    pg.goto(url)
    settle(pg, 2000)
    if pg.locator("[data-a=agree]").count():
        pg.click("[data-a=agree]")
        settle(pg, 800)


def tab(pg, name):
    pg.evaluate("t => document.querySelector(`button[data-tab='${t}']`)"
                ".click()", name)
    settle(pg, 400)


def test_printer_page(p):
    print("The printer's page")
    port = page.free_port()
    srv = subprocess.Popen([sys.executable, os.path.join(
        HERE, "serve_page.py"), str(port)], stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
    b = page.browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:300]))
        mx = {"file": True, "included": True, "current": True, "version": 4,
              "printer_version": 4, "running": 4, "compare": "",
              "elsewhere": False, "called": False, "missing": ["end"],
              "wraps": ["CANCEL_PRINT"], "wrap_wanted": ["CANCEL_PRINT"]}
        pg.route("**/server/pushraker/macros*", lambda r: r.fulfill(
            json={"result": mx}))

        def extensions(r):
            got = r.fetch().json()
            for x in (got.get("result") or {}).get("extensions") or []:
                if x["kind"] == "plugin":
                    x.update(installed=True, ok=True, third_party=False,
                             needed=False, matchable=True)
            r.fulfill(json=got)
        pg.route("**/server/pushraker/extensions*", extensions)
        opened(pg, url)

        # An update that was taken back while nobody looked: About says so
        why = "Not updated to 99.0.0: ValueError: <b>1</b>"
        upd = {"version": "0.5.0", "method": "installer", "latest": "99.0.0",
               "date": "", "security": False, "auto": True,
               "auto_offered": True, "closed": "", "newer": True,
               "can_update": True, "checkable": True, "commands": "",
               "failed": why, "error": ""}
        about = b.new_page(viewport={"width": 1280, "height": 900})
        about.route("**/server/pushraker/selfupdate*", lambda r: r.fulfill(
            json={"result": upd}))
        opened(about, url)
        tab(about, "about")
        about.wait_for_selector("#up-go", state="visible")
        check("an update that didn't work: About still says why, beside "
              "Update", about.is_visible("#up-text")
              and about.inner_text("#up-text") == why,
              about.inner_text("#up-sec + *"))
        upd["failed"] = ""
        opened(about, url)
        tab(about, "about")
        about.wait_for_selector("#up-go", state="visible")
        check("...nothing without one", not about.is_visible("#up-text"))
        about.close()

        # Save & Apply without a destination
        tab(pg, "general")
        check("without a destination: nothing about ticking one",
              not pg.is_visible("#nt-hook-unsent"))
        pg.check("#nt-enabled", force=True)
        pg.click("#pr-save")
        settle(pg, 600)
        said = pg.inner_text("#pr-error")
        check("Save & Apply without one: not saved, and what to do",
              said == "Not saved. Add a destination first.", said)
        shot(pg, "15-no-destination", "#pr-error")

        # Two, one of them not filled in; nothing goes to the row of
        # incoming notifications
        got = pg.evaluate("""async () => {
            const at = '/server/pushraker/config';
            const get = async () => (await (await fetch(at)).json()).result;
            const s = await get();
            const rows = {};
            for (const [k, r] of Object.entries(s.rows)) rows[k] =
                Object.assign({}, r, {to: k === 'macro' ? [] : ['d1']});
            const r = await fetch(at, {method: 'POST', headers:
                {'Content-Type': 'application/json'}, body: JSON.stringify({
                enabled: true, rows, destinations: [
                {id: 'd1', type: 'ntfy', name: 'Phone', enabled: true,
                 server: 'https://ntfy.example.com', topic: 'x', auth:
                 'none'}, {id: 'd2', type: 'gotify', name: 'Desk',
                 enabled: true}]})});
            return (await r.json()).error || '';
        }""")
        check("two destinations saved", not got, got)
        opened(pg, url)
        tab(pg, "general")
        said = pg.inner_text("#nt-hook-unsent")
        check("nothing ticked for incoming notifications: said",
              said == "Not sent: no destination ticked for Incoming "
              "notifications. Choose", said)
        shot(pg, "23-incoming", "#nt-hook-unsent")
        pg.click("#nt-hook-choose")
        settle(pg, 500)
        check("...Choose shows its line", pg.is_visible(
            "tr[data-row=macro]"))
        tab(pg, "general")
        call = pg.inner_text("#mx-call")
        check("macros added, on a printer with no macro for the end of a "
              "print: what is left to do and why, with the guide",
              call == CALL + " Guide" and pg.get_attribute(
                  "#mx-call a", "href").endswith("/print-end-macros.md"), call)
        shot(pg, "22-macros", "#mx-call")

        # Back up settings, with and without unsaved changes
        def backup():
            pg.click("#bk-send")
            pg.click("[data-bk=download]")
            settle(pg, 300)
            return pg.is_visible("#bk-out-unsaved")
        backup_tab = pg.evaluate("document.querySelector('#bk-send').closest("
                                 "'[data-panel]').dataset.panel")
        tab(pg, backup_tab)
        clean = backup()
        pg.click("#bk-cancel")
        tab(pg, "general")
        pg.fill("#nt-name", "Other")
        tab(pg, backup_tab)
        dirty = backup()
        check("a backup says that unsaved changes aren't in it, only when "
              "there are some", (clean, dirty) == (False, True)
              and pg.inner_text("#bk-out-unsaved")
              == "Unsaved changes aren't included.", (clean, dirty))
        shot(pg, "21-backup")
        pg.click("#bk-cancel")

        # Save & Apply with one not filled in
        pg.click("#pr-save")
        settle(pg, 2500)
        said = pg.inner_text("body")
        line = "Desk: not finished, nothing is sent there."
        check("Save & Apply says which destination isn't finished, below "
              "Settings saved", line in said and said.index(
                  "Settings saved and applied.") < said.index(line)
              and "Phone: not finished" not in said)
        shot(pg, "14-not-finished")
        opened(pg, url)

        # The editor of a notification that goes nowhere
        tab(pg, "stock")
        pg.evaluate("document.querySelector('[data-tpl=macro]').click()")
        settle(pg, 900)
        note = pg.inner_text("#pr-off-note")
        check("the editor: why it isn't sent", note ==
              "Not sent: no destination ticked in Send to.", note)
        shot(pg, "18-editor", "#pr-off-note")

        # The dots beside the plugins
        opened(pg, url)
        tab(pg, "plugins")
        settle(pg, 900)
        dots = pg.evaluate("Object.fromEntries([...document"
                           ".querySelectorAll('#px-list .px-gear')].map(g => "
                           "[g.dataset.id, !!g.parentNode.querySelector("
                           "'.px-dot')]))")
        check("no dot beside FFmpeg and CodeMirror, which serve every "
              "printer; the others have theirs",
              dots.pop("ffmpeg", None) is False
              and dots.pop("codemirror", None) is False and dots and all(dots.values()), dots)
        shot(pg, "04-ffmpeg", "#px-list .px-gear[data-id=ffmpeg]")

        # The macros' line, where it has no place
        for what, change in (
                ("the printer has a print-end macro, which Pushraker runs "
                 "before", {"called": True, "missing": []}),
                ("not known now (printing)", {"called": None,
                                              "missing": None}),
                ("the firmware brings them", {"elsewhere": True}),
                ("older ones, without these names", {
                    "current": False, "compare": "older",
                    "printer_version": 2}),
                ("none added", {"file": False, "included": False})):
            was = dict(mx)
            mx.update(change)
            opened(pg, url)
            tab(pg, "general")
            check(f"not said: {what}", not pg.is_visible("#mx-call"))
            mx.clear()
            mx.update(was)
        # The window before Add or Replace says what changes
        for what, change, want in (
                ("Add", {"file": False, "included": False, "current": False,
                         "wraps": [], "missing": None,
                         "wrap_wanted": ["PRINT_END", "CANCEL_PRINT"]},
                 "Adds two files to the printer's configuration. A picture "
                 "is then taken at the start of PRINT_END and CANCEL_PRINT, "
                 "before the print head parks. Printer may restart."),
                ("Add, the printer's macros not known now",
                 {"file": False, "included": False, "current": False,
                  "wraps": [], "missing": None, "wrap_wanted": None},
                 "For a picture before the print head parks. Printer may "
                 "restart."),
                ("Replace, older macros", {
                    "current": False, "compare": "older", "wraps": [],
                    "printer_version": 3, "missing": None,
                    "wrap_wanted": ["END_PRINT"]},
                 "The printer's older macros (v3) are replaced with this "
                 "Pushraker's (v4). A picture is then taken at the start "
                 "of END_PRINT, before the print head parks. Printer may "
                 "restart."),
                ("Replace, the printer's own macros changed", {
                    "wrap_wanted": ["PRINT_END", "CANCEL_PRINT"],
                    "missing": []},
                 "The printer's own macros have changed. A picture is then "
                 "taken at the start of PRINT_END and CANCEL_PRINT, before "
                 "the print head parks. Printer may restart."),
                ("Replace, the wrappers' include isn't there", {
                    "wrap_included": False, "missing": []},
                 "The printer's own macros have changed. A picture is then "
                 "taken at the start of CANCEL_PRINT, before the print head "
                 "parks. Printer may restart.")):
            was = dict(mx)
            mx.update(change)
            opened(pg, url)
            tab(pg, "general")
            pg.click("#mx-btn")
            settle(pg, 400)
            said = pg.inner_text("#pr-modal-text")
            check(f"the window before {what}: what changes, by the "
                  "macros' names", said == want, said)
            pg.click("#pr-modal-no")
            mx.clear()
            mx.update(was)
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.terminate()
        srv.wait(10)


def serve_empty():
    """Standalone without a printer: this file started with --empty."""
    from fakeweb import TestClient, TestServer
    from pushraker.standalone import host

    async def run():
        client = TestClient(TestServer(host.Host(tempfile.mkdtemp()).app()))
        await client.start_server()
        print(client.make_url("/"), flush=True)
        await parts.pause(3600)
    asyncio.run(run())


def test_home_page(p):
    print("Standalone before its first printer")
    srv = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--empty"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    b = page.browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)[:300]))
        opened(pg, url)
        # An address nothing listens at
        pg.evaluate("document.getElementById('hm-addr').value = "
                    f"'127.0.0.1:{page.free_port()}'")
        tab(pg, pg.evaluate("document.querySelector('#hm-add').closest("
                            "'[data-panel]').dataset.panel"))
        if not pg.is_visible("#hm-addr"):
            pg.evaluate("""() => { for (const s of document
                .querySelectorAll('[data-panel] select')) for (const o of
                s.options) if (/manual/i.test(o.value + o.text)) {
                s.value = o.value;
                s.dispatchEvent(new Event('change', {bubbles: true})); } }""")
            settle(pg, 300)
        pg.evaluate("document.getElementById('hm-add').click()")
        settle(pg, 2500)
        said = pg.inner_text("#hm-addout")
        check("nothing at the address", "No printer answered at this "
              "address." in said, said)
        shot(pg, "19-no-printer", "#hm-addout")

        # A backup without a printer
        path = os.path.join(tempfile.mkdtemp(), "mine.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"pushraker_backup": 2, "printers": []}, f)
        pg.route("**/api/backup/read", lambda r: r.fulfill(
            json={"printers": [], "destinations": []}))
        tab(pg, pg.evaluate("document.querySelector('#hm-rs-file').closest("
                            "'[data-panel]').dataset.panel"))
        pg.set_input_files("#hm-rs-file", path)
        settle(pg, 700)
        said = pg.inner_text("body")
        check("Restore, a file without a printer: where to go next",
              "⚠️ mine.json has no printer in it. Add a printer first, then "
              "restore under Pushraker › General." in said, said[-600:])
        shot(pg, "01-restore")

        # Tailscale isn't installed
        tab(pg, pg.evaluate("document.querySelector('#ts-status').closest("
                            "'[data-panel]').dataset.panel"))
        settle(pg, 900)
        said = pg.inner_text("#ts-status")
        check("Tailscale, not there: both steps", said == "Install Tailscale "
              "(step 1), then run the command in step 2.", said)
        shot(pg, "05-tailscale", "#ts-status")

        # The question about the macros
        asked = pg.evaluate("""async () => { let said = '';
            await Onboard.ask({name: 'Martha', model: 'Voron'},
                async (t, html) => { const d = document.createElement('p');
                    d.innerHTML = html; said = d.textContent; });
            return said; }""")
        check("the macros are an offer, which says what changes", asked ==
              "Pushraker can add macros to Martha: a picture is then taken "
              "at the start of its print-end and cancel macros, before the "
              "print head parks. Printer may restart. Learn more", asked)
        if SHOTS:
            # (in the page's own box, as its ask() shows it)
            pg.evaluate("""() => { Onboard.ask({name: 'Martha', model:
                'Voron'}, async (t, html) => {
                const box = document.getElementById('hm-mq');
                box.querySelector('h3').textContent = t;
                box.querySelector('p').innerHTML = html;
                box.classList.add('open'); }); }""")
            settle(pg, 500)
            shot(pg, "20-macros")
        check("no script error", not errors, errors)
    finally:
        b.close()
        srv.terminate()
        srv.wait(10)


def main():
    i18n.set_language("en")
    test_titles()
    test_page_texts()
    test_files()
    test_upgrade()
    test_macros()
    test_start_line()
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page.browser(p).close()
    except Exception as e:
        print(f"the pages: skipped ({str(e)[:80]})")
        page.must_run()
        return
    with sync_playwright() as p:
        test_printer_page(p)
        test_home_page(p)


if __name__ == "__main__":
    if "--empty" in sys.argv:
        serve_empty()
    main()
    print(f"{page._passes} passed, {page._failures} failed")
    sys.exit(1 if page._failures else 0)
