# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The printer's light, on while a picture is taken ("Turn on light for
pictures"), then as it was.

Klipper's lights (led, neopixel, dotstar...) have a state, color_data: red,
green, blue and white, 0 to 1, for each LED. "On" is white where the light has
it, else red, green and blue: never all four, a strip's power supply may not
manage that (Klipper has no limit for it). Which it has is in Klipper's
configuration (channels()).

What Pushraker sets is marked, so that a light somebody else then sets to full
reads differently and is left alone: a trace (MARK) in a colour the light
doesn't have, which Klipper keeps and nothing shows, or, where it has all
four, white at 0.99.

SET_LED is G-code. While printing, Klipper runs it between two lines of the
file, at once with SYNC=0 (the moves already planned aren't waited for). But
a heat-up, homing or a macro (PRINT_END, all of it) is one command, and
SET_LED runs after it, which can be minutes later. A picture never waits for
that longer than ON_WAIT. A command can't be taken back, so nothing is sent
until Klipper is free (an empty command has run), and the light is looked at
only then: what a macro did to it meanwhile is seen, and a light no picture
waits for any more isn't switched on. Firmware can have a request that waits
for nothing (light_direct in its harness).

A light can also be a plain output pin (output_pin: the Creality Hi, the Qidi
Q2, the Neptune 4). Its value, 0 to 1, stands here as an LED's white. SET_PIN
has no SYNC=0: while printing it takes effect after the moves planned so far, up
to about two seconds later (pin_there() in component.py waits for that). One
that can only be on or off can't be marked; one that dims is set to 0.99.

The light's state from before is also in a small file while Pushraker has it
on, for a restart of Moonraker in between.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from typing import (
    Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, Sequence,
    Tuple)

ON_WAIT = 3.        # a picture waits this long for the light, at most
RUSH_WAIT = .5      # ...one at a print's end, before the printer parks
# The camera's exposure follows the light. Measured on a Snapmaker U1 (24 Dec
# 2026): too bright at 0.3 to 0.5 s, settled at 0.9 s in daylight, in about a
# second from complete darkness
EXPOSURE = 1.
LINGER = 2.         # on this much longer: the next picture is often close
ASK_WAIT = 2.       # the light's state, asked for
CLOSE_WAIT = 2.     # Moonraker closing waits this long for the light
LATE_EVERY = 10.    # a command that may still run: looked at this often
LATE_MAX = 900.     # ...for this long
LATE_SURE = 60.     # ...and a light known to be on by Pushraker, this often
SAME = .004         # a state read back is rounded
MARK = .01

Color = Tuple[float, float, float, float]
Colors = List[Color]
# What the first builds with the light set, in a file they may have left
ALL_FOUR: Color = (1., 1., 1., 1.)

KINDS = ("led", "neopixel", "dotstar", "pca9533", "pca9632")
RX_LIGHT = re.compile(
    r"(?:^|[_\-\s])(?:chamber|cavity|case|(?:case|chamber|cavity)?"
    r"(?:light|lamp)s?)\d*(?:$|[_\-\s])", re.I)

# An output pin can be anything (a fan, a heater's relay): only one whose
# whole name is a light's
PIN = "output_pin"
RX_PIN = re.compile(
    r"(?:(?:case|chamber|cavity|frame|part|bed|top|work|main|printer)[_\-]?)?"
    r"(?:light|lamp|led)s?(?:[_\-]?pin)?\d*", re.I)
# channels() for one: on or off only, or dimmed
ON_OFF, DIMS = "on/off", "dims"


def is_pin(name: str) -> bool:
    return name.partition(" ")[0] == PIN


def _say(what: str, *args: Any) -> None:
    logging.debug("[pushraker] the light for pictures: " + what, *args)


def find(objects: Sequence[str]) -> str:
    """The one light whose name says it lights the printer ("led
    chamber_led", "neopixel caselight", else "output_pin LED"); "" for none,
    or several."""
    got = [o for o in objects if o.partition(" ")[0] in KINDS
           and RX_LIGHT.search(o.partition(" ")[2])] or [
        o for o in objects if is_pin(o)
        and RX_PIN.fullmatch(o.partition(" ")[2])]
    return got[0] if len(got) == 1 else ""


def colors(data: Any) -> Optional[Colors]:
    """Klipper's color_data; None for anything else."""
    try:
        out = [tuple(float(x) for x in c) for c in data]
    except (TypeError, ValueError):
        return None
    return out if out and all(len(c) == 4 for c in out) \
        else None       # type: ignore


def same(a: Optional[Colors], b: Optional[Colors]) -> bool:
    return a is not None and b is not None and len(a) == len(b) and all(
        abs(x - y) <= SAME for p, q in zip(a, b) for x, y in zip(p, q))


def channels(name: str, section: Any, count: int) -> Optional[List[str]]:
    """The colours each LED of a light has ("w", "rgb", "rgbw"), from its
    section of Klipper's configuration (configfile.settings), as Klipper's
    own code reads it; None when that can't be told."""
    if not isinstance(section, dict):
        return None
    kind = name.partition(" ")[0]
    if kind == PIN:
        # (static_value: fixed, Klipper has no command for it)
        return None if section.get("static_value") is not None else \
            [DIMS if section.get("pwm") else ON_OFF] * count
    if kind == "led":
        has = "".join(k for k, pin in zip("rgbw", (
            "red_pin", "green_pin", "blue_pin", "white_pin"))
            if section.get(pin))
        return [has] * count if has else None
    if kind == "neopixel":
        order = section.get("color_order") or "GRB"
        if isinstance(order, str):
            order = [x.strip() for x in order.split(",")]
        each = ["rgbw" if "W" in str(x).upper() else "rgb" for x in order]
        return each * count if len(each) == 1 else \
            each if len(each) == count else None
    if kind == "dotstar":
        return ["rgb"] * count          # (its driver drops white)
    if kind in ("pca9533", "pca9632"):
        return ["rgbw"] * count
    return None


def is_full(now: Colors, has: Optional[List[str]]) -> bool:
    """At its brightest already: white, or red, green and blue, whichever
    the light has."""
    def full(c: Color, h: str) -> bool:
        if h in (ON_OFF, DIMS):
            return c[3] >= .99
        rgb = [x for k, x in zip("rgb", c) if k in h]
        return "w" in h and c[3] >= .99 or bool(rgb) and min(rgb) >= .99
    return all(full(c, h) for c, h in zip(now, has or ["rgbw"] * len(now)))


def on_from(now: Colors, has: Optional[List[str]]) -> Colors:
    """The state to set for a picture, marked as Pushraker's."""
    def lit(c: Color, h: Optional[str]) -> Color:
        # (not known: red, green and blue, unless white is what shines)
        if h is None:
            h = "rgbw" if c[3] > 2 * MARK else "rgb"
        if h in (ON_OFF, DIMS):
            return (0., 0., 0., 1. if h == ON_OFF else 1. - MARK)
        if "w" not in h:
            return (1., 1., 1., MARK)
        for i, k in enumerate("rgb"):
            if k not in h:
                return (MARK if i == 0 else 0., MARK if i == 1 else 0.,
                        MARK if i == 2 else 0., 1.)
        return (0., 0., 0., 1. - MARK)
    return [lit(c, h) for c, h in zip(now, has or [None] * len(now))]


def script(name: str, want: Colors) -> str:
    """The G-code for this state: most LEDs in one command, the others one
    by one, sent to the light with the last."""
    led = name.partition(" ")[2].split(" ")[-1]
    most = max(want, key=want.count)
    each: List[Tuple[Optional[int], Color]] = [(None, most)] + [
        (i + 1, c) for i, c in enumerate(want) if c != most]
    lines = []
    for n, (i, c) in enumerate(each):
        lines.append(
            f"SET_LED LED={led} " + " ".join(
                f"{k}={x:.6g}" for k, x in zip(
                    ("RED", "GREEN", "BLUE", "WHITE"), c))
            + (f" INDEX={i}" if i is not None else "")
            + f" SYNC=0 TRANSMIT={1 if n == len(each) - 1 else 0}")
    return "\n".join(lines)


def pin_script(name: str, want: Colors, section: Any) -> str:
    """The G-code for an output pin's value (its own scale: pwm only)."""
    if not isinstance(section, dict):
        raise RuntimeError("the pin's configuration can't be read")
    scale = float(section.get("scale") or 1.) if section.get("pwm") else 1.
    return f"SET_PIN PIN={name.split()[-1]} VALUE={want[0][3] * scale:.6g}"


class PictureLight:
    """One printer's light. Everything on Moonraker's event loop; nothing
    here blocks it.

    name():         the light's object in Klipper, "" for none
    ask(name):      its color_data now, None when Klipper doesn't answer
    config(name):   its section of Klipper's configuration, None: not read
    send(name, c):  set it; done when Klipper has run the command
    direct():       send doesn't wait for Klipper's G-code
    free():         done when Klipper has run the G-code before it
    ready():        Klipper takes commands
    spawn(coro):    a task of the component's
    store(rec):     the state from before, kept (None: forgotten); load()
    """

    def __init__(self, name: Callable[[], str],
                 ask: Callable[[str], Awaitable[Any]],
                 send: Callable[[str, Colors], Awaitable[Any]],
                 direct: Callable[[], bool],
                 free: Callable[[], Awaitable[Any]], ready: Callable[[], bool],
                 spawn: Callable[[Any], "asyncio.Task[Any]"],
                 store: Callable[[Optional[Dict[str, Any]]], Awaitable[Any]],
                 load: Callable[[], Optional[Dict[str, Any]]],
                 config: Callable[[str], Awaitable[Any]]) -> None:
        self.name, self._ask, self._send = name, ask, send
        self.direct, self.ready, self._spawn = direct, ready, spawn
        self._free, self._config = free, config
        self._store, self._load = store, load
        self._holds = 0         # pictures being taken, or about to be
        self._lock: Optional[asyncio.Lock] = None
        # What was there before Pushraker switched it on: {"light",
        # "before", "set": as Pushraker set it, "sure": the command is
        # known to have run}
        self._rec: Optional[Dict[str, Any]] = None
        self._lit_at = 0.
        self._leaving = False   # being put back now
        self._on: Optional["asyncio.Task[bool]"] = None
        self._on_began = 0.
        self._off: Optional["asyncio.Task[None]"] = None
        self._late: Optional["asyncio.Task[None]"] = None
        self._closed = False
        self._said = ""

    # (made on the loop: Python 3.9 ties a lock to the one it's made on)
    def _turn(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    @property
    def is_on(self) -> bool:
        """On by Pushraker, and staying on while somebody holds it."""
        return self._rec is not None and bool(self._rec["sure"]) and \
            not self._leaving

    @contextlib.asynccontextmanager
    async def on(self, rush: bool = False) -> AsyncIterator[bool]:
        """The light on for what is inside, as far as it can be: whether it
        is. Never fails and never waits long. `rush`: the printer is about
        to park: only a light that is on, or that is set at once."""
        self._holds += 1
        try:
            lit = False
            if not self._closed and (
                    not rush or self.is_on or self.direct()):
                lit = await self._get_on(RUSH_WAIT if rush else ON_WAIT)
                left = self._lit_at + EXPOSURE - time.monotonic()
                if lit and not rush and left > 0:
                    await asyncio.sleep(left)
            _say("a picture%s: the light is %s", " at a print's end"
                 if rush else "", "on" if lit else "not on")
            yield lit
        finally:
            self._holds -= 1
            if not self._holds:
                self._later_off()

    async def _get_on(self, wait: float) -> bool:
        if self.is_on:
            return True
        if self._on is None or self._on.done():
            self._on_began = time.monotonic()
            self._on = self._spawn(self._switch_on())
        # (from when it began: a command Klipper has kept for a while holds
        # up no further picture)
        left = self._on_began + wait - time.monotonic()
        await asyncio.wait({self._on}, timeout=max(0., left))
        return self._on.done() and not self._on.cancelled() and \
            self._on.exception() is None and self._on.result()

    async def _switch_on(self) -> bool:
        async with self._turn():
            if self._rec is not None and self._rec["sure"]:
                return True             # (still on from the last picture)
            name = self.name()
            now = await self._read(name)
            if now is None:
                _say("can't be read")
                return False
            has = await self._channels(name, len(now))
            if has is None and is_pin(name):
                _say("%s: its configuration can't be read, or it is fixed",
                     name)
                return False
            if self._rec is None and is_full(now, has):
                _say("at its brightest already: %s", now)
                return True             # nothing to do, nothing to undo
            began = time.monotonic()
            if not await self._wait_free():
                _say("not switched on: Klipper didn't get free")
                return False
            _say("Klipper free after %.1f s", time.monotonic() - began)
            if not self._holds:
                _say("not switched on: no picture waits any more")
                return False            # the picture went without it
            if not self.direct():
                now = await self._read(name)
                if now is None:
                    return False
            if self._rec is not None:
                # (an earlier command whose end wasn't known)
                if same(now, self._rec["set"]):
                    self._rec["sure"] = True
                    await self._keep()
                    return True
                self._rec = None
            for _ in range(3):
                if is_full(now, has):
                    if self._rec is not None:
                        self._rec = None
                        await self._keep()
                    return True         # nothing to do, nothing to undo
                self._rec = {"light": name, "before": now,
                             "set": on_from(now, has), "sure": False}
                self._maybe = False
                # (kept before the command goes out: it runs even if
                # Moonraker restarts now. Looked at once more after that:
                # the printer may have set the light meanwhile)
                await self._keep()
                again = await self._read(name)
                if again is None:
                    self._rec = None
                    await self._keep()
                    return False
                if same(again, now):
                    break
                now = again
            if self._rec is None:
                return False
            if not await self._set(name, self._rec["set"]):
                # It failed: it may have run
                await self._settle(name)
                return self.is_on
            self._rec["sure"] = True
            self._lit_at = time.monotonic()
            _say("on, %.1f s after it was asked for",
                 self._lit_at - self._on_began)
            await self._keep()
            if not self._holds:
                self._later_off()       # the picture went without it
            return True

    async def _settle(self, name: str) -> None:
        """After a command whose end isn't known: what the light says."""
        if self._rec is None:
            return
        now = await self._read(name)
        if same(now, self._rec["set"]):
            self._rec["sure"] = True
            self._lit_at = time.monotonic()
            await self._keep()
        elif now is not None and not self._maybe:
            self._rec = None
            await self._keep()
        else:
            self._watch()

    # The last command's end isn't known (no answer in time, the connection
    # gone): Klipper may run it yet
    _maybe = False

    async def _set(self, name: str, want: Colors) -> bool:
        self._maybe = False
        if not self.ready():
            return False
        try:
            await self._send(name, want)
            return True
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._maybe = isinstance(e, (asyncio.TimeoutError, OSError)) or \
                not self.ready()
            why = f"{type(e).__name__}: {e}"
            if why != self._said:
                self._said = why
                logging.warning("[pushraker] the light for pictures (%s) "
                                "couldn't be set: %s", name, why)
            return False

    async def _wait_free(self) -> bool:
        """Klipper has run what it had: a command now runs at once."""
        if self.direct():
            return True
        try:
            await self._free()
            return self.ready()
        except asyncio.CancelledError:
            raise
        except Exception:
            return False

    async def _channels(self, name: str, count: int
                        ) -> Optional[List[str]]:
        try:
            return channels(name, await asyncio.wait_for(
                self._config(name), ASK_WAIT), count)
        except asyncio.CancelledError:
            raise
        except Exception:
            return None

    async def _read(self, name: str) -> Optional[Colors]:
        if not name or not self.ready():
            return None
        try:
            return colors(await asyncio.wait_for(self._ask(name), ASK_WAIT))
        except asyncio.CancelledError:
            raise
        except Exception:
            return None

    # -- back as it was --

    def _later_off(self) -> None:
        if self._rec is None and (self._on is None or self._on.done()):
            return
        if self._closed or self._off is not None and not self._off.done():
            return
        self._off = self._spawn(self._off_soon())

    async def _off_soon(self) -> None:
        while self._rec is not None or (
                self._on is not None and not self._on.done()):
            await asyncio.sleep(LINGER)
            if self._holds:
                return              # the next picture: it sees to it
            async with self._turn():
                # (a command Klipper hadn't run yet has, by now)
                if self._holds:
                    return
                if not await self._put_back():
                    return

    async def _put_back(self) -> bool:
        """The light as it was before, if it still is as Pushraker set it.
        False: not now (Klipper doesn't answer); it is kept for when it
        does."""
        rec = self._rec
        if rec is None:
            return True
        if self._holds and not self._closed:
            return False                # after that picture
        if not rec["sure"]:
            self._watch()
            return False
        now = await self._read(rec["light"])
        if now is None:
            self._watch()
            return False
        full = rec["set"]
        if same(now, full) and not self.direct():
            # (a print's end: PRINT_END may have the light off by itself)
            if not await self._wait_free():
                self._watch()
                return False
            if self._holds and not self._closed:
                return False            # after the next picture
            now = await self._read(rec["light"])
            if now is None:
                self._watch()
                return False
        _say("back to %s" if same(now, full) else
             "left alone, somebody changed it (was %s)", rec["before"])
        if same(now, full):
            self._leaving = True
            try:
                if not await self._set(rec["light"], rec["before"]):
                    self._watch()
                    return False
            finally:
                self._leaving = False
        self._rec = None
        await self._keep()
        return True

    def _watch(self) -> None:
        """A command that may still run, looked at again for a while; a
        light that is on and couldn't be put back, until it is."""
        if self._closed or self._late is not None and \
                not self._late.done():
            return
        self._late = self._spawn(self._watch_late())

    async def _watch_late(self) -> None:
        until = time.monotonic() + LATE_MAX
        while self._rec is not None and (
                self._rec["sure"] or time.monotonic() < until):
            await asyncio.sleep(LATE_EVERY if time.monotonic() < until
                                else LATE_SURE)
            if self._holds or self._turn().locked():
                continue
            async with self._turn():
                rec = self._rec
                if rec is None:
                    return
                now = await self._read(rec["light"])
                if now is None:
                    continue
                if same(now, rec["set"]):
                    rec["sure"] = True
                    await self._put_back()
                elif rec["sure"] or not same(now, rec["before"]):
                    self._rec = None    # somebody set it since
                    await self._keep()
        if self._rec is not None and not self._rec["sure"]:
            self._rec = None            # it never ran
            await self._keep()

    # -- a restart in between --

    async def _keep(self) -> None:
        try:
            await self._store(self._rec)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.warning("[pushraker] the light's state wasn't saved: %s",
                            e)

    async def recover(self) -> None:
        """Klipper is ready: a light Pushraker had switched on before a
        restart (Klipper's or Moonraker's), put back."""
        if self._closed:
            return
        # (also while a picture is taken: its light is then this one, put
        # back after it)
        async with self._turn():
            if self._rec is None:
                rec = self._load()
                before = colors((rec or {}).get("before"))
                if not rec or before is None or not rec.get("light"):
                    return
                set_ = colors(rec.get("set"))
                self._rec = {"light": str(rec["light"]), "before": before,
                             "set": set_ if set_ and len(set_) == len(before)
                             else [ALL_FOUR] * len(before),
                             "sure": bool(rec.get("sure"))}
            rec = self._rec
            now = await self._read(rec["light"])
            if same(now, rec["set"]):
                rec["sure"] = True
                await self._put_back()
            elif now is None or not rec["sure"] and same(now, rec["before"]):
                self._watch()
            else:
                self._rec = None
                await self._keep()

    async def close(self) -> None:
        """Moonraker closing: back as it was if that can be done now; else
        at the next start, from the file."""
        self._closed = True
        for task in (self._off, self._late):
            if task is not None and not task.done():
                task.cancel()
        if self._rec is None or not self._rec["sure"]:
            return

        async def now() -> None:
            async with self._turn():
                await self._put_back()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(now(), CLOSE_WAIT)


# -- the file --

def save(path: str, rec: Optional[Dict[str, Any]]) -> None:
    if rec is None:
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(rec, f)
    os.replace(path + ".new", path)


def load(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        return rec if isinstance(rec, dict) else None
    except (OSError, ValueError):
        return None
