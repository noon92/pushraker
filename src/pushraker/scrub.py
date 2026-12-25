# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Private data out of everything a diagnostics download holds (logs,
configuration, the printer's state, the G-code excerpt, pushraker's own
log and recording): one scrubber for all of them.

A diagnostics file may be posted in a public issue, so this goes by what
a value **looks like**, not only by what it's labelled:

- IP addresses (v4 and v6) and MAC addresses; other colon-separated hex
  ids (NFC tags, Bluetooth).
- E-mail addresses.
- Phone numbers: "+1 555-010-4567", "(555) 123-4567", "014-1234567",
  "0123456789". Dates, times, decimals and number grids (a bed mesh) are
  left alone.
- Card numbers (13 to 19 digits that pass the Luhn check) and IBANs.
- Passwords, tokens and keys: a value whose name says so (key = value,
  key: value, "key": "value", key=value in a URL), Authorization and
  Bearer headers, credentials in URLs (user:pass@), Telegram bot tokens,
  Discord webhook tokens, JWTs, and any long random-looking string
  (24+ letters and digits mixed: API keys, access codes, hashes).
- UUIDs, and the hardware id in a serial device path
  (/dev/serial/by-id/usb-Klipper_stm32..._<id>-if00).
- Notification addresses (ntfy, Gotify, Pushover, Telegram, Discord,
  e-mail and webhook URLs Apprise uses): only their kind stays.
- What follows the ? or # of an address (http://10.0.0.2/x?k=abc): every
  value but a camera's own few (action=snapshot), except in the requests
  of the printer's own API and to well-known public services.
- What comes after /webhook/ in an address, and any long random-looking
  part of one.
- Private network names (u1.tail12ab.ts.net), in an address or not.
- Host names in URLs, except well-known public services (GitHub, PyPI,
  ntfy.sh, Discord...): a self-hosted server's name says who you are.
- The user name in home folders (/home/<user>/), except the ones printer
  makers use (pi, mks, lava...).
- Exact strings given by the caller: Wi-Fi names, the machine's host name,
  a Bambu Lab printer's serial and access code.

