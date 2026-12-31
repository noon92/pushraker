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
  "0123456789", "tel:+1555...", in other scripts' digits too. Dates, times,
  decimals and number grids (a bed mesh) are left alone.
- Card numbers (13 to 19 digits that pass the Luhn check) and IBANs.
- Passwords, tokens and keys: a value whose name says so (key = value,
  key: value, "key": "value", key=value in an address or a log line, on
  the line below its name, or after --key), Authorization and Bearer
  headers, credentials in addresses (user:pass@), Telegram and Discord
  bot tokens, Discord webhook tokens, JWTs, and any long random-looking
  string (24+ letters and digits mixed: API keys, access codes, hashes).
- Shell commands (a config's "command:", RUN_SHELL_COMMAND's PARAMS, a
  curl or mosquitto_pub line in a log): only the program, its options'
  names and the paths of files stay. What is a password there can't be
  told from what isn't.
- UUIDs, and the hardware id in a serial device path
  (/dev/serial/by-id/usb-Klipper_stm32..._<id>-if00).
- Notification addresses (ntfy, Gotify, Pushover, Telegram, Discord,
  e-mail, webhook and every other kind Apprise uses): only their kind
  stays. The same for any address whose kind isn't a usual one (http,
  rtsp, mqtt...).
- What follows the ? or # of an address (http://10.0.0.2/x?k=abc): every
  value but a camera's own few (action=snapshot), except in the requests
  of the printer's own API and to well-known public services.
- What an address's path says beyond the words every camera, printer and
  service has in theirs (/webcam/, /snapshot.jpg, /hooks/catch/): a part
  that isn't made of those is taken for a key, however short (UniFi's
  cameras, Zapier, Slack...). The same in a request's line, after "url:",
  and in an address with no http:// before it. A public site's pages
  (GitHub, the makers' wikis) stay as they are.
- Private network names (u1.tail12ab.ts.net), in an address or not.
- Host names in URLs, except well-known public services (GitHub, PyPI,
  ntfy.sh, Discord...): a self-hosted server's name says who you are.
- The user name in home folders (/home/<user>/), except the ones printer
  makers use (pi, mks, lava...).
- Wi-Fi names, serial numbers and board ids where something says that's
  what they are.
- Exact strings given by the caller: Wi-Fi names, the machine's host name,
  a Bambu Lab printer's serial and access code. A short name only as a
  word of its own, and not at all when it's an ordinary word ("print",
  "Home"): that names no one, and is on every other line.

The same inside other text: escaped (JSON in a log line), or as an address
holds it (%3A, %40).

A structure (JSON the printer answered with) goes through scrub_data(),
value by value, before it's written out: written out first, a line break
is a backslash and an n, and hides what follows it.

Speed matters: a printer has little of it, and this reads every log. A
rule runs only on a piece of text that could hold a match, and none may
take longer than in proportion to the text (tests/test_scrub.py times
each on hostile text).

