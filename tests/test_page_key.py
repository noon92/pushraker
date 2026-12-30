#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The page's part of door.py, in a browser: every request that changes
something carries the key, read from where another site can't read it, and
read again when Pushraker has started again since. A stand-in for
Moonraker answers on this machine only.

Needs Playwright and a Chrome or Chromium (as test_settings_page.py);
skipped without them.

  python3 tests/test_page_key.py
"""

import http.server
import json
import os
import shutil
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import door  # noqa: E402

_passes = _failures = 0
SEEN = []
KEY = ["first"]


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


class Stand(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/favicon.ico":     # (a browser's own, whenever)
            self._send(404, "")
            return
        SEEN.append(("GET", self.path, self.headers.get("X-Api-Key")))
        path = self.path.split("?")[0]
        if path == "/frame":
            # (a page that shows the address given, as another site would)
            self._send(200, "<html><body><iframe id='f' src='%s'></iframe>"
                       "</body></html>" % self.path.partition("?")[2],
                       "text/html")
        elif path == "/":
            self._send(200, door.in_page(
                "<html><head><title>t</title></head><body>"
                "<button id='save'>Save</button><script>"
                "setTimeout(function () { var m = document.createElement("
                "'button'); m.id = 'later'; document.body.appendChild(m); "
                "}, 50);</script></body></html>"), "text/html")
        elif path.endswith("/server/pushraker/status"):
            self._send(200, json.dumps({"result": {"page_key": KEY[0]}}))
        elif path == "/api/printers":
            self._send(200, json.dumps({"page_key": KEY[0]}))
        else:
            self._send(200, "{}")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode("utf-8")
        head = self.headers.get("X-Pushraker-Key")
        SEEN.append((self.command, self.path, body, head))
        # (an endpoint, as on a printer, sees its arguments only)
        if "/server/" in self.path:
            try:
                got = json.loads(body).get("pk")
            except ValueError:
                got = None
            ok = got == KEY[0] or f"pk={KEY[0]}" in self.path.partition(
                "?")[2].split("&")
        else:
            ok = head == KEY[0]
        if not ok and "errors=said" in self.path:
            # (on a printer the page asks for an error as an answer)
            self._send(200, json.dumps({"result": {"pushraker_error": {
                "code": 428, "message": "refused"}}}))
        elif not ok and "/hook" not in self.path and "/other" not in self.path:
            self._send(428, json.dumps({"error": {"message": "refused"}}))
        else:
            self._send(200, json.dumps({"result": {"ok": True}}))
    do_DELETE = do_POST


def browser(p):
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception:
        for name in ("google-chrome", "chromium", "chromium-browser"):
            path = shutil.which(name)
            if path:
                return p.chromium.launch(executable_path=path,
                                         args=["--no-sandbox"])
        raise


POST = """async ([path, method, key]) => {
    const headers = {'Content-Type': 'application/json'};
    if (key) headers['X-Api-Key'] = key;
    const r = await fetch(path, {method, headers, body: '{"a": 1}'});
    return [r.status, await r.text()];
}"""


def run(p, url):
    print("The page sends Pushraker's key with what changes something")
    b = browser(p)
    try:
        pg = b.new_page()
        pg.goto(url)

        def posts():
            return [s for s in SEEN if s[0] != "GET"]
        SEEN.clear()
        st, _ = pg.evaluate(POST, ["/server/pushraker/config", "POST", "K"])
        check("a save: the key is read first (with Moonraker's API key), "
              "then sent in its JSON; the address as it was",
              st == 200 and SEEN[0] == (
                  "GET", "/server/pushraker/status", "K")
              and SEEN[1][:2] == ("POST", "/server/pushraker/config")
              and json.loads(SEEN[1][2]) == {"pk": "first", "a": 1}
              and len(SEEN) == 2, SEEN)
        SEEN.clear()
        st, _ = pg.evaluate(POST, ["/server/pushraker/backup?x=1", "POST",
                                   ""])
        check("the next one: the key isn't read again",
              st == 200 and [s[:2] for s in SEEN] == [
                  ("POST", "/server/pushraker/backup?x=1")], SEEN)
        KEY[0] = "second"
        SEEN.clear()
        st, _ = pg.evaluate(POST, ["/server/pushraker/test", "POST", ""])
        check("Pushraker started again since (a new key): refused once, "
              "the key read again, the request repeated",
              st == 200 and [s[1] for s in SEEN] == [
                  "/server/pushraker/test", "/server/pushraker/status",
                  "/server/pushraker/test"]
              and '"pk":"second"' in SEEN[2][2], SEEN)
        KEY[0] = "second again"
        SEEN.clear()
        st, said = pg.evaluate(POST, [
            "/server/pushraker/config?errors=said", "POST", ""])
        check("...the same where the refusal comes as an answer (the "
              "page on a printer, ?errors=said): repeated, saved",
              st == 200 and "pushraker_error" not in said
              and [s[1] for s in SEEN] == [
                  "/server/pushraker/config?errors=said",
                  "/server/pushraker/status",
                  "/server/pushraker/config?errors=said"], (said, SEEN))
        KEY[0] = "second"
        pg.evaluate(POST, ["/server/pushraker/test", "POST", ""])
        SEEN.clear()
        st = pg.evaluate("""() => fetch('/server/pushraker/x', {method:
            'POST', body: '{}'}).then(r => r.status)""")
        st2 = pg.evaluate("""() => fetch('/server/pushraker/y', {method:
            'POST'}).then(r => r.status)""")
        check("an empty JSON, and no JSON at all (then in the address)",
              (st, st2) == (200, 200) and [s[1:3] for s in SEEN] == [
                  ("/server/pushraker/x", '{"pk":"second"}'),
                  ("/server/pushraker/y?pk=second", "")], SEEN)
        SEEN.clear()
        st, _ = pg.evaluate(POST, ["/p/u1/server/pushraker/config", "POST",
                                   ""])
        st2, _ = pg.evaluate(POST, ["/api/printers/u1", "DELETE", ""])
        check("standalone: a printer's endpoints, and Pushraker's own (a "
              "header: their JSON is as it was)",
              (st, st2) == (200, 200) and [s[1:] for s in posts()] == [
                  ("/p/u1/server/pushraker/config",
                   '{"pk":"second","a": 1}', "second"),
                  ("/api/printers/u1", '{"a": 1}', "second")], SEEN)
        SEEN.clear()
        pg.evaluate("() => fetch('/server/pushraker/config?a=1')")
        pg.evaluate(POST, ["/server/pushraker/hook?key=abc", "POST", ""])
        pg.evaluate(POST, ["/other/thing", "POST", ""])
        check("reading, the incoming webhooks and other addresses: as "
              "they were", [s[1:] for s in SEEN] == [
                  ("/server/pushraker/config?a=1", None),
                  ("/server/pushraker/hook?key=abc", '{"a": 1}', None),
                  ("/other/thing", '{"a": 1}', None)], SEEN)
        KEY[0] = "third"
        SEEN.clear()
        got = pg.evaluate("""() => Promise.all([1, 2, 3].map(i =>
            fetch('/server/pushraker/config', {method: 'POST', body: '{}'})
            .then(r => r.status)))""")
        check("several at once after a restart: each answered, the key "
              "read once", got == [200, 200, 200] and len(
                  [s for s in SEEN if s[1].endswith("/status")]) == 1,
              (got, SEEN))
        pg2 = b.new_page()
        pg2.add_init_script("window.PUSHRAKER_KEY = 'third';")
        pg2.goto(url)
        SEEN.clear()
        st, _ = pg2.evaluate(POST, ["/api/language", "POST", ""])
        check("a page standalone served has the key from the start: "
              "nothing asked", st == 200 and len(SEEN) == 1, SEEN)
    finally:
        b.close()


SHOWN = """() => new Promise(done => setTimeout(() => done([
    ['save', 'later'].map(id => { const e = document.getElementById(id);
        return !!e && getComputedStyle(e).display !== 'none'; }),
    [...document.querySelectorAll('a.pushraker-by-itself')].map(
        a => [a.href, a.target, a.textContent])]), 300))"""


def run_framed(p, url, other):
    """url: the page; other: the same computer on another port."""
    print("Another site can't show the page in a frame and lead clicks "
          "onto it")
    port = url.rsplit(":", 1)[1].strip("/")
    b = browser(p)
    try:
        pg = b.new_page()
        pg.goto(url)
        check("opened by itself: the page as it is",
              pg.evaluate(SHOWN) == [[True, True], []], pg.evaluate(SHOWN))

        def framed(by):
            pg.goto(f"{by}/frame?{url}")
            frame = pg.frame_locator("#f")
            frame.locator("body").wait_for(state="attached")
            return pg.frames[1].evaluate(SHOWN)
        got = framed(f"http://localhost:{port}")
        check("in a frame of another site: nothing of the page, only a "
              "link that opens it by itself",
              got == [[False, False], [[url, "_blank", url]]], got)
        got = framed(url.rstrip("/"))
        check("in a frame of its own address: as it is",
              got == [[True, True], []], got)
        got = framed(other)
        check("in a frame of the same computer on another port (the "
              "printer's web interface): as it is",
              got == [[True, True], []], got)
        # (a site that hides where its frame is shown from)
        pg.goto(f"http://localhost:{port}/")
        pg.set_content(
            "<meta name='referrer' content='no-referrer'><iframe id='f' "
            f"referrerpolicy='no-referrer' src='{url}'></iframe>")
        pg.frame_locator("#f").locator("body").wait_for(state="attached")
        got = pg.frames[1].evaluate(SHOWN)
        check("...and of one that doesn't say where it is from",
              got[0] == [False, False] and len(got[1]) == 1, got)
    finally:
        b.close()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("skipped: needs Playwright (pip install playwright)")
        return 0
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv2 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            try:
                browser(p).close()
            except Exception as e:
                print(f"skipped: no Chrome or Chromium ({e})")
                return 0
            run(p, f"http://127.0.0.1:{srv.server_address[1]}/")
            run_framed(p, f"http://127.0.0.1:{srv.server_address[1]}/",
                       f"http://127.0.0.1:{srv2.server_address[1]}")
    finally:
        srv.shutdown()
        srv2.shutdown()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
