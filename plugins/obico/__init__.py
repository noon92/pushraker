# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Obico (https://github.com/TheSpaghettiDetective/obico-server): failure
detection from the printer's camera. This reads a self-hosted server's list
of printers (GET /api/v1/printers/, one request for all of them) and its
newest pictures. It only ever reads: nothing here pauses, cancels,
acknowledges or mutes, and nothing is sent but the access token, to the
server it was entered for.

Blocking: Pushraker (pushraker.obico) calls it on a thread of its own and
decides when. What the server answers is not trusted: every field is
checked, and what isn't used (each printer's auth_token, first of all) is
dropped here."""

from __future__ import annotations

import datetime
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

try:
    from pushraker import within
except ImportError:             # (a Pushraker from before it)
    within = None               # type: ignore[assignment]
try:
    from pushraker.i18n import extension
    T = extension("obico")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

PRINTERS = "/api/v1/printers/"
# A list of printers, each with its status and its print's file
MAX_ANSWER = 4 * 1024 * 1024
MAX_PICTURE = 4 * 1024 * 1024
MAX_PRINTERS = 200
MAX_REDIRECTS = 3
NAME_MAX = 60
SAYS_MAX = 200
# Too many requests: at least and at most this long without one (seconds)
HOLD = (60., 3600.)
# Obico's not_watching_reason (app/models/other_models.py), by its words
IDLE = "not actively printing"
HOURS = "detection hours"
RX_TOKEN = re.compile(r"[\x21-\x7e]{1,255}")
RX_PATH = re.compile(r"/media/[\x21-\x7e]{1,2000}")


class Trouble(Exception):
    """No answer that can be used. kind: "address", "token", "busy" (hold:
    seconds without a request), "away", "redirect", "answer"."""

    def __init__(self, kind: str, text: str, hold: float = 0.) -> None:
        super().__init__(text)
        self.kind = kind
        self.hold = hold


def origin(address: Any) -> str:
    """The server of an address as it was typed or pasted
    ("http://192.168.1.20:3334/printers/": without the page)."""
    text = str(address or "").strip()
    if text and "://" not in text:
        # (a name on the internet, app.obico.io: the token goes there)
        text = ("https://" if re.match(r"[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*"
                                       r"\.(?!local\b|lan\b|home\b|internal\b|localdomain\b"
                                       r"|arpa\b)"
                                       r"[A-Za-z]{2,}(/|$)", text)
                and not re.search(r"\.(fritz\.box|speedport\.ip)(/|$)", text)
                else "http://") + text
    try:
        at = urllib.parse.urlsplit(text)
        host, port = at.hostname or "", at.port
    except ValueError:
        host, port, at = "", None, None
    if at is None or at.scheme not in ("http", "https") or at.username or \
            at.password or not re.fullmatch(r"[A-Za-z0-9._:-]{1,253}", host):
        raise Trouble("address", T(
            "obico.error.address",
            "{address} isn't a server's address. For example:"
            " http://192.168.1.20:3334", address=str(address)[:100]))
    if ":" in host:
        host = f"[{host}]"
    return f"{at.scheme}://{host}" + (f":{port}" if port else "")


def clean_token(token: Any) -> str:
    """The access token as it is stored."""
    text = str(token or "").strip()
    if text and not RX_TOKEN.fullmatch(text):
        raise Trouble("token", T(
            "obico.error.token_form",
            "An access token has no spaces or special letters."))
    return text


def clean_option(key: str, value: Any) -> str:
    """One of its settings as it is stored (extensions.set_option)."""
    if key == "server":
        return origin(value) if str(value or "").strip() else ""
    return clean_token(value)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer like any other (_get looks at where it
    goes); urllib's own would take the token along."""

    def http_error_302(self, *_a: Any, **_k: Any) -> None:
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_302
    http_error_308 = http_error_302


_OPEN = urllib.request.build_opener(_NoRedirect)


def _answer(request: Any, timeout: float) -> Any:
    """The answer, over after `timeout` seconds in all: a server that sends
    a byte now and then would keep the thread that waits for it."""
    if within is None:
        return _OPEN.open(request, timeout=timeout)
    return within.urlopen(request, timeout, timeout, _NoRedirect)


