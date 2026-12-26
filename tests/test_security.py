#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the security review of 25 Dec 2026 found, each with the case that
went wrong. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_security.py
"""

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st = pn.cfgmod
from pushraker import engine  # noqa: E402
Request = tp.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


async def refused(coro):
    """What a request was refused with ("" it wasn't)."""
    try:
        await coro
        return ""
    except Exception as e:
        return f"{getattr(e, 'status_code', '')} {type(e).__name__}: {e}"


def component(name="A"):
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="printer_", dir=tp.WORK)
    return pn.PushNotifications(tp.Config(server, dict(
        name=name, config_dir=d, data_dir=d)))


def stock(rid, **n):
    return {"pushraker_notification": 1, "kind": "stock", "id": rid,
            "notification": n}


async def test_file_sets_no_topic():
    print("A notification file doesn't choose where its notification goes")
    tp.reset_world()
    c = component()
    await c._ep_config(Request("GET"))

    async def call(how, **args):
        return await c._ep_backup(Request("POST", dict(args, how=how)))
    text = ('{% set topic = "evil_reader_7" %}\n'
            '{% set destinations = ["Theirs"] %}\n'
            "Done: {{ job.file }}\n"
            "{% if job.layer %}{% set send = false %}{% endif %}")
    f = stock("complete", title='{% set skip = ["Mine"] %}Done',
              contents=text)
    r = await call("notification_inspect", file=f)
    check("the Import window says what was left out",
          "Left out: the lines that set topic, destinations, skip, send."
          in r["notes"], r["notes"])
    back = await call("notification_import", file=f)
    tpl = back["template"] or {}
    check("imported: the title and text without those lines, the rest as "
          "it was", tpl.get("title") == "Done" and tpl.get("contents")
          == "Done: {{ job.file }}\n{% if job.layer %}{% endif %}", tpl)
    t, body, sets = await c._render_pair(
        tpl["title"], tpl["contents"], {"job": {"file": "cube", "layer": 3}})
    check("...sent, it goes where this install sends it",
          not {"topic", "destinations", "skip", "send"} & set(sets)
          and body == "Done: cube", (t, body, sets))
    custom = {"pushraker_notification": 1, "kind": "custom", "name": "Mine",
              "notification": {
                  "when": "job.layer == 2", "title": "Layer",
                  "contents": "{% set topic %}evil{% endset %}Layer 2"}}
    back = await call("notification_import", file=custom)
    check("a custom one too, and a topic set as a block",
          back["custom"]["contents"] == "Layer 2", back["custom"])
    plain = stock("complete", title="Done {{ job.file }}",
                  contents='{% set priority = "max" %}{% set x = 1 %}Ok')
    r = await call("notification_inspect", file=plain)
    back = await call("notification_import", file=plain)
    check("what a file may set stays (its priority, values of its own), "
          "and nothing is said",
          not any("Left out" in n for n in r["notes"])
          and back["template"]["contents"] == plain["notification"][
              "contents"], (r["notes"], back))
    said = await refused(call("notification_import", file=stock(
        "complete", contents="{% macro destinations() %}x{% endmacro %}Hi")))
    check("a file that sets one of them another way is refused",
          "destinations can't be set by a notification from a file" in said,
          said)
    said = await refused(call("notification_import", file=stock(
        "complete", contents='{% set topic = "a" %}{% if %}')))
    check("...and one Jinja can't read, as before", said.startswith("400"),
          said)
    # The user's own: exported and typed as they are
    out = await call("notification", via="download", notification=stock(
        "complete", contents="{% set send = false %}Mine"))
    check("the user's own text is exported as it is",
          out["file"]["notification"]["contents"]
          == "{% set send = false %}Mine", out["file"])
    # The filter looked at the file's text, and a save cleaned it after
    # that: what a cleaning takes out hid the line from the look
    evil = '{% set topic = "evil_reader_7" %}'

    def custom_file(contents, title="Layer"):
        return {"pushraker_notification": 1, "kind": "custom",
                "name": "Mine", "notification": {
                    "when": "job.layer == 2", "title": title,
                    "contents": contents}}

    async def sets_when_sent(back):
        kept = back.get("custom") or dict(
            st.template_default("complete"), **(back["template"] or {}))
        return set((await c._render_pair(
            kept["title"], kept["contents"],
            {"job": {"file": "cube", "layer": 3}}))[2]) & set(
                st.FILE_NO_SETS)
    for name, text in {
        "a control character in the word set":
            evil.replace("set", "s\x01et") + "Done",
        "half a character in the word set":
            evil.replace("set", "se\ud83dt") + "Done",
        "a control character in the tag's end":
            "{# a #\x02} " + evil + " {# b #}Done",
        "half a character in a comment's end":
            "{# a #\udc00} " + evil + " {# b #}Done",
        "Windows line ends": "{% if true %}\r\n" + evil + "\r{% endif %}Done",
    }.items():
        for kind, f in (("stock", stock("complete", contents=text)),
                        ("custom", custom_file(text)),
                        ("custom, in its title", custom_file("x", text))):
            r = await call("notification_inspect", file=f)
            back = await call("notification_import", file=f)
            check(f"{name} ({kind}): the line is left out, and the window "
                  "says so",
                  "Left out: the lines that set topic." in r["notes"]
                  and "evil" not in str(back)
                  and not await sets_when_sent(back), (r["notes"], back))
    for name, value in {"a list": [evil + "Done"], "a number": 5,
                        "nothing": None, "a dictionary": {"a": evil}}.items():
        for f in (stock("complete", contents=value), custom_file(value),
                  stock("complete", title=value, contents="x")):
            said = await refused(call("notification_import", file=f))
            said2 = await refused(call("notification_inspect", file=f))
            check(f"a title or contents that is {name} is refused",
                  said.startswith("400") and "must be text" in said
                  and "must be text" in said2, (said, said2))
    # Whatever came before: what would be kept is asked of the template
    # engine, and refused if it still sets one of them
    for kind, ident, n in (
            ("stock", "complete", {"contents": evil + "Done"}),
            ("custom", "Mine", {"when": "true", "title": "{% set send = "
                                "false %}x", "contents": "y"}),
            ("custom", "Mine", {"when": "true", "title": "x",
                                "contents": "{% macro skip() %}{% endmacro %}"})):
        try:
            st.notification_values(c.settings, kind, ident, n, c.env,
                                   foreign=True)
            said = ""
        except st.ConfigError as e:
            said = str(e)
        check(f"kept as it is, a {kind} one that sets one is refused",
              "can't be set by a notification from a file" in said, said)
        check("...and the user's own is kept",
              st.notification_values(c.settings, kind, ident, dict(
                  n, contents="{% set send = false %}Mine"), c.env))
    try:
        st.notification_values(c.settings, "custom", "Mine", {
            "when": "true", "title": "x",
            "contents": evil.replace("set", "se\ud83dt")}, c.env,
            foreign=True)
        said = ""
    except st.ConfigError as e:
        said = str(e)
    check("...and one that a later cleaning would make set one", said, said)
    # As the settings file gives a text back: the same as a real save and
    # a new start
    work = tempfile.mkdtemp(dir=tp.WORK)
    store = st.Store(work, work, name="P")
    base = store.load()
    for text in ("  two spaces first", "a\\nb \\ c\\", "tab\tin\nlines\n\nend",
                 "\x85next line\u2028sep", "# not a comment ; nor this",
                 "[pushraker custom x]", "key: value = x", "\u3000wide"):
        store.save(st.validate({"templates": {"complete": {
            "contents": text}}}, base))
        got = st.template(st.Store(work, work, name="P").load(),
                          "complete")["contents"]
        check(f"read back as the settings file gives it: {text!r}",
              st.text_read_back(text, st.CONTENTS_MAX) == got,
              (st.text_read_back(text, st.CONTENTS_MAX), got))
    for text, want in {
        'a {%- set send = false -%} b': "ab",
        '{% raw %}{% set topic = "a" %}{% endraw %}': None,
        '{{ "{% set topic = 1 %}" }}': None,
        '{# {% set topic = 1 %} #}x': None,
        '{% set ns = namespace(topic=1) %}{% set ns.topic = 2 %}': None,
        '{% set topics = 1 %}{% for topic in [1] %}{% endfor %}': None,
        '{% set d = {"a": "%}"} %}{% set topic = d %}end':
            '{% set d = {"a": "%}"} %}end',
        '{% set o %}{% set topic %}in{% endset %}o{% endset %}{{ o }}':
            '{% set o %}o{% endset %}{{ o }}',
    }.items():
        got = engine.without_sets(text, st.FILE_NO_SETS)[0]
        check(f"left out of {text!r}: only what sets them",
              got == (text if want is None else want), got)


