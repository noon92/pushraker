# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Finding printers: what's at an address (the add-printer form's Test),
and every printer on a network (Scan).

One prober per way of talking to a printer (PROBERS); each new one
(Bambu's MQTT, say) adds its prober here, and both Test and Scan use it.
A prober answers with what it found, the model when it can tell, and the
harness that fits (the official and installed ones' manifests matched
against what the printer reports), or why it can't connect.
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import ipaddress
import json
import re
import socket
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .. import discover, extensions, i18n, webclient

# Moonraker's own port, then the web UIs' (their nginx passes /server/ on
# to it): 80, and Creality's Fluidd and Mainsail on 4408 and 4409
MOONRAKER_PORTS = (7125, 80, 4408, 4409)
PROBE_TIMEOUT = 4.
SCAN_TIMEOUT = 1.5
SCAN_PARALLEL = 64
# The most that is read of an answer: a scan asks everything in the network,
# and a packed answer can be a thousand times what came over it
ANSWER_MAX = 1024 * 1024
LONG_MAX = 4 * 1024 * 1024      # (Klipper's objects, its configuration)
# A network bigger than this is refused (1022 addresses)
SCAN_MAX_PREFIX = 22


def split_address(address: str) -> Optional[Tuple[str, Optional[int]]]:
    """(IP address, port or None) for what the user typed: 192.168.1.50,
    192.168.1.50:7125, fd00::5 or [fd00::5]:7125. None when it isn't an
    IP address (names aren't accepted, as they often don't resolve from
    where pushraker runs) or the port isn't 1-65535."""
    a = address.strip()
    port: Optional[str] = None
    if a.startswith("["):
        host, _, rest = a[1:].partition("]")
        if rest:
            if not rest.startswith(":"):
                return None
            port = rest[1:]
    elif a.count(":") == 1:
        host, port = a.split(":")
    else:
        host = a
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return None
    if port is None:
        return host, None
    if not port.isdigit() or not 1 <= int(port) <= 65535:
        return None
    return host, int(port)


def bare(address: Any) -> str:
    """What the user typed, as an address: also one copied from the browser
    (http://192.168.1.50:5000/), and localhost, this computer."""
    a = re.sub(r"(?i)^https?://", "", str(address or "").strip())
    return re.sub(r"(?i)^localhost(?=$|:)", "127.0.0.1", a.split("/")[0])


def loopback(address: str) -> bool:
    """Whether it is this computer's own address for itself."""
    split = split_address(address)
    return split is not None and ipaddress.ip_address(split[0]).is_loopback


def is_ip_address(address: str) -> bool:
    """An IP address, maybe with a port."""
    return split_address(address) is not None


# Where a Wi-Fi module in a printer has the printer's serial port: a web
# request there would go to the printer, and at 2323 (ESP-Link) it restarts
# it. Nothing is ever sent there
SERIAL_PORTS = (23, 2323)


def no_web_address(address: str) -> str:
    """Why nothing is asked at this address, "" when it can be."""
    port = (split_address(address) or ("", None))[1]
    return i18n.t("srv.host.probe.serial", port=port) \
        if port in SERIAL_PORTS else ""


def base_urls(address: str) -> List[str]:
    """Where Moonraker might be for what the user typed: an address with
    a scheme or port as given; a bare address on each MOONRAKER_PORTS."""
    a = address.strip().rstrip("/")
    if "://" in a:
        try:
            port = urllib.parse.urlsplit(a).port
        except ValueError:
            return []
        return [a] if port is None or 0 < port < 65536 else []
    hp = split_address(a)
    host, port = hp if hp else (a, None)
    if port:
        # A port given: only that one
        return [f"http://{discover.netloc(host)}:{port}"]
    # No port: each port Moonraker is usually on
    return [f"http://{discover.netloc(host)}" + ("" if p == 80 else f":{p}")
            for p in MOONRAKER_PORTS]


def _why(e: BaseException) -> Dict[str, str]:
    """A failed connection, in words a user can act on."""
    s = f"{type(e).__name__}: {e}"
    if isinstance(e, asyncio.TimeoutError):
        return {"error_kind": "timeout",
                "error": i18n.t("srv.host.probe.timeout")}
    if isinstance(e, webclient.ClientConnectorError):
        if isinstance(e.os_error, socket.gaierror):
            return {"error_kind": "not_found",
                    "error": i18n.t("srv.host.probe.name")}
        return {"error_kind": "refused",
                "error": i18n.t("srv.host.probe.refused")}
    if isinstance(e, ConnectionError) or isinstance(e, OSError) and \
            e.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH,
                        errno.EHOSTDOWN, errno.ETIMEDOUT):
        # (by a printer's own client: nothing around the system's error)
        return {"error_kind": "refused",
                "error": i18n.t("srv.host.probe.refused")}
    if isinstance(e, ValueError):
        # (an answer that isn't Moonraker's: a router's page, Pushraker's own)
        return {"error_kind": "not_moonraker",
                "error": i18n.t("srv.host.probe.other")}
    return {"error_kind": "error", "error": s}


def why_text(e: BaseException) -> str:
    """_why's words alone (no answer, refused...)."""
    return _why(e)["error"]


async def _all_of(r: webclient.ClientResponse, most: int) -> bytes:
    """An answer's whole body, in however many pieces it comes."""
    out = bytearray()
    async for piece in r.content.iter_chunked(16384):
        out += piece
        if len(out) > most:
            raise ValueError("too long")
    return bytes(out)


async def _json(r: webclient.ClientResponse, most: int = ANSWER_MAX) -> Any:
    text = (await _all_of(r, most)).decode("utf-8", "replace").strip()
    return json.loads(text) if text else None


