#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings page's file served as it is, its texts not filled in: by
an older Pushraker still in memory after its own update (0.5.0b2's own
code, where its tag is here), or by a web server that hands out the file.
In a real browser: the filled page opens where there is one, else one
sentence says what to do; never a loop of reloads.

  python3 tests/test_unfilled_page.py
"""

import glob
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
from pushraker import extensions, i18n  # noqa: E402

FILE = os.path.join(ROOT, "src", "pushraker", "web", "index.html")
PAGE = "/server/pushraker/page"
# What the b2 process does: loaded, its files replaced, asked for the page
B2 = """
import asyncio, os, shutil, sys
from unittest import mock
sys.path.insert(0, sys.argv[1])
try:
    import apprise
except ImportError:     # (it needed it; this version doesn't bring it)
    for m in ("apprise", "apprise.common", "apprise.plugins",
              "apprise.plugins.base", "apprise.logger"):
        sys.modules[m] = mock.MagicMock()
from pushraker import component as c
shutil.copy(sys.argv[2], os.path.join(os.path.dirname(c.__file__), "web",
                                      "index.html"))
sys.stdout.buffer.write(asyncio.run(
    c.PushNotifications._ep_page(None, None)).encode("utf-8"))
"""

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


def raw():
    with open(FILE, encoding="utf-8") as f:
        return f.read()


def by_b2():
    """The page as 0.5.0b2 serves this version's file."""
    r = subprocess.run(["git", "-C", ROOT, "archive", "v0.5.0b2", "src"],
                       capture_output=True)
    if r.returncode:
        if os.environ.get("CI"):    # (its workflow brings the tags)
            check("0.5.0b2's own code is there on GitHub", False, r.stderr)
        print("  skip  0.5.0b2's own code (no tags in this checkout)")
        return extensions.docs_links(raw())
    with tempfile.TemporaryDirectory() as d:
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as t:
            for m in t.getmembers():
                if m.isfile():
                    to = os.path.join(d, m.name)
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    with open(to, "wb") as f:
                        f.write(t.extractfile(m).read())
        p = subprocess.run([sys.executable, "-c", B2, os.path.join(d, "src"),
                            FILE], capture_output=True, cwd=d)
        if p.returncode:
            raise RuntimeError(p.stderr.decode()[-800:])
        return p.stdout.decode("utf-8")


class Printer:
    """A web server: `answers` maps a path to (status, page) or to a
    function of whether the browser is opening it."""

    def __init__(self, answers):
        self.answers = answers
        self.opened = []
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.split("?")[0]
                nav = self.headers.get("Sec-Fetch-Mode") == "navigate"
                if nav:
                    me.opened.append(path)
                a = me.answers.get(path, (404, "{}"))
                status, page = a(nav) if callable(a) else a
                body = page.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=UTF-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"


def browser(p):
    try:
        return p.chromium.launch(args=["--no-sandbox"])
    except Exception:
        for path in glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/"
                              "chrome"):
            return p.chromium.launch(executable_path=path,
                                     args=["--no-sandbox"])
        raise


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  skip  no Playwright")
        return
    old, file = by_b2(), raw()
    filled = i18n.localize(file, "en")
    check("(the file has texts to fill in; the page served has none)",
          "[[t:" in old and "[[t:" in file and "[[t:" not in filled)
    restart = "Restart the printer when nothing is printing, to finish " \
        "updating Pushraker."
    waiting = "Pushraker isn't there yet: this page opens by itself when " \
        "it is."
    with sync_playwright() as p:
        try:
            b = browser(p)
        except Exception as e:
            print(f"  skip  no browser: {e}")
            return

        def visit(printer, path):
            ctx = b.new_context()
            pg = ctx.new_page()
            pg.errors = []
            pg.on("pageerror", lambda e: pg.errors.append(str(e)))
            pg.goto(printer.url + path)
            return pg

        def said(pg, text, timeout=8000):
            try:
                pg.wait_for_function(
                    "t => document.body && document.body.innerText.trim()"
                    " === t", arg=text, timeout=timeout)
                return True
            except Exception:
                return False

        def full(pg, timeout=15000):
            try:
                pg.wait_for_function("!!window.PUSHRAKER_I18N && "
                                     "!document.getElementById('unfilled')",
                                     timeout=timeout)
                return True
            except Exception:
                return False
        for path in (PAGE, "/pushraker"):
            pr = Printer({path: (200, old), PAGE: (200, old)})
            pg = visit(pr, path)
            check(f"{path} by the old version: one sentence, what to do; "
                  "nothing else shown or run", said(pg, restart)
                  and not pg.errors, (pg.inner_text("body")[:300],
                                      pg.errors))
            pg.wait_for_timeout(11000)
            check("...and it isn't reloaded", pr.opened == [path], pr.opened)
            # The printer restarted: gone, then the new version
            pr.answers = {path: (502, "x"), PAGE: (502, "x")}
            gone = said(pg, waiting, 12000)
            pr.answers = {path: (200, filled), PAGE: (200, filled)}
            check("...once the printer restarted, the page opens by itself",
                  gone and full(pg) and pr.opened == [path, path],
                  (gone, pr.opened))
        alias = "/notifications/"
        pr = Printer({alias: (200, file), PAGE: (200, filled)})
        pg = visit(pr, alias + "?x=1#about")
        check("a web server that hands out the file: Moonraker's page opens "
              "instead", full(pg) and pr.opened == [alias, PAGE]
              and pg.url.endswith(PAGE + "?x=1#about"), (pr.opened, pg.url))
        pr = Printer({alias: (200, file), PAGE: (503, "x")})
        pg = visit(pr, alias)
        check("...Moonraker still starting: said", said(pg, waiting))
        pr.answers[PAGE] = (200, filled)
        check("...and opened when it answers", full(pg), pr.opened)
        pr = Printer({alias: (200, file), PAGE: (200, old)})
        pg = visit(pr, alias)
        check("...and by the old version there too: what to do",
              said(pg, restart) and pr.opened == [alias], pr.opened)
        # The worst case: filled when looked for, not when opened
        pr = Printer({PAGE: lambda nav: (200, old if nav else filled)})
        pg = visit(pr, PAGE)
        pg.wait_for_timeout(13000)
        check("a page that keeps coming unfilled: reloaded once, no loop",
              pr.opened == [PAGE, PAGE] and said(pg, restart), pr.opened)
        b.close()


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
