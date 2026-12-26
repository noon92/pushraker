#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings pages in a real browser: what is typed is what is saved
(or it is said why not), and an answer that comes late isn't shown as
something else's.

    python3 tests/test_page_saves.py [part of a test's name]

Needs Playwright and a Chrome or Chromium, as test_settings_page.py does;
skipped, and said so, without them."""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_settings_page as P  # noqa: E402
from test_settings_page import check  # noqa: E402

PIXEL = ("data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAA"
         "AIBRAA7")
MR_SAID = "#mr-modal .nt-live-msg"
CONFIG = """at => fetch(at + '/server/pushraker/config')
    .then(r => r.json()).then(d => d.result)"""


def page(b, url, errors):
    """The page open, past the first visit's notice."""
    pg = b.new_page(viewport={"width": 1280, "height": 900})
    pg.on("pageerror", lambda e: errors.append((e.stack or str(e))[:400]))
    pg.goto(url)
    pg.wait_for_timeout(2500)
    if pg.locator("[data-a=agree]").count():
        pg.click("[data-a=agree]")
        pg.wait_for_timeout(1200)
    return pg


def tab(pg, name):
    pg.evaluate("t => document.querySelector(`.tb-tab[data-tab='${t}']`)"
                ".click()", name)
    pg.wait_for_timeout(400)


def close_run(pg):
    """The console closed, once it can be (and Notifications disabled)."""
    pg.wait_for_selector("#pr-run-close:enabled", timeout=30000)
    text = pg.inner_text("#pr-console")
    pg.click("#pr-run-close")
    pg.wait_for_timeout(700)
    if pg.locator("#en-modal.open").count():
        pg.click("#en-no")
    return text


def save(pg):
    pg.click("#pr-save")
    pg.wait_for_timeout(500)
    return close_run(pg)


# ---- on a printer ------------------------------------------------------
def test_start_card(b, url, errors):
    """A new destination: a card with what its type is, in place of the
    small Guide link, until it is saved with everything it needs."""
    print("A new destination's guide card")
    state = ("() => [document.getElementById('ds-start').offsetParent !== "
             "null, document.getElementById('ds-guide-link').offsetParent "
             "!== null, document.querySelector('#ds-start b').innerText]")
    pg = page(b, url, errors)
    pg.click(".ds-add")
    pg.wait_for_timeout(300)
    types = pg.evaluate("[...document.querySelectorAll('#ds-type option')]"
                        ".map(o => o.value).filter(Boolean)")
    bad = []
    for t in types:
        pg.select_option("#ds-type", t)
        got = pg.evaluate(state)
        if got[:2] != [True, False] or not pg.inner_text("#ds-start small"):
            bad.append((t, got))
    check("every type has its few words", types and not bad, bad)
    pg.select_option("#ds-type", "bark")
    save(pg)
    check("saved without its key: the card stays", pg.evaluate(state)
          == [True, False, "Bark configuration guide"], pg.evaluate(state))
    pg.fill("#nt-sv-secret", "FAKEfakeFAKEfake00")
    check("...also while the key is typed", pg.evaluate(state)[0])
    save(pg)
    pg.wait_for_timeout(400)
    check("saved with it: the small link is back", pg.evaluate(state)[:2]
          == [False, True], pg.evaluate(state))
    pg.close()


def test_disk_stored(b, url, errors):
    """A limit in the file that can't be used: what is used is said."""
    print("Disk almost full's limit in the file can't be used")
    pg = page(b, url, errors)

    def bad(r):
        got = r.fetch()
        d = got.json()
        d["result"]["meta"].update(
            disk_auto=163, stored_error="Too low", stored_problem={
                "message": "Too low", "field": "disk_limit", "dest": "",
                "value": "40", "using": ""})
        r.fulfill(response=got, json=d)
    pg.route("**/server/pushraker/config*", bad)
    pg.reload()
    pg.wait_for_timeout(2500)
    said = pg.locator("#nt-stored-error").text_content()
    check("the disk's own limit, in MB", "using 163 MB" in said
          and "keep 163 MB" in said, said)
    pg.unroute_all()


def test_email_port(b, url, errors):
    """An Email destination's port emptied: said, and shown as it is
    saved, not as 587."""
    print("An Email destination without its port")
    pg = page(b, url, errors)
    pg.click(".ds-add")
    pg.wait_for_timeout(400)
    pg.select_option("#ds-type", "email")
    pg.wait_for_timeout(300)
    check("a new one: 587 to begin with",
          pg.input_value("#nt-email-port") == "587")
    pg.fill("#nt-email-host", "smtp.example.org")
    pg.fill("#nt-email-from", "a@example.org")
    pg.locator("#dp-table input[data-chan-dest]:visible").first.fill(
        "b@example.org")
    pg.fill("#nt-email-port", "")

    def saved():
        return pg.evaluate(CONFIG, "")["destinations"][0]
    save(pg)
    got = (pg.input_value("#nt-email-port"), "nt-live-bad" in (
        pg.get_attribute("#nt-email-port", "class")),
        pg.is_visible("#pr-dest-bad"))
    check("saved without a port: the box is empty as saved, outlined, "
          "and said above the buttons", got == ("", True, True), got)
    pg.fill("#nt-email-port", "587")
    pg.wait_for_timeout(300)
    check("...587 typed: a change to save", pg.is_visible("#pr-unsaved"))
    save(pg)
    d = saved()
    check("...and saved: nothing wrong with it any more",
          d["email_port"] == 587 and not d.get("problem")
          and not pg.is_visible("#pr-dest-bad"),
          (d["email_port"], d.get("problem")))
    # The server's name the same way: Gmail's isn't filled in by itself
    pg.fill("#nt-email-host", "")
    save(pg)
    got = (pg.input_value("#nt-email-host"), saved()["email_host"])
    check("its server emptied and saved: empty on the page too",
          got == ("", ""), got)
    # The recipients as 0.4's versions stored them, with the destination
    # (not the first one, whose form is filled in as the page opens)
    put = """async more => {
        const at = '/server/pushraker/config';
        const c = (await (await fetch(at)).json()).result;
        delete c.meta;
        const mail = c.destinations.find(d => d.type === 'email');
        mail.email_to = 'a@example.org, b@example.org';
        c.destinations = more.concat(mail);
        await fetch(at, {method: 'POST', body: JSON.stringify(c)});
    }"""
    pg.evaluate(put, [{"id": "dhook", "type": "webhook", "name": "Hook",
                       "webhook_url": "https://hook.example.org/x"}])
    pg.reload()
    pg.wait_for_timeout(2500)
    tab(pg, "general")
    pg.evaluate("[...document.querySelectorAll('.tb-tab[data-tab=dest]')]"
                ".find(t => t.innerText.trim() === 'Email').click()")
    pg.wait_for_timeout(400)
    got = (pg.input_value("#nt-email-from"), pg.is_visible("#pr-unsaved"))
    check("two recipients from an earlier version: opening its tab "
          "changes nothing", got == ("a@example.org", False), got)
    pg.evaluate(put, [])
    pg.reload()
    pg.wait_for_timeout(2500)
    tab(pg, "dest")
    pg.click("#ds-remove")
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    pg.click("#pr-danger-yes")
    close_run(pg)
    pg.close()


def test_hours(b, url, errors):
    """A maintenance reminder's hours already printed; Export says what
    it left out."""
    print("Hours already printed since a job was last done")
    pg = page(b, url, errors)
    tab(pg, "general")

    def window(name="", every="", used=None):
        if name:
            if pg.is_hidden("#mr-name"):
                pg.select_option("#mr-job", "other")
            pg.fill("#mr-name", name)
            pg.fill("#mr-every", every)
        if used is not None:
            pg.fill("#mr-used", used)
        pg.click("#mr-ok")
        pg.wait_for_timeout(150)

    def counts():
        return [x.strip().split(" hour")[0] for x in
                pg.locator("#mr-list .mr-count").all_inner_texts()]
    pg.click("#mr-add")
    check("its box is empty, and may stay empty",
          pg.input_value("#mr-used") == ""
          and not pg.get_attribute("#mr-used", "placeholder"))
    window("Grease", "300")
    pg.click("#mr-add")
    window("Belts", "500", "1.5")
    check("1.5: outlined, and said", pg.is_visible(MR_SAID)
          and "nt-live-bad" in pg.get_attribute("#mr-used", "class")
          and "from 0 to" in pg.inner_text(MR_SAID),
          pg.inner_text(MR_SAID))
    window(used="120")
    check("the list shows them", counts() == ["0 of 300", "120 of 500"],
          counts())
    save(pg)
    check("...saved too", counts() == ["0 of 300", "120 of 500"], counts())
    pg.locator("[data-mr-edit]").nth(1).click()
    was = pg.input_value("#mr-used")
    window("Belts", "600")
    pg.locator("[data-mr-edit]").nth(0).click()
    window(used="200")
    save(pg)
    check("changed: left empty it keeps its count, typed in it is that",
          (was, counts()) == ("", ["200 of 300", "120 of 600"]),
          (was, counts()))
    # (one deleted stays in its place, with Undo for its buttons)
    pg.locator("[data-mr-del]").nth(1).click()
    pg.locator("[data-mr-del]").nth(0).click()
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    pg.click("#pr-danger-yes")
    close_run(pg)

    print("Export, of a notification whose text sets its topic")
    tab(pg, "stock")
    pg.evaluate("document.querySelector('tr[data-row=complete] .nt-data "
                "button').click()")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    pg.wait_for_timeout(1000)
    pg.fill("#pr-t-title", "{% set topic = 'mine' %}Done")
    pg.wait_for_timeout(1200)
    with pg.expect_download() as got:
        pg.click("#nx-send")
    with open(got.value.path(), encoding="utf-8") as f:
        text = json.load(f)["notification"]["title"]
    pg.wait_for_timeout(300)
    check("the file is without the line, and the window says so",
          text == "Done" and pg.is_visible("#pr-block-pop")
          and "topic" in pg.inner_text("#pr-block-pop"),
          (text, pg.inner_text("#pr-block-pop")))
    pg.close()


def test_jobs(b, url, errors):
    """A reminder's job: chosen in the list, or typed after Other…."""
    print("A maintenance reminder's job")
    pg = page(b, url, errors)
    tab(pg, "general")

    def names():
        return pg.locator("#mr-list .mr-name").all_inner_texts()

    def focus():
        return pg.evaluate("document.activeElement.id")

    def shown():
        return pg.is_visible("#mr-job"), pg.is_visible("#mr-name")
    pg.click("#mr-add")
    lines = pg.locator("#mr-job option").all_text_contents()
    check("a drop-down, nothing chosen, Other… last",
          shown() == (True, False) and focus() == "mr-job"
          and pg.input_value("#mr-job") == "" and lines[-1] == "Other…"
          and "Grease the rails" in lines, lines)
    pg.fill("#mr-every", "300")
    pg.click("#mr-ok")
    check("nothing chosen: outlined, said, and the drop-down has the focus",
          "nt-live-bad" in pg.get_attribute("#mr-job", "class")
          and pg.inner_text(MR_SAID) == "Choose a job"
          and focus() == "mr-job", pg.inner_text(MR_SAID))
    pg.select_option("#mr-job", label="Tighten the belts")
    check("no hours suggested", pg.input_value("#mr-every") == "300"
          and pg.input_value("#mr-used") == "")
    pg.click("#mr-ok")
    # Other…, by keyboard alone
    pg.click("#mr-add")
    pg.keyboard.press("End")
    pg.wait_for_timeout(100)
    check("End on the keyboard: Other…, a text box with the focus",
          shown() == (False, True) and focus() == "mr-name", (shown(),
                                                              focus()))
    check("...still named Job for a screen reader",
          pg.get_by_label("Job", exact=True).get_attribute("id")
          == "mr-name")
    pg.keyboard.type("Feed the cat")
    pg.keyboard.press("Tab")
    check("...then the chevron, with a name of its own",
          focus() == "mr-to-list" and bool(pg.get_attribute(
              "#mr-to-list", "aria-label")))
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(200)
    check("...which brings the list back", shown() == (True, False)
          and focus() == "mr-job" and pg.is_visible("#mr-modal"), shown())
    pg.evaluate("document.activeElement.blur()")
    pg.select_option("#mr-job", "other")
    check("Other… again: what was typed is there",
          pg.input_value("#mr-name") == "Feed the cat")
    pg.fill("#mr-every", "50")
    pg.fill("#mr-name", "  ")
    pg.click("#mr-ok")
    check("an empty text box: said", pg.inner_text(MR_SAID)
          == "Enter a job" and focus() == "mr-name")
    pg.fill("#mr-name", "Feed the cat")
    pg.click("#mr-ok")
    check("both in the list", names() == ["Tighten the belts",
                                          "Feed the cat"], names())
    save(pg)
    kept = pg.evaluate(CONFIG, "")["reminders"]
    check("saved as the plain names", [r["name"] for r in kept]
          == names() and all(set(r) == {"id", "name", "every", "used"}
                             for r in kept), kept)
    pg.locator("[data-mr-edit]").nth(0).click()
    check("Edit: one of the list opens as the drop-down",
          shown() == (True, False) and pg.locator(
              "#mr-job option:checked").text_content()
          == "Tighten the belts")
    pg.click("#mr-ok")
    check("...and nothing changed by looking",
          not pg.locator("#mr-list .q-tag").count())
    pg.locator("[data-mr-edit]").nth(1).click()
    check("...one with a name of its own as the text box",
          shown() == (False, True)
          and pg.input_value("#mr-name") == "Feed the cat")
    pg.click("#mr-cancel")

    print("Maintenance due's buttons in its editor")
    tab(pg, "stock")
    pg.evaluate("document.querySelector('tr[data-row=maintenance] .nt-data "
                "button').click()")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    pg.wait_for_timeout(1000)

    def chips():
        return [x.strip() for x in pg.locator(
            "#nb-chips > *").all_inner_texts()]
    got = chips()
    check("the maker's page, then the list", got[1:] == [
        "Maintenance guide", "Maintenance"], got)
    check("...its address is the U1's", "wiki.snapmaker.com" in (
        pg.locator("#nb-chips > *").nth(1).get_attribute("href") or ""))
    pg.select_option("[data-nb='1']", "none")
    pg.wait_for_timeout(100)
    check("another choice for the second button: that one",
          chips()[1:] == ["", "Maintenance"], chips())
    pg.close()


def test_minutes(b, url, errors):
    """Send every # minutes: a number it can't be isn't replaced."""
    print("A custom notification every # minutes")
    pg = page(b, url, errors)
    tab(pg, "custom")
    pg.click("#nt-add-custom")
    pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
    pg.wait_for_timeout(1000)
    pg.fill("#pr-cname", "my_note")
    pg.fill("#pr-t-title", "T")
    pg.select_option("#pr-repeat", "minutes")
    said = []
    for typed in ("0", "2880", "", "30"):
        pg.fill("#pr-rmin", typed)
        pg.wait_for_timeout(1200)
        said.append(("pr-bad" in (pg.get_attribute("#pr-rmin", "class")
                                  or ""),
                     pg.locator("#pr-repeat-line + .nt-live-msg",
                                has_text="1 to 1440").count() == 1))
    check("0, 2880 and nothing: outlined and said; 30: not",
          said == [(True, True)] * 3 + [(False, False)], said)
    pg.fill("#pr-rmin", "0")
    pg.click("#pr-data-ok")
    pg.wait_for_timeout(2000)
    check("Save with 0: the editor stays open, and says why",
          pg.is_visible("#pr-data")
          and "1 to 1440" in pg.inner_text("#pr-block-pop"))
    # Another choice: the box is hidden, and what's in it with it
    if pg.is_visible("#pr-data"):
        pg.select_option("#pr-repeat", "job")
        pg.click("#pr-data-ok")
        pg.wait_for_timeout(2000)
    check("...another choice instead: Save closes it",
          not pg.is_visible("#pr-data"))
    save(pg)
    got = [(c["name"], c["repeat"], c["repeat_minutes"])
           for c in pg.evaluate(CONFIG, "")["custom"]]
    check("...and it's saved, with the usual minutes",
          got == [("my_note", "job", 10)], got)
    pg.close()


def test_disk_limit(b, url, errors):
    """Disk almost full's limit: one it can't be is said and outlined, and
    isn't replaced; a very small disk's own is right as it is."""
    print("Disk almost full: a limit it can't be")
    disk = {}

    def config(route):
        # (a save's answer too)
        got = route.fetch()
        d = got.json()
        if "meta" in (d.get("result") or {}):
            d["result"]["meta"].update(disk)
        route.fulfill(response=got, json=d)
    box = "#nt-disk-full"

    def opened(auto, total):
        disk.update(disk_auto=auto, disk_total=total)
        pg = page(b, "about:blank", errors)
        pg.route("**/server/pushraker/config*", config)
        pg.goto(url)
        pg.wait_for_timeout(2500)
        if pg.locator("[data-a=agree]").count():
            pg.click("[data-a=agree]")
            pg.wait_for_timeout(1200)
        tab(pg, "stock")
        return pg

    def stored():
        return pg.evaluate(CONFIG, "")["disk_limit"]
    pg = opened(32, 128)
    was = pg.input_value(box)
    tab(pg, "general")
    pg.fill("#nt-name", "Small")
    pg.click("#pr-save")
    pg.wait_for_timeout(700)
    ran = pg.locator("#pr-run.open").count()
    check("a disk of 128 MB: its own limit, 32 MB, keeps nothing from being "
          "saved", was == "32 MB" and ran, (was, ran))
    if ran:
        close_run(pg)
    pg.close()
    pg = opened(500, 30000)
    for text in ("abc", "", "100", "1%", "95%"):
        pg.fill(box, text)
        typed = "nt-live-bad" in pg.get_attribute(box, "class")
        pg.click("#pr-save")
        pg.wait_for_timeout(700)
        ran = pg.locator("#pr-run.open").count()
        if ran:
            close_run(pg)
        check(f"{text or 'empty'}: outlined as it is typed, not saved, and "
              "still in its box", typed and not ran and not stored()
              and pg.input_value(box) == text,
              (typed, ran, stored(), pg.input_value(box)))
    pg.set_viewport_size({"width": 375, "height": 812})
    wide = pg.evaluate("document.scrollingElement.scrollWidth - innerWidth")
    cut = pg.evaluate("""() => { const m = document.querySelector(
        '#nt-disk-full + .nt-live-msg'), t = m.closest('td');
        return [...m.getClientRects()].some(r => r.right > t
            .getBoundingClientRect().right || r.left < 0); }""")
    check("...on a phone, nothing wider than the screen, and what is wrong "
          "is said in full", wide <= 0 and not cut, (wide, cut))
    pg.set_viewport_size({"width": 1280, "height": 900})
    pg.fill(box, "5 %")
    save(pg)
    check("one it can be is saved", stored() == "5%"
          and pg.input_value(box) == "5%", (stored(), pg.input_value(box)))
    pg.close()
    # (the printer's disk not seen yet: what was chosen is shown)
    pg = opened(None, None)
    pg.fill(box, "60")
    save(pg)
    check("the disk's size not known yet: the box shows what is saved",
          stored() == "60" and pg.input_value(box) == "60 MB",
          (stored(), pg.input_value(box)))
    pg.close()


def test_late_answers(b, url, errors):
    """History, its pictures and the editor's: an answer that comes late
    isn't shown as another's."""
    print("Late answers")
    pg = page(b, url, errors)
    held = {}

    def entry(i, title, rid, **send):
        return {"id": i, "time": 1700000000, "title": title, "body": "",
                "rid": rid, "sends": [dict({
                    "type": "email", "name": "Email", "ok": True,
                    "title": title, "body": ""}, **send)]}

    def history(route):
        if route.request.method == "POST":
            body = route.request.post_data_json
            if body.get("id") == "a" and "picture" not in held:
                held["picture"] = route
                return None
            return route.fulfill(json={"result": {
                "image": PIXEL + "#" + str(body.get("id"))}})
        ask = "sys" if "filter=sys" in route.request.url else "own"
        rows = [entry("s", "SYSTEM", "pushraker_error")] if ask == "sys" \
            else [entry("a", "FIRST", "complete", picture="a.jpg"),
                  entry("b", "SECOND", "complete", picture="b.jpg")]
        body = {"result": {"entries": rows, "page": 0, "pages": 1,
                           "count": len(rows), "counts": {"sys": 1, "own": 2},
                           "totals": {"count": 3, "size": 10}, "keep": 50,
                           "mb": 5}}
        if ask == "sys":
            held["sys"] = (route, body)
            return None
        return route.fulfill(json=body)
    pg.route("**/server/pushraker/history*", history)
    tab(pg, "history")
    pg.wait_for_timeout(800)
    pg.select_option("#hi-filter", "sys")
    pg.wait_for_timeout(200)
    pg.select_option("#hi-filter", "own")
    pg.wait_for_timeout(500)
    held["sys"][0].fulfill(json=held["sys"][1])
    pg.wait_for_timeout(500)
    got = (pg.input_value("#hi-filter"), pg.inner_text("#hi-grid"))
    check("History, two filters one after the other, the first's answer "
          "last: the list is the second's", got[0] == "own"
          and "FIRST" in got[1] and "SYSTEM" not in got[1], got)
    # Two notifications opened one after the other
    pg.evaluate("document.querySelector(\".tb-tab[data-tab='history']\")"
                ".click()")
    pg.select_option("#hi-filter", "")
    pg.wait_for_timeout(500)
    pg.evaluate("document.querySelector('[data-hi=\"0\"]').click()")
    pg.wait_for_timeout(300)
    pg.click("#hi-close")
    pg.evaluate("document.querySelector('[data-hi=\"1\"]').click()")
    pg.wait_for_timeout(300)
    held["picture"].fulfill(json={"result": {"image": PIXEL + "#a"}})
    pg.wait_for_timeout(500)
    src = pg.get_attribute("#hi-vimg", "src") or ""
    check("...the first one's picture arrives while the second is open: "
          "the second keeps its own", src.endswith("#b"), src[-5:])
    pg.click("#hi-close")
    pg.unroute_all()

    # The editor: the thumbnail of a notification closed meanwhile
    first, second = pg.evaluate("""() => fetch('/server/pushraker/config')
        .then(r => r.json()).then(d => d.result.meta.templates.filter(t =>
        t.images.includes('graphic') && document.querySelector(
        `[data-tpl='${t.key}']`)).map(t => t.key).slice(0, 2))""")

    def picture(route):
        body = route.request.post_data_json
        if body.get("image") != "graphic":
            return route.fulfill(json={"result": {"image": PIXEL}})
        if body["key"] == first:
            held["thumb"] = route
            return None
        return route.fulfill(json={"result": {
            "image": PIXEL + "#" + body["key"]}})
    pg.route("**/server/pushraker/preview_image*", picture)
    tab(pg, "stock")
    for key in (first, second):
        pg.evaluate("k => document.querySelector(`[data-tpl='${k}']`)"
                    ".click()", key)
        pg.wait_for_selector("#pr-data.open:not(.pr-ed-loading)")
        pg.wait_for_timeout(1500)
        if key == first:
            P.close_editor(pg)
    held["thumb"].fulfill(json={"result": {"image": PIXEL + "#wrong"}})
    pg.wait_for_timeout(500)
    bg = pg.evaluate("document.querySelector('#pr-imgs [data-img=graphic] "
                     ".pr-th').style.backgroundImage")
    check("the editor: a picture asked for by the notification open before "
          "isn't put on this one's button", "#" + second in bg, bg[-40:])
    P.close_editor(pg)
    pg.close()


def test_camera_again(b, url, errors):
    """The editor's camera picture is a new one each time it opens."""
    print("The editor's camera picture")
    pg = page(b, url, errors)
    asked = []
    pg.on("request", lambda r: asked.append(1) if r.method == "POST"
          and "preview_image" in r.url
          and r.post_data_json.get("image") == "camera" else None)
    pg.select_option("#nt-camera", "case")
    tab(pg, "stock")
    n = []
    for _ in range(2):
        P.open_editor(pg, "complete")
        pg.wait_for_timeout(1500)
        n.append(len(asked))
        P.close_editor(pg)
    check("opened twice with the default camera: a picture taken each "
          "time", 0 < n[0] < n[1], n)
    # A slow camera: its room is there from the start, and nothing moves
    sizes = pg.evaluate("""() => fetch('/server/pushraker/config')
        .then(r => r.json()).then(d => d.result.meta.cameras)""")
    check("each camera's picture: its width and height are known",
          sizes["case"].get("size") == [480, 480]
          and sizes["nozzle"].get("size") == [480, 480], sizes)

    def slow(route):
        pg.wait_for_timeout(1500)
        route.fallback()
    pg.route("**/server/pushraker/preview_image*", slow)
    where = """() => ['pr-prev', 'nb-under', 'pr-data-title', 'pr-imgs',
        'pr-data-ok'].map(i => { const r = document.getElementById(i)
        .getBoundingClientRect(); return [r.top, r.height].map(Math.round);
        }).concat([[document.querySelectorAll('.pr-room .mini-spin').length,
        document.querySelectorAll('#pr-prev-in img').length]])"""
    for width in (1200, 390):
        pg.set_viewport_size({"width": width, "height": 900})
        P.open_editor(pg, "complete")
        pg.wait_for_selector(".pr-room .mini-spin", state="attached")
        before = pg.evaluate(where)
        if os.environ.get("SHOTS"):
            pg.screenshot(path=f"{os.environ['SHOTS']}/waits-{width}.png")
        pg.wait_for_selector("#pr-prev-in img", state="attached")
        pg.wait_for_timeout(300)
        after = pg.evaluate(where)
        check(f"{width} px: the picture comes late: nothing moves",
              before[:-1] == after[:-1] and before[-1] == [1, 0]
              and after[-1] == [0, 1], (before, after))
        P.close_editor(pg)
    pg.close()


def versions_closed(pg, url, path, wrap):
    """A plugin's Settings closed while Install another version waits for
    its list: it stays closed, and what was changed in it isn't lost."""
    def versions(route):
        if (route.request.post_data_json or {}).get("action") != "versions":
            return route.continue_()
        held.append(route)
    held = []
    listed = {"versions": [{"version": "0.0.1", "ok": True}], "error": ""}
    pg.evaluate("""() => document.querySelector(['hm-plugins', 'plugins']
        .map(t => `.tb-tab[data-tab='${t}']`).join()).click()""")
    pg.wait_for_timeout(700)

    def press(text):
        pg.locator(".px-row:visible", has_text="CodeMirror").locator(
            "button", has_text=text).first.click()
        pg.wait_for_timeout(400)
    if pg.locator(".px-row:visible", has_text="CodeMirror").locator(
            "button", has_text="Settings").count() == 0:
        press("Install")
        save(pg)
        pg.wait_for_timeout(1000)
    pg.route(path, versions)
    for how in ("Done", "Escape"):
        held.clear()
        press("Settings")
        pg.click("#pr-danger-extra .px-gear-auto input")
        pg.focus(".pr-left")
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(300)
        if how == "Done":
            pg.click("#pr-danger-yes")
        else:
            pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        for n in range(2):          # (when it was asked for twice)
            for r in held[n:n + 1]:
                r.fulfill(json={"result": listed} if wrap else listed)
            pg.wait_for_timeout(700)
        pg.wait_for_timeout(500)
        got = (len(held), pg.locator("#pr-danger.open").count(),
               pg.is_visible("#pr-unsaved"))
        check(f"closed with {how} meanwhile: no window opens, and what was "
              f"changed {'waits' if how == 'Done' else 'does not wait'} for "
              "Save & Apply", got == (1, 0, how == "Done"), got)
        for _ in range(3):
            if pg.locator("#pr-danger.open").count():
                pg.keyboard.press("Escape")
                pg.wait_for_timeout(300)
        if pg.is_visible("#pr-unsaved"):
            pg.click("#pr-close")
            pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
            pg.click("#pr-discard-yes")
            pg.wait_for_timeout(500)
    # Left open: the list takes its place
    held.clear()
    press("Settings")
    pg.click(".pr-left")
    pg.wait_for_timeout(300)
    for r in held:
        r.fulfill(json={"result": listed} if wrap else listed)
    pg.wait_for_timeout(500)
    check("left open: the versions take its place",
          pg.is_visible(".px-ver-list select"))
    pg.unroute_all()
    pg.click("#pr-danger-no")
    pg.wait_for_timeout(400)
    pg.click("#pr-danger-no")


def test_versions_closed(b, url, errors):
    print("Install another version, Settings closed before its list is there")
    pg = page(b, url, errors)
    versions_closed(pg, url, "**/server/pushraker/extensions*", True)
    pg.close()


# ---- standalone, two printers --------------------------------------------
def test_status(pg, url):
    """A printer that was off when the page was loaded."""
    print("Standalone: a printer connected since the page was loaded")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    pg.evaluate("""() => { const p = window.PUSHRAKER_PRINTERS.find(
        x => x.id === 'alpha'); p.connected = false; p.error = 'no answer';
        p.offline_since = 1700000000; }""")

    def there_and_back():
        for pid in ("beta", "alpha"):
            pg.click(f"[data-printer-dot='{pid}']")
            pg.wait_for_timeout(1200)
        return pg.inner_text("#nt-harness"), pg.is_visible("#nt-offline")
    off = there_and_back()
    check("not connected: said on its General tab",
          "no answer" in off[0] and off[1], off)
    pg.evaluate("window.__statLines()")
    pg.wait_for_timeout(700)
    now = pg.inner_text("#nt-harness"), pg.is_visible("#nt-offline")
    check("connected since: not said any more",
          "no answer" not in now[0] and now[0] and not now[1], now)
    on = there_and_back()
    check("...nor when its page is drawn again",
          "no answer" not in on[0] and on[0] and not on[1], on)


def test_macros_wait(pg, url):
    """Macros in the printer's folder, Klipper not restarted since."""
    print("Standalone: macros added that Klipper hasn't got yet")
    m = {"file": True, "included": True, "current": True, "compare": "",
         "version": 5, "printer_version": 5, "elsewhere": False,
         "old_include": False, "running": None, "console": True,
         "wraps": [], "wrap_wanted": [], "missing": []}
    said = []
    for loaded in (False, True):
        pg.route("**/api/printers/alpha/macros", lambda r: r.fulfill(
            json=dict(m, loaded=loaded, running=5 if loaded else None)))
        pg.goto(url + "p/alpha/")
        pg.wait_for_timeout(2500)
        said.append((pg.inner_text("#mx-status"), pg.inner_text("#mx-btn")))
        pg.unroute_all()
    check("said on the General tab, and only until it has them",
          said == [("Takes effect when Klipper restarts.", "Remove macros"),
                   ("", "Remove macros")], said)


def test_webhooks(pg, url):
    """Incoming webhooks: a printer's own only."""
    print("Standalone: incoming webhooks, another printer opened")
    pg.evaluate("""() => fetch('/p/alpha/server/pushraker/hooks', {method:
        'POST', headers: {'Content-Type': 'application/json'}, body:
        JSON.stringify({add: 'alphahook'})})""")
    held = []

    def slow(route):
        held.append(route)
    pg.route("**/p/alpha/server/pushraker/hooks*", slow)
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    pg.click("[data-printer-dot='beta']")
    pg.wait_for_timeout(1500)
    for r in held:
        r.continue_()
    pg.wait_for_timeout(1000)
    got = pg.evaluate("[window.PUSHRAKER_PRINTER, document.getElementById("
                      "'nt-hooks').innerText]")
    check("one printer's webhooks arriving late aren't listed on another's "
          "page", held and got[0] == "beta" and "alphahook" not in got[1],
          got)
    pg.unroute_all()
    # The other printer's can't be read: the first one's don't stay
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    here = pg.inner_text("#nt-hooks")
    pg.route("**/p/beta/server/pushraker/hooks*", lambda r: r.fulfill(
        status=400, json={"error": {"message": "no answer"}}))
    pg.click("[data-printer-dot='beta']")
    pg.wait_for_timeout(1500)
    got = pg.inner_text("#nt-hooks")
    check("...nor left there when the other's can't be read",
          "alphahook" in here and "alphahook" not in got, (here, got))
    pg.unroute_all()


def test_reset_unread(pg, url):
    """Reset, when Pushraker's settings can't be read."""
    print("Standalone: Reset, with its settings unread")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    tab(pg, "backup")
    pg.route("**/api/printers", lambda r: r.fulfill(
        status=500, json={"error": {"message": "try again"}}))
    pg.click("#rs-open")
    pg.wait_for_timeout(1500)
    got = pg.is_visible("#rs-modal"), pg.inner_text("#rs-status")
    check("the box doesn't open, and why is said",
          not got[0] and "try again" in got[1], got)
    pg.unroute_all()
    if got[0]:
        return
    pg.click("#rs-open")
    pg.wait_for_timeout(1500)
    check("...read: it opens", pg.is_visible("#rs-modal"))


def test_tailscale_list(pg, url):
    """The Tailscale tab's printers follow what was added."""
    print("Standalone: the Tailscale tab after a printer was added")
    rows = []
    pg.route("**/api/tailscale*", lambda r: r.fulfill(json={
        "site": 7, "socket": False, "printers": rows,
        "command_rest": "tailscale set", "advertised": []}))
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    tab(pg, "hm-tailscale")
    none = pg.inner_text("#ts-list")
    rows.append({"id": "alpha", "name": "Alpha", "ip": "192.0.2.5",
                 "on": True, "port": 80, "route": "fd7a::1/128",
                 "via": "192-0-2-5-via-7"})
    # (as after Save & Apply)
    pg.evaluate("window.PushrakerHome.reload()")
    pg.wait_for_timeout(1500)
    got = pg.inner_text("#ts-list")
    check("No printers yet. goes, the printer is listed, without loading "
          "the page again", "No printers yet." in none
          and "Alpha" in got and "No printers" not in got, (none, got))
    pg.unroute_all()


def test_discard_kept(pg, url):
    """A destination added on one printer's page, while another printer's
    page is kept and can't be saved: Discard there keeps the destination
    on the page, as it is stored."""
    print("Standalone: Discard on a kept page, after a destination was "
          "stored")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    pg.click("[data-printer-dot='beta']")
    pg.wait_for_timeout(1500)
    pg.click("[data-printer-dot='alpha']")
    pg.wait_for_timeout(1500)
    pg.click(".ds-add")
    pg.wait_for_timeout(400)
    pg.select_option("#ds-type", "gotify")
    pg.fill("#nt-gt-server", "https://kept.example.org")
    pg.fill("#nt-gt-token", "tok123")
    pg.route("**/p/beta/server/pushraker/config*", lambda r: r.fulfill(
        status=400, json={"error": {"message": "not now"}})
        if r.request.method == "POST" else r.continue_())
    said = save(pg)
    pg.unroute_all()
    pg.click("[data-printer-dot='beta']")
    pg.wait_for_timeout(1500)
    if pg.is_enabled("#pr-close"):
        pg.click("#pr-close")
        pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
        pg.click("#pr-discard-yes")
        pg.wait_for_timeout(700)
    shown = pg.locator("[data-dest]").count()
    stored = [d["gotify_server"] for d in pg.evaluate(
        CONFIG, "/p/beta")["destinations"]]
    check("the other printer couldn't be saved, Discard on its page: the "
          "destination stored is still on the page", "not now" in said
          and stored == ["https://kept.example.org"] and shown == 1
          and not pg.is_visible("#pr-unsaved"), (said, stored, shown))
    # (as it was, for the next test)
    pg.evaluate("""() => fetch('/p/beta/server/pushraker/config', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({destinations: []})})""")
    pg.wait_for_timeout(500)


def test_versions_closed_too(pg, url):
    print("Standalone: Install another version, Settings closed before its "
          "list is there")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    versions_closed(pg, url, "**/api/plugins*", False)


def test_system_channel(pg, url):
    """The System notifications' topic: filled in with the first printer's
    while empty, their own once saved; asked about when that printer goes."""
    print("Standalone: the System notifications' own topic")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)

    def box(of):
        return pg.locator(f"#dp-table input[data-chan-of='{of}']")

    def stored():
        d = pg.evaluate(CONFIG, "/p/beta")
        ident = next(x["id"] for x in d["destinations"]
                     if x["type"] == "mqtt")
        return d["system_channels"].get(ident)

    def elsewhere(topic):
        """Theirs, stored by another page ("": none)."""
        pg.evaluate("""async topic => { const d = await (await fetch(
            '/p/beta/server/pushraker/config')).json(); const rows = {};
            for (const k of Object.keys(d.result.rows))
                if (/^pushraker_/.test(k)) rows[k] = d.result.rows[k];
            const id = d.result.destinations.find(x => x.type === 'mqtt').id;
            await fetch('/p/beta/server/pushraker/universal', {method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({rows, templates: {},
                    channels: topic ? {[id]: topic} : {}})}); }""", topic)

    def opened():
        pg.reload()
        pg.wait_for_timeout(2500)
        pg.locator("[data-dest]", has_text="MQTT").click()
        pg.wait_for_timeout(500)
    pg.click(".ds-add")
    pg.wait_for_timeout(400)
    pg.select_option("#ds-type", "mqtt")
    pg.fill("#nt-sv-server", "192.0.2.9")
    box("Beta").press_sequentially("home/beta")
    check("the first topic entered fills theirs in, letter by letter",
          box("*system").input_value() == "home/beta",
          box("*system").input_value())
    # Another printer opened before it is saved: it still follows
    pg.click("[data-printer-dot='beta']")
    pg.wait_for_timeout(1500)
    pg.locator("[data-dest]", has_text="MQTT").click()
    pg.wait_for_timeout(500)
    box("Beta").fill("home/bet")
    check("...also corrected after another printer was opened",
          box("*system").input_value() == "home/bet",
          box("*system").input_value())
    box("Beta").fill("home/beta")
    box("Alpha").fill("home/alpha")
    check("...the second doesn't", box("*system").input_value()
          == "home/beta", box("*system").input_value())
    save(pg)
    check("saved as their own", stored() == "home/beta", stored())
    box("Beta").fill("home/other")
    check("a printer's changed later: theirs stays",
          box("*system").input_value() == "home/beta",
          box("*system").input_value())
    save(pg)
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.locator("[data-dest]", has_text="MQTT").click()
    pg.wait_for_timeout(500)
    check("...also saved and opened again", stored() == "home/beta"
          and box("*system").input_value() == "home/beta", stored())
    box("*system").fill("mine")
    box("Alpha").fill("home/a2")
    save(pg)
    check("what was typed there is never overwritten", stored() == "mine",
          stored())
    # Stored without one by an older version: filled in, and stored with
    # the next save, whichever it is
    elsewhere("")
    check("(emptied)", not stored(), stored())
    pg.reload()
    pg.wait_for_timeout(2500)
    pg.locator("[data-dest]", has_text="MQTT").click()
    pg.wait_for_timeout(500)
    check("one an older version left empty: the first printer's is shown, "
          "nothing counts as changed", box("*system").input_value()
          == "home/a2" and not pg.is_visible("#pr-unsaved"),
          box("*system").input_value())
    # (what Discard goes back to is what is stored: it is still to store)
    box("Alpha").fill("home/a9")
    pg.click("#pr-close")
    pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
    pg.click("#pr-discard-yes")
    pg.wait_for_timeout(700)
    check("...the same after Discard", box("*system").input_value()
          == "home/a2" and not pg.is_visible("#pr-unsaved"),
          box("*system").input_value())
    box("Alpha").fill("home/a3")
    save(pg)
    check("...and is theirs with the next save", stored() == "home/a2",
          stored())
    elsewhere("")
    opened()
    elsewhere("typed/elsewhere")
    box("Beta").fill("home/b4")
    save(pg)
    check("filled in here, typed on another page since: that one stays",
          stored() == "typed/elsewhere", stored())
    elsewhere("")
    opened()
    box("Beta").fill("home/b5")
    pg.click("#pr-close")
    pg.wait_for_selector("#pr-discard-yes:enabled", timeout=9000)
    pg.click("#pr-discard-yes")
    pg.wait_for_timeout(700)
    box("Beta").fill("home/b6")
    save(pg)
    check("filled in, Discard, then a save: stored", stored() == "home/a3",
          stored())
    # The printer whose topic they use is removed
    tab(pg, "printers")
    pg.evaluate("""() => { const r = [...document.querySelectorAll(
        '#hm-list .hm-prow')].find(x => /Alpha/.test(x.innerText));
        r.querySelector('[data-rm]').click(); }""")
    pg.click("#pr-save")
    pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
    pg.click("#pr-danger-yes")
    pg.wait_for_timeout(400)
    asked = pg.inner_text("#pr-danger")
    check("asked where they should go, with the destination and its topic",
          "System notifications" in asked and "MQTT" in asked
          and "Alpha" in asked
          and pg.input_value(".sy-list input") == "home/a3", asked)
    pg.click("#pr-danger-no")
    pg.wait_for_timeout(400)
    check("Go back: nothing is saved", stored() == "home/a3"
          and pg.is_visible("#pr-unsaved"), stored())
    # (left as the next test expects it: no destination)
    pg.evaluate("""fetch('/p/beta/server/pushraker/config', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({destinations: []})})""")
    pg.wait_for_timeout(500)
    pg.once("dialog", lambda d: d.accept())