async def probe_moonraker(session: webclient.ClientSession, address: str,
                          headers: Optional[Dict[str, str]] = None,
                          timeout: float = PROBE_TIMEOUT,
                          ) -> Dict[str, Any]:
    """Moonraker at an address: {"found": True, "protocol": "moonraker",
    "url", "hostname", "klippy_state", "objects", "harness", ...}, or
    {"found": False, "error_kind", "error"} (the first port's reason).
    "login": Moonraker wants an API key or a user's login. A redirect isn't
    followed with either: it would go with it."""
    first: Dict[str, Any] = {}
    to = webclient.ClientTimeout(total=timeout)
    for base in base_urls(address):
        try:
            async with session.get(base + "/server/info", headers=headers,
                                   timeout=to,
                                   allow_redirects=not headers) as r:
                if r.status in (401, 403):
                    # Moonraker's refusal is its JSON error; a router's
                    # sign-in page isn't a printer
                    try:
                        body = await _json(r)
                    except Exception:
                        body = None
                    if not (isinstance(body, dict)
                            and isinstance(body.get("error"), dict)):
                        first = first or {
                            "error_kind": "not_moonraker",
                            "error": i18n.t("srv.host.probe.other")}
                        continue
                    return {"found": True, "protocol": "moonraker",
                            "url": base, "login": True,
                            "error_kind": "login",
                            "error": i18n.t("srv.host.probe.login")}
                data = await _json(r)
        except Exception as e:
            first = first or _why(e)
            continue
        info = (data or {}).get("result") if isinstance(data, dict) else None
        if not isinstance(info, dict) or not (
                "klippy_state" in info or "components" in info):
            first = first or {"error_kind": "not_moonraker",
                              "error": i18n.t("srv.host.probe.other")}
            continue
        out: Dict[str, Any] = {
            "found": True, "protocol": "moonraker", "url": base,
            "login": False,
            "klippy_state": info.get("klippy_state", ""),
            "moonraker": info.get("moonraker_version", "")}
        objects: List[str] = []
        try:
            async with session.get(base + "/printer/objects/list",
                                   headers=headers, timeout=to,
                                   allow_redirects=not headers) as r:
                objects = list((((await _json(r, LONG_MAX))
                                 or {}).get("result") or {})
                               .get("objects") or [])
        except Exception:
            pass
        try:
            async with session.get(base + "/printer/info", headers=headers,
                                   timeout=to,
                                   allow_redirects=not headers) as r:
                pi = ((await _json(r)) or {}) \
                    .get("result") or {}
                out["hostname"] = pi.get("hostname", "")
                out["klipper"] = pi.get("software_version", "")
        except Exception:
            pass
        out.update(identify(objects))
        # A camera that's RTSP only (Moonraker's webcams): the FFmpeg
        # plugin is offered with the rest
        try:
            async with session.get(base + "/server/webcams/list",
                                   headers=headers, timeout=to,
                                   allow_redirects=not headers) as r:
                cams = (((await _json(r)) or {})
                        .get("result") or {}).get("webcams") or []
            if any(str(c.get("stream_url") or "").lower().startswith("rtsp")
                   and not str(c.get("snapshot_url") or "")
                   for c in cams if isinstance(c, dict)):
                objects = list(objects) + ["rtsp_camera"]
        except Exception:
            pass
        # Onboarding's question about the plugins for its hardware
        out["plugins"] = extensions.REGISTRY.suggestions(objects, False)
        man = extensions.REGISTRY.manifest(out["harness"]) \
            if out.get("harness") else None
        if man and man.get("model_by"):
            # A harness for several models that tells them apart by a
            # Klipper setting (the Neptune 4's bed size)
            try:
                async with session.get(
                        base + "/printer/objects/query?configfile=settings",
                        headers=headers, timeout=to,
                        allow_redirects=not headers) as r:
                    st = (((await _json(r, LONG_MAX)) or {})
                          .get("result") or {}).get("status") or {}
                out["model"] = extensions.model_by_config(
                    man, (st.get("configfile") or {}).get("settings")) \
                    or out["model"]
            except Exception:
                pass
        return out
    return dict({"found": False}, **(first or _why(
        RuntimeError(i18n.t("srv.host.probe.nothing")))))


def identify(objects: List[str]) -> Dict[str, Any]:
    """The harness that fits a Moonraker printer's Klipper objects."""
    reg = extensions.REGISTRY
    hid = reg.matching_harness(objects, on_printer=False) if objects \
        else None
    man = reg.manifest(hid) if hid else None
    return {"objects": len(objects),
            "harness": hid or "",
            "model": (man or {}).get("name", "") if hid else "",
            "harness_installed": bool(hid) and reg.installed(hid)}


# Every way pushraker can talk to a printer: (protocol, prober)
# Bambu Lab: MQTT over TLS on 8883, its certificate issued by "BBL CA" to
# the printer's serial number, read here without logging in
BAMBU_PORT = 8883
ANNOUNCE_WAIT = 6.    # seconds a scan listens at least, for announcements
BAMBU_MODELS = {"030": "Bambu Lab A1 mini", "039": "Bambu Lab A1",
                "01S": "Bambu Lab P1P", "01P": "Bambu Lab P1S",
                "00M": "Bambu Lab X1 Carbon", "00W": "Bambu Lab X1",
                "03W": "Bambu Lab X1E", "094": "Bambu Lab H2D",
                "093": "Bambu Lab H2S", "22E": "Bambu Lab P2S",
                "20P": "Bambu Lab X2D"}
