#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A made-up secret in every place one can be, each a different one, then
a diagnostics file made by every connector's own gathering code: a secret
that is still in it is named by where it was put and by the file it is in.

- Every setting that holds a text, of every type of destination and of
  Pushraker itself, taken from the settings' own defaults: a new one is
  in this test by itself. One that is no secret goes in OPEN below.
- Every form of address (ADDRESSES), with keys from 4 characters on.
- What the printers' own programs answer with.

  python3 tests/test_planted.py
"""

import asyncio
import collections
import importlib
import io
import json
import os
import sys
import tempfile
import time
import types
import urllib.parse
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_privacy as P  # noqa: E402  (its fake printer and its secrets)
from pushraker import scrub as S, settings as st  # noqa: E402

for _name in ("elegoo", "anycubic", "marlin", "prusa"):
    _pkg = types.ModuleType("privacy_" + _name)
    _pkg.__path__ = [os.path.join(HERE, "..", "harnesses", _name)]
    sys.modules["privacy_" + _name] = _pkg

check = P.check


class Planted:
    """Secrets, each with the place it was put in."""

    def __init__(self, seed=7):
        self.maker = P.Maker(seed)
        self.where = {}

    def word(self, place, n=10):
        w = self.maker.some("bcdfghjklmnpqrstvwxz", n)
        self.where[w] = place
        return w

    def key(self, place, n):
        """A key of n characters: small letters, capitals and digits."""
        m = self.maker
        k = (m.some("ghjkqvwxz", 1) + m.some("BCDFGHJK", 1) + m.some("2345678", 1)
             + m.some("ghjkqvwxzBCDFGHJK2345678", n - 3))
        self.where[k] = place
        return k

    def left(self, data):
        """"<place> in <file>: ...around it...", for each still there."""
        out = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                text = z.read(name).decode("utf-8", "replace")
                for w, place in self.where.items():
                    for what, file in ((text, name), (name, "a file's name")):
                        i = what.find(w)
                        if i >= 0:
                            out.append(f"{place} in {file}: ..." + what[
                                max(0, i - 60):i + len(w) + 20].replace(
                                    "\n", " ") + "...")
        return out

    def check(self, name, data):
        got = self.left(data)
        check(f"{name}: none of {len(self.where)} planted secrets",
              not got, f"{len(got)} left:\n        "
              + "\n        ".join(got[:25]))


# ---- Pushraker's own settings ---------------------------------------------
# How a value of a setting looks, where any word isn't one
LOOKS = {
    "server": "https://{}.example.net", "service_server":
    "https://{}.example.net", "gotify_server": "https://{}.example.net:8443",
    "email_host": "mail.{}.example.net", "email_from": "{}@example.net",
    "email_to": "{}@example.net", "telegram_chat": "@{}",
    "service_channel": "#{}", "webhook_url": "https://hooks.example.net/in/{}",
    "printer_url": "http://{}.example.net/", "remote_host": "u1.{}.ts.net",
    "live_camera": "rtsps://10.0.0.1:7441/{}"}
# Settings that hold a text and no secret, or that only Pushraker writes
OPEN = {"camera": "which of the printer's webcams, by its name",
        "browser_timezone": "a time zone", "time_left": "a way of writing it",
        "update_ignore": "versions", "mute_codes": "a printer's error codes",
        "cost_currency": "a currency, letters or a sign (check_cost)",
        "cost_per_kg": "prices by material", "cost_watts": "a number",
        "cost_kwh": "a number",
        "lookup_failed": "written by Pushraker: why a look-up failed",
        "disk_limit": "a number or a percentage: nothing else is kept",
        "secret_for": "written by Pushraker: the service a secret is for",
        "email_password_for": "written by Pushraker: the same for an email's",
        "service_format": "json or form",
        "service_parts": "1 to 5",
        "service_check_certificate": "false, or nothing",
        **{k: "a word from an SMS provider's public instructions"
           for k in st.services.SMS_FIELDS if k not in (
               "service_format", "service_parts", "service_check_certificate")}}


def planted_settings(p):
    s = st.defaults("Voron")

    def value(key, place):
        return LOOKS.get(key, "{}").format(p.word(place))
    for key, v in list(s.items()):
        if v == "" and key not in OPEN:
            s[key] = value(key, f"setting {key}")
    for i, kind in enumerate(st.DEST_TYPES):
        d = st.new_destination(kind, f"d{i}", f"N{i}")
        for key, v in st.DEST_DEFAULTS.items():
            if v == "" and key not in OPEN:
                d[key] = value(key, f"{kind} destination's {key}")
        s["destinations"].append(d)
        for key in ("dest_channels", "system_channels"):
            s.setdefault(key, {})[f"d{i}"] = p.word(f"{kind}: {key}")
    s["destinations"].append(dict(
        st.new_destination("custom", "dx", "Other"), secret="mqtts://"
        + p.word("Other's user") + ":" + p.word("Other's password") + "@"
        + p.word("Other's server") + ".example.net/" + p.word("Other's path")
        + "/x?to=" + p.word("Other's value")))
    s["plugin_links"] = {"ace": "http://10.0.0.3/" + p.key(
        "a plugin's link", 8) + "/a?p=" + p.word("a plugin link's value")}
    s["hooks"] = [{"name": "ha", "key": p.word("an incoming webhook's key", 40)}]
    s["buttons"]["custom"] = [{"id": "c1", "name": "Bed", "url": "http://"
                               + p.word("a button's server") + ".example.net/"
                               + p.key("a button's path", 6) + "?pw="
                               + p.word("a button's value")}]
    s["templates"] = {"complete": {"topic": p.word("a template's topic")}}
    s["custom"] = [{"id": "c9", "name": "n", "title": "t", "topic": p.word(
        "a custom notification's topic"), "contents": "see http://" + p.word(
            "an address in a notification") + ".example.net/ password: "
        + p.word("a password in a notification")}]
    return s


def test_settings():
    """In pushraker.json, and each in a log with nothing that says what it
    is."""
    p = Planted()
    s = planted_settings(p)
    said = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str) and any(w in v for w in p.where) and \
                " " not in v:
            said.extend((v, urllib.parse.quote(v), json.dumps({"m": v})))
    walk({k: s[k] for k in ("destinations", "dest_channels", "remote_host",
                            "system_channels", "printer_url", "templates")})
    log = "".join(f"2026-12-26 10:00:00,1 seen {x} there\n" for x in said)
    p.check("Pushraker's settings, in its own file and in a log",
            P.klipper_zip({}, {"logs/moonraker.log": log},
                          {"settings": st.backup(s, "1", "")["settings"]},
                          S.settings_literals(s)))


# ---- Keys in addresses ----------------------------------------------------
# ({k}: the key.) Shapes: UniFi Protect's cameras, go2rtc, cameras with a
# login in the path, and services whose address is all it takes to use them
ADDRESSES = (
    "rtsps://192.168.1.1:7441/{k}?enableSrtp", "rtspx://192.168.1.1:7441/{k}",
    "rtsp://10.0.0.5:8554/{k}", "http://10.0.0.5/live/{k}/snap.jpg",
    "http://10.0.0.5/{k}.jpg", "http://10.0.0.5/snap-{k}.jpg",
    "http://10.0.0.5/access/{k}/snap.jpg", "http://10.0.0.5/{k}/server/info",
    "http://10.0.0.5/user=x&password={k}&channel=1",
    "http://10.0.0.5/snap;s={k}", "http://cam.local/live/{k}",
    "http://[2001:db8::17]:8080/{k}", "http://10.0.0.5/snap?{k}",
    "http://10.0.0.5/snap?stream={k}", "http://10.0.0.5/snap?a=1&b={k}",
    "http://10.0.0.5/snap#{k}", "http://10.0.0.5/snap#/a/{k}",
    "ws://10.0.0.5/ws/{k}", "mqtt://10.0.0.5/home/{k}/printer",
    "tcp://10.0.0.5:1/{k}", "smb://nas.lan/{k}/x", "newkind://{k}/x",
    "https://hooks.zapier.com/hooks/catch/1/{k}/",
    "https://hooks.slack.com/services/T1/B1/{k}",
    "https://hook.eu1.make.com/{k}", "https://hc-ping.com/{k}",
    "https://maker.ifttt.com/trigger/x/with/key/{k}",
    "https://api.day.app/{k}/hi", "https://up.example.net/api/push/{k}?msg=OK",
    "https://n8n.example.net/webhook-test/{k}",
    "https://ha.example.net/api/webhook/{k}", "https://ntfy.sh/{k}",
    "https://ntfy.sh/{k}/json", "https://ntfy.example.net/{k}",
    "https://discord.com/api/webhooks/1/{k}",
    "https://api.telegram.org/file/bot{k}/photos/file_1.jpg",
    "https://app.obico.io/printers/share_token/{k}/",
    "https://chat.googleapis.com/v1/spaces/{k}/messages",
    "https://script.google.com/macros/s/{k}/exec",
    "https://cdn.bambulab.com/x/{k}?at=1", "https://api.github.com/x?sig={k}",
    # with no "://" of its own
    "https:\\/\\/hooks.zapier.com\\/hooks\\/catch\\/1\\/{k}",
    "u=https%3A%2F%2Fhooks.zapier.com%2Fhooks%2Fcatch%2F1%2F{k}",
    "ntfy.sh/{k}", "hooks.zapier.com/hooks/catch/1/{k}",
    "192.168.1.1:7441/{k}", "ntfy publish {k} hi",
    "host='ntfy.sh', port=443): Max retries exceeded with url: /{k} (Caused",
    'https://hooks.zapier.com:443 "POST /hooks/catch/1/{k}/ HTTP/1.1" 200',
    '10.0.0.7 - - "GET /live/{k}/x.jpg HTTP/1.1" 200',
    # a name as the key: whose server it is
    "*://print.{k}.net", "*.{k}.net", "http://*.{k}.lan",
    "c-203-0-113-7.{k}.example.net")
SIZES = (4, 6, 8, 16, 32)


def addresses(p):
    return [form.format(k=p.key(f"a key of {n} in {form}", n))
            for form in ADDRESSES for n in SIZES]


def test_addresses():
    """In every file a Klipper printer's diagnostics have."""
    p = Planted()
    lines = addresses(p)
    webcams = [{"name": f"cam{i}", "stream_url": a, "snapshot_url": a}
               for i, a in enumerate(lines)]
    conf = "".join(f"[webcam c{i}]\nstream_url: {a}\n[power p{i}]\ntype: http\n"
                   f"on_url: {a}\n# was {a}\n" for i, a in enumerate(lines))
    log = "".join(f"2026-12-26 10:00:00,1 source {a}\n" for a in lines)
    p.check("keys in addresses, Klipper", P.klipper_zip(
        {"/server/webcams/list": {"webcams": webcams},
         "/server/config": {"config": {f"power p{i}": {"on_url": a} for i, a
                                       in enumerate(lines)}},
         "/server/gcode_store": {"gcode_store": [
             {"message": f"// {a}", "type": "response"} for a in lines]},
         "/server/history": {"jobs": [{"filename": "a.gcode",
                                       "metadata": {"notes": lines}}]},
         "/server/files/metadata": {"notes": "\n".join(lines)},
         "/machine/update": RuntimeError("; ".join(lines))},
        {"config/moonraker.conf": conf, "config/go2rtc.yaml": "streams:\n"
         + "".join(f"  c{i}: {a}\n" for i, a in enumerate(lines)),
         "config/app.json": json.dumps({"cams": webcams}),
         "logs/crowsnest.log": log, "logs/a.log": json.dumps(webcams) + "\n",
         "gcodes/a.gcode": P.GCODE + "".join(f"; {a}\n" for a in lines)},
        {"mmu": lines}))


