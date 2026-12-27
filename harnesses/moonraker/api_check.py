# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker's Moonraker API check: can this printer's Moonraker do
everything pushraker 0.5 needs over its public API (HTTP and the
websocket), from the printer itself (127.0.0.1) and from the network?

Run it on the printer, over SSH:

  python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/architecture/harnesses/moonraker/api_check.py').read())"

or from another computer: python3 api_check.py <printer's IP>[:port]

What it does: only reads (versions, object lists, webcams, history, files'
metadata, config), and asks before its one change: a line in the printer's
console ("pushraker API check"), to see console lines arrive. Nothing is
saved on the printer except its report, in /tmp. No passwords or keys are
read or shown. Python 3.7 or newer; nothing to install.
"""

import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.error
import urllib.request

REPORT = "/tmp/pushraker-api-check.txt"
lines = []


QUIET = False      # in pushraker's diagnostics: collected, not printed
# An API key or login token (pushraker's diagnostics, for a printer that
# asks for one): sent with every request
EXTRA_HEADERS = {}


def out(s=""):
    if not QUIET:
        print(s)
    lines.append(s)


ANSWER_MAX = 16 * 1024 * 1024


class _Stays(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer: followed, it would take the API key along."""

    def redirect_request(self, *_a, **_k):
        return None


_OPEN = urllib.request.build_opener(_Stays)


def http(base, path, method="GET", body=None, timeout=10):
    """(status, JSON or text) for an HTTP request to Moonraker."""
    data = json.dumps(body).encode() if body is not None else None
    headers = dict(EXTRA_HEADERS)
    if data:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers=headers)
    try:
        with _OPEN.open(req, timeout=timeout) as r:
            raw = r.read(ANSWER_MAX)
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(ANSWER_MAX), e.code
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"
    try:
        return status, json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return status, raw[:200].decode("utf-8", "replace")


