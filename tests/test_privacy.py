#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Nothing private in a diagnostics file: made-up secrets of every kind
are put into everything the real gathering code reads (both connectors'
collect(), the notification history, standalone's own log), and none may
be in the finished .zip, the names of the files in it included. And what
makes a report useful is still there.

  python3 tests/test_privacy.py [seed ...]

With seeds: those only, and not the hostile text.
"""

import asyncio
import importlib
import io
import json
import os
import random
import string
import sys
import tempfile
import time
import types
import urllib.parse
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import parts  # noqa: E402
from pushraker import scrub as S  # noqa: E402

for _name in ("moonraker", "bambu"):
    _pkg = types.ModuleType("privacy_" + _name)
    _pkg.__path__ = [os.path.join(HERE, "..", "harnesses", _name)]
    sys.modules["privacy_" + _name] = _pkg

SEEDS = (1, 2, 3)
_passes = 0
_failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))


# ---- Made-up secrets ------------------------------------------------------
class Maker:
    """Secrets of every kind, each noted with what mustn't be found of
    it and the text it was in."""

    def __init__(self, seed):
        self.r = random.Random(seed)
        self.made = []

    def some(self, chars, n):
        return "".join(self.r.choice(chars) for _ in range(n))

    def note(self, form, *parts):
        self.made += [(p, form) for p in parts]

    def word(self):
        return self.some("bcdfghjklmnpqrstvwxz", 9)

    def password(self):
        """One as people choose them, with signs in it but none that ends
        it where it stands."""
        return self.some(string.ascii_letters, 4) + self.some("!$%^*+~", 1) \
            + self.some(string.ascii_letters + string.digits, 5)

    def token(self, n=30):
        """A random key (with the three digits nearly all of them have)."""
        s = list(self.some(string.ascii_letters + string.digits, n - 3)
                 + self.some(string.digits, 3))
        self.r.shuffle(s)
        return "".join(s)

    def hexa(self, n):
        return "a" + self.some("0123456789abcdef", n - 2) + "7"

    LABELLED = (
        "password: {s}", "# password: {s}", "password:\n    {s}",
        "mqtt_password = {s}", "wifi_password: {s}", "- password: {s}",
        'mqtt connect(user="x", password="{s}")', "login(password='{s}')",
        "2026-12-25 10:00:00,1 INFO mqtt password: {s}",
        '{{"token": "{s}", "a": 1}}', "{{'apiKey': '{s}'}}",
        '{{"wifi": {{"passphrase": "{s}"}}}}', '"tokens": ["{s}", "{s}"]',
        "[mqtt]\naddress: 10.1.2.3\npassword:\n\n    {s}\nport: 1883",
        "auth_token = {s}", "access code: {s}", "the token is {s}",
        "Authorization: Bearer {s}", "sending X-Gotify-Key: {s}",
        "http://admin:{s}@10.0.0.7/snap.jpg", "x --password {s} y",
        "x --token={s}", "rtsp://admin:{s}@10.0.0.7:554/live",
        "http://10.0.0.7:88/admin/{s}/snap.jpg")
    COMMANDS = (
        'curl -s --form-string "token={s}" --form-string "user={s}" '
        "https://api.pushover.net/1/messages.json",
        "curl -s -F token={s} -F user={s} https://api.pushover.net/1/x",
        'curl -X POST https://api.telegram.org/bot/sendMessage -d "chat_id={s}"'
        ' -d "text=hi"',
        "curl -u robin:{s} http://192.168.7.9/relay/0?turn=off",
        "curl -urobin:{s} http://192.168.7.9/relay",
        "mosquitto_pub -h ha.lan -u robin -P {s} -t home/plug -m off",
        "sshpass -p {s} ssh robin@192.168.7.9 reboot",
        "sshpass -p{s} scp a b", "rsync --password {s} x",
        'wget --header="X-Gotify-Key: {s}" http://10.0.0.2/message',
        "curl -H 'Authorization: Bearer {s}' http://ha.lan:8123/api/",
        "/home/pi/scripts/notify.sh {s}", 'sh -c "/home/pi/n.sh {s} | tee x"',
        "tailscale up --authkey {s}", "API_KEY={s} /home/pi/x.py",
        "curl https://hooks.example.net/services/{s}",
        "curl -d '{{\"key\": \"{s}\"}}' http://10.0.0.2/x")
    NOTIFIERS = ("pbul://{s}", "prowl://{s}/", "msteams://{s}/{s}/{s}",
                 "ifttt://{s}/done", "bark://api.day.app/{s}",
                 "twilio://{s}:{s}@+15551234567/+15557654321",
                 "sendgrid://{s}:x@example.net/y", "newkind://{s}",
                 "https://hooks.slack.com/services/{s}/{s}",
                 "https://x.webhook.office.com/webhookb2/{s}")

    def texts(self):
        """Lines with secrets in them, as (text, True if it's fit for a
        config file only)."""
        out = []
        for form in self.LABELLED:
            s = self.password()
            out.append(form.format(s=s))
            self.note(form, s, s[5:])
        for form in self.COMMANDS:
            s = self.password()
            out.append("[gcode_shell_command a]\ncommand: "
                       + form.format(s=s) + "\ntimeout: 5")
            self.note("command: " + form, s, s[5:])
            if form.startswith(("curl", "mosq", "ssh", "wget", "rsync",
                                "tail")):
                s = self.password()
                out.append("2026-12-25 10:00:00,2 running " + form.format(s=s))
                self.note("running " + form, s, s[5:])
        s = self.password()
        out.append("[gcode_shell_command b]\ncommand:\n    /home/pi/x.sh\n"
                   f"    --quiet {s}")
        self.note("command: below", s)
        s = self.password()
        out.append(f'RUN_SHELL_COMMAND CMD=a PARAMS="{s} on"')
        self.note("PARAMS", s)
        for form in self.NOTIFIERS:
            s = self.token(16)
            out.append("[notifier n]\nurl: " + form.format(s=s)
                       + "\nevents: *")
            self.note("url: " + form, s)
        for s in (self.token(), self.token(40), self.hexa(32),
                  "tskey-auth-" + self.token(17) + "-" + self.token(20),
                  "tk_" + self.token(29).lower(),
                  "ghp_" + self.token(36),
                  f"M{self.token(23)}.{self.token(6)}.{self.token(27)}",
                  f"{self.some('123456789', 9)}:AA{self.token(33)}",
                  "eyJ" + self.token(20) + "." + self.token(24) + "."
                  + self.token(30)):
            out += [f"seen {s} there", f"hash={s}"]
            self.note("a key by itself", s, s[-12:])
        r = self.r
        n4 = "".join(r.choice("23456789") for _ in range(4))
        n3 = "".join(r.choice("23456789") for _ in range(3))
        for form in ("+972 54-{a}-{b}", "054-{a}{b}", "({a}) 555-{b}",
                     "+33 6 12 34 {a} {b}", "tel:+1555{a}{b}",
                     "wa.me/97254{a}{b}", "030/{a}{b}",
                     "054\u2013{a}\u2013{b}", "+972\u200f54-{a}{b}"):
            out.append("call " + form.format(a=n3, b=n4) + " now")
            self.note(form, n3 + n4, f"{n3}-{n4}", f"{n3} {n4}",
                      f"{n3}\u2013{n4}")
        name = self.word()
        for form in ("{s}@example.net", "to {s}.x+y@mail.example.net,",
                     "{s}%40example.net", "/home/{s}/x", "/media/{s}/USB",
                     "C:\\Users\\{s}\\Desktop\\x.3mf", "/Users/{s} Levi/x",
                     "http://{s}.lan:8080/x", "http://{s}:7125/x",
                     "http://{s}.example.net/,", "ping {s}.local: ok",
                     "{s}.fritz.box", "{s}.duckdns.org", "u.{s}.ts.net",
                     "SSID '{s} Family 5G'", 'ESSID:"{s} 5G"',
                     "wlan0: SSID={s} Family freq=2412", "hostname: {s}",
                     "mqtt(host=\"{s}\")", "wifi connection '{s}' is up",
                     "GET /x?url=http%3A%2F%2Fa%3A{s}%4010.0.0.9%2Fx HTTP/1.1",
                     "https://ntfy.sh/{s}", "topic = {s}",
                     "ntfys://10.0.0.3/{s}", "/api/webhook/{s}",
                     "; printhost_apikey = {s}", "; print_host = {s}.lan"):
            s = self.word()
            out.append(form.format(s=s))
            self.note(form, s)
        out.append(f"/home/\u05e8\u05d5\u05e0\u05d9{name[:3]}/x")
        self.note("a Hebrew folder", "\u05e8\u05d5\u05e0\u05d9")
        ip = [str(r.randint(11, 250)) for _ in range(2)]
        for form in ("192.168.{a}.{b}", "IP:\n10.77.{a}.{b}\nMAC",
                     "ip-192-168-{a}-{b}", "cam_192.168.{a}.{b}.jpg"):
            out.append(form.format(a=ip[0], b=ip[1]))
            self.note(form, f"{ip[0]}.{ip[1]}", f"{ip[0]}-{ip[1]}")
        mac = [self.hexa(2) for _ in range(6)]
        out += ["ether " + ":".join(mac), "ether " + "-".join(mac),
                "ether " + "".join(mac), "fe80::1c2b:3ff:fe4a:" + mac[0]
                + mac[1] + " up", "port {}{}.{}{}.{}{}".format(*mac)]
        self.note("a MAC address", ":".join(mac), "-".join(mac),
                  "".join(mac), mac[0] + mac[1])
        for form in ("canbus_uuid: {s}", "usb-Klipper_rp2040_{s}-if00",
                     "serial: /dev/serial/by-id/usb-Klipper_stm32_{s}-if00",
                     "serial number: {s}", "SN {s}", "SerialNumber: {s}",
                     '"serial_number": "{s}"'):
            s = self.hexa(16).upper()
            out.append(form.format(s=s))
            self.note(form, s)
        out.append("4111 1111 1111 1111 and GB29 NWBK 6016 1331 9268 19")
        self.note("a card, an account", "1111 1111", "1331 9268")
        r.shuffle(out)
        return out


def everything(texts):
    """The texts as the values of a structure: each by itself, in one
    long text, and as text of JSON in a text."""
    return {"by itself": list(texts), "deep": {"in": [{"message": t}
                                                      for t in texts]},
            "long": "\n".join(texts),
            "escaped": [json.dumps({"m": t}) for t in texts]}


def in_config(texts):
    """A config file's sections as Moonraker and Klipper answer with
    them."""
    out = {}
    for i, t in enumerate(texts):
        if t.startswith("["):
            head, _, body = t.partition("]\n")
            sec = out.setdefault(f"{head[1:]}{i}", {})
            key = ""
            for line in body.split("\n"):
                if line[:1] in " " and key:
                    sec[key] = (sec[key] + "\n" + line.strip()).strip()
                else:
                    key, _, v = line.partition(": ")
                    key = key.rstrip(":")
                    sec[key] = v
    return out


def leaks(data, made):
    """What of the secrets is in a .zip: in its files' text, in the values
    of its JSON, and in the files' names."""
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            if info.filename.endswith((".jpg", ".png")):
                continue
            text = z.read(info).decode("utf-8")
            if info.filename.endswith(".json"):
                text += "\n" + json.dumps(json.loads(text),
                                          ensure_ascii=False)
            for s, form in made:
                for what, where in ((text, info.filename),
                                    (info.filename, "(name)")):
                    if any(x in what for x in {
                            s, json.dumps(s)[1:-1], urllib.parse.quote(s)}):
                        i = max(0, what.find(s))
                        out.append((where, form, s,
                                    what[max(0, i - 70):i + 40]))
    return out


# ---- Klipper: the Moonraker connector's collect() -------------------------
GCODE = ("; generated by OrcaSlicer 2.3.1\nM104 S210\nG1 X120.5 Y87.25 "
         "E0.04512 F3000\nT1\nM600\n")


class Moonraker:
    """The printer: it answers with what it's given."""
    url = "http://127.0.0.1:1"

    def __init__(self, answers, files):
        self.answers, self.files = answers, files

    def headers(self):
        return {}

    async def http_json(self, _method, path):
        if "files/list?root=" in path:
            root = path.split("root=")[1] + "/"
            return [{"path": k[len(root):], "size": len(v.encode()),
                     "modified": time.time()}
                    for k, v in self.files.items() if k.startswith(root)]
        for start, answer in self.answers.items():
            if path.startswith(start):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return {}

    async def download(self, path, dest, limit, tail=False):
        name = urllib.parse.unquote(path[len("/server/files/"):])
        with open(dest, "w", encoding="utf-8") as f:
            f.write(self.files[name])
        return True


async def thread(fn, *args):
    return fn(*args)


def klipper_zip(answers, files, extra, literals=(), on_printer=False):
    diag = importlib.import_module("privacy_moonraker.diagnostics")
    diag._api_check = lambda url, headers: "(not run)\n"
    return asyncio.run(diag.collect(
        Moonraker(answers, files), dict(extra, on_printer=on_printer), "1",
        "Printer", thread, literals=literals))[1]


def names_with(m):
    """A file's name with what a customer's order can have in it."""
    who, n = m.word(), m.some("23456789", 7)
    m.note("a file's name", who, n, f"{n[:3]}-{n[3:]}")
    return f"order {who}@example.net +972 54-{n[:3]}-{n[3:]}"


def test_klipper(seed):
    m = Maker(seed)
    t = m.texts()
    name = names_with(m) + ".gcode"
    folder = names_with(m)
    state = everything(t)
    logs = "2026-12-25 10:00:00,000 start\n".join(x + "\n" for x in t)
    esc = "".join(json.dumps({"m": x}) + "\n" for x in t)
    rec = ("2026-12-25 10:00:00,000 DEBUG [x] pushraker.recording: REC [x] "
           + json.dumps([1.5, "status", {"a": state, "c": in_config(t),
                                         "pad": [0.5] * 100}]) + "\n")
    answers = {
        "/printer/objects/list": {"objects": ["configfile", "print_stats"]},
        "/printer/objects/query": {"status": {
            "configfile": {"config": in_config(t), "settings": in_config(t)},
            "print_stats": {"message": t[0], "filename": name}}},
        "/server/history": {"jobs": [{"filename": name, "metadata": state}]},
        "/server/files/metadata": dict(state, filename=name),
        "/server/gcode_store": {"gcode_store": [
            {"message": x, "time": 1.5, "type": "response"} for x in t]},
        "/server/config": {"config": in_config(t), "orig": in_config(t)},
        "/machine/update": RuntimeError("; ".join(t)),
        "/": state}
    files = {
        "config/printer.cfg": "\n".join(t), "config/moonraker.conf":
            "\n\n".join(t), "config/app.json": json.dumps(state, indent=2),
        "config/one-line.json": json.dumps(state),
        f"config/{folder}/{folder}.cfg": "[a]\nb: 1\n",
        "logs/klippy.log": logs, "logs/moonraker.log": logs + esc,
        f"logs/{folder}.log": rec,
        "gcodes/" + name: GCODE + "".join(
            "; " + x.replace("\n", "\n; ") + "\n" for x in t) + GCODE}
    for on in (False, True):
        got = leaks(klipper_zip(answers, files, {"settings": state,
                                                 "mmu": state}, (), on),
                    m.made)
        check(f"Klipper, seed {seed}{', on the printer' if on else ''}: none "
              f"of {len(m.made)} secrets in the .zip or its files' names",
              not got, (len(got), got[:4]))


# ---- Bambu Lab: its connector's collect() ---------------------------------
def test_bambu(seed):
    try:
        diag = importlib.import_module("privacy_bambu.diagnostics")
    except ImportError as e:
        print(f"  --    Bambu Lab's connector not tested here ({e})")
        return
    m = Maker(seed)
    t = m.texts()
    state = everything(t)
    code, serial = m.some(string.digits, 8), "01S" + m.hexa(12).upper()
    m.note("the access code", code)
    m.note("the serial number", serial, serial[3:])
    t = t + [f"unit {serial} said {code}"]
    order = names_with(m)

    class Job:
        def record(self, _now):
            return {"filename": order, "x": state}

    class Client:
        host, version, model_name, family = "10.0.0.9", "01.02.00.00", "A1", \
            "A1"
        raw = {"print": state, "sn": serial, "net": {"info": [
            {"ip": 151587081}]}}
        jobs = [Job()]
        last_error = "; ".join(t)
        connected = types.SimpleNamespace(is_set=lambda: True)

        def _report(self, body):
            pass

        def _pushall(self):
            self._report({"print": state, serial: serial})
            for x in t:
                self._report({"m": x})

        def _request(self, _body):
            pass

    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "job.3mf")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("plate.gcode", GCODE + "".join(
                "; " + x.replace("\n", "\n; ") + "\n" for x in t))
        client = Client()
        client.code, client.serial = code, serial
        client.files = {f"{order} {serial}.3mf": {
            "path": "/cache/" + order, "meta": state, "objects": t,
            "file": path, "gcode": "plate.gcode"}}
        diag.RECORD = 0
        diag._sdcard = lambda host, c: "\n".join(t)
        diag._ports = lambda host: "\n".join(t)
        from pushraker.standalone import scan
        was = scan.listen_bambu

        async def heard(found):
            found[client.host] = {"USN": serial, "x": t[0]}
            return []
        scan.listen_bambu = heard
        try:
            data = asyncio.run(diag.collect(
                client, {"settings": state}, "1", "Printer", thread))[1]
        finally:
            scan.listen_bambu = was
    got = leaks(data, m.made)
    check(f"Bambu Lab, seed {seed}: none of {len(m.made)} secrets in the "
          ".zip or its files' names", not got, (len(got), got[:4]))
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        said = json.loads(z.read("state.json"))
        check("...its firmware version is, and the start of its serial "
              "number (the model)", said["firmware"] == "01.02.00.00" and
              "01S<serial>" in z.read("mqtt.jsonl").decode(),
              said["firmware"])


