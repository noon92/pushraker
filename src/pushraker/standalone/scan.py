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
import ipaddress
import socket
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

import aiohttp

from .. import discover, extensions

# Moonraker's own port, then the web UIs' (their nginx passes /server/ on
# to it): 80, and Creality's Fluidd and Mainsail on 4408 and 4409
MOONRAKER_PORTS = (7125, 80, 4408, 4409)
PROBE_TIMEOUT = 4.
SCAN_TIMEOUT = 1.5
SCAN_PARALLEL = 64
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


def is_ip_address(address: str) -> bool:
    """An IP address, maybe with a port."""
    return split_address(address) is not None


def base_urls(address: str) -> List[str]:
    """Where Moonraker might be for what the user typed: an address with
    a scheme or port as given; a bare address on each MOONRAKER_PORTS."""
    a = address.strip().rstrip("/")
    if "://" in a:
        return [a]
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
                "error": "No answer (timed out): is it on, and the address "
                         "right?"}
    if isinstance(e, aiohttp.ClientConnectorError):
        if isinstance(getattr(e, "os_error", None), socket.gaierror):
            return {"error_kind": "not_found",
                    "error": "That name isn't known on this network: use "
                             "the printer's IP address"}
        return {"error_kind": "refused",
                "error": "Connection refused: nothing answering there"}
    return {"error_kind": "error", "error": s}


async def probe_moonraker(session: aiohttp.ClientSession, address: str,
                          headers: Optional[Dict[str, str]] = None,
                          timeout: float = PROBE_TIMEOUT,
                          ) -> Dict[str, Any]:
    """Moonraker at an address: {"found": True, "protocol": "moonraker",
    "url", "hostname", "klippy_state", "objects", "harness", ...}, or
    {"found": False, "error_kind", "error"} (the first port's reason).
    "login": Moonraker wants an API key or a user's login."""
    first: Dict[str, Any] = {}
    to = aiohttp.ClientTimeout(total=timeout)
    for base in base_urls(address):
        try:
            async with session.get(base + "/server/info", headers=headers,
                                   timeout=to) as r:
                if r.status in (401, 403):
                    return {"found": True, "protocol": "moonraker",
                            "url": base, "login": True,
                            "error_kind": "login",
                            "error": "Authentication needed: an API key, "
                                     "or a user name and password"}
                data = await r.json(content_type=None)
        except Exception as e:
            first = first or _why(e)
            continue
        info = (data or {}).get("result") if isinstance(data, dict) else None
        if not isinstance(info, dict) or not (
                "klippy_state" in info or "components" in info):
            first = first or {"error_kind": "not_moonraker",
                              "error": "Something answers there, but it "
                                       "isn't Moonraker"}
            continue
        out: Dict[str, Any] = {
            "found": True, "protocol": "moonraker", "url": base,
            "login": False,
            "klippy_state": info.get("klippy_state", ""),
            "moonraker": info.get("moonraker_version", "")}
        objects: List[str] = []
        try:
            async with session.get(base + "/printer/objects/list",
                                   headers=headers, timeout=to) as r:
                objects = list((((await r.json(content_type=None))
                                 or {}).get("result") or {})
                               .get("objects") or [])
        except Exception:
            pass
        try:
            async with session.get(base + "/printer/info", headers=headers,
                                   timeout=to) as r:
                pi = ((await r.json(content_type=None)) or {}) \
                    .get("result") or {}
                out["hostname"] = pi.get("hostname", "")
                out["klipper"] = pi.get("software_version", "")
        except Exception:
            pass
        out.update(identify(objects))
        return out
    return dict({"found": False}, **(first or _why(
        RuntimeError("nothing found"))))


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
PROBERS: List[Any] = [("moonraker", probe_moonraker)]


async def probe(session: aiohttp.ClientSession, address: str,
                headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """What's at an address, by each prober in turn."""
    last: Dict[str, Any] = {}
    for _name, fn in PROBERS:
        r = await fn(session, address, headers)
        if r.get("found"):
            return r
        last = last or r
    return last


def network_guess(host_header: str = "") -> str:
    """The network to scan: the one the browser reached this page on
    (its Host header, when it's a private IPv4 address), else this
    machine's own; as a /24."""
    host = host_header.rsplit(":", 1)[0] if host_header.count(":") <= 1 \
        else ""
    for cand in (host, _own_address()):
        try:
            ip = ipaddress.ip_address(cand)
        except ValueError:
            continue
        if ip.version == 4 and ip.is_private and not ip.is_loopback:
            return str(ipaddress.ip_network(f"{ip}/24", strict=False))
    return ""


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
        raise ValueError(f"Give an IPv4 network of at most "
                         f"{2 ** (32 - SCAN_MAX_PREFIX) - 2} addresses, "
                         "like 192.168.1.0/24")
    return net


async def scan(session: aiohttp.ClientSession, network: str,
               log: Optional[Callable[[str], None]] = None,
               timeout: float = SCAN_TIMEOUT,
               progress: Optional[Dict[str, int]] = None
               ) -> List[Dict[str, Any]]:
    """Every printer a prober recognises on a network (192.168.1.0/24),
    sorted by address. progress, when given, is kept up to date as
    {"done": addresses checked, "total": addresses} for the page's bar."""
    net = check_network(network)
    say = log or (lambda _s: None)
    hosts = [str(h) for h in net.hosts()]
    prog = progress if progress is not None else {}
    prog.update(done=0, total=len(hosts))
    say(f"Scanning {len(hosts)} addresses on {net}…")
    sem = asyncio.Semaphore(SCAN_PARALLEL)
    found: List[Dict[str, Any]] = []

    async def one(ip: str) -> None:
        try:
            await probe_one(ip)
        finally:
            prog["done"] += 1

    async def probe_one(ip: str) -> None:
        async with sem:
            for _name, fn in PROBERS:
                try:
                    r = await fn(session, ip, None, timeout)
                except Exception:
                    continue
                if r.get("found"):
                    r["address"] = ip
                    found.append(r)
                    what = r.get("model") or "a printer"
                    say(f"Found {what} ({r['protocol']}) at {ip}")
                    return
    await asyncio.gather(*(one(h) for h in hosts))
    found.sort(key=lambda r: ipaddress.ip_address(r["address"]))
    say(f"Done: {len(found)} found")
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