What it can't find: names, addresses and other words people typed (file
names, macro comments). The download says so."""

from __future__ import annotations

import functools
import json
import re
from typing import Any, Callable, Iterable, List, Optional

REMOVED = "<removed>"

# No zero-padded parts: "00.00.06.40" is a Bambu firmware version
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]\d|\d)"
IPV4 = re.compile(r"(?<![\w.])(?:" + _OCTET + r"\.){3}" + _OCTET +
                  r"(?![\w]|\.\d)")
# With an IPv4 address as its end too ("::ffff:192.168.1.5")
IPV6 = re.compile(r"(?i)(?<![\w:.])(?=[0-9a-f:]*[a-f][0-9a-f:]*|"
                  r"[0-9a-f:]*::)(?:[0-9a-f]{0,4}:){2,7}"
                  r"(?:(?:" + _OCTET + r"\.){3}" + _OCTET +
                  r"|[0-9a-f]{0,4})(?![\w:])")
MAC = re.compile(r"(?i)(?<![\w:-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}"
                 r"(?![\w:-])")
# NFC tag ids and the like: 4 or more colon-separated hex bytes
HEX_ID = re.compile(r"(?i)(?<![\w:])(?:[0-9a-f]{2}:){3,15}[0-9a-f]{2}"
                    r"(?![\w:])")
EMAIL = re.compile(r"(?i)(?<![\w.+-])[\w.+-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)*"
                   r"\.[a-z]{2,}(?![\w-])")
UUID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
                  r"-[0-9a-f]{12}\b")
# Credentials inside a URL: scheme://user:pass@ and scheme://token@
# (a password may itself hold @, / or #: with a user:password, up to the
# address's last @)
# (no scheme is longer than 21: without a limit, a long line of dotted
# text took minutes)
URL_CRED = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,20}://)[^/@\s:\"']+"
                      r"(?::[^\s\"'?]*)?@")
# Also as Telegram's own API has it: ".../bot123456:AA.../sendMessage"
TELEGRAM_TOKEN = re.compile(r"(?:\b|(?<=bot))\d{6,12}:[A-Za-z0-9_-]{30,}\b")
# An ntfy.sh topic is the only lock on it: https://ntfy.sh/<topic>
NTFY_TOPIC = re.compile(r"(?i)(\bhttps?://ntfy\.sh/)(?!docs(?![\w-])|static/|"
                        r"v1/|app(?![\w-]))[^\s\"'<>/?#]+")
# A Pushover user key in a URL: "user" says nothing, the value does
URL_USER = re.compile(r"(?i)([?&]user=)[A-Za-z0-9]{20,}")
# With or without the host (a request line in a log has only the path)
# "Sent ntfy notification to 'https://my.server/the-topic'." (Apprise)
NTFY_SENT = re.compile(r"(?i)(ntfy notification to '?[a-z]+://[^/'\s]+/)"
                       r"[^'\s]+")
DISCORD_HOOK = re.compile(r"(?i)((?:discord(?:app)?\.com)?/api/"
                          r"(?:v\d+/)?webhooks/)"
                          r"[^\s\"'<>]+")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
                 r"\.[A-Za-z0-9_-]{8,}\b")
# "Bearer x" is a credential whatever x looks like; after "Basic" or
# "Token" only something long with a digit is (not "BASIC VARIABLES")
BEARER = re.compile(r"(?i)\b(bearer)([ \t]+)[A-Za-z0-9._~+/=-]{4,}"
                    r"|\b([Bb]asic|BASIC|[Tt]oken|TOKEN)([ \t]+)"
                    r"(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{16,}")
AUTH_HEADER = re.compile(r"(?i)(\b(?:authorization|x-api-key|cookie|"
                         r"set-cookie)\b[\"']?\s*[:=]\s*[\"']?)[^\"'\n]+")
SERIAL_PATH = re.compile(r"(/dev/serial/by-(?:id|path)/[^\s\"']*?_)"
                         r"([0-9A-Fa-f]{8,})(?=[-_\s\"']|$)")
# A name that says the value is private: one of these as a whole part of
# the name (parts split by _ . -), so "bypass" or "variable_user_..."
# aren't
_SECRET_WORDS = (r"(?:pass|password|passwd|passphrase|token|tokens|secret|"
                 r"accesstoken|refreshtoken|authtoken|apitoken|"
                 r"clientsecret|authorization|"
                 r"secrets|apikey|api_key|key|access_code|accesscode|auth|"
                 r"credential|credentials|cookie|session|private|webhook|"
                 r"psk|topic|serial_number|serialnumber|email|e_mail|phone|"
                 r"username|login|dest_channels|system_channels|webhook_url|chat_id|chatid|"
                 r"user_key|userkey|user_id|channel_id|recipient|recipients|"
                 r"sender|sn|usn|ssid|essid|chat|pw|pwd|passcode|cred|creds|"
                 r"jwt|discord_user|discord_mention|pushover_user|"
                 r"pushover_device|remote_host|tailnet|dns_name|service_user|"
                 r"service_channel|service_mention)")
_SECRET_NAME = (r"(?:[A-Za-z0-9]+[_.-])*" + _SECRET_WORDS +
                r"(?:[_.-][A-Za-z0-9]+)*(?![A-Za-z0-9])")
JSON_SECRET = re.compile(r'(?i)("' + _SECRET_NAME + r'"\s*:\s*)'
                         r'("(?:[^"\\]|\\.)*"|-?\d[\d.]*)')
KV_SECRET = re.compile(r"(?im)^([ \t]*(?:[#;]+[ \t]*)?" + _SECRET_NAME +
                       r"[ \t]*[:=][ \t]*)(\S.*)$")
# name=value in a URL, or loose in a log line (" key=abc")
QUERY_SECRET = re.compile(r"(?im)((?:^|[?&;\s,(])" + _SECRET_NAME +
                          r"=)[^&\s\"'#,)]+")
# The same three, fast: a plain pattern finds every name and value, and
# the name is checked against the secret words in Python
_WORDSET = set(_SECRET_WORDS[3:-1].split("|"))
_JSON_PAIR = re.compile(r'("([A-Za-z0-9_.-]+)"\s*:\s*)'
                        r'("(?:[^"\\]|\\.)*"|-?\d[\d.]*)')
# The same as Python prints a dict in a log: {'token': 'abc'}
_PY_PAIR = re.compile(r"('([A-Za-z0-9_.-]+)'\s*:\s*)"
                      r"('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"|-?\d[\d.]*)")
_KV_PAIR = re.compile(r"(?m)^([ \t]*(?:[#;]+[ \t]*)?([A-Za-z0-9_.-]+)"
                      r"[ \t]*[:=][ \t]*)(\S.*)$")
_QUERY_PAIR = re.compile(r"(?m)((?:^|[?&;\s,(])([A-Za-z0-9_.-]+)=)"
                         r"[^&\s\"'#,)]+")


from . import __version__ as _version
# Not an address: this Pushraker's version, where it has four numbers
_OWN_VERSION = (re.match(r"\d+(?:\.\d+)*", _version) or [""])[0]

@functools.lru_cache(maxsize=4096)
def _secret_name(name: str) -> bool:
    """A name with one of the secret words as a whole part of it. (The
    same few hundred names come by millions of times: remembered.)"""
    # ("accessToken", "clientSecret": as access_token, client_secret)
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    parts = re.split(r"[_.-]", name.lower())
    if not all(parts):
        return False
    # Whole parts, or a run of them joined by "_" ("chat_id", "api_key")
    return any("_".join(parts[i:j]) in _WORDSET
               for i in range(len(parts))
               for j in range(i + 1, min(len(parts), i + 3) + 1))
# Notification addresses Apprise uses: everything after the scheme
NOTIFY_URL = re.compile(r"(?i)\b(ntfys?|gotifys?|pover|tgram|discord|"
                        r"mailtos?|jsons?|xmls?|forms?|pushover|telegram|"
                        r"slack|matrixs?|signals?|apprises?|psvc|pntfy|"
                        r"discordwh|discorddm)://[^\s\"'<>]+")
# An address up to its ? or #, and the rest (parts of it may be removed
# already)
URL_REST = re.compile(
    r"(?i)\b([a-z][a-z0-9+.-]{0,20}://((?:[^\s\"'<>?#/]|<removed>)*)"
    r"((?:[^\s\"'<>?#]|<removed>)*))([?#](?:[^\s\"'<>]|<removed>)*)?")
REST_PIECE = re.compile(r"([?&;#])([^?&;#=]*)(=?)([^?&;#]*)")
# What a camera's or a page's address says that is no one's secret
KEEP_QUERY = frozenset((
    "action", "format", "width", "height", "fps", "resolution", "rotate",
    "rotation", "quality", "mode", "stream", "snapshot", "image", "mp4",
    "video", "audio", "media", "autoplay", "lang", "theme", "version", "v"))
_SIMPLE = re.compile(r"[A-Za-z]{0,12}|[\d.x:]{1,6}")
# The printer's own API: which values a request asked for (its tokens go
# by their names, below)
API_PATH = re.compile(r"/(?:printer|server|machine|access)/")
# A webhook's id is all it takes to use it (Home Assistant's
# /api/webhook/<id>)
HOOK_PATH = re.compile(r"(?i)(/webhooks?/)[^\s\"'<>?#]+")
# Names that are only on someone's own network, or say whose it is
OWN_NAME = re.compile(r"(?i)(?<![\w.-])(?:[a-z0-9_-]+\.)+(?:ts\.net|"
                      r"tailscale\.net|duckdns\.org|ddns\.net|no-ip\.org|"
                      r"dyndns\.org|myfritz\.net|synology\.me|home\.arpa)"
                      r"(?![\w-])")
# Each destination's topic, recipients or chat, by its id; and any list
# under a private name: their texts
_STR = r'(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
CHANNELS = re.compile(r"((?:dest|system)_channels[\"']\s*:\s*)"
                      r"(\{(?:[^{}\"']|" + _STR + r")*\})")
_ANY_LIST = re.compile(r"([\"']([A-Za-z0-9_.-]+)[\"']\s*:\s*)"
                       r"(\[(?:[^\[\]{}\"']|" + _STR + r")*\])")
_AFTER_COLON = re.compile(r"(:\s*)" + _STR)
_ANY_STR = re.compile(_STR)
# The remote access name, wherever else in the same text it is
_REMOTE = re.compile(r"(?mi)^[ \t]*\"?remote_host\"?[ \t]*[:=][ \t]*\"?"
                     r"([a-z0-9-]+(?:\.[a-z0-9-]+)+)")
URL_HOST = re.compile(r"(?i)\b((?:https?|wss?|rtsps?|ftps?|mqtts?)://)"
                      r"([a-z0-9.-]+\.[a-z]{2,}|[a-z0-9_-]+)"
                      r"(?=[:/?#\s\"';>]|$)")
# Host names with no dot that aren't anyone's machine: nginx's upstream
# names on printer images, and the services behind them (an upstream
# named in the same file is kept too)
KEEP_DOTLESS = frozenset((
    "localhost", "apiserver", "moonraker", "mainsail", "fluidd", "klipper",
    "octoprint", "webcam", "camera", "ustreamer", "camera-streamer",
    "mjpgstreamer", "mjpgstreamer1", "mjpgstreamer2", "mjpgstreamer3",
    "mjpgstreamer4", "go2rtc", "spoolman", "crowsnest"))
UPSTREAM = re.compile(r"(?m)^\s*upstream\s+([\w.-]+)\s*\{")
PUBLIC_HOSTS = (
    "github.com", "githubusercontent.com", "github.io", "pypi.org",
    "pythonhosted.org", "ntfy.sh", "discord.com", "discordapp.com",
    "telegram.org", "pushover.net", "gotify.net", "localhost", "brevo.com",
    "gmail.com", "googleapis.com", "bambulab.com", "snapmaker.com",
    "creality.com", "qidi3d.com", "elegoo.com", "flashforge.com",
    "klipper3d.org", "moonraker.readthedocs.io", "readthedocs.io",
    "docs.mainsail.xyz", "mainsail.xyz", "fluidd.xyz", "obico.io",
    "printables.com", "thingiverse.com", "makerworld.com", "orcaslicer.com",
    "prusa3d.com", "npmjs.org", "npmjs.com", "jsdelivr.net", "cloudflare.com",
    "debian.org", "ubuntu.com", "armbian.com", "python.org", "docker.com",
    "docker.io", "spoolman.dev", "example.com", "example.org", "claude.ai",
    "anthropic.com", "ellis3dp.com", "wikipedia.org", "kiauh.dev",
    "launchpad.net", "raspberrypi.com", "raspberrypi.org", "kernel.org",
    "nginx.org", "gnu.org", "freedesktop.org", "mozilla.org")
# A name with spaces ("C:\Users\Steve Example\") only up to a next folder
HOME_USER = re.compile(r"(/home/|/Users/|\\Users\\)"
                       r"([^/\\\s\"']+(?: [^/\\\s\"']+){1,3}(?=[/\\])"
                       r"|[^/\\\s\"']+)")
GENERIC_USERS = {"pi", "mks", "lava", "root", "biqu", "klipper", "debian",
                 "orangepi", "rock", "ubuntu", "user", "admin", "creality",
                 "sovol", "qidi", "fly", "armbian", "radxa", "<user>",
                 "printer", "elegoo", "flsun", "snapmaker", "kiln"}
# Phone number candidates: a + or a digit, then digits with separators
PHONE = re.compile(r"(?<![\w.+:/-])(\+?\(?\d[\d \t().-]{6,}\d)(?![\w:/-]|\.\d)")
CARD = re.compile(r"(?<![\w.])(\d(?:[ -]?\d){12,18})(?![\w.])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
# Long random-looking strings: API keys, access codes, tokens, hashes
# A long base64 blob (keys, pickled calibration data): wiped whole
BLOB = re.compile(r"(?<![A-Za-z0-9+/])(?=[A-Za-z0-9+/]*[+/])"
                  r"(?=[A-Za-z0-9+/]*\d)[A-Za-z0-9+/]{60,}={0,2}")
LONG_TOKEN = re.compile(r"(?<![\w/.:=-])[A-Za-z0-9_-]{24,}={0,2}(?![\w/.:-])")
DATE_LIKE = re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|"
                       r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}$|^\d{1,2}:\d{2}")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def looks_like_card(s: str) -> bool:
    """A payment card number: a card network's prefix and length, and the
    Luhn check (a long id in a log passes the check one time in ten)."""
    d = re.sub(r"\D", "", s)
    ok = (d.startswith("4") and len(d) in (13, 16, 19)) or \
        (len(d) == 16 and (51 <= int(d[:2]) <= 55
                           or 2221 <= int(d[:4]) <= 2720)) or \
        (len(d) == 15 and d[:2] in ("34", "37")) or \
        (len(d) == 16 and (d.startswith(("6011", "65"))
                           or 644 <= int(d[:3]) <= 649)) or \
        (len(d) in (14, 16) and d[:2] in ("36", "38", "39")) or \
        (len(d) == 16 and 3528 <= int(d[:4]) <= 3589)
    return ok and _luhn(d)


def looks_like_phone(s: str) -> bool:
    """A phone number, not a date, a time, a decimal or a row of numbers."""
    t = s.strip()
    digits = re.sub(r"\D", "", t)
    if not 9 <= len(digits) <= 15 or DATE_LIKE.search(t):
        return False
    groups = [g for g in re.split(r"[ \t().-]+", t.lstrip("+")) if g]
    if not all(g.isdigit() for g in groups):
        return False
    if "." in t and (any(len(g) > 4 for g in groups) or "(" in t):
        return False            # a decimal, "2582.040(843.493)"
    if re.search(r"\s{2}", t):
        return False            # columns ("4194300     0     4194300")
    if len(groups) == 1:
        # Bare digits: only with a country code or a leading 0 (a Unix
        # time, a size or an id has neither)
        return t.startswith("+") or (t.startswith("0") and len(digits) >= 9
                                     and len(digits) <= 11)
    if len(groups) > 5 or all(len(g) == 1 for g in groups) or \
            sum(len(g) <= 1 for g in groups) > 1:
        return False            # a grid of numbers
    if any(len(g) > 8 for g in groups):
        return False
    return t.startswith(("+", "(", "0")) or len(groups) >= 3


def _token_like(s: str) -> bool:
    """Mixed letters and digits, not a word or a path: random."""
    core = s.strip("=")
    if len(core) < 24:
        return False
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", core):
        return False            # a git commit or a checksum: not private
    letters = sum(c.isalpha() for c in core)
    digits = sum(c.isdigit() for c in core)
    if digits < 3 or letters < 3:
        return False
    # Words joined by _ or - (a macro or a file name) aren't random
    parts = re.split(r"[_-]", core)
    if len(parts) > 1 and all(p.isalpha() or p.isdigit() or len(p) < 12
                              for p in parts):
        return False
    # Two or more real words in it: a name (an object from a 3MF,
    # "7RW_COASTER-711521D5517AF091_ID_0_COPY_0"), not a key
    if sum(p.isalpha() and len(p) >= 3 for p in parts) >= 2:
        return False
    return True


def _public(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in PUBLIC_HOSTS)


def _address(m: "re.Match[str]") -> str:
    """An address: the values after its ? or #, and the long random parts
    of its path, removed."""
    head, host, path, rest = m.group(1), m.group(2), m.group(3), m.group(4)
    if _public(re.sub(r"^.*@|:\d+$", "", host).lower()):
        return m.group(0)
    if path.count("/") and len(path) > 24:
        head = head[:len(head) - len(path)] + "/".join(
            REMOVED if _token_like(x) else x for x in path.split("/"))
    if not rest or API_PATH.search(path):
        return head + (rest or "")

    def piece(p: "re.Match[str]") -> str:
        mark, name, eq, value = p.groups()
        if mark == "#" and not eq and re.fullmatch(r"[A-Za-z/_-]*", name):
            return p.group(0)       # (a place in a page)
        if name.lower() in KEEP_QUERY and _SIMPLE.fullmatch(value):
            return p.group(0)
        if not eq:
            return mark + (REMOVED if name else "")
        return mark + name + eq + (REMOVED if value else "")
    return head + REST_PIECE.sub(piece, rest)


def _host(m: "re.Match[str]", keep: Iterable[str] = ()) -> str:
    host = m.group(2).lower()
    if _public(host) or host.startswith("<") or host.isdigit():
        return m.group(0)
    if "." not in host and (host in KEEP_DOTLESS or host in keep):
        return m.group(0)
    return m.group(1) + "<host>"


# A rule is only run on a part of the text that could hold a match: most
# of a log has no "@", no "://" and no secret names, so most rules skip it
# (several times faster on large logs)
_PART = 64 * 1024
_SECRET_WORD = re.compile(r"(?<![a-z0-9])" + _SECRET_WORDS + r"(?![a-z0-9])")
# A secret word starting a camelCase name's later part ("userToken")
_CAMEL_SECRET = re.compile(
    r"[a-z0-9](?:" + "|".join(sorted(
        {w.capitalize() for w in _SECRET_WORDS[3:-1].split("|")
         if "_" not in w} | {"Id", "Code", "Number", "Name"},
        key=len, reverse=True)) + r")s?(?![a-z])")
# Four hex pairs in a row (a MAC has six): not a time ("12:34:56")
_HEXPAIR = re.compile(r"[0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-]"
                      r"[0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}")
# A run of base64 characters long enough to be a blob
_B64RUN = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")
_IP6ISH = re.compile(r"(?i)[0-9a-f]{0,4}:[0-9a-f]{0,4}:")


def _parts(text: str) -> List[str]:
    """The text in pieces of about _PART characters, cut at line ends.
    Never longer than twice that: a file that is one long line (a .json
    written without line breaks) is cut after a comma, else at a space,
    else where it is, so that no rule ever runs on megabytes at once
    (one such run can't be interrupted, and Moonraker waits for it)."""
    out, i, n = [], 0, len(text)
    while i < n:
        top = i + 2 * _PART
        j = text.find("\n", min(n, i + _PART), top)
        if j < 0 and top < n:
            j = text.rfind(",", i + _PART, top)
            if j < 0:
                j = text.rfind(" ", i + _PART, top)
            if j < 0:
                j = top - 1
        j = n if j < 0 else j + 1
        out.append(text[i:j])
        i = j
    return out


def _scrub_part(text: str, keep: Iterable[str] = ()) -> str:
    low = text.lower()
    url = "://" in text
    if "/webhooks/" in low:
        text = DISCORD_HOOK.sub(r"\1" + REMOVED, text)
    if "/webhook" in low:
        text = HOOK_PATH.sub(r"\1" + REMOVED, text)
    if url:
        if "ntfy notification to" in low:
            # Apprise's own line, with the topic after one's own server
            text = NTFY_SENT.sub(r"\1" + REMOVED, text)
        text = NOTIFY_URL.sub(lambda m: m.group(1) + "://" + REMOVED, text)
        if "ntfy.sh/" in low:
            text = NTFY_TOPIC.sub(r"\1" + REMOVED, text)
        if "user=" in low:
            text = URL_USER.sub(r"\1" + REMOVED, text)
        text = URL_CRED.sub(r"\1" + REMOVED + "@", text)
        text = URL_REST.sub(_address, text)
    if "authorization" in low or "api-key" in low or "cookie" in low:
        text = AUTH_HEADER.sub(r"\1" + REMOVED, text)
    if "bearer" in low or "basic" in low or "token" in low:
        text = BEARER.sub(lambda m: (m.group(1) or m.group(3)) +
                          (m.group(2) or m.group(4)) + REMOVED, text)
    if "eyJ" in text:
        text = JWT.sub(REMOVED, text)
    if "+" in text or "/" in text:
        text = _B64RUN.sub(lambda m: "<blob>" if (
            "+" in m.group(0) or "/" in m.group(0)) and any(
            c.isdigit() for c in m.group(0)) else m.group(0), text)
    text = TELEGRAM_TOKEN.sub(REMOVED, text)
    # (also inside a camelCase name: "userToken", "wifiPassword")
    if _SECRET_WORD.search(low) or _CAMEL_SECRET.search(text):
        if "_channels" in low:
            text = CHANNELS.sub(lambda m: m.group(1) + _AFTER_COLON.sub(
                r'\1"' + REMOVED + '"', m.group(2)), text)
        if "[" in text:
            text = _ANY_LIST.sub(lambda m: m.group(1) + _ANY_STR.sub(
                '"' + REMOVED + '"', m.group(3))
                if _secret_name(m.group(2)) else m.group(0), text)
        if '"' in text:
            # (an empty one stays: it says that nothing is set)
            text = _JSON_PAIR.sub(lambda m: m.group(1) + '"' + REMOVED + '"'
                                  if m.group(3) != '""'
                                  and _secret_name(m.group(2))
                                  else m.group(0), text)
        if "'" in text:
            text = _PY_PAIR.sub(lambda m: m.group(1) + "'" + REMOVED + "'"
                                if _secret_name(m.group(2))
                                else m.group(0), text)
        text = _KV_PAIR.sub(lambda m: m.group(1) + REMOVED
                            if _secret_name(m.group(2)) else m.group(0), text)
        if "=" in text:
            text = _QUERY_PAIR.sub(lambda m: m.group(1) + REMOVED
                                   if _secret_name(m.group(2))
                                   else m.group(0), text)
    if "@" in text:
        text = EMAIL.sub("<email>", text)
    if url:
        text = URL_HOST.sub(lambda m: _host(m, keep), text)
    if ".net" in low or ".org" in low or ".me" in low or ".arpa" in low:
        text = OWN_NAME.sub("<host>", text)
    if "-" in text:
        text = UUID.sub("<uuid>", text)
    if "/dev/serial/" in text:
        text = SERIAL_PATH.sub(r"\1<id>", text)
    if _HEXPAIR.search(text):
        text = MAC.sub("<mac>", text)
        text = HEX_ID.sub("<id>", text)
    if "::" in text or _IP6ISH.search(text):
        text = IPV6.sub("<ip>", text)
    if "." in text:
        # (Pushraker's own version can look like one: 0.4.4.1)
        text = IPV4.sub(lambda m: m.group(0) if m.group(0) in (
            "127.0.0.1", "0.0.0.0", _OWN_VERSION) else "<ip>", text)
    if "/home/" in text or "Users" in text:
        text = HOME_USER.sub(lambda m: m.group(0) if m.group(2).lower()
                             in GENERIC_USERS else m.group(1) + "<user>", text)
    text = IBAN.sub("<iban>", text)
    text = CARD.sub(lambda m: "<card>" if looks_like_card(m.group(1))
                    else m.group(0), text)
    text = PHONE.sub(lambda m: "<phone>" if looks_like_phone(m.group(1))
                     else m.group(0), text)
    text = LONG_TOKEN.sub(lambda m: REMOVED if _token_like(m.group(0))
                          else m.group(0), text)
    return text


# A value with nothing in it that any pattern looks for: letters, spaces,
# _ and - only, and short (no address, number, path or token fits)
_PLAIN = re.compile(r"[A-Za-z _-]{0,24}|[A-Za-z0-9 _-]{0,7}")
_NAME = re.compile(r"[A-Za-z0-9_.-]+")
REC_MARK = " REC "
REC_MIN = 400


@functools.lru_cache(maxsize=16384)
def _scrub_short(text: str, keep: Any) -> str:
    """A short text from the recording, scrubbed once: the same names
    and values come by in every line."""
    return _scrub_part(text, keep)


def _scrub_value(v: Any, keep: Iterable[str]) -> Any:
    """A value read from JSON, scrubbed: texts as any text is, a value
    under a private name removed (as _JSON_PAIR does), numbers left (no
    pattern is meant for them; read as text, a long count could look
    like a phone number)."""
    if isinstance(v, str):
        return v if _PLAIN.fullmatch(v) else _scrub_short(v, keep) \
            if len(v) <= 200 else _scrub_part(v, keep)
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            k = str(k)
            if not _PLAIN.fullmatch(k):
                k = _scrub_short(k, keep)
                # (two names scrubbed to the same text: both kept)
                n = 1
                while k in out:
                    n += 1
                    k = f"{k.split(' #')[0]} #{n}"
            if isinstance(x, (str, int, float)) and not isinstance(x, bool) \
                    and _NAME.fullmatch(k) and _secret_name(k):
                out[k] = REMOVED if x != "" else x
            elif k in ("dest_channels", "system_channels") and \
                    isinstance(x, dict):
                out[k] = {str(i): REMOVED if y else y for i, y in x.items()}
            elif isinstance(x, list) and _NAME.fullmatch(k) \
                    and _secret_name(k):
                out[k] = [REMOVED if isinstance(y, str) and y
                          else _scrub_value(y, keep) for y in x]
            else:
                out[k] = _scrub_value(x, keep)
        return out
    if isinstance(v, list):
        return [_scrub_value(x, keep) for x in v]
    return v


def _scrub_rec(line: str, keep: Iterable[str]) -> Optional[str]:
    """A line of the debug recording ("... REC [printer] [time, kind,
    {values}]", debuglog.py), scrubbed by reading its values instead of
    searching the whole line with every pattern: a snapshot of a
    printer's state is hundreds of KB, nearly all of it numbers. None
    when it isn't one after all (scrubbed as any line then)."""
    i = line.find(REC_MARK)
    if i < 0:
        return None
    j = i + len(REC_MARK)
    if line[j:j + 1] == "[" and not line[j + 1:j + 2].isdigit():
        k = line.find("] [", j)
        if k < 0:
            return None
        j = k + 2
    try:
        data = json.loads(line[j:])
    except ValueError:
        return None
    if not isinstance(data, list):
        return None
    return _scrub_part(line[:j], keep) + json.dumps(
        _scrub_value(data, keep))


def scrub_text(text: str, literals: Iterable[str] = (),
               progress: Optional[Callable[[int], None]] = None) -> str:
    """Everything that looks private out of a piece of text. `progress`:
    called with how many characters are done, as it goes."""
    if not text:
        return text
    if "remote_host" in text:
        literals = [*literals, *(x for x in _REMOTE.findall(text)
                                 if not IPV4.fullmatch(x))]
    for lit in sorted({str(x) for x in literals if x and len(str(x)) >= 3},
                      key=len, reverse=True):
        text = text.replace(lit, REMOVED)
    keep = frozenset(x.lower() for x in UPSTREAM.findall(text)) \
        if "upstream" in text else frozenset()
    if REC_MARK in text:
        # The debug recording's long lines, each read as what it is
        out, done, plain = [], 0, []

        def flush() -> None:
            if plain:
                out.append(_scrub_plain("\n".join(plain), keep))
                plain.clear()
        lines = text.split("\n")
        for n, line in enumerate(lines):
            got = _scrub_rec(line, keep) if len(line) >= REC_MIN else None
            if got is None:
                plain.append(line)
            else:
                flush()
                out.append(got)
            done += len(line) + 1
            if progress and (got is not None or n % 200 == 0):
                progress(min(done, len(text)))
        flush()
        return "\n".join(out)
    return _scrub_plain(text, keep, progress)


def _scrub_plain(text: str, keep: Iterable[str] = (),
                 progress: Optional[Callable[[int], None]] = None) -> str:
    out, done = [], 0
    for part in _parts(text):
        out.append(_scrub_part(part, keep))
        done += len(part)
        if progress:
            progress(done)
    return "".join(out)


def literals_from(state: object) -> List[str]:
    """Strings to remove wherever they appear, found in the printer's
    answers: Wi-Fi names and the machine's host name."""
    found = set()

    def walk(v: object) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                key = str(k).lower()
                if key in ("ssid", "wifi_ssid", "hostname", "host_name") \
                        and isinstance(x, str) and len(x) >= 3 and \
                        x.lower() not in GENERIC_USERS and x.lower() not in (
                            "localhost", "<removed>"):
                    found.add(x)
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(state)
    return sorted(found, key=len, reverse=True)


# Words of the files themselves: a topic of this name is no secret, and
# removing it everywhere would leave little to read
COMMON = frozenset((
    "pushraker", "notification", "notifications", "moonraker", "3dprinter",
    "3d-printer", "3d_printer", "my-printer", "my_printer", "myprinter",
    "snapmaker-u1", "snapmaker_u1", "creality-hi", "creality_hi"))


def settings_literals(settings: object) -> List[str]:
    """Strings to remove wherever they appear, found in Pushraker's own
    settings: what is private there is as private in a log line. The
    remote access name, each destination's server, topic, account, chat
    and recipients, and its tokens and passwords."""
    found = set()

    def add(v: object, least: int = 0) -> None:
        for x in re.split(r"[,\s]+", str(v or "")):
            x = x.strip()
            # (a short or common word, or a small number, is in every file)
            if len(x) >= (least or (9 if x.isalpha() else 6)) and \
                    x.lower() not in COMMON | GENERIC_USERS and \
                    x.lower() not in KEEP_DOTLESS and \
                    not (IPV4.fullmatch(x) or _public(x.lower())):
                found.add(x)

    def host(url: object) -> None:
        m = re.match(r"(?i)[a-z][a-z0-9+.-]*://(?:[^/@]*@)?([^/:?#\s]+)",
                     str(url or ""))
        if m and "." in m.group(1):
            add(m.group(1))
    s = settings if isinstance(settings, dict) else {}
    if "." in str(s.get("remote_host") or ""):
        add(s.get("remote_host"))
    host(s.get("printer_url"))
    for key in ("dest_channels", "system_channels"):
        for v in (s.get(key) or {}).values():
            add(v)
    for t in [*(s.get("templates") or {}).values(),
              *(s.get("custom") or [])]:
        add(t.get("topic") if isinstance(t, dict) else "")
    for h in s.get("hooks") or []:
        add(h.get("key"), 6)
    for d in s.get("destinations") or []:
        for key in ("server", "gotify_server", "webhook_url",
                    "service_server"):
            host(d.get(key))
        for key in ("topic", "pushover_user", "telegram_chat",
                    "discord_user", "email_from", "email_to",
                    "service_user", "service_channel", "service_mention"):
            add(d.get(key))
        for key in ("username", "email_username", "pushover_device"):
            add(d.get(key), 5)
        if "." in str(d.get("email_host") or ""):
            add(d.get("email_host"))
        for key in ("secret", "email_password", "webhook_url"):
            add(d.get(key), 6)
    return sorted(found, key=len, reverse=True)
