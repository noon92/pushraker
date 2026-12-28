#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker opened by a name that may be a website's (DNS rebinding) stays
closed, on a printer and standalone, by one rule (door.known_name); and
every way its owner opens it stays open. With what the same review found
in what the printer's Moonraker passes on, and in the login behind a proxy.

  python3 tests/test_opened_by_name.py      (standalone's needs aiohttp)
"""

import asyncio
import importlib.util
import json
import os
import re
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402
import test_security as sec  # noqa: E402

pn = tp.pn
from pushraker import compat, door  # noqa: E402
Request, Tornado, MoonRequest = tp.WebRequest, sec.Tornado, sec.MoonRequest
refused = sec.refused
_passes = _failures = 0
UA = "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0"
EVIL = "x7.evil.example"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


def browser(host, **more):
    """What a browser sends with a GET over http."""
    return dict({"Host": host, "User-Agent": UA, "Accept-Language": "en"},
                **{k.replace("_", "-"): v for k, v in more.items()})


# How people open the page, that nothing has to be set for
OPEN = {
    "an IPv4 address and port": "192.168.1.20:7125",
    "an IPv4 address": "10.0.0.7",
    "an IPv6 address and port": "[fd00::1:20]:4665",
    "an IPv6 address": "[2001:db8::20]",
    "a link-local IPv6 address": "[fe80::1%25eth0]:7125",
    "this computer": "localhost:4665",
    "this computer's address (HelixScreen, the printer's screen)":
        "127.0.0.1:7125",
    "a .local name": "printer.local",
    "...in capitals, with a dot at its end": "Printer.LOCAL.:7125",
    "a router's .lan name": "printer.lan:4408",
    "a router's .home name": "printer.home",
    "home.arpa": "printer.home.arpa",
    "a FRITZ!Box's name": "printer.fritz.box",
    "a bare name (also a Docker service's, a Tailscale machine's)":
        "pushraker:4665",
    "Docker's name for its host": "host.docker.internal:4665",
    "a Tailscale name": "printer.tail1234.ts.net",
    "the name the printer's own nginx may put there": "apiserver",
}
# ...and names that a website can have
CLOSED = {
    "a website's name": EVIL + ":7125",
    "one that starts like the printer's": "printer.local.evil.example",
    "one that starts with its address": "192.168.1.20.evil.example",
    "one that ends like a local name but isn't": "evil-local.example",
    "no name at all": "",
    "half an address": "[fd00::1",
}


def test_rule():
    print("The names Pushraker opens by")
    real, door.RESOLV = door.RESOLV, os.path.join(tp.WORK, "resolv.conf")
    try:
        if os.path.exists(door.RESOLV):
            os.remove(door.RESOLV)
        for what, host in OPEN.items():
            check(f"{what} ({host}): open", door.known_name(browser(host)))
        for what, host in CLOSED.items():
            h = browser(host)
            check(f"{what} ({host or 'empty'}): closed",
                  not door.known_name(h))
        rebound = browser(EVIL + ":7125", Origin=f"http://{EVIL}:7125")
        check("...a page of it that posts, saying the same Origin",
              not door.known_name(rebound))
        for name, value in (("X-Forwarded-Host", "printer.local"),
                            ("X-Forwarded-Proto", "https"),
                            ("X-Pushraker-Key", door.KEY),
                            ("User-Agent", "curl/8.5.0")):
            check(f"...nor with a header a page can write itself ({name})",
                  not door.known_name(dict(rebound, **{name: value})))
        check("...nor when a browser sent the https headers over http",
              not door.known_name(dict(
                  rebound, **{"Sec-Fetch-Site": "same-origin"}))
              and not door.known_name(browser(
                  EVIL, Referer=f"http://{EVIL}/", **{
                      "Sec-Fetch-Site": "same-origin"})))
        # A reverse proxy or tunnel with a certificate
        mine = "printer.example.com"
        check("a name of the owner's over https: open (the page, its "
              "requests, its saves, a link followed there)", all(
                  door.known_name(browser(mine, **h)) for h in (
                      {"Sec-Fetch-Site": "none"},
                      {"Sec-Fetch-Site": "same-origin",
                       "Referer": f"https://{mine}/"},
                      {"Sec-Fetch-Site": "same-origin",
                       "Origin": f"https://{mine}"},
                      {"Sec-Fetch-Site": "cross-site",
                       "Referer": "https://mail.example.org/"})))
        check("...by a browser too old to send those: where the proxy "
              "says https", all(
                  door.known_name(browser(mine, **dict(h, **{
                      "X-Forwarded-Proto": "https"}))) for h in (
                      {"Origin": f"https://{mine}"},
                      {"Referer": f"https://{mine}/p/a/"})))
        # (docs/tailscale.md, Open Pushraker by a name of your own, says
        # so: such a browser's typed address says nothing of https, and a
        # website's page can write the proxy's header into its requests)
        check("...its typed address, and the proxy's header alone: "
              "closed until the name is saved",
              not door.known_name(browser(mine))
              and not door.known_name(browser(
                  mine, X_Forwarded_Proto="https"))
              and door.known_name(browser(
                  mine, X_Forwarded_Proto="https"), lambda n: n == mine))
        # A website's https page (which has a certificate) that sends the
        # browser on to its own name over http, where the name leads to
        # this network: it says the https page's Referer (the page asks
        # for it) and Origin
        check("a website's https page that links to its own name over "
              "http, or posts a form there: closed",
              not door.known_name(browser(
                  EVIL + ":4665", Referer=f"https://{EVIL}/hop"))
              and not door.known_name(browser(
                  EVIL, Origin=f"https://{EVIL}",
                  Referer=f"https://{EVIL}/hop"))
              and not door.known_name(browser(
                  EVIL, Referer=f"https://{EVIL}/hop",
                  X_Forwarded_Proto="http")))
        check("...over http: when it is saved, and only that one",
              not door.known_name(browser(mine))
              and door.known_name(browser(mine), lambda n: n == mine)
              and not door.known_name(rebound, lambda n: n == mine))
        check("a proxy that puts the printer's address in Host: open",
              door.known_name(browser("192.168.1.20", X_Forwarded_Host=mine)))
        # Programs
        for ua in ("curl/8.5.0", "HomeAssistant/2026.12 aiohttp/3.11",
                   "python-requests/2.32", None):
            h = {"Host": mine, "Accept-Encoding": "gzip"}
            if ua:
                h["User-Agent"] = ua
            check(f"a program ({ua or 'says nothing of itself'}), by any "
                  "name: answered", door.known_name(h))
        check("...also one without a Host", door.known_name({}))
        # The router's own domain
        with open(door.RESOLV, "w") as f:
            f.write("# made by DHCP\nnameserver 10.0.0.1\n"
                    "search example.com. .\n")
        check("a name in the domain this network's router gives: open",
              door.known_name(browser(mine)))
        check("...not one that only ends in the same letters, nor another",
              not door.known_name(browser("evilexample.com"))
              and not door.known_name(rebound))
        check("addresses as they are saved, and the name in each", all(
            door.bare(a) == mine for a in (
                mine, mine.upper(), f"http://{mine}", f"https://{mine}/x?y",
                f"{mine}:8080", f"http://user:pw@{mine}:80/", f"{mine}."))
            and door.bare("http://[fd00::1]:80/") == "fd00::1"
            and not door.among("", ["", None]))
    finally:
        door.RESOLV = real


def moonraker_conf(cors=(), hosts=()):
    """Moonraker's authorization, with what it makes of its options."""
    def made(names):
        return [n.replace(".", "\\.").replace("*", ".*") for n in names]
    auth = types.SimpleNamespace(cors_domains=made(cors),
                                 allowed_hosts=made(hosts))
    return types.SimpleNamespace(
        lookup_component=lambda n, d=None: auth
        if n == "authorization" else d)


async def test_printer():
    print("On a printer")
    tp.reset_world()
    real, door.RESOLV = door.RESOLV, "/nonexistent"
    lan, pn._lan_ip = pn._lan_ip, lambda: "192.168.1.20"
    try:
        c = sec.component()
        await c._ep_config(Request("GET"))
        ends = c.server.endpoints
        evil = browser(EVIL + ":7125", Origin=f"http://{EVIL}:7125")
        # Every endpoint: refused by a website's name, for reading too
        wrong, keys = [], ("/hook", "/mute_print", "/stop_reminding", "/mute_press")
        for path, h in ends.items():
            for method in ("GET", "POST"):
                try:
                    got = await Tornado(method, evil).post(h, {})
                    said = "page" if isinstance(got, str) and \
                        EVIL in got else f"answered {str(got)[:80]}"
                except Exception as e:
                    said = str(getattr(e, "status_code", "")) + (
                        "" if EVIL in str(e) else " other")
                if path.endswith(keys):
                    if said in ("421", "page"):
                        wrong.append((path, method, said))
                elif said not in ("421", "page"):
                    wrong.append((path, method, said))
        check("every endpoint and page is closed under a website's name, "
              "for reading too; not the links with a key of their own",
              not wrong and len(ends) > 40, wrong)
        status = ends["/server/pushraker/status"]
        said = await refused(Tornado("GET", evil).post(status, {}))
        check("...so its page never gets the key, and reads what to do",
              said.startswith("421") and "Remote access IP or hostname"
              in said and EVIL in said, said)
        page = await Tornado("GET", browser(EVIL + ":7125")).post(
            ends[pn.PAGE_ENDPOINT], {})
        check("a person sees a page that says what to do, with the address "
              "to open", "<h1>Unknown name</h1>" in page
              and f"enter {EVIL} in the printer" in page
              and 'href="http://192.168.1.20:7125' in page
              and door.KEY not in page and "<script" not in page, page)
        page = await Tornado("GET", browser(
            'a"><img src=x>.example', )).post(ends[pn.PAGE_ENDPOINT], {})
        check("...nothing in the name becomes part of the page",
              "<img" not in page and "Unknown name" in page, page)
        with_live = await refused(Tornado("GET", browser(EVIL)).post(
            lambda _r: c._live_video_open(), None))
        check("...nor is the camera's video shown", EVIL in with_live,
              with_live)
        bad = []
        for what, host in OPEN.items():
            h = browser(host)
            page = await Tornado("GET", h).post(ends[pn.PAGE_ENDPOINT], {})
            got = await refused(Tornado("GET", h).post(status, {}))
            put = await refused(Tornado("POST", dict(
                h, Origin="http://" + host)).post(
                    ends["/server/pushraker/config"], {"name": "A"}))
            if got or put or b"Unknown name</h1>" in page:
                bad.append((what, got, put))
        check("by every name on the network: the page, reading and saving",
              not bad, bad)
        # Fluidd or Mainsail on another port or host opens Moonraker's
        # websocket at the printer's own address
        mr = sec.moonrakers()
        for when, kind in mr.kinds.items():
            for name, h, ok in (
                    ("the printer's address, from Fluidd elsewhere", browser(
                        "192.168.1.20:7125",
                        Origin="https://app.fluidd.xyz"), True),
                    ("HelixScreen's", {"Host": "127.0.0.1:7125"}, True),
                    ("a website's name", evil, False)):
                for method in ("GET", "POST"):
                    ws = mr.WebSocket("GET", h)

                    async def act(web_request):
                        return {}

                    def req(_c, args, _a="", conn=None):
                        return kind("/x", args, method, conn)
                    said = await refused(ws._process_message(
                        req, c._own_errors(act), {}))
                    check(f"{when}: the websocket, {name}, {method}: "
                          + ("answered" if ok else "refused"),
                          (said == "") if ok else said.startswith("421"),
                          said)
            said = await refused(mr.Unix()._process_message(
                kind, status, {}))
            check(f"{when}: Moonraker's Unix socket: answered", said == "",
                  said)
        # The names the owner has saved
        mine = browser("printer.example.com")
        said = await refused(Tornado("GET", mine).post(status, {}))
        check("a name of the owner's over http, not saved: closed",
              said.startswith("421"), said)
        for key, value in (("remote_host", "Printer.example.com"),
                           ("printer_url", "http://printer.example.com:80/")):
            was = c.settings
            c.settings = dict(was, remote_host="", printer_url="")
            c.settings[key] = value
            said = await refused(Tornado("GET", mine).post(status, {}))
            other = await refused(Tornado("GET", evil).post(status, {}))
            check(f"...saved as {key}: open, and no other",
                  said == "" and other.startswith("421"), (said, other))
            c.settings = was
        back = await refused(Tornado("POST", browser(
            "192.168.1.20:7125", Origin="http://192.168.1.20:7125")).post(
                ends["/server/pushraker/config"],
                {"remote_host": "printer.example.com"}))
        said = await refused(Tornado("GET", mine).post(status, {}))
        check("what the page says to do works: by the IP address, the name "
              "saved, then open by it", back == "" and said == "",
              (back, said))
        for name, conf, ok in (
                ("cors_domains has it", dict(
                    cors=["*://printer.example.com", "*.local"]), True),
                ("cors_domains has its domain", dict(
                    cors=["http://*.example.com"]), True),
                ("allowed_hosts has it", dict(
                    hosts=["printer.example.com"]), True),
                ("the usual ones", dict(cors=[
                    "*.lan", "*.local", "*://localhost",
                    "*://my.mainsail.xyz", "*://app.fluidd.xyz"]), False),
                ("one that lets every website in", dict(cors=["*"]), False),
                ("...or every one over http", dict(cors=["http://*"]),
                 False)):
            check(f"moonraker.conf: {name}: "
                  + ("open" if ok else "says nothing of this name"),
                  compat.trusts_name(moonraker_conf(**conf),
                                     "printer.example.com") is ok)
        check("...a Moonraker without either", not compat.trusts_name(
            types.SimpleNamespace(), "printer.example.com"))
        await c.close()
    finally:
        door.RESOLV, pn._lan_ip = real, lan


def shim():
    """The Moonraker connector's shim.py. (Under a name of its own: here
    "moonraker" is the tests' stand-in for Moonraker itself.)"""
    name, at = "connector_moonraker", os.path.join(
        ROOT, "harnesses", "moonraker")
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(at, "__init__.py"),
        submodule_search_locations=[at])
    sys.modules[name] = mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return importlib.import_module(name + ".shim")


