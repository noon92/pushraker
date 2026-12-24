#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The backup and the notification file that a released version makes, by
that version's own code (from its git tag), for tests/test_old_files.py:

  python3 tests/gen_upgrade_files.py v0.5.0b2 [more tags]

writes tests/fixtures/upgrade/<tag>/backup.json, notification.json (none
before 0.4, which had no such files) and sent.json: what that version did
with those settings (where each notification went, the Web UI's address).
Run it once for each new release. Every address and token in it is made up,
and nothing is sent: the old code only checks, saves and exports."""

import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "fixtures", "upgrade")
MODEL = "Snapmaker U1"

# One push service for each release, so that all of them are tried
PUSH = {
    "ntfy": {"server": "https://ntfy.example.com:8443", "topic": "tank",
             "auth": "token", "secret": "tk_" + "a" * 16},
    "gotify": {"gotify_server": "https://g.example.com/sub",
               "secret": "A" * 15},
    "pushover": {"pushover_user": "u" * 30, "pushover_device": "phone",
                 "secret": "a" * 30},
    "telegram": {"telegram_chat": "-1001234567",
                 "secret": "123456789:" + "A" * 35},
    "discord": {"discord_mention": "everyone", "secret":
                "https://discord.com/api/webhooks/123456789012/" + "b" * 68},
    "discord_dm": {"discord_user": "123456789012",
                   "secret": "M" * 24 + "." + "g" * 6 + "." + "h" * 27},
}
SERVICE = {"v0.3.7.1": "ntfy", "v0.4": "discord", "v0.4.1": "telegram",
           "v0.4.2": "gotify", "v0.4.3": "pushover", "v0.4.4.1":
           "discord_dm", "v0.4.5": "ntfy", "v0.4.6": "discord",
           "v0.4.7": "telegram", "v0.4.8": "ntfy"}
EMAIL = {"email_host": "smtp.example.com", "email_port": 465,
         "email_security": "ssl", "email_username": "me@example.com",
         "email_password": "e" * 12, "email_from": "me@example.com",
         "email_to": "a@example.com, b@example.com"}
HOOK = "https://hook.example.com/x?y=1"


def settings(tag):
    """The settings the files are made of: as different from the defaults
    as every one of these versions could have them."""
    s = {
        "enabled": True, "name": "Tank 3.1", "timezone": "Europe/Berlin",
        "layers_complete": 3, "complete_objects": "once",
        "filament_low_percent": 20, "driver_temp": 90, "report_interval": 15,
        "console": "failures", "progress_marks": "25,75",
        "rows": {
            "resumed": {"enabled": True, "priority": "low", "email": True},
            "complete": {"enabled": True, "priority": "high", "email": True},
            "progress": {"enabled": True, "priority": "min", "email": False},
            "paused": {"enabled": False, "priority": "high", "email": True},
            "started": {"enabled": False, "priority": "default",
                        "email": False}},
        "templates": {
            "complete": {"title": "Fertig {{ machine.name }}",
                         "contents": "a\\b # c; d\nzwei: {{ job.file }}",
                         "image": "render"},
            "started": {"image": "none", "camera": "case"}},
        "custom": [{"name": "Hot", "enabled": True, "priority": "max",
                    "email": True, "title": "T # {{ machine.name }}",
                    "when": "printer.extruder.temperature > 200",
                    "contents": "x\ny", "repeat": "job"}]}
    if tag in SERVICE:
        kind = SERVICE[tag]
        s.update(PUSH[kind], provider=kind, push_enabled=True,
                 email_enabled=True, webhook_enabled=True, webhook_url=HOOK,
                 printer_url="https://u1.tail.example.com:8443/ui", **EMAIL)
        return s
    # Destinations, each notification with its own
    s["destinations"] = [dict(p, id=f"d{n}", type=kind, name=f"My {kind}")
                         for n, (kind, p) in enumerate(PUSH.items(), 1)] + [
        dict(EMAIL, id="d7", type="email", name="Mail"),
        {"id": "d8", "type": "webhook", "name": "Hook", "webhook_url": HOOK}]
    s["dest_channels"] = {"d1": "tank2", "d7": "x@example.com"}
    s["remote_host"] = "u1.tail.example.com"
    s["buttons"] = {"slots": [{"kind": "ui", "path": ":8443/ui"},
                              {"kind": "camera"}, {"kind": "auto"}],
                    "fault": {"kind": "auto"}}
    s["progress_values"] = "10,50,90"
    ids = [d["id"] for d in s["destinations"]]
    for n, r in enumerate(s["rows"].values()):
        r["to"] = ids[n:n + 3] if r["enabled"] else []
    s["custom"][0]["to"] = ["d1", "d8"]
    return s


def make(src, work, tag, out):
    """In a process of its own, with that version's code."""
    import socket

    def no(*a, **k):
        raise OSError("no network here")
    socket.socket.connect = socket.getaddrinfo = no
    sys.path.insert(0, os.path.join(src, "src"))
    import inspect
    from pushraker import __version__ as version
    from pushraker import settings as st
    assert st.__file__.startswith(src), st.__file__
    known = inspect.signature(st.Env.__init__).parameters
    env = st.Env(**{k: v for k, v in {
        "cameras": {"case": {"snapshot": "http://127.0.0.1/c",
                             "stream": "/webcam/"}},
        "name": "Printer", "preprint": True, "local_ip": "10.0.0.5",
        "spoolman_url": "http://10.0.0.9:7912",
        "printer_host": "10.0.0.5"}.items() if k in known})
    store = st.Store(os.path.join(work, "config"), work, "Printer")
    os.makedirs(os.path.join(work, "config"))
    store.save(st.validate(settings(tag), store.load(), env))
    s = store.load()
    day = "2026-12-01T10:00:00"
    if hasattr(st, "backup_file"):
        backup = st.backup_file(
            [st.backup_printer(s, version, MODEL, list(st.BACKUP_PARTS))],
            st.backup_destinations(s), version, day)
    else:
        backup = st.backup(s, version, day, **(
            {"model": MODEL} if "model" in inspect.signature(
                st.backup).parameters else {}))
    files = {"backup": backup}
    if hasattr(st, "notification_export"):
        rid = "progress"
        n = {k: s["rows"][rid][k] for k in ("enabled", "priority", "email")}
        n.update({k: v for k, v in st.template(s, rid).items()
                  if k in st.FILE_TEMPLATE_FIELDS})
        n.update({k: s[k] for k in st.ROW_OPTIONS[rid]})
        files["notification"] = st.notification_export(
            st.notification_values(s, "stock", rid, n), "stock", rid,
            version, MODEL)
    if hasattr(st, "row_to"):
        names = {d["id"]: d["name"] for d in s["destinations"]}
        to = {r: [names[x] for x in st.row_to(s, s["rows"][r], r)]
              for r in s["rows"]}
        to["custom_Hot"] = [names[x] for x in st.row_to(s, s["custom"][0])]
    else:
        by = {"push": st.push_rows(s, env), "email": st.email_rows(s, env),
              "webhook": st.webhook_rows(s, env)}
        to = {r: [k for k in by if r in by[k]] for r in s["rows"]}
        c = s["custom"][0]      # (its own line in what is sent)
        to["custom_Hot"] = [k for k, on in (
            ("push", c["enabled"]), ("email", c["email"]),
            ("webhook", c["enabled"] or c["email"])) if on and by[k]]
    files["sent"] = {"to": to, "printer_url": s["printer_url"]}
    text = json.dumps(files)
    secrets = [p["secret"] for p in PUSH.values()] + [
        EMAIL["email_password"], HOOK]
    assert not any(x in text for x in secrets), "a secret in the file"
    os.makedirs(out, exist_ok=True)
    for name, data in files.items():
        with open(os.path.join(out, name + ".json"), "w",
                  encoding="utf-8") as f:
            json.dump(data, f, indent=1, ensure_ascii=False)
            f.write("\n")


def main():
    for tag in sys.argv[1:]:
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src")
            tar = subprocess.run(["git", "-C", ROOT, "archive", tag, "src"],
                                 capture_output=True, check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(tar)) as t:
                t.extractall(src)
            subprocess.run([sys.executable, os.path.abspath(__file__),
                            "--make", src, os.path.join(d, "work"), tag,
                            os.path.join(OUT, tag)], check=True)
        print(tag)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--make"]:
        make(*sys.argv[2:6])
    elif len(sys.argv) < 2:
        sys.exit(__doc__)
    else:
        main()