def test_removed_with_destination(pg, url):
    """The open printer removed in the save that changes a destination
    (last of these tests: a printer is gone after it)."""
    print("Standalone: the open printer removed, a destination changed")
    pg.goto(url + "p/alpha/")
    pg.wait_for_timeout(2500)
    pg.click(".ds-add")
    pg.wait_for_timeout(400)
    pg.select_option("#ds-type", "gotify")
    pg.fill("#nt-gt-server", "https://one.example.org")
    pg.fill("#nt-gt-token", "tok123")
    save(pg)

    def servers():
        return [d["gotify_server"] for d in pg.evaluate(
            CONFIG, "/p/beta")["destinations"]]
    before = servers()

    def remove_alpha():
        pg.click("#ds-list [data-dest]" if pg.locator(
            "#ds-list [data-dest]").count() else "[data-dest]")
        pg.wait_for_timeout(300)
        pg.fill("#nt-gt-server", "https://two.example.org")
        # Pushraker's own (General) in the same save
        pg.evaluate("""() => { const e = document.getElementById('hk-keep');
            e.value = '33'; e.dispatchEvent(new Event('input',
            {bubbles: true})); }""")
        tab(pg, "printers")
        pg.evaluate("""() => { const r = [...document.querySelectorAll(
            '#hm-list .hm-prow')].find(x => /Alpha/.test(x.innerText));
            r.querySelector('[data-rm]').click(); }""")

    def go():
        pg.click("#pr-save")
        pg.wait_for_selector("#pr-danger-yes:enabled", timeout=9000)
        pg.click("#pr-danger-yes")
        for _ in range(40):
            pg.wait_for_timeout(500)
            if pg.locator("#hm-rm.open #hm-rm-go:enabled").count():
                pg.click("#hm-rm-go")
            elif pg.locator("#pr-run-close:enabled").count():
                break
        return pg.inner_text("#pr-console")

    def printers():
        return pg.evaluate("fetch('/api/printers').then(r => r.json())"
                           ".then(d => d.printers.map(x => x.id))")
    # The destinations can't be saved: nothing is removed
    remove_alpha()
    pg.route("**/p/alpha/server/pushraker/config*", lambda r: r.fulfill(
        status=400, json={"error": {"message": "not now"}})
        if r.request.method == "POST" else r.continue_())
    said = go()
    pg.unroute_all()
    own = said
    check("the destination can't be saved: said, and the printer isn't "
          "removed, so nothing typed is lost", "not now" in said
          and printers() == ["alpha", "beta"]
          and pg.is_visible("#pr-unsaved"), (said, printers()))
    if printers() != ["beta"]:
        pg.click("#pr-run-close")
        pg.wait_for_timeout(500)
        said = go()
    got = pg.evaluate("fetch('/p/beta/server/pushraker/history?per=1')"
                      ".then(r => r.json()).then(d => d.result.keep)")
    check("saved: the printer is gone, and the destination is as it was "
          "changed", before == ["https://one.example.org"]
          and servers() == ["https://two.example.org"]
          and printers() == ["beta"], (before, servers(), printers(), said))
    check("...and Pushraker's own settings were saved, with no error",
          got == 33 and "history" in own.lower()
          and "HTTP" not in own + said, (got, own, said))