def _place(url: str) -> Tuple[str, str, int]:
    at = urllib.parse.urlsplit(url)
    return at.scheme, (at.hostname or "").lower(), at.port or (
        443 if at.scheme == "https" else 80)


def _follows(old: str, new: str) -> bool:
    """Whether a redirect stays with the server: the same one, or the same
    host from http to https on the same port or https's own. The token goes
    nowhere else (another port can be another program's)."""
    a, b = _place(old), _place(new)
    return a == b or (a[1] == b[1] and (a[0], b[0]) == ("http", "https")
                      and b[2] in (a[2], 443))


def _get(url: str, headers: Dict[str, str], timeout: float,
         limit: int) -> bytes:
    """One GET, within `timeout` seconds in all."""
    end = time.monotonic() + timeout
    host = urllib.parse.urlsplit(url).netloc
    for _ in range(MAX_REDIRECTS + 1):
        left = max(.1, end - time.monotonic())
        try:
            with _answer(urllib.request.Request(url, headers=headers),
                         left) as r:
                out = b""
                while True:
                    part = r.read1(65536)
                    if not part:
                        return out
                    out += part
                    if len(out) > limit:
                        raise Trouble("answer", _odd(host))
                    if time.monotonic() > end:
                        raise TimeoutError("timed out")
        except urllib.error.HTTPError as e:
            with e:
                code = e.code
                to = e.headers.get("Location") or ""
                again = e.headers.get("Retry-After") or ""
            if code in (301, 302, 303, 307, 308) and to:
                try:
                    to = urllib.parse.urljoin(url, to)
                    stays = _follows(url, to)
                except ValueError:
                    stays = False
                if not stays:
                    raise Trouble("redirect", T(
                        "obico.error.redirect",
                        "{server} sends Pushraker on to another address. "
                        "Enter the address Obico itself has.", server=host))
                url = to
                continue
            if code in (401, 403):
                raise Trouble("token", T(
                    "obico.error.token",
                    "Obico didn't accept the access token. Make a new one: "
                    "the guide shows how."))
            if code == 429:
                wait = float(again) if again.isdigit() and len(again) < 9 \
                    else HOLD[0]
                raise Trouble("busy", T(
                    "obico.error.busy",
                    "Obico asks for fewer requests. Pushraker is waiting."),
                    hold=min(HOLD[1], max(HOLD[0], wait)))
            if code >= 500:
                raise Trouble("away", T(
                    "obico.error.server",
                    "The Obico server {server} has an error ({code}).",
                    server=host, code=code))
            raise Trouble("answer", _odd(host))
        except Trouble:
            raise
        except Exception as e:
            why = getattr(e, "reason", None) or e
            if "CERTIFICATE" in str(why).upper():
                raise Trouble("away", T(
                    "obico.error.certificate",
                    "{server}'s security certificate isn't valid.",
                    server=host))
            raise Trouble("away", silent(host))
    raise Trouble("redirect", _odd(host))


def silent(host: str) -> str:
    return T("obico.error.away", "The Obico server {server} doesn't "
             "answer.", server=host)


def _odd(host: str) -> str:
    return T("obico.error.answer", "{server} answers, but not as an Obico "
             "server does.", server=host)


def look(server: str, token: str, timeout: float) -> List[Dict[str, Any]]:
    """Every printer the server has, as `printer` below gives them."""
    raw = _get(server + PRINTERS, {
        "Authorization": f"Bearer {token}", "Accept": "application/json",
        "User-Agent": "Pushraker"}, timeout, MAX_ANSWER)
    host = urllib.parse.urlsplit(server).netloc
    try:
        data = json.loads(raw.decode("utf-8"),
                          parse_constant=lambda _x: None)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, list):
        raise Trouble("answer", _odd(host))
    out: Dict[int, Dict[str, Any]] = {}
    for x in data[:MAX_PRINTERS]:
        p = printer(x, server)
        if p is not None:
            out.setdefault(p["id"], p)
    return list(out.values())


def picture(server: str, path: str, timeout: float) -> Optional[bytes]:
    """The picture at `path` (a printer's "picture"), a JPEG, or None. From
    this server only, and without the token: its address is signed."""
    if not RX_PATH.fullmatch(path or ""):
        return None
    try:
        data = _get(server + path, {"User-Agent": "Pushraker"}, timeout,
                    MAX_PICTURE)
    except Trouble:
        return None
    return data if data[:3] == b"\xff\xd8\xff" else None


