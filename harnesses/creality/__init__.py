# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Creality's own firmware (the Hi; its CFS is the `box` object, the spool
holder's RFID reader `filament_rack`). Its layers need nothing here: the
generic Printer reads virtual_sdcard's layer fields, which Creality's
Klipper adds.

The model, in this order:
1. Klipper's hostname, "Creality <model>-<last 4 hex of the MAC>" ("Creality
   Hi-A1B2"): Creality's default, the model's own name as Creality writes
   it, almost always left as it is.
2. A printer renamed in Creality's UI: Creality's model code in its
   system_config.json (device_info.model_str), looked up in MODEL_CODES
   (kept minimal).
3. "Creality printer".
"""

from __future__ import annotations
import asyncio
import json
import os
import logging
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from typing import Any, Dict, Optional, Sequence, Tuple

from pushraker import lowprio
from pushraker.printers import Frame, Printer

try:
    from pushraker.i18n import extension
    T = extension("creality")
except ImportError:
    # A Pushraker from before languages: in English
    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)


def _let_go(ws: Any) -> None:
    """Closed, and read to its end: Tornado's own reading waits for ever
    behind two messages that nobody takes."""
    ws.close()

    async def rest() -> None:
        while await ws.read_message() is not None:
            pass
    asyncio.ensure_future(rest())


def _unwanted(coming: Any) -> None:
    """Given up on while it was being made: Tornado goes on connecting."""
    if not coming.cancelled() and coming.exception() is None:
        _let_go(coming.result())


class Words:
    """An attribute whose texts are looked up each time it's read: in the
    language Pushraker is in then."""

    def __init__(self, read: Any) -> None:
        self.read = read

    def __get__(self, obj: Any, owner: Any = None) -> Any:
        return self.read()


RX_HOSTNAME = re.compile(r"(Creality [A-Za-z0-9 +]+?)-[0-9A-Fa-f]{4}")
# Where Creality's firmware keeps system_config.json: the Hi (and its
# OpenWrt kin) under /mnt/UDISK, the K1 family under /usr/data
SYSTEM_CONFIGS = ("/mnt/UDISK/creality/userdata/config/system_config.json",
                  "/usr/data/creality/userdata/config/system_config.json")
# Creality model codes (device_info.model_str). Only codes seen first-hand
# or in a reliable source, with where:
MODEL_CODES: Dict[str, str] = {
    # The Hi's own system_config.json (model 1013) and its Klipper config
    # folder F018_CR4NU200360C20, on a Hi, 2026-11-21
    "F018": "Creality Hi",
}


# The camera (WebRTC only, no snapshot address; findings-rev4). Creality's
# `capture 0` makes cam_app append one H.264 frame to the timelapse file;
# the firmware's own ffmpeg decodes it.
CAPTURE = "/usr/bin/capture"
# Creality's own live view (WebRTC): a page at / on port 8000 that plays the
# camera in a plain browser (the Hi; confirmed on one, 2026-11-21). The
# notification's Live Camera link, on the UI link's host
WEBRTC = "/usr/bin/webrtc_local"
LIVE_STREAM = ":8000/"
TIMELAPSE = "/mnt/UDISK/timelapse/main_output.h264"
# delay_image.switch: Creality's timelapse on (1) or off (0); read by its
# Klipper (virtual_sdcard.get_delay_photography_info) for every capture
# Power loss recovery (Creality.interrupted_print)
PLR_RECORD = ("/mnt/UDISK/creality/userdata/config/print_file_name.json",
              "/usr/data/creality/userdata/config/print_file_name.json")
PLR_WAIT = 90.
# (more print time than a new print has as it starts, seconds)
PLR_WENT_ON = 5.
PRINT_REFER = "/mnt/UDISK/creality/userdata/config/user_print_refer.json"
# Creality's master-server turns the frames into the timelapse video when a
# print ends (`ffmpeg -framerate 15 -i main_output.h264 -vcodec copy ...
# .mp4`; its log, 30 prints on a Hi, July-November 2026): 0.4-0.7 s
# after "print state = complete", 8-26 s after a cancel (once the cancel
# macro is done), taking 1.5-6.2 s. No capture burst at the end (its
# Klipper's END_PRINT burst, virtual_sdcard.check_end_print, is commented
# out). For VIDEO_SETTLE seconds after a print, pushraker's capture waits
# for that assembly: after a complete, ASSEMBLY_DUE for it to start, then
# ASSEMBLY_MAX at most for it to end (still running: the last frame, read
# only); and the file is put back only if no assembly started meanwhile.
VIDEO_SETTLE = 60.
ASSEMBLY_DUE = 3.
ASSEMBLY_MAX = 15.
TAIL_BYTES = 2 * 1024 * 1024
DECODE_TIMEOUT = 5.
# `capture` signals cam_app through a FIFO: the frame may land after it
# returns. The file is read and restored once its size has held this long
SETTLE_STEADY = 0.3
SETTLE_MAX = 3.
# How long a file that should grow is given to start growing
SETTLE_GROW = 1.5
# One picture at a time per printer (Creality._lock: two notifications at
# once would interleave their captures and restores), and one taken this
# recently is reused
REUSE = 5.
# Creality's master-server runs `capture 0` itself at every layer change
# (its log: 0.1-0.8 s after the change; the frame lands up to ~1.2 s after
# that), the same moment pushraker's layer notifications fire. During a
# print with Creality's timelapse on, pushraker takes its own frame too
# (fresh, not the last layer's), but not alongside Creality's: it waits
# until LAYER_HOLD seconds after a layer change, with no `capture` running
# and the file settled, FRAME_WAIT at most, then goes.
LAYER_HOLD = 2.
FRAME_WAIT = 4.
CAMERA_NAME = "Printer camera"
# The live stream (findings-rev5): cam_app sends every frame of the camera's
# own H.264 (1280x720, 15 fps, a keyframe each second; SPS, PPS, IDR) to up
# to 6 clients of this Unix socket, each its own copy: the live page
# (webrtc_local) and Creality's cloud view read it. pushraker reads one
# keyframe as one more client and leaves: nothing written anywhere. cam_app
# sends blocking, so the read never pauses and always ends within
# STREAM_LIMIT seconds (tested on a Hi with the live page playing:
# keyframe in 0.07-0.62 s, no frame dropped). It failing (no socket, refused,
# no keyframe in time): `capture 0`, the fallback, with its own rules.
H264_UDS = "/var/run/h264_uds"
# Standalone (pushraker on another machine): the live page's own WebRTC,
# as a browser plays it: POST the offer to /call/webrtc_local on port 8000,
# both ways base64 of {"type", "sdp"} JSON (the page's script; go2rtc's
# "creality" format), then keep the first frame that decodes. Needs
# aiortc, which pushraker installs off the printer for this harness only
# (harness.json's standalone_requires), never on a printer
WEBRTC_PORT = 8000
# The printer's light: Creality's own program has it, not Klipper (whose pin
# LED changes and lights nothing the camera sees). Its WebSocket sends the
# printer's status as JSON, "lightSw" 1 or 0 among it, and takes
# {"method": "set", "params": {"lightSw": 1}}. Read on a Hi and set there,
# its answer within half a second, 26 Dec 2026; the same in
# github.com/3dg1luk43/ha_creality_ws (light.py), which lists the Hi's light
LIGHT_PORT = 9999
LIGHT_WAIT = 1.2            # for its status
LIGHT_SET_WAIT = 2.         # for it to say that the light has changed
LIGHT_MESSAGE_MAX = 4 * 1024 * 1024
WEBRTC_PATH = "/call/webrtc_local"
WEBRTC_LIMIT = 20.
WEBRTC_ONCE = 10.          # one attempt
STREAM_LIMIT = 2.5
STREAM_MAX = 8 * 1024 * 1024


def _sps_starts(data: bytes) -> list:
    """Where each H.264 sequence parameter set (NAL type 7) starts: every
    `capture` frame is self-contained (SPS, PPS, IDR)."""
    out, i = [], 0
    while True:
        i = data.find(b"\x00\x00\x01", i)
        if i < 0 or i + 3 >= len(data):
            return out
        if data[i + 3] & 0x1F == 7:
            out.append(i - 1 if i > 0 and data[i - 1] == 0 else i)
        i += 3


def _nal_starts(data: bytes) -> list:
    """(where each NAL unit's start code begins, its type)."""
    out, i = [], 0
    while True:
        i = data.find(b"\x00\x00\x01", i)
        if i < 0 or i + 3 >= len(data):
            return out
        out.append((i - 1 if i > 0 and data[i - 1] == 0 else i,
                    data[i + 3] & 0x1F))
        i += 3


def keyframe(data: bytes) -> Tuple[Optional[bytes], int]:
    """The first complete keyframe in a stretch of H.264: from an SPS
    (type 7) through its IDR slices (5), up to the next frame's first unit
    (a P slice 1, an SPS 7 or a delimiter 9). (None, where to keep reading
    from) while incomplete."""
    nals = _nal_starts(data)
    for k, (start, kind) in enumerate(nals):
        if kind != 7:
            continue
        idr = False
        for at, t in nals[k + 1:]:
            if t == 5:
                idr = True
            elif idr and t in (1, 7, 9):
                return data[start:at], 0
        return None, start
    # No SPS yet: keep only a possible partial start code
    return None, max(0, len(data) - 4)


def last_frame(data: bytes) -> Optional[bytes]:
    """The last self-contained frame (from the last SPS) of raw H.264."""
    starts = _sps_starts(data)
    return data[starts[-1]:] if starts else None

ERROR_JSON = re.compile(r'\{"code"\s*:\s*"(key\d+)"?\s*,\s*"msg"\s*:\s*"'
                        r'((?:[^"\\]|\\.)*)(?:"|$)', re.S)
# A print starts within seconds of "print prepared"
PREPARED_FOR = 90.
MESH_TIME = re.compile(r"\[G29_TIME\]Execution time: ([\d.]+) seconds")


class Creality(Printer):
    name = "creality"
    model_name = "Creality printer"
    system_configs: Sequence[str] = SYSTEM_CONFIGS
    capture_bin = CAPTURE
    # Its pictures while printing are its own, one per layer change
    frame_note = Words(lambda: T("creality.camera.per_layer",
                                 "Creality takes one per layer"))
    webrtc_bin = WEBRTC
    h264_uds = H264_UDS
    # Fluidd, served by Creality's nginx on 4408 (the Hi; its port 80 is
    # Creality's own web-server: 404 at "/")
    web_page = "http://{host}:4408/"
    prep_minutes = 8
    # (57 s from Print started to the first layer, a cube sent from Creality
    # Print, 26 Dec 2026)
    prep_minutes_after = 1
    web_page_name = "Fluidd"
    # Creality's wiki for the Hi: its error codes' own pages are linked
    # from it (the fault button; Creality has no one list for the Hi).
    # The Hi's only: another model's faults aren't on it
    error_pages = {
        "Creality Hi": "https://wiki.creality.com/en/cr-series/creality-hi"}
    # The maker's page about maintenance (Maintenance due's button)
    # The Hi's only, as above
    maintenance_urls = {
        "Creality Hi":
            "https://wiki.creality.com/en/cr-series/creality-hi/"
            "transmission-kit",
    }
    timelapse = TIMELAPSE
    print_refer = PRINT_REFER
    proc = "/proc"
    # After RESTART the Hi can't home Y until its boards are reset too ("No
    # trigger on y after full movement", key22): its X and Y motors have
    # boards of their own (motor_control). 5 of 5 on a Hi, 26 Dec 2026, and
    # none after FIRMWARE_RESTART
    restart_call = "printer.firmware_restart"
    # CXSAVE_CONFIG (klippy/configfile.py get_additional_included_config, the
    # Hi's and the K2's) opens each [include] of printer.cfg by the name as it
    # is written. A print on a Hi ended by it, 26 Dec 2026
    plain_include = True
    # The Hi lines its two Z motors up as part of homing (z_align.py, ZDOWN),
    # and ends it with the line of Klipper's Z tilt, "Making the following Z
    # adjustments": no calibration (decided on 26 Dec 2026)
    preprint_homing = ("Z tilt",)
    # The Hi's START_PRINT meshes the bed when its variable "prepare" is 0:
    # a print from Fluidd or by Moonraker (gcode_macro.cfg of a Hi)
    status_fields = dict(Printer.status_fields, **{
        "gcode_macro START_PRINT": ["prepare"],
        "print_stats": ["power_loss"]})
    # A print from Creality's app or screen is prepared by Creality's program
    # before it starts. In the console of a Hi, 26 Dec 2026: PRINT_TEMP_SET's
    # "print prepared 111" before each step, the time the bed mesh took (only
    # the part of the bed the print uses: no "Mesh Bed Leveling Complete"),
    # and PRINT_PREPARED's "print prepared". START_PRINT sets "prepare" back
    # to 0 just as the print starts, so the variable can't tell
    _prep_mesh: Optional[float] = None
    _prep_done = False
    _prep_at = 0.

    def error_words(self, text: str) -> str:
        """Creality's Klipper writes its errors as {"code": "key22", "msg":
        "No trigger on y after full movement", "values": ["y"]}, now and
        then with a quote missing."""
        m = ERROR_JSON.match(text.strip())
        if not m or not m.group(2).strip():
            return text
        # (its first line, the code after it: a shutdown has advice below)
        lines = m.group(2).replace("\\n", "\n").strip().split("\n")
        lines[0] = f"{lines[0].strip()} ({m.group(1)})"
        return "\n".join(lines)

    def preprint_console(self, line: str) -> None:
        text = line.strip()
        text = text[3:] if text.startswith("// ") else text
        if text == "print prepared 111":
            self._prep_mesh, self._prep_done = None, False
        elif text == "print prepared":
            self._prep_done = True
            self._prep_at = time.monotonic()
        else:
            m = MESH_TIME.match(text)
            if m:
                self._prep_mesh = float(m.group(1))

    def preprint_before(self) -> Optional[list]:
        if not self._prep_done:
            return None
        self._prep_done = False
        if time.monotonic() - self._prep_at > PREPARED_FOR:
            return None         # (that print never came: another one)
        return [] if self._prep_mesh is None else \
            [("Bed mesh", self._prep_mesh)]

    def preprint_known(self, status: Dict[str, Dict[str, Any]]) -> dict:
        """"prepare" as the print began, though START_PRINT changes it. What
        START_PRINT does by it, Pushraker reads in the macro itself: the K2
        family, which this harness is for too, has the bed mesh there only
        as a comment."""
        return {o: {"prepare": v["prepare"]} for o, v in status.items()
                if o == "gcode_macro START_PRINT" and "prepare" in (v or {})}

    # Its own power loss recovery (klippy/extras of Creality's Hi_Klipper):
    # during a print, while the setting on its screen is on, Klipper writes
    # PLR_RECORD (virtual_sdcard.py, gcode_move.recordPrintFileName: the file
    # and the print time, no height). Once it is on again, the printer's
    # program asks Klipper whether there is a print to go on with
    # (pause_resume/check_continue_print_state): then print_stats.power_loss
    # is 1, until the user has answered on the screen
    RESUME = Words(lambda: {"creality": T(
        "creality.resume", "The printer's screen offers to resume it.")})
    plr_wait = PLR_WAIT
    rows_newly = ("power_loss",)

    async def _power_loss(self, query: Any) -> Any:
        res = await query({"print_stats": ["power_loss"]})
        return (res.get("print_stats") or {}).get("power_loss")

    async def recovery_kind(self, query: Any) -> str:
        return "" if await self._power_loss(query) is None else "creality"

    def went_on(self, print_stats: Dict[str, Any]) -> bool:
        """Gone on with, the print starts with the print time it had, and
        power_loss is still 1 then (0 two minutes later: recorded on a Hi,
        26 Dec 2026); a new print starts at 0 s."""
        return bool(print_stats.get("power_loss")) and \
            float(print_stats.get("print_duration") or 0.) > PLR_WENT_ON

    async def interrupted_print(self, query: Any
                                ) -> Optional[Dict[str, Any]]:
        until = time.monotonic() + self.plr_wait
        while not await self._power_loss(query):
            if time.monotonic() >= until:
                return None
            await asyncio.sleep(1.)

        def read() -> Dict[str, Any]:
            for path in PLR_RECORD:
                try:
                    with open(path, encoding="utf-8") as f:
                        got = json.load(f)
                    return got if isinstance(got, dict) else {}
                except (OSError, ValueError):
                    pass
            return {}           # (not on the printer)
        rec = await asyncio.get_running_loop().run_in_executor(None, read)
        took = rec.get("last_print_duration")
        return {"file": os.path.basename(str(rec.get("file_path") or "")),
                "z": None,
                "duration": float(took) if isinstance(took, (int, float))
                else None, "resume": self.recovery_resume()}

    # Turn on light for pictures (light_read, light_set)
    picture_light = "creality_light"
    light_by_harness = True

    def __init__(self, objects: Sequence[str]) -> None:
        super().__init__(objects)
        # One picture at a time for this printer (standalone runs several
        # printers side by side: each its own)
        self._lock = threading.Lock()
        # The firmware's own ffmpeg (the Hi has one): no ffmpeg, no camera
        self.ffmpeg = shutil.which("ffmpeg") or (
            "/usr/bin/ffmpeg" if os.path.exists("/usr/bin/ffmpeg") else None)

    # -- the light --

    async def _light_talk(self, want: Optional[bool], wait: float) -> bool:
        """What the printer says of its light; with `want`, told to switch
        it first, and waited for until it says so. One connection, closed
        again."""
        # (tornado: Moonraker's own, and standalone has it too)
        from tornado.websocket import websocket_connect
        from pushraker import discover

        async def talk() -> bool:
            over = False
            coming = asyncio.ensure_future(websocket_connect(
                f"ws://{discover.netloc(self.remote_host or '127.0.0.1')}:"
                f"{LIGHT_PORT}/", connect_timeout=wait,
                max_message_size=LIGHT_MESSAGE_MAX))
            try:
                ws = await asyncio.shield(coming)
            except asyncio.CancelledError:
                coming.add_done_callback(_unwanted)
                raise
            try:
                if want is not None:
                    await ws.write_message(json.dumps(
                        {"method": "set", "params": {"lightSw": int(want)}}))
                while True:
                    said = await ws.read_message()
                    if said is None:
                        over = True
                        raise OSError("the printer closed the connection")
                    try:
                        d = json.loads(said)
                    except ValueError:
                        continue
                    if not isinstance(d, dict) or d.get("lightSw") is None:
                        continue
                    on = str(d["lightSw"]) not in ("0", "False")
                    if want is None or on == want:
                        return on
            finally:
                if not over:
                    _let_go(ws)
        return await asyncio.wait_for(talk(), wait)

    async def light_read(self) -> Optional[bool]:
        return await self._light_talk(None, LIGHT_WAIT)

    async def light_set(self, on: bool) -> None:
        await self._light_talk(on, LIGHT_SET_WAIT)
        if on:
            # (not the picture from before it, again)
            self._last_picture = None

    # -- the camera --

    def cameras(self) -> Dict[str, Dict[str, str]]:
        if self.remote_host:
            return {CAMERA_NAME: {"snapshot": "printer:camera",
                                  "stream": LIVE_STREAM}}
        if self.ffmpeg and os.path.exists(self.capture_bin):
            live = LIVE_STREAM if os.path.exists(self.webrtc_bin) else ""
            return {CAMERA_NAME: {"snapshot": "printer:camera",
                                  "stream": live}}
        return {}

    def timelapse_on(self) -> bool:
        """Creality's timelapse switch; on when it can't be read (then the
        timelapse file is never touched during a print)."""
        try:
            with open(self.print_refer, encoding="utf-8") as f:
                data = json.load(f)
            return bool(int((data.get("delay_image") or {})
                            .get("switch", 1)))
        except (OSError, ValueError, TypeError, AttributeError):
            return True

    def assembling(self) -> bool:
        """Whether Creality is making the timelapse video (a process, its
        ffmpeg, reading the timelapse file; `capture` aside)."""
        name = os.path.basename(self.timelapse).encode()
        try:
            pids = [p for p in os.listdir(self.proc) if p.isdigit()]
        except OSError:
            return False
        for pid in pids:
            try:
                with open(os.path.join(self.proc, pid, "cmdline"),
                          "rb") as f:
                    argv = f.read().split(b"\0")
            except OSError:
                continue
            if os.path.basename(argv[0]) != b"capture" and any(
                    os.path.basename(a) == name for a in argv[1:]):
                return True
        return False

    def _creality_busy(self, exclude: Optional[int] = None) -> bool:
        return self.capturing(exclude) or self.assembling()

    def capturing(self, exclude: Optional[int] = None) -> bool:
        """Whether a `capture` is running (Creality's own, for its
        timelapse; `exclude`: pushraker's own one's pid)."""
        try:
            pids = [p for p in os.listdir(self.proc) if p.isdigit()]
        except OSError:
            return False
        for pid in pids:
            if exclude is not None and pid == str(exclude):
                continue
            try:
                with open(os.path.join(self.proc, pid, "cmdline"),
                          "rb") as f:
                    argv0 = f.read().split(b"\0", 1)[0]
            except OSError:
                continue
            if os.path.basename(argv0) == b"capture":
                return True
        return False

    def snapshot(self, name: str, ctx: Dict[str, Any]
                 ) -> Tuple[Optional[bytes], str]:
        """One picture at a time; the last one again within REUSE seconds."""
        with self._lock:
            last = getattr(self, "_last_picture", None)
            if last and time.monotonic() - last[0] < REUSE:
                return last[1], ""
            data, why = self.webrtc_snapshot() if self.remote_host \
                else self._snapshot(ctx)
            if data:
                self._last_picture = (time.monotonic(), data)
            return data, why

    def _snapshot(self, ctx: Dict[str, Any]
                  ) -> Tuple[Optional[bytes], str]:
        """The camera's picture by the printer's state (ctx: "state" =
        print_stats.state, "since_end" = seconds since a print ended or
        None; the component gives a huge number when none ended since it
        started, which the timelapse file's own time then covers):
        - first, always: the current keyframe from the live stream
          (stream_frame), which writes nothing. Failing that:
        - printing with timelapse on: `capture 0` once Creality's own
          capture for a layer change is done (_await_quiet), the timelapse
          file put back only when nothing but pushraker's frame was added
          (capture_frame, guarded). The capture failing: Creality's last
          frame instead, read only, with when it was taken;
        - within VIDEO_SETTLE after a print, with the timelapse file
          there (Creality makes the video from it then): `capture 0`
          once its video is made (_await_assembly), guarded as above;
          the video still being made: the last frame, read only;
        - otherwise (printing with timelapse off, idle, or just ended with
          no file, so no video pending): `capture 0`, then the timelapse
          file put back exactly as it was; never while a `capture` runs.
        None only when neither gives a frame, with the reason."""
        if not self.ffmpeg:
            return None, T("creality.camera.no_ffmpeg",
                           "no ffmpeg on this printer")
        # The live stream's current keyframe: writes nothing, so the same
        # whatever the printer is doing
        frame, why = self.stream_frame()
        if frame:
            data, why = self.decode(frame)
            if data:
                return data, why
        # The fallback: `capture 0` and Creality's timelapse file
        state = str(ctx.get("state") or "")
        printing = state in ("printing", "paused")
        since = ctx.get("since_end")
        try:
            # Also after a Moonraker restart, which forgets the print
            written = time.time() - os.path.getmtime(self.timelapse)
        except OSError:
            written = None
        just_ended = not printing and any(
            t is not None and t < VIDEO_SETTLE for t in (since, written))
        if printing and self.timelapse_on():
            quiet = self._await_quiet()
            data, why = self.capture_frame(guarded=True, quiet=quiet)
            if data:
                return data, why
            last, _ = self._last_frame_read_only()
            return last if last[0] else (None, why)
        if just_ended and os.path.exists(self.timelapse):
            # Creality makes its video from the file now: once it's made
            why = T("creality.camera.timelapse",
                    "the printer is making its timelapse video")
            if self._await_assembly(state, since):
                quiet = self._await_quiet()
                data, why = self.capture_frame(guarded=True, quiet=quiet)
                if data:
                    return data, why
            got, frame_found = self._last_frame_read_only()
            if frame_found:
                return got
            return None, why
        # Idle, timelapse off, or just ended with no file (no video
        # pending): a capture, the file put back exactly
        if self.capturing():
            return None, T("creality.camera.busy",
                           "the printer is taking a timelapse frame")
        return self.capture_frame()

    def webrtc_snapshot(self) -> Tuple[Optional[bytes], str]:
        """Standalone: a JPEG from the live page's WebRTC stream."""
        try:
            import aiortc  # noqa: F401
        except ImportError:
            return None, T(
                "creality.camera.no_aiortc", "pictures from the Creality "
                "Hi's camera need aiortc, a program installed with the Hi's "
                "harness; it isn't installed (Pushraker's log says why)")
        import asyncio
        end = time.monotonic() + WEBRTC_LIMIT
        while True:
            try:
                return asyncio.run(asyncio.wait_for(
                    webrtc_frame(str(self.remote_host)),
                    min(WEBRTC_ONCE, max(
                        1., end - time.monotonic())))), ""
            except Exception as e:
                why = f"{type(e).__name__}: {e}"
                unusable = type(e).__name__ == "OperationError"
                late = isinstance(e, (TimeoutError, asyncio.TimeoutError))
            # The live page sometimes answers with nothing aiortc can take
            # (seen on a Hi, 24 Dec 2026; right again by itself), or no
            # picture comes (30 Dec 2026; there the next time): asked again
            # while there's time
            if not (unusable or late) or end - time.monotonic() < 4:
                break
            log.info("[pushraker] the camera's live page: %s; asked again",
                     why)
            time.sleep(1.5)
        return None, T(
            "creality.camera.no_start", "the camera's live stream didn't "
            "start ({why})", why=T(
                "creality.camera.unusable", "the printer's answer couldn't "
                "be used; it may work again in a minute")
            if unusable else why)

    def stream_frame(self) -> Tuple[Optional[bytes], str]:
        """One complete keyframe from cam_app's live stream (H264_UDS), as
        one more client: read without pause, closed within STREAM_LIMIT
        seconds whatever happens. Or why there's none."""
        if not os.path.exists(self.h264_uds):
            return None, T("creality.camera.no_stream", "no live stream")
        start = time.monotonic()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        buf = b""
        try:
            sock.settimeout(0.5)
            sock.connect(self.h264_uds)
            while True:
                left = STREAM_LIMIT - (time.monotonic() - start)
                if left <= 0:
                    return None, T(
                        "creality.camera.late",
                        "no keyframe from the live stream in time")
                sock.settimeout(min(0.5, left))
                try:
                    chunk = sock.recv(262144)
                except socket.timeout:
                    continue
                if not chunk:
                    return None, T("creality.camera.closed",
                                   "the live stream closed")
                buf += chunk
                frame, keep = keyframe(buf)
                if frame:
                    return frame, ""
                buf = buf[keep:]
                if len(buf) > STREAM_MAX:
                    return None, T("creality.camera.no_keyframe",
                                   "no keyframe in the live stream")
        except OSError as e:
            return None, T("creality.camera.stream_error",
                           "the live stream: {why}", why=e)
        finally:
            sock.close()

    def _last_frame_read_only(self) -> Tuple[Tuple[Optional[bytes], str],
                                             bool]:
        """Creality's newest frame in the timelapse file, decoded, as a
        Frame with when it was taken; and whether there was one."""
        try:
            # The last frame was appended then: when it was taken
            taken: Optional[float] = os.path.getmtime(self.timelapse)
        except OSError:
            taken = None
        frame = self._last_timelapse_frame()
        if frame is None:
            return (None, T("creality.camera.none_yet", "no camera frame "
                            "yet (Creality takes one per layer)")), False
        data, why = self.decode(frame)
        return ((Frame(data, taken) if data else data), why), True

    def adjust_status(self, data: Dict[str, Any],
                      status: Dict[str, Dict[str, Any]]) -> None:
        """The generic layer fill, and when virtual_sdcard.layer last
        changed (Creality takes a timelapse frame then)."""
        super().adjust_status(data, status)
        layer = (data.get("virtual_sdcard") or {}).get("layer")
        if layer is not None and layer != getattr(self, "_layer", None):
            self._layer = layer
            if layer:
                self._layer_changed = time.monotonic()

    def _size(self) -> int:
        try:
            return os.path.getsize(self.timelapse)
        except OSError:
            return -1

    def _await_assembly(self, state: str, since: Optional[float]) -> bool:
        """After a print: until Creality's video is made. A print just
        complete, timelapse on: ASSEMBLY_DUE seconds from its end for the
        assembly to start; then until it ends. False when it still runs after
        ASSEMBLY_MAX."""
        start = time.monotonic()
        if state == "complete" and since is not None \
                and since < ASSEMBLY_DUE and self.timelapse_on():
            until = start + ASSEMBLY_DUE - since
            while time.monotonic() < until and not self.assembling():
                time.sleep(0.05)
        while self.assembling():
            if time.monotonic() - start >= ASSEMBLY_MAX:
                return False
            time.sleep(0.1)
        return True

    def _await_quiet(self) -> bool:
        """Until Creality isn't capturing: LAYER_HOLD seconds after a layer
        change, no `capture` running, the timelapse file's size held for
        SETTLE_STEADY. FRAME_WAIT at most; whether it got there."""
        start = time.monotonic()
        last, since = self._size(), start
        while True:
            now = time.monotonic()
            size = self._size()
            if size != last:
                last, since = size, now
            changed = getattr(self, "_layer_changed", None)
            if (changed is None or now - changed >= LAYER_HOLD) \
                    and now - since >= SETTLE_STEADY \
                    and not self._creality_busy():
                return True
            if now - start >= FRAME_WAIT:
                return False
            time.sleep(0.05)

    def _last_timelapse_frame(self) -> Optional[bytes]:
        try:
            size = os.path.getsize(self.timelapse)
            with open(self.timelapse, "rb") as f:
                f.seek(max(0, size - TAIL_BYTES))
                tail = f.read()
        except OSError:
            return None
        return last_frame(tail)

    def capture_frame(self, guarded: bool = False, quiet: bool = True
                      ) -> Tuple[Optional[bytes], str]:
        """`capture 0`, the new frame decoded, the timelapse file restored
        (cut back to its size, or removed if it wasn't there).
        `guarded` (Creality's timelapse recording): restored only when
        exactly one self-contained frame was added and Creality wasn't
        capturing meanwhile (no other `capture`, no video being made from
        the file, no layer change; `quiet`: nor before). Otherwise left as it is: Creality's own frame is
        never cut, the video gets ours as one extra frame at worst."""
        path = self.timelapse
        before = os.path.getsize(path) if os.path.exists(path) else None
        times = (os.stat(path).st_atime, os.stat(path).st_mtime) \
            if before is not None else None
        layer0 = getattr(self, "_layer_changed", None)
        seen = not quiet          # Creality's capture in our window
        failed = ""
        new = b""
        try:
            try:
                proc = subprocess.Popen([self.capture_bin, "0"],
                                        preexec_fn=lowprio.preexec,
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
                end = time.monotonic() + DECODE_TIMEOUT
                while proc.poll() is None:
                    if guarded and self._creality_busy(exclude=proc.pid):
                        seen = True
                    if time.monotonic() > end:
                        proc.kill()
                        proc.wait()
                        raise subprocess.TimeoutExpired(
                            self.capture_bin, DECODE_TIMEOUT)
                    time.sleep(0.02)
                if proc.returncode:
                    failed = f"exit {proc.returncode}"
            except (OSError, subprocess.TimeoutExpired) as e:
                failed = str(e)
            # Whatever happened, wait for cam_app's write to land, so the
            # restore below takes all of it back
            if self.settle(path, self._creality_busy if guarded else None,
                           base=before if not failed else None):
                seen = True
            try:
                with open(path, "rb") as f:
                    f.seek(before or 0)
                    new = f.read()
            except OSError as e:
                if not failed:
                    failed = str(e)
        finally:
            try:
                restore = True
                if guarded:
                    restore = not seen and len(_sps_starts(new)) == 1 \
                        and getattr(self, "_layer_changed", None) == layer0 \
                        and not self._creality_busy() \
                        and self._size() == (before or 0) + len(new)
                if not restore:
                    pass
                elif before is None:
                    if os.path.exists(path):
                        os.remove(path)
                elif os.path.getsize(path) > before:
                    with open(path, "r+b") as f:
                        f.truncate(before)
                    os.utime(path, times)    # as it was, to the second
            except OSError:
                pass
        if failed:
            return None, T("creality.camera.failed", "the camera didn't "
                           "take a picture ({why})", why=failed)
        frame = last_frame(new) or (new or None)
        if not frame:
            return None, T("creality.camera.nothing",
                           "the camera took no picture")
        return self.decode(frame)

    @staticmethod
    def settle(path: str, watch: Any = None,
               base: Optional[int] = None) -> bool:
        """Until the file's size has held for SETTLE_STEADY seconds (at most
        SETTLE_MAX). `watch`: a check run meanwhile; whether it was ever
        true. `base`: the size before the picture was asked for: a file
        that hasn't grown past it yet isn't steady, its write hasn't begun
        (waited for SETTLE_GROW at most; a size that held from the start
        used to pass as settled, and the write then landed after the file
        had been read and put back)."""
        def size() -> int:
            try:
                return os.path.getsize(path)
            except OSError:
                return -1
        start = time.monotonic()
        end = start + SETTLE_MAX
        last, since = size(), start
        seen = False
        while time.monotonic() < end:
            time.sleep(0.05)
            if watch is not None and watch():
                seen = True
            now = size()
            if now != last:
                last, since = now, time.monotonic()
            elif base is not None and now <= base and \
                    time.monotonic() - start < SETTLE_GROW:
                continue
            elif time.monotonic() - since >= SETTLE_STEADY and now >= 0:
                break
        return seen

    def decode(self, h264: bytes) -> Tuple[Optional[bytes], str]:
        """One H.264 frame to a JPEG with the firmware's ffmpeg, at low
        priority, in a temporary folder that is removed again (pictures of
        the room never stay on the printer)."""
        tmp = tempfile.mkdtemp(prefix="pushraker_cam_")
        try:
            src = os.path.join(tmp, "frame.h264")
            out = os.path.join(tmp, "frame.jpg")
            with open(src, "wb") as f:
                f.write(h264)
            r = subprocess.run(
                [str(self.ffmpeg), "-hide_banner", "-loglevel", "error",
                 "-y", "-f", "h264", "-i", src, "-frames:v", "1",
                 "-q:v", "4", out],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                timeout=DECODE_TIMEOUT,
                preexec_fn=lowprio.preexec)
            if r.returncode or not os.path.exists(out):
                err = (r.stderr or b"").decode("utf-8", "replace").strip()
                return None, T(
                    "creality.camera.decode_why", "ffmpeg couldn't decode "
                    "the frame ({why})", why=err[-120:]) if err else T(
                    "creality.camera.decode",
                    "ffmpeg couldn't decode the frame")
            with open(out, "rb") as f:
                data = f.read()
            return (data, "") if data.startswith(b"\xff\xd8") else \
                (None, T("creality.camera.no_jpeg",
                         "ffmpeg wrote no JPEG"))
        except subprocess.TimeoutExpired:
            return None, T("creality.camera.decode_slow",
                           "decoding the frame took too long")
        except OSError as e:
            return None, f"ffmpeg: {e}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @classmethod
    def matches(cls, objects: Sequence[str]) -> bool:
        return "box" in objects or "filament_rack" in objects

    def model_code(self) -> Optional[str]:
        for path in self.system_configs:
            try:
                with open(path, encoding="utf-8") as f:
                    info = json.load(f).get("device_info") or {}
            except (OSError, ValueError, AttributeError):
                continue
            code = str(info.get("model_str") or "").strip()
            if code:
                return code
        return None

    def error_index(self, model: str) -> str:
        """The maker's error page for a model: the Hi's for a printer
        known to be a Hi, none for any other (another model's faults
        aren't on it, and one that can't be told may be another)."""
        return self.error_pages.get(model, "")

    def model(self, hostname: str = "") -> str:
        m = RX_HOSTNAME.fullmatch(hostname.strip())
        if m:
            return m.group(1)
        code = self.model_code()
        return MODEL_CODES.get(code or "", self.model_name)

log = logging.getLogger(__name__)

def h264_receivable(sdp: str) -> str:
    """The printer's answer as aiortc can take it.

    aiortc 1.15 and newer accept an answer only when its H264 is one
    aiortc lists itself (constrained baseline, packetization-mode 1);
    Creality's live page answers with the profile it streams. Pushraker
    only receives, and its decoder (FFmpeg) takes any profile, so the
    answer's is set to the one offered. And the live page now and then
    leaves out the line that says a format is H264 (a=rtpmap; seen on a
    Hi, 24 Dec 2026): put back where the format's settings can only be
    H264's."""
    lines = sdp.splitlines()
    named = {m.group(1): m.group(2).upper() for m in (
        re.match(r"a=rtpmap:(\d+) ([^/ ]+)", x) for x in lines) if m}
    out, done = [], set()
    for x in lines:
        m = re.match(r"a=fmtp:(\d+) (.*)", x)
        if m:
            pt, params = m.group(1), m.group(2).strip()
            if pt not in named and pt not in done and re.search(
                    r"profile-level-id|packetization-mode", params):
                out.append(f"a=rtpmap:{pt} H264/90000")
                named[pt] = "H264"
            if named.get(pt) == "H264":
                params = re.sub(r"(profile-level-id=)[0-9A-Fa-f]{6}",
                                r"\g<1>42e01f", params)
                params = re.sub(r"packetization-mode=0",
                                "packetization-mode=1", params)
                if "packetization-mode" not in params:
                    params += ";packetization-mode=1"
                x = f"a=fmtp:{pt} {params}"
            done.add(pt)
        out.append(x)
        m = re.match(r"a=rtpmap:(\d+) H264/", x, re.I)
        if m and not re.search(rf"^a=fmtp:{m.group(1)} ", sdp, re.M):
            # (none at all means packetization-mode 0 to aiortc)
            out.append(f"a=fmtp:{m.group(1)} packetization-mode=1;"
                       "profile-level-id=42e01f")
    return "\r\n".join(out) + "\r\n"


def answer_words(sdp: str) -> str:
    """The formats in the live page's answer, in words, for the log."""
    named = dict(re.findall(r"^a=rtpmap:(\d+) ([^/ \r\n]+)", sdp, re.M))
    line = re.search(r"^m=video \S+ \S+ ([\d ]+)", sdp, re.M)
    said = []
    for pt in (line.group(1).split() if line else []):
        about = re.search(rf"^a=fmtp:{pt} (.*)$", sdp, re.M)
        mode = re.search(r"packetization-mode.(\d)", about.group(1)) \
            if about else None
        said.append(f"{pt} {named.get(pt, 'without a name')}"
                    + (f" mode {mode.group(1)}" if mode else ""))
    return ", ".join(said) or "no video"


def outside_only(sdp: str) -> str:
    """The offer with one address in place of its own: one "as seen from
    the internet" (srflx).

    With any address of a home network in the offer, the Hi's live page
    answers and its connection opens, but it never answers the encrypted
    handshake; with none at all neither (each tried in turn on a Hi, 26 Dec
    2026; a browser hides its own, and has asked a server of Google's for
    this one). It needn't be the right one, the Hi answers to where the
    packets come from: this belongs to nobody (RFC 5737), and nobody is
    asked."""
    rx = re.compile(r"^a=candidate:[^\n]*\n", re.M)
    first = rx.search(sdp)
    if first is None:
        return sdp
    words = first.group(0).split()
    line = "a=candidate:1 1 udp 1677729535 192.0.2.1 " \
        f"{words[5]} typ srflx raddr 0.0.0.0 rport 0\r\n"
    return sdp[:first.start()] + line + rx.sub("", sdp[first.start():])


def plain_handshake(pc: Any) -> bool:
    """The encrypted connection opened with DTLS 1.2, as every browser's
    WebRTC and the Hi's know it. The newest encryption library (OpenSSL
    4.1, in cryptography 51) opens with DTLS 1.3 and a key so large that
    the first message comes in two pieces (1,531 bytes, 173 before), which
    the Hi may not take. Whether it could be set; if not, it is tried as it is."""
    try:
        for cert in pc._RTCPeerConnection__certificates:
            def context(*a: Any, _make: Any = cert._create_ssl_context,
                        **kw: Any) -> Any:
                ctx = _make(*a, **kw)
                ctx.set_max_proto_version(0xFEFD)       # DTLS 1.2
                return ctx
            cert._create_ssl_context = context
        return True
    except Exception as e:
        log.info("[pushraker] DTLS 1.2 not set for the live page: %s", e)
        return False


def jpeg_of(frame: Any) -> bytes:
    """A frame of video as a JPEG, by the library that decoded it (its own
    way, to_image, loads Pillow, which then stays in memory)."""
    from fractions import Fraction

    from av import CodecContext
    img = frame.reformat(format="yuvj420p")
    img.pts, img.time_base = 0, Fraction(1, 25)
    enc = CodecContext.create("mjpeg", "w")
    enc.width, enc.height, enc.pix_fmt = img.width, img.height, "yuvj420p"
    enc.time_base = Fraction(1, 25)
    # (about Pillow's quality 85, however small the usual bit rate is)
    enc.options = {"qmin": "2", "qmax": "3"}
    return b"".join(bytes(p) for x in (img, None) for p in enc.encode(x))


async def webrtc_frame(host: str, port: Optional[int] = None) -> bytes:
    """One JPEG from Creality's WebRTC live view at host:port: the offer
    the live page makes (one video transceiver, ICE gathered first), the
    answer applied, the first frame that decodes kept."""
    import base64
    import urllib.request
    from aiortc import (RTCConfiguration, RTCPeerConnection,
                        RTCSessionDescription)
    from pushraker import discover

    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    plain_handshake(pc)
    got: "asyncio.Future" = asyncio.get_event_loop().create_future()

    @pc.on("track")
    def on_track(track: Any) -> None:
        async def read() -> None:
            try:
                while not got.done():
                    frame = await track.recv()
                    if not got.done():
                        got.set_result(frame)
            except Exception as e:
                if not got.done():
                    got.set_exception(e)
        asyncio.ensure_future(read())

    try:
        pc.addTransceiver("video", direction="sendrecv")
        await pc.setLocalDescription(await pc.createOffer())
        body = base64.b64encode(json.dumps({
            "type": "offer", "sdp": outside_only(
                pc.localDescription.sdp)}).encode())
        url = f"http://{discover.netloc(host)}:{port or WEBRTC_PORT}" \
            f"{WEBRTC_PATH}"

        def post() -> bytes:
            req = urllib.request.Request(
                url, data=body, method="POST",
                headers={"Content-Type": "plain/text"})
            try:
                from pushraker.within import urlopen
            except ImportError:     # (a Pushraker from before it)
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.read(1 << 20)
            with urlopen(req, 5, 15) as r:
                return r.read(1 << 20)
        loop = asyncio.get_event_loop()
        asked = time.monotonic()
        res = json.loads(base64.b64decode(
            await loop.run_in_executor(lowprio.POOL, post)))
        if res.get("type") != "answer":
            raise RuntimeError(T("creality.camera.no_page",
                                 "no answer from the live page"))
        answer = str(res.get("sdp") or "")
        log.debug("[pushraker] live page answered after %.1f s; its "
                  "formats: %s", time.monotonic() - asked,
                  answer_words(answer))
        try:
            await pc.setRemoteDescription(RTCSessionDescription(
                sdp=h264_receivable(answer), type="answer"))
        except Exception:
            log.warning("[pushraker] live page's answer not usable; its "
                        "formats: %s", answer_words(answer))
            raise
        return jpeg_of(await got)
    finally:
        await pc.close()


PRINTER = Creality
# 1.0.2: no change in behaviour (a test of updating and going back)