# ---- The notification history, and standalone's own log -------------------
def component():
    from pushraker import component as C
    cls = next(c for c in vars(C).values()
               if isinstance(c, type) and "_add_history" in vars(c))
    return object.__new__(cls)


def test_history(seed):
    m = Maker(seed)
    t = m.texts()
    c = component()
    c.settings, c._on_printer = {}, False
    with tempfile.TemporaryDirectory() as d:
        for i, x in enumerate((json.dumps(everything(t)), "\n".join(t))):
            sub = os.path.join(d, f"176662080000{i}-001")
            os.makedirs(sub)
            with open(os.path.join(sub, "entry.json"), "w") as f:
                f.write(x)
        c.history = types.SimpleNamespace(folder=d)
        path = os.path.join(d, "x.zip")
        zipfile.ZipFile(path, "w").close()
        c._add_history(path)
        with zipfile.ZipFile(path) as z:
            both = [z.read(n).decode() for n in z.namelist()]
        got = [(s, form) for s, form in m.made
               if any(s in x or json.dumps(s)[1:-1] in x for x in both)]
    check(f"the notification history, seed {seed} (one entry, and one cut "
          "short): nothing private left", len(both) == 2 and not got, got[:4])


def test_host_log(seed):
    from pushraker.standalone import hostlog
    from pushraker import settings as st
    m = Maker(seed)
    topic, server, code = m.word(), m.word(), m.some(string.digits, 8)
    s = st.defaults("U1")
    s["destinations"] = [dict(st.new_destination("ntfy", "d0"), topic=topic,
                              email_host=f"mail.{server}.example.net")]
    from pushraker.standalone import host as H
    h = object.__new__(H.Host)
    h.conf = {}
    h.printers = {"a": types.SimpleNamespace(
        component=types.SimpleNamespace(settings=s),
        conf={"url": "bambu://10.0.0.4", "access_code": code})}
    was = hostlog.path, hostlog.private
    with tempfile.TemporaryDirectory() as d:
        hostlog.path = os.path.join(d, "pushraker.log")
        hostlog.private = h._private_words
        try:
            with open(hostlog.path, "w") as f:
                f.write(f"complete: topic '{topic}' isn't one every service "
                        f"takes\nsmtp mail.{server}.example.net: refused\n"
                        f"tried {code}\n" + "\n".join(m.texts()) + "\n")
            path = os.path.join(d, "x.zip")
            zipfile.ZipFile(path, "w").close()
            hostlog.add_to_file(path)
            with open(path, "rb") as f:
                data = f.read()
        finally:
            hostlog.path, hostlog.private = was
    got = leaks(data, m.made + [(topic, "topic"), (server, "mail server"),
                                (code, "access code")])
    check(f"standalone's own log, seed {seed}: nothing private left, what "
          "only the settings say is private neither", not got, got[:4])


