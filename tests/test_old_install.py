#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""install.py at the top of the repository, the address up to 0.4.8: every
way those releases call it runs install/install.py of the same branch or
tag, with its arguments. A web server on this computer stands in for
GitHub. No network.

  python3 tests/test_old_install.py
"""

import ast
import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
with open(os.path.join(ROOT, "install.py"), encoding="utf-8") as f:
    OLD = f.read()
with open(os.path.join(ROOT, "install", "install.py"), "rb") as f:
    REAL = f.read()
# 0.4.8's own command (its README), the address to be filled in
COMMAND = "import urllib.request as u; exec(u.urlopen('%s').read())"
STUB = ("import sys\nif __name__ == '__main__':\n"
        "    print('RUNS %s', sys.argv[1:])\n    sys.exit(3)\n")

_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}: {str(detail)[:1500]}")


class GitHub(http.server.BaseHTTPRequestHandler):
    files = {}

    def do_GET(self):
        data = self.files.get(self.path)
        self.send_response(200 if data is not None else 404)
        self.end_headers()
        self.wfile.write(data or b"404: Not Found")

    def log_message(self, *a):
        pass


def run(*args, **kw):
    env = {k: v for k, v in os.environ.items()
           if not k.lower().endswith("_proxy")}
    r = subprocess.run([sys.executable] + list(args), env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=60, cwd="/", **kw)
    return r.returncode, r.stdout


def main():
    print("install.py at its old address")
    ast.parse(OLD, "install.py", feature_version=(3, 4))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/noon92/pushraker/" % server.server_port
    main_at = re.search(r'MAIN = "([^"]+)"', OLD).group(1)
    old = OLD.replace(main_at, base + "main/")
    for ref in ("main", "v0.5.0", "refs/heads/some/branch"):
        at = "/noon92/pushraker/" + ref + "/"
        GitHub.files[at + "install.py"] = old.encode()
        GitHub.files[at + "install/install.py"] = (STUB % ref).encode()
    work = tempfile.mkdtemp(prefix="pushraker_old_")
    try:
        args = ["--uninstall", "--name", "My printer"]
        for ref in ("main", "v0.5.0", "refs/heads/some/branch"):
            code, said = run("-c", COMMAND % (base + ref + "/install.py"),
                             *args)
            lines = said.splitlines()
            check(f"0.4.8's command at {ref}: that one's installer, with "
                  "the arguments, its exit code, and one line before it",
                  code == 3 and len(lines) == 2
                  and lines[0] == "Running Pushraker's installer, " + base
                  + ref + "/install/install.py"
                  and lines[1] == f"RUNS {ref} {args}", (code, said))
        # Before Python 3.10 there is no sys.orig_argv
        code, said = run("-c", "import sys; vars(sys).pop('orig_argv', 0); "
                         + COMMAND % (base + "v0.5.0/install.py"), "--purge")
        check("...on an older Python", code == 3
              and "RUNS v0.5.0 ['--purge']" in said, said)
        # An address among the arguments isn't where this came from
        code, said = run("-c", COMMAND % (base + "main/install.py"),
                         "--wheel", "http://127.0.0.1:1/x/install.py")
        check("...an address among the arguments is only an argument",
              "RUNS main " in said, said)
        code, said = run("-", *args, input=old)
        check("piped into python3", code == 3
              and f"RUNS main {args}" in said, said)
        saved = os.path.join(work, "install.py")
        with open(saved, "w", encoding="utf-8") as f:
            f.write(old)
        # (a folder of that name beside it that isn't Pushraker's)
        os.makedirs(os.path.join(work, "install"))
        with open(os.path.join(work, "install", "install.py"), "w") as f:
            f.write("print('SOMEONE ELSE')")
        code, said = run(saved, *args)
        check("saved and run", code == 3 and f"RUNS main {args}" in said,
              said)
        code, said = run("-c", "import sys; sys.path.insert(0, %r); "
                         "import install; print('quiet')" % work)
        check("imported: nothing runs", (code, said) == (0, "quiet\n"), said)

        # The real installer, from a copy of the repository and from an
        # address, with every option it has
        at = "/noon92/pushraker/v9/"
        GitHub.files[at + "install.py"] = OLD.encode()
        GitHub.files[at + "install/install.py"] = REAL
        options = re.findall(r'add_argument\("(--[\w-]+)"', REAL.decode())
        for how, args in (
                ("a copy of the repository",
                 [os.path.join(ROOT, "install.py")]),
                ("an address", ["-c", COMMAND % (base + "v9/install.py")])):
            code, said = run(*(args + ["--help"]))
            missing = [o for o in options if o not in said]
            check(f"the real installer from {how}: --help",
                  code == 0 and options and not missing, (missing, said))
            code, said = run(*(args + ["--pid", "999999999", "--version",
                                       "1.0"]))
            check("...and it runs: it looks for Moonraker", code == 1
                  and "No running Moonraker found" in said
                  and "Traceback" not in said, said)

        # What can go wrong: a sentence, never a traceback
        def fails(name, text, *words):
            with open(saved, "w", encoding="utf-8") as f:
                f.write(text)
            code, said = run(saved)
            check(name, code == 1 and "Traceback" not in said
                  and "Nothing was changed." in said
                  and all(w in said for w in words), (code, said))
        fails("no internet", OLD.replace(main_at, "http://127.0.0.1:1/"),
              "connected to the internet", "refused")
        fails("no name service", OLD.replace(
            main_at, "https://nowhere.invalid/"), "connected to the internet")
        fails("not there", OLD.replace(main_at, base + "gone/"),
              "Not Found")
        GitHub.files["/hotel/install/install.py"] = b"<html>Sign in</html>"
        fails("a network's sign-in page instead", OLD.replace(
            main_at, base.replace("noon92/pushraker/", "hotel/")),
            "internet connection")
    finally:
        server.shutdown()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
