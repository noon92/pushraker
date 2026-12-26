#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Flip or rotate pictures, on the settings page and in the notification
editor, in a browser.

  python3 tests/test_turn_page.py [folder for pictures]"""

import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_settings_page as sp  # noqa: E402

check = sp.check


def photo(path):
    """What a camera mounted upside down sees: a printer's bed, blue sky
    at the bottom of the file."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (640, 360), (70, 120, 200))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 240, 640, 360), fill=(60, 60, 60))
    d.polygon([(260, 240), (320, 90), (380, 240)], fill=(240, 140, 40))
    d.rectangle((40, 30, 90, 80), fill=(250, 240, 90))
    img.rotate(180).save(path, "JPEG", quality=92)


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        sp.must_run()
        return
    shots = sys.argv[1] if len(sys.argv) > 1 else ""
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        pic = os.path.join(tmp, "case.jpg")
        photo(pic)
        try:
            b = sp.browser(p)
        except Exception as e:
            print(f"skipped: no Chrome or Chromium ({e})")
            sp.must_run()
            return
        srv = subprocess.Popen(
            [sys.executable, os.path.join(HERE, "serve_page.py"),
             str(sp.free_port())], stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True,
            env=dict(os.environ, SERVE_TURN="1", SERVE_PHOTO=pic))
        try:
            url = srv.stdout.readline().strip()
            time.sleep(.5)
            look(b, url, shots)
        finally:
            b.close()
            srv.terminate()
            srv.wait(10)


# The colour near a corner of the preview's picture
SKY = """async () => {
  const i = document.querySelector('#pr-prev-in img');
  await i.decode();
  const c = document.createElement('canvas');
  c.width = i.naturalWidth; c.height = i.naturalHeight;
  const x = c.getContext('2d'); x.drawImage(i, 0, 0);
  const at = [...x.getImageData(65, 55, 1, 1).data];
  return [at[0] > 200 && at[1] > 200, c.width, c.height,
          getComputedStyle(i).aspectRatio]; }"""


def look(b, url, shots):
    print("Flip or rotate pictures")
    pg = b.new_page(viewport={"width": 1280, "height": 900})
    errors, sent = [], []
    pg.on("pageerror", lambda e: errors.append(str(e)[:300]))
    pg.on("request", lambda r: sent.append(r.post_data_json)
          if r.method == "POST" and r.url.split("?")[0].endswith("pushraker/config")
          else None)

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

    def edit(camera=""):
        pg.evaluate("document.querySelector(`[data-tpl='complete']`).click()")
        pg.wait_for_selector("#pr-prev-in img", timeout=15000)
        pg.wait_for_timeout(600)
        if camera:
            pg.click("[data-img=camera]")
            pg.click(f"[data-cam={camera}]")
            pg.wait_for_timeout(2500)
        pg.wait_for_timeout(1200)
        return pg.evaluate(SKY)
    opened()
    pg.select_option("#nt-camera", "case")
    check("shown; Automatic, as one camera is Yes and another No",
          pg.is_visible("#nt-turn") and pg.input_value("#nt-turn") == "auto"
          and pg.locator("#nt-turn option").count() == 3)
    pg.select_option("#nt-camera", "nozzle")
    save()
    pg.select_option("#nt-camera", "case")
    save()
    check("saved as it was: not chosen", sent[-1].get("picture_turn")
          == "auto", sent[-1].get("picture_turn"))
    for wide, name in ((1280, "1280"), (360, "360")):
        pg.set_viewport_size({"width": wide, "height": 900})
        pg.wait_for_timeout(300)
        pg.locator("#nt-turn").scroll_into_view_if_needed()
        check(f"nothing wider than the page at {wide}", pg.evaluate(
            "document.documentElement.scrollWidth <= innerWidth"))
        if shots:
            pg.screenshot(path=os.path.join(
                shots, f"show-general-{name}.png"))
    # (serve_page.py's cameras answer only once it runs: their size is known
    # from the first picture)
    opened()
    edit()
    for wide, name in ((1280, "1280"), (360, "360")):
        pg.set_viewport_size({"width": wide, "height": 900})
        opened()
        got = edit()
        check(f"the editor's picture is the right way up ({wide})",
              got[:3] == [True, 640, 360]
              and got[3].replace(" ", "") == "640/360", got)
        if shots:
            pg.screenshot(path=os.path.join(
                shots, f"show-editor-{name}.png"))
    pg.set_viewport_size({"width": 1280, "height": 900})
    opened()
    pg.select_option("#nt-turn", "no")
    got = edit()
    check("No: as the camera takes it, before it is saved",
          got[:3] == [False, 640, 360], got)
    opened()
    pg.select_option("#nt-turn", "yes")
    pg.select_option("#nt-camera", "nozzle")
    pg.select_option("#nt-turn", "yes")
    got = edit("nozzle")
    check("on its side: the picture and its room, high",
          got[1:3] == [360, 640] and got[3].replace(" ", "") == "360/640",
          got)
    opened()
    pg.select_option("#nt-turn", "no")
    save()
    check("No is saved", sent[-1].get("picture_turn") == "no")
    opened()
    check("...and there after a reload", pg.input_value("#nt-turn") == "no")
    pg.select_option("#nt-turn", "yes")
    save()
    check("Yes is saved: for the camera that is No by itself",
          sent[-1].get("picture_turn") == "yes", sent[-1])
    pg.select_option("#nt-turn", "auto")
    save()
    check("...and Automatic", sent[-1].get("picture_turn") == "auto")
    look_alone(b, url, check)
    check("no script error", not errors, errors)


def look_alone(b, url, check):
    """Every camera the same by itself: Yes and No say it all."""
    pg = b.new_page(viewport={"width": 360, "height": 900})

    def alike(route):
        r = route.fetch()
        got = r.json()
        for c in got.get("result", got)["meta"]["cameras"].values():
            if c.get("turn"):
                c["turn"]["auto"] = True
        route.fulfill(response=r, json=got)
    pg.route("**/server/pushraker/config*", lambda route: alike(route)
             if route.request.method == "GET" else route.continue_())
    pg.goto(url)
    pg.wait_for_timeout(2500)
    check("Yes by itself, without Automatic", pg.input_value("#nt-turn")
          == "yes" and pg.locator("#nt-turn option").count() == 2)
    pg.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    main()
    print(f"{sp._passes} passed, {sp._failures} failed")
    sys.exit(1 if sp._failures else 0)
