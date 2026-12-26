# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The settings page on a web server of its own (nginx), for printers where
the web UI's address can't reach it.

The page is always served by Moonraker at /server/pushraker/page. A browser
reaches it through the web UI's nginx (which passes /server/ to Moonraker)
or on Moonraker's own port. Some printers have neither: a web UI without a
/server/ proxy, Moonraker's port closed to the network, or Moonraker
refusing other machines. There, `python -m pushraker install` can write an
nginx config (docs/porting-guide.md §4.6):

  --page-port PORT          a server of its own on PORT (the default page
                            server): /notifications/ is the page; /server/,
                            /machine/, /printer/, /access/ and /websocket go
                            to Moonraker. The file goes in --page-conf-dir,
                            a folder nginx.conf includes.
  --page-include-dir DIR    only the /notifications/ location, in a folder an
                            existing nginx server includes (that server must
                            already pass /server/ to Moonraker).

Each file starts with MARKER: install rewrites and uninstall removes only
files that carry it, so a hand-made file of the same name is left alone.
nginx is reloaded only when `nginx -t` accepts the change; otherwise the
file is put back as it was. What was written is recorded in RECORD (in
Moonraker's data folder), for uninstall, status and the component (the
page's UI link must not offer the page's own server as the web UI).
"""

from __future__ import annotations

import json
import os
import shlex
import socket
import subprocess
from typing import Any, Callable, Dict, List, Optional, Sequence

from .extensions import DOCS_MAIN

MARKER = ("# pushraker: its settings page. Written by `python -m pushraker "
          "install`, removed by uninstall: do not edit")
# (after MARKER, which stays the first line as it is)
BY_HAND = ("# To remove it by hand: delete this file and restart nginx. To "
           "remove Pushraker:\n"
           f"# {DOCS_MAIN}docs/guide.md#removing-by-hand\n")
PATH = "/notifications/"
SERVER_FILE = "pushraker-page.conf"
SNIPPET_FILE = "pushraker-page.conf"
RECORD = "pushraker-page.json"
CONF_DIRS = ("/etc/nginx/conf.d", "/etc/nginx/sites-enabled")
NGINX_TEST = "nginx -t -q"
NGINX_RELOAD = "nginx -s reload"
MOONRAKER = "http://127.0.0.1:7125"
# What the page asks Moonraker for (the API), plus /websocket and /access/
# for anything opened from it
PROXIED = ("/server/", "/machine/", "/printer/", "/access/")

Runner = Callable[[str], "subprocess.CompletedProcess[str]"]


class PageError(Exception):
    """Something the installer reports and stops on."""


def _headers() -> List[str]:
    # The browser's own address, so Moonraker's trusted_clients and
    # authorization still judge the browser, not nginx (127.0.0.1)
    return ["proxy_set_header Host $http_host;",
            "proxy_set_header X-Real-IP $remote_addr;",
            "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
            "proxy_set_header X-Scheme $scheme;"]


def page_location(moonraker: str = MOONRAKER) -> str:
    """The /notifications/ location: the page as Moonraker serves it."""
    m = moonraker.rstrip("/")
    lines = [f"location = {PATH.rstrip('/')} {{ return 301 {PATH}; }}",
             f"location = {PATH} {{",
             f"    proxy_pass {m}/server/pushraker/page;"]
    lines += [f"    {h}" for h in _headers()]
    lines += ['    add_header Cache-Control "no-store";', "}"]
    return "\n".join(lines) + "\n"


def snippet_text(moonraker: str = MOONRAKER) -> str:
    """For an include folder inside an existing server (--page-include-dir)."""
    return MARKER + "\n" + BY_HAND + page_location(moonraker)


def server_text(port: int, moonraker: str = MOONRAKER) -> str:
    """A server of its own (--page-port): the page and Moonraker's API."""
    m = moonraker.rstrip("/")
    # IPv4 only: printers without IPv6 (the FLSUN T1) refuse [::]
    body = [f"listen {port};",
            "client_max_body_size 64m;",
            f"location = / {{ return 302 {PATH}; }}"]
    body += page_location(m).rstrip("\n").split("\n")
    for path in PROXIED:
        body += [f"location {path} {{", f"    proxy_pass {m}{path};"]
        body += [f"    {h}" for h in _headers()]
        body.append("}")
    body += ["location /websocket {",
             f"    proxy_pass {m}/websocket;",
             "    proxy_http_version 1.1;",
             "    proxy_set_header Upgrade $http_upgrade;",
             '    proxy_set_header Connection "upgrade";',
             "    proxy_read_timeout 86400;"]
    body += [f"    {h}" for h in _headers()]
    body.append("}")
    return (MARKER + "\n" + BY_HAND + "server {\n"
            + "".join(f"    {ln}\n" for ln in body) + "}\n")