def test_host_log_before_any_printer_answers():
    """Standalone just started, a printer off: its component has no
    settings yet (they are read when it first answers), and the log holds
    earlier runs' lines with its topic and its channels."""
    from pushraker.standalone import hostlog
    from pushraker import settings as st
    from pushraker.standalone import host as H
    was = hostlog.path, hostlog.private
    serial, told = "01P00A4B1200345", "0309DA4B1200345"
    with tempfile.TemporaryDirectory() as d:
        shared = st.DestinationStore(d)
        own = os.path.join(d, "p1")
        os.makedirs(own)
        store = st.Store(own, own, name="Voron", shared=shared)
        s = store.load()
        s["destinations"] = [
            dict(st.new_destination("ntfy", "d1"), server="https://ntfy.sh"),
            dict(st.new_destination("email", "d2"),
                 email_host="mail.levi-family.example")]
        s["templates"] = {"complete": {"topic": "levis-done-7731"}}
        s["dest_channels"] = {"d1": "levis-own-channel"}
        store.save(s)
        before = {n: os.stat(os.path.join(r, n)).st_mtime_ns
                  for r, _d, names in os.walk(d) for n in names}
        h = object.__new__(H.Host)
        h.conf, h.data_dir = {}, d
        h.printers = {"a": types.SimpleNamespace(
            component=types.SimpleNamespace(settings={}, store=store),
            conf={"url": "bambu://10.0.0.4", "other_told": told,
                  "identity": {"serial": "22E8BJ5A2901234"}},
            identity=types.SimpleNamespace(other={"serial": serial}))}
        stamp = store._stamp
        hostlog.path = os.path.join(d, "pushraker.log")
        hostlog.private = h._private_words
        try:
            with open(hostlog.path, "w") as f:
                f.write("complete: topic 'levis-done-7731' isn't one every "
                        "service takes\nto levis-own-channel\n"
                        'email to "mail.levi-family.example"\n'
                        f"Another printer answers at 10.0.0.4: {serial}\n"
                        f"was {told}, known as 22E8BJ5A2901234\n")
            path = os.path.join(d, "x.zip")
            zipfile.ZipFile(path, "w").close()
            hostlog.add_to_file(path)
            with zipfile.ZipFile(path) as z:
                text = z.read("standalone-logs/pushraker.log").decode()
        finally:
            hostlog.path, hostlog.private = was
        left = [w for w in ("levis-done-7731", "levis-own-channel",
                            "levi-family", serial, told, "22E8BJ5A2901234")
                if w in text]
        check("standalone's log before any printer has answered: its topic, "
              "channel and mail server from the stored settings, and "
              "another printer's serial number, removed", not left,
              (left, text))
        check("...what helps stays", "isn't one every service takes" in text
              and "Another printer answers at" in text, text)
        after = {n: os.stat(os.path.join(r, n)).st_mtime_ns
                 for r, _d, names in os.walk(d) for n in names
                 if n in before}
        check("...the settings files only read, the printer's own look at "
              "them as it was", after == before and store._stamp == stamp)


