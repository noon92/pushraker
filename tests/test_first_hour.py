#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What trips somebody who just installed Pushraker standalone: started
twice, its own password forgotten, a destination added whose type was never
chosen, the sign-in run out with changes on the page. The last two in a
browser (skipped, and said so, without Playwright and Chrome).

  python3 tests/test_first_hour.py [--shots=<folder>]"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import test_quiet_page as Q  # noqa: E402
from pages import settle  # noqa: E402

P, check, shot = Q.P, Q.check, Q.shot


def pushraker(data, *args):
    env = dict(os.environ, PYTHONPATH=os.path.join(HERE, "..", "src"))
    env.pop("PUSHRAKER_DOCKER", None)
    return subprocess.Popen(
        [sys.executable, "-m", "pushraker", "standalone", "--data", data,
         "--bind", "127.0.0.1", *args], env=env, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def answers(port):
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return True
        except OSError:
            time.sleep(.1)
    return False


def test_start():
    print("Started twice; its password forgotten")
    port = str(P.free_port())
    with tempfile.TemporaryDirectory() as data:
        kept = os.path.join(data, "standalone.json")
        first = pushraker(data, "--port", port)
        try:
            check("it starts", answers(int(port)))
            with tempfile.TemporaryDirectory() as other:
                again = pushraker(other, "--port", port)
                said = again.communicate(timeout=60)[0]
            check("a second one on the same port says why it can't",
                  again.returncode == 1 and f"Port {port} is in use" in said
                  and "Traceback" not in said, said)
            with open(kept, encoding="utf-8") as f:
                conf = json.load(f)
            conf.update(password={"salt": "00", "hash": "11"},
                        port=int(port))
            with open(kept, "w", encoding="utf-8") as f:
                json.dump(conf, f)
            r = pushraker(data, "--remove-password")
            said = r.communicate(timeout=60)[0]
            with open(kept, encoding="utf-8") as f:
                now = json.load(f)
            check("the password isn't removed while Pushraker runs",
                  r.returncode == 1 and "Stop Pushraker first" in said
                  and now["password"], said)
        finally:
            first.terminate()
            first.wait(30)
        with open(kept, "w", encoding="utf-8") as f:
            json.dump(conf, f)
        r = pushraker(data, "--remove-password")
        said = r.communicate(timeout=60)[0]
        with open(kept, encoding="utf-8") as f:
            now = json.load(f)
        check("stopped: the password is removed, and nothing else",
              r.returncode == 0 and "was removed" in said
              and now["password"] is None
              and now["secret"] != conf["secret"]
              and {k: v for k, v in now.items() if k not in (
                  "password", "secret")} == {
                  k: v for k, v in conf.items() if k not in (
                      "password", "secret")}, (said, now))
        r = pushraker(os.path.join(data, "nowhere"), "--remove-password")
        said = r.communicate(timeout=60)[0]
        check("another folder: said, and nothing is made there",
              r.returncode == 1 and "No Pushraker settings" in said, said)


def test_login_link():
    from pushraker.standalone import host
    page = os.path.join(HERE, "..", "docs", "tailscale.md")
    with open(page, encoding="utf-8") as f:
        there = '<a id="forgotten-password"></a>' in f.read()
    check("the login page links to what to do", there
          and '/docs/tailscale.md#forgotten-password"' in host.LOGIN_HTML)


def test_page(p):
    print("On the page")
    srv = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "test_settings_page.py"),
         "--standalone"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True)
    b = Q.browser(p)
    try:
        url = srv.stdout.readline().strip()
        pg = Q.opened(b, url + "p/alpha/")
        asked = []
        pg.on("dialog", lambda d: (asked.append(d.type), d.dismiss()))
        add = "document.querySelector('#ds-body .ds-add').click()"
        pg.evaluate(add)
        settle(pg, 500)
        pg.click("button[data-tab=general]")
        settle(pg, 500)
        pg.click("#pr-save")
        settle(pg, 800)
        check("only a destination without a type: nothing to save",
              "Invalid" not in pg.inner_text("#pr-status")
              and not pg.locator("#pr-run.open").count(),
              pg.inner_text("#pr-status"))
        Q.add_dest(pg, "ntfy", "Phone")
        pg.fill("#nt-server", "http://127.0.0.1:9")
        for who in ("Alpha", "Beta"):
            pg.fill(f"#dp-table input[data-chan-of='{who}']", "topic")
        said = Q.save(pg)
        names = [d["name"] for d in pg.evaluate(
            Q.CONFIG, "alpha")["destinations"]]
        check("one beside a finished one: the finished one is saved",
              names == ["Phone"] and "Invalid" not in said, (names, said))
        check("...and the empty one is gone from the page", pg.evaluate(
            "document.querySelectorAll('#ds-body [data-dest]').length") == 1)
        # The sign-in runs out with a change on the page
        Q.open_dest(pg, "Phone")
        pg.fill("#ds-name", "My phone")
        settle(pg, 300)

        def out(r):
            r.fulfill(status=401, json={"error": {
                "code": 401, "message": "Log in first"}})
        pg.route("**/server/pushraker/**", out)
        pg.click("#pr-save")
        settle(pg, 2500)
        if pg.locator("#pr-run.open").count():
            shot(pg, "signed-out-console")
            check("the console says what to do", "Signed out. Sign in, then"
                  in pg.inner_text("#pr-console"),
                  pg.inner_text("#pr-console"))
            pg.click("#pr-run-close")
            settle(pg, 500)
        link = pg.locator("#pr-status a[href^='/login']")
        shot(pg, "signed-out")
        check("signed out with a change: the page stays, with a link to sign "
              "in that opens in a new tab", "/p/alpha/" in pg.url
              and link.count() == 1
              and link.get_attribute("target") == "_blank" and not asked,
              (pg.url, pg.inner_text("#pr-status"), asked))
        check("...and the change is still there",
              pg.input_value("#ds-name") == "My phone")
        pg.unroute("**/server/pushraker/**")
        Q.save(pg)
        names = [d["name"] for d in pg.evaluate(
            Q.CONFIG, "alpha")["destinations"]]
        check("signed in again: Save & Apply saves it",
              names == ["My phone"], names)
        check("no script error", not pg.errors, pg.errors)
    finally:
        b.close()
        srv.kill()


def main():
    test_start()
    test_login_link()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        P.must_run()
        return
    with sync_playwright() as p:
        test_page(p)


if __name__ == "__main__":
    main()
    print(f"\n{P._passes} passed, {P._failures} failed")
    sys.stdout.flush()
    os._exit(1 if P._failures else 0)