What it can't find: names, addresses and other words people typed (file
names, macro comments). The download says so."""

from __future__ import annotations

import base64
import functools
import json
import os
import re
import unicodedata
import urllib.parse
from typing import (Any, Callable, Dict, Iterable, Iterator, List, Optional,
                    Set, Tuple)

REMOVED = "<removed>"

# No zero-padded parts: "00.00.06.40" is a Bambu firmware version
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]\d|\d)"
# (after "\\n": a line break as JSON writes it)
IPV4 = re.compile(r"(?:(?<![\w.])|(?<=\\[nrt]))(?:" + _OCTET + r"\.){3}" + _OCTET +
                  r"(?![\w]|\.\d)")
# On someone's own network, whatever is around it ("cam_192.168.1.5x"),
# and as a host name has it (ip-192-168-1-50)
LAN_IPV4 = re.compile(r"(?<!\d)192\.168\.\d{1,3}\.\d{1,3}(?!\d)")
DASHED_IP = re.compile(
    r"(?<!\d)192([-_])168\1\d{1,3}\1\d{1,3}(?!\d)|"
    r"(?i:(?<![a-z0-9])ip([-_]))\d{1,3}([-_])\d{1,3}\3\d{1,3}\3\d{1,3}(?!\d)")
# An internet provider's name for a home's connection holds its address
# (c-203-0-113-7.<area>.<provider>)
_DASHED_FOUR = re.compile(r"-\d{1,3}-\d{1,3}[a-z-]{0,20}\.[a-zA-Z]")
ISP_NAME = re.compile(
    r"(?i)(?<![\w.-])(?:[a-z][a-z0-9]{0,20}[.-]){0,3}\d{1,3}-\d{1,3}-\d{1,3}-"
    r"\d{1,3}(?:-[a-z0-9]{1,20}){0,3}(?:\.[a-z0-9-]{1,40}){1,6}(?![\w-])")
_PRIVATE_IP = re.compile(r"192\.168\.|10\.|169\.254\.|172\.(?:1[6-9]|2\d|3[01])"
                         r"\.|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.")
# A number of four parts right after one of these is a version
_VERSIONED = re.compile(
    r"(?i)(?:version|firmware|release|(?<![a-z])ver|(?<![a-z])[sf]w|"
    r"orca[ _-]?(?:slicer)?|[a-z]slicer|bambu[ _-]?studio|creality[ _-]?print|"
    r"(?<![a-z])(?:cura|marlin)[ /_-])"
    r"(?:[ _-]?(?:version|ver|rev|release))?[\"'\\\]]*[ \t]*[:=]?[ \t]*"
    r"[\"'\\(]*v?$")
_VERSION_NAME = re.compile(r"(?i)version|firmware|release|"
                           r"(?:^|[_ -])(?:ver|[sf]w)(?:$|[_ -])")
_VERSION = re.compile(r"[vV]?\d+(?:\.\d+){3}")
# With an IPv4 address as its end too ("::ffff:192.168.1.5")
IPV6 = re.compile(r"(?i)(?:(?<![\w:.])|(?<=\\[nrt]))(?=[0-9a-f:]*[a-f][0-9a-f:]*|"
                  r"[0-9a-f:]*::)(?:[0-9a-f]{0,4}:){2,7}"
                  r"(?:(?:" + _OCTET + r"\.){3}" + _OCTET +
                  r"|[0-9a-f]{0,4})(?![\w:])")
# ...one written in full with no letter in it
IPV6_DIGITS = re.compile(r"(?<![\w:.])(?=(?:\d{1,3}:){0,4}\d{4}:(?:\d{1,3}:)"
                         r"{0,3}\d{4}:)(?:\d{1,4}:){7}\d{1,4}(?![\w:])")
MAC = re.compile(r"(?i)(?<![\w:-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}"
                 r"(?![\w:-])")
# The same with no separators, or as network equipment writes it
# (b827.eb12.3456), a CAN board's id too: 12 hex digits, some of them
# letters (_hex12)
HEX12 = re.compile(r"(?<![\w.-])[0-9a-fA-F]{12}(?![\w-]|\.\w)")
CISCO_MAC = re.compile(r"(?<![\w.-])[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}\."
                       r"[0-9a-fA-F]{4}(?![\w-]|\.\w)")
# NFC tag ids and the like: 4 or more colon-separated hex bytes
HEX_ID = re.compile(r"(?i)(?<![\w:])(?:[0-9a-f]{2}:){3,15}[0-9a-f]{2}"
                    r"(?![\w:])")
EMAIL = re.compile(r"(?i)(?<![\w.+-])[\w.+-]+@[^\W_](?:[^\W_]|-)*"
                   r"(?:\.(?:[^\W_]|-)+)*\.[^\W\d_]{2,}(?![^\W_]|-)")
# A Matrix account, room, alias or event as its server names it
# (@name:server, !id:server, #alias:server, $id:server)
# (an account's name can have a = in it). _matrix() says which stay
MATRIX_ID = re.compile(r"(?<![\w.])(?:@[\w.=/+-]{1,255}|"
                       r"[@!#$][^\s:\"'<>,;()\[\]{}=\\]{1,255}):"
                       r"(?:(?:[A-Za-z0-9-]{1,63}\.){1,8}[A-Za-z]{2,24}|"
                       r"(?:\d{1,3}\.){3}\d{1,3}|"
                       # (its server already out, as one in the settings)
                       r"<removed>|<host>)(?::\d{1,5})?(?![\w-])")
UUID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"
                  r"-[0-9a-f]{12}\b")
# Also as Telegram's own API has it: ".../bot123456:AA.../sendMessage"
TELEGRAM_TOKEN = re.compile(r"(?:\b|(?<=bot))\d{6,12}:[A-Za-z0-9_-]{30,}\b")
# "Sent ntfy notification to 'https://my.server/the-topic'." (Apprise)
NTFY_SENT = re.compile(r"(?i)(ntfy notification to '?[a-z]+://[^/'\s]+/)"
                       r"[^'\s]+")
TELEGRAM_CHAT = re.compile(r"(?i)(\btelegram:)-?\d{5,}")
# With or without the host (a request line in a log has only the path)
DISCORD_HOOK = re.compile(r"(?i)((?:discord(?:app)?\.com)?/api/"
                          r"(?:v\d+/)?webhooks/)"
                          r"[^\s\"'<>]+")
JWT = re.compile(r"(?<![\w-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"
                 r"\.[A-Za-z0-9_-]{8,}\b")
# Discord's bot tokens and SendGrid's keys: long random parts joined by
# dots
DOTTED = re.compile(r"(?<![\w.-])(?:SG|[A-Za-z0-9_-]{20,40})\."
                    r"[A-Za-z0-9_-]{5,40}\.[A-Za-z0-9_-]{20,}")
# Keys that say themselves whose they are
PREFIXES = ("tskey-", "ghp_", "gho_", "ghs_", "ghu_", "github_pat_",
            "glpat-", "xoxb-", "xoxp-", "xoxa-", "sk-", "AIza", "AKIA",
            "ya29.", "tk_", "hf_")
PREFIXED = re.compile(r"(?<![\w.-])(?:" + "|".join(
    re.escape(x) for x in PREFIXES) + r")(?=[\w.-]*\d)[\w.-]{10,}")
# A login as "Basic" sends it, where nothing says so: read, it is
# "user:password"
PADDED = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{7,200}={1,2}"
                    r"(?![A-Za-z0-9=])")
_PAD_END = re.compile(r"=(?<=[A-Za-z0-9+/=]=)(?![\w.<\"'\[({ +/-])")
PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]{0,20}PRIVATE KEY-----"
                         r"(?:(?!-----)[^\"'])*(?:-----END [A-Z ]{0,20}"
                         r"PRIVATE KEY-----)?")
# "Bearer x" is a credential whatever x looks like; after "Basic" or
# "Token" only something long with a digit is (not "BASIC VARIABLES")
BEARER = re.compile(r"(?i)\b(bearer)([ \t]+)[A-Za-z0-9._~+/=-]{4,}"
                    r"|\b([Bb]asic|BASIC|[Tt]oken|TOKEN)([ \t]+)"
                    r"(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{16,}")
AUTH_HEADER = re.compile(r"(?i)(\b(?:authorization|x-api-key|cookie|"
                         r"set-cookie)\b\\*[\"']?\s*[:=]\s*\\*[\"']?)"
                         r"(?:digest [^\n]+|(?:bearer|basic|token)[ \t]+"
                         r"[^\s\"'\\;]+|[^\"'\n\\]+)")
# A board's own id at the end of its USB name, before "-if00": hex, or
# with a digit in it ("usb-1a86_USB_Serial-if00" has none)
SERIAL_PATH = re.compile(r"(/dev/serial/by-(?:id|path)/[^\s\"']{0,100}?_)"
                         r"([0-9A-Fa-f]{8,})(?=[-_\s\"']|$)")
USB_ID = re.compile(r"(?i)((?<![a-z0-9])usb-[^\s\"'/]{0,100}?_)"
                    r"(?:[0-9a-f]{8,}(?=[-_\s\"',;:)\]\\]|$)|"
                    r"(?![a-z-]*-(?:if|port)\d)[a-z0-9-]{6,64}"
                    r"(?=-(?:if|port)\d))")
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
                 r"pushover_device|remote_host|tailnet|dns_name|"
                 r"passwords|cookies|api_keys|authkey|bearer|otp|pincode|"
                 r"pin_code|uuid|mac|mac_address|macaddress|hwaddr|"
                 r"device_id|deviceid|dev_id|printer_id|user_name|mqtt_user|"
                 r"http_user|printhost_user|latitude|longitude|"
                 r"bind_dn|base_dn|ldap_host|allowed_users|notify_groups|"
                 r"service_channel|service_extra|service_user)")
_WORDSET = set(_SECRET_WORDS[3:-1].split("|"))
# "email", but nothing private: how it is sent (support needs them)
_EMAIL_OPEN = ("email_port", "email_security", "email_check_certificate")
# ...and the ones whose value is a secret whatever it looks like
_STRONGSET = frozenset((
    "pass", "password", "passwd", "passphrase", "passcode", "pw", "pwd",
    "passwords", "psk", "token", "tokens", "accesstoken", "refreshtoken",
    "authtoken", "apitoken", "secret", "secrets", "clientsecret", "apikey",
    "api_key", "api_keys", "authkey", "access_code", "accesscode",
    "credential", "credentials", "cred", "creds", "jwt", "cookie", "cookies",
    "user_key", "userkey", "bearer", "otp", "pincode", "pin_code",
    "private_key", "auth_key", "dest_channels", "system_channels"))
# Joined to what is before it with nothing between ("mqttpassword")
_JOINED = ("password", "passwd", "passphrase", "passcode", "token",
           "secret", "apikey")


from . import __version__ as _version
# Not an address: this Pushraker's version, where it has four numbers
_OWN_VERSION = (re.match(r"\d+(?:\.\d+)*", _version) or [""])[0]

@functools.lru_cache(maxsize=4096)
def _kind(name: str) -> str:
    """What a name says of its value: "strong" (a secret whatever it looks
    like), "private", "ssid", "serial" (an id, or a device's path),
    "command", "url", "host"; "" nothing. One of the words as a whole part
    of it, so "bypass" isn't one. (The same few hundred names come by
    millions of times: remembered.)"""
    # ("accessToken", "clientSecret": as access_token, client_secret)
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip("_.-"))
    if name.endswith(_EMAIL_OPEN):
        return ""
    parts = [p.rstrip("0123456789") or p
             for p in re.split(r"[_.-]", name.lower())]
    if not all(parts) or parts[-1] == "pin":
        return ""               # ("key_pin": a board's)
    # Whole parts, or a run of them joined by "_" ("chat_id", "api_key")
    runs = {"_".join(parts[i:j]) for i in range(len(parts))
            for j in range(i + 1, min(len(parts), i + 3) + 1)}
    if runs & _STRONGSET or any(p.endswith(_JOINED) for p in parts):
        return "strong"
    if runs & {"ssid", "essid"}:
        return "ssid"
    if runs & _WORDSET:
        return "private"
    last = parts[-1]
    if last == "user":
        return "user"           # (a login, or whose process it is)
    if last == "serial":
        return "serial"
    if name.lower() in ("command", "shell_command", "cmd"):
        return "command"
    if name.lower() in ("url", "notify_url", "apprise_url"):
        return "url"
    if last in ("hostname", "nodename") or name.lower() in (
            "host_name", "host", "server", "broker", "address",
            "print_host", "printhost", "mqtt_host", "mqtt_server",
            "server_name"):
        return "host"
    return ""


def _secret_name(name: str) -> bool:
    """A name that says its value is private."""
    return _kind(name) in ("strong", "private", "ssid")


# The kinds of address that may stay (each part of it looked at, _url).
# Any other kind is a notification service's: everything after it goes
KEEP_SCHEMES = frozenset((
    "http", "https", "ws", "wss", "rtsp", "rtsps", "rtmp", "rtmps", "rtp",
    "ftp", "ftps", "sftp", "mqtt", "mqtts", "tcp", "udp", "ssh", "git",
    "stun", "turn", "turns", "webrtc", "srt", "socks4", "socks5", "smb",
    "nfs", "bambu", "moonraker", "redis", "mysql", "postgres", "postgresql", "amqp", "ldap"))
NO_HOST_SCHEMES = frozenset((
    "file", "unix", "http+unix", "data", "about", "chrome", "blob", "res",
    "sqlite", "moz-extension", "chrome-extension"))
_SCHEME_END = re.compile(r"(?i)[a-z][a-z0-9+.-]{0,20}$")
_URL_BODY = re.compile(r"(?:[^\s\"'<>]|<[a-z]{1,10}>)*")
_NOT_SPACE = re.compile(r"[^\s\"']*")
_LOGIN = re.compile(r"[^/:@?#]*:[^\s]*@|[^/?#]*@")
_PORT_FIRST = re.compile(r"[^/:@?#]*:\d{1,5}(?:[/?#]|$)")
_AUTHORITY = re.compile(r"(\[[^\]/]*\]|[^/:?#&\\,;)\]}|`*]*)(:\d+)?")
REST_PIECE = re.compile(r"([?&;#])([^?&;#=]*)(=?)([^?&;#]*)")
# What a camera's or a page's address is asked for in larger numbers
KEEP_QUERY = frozenset((
    "width", "height", "size", "limit", "timeout", "delay", "duration", "w",
    "h", "bitrate"))
# The words addresses are made of. A part of a path, or a value, that has
# anything else in it is removed: it could be a key, and a key can be of
# any length (UniFi's cameras: rtsps://<address>:7441/<16 letters and
# digits>). A word missing here costs a developer that word; one that is
# somebody's name costs a user more, so no names and no places
PATH_WORDS = frozenset((
    # cameras
    "webcam webcams cam cams camera cameras snapshot snapshots snap shot "
    "picture pictures image images img photo photos frame frames still "
    "stream streams streaming streamer live livestream video videos audio "
    "media preview main sub mainstream substream realmonitor onvif axis amp "
    "cgi bin mjpg mjpeg jpg jpeg png gif webp bmp svg flv ts sdp hls dash "
    "rtc webrtc whep whip rtsp rtsps rtmp ws wss websocket socket sockjs "
    "channel channels ch track unicast multicast proxy player view viewer "
    "monitor current latest last low high medium small large hd sd uhd full "
    "raw front rear back door left right top bottom side local "
    "call offer answer ice cmd cmnd power on off toggle turn relay switch "
    "light lights led action streamname pull push publish play record "
    "recording recordings timelapse timelapses octoprint isapi psia "
    "tcp udp h aac opus copy enable srtp "
    # pages and programs
    "index home default app apps api rest rpc json jsonrpc xml html htm php "
    "asp aspx js css txt ico map fcgi exec exe sh static assets asset fonts "
    "font dist public shared common "
    "admin user users login logout auth oauth access account accounts "
    "session token tokens key keys password username config configs "
    "configuration setting settings setup system status state states info "
    "about version versions health ping test ready update updates upgrade "
    "download downloads upload uploads file files folder directory list "
    "item items new add get set put post delete remove edit create start "
    "stop pause resume cancel restart reboot shutdown reload reset save "
    "load open close send receive read write search query page pages limit "
    "event events log logs error errors debug message messages notify "
    "notification notifications alert alerts hook hooks webhook webhooks "
    "webhookb incoming catch trigger with service services action actions "
    "workflows macro macros script scripts template templates web ui www "
    "en docs doc wiki help guide support manual manuals manifest favicon "
    "favicons sw worker robots well known v s c p swagger graphql "
    "bot photo document animation text caption me group topic topics rooms "
    "room chat client server servers space spaces matrix gotify ntfy apprise "
    "sse auth register refresh jwt oneshot true false yes no auto none null "
    "component components route routes entry entries job jobs "
    "history queue store database db data cache tmp temp storage usb card "
    "device devices sensor sensors tool tools toolhead bed chamber nozzle "
    "extruder heater heaters fan fans temperature temperatures print prints "
    "printer printers printing gcode gcodes model models thumbnail "
    "thumbnails thumbs thumb plate metadata object objects slicer spool "
    "spools spoolman filament filaments mmu ams console terminal plugin "
    "plugins harness harnesses backup restore language diagnostics scan "
    "probe port address apply control cm relays destination destinations mute link links "
    "machine machines moonraker klipper klippy mainsail fluidd crowsnest "
    "ustreamer helixscreen pushraker obico octoeverywhere mobileraker "
    "snapmaker creality bambu bambulab elegoo anycubic qidi prusa voron "
    "ender flsun flashforge sovol sdcp mqtt websockify").split())
_PART_CODES = re.compile(
    r"(?i)(?<![a-z])(?:h26[45]|mp[34]|m3u8?|m4s|3mf|3d|oauth2|v\d{1,2}|"
    r"\d{3,4}p|\d{3,4}x\d{3,4})(?![0-9])|webhookb2|mp[34]$|^x264")
_PART_WORD = re.compile(r"[A-Z]{2,}(?![a-z])|[A-Z]?[a-z]+|[A-Z]|\d+")
_PART_CHARS = re.compile(r"[A-Za-z0-9_.~+ -]*")
# {ip}, %s, $1, <user>: where a program or a macro puts something in
_PLACEHOLDER = re.compile(r"\{\{?[^{}]{0,80}\}?\}|\{[{%]|[%}]\}|%[sd]|"
                          r"<[a-z]{1,10}>|\$\{\w{1,30}\}|\$\d")
_PART_TAIL = re.compile(r"[.,:;!?)\]}|`*\\]*$")
_PART_NAMED = re.compile(r"([A-Za-z_][A-Za-z_-]{0,24})(=)(.+)", re.S)
# A kind of file stays even where its name goes: what a developer asks of
# a camera's address
_PART_KIND = re.compile(r"(?i)\.(?:jpe?g|png|gif|webp|mjpe?g|mp4|flv|m3u8|ts|"
                        r"sdp|cgi|php|html?|json|js|css|xml|txt)$")
# (the names of files stay, in an address as elsewhere)
_PART_FILE = re.compile(r"(?i)\.(?:gcode|gco|g|bgcode|3mf|stl|step|cfg|conf|"
                        r"log)(?:\.gz)?$")
# The printer's own API: what a request asked for (its tokens go by their
# names, below). Only what Moonraker has: "/access/<key>/" isn't it
API_PATH = re.compile(
    r"/(?:printer/(?:info|emergency_stop|restart|firmware_restart|objects|"
    r"query_endpoints|gcode|print|control)|"
    r"server/(?:info|config|temperature_store|gcode_store|restart|"
    r"connection|files|history|webcams|database|job_queue|announcements|"
    r"notifiers|spoolman|sensors|analysis|logs|jsonrpc|extensions|mqtt|"
    r"timelapse|webhooks|pushraker|push_notifications)|"
    r"machine/(?:system_info|shutdown|reboot|services|proc_stats|sudo|"
    r"peripherals|update|device_power|wled)|"
    r"access/(?:login|logout|user|users|info|refresh_jwt|oneshot_token|"
    r"api_key))(?=[/?&#\s.,;:'\")\]]|$)")
# A webhook's id is all it takes to use it (Home Assistant's
# /api/webhook/<id>)
HOOK_PATH = re.compile(r"(?i)(/webhook[a-z0-9]{0,5}/)[^\s\"'<>?#]+")
# Names that are only on someone's own network, or say whose it is
OWN_NAME = re.compile(r"(?i)(?<![\w.-])(?:[a-z0-9_-]+\.)+(?:ts\.net|"
                      r"tailscale\.net|duckdns\.org|ddns\.net|no-ip\.org|"
                      r"dyndns\.org|myfritz\.net|synology\.me|home\.arpa)"
                      r"(?![\w-])")
# The same on a home network
LAN_NAME = re.compile(r"(?i)(?<![\w.-])(?:[^\W_]|[_-])+(?:\.(?:[^\W_]|[_-])+){0,4}?"
                      r"\.(?:local|lan|localdomain|fritz\.box|intranet|"
                      r"internal)(?![\w(-]|\.\w)")
_LAN_ENDS = (".local", ".lan", ".fritz.box", ".intranet", ".internal")
# Python's own (a traceback), not a machine's
_NOT_LAN = frozenset(("threading", "gevent", "asyncio", "werkzeug", "self",
                      "_thread"))
_STR = r'(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')'
_ANY_STR = re.compile(_STR)
# The remote access name, wherever else in the same text it is
_REMOTE = re.compile(r"(?mi)^[ \t]*\"?remote_host\"?[ \t]*[:=][ \t]*\"?"
                     r"([a-z0-9-]+(?:\.[a-z0-9-]+)+)")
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
    "nginx.org", "gnu.org", "freedesktop.org", "mozilla.org",
    "gitlab.com", "codeberg.org", "gitee.com", "bitbucket.org",
    "anycubic.com", "flsun3d.com", "marlinfw.org", "octoprint.org")
# ...of these, the ones where an address can be somebody's: a chat's, an
# account's, a file's for whoever has the link. Which site stays, its path
# is read as any other's; but not their pages for everybody
CLOUD_HOSTS = (
    "ntfy.sh", "discord.com", "discordapp.com", "telegram.org",
    "pushover.net", "gotify.net", "brevo.com", "gmail.com",
    "googleapis.com", "bambulab.com", "snapmaker.com", "creality.com",
    "qidi3d.com", "elegoo.com", "flashforge.com", "anycubic.com",
    "obico.io", "prusa3d.com")
_PAGES_HOST = re.compile(r"(?:docs|wiki|support|help|forum|blog|store)\.")
_PAGES_PATH = re.compile(r"/(?:docs|developers|kb|wiki|en|static)(?:/|$)")
# Endings of names that are addresses on the internet or at home, where
# no "://" says so
_ENDS = (r"(?:com|net|org|io|sh|dev|app|me|ai|co|cloud|link|info|biz|xyz|"
         r"site|online|space|tech|house|home|lan|local|direct|page|run|"
         # (every country's, but for md, mm, mo, ps, py, rs and so: the end
         # of a file's name or a unit, "gcode_macro.py/12", "5.mm/s")
         r"example|a[cdefgilmoqrstuwxz]|b[abdefghijmnorstwyz]|"
         r"c[acdfghiklmnoruvwxyz]|d[ejkmoz]|e[ceghrstu]|f[ijkmor]|"
         r"g[abdefghilmnpqrstuwy]|h[kmnrtu]|i[delmnoqrst]|j[emop]|"
         r"k[eghmnrwyz]|l[abcikrstuvy]|m[aceghklnpqrstuvwxyz]|"
         r"n[acefgilopruz]|om|p[aefghklmnrtw]|qa|r[eouw]|"
         r"s[abcdegijklmnrstuvxyz]|t[cdfghjklmnortvwz]|u[agksyz]|"
         r"v[aceginu]|w[fs]|y[et]|z[amw])")
_END = re.compile(_ENDS)
# (a quick look for one, then all of it. Its host may be out already)
_BARE_HINT = re.compile(r"(?i)(?:\." + _ENDS + r"|\.\d{1,3}|localhost|"
                        r"<[a-z]{1,10}>)(?::\d{1,5})?/[\w%{$~-]")
_BARE_ADDRESS = re.compile(
    # (a name that is half out, "ntfy.<removed>/x": from there)
    r"(?i)(?:(?<![\w/.%+-])|(?<!/)(?=<(?:removed|host|ip)>))"
    r"((?:[a-z0-9_-]{1,63}\.){1,6}" + _ENDS +
    r"|(?:\d{1,3}\.){3}\d{1,3}|localhost|<(?:removed|host|ip|email)>)"
    r"((?::\d{1,5})?/(?:[^\s\"'<>]|<[a-z]{1,10}>)*)")
# A name with a * for any part of it, as Moonraker's cors_domains has them
_ANY_HOST = re.compile(r"(?i)(?<![\w*./])\*([a-z0-9-]*\.)"
                       r"((?:[a-z0-9_-]{1,63}\.){0,6}[a-z]{2,24})"
                       r"(?![\w*(-]|\.\w)")
_FILE_ENDS = frozenset((
    "gz bz xz zip tar tgz bak bkp cfg conf ini log txt tmp temp old orig "
    "save swp swap part json jsonl yaml yml toml xml csv py pyc js css html "
    "htm php md sh bash service socket timer rules list lock pid sock so "
    "deb whl gcode gco bgcode stl step obj png jpg jpeg gif webp svg mp mov "
    "avi mkv db sqlite bin hex elf uf img iso pot po mo").split())
_HOME_ENDS = frozenset(("local", "lan", "home", "internal", "intranet",
                        "localdomain", "arpa", "localhost"))
# A name with spaces ("C:\Users\Steve Example\") only up to a next folder;
# "\\\\" and "\\u0448" as JSON writes them
HOME_USER = re.compile(r"(?i)(/home/|/Users/|(?<![\w/.])/(?:run/)?media/|"
                       r"\\{1,4}Users\\{1,4})"
                       r"((?:[^/\\\s\"']|\\u[0-9a-f]{4})+"
                       r"(?: [^/\\\s\"']+){1,3}(?=[/\\])"
                       r"|(?:[^/\\\s\"']|\\u[0-9a-f]{4})+)")
_DRIVE = re.compile(r"(?i)usb|sd[a-z]\d*$|disk|mmc|nvme|udisk|card|gcode")
GENERIC_USERS = {"pi", "mks", "lava", "root", "biqu", "klipper", "debian",
                 "orangepi", "rock", "ubuntu", "user", "admin", "creality",
                 "sovol", "qidi", "fly", "armbian", "radxa", "<user>",
                 "printer", "elegoo", "flsun", "snapmaker", "kiln"}
# Phone number candidates: a + or a digit, then digits with separators
# (all of a row of digits and what can be between them at once, never a
# part of it tried again; _phone_end() finds where the number ends)
PHONE = re.compile(r"(?<![A-Za-z0-9.+:/-])\+?\(?\d(?=([\d \t().-]{7,}))\1")
# ...with what other scripts and word processors put between digits
_JUNK = "\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069\\u00a0\\u2007\\u202f\\u2010-\\u2015\\u2212"
WIDE_PHONE = re.compile(
    r"(?<![A-Za-z0-9.+:/-])\+?[" + _JUNK + r"]{0,3}\(?\d(?=([\d \t()." +
    _JUNK + r"-]{7,}))\1")
_BARE_PHONE = re.compile(r"(?<!\S)0\d{8,10}(?!\S)")
_PHONE_END = re.compile(r"[A-Za-z0-9:/-]|\.\d")
# ...where something says it's one, and with a slash ("030/1234567")
SAID_PHONE = re.compile(r"(?i)((?<![a-z])(?:tel|sms|callto|whatsapp):|"
                        r"wa\.me/)\+?[\d()./ -]{5,}\d")
SLASH_PHONE = re.compile(r"(?<![\w./-])0\d{2,4}/\d{6,8}(?![\w/.-])")
CARD = re.compile(r"(?<![\w.])(\d(?:[ -]?\d){12,18})(?![\w.])")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
# Long random-looking strings: API keys, access codes, tokens, hashes
# A long base64 blob (keys, pickled calibration data): wiped whole
BLOB = re.compile(r"(?<![A-Za-z0-9+/])(?=[A-Za-z0-9+/]*[+/])"
                  r"(?=[A-Za-z0-9+/]*\d)[A-Za-z0-9+/]{60,}={0,2}")
LONG_TOKEN = re.compile(r"(?<![\w.-])[A-Za-z0-9_-]{24,}={0,2}(?![\w.-])")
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
    if len(groups) > (7 if t.startswith("+") else 5) or all(len(g) == 1 for g in groups) or \
            sum(len(g) <= 1 for g in groups) > 1:
        return False            # a grid of numbers
    if t.startswith("+") and len(groups) == 2 and len(groups[0]) <= 3:
        return True             # a country code, the rest in one piece
    if any(len(g) > 8 for g in groups):
        return False
    if t.startswith(("+", "(")):
        return True
    if t.startswith("0"):
        return groups[0] != "0"     # ("0 1000 2000 300": a row of numbers)
    if not re.search(r"[().-]", t):
        # Only spaces between: "555 123 4567", not "123 456 789"
        return [len(g) for g in groups[-3:]] == [3, 3, 4] and \
            len(groups) <= 4
    return len(groups) >= 3


def _shuffled(s: str) -> bool:
    """Capital and small letters in no order words have (a key can be
    without a digit)."""
    if s.islower() or s.isupper() or "_" in s or "-" in s:
        return False
    turns = sum(a.isupper() != b.isupper() for a, b in zip(s, s[1:]))
    return turns >= .42 * len(s)


def _token_like(s: str) -> bool:
    """Mixed letters and digits, not a word or a path: random."""
    core = s.strip("=")
    if len(core) < 24:
        return False
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", core):
        return False            # a git commit or a checksum: not private
    letters = sum(c.isalpha() for c in core)
    digits = sum(c.isdigit() for c in core)
    if letters < 3 or digits < 3 and not _shuffled(core):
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


def _host_word(host: str, keep: Iterable[str] = ()) -> str:
    """A host name as it may be shown: a public site's, this machine's own
    and a printer image's usual ones; else <host>."""
    h = host.rstrip(".").lower()
    if h.startswith("*"):
        # ("*.name.net", "*.lan": every machine of it)
        first, dot, rest = host.partition(".")
        if not rest or rest.lower() in _HOME_ENDS or _public(rest.lower()):
            return host
        return "*" + dot + "<host>"
    if not h or h[0] in "<{%$[(" or h.isdigit() or IPV4.fullmatch(h) or \
            _public(h):
        return host
    first = h[:-6] if h.endswith(".local") else h
    if "." not in first and (first in KEEP_DOTLESS or first in keep):
        return host
    return "<host>"