# The Bambu client's model object for each (bambu_model <key>), which the
# harnesses match (harnesses/bambu/protocol.py MODELS)
BAMBU_KEYS = {"030": "a1_mini", "039": "a1", "01S": "p1p", "01P": "p1s",
              "00M": "x1c", "00W": "x1", "03W": "x1e", "094": "h2d",
              "093": "h2s", "22E": "p2s", "20P": "x2d"}


# ...and by the model code a printer announces itself with (DevModel:
# the scan hears it), for a model whose serial numbers aren't in the
# table above. N6, N7 and O1D as a tester's X2D, P2S and H2D announced
# them; the others are the codes the same printers give in get_version
# (harnesses/bambu/protocol.py PROJECTS)
BAMBU_CODES = {"N1": ("a1_mini", "Bambu Lab A1 mini"),
               "N2S": ("a1", "Bambu Lab A1"),
               "C11": ("p1p", "Bambu Lab P1P"),
               "C12": ("p1s", "Bambu Lab P1S"),
               "N6": ("x2d", "Bambu Lab X2D"),
               "N7": ("p2s", "Bambu Lab P2S"),
               "O1D": ("h2d", "Bambu Lab H2D"),
               "BL-P001": ("x1c", "Bambu Lab X1 Carbon"),
               "BL-P002": ("x1", "Bambu Lab X1"),
               "C13": ("x1e", "Bambu Lab X1E"),
               "O1S": ("h2s", "Bambu Lab H2S"),
               "O1C": ("h2c", "Bambu Lab H2C"),
               "O1C2": ("h2c", "Bambu Lab H2C"),
               "O1E": ("h2d_pro", "Bambu Lab H2D Pro")}


def bambu_identify(serial: str, code: str = "") -> Dict[str, Any]:
    """A Bambu printer's model and the harness that fits it, by its serial
    number, else by the model code it announced (as identify does for
    Klipper's objects)."""
    key = BAMBU_KEYS.get(serial[:3], "")
    model = BAMBU_MODELS.get(serial[:3], "")
    if not key and code.strip().upper() in BAMBU_CODES:
        key, model = BAMBU_CODES[code.strip().upper()]
    out = identify(["bambu_model " + key] if key else [])
    out.pop("objects", None)
    out["model"] = model or "Bambu Lab printer"
    return out


def _cert_names(der: bytes) -> List[str]:
    """The commonName values in a DER certificate, in order (issuer
    first, then subject): each is OID 2.5.4.3 followed by a string."""
    out = []
    i = 0
    oid = bytes([0x06, 0x03, 0x55, 0x04, 0x03])
    while True:
        i = der.find(oid, i)
        if i < 0:
            return out
        j = i + len(oid)
        if j + 2 <= len(der) and der[j] in (0x0C, 0x13, 0x16):
            n = der[j + 1]
            if n < 0x80:
                out.append(der[j + 2:j + 2 + n].decode("utf-8", "replace"))
        i = j


async def has_folder(session: webclient.ClientSession, base: str,
                     path: str, headers: Optional[Dict[str, str]] = None,
                     timeout: float = PROBE_TIMEOUT) -> bool:
    """Whether Moonraker at base has this folder (config/helixscreen:
    HelixScreen is on the printer's screen)."""
    try:
        async with session.get(
                base + "/server/files/directory?path=" + path,
                headers=headers, allow_redirects=not headers,
                timeout=webclient.ClientTimeout(total=timeout)) as r:
            return r.status == 200
    except Exception:
        return False


async def macros_present(session: webclient.ClientSession, base: str,
                         headers: Optional[Dict[str, str]] = None,
                         timeout: float = PROBE_TIMEOUT) -> bool:
    """Whether Klipper at base already has Pushraker's macros (paxx's U1
    firmware brings them; or added before): then adding a printer doesn't
    ask about them. Not when what's there is what removing them left (the
    stub file, Klipper not restarted since). False when unsure."""
    from .. import macros
    try:
        async with session.get(
                base + "/printer/objects/list", headers=headers,
                allow_redirects=not headers,
                timeout=webclient.ClientTimeout(total=timeout)) as r:
            if r.status != 200:
                return False
            objs = ((await _json(r, LONG_MAX)).get("result") or {}
                    ).get("objects") or []
        if macros.MACRO_OBJECT not in objs:
            return False
        async with session.get(
                base + "/server/files/config/" + macros.MACRO_FILE,
                headers=headers, allow_redirects=not headers,
                timeout=webclient.ClientTimeout(total=timeout)) as r:
            if r.status == 200 and macros.STUB_OBJECT not in objs \
                    and macros.is_stub((await _all_of(r, ANSWER_MAX)
                                        ).decode("utf-8", "replace")):
                return False
        return True
    except Exception:
        return False


async def probe_bambu(session: Any, address: str,
                      headers: Optional[Dict[str, str]] = None,
                      timeout: float = PROBE_TIMEOUT) -> Dict[str, Any]:
    """A Bambu Lab printer at an IP address: its serial number and model
    from its MQTT certificate (no login)."""
    split = split_address(address)
    if split is None or (split[1] not in (None, BAMBU_PORT)):
        return {"found": False}
    import ssl
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ctx.maximum_version = ssl.TLSVersion.TLSv1_2
    try:
        _r, w = await asyncio.wait_for(asyncio.open_connection(
            split[0], BAMBU_PORT, ssl=ctx), timeout)
    except Exception as e:
        return dict(_why(e), found=False)
    try:
        der = w.get_extra_info("ssl_object").getpeercert(binary_form=True)
    finally:
        w.close()
    names = _cert_names(der or b"")
    if len(names) < 2 or "BBL" not in names[0]:
        return {"found": False}
    serial = names[-1].strip().upper()
    return dict({"found": True, "protocol": "bambu", "kind": "bambu",
                 "serial": serial, "url": "bambu://" + split[0],
                 "hostname": ""}, **bambu_identify(serial))