def test_addresses_kept():
    """What a developer needs of an address stays: its kind, its port, the
    camera's or the service's own path, how large a picture it asks for."""
    for text in """rtsp://127.0.0.1:554/h264Preview_01_main
rtsp://127.0.0.1:554/Streaming/Channels/101
rtsp://127.0.0.1/cam/realmonitor?channel=1&subtype=0
http://127.0.0.1/cgi-bin/api.cgi?cmd=Snap&channel=0
http://127.0.0.1/axis-media/media.amp
rtsp://127.0.0.1:8554/live.sdp
rtsp://127.0.0.1/videoMain
rtsps://127.0.0.1:322/streaming/live/1
http://127.0.0.1/webcam2/?action=snapshot
http://127.0.0.1/mjpegstream
http://127.0.0.1:1984/api/stream.mjpeg?src=camera1
http://127.0.0.1:8080/shot.jpg
http://127.0.0.1/webcam/webrtc
http://127.0.0.1/stream?resolution=1280x720&fps=15
ffmpeg:rtsp://127.0.0.1/stream1#video=h264
http://127.0.0.1/relay/0?turn=off
http://127.0.0.1:7125/server/files/gcodes/Benchy%20v2.gcode
http://127.0.0.1:7125/server/history/list?limit=50
http://{host}:{port}/webcam/{name}.jpg
https://github.com/Klipper3d/klipper/blob/master/docs/Config_Reference.md#L12
https://gitlab.com/someone/klipper-plugin.git
https://wiki.bambulab.com/en/x1/troubleshooting/hmscode/0300_0100_0001_0001
https://docs.ntfy.sh/config/#ios-instant-notifications
https://api.pushover.net/1/messages.json
SOURCE_CODE_URL:github.com/MarlinFirmware/Marlin PROTOCOL_VERSION:1.0
"GET /webcam/?action=stream HTTP/1.1" 200
stream_url: /webcam/?action=stream
{printer.toolhead.max_accel/2} {params.X/params.Y} a.b/c
[include macros/*.cfg] *.gcode *.tar.gz (*services.TYPES, x)
cors_domains: *.local *.lan *://my.mainsail.xyz *://app.fluidd.xyz
allowed: http://*.local https://*.lan http://localhost:*
file-1-2-3-4.tar.gz HMS_0300-0100-0001-0001 2026-12-26
array 1:2:3:4:5:6:7:8""".split("\n"):
        out = S.scrub_text(text)
        check(f"stays: {text}", out == text, out)
    for text, shown in (
            ("rtsps://192.168.1.1:7441/9yuC0tBmLyxXVbgS?enableSrtp",
             "rtsps://<ip>:7441/<removed>?enableSrtp"),
            ("http://10.0.0.5/live/xK3f/snap.jpg",
             "http://<ip>/live/<removed>/snap.jpg"),
            ("http://10.0.0.5/xK3f.mjpg", "http://<ip>/<removed>.mjpg"),
            ("https://hooks.zapier.com/hooks/catch/1234567/abc12de/",
             "https://<host>/hooks/catch/<removed>/<removed>/")):
        out = S.scrub_text(text)
        check(f"what is left of {text}", out == shown, out)


