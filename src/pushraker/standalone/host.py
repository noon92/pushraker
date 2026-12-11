# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The standalone web server: port 4665 by default ("HONK" on a phone
keypad).

  /                       the printers: add, remove, the Klipper macros,
                          the password
  /p/<id>/                a printer's settings page (the same page as on
                          the printer)
  /p/<id>/server/pushraker/...   its API, and its incoming webhooks
  /login, /logout

Everything is behind the optional password except the incoming webhooks,
which have their own keys. The settings, one folder per printer, are under
the data folder (--data, /data in Docker): standalone.json (the printers,
their API keys, the password's hash: kept private, mode 600),
printers/<id>/config/pushraker.conf and its secrets, extensions/ (the
harnesses and plugins, shared).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional

from aiohttp import web

from .. import __version__
from .client import MoonrakerClient, RpcError
from .shim import Config, ServerError, Shim

log = logging.getLogger(__name__)

PORT = 4665
CONFIG = "standalone.json"
COOKIE = "pushraker_session"
SESSION_DAYS = 30
PBKDF2_ROUNDS = 200_000
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MACRO_FILE = "pushraker.cfg"
INCLUDE = f"[include {MACRO_FILE}]"
SAVE_CONFIG = "#*# <---------------------- SAVE_CONFIG"
PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MACROS = os.path.join(PKG, "klipper", MACRO_FILE)
# Open without the password: the incoming webhooks (they check their own
# key) and the login page
OPEN = re.compile(r"^/(login|p/[^/]+/server/pushraker/hook)$")
HOOK = re.compile(r"^/p/[^/]+/server/pushraker/hook$")
# Where to go after logging in: this host's own pages only
NEXT_RE = re.compile(r"^/(p/[a-z0-9_-]+/?)?$")
# Names this host answers to without being told (standalone.json's
# "allowed_hosts" adds others, e.g. a reverse proxy's): another name is a
# DNS rebinding page, not the user
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal")
LOGIN_TRIES = 5            # wrong passwords per address per minute


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32]
    return s or "printer"


def hash_password(password: str, salt: Optional[str] = None) -> Dict[str, str]:
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                            PBKDF2_ROUNDS).hex()
    return {"salt": salt, "hash": h}


class Request:
    """Moonraker's WebRequest, for the component's endpoints."""

    def __init__(self, action: str, args: Dict[str, Any]) -> None:
        self.action = action
        self.args = args

    def get_action(self) -> str:
        return self.action

    def get_args(self) -> Dict[str, Any]:
        return self.args


class Printer:
    """One printer: its Moonraker connection, the stand-in server, its
    component."""

    def __init__(self, host: "Host", conf: Dict[str, Any]) -> None:
        self.host = host
        self.conf = conf
        self.id = conf["id"]
        self.client = MoonrakerClient(conf["url"], conf.get("api_key", ""),
                                      host.session)
        data = os.path.join(host.data_dir, "printers", self.id)
        os.makedirs(os.path.join(data, "config"), exist_ok=True)
        self.shim = Shim(self.id, self.client, data, {
            "pushraker_extensions": os.path.join(host.data_dir,
                                                 "extensions")})
        from ..component import PushNotifications
        self.component = PushNotifications(Config(self.shim, {
            "name": conf.get("name") or self.id}))

    def start(self) -> None:
        self.client.start()

    async def close(self) -> None:
        try:
            await self.component.close()
        except Exception:
            pass
        await self.client.close()

    def summary(self) -> Dict[str, Any]:
        st = self.shim.conn.state.name.lower()
        return {"id": self.id, "name": self.conf.get("name") or self.id,
                "url": self.conf["url"],
                "api_key": bool(self.conf.get("api_key")),
                "connected": self.client.connected.is_set(),
                "klipper": st, "error": self.client.last_error,
                "harness": getattr(self.component.printer, "name",
                                   "generic")}


