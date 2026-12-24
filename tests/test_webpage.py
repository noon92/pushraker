#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings page on an nginx server of its own (pushraker/webpage.py,
`python -m pushraker install --page-port/--page-include-dir`), and the
porting guide's survey script. No nginx, no network: nginx's commands and
the port check are stand-ins.

  python3 tests/test_webpage.py
"""

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
from pushraker import webpage as wp  # noqa: E402
from pushraker import __main__ as cli  # noqa: E402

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


class Nginx:
    """Stand-in for nginx's commands: records them, `-t` fails on demand."""

    def __init__(self):
        self.calls = []
        self.test_fails = False

    def __call__(self, cmd):
        self.calls.append(cmd)
        bad = self.test_fails and " -t" in f" {cmd}"
        return subprocess.CompletedProcess(cmd, 1 if bad else 0,
                                           "emerg: bad" if bad else "")


def survey_script():
    text = open(os.path.join(ROOT, "docs", "porting-guide.md"),
                encoding="utf-8").read()
    m = re.search(r"`survey\.sh`:\s*```sh\n(.*?)```", text, re.S)
    return m.group(1) if m else ""


def run_webpage_tests():
    print("settings page server")
    work = tempfile.mkdtemp(prefix="pushraker_page_")
    data = os.path.join(work, "printer_data")
    confd = os.path.join(work, "conf.d")
    incl = os.path.join(work, "port80.d")
    for d in (data, confd, incl):
        os.makedirs(d)
    ng = Nginx()
    free = lambda port: False  # noqa: E731
    busy = lambda port: True  # noqa: E731

    # (c) a server of its own
    changed = wp.install(data, port=81, conf_folder=confd, run=ng,
                         in_use=free)
    path = os.path.join(confd, wp.SERVER_FILE)
    text = open(path).read()
    check("own server: written, nginx tested then reloaded",
          changed == [path] and ng.calls == [wp.NGINX_TEST, wp.NGINX_RELOAD],
          (changed, ng.calls))
    check("...marker first; listens on the port; the page from Moonraker's "
          "route; Moonraker's API and websocket behind it",
          text.startswith(wp.MARKER + "\n") and "listen 81;" in text
          and "proxy_pass http://127.0.0.1:7125/server/pushraker/page;"
          in text
          and all(f"location {p} {{" in text for p in wp.PROXIED)
          and "location /websocket {" in text
          and "proxy_set_header Upgrade $http_upgrade;" in text
          and "proxy_set_header X-Real-IP $remote_addr;" in text
          and "location = / { return 302 /notifications/; }" in text, text)
    check("...balanced braces", text.count("{") == text.count("}"))
    rec = wp.load_record(data)
    check("...recorded for uninstall, status and the page",
          rec.get("path") == path and rec.get("port") == 81, rec)
    ng.calls.clear()
    check("install again: nothing changed, nginx left alone (idempotent)",
          wp.install(data, port=81, conf_folder=confd, run=ng,
                     in_use=busy) == [] and ng.calls == [], ng.calls)
    check("status line", "port 81" in wp.describe(data)
          and "(present)" in wp.describe(data), wp.describe(data))

    # Another port that's taken: refused, nothing changed
    try:
        wp.install(data, port=82, conf_folder=confd, run=ng, in_use=busy)
        refused = ""
    except wp.PageError as e:
        refused = str(e)
    check("a port already in use: refused",
          "already in use" in refused
          and "listen 81;" in open(path).read(), refused)

    # nginx -t fails: the old file is back, no reload
    ng.calls.clear()
    ng.test_fails = True
    try:
        wp.install(data, port=83, conf_folder=confd, run=ng, in_use=free)
        err = ""
    except wp.PageError as e:
        err = str(e)
    check("nginx -t fails: file put back as it was, nginx not reloaded",
          "nginx refused" in err and "listen 81;" in open(path).read()
          and wp.NGINX_RELOAD not in ng.calls
          and wp.load_record(data).get("port") == 81, (err, ng.calls))
    ng.test_fails = False

    # (b) the location in an existing server's include folder: the
    # server file goes away
    ng.calls.clear()
    changed = wp.install(data, include_dir=incl, run=ng, in_use=free)
    snip = os.path.join(incl, wp.SNIPPET_FILE)
    stext = open(snip).read()
    check("include folder: only the /notifications/ location; the earlier "
          "server file removed",
          snip in changed and not os.path.exists(path)
          and stext.startswith(wp.MARKER) and "server {" not in stext
          and "location = /notifications/ {" in stext
          and "listen" not in stext, (changed, stext))
    check("...status says include folder", "include folder"
          in wp.describe(data), wp.describe(data))

    # A hand-made file of the same name: left alone
    hand = os.path.join(work, "hand.d")
    os.makedirs(hand)
    with open(os.path.join(hand, wp.SNIPPET_FILE), "w") as f:
        f.write("location /mine/ {}\n")
    try:
        wp.install(data, include_dir=hand, run=ng, in_use=free)
        err = ""
    except wp.PageError as e:
        err = str(e)
    check("a file pushraker didn't write: left alone",
          "left alone" in err and open(os.path.join(
              hand, wp.SNIPPET_FILE)).read() == "location /mine/ {}\n", err)

    # Neither or both
    for kw in ({}, {"port": 81, "include_dir": incl}):
        try:
            wp.install(data, conf_folder=confd, run=ng, in_use=free, **kw)
            ok = False
        except wp.PageError:
            ok = True
        check(f"one of --page-port and --page-include-dir ({sorted(kw)})",
              ok)

    # Uninstall: our file and the record go; nginx tested and reloaded
    ng.calls.clear()
    removed = wp.uninstall(data, run=ng)
    check("uninstall: the file and the record removed, nginx reloaded",
          removed == [snip] and not os.path.exists(snip)
          and not wp.load_record(data)
          and ng.calls == [wp.NGINX_TEST, wp.NGINX_RELOAD], (removed,
                                                               ng.calls))
    check("...again: nothing to do", wp.uninstall(data, run=ng) == [])
    check("status without a page server",
          "none" in wp.describe(data), wp.describe(data))

    # nginx's command can't be run at all (not on PATH)
    def missing(cmd):
        raise FileNotFoundError(2, "No such file or directory", "nginx")
    for what, run in (("test", missing),
                      ("reload", lambda c: missing(c)
                       if c == wp.NGINX_RELOAD else ng(c))):
        try:
            wp.install(data, port=81, conf_folder=confd, run=run,
                       in_use=free)
            err = ""
        except wp.PageError as e:
            err = str(e)
        check(f"nginx's {what} command can't be run: said, and no config "
              "left behind", "can't be run" in err
              and not os.path.exists(path) and not wp.load_record(data), err)
    wp.install(data, port=81, conf_folder=confd, run=ng, in_use=free)
    check("...uninstalling where nginx is gone: the file goes too",
          wp.uninstall(data, run=missing) == [path]
          and not os.path.exists(path) and not wp.load_record(data))

    # The CLI: --page-port through `python -m pushraker install`, with
    # the commands given (a firmware's own nginx)
    mr = os.path.join(work, "moonraker", "moonraker", "components")
    os.makedirs(mr)
    os.makedirs(os.path.join(data, "config"))
    open(os.path.join(data, "config", "moonraker.conf"), "w").close()
    open(os.path.join(data, "config", "printer.cfg"), "w").close()
    real_free = wp.port_in_use
    wp.port_in_use = free
    log = os.path.join(work, "nginx.log")
    args = ["install", "--moonraker-dir", os.path.join(work, "moonraker"),
            "--data-dir", data, "--page-port", "8181",
            "--page-conf-dir", confd,
            "--nginx-test", f"sh -c 'echo test >> {log}'",
            "--nginx-reload", f"sh -c 'echo reload >> {log}'"]
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.main(args)
    finally:
        wp.port_in_use = real_free
    check("CLI install --page-port: server file written, nginx commands run",
          rc == 0 and "listen 8181;" in open(path).read()
          and open(log).read().split() == ["test", "reload"],
          out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(["status", "--moonraker-dir",
                  os.path.join(work, "moonraker"), "--data-dir", data])
    check("CLI status: the page server line",
          "page server: /notifications/ on port 8181" in out.getvalue(),
          out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(["uninstall", "--moonraker-dir",
                  os.path.join(work, "moonraker"), "--data-dir", data])
    check("CLI uninstall: the server file removed with the record's "
          "commands", not os.path.exists(path)
          and open(log).read().split() == ["test", "reload", "test",
                                           "reload"], out.getvalue())

    # The page: its own server isn't offered as the UI link
    page = open(os.path.join(ROOT, "src", "pushraker", "web", "index.html"),
                encoding="utf-8").read()
    check("page: meta.page_port read; its own server treated like "
          "Moonraker's route", "data.meta.page_port" in page
          and "const byWebUi = () => !viaMoonraker() && !onPageServer();"
          in page and "if (byWebUi()) return location.protocol" in page)
    comp = open(os.path.join(ROOT, "src", "pushraker", "component.py"),
                encoding="utf-8").read()
    check("component: page_port in the page's meta, its port left out of "
          "the web pages", 'out["meta"]["page_port"] = self._page_port()'
          in comp and 'if p.get("port") != self._page_port()]' in comp)

    # The porting guide's survey script parses (sh and busybox ash)
    script = survey_script()
    path_sh = os.path.join(work, "survey.sh")
    with open(path_sh, "w") as f:
        f.write(script)
    r = subprocess.run(["sh", "-n", path_sh], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    check("survey script: sh -n", bool(script) and r.returncode == 0,
          r.stdout)
    check("...reports what §4.6.1 decides on",
          all(s in script for s in ("sec page_ports", "sec nginx",
                                    "sec page_dirs", "sec auth")))
    return _failures


if __name__ == "__main__":
    run_webpage_tests()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