# ---- What the printers' own programs say ----------------------------------
def test_klipper_logins():
    """Moonraker's login name, the names in moonraker.conf, G-code that
    gives a board its Wi-Fi."""
    p = Planted()
    who = p.word("who started a print (Moonraker's login)")
    conf = ("[authorization]\ncors_domains:\n    *.local\n    *://mainsail."
            + p.word("a server in cors_domains") + ".net\n[power lamp]\n"
            "type: loxonev1\nuser: " + p.word("a user: in [power]")
            + "\n[ldap]\nldap_host: ldap." + p.word("ldap_host") + ".example\n"
            "base_dn: DC=" + p.word("base_dn") + "\nbind_dn: CN="
            + p.word("bind_dn") + "\n[bot]\nallowed_users: "
            + p.word("allowed_users") + "\n")
    log = (f"2026-12-26 10:00:00,1 [authorization.py] - User {who} Logged In\n"
           "2026-12-26 10:00:00,2 User " + p.word("a login in the log")
           + " logged out\n2026-12-26 10:00:00,3 asked for by "
           + who + "\n2026-12-26 10:00:00,4 Send: M587 S\""
           + p.word("M587's Wi-Fi name") + '" P"'
           + p.word("M587's password") + '"\n2026-12-26 10:00:00,5 <ssid>'
           + p.word("a Wi-Fi name in XML") + "</ssid>\n2026-12-26 10:00:00,6 "
           "from 2001:1234:5678:9012:3456:7890:1234:5678\n")
    p.where["9012:3456"] = "an IPv6 address with no letter in it"
    p.check("logins and names, Klipper", P.klipper_zip(
        {"/server/history": {"jobs": [
            {"job_id": "1", "filename": "a.gcode", "user": who},
            {"job_id": "2", "filename": "b.gcode", "user": "No User"}]},
         "/server/config": {"config": {
             "authorization": {"cors_domains": [
                 "*.local", "*://" + p.word("cors_domains, as JSON")
                 + ".example.net"]},
             "power lamp": {"user": p.word("a user, as JSON")}}}},
        {"config/moonraker.conf": conf, "logs/moonraker.log": log}, {}))