class Host:
    def __init__(self, data_dir: str, port: Optional[int] = None) -> None:
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.path = os.path.join(self.data_dir, CONFIG)
        self.conf = self._load()
        if port:
            self.conf["port"] = port
        self.session: Any = None
        self.printers: Dict[str, Printer] = {}
        self._tries: Dict[str, List[float]] = {}

    # -- settings --

    def _load(self) -> Dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as f:
                conf = json.load(f)
        except FileNotFoundError:
            conf = {}
        except ValueError as e:
            raise SystemExit(f"{self.path}: {e}")
        conf.setdefault("port", PORT)
        conf.setdefault("printers", [])
        conf.setdefault("password", None)
        conf.setdefault("secret", secrets.token_hex(32))
        return conf

    def save(self) -> None:
        tmp = self.path + ".part"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.conf, f, indent=1)
        os.replace(tmp, self.path)

    # -- the password --

    def _token(self, expires: int) -> str:
        msg = str(expires).encode()
        sig = hmac.new(bytes.fromhex(self.conf["secret"]), msg,
                       hashlib.sha256).hexdigest()
        return f"{expires}.{sig}"

    def _valid(self, token: str) -> bool:
        try:
            exp, _sig = token.split(".", 1)
            return int(exp) > time.time() and hmac.compare_digest(
                token, self._token(int(exp)))
        except Exception:
            return False

    def authorised(self, request: web.Request) -> bool:
        if not self.conf.get("password"):
            return True
        return self._valid(request.cookies.get(COOKIE, ""))

    async def check_password(self, password: str) -> bool:
        pw = self.conf.get("password") or {}
        if not pw:
            return True
        got = (await asyncio.get_event_loop().run_in_executor(
            None, hash_password, password, pw["salt"]))["hash"]
        return hmac.compare_digest(got, pw["hash"])

    def host_allowed(self, host: str) -> bool:
        host = host.strip().lower()
        if host.startswith("["):             # [IPv6]:port
            name = host[1:host.index("]")] if "]" in host else ""
        elif host.count(":") == 1:           # name:port
            name = host.rsplit(":", 1)[0]
        else:                                # name, or a bare IPv6
            name = host
        if not name:
            return False
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            pass
        if name == "localhost" or "." not in name or \
                name.endswith(LOCAL_SUFFIXES):
            return True
        return name in [str(h).lower() for h in
                        self.conf.get("allowed_hosts") or []]

    # -- printers --

    def _add(self, conf: Dict[str, Any]) -> Printer:
        p = Printer(self, conf)
        self.printers[p.id] = p
        p.start()
        return p

    async def add_printer(self, name: str, url: str,
                          api_key: str = "") -> Printer:
        name = name.strip()[:60]
        url = url.strip().rstrip("/")
        if not re.match(r"^https?://[^\s/]+", url):
            url = "http://" + url
        if not name:
            raise ValueError("Give the printer a name")
        base = slug(name)
        pid, n = base, 2
        while pid in self.printers:
            pid, n = f"{base}-{n}", n + 1
        conf = {"id": pid, "name": name, "url": url,
                "api_key": api_key.strip()}
        self.conf["printers"].append(conf)
        self.save()
        return self._add(conf)

    async def remove_printer(self, pid: str) -> None:
        p = self.printers.pop(pid, None)
        if p is None:
            raise KeyError(pid)
        await p.close()
        self.conf["printers"] = [c for c in self.conf["printers"]
                                 if c["id"] != pid]
        self.save()

    # -- the Klipper macros (with the user's consent only) --

    async def macro_status(self, p: Printer) -> Dict[str, Any]:
        with open(MACROS, encoding="utf-8") as f:
            ours = f.read()
        theirs = await p.client.fetch_text(
            "/server/files/config/" + MACRO_FILE)
        cfg = await p.client.fetch_text("/server/files/config/printer.cfg")
        included = bool(cfg) and any(
            line.strip().startswith(INCLUDE)
            for line in cfg.splitlines())
        return {"file": theirs is not None,
                "current": theirs is not None
                and theirs.strip() == ours.strip(),
                "included": included, "printer_cfg": cfg is not None,
                "macros": ours, "include": INCLUDE}

    async def macro_install(self, p: Printer) -> Dict[str, Any]:
        """Put pushraker.cfg in the printer's config folder and include it
        from printer.cfg (before SAVE_CONFIG's block). Only ever called
        from the button the user pressed after reading what it adds."""
        with open(MACROS, encoding="utf-8") as f:
            ours = f.read()
        cfg = await p.client.fetch_text("/server/files/config/printer.cfg")
        if cfg is None:
            raise RuntimeError("Couldn't read printer.cfg")
        await p.client.upload("config", MACRO_FILE, ours.encode())
        if not any(line.strip().startswith(INCLUDE)
                   for line in cfg.splitlines()):
            i = cfg.find(SAVE_CONFIG)
            add = f"\n# pushraker's macros (added from pushraker, "\
                  f"{time.strftime('%Y-%m-%d')})\n{INCLUDE}\n"
            cfg = (cfg[:i].rstrip("\n") + "\n" + add + "\n" + cfg[i:]) \
                if i >= 0 else cfg.rstrip("\n") + "\n" + add
            await p.client.upload("config", "printer.cfg", cfg.encode())
        return await self.macro_status(p)

    # -- the web server --

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._auth],
                              client_max_size=20 * 1024 * 1024)
        r = app.router
        r.add_get("/", self.h_index)
        r.add_get("/login", self.h_login_page)
        r.add_post("/login", self.h_login)
        r.add_post("/logout", self.h_logout)
        r.add_get("/api/printers", self.h_printers)
        r.add_post("/api/printers", self.h_add)
        r.add_delete("/api/printers/{pid}", self.h_remove)
        r.add_get("/api/printers/{pid}/macros", self.h_macros)
        r.add_post("/api/printers/{pid}/macros", self.h_macros_install)
        r.add_post("/api/printers/{pid}/restart", self.h_restart)
        r.add_post("/api/password", self.h_password)
        r.add_get("/p/{pid}", self.h_page_redirect)
        r.add_get("/p/{pid}/", self.h_page)
        r.add_route("*", "/p/{pid}/server/pushraker/{name:.+}", self.h_api)
        app.on_startup.append(self._startup)
        app.on_cleanup.append(self._cleanup)
        return app

    async def _startup(self, _app: web.Application) -> None:
        import aiohttp
        self.session = aiohttp.ClientSession()
        for conf in self.conf["printers"]:
            try:
                self._add(conf)
            except Exception:
                log.exception("[pushraker] printer %s", conf.get("id"))

    async def _cleanup(self, _app: web.Application) -> None:
        for p in list(self.printers.values()):
            await p.close()
        if self.session is not None:
            await self.session.close()

    @web.middleware
    async def _auth(self, request: web.Request, handler: Any) -> Any:
        hook = bool(HOOK.match(request.path))
        if not hook and not self.host_allowed(request.host or ""):
            return web.Response(status=421, text="Unknown host name: add "
                                "it to allowed_hosts in standalone.json")
        if request.method not in ("GET", "HEAD", "OPTIONS") and not hook:
            # Another site's page posting here (CSRF): browsers say where
            # a request comes from; programs (curl) send neither header
            origin = request.headers.get("Origin")
            site = request.headers.get("Sec-Fetch-Site", "")
            if site == "cross-site" or (origin and origin != "null" and
                                        origin.split("://", 1)[-1]
                                        != request.host):
                return web.json_response({"error": {
                    "message": "Refused: from another site"}}, status=403)
        if OPEN.match(request.path) or self.authorised(request):
            return await handler(request)
        if request.path.startswith("/api/") or (
                request.path.startswith("/p/")
                and "/server/" in request.path):
            return web.json_response(
                {"error": {"message": "Log in first"}}, status=401)
        raise web.HTTPFound("/login?next=" + request.path)

    def _printer(self, request: web.Request) -> Printer:
        p = self.printers.get(request.match_info["pid"])
        if p is None:
            raise web.HTTPNotFound(text="No such printer")
        return p

    async def h_index(self, request: web.Request) -> web.Response:
        return web.Response(text=INDEX_HTML.replace(
            "{version}", html.escape(__version__)),
            content_type="text/html")

    async def h_login_page(self, request: web.Request) -> web.Response:
        return web.Response(text=LOGIN_HTML, content_type="text/html")

    async def h_login(self, request: web.Request) -> web.Response:
        form = await request.post()
        nxt = str(request.query.get("next") or "/")
        if not NEXT_RE.match(nxt):
            nxt = "/"
        who = request.remote or ""
        now = time.monotonic()
        tries = [t for t in self._tries.get(who, []) if now - t < 60]
        self._tries[who] = tries
        if len(tries) >= LOGIN_TRIES:
            return web.Response(text=LOGIN_HTML.replace(
                "<!--err-->", "<p class=err>Too many tries: wait a "
                "minute.</p>"), content_type="text/html", status=429)
        if not await self.check_password(str(form.get("password") or "")):
            tries.append(now)
            await asyncio.sleep(1)
            return web.Response(text=LOGIN_HTML.replace(
                "<!--err-->", "<p class=err>Wrong password.</p>"),
                content_type="text/html", status=401)
        resp = web.HTTPFound(nxt)
        exp = int(time.time()) + SESSION_DAYS * 86400
        resp.set_cookie(COOKIE, self._token(exp), max_age=SESSION_DAYS
                        * 86400, httponly=True, samesite="Lax")
        raise resp

    async def h_logout(self, request: web.Request) -> web.Response:
        resp = web.HTTPFound("/login")
        resp.del_cookie(COOKIE)
        raise resp

    async def h_printers(self, request: web.Request) -> web.Response:
        return web.json_response({
            "printers": [p.summary() for p in self.printers.values()],
            "password": bool(self.conf.get("password")),
            "version": __version__})

    async def h_add(self, request: web.Request) -> web.Response:
        body = await request.json()
        try:
            p = await self.add_printer(str(body.get("name") or ""),
                                       str(body.get("url") or ""),
                                       str(body.get("api_key") or ""))
        except ValueError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)
        try:
            await asyncio.wait_for(p.client.connected.wait(), 8)
        except asyncio.TimeoutError:
            pass
        return web.json_response({"printer": p.summary()})

    async def h_remove(self, request: web.Request) -> web.Response:
        try:
            await self.remove_printer(request.match_info["pid"])
        except KeyError:
            raise web.HTTPNotFound()
        return web.json_response({"removed": True})

    async def h_macros(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await self.macro_status(p))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_macros_install(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await self.macro_install(p))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_restart(self, request: web.Request) -> web.Response:
        """FIRMWARE_RESTART, when the user presses it (the macros take
        effect then); refused while printing."""
        p = self._printer(request)
        try:
            st = await p.client.call("printer.objects.query", {
                "objects": {"print_stats": ["state"]}})
            state = ((st.get("status") or {}).get("print_stats") or {}) \
                .get("state")
            if state in ("printing", "paused"):
                return web.json_response({"error": {
                    "message": "Not while printing"}}, status=409)
            await p.client.call("printer.firmware_restart")
        except RpcError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)
        return web.json_response({"restarted": True})

    async def h_password(self, request: web.Request) -> web.Response:
        body = await request.json()
        pw = str(body.get("password") or "")
        self.conf["password"] = (await asyncio.get_event_loop()
                                 .run_in_executor(None, hash_password, pw)) \
            if pw else None
        self.conf["secret"] = secrets.token_hex(32)
        self.save()
        resp = web.json_response({"password": bool(pw)})
        if pw:
            exp = int(time.time()) + SESSION_DAYS * 86400
            resp.set_cookie(COOKIE, self._token(exp), max_age=SESSION_DAYS
                            * 86400, httponly=True, samesite="Lax")
        return resp

    async def h_page_redirect(self, request: web.Request) -> web.Response:
        raise web.HTTPFound(request.path + "/")

    async def h_page(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        page = await p.component._ep_page(Request("GET", {}))
        def js(v: Any) -> str:
            return json.dumps(v).replace("</", "<\\/")
        boot = "<script>window.PUSHRAKER_BASE=%s;window.PUSHRAKER_PRINTER=%s;"\
               "window.PUSHRAKER_PRINTERS=%s;</script>" % (
                   js(f"/p/{p.id}"), js(p.id),
                   js([{"id": x.id, "name": x.conf.get("name") or x.id}
                       for x in self.printers.values()]))
        page = page.replace("</head>", boot + "</head>", 1) \
            if "</head>" in page else boot + page
        return web.Response(text=page, content_type="text/html")

    async def h_api(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        path = "/server/pushraker/" + request.match_info["name"]
        ep = p.shim.endpoints.get(path)
        if ep is None:
            return web.json_response({"error": {"message": "Not found"}},
                                     status=404)
        methods, handler, kw = ep
        if request.method not in methods:
            return web.json_response({"error": {
                "message": "Method not allowed"}}, status=405)
        args: Dict[str, Any] = dict(request.query)
        if request.can_read_body:
            try:
                body = await request.json()
            except Exception:
                body = None
            if isinstance(body, dict):
                args.update(body)
        try:
            res = await handler(Request(request.method, args))
        except ServerError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=getattr(e, "status_code", 400))
        except Exception as e:
            log.exception("[pushraker] %s", path)
            return web.json_response({"error": {"message": str(e)}},
                                     status=500)
        if kw.get("wrap_result") is False:
            return web.Response(text=str(res), content_type="text/html")
        return web.json_response({"result": res}, dumps=_dumps)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, default=str)