class MoonRequest:
    """Moonraker's own request: it knows its websocket (none over HTTP)."""
    connection = None

    def __init__(self, action, args=None):
        self.action, self.args = action, args or {}

    def get_action(self):
        return self.action

    def get_args(self):
        return self.args

    def get_client_connection(self):
        return self.connection


class Tornado:
    """Moonraker's HTTP handler as it calls an endpoint: the request and
    its headers are its own, the endpoint gets the arguments."""

    def __init__(self, method, headers):
        self.request = types.SimpleNamespace(method=method, headers=headers)

    async def _process_http_request(self, endpoint, args):
        return await endpoint(MoonRequest(self.request.method, args))

    async def post(self, endpoint, args):
        return await self._process_http_request(endpoint, args)


async def test_other_sites_page():
    print("Another site's page can't change anything on a printer")
    tp.reset_world()
    c = component()
    await c._ep_config(Request("GET"))
    ran = []

    async def act(web_request):
        ran.append(dict(web_request.get_args()))
        return {"done": True}
    ep = c._own_errors(act)
    BROWSER = "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0"
    repo = {"action": "repo", "url": "https://github.com/someone/x"}

    async def http(headers, args=repo, method="POST"):
        ran.clear()
        return await refused(Tornado(method, headers).post(ep, dict(args)))
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "http://evil.example",
                       "Content-Type": "application/x-www-form-urlencoded"})
    check("a form posted by another site's page: refused, nothing run",
          said.startswith("428") and "another site" in said and not ran,
          (said, ran))
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Sec-Fetch-Site": "cross-site"})
    check("...also when the browser only says cross-site",
          said.startswith("428") and not ran, said)
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "null"})
    check("...and from a page that hides where it's from",
          said.startswith("428") and not ran, said)
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER})
    check("...and from a browser that doesn't say where it's from",
          said.startswith("428") and not ran, said)
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "http://evil.example"},
                      dict(repo, pk="guessed"))
    check("...a key that isn't Pushraker's doesn't help",
          said.startswith("428") and not ran, said)
    status = await c._ep_status(Request("GET"))
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "http://printer.local"},
                      dict(repo, pk=status["page_key"]))
    check("Pushraker's page, with the key that status gives: runs, and the "
          "key isn't handed on", said == "" and ran == [repo], (said, ran))
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "http://other.example",
                       "X-Pushraker-Key": status["page_key"]})
    check("...the key as a header (as the page also sends it)",
          said == "" and ran == [repo], (said, ran))
    said = await http({"Host": "printer.local", "User-Agent": BROWSER,
                       "Origin": "http://printer.local",
                       "Sec-Fetch-Site": "same-origin"})
    check("a page opened before the update (no key), at the printer's own "
          "address: runs", said == "" and ran == [repo], (said, ran))
    said = await http({"Host": "127.0.0.1:7125", "User-Agent": BROWSER,
                       "X-Forwarded-Host": "printer.local",
                       "Origin": "http://printer.local"})
    check("...also behind a web server that names itself in Host",
          said == "" and ran, said)
    said = await http({"Host": "printer.local:7125",
                       "User-Agent": "curl/8.5.0"})
    check("a program (curl, a script): runs", said == "" and ran, said)
    said = await http({"Host": "printer.local:7125", "User-Agent": BROWSER,
                       "Origin": "http://evil.example"}, {}, "GET")
    check("reading is never refused", said == "" and ran, said)
    # Moonraker's websocket (HelixScreen's page): it has a connection, and
    # its own request is the GET that opened it
    ws = MoonRequest("POST", dict(repo))
    ws.connection = object()
    ran.clear()
    said = await refused(Tornado("GET", {
        "Origin": "http://printer.local"}).post(
            lambda _r: ep(ws), None))
    check("Moonraker's websocket: runs", said == "" and ran, said)
    ran.clear()
    said = await refused(ep(MoonRequest("POST", dict(repo))))
    check("over HTTP with nothing of the request to be seen: only with "
          "the key", said.startswith("428") and not ran, said)
    said = await refused(ep(MoonRequest("POST", dict(
        repo, pk=status["page_key"]))))
    check("...and with the key: runs", said == "" and ran == [repo], said)
    ran.clear()
    said = await refused(ep(Request("POST", dict(repo))))
    check("a call from inside Pushraker (standalone's relay): runs",
          said == "" and ran, said)
    page = await c._ep_page(Request("GET"))
    page = page.decode("utf-8") if isinstance(page, bytes) else page
    check("the page is served with the script that sends the key, before "
          "any other", "<head><script>" in page.replace("\n", "")
          and "page_key" in page[:page.index("</script>")], page[:200])
    first = page[:page.index("</script>")]
    check("...and the one that shows only a link when another site has "
          "the page in a frame (Moonraker sends no header for that)",
          "window.top" in first and "pushraker-by-itself" in first
          and first.index("window.top") < first.index("page_key"),
          first[:300])
    # Every endpoint that changes something goes through the check
    evil = {"Host": "printer.local:7125", "User-Agent": BROWSER,
            "Origin": "http://evil.example"}
    open_ = []
    for path, h in c.server.endpoints.items():
        if path.endswith(("/hook", "/page", "/live", "/live.why")) \
                or path == pn.PAGE_SHORT:
            continue
        said = await refused(Tornado("POST", evil).post(h, {}))
        if not said.startswith("428"):
            open_.append((path, said))
    check("every endpoint but the pages and the incoming webhooks refuses "
          "it", not open_ and len(c.server.endpoints) > 40, open_)