def test_archives():
    """On a printer the last diagnostics file is in the logs folder."""
    log = "2026-12-26 10:00:00,1 start\n"
    data = P.klipper_zip({}, {
        "logs/klippy.log": log, "logs/pushraker-diagnostics-Voron-2026-12-26"
        "-0100-K7M2QX.zip": "PK not text", "logs/old.zip": "PK",
        "logs/pushraker-diagnostics-in-progress.part": "PK"}, {},
        on_printer=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        got = [n for n in z.namelist() if n.startswith("logs/")]
    check("an earlier diagnostics file isn't read as a log",
          got == ["logs/klippy.log"], got)


OWN, OTHER = "01S00C3D4500678", "01P00A4B1200345"


def connector_zip(name, c, literals=()):
    diag = importlib.import_module(f"privacy_{name}.diagnostics")
    diag.RECORD = 0
    diag._ports = lambda host: "x"
    diag._found = lambda host: {}
    return asyncio.run(diag.collect(c, {"settings": {}}, "1", "Printer",
                                    P.thread, literals=literals))[1]


def test_connectors():
    """Addresses, another printer's serial number and the login, in the
    other connectors' files."""
    on = types.SimpleNamespace(is_set=lambda: True)

    def job(**k):
        return types.SimpleNamespace(record=lambda *_: k, kept=lambda: k,
                                     code=0, phase="", task="", r=k)

    def plant():
        p = Planted()
        p.where[OTHER] = "another printer's serial number"
        p.where[OWN] = "the printer's own serial number"
        return p, addresses(p), f"Another printer answers at 10.0.0.4: {OTHER}"
    p, lines, why = plant()
    for way in ("sdcp", "cc2"):
        raw = {"Status": {"PrintInfo": {"Filename": "a"}}, "notes": lines,
               "MainboardID": OWN}
        p.check(f"Elegoo ({way})", connector_zip("elegoo", types.SimpleNamespace(
            host="10.0.0.4", WAY=way, model_name="CC", key="k", firmware="1",
            attributes=raw, raw=raw, connected=on, last_error=why, jobs=[],
            serial=OWN, code="48151623", tap=None, _status=lambda: {}, READS={},
            CHANGES={}, recent=[{"Topic": f"elegoo/{OWN}/x", "m": raw}],
            snapshot=lambda: b"x")))
    p, lines, why = plant()
    kept = importlib.import_module("privacy_anycubic.client").Kept(10)
    info = {"printerName": "x", "notes": lines, "urls": {
        "rtspUrl": "http://10.0.0.4:18088/live/" + p.key("rtspUrl", 8),
        "fileUploadurl": "http://10.0.0.4/gcode_upload?s=" + p.key(
            "fileUploadurl", 9)}}
    kept.append({"msg": {"data": info}}, 10)
    p.check("Anycubic", connector_zip("anycubic", types.SimpleNamespace(
        host="10.0.0.4", recent=kept, about={"cn": OWN, "modelName": "Kobra"},
        model_name="Kobra", model_id=1, family="k", info=info, connected=on,
        last_error=why, trouble={}, tries=[], cert_used=False, temps={},
        fans={}, fitted={}, units={}, spool=None, _camera=lines[0], jobs=[],
        hidden=[], serial=OWN, device="d1e2v3i4c5e6d7e8",
        _ask=lambda k: None, _message=lambda *a: None)))
    p, lines, why = plant()
    who, first = p.word("OctoPrint: who started a print"), p.key("webcam", 7)
    recent = collections.deque(
        [{"line": f"Recv: {a}"} for a in lines] + [
            {"line": 'Send: M587 S"' + p.word("M587's Wi-Fi name") + '" P"'
             + p.word("M587's password") + '"'},
            {"event": {"payload": {"command": "M0 Insert magnets"}}}])
    data = connector_zip("marlin", types.SimpleNamespace(
        tap=None, connected=on, last_error=why, permissions=[], has={},
        fw=types.SimpleNamespace(m115={}, caps={}, temps={}, message="",
                                 error=""), operational=True,
        _status=lambda: {}, jobs=[job(filename="x", user=who)],
        server={"text": "OctoPrint 1.11"}, plugins=[], recent=recent,
        cur={"job": {"user": who, "file": {"name": "x"}}},
        settings_seen={"webcam": {"streamUrl": f"http://10.0.0.9/{first}/"}},
        api_key="KEYKEYKEY12345", user="", host="10.0.0.4", files={}))
    p.check("Marlin, through OctoPrint", data)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        check("...the text of a pause in it stays (its reason is worked out "
              "from it)", "M0 Insert magnets" in z.read("recent.jsonl").decode())
    p, lines, why = plant()
    word = p.key("PrusaLink's password", 12)
    p.check("Prusa", connector_zip("prusa", types.SimpleNamespace(
        tap=None, connected=on, last_error=f"{why} {word}", firmware="6.5.3",
        model_key="mk4", mmu=False, nozzle=.4, restarts=0, password=word,
        serial=OWN, host="10.0.0.4", _status=lambda: {"notes": lines},
        jobs=[job(filename="x", serial=OWN)],
        recent=[{"state": "PRINTING", "notes": lines}])))
    # Bambu Lab: with what test_privacy.py fakes of it
    was = P.Maker.texts
    p, lines, why = plant()
    try:
        P.Maker.texts = lambda self: [*lines, why]
        real, seen = P.leaks, []
        P.leaks = lambda data, made: seen.append(data) or real(data, made)
        P.test_bambu(1)
    finally:
        P.Maker.texts, P.leaks = was, real
    if seen:
        p.check("Bambu Lab", seen[0])


# ---- Another printer's serial number --------------------------------------
def test_other_printer():
    """In standalone's log and in the notification history: while the other
    printer is refused, after the right one is back, in any language."""
    from pushraker import history, i18n
    from pushraker.standalone import host as H, hostlog, identity
    was = hostlog.path, hostlog.private, i18n._current
    login = "larkspur"
    for code in ("en", "tlh"):
        with tempfile.TemporaryDirectory() as d:
            i18n._current = code
            hist = history.History(os.path.join(d, "history"))

            def tell(why):
                hist.finish(hist.start("pushraker_error", "pushraker_error",
                                       "Pushraker error", "Not connected",
                                       f"{why}\nasked by {login}", []))
                return True
            conf = {"url": "bambu://10.0.0.4", "username": OWN,
                    "identity": {"serial": OWN}}
            ident = identity.Identity(conf, lambda: [], lambda: None, tell)
            why = ident.serial_refused(OTHER)
            h = object.__new__(H.Host)
            h.conf, h.data_dir = {}, d
            empty = types.SimpleNamespace(settings={"destinations": []})
            h.printers = {
                "a": types.SimpleNamespace(component=empty, conf=conf,
                                           identity=ident),
                "b": types.SimpleNamespace(component=empty, identity=None, conf={
                    "url": "http://10.0.0.5", "username": login})}
            hostlog.path = os.path.join(d, "pushraker.log")
            hostlog.private = h._private_words
            with open(hostlog.path, "w", encoding="utf-8") as f:
                f.write(f"2026-12-26 10:00:00,1 WARNING [A1] x: {why}\n"
                        f"2026-12-26 10:00:00,1 WARNING [A1] x: "
                        f"{i18n.in_english(why)} (again)\n")
            c = P.component()
            c.settings, c._on_printer = {"destinations": []}, False
            c.history = hist
            try:
                for when in ("while it is refused", "once the right one is "
                             "back"):
                    path = os.path.join(d, "x.zip")
                    zipfile.ZipFile(path, "w").close()
                    c._add_history(path)
                    hostlog.add_to_file(path)
                    p = Planted()
                    p.where.update({OTHER: "another printer's serial number",
                                    login: "the login of a printer"})
                    with open(path, "rb") as f:
                        data = f.read()
                    p.check(f"the log and the history ({code}), {when}", data)
                    ident.serial_good(OWN)
            finally:
                hostlog.path, hostlog.private, i18n._current = was
    out = S.scrub_text("Another printer answers at 10.0.0.4: Voron in the attic")
    check("...a printer's name in it stays", out.endswith("Voron in the attic"),
          out)


# ---- How long it takes ----------------------------------------------------
def test_speed():
    slow = []
    for piece in ("a.com/", "<ip>/", "*a-", "*.a", "1-1-1-1.a", "GET /a/",
                  "url: /", "://a GET ", "user: ", "User a", "M587 ", "1234:",
                  "Another printer answers at ", "http://a/%41", "http://a/{",
                  "http://a?a=b&", ":\\/\\/a", "aA1", "a.b.com/", "a/",
                  "firmware", "h264", "a=", "a.", "%41"):
        for start in ("", "http://h/", "http://h/x?"):
            text = start + piece * (150000 // len(piece))
            began = time.process_time()
            S.scrub_text(text)
            took = time.process_time() - began
            if took > 2:
                slow.append((start + piece, round(took, 1)))
    check("addresses made to be slow to read aren't", not slow, slow)


if __name__ == "__main__":
    test_settings()
    test_addresses()
    test_addresses_kept()
    test_klipper_logins()
    test_archives()
    test_connectors()
    test_other_printer()
    test_speed()
    print(f"{P._passes} passed, {P._failures} failed")
    sys.exit(1 if P._failures else 0)
