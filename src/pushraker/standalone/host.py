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
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional

from aiohttp import web

from .. import __version__, extensions, lowprio
from . import scan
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
        self.client = MoonrakerClient(
            conf["url"], conf.get("api_key", ""), host.session,
            conf.get("username", ""), conf.get("password", ""))
        data = os.path.join(host.data_dir, "printers", self.id)
        os.makedirs(os.path.join(data, "config"), exist_ok=True)
        self.shim = Shim(self.id, self.client, data, {
            "pushraker_extensions": os.path.join(host.data_dir,
                                                 "extensions"),
            # A harness chosen when the printer was added (its model
            # wasn't recognised); "" = by what it reports
            "pushraker_harness": conf.get("harness", "")})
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
                "login": bool(self.conf.get("api_key")
                              or self.conf.get("username")),
                "connected": self.client.connected.is_set(),
                "klipper": st, "error": self.client.last_error,
                "harness": self.harness(), "model": self.model()}

    def harness(self) -> str:
        return str(getattr(self.component.printer, "key", "generic"))

    def model(self) -> str:
        """The printer's model, as its harness knows it ("" when none)."""
        key = self.harness()
        if key == "generic":
            return ""
        model = str(getattr(self.component.printer, "model_name", "") or "")
        if model and model != "Creality printer":
            return model
        return str((extensions.REGISTRY.manifest(key) or {}).get("name")
                   or model)