# Bambu Lab printers announce themselves (SSDP NOTIFY) every few seconds:
# broadcast to UDP 2021 and multicast to 239.255.255.250:1990. There's no
# search to ask them; the scan listens while it runs.
BAMBU_ANNOUNCE_PORTS = (2021, 1990)
SSDP_GROUP = "239.255.255.250"


def parse_announce(data: bytes) -> Dict[str, str]:
    """The headers of a Bambu announcement, lowercased ({} for others)."""
    try:
        text = data.decode("utf-8", "replace")
    except Exception:
        return {}
    head: Dict[str, str] = {}
    for line in text.split("\r\n")[1:]:
        k, sep, v = line.partition(":")
        if sep:
            head[k.strip().lower()] = v.strip()
    if "devmodel.bambu.com" not in head and \
            "urn:bambulab-com:device:3dprinter" not in head.get("nt", ""):
        return {}
    return head


def announce_entry(ip: str, head: Dict[str, str]) -> Dict[str, Any]:
    """What an announcement tells: the scan's fields for one printer."""
    serial = (head.get("usn") or "").strip().upper()
    return dict({"found": True, "protocol": "bambu", "kind": "bambu",
                 "serial": serial, "url": "bambu://" + ip, "address": ip,
                 "hostname": head.get("devname.bambu.com", ""),
                 "firmware": head.get("devversion.bambu.com", ""),
                 "mode": head.get("devconnect.bambu.com", "")},
                **bambu_identify(serial,
                                 head.get("devmodel.bambu.com", "")))


class _Announcements(asyncio.DatagramProtocol):
    def __init__(self, heard: Dict[str, Dict[str, str]]) -> None:
        self.heard = heard

    def datagram_received(self, data: bytes, addr: Any) -> None:
        head = parse_announce(data)
        if head:
            # Location: the printer's IP. Anything else there (a URL, a
            # name) is not used: the address it came from is
            loc = (head.get("location") or "").strip()
            try:
                ip = str(ipaddress.ip_address(loc))
            except ValueError:
                ip = addr[0]
            self.heard[ip] = head


async def listen_bambu(heard: Dict[str, Dict[str, str]]) -> List[Any]:
    """Start listening for Bambu announcements into heard (ip -> headers).
    Returns the transports to close. A port that can't be opened (in use,
    or no multicast here) is skipped."""
    import socket
    import struct
    loop = asyncio.get_running_loop()
    out = []
    for port in BAMBU_ANNOUNCE_PORTS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", port))
            if port == 1990:
                try:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                                    struct.pack("4s4s",
                                                socket.inet_aton(SSDP_GROUP),
                                                socket.inet_aton("0.0.0.0")))
                except OSError:
                    pass
            sock.setblocking(False)
            t, _ = await loop.create_datagram_endpoint(
                lambda: _Announcements(heard), sock=sock)
            out.append(t)
        except OSError:
            continue
    return out


# Elegoo's Centauri printers (harnesses/elegoo/). Each of their two
# protocols has a question that every such printer answers over UDP without
# a login: (port, what is asked). A Centauri Carbon with newer firmware may
# not answer it: it says what it is by itself to whoever connects to its
# WebSocket
ELEGOO_ASK = ((3000, b"M99999"), (52700, b'{"id": 0, "method": 7000}'))
ELEGOO_PORT = 3030
ELEGOO_LISTEN = 2.5         # seconds it has to say so
ELEGOO_ANSWER = 2.          # ...and to answer who it is
# What they call themselves -> the connector's model key (elegoo_model
# <key>, which the harnesses match) and name (harnesses/elegoo/base.py)
ELEGOO_MODELS = {
    "centauri carbon 2": ("centauri_carbon_2", "Elegoo Centauri Carbon 2"),
    "centauri 2": ("centauri_2", "Elegoo Centauri 2"),
    "centauri carbon": ("centauri_carbon", "Elegoo Centauri Carbon"),
    "centauri": ("centauri", "Elegoo Centauri")}


def elegoo_entry(ip: str, d: Any) -> Dict[str, Any]:
    """The scan's fields for what an Elegoo printer said of itself (an
    answer to ELEGOO_ASK, or its attributes); {} for anything else, and for
    a model Pushraker has no support for (their resin printers)."""
    if not isinstance(d, dict):
        return {}
    r, cc2 = d.get("result"), True
    if not isinstance(r, dict):
        r, cc2 = d.get("Attributes") or d.get("Data"), False
    if not isinstance(r, dict):
        return {}

    def said(name: str) -> str:
        v = str(r.get(name) or "").strip()[:64]
        return v if v.isprintable() else ""
    model = re.sub(r"^elegoo ", "", said(
        "machine_model" if cc2 else "MachineName").lower())
    name = next((m for m in sorted(ELEGOO_MODELS, key=len, reverse=True)
                 if model == m or model.startswith(m + " ")), "")
    if not name:
        return {}
    key, label = ELEGOO_MODELS[name]
    serial = said("sn" if cc2 else "MainboardID")
    out = identify(["elegoo_model " + key])
    out.pop("objects", None)
    out.update(found=True, protocol="elegoo", kind="elegoo", address=ip,
               way="cc2" if cc2 else "sdcp", model=label,
               serial=serial if re.fullmatch(r"[0-9A-Za-z_-]{6,64}", serial)
               else "", url=("elegoo2://" if cc2 else "elegoo://")
               + discover.netloc(ip),
               hostname=said("host_name" if cc2 else "Name"),
               firmware=said("FirmwareVersion"))
    if cc2 and "lan_status" in r:
        # Its LAN Only mode off: it lets nobody in on this network
        out["lan_off"] = str(r["lan_status"]).lower() in ("0", "false")
    return out