def ours(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            return f.readline().rstrip("\n") == MARKER
    except (OSError, UnicodeDecodeError):
        return False


def port_in_use(port: int, host: str = "127.0.0.1",
                timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def conf_dir(given: str = "", dirs: Sequence[str] = CONF_DIRS) -> str:
    """Where a server of its own goes: --page-conf-dir, else the first of
    nginx's usual include folders that exists."""
    if given:
        return given
    for d in dirs:
        if os.path.isdir(d):
            return d
    raise PageError("no nginx include folder found (" + ", ".join(dirs)
                    + "): give --page-conf-dir, a folder nginx.conf "
                    "includes")


def _run(cmd: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(shlex.split(cmd), stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,
                          universal_newlines=True)


def _swap(path: str, text: Optional[str], test: str, reload: str,
          run: Runner) -> bool:
    """Put `text` at `path` (None: remove it), keep it only if `nginx -t`
    accepts it, then reload nginx. Returns whether anything changed."""
    try:
        with open(path, encoding="utf-8") as f:
            before: Optional[str] = f.read()
    except FileNotFoundError:
        before = None
    if before == text:
        return False

    def back() -> None:
        if before is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(before)

    def tried(cmd: str) -> "Optional[subprocess.CompletedProcess[str]]":
        try:
            return run(cmd)
        except (OSError, ValueError) as e:
            if text is None:
                # (no nginx here any more: the file is gone from it)
                return None
            # (never a file nginx hasn't tested, nor one with no record)
            back()
            raise PageError(f"`{cmd}` can't be run ({e}): {path} put back "
                            "as it was")
    if text is None:
        os.remove(path)
    else:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    if test:
        r = tried(test)
        if r is not None and r.returncode != 0:
            back()
            raise PageError(f"nginx refused {path} (`{test}`), put back as "
                            f"it was:\n{(r.stdout or '').strip()}")
    if reload:
        r = tried(reload)
        if r is not None and r.returncode != 0:
            raise PageError(f"nginx didn't reload (`{reload}`): "
                            f"{(r.stdout or '').strip()}")
    return True


def load_record(data_dir: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(data_dir, RECORD), encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_record(data_dir: str, rec: Optional[Dict[str, Any]]) -> None:
    path = os.path.join(data_dir, RECORD)
    if rec is None:
        if os.path.exists(path):
            os.remove(path)
        return
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
        f.write("\n")


def install(data_dir: str, port: int = 0, include_dir: str = "",
            conf_folder: str = "", moonraker: str = MOONRAKER,
            test: str = NGINX_TEST, reload: str = NGINX_RELOAD,
            run: Runner = _run,
            in_use: Callable[[int], bool] = port_in_use) -> List[str]:
    """Write the page's nginx config; returns what changed (paths). A
    previous config of another kind (a port, then an include folder) is
    removed first."""
    if bool(port) == bool(include_dir):
        raise PageError("give one of --page-port and --page-include-dir")
    rec = load_record(data_dir)
    if port:
        if not 0 < port < 65536:
            raise PageError(f"--page-port {port}: not a port")
        path = os.path.join(conf_dir(conf_folder), SERVER_FILE)
        text = server_text(port, moonraker)
        mine = rec.get("path") == path and rec.get("port") == port
        if not mine and in_use(port):
            raise PageError(f"port {port} is already in use: pick a free "
                            "one (--page-port)")
    else:
        if not os.path.isdir(include_dir):
            raise PageError(f"--page-include-dir {include_dir}: no such "
                            "folder")
        path = os.path.join(include_dir, SNIPPET_FILE)
        text = snippet_text(moonraker)
    if os.path.exists(path) and not ours(path):
        raise PageError(f"{path} exists and wasn't written by Pushraker: "
                        "left alone")
    changed = []
    old = rec.get("path")
    if old and old != path and ours(old):
        if _swap(old, None, test, reload, run):
            changed.append(f"removed {old}")
    if _swap(path, text, test, reload, run):
        changed.append(path)
    new = {"path": path, "url_path": PATH, "test": test, "reload": reload}
    if port:
        new["port"] = port
    if new != rec:
        _save_record(data_dir, new)
    return changed


def uninstall(data_dir: str, run: Runner = _run) -> List[str]:
    """Remove what install wrote (only files that carry MARKER)."""
    rec = load_record(data_dir)
    path = rec.get("path")
    removed = []
    if path and ours(path):
        _swap(path, None, rec.get("test", NGINX_TEST),
              rec.get("reload", NGINX_RELOAD), run)
        removed.append(path)
    if rec:
        _save_record(data_dir, None)
    return removed


def describe(data_dir: str) -> str:
    """One line for `status`."""
    rec = load_record(data_dir)
    path = rec.get("path")
    if not path:
        return "page server: none (the page is on Moonraker's route)"
    state = "present" if ours(path) else "missing"
    where = f"port {rec['port']}" if rec.get("port") else \
        "an existing server's include folder"
    return f"page server: {rec.get('url_path', PATH)} on {where}, " \
        f"{path} ({state})"


__all__ = ["install", "uninstall", "describe", "load_record", "server_text",
           "snippet_text", "PageError", "MARKER", "PATH"]
