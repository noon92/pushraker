#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A stand-in for an MQTT 3.1.1 broker, for the tests: it takes one kind of
client (one that publishes), keeps what is retained, says a client's last
words when its connection breaks, and writes down every packet. Strict: a
packet that isn't as the standard has it ends the connection and is listed
in `wrong`.

  python3 tests/mqtt_broker.py [port]     # login "ha", password "let-me-in"
"""

import socket
import ssl
import struct
import subprocess
import sys
import threading
import time


def certificate(folder, name="broker"):
    """A certificate that signs itself, as most brokers at home have."""
    key, pem = f"{folder}/{name}.key", f"{folder}/{name}.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                    "-nodes", "-keyout", key, "-out", pem, "-days", "2",
                    "-subj", f"/CN={name}"], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return pem, key


class Broker:
    def __init__(self, port=0, user="ha", password="let-me-in", cert=None):
        self.user, self.password = user, password
        self.retained, self.messages = {}, []   # (topic, payload, retain)
        self.kinds, self.wrong, self.logins = [], [], []
        self.acks = True            # False: a message is never confirmed
        self.most = None            # a larger packet: it hangs up
        self.deaf = False           # True: connected to, and never answers
        self.ctx = None
        if cert:
            self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ctx.load_cert_chain(*cert)
        self.conns = []
        self.port = port
        self.start()

    def start(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", self.port))
        self.port = self.sock.getsockname()[1]
        self.sock.listen(20)
        self.up = True
        threading.Thread(target=self._accept, args=(self.sock,),
                         daemon=True).start()

    @property
    def address(self):
        return f"127.0.0.1:{self.port}"

    def cut(self):
        """Every connection broken off."""
        for c in list(self.conns):
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def stop(self, forget=False):
        self.up = False
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        self.cut()
        time.sleep(.1)
        if forget:
            self.retained.clear()

    def of(self, end):
        """The payloads that came to topics with this end."""
        return [p for t, p, _r in list(self.messages) if t.endswith(end)]

    def kept(self, end):
        return next((p for t, p in list(self.retained.items())
                     if t.endswith(end)), None)

    def _accept(self, sock):
        while True:
            try:
                c, _ = sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,),
                             daemon=True).start()

    def _take(self, topic, payload, retain):
        self.messages.append((topic, payload, retain))
        if retain and payload:
            self.retained[topic] = payload
        elif retain:
            self.retained.pop(topic, None)

    def _serve(self, c):
        will, bye = None, False
        try:
            if self.ctx:
                c = self.ctx.wrap_socket(c, server_side=True)
            self.conns.append(c)

            def exact(n):
                out = b""
                while len(out) < n:
                    got = c.recv(n - len(out))
                    if not got:
                        raise EOFError
                    out += got
                return out

            def packet():
                head, size, shift = exact(1)[0], 0, 0
                while True:
                    b = exact(1)[0]
                    size |= (b & 127) << shift
                    shift += 7
                    if not b & 128:
                        return head, exact(size)

            def text(body, at):
                n = struct.unpack("!H", body[at:at + 2])[0]
                assert len(body) >= at + 2 + n
                return body[at + 2:at + 2 + n], at + 2 + n
            head, body = packet()
            assert head == 0x10, "not CONNECT first"
            proto, at = text(body, 0)
            assert proto == b"MQTT" and body[at] == 4
            flags, at = body[at + 1], at + 4
            assert not flags & 1 and flags & 2
            _client, at = text(body, at)
            if flags & 4:
                topic, at = text(body, at)
                said, at = text(body, at)
                will = (topic.decode(), said, bool(flags & 32))
            user = password = b""
            if flags & 128:
                user, at = text(body, at)
            if flags & 64:
                assert flags & 128
                password, at = text(body, at)
            assert at == len(body), "more in CONNECT than it says"
            self.logins.append((user.decode(), password.decode()))
            if self.deaf:
                time.sleep(30)
                return
            if self.user and (user.decode(), password.decode()) != (
                    self.user, self.password):
                will = None
                c.sendall(b"\x20\x02\x00\x05")
                return
            c.sendall(b"\x20\x02\x00\x00")
            while True:
                head, body = packet()
                kind = head >> 4
                self.kinds.append(kind)
                if self.most and len(body) > self.most:
                    return
                if kind == 3:
                    topic, at = text(body, 0)
                    qos = head >> 1 & 3
                    assert qos < 2 and topic and b"#" not in topic \
                        and b"+" not in topic
                    if qos:
                        number = body[at:at + 2]
                        assert number != b"\0\0"
                        at += 2
                    self._take(topic.decode(), body[at:], bool(head & 1))
                    if qos and self.acks:
                        c.sendall(b"\x40\x02" + number)
                elif kind == 12:
                    assert head == 0xC0 and not body
                    c.sendall(b"\xd0\x00")
                elif kind == 14:
                    bye = True
                    return
                else:
                    raise AssertionError(f"packet of kind {kind}")
        except (AssertionError, struct.error, IndexError) as e:
            self.wrong.append(str(e))
        except (OSError, EOFError):
            pass
        finally:
            if c in self.conns:
                self.conns.remove(c)
            if will and not bye:
                self._take(*will)
            try:
                c.close()
            except OSError:
                pass


if __name__ == "__main__":
    b = Broker(int(sys.argv[1]) if len(sys.argv) > 1 else 1883)
    print(b.address, flush=True)
    seen = 0
    while True:
        time.sleep(.2)
        for t, p, r in b.messages[seen:]:
            print(t, len(p) if t.endswith("picture") else p.decode()[:300],
                  "(retained)" if r else "", flush=True)
            seen += 1