class _ElegooAnswers(asyncio.DatagramProtocol):
    """What answered, by address; {} for something else that did (a resin
    printer): it is left alone then."""

    def __init__(self, heard: Dict[str, Dict[str, Any]]) -> None:
        self.heard = heard

    def datagram_received(self, data: bytes, addr: Any) -> None:
        try:
            ip, d = str(addr[0]), json.loads(data[:8192])
        except (ValueError, RecursionError):
            return
        entry = elegoo_entry(ip, d)
        if entry or isinstance(d, dict):
            self.heard[ip] = entry or self.heard.get(ip) or {}


async def ask_elegoo(hosts: List[str], heard: Dict[str, Dict[str, Any]],
                     wait: float, times: int = 2) -> None:
    """Every address asked, the answers into heard (ip -> entry)."""
    loop = asyncio.get_running_loop()
    try:
        t, _ = await loop.create_datagram_endpoint(
            lambda: _ElegooAnswers(heard),
            local_addr=("::" if ":" in hosts[0] else "0.0.0.0", 0))
    except OSError:
        return
    try:
        for _n in range(times):
            for i, ip in enumerate(hosts):
                for port, what in ELEGOO_ASK:
                    t.sendto(what, (ip, port))
                if i % 32 == 31:
                    await asyncio.sleep(.02)
            await asyncio.sleep(wait / times)
            if len(hosts) == 1 and heard:
                return
    finally:
        t.close()


async def probe_elegoo(session: webclient.ClientSession, address: str,
                       headers: Optional[Dict[str, str]] = None,
                       timeout: float = PROBE_TIMEOUT) -> Dict[str, Any]:
    """An Elegoo Centauri printer at an IP address, by what it says of
    itself without a login. (Asked over UDP by Test only: a scan asks every
    address at once.) One that says nothing by itself, as firmware 1.4.49 may
    while idle, is asked over the WebSocket what it is, as its own web page
    asks (Cmd 1, with an empty board id): nothing else is sent, as what it
    doesn't expect can crash the printer's program and the print."""
    split = split_address(address.split("://", 1)[-1])
    if split is None or split[1] not in (None, ELEGOO_PORT, 1883):
        return {"found": False}
    ip = split[0]
    heard: Dict[str, Dict[str, Any]] = {}
    if timeout >= PROBE_TIMEOUT:
        await ask_elegoo([ip], heard, 1.6)
        if heard:
            return next(iter(heard.values())) or {"found": False}

    async def listen(ws: Any) -> Dict[str, Any]:
        async for msg in ws:
            if msg.type != webclient.WSMsgType.TEXT:
                break
            try:
                d = json.loads(re.sub(r"^\d+(?=\{)", "", msg.data))
            except (ValueError, RecursionError):
                continue
            if isinstance(d, dict) and "Attributes" in d:
                return elegoo_entry(ip, d)
        return {}
    ws = says = None
    try:
        ws = await asyncio.wait_for(session.ws_connect(
            f"ws://{discover.netloc(ip)}:{ELEGOO_PORT}/websocket",
            max_msg_size=1 << 20, timeout=min(timeout, ELEGOO_LISTEN)),
            min(timeout, ELEGOO_LISTEN))
        says = asyncio.ensure_future(listen(ws))
        if not (await asyncio.wait({says}, timeout=ELEGOO_LISTEN))[0]:
            await ws.send_str(json.dumps({
                "Id": uuid.uuid4().hex, "Topic": "sdcp/request/",
                "Data": {"Cmd": 1, "Data": {}, "RequestID": uuid.uuid4().hex,
                         "MainboardID": "", "TimeStamp": int(time.time()),
                         "From": 0}}))
        got = await asyncio.wait_for(says, ELEGOO_ANSWER)
    except Exception:
        got = {}
    finally:
        if says is not None:
            says.cancel()
        if ws is not None:
            await ws.close()
    return got or {"found": False}


# Anycubic Kobra: says which printer it is on 18910, without a login,
# whether its LAN mode is on or not (harnesses/anycubic/NOTICE.md: from
# whom that is known). Its model's number -> the Anycubic client's model
# object (harnesses/anycubic/protocol.py MODELS), its name
ANYCUBIC_PORT = 18910
ANYCUBIC_MODELS = {"20024": ("kobra3", "Anycubic Kobra 3"),
                   "20027": ("kobra3_v2", "Anycubic Kobra 3 V2"),
                   "20026": ("kobra3_max", "Anycubic Kobra 3 Max"),
                   "20025": ("kobra_s1", "Anycubic Kobra S1"),
                   "20029": ("kobra_s1_max", "Anycubic Kobra S1 Max"),
                   "20028": ("kobra4", "Anycubic Kobra 4"),
                   "20030": ("kobra_x", "Anycubic Kobra X")}


