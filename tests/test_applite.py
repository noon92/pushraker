#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Apprise's services loaded as they're used (pushraker.applite), and
standalone's memory settings (resources.lean_malloc).

  python3 tests/test_applite.py
"""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
sys.path.insert(0, SRC)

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


def main():
    print("Apprise's services, loaded as they're used")
    import apprise
    from pushraker import applite
    from pushraker import component  # noqa: F401  (installs it)
    st = applite.state()
    if not st["on"]:
        # An Apprise before 1.8 loads every service when imported
        check("an older Apprise: everything loaded, as before",
              apprise.Apprise().add("ntfys://ntfy.example.com/topic"))
        return
    check("Pushraker loaded: none of Apprise's services yet",
          st == {"on": True, "all": False, "loaded": []}, st)
    a = apprise.Apprise()
    check("Pushraker's own kinds work (ntfy with a token, Discord)",
          a.add("pntfy://host/topic") and a.add("discordwh://1/abc")
          and a.add("discorddm://tok@123")
          and applite.state()["loaded"] == [], applite.state())
    check("an address: its own service loaded, no other",
          a.add("ntfys://ntfy.example.com/topic")
          and applite.state()["loaded"] == ["ntfy"]
          and not applite.state()["all"], applite.state())
    applite.need(["tgram://123456789:abcdefghijklmnopqrstuvwxyzabcdefghi/1",
                  "pntfy://host/topic", ""])
    check("need(): the addresses' services ahead of a send",
          applite.state()["loaded"] == ["ntfy", "telegram"],
          applite.state())
    check("email, a webhook, Pushover, Gotify: one each",
          a.add("mailtos://user:pw@gmail.com") and a.add("jsons://host/x")
          and a.add("pover://uuuuuuuuuuuuuuuuuuuuuuuuuuuuuu@"
                    "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
          and a.add("gotifys://host/abcdefghijklmno")
          and not applite.state()["all"]
          and len(applite.state()["loaded"]) == 6, applite.state())
    idx = dict(applite.index())
    check("a kind nobody has: refused, after every service was loaded "
          "to be sure (as Apprise does)",
          not apprise.Apprise().add("nosuchkind://x")
          and applite.state()["all"])
    mgr = applite._mgr
    by = {}
    for name, meta in dict.items(mgr._module_map):
        for plugin in meta["plugin"]:
            for kind in plugin.schemas(plugin):
                by[kind] = name
    wrong = sorted(k for k in idx if k in by and by[k] != idx[k])
    check("the list read from Apprise's files names the right file for "
          "every kind in it", not wrong and len(idx) > 100, wrong)
    check("with everything loaded: a web address a service knows as its "
          "own, and Apprise's list of services",
          apprise.Apprise().add("https://discord.com/api/webhooks/"
                                "123456789/abcdefghijklmnopqrstuvwxyz")
          and len(apprise.Apprise().details()["schemas"]) > 50)
    # A fresh process each: the manager is the process's own
    code = ("import sys; sys.path.insert(0, %r)\n"
            "import apprise\n"
            "from pushraker import applite, component\n" % SRC)
    r = subprocess.run(
        [sys.executable, "-c", code +
         "print(len(apprise.Apprise().details()['schemas']) > 50, "
         "applite.state()['all'])"],
        stdout=subprocess.PIPE, universal_newlines=True)
    check("Apprise's list of services asked for first: all of them",
          r.stdout.strip() == "True True", r.stdout)
    r = subprocess.run(
        [sys.executable, "-c", code +
         "print(apprise.Apprise().add('https://discord.com/api/webhooks/"
         "123456789/abcdefghijklmnopqrstuvwxyz'), applite.state()['all'])"],
        stdout=subprocess.PIPE, universal_newlines=True)
    check("a web address first: every service tried, as Apprise does",
          r.stdout.strip() == "True True", r.stdout)
    r = subprocess.run(
        [sys.executable, "-c", code + "print(applite.state())"],
        stdout=subprocess.PIPE, universal_newlines=True,
        env=dict(os.environ, PUSHRAKER_APPRISE_ALL="1"))
    check("PUSHRAKER_APPRISE_ALL=1: off", r.stdout.strip()
          == "{'on': False}", r.stdout)
    r = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r)\n"
         "import apprise\napprise.Apprise().add('json://x')\n"
         "from pushraker import applite, component\n"
         "print(applite.state(), "
         "apprise.Apprise().add('ntfys://h/t'))" % SRC],
        stdout=subprocess.PIPE, universal_newlines=True)
    check("Apprise already loaded by someone else (Moonraker's own "
          "notifier): left as it is",
          r.stdout.strip() == "{'on': False} True", r.stdout)


def test_malloc():
    print("Standalone's memory settings")
    from pushraker import resources
    code = ("import sys; sys.path.insert(0, %r)\n"
            "from pushraker import resources\n"
            "print(resources.lean_malloc())" % SRC)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("MALLOC_")}
    r = subprocess.run([sys.executable, "-c", code], env=env,
                       stdout=subprocess.PIPE, universal_newlines=True)
    glibc = bool(resources._c())
    check("glibc told to keep less (nothing where there's no glibc)",
          r.stdout.strip() == str(glibc), r.stdout)
    r = subprocess.run([sys.executable, "-c", code],
                       env=dict(env, MALLOC_ARENA_MAX="4",
                                MALLOC_MMAP_THRESHOLD_="1000000"),
                       stdout=subprocess.PIPE, universal_newlines=True)
    check("what the environment sets is left as set",
          r.stdout.strip() == "False", r.stdout)


if __name__ == "__main__":
    main()
    test_malloc()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