# In an address's path, what comes after one of these can be a login
# ("/admin/<password>/snap.jpg", as some cameras have it)
_LOGIN_PLACES = frozenset(("admin", "user", "username", "root"))


def _random(s: str) -> bool:
    """A key by its looks, from 12 characters on: small letters, capitals
    and digits, or letters in no order words have."""
    return _token_like(s) or 12 <= len(s) and s.isalnum() and (
        _shuffled(s) or s.lower() != s and s.upper() != s
        and any(c.isdigit() for c in s))


@functools.lru_cache(maxsize=4096)
def _words_only(text: str, digits: int = 3) -> bool:
    """Whether there is nothing in a part of an address but the words
    addresses are made of, and numbers too short to be a key."""
    if len(text) > 80 or not _PART_CHARS.fullmatch(text):
        return False
    words = _PART_WORD.findall(_PART_CODES.sub(" ", text))
    if sum(w.isdigit() for w in words) > 2:
        return False
    for w in words:
        low = w.lower()
        if w.isdigit():
            if len(w) > digits:
                return False
        elif len(low) < 2 and len(text) > 1:
            return False        # (a letter only by itself: "/s/", not "vH2")
        elif low not in PATH_WORDS and not any(
                low[:i] in PATH_WORDS and low[i:] in PATH_WORDS
                for i in range(3, len(low) - 2)):
            return False        # ("mjpegstream": two of them)
    return True


@functools.lru_cache(maxsize=4096)
def _path_part(raw: str) -> str:
    """One part of an address's path, as it may be shown."""
    if len(raw) < 2 or not any(c.isalnum() for c in raw) or \
            _PLACEHOLDER.fullmatch(raw):
        return raw
    body = raw[:_PART_TAIL.search(raw).start()]
    if _PLACEHOLDER.fullmatch(body):
        return raw
    text = urllib.parse.unquote(body)
    if _words_only(text):
        return raw
    named = _PART_NAMED.fullmatch(text)
    if named and (_words_only(named.group(1)) or _kind(named.group(1))):
        # ("/user=x&password=y": a camera's login, in its path)
        return raw if _words_only(named.group(3)) and not _secret_name(
            named.group(1)) else named.group(1) + "=" + REMOVED
    m = _PART_FILE.search(text)
    if m and not _random(text[:m.start()]):
        return raw
    m = m or _PART_KIND.search(text)
    if m and _PLACEHOLDER.fullmatch(text[:m.start()]):
        return raw
    return REMOVED + (m.group(0) if m else "") + raw[len(body):]


def _own_path(path: str) -> str:
    """The path of an address that may be somebody's own: the words
    addresses are made of stay, the rest could be a key."""
    # (a line break, as JSON writes it, ends it)
    m = re.search(r"\\[nrt]", path)
    path, after = (path[:m.start()], path[m.start():]) if m else (path, "")
    m = API_PATH.search(path)
    api = ""
    if m:
        path, api = path[:m.start()], path[m.start():]
        if not api.startswith("/server/files"):
            api = "/".join(x if re.fullmatch(r"[a-z_]{2,24}", x) and
                           not api.startswith("/access/") else _path_part(x)
                           for x in api.split("/"))
    parts = path.split("/")
    for i, x in enumerate(parts):
        before = parts[i - 1].lower() if i else ""
        if not i or not x:
            continue
        if (before in _LOGIN_PLACES or _secret_name(before)) and \
                x != "index.html" and not _PLACEHOLDER.fullmatch(x):
            parts[i] = REMOVED
        else:
            parts[i] = _path_part(x)
    return "/".join(parts) + api + after


def _path(rest: str, host: str = "") -> str:
    """What follows an address's host: its path and what is after its ?
    or #. `host`: "" when it isn't known."""
    m = re.search(r"[?#&]", rest)
    path, query = (rest[:m.start()], rest[m.start():]) if m else (rest, "")
    name = host.rstrip(".").lower()
    if name == "ntfy.sh" or name.endswith(".ntfy.sh") and \
            not _PAGES_HOST.match(name):
        # An ntfy.sh topic is the only lock on it: https://ntfy.sh/<topic>
        path = _NTFY_TOPIC.sub("/" + REMOVED, path)
    if name != "localhost" and _public(name) and (
            _PAGES_HOST.match(name) or _PAGES_PATH.match(path)
            or not any(name == h or name.endswith("." + h)
                       for h in CLOUD_HOSTS)):
        # A page for everybody
        path = "/".join(REMOVED if _token_like(x) else x
                        for x in path.split("/"))
        return path + (REST_PIECE.sub(_public_piece, query) if query else "")
    path = _own_path(path)
    m = API_PATH.search(path)
    if query and not (m and not path.startswith(
            ("/access/", "/server/database"), m.start())):
        if query[0] == "&":
            query = "?" + query[1:]
        query = REST_PIECE.sub(_rest_piece, query)
    return path + query


_NTFY_TOPIC = re.compile(r"(?i)^/(?!docs(?![\w-])|static/|v1/|"
                         r"app(?![\w-]))[^/]+")
# What a link that is only for whoever has it is signed with
_SIGNED = re.compile(r"(?i)sig|key|credential|token|uid|auth|secret")


def _public_piece(p: "re.Match[str]") -> str:
    mark, name, eq, value = p.groups()
    return mark + name + eq + REMOVED if value and (
        _SIGNED.search(name) or _random(value)) else p.group(0)


def _url(rest: str, keep: Iterable[str] = ()) -> str:
    """What follows an address's "://": its login, its host's name, the
    values after its ? or #, and what is or could be a key in its path,
    removed."""
    login = ""
    if "@" in rest:
        m = _LOGIN.match(rest)
        # (host:port and an @ only after the ?: not a login. A password
        # may itself hold @, / or #: up to the last @)
        if m and not (_PORT_FIRST.match(rest)
                      and "@" not in re.split(r"[?#]", rest, maxsplit=1)[0]):
            login, rest = REMOVED + "@", rest[m.end():]
    elif re.match(r"[^/:@?#\[<{]*:\d*[^\d/?#,.;:)\]}{%$<\\|`*]", rest):
        # "user:pass" and no @: cut short, or a quote in the password
        return REMOVED
    # ("*.name.net": any machine of it)
    lead = re.match(r"(?:\*[\w-]{0,60}\.)?", rest).end()
    m = _AUTHORITY.match(rest, lead)
    host, port = rest[:lead] + m.group(1), m.group(2) or ""
    rest = rest[m.end():]
    return login + _host_word(host, keep) + port + _path(rest, host)


def _rest_piece(p: "re.Match[str]") -> str:
    mark, name, eq, value = p.groups()
    known = _words_only(urllib.parse.unquote(name))
    if not eq:
        # (a place in a page, or an option: "?enableSrtp")
        return p.group(0) if known or mark == "#" and all(
            map(_words_only, name.split("/"))) else mark + REMOVED
    if value and not _PLACEHOLDER.fullmatch(value) and not (
            _kind(name) == "user" and _no_ones(value)) and (
            _secret_name(name) or not _words_only(
                urllib.parse.unquote_plus(value),
                4 if name.lower() in KEEP_QUERY else 3)):
        value = REMOVED
    return mark + (name if known or _kind(name) or len(name) < 3
                   or not _random(name) and len(name) < 25
                   and not any(c.isdigit() for c in name)
                   else REMOVED) + eq + value


def _bare_addresses(text: str, keep: Iterable[str]) -> str:
    """The addresses with no "://" before them ("ntfy.sh/<topic>",
    "<ip>:7441/<key>"), as _url() shows them."""
    out: List[str] = []
    pos = 0
    for hint in _BARE_HINT.finditer(text):
        a, low = hint.start(), max(pos, hint.start() - 400)
        if a < pos:
            continue
        while a > low and text[a] != "<" and (
                text[a - 1] in _NAME_CHARS):
            a -= 1
        m = _BARE_ADDRESS.match(text, a)
        if m:
            out += (text[pos:a], _url(m.group(1) + m.group(2), keep))
            pos = m.end()
    return "".join(out) + text[pos:] if out else text


_SLASHES = re.compile(r":\\/\\/[^\s\"'<>]+")


def _addresses(text: str, keep: Iterable[str] = ()) -> str:
    """Every address in the text, as _url() shows it; one of a kind that
    isn't a usual one (a notification service's), only its kind."""
    out: List[str] = []
    pos, i = 0, text.find("://")
    while i >= 0:
        after = i + 3
        m = _SCHEME_END.search(text, max(pos, i - 21), i)
        # (up to the next one: that is looked at by itself)
        j = text.find("://", after)
        end = _URL_BODY.match(text, after, j if j >= 0 else
                              len(text)).end()
        if text[i - 1:i] == "*" and end > after:
            # ("*://name.net": Moonraker's cors_domains)
            out += (text[pos:after], _url(text[after:end], keep))
            pos = end
        elif m and end > after:
            scheme = m.group(0).lower()
            if scheme[0] in "nrt" and text[m.start() - 1:m.start()] == "\\":
                scheme = scheme[1:]     # (a line break, as JSON has it)
            if scheme not in KEEP_SCHEMES and scheme not in NO_HOST_SCHEMES:
                last = re.split(r"[+.-]", scheme)[-1]   # "git+https"
                scheme = last if last in KEEP_SCHEMES else scheme
            if scheme in KEEP_SCHEMES:
                if j == end:
                    n = _SCHEME_END.search(text, max(after, j - 21), j)
                    end = n.start() if n else end
                out += (text[pos:after], _url(text[after:end], keep))
                pos = end
            elif scheme not in NO_HOST_SCHEMES:
                end = _NOT_SPACE.match(text, after).end()
                out += (text[pos:after], REMOVED)
                pos = end
        i = text.find("://", max(end, after))
    return "".join(out) + text[pos:] if out else text