async def probe_anycubic(session: webclient.ClientSession, address: str,
                         headers: Optional[Dict[str, str]] = None,
                         timeout: float = PROBE_TIMEOUT) -> Dict[str, Any]:
    """An Anycubic printer at an IP address: its model and serial number,
    and "lan": whether its LAN mode is on. Only its address is asked,
    nothing it names; nothing secret it says is passed on."""
    split = split_address(address.split("://", 1)[-1])
    if split is None or split[1] not in (None, ANYCUBIC_PORT):
        return {"found": False}
    try:
        async with session.get(
                f"http://{discover.netloc(split[0])}:{ANYCUBIC_PORT}/info",
                timeout=webclient.ClientTimeout(total=timeout),
                allow_redirects=False) as r:
            d = json.loads(await _all_of(r, 65536)) \
                if r.status == 200 else None
    except Exception:
        return {"found": False}
    if not isinstance(d, dict) or d.get("ctrlType") not in ("lan", "cloud") \
            and "anycubic" not in str(d.get("modelName")).lower():
        return {"found": False}
    key, name = ANYCUBIC_MODELS.get(str(d.get("modelId")), ("", ""))
    said = " ".join(re.sub(r"[^\w .()/+-]", "",
                           str(d.get("modelName") or ""))[:60].split())
    serial = str(d.get("cn") or "").strip()
    out = identify(["anycubic_model " + key] if key else [])
    out.pop("objects", None)
    out.update(found=True, protocol="anycubic", kind="anycubic",
               url="anycubic://" + discover.netloc(split[0]), hostname="",
               model=name or said or "Anycubic printer",
               serial=serial if re.fullmatch(r"[\w-]{4,64}", serial)
               else "", lan=d.get("ctrlType") == "lan" and bool(d.get("token")))
    out["plugins"] = extensions.REGISTRY.suggestions(
        [str(x) for x in (extensions.REGISTRY.manifest(out["harness"])
                          or {}).get("hardware") or []], False)
    if not out["lan"]:
        # (an earlier Kobra 2 answers without either: lan, deskhub)
        out["error"] = i18n.t("srv.host.add.anycubic.lan"
                              if d.get("ctrlType") == "cloud" else
                              "srv.host.add.anycubic.none")
    return out


# OctoPrint: its own port, then the web server's in front of it (OctoPi)
OCTOPRINT_PORTS = (5000, 80)
MARLIN_HARNESS = "marlin_generic"


async def probe_octoprint(session: webclient.ClientSession, address: str,
                          headers: Optional[Dict[str, str]] = None,
                          timeout: float = PROBE_TIMEOUT) -> Dict[str, Any]:
    """OctoPrint at an IP address, by what it answers without a login: the
    description it announces itself with, or its application keys' probe
    (both are plugins that come with it, and either can be off). Whether
    the key in `headers` is right is asked too. A redirect isn't followed:
    the key would go with it."""
    split = split_address(address.split("://", 1)[-1])
    if split is None or split[1] in SERIAL_PORTS:
        return {"found": False}
    to = webclient.ClientTimeout(total=timeout)
    for port in ([split[1]] if split[1] else OCTOPRINT_PORTS):
        base = f"http://{discover.netloc(split[0])}" + (
            "" if port == 80 else f":{port}")
        try:
            async with session.get(
                    base + "/plugin/discovery/discovery.xml", timeout=to,
                    allow_redirects=False) as r:
                body = (await r.content.read(20000)).decode(
                    "utf-8", "replace") if r.status == 200 else ""
            here = "The OctoPrint Project" in body
            if not here:
                async with session.get(base + "/plugin/appkeys/probe",
                                       timeout=to,
                                       allow_redirects=False) as r:
                    here = r.status == 204
        except asyncio.TimeoutError:
            if timeout < PROBE_TIMEOUT:
                break           # (a scan: nobody is there at all)
            continue
        except Exception:
            continue
        if not here:
            continue
        out: Dict[str, Any] = {
            "found": True, "protocol": "octoprint", "kind": "marlin",
            "url": base, "hostname": "", "objects": 0,
            "harness": MARLIN_HARNESS, "model": "OctoPrint",
            "harness_installed": extensions.REGISTRY.installed(
                MARLIN_HARNESS)}
        key = (headers or {}).get("X-Api-Key")
        if key:
            try:
                async with session.get(base + "/api/version", timeout=to,
                                       headers={"X-Api-Key": key},
                                       allow_redirects=False) as r:
                    out["key_ok"] = r.status == 200
            except Exception:
                pass
        return out
    return {"found": False}


# Prusa's printers: PrusaLink, their own web server, on 80. Asked without a
# login it says who it is by its realm (harnesses/prusa/NOTICE.md); which
# model it is only with the password, and from firmware 6.5 on. Its version
# number of a model -> the connector's model object (harnesses/prusa/
# protocol.py MODELS), its name
PRUSA_CHALLENGE = re.compile(r'Digest realm="Printer API", *'
                             r'nonce="([0-9a-f]{16})"'
                             r'(?:, *stale=(?:true|false))?')
PRUSA_MODELS = {
    "1.3.5": ("mk3_5", "Prusa MK3.5"), "1.3.6": ("mk3_5s", "Prusa MK3.5S"),
    "1.3.9": ("mk3_9", "Prusa MK3.9"), "1.3.10": ("mk3_9s", "Prusa MK3.9S"),
    "1.4.0": ("mk4", "Prusa MK4"), "1.4.1": ("mk4s", "Prusa MK4S"),
    "2.1.0": ("mini", "Prusa MINI"),
    "3.1.0": ("xl", "Prusa XL"), "5.1.0": ("xl", "Prusa XL"),
    "3.1.1": ("xl_plus", "Prusa XL+"),
    "7.1.0": ("core_one", "Prusa CORE One"),
    "7.2.0": ("core_one", "Prusa CORE One"),
    "7.10.0": ("core_one_indx", "Prusa CORE One INDX"),
    "8.1.0": ("core_one_l", "Prusa CORE One L"),
    "8.10.0": ("core_one_l_indx", "Prusa CORE One L INDX")}


