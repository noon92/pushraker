#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A Klipper printer with a login (an API key, or a user and a password) is
added again by a restore: the backup says which kind of login it has, never
the login itself, and the restore window asks for it before Restore works.
It was added without one, and Moonraker refused (26 Dec).

The window (window.Restore in web/index.html) runs in a real browser on an
empty page; without Playwright and a Chrome or Chromium that part is
skipped, and said so.

    python3 tests/test_restore_login.py"""

import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {detail}")


with open(os.path.join(HERE, "..", "src", "pushraker", "web", "index.html"),
          encoding="utf-8") as f:
    PAGE = f.read()


def test_backup_names_the_kind():
    """What the page writes for each printer, run as it is on the list the
    host gives the page."""
    m = re.search(r"if \(x\) (Object\.assign\(pr, \{ address:.*?\);)\n",
                  PAGE, re.S)
    check("the page's line that says where a printer is", bool(m))
    if not m:
        return None
    return m.group(1)


def test_file_keeps_only_the_kind():
    from pushraker import settings
    printers = [{"name": n, "model": "", "parts": [], "settings": {},
                 "address": "10.0.0.5", "connector": "moonraker", "way": w}
                for n, w in (("Key", "key"), ("User", "user"))]
    printers.append({"name": "Old", "model": "", "parts": [], "settings": {},
                     "address": "10.0.0.6", "connector": "moonraker"})
    data = settings.backup_file(printers, None, "0.5.0",
                                "2026-12-26T10:00:00", None, None)
    back = settings.backup_read(json.loads(json.dumps(data)))["printers"]
    check("a backup read again says which login each printer has",
          [p.get("way") for p in back] == ["key", "user", None],
          [p.get("way") for p in back])


JS = r"""
async ([src, line]) => {
  const T = (k, a) => k + (a ? ':' + Object.values(a).join(',') : '');
  T.apart = x => x;
  window.T = T; window.TH = T;
  window.Onboard = { esc: s => String(s) };
  new Function('T', 'TH', 'Onboard', src)(T, T, window.Onboard);
  // The backup: what the page adds to each printer
  const says = x => { const pr = {}; new Function('pr', 'x', line)(pr, x); return pr; };
  const out = {
    key: says({ id: 'a', address: '10.0.0.5', connector: 'moonraker', way: '', login: 'key', login_saved: true }),
    user: says({ id: 'b', address: '10.0.0.6', connector: 'moonraker', way: '', login: 'user', login_saved: true }),
    none: says({ id: 'c', address: '10.0.0.7', connector: 'moonraker', way: '', login: '' }),
    marlin: says({ id: 'd', address: '10.0.0.8', connector: 'marlin', way: 'octoprint', login: 'octoprint' }) };
  const p = (name, way) => Object.assign({ name, model: '', parts: ['general'], address: '10.0.0.5', connector: 'moonraker' }, way ? { way } : {});
  const rd = { printers: [p('Key', 'key'), p('User', 'user'), p('Old', '')] };
  const done = Restore.open(rd, 'backup.json', { here: [], sa: true, countdown: 0 });
  const q = s => document.querySelector(s), yes = q('#bk-yes');
  const type = (s, v) => { q(s).value = v; q(s).dispatchEvent(new Event('input', { bubbles: true })); };
  out.boxes = [0, 1, 2].map(i => { const b = q(`[data-mc="${i}"]`); return b ? !b.hidden && b.querySelectorAll('input').length : 0; });
  out.empty = yes.disabled;
  out.said = [...document.querySelectorAll('.nt-live-bad')].map(i => (document.getElementById(i.getAttribute('aria-describedby')) || {}).textContent);
  type('[data-code="0"]', ' abc123 ');
  out.keyOnly = yes.disabled;
  type('[data-user="1"]', 'printuser');
  out.noPassword = yes.disabled;
  type('[data-code="1"]', 'pass word ');
  out.all = yes.disabled;
  out.types = [q('[data-code="0"]').type, q('[data-code="1"]').type];
  yes.click();
  out.chosen = (await done).chosen;
  out.sent = out.chosen.map((c, i) => Restore.body(rd.printers[i], rd.printers[i].name, c));
  return out;
}
"""


def test_window_asks():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("  skip  the restore window: no Playwright")
        return
    m = re.search(r"\nwindow\.Restore = \{\n.*?\n\};\n", PAGE, re.S)
    # (how it says what is missing: every form's one way)
    fields = re.search(r"\nwindow\.Fields = .*?\n\}\)\(\);\n", PAGE, re.S)
    line = test_backup_names_the_kind()
    check("window.Restore in the page", bool(m))
    if not m or not line or not fields:
        return
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(args=["--no-sandbox"])
        except Exception:
            path = next((p for p in map(shutil.which, (
                "google-chrome", "chromium", "chromium-browser")) if p), None)
            if not path:
                print("  skip  the restore window: no Chrome or Chromium")
                return
            b = pw.chromium.launch(executable_path=path,
                                   args=["--no-sandbox"])
        pg = b.new_page()
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        out = pg.evaluate(JS, [fields.group(0) + m.group(0), line])
        b.close()
    check("no script error", not errors, errors)
    # (standalone's home page had a copy of its own, without the login: a
    # restore on a new install couldn't add these printers)
    check("what is sent has the login", [
        {k: x[k] for k in ("api_key", "username", "password") if k in x}
        for x in out["sent"]] == [
            {"api_key": "abc123"},
            {"username": "printuser", "password": "pass word "}, {}],
        out["sent"])
    with open(os.path.join(HERE, "..", "src", "pushraker", "standalone",
                           "home.html"), encoding="utf-8") as f:
        home = f.read()
    check("both pages send that", "Restore.body(" in home
          and PAGE.count("Restore.body(") == 1 and "kind: 'prusa', name"
          not in home)
    check("a backup says a printer has an API key, not which",
          out["key"].get("way") == "key" and "login" not in out["key"]
          and "login_saved" not in out["key"], out["key"])
    check("a backup says a printer has a user", out["user"].get("way")
          == "user", out["user"])
    check("a printer without a login: as before", "way" not in out["none"],
          out["none"])
    check("OctoPrint's way is kept", out["marlin"].get("way") == "octoprint",
          out["marlin"])
    check("an API key box, a name and a password box, none for an old "
          "backup", out["boxes"] == [1, 2, 0], out["boxes"])
    check("...every one that is needed is outlined, with its text",
          out["said"] == ["backup.in.need"] * 3, out["said"])
    check("Restore waits for the logins", out["empty"] and out["keyOnly"]
          and out["noPassword"] and not out["all"],
          [out[k] for k in ("empty", "keyOnly", "noPassword", "all")])
    check("the key and the password are typed unseen",
          out["types"] == ["password", "password"], out["types"])
    c = out["chosen"]
    check("what was typed goes to the restore",
          (c[0]["code"], c[1]["user"], c[1]["code"], c[2]["code"])
          == ("abc123", "printuser", "pass word ", ""), c)


def test_restore_sends_the_login():
    check("the restore adds the printer with its key or its user",
          "{ username: c.user, password: c.code }" in PAGE
          and "{ api_key: c.code }" in PAGE)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and name != "test_backup_names_the_kind":
            print(name)
            fn()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