# ---- Shell commands -------------------------------------------------------
# A word of one: quoted parts and all
_SH_WORD = re.compile(r"\s+|(?:[^\s\"'\\]|\\.|\"(?:[^\"\\]|\\.)*\"|"
                      r"'[^'\n]*'|[\"'\\])+")
_SH_AGAIN = frozenset(("|", "||", "&&", ";", "&", "then", "do", "else"))
# Programs that start the one after them
_SH_WRAP = frozenset(("sudo", "env", "nohup", "timeout", "nice", "ionice",
                      "sh", "bash", "ash", "zsh", "exec", "time", "sshpass",
                      "python", "python3", "setsid", "xargs"))
_SH_SAFE = frozenset((
    "start stop restart status enable disable reload on off pull fetch "
    "install update upgrade klipper moonraker klipper_mcu crowsnest mainsail "
    "fluidd KlipperScreen ustreamer reboot poweroff halt get set up down now "
    "publish pub subscribe sub "
    "true false GET POST PUT PATCH DELETE read write wlan0 eth0 service "
    "systemctl journalctl git curl wget -- - \\ [ ] fi done").split())
_SH_REDIRECT = re.compile(r"[0-9&]?[<>]{1,2}(?:&[0-9]|/dev/null)?")
_SH_PATH = re.compile(r"(?:~|\.{1,2})?/[\w./~+@-]*|[\w.-]+\.(?:sh|py)")
_SH_FORM = re.compile(r"([A-Za-z][\w.\[\]-]{0,40}(?:=|:(?=\s|$)))(.*)", re.S)
# Options a password, a login or a token follows (-u name:pass, -P pass)
_SH_LOGIN = re.compile(r"[uUpPa]")


def _shell(command: str, prog: bool = True) -> str:
    """A shell command with what could be private in it removed: a word
    after an option, a bare word, a value. The programs, the options'
    names, files' paths and a few ordinary words stay; which host or
    service an address is for, as in any other text. `prog`: it starts
    with a program (not only arguments)."""
    out: List[str] = []
    login = form = wrapped = inner = False
    for m in _SH_WORD.finditer(command):
        word = m.group(0)
        if word.isspace():
            out.append(word)
            continue
        ends = word.endswith(";") and len(word) > 1 and \
            not word.endswith("\\;")
        if ends:
            word = word[:-1]
        body = word.strip("\"'\\") if word[0] in "\"'\\" else word
        got = REMOVED
        if login and not (word.startswith("-") and wrapped):
            login = False
        elif word in _SH_AGAIN:
            got, prog, wrapped, form = word, True, False, False
        elif inner and " " in body:
            # sh -c "..."
            got = word[:word.index(body)] + _shell(body) + \
                word[word.index(body) + len(body):]
            inner = False
        elif _SH_REDIRECT.fullmatch(word):
            got = word
        elif word.startswith("-") and len(word) > 1 and \
                (prog is False or wrapped):
            got, login, form = _option(word)
            inner = wrapped and word == "-c"
        elif prog:
            env = re.match(r"[A-Za-z_]\w*=", body)
            if env:
                got = env.group(0) + REMOVED
            else:
                if re.fullmatch(r"[\w./~+-]{1,100}|\[", body) and \
                        not _token_like(body):
                    got = word
                name = body.rsplit("/", 1)[-1]
                wrapped = name in _SH_WRAP
                # ("timeout 5 curl": the number, then the program)
                prog = wrapped or bool(re.fullmatch(r"\d+[smh]?", body))
                wrapped = wrapped or prog
                form = False
        elif "://" in body:
            got = _shell_url(body)
        elif body in _SH_SAFE or re.fullmatch(r"\$\{?[A-Z_]+\}?", body):
            got = body
        elif _SH_PATH.fullmatch(body) and not any(
                _token_like(x) for x in body.split("/")):
            got = body
        else:
            f = _SH_FORM.fullmatch(body)
            if f and (form or _secret_name(f.group(1)[:-1])):
                got = f.group(1) + (REMOVED if f.group(2) else "")
                if word[0] in "\"'\\":
                    lead = word[:word.index(body[0])]
                    tail = word[len(word.rstrip("\"'\\")):]
                    got = lead + got + tail
        out.append(got + (";" if ends else ""))
        if ends:
            prog, wrapped, form, login = True, False, False, False
    return "".join(out)


def _option(word: str) -> Tuple[str, bool, bool]:
    """(an option of a command as it may be shown, whether a login or a
    password follows it, whether a name=value or a header does)."""
    if word.startswith("--"):
        m = re.fullmatch(r"(--[A-Za-z][A-Za-z-]{0,30})(=.*)?", word, re.S)
        if not m:
            return REMOVED, False, False
        name = m.group(1)[2:]
        if m.group(2):
            return m.group(1) + "=" + REMOVED, False, False
        return word, bool(_secret_name(name) or "user" in name), True
    m = re.match(r"-[A-Za-z]*?" + _SH_LOGIN.pattern, word)
    if m:
        # ("-ppass", "-suser:pass")
        rest = word[m.end():]
        return m.group(0) + (REMOVED if rest else ""), not rest, False
    if re.fullmatch(r"-[A-Za-z]{1,5}", word):
        return word, False, True
    return word[:2] + REMOVED, False, False


def _shell_url(word: str) -> str:
    """An address in a command: its kind and host; what follows only on
    this machine itself, and only up to its ?"""
    m = re.match(r"([A-Za-z][A-Za-z0-9+.-]{0,20}://)(.*)", word, re.S)
    if not m:
        return REMOVED
    if m.group(1)[:-3].lower() not in KEEP_SCHEMES:
        return m.group(1) + REMOVED
    rest = _url(m.group(2))
    host = _AUTHORITY.match(rest)
    if rest.startswith(("127.0.0.1", "localhost")):
        return m.group(1) + re.sub(r"\?.*", "?" + REMOVED, rest, flags=re.S)
    tail = rest[host.end():]
    return m.group(1) + rest[:host.end()] + (
        "/" + REMOVED if len(tail) > 1 else tail)


_PROGRAMS = ("curl", "wget", "mosquitto_pub", "mosquitto_sub", "sshpass",
             "smbclient", "lftp", "rsync", "apprise", "tailscale", "mysql",
             "gotify", "scp", "ssh", "ntfy", "pushover", "smbmount",
             "mount", "nmcli", "wpa_passphrase", "htpasswd")
_PROGRAMS_SP = tuple(p + x for p in _PROGRAMS for x in " \t")
# A command in the middle of a line, to its end (or the end of the JSON
# text it's in)
_RUN_LINE = re.compile(r"(?<![\w.:-])(" + "|".join(_PROGRAMS) +
                       r")([ \t]+)((?:(?!(?<!\\)\"\s{0,8}[,}\]])[^\n])*)")
_RUN_ARGS = re.compile(r"(?i)(\bPARAMS=)((?:\\*\"(?:[^\"\\\n]|\\+[^\"\n])*"
                       r"(?:\\*\")?)|[^\n]*)")


_NTFY_DOES = re.compile(r"(?:publish|pub|send|trigger|subscribe|sub)[ \t]")


def _run_line(m: "re.Match[str]") -> str:
    name, gap, rest = m.groups()
    # (in a sentence, "ssh is off": no option and no address)
    if not (name in ("nmcli", "wpa_passphrase", "htpasswd")
            or name == "ntfy" and _NTFY_DOES.match(rest)
            or re.search(r"(?:^|[\s\"'])-{1,2}[A-Za-z]|://", rest)):
        return m.group(0)
    shown = _shell(name + " " + rest)
    return name + gap + shown[len(name) + 1:]


def _run_args(m: "re.Match[str]") -> str:
    value = m.group(2)
    lead = re.match(r"\\*\"?", value).group(0)
    tail = lead if lead and value.endswith(lead) and \
        len(value) >= 2 * len(lead) else ""
    inner = value[len(lead):len(value) - len(tail)]
    return m.group(1) + lead + _shell(inner, False) + tail


def _notify(value: str) -> Optional[str]:
    """A notifier's address (a config's "url:"): its service only. None:
    left to the other rules (this machine, a public page)."""
    m = re.match(r"([\"']?)([A-Za-z][A-Za-z0-9+.-]{0,20})://(.*)", value,
                 re.S)
    if not m:
        return None
    scheme, rest = m.group(2).lower(), _url(m.group(3))
    if scheme not in KEEP_SCHEMES:
        return None if scheme in NO_HOST_SCHEMES else \
            f"{m.group(2)}://{REMOVED}"
    host = _AUTHORITY.match(rest)
    name = host.group(1).lower()
    if name in ("127.0.0.1", "localhost") or _public(name) and \
            not name.endswith(_MESSAGING):
        return None
    tail = rest[host.end():]
    return f"{m.group(2)}://{rest[:host.end()]}" + (
        "/" + REMOVED if len(tail) > 1 else tail)


_MESSAGING = ("ntfy.sh", "discord.com", "discordapp.com", "telegram.org",
              "pushover.net", "gotify.net", "brevo.com", "gmail.com",
              "googleapis.com")
_HOSTISH = re.compile(r"[A-Za-z][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*")
_NOT_HOST = frozenset(("auto", "none", "any", "true", "false", "null",
                       "default", "nginx", "all", "unix"))


def _host_value(value: str) -> Optional[str]:
    """The value of "host:", "server:" or "hostname:" when it is a
    machine's own name."""
    v = value.strip()
    m = re.fullmatch(r"([\"']?)(" + _HOSTISH.pattern + r")(:\d{1,5})?\1", v)
    if not m or m.group(2).lower() in _NOT_HOST | GENERIC_USERS or \
            _host_word(m.group(2)) != "<host>":
        return None
    return m.group(1) + "<host>" + (m.group(3) or "") + m.group(1)


def _any_of(words: Iterable[str]) -> str:
    """A pattern for any of these words, by their letters in turn: with a
    hundred words, several times faster than a row of them ("a|b|c")."""
    tree: Dict[str, Any] = {}
    for w in words:
        at = tree
        for ch in w:
            at = at.setdefault(ch, {})
        at[""] = {}

    def of(at: Dict[str, Any]) -> str:
        # (the longer word first: "tokens" before "token")
        ways = [re.escape(ch) + of(at[ch]) for ch in sorted(at) if ch]
        if not ways:
            return ""
        out = ways[0] if len(ways) == 1 else "(?:" + "|".join(ways) + ")"
        return f"(?:{out})?" if "" in at else out
    return of(tree)


# ---- Values whose name says they're private -------------------------------
_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
                        "0123456789_.-")
_RUN = re.compile(r"[A-Za-z0-9_.-]+")
_WORDS = r"(?:" + _any_of(_WORDSET) + r"\d{0,2}(?![a-z0-9])|" + _any_of((
    "serial", "user", "command", "cmd", "url", "hostname", "nodename", "host_name",
    "print_host", "printhost", "host", "server", "broker", "address")) + \
    r"(?=[\\\"' \t]{0,6}[:=]))"
_WORD = re.compile(r"(?<![a-z0-9])" + _WORDS)
# (after a line break as JSON writes it)
_WORD_ESC = re.compile(r"\\[nrt](" + _WORDS + ")")
_JOINED_WORD = re.compile(_any_of(_JOINED) + r"s?\d{0,2}(?![a-z0-9])")
# A secret word starting a camelCase name's later part ("userToken"):
# what is before it is looked at after (a search that starts by looking
# back is several times slower)
_CAMEL = re.compile(_any_of({w.capitalize() for w in _WORDSET
                             if "_" not in w} | {"Id", "Code", "Number",
                                                 "Name"}) +
                    r"s?(?![a-z])")
_SEP = re.compile(r"(\\{0,8}[\"'])?[ \t]*(?:=>|:=|==|[:=](?!//))[ \t]*")
_PAIR = re.compile(r"[\"']\s{0,4},\s{0,4}[\"']([^\"'\n]+)[\"']\s{0,4}[)\]]")
_MARK = re.compile(r"(\\{0,8})([\"'])")
# What Python prints before a quoted text: bytes (b'x'), a tuple ('x',)
_PY_MARK = re.compile(r"(?:\(|[bBuUrR]{1,2})(?=\\{0,8}[\"'])")
_IN_QUOTES = {'"': re.compile(r"(?:[^\"\\\n]|\\.)*"),
              "'": re.compile(r"(?:[^'\\\n]|\\.)*")}
_LINE = re.compile(r"[^\r\n]*")
_ESC_LINE = re.compile(r"(?:(?!\\n)[^\"\n])*")
_LINE_ENDS = re.compile(r"[ \t]{0,20}(\r?\n|(?:\\r)?\\n)")
_BARE = re.compile(r"(?:[^\s\"'&\\]|\\(?!(?:[nrt][\w.-]{0,40}[ ]?[:=]|"
                   r"[\"'])))+")
_BARE_SHORT = re.compile(r"[^\s\"'&\\#,;)\]}]+")
_JSON_WORD = re.compile(r"(?:true|false|null|none)\b", re.I)
_NUMBER = re.compile(r"-?\d[\d.]*")
_SPACE = re.compile(r"\s*")
_BOX_MAX = 20000
_FLAT_LIST = re.compile(r"\[(?:[^\[\]{}\"']|" + _STR + r")*\]")
_BOX_PIECE = re.compile(_STR + r"|[\[\]{}]")
_BOX_VALUE = re.compile(r"(" + _STR + r")(\s{0,8}:)?|"
                        r"(?<![\w.])-?\d[\d.]*(?![\w.])")
_BELOW = re.compile(r"(\r?\n(?:[ \t#;]*\r?\n){0,3}[#;]*[ \t]+)([^\s][^\r\n]*)")
_BELOW_ESC = re.compile(r"((?:\\r)?\\n(?: |\\t)+)((?:(?!\\n)[^\"\s\n])"
                        r"(?:(?!\\n)[^\"\n])*)")
