# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Muting: one print ("Mute this print"), the repeats of one notification
("Stop reminding"), and error codes a printer's owner doesn't want to hear
of (General › Mute error codes).

Mute this print: nothing more about the print that is running, until it
has ended; the faults (PASS_GROUPS, PASS_ROWS) and Pushraker's own
notifications still arrive. Each print has a key of its own (random,
made when the print starts, kept in <data>/pushraker/mute.json and
forgotten with the print): the link in a notification's Mute this print
button holds it, so the link is good for that print and for whoever got
the notification, and for nothing afterwards. Opening the link only
shows a page (services open links themselves, for previews): the button
on the page mutes, with a POST.

Stop reminding: a notification that is repeated until dealt with, and
Maintenance due's repeats. What it is about has a key of its own, as a
print has; it is good until that is dealt with. The first notification is
never held back, and neither is the next one about something else.

Mute error codes: codes as a user meets them ("0002-0532-0000-0002" on a
Snapmaker U1; "HMS_0300_0100_0001_0007", "0300-0100-0001-0007" or
"0300_400C" on a Bambu Lab printer), comma-separated. Compared by their
letters and digits alone.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from html import escape as html_escape
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from . import i18n

# Still sent from a muted print: the faults (the Stock notifications
# page's Faults: Error, Warning, Klipper shutdown, Power loss recovery,
# Driver running hot, Connection lost), a chamber's or a dryer's heating
# fault, and what isn't the printer's but Pushraker's (its errors, its
# updates). An incoming webhook's notification is another program's.
PASS_GROUPS = ("fault", "pushraker")
PASS_ROWS = ("chamber_fault", "dryer_fault", "test")
# ...but G-code's own notifications are the print's
MUTED_ROWS = ("macro",)
# After the print: its own end is the last that isn't told
END_ROWS = ("complete", "cancelled", "bed_cooled")

# The buttons that open a page with one button of its own, and the page's
# name beside mute_print's address (settings.Env.mute_url)
PAGES = {"mute": "mute_print", "stop": "stop_reminding"}

RX_KEY = re.compile(r"[0-9a-f]{32}")
CODE_MAX = 40          # a code's length as typed
CODES_MAX = 100        # how many


def muted_row(rid: str, group: str, webhook: bool = False) -> bool:
    """Whether a muted print keeps this notification back. rid: the
    component's name for it (custom_<name>, macro_<priority>,
    progress_<mark>); group: its row's (settings.ROWS)."""
    if rid in PASS_ROWS:
        return False
    if rid.startswith("macro_") or rid == "macro":
        return not webhook
    if rid.startswith("custom_"):
        return True
    return group not in PASS_GROUPS


def page_url(mute_url: str, kind: str) -> str:
    """A button's page, from Mute this print's ("" without that)."""
    return mute_url.rsplit("/", 1)[0] + "/" + PAGES[kind] \
        if mute_url else ""


# ---- error codes ---------------------------------------------------------

def code_key(code: Any) -> str:
    """A code as it is compared: its letters and digits, upper case,
    without Bambu Lab's "HMS" in front ("HMS_0300_0100_0001_0007", "0300-
    0100-0001-0007" and "[0300 0100 0001 0007]" are one code)."""
    key = re.sub(r"[^0-9A-Za-z]", "", str(code or "")).upper()
    return key[3:] if key.startswith("HMS") and len(key) > 3 else key


def code_shown(key: str) -> str:
    """A code as it is kept and shown in the box: in fours where it
    divides ("0300-0100-0001-0007")."""
    if len(key) >= 8 and len(key) % 4 == 0:
        return "-".join(key[i:i + 4] for i in range(0, len(key), 4))
    return key


