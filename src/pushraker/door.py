# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Who may change something: Pushraker's own page, a program, never a page
of another site open in the same browser.

A browser sends a request to any address a page asks it to, with the
user's sign-in or from the user's trusted network: another site's page can
post a form to a printer's Moonraker (older Moonrakers answer it; current
ones refuse it themselves) or to Pushraker on another computer. It can't
read an answer. So:

- Pushraker's page sends a key with every request that changes something
  (the "pk" argument; to its own address also the X-Pushraker-Key header). The key is made anew at each start and handed out
  only in answers the other site can't read (status; standalone:
  /api/printers).
- A request without the key is taken where the browser itself says it is
  from this address (Origin), and from a program that isn't a browser
  (curl, a script, HelixScreen): so a page opened before an update, and
  whatever was written against the endpoints, keep working.
- Anything else is refused with 428; the page then reads the key again
  and repeats the request (Pushraker started again since: a new key).
- The page shows nothing but a link to itself when another site shows it
  in a frame (its own requests carry the key, so a click that another
  site led onto one of its buttons would count).

Reading (GET) is refused for one reason only, as changing is: the name
Pushraker was opened by isn't one it knows (known_name). A website can have
its own name lead to this network; the browser then takes the website's
page for this Pushraker's own, answers and key included. The same rule on
a printer and standalone. G-code, the incoming webhooks and a
notification's Mute this print have their own ways in, under any name.
"""

from __future__ import annotations

import hmac
import ipaddress
import re
import secrets
import sys
from html import escape
from typing import Any, Callable, Iterable, Mapping, Optional, Tuple

from . import i18n

ARG = "pk"
HEADER = "X-Pushraker-Key"
KEY = secrets.token_urlsafe(24)
REFUSED = 428       # (403 is Moonraker's "log in": the page asks for a key)
READS = ("GET", "HEAD", "OPTIONS")
UNKNOWN_NAME = 421  # opened by a name Pushraker doesn't know

# Names no website can have. Those that only a home or office network
# gives out, as nobody can register them on the internet; then names whose
# maker decides where they lead: a FRITZ!Box's, a Speedport's and an AT&T
# router's own network, and Tailscale's
LOCAL_SUFFIXES = (".local", ".lan", ".home", ".home.arpa", ".internal",
                  ".localdomain", ".localhost", ".intranet", ".private",
                  ".corp", ".fritz.box", ".speedport.ip", ".attlocal.net",
                  ".ts.net")
# Where the network's router says what its own names end in
RESOLV = "/etc/resolv.conf"


def bare(host: Any) -> str:
    """The name or IP address in a Host header, or in an address as it is
    saved (with or without http://, a port, a path). "" when there is
    none."""
    h = str(host or "").strip().lower().split("://", 1)[-1]
    h = re.split(r"[/?#]", h, maxsplit=1)[0].rsplit("@", 1)[-1]
    if h.startswith("["):                   # [IPv6]:port
        h = h[1:h.index("]")] if "]" in h else ""
    elif h.count(":") == 1:                 # name:port
        h = h.split(":", 1)[0]
    return h.rstrip(".")                    # (printer.local. is the same)


def among(name: str, saved: Iterable[Any]) -> bool:
    """Whether a name is that of one of these saved addresses."""
    return bool(name) and any(name == bare(s) for s in saved if s)


def _local(name: str) -> bool:
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
        return True
    except ValueError:
        # (a name without a dot is never a website's)
        return "." not in name or name.endswith(LOCAL_SUFFIXES)


def _of_this_network(name: str) -> bool:
    """Whether a name ends in what this network's router gives its own
    devices (printer.example.com, the router's domain example.com)."""
    try:
        with open(RESOLV, encoding="utf-8", errors="replace") as f:
            words = [ln.split() for ln in f.read(16384).splitlines()]
    except OSError:
        return False
    return any(name.endswith("." + d.strip(".").lower())
               for w in words if w and w[0] in ("search", "domain")
               for d in w[1:] if d.strip("."))


# What a browser says of itself with each request, whatever a page asks: a
# page can change some of these, but can't leave out the language
BROWSERS_SAY = ("Accept-Language", "Origin", "Referer", "Sec-Fetch-Site")


def _program(headers: Mapping[str, Any]) -> bool:
    """Whether a request is a program's (curl, Home Assistant, a phone
    shortcut), which no website can lead here."""
    return not any(headers.get(h) is not None for h in BROWSERS_SAY) and \
        "mozilla" not in str(headers.get("User-Agent") or "").lower()


def _by_https(headers: Mapping[str, Any]) -> bool:
    """Whether the browser opened this name over https. Then the name is
    the owner's own (a reverse proxy, a tunnel): whatever answers has a
    certificate for it, which this computer hasn't for a website's. Told
    by the Sec-Fetch headers, which no page can set and browsers send
    over https only (on this same computer also over http). A browser too
    old for them: by its Origin or Referer, where the owner's proxy says
    https too. Never by those two alone: a website's https page says them
    as well, when it sends the browser on to its own name over http (a
    link or a form: neither can write the proxy's header)."""
    for said in ("Origin", "Referer"):
        value = str(headers.get(said) or "").strip().lower()
        if bare(value) == bare(headers.get("Host")):
            if not value.startswith("https://"):
                return False
            if str(headers.get("X-Forwarded-Proto") or "").split(
                    ",")[0].strip().lower() == "https":
                return True
    return bool(headers.get("Sec-Fetch-Site"))


def known_name(headers: Mapping[str, Any],
               own: Callable[[str], bool] = lambda name: False) -> bool:
    """Whether the name in the browser's address bar is one that leads to
    this Pushraker by its owner's doing, not a website's (see the top). own:
    whether a name is one the owner has saved. X-Forwarded-Host isn't
    looked at: such a request came through the owner's own web server."""
    if headers.get("Host") is None or _program(headers):
        return True
    name = bare(headers.get("Host"))
    return bool(name) and (_local(name) or own(name) or _by_https(headers)
                           or _of_this_network(name))


def shown_name(headers: Mapping[str, Any]) -> str:
    """The name as a message has it: nothing in it but what a name has."""
    return re.sub(r"[^a-z0-9._-]", "", bare(headers.get("Host")))[:253] or "?"


def unknown_page(text: str, link: str = "") -> str:
    """What a browser shows in place of a page opened by a name Pushraker
    doesn't know: what to do (text), and the address to open (link)."""
    title = escape(i18n.t("srv.host.door.host.title"))
    way = "rtl" if i18n.direction() == "rtl" else "ltr"
    link = escape(link)
    return (
        f'<!doctype html><html lang="{escape(i18n.language())}" dir="{way}">'
        '<head><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width,initial-scale=1">'
        f"<title>{title}</title><style>"
        "body{background:#1a1a1a;color:#e0e0e0;font:15px/1.5 system-ui,"
        "sans-serif;margin:0;padding:24px 16px}"
        "main{background:#2d2d2d;border-radius:8px;max-width:560px;"
        "margin:0 auto;padding:16px 20px;overflow-wrap:anywhere}"
        "h1{font-size:20px;color:#fff;margin:0 0 8px}a{color:#4fc3f7}"
        f"</style></head><body><main><h1>{title}</h1><p>{escape(text)}</p>"
        + (f'<p><a href="{link}" dir="ltr">{link}</a></p>' if link else "")
        + "</main></body></html>")


def has_key(value: Any) -> bool:
    return isinstance(value, str) and hmac.compare_digest(
        value.encode("utf-8", "replace"), KEY.encode("ascii"))


def _host(value: Any) -> str:
    return str(value or "").split("://", 1)[-1].strip().lower()


def from_here(headers: Mapping[str, Any], host: Any = None) -> bool:
    """Whether a request without the key may change something, by what
    its browser says of it: sent by a page of this same address, or not by
    a browser at all. host: the address it was sent to (else its Host)."""
    origin = headers.get("Origin")
    site = str(headers.get("Sec-Fetch-Site") or "").strip().lower()
    if site == "cross-site":
        return False
    if origin:
        # ("null": a page that hides where it's from, as a sandboxed
        # frame on any site does; never one of ours)
        # (X-Forwarded-Host: behind a web server that puts its own name
        # in Host. A form or a plain request of another site can't set it)
        here = {_host(host if host is not None else headers.get("Host")),
                _host(headers.get("X-Forwarded-Host"))} - {""}
        return origin != "null" and _host(origin) in here
    if site:
        return site in ("same-origin", "none")
    # Neither: a program, or a browser too old to say where a request is
    # from. A browser isn't taken at its word
    # (PowerShell calls itself Mozilla too)
    agent = str(headers.get("User-Agent") or "").lower()
    return "mozilla" not in agent or "powershell/" in agent


class Inside:
    """A request Pushraker makes itself, to one of its own endpoints. By
    this alone allowed() knows one: never by what a request lacks (an
    older Moonraker's lacks what today's has)."""


# Moonraker's own ways in that no browser has: another part of Moonraker,
# and its MQTT client. Their requests look like HTTP ones, so each is known
# by the object up the calls that handles it
NOT_BROWSERS = ("InternalTransport", "MQTTClient")


def _found() -> Tuple[Optional[Any], bool]:
    """The HTTP request (tornado's, with its headers) behind the call
    Moonraker is making, and whether it came one of the NOT_BROWSERS ways.
    Moonraker hands an endpoint the arguments only, so both are looked for
    up the calls that led here (the same in every Moonraker from 2021 on:
    tests/test_security.py). A websocket's is the GET that opened it."""
    inside = False
    try:
        frame = sys._getframe(1)
        for _ in range(64):
            frame = frame.f_back        # type: ignore[assignment]
            if frame is None:
                break
            owner = frame.f_locals.get("self")
            if type(owner).__name__ in NOT_BROWSERS:
                inside = True
            req = getattr(owner, "request", None)
            if req is not None and hasattr(req, "headers") \
                    and hasattr(req, "method"):
                return req, inside
    except Exception:
        return None, False
    return None, inside


def _came_by(action: str) -> Tuple[Optional[Any], bool]:
    """How a request came to the endpoint Moonraker is calling: the HTTP
    request, or whether it came one of the NOT_BROWSERS ways. (None,
    False): its websocket or Unix socket, or not to be found."""
    req, inside = _found()
    if req is None:
        return None, inside
    # (a websocket's own request is the GET that opened it; Moonraker
    # checks where that is from itself)
    if str(req.method).upper() == "GET" != action:
        return None, inside
    return req, False


def came_from(web_request: Any = None) -> Optional[Any]:
    """The HTTP request (path, headers) that led to this call, on a
    printer: a browser's, or the one that opened Moonraker's websocket.
    None: there is none (Pushraker's own, a Unix socket, MQTT)."""
    return None if isinstance(web_request, Inside) else _found()[0]


def allowed(web_request: Any) -> bool:
    """Whether Moonraker's request may change something (on a printer).
    Takes the key out of its arguments."""
    try:
        action = str(web_request.get_action()).upper()
        args = web_request.get_args()
    except AttributeError:
        action, args = "", None
    key = args.pop(ARG, None) if isinstance(args, dict) else None
    if isinstance(web_request, Inside) or action in READS or has_key(key):
        return True
    req, inside = _came_by(action)
    if req is not None:
        return has_key(req.headers.get(HEADER)) or from_here(req.headers)
    if inside:
        return True
    # Not over HTTP as far as can be seen: Moonraker's websocket has a
    # connection; without one it is HTTP all the same, and unseen.
    # (get_connection: its name before 2023)
    connection = getattr(web_request, "get_client_connection", None) or \
        getattr(web_request, "get_connection", None)
    try:
        return connection is not None and connection() is not None
    except Exception:
        return False


# The page's part, put into every page as it is served: one place for all
# its requests. No texts in it
SCRIPT = """<script>
/* Shown inside a page of another site, a click meant for that page could
   land on a button here. Then nothing of this page is shown but its
   address, a link that opens it by itself. A page of this same computer
   may show it (the printer's own web interface, on another port).
   Standalone says the same in its headers; Moonraker's endpoints have
   none to say it in. */
(function () {
    var d = document, own = false, names = [], a, i;
    try { own = window.top === window.self || window.top.location.origin === location.origin; } catch (e) {}
    if (own) return;
    try {
        a = location.ancestorOrigins;
        if (a && a.length) for (i = 0; i < a.length; i++) names.push(a[i]);
        else names.push(d.referrer);
        for (i = 0; i < names.length; i++) if (new URL(names[i]).hostname !== location.hostname) throw 0;
        return;
    } catch (e) {}
    var style = d.createElement('style');
    style.textContent = 'body > :not(.pushraker-by-itself) { display: none !important }';
    (d.head || d.documentElement).appendChild(style);
    d.addEventListener('DOMContentLoaded', function () {
        var link = d.createElement('a');
        link.className = 'pushraker-by-itself';
        link.href = location.href;
        link.target = '_blank';
        link.rel = 'noopener';
        link.textContent = location.href;
        link.style.cssText = 'display:block;margin:1em;font:16px sans-serif';
        d.body.appendChild(link);
    });
})();
/* Each request that changes something carries this Pushraker's key, which
   pages of other sites can't read (door.py). To one of its endpoints: in
   the request's JSON (Moonraker hands an endpoint nothing else), or in
   the address when it has none. To this page's own address: as a header
   too, which standalone reads. */
(function () {
    var real = window.fetch, key = null, asking = null;
    if (!real) return;
    var endpoint = /^(.*?)\\/server\\/(pushraker|push_notifications)\\/(?!hook([\\/?]|$))/;
    var from = function (u) {
        var m = endpoint.exec(u);
        if (m) return m[1] + '/server/pushraker/status';
        return /^\\/(api|login|logout)(\\/|$|\\?)/.test(u) ? '/api/printers' : '';
    };
    var ask = function (where, init) {
        var h = {}, own = (init && init.headers) || {}, I = window.PUSHRAKER_I18N;
        if (own['X-Api-Key']) h['X-Api-Key'] = own['X-Api-Key'];
        /* (a page opened in a language of its own asks in it) */
        if (I && I.chosen && I.language !== I.chosen) where += '?lang=' + encodeURIComponent(I.language);
        if (!asking) asking = real(where, { credentials: 'same-origin', headers: h, cache: 'no-store' })
            .then(function (r) { return r.json(); })
            .then(function (d) { key = String((d && (d.result || d).page_key) || ''); })
            .catch(function () { key = ''; })
            .then(function () { asking = null; });
        return asking;
    };
    window.fetch = function (input, init) {
        var method = String((init && init.method) || 'GET').toUpperCase();
        var where = typeof input === 'string' && method !== 'GET' && method !== 'HEAD' ? from(input) : '';
        if (!where) return real.apply(this, arguments);
        /* (standalone puts the key in the pages it serves) */
        if (key === null && typeof window.PUSHRAKER_KEY === 'string') key = window.PUSHRAKER_KEY;
        var send = function () {
            var url = input, opts = {}, k, body = init.body, own = init.headers || {};
            for (k in init) opts[k] = init[k];
            if (endpoint.test(input)) {
                if (typeof body === 'string' && /^\\s*\\{/.test(body)) {
                    body = body.replace(/^\\s*\\{/, '');
                    opts.body = '{"pk":' + JSON.stringify(key || '') + (/^\\s*\\}/.test(body) ? '' : ',') + body;
                } else {
                    url += (input.indexOf('?') < 0 ? '?' : '&') + 'pk=' + encodeURIComponent(key || '');
                }
            }
            if (input.charAt(0) === '/' && input.charAt(1) !== '/') {
                opts.headers = {};
                for (k in own) opts.headers[k] = own[k];
                opts.headers['X-Pushraker-Key'] = key || '';
            }
            return real(url, opts);
        };
        return (key === null ? ask(where, init) : Promise.resolve()).then(send).then(function (r) {
            /* (started again since, with a new key: read once more) */
            if (r.status === 428 || r.status === 403) return ask(where, init).then(send);
            /* (on a printer the page asks for an error as an answer,
               ?errors=said: the refusal is in it) */
            if (r.status !== 200 || !/[?&]errors=said(&|$)/.test(input)) return r;
            return r.clone().json().then(function (d) {
                var e = d && d.result && d.result.pushraker_error;
                return e && e.code === 428 ? ask(where, init).then(send) : r;
            }, function () { return r; });
        });
    };
})();
</script>"""


def in_page(page: str) -> str:
    """A page with the script first in its head."""
    at = page.find("<head>")
    if at < 0:
        return SCRIPT + page
    return page[:at + 6] + SCRIPT + page[at + 6:]