def printer(x: Any, server: str) -> Optional[Dict[str, Any]]:
    """What Pushraker uses of one of Obico's printers:
      id, name; url: its page in Obico
      print: its print's id, None: Obico knows of none
      alerted, acked, paused: when Obico last alerted, when that was
        answered, and when Obico paused the print (Unix seconds, or None)
      alert: it alerted, and nobody has answered yet
      watching: whether Obico looks for failures now; why: "off", "hours",
        "muted", "agent", "idle", "other" ("": it is watching), and says:
        Obico's own words for "other"
      score: 0 to 1, how much it looks like a failure; None while it isn't
        watching (the number then stands still)
      picture: the path of its newest picture, "" without one"""
    if not isinstance(x, dict):
        return None
    ident = x.get("id")
    if not isinstance(ident, int) or isinstance(ident, bool) or \
            not 0 < ident < 1 << 53:
        return None
    job = x.get("current_print")
    job = job if isinstance(job, dict) and _number(job.get("id")) else {}
    alerted, acked, paused = (_when(job.get(k)) for k in (
        "alerted_at", "alert_acknowledged_at", "paused_at"))
    why, says = _why(x, job)
    score = _number(x.get("normalized_p"))
    pic = x.get("pic")
    return {
        "id": ident, "name": _line(x.get("name"), NAME_MAX) or f"#{ident}",
        "url": f"{server}/printers/{ident}/control/",
        "print": str(job["id"])[:40] if job else None,
        "alerted": alerted, "acked": acked, "paused": paused,
        "alert": bool(alerted and not (acked and acked >= alerted)),
        "watching": bool(job) and not why, "why": why, "says": says,
        "score": min(1., max(0., score))
        if score is not None and job and not why else None,
        "picture": _path(pic.get("img_url") if isinstance(pic, dict)
                         else None)}


def _why(x: Dict[str, Any], job: Dict[str, Any]) -> Tuple[str, str]:
    """Why Obico isn't watching: its own rules, by the fields where they
    say it (the text says only the first)."""
    text = _line(x.get("not_watching_reason"), SAYS_MAX)
    if x.get("watching_enabled") is False:
        return "off", ""
    if HOURS in text.lower():
        return "hours", ""
    if job.get("alert_muted_at"):
        return "muted", ""
    if x.get("agent_connected") is False:
        return "agent", ""
    if IDLE in text.lower():
        return "idle", ""
    return ("other", text.rstrip(".")) if text else ("", "")


def why_text(why: str, says: str = "") -> str:
    """Why Obico isn't watching, in a sentence."""
    if why == "off":
        return T("obico.why.off", "AI failure detection is turned off for "
                 "this printer in Obico.")
    if why == "hours":
        return T("obico.why.hours", "Your Obico account is out of AI "
                 "Detection Hours.")
    if why == "muted":
        return T("obico.why.muted", "Alerts are muted for this print in "
                 "Obico.")
    if why == "agent":
        return T("obico.why.agent", "The printer isn't connected to Obico.")
    return T("obico.why.other", "Obico says: {reason}.", reason=says) \
        if says else ""


def _line(x: Any, most: int) -> str:
    text = re.sub("[\x00-\x20\x7f-\x9f\u2028-\u202e\u2066-\u2069"
                  "\ud800-\udfff]+", " ", x if isinstance(x, str) else "")
    return text.strip()[:most].strip()


def _number(x: Any) -> Optional[float]:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    try:
        n = float(x)
    except OverflowError:
        return None
    return n if math.isfinite(n) else None


def _when(x: Any) -> Optional[float]:
    """A time as Django writes it ("2026-12-25T13:00:00.123456Z")."""
    if not isinstance(x, str) or len(x) > 40:
        return None
    try:
        at = datetime.datetime.fromisoformat(re.sub(r"[Zz]$", "+00:00", x))
        return at.timestamp() if at.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _path(url: Any) -> str:
    if not isinstance(url, str) or len(url) > 2000:
        return ""
    try:
        at = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    path = at.path + (f"?{at.query}" if at.query else "")
    return path if RX_PATH.fullmatch(path) and ".." not in path else ""