_NAMED = re.compile(r"[\"']?[A-Za-z_][\w.-]*[\"']?[ \t]*(?::(?=[ \t]|$|\\n)|=)")
_SSID_BARE = re.compile(r"(?:(?![ \t]+[\w-]+[=:]|\\n)[^\n,\"'])+")
_SAID_OF = frozenset((
    "invalid valid missing required wrong incorrect correct empty expired "
    "not set unset refused rejected accepted too no none null needed "
    "unknown now still being ok stored used saved reset removed changed "
    "changing disabled enabled denied already only for the a an in").split())
_SAID = re.compile(r"[ \t]+(?:(?:is|was)[ \t]+)?")


def _lead(text: str, a: int) -> Tuple[int, int]:
    """Whether a name at `a` starts its line (but for a # and the like, a
    line number or a time), and how far in it is: 0 no, 1 yes, 2 in a line
    as JSON writes them ("\\n" as two characters)."""
    low = max(0, a - 80)
    n, k = text.rfind("\n", low, a), text.rfind("\\n", low, a)
    start = k + 2 if k > n else n + 1 if n >= 0 else 0 if low == 0 else -1
    if start < 0 or text[start:a].strip(" \t#;/-0123456789:.,"):
        return 0, 0
    return (2 if k > n else 1), a - start


def _next_below(text: str, i: int, how: int, indent: int
                ) -> Optional["re.Match[str]"]:
    """The line after `i` when it's further in than `indent`, so part of
    what's above it."""
    m = (_BELOW if how == 1 else _BELOW_ESC).match(text, i)
    if not m or len(m.group(1).rsplit("\n" if how == 1 else "\\n", 1)[-1]
                    ) <= indent:
        return None
    return m


def _below(text: str, i: int, strong: bool, how: int, indent: int,
           empty: bool = True) -> Tuple[int, List[str]]:
    """The indented lines under a private name: its value too ("password:"
    and the password on the next line). Where they end, and as they may be
    shown. One that is itself a "name: value" is left to be looked at by
    its own name, unless the value is surely a secret. `empty`: nothing
    was on the name's own line; else only a single word is more of it (a
    list, a key over several lines)."""
    out: List[str] = []
    while True:
        m = _next_below(text, i, how, indent)
        if not m or not strong and _NAMED.match(m.group(2)) or \
                not empty and " " in m.group(2).strip():
            return i, out
        out += (m.group(1), REMOVED)
        i = m.end()


def _quoted(text: str, i: int) -> Optional[Tuple[int, int, int]]:
    """A quoted text at i: (where what's in it starts, where that ends,
    where the whole ends); to the end of the line when it isn't closed."""
    m = _MARK.match(text, i)
    if not m:
        return None
    start, mark = m.end(), m.group(0)
    if m.group(1):
        end = text.find(mark, start)
        stop = text.find("\n", start, end if end >= 0 else len(text))
        if end >= 0 and stop < 0:
            return start, end, end + len(mark)
        stop = stop if stop >= 0 else len(text)
        return start, stop, stop
    end = _IN_QUOTES[mark].match(text, start).end()
    if text[end:end + 1] == mark:
        return start, end, end + 1
    end = _LINE.match(text, start).end()
    return start, end, end


def _private_value(text: str, a: int, b: int, kind: str
                   ) -> Optional[Tuple[int, int, str]]:
    """The value of the name at text[a:b]: (where it starts, where it
    ends, what to show instead); None to leave it."""
    if kind == "user":
        found = _private_value(text, a, b, "private") \
            if _SEP.match(text, b) else None
        # (on the same line: "said by the user:" has none)
        return None if found is None or _no_ones(
            text[found[0]:found[1]]) or "\n" in text[b:found[1]] or \
            "\\n" in text[b:found[0]] else found
    if kind == "private" and _ZEROS.match(text, b):
        return None             # (a spool with no tag, not an id)
    strong = kind == "strong"
    m = _SEP.match(text, b)
    if (strong or kind == "ssid") and a and m is None:
        if text[a - 1] == "<" and text[b:b + 1] == ">":
            end = text.find("<", b)     # <password>x</password>
            return (b + 1, end, REMOVED) if end > b + 1 else None
        m = _PAIR.match(text, b) if text[a - 2:a - 1] in ("(", "[") else None
        if m:                           # ("password", "x")
            return m.start(1), m.end(1), REMOVED
    if m is None:
        return _value_with_no_sign(text, a, b, kind)
    i = m.end()
    if m.group(1):
        i = _SPACE.match(text, i).end()     # ("name": on the next line)
    q = _quoted(text, i)
    if q is None:
        # ('password': b'x' took the b for the value, and left the x)
        mark = _PY_MARK.match(text, i)
        q = _quoted(text, mark.end()) if mark else None
    lead, indent = (0, 0) if m.group(1) else _lead(text, a)
    if lead:
        stop = (_LINE if lead == 1 else _ESC_LINE).match(text, i).end()
        value = text[i:stop]
        if kind == "command" and _GCODE_WORD.match(value):
            return None
        if kind == "command":
            under, end = [], stop
            while True:
                n = _next_below(text, end, lead, indent)
                if not n:
                    break
                under.append(n.group(0))
                end = n.end()
            whole = value + "".join(under)
            return (i, end, _shell(whole)) if whole.strip() else None
        if kind == "url":
            if value.strip():
                got = _notify(value.strip())
                return None if got is None else (i, stop, got)
            n = _next_below(text, stop, lead, indent)
            got = _notify(n.group(2)) if n else None
            return None if got is None else (n.start(2), n.end(), got)
        if kind == "host":
            got = _host_value(value)
            n = _BARE_SHORT.match(text, i)
            if got is None and n and (text[n.end():n.end() + 1] in ";,"
                                      or "name" in text[a:b].lower()):
                stop, got = n.end(), _host_value(n.group(0))
            return None if got is None else (i, stop, got)
        if kind == "serial":
            return (i, stop, REMOVED) if _is_serial(value.strip()) else None
        # ("|" and ">": YAML's for "the lines below")
        empty = value.strip() in ("", "|", ">", "|-", ">-")
        end, under = _below(text, stop, strong, lead, indent, empty)
        if empty and not under:
            return None
        return (i, end, (value if empty else REMOVED) + "".join(under))
    if q:
        start, end, after = q
        inner = text[start:end]
        if not inner:
            return None
        got: Optional[str] = REMOVED
        if kind == "command":
            # (OctoPrint's "command": "M0 Insert magnets": G-code)
            got = None if _GCODE_WORD.match(inner) else _shell(inner)
        elif kind == "url":
            got = _notify(inner)
        elif kind == "host":
            got = _host_value(inner)
        elif kind == "serial":
            got = REMOVED if _is_serial(inner) else None
        return None if got is None else (start, end, got)
    if m.group(1):
        if kind in ("command", "url", "host", "serial"):
            return None
        n = _NUMBER.match(text, i)
        if n:
            return i, n.end(), m.group(1) + REMOVED + m.group(1)
        if text[i:i + 1] in ("[", "{"):
            shown = m.group(1) + REMOVED + m.group(1)
            if strong:
                # All of it, whatever is in what
                depth, end = 0, min(len(text), i + _BOX_MAX)
                for n in _BOX_PIECE.finditer(text, i, end):
                    depth += (n.group(0) in "[{") - (n.group(0) in "]}")
                    if not depth:
                        end = n.end()
                        break
                return i, end, _BOX_VALUE.sub(
                    lambda x: x.group(0) if x.group(2)
                    or x.group(1) in ('""', "''") else shown, text[i:end])
            box = _FLAT_LIST.match(text, i, i + 4096)
            return None if not box else (
                i, box.end(), _ANY_STR.sub(lambda _: shown, box.group(0)))
        if _JSON_WORD.match(text, i):
            return None
    if kind in ("command", "url", "serial"):
        return None
    if kind != "host" and not m.group(1):
        # ("...; password:" ends the line: the value is on the next)
        n = _LINE_ENDS.match(text, i)
        if n:
            end, under = _below(text, n.start(1), strong,
                                1 if n.group(1)[-1] == "\n" else 2, 0)
            if under:
                return n.start(1), end, "".join(under)
    if kind == "ssid":
        n = _SSID_BARE.match(text, i)
        return (i, n.end(), REMOVED) if n else None
    if text[a - 1:a] in ("'", '"') and not m.group(1) and a:
        # "token=what is private": all of the quoted text
        end = _IN_QUOTES[text[a - 1]].match(text, i).end()
        if end > i and kind != "host":
            return i, end, REMOVED
    n = (_BARE if strong else _BARE_SHORT).match(text, i)
    if not n:
        return None
    if kind == "host":
        # ("server: x" in a sentence: only what is surely a machine)
        got = _host_value(n.group(0)) if "=" in m.group(0) or \
            text[a - 1:a] in ("'", '"') and a or "." in n.group(0) or \
            "name" in text[a:b].lower() else None
        return None if got is None else (i, n.end(), got)
    return i, n.end(), REMOVED


# An id of zeros only: that there is none, which helps
_ZEROS = re.compile(r"[\"']?[ \t]*[:=][ \t]*[\"']?0{8,}(?![\w-])")
_NO_LOGIN = re.compile(r"(?i)\d{1,3}%?|\d+[.,]\d+%?|_\w{1,30}_user_|no user|none|null|"
                       r"true|false|www-data|nobody|bblp|anonymous|guest|default|"
                       r"(?:params|printer)\..*|[{<].*")


def _no_ones(value: str) -> bool:
    """The value of a "user" that is nobody's login: a printer image's
    own, Moonraker's for "no login", a share of the processor's time."""
    v = value.strip().strip("\"'").strip()
    # ("pi  # the image's own")
    return not v or re.split(r"[\s,;]", v)[0].lower() in GENERIC_USERS or \
        bool(_NO_LOGIN.fullmatch(v))


_GCODE_WORD = re.compile(r"\s*[\"']?[GMT]\d{1,4}(?:\.\d+)?(?![\w/.-])")


def _is_serial(value: str) -> bool:
    """A serial number, not a device's path or name."""
    return bool(re.fullmatch(r"(?=.*\d)[A-Za-z0-9-]{6,64}", value)) and \
        not value.lower().startswith("tty")


def _value_with_no_sign(text: str, a: int, b: int, kind: str
                        ) -> Optional[Tuple[int, int, str]]:
    """The same where no : or = follows the name: "--password x",
    "SSID 'x'", "token x"."""
    m = _SAID.match(text, b)
    if m is None or kind not in ("strong", "private", "ssid"):
        return None
    i = m.end()
    option = text[a] == "-"
    if kind == "private" and not option:
        return None
    q = _quoted(text, i)
    if q:
        return (q[0], q[1], REMOVED) if q[1] > q[0] else None
    if kind == "ssid":
        n = _SSID_BARE.match(text, i)
        return (i, n.end(), REMOVED) if n else None
    n = _BARE.match(text, i)
    if n is None or option and n.group(0).startswith("-"):
        return None
    value = n.group(0)
    if not option and value.strip(".,;:!").lower() in _SAID_OF:
        return None             # ("the token is invalid")
    # (in a sentence, "token expired": only what can't be a word)
    if option or m.group(0).strip() or \
            len(value) >= 6 and any(c.isdigit() for c in value):
        return i, n.end(), REMOVED
    return None


def _named_values(text: str, low: str) -> str:
    """The values whose names say they're private, removed: in JSON, as
    Python prints them, in a config file and in the middle of a line."""
    starts = [m.start() for m in _WORD.finditer(low)]
    more = [m.start() for m in _CAMEL.finditer(text)
            if m.start() and text[m.start() - 1] in _NAME_CHARS]
    if "\\" in low:
        more += [m.start(1) for m in _WORD_ESC.finditer(low)]
    if any(w in low for w in _JOINED):
        more += [m.start() for m in _JOINED_WORD.finditer(low)]
    if more:
        starts = sorted({*starts, *more})
    out: List[str] = []
    pos = done = 0
    for s in starts:
        if s < done or s < pos:
            continue
        a = s
        while a > done and text[a - 1] in _NAME_CHARS:
            a -= 1
        if a and text[a - 1] == "\\" and text[a] in "nrt" and a < s:
            a += 1
        b = _RUN.match(text, s).end()
        done = b
        kind = _kind(text[a:b]) if b - a <= 200 else ""
        if not kind:
            continue
        got = _private_value(text, a, b, kind)
        if got is not None:
            out += (text[pos:got[0]], got[2])
            pos = got[1]
    return "".join(out) + text[pos:] if out else text


# The same where the name is two words ("Access code: 12345678"), and a
# serial number ("SN 01S00C...", "serial number 5044...")
_SECOND = re.compile(r"[ -](?:key|code|token|id|name|password|secret)"
                     r"(?![a-z0-9])")
_FIRST = re.compile(
    r"(?<![a-z])(?:api|access|private|secret|auth|user|chat|pairing|bot|"
    r"login|app|device|security|one-time|network|wi-?fi)$")
_SAID_VALUE = re.compile(
    r"([\"']?(?:[ \t]*(?:[:=]|\bis\b|\bwas\b)[ \t]*|[ \t]+))"
    r"([^\s\"',;)]+|\"[^\"\n]+\"?|'[^'\n]+'?)")
# A login after its option, whatever program it's for
_OPTION_LOGIN = re.compile(r"((?<!\S)(?:-u|-U|--user|--userpwd|--proxy-user)"
                           r"(?:[ \t]+|=))[^\s:\"']{1,100}:[^\s\"']+")
# A macro's variable set from the console
_SET_VARIABLE = re.compile(r"(?i)(\bVARIABLE=([\w.-]{1,100})[ \t]+VALUE=)"
                           r"(\"[^\"\n]*\"?|'[^'\n]*'?|\S+)")
# What a request asked for, in a web server's log or in a program's own
# (urllib3: 'https://ntfy.sh:443 "POST /<topic> HTTP/1.1" 200')
_REQUEST = re.compile(r"((?:://([^/\s:\"'?#]{1,200})(?::\d{1,5})?/?[ \t]{1,4}"
                      r"[\"']?)?\b(?:GET|POST|PUT|HEAD|PATCH|DELETE|OPTIONS|"
                      r"DESCRIBE|SETUP|PLAY)[ \t]{1,4})(/[^\s\"']+)")
# An address without its host: "Max retries exceeded with url: /<topic>"
_ONLY_PATH = re.compile(r"(?i)((?<![a-z])(?:ur[li]|(?:camera|stream|"
                        r"snapshot)_?path)\\?[\"']?[ \t]*[:=][ \t]*"
                        r"\\?[\"']?)(/[^\s\"']+)")