def test_photos():
    """A photo's file: the picture, and nothing else it can say."""
    try:
        from PIL import Image, PngImagePlugin
    except ImportError:
        print("  --    photos not tested here (no Pillow)")
        return
    from pushraker import photo
    im = Image.effect_noise((64, 48), 60).convert("RGB")
    exif = Image.Exif()
    exif[0x010F], exif[0x013B], exif[0x0112] = "ZzPhone", "Zz Owner", 6
    exif.get_ifd(0x8825)[1] = "N"
    exif.get_ifd(0x8825)[2] = (31.0, 46.0, 5.88)
    text = PngImagePlugin.PngInfo()
    text.add_text("Author", "Zz Owner")
    import contextlib
    with tempfile.TemporaryDirectory() as d:
        for kind, how in (("JPEG", dict(exif=exif, comment=b"Zz note")),
                          ("JPEG", dict(exif=exif, progressive=True)),
                          ("PNG", dict(exif=exif, pnginfo=text)),
                          ("WEBP", dict(exif=exif, lossless=True)),
                          ("GIF", dict(comment=b"Zz note"))):
            path = os.path.join(d, "p")
            im.save(path, kind, **how)
            if kind == "JPEG":
                with open(path, "ab") as f:
                    f.write(b"ZzTrailer: a phone's film after the picture")
            out = io.BytesIO()
            ok = photo.copy(path, lambda: contextlib.nullcontext(out))
            new, old = Image.open(io.BytesIO(out.getvalue())), Image.open(path)
            left = dict(new.getexif())
            check(f"a {kind} photo: what its file says of the camera, the "
                  "place and the owner is gone, the picture the same",
                  ok and b"Zz" not in out.getvalue()
                  and left in ({}, {0x0112: 6})
                  and new.convert("RGB").tobytes()
                  == old.convert("RGB").tobytes(), (ok, left))
            if kind == "JPEG":
                check("...and still the right way up", left == {0x0112: 6})
        with open(path, "wb") as f:
            f.write(b"\xff\xd8 broken Exif\0\0 GPS")
        out = []
        check("a broken photo that may hold such details: left out",
              photo.copy(path, lambda: out.append(1)) is False and not out)


