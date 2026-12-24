# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Away from home with Tailscale (standalone): each printer reached from
the tailnet through the computer Pushraker runs on, with no Tailscale on
the printer and no proxy.

The computer is a Tailscale subnet router for each printer's address
alone, as a 4via6 route (https://tailscale.com/kb/1201/4via6-subnets): a
site number of the user's choosing gives every printer an IPv6 address
of its own, and MagicDNS a name, `192-168-0-215-via-7`. Another network
with the same addresses (a friend's Wi-Fi) never collides with it.

Pushraker works out the routes and names itself (via6, via_name), and,
when Tailscale's own socket is reachable (Docker: the host's
/var/run/tailscale mounted), adds them to the computer's advertised
routes (LocalAPI). Otherwise the page shows the command to run. Approval
(the admin console, or an autoApprovers rule), IP forwarding (Linux) and
MagicDNS are the user's, once.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import aiohttp

from .. import i18n

SOCKET = os.environ.get("PUSHRAKER_TAILSCALE_SOCKET",
                        "/var/run/tailscale/tailscaled.sock")
# 4via6: fd7a:115c:a1e0:b1a:0:<site>:<IPv4 as two 16-bit groups>
VIA_PREFIX = "fd7a:115c:a1e0:b1a:0:"
SITE_MAX = 65535
SITE_FIRST = 100    # the lowest one picked at random (any 1+ can be typed)
# Older versions have a security problem with subnet routes (TS-2026-011)
MIN_VERSION = (1, 102, 3)
TIMEOUT = 5


def via6(site: int, ipv4: str) -> str:
    """The 4via6 route (/128) for one printer's IPv4 address."""
    if not 0 <= int(site) <= SITE_MAX:
        raise ValueError(f"site number 0 to {SITE_MAX}")
    ip = ipaddress.IPv4Address(ipv4)
    n = int(ip)
    addr = ipaddress.IPv6Address(
        f"{VIA_PREFIX}{int(site):x}:{n >> 16:x}:{n & 0xFFFF:x}")
    return f"{addr.compressed}/128"


def via_name(site: int, ipv4: str) -> str:
    """Its MagicDNS name: Q-R-S-T-via-X."""
    ipaddress.IPv4Address(ipv4)
    return f"{ipv4.replace('.', '-')}-via-{int(site)}"


def is_via(route: str) -> bool:
    return str(route).lower().startswith(VIA_PREFIX)


def version_ok(version: str) -> bool:
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version or "")
    return bool(m) and tuple(int(x) for x in m.groups()) >= MIN_VERSION


# The computer's advertised routes, one per line, without the exit node's
# (0.0.0.0/0, ::/0: the exit node setting keeps those)
READ_ROUTES = (
    "tailscale debug prefs"
    " | awk '/\"AdvertiseRoutes\": *null/{exit} /\"AdvertiseRoutes\"/{f=1}"
    " f{print} f&&/\\]/{exit}'"
    " | grep -oE '[0-9a-f:.]+/[0-9]+'"
    " | grep -vxE '0\\.0\\.0\\.0/0|::/0'")


def site_prefix(site: int) -> str:
    return f"{VIA_PREFIX}{int(site):x}:"


def command_rest(site: int, old_sites: List[int] = ()) -> str:
    """The command after its ROUTES= line (the page fills that in from the
    printers ticked). Pushraker's routes of this site and of the site
    numbers it had before are dropped first."""
    drop = "|".join(site_prefix(n) for n in dict.fromkeys(
        [int(site)] + [int(x) for x in old_sites]))
    return ('tailscale set --advertise-routes="$( { '
            f"{READ_ROUTES} | grep -vE '^({drop})'; "
            "echo \"$ROUTES\" | tr , '\\n'; }"
            ' | grep . | sort -u | paste -sd, - )"'
            f' && echo "Advertised now:" && {{ {READ_ROUTES} || echo none; }}')


def commands(routes: List[str], site: int,
             old_sites: List[int] = ()) -> str:
    """What to run on the computer when Pushraker can't reach Tailscale.
    `set --advertise-routes` replaces the whole list, so the command reads
    the routes advertised now, drops this site's earlier ones (Pushraker's)
    and adds these: the computer's own routes and exit node stay. Then it
    prints what's advertised."""
    return f'ROUTES="{",".join(routes)}"\n' + command_rest(site, old_sites)


# Ports tried by Test: an answer on any (even a refusal) means the printer
# was reached through the route
TEST_PORTS = (80, 7125, 8883, 990)


async def reach(route: str, port: Optional[int] = None,
                timeout: float = 3) -> Tuple[bool, str]:
    """Whether a printer answers on its 4via6 address (the route without
    /128): a TCP connection, or a refusal, on its UI port or a printer
    port. Like a ping, without needing ping."""
    addr = route.split("/")[0]
    ports = [port] if port else []
    ports += [p for p in TEST_PORTS if p not in ports]
    last = i18n.t("srv.host.ts.no_answer")
    for p in ports:
        try:
            _r, w = await asyncio.wait_for(
                asyncio.open_connection(addr, p), timeout)
            w.close()
            return True, f"answered on port {p}"
        except ConnectionRefusedError:
            return True, f"answered (port {p} closed)"
        except asyncio.TimeoutError:
            last = i18n.t("srv.host.ts.no_answer")
            break       # no route: every port would time out the same way
        except OSError as e:
            last = e.strerror or str(e)
            break
    return False, last


class LocalAPI:
    """Tailscale's own API on the computer (the socket the tailscale
    command uses). Needs the socket and the right to write to it (root,
    or Tailscale's operator)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path = path or SOCKET

    @property
    def present(self) -> bool:
        return os.path.exists(self.path)

    async def _call(self, method: str, path: str,
                    body: Optional[Dict[str, Any]] = None) -> Any:
        conn = aiohttp.UnixConnector(path=self.path)
        async with aiohttp.ClientSession(
                connector=conn,
                timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as s:
            async with s.request(
                    method, "http://local-tailscaled.sock/localapi/v0/" + path,
                    data=None if body is None else json.dumps(body),
                    headers={"Content-Type": "application/json"}) as r:
                text = await r.text()
                if r.status >= 400:
                    raise RuntimeError(f"Tailscale: {r.status} "
                                       f"{text.strip()[:200]}")
                return json.loads(text) if text.strip() else None

    async def status(self) -> Dict[str, Any]:
        d = await self._call("GET", "status?peers=false") or {}
        tn = d.get("CurrentTailnet") or {}
        return {"version": str(d.get("Version") or ""),
                "state": str(d.get("BackendState") or ""),
                "tailnet": str(tn.get("Name") or ""),
                "magicdns": bool(tn.get("MagicDNSEnabled")),
                "suffix": str(tn.get("MagicDNSSuffix")
                              or d.get("MagicDNSSuffix") or "")}

    async def routes(self) -> List[str]:
        d = await self._call("GET", "prefs") or {}
        return [str(r) for r in d.get("AdvertiseRoutes") or []]

    async def set_routes(self, routes: List[str]) -> List[str]:
        d = await self._call("PATCH", "prefs", {
            "AdvertiseRoutesSet": True, "AdvertiseRoutes": routes}) or {}
        return [str(r) for r in d.get("AdvertiseRoutes") or []]