_SERIAL_SAID = re.compile(
    r"((?i:(?<![a-z])serial[ _-]?(?:number|num|no\.?|#))|(?<![\w/])S/?N\b)"
    r"([\"']?[ \t]*[:=#]?[ \t]*[\"']?)(?=[A-Za-z-]*\d)([A-Za-z0-9-]{5,64})")
# G-code that gives a board the Wi-Fi's name and password, or a password
_WIFI_GCODE = re.compile(r"(?<![A-Za-z0-9])(M(?:58[789]|551))[ \t]+"
                         r"(?:(?!\\n)[^\n])+")
# "User steve logged in" (Moonraker's log)
_USER_DID = re.compile(r"((?<![A-Za-z])[Uu]ser (['\"]?))([^\s'\"]{2,64})"
                       r"(?=\2 (?:successfully )?(?i:logged|created|deleted|"
                       r"registered|authenticated|unauthorized)\b)")


@functools.lru_cache(maxsize=1)
def _said_other(language: str) -> Tuple[Tuple[str, Any], ...]:
    from . import i18n
    out = []
    for code in {i18n.ENGLISH, language}:
        said = str(i18n.t("srv.host.other.named", code, address="\x01",
                          name="\x02"))
        at, _, after = said.partition("\x02")
        at = at.lstrip("\x01")      # (nothing to start from there)
        if len(at) > 10:
            words = re.escape(at).replace(re.escape("\x01"), r"\S{1,200}?")
            out.append((at.split("\x01")[0], re.compile(
                "(" + words + r")([A-Za-z0-9-]{6,64})" +
                (re.escape(after) or r"(?![\w-]| \w)"))))
    return tuple(out)


def _other_printer() -> Tuple[Tuple[str, Any], ...]:
    """Another printer's serial number, in the sentence that says that it
    answers at a printer's address (standalone/identity.py). By the
    sentence: once the right printer is back, nothing here knows that
    number any more, and the log and the history still have it."""
    try:
        from . import i18n
        return _said_other(i18n.language())
    except Exception:
        return ()


# Wi-Fi named in a sentence: "wifi connection 'x'"
_WIFI_SAID = re.compile(r"(?i)((?<![a-z])(?:wi-?fi|hotspot|access[ -]point)\)?"
                        r"(?:[ \t:]+\w{1,20}){0,3}?[ \t:]+)([\"'])([^\"'\n]{1,64})\2")


def _two_words(text: str) -> str:
    out: List[str] = []
    pos = 0
    low = text.replace("\u0130", "I").lower()
    for m in _SECOND.finditer(low):
        if m.start() < pos or not _FIRST.search(
                low, max(0, m.start() - 9), m.start()):
            continue
        v = _SAID_VALUE.match(text, m.end())
        if v and (v.group(1).strip(" \t\"'")
                  or any(c.isdigit() for c in v.group(2))):
            out += (text[pos:v.start(2)], REMOVED)
            pos = v.end()
    return "".join(out) + text[pos:] if out else text


# ---- What an address or a login is hidden in ------------------------------
_PERCENT = re.compile(r"%[0-9A-Fa-f]{2}")
_PERCENT_RUN = re.compile(r"(?<![A-Za-z0-9._~+%-])[A-Za-z0-9._~+%-]+")


def _percent(m: "re.Match[str]", keep: Iterable[str]) -> str:
    """Text as an address holds it ("http%3A%2F%2F..."): read, scrubbed,
    and written back when something in it was private."""
    raw = text = m.group(0)
    if not _PERCENT.search(raw):
        return raw
    for _ in range(3):
        read = urllib.parse.unquote(text)
        if read == text:
            break
        text = read
    if _PLAIN.fullmatch(text):
        return raw
    shown = _scrub_short(text, keep) if len(text) <= 200 else \
        _scrub_part(text, keep)
    return raw if shown == text else \
        urllib.parse.quote(shown, safe="<>")


# A quoted text with something escaped in it: JSON in a log line, or a
# text as Python prints it
# (the closing one isn't required: then nothing is tried twice)
_ESC_JSON = re.compile(r'(?<!\\)"[^"\\\n]*(?:\\.[^"\\\n]*)*"?')
_ESC_PY = re.compile(r"(?<!\\)'[^'\\\n]*(?:\\.[^'\\\n]*)*'?")


def _escaped(m: "re.Match[str]", keep: Iterable[str]) -> str:
    """...read, scrubbed as the text it is, and written back."""
    raw = m.group(0)
    if "\\" not in raw or raw[-1] != raw[0]:
        return raw
    try:
        text = json.loads(raw if raw[0] == '"' else '"' + raw[1:-1].replace(
            "\\'", "'").replace('"', '\\"') + '"')
    except ValueError:
        return raw
    if _PLAIN.fullmatch(text):
        return raw
    shown = _scrub_short(text, keep) if len(text) <= 200 else \
        _scrub_part(text, keep)
    if shown == text:
        return raw
    out = json.dumps(shown, ensure_ascii=raw.isascii())
    return out if raw[0] == '"' else "'" + out[1:-1].replace(
        '\\"', '"').replace("'", "\\'") + "'"


def _padded(m: "re.Match[str]") -> str:
    raw = m.group(0)
    if len(raw) % 4:
        return raw
    try:
        said = base64.b64decode(raw).decode("utf-8")
    except ValueError:
        return raw
    return REMOVED if ":" in said and said.isprintable() else raw


def _hex12(m: "re.Match[str]") -> str:
    s = m.group(0).replace(".", "")
    return "<id>" if not s.isdigit() and not s.isalpha() else m.group(0)


def _phone_end(m: "re.Match[str]") -> int:
    """Where the number in a row of digits ends: at a digit with nothing
    after it that says it's part of something else."""
    text, i, low = m.string, m.end(), m.start() + 7
    while i > low and not (text[i - 1].isdigit()
                           and not _PHONE_END.match(text, i)):
        i -= 1
    return i if i > low else 0


def _phone(m: "re.Match[str]") -> str:
    """A phone number in any script's digits, with long dashes or
    direction marks in it."""
    end = _phone_end(m)
    t = "".join(str(unicodedata.digit(c)) if c.isdigit() else
                "-" if unicodedata.category(c) == "Pd" or c == "\u2212"
                else "" if unicodedata.category(c) == "Cf"
                else " " if c.isspace() else c
                for c in m.string[m.start():end or m.start()])
    shown = _phones(t) if end else t
    return m.group(0) if shown == t else shown + m.string[end:m.end()]


def _ascii_phone(m: "re.Match[str]") -> str:
    s = m.group(0)
    if s.isdigit() and s[0] != "0":
        return s                # (most of them: a time, a size, a count)
    if "-" not in s and "(" not in s and s[0] != "+" and " 0" not in s and \
            (s[0] != "0" or s[1] in " .") and \
            (s.count(" ") < 2 or " " not in s.strip()) and s.count(".") < 2:
        return s                # (...or a decimal, with nothing beside it)
    end = _phone_end(m)
    return _phones(m.string[m.start():end]) + m.string[end:m.end()] \
        if end else s


def _phones(row: str) -> str:
    """A row of digits: a phone number, or one with other numbers beside
    it ("014-1234567 12")."""
    if looks_like_phone(row):
        return "<phone>"
    if " " not in row or not ("-" in row or "(" in row or "+" in row
                              or _BARE_PHONE.search(row)):
        return row
    words, out, i = row.split(" "), [], 0
    while i < len(words):
        # (more than one word only after a + or a bracket: "0300 0100
        # 0001 0001" is a printer's error)
        for j in range(min(len(words), i + 7) if words[i][:1] in ("+", "(")
                       else i + 1, i, -1):
            if looks_like_phone(" ".join(words[i:j])):
                out.append("<phone>")
                i = j
                break
        else:
            out.append(words[i])
            i += 1
    return " ".join(out)


def _ip(m: "re.Match[str]") -> str:
    ip = m.group(0)
    # (Pushraker's own version can look like one: 0.4.4.1. So can a
    # slicer's: "OrcaSlicer 2.3.1.10")
    if ip in ("127.0.0.1", "0.0.0.0", _OWN_VERSION):
        return ip
    if not _PRIVATE_IP.match(ip) and _VERSIONED.search(
            m.string, max(0, m.start() - 40), m.start()):
        return ip               # a firmware's version, by its name
    return "<ip>"


# A rule is only run on a part of the text that could hold a match: most
# of a log has no "@", no "://" and no secret names, so most rules skip it
# (several times faster on large logs)
_PART = 64 * 1024
# Four hex pairs in a row (a MAC has six): not a time ("12:34:56")
_HEXPAIR = re.compile(r"[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-]"
                      r"[0-9a-fA-F]{2}")