def test_backup_says_so():
    """A backup has the user's own buttons' addresses as typed, and the
    page and the guide say it."""
    from pushraker import settings as st
    s = st.defaults("U1")
    url = "http://10.0.0.9/cm?user=admin&password=plug66"
    s["buttons"]["custom"] = [{"id": "c1", "name": "Plug", "url": url}]
    held = url in json.dumps(st.backup(s, "1", ""))
    said = []
    for path in (("src", "pushraker", "locales", "pushraker.pot"),
                 ("docs", "backup.md")):
        with open(os.path.join(HERE, "..", *path), encoding="utf-8") as f:
            said.append(" ".join(f.read().split()))
    check("a backup holds the buttons' addresses as typed; the page, the "
          "message it's sent with and the guide say so",
          held and said[0].count("Button addresses are included as typed") == 2
          and "your own buttons are included as typed" in said[1], held)


# ---- What a report is for -------------------------------------------------
def test_kept():
    """With Wi-Fi and host names that are ordinary words."""
    config = ("[include mainsail.cfg]\n[include print/home.cfg]\n[printer]\n"
              "kinematics: corexy\nmax_velocity: 300\n[extruder]\n"
              "nozzle_diameter: 0.4\nsensor_type: Generic 3950\n"
              "[homing_override]\ngcode:\n  G28 X Y\n  G1 Z10 F900\n"
              "[gcode_macro PRINT_START]\nvariable_bed: 60\n"
              "[gcode_shell_command beep]\ncommand: /home/pi/beep.sh\n"
              "timeout: 2.\n[filament_switch_sensor tool_1]\npin: ^!PA0\n"
              "[update_manager x]\norigin: https://github.com/a/b.git\n")
    log = ("2026-12-25 10:00:00,123 print started\nHoming: Home X\n"
           "Stats 1.5: gcodein=0 mcu: mcu_awake=0.002 freq=71999920 "
           "heater_bed: target=60 temp=59.9 pwm=0.231 sysload=0.12\n"
           "Klipper v0.13.0-120-g5038f90e\nfirmware version: 1.3.3.36\n"
           "MCU 'mcu' shutdown: Timer too close\nT0 -> T1, layer 12/80\n"
           "probe at 100.000,200.000 is z=1.234567\n0 1000 2000 300\n"
           "123 456 789\nError: 0300 0100 0001 0001\n")
    objects = ["print_stats", "heater_bed", "extruder",
               "gcode_macro PRINT_START", "temperature_sensor chamber",
               "temperature_fan home"]
    values = {"print_stats": {"state": "printing", "filename": "Benchy.gcode",
                              "print_duration": 1234.5, "message": "",
                              "info": {"total_layer": 80,
                                       "current_layer": 12}},
              "heater_bed": {"temperature": 59.98, "target": 60.0},
              "extruder": {"temperature": 209.7, "target": 210.0},
              "gcode_macro PRINT_START": {"bed": 60},
              "temperature_sensor chamber": {"temperature": 41.2},
              "device": {"firmware": "1.3.3.36", "sw_ver": "01.02.00.00",
                         "app_version": "2.5.1.7"}}
    for ssid, host in (("print", "mainsail"), ("Home", "print"),
                       ("mainsail", "voron")):
        data = klipper_zip({
            "/printer/objects/list": {"objects": objects},
            "/printer/objects/query": {"status": values},
            "/printer/info": {"hostname": host, "state": "ready",
                              "software_version": "v0.13.0-120-g5038f90e"},
            "/machine/system_info": {"system_info": {"network": {
                "wlan0": {"ssid": ssid}}}},
            "/server/history": {"jobs": [{"filename": "Home print.gcode"}]},
            "/server/files/metadata": {"slicer": "OrcaSlicer",
                                       "nozzle_diameter": 0.4}},
            {"config/printer.cfg": config, "logs/klippy.log": log,
             "gcodes/Home print.gcode": GCODE * 3},
            {"notifications_not_available_here": ["mmu_error"]})
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            got = {n: z.read(n).decode() for n in z.namelist()}
        what = f"Wi-Fi {ssid}, computer {host}: "
        check(what + "the configuration as it was",
              got["config/printer.cfg"] == config, got["config/printer.cfg"])
        check(what + "the log as it was", got["logs/klippy.log"] == log,
              got["logs/klippy.log"])
        check(what + "the G-code as it was, under its name",
              got.get("gcode/Home print.gcode") == GCODE * 3, list(got))
        check(what + "every object, its values and the versions as they were",
              json.loads(got["state/printer_objects_query_every_object_.json"])
              == {"status": values} and
              json.loads(got["state/printer_objects_list.json"])
              == {"objects": objects} and "v0.13.0-120-g5038f90e" in
              got["state/printer_info.json"])