def prusa_login(password: str, nonce: str, path: str) -> str:
    """PrusaLink's login (a Digest without qop, protocol.py) for a GET."""
    def md5(text: str) -> str:
        return hashlib.md5(text.encode("utf-8")).hexdigest()
    answer = md5(md5(f"maker:Printer API:{password}") + f":{nonce}:"
                 + md5(f"GET:{path}"))
    return (f'Digest username="maker", realm="Printer API", '
            f'nonce="{nonce}", uri="{path}", response="{answer}"')


async def probe_prusa(session: webclient.ClientSession, address: str,
                      headers: Optional[Dict[str, str]] = None,
                      timeout: float = PROBE_TIMEOUT,
                      password: str = "") -> Dict[str, Any]:
    """A Prusa printer at an IP address. With its password: "key_ok",
    whether that is right, its model and its serial number. The password
    is only used once PrusaLink itself has asked for it, and never sent."""
    split = split_address(address.split("://", 1)[-1])
    if split is None or split[1] in SERIAL_PORTS:
        return {"found": False}
    host = discover.netloc(split[0]) + (
        f":{split[1]}" if split[1] not in (None, 80) else "")

    async def ask(path: str, login: str = "") -> Tuple[int, str, Any]:
        """(status, nonce, JSON)"""
        async with session.get(
                f"http://{host}{path}", allow_redirects=False,
                headers={"Authorization": login} if login else {},
                timeout=webclient.ClientTimeout(total=timeout)) as r:
            nonce = next((m.group(1) for m in (
                PRUSA_CHALLENGE.fullmatch(h.strip()) for h in
                r.headers.getall("WWW-Authenticate", [])[:8]) if m), "")
            return r.status, nonce, json.loads(await _all_of(r, 65536)) \
                if r.status == 200 else None
    try:
        status, nonce, _d = await ask("/api/v1/status")
    except Exception:
        return {"found": False}
    if status != 401 or not nonce:
        return {"found": False}
    out = identify([])
    out.pop("objects", None)
    out.update(found=True, protocol="prusa", kind="prusa",
               url="prusa://" + host, hostname="", serial="",
               harness="", model="")
    if not password:
        return out
    try:
        path = "/api/version"
        status, _n, d = await ask(path, prusa_login(password, nonce, path))
        out["key_ok"] = status == 200
        if not out["key_ok"]:
            return out
        key, name = PRUSA_MODELS.get(str(d.get("printer")), ("", "")) \
            if isinstance(d, dict) else ("", "")
        if key:
            known = identify(["prusa_model " + key])
            known.pop("objects", None)
            out.update(known, model=name)
        path = "/api/v1/info"
        _s, _n, d = await ask(path, prusa_login(password, nonce, path))
        serial = str(d.get("serial") or "").strip().upper() \
            if isinstance(d, dict) else ""
        if re.fullmatch(r"[0-9A-Z-]{6,40}", serial):
            out["serial"] = serial
    except Exception:
        pass                # (what is known so far; the client tries again)
    return out


PROBERS: List[Any] = [("moonraker", probe_moonraker),
                      ("bambu", probe_bambu),
                      ("anycubic", probe_anycubic),
                      ("elegoo", probe_elegoo),
                      ("prusa", probe_prusa),
                      ("octoprint", probe_octoprint)]


async def probe(session: webclient.ClientSession, address: str,
                headers: Optional[Dict[str, str]] = None,
                kind: str = "") -> Dict[str, Any]:
    """What's at an address, by each prober in turn. kind "marlin": by
    OctoPrint's first (a computer can have Moonraker as well)."""
    last: Dict[str, Any] = {}
    why = no_web_address(address)
    if why:
        return {"found": False, "error_kind": "serial", "error": why}
    for name, fn in sorted(PROBERS, key=lambda x: not (
            kind == "marlin" and x[0] == "octoprint")):
        # (OctoPrint's key is for OctoPrint alone)
        r = await fn(session, address, headers if kind != "marlin"
                     or name == "octoprint" else None)
        if r.get("found"):
            return r
        last = last or r
    return last


def network_guess(host_header: str = "", saved: str = "",
                  docker: bool = False) -> str:
    """The network to scan, as a /24: the one the browser reached this page
    on (its Host header: a private IPv4 address, or a name that leads to
    one), else this machine's own, or that of the address it was opened at
    before (saved). In a container that one goes first: its own network is
    only Docker's."""
    host = host_header.rsplit(":", 1)[0] if host_header.count(":") <= 1 \
        else ""
    rest = (saved, _own_address()) if docker else (_own_address(), saved)
    for cand in (host, _NAMES.get(host.lower(), ""), *rest):
        try:
            ip = ipaddress.ip_address(cand)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_private and not ip.is_loopback:
            return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    return ""


# The names this page was opened by -> their address
_NAMES: Dict[str, str] = {}


async def learn_name(host_header: str) -> None:
    """Looks up the name the browser reached this page by, once."""
    host = host_header.rsplit(":", 1)[0].lower()
    if ":" in host or host in _NAMES or len(_NAMES) > 20 or \
            not re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,250}", host) or \
            re.fullmatch(r"[0-9.]+", host):
        return
    _NAMES[host] = ""
    try:
        got = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, None, family=socket.AF_INET), 2.)
        _NAMES[host] = str(got[0][4][0])
    except (OSError, asyncio.TimeoutError, IndexError, UnicodeError):
        pass


# The web servers' ports, which pass Moonraker or OctoPrint on
_THROUGH = (None, 80, 443, 4408, 4409)