_COLON_TOKEN = re.compile(r":[A-Za-z0-9_-]{30}")
_DOT_TOKEN = re.compile(r"\.[A-Za-z0-9_-]{5,40}\.[A-Za-z0-9_-]{20}")
_UUID_PART = re.compile(r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-")
_CISCO_PART = re.compile(r"\.[0-9a-fA-F]{4}\.[0-9a-fA-F]{4}(?!\w)")
_SLASH_DIGITS = re.compile(r"/\d{6,8}(?![\w/.-])")
# A run of base64 characters long enough to be a blob
_B64RUN = re.compile(r"[A-Za-z0-9+/]{60,}={0,2}")
# Three colons with hex between them (a time has two)
_IP6ISH = re.compile(r":[0-9a-fA-F]{1,4}:[0-9a-fA-F]{1,4}:[0-9a-fA-F]")


def _cut(text: str, low: int, top: int) -> int:
    """Where to cut a piece that has no line end: after something whole
    in JSON (a name must stay with its value), a comma, or a space."""
    for mark, n in (("},", 2), ("],", 2), ('",', 2), (",", 1), (" ", 1)):
        j = text.rfind(mark, low, top)
        if j >= 0:
            return j + n
    return top


def _parts(text: str) -> List[str]:
    """The text in pieces of about _PART characters, cut at line ends (one
    with no indented line after it, if it can: that can be the value of
    the name above it). Never longer than twice that: a file that is one
    long line (a .json written without line breaks) is cut after a comma,
    else at a space, else where it is, so that no rule ever runs on
    megabytes at once (one such run can't be interrupted, and Moonraker
    waits for it)."""
    out, i, n = [], 0, len(text)
    while i < n:
        top = i + 2 * _PART
        j = first = text.find("\n", min(n, i + _PART), top)
        while 0 <= j < n - 1 and text[j + 1] in " \t\r\n":
            j = text.find("\n", j + 1, top)
        j = first if j < 0 else j
        if j >= 0:
            j += 1
        else:
            j = _cut(text, i + _PART, top) if top < n else n
        out.append(text[i:j])
        i = j
    return out


def pieces(f: Any, size: int) -> Iterator[List[Any]]:
    """The lines of an open file (text or bytes) in groups of about
    `size`, never cut before an indented line (_parts)."""
    held: List[Any] = []
    while True:
        lines = held + f.readlines(size)
        held = []
        if not lines:
            return
        for _ in range(1000):
            line = f.readline()
            if not line:
                break
            if line[:1] in (" ", "\t", b" ", b"\t"):
                lines.append(line)
            else:
                held = [line]
                break
        yield lines


def _scrub_part(text: str, keep: Iterable[str] = ()) -> str:
    low = text.lower()
    if len(low) != len(text):
        # (one letter, a Turkish I, is two in small letters)
        low = text.replace("\u0130", "I").lower()
    if "\\" in text:
        text = _ESC_JSON.sub(lambda m: _escaped(m, keep), text)
        text = _ESC_PY.sub(lambda m: _escaped(m, keep), text)
        low = text.replace("\u0130", "I").lower()
    if ":\\/\\/" in text:
        # (JSON that writes a / as \/, not in a quoted text)
        text = _SLASHES.sub(lambda m: m.group(0).replace("\\/", "/"), text)
    url = "://" in text
    if "ssid" in low:
        text = _without(text, _plan(tuple(_ssids(text))))
    if "tel:" in low or "wa.me/" in low or "sms:" in low or \
            "callto:" in low or "whatsapp:" in low:
        text = SAID_PHONE.sub(r"\1<phone>", text)
    if "/webhooks/" in low:
        text = DISCORD_HOOK.sub(r"\1" + REMOVED, text)
    if "/webhook" in low:
        text = HOOK_PATH.sub(r"\1" + REMOVED, text)
    if "telegram:" in low:
        # (Moonraker's own notifier, by Apprise: the chat)
        text = TELEGRAM_CHAT.sub(r"\1" + REMOVED, text)
    if url:
        if "ntfy notification to" in low:
            # Apprise's own line, with the topic after one's own server
            text = NTFY_SENT.sub(r"\1" + REMOVED, text)
        text = _addresses(text, keep)
    if " /" in text:
        text = _REQUEST.sub(lambda m: m.group(1) + _asked(
            m, m.group(3), m.group(2) or ""), text)
    if "/" in text and ("url" in low or "uri" in low or "path" in low):
        text = _ONLY_PATH.sub(lambda m: m.group(1) + _asked(
            m, m.group(2)), text)
    if "authorization" in low or "api-key" in low or "cookie" in low:
        text = AUTH_HEADER.sub(_auth_header, text)
    if any(x in low for x in ("bearer ", "basic ", "token ", "bearer\t",
                              "basic\t", "token\t")):
        text = BEARER.sub(lambda m: (m.group(1) or m.group(3)) +
                          (m.group(2) or m.group(4)) + REMOVED, text)
    if "PRIVATE KEY" in text:
        text = PRIVATE_KEY.sub(REMOVED, text)
    if "eyJ" in text:
        text = JWT.sub(REMOVED, text)
    if any(p in text for p in PREFIXES):
        text = PREFIXED.sub(REMOVED, text)
    if "+" in text or "/" in text:
        text = _B64RUN.sub(lambda m: "<blob>" if (
            "+" in m.group(0) or "/" in m.group(0)) and any(
            c.isdigit() for c in m.group(0)) else m.group(0), text)
    # (a quick look for a part of it first: one that starts with a fixed
    # character is found several times faster)
    if _COLON_TOKEN.search(text):
        text = TELEGRAM_TOKEN.sub(REMOVED, text)
    if _DOT_TOKEN.search(text):
        text = DOTTED.sub(lambda m: REMOVED if re.search(
            r"\d", m.group(0)) and re.search(r"[A-Z]", m.group(0))
            else m.group(0), text)
    if _PAD_END.search(text):
        text = PADDED.sub(_padded, text)
    low = text.replace("\u0130", "I").lower()
    text = _named_values(text, low)
    if any(p in text for p in _PROGRAMS_SP):
        text = _RUN_LINE.sub(_run_line, text)
    if "params=" in low:
        text = _RUN_ARGS.sub(_run_args, text)
    if _SECOND.search(low):
        text = _two_words(text)
    if " -u" in low or "--user" in low or "--proxy-user" in low:
        text = _OPTION_LOGIN.sub(r"\1" + REMOVED, text)
    if "variable=" in low and "value=" in low:
        text = _SET_VARIABLE.sub(lambda m: m.group(1) + REMOVED
                                 if _secret_name(m.group(2))
                                 else m.group(0), text)
    if "M58" in text or "M551" in text:
        text = _WIFI_GCODE.sub(r"\1 " + REMOVED, text)
    if "user " in low:
        text = _USER_DID.sub(lambda m: m.group(0) if _no_ones(m.group(3))
                             else m.group(1) + REMOVED, text)
    for words, said in _other_printer():
        if words in text:
            text = said.sub(lambda m: m.group(1) + REMOVED if _is_serial(
                m.group(2)) else m.group(0), text)
    if "serial" in low or "SN" in text or "S/N" in text:
        text = _SERIAL_SAID.sub(r"\1\2" + REMOVED, text)
    if "wifi" in low or "wi-fi" in low or "hotspot" in low or \
            "access point" in low:
        text = _WIFI_SAID.sub(r"\1\2" + REMOVED + r"\2", text)
    if "%" in text and _PERCENT.search(text):
        text = _PERCENT_RUN.sub(lambda m: _percent(m, keep), text)
    if ":" in text and ("@" in text or "!" in text or "#" in text
                        or "$" in text):
        text = MATRIX_ID.sub(_matrix, text)
    if "@" in text:
        text = EMAIL.sub("<email>", text)
    if ".net" in low or ".org" in low or ".me" in low or ".arpa" in low:
        text = OWN_NAME.sub("<host>", text)
    if any(x in low for x in _LAN_ENDS):
        text = LAN_NAME.sub(_lan_name, text)
    if _UUID_PART.search(text):
        text = UUID.sub("<uuid>", text)
    if "/dev/serial/" in text:
        text = SERIAL_PATH.sub(r"\1<id>", text)
    if "usb-" in low:
        text = USB_ID.sub(r"\1<id>", text)
    if _HEXPAIR.search(text):
        text = MAC.sub("<mac>", text)
        text = HEX_ID.sub("<id>", text)
    if "::" in text or _IP6ISH.search(text):
        text = IPV6_DIGITS.sub("<ip>", IPV6.sub("<ip>", text))
    if "." in text:
        if "192.168." in text:
            text = LAN_IPV4.sub("<ip>", text)
        text = IPV4.sub(_ip, text)
        if _CISCO_PART.search(text):
            text = CISCO_MAC.sub(_hex12, text)
        if _DASHED_FOUR.search(text):
            text = ISP_NAME.sub(_isp_name, text)
    if "192-168" in text or "192_168" in text or "ip-" in low or \
            "ip_" in low:
        text = DASHED_IP.sub("<ip>", text)
    if "*" in text and "." in text:
        text = _ANY_HOST.sub(_any_host, text)
    if "/" in text:
        text = _bare_addresses(text, keep)
    if "/home/" in low or "users" in low or "/media/" in low:
        text = HOME_USER.sub(_home, text)
    text = IBAN.sub("<iban>", text)
    text = CARD.sub(lambda m: "<card>" if looks_like_card(m.group(1))
                    else m.group(0), text)
    if text.isascii():
        text = PHONE.sub(_ascii_phone, text)
    else:
        text = WIDE_PHONE.sub(_phone, text)
    if _SLASH_DIGITS.search(text):
        text = SLASH_PHONE.sub("<phone>", text)
    text = HEX12.sub(_hex12, text)
    text = LONG_TOKEN.sub(lambda m: REMOVED if _token_like(m.group(0))
                          else m.group(0), text)
    return text


def _asked(m: "re.Match[str]", path: str, host: str = "") -> str:
    """What a request asked for, with no address before it that says of
    which host: of ntfy's when the line names it."""
    start = max(m.string.rfind("\n", 0, m.start()) + 1, m.start() - 300)
    if not host and "ntfy" in m.string[start:m.start()].lower():
        host = "ntfy.sh"
    return _path(path, host)


_LINE_START = re.compile(r"(?:^|\n)[ \t]{0,40}#*$")


def _matrix(m: "re.Match[str]") -> str:
    said, text, at = m.group(0), m.string, m.start()
    name, _, server = said[1:].partition(":")
    if server in ("example.com", "example.org"):
        return said             # (a help text's: "#printer:example.com")
    if said[0] != "@" and server[0].isdigit() and IPV4.match(server):
        return said             # (a value and an address: "$host:10.0.0.1")
    if said[0] == "$" and not any(c.isdigit() for c in name):
        return said             # (an event's id has digits)
    if said[0] == "#" and "\n" in text and \
            re.fullmatch(r"#*[A-Za-z_][A-Za-z0-9_]*", name) and \
            _LINE_START.search(text, max(0, at - 41), at):
        return said             # (a line of a config taken out with a #)
    return REMOVED


def _auth_header(m: "re.Match[str]") -> str:
    # (a name at the end of it stays: its value is on the next line)
    last = re.search(r"(?<![\w.-])([\w.-]{1,60})[ \t]{0,8}[:=][ \t]*$",
                     m.group(0)[len(m.group(1)):][-80:])
    return m.group(1) + REMOVED + (
        "; " + last.group(0) if last and _secret_name(last.group(1)) else "")


def _isp_name(m: "re.Match[str]") -> str:
    end = m.group(0).rsplit(".", 1)[-1].lower()
    return m.group(0) if end in _FILE_ENDS or not end.isalpha() \
        else "<host>"


def _any_host(m: "re.Match[str]") -> str:
    end = m.group(2).rsplit(".", 1)[-1].lower()
    # ("*services.TYPES" in a traceback's code: no address)
    return m.group(0) if end in _FILE_ENDS or m.group(1) != "." and \
        not _END.fullmatch(end) else _host_word(m.group(0))


def _lan_name(m: "re.Match[str]") -> str:
    first = m.group(0).split(".", 1)[0].lower()
    return m.group(0) if first in _NOT_LAN or first in KEEP_DOTLESS \
        else "<host>"


def _home(m: "re.Match[str]") -> str:
    user = m.group(2).lower()
    if user in GENERIC_USERS or "media" in m.group(1).lower() and \
            _DRIVE.match(user):
        return m.group(0)
    return m.group(1) + "<user>"


# A value with nothing in it that any pattern looks for: letters, spaces,
# _ and - only, and short (no address, number, path or token fits)
_PLAIN = re.compile(r"[A-Za-z _-]{0,24}|[A-Za-z0-9 _-]{0,7}")
_NAME = re.compile(r"[A-Za-z0-9_.-]+")
_FEW_WORDS = re.compile(r"(?i)user |ntfy ")
REC_MARK = " REC "
REC_MIN = 400


@functools.lru_cache(maxsize=16384)
def _scrub_short(text: str, keep: Any) -> str:
    """A short text from the recording, scrubbed once: the same names
    and values come by in every line."""
    return _scrub_part(text, keep)


def _scrub_str(v: str, keep: Iterable[str], plan: Any = ()) -> str:
    if plan:
        v = _without(v, plan)
    if _PLAIN.fullmatch(v):
        # (said in so few words: "pw hunter", "SSID Lane")
        return v if " " not in v or not (
            _WORD.search(v.lower()) or _FEW_WORDS.match(v)) else \
            _scrub_short(v, keep)
    return _scrub_short(v, keep) if len(v) <= 200 else \
        _scrub_plain(v, keep)


def _all_gone(v: Any) -> Any:
    """Every text and number in a value whose name says it's a secret
    (what is empty, on or off stays: it says that nothing is set)."""
    if isinstance(v, dict):
        return {str(k): _all_gone(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_all_gone(x) for x in v]
    return v if v is None or isinstance(v, bool) or v == "" else REMOVED


def _is_words(x: Any) -> bool:
    return isinstance(x, (list, tuple)) and bool(x) and \
        all(isinstance(y, str) for y in x)


def _shell_words(words: Any) -> str:
    """A command given as a list of its words."""
    return _shell(" ".join(json.dumps(w) if re.search(r"\s", w) else w
                           for w in words))


_PATH_NAME = re.compile(r"(?i)(?:^|[^a-z])ur[li]$|[a-z]Ur[li]$|"
                        r"(?:camera|stream|snapshot)_?path$")


def _named(name: str, x: Any, keep: Iterable[str], plan: Any) -> Any:
    """A value by its name."""
    kind = _kind(name) if _NAME.fullmatch(name) else ""
    if isinstance(x, (bytes, bytearray)):
        # (as text: under "topic" it was written out as b'...', whole)
        x = bytes(x).decode("utf-8", "replace")
    if isinstance(x, (str, int, float)) and not isinstance(x, bool):
        if kind == "user" and isinstance(x, str) and not _no_ones(x):
            return REMOVED
        if kind == "private" and isinstance(x, str) and \
                re.fullmatch(r"0{8,}", x):
            return x
        if kind in ("strong", "private", "ssid"):
            return REMOVED if x != "" else x
        if isinstance(x, str) and x:
            got = None
            if kind == "command":
                got = None if _GCODE_WORD.match(x) else _shell(x)
            elif kind == "url":
                got = _notify(x)
            elif kind == "host":
                got = _host_value(x)
            elif kind == "serial" and _is_serial(x):
                got = REMOVED
            elif x[0] == "/" and _PATH_NAME.search(name):
                got = _path(x)  # (a camera's address without its host)
            elif _VERSION_NAME.search(name) and _VERSION.fullmatch(x) \
                    and not _PRIVATE_IP.match(x):
                return x
            return _scrub_str(x if got is None else got, keep, plan)
        return x
    if kind == "strong" or isinstance(x, dict) and name.lower() in (
            "auth", "session", "login"):
        return _all_gone(x)
    if kind == "command" and _is_words(x):
        return [_shell_words(x)]
    if kind in ("private", "ssid") and isinstance(x, (list, tuple)):
        return [REMOVED if isinstance(y, str) and y or
                isinstance(y, int) and abs(y) >= 10000
                else _scrub_value(y, keep, plan) for y in x]
    return _scrub_value(x, keep, plan)


def _scrub_value(v: Any, keep: Iterable[str], plan: Any = ()) -> Any:
    """A value read from JSON, scrubbed: texts as any text is, a value
    under a private name removed, numbers left (no pattern is meant for
    them; read as text, a long count could look like a phone number).
    `plan`: exact strings to remove (_plan)."""
    if isinstance(v, str):
        return _scrub_str(v, keep, plan)
    if isinstance(v, dict):
        out: Dict[str, Any] = {}
        # ({"name": "password", "value": "x"})
        said = next((v[n] for n in ("name", "key", "id", "field", "variable",
                               "option", "label")
                     if isinstance(v.get(n), str)), "") \
            if "value" in v else ""
        for k, x in v.items():
            name = k = str(k)
            if plan or not _PLAIN.fullmatch(k):
                k = _scrub_str(k, keep, plan)
                # (two names scrubbed to the same text: both kept)
                n = 1
                while k in out:
                    n += 1
                    k = f"{k.split(' #')[0]} #{n}"
            if name == "value" and said and _NAME.fullmatch(said) and \
                    _secret_name(said):
                out[k] = _all_gone(x)
            else:
                out[k] = _named(name, x, keep, plan)
        return out
    if isinstance(v, (list, tuple)):
        if len(v) == 2 and isinstance(v[0], str) and \
                isinstance(v[1], str) and _NAME.fullmatch(v[0]) and \
                _kind(v[0]) == "strong":
            return [v[0], REMOVED if v[1] else v[1]]    # (a header)
        if _is_words(v) and v[0].rsplit("/", 1)[-1] in _PROGRAMS:
            return [_shell_words(v)]
        return [_scrub_value(x, keep, plan) for x in v]
    if v is None or isinstance(v, (bool, int, float)):
        return v
    return _scrub_str(str(v), keep, plan)


def scrub_data(value: Any, literals: Iterable[str] = ()) -> Any:
    """A structure (dicts, lists, texts, numbers: what is about to be
    written as JSON) with everything private out of it. Before it's
    written, never after: the text of JSON hides what the patterns look
    for (a line break is a backslash and an n)."""
    return _scrub_value(value, frozenset(), _plan(tuple(literals)))


def scrub_name(name: str, literals: Iterable[str] = (),
               used: Optional[Set[str]] = None) -> str:
    """The name (and folders) of a file going into the download, scrubbed
    as what's in the file is. `used`: the names already there; one that
    comes out the same gets a number."""
    out = []
    for piece in re.split(r"[/\\]", str(name)):
        if piece in ("", ".", ".."):
            continue
        stem, ext = os.path.splitext(piece)
        if not re.fullmatch(r"\.[A-Za-z0-9]{1,12}", ext):
            stem, ext = piece, ""
        # (whole first: "steve@example.net")
        got = scrub_text(scrub_text(stem, literals) + ext, literals)
        # (< and > can't be in a file's name on Windows)
        got = re.sub(r"[<>:\"|?*\x00-\x1f]", "_", got.replace(
            "<", "(").replace(">", ")"))
        out.append(got)
    shown = first = "/".join(out) or "file"
    if used is not None:
        n = 1
        while shown.lower() in used:
            n += 1
            stem, ext = os.path.splitext(first)
            shown = f"{stem} ({n}){ext}"
        used.add(shown.lower())
    return shown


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
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, list):
        return None
    return _scrub_part(line[:j], keep) + json.dumps(
        _scrub_value(data, keep))


class Word(str):
    """A string to remove that is somebody's word (a Wi-Fi network's or a
    computer's name), so a short one only where it stands by itself."""


class MatrixServer(str):
    """":" and a Matrix server's name: what is removed is every account,
    room, alias and event of that server (@name:server). By its name in
    the settings: one with no dot in it ("synapse") looks like a pin
    ("!toolhead:PB3") or anything else."""


@functools.lru_cache(maxsize=64)
def _plan(literals: Tuple[str, ...]) -> Tuple[Tuple[str, Any], ...]:
    """The exact strings to remove, the longest first, each also as JSON
    and as an address write it; and the pattern for one that is only
    removed as a whole word."""
    found: Dict[str, bool] = {}
    ids: List[Tuple[str, Any]] = []
    for x in literals:
        s = str(x or "")
        if isinstance(x, MatrixServer):
            # (also as an address has it: "/rooms/%21id%3Aserver/send")
            for colon in (":", "%3A"):
                ids.append((colon + s[1:], re.compile(
                    r"(?<![\w.])(?:[@!#$]|%2[134]|%40)"
                    r"[^\s:@!#$%\"'<>,;()\[\]{}\\]{1,255}" + colon +
                    re.escape(s[1:]) + r"(?::\d{1,5})?(?![\w-]|\.\w)")))
            continue
        if len(s) < 3 or s == REMOVED:
            continue
        whole = isinstance(x, Word) and len(s) < 9
        for form in {s, json.dumps(s)[1:-1],
                     json.dumps(s, ensure_ascii=False)[1:-1],
                     urllib.parse.quote(s), urllib.parse.quote(s, safe=""),
                     # (a server's name as Apprise logs it)
                     s.lower() if "." in s else s}:
            found[form] = found.get(form, True) and whole
    # (the ids first: their server's name can be one of the others)
    return (*ids, *((s, re.compile(r"(?:(?<!\w)|(?<=\\[nrt]))" +
                                   re.escape(s) + r"(?!\w)")
                     if found[s] else None)
                    for s in sorted(found, key=len, reverse=True)))


def _whole_address(m: "re.Match[str]", plan: Any) -> str:
    """An e-mail address that one of the strings to remove is a part of
    goes as a whole: with only that part out, the rest no longer read as
    an address and stayed (the name before the @, or the server after
    it). Not a login in an address (x://user:password@host): that one is
    taken out as what it is."""
    found = m.group(0)
    if not any(s in found for s, _whole in plan):
        return found
    before = m.string[max(0, m.start() - 300):m.start()]
    if re.search(r"://[^\s/\"'<>]*$", before):
        return found
    return "<email>"


def _without(text: str, plan: Any) -> str:
    if plan and "@" in text:
        text = EMAIL.sub(lambda m: _whole_address(m, plan), text)
    for s, whole in plan:
        if s in text:
            text = whole.sub(REMOVED, text) if whole else \
                text.replace(s, REMOVED)
    return text


# A Wi-Fi network's name a log gives once ("SSID 'x'"): removed wherever
# else it is in the same text
_SSID_SAID = re.compile(r"(?i)(?<![a-z])E?SSID\b\\*[\"']?[ \t]*[:=]?[ \t]*"
                        r"(?:\\*\"([^\"\\\n]{3,32})\\*\"|'([^'\\\n]{3,32})')")


def _ssids(text: str) -> List[str]:
    return sorted({Word(x) for m in _SSID_SAID.finditer(text)
                   for x in [m.group(1) or m.group(2)] if is_name(x)})


def scrub_text(text: str, literals: Iterable[str] = (),
               progress: Optional[Callable[[int], None]] = None) -> str:
    """Everything that looks private out of a piece of text. `progress`:
    called with how many characters are done, as it goes."""
    if not text:
        return text
    if "remote_host" in text:
        literals = [*literals, *(x for x in _REMOTE.findall(text)
                                 if not IPV4.fullmatch(x))]
    if "SSID" in text or "ssid" in text:
        literals = [*literals, *_ssids(text)]
    text = _without(text, _plan(tuple(literals)))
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


# Words that are on every other line of a printer's files: as the name of
# someone's Wi-Fi or computer they say nothing, and removing them
# everywhere would leave little to read
ORDINARY = frozenset((
    "print printer printers printing prints 3dprint home homing house wifi "
    "wi-fi wlan network internet router modem office guest work workshop "
    "garage lab room shop bed fan fans heat heater hotend nozzle extruder "
    "tool toolhead probe mesh move speed layer layers file files job jobs "
    "gcode macro macros config start started stop stopped pause paused "
    "resume cancel cancelled complete completed ready standby idle error "
    "errors warning info debug state status stats time date day light "
    "lights led camera cam cams server client host hosts name names user "
    "users root test default local localhost linux python system service "
    "voron ender prusa bambu anycubic sovol creality qidi elegoo flsun "
    "snapmaker flashforge artillery ratrig ratos mainsailos fluiddpi "
    "klipper klippy moonraker mainsail fluidd octoprint octopi octopus "
    "manta raspberry raspberrypi raspi orangepi armbian debian ubuntu "
    "robot maker filament spool temperature temp target position value "
    "true false none null auto public private free open black white red "
    "green blue yellow orange pink purple pla petg abs asa tpu nylon "
    "message title body text page update updates version object objects "
    "center left right front back top bottom small medium large "
    "network1 wifi1 wifi2 u1").split())
# (G-code's own words, and a bare number of a few digits)
_LIKE_GCODE = re.compile(r"(?i)[a-z]\d{1,4}|\d{1,5}")


def is_name(x: object, least: int = 3) -> bool:
    """Whether a text is somebody's own word, to remove wherever it is."""
    s = str(x or "").strip()
    return len(s) >= least and not s.startswith("<") and \
        s.lower() not in ORDINARY | COMMON | GENERIC_USERS | KEEP_DOTLESS \
        and not _LIKE_GCODE.fullmatch(s)


def literals_from(state: object) -> List[str]:
    """Strings to remove wherever they appear, found in the printer's
    answers: Wi-Fi names, the machine's host name, and passwords, tokens
    and boards' ids that are there under their names. Not the first word
    of a Klipper object ("print_stats", "gcode_macro x"): the files are
    made of those."""
    found: Dict[str, str] = {}
    objects: Set[str] = set()

    def walk(v: object) -> None:
        if isinstance(v, dict):
            # (who started a job: Moonraker's login)
            who = v.get("user") if "job_id" in v or "filename" in v else ""
            if isinstance(who, str) and not _no_ones(who) and is_name(who):
                found.setdefault(who, Word(who))
            for k, x in v.items():
                key = str(k).lower()
                if isinstance(x, str) and x[:1] in "'\"" and \
                        len(x) > 2 and x[-1] == x[0]:
                    # (a macro's variable: its quotes aren't the secret's)
                    x = x[1:-1]
                if key == "objects" and isinstance(x, list):
                    for o in x:
                        first = str(o).split(" ")[0].lower()
                        objects.update((first, *first.split("_")))
                if isinstance(x, str):
                    if key in ("ssid", "wifi_ssid", "hostname",
                               "host_name", "essid"):
                        if is_name(x):
                            found.setdefault(x, Word(x))
                    elif _kind(str(k)) == "strong" or key in (
                            "canbus_uuid", "serial_number", "mac_address"):
                        if is_name(x, 9 if x.isalpha() else 6) and \
                                not (x.isdigit() and len(x) < 8):
                            found[x] = x
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(state)
    return sorted((x for x in found.values() if x.lower() not in objects),
                  key=len, reverse=True)


# Words of the files themselves: a topic of this name is no secret, and
# removing it everywhere would leave little to read
COMMON = frozenset((
    "pushraker", "notification", "notifications", "moonraker", "3dprinter",
    "3d-printer", "3d_printer", "my-printer", "my_printer", "myprinter",
    "snapmaker-u1", "snapmaker_u1", "creality-hi", "creality_hi"))


# Words of the services' own addresses and settings, not of anybody's
# account: "notify" or "general" removed everywhere would leave little
URL_WORDS = frozenset((
    "api hook hooks webhook webhooks notify notifier services send push "
    "channel channels rooms topic topics alert alerts messages general "
    "random markdown html plain split truncate upstream token tokens "
    "format overflow verify archives hooks mobile_app notifications "
    "https http mailto mailtos").split())
# What an Apprise address is told with ?name=value that is a way of
# sending, not whom to or where
URL_OPTIONS = frozenset((
    "format overflow verify mode method priority image emojis rto cto "
    "store tz tag type sound markdown batch footer tts wait sticky "
    "urgency category secure qos version session retain template "
    "vibration ttl expire retry status include_image preview silent "
    "wrap fields ping discovery cache click").split())
_PIECES = re.compile(r"[/@:#,;+&=?!$\s]+")
_LETTERS = re.compile(r"[^\W\d_]+(?:[_.-][^\W\d_]+)*")
_ADDRESS = re.compile(r"(?i)[a-z][a-z0-9+.-]*://(.+)", re.S)


def _own_piece(x: str) -> Optional[str]:
    """A piece of an address or of a channel's name, as it is removed
    (None: not at all): a name in letters as somebody's word, so a short
    one only where it stands by itself; anything else from 6 characters
    on; never a word every address or log has."""
    x = x.strip().strip(".")
    low = x.lower()
    if low in ORDINARY or low in COMMON or low in GENERIC_USERS or \
            low in KEEP_DOTLESS or low in URL_WORDS or \
            IPV4.fullmatch(x) or _public(low):
        return None
    if x.isdigit():
        return x if len(x) >= 8 else None
    if _LETTERS.fullmatch(x) and "." not in x:
        return Word(x) if len(x) >= 5 else None
    return x if len(x) >= 6 else None


def address_pieces(address: str) -> List[str]:
    """What an address names besides itself: its server, its login, each
    part of its path and each value it is given. A log line names them
    one at a time ("...sending Gotify notification to <server>")."""
    m = _ADDRESS.match(address.strip())
    if not m:
        return []
    out: List[str] = []
    body, _, query = m.group(1).partition("?")
    # The login whole: a password's own punctuation would cut it into
    # pieces too short to go
    login = body.partition("/")[0].rpartition("@")[0]
    if not login and not _PORT_FIRST.match(body):
        login = body.rpartition("@")[0]     # (a / in the password)
    for part in login.split(":", 1):
        got = _own_piece(urllib.parse.unquote(part))
        if got:
            out.append(got)
    path = urllib.parse.unquote(body.partition("/")[2].strip("/"))
    if "/" in path and len(path) >= 6:
        out.append(path)
    values = [body]
    for pair in query.split("&"):
        key, _, value = pair.partition("=")
        if value and key.lower() not in URL_OPTIONS:
            value = urllib.parse.unquote_plus(value)
            values.append(value)
            if len(value) >= 6 and _own_piece(value) and \
                    not _LETTERS.fullmatch(value):
                out.append(value)
    for value in values:
        for piece in _PIECES.split(value):
            got = _own_piece(urllib.parse.unquote(piece))
            if got:
                out.append(got)
    return out


def channel_pieces(channel: str) -> List[str]:
    """A channel as its service names it, which isn't always as it was
    typed: without the # or @ before it, without Home Assistant's
    "notify.", a Matrix room's server, the id in a link to a message."""
    out: List[str] = []
    for x in re.split(r"[,\s]+", channel):
        if "://" in x:
            out += address_pieces(x)
            continue
        bare = x.lstrip("#@!+")
        if bare.lower().startswith("notify."):
            bare = bare[7:]
        name, _, server = bare.partition(":")
        for piece in (name, server) if "." in server else (bare,):
            got = _own_piece(piece) if piece != x else None
            if got:
                out.append(got)
    return out


def _matrix_servers(settings: Dict[str, Any]) -> List[str]:
    """The Matrix servers the settings name: a destination's, and the ones
    its rooms are on."""
    out: Set[str] = set()

    def rooms(x: object) -> None:
        for room in re.findall(r"[!#][^\s,/?:]+:([\w.-]+)",
                               urllib.parse.unquote(str(x or ""))):
            out.add(room)
    for d in settings.get("destinations") or []:
        # (0.5.0b3's "Other": any address of Apprise's, here Matrix's)
        other = re.match(r"(?i)matrixs?://(.+)", str(d.get("secret") or ""),
                         re.S)
        if d.get("type") != "matrix" and not other:
            continue
        for x in (d.get("service_channel"), other and other.group(1),
                  (settings.get("dest_channels") or {}).get(d.get("id")),
                  (settings.get("system_channels") or {}).get(d.get("id"))):
            rooms(x)
        m = re.match(r"(?i)[a-z]+://(?:[^/]*@)?([\w.-]+)", str(
            d.get("secret" if other else "service_server") or ""))
        if m:
            out.add(m.group(1))
    return [MatrixServer(":" + x) for x in sorted(out) if len(x) > 1
            and x.lower() not in ("example.com", "example.org")]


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

    def pieces(got: List[str]) -> None:
        for x in got:
            # (one that is also there in full is removed in full)
            if x not in found:
                found.add(x)
    s = settings if isinstance(settings, dict) else {}
    if "." in str(s.get("remote_host") or ""):
        add(s.get("remote_host"))
    host(s.get("printer_url"))
    for key in ("dest_channels", "system_channels"):
        for v in (s.get(key) or {}).values():
            add(v)
            pieces(channel_pieces(str(v or "")))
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
                    "service_channel", "service_mention"):
            add(d.get(key))
        # ("role:<number>")
        add(str(d.get("discord_mention") or "").rpartition(":")[2])
        for key in ("username", "email_username", "pushover_device",
                    "service_user"):
            add(d.get(key), 5)
        pieces(channel_pieces(str(d.get("service_channel") or "")))
        # (SMS: a second key can be among a provider's own fields)
        for x in str(d.get("service_extra") or "").split(";"):
            whole = x.partition("=")[2].strip().strip('"')
            for word in re.split(r"[,\s]+", whole):
                if word.lower() != "false":     # (every "false" would go)
                    add(word, 5)
            if len(whole) >= 5 and " " in whole:
                found.add(whole)
        host(d.get("service_balance"))
        pieces(address_pieces(str(d.get("service_balance") or "")))
        if "." in str(d.get("email_host") or ""):
            add(d.get("email_host"))
        for key in ("secret", "email_password", "webhook_url"):
            add(d.get(key), 6)
            # (0.5.0b3's "Other": an address of Apprise's, whole in it)
            pieces(address_pieces(str(d.get(key) or "")))
            whole = str(d.get(key) or "").strip()
            if len(whole) >= 6 and re.search(r"[,\s]", whole):
                # (one with spaces, as Google writes its app passwords, or
                # with commas: its parts are too short to go on their own)
                found.add(whole)
    # (the Obico plugin's, kept with the plugins)
    from . import obico
    found.update(obico.private())
    return _matrix_servers(s) + sorted(found, key=len, reverse=True)