class WS:
    """A minimal websocket client (Moonraker's JSON-RPC), standard library
    only: text frames, masked as clients must, pings answered."""

    def __init__(self, host, port, path="/websocket", timeout=10):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
            + "".join(f"{k}: {v}\r\n" for k, v in EXTRA_HEADERS.items())
            + "\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("closed during the handshake")
            head += chunk
        status = head.split(b"\r\n", 1)[0].decode(errors="replace")
        if " 101 " not in status:
            raise ConnectionError(status)
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.next_id = 1
        self.pending = []       # notifications seen while waiting

    def _recv(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        data, self.buf = self.buf[:n], self.buf[n:]
        return data

    def _send(self, opcode, payload):
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(
            b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv_json(self, timeout):
        self.sock.settimeout(timeout)
        message = b""
        while True:
            b1, b2 = self._recv(2)
            opcode, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._recv(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._recv(8))[0]
            payload = self._recv(n)
            if opcode == 0x9:          # ping
                self._send(0xA, payload)
                continue
            if opcode == 0x8:
                raise ConnectionError("closed by Moonraker")
            message += payload
            if b1 & 0x80:
                return json.loads(message.decode("utf-8", "replace"))

    def call(self, method, params=None, timeout=10):
        rid = self.next_id
        self.next_id += 1
        msg = {"jsonrpc": "2.0", "method": method, "id": rid}
        if params is not None:
            msg["params"] = params
        self._send(0x1, json.dumps(msg).encode())
        end = time.time() + timeout
        while time.time() < end:
            d = self.recv_json(max(0.1, end - time.time()))
            if d.get("id") == rid:
                if "error" in d:
                    raise RuntimeError(d["error"].get("message")
                                       or str(d["error"]))
                return d.get("result")
            self.pending.append(d)
        raise TimeoutError(method)

    def wait_for(self, method, seconds):
        """The notifications named method that arrive within seconds."""
        got = [d for d in self.pending if d.get("method") == method]
        end = time.time() + seconds
        while time.time() < end:
            try:
                d = self.recv_json(max(0.1, end - time.time()))
            except socket.timeout:
                break
            self.pending.append(d)
            if d.get("method") == method:
                got.append(d)
        return got

    def close(self):
        try:
            self._send(0x8, b"")
            self.sock.close()
        except Exception:
            pass


results = []


def check(name, ok, detail=""):
    mark = "OK  " if ok is True else ("--  " if ok is None else "FAIL")
    results.append((name, ok))
    out(f"  {mark} {name}" + (f": {detail}" if detail else ""))


def short(v, n=90):
    s = v if isinstance(v, str) else json.dumps(v)
    return s if len(s) <= n else s[:n] + "…"


def run(host, port, local, ask):
    base = f"http://{host}:{port}"
    out(f"Moonraker at {base}" + (" (this printer's own, as Pushraker on "
                                 "the printer would reach it)" if local
                                 else ""))
    out("")
    out("HTTP")
    st, info = http(base, "/server/info")
    if st is None:
        check("reach Moonraker", False, info)
        return
    if st == 401:
        check("without a key or login", False,
              "401: Moonraker doesn't trust this address. Pushraker would "
              "need an API key here (on the printer it can ask Moonraker "
              "for it)")
    else:
        check("without a key or login", st == 200, f"HTTP {st}")
    r = (info or {}).get("result") or {} if isinstance(info, dict) else {}
    out(f"       Moonraker {r.get('moonraker_version', '?')}, API "
        f"{r.get('api_version_string', r.get('api_version', '?'))}, "
        f"Klippy {r.get('klippy_state', '?')}")
    out(f"       components: {', '.join(sorted(r.get('components') or []))}")
    for path, name in (("/printer/info", "printer.info"),
                       ("/server/webcams/list", "webcams"),
                       ("/server/history/list?limit=1", "job history"),
                       ("/server/job_queue/status", "job queue"),
                       ("/machine/proc_stats", "uptime (proc_stats)"),
                       ("/machine/system_info", "system info"),
                       ("/server/config", "Moonraker's config"),
                       ("/server/files/list?root=gcodes", "G-code files"),
                       ("/access/oneshot_token", "one-time token")):
        st, d = http(base, path)
        detail = f"HTTP {st}"
        if path.startswith("/server/history") and st == 200:
            jobs = ((d or {}).get("result") or {}).get("jobs") or []
            if jobs:
                detail += f", last: {jobs[0].get('filename')} " \
                          f"({jobs[0].get('status')})"
        check(name, st == 200 if path != "/access/oneshot_token"
              else (True if st == 200 else None), detail)
    st, d = http(base, "/server/files/list?root=gcodes")
    files = ((d or {}).get("result") or []) if st == 200 else []
    if files:
        name = sorted(files, key=lambda f: -f.get("modified", 0))[0]["path"]
        st, m = http(base, "/server/files/metadata?filename="
                     + urllib.request.quote(name))
        res = (m or {}).get("result") or {} if st == 200 else {}
        check("a file's metadata", st == 200,
              f"{name}: thumbnails {len(res.get('thumbnails') or [])}, "
              f"slicer {res.get('slicer') or '?'}")
    st, d = http(base, "/server/files/config/printer.cfg")
    check("read printer.cfg (for the macros)", st == 200, f"HTTP {st}")

    console = ask("Send one line to the printer's console (\"pushraker API "
                  "check\") to see console lines arrive?")
    out("")
    out("Websocket")
    try:
        ws = WS(host, port)
    except Exception as e:
        check("open the websocket", False, f"{type(e).__name__}: {e}")
        return
    check("open the websocket", True)
    try:
        try:
            r = ws.call("server.connection.identify", {
                "client_name": "pushraker-api-check", "version": "0.5",
                "type": "agent", "url": "https://github.com/noon92/pushraker"})
            check("server.connection.identify", True, short(r))
        except Exception as e:
            check("server.connection.identify", False, str(e))
        try:
            objs = ws.call("printer.objects.list").get("objects") or []
            check("printer.objects.list", True, f"{len(objs)} objects")
            out(f"       {short(' '.join(sorted(objs)), 600)}")
        except Exception as e:
            objs = []
            check("printer.objects.list", False, str(e))
        want = [o for o in ("print_stats", "virtual_sdcard", "toolhead",
                            "extruder", "heater_bed", "display_status",
                            "print_task_config", "box", "filament_rack",
                            "exclude_object", "webhooks")
                if o in objs]
        try:
            r = ws.call("printer.objects.subscribe",
                        {"objects": {o: None for o in want}})
            st = (r or {}).get("status") or {}
            check("printer.objects.subscribe", bool(st),
                  ", ".join(sorted(st)))
            ps = st.get("print_stats") or {}
            out(f"       print_stats: state {ps.get('state')}, file "
                f"{ps.get('filename') or '-'}")
        except Exception as e:
            check("printer.objects.subscribe", False, str(e))
        got = ws.wait_for("notify_status_update", 3)
        check("status updates arrive (notify_status_update)",
              True if got else None,
              f"{len(got)} in 3 s" + ("" if got else
                                      " (none: fine when nothing moved)"))
        try:
            r = ws.call("connection.register_remote_method",
                        {"method_name": "pushraker_api_check"})
            check("connection.register_remote_method (the macros' calls)",
                  True, short(r))
        except Exception as e:
            check("connection.register_remote_method (the macros' calls)",
                  False, str(e))
        for m in ("server.webcams.list", "server.history.list",
                  "server.job_queue.status", "machine.proc_stats",
                  "server.config", "printer.info"):
            try:
                ws.call(m, {"limit": 1} if m == "server.history.list"
                        else None)
                check(m, True)
            except Exception as e:
                check(m, False, str(e))
        if console:
            try:
                ws.call("printer.gcode.script",
                        {"script": "STATUS"})
                got = [d for d in ws.wait_for("notify_gcode_response", 3)
                       if "Klipper state" in json.dumps(d)]
                check("printer.gcode.script and notify_gcode_response",
                      bool(got), "arrived" if got else "not seen in 3 s")
            except Exception as e:
                check("printer.gcode.script", False, str(e))
        else:
            check("console lines", None, "skipped")
        seen = sorted({d.get("method") for d in ws.pending
                       if d.get("method")})
        out(f"       notifications seen: {', '.join(seen) or 'none'}")
    finally:
        ws.close()


def ask_tty(question):
    if not sys.stdin.isatty():
        return False
    try:
        return input(question + " [Y/n] ").strip().lower() in ("", "y",
                                                               "yes")
    except EOFError:
        return False


def own_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))     # nothing is sent
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return ""


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    target = args[0] if args else "127.0.0.1"
    host, _, port = target.rpartition(":") if ":" in target else \
        (target, "", "")
    port = int(port or 7125)
    local = host in ("127.0.0.1", "localhost")
    out(f"Pushraker Moonraker API check, {time.strftime('%Y-%m-%d %H:%M')}")
    out(f"Python {sys.version.split()[0]} on {os.uname().nodename}"
        if hasattr(os, "uname") else f"Python {sys.version.split()[0]}")
    out("")
    run(host, port, local, ask_tty)
    if local:
        ip = own_lan_ip()
        if ip and not ip.startswith("127."):
            out("")
            out(f"The same Moonraker by its network address ({ip}), as "
                "Pushraker on another computer would reach it:")
            st, _ = http(f"http://{ip}:{port}", "/server/info")
            check("from the network, without a key or login (only "
                  "matters for standalone)",
                  st == 200 if st else False,
                  f"HTTP {st}" if st == 200 else
                  f"HTTP {st}: standalone would need an API key" if st
                  else "not reachable")
    bad = [n for n, ok in results if ok is False]
    out("")
    out("Result: " + ("everything Pushraker needs works." if not bad else
                      f"{len(bad)} problem(s): " + "; ".join(bad)))
    try:
        with open(REPORT, "w") as f:
            f.write("\n".join(lines) + "\n")
        print(f"\nSaved to {REPORT}: send it to Pushraker's developer "
              "(nothing private in it: no keys or passwords).")
    except OSError:
        pass


if __name__ == "__main__":
    main()