async def test_relay():
    print("Standalone: what a printer's Moonraker passes on")
    tp.reset_world()
    sh = shim()
    c = sec.component()
    private = ("secret_topic_93", "dana@example.org", "smtp.example.org",
               "tk_abcdef", "remote.example.com", "Private text")
    await c._ep_config(Request("POST", {
        "enabled": True, "remote_host": "remote.example.com",
        "templates": {"complete": {"title": "Private text",
                                   "contents": "x"}},
        "destinations": [
            {"id": "a1", "name": "Phone", "type": "ntfy", "enabled": True,
             "server": "https://ntfy.sh", "topic": "secret_topic_93",
             "secret": "tk_abcdef"},
            {"id": "b2", "name": "Mail", "type": "email", "enabled": True,
             "email_host": "smtp.example.org",
             "email_username": "dana@example.org", "email_password": "hunter2",
             "email_from": "dana@example.org",
             "email_to": "dana@example.org"}]}))
    whole = json.dumps(await c._view(), default=str)
    relay = sh.Shim._relay
    view = await relay(c._ep_config, "GET", "config")(None)
    text = json.dumps(view, default=str)
    check("reading the settings through it: no topic, address, account, "
          "server or text", not any(w in text for w in private)
          and sum(w in whole for w in private) >= 5,
          [w for w in private if w in text])
    asked = await relay(c._ep_config, "GET", "config")({"problem": True})
    check("...however it is asked", set(asked) == set(view), asked)
    # What the plugin's own code reads, all of it still there
    with open(os.path.join(ROOT, "plugins", "helixscreen", "screen",
                           "main.lua"), encoding="utf-8") as f:
        lua = f.read()
    dest = set(re.findall(r"\bd\.([a-z_]+)", lua))
    row = set(re.findall(r"\brow\.([a-z_]+)", lua))
    listed = {"id", "label", "group", "available", "hidden"}
    meta = set(re.findall(r"meta\)?\.([a-z_]+)", lua)) | {"summary"}
    check("...and everything HelixScreen's plugin shows is there",
          view["enabled"] is True and dest <= set(view["destinations"][0])
          and row <= set(view["rows"]["complete"])
          and listed == set(view["meta"]["rows"][0])
          and meta <= set(view["meta"])
          and [d["name"] for d in view["destinations"]] == ["Phone", "Mail"],
          (dest, row, meta, view["destinations"]))
    save = relay(c._ep_config, "POST", "config")
    back = await save({"rows": {"complete": {"priority": "high"}}})
    check("a change from the screen is saved, and its answer holds no more",
          c.settings["rows"]["complete"]["priority"] == "high"
          and back["rows"]["complete"]["priority"] == "high"
          and not any(w in json.dumps(back, default=str) for w in private),
          back)
    await save({"destinations": [{"id": "a1", "enabled": False}]})
    d = {x["id"]: x for x in c.settings["destinations"]}
    check("...a destination turned off there keeps its topic and token",
          d["a1"]["enabled"] is False and d["a1"]["secret"] == "tk_abcdef"
          and d["a1"]["topic"] == "secret_topic_93", d["a1"])

    async def tested(_r):
        return {"ok": True, "lines": [
            "Sending to Phone (https://ntfy.sh/secret_topic_93)...",
            "Test notification sent."]}
    got = await relay(tested, "POST", "test")({"topic": "x"})
    check("a test from the screen: its last line, which the plugin shows",
          got == {"ok": True, "lines": ["Test notification sent."]}, got)
    # Mute this print
    muted = []
    c._mute_set = lambda on: muted.append(on) or True
    mute = relay(c._ep_mute, "POST", "mute")
    for args in (None, {}, [], "mute"):
        said = await refused(mute(args))
        check(f"Mute this print through it without saying so ({args!r}, as "
              "another website's form sends): refused",
              said.startswith("400") and not muted, (said, muted))
    await mute({"mute": True})
    await mute({"mute": False})
    check("...as the guide has it: muted, and unmuted",
          muted == [True, False], muted)
    check("...asking whether it is muted still works", "muted" in
          await relay(c._ep_mute, "GET", "mute")(None))
    await c.close()


