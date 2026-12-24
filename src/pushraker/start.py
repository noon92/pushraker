# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How Moonraker loads Pushraker on a printer: the start is counted
(bootguard.py) before anything heavy is imported, so a start that dies
while Apprise, Pillow or a compiled package loads (out of memory, an
instruction the processor doesn't have) counts too, and after a few
Pushraker is paused with none of that imported.

Moonraker's own file for Pushraker (its components folder) says `from
pushraker.component import load_component`, on every printer since 0.2.
Importing component.py is the heavy part; so while Moonraker is loading
that file, stand_in() (called by pushraker/__init__.py) puts this module
in component's place. load_component below counts the start, then imports
the real one. Python's own modules only here, and in what it imports.
"""

from __future__ import annotations

import html
import importlib
import logging
import os
import re
import sys
from typing import Any, Dict

from . import __version__, bootguard, compat, i18n

PACKAGE = __name__.rpartition(".")[0]
COMPONENT = PACKAGE + ".component"
# The settings page, served by Moonraker (compat.register_page), and the
# same page at a short address (http://<printer>:7125/pushraker)
PAGE_ENDPOINT = "/server/pushraker/page"
PAGE_SHORT = "/pushraker"


def stand_in() -> None:
    """This module in component.py's place, until load_component imports
    the real one."""
    sys.modules.setdefault(COMPONENT, sys.modules[__name__])


def _component() -> Any:
    """The real component.py (imported now, the first time)."""
    if sys.modules.get(COMPONENT) is sys.modules.get(__name__):
        sys.modules.pop(COMPONENT, None)
    return importlib.import_module(COMPONENT)


def _on_disk() -> str:
    """The version of Pushraker's files as they are now."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "__init__.py"), encoding="utf-8") as f:
            m = re.search(r"^__version__ = ['\"]([^'\"]+)", f.read(), re.M)
        return m.group(1) if m else ""
    except (OSError, ValueError):
        return ""


def _updated() -> Any:
    """Moonraker restarts within the same process, which keeps every
    module it imported: after an update, Pushraker's old code would run
    on with the new version's files. Then: the new version's start
    module, imported afresh; None when nothing changed."""
    disk = _on_disk()
    if not disk or disk == __version__:
        return None
    now = sys.modules.get(__name__)
    if getattr(now, "__version__", "") != disk:
        logging.info("[pushraker] updated from %s to %s: loading it",
                     __version__, disk)
        old = {n: m for n, m in list(sys.modules.items())
               if n == PACKAGE or n.startswith((PACKAGE + ".",
                                                PACKAGE + "_ext_"))}
        for n in old:
            sys.modules.pop(n, None)
        importlib.invalidate_caches()
        try:
            now = importlib.import_module(__name__)
        except Exception as e:
            # (files half in place: the code that ran goes on)
            logging.warning("[pushraker] %s not loaded: %s", disk, e)
            sys.modules.update(old)
            return None
    return now


def load_component(config: Any) -> Any:
    """On the printer: Moonraker hosts the component (its pages, its
    endpoints, its start), and everything else goes over the printer's
    own API on 127.0.0.1, as off the printer (harnesses/moonraker).
    First, it never keeps the printer from starting (bootguard.py)."""
    new = _updated()
    return (new.load if new is not None else load)(config)


def load(config: Any) -> Any:
    """load_component, by the code on the disk."""
    server = config.get_server()
    try:
        app_args = server.get_app_args()
    except Exception:
        app_args = {}
    if app_args.get("pushraker_remote"):
        return _component().PushNotifications(config)
    data_path = app_args.get("data_path") or os.path.expanduser(
        "~/printer_data")
    guard = bootguard.BootGuard(data_path)
    # This start first counted
    guard.starting()
    if guard.paused():
        why = guard.why()
        guard.pause()
        return Paused(config, guard, why, lang_dir=data_path)
    try:
        return _component()._load(config, server, app_args, data_path,
                                  guard)
    except Exception:
        # Pushraker failing to load (a setting, a package missing, a
        # connector that won't load) leaves Moonraker running without it:
        # not a failed start, nor, at the next restart, a crash
        guard.stopped()
        raise


class Paused:
    """Pushraker loaded inert (bootguard.py): starts in a row didn't get
    to running steadily, or the connector isn't here yet. Nothing
    connected, downloaded or run; only a page that says so, and a way
    to turn Pushraker back on."""

    def __init__(self, config: Any, guard: Any, why: str,
                 key: str = "srv.paused.starts", lang_dir: str = "") -> None:
        self.server = config.get_server()
        self.guard = guard
        # (why, in English: what the log says; key: the same on the page,
        # in the language Pushraker was in)
        self.why, self.key, self.lang_dir = why, key, lang_dir
        logging.warning("[pushraker] paused: %s", i18n.in_english(why))
        for path in (PAGE_ENDPOINT, PAGE_SHORT):
            try:
                compat.register_page(self.server, path, self._ep_page)
            except Exception as e:
                logging.info("[pushraker] paused page %s: %s", path,
                             i18n.in_english(e))
        try:
            self.server.register_endpoint(
                "/server/pushraker/resume", ["POST"], self._ep_resume)
        except Exception as e:
            logging.info("[pushraker] resume endpoint: %s", i18n.in_english(e))

    async def _ep_page(self, web_request: Any) -> str:
        code = i18n.read_file(self.lang_dir)
        why = self.why if code == i18n.ENGLISH else i18n.t(
            self.key, code, times=bootguard.TRIPS)
        return i18n.localize(PAUSED_PAGE, code, only="").replace(
            "{why}", html.escape(why))

    async def _ep_resume(self, web_request: Any) -> Dict[str, Any]:
        self.guard.resume()
        return {"resumed": True}

    async def close(self) -> None:
        """Moonraker stopping on purpose: not a crash."""
        self.guard.stopped()


# The page while paused: plain, nothing loaded from anywhere
PAUSED_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>[[t:srv.paused.title]]</title><style>
body{background:#1a1a1a;color:#e0e0e0;font:15px system-ui,sans-serif;
margin:0;padding:24px 16px}main{max-width:560px;margin:0 auto}
h1{font-size:20px;color:#fff}button{background:#4fc3f7;color:#000;border:0;
border-radius:8px;padding:10px 16px;font-size:15px;cursor:pointer}
input{background:#111;color:#e0e0e0;border:1px solid #555;border-radius:8px;
padding:10px;font-size:15px;box-sizing:border-box;width:100%}
p.m{color:#888}</style></head><body><main><h1>[[t:srv.paused.heading]]</h1>
<p>{why}</p><p>[[t:srv.paused.printer]]</p>
<p id="login" hidden><label>[[t:srv.paused.key]]<br><input id="key"
autocomplete="off" spellcheck="false"></label></p>
<p><button id="go">[[t:srv.paused.go]]</button></p>
<p class="m" id="msg" data-going="[[t:srv.paused.going]]"
data-done="[[t:srv.paused.done]]" data-failed="[[t:srv.paused.failed]]"></p></main><script>
const key = document.getElementById('key');
// (the key the settings page was given in this browser)
try { key.value = localStorage.getItem('pushraker.apiKey') || ''; } catch (e) {}
async function post(path) {
  const k = key.value.trim();
  const r = await fetch(path, {method: 'POST', headers: k ? {'X-Api-Key': k} : {}});
  // Moonraker asks for its key: the box for it
  if (r.status === 401 || r.status === 403) document.getElementById('login').hidden = false;
  if (!r.ok) throw 'HTTP ' + r.status;
}
document.getElementById('go').onclick = async () => {
  const m = document.getElementById('msg');
  m.textContent = m.dataset.going;
  try {
    await post('/server/pushraker/resume');
    await post('/server/restart');
    m.textContent = m.dataset.done;
    setTimeout(() => location.reload(), 30000);
  } catch (e) { m.textContent = m.dataset.failed + ' ' + e; }
};
</script></body></html>"""