def run(data_dir: str, port: Optional[int] = None,
        bind: str = "0.0.0.0") -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    host = Host(data_dir, port)
    host.save()
    print(f"pushraker {__version__} standalone: http://{bind}:"
          f"{host.conf['port']}/ (data: {host.data_dir})")
    web.run_app(host.app(), host=bind, port=int(host.conf["port"]),
                print=None)


LOGIN_HTML = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>pushraker</title><style>
body{background:#1a1a1a;color:#e0e0e0;font-family:system-ui,sans-serif;
display:flex;align-items:center;justify-content:center;min-height:90vh;
margin:0 16px}form{background:#2d2d2d;padding:24px;border-radius:10px;
width:100%;max-width:320px}h1{color:#4fc3f7;font-size:22px;margin:0 0 16px}
input{width:100%;box-sizing:border-box;padding:9px;border-radius:6px;
border:1px solid #555;background:#1a1a1a;color:#e0e0e0;font-size:15px}
button{margin-top:12px;width:100%;padding:9px;border:0;border-radius:6px;
background:#2e7d32;color:#fff;font-size:15px;cursor:pointer}
.err{color:#e57373;font-size:14px}</style></head><body>
<form method="post"><h1>pushraker</h1><!--err-->
<input type="password" name="password" placeholder="Password" autofocus
autocomplete="current-password" aria-label="Password">
<button>Log in</button></form></body></html>"""

INDEX_HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>pushraker</title><style>
:root{--bg:#1a1a1a;--card:#2d2d2d;--item:#3d3d3d;--accent:#4fc3f7;
--text:#e0e0e0;--muted:#888;--error:#e57373;--ok:#81c784;--warn:#ff9800}
*{box-sizing:border-box}body{background:var(--bg);color:var(--text);
font-family:system-ui,sans-serif;margin:0;padding:24px 16px}
main{max-width:880px;margin:0 auto}h1{color:var(--accent);font-size:22px;
display:flex;justify-content:space-between;align-items:center;gap:12px}
h1 small{font-size:13px;color:var(--muted);font-weight:normal}
.card{background:var(--card);border-radius:10px;padding:16px;
margin-bottom:16px}h2{font-size:16px;margin:0 0 12px}
.pr{border:1px solid #444;border-radius:8px;padding:12px;margin-bottom:10px}
.pr-top{display:flex;justify-content:space-between;gap:12px;
align-items:center;flex-wrap:wrap}.pr a.name{color:var(--accent);
font-weight:600;font-size:16px;text-decoration:none}.muted{color:var(--muted);
font-size:13px}.ok{color:var(--ok)}.bad{color:var(--error)}
button,.btn{background:var(--item);color:var(--text);border:0;
border-radius:6px;padding:8px 14px;font:inherit;font-size:14px;
cursor:pointer}button.go{background:#2e7d32;color:#fff}
button:disabled{opacity:.5;cursor:default}
input{background:var(--bg);color:var(--text);border:1px solid #555;
border-radius:6px;padding:8px;font:inherit;font-size:14px;width:100%}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
@media(max-width:600px){.grid{grid-template-columns:1fr}}
label{font-size:13px;color:var(--muted);display:block;margin-bottom:4px}
.macros{margin-top:10px;padding:10px;border-radius:6px;background:#262626;
font-size:14px}.macros details{margin-top:8px}.macros summary{cursor:pointer;
color:var(--accent)}pre{white-space:pre-wrap;font-size:12px;
max-height:300px;overflow:auto;background:var(--bg);padding:8px;
border-radius:6px}.row{display:flex;gap:8px;flex-wrap:wrap;
align-items:center;margin-top:8px}.msg{font-size:13px;margin-top:6px}
</style></head><body><main>
<h1><span>pushraker</span><small>standalone {version}</small></h1>
<div class="card"><h2>Printers</h2><div id="list">Loading…</div></div>
<div class="card"><h2>Add a printer</h2><div class="grid">
<div><label for="n">Name</label><input id="n" placeholder="U1 Martha"></div>
<div><label for="u">Moonraker's address</label>
<input id="u" placeholder="http://192.168.1.50:7125"></div>
<div><label for="k">API key (only if Moonraker asks for one)</label>
<input id="k" placeholder="Fluidd: Settings › Authorization"></div></div>
<div class="row"><button class="go" id="add">Add printer</button>
<span class="msg" id="addmsg"></span></div></div>
<div class="card"><h2>Password</h2><p class="muted">Off by default. With a
password, every page here asks for it (the incoming webhooks have their own
keys).</p><div class="row"><input id="pw" type="password"
placeholder="New password (empty: none)" style="max-width:320px"
autocomplete="new-password"><button id="pwset">Save</button>
<form method="post" action="/logout" style="margin:0"><button>Log out</button>
</form><span class="msg" id="pwmsg"></span></div></div>
</main><script>
const el = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(path, method, body) {
  const r = await fetch(path, {method: method || 'GET', headers: body ? {'Content-Type': 'application/json'} : {}, body: body ? JSON.stringify(body) : undefined});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((d.error && d.error.message) || ('HTTP ' + r.status));
  return d;
}
async function load() {
  const d = await api('/api/printers');
  const list = el('list');
  if (!d.printers.length) { list.innerHTML = '<p class="muted">None yet: add one below.</p>'; return; }
  list.innerHTML = '';
  for (const p of d.printers) {
    const div = document.createElement('div');
    div.className = 'pr';
    const state = p.connected ? `<span class="ok">Connected</span> · Klipper ${esc(p.klipper)}` : `<span class="bad">Not connected</span>${p.error ? ' · ' + esc(p.error) : ''}`;
    div.innerHTML = `<div class="pr-top"><div><a class="name" href="/p/${encodeURIComponent(p.id)}/">${esc(p.name)}</a><div class="muted">${esc(p.url)} · ${state}</div></div><div class="row" style="margin:0"><a class="btn" href="/p/${encodeURIComponent(p.id)}/">Settings</a><button data-rm>Remove</button></div></div><div class="macros" data-m>Checking the printer's Klipper macros…</div>`;
    div.querySelector('[data-rm]').onclick = async () => {
      if (!confirm(`Remove ${p.name}? Its notification settings here are kept on disk.`)) return;
      await api('/api/printers/' + encodeURIComponent(p.id), 'DELETE'); load();
    };
    list.append(div);
    macros(p, div.querySelector('[data-m]'));
  }
}
async function macros(p, box) {
  let m;
  try { m = await api(`/api/printers/${encodeURIComponent(p.id)}/macros`); }
  catch (e) { box.textContent = 'Klipper macros: can\'t check (' + e.message + ').'; return; }
  if (m.file && m.current && m.included) { box.innerHTML = '✓ pushraker\'s Klipper macros are installed.'; return; }
  const what = m.file && !m.current ? 'pushraker\'s Klipper macros on this printer are an older version.' : 'To get camera pictures that clearly show the finished print, and the print hooks, pushraker\'s Klipper macros need to be installed on your printer.';
  box.innerHTML = `${esc(what)} pushraker can install them for you.
<details><summary>Learn more: exactly what changes</summary>
<p>1. The file <b>pushraker.cfg</b> is ${m.file ? 'replaced' : 'added'} in the printer's config folder:</p><pre>${esc(m.macros)}</pre>
<p>2. ${m.included ? 'printer.cfg already includes it: no change.' : 'This line is added to <b>printer.cfg</b> (before its SAVE_CONFIG section, if it has one):'}</p>${m.included ? '' : `<pre>${esc(m.include)}</pre>`}
<p>Nothing else is changed. Klipper uses them after its next restart. The print-end pictures also need your PRINT_END and CANCEL_PRINT macros to call _PRINT_END_NTFY and _CANCEL_PRINT_NTFY (the file says how); pushraker doesn't edit your macros.</p></details>
<div class="row"><button class="go" data-i>Install</button><span class="msg" data-x></span></div>`;
  box.querySelector('[data-i]').onclick = async e => {
    e.target.disabled = true;
    const x = box.querySelector('[data-x]');
    x.textContent = 'Installing…';
    try {
      await api(`/api/printers/${encodeURIComponent(p.id)}/macros`, 'POST');
      box.innerHTML = '✓ Installed. Klipper uses them after it restarts. <div class="row"><button data-r>Restart Klipper now</button><span class="msg" data-y></span></div>';
      box.querySelector('[data-r]').onclick = async ev => {
        ev.target.disabled = true;
        try { await api(`/api/printers/${encodeURIComponent(p.id)}/restart`, 'POST'); box.querySelector('[data-y]').textContent = 'Restarting.'; }
        catch (err) { box.querySelector('[data-y]').textContent = err.message; ev.target.disabled = false; }
      };
    } catch (err) { x.textContent = err.message; e.target.disabled = false; }
  };
}
el('add').onclick = async () => {
  el('add').disabled = true; el('addmsg').textContent = 'Connecting…';
  try {
    const d = await api('/api/printers', 'POST', {name: el('n').value, url: el('u').value, api_key: el('k').value});
    el('addmsg').textContent = d.printer.connected ? 'Added.' : 'Added, not connected yet: ' + (d.printer.error || 'check the address');
    el('n').value = el('u').value = el('k').value = '';
    load();
  } catch (e) { el('addmsg').textContent = e.message; }
  el('add').disabled = false;
};
el('pwset').onclick = async () => {
  try { const d = await api('/api/password', 'POST', {password: el('pw').value}); el('pwmsg').textContent = d.password ? 'Password set.' : 'No password.'; el('pw').value = ''; }
  catch (e) { el('pwmsg').textContent = e.message; }
};
load().catch(e => { el('list').textContent = e.message; });
</script></body></html>"""