# ---- Hostile text ---------------------------------------------------------
def test_speed():
    """What could make a pattern look at the same text over and over: each
    in about the time any other text takes. (A little more than the
    scrubber takes at once; HOSTILE=1048576 for a whole MB of each.)"""
    size = int(os.environ.get("HOSTILE") or 150000)
    most = 1 + 4 * size / (1 << 20)
    slow = []
    for piece in (
            "a", "0", " ", ".", "a.", "a@", "@", ":", "a:", "0:", "0-", "-",
            "_", "/", "a/", "\\", '"', "'", "\\\"", "=", "a=", "a =", "%41",
            "%", "+", "0 ", "0.", "(0", "password", "password ", "password.",
            "password=", 'password="', "password:\n ", "password: \n\n",
            '"password": [', '"password": {"a": ', "'key': '", "command: -p ",
            "curl -", 'curl "', "curl curl -", "command:\n x\n ", "PARAMS=\"",
            "usb-", "usb-_", "/dev/serial/by-id/", "http://", "http://a@",
            "http://a:", "http://a/", "http://a?", "x://", "ssid ", 'ssid="',
            "wifi ", "SN ", "serial number ", "api key", "/home/",
            "\\Users\\", "\\u05e8", "a.local", "a.b.local ", "1.2.3.4",
            "tel:", "tel:0", "eyJ", "eyJ" + "a" * 8 + ".", "AA==", "A" * 63,
            "Bearer ", "authorization:", "tk_", "sk-a", "[", "{", '["', "{'",
            "\n", "\n ", "a\n ", "token\n\n\n ", "\u200f", "\u0660",
            "\u05d0", "\u0130key=", "RUN_SHELL_COMMAND ", " REC [", "::",
            "0:0:", "ip-1-", "192.168.", "030/", "<removed>", "url: x://",
            "\\npassword:", "\\npassword:\\n ", "userToken", "key-",
            "--key ", "key_key_", "a%3A", "access code ", "password:\n",
            "\\n ", "\\\"token\\\": \\\"", "'a': '\\", "#", "; ", "a.b@c.d",
            "command: 'a ", "curl -H 'a: ", "wa.me/", "a-1.", "hostname ",
            "x\\u05e8", "GB29", "0123 ", "\u2013", "0\u2013", "firmware",
            "/admin/", "http://h/admin/", "token is ", "Digest ", "1-", "aB",
            "@a", "@a:", "#a:a.", "!", "$a:a.b", "@a:a.aa ", "+1 ", "+972 5",
            "a@a.aa ", "a@a.aa", "<a@a.aa>"):
        text = piece * (size // len(piece))
        for x in (text, "\n".join(text[i:i + 5000]
                                  for i in range(0, size, 5000))):
            began = time.process_time()
            S.scrub_text(x)
            took = time.process_time() - began
            if took > most:
                slow.append((piece, round(took, 1)))
            # (with settings' words to remove: each address found is
            # looked at for them)
            if "@" not in piece:
                continue
            began = time.process_time()
            S.scrub_text(x, ["seedliteral9", "a.aa", "x" * 300])
            took = time.process_time() - began
            if took > most:
                slow.append((piece, "with literals", round(took, 1)))
        began = time.process_time()
        S.scrub_data({"a": text[:100000]})
        if time.process_time() - began > most:
            slow.append((piece, "as a value"))
    check("hostile text of any kind takes no longer than it should",
          not slow, slow)


if __name__ == "__main__":
    # (other seeds: python3 tests/test_privacy.py 4 5)
    seeds = [int(x) for x in sys.argv[1:] if x.isdigit()]
    for one in seeds or SEEDS:
        if seeds or parts.wanted(f"seed-{one}"):
            test_klipper(one)
            test_bambu(one)
            test_history(one)
            test_host_log(one)
    for t in (test_host_log_before_any_printer_answers, test_photos,
              test_backup_says_so, test_kept, test_speed):
        if parts.wanted(t.__name__):
            t()
    print(f"{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