ONE = (test_start_card, test_disk_stored, test_email_port, test_hours,
       test_jobs, test_minutes, test_disk_limit, test_late_answers,
       test_camera_again, test_versions_closed)
TWO = (test_status, test_macros_wait, test_webhooks, test_reset_unread, test_tailscale_list,
       test_discard_kept, test_versions_closed_too, test_system_channel,
       test_removed_with_destination)


def run(tests, p, args, one):
    if not tests:
        return
    # (stderr to a file: a server that doesn't start says why)
    with tempfile.TemporaryFile("w+") as err:
        srv = subprocess.Popen([sys.executable, *args],
                               stdout=subprocess.PIPE, stderr=err, text=True)
        b = P.browser(p)
        errors = []
        try:
            url = srv.stdout.readline().strip()
            if not url.startswith("http"):
                err.seek(0)
                check("the test server starts", False, err.read()[-800:])
                return
            pg = None if one else page(b, url, errors)
            for t in tests:
                try:
                    t(b, url, errors) if one else t(pg, url)
                except Exception as e:
                    check(f"{t.__name__}: ran to its end", False,
                          f"{type(e).__name__}: {str(e)[:600]}")
            check("no script error", not errors, errors)
        finally:
            b.close()
            srv.kill()
            srv.wait(10)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    with sync_playwright() as p:
        try:
            P.browser(p).close()
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            P.must_run()
            return
        run([t for t in ONE if want in t.__name__], p,
            [os.path.join(HERE, "serve_page.py"), str(P.free_port())], True)
        run([t for t in TWO if want in t.__name__], p,
            [os.path.join(HERE, "test_settings_page.py"), "--standalone"],
            False)


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