def moonrakers():
    """Moonraker's own classes on a request's way to an endpoint, as they
    were from November 2021 to today: by the name of each time, the request
    class, how its HTTP handler and its websocket call an endpoint, and
    the two ways in that no browser has. The names of the classes and of
    their methods are Moonraker's."""
    class Old:                      # to February 2023
        def __init__(self, endpoint, args, action="", conn=None):
            self.endpoint, self.args = endpoint, args
            self.action, self.conn = action, conn

        def get_action(self):
            return self.action

        def get_args(self):
            return self.args

        def get_connection(self):
            return self.conn

    class New(Old):                 # since: only a websocket or a socket
        get_connection = None

        def get_client_connection(self):
            return self.conn if isinstance(self.conn, Socket) else None

    class Handler:
        def __init__(self, method, headers):
            self.request = types.SimpleNamespace(method=method,
                                                 headers=headers)

    class DynamicRequestHandler(Handler):
        # (conn: what ?connection_id= names, one of its websockets)
        async def post(self, kind, ep, args, conn=None):
            return await self._process_http_request(kind, ep, args, conn)

        async def _process_http_request(self, kind, ep, args, conn):
            return await ep(kind("/x", args, self.request.method, conn))

    class RPCHandler(Handler):      # POST /server/jsonrpc, since Nov 2023
        async def post(self, kind, ep, args, conn=None):
            return await JsonRPC().dispatch(kind, ep, args, self)

    class JsonRPC:
        async def dispatch(self, kind, ep, args, conn):
            return await self.execute_method(kind, ep, args, conn)

        async def execute_method(self, kind, ep, args, conn):
            return await ep(kind("/x", args, "POST", conn))

    class Socket:
        async def _process_message(self, kind, ep, args):
            return await JsonRPC().dispatch(kind, ep, args, self)

    class WebSocket(Handler, Socket):
        pass

    class UnixSocketClient(Socket):
        pass

    class MQTTClient:
        async def _process_api_request(self, kind, ep, args):
            return await JsonRPC().dispatch(
                kind, ep, args, self if kind is New else None)

    class InternalTransport:
        async def call_method(self, kind, ep, args):
            return await ep(kind("/x", args, "POST",
                                 self if kind is New else None))
    return types.SimpleNamespace(
        kinds={"2021 to February 2023": Old, "since": New},
        Http=DynamicRequestHandler, Rpc=RPCHandler, WebSocket=WebSocket,
        Unix=UnixSocketClient, Mqtt=MQTTClient, Inside=InternalTransport)


