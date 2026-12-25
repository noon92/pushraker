#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A stand-in for a self-hosted Obico server, for the tests: the answer of
GET /api/v1/printers/ with every field the real one's PrinterSerializer
gives (backend/api/serializers.py), its rules for alerts, pauses and "not
watching" (backend/app/models/other_models.py, backend/api/
octoprint_views.py), and its signed pictures under /media/.

  python3 tests/obico_server.py [port]     # two printers, token "read-me"
"""

import datetime
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300" + "01" * 64
    + "ffc0000b080001000101011100ffc4001400010000000000000000000000000000"
      "0009ffc40014100100000000000000000000000000000000ffda0008010100003f"
      "0054ffd9")
AGENT_KEY = "5ecre7a6en7t0ken0fthepr1nter"


def iso(at=None):
    at = at or datetime.datetime.now(datetime.timezone.utc)
    return at.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Printer:
    def __init__(self, ident, name):
        self.id, self.name = ident, name
        self.watching = self.agent = self.active = True
        self.hours = 10.
        self.pause = False          # action_on_failure: PAUSE
        self.score = 0.
        self.print = None
        self.picture = f"/media/tsd-pics/tagged/{ident}/7/1.jpg?digest=abc"

    def start(self, ident, filename="Benchy.gcode"):
        self.print = dict(
            id=ident, filename=filename, started_at=iso(), ended_at=None,
            finished_at=None, cancelled_at=None, uploaded_at=None,
            alerted_at=None, alert_acknowledged_at=None, alert_muted_at=None,
            paused_at=None, video_url=None, tagged_video_url=None,
            poster_url=None, alert_overwrite=None, filament_used=None,
            print_time=None, access_consented_at=None, video_archived_at=None,
            need_alert_overwrite=False, need_print_shot_feedback=False,
            printer=dict(id=self.id, name=self.name),
            g_code_file=dict(id=3, filename=filename, user=1, url="x"))

    def alert(self, score=.8):
        """A failure seen: pause_if_needed, or alert_if_needed. Whether it
        paused the print."""
        self.score = score
        paused = self.pause and not self.print["paused_at"]
        if paused:
            self.print["paused_at"] = iso()
        self.print["alerted_at"] = iso()
        return paused

    def reason(self):
        """not_watching_reason."""
        if not self.watching:
            return "AI failure detection is disabled"
        if self.hours < 0:
            return "You have run out of AI Detection Hours"
        if not (self.active and self.print):
            return "Printer is not actively printing"
        if self.print["alert_muted_at"]:
            return "Alerts are muted for current print"
        return None

    def json(self, host):
        return dict(
            id=self.id, name=self.name, created_at=iso(),
            action_on_failure="PAUSE" if self.pause else "NONE",
            watching_enabled=self.watching, not_watching_reason=self.reason(),
            tools_off_on_pause=True, bed_off_on_pause=False,
            retract_on_pause=6.5, lift_z_on_pause=2.5,
            detective_sensitivity=1.0, min_timelapse_secs_on_finish=600,
            min_timelapse_secs_on_cancel=300, auth_token=AGENT_KEY,
            archived_at=None, agent_name="moonraker_obico",
            agent_version="2.1.0",
            pic=dict(img_url=f"http://{host}{self.picture}")
            if self.picture else None,
            status=dict(state=dict(text="Printing", flags=dict(
                printing=self.active))),
            settings=dict(webcam_flipV=False, webcam_rotation=0),
            agent_connected=self.agent, current_print=self.print,
            normalized_p=self.score, relay={})


class Server:
    """answer: a function (handler) in place of the real answer, for a
    server that misbehaves."""

    def __init__(self, port=0, token="read-me"):
        self.token = token
        self.printers = []
        self.answer = None
        self.asked = []             # (method, path, Authorization)
        me = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def send(self, code, data=b"", kind="application/json", **head):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                for k, v in head.items():
                    self.send_header(k.replace("_", "-"), v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                me.asked.append((self.command, self.path,
                                 self.headers.get("Authorization")))
                try:
                    self.reply()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_POST = do_PATCH = do_DELETE = do_PUT = do_GET

            def reply(self):
                if self.path.startswith("/media/"):
                    ok = "digest=abc" in self.path
                    return self.send(200 if ok else 403, JPEG if ok else b"",
                                     "image/jpeg")
                if me.answer is not None:
                    return me.answer(self)
                if self.headers.get("Authorization") != f"Bearer {me.token}":
                    return self.send(403, b'{"detail":"Authentication '
                                     b'credentials were not provided."}')
                if self.path != "/api/v1/printers/":
                    return self.send(404)
                self.send(200, json.dumps([p.json(self.headers["Host"])
                                           for p in me.printers]).encode())

        self.http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.http.daemon_threads = True
        self.port = self.http.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def add(self, ident, name):
        self.printers.append(Printer(ident, name))
        return self.printers[-1]

    def looks(self):
        return [a for a in self.asked if not a[1].startswith("/media/")]

    def close(self):
        self.http.shutdown()
        self.http.server_close()


if __name__ == "__main__":
    s = Server(int(sys.argv[1]) if len(sys.argv) > 1 else 3334)
    s.add(1, "Snapmaker U1").start(7)
    s.add(2, "Martha")
    print(s.url)
    threading.Event().wait()