def test_visitor():
    print("Who a login is from, behind a reverse proxy")
    try:
        from pushraker.standalone import host as hostmod
    except ImportError as e:
        print(f"  skipped: {e}")
        return
    who = hostmod.visitor
    for what, args, want in (
            ("no proxy", ("10.0.0.5", "", ""), "10.0.0.5"),
            ("a proxy that isn't listed: the proxy", (
                "10.0.0.2", "203.0.113.9", ""), "10.0.0.2"),
            ("...nor may anyone else say who they are", (
                "10.0.0.66", "203.0.113.9", "10.0.0.2"), "10.0.0.66"),
            ("a listed one: its visitor", (
                "10.0.0.2", "203.0.113.9", "10.0.0.2"), "203.0.113.9"),
            ("...what the visitor wrote before it counts for nothing", (
                "10.0.0.2", "1.2.3.4, 203.0.113.9", "10.0.0.2"),
             "203.0.113.9"),
            ("two proxies, as a network", (
                "172.17.0.2", "203.0.113.9, 172.17.0.3", "172.17.0.0/16"),
             "203.0.113.9"),
            ("IPv6, and an IPv4 address written as one", (
                "::ffff:10.0.0.2", "2001:db8::9", "10.0.0.2, x"),
             "2001:db8::9"),
            ("a header that isn't an address: the proxy", (
                "10.0.0.2", "unknown", "10.0.0.2"), "10.0.0.2")):
        check(what, who(*args) == want, who(*args))