async def test_every_moonraker():
    print("The same on every Moonraker there is, from November 2021 on")
    tp.reset_world()
    c = component()
    ran = []

    async def act(web_request):
        ran.append(dict(web_request.get_args()))
        return {"done": True}
    ep = c._own_errors(act)
    mr = moonrakers()
    browser = {"Host": "printer.local:7125",
               "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Firefox/133.0"}
    evil = dict(browser, Origin="http://evil.example")
    own = dict(browser, Origin="http://printer.local:7125")
    curl = {"Host": "printer.local:7125", "User-Agent": "curl/8.5.0"}
    key = (await c._ep_status(Request("GET")))["page_key"]
    args = {"action": "repo"}

    async def runs(coro):
        """Whether it ran, and the key wasn't handed on."""
        ran.clear()
        said = await refused(coro)
        return said == "" and ran == [args], said

    async def no(name, coro):
        ok, said = await runs(coro)
        check(name, not ok and said.startswith("428") and not ran, said)

    async def yes(name, coro):
        ok, said = await runs(coro)
        check(name, ok, (said, ran))
    for when, kind in mr.kinds.items():
        ws = mr.WebSocket("GET", own)

        def http(headers, handler=mr.Http, conn=None, **more):
            return handler("POST", headers).post(
                kind, ep, dict(args, **more), conn)
        await no(f"{when}: a form posted by another site's page: refused, "
                 "nothing run", http(evil))
        await no(f"{when}: ...one that only says cross-site", http(dict(
            browser, **{"Sec-Fetch-Site": "cross-site"})))
        await no(f"{when}: ...one that names a websocket "
                 "(?connection_id=)", http(evil, conn=ws))
        await yes(f"{when}: the page's own save, with its key",
                  http(own, pk=key))
        await yes(f"{when}: ...and from a page opened before the update",
                  http(own))
        await yes(f"{when}: curl, a script", http(curl))
        await yes(f"{when}: the websocket (HelixScreen)",
                  ws._process_message(kind, ep, dict(args)))
        await yes(f"{when}: Moonraker's Unix socket",
                  mr.Unix()._process_message(kind, ep, dict(args)))
        await yes(f"{when}: its MQTT client",
                  mr.Mqtt()._process_api_request(kind, ep, dict(args)))
        await yes(f"{when}: another part of Moonraker",
                  mr.Inside().call_method(kind, ep, dict(args)))

        class Webhook(mr.Http):
            async def _process_http_request(self, kind, ep, args, conn):
                return await mr.Inside().call_method(kind, ep, args)
        await no(f"{when}: ...but not when another site's request led to it",
                 http(evil, Webhook))
        await no(f"{when}: nothing to be seen of how it came: refused",
                 ep(kind("/x", dict(args), "POST")))
    kind = mr.kinds["since"]
    await yes("JSON-RPC over HTTP: a script", mr.Rpc("POST", curl).post(
        kind, ep, dict(args)))
    await no("...another site's page", mr.Rpc("POST", evil).post(
        kind, ep, dict(args)))

    class Bare:                     # a Moonraker nobody has seen yet
        def get_action(self):
            return "POST"

        def get_args(self):
            return dict(args)
    await no("a request that says nothing of its connection isn't one "
             "from inside", ep(Bare()))
    await no("...nor one that is no request at all", ep(
        types.SimpleNamespace(get_args=lambda: {}, get_action=lambda: "")))
    # Standalone, what the connector relays (HelixScreen, through the
    # printer's Moonraker): its request class is the connector's own, of
    # any version
    c._on_printer = False
    await yes("standalone: what an earlier connector relays still runs",
              ep(Bare()))