class Host:
    def __init__(self, data_dir: str, port: Optional[int] = None) -> None:
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.path = os.path.join(self.data_dir, CONFIG)
        self.conf = self._load()
        # Where harnesses and plugins are downloaded: set now, so the very
        # first printer added (before any printer exists) has somewhere
        extensions.REGISTRY.configure(os.path.join(self.data_dir,
                                                   "extensions"))
        if port:
            self.conf["port"] = port
        self.session: Any = None
        self.printers: Dict[str, Printer] = {}
        # Long steps the page follows (adding a printer, a scan): id ->
        # {"lines", "done", "result", "error"}
        self.jobs: Dict[str, Dict[str, Any]] = {}
        self._tries: Dict[str, List[float]] = {}
        # The web server, so the port can move while running (run() sets
        # them; tests leave them None)
        self.runner: Any = None
        self.site: Any = None
        self.bind = "0.0.0.0"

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
                          api_key: str = "", username: str = "",
                          password: str = "", harness: str = ""
                          ) -> Printer:
        name = name.strip()[:60]
        url = url.strip().rstrip("/")
        if not re.match(r"^https?://[^\s/]+", url):
            url = "http://" + url
        if not name:
            raise ValueError("Give the printer a name")
        if harness and not extensions.REGISTRY.manifest(harness):
            raise ValueError(f"No harness {harness!r}")
        base = slug(name)
        pid, n = base, 2
        while pid in self.printers:
            pid, n = f"{base}-{n}", n + 1
        conf = {"id": pid, "name": name, "url": url,
                "api_key": api_key.strip()}
        if username:
            # Kept to log in again (standalone.json is private, mode 600)
            conf.update(username=username.strip(), password=password)
        if harness:
            conf["harness"] = harness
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
        return {"model": p.model(), "file": theirs is not None,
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

    async def macro_remove(self, p: Printer) -> Dict[str, Any]:
        """Undo macro_install: the include line (and the comment above it)
        out of printer.cfg, then the file. Only from the user's button."""
        cfg = await p.client.fetch_text("/server/files/config/printer.cfg")
        if cfg is None:
            raise RuntimeError("Couldn't read printer.cfg")
        lines = cfg.splitlines(keepends=True)
        drop = set()
        for i, line in enumerate(lines):
            if not line.strip().startswith(INCLUDE):
                continue
            drop.add(i)
            j = i - 1
            if j >= 0 and lines[j].startswith("# pushraker's macros"):
                drop.add(j)
                # and the blank lines install put around them
                if j - 1 >= 0 and not lines[j - 1].strip():
                    drop.add(j - 1)
                if i + 1 < len(lines) and not lines[i + 1].strip():
                    drop.add(i + 1)
        new = "".join(x for k, x in enumerate(lines) if k not in drop)
        if new != cfg:
            await p.client.upload("config", "printer.cfg", new.encode())
        if await p.client.fetch_text("/server/files/config/" + MACRO_FILE) \
                is not None:
            await p.client.http_json(
                "DELETE", "/server/files/config/" + MACRO_FILE)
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
        r.add_delete("/api/printers/{pid}/macros", self.h_macros_remove)
        r.add_get("/api/macros", self.h_macros_text)
        r.add_post("/api/apply", self.h_apply)
        r.add_post("/api/printers/{pid}/restart", self.h_restart)
        r.add_post("/api/password", self.h_password)
        r.add_post("/api/port", self.h_port)
        r.add_post("/api/probe", self.h_probe)
        r.add_post("/api/scan", self.h_scan)
        r.add_get("/api/jobs/{jid}", self.h_job)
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
        return web.Response(text=INDEX_HTML, content_type="text/html")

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

    def harnesses(self) -> List[Dict[str, str]]:
        """Every harness one can choose for a printer, by name."""
        reg = extensions.REGISTRY
        out = [{"id": i, "name": m.get("name") or i}
               for i, m in list(reg.catalog.items())
               + list(reg.third_party().items())
               if m.get("kind") == "harness"]
        return sorted(out, key=lambda h: h["name"].lower())

    async def h_printers(self, request: web.Request) -> web.Response:
        return web.json_response({
            "printers": sorted((p.summary() for p in self.printers.values()),
                               key=lambda x: x["name"].lower()),
            "password": bool(self.conf.get("password")),
            "port": int(self.conf.get("port") or PORT),
            "docker": in_docker(),
            "harnesses": self.harnesses(),
            "network": scan.network_guess(request.host or ""),
            "version": __version__})

    # -- long steps, followed by the page --

    def _job(self, coro_fn: Any) -> str:
        jid = secrets.token_hex(8)
        job: Dict[str, Any] = {"lines": [], "done": False, "result": None,
                               "error": ""}
        self.jobs[jid] = job

        async def run() -> None:
            try:
                job["result"] = await coro_fn(job["lines"].append)
            except Exception as e:
                job["error"] = str(e) or type(e).__name__
                job["lines"].append("Failed: " + job["error"])
            finally:
                job["done"] = True
                # Forgotten after a while
                await asyncio.sleep(600)
                self.jobs.pop(jid, None)
        asyncio.ensure_future(run())
        return jid

    async def h_job(self, request: web.Request) -> web.Response:
        job = self.jobs.get(request.match_info["jid"])
        if job is None:
            raise web.HTTPNotFound()
        return web.json_response(job, dumps=_dumps)

    async def _auth_headers(self, body: Dict[str, Any]) -> Dict[str, str]:
        """A connection test's login: an API key, or a user's token."""
        key = str(body.get("api_key") or "").strip()
        user = str(body.get("username") or "").strip()
        if user:
            urls = scan.base_urls(str(body.get("address") or ""))
            for base in urls:
                c = MoonrakerClient(base, "", self.session, user,
                                    str(body.get("password") or ""))
                try:
                    await c.login()
                    return c.headers()
                except RpcError as e:
                    if e.code in (401, 403):
                        raise ValueError("The user name or password is "
                                         "wrong") from None
                except Exception:
                    continue
            return {}
        return {"X-Api-Key": key} if key else {}

    async def h_probe(self, request: web.Request) -> web.Response:
        """The add-printer form's Test: what answers at that address, its
        model and the harness that fits, or what's wrong."""
        body = await request.json()
        address = str(body.get("address") or "").strip()
        if not scan.is_ip_address(address):
            return web.json_response({"found": False, "error_kind": "not_ip",
                                      "error": "Enter the printer's IP "
                                               "address, like 192.168.1.50 "
                                               "(add :port if its Moonraker "
                                               "isn't on a usual one)"})
        try:
            headers = await self._auth_headers(body)
        except ValueError as e:
            return web.json_response({"found": True, "login": True,
                                      "error_kind": "login",
                                      "error": str(e)})
        r = await scan.probe(self.session, address, headers)
        if r.get("login") and headers:
            r["error"] = "The API key was refused"
        return web.json_response(r)

    async def h_scan(self, request: web.Request) -> web.Response:
        body = await request.json()
        network = str(body.get("network") or "").strip() or \
            scan.network_guess(request.host or "")
        if not network:
            return web.json_response({"error": {"message": "Open this page "
                                      "by this machine's IP address to "
                                      "scan its network"}}, status=400)
        try:
            scan.check_network(network)
        except ValueError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)
        known = {scan.host_of(p.conf["url"]) for p in self.printers.values()}

        prog: Dict[str, int] = {"done": 0, "total": 0}

        async def run(say: Any) -> Any:
            found = await scan.scan(self.session, network, say,
                                    progress=prog)
            for f in found:
                f["added"] = f["address"] in known
            return found
        jid = self._job(run)
        # Read by the page while the scan runs: its progress bar
        self.jobs[jid]["progress"] = prog
        return web.json_response({"job": jid})

    def _check_new(self, body: Dict[str, Any]) -> Optional[str]:
        name = str(body.get("name") or "").strip()
        address = str(body.get("address") or body.get("url") or "").strip()
        if not name or not scan.is_ip_address(address):
            return "Give the printer a name and its IP address"
        return None

    async def _add_one(self, body: Dict[str, Any], say: Any) -> Printer:
        """One printer: what's there, its harness (and what that needs off
        the printer, the Hi's WebRTC library) downloaded, then added."""
        name = str(body.get("name") or "").strip()
        address = str(body.get("address") or body.get("url") or "").strip()
        chosen = str(body.get("harness") or "")
        headers = await self._auth_headers(body)
        reg = extensions.REGISTRY
        say(f"Looking at {address}…")
        r = await scan.probe(self.session, address, headers)
        if not r.get("found"):
            raise RuntimeError(r.get("error") or "No printer there")
        if r.get("login") and not headers:
            raise RuntimeError(r.get("error"))
        url = r["url"]
        found = r.get("harness") or ""
        harness = chosen or found
        if found:
            say(f"Found {r.get('model') or found} at {url}")
        else:
            say(f"Found a Klipper printer at {url}: no printer harness for "
                "this model" + (f"; using {harness}" if harness else ""))
        if harness:
            loop = asyncio.get_event_loop()
            if harness in reg.catalog and not reg.installed(harness):
                say(f"Downloading the {harness} harness…")
                lines: List[str] = []
                await loop.run_in_executor(lowprio.POOL, reg.install,
                                           harness, lines)
                for line in lines:
                    say(line)
            lines = []
            await loop.run_in_executor(
                lowprio.POOL,
                lambda: reg.requirements_for(harness, lines, True))
            for line in lines:
                say(line)
        p = await self.add_printer(
            name, url, str(body.get("api_key") or ""),
            str(body.get("username") or ""),
            str(body.get("password") or ""),
            chosen if chosen and chosen != found else "")
        say(f"Added {p.conf['name']}; connecting…")
        try:
            await asyncio.wait_for(p.client.connected.wait(), 10)
            say("Connected")
        except asyncio.TimeoutError:
            say("Not connected yet: " + (p.client.last_error
                                          or "still trying"))
        return p

    async def h_add(self, request: web.Request) -> web.Response:
        """One printer added, followed on the page as a job."""
        body = await request.json()
        err = self._check_new(body)
        if err:
            return web.json_response({"error": {"message": err}}, status=400)
        try:
            await self._auth_headers(body)
        except ValueError as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=400)

        async def run(say: Any) -> Any:
            return (await self._add_one(body, say)).summary()
        return web.json_response({"job": self._job(run)})

    async def h_apply(self, request: web.Request) -> web.Response:
        """Save & Apply's printers: each added in turn (and its macros
        installed, where the user said yes), one console, then a report:
        [{"name", "ok", "error", "macros"}]."""
        body = await request.json()
        todo = body.get("printers") or []
        for b in todo:
            err = self._check_new(b)
            if err:
                return web.json_response({"error": {"message": err}},
                                         status=400)

        async def run(say: Any) -> Any:
            report = []
            for b in todo:
                name = str(b.get("name") or "").strip()
                say(f"— {name} —")
                item = {"name": name, "ok": False, "error": "",
                        "macros": "skipped"}
                try:
                    p = await self._add_one(b, say)
                    item["ok"] = True
                    item["id"] = p.id
                except Exception as e:
                    item["error"] = str(e) or type(e).__name__
                    say("Failed: " + item["error"])
                    report.append(item)
                    continue
                if b.get("macros"):
                    say("Adding macros…")
                    try:
                        if not p.client.connected.is_set():
                            raise RuntimeError("not connected")
                        await self.macro_install(p)
                        item["macros"] = "installed"
                        say("Macros added (Klipper uses them after it "
                            "restarts)")
                    except Exception as e:
                        item["macros"] = "failed: " + (str(e) or
                                                       type(e).__name__)
                        say("Macros not added: " + item["macros"][8:])
                report.append(item)
            return report
        return web.json_response({"job": self._job(run)})

    async def h_port(self, request: web.Request) -> web.Response:
        body = await request.json()
        try:
            port = int(body.get("port"))
        except (TypeError, ValueError):
            port = 0
        if in_docker():
            return web.json_response({"error": {"message": "In Docker, the "
                                      "port is set by the docker run "
                                      "command's -p"}}, status=400)
        if not 1024 <= port <= 65535:
            return web.json_response({"error": {"message": "A port from "
                                      "1024 to 65535"}}, status=400)
        if port == int(self.conf.get("port") or PORT):
            return web.json_response({"port": port, "moved": False})
        moved = False
        if self.runner is not None:
            # Open the new port first, so a port in use changes nothing;
            # the old one closes once this answer has gone out
            site = web.TCPSite(self.runner, self.bind, port)
            try:
                await site.start()
            except OSError as e:
                return web.json_response({"error": {"message": f"Port {port}"
                                          f" can't be used: {e.strerror}"}},
                                         status=400)
            old, self.site, moved = self.site, site, True
            if old is not None:
                async def close() -> None:
                    await asyncio.sleep(3)
                    await old.stop()
                asyncio.ensure_future(close())
        self.conf["port"] = port
        self.save()
        return web.json_response({"port": port, "moved": moved})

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

    async def h_macros_remove(self, request: web.Request) -> web.Response:
        p = self._printer(request)
        try:
            return web.json_response(await self.macro_remove(p))
        except Exception as e:
            return web.json_response({"error": {"message": str(e)}},
                                     status=502)

    async def h_macros_text(self, request: web.Request) -> web.Response:
        """What installing the macros adds (shown before asking)."""
        with open(MACROS, encoding="utf-8") as f:
            return web.json_response({"macros": f.read(),
                                      "include": INCLUDE})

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


def in_docker() -> bool:
    """Running in pushraker's Docker image (its Dockerfile sets this):
    there the port is the docker run command's to set."""
    return os.environ.get("PUSHRAKER_DOCKER") == "1"


def run(data_dir: str, port: Optional[int] = None,
        bind: str = "0.0.0.0") -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    host = Host(data_dir, port)
    host.save()
    host.bind = bind

    async def main() -> None:
        import signal
        host.runner = web.AppRunner(host.app())
        await host.runner.setup()
        host.site = web.TCPSite(host.runner, bind, int(host.conf["port"]))
        await host.site.start()
        print(f"pushraker {__version__} standalone: http://{bind}:"
              f"{host.conf['port']}/ (data: {host.data_dir})", flush=True)
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:   # Windows
                pass
        try:
            await stop.wait()
        finally:
            await host.runner.cleanup()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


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

# The printers page: the Pushraker tab (standalone/home.html)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "home.html"), encoding="utf-8") as _f:
    INDEX_HTML = _f.read()