def same_printer(found: Dict[str, Any], conf: Dict[str, Any]) -> bool:
    """Whether what a scan found is this printer (its conf): the same kind,
    address and port. A computer can have a Moonraker and an OctoPrint."""
    a, b = (urllib.parse.urlsplit(str(x.get("url") or ""))
            for x in (found, conf))
    if (found.get("kind") or "moonraker") != (
            conf.get("connector") or "moonraker"):
        return False
    host = b.hostname or ""
    if found.get("own") and is_ip_address(host) and loopback(host):
        host = a.hostname or ""
    return a.hostname == host and (
        a.port == b.port or a.port in _THROUGH or b.port in _THROUGH)


def _own_address() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))     # no packet is sent
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return ""


def check_network(network: str) -> "ipaddress.IPv4Network":
    """A network one may scan, or ValueError saying why not."""
    try:
        net = ipaddress.ip_network(network.strip(), strict=False)
    except ValueError:
        net = None
    if net is None or net.version != 4 or net.prefixlen < SCAN_MAX_PREFIX:
        raise ValueError(i18n.t(
            "srv.host.scan.network",
            max=2 ** (32 - SCAN_MAX_PREFIX) - 2))
    return net


async def scan(session: webclient.ClientSession, network: str,
               timeout: float = SCAN_TIMEOUT,
               progress: Optional[Dict[str, int]] = None
               ) -> List[Dict[str, Any]]:
    """Every printer a prober recognises on a network (192.168.1.0/24) and
    on this computer ("own": true), sorted by address: each kind that
    answers at an address (Moonraker for one printer, OctoPrint for
    another). progress, when given, is kept up to date as
    {"done": addresses checked, "total": addresses} for the page's bar."""
    net = check_network(network)
    hosts = [str(h) for h in net.hosts()]
    prog = progress if progress is not None else {}
    prog.update(done=0, total=len(hosts))
    started = asyncio.get_running_loop().time()
    sem = asyncio.Semaphore(SCAN_PARALLEL)
    found: List[Dict[str, Any]] = []
    heard: Dict[str, Dict[str, str]] = {}
    listening = await listen_bambu(heard)
    elegoos: Dict[str, Dict[str, Any]] = {}
    asking = asyncio.ensure_future(ask_elegoo(hosts, elegoos, 4.))

    async def elegoo_here(session: webclient.ClientSession, ip: str,
                          headers: Any, timeout: float) -> Dict[str, Any]:
        # (what answered over UDP needs no connection)
        await asyncio.wait([asking])
        return {"found": False} if ip in elegoos else \
            await probe_elegoo(session, ip, headers, timeout)

    async def one(ip: str) -> None:
        try:
            await probe_one(ip)
        finally:
            prog["done"] += 1

    async def probe_one(ip: str) -> None:
        async with sem:
            # (the others together: an address nobody has takes no longer
            # than it did with one of them)
            probers = [elegoo_here if name == "elegoo" else fn
                       for name, fn in PROBERS]
            for some in (probers[:1], probers[1:]):
                for r in await asyncio.gather(
                        *(fn(session, ip, None, timeout) for fn in some),
                        return_exceptions=True):
                    if isinstance(r, dict) and r.get("found"):
                        r["address"] = ip
                        found.append(r)

    # This computer too, whatever network is scanned: also what only
    # answers here (127.0.0.1). By its network address where that answers:
    # other devices open its links
    own = _own_address()
    here = [x for x in ("127.0.0.1", own) if x and x not in hosts]
    try:
        await asyncio.gather(*(one(h) for h in hosts),
                             *(probe_one(h) for h in here))
        # Announcements come every few seconds: give them time to arrive
        if listening:
            await asyncio.sleep(max(0., ANNOUNCE_WAIT - (
                asyncio.get_running_loop().time() - started)))
    finally:
        for t in listening:
            t.close()
    for r in found:
        if r["address"] in ("127.0.0.1", own):
            r["own"] = True
    by_net = {r["protocol"] for r in found if r["address"] == own}
    if own != "127.0.0.1":
        found[:] = [r for r in found if r["address"] != "127.0.0.1"
                    or r["protocol"] not in by_net]
    # What the announcements add: the printer's own name, firmware and
    # mode for those found, and Bambus the address scan missed (another
    # subnet, or a slow reply)
    by_ip = {r["address"]: r for r in found
             if r.get("protocol") != "octoprint"}
    for ip, head in heard.items():
        entry = announce_entry(ip, head)
        if ip in by_ip and by_ip[ip].get("protocol") == "bambu":
            for k in ("hostname", "firmware", "mode"):
                if entry[k]:
                    by_ip[ip][k] = entry[k]
        elif ip not in by_ip and entry["serial"]:
            found.append(entry)
    # The Elegoo printers that answered
    await asyncio.wait([asking])
    for ip, entry in elegoos.items():
        if entry and ip not in by_ip:
            found.append(entry)
    def order(r: Dict[str, Any]) -> Tuple[int, int]:
        # (an IPv6 address among IPv4 ones can't be compared: by kind,
        # then address; one that isn't an address at all, last)
        try:
            ip = ipaddress.ip_address(r["address"])
            return (ip.version, int(ip))
        except ValueError:
            return (9, 0)
    found.sort(key=order)
    return found


def host_of(url: str) -> str:
    return urllib.parse.urlsplit(url).hostname or ""


def address_of(url: str) -> str:
    """A printer's address as the user types it: its IP, with :port when
    Moonraker isn't on its usual 7125."""
    u = urllib.parse.urlsplit(url)
    host = u.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{u.port}" if u.port and u.port != 7125 else host