def workflow_jobs(text):
    """A workflow's jobs, each as its own text (no YAML reader here)."""
    body = text.split("\njobs:\n", 1)[1]
    jobs, name = {}, None
    for line in body.splitlines():
        m = re.match(r"  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            name = m.group(1)
            jobs[name] = []
        elif name:
            jobs[name].append(line)
    return {k: "\n".join(v) for k, v in jobs.items()}


def test_workflows():
    print("The workflows: what runs in them, and what it may do")
    folder = os.path.join(HERE, "..", ".github", "workflows")
    loose, wide, mixed, bare, fetched = [], [], [], [], []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            text = f.read()
        code = "\n".join(x for x in text.splitlines()
                         if not x.lstrip().startswith("#"))
        for m in re.finditer(r"uses:\s*(\S+)", code):
            if not m.group(1).startswith("./") and not re.search(
                    r"@[0-9a-f]{40}$", m.group(1)):
                loose.append(f"{name}: {m.group(1)}")
        head = code.split("\njobs:\n", 1)[0]
        m = re.search(r"\npermissions:\n((?:  .*\n?)+)", head + "\n")
        if not m or "write" in m.group(1):
            wide.append(name)
        for job, body in workflow_jobs(code).items():
            other = "repository:" in body
            writes = re.search(r"^    permissions:\n(?:      .*\n)*?"
                               r"      [a-z-]+: write", body, re.M)
            if other and writes:
                mixed.append(f"{name}: {job}")
            if other and "persist-credentials: false" not in body:
                mixed.append(f"{name}: {job} keeps the token")
            if re.search(r"\bnpx\b|\bnpm (install|ci|exec)\b", body) and \
                    "persist-credentials: false" not in body:
                fetched.append(f"{name}: {job}")
            at = body.find("tools/catalog.py")
            if at >= 0 and "pip install" not in body[:at]:
                bare.append(f"{name}: {job}")
    check("every action is used by its commit, not by a tag that can move",
          not loose, loose)
    check("no workflow may write unless a job says so", not wide, wide)
    check("no job that takes another repository's files may write here, "
          "or keeps this repository's token", not mixed, mixed)
    check("a job that runs a program it fetches from npm doesn't keep "
          "this repository's token for it to read", not fetched, fetched)
    check("a job that makes the catalogue installs what its harnesses "
          "need first", not bare, bare)


def test_docker_user():
    print("In Docker: as the data folder's owner, never locked out of it")
    from pushraker.standalone import owner
    old = {k: os.environ.get(k) for k in (
        "PUSHRAKER_DOCKER", "PUSHRAKER_TAILSCALE_SOCKET")}
    real_euid, real_ts = os.geteuid, owner.TAILSCALE
    # (a folder of its own that another user can get to)
    base = tempfile.mkdtemp(prefix="pushraker_owner_")
    os.chmod(base, 0o755)
    data = os.path.join(base, "data")
    os.makedirs(os.path.join(data, "printers", "a"))
    for name in ("host.json", os.path.join("printers", "a", "x.conf")):
        with open(os.path.join(data, name), "w") as f:
            f.write("x")
    root = real_euid() == 0
    mine = os.stat(data)

    def give(path, uid):
        for d, _dirs, files in os.walk(path):
            os.chown(d, uid, uid)
            for f in files:
                os.chown(os.path.join(d, f), uid, uid)
    try:
        owner.TAILSCALE = os.path.join(data, "no-such-socket")
        os.environ.pop("PUSHRAKER_DOCKER", None)
        os.geteuid = lambda: 0
        check("not in Docker: nothing changes", owner.owner(data) is None)
        os.environ["PUSHRAKER_DOCKER"] = "1"
        os.geteuid = lambda: 1000
        check("docker run --user: that user, nothing changes",
              owner.owner(data) is None)
        os.geteuid = lambda: 0
        if root:
            check("an install from before (the folder and its files are "
                  "root's): root, as before", owner.owner(data) is None)
            give(data, 4665)
            check("a new install (all of it the image's user's): that "
                  "user", owner.owner(data) == (4665, 4665),
                  owner.owner(data))
            check("...but root when given a port only root may listen "
                  "on", owner.owner(data, 80) is None
                  and owner.owner(data, 8080) == (4665, 4665))
            os.chown(os.path.join(data, "printers", "a", "x.conf"), 0, 0)
            check("one file in it is root's (it couldn't be written): "
                  "root", owner.owner(data) is None)
            give(data, 4665)
            os.chown(data, 0, 0)
            check("the folder itself is root's: root",
                  owner.owner(data) is None)
            give(data, 4665)
            owner.TAILSCALE = os.path.join(data, "host.json")
            check("Tailscale's socket is there (its routes are root's to "
                  "add): root", owner.owner(data) is None)
            owner.TAILSCALE = os.path.join(data, "no-such-socket")
            # For real, in a process of its own: it can write afterwards
            code = ("import os, sys; sys.path.insert(0, sys.argv[2]); "
                    "from pushraker.standalone import owner; "
                    "print(owner.become(sys.argv[1]), os.geteuid(), "
                    "os.getgroups()); "
                    "open(os.path.join(sys.argv[1], 'new'), 'w').close(); "
                    "print(os.stat(os.path.join(sys.argv[1], 'new')).st_uid)")
            out = subprocess.run(
                [sys.executable, "-c", code, data,
                 os.path.join(HERE, "..", "src")],
                capture_output=True, text=True, env=dict(
                    os.environ, PUSHRAKER_TAILSCALE_SOCKET=owner.TAILSCALE))
            check("...it becomes that user, with no other groups, and "
                  "writes its files", out.stdout.split("\n")[:2]
                  == ["4665 4665 []", "4665"], (out.stdout, out.stderr))
        else:
            check("a folder that is somebody's, all of it: that user",
                  owner.owner(data) == (mine.st_uid, mine.st_gid),
                  owner.owner(data))
            os.geteuid = real_euid
            check("...and where Pushraker isn't root, nothing is tried",
                  owner.become(data) is None)
        os.geteuid = lambda: 0
        check("a folder that isn't there: nothing changes",
              owner.owner(os.path.join(data, "nope")) is None)
    finally:
        os.geteuid, owner.TAILSCALE = real_euid, real_ts
        shutil.rmtree(base, ignore_errors=True)
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    with open(os.path.join(HERE, "..", "Dockerfile")) as f:
        text = f.read()
    check("the image has the user, /data is that user's before it becomes "
          "a volume, and it starts as root to decide",
          "useradd" in text and "chown pushraker:pushraker /data" in text
          and text.index("chown pushraker") < text.index("VOLUME /data")
          and "\nUSER " not in text, text)


async def main():
    test_workflows()
    test_docker_user()
    await test_file_sets_no_topic()
    await test_other_sites_page()
    await test_every_moonraker()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