def parse_codes(text: Any, pattern: str = ""
                ) -> Tuple[List[str], List[str]]:
    """(the codes as kept, what isn't a code) of a comma-separated list.
    pattern: what a code's key looks like on this printer (a regular
    expression); without one, anything with a digit in it that is at
    least four letters and digits long."""
    good: List[str] = []
    bad: List[str] = []
    try:
        rx = re.compile(pattern) if pattern else None
    except re.error:
        rx = None
    for part in re.split(r"[,;\n]", str(text or "")):
        part = part.strip()
        if not part:
            continue
        key = code_key(part)
        ok = len(part) <= CODE_MAX and (
            rx.fullmatch(key) is not None if rx is not None
            else len(key) >= 4 and any(c.isdigit() for c in key))
        if not ok:
            bad.append(part[:CODE_MAX])
        elif code_shown(key) not in good:
            good.append(code_shown(key))
    return good, bad


def code_keys(text: Any) -> Set[str]:
    """The muted codes of a setting, as they are compared."""
    return {code_key(c) for c in re.split(r"[,;\n]", str(text or ""))
            if code_key(c)}


def code_muted(keys: Set[str], shown: Any) -> str:
    """The muted code a fault's code is ("" none). shown: the code as a
    notification writes it. A Snapmaker U1's is also known without its
    first four digits (the level)."""
    if not keys:
        return ""
    key = code_key(shown)
    if key in keys:
        return key
    if len(key) == 16 and key.isdigit() and key[4:] in keys:
        return key[4:]
    return ""


# ---- one print's mute, kept over a restart ----------------------------------

def new_key() -> str:
    return secrets.token_hex(16)


def load(path: str) -> Optional[Dict[str, Any]]:
    """What was kept: {"key", "print" (which print: whichprint's id),
    "file", "muted", "ended"}; None without a usable one."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not RX_KEY.fullmatch(
            str(data.get("key") or "")):
        return None
    return {"key": str(data["key"]), "file": str(data.get("file") or ""),
            "print": str(data.get("print") or ""),
            "muted": data.get("muted") is True,
            "ended": data.get("ended") is True}


def save(path: str, state: Optional[Dict[str, Any]]) -> None:
    """Kept (None: forgotten). A few bytes; its folder made if needed."""
    try:
        if state is None:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({k: state.get(k) for k in
                       ("key", "print", "file", "muted", "ended")}, f)
        os.replace(tmp, path)
    except OSError:
        pass


# ---- the pages these buttons open --------------------------------------

PAGE = (
    "<!doctype html><html lang=\"__LANG__\" dir=\"__DIR__\"><head>"
    "<meta charset=\"utf-8\"><meta name=\"viewport\" content=\""
    "width=device-width, initial-scale=1\">"
    "<meta name=\"robots\" content=\"noindex\">"
    "<meta name=\"referrer\" content=\"no-referrer\">"
    "<title>__TITLE__</title><style>"
    # (the settings pages' look: their colours, card and buttons)
    ":root{--bg:#1a1a1a;--card:#2d2d2d;--accent:#4fc3f7;--text:#e0e0e0;"
    "--muted:#888;--error:#e57373}"
    "*{box-sizing:border-box}"
    "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
    "sans-serif;background:var(--bg);color:var(--text);margin:0;"
    "padding:20px;min-height:100vh}"
    ".card{background:var(--card);border-radius:8px;padding:20px 16px;"
    "max-width:420px;margin:8vh auto 0;text-align:center}"
    "h1{font-size:18px;margin:0 0 4px;overflow-wrap:anywhere}"
    ".file{color:var(--muted);font-size:14px;margin:0 0 18px;"
    "overflow-wrap:anywhere}"
    ".state{font-size:15px;margin:0 0 18px}"
    ".btn{border:none;padding:12px 24px;border-radius:6px;cursor:pointer;"
    "font-size:16px;font-weight:600;min-height:46px;background:"
    "var(--accent);color:#000;width:100%}"
    ".btn.off{background:#3d3d3d;color:#fff}"
    ".btn:disabled{opacity:.6;cursor:default}"
    ".note{color:var(--muted);font-size:13px;margin:14px 0 0}"
    ".err{color:var(--error);font-size:13px;margin:12px 0 0;"
    "min-height:1em}"
    "</style></head><body><div class=\"card\">__BODY__</div>__SCRIPT__"
    "</body></html>")

# The button: a POST, never the link itself. The page is redrawn from
# what the server answers.
SCRIPT = r"""<script>
(function () {
  var W = __WORDS__, key = __KEY__, on = __ON__, what = __WHAT__;
  var btn = document.getElementById('go'), state = document.getElementById('state'),
      err = document.getElementById('err'), note = document.getElementById('note');
  function draw() {
    state.textContent = on ? W.done : '';
    state.hidden = !on;
    btn.textContent = on ? W.undo : W.press;
    btn.classList.toggle('off', on);
    note.textContent = on ? W.still : W.what;
  }
  function over() {
    btn.remove(); state.hidden = false; state.textContent = W.over; note.textContent = '';
  }
  btn.onclick = function () {
    btn.disabled = true; err.textContent = '';
    var ask = { key: key };
    ask[what] = !on;
    fetch('mute_press', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify(ask) })
      .then(function (r) { return r.json().then(function (j) { return [r, j]; }); })
      .then(function (x) {
        var res = x[1] && (x[1].result || x[1]);
        btn.disabled = false;
        if (x[0].status === 410) return over();
        if (!x[0].ok || !res || typeof res.on !== 'boolean') throw new Error();
        on = res.on; draw();
      }).catch(function () { btn.disabled = false; err.textContent = W.failed; });
  };
  draw();
})();
</script>"""


def _doc(title: str, body: str, script: str = "") -> str:
    lang = i18n.saying() or i18n.ENGLISH
    try:
        way = "rtl" if i18n.direction() == "rtl" else "ltr"
    except Exception:
        way = "ltr"
    return (PAGE.replace("__LANG__", html_escape(str(lang)))
            .replace("__DIR__", way)
            .replace("__TITLE__", html_escape(title))
            .replace("__BODY__", body).replace("__SCRIPT__", script))


def _js(value: Any) -> str:
    """A value written into the page's script (never closing it)."""
    return json.dumps(value).replace("<", "\\u003c").replace(
        ">", "\\u003e").replace("&", "\\u0026")