async def test_standalone():
    print("Standalone")
    import test_standalone as ts
    if ts.web is None:
        print("  skipped: needs aiohttp")
        return
    from pushraker.standalone import host as hostmod
    real, door.RESOLV = door.RESOLV, "/nonexistent"
    docker, hostmod.in_docker = hostmod.in_docker, lambda: False
    own, hostmod.scan._own_address = hostmod.scan._own_address, \
        lambda: "192.168.1.30"
    slow, hostmod.asyncio = hostmod.asyncio, hostmod.asyncio
    data = tempfile.mkdtemp(prefix="opened_", dir=tp.WORK)
    host = hostmod.Host(data)
    client = ts.TestClient(ts.TestServer(host.app()))
    await client.start_server()

    async def get(name, path="/api/printers", **more):
        r = await client.get(path, headers=browser(name, **more),
                             allow_redirects=False)
        return r.status, await r.text()
    try:
        bad = [(w, h) for w, h in OPEN.items()
               if (await get(h))[0] != 200 or (await get(h, "/"))[0] != 200]
        check("by every name on the network: open", not bad, bad)
        st, text = await get(EVIL)
        check("a website's name: a program's answer says why and what to do",
              st == 421 and "General › Address"
              in json.loads(text)["error"]["message"]
              and door.KEY not in text, (st, text))
        st, text = await get(EVIL, "/")
        check("...and a person sees a page with the address to open",
              st == 421 and "<h1>Unknown name</h1>" in text
              and 'href="http://192.168.1.30:4665/"' in text
              and door.KEY not in text, (st, text))
        hostmod.in_docker = lambda: True
        st, text = await get(EVIL, "/")
        check("...in Docker, without the container's own address",
              st == 421 and "href" not in text, text)
        hostmod.in_docker = lambda: False
        r = await client.post("/p/x/server/pushraker/hook", json={},
                              headers=browser(EVIL))
        r2 = await client.get("/p/x/server/pushraker/mute_print",
                              headers=browser(EVIL))
        check("an incoming webhook and Mute this print's link: under any "
              "name", 421 not in (r.status, r2.status),
              (r.status, r2.status))
        mine = "pushraker.example.com"
        check("a name of the owner's: over https open, over http not yet",
              (await get(mine, Sec_Fetch_Site="none"))[0] == 200
              and (await get(mine))[0] == 421)
        r = await client.post("/api/address", json={"address": mine},
                              headers=browser(
                                  "192.168.1.30:4665",
                                  Origin="http://192.168.1.30:4665"))
        check("...entered as Pushraker's Address by its IP address, as the "
              "page says: open", r.status == 200
              and (await get(mine))[0] == 200
              and (await get(EVIL))[0] == 421, r.status)
        # The login behind a proxy: by address, the wait left out
        await client.post("/api/password", json={"password": "right one"})

        async def soon(_s):
            return None
        hostmod.asyncio = types.SimpleNamespace(**{
            k: getattr(slow, k) for k in dir(slow) if k[:2] != "__"})
        hostmod.asyncio.sleep = soon

        async def login(word, who):
            r = await client.post(
                "/login", data={"password": word}, allow_redirects=False,
                headers={"X-Forwarded-For": who})
            return r.status
        for _ in range(20):
            await login("wrong", "203.0.113.9")
        check("20 wrong passwords through a proxy that isn't listed: "
              "everyone behind it waits",
              await login("right one", "203.0.113.10") == 429)
        host._logins.clear()
        with open(host.hand_path) as f:
            text = f.read()
        check("trusted_proxies is in the file, ready to fill in",
              "\ntrusted_proxies:\n" in text, text)
        with open(host.hand_path, encoding="utf-8") as f:
            whole = f.read()
        with open(host.hand_path, "w", encoding="utf-8-sig") as f:
            f.write("[pushraker]\ntrusted_proxies: 10.0.0.9\n")
        os.utime(host.hand_path, (1, 1))
        check("...read as well when Notepad saved the file (a mark first)",
              host.hand().get("trusted_proxies") == "10.0.0.9", host.hand())
        with open(host.hand_path, "w", encoding="utf-8") as f:
            f.write(whole)
        with open(host.hand_path, "w") as f:
            f.write(text.replace("trusted_proxies:",
                                 "trusted_proxies: 127.0.0.1"))
        os.utime(host.hand_path, (9e8, 9e8))
        for _ in range(20):
            last = await login("wrong", "203.0.113.9")
        check("...listed: only the one who sent them waits, the owner logs "
              "in", last == 429
              and await login("right one", "203.0.113.10") == 302, last)
    finally:
        hostmod.asyncio = slow
        door.RESOLV, hostmod.in_docker = real, docker
        hostmod.scan._own_address = own
        await client.close()


async def main():
    test_rule()
    test_visitor()
    await test_printer()
    await test_relay()
    await test_standalone()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
