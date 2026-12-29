# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""How Moonraker loads Pushraker on a printer: the start is counted
(bootguard.py) before anything heavy is imported, so a start that dies
while Pillow, Jinja2 or a compiled package loads (out of memory, an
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
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Tuple

from . import bootguard, compat, door, i18n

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
    try:
        return importlib.import_module(COMPONENT)
    except Exception as e:
        # (load_component: not a setting's fault, but the files')
        e.pushraker_import = True       # type: ignore[attr-defined]
        raise


def _files() -> Tuple[int, ...]:
    """Pushraker's files on the disk as they are now: how many, their
    size together and the newest one's time. Not only the version: a
    restart while an update was half in place has part of the old files
    with the new version's number."""
    top = os.path.dirname(os.path.abspath(__file__))
    count = size = newest = 0
    for folder, _dirs, names in os.walk(top):
        for name in names:
            if name.endswith(".py") or name == "extensions.json":
                try:
                    st = os.stat(os.path.join(folder, name))
                except OSError:
                    continue
                count, size = count + 1, size + st.st_size
                newest = max(newest, st.st_mtime_ns)
    return count, size, newest


# As they were when this was imported
FILES = _files()


def _ours() -> Dict[str, Any]:
    return {n: m for n, m in list(sys.modules.items())
            if n == PACKAGE or n.startswith((PACKAGE + ".",
                                             PACKAGE + "_ext_"))}


def _handlers(mods: Dict[str, Any]) -> List[Tuple[logging.Logger, Any]]:
    """The log handlers those modules put on Python's loggers (with the
    recording's own file)."""
    recording = getattr(mods.get(PACKAGE + ".debuglog"), "handler", None)
    out = []
    for lg in [logging.getLogger()] + [
            x for x in list(logging.Logger.manager.loggerDict.values())
            if isinstance(x, logging.Logger)]:
        for h in list(lg.handlers):
            cls = type(h)
            if h is recording or getattr(mods.get(
                    cls.__module__), cls.__name__, None) is cls:
                out.append((lg, h))
    return out


def _let_go(mods: Dict[str, Any]) -> None:
    """The version before, once another has taken its place: its threads
    (each pool ends once what it has begun or been given is done: nothing
    that is being sent is cut off) and its filters on Python's loggers. They
    would stay for as long as Moonraker runs, and all of it in memory with
    them."""
    for mod in list(mods.values()):
        for thing in list(vars(mod).values()):
            if isinstance(thing, ThreadPoolExecutor):
                thing.shutdown(wait=False)
    for lg in [logging.getLogger()] + [
            x for x in list(logging.Logger.manager.loggerDict.values())
            if isinstance(x, logging.Logger)]:
        for f in list(lg.filters):
            of = f if hasattr(f, "__globals__") else type(f)
            mod = mods.get(getattr(of, "__module__", ""))
            if mod is not None and getattr(mod, getattr(
                    of, "__name__", ""), None) is of:
                lg.removeFilter(f)


def load_component(config: Any) -> Any:
    """What Moonraker's file for Pushraker calls. Moonraker restarts
    within the same process, which keeps every module it imported: after
    an update Pushraker's old code would run on with the new version's
    files. So when they changed, the new version is imported afresh; when
    it can't be (files half in place), the code that ran goes on."""
    disk = _files()
    now = sys.modules.get(__name__)
    if getattr(now, "FILES", None) == disk:
        return now.load(config)         # type: ignore[union-attr]
    old = _ours()
    was = _handlers(old)
    logging.info("[pushraker] its files changed: loading them")
    for n in old:
        sys.modules.pop(n, None)
    importlib.invalidate_caches()
    try:
        new = importlib.import_module(__name__)
        out = new.load(config)
    except Exception as e:
        if __name__ in sys.modules and \
                not getattr(e, "pushraker_import", False):
            raise       # (it was loaded: another reason, said by it)
        logging.warning("[pushraker] the new files can't be loaded (%s): "
                        "going on with the version that ran", e)
        for n in _ours():
            sys.modules.pop(n, None)
        sys.modules.update(old)
        last = now if now is not None else sys.modules[__name__]
        last.UNLOADED = e               # type: ignore[attr-defined]
        return last.load(config)        # type: ignore[attr-defined]
    # (the version before no longer writes to the logs beside it)
    for lg, h in was:
        lg.removeHandler(h)
        try:
            h.close()
        except Exception:
            pass
    _let_go(old)
    return out


def load(config: Any) -> Any:
    """On the printer: Moonraker hosts the component (its pages, its
    endpoints, its start), and everything else goes over the printer's
    own API on 127.0.0.1, as off the printer (harnesses/moonraker).
    First, it never keeps the printer from starting (bootguard.py)."""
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
        # (never by another site's page in the user's browser: door.py)
        if not door.allowed(web_request):
            raise self.server.error("Refused: from another site",
                                    door.REFUSED)
        if not self.guard.resume():
            raise self.server.error(
                "Pushraker's folder can't be written to", 500)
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