def _words(kind: str) -> Dict[str, str]:
    """A page's texts: press (its title and button), done (said once it is
    pressed), undo (the button then), what (what pressing does), still
    (what comes all the same, once pressed), over."""
    failed = i18n.t("srv.mute.page.failed")
    if kind == "stop":
        return {"press": i18n.t("srv.stop.page.stop"),
                "undo": i18n.t("srv.stop.page.undo"),
                "done": i18n.t("srv.stop.page.done"),
                "what": i18n.t("srv.stop.page.what"),
                "still": i18n.t("srv.stop.page.still"),
                "over": i18n.t("srv.stop.page.over"), "failed": failed}
    return {"press": i18n.t("srv.mute.page.mute"),
            "undo": i18n.t("srv.mute.page.unmute"),
            "done": i18n.t("srv.mute.page.muted"),
            "what": i18n.t("srv.mute.page.what"),
            "still": i18n.t("srv.mute.page.faults"),
            "over": i18n.t("srv.mute.page.over"), "failed": failed}


def page(printer: str, about: str, key: str, on: bool,
         kind: str = "mute") -> str:
    """The page for what is still going on: its one button. about: the
    print's file, or what the reminders are about; on: pressed already;
    kind: which of PAGES."""
    words = _words(kind)
    body = (f"<h1>{html_escape(printer)}</h1>"
            f"<p class=\"file\">{html_escape(about)}</p>"
            "<p class=\"state\" id=\"state\" hidden></p>"
            "<button type=\"button\" class=\"btn\" id=\"go\"></button>"
            "<p class=\"note\" id=\"note\"></p>"
            "<p class=\"err\" id=\"err\" role=\"alert\"></p>")
    script = (SCRIPT.replace("__WORDS__", _js(words))
              .replace("__KEY__", _js(key)).replace("__WHAT__", _js(kind))
              .replace("__ON__", "true" if on else "false"))
    return _doc(words["press"], body, script)


def page_over(kind: str = "mute") -> str:
    """The page for a link whose print has ended, or whose reminders are
    over (or that never was one): nothing to press, and nothing about the
    printer (whoever opens it has no key)."""
    words = _words(kind)
    return _doc(words["press"],
                "<h1>Pushraker</h1><p class=\"state\">"
                f"{html_escape(words['over'])}</p>")
