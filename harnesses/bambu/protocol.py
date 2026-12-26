# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Bambu Lab's local network API, the parts that aren't MQTT: TLS, the
A1/P1 camera (port 6000), the SD card (implicit FTPS, port 990), a sliced
.gcode.3mf's contents, the printer's model from its serial number, and the
texts of HMS and print error codes (NOTICE.md).

All blocking: called in threads. Credentials are always the printer's
serial number and its LAN access code (user "bblp")."""

from __future__ import annotations

import ftplib
import gzip
import json
import os
import re
import socket
import ssl
import struct
import threading
import time
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .words import T

MQTT_PORT = 8883
FTPS_PORT = 990
CAMERA_PORT = 6000
USER = "bblp"

# Models by the first three characters of the serial number (as printed
# on the printer and in Bambu Studio's device list)
MODELS: Dict[str, Tuple[str, str]] = {
    "030": ("a1_mini", "Bambu Lab A1 mini"),
    "039": ("a1", "Bambu Lab A1"),
    "01S": ("p1p", "Bambu Lab P1P"),
    "01P": ("p1s", "Bambu Lab P1S"),
    "00M": ("x1c", "Bambu Lab X1 Carbon"),
    "00W": ("x1", "Bambu Lab X1"),
    "03W": ("x1e", "Bambu Lab X1E"),
    "094": ("h2d", "Bambu Lab H2D"),
    "093": ("h2s", "Bambu Lab H2S"),
    "22E": ("p2s", "Bambu Lab P2S"),
    "20P": ("x2d", "Bambu Lab X2D"),
}

# print.stg_cur: what the printer is doing (ha-bambulab's
# CURRENT_STAGE_IDS, Bambu's own G-code sets them: M1002
# gcode_claim_action). 255 and -1: nothing.
STAGES: Dict[int, str] = {
    0: "Printing", 1: "Auto bed leveling", 2: "Heatbed preheating",
    3: "Vibration compensation", 4: "Changing filament", 5: "M400 pause",
    6: "Paused: filament runout", 7: "Heating hotend",
    8: "Calibrating extrusion", 9: "Scanning bed surface",
    10: "Inspecting first layer", 11: "Identifying build plate type",
    12: "Calibrating Micro Lidar", 13: "Homing toolhead",
    14: "Cleaning nozzle tip", 15: "Checking extruder temperature",
    16: "Paused by the user", 17: "Paused: front cover falling",
    18: "Calibrating Micro Lidar", 19: "Calibrating extrusion flow",
    20: "Paused: nozzle temperature malfunction",
    21: "Paused: heatbed temperature malfunction",
    22: "Unloading filament", 23: "Paused: skipped step",
    24: "Loading filament", 25: "Calibrating motor noise",
    26: "Paused: AMS lost", 27: "Paused: heatbreak fan speed low",
    28: "Paused: chamber temperature control error",
    29: "Cooling chamber", 30: "Paused by G-code",
    31: "Motor noise showoff",
    32: "Paused: nozzle filament covered detected",
    33: "Paused: cutter error", 34: "Paused: first layer error",
    35: "Paused: nozzle clog", 49: "Heating chamber",
    50: "Cooling heatbed", 51: "Printing calibration lines",
    52: "Checking material", 54: "Waiting for heatbed temperature",
    55: "Checking material position", 64: "Preparing hotend",
}
# Stages that are a pause for a reason other than the user's
# The end-of-print marker users add to the slicer's machine end G-code,
# before the park: M1002 gcode_claim_action : 199 (a stage number Bambu
# doesn't use)
END_STAGE = 199
END_GCODE = "M1002 gcode_claim_action : 199 ; pushraker: print done"
GCODE_STAGE = 30        # a pause the file asked for
PAUSE_STAGES = {6, 17, 20, 21, 23, 26, 27, 28, 30, 32, 33, 34, 35}
RUNOUT_STAGES = {6}
# print_error codes that only say the job was cancelled
CANCEL_ERRORS = {0x0300400C, 0x0500400E}
# ...or that it was paused: by somebody, or by a pause in the file. Which of
# the two a code says can differ between models (printer.pause_errors)
PAUSE_ERRORS = {0x03008001, 0x03008013}
NO_FAULT = CANCEL_ERRORS | PAUSE_ERRORS
# HMS severity (the top 16 bits of an HMS code)
SEVERITY = {1: "fatal", 2: "serious", 3: "common", 4: "info"}

# The calibrations among the stages a print's preparation goes through
# (print.stg, which the printer sends as the print begins: an A1 mini,
# recorded: [2, 4, 3, 14, 54, 1, 8], and it went through each of them). Not
# homing, heating, cleaning the nozzle or looking the first layer over.
PREPRINT_STAGES = {1: "bed", 40: "bed", 47: "bed", 48: "bed",
                   3: "vibration", 8: "flow", 19: "flow", 25: "motor",
                   39: "nozzle_offset"}
# ...and what the command that starts a print says of them (project_file):
# (on or off, how: 0 off, 1 on, 2 the printer decides as it prepares; Bambu
# Studio's PrintOption::getValueInt)
PREPRINT_OPTIONS = {"bed": ("bed_leveling", "auto_bed_leveling"),
                    "flow": ("flow_cali", "extrude_cali_flag"),
                    "nozzle_offset": (None, "nozzle_offset_cali")}


def print_options(p: Dict[str, Any]) -> Optional[Dict[str, Optional[bool]]]:
    """Which calibrations the command that starts a print asks for: True,
    False, or None where the printer decides or it doesn't say. None: not
    that command."""
    if p.get("command") != "project_file" or \
            str(p.get("result") or "success").lower() != "success":
        return None
    out: Dict[str, Optional[bool]] = {}
    for name, (switch, how) in PREPRINT_OPTIONS.items():
        on = p.get(switch) if switch else None
        mode = p.get(how)
        if on is False or mode == 0 and on is not True:
            out[name] = False
        elif mode in (None, 1):
            out[name] = True if on is True or mode == 1 else None
        else:
            out[name] = None
    return out


def preprint(stages: Optional[Sequence[Any]],
             options: Optional[Dict[str, Optional[bool]]]) -> List[str]:
    """The calibrations a print certainly begins with: the stages the
    printer announced, but for one that it decides about itself ("auto"),
    which it may skip. Before it announced them: the bed levelling, when
    the print was started with it."""
    if stages is None:
        return ["bed"] if (options or {}).get("bed") else []
    out: List[str] = []
    for n in stages:
        name = PREPRINT_STAGES.get(n) if isinstance(n, int) else None
        if name and name not in out and \
                (options is None or options.get(name, True)):
            out.append(name)
    return out


# A calibration from the printer's menu, named by the stages it runs
# (machine_state_manager.main_state, see BambuPrinter.calibrations)
CAL_STAGES = {1: 1, 9: 1, 3: 2, 25: 3}


# The chamber temperature the printer reports, as a Klipper object (a
# temperature sensor). Which models have a real chamber sensor is their
# harness's to say (its chamber_sensor); the P1S reports a fixed 5
CHAMBER_OBJECT = "temperature_sensor chamber"
# The lights over the print, as the printer names them in lights_report (the
# second: the H2 series' only). Its others (work_light, the X1's logo) are
# left alone. For pictures (client.set_light): which a model has, its harness
# says
LIGHTS = ("chamber_light", "chamber_light2")


def lights_object(nodes: Sequence[str]) -> str:
    """The object with these lights' colours."""
    return " ".join(("bambu_lights", *nodes))


LIGHTS_OBJECTS = tuple(lights_object(LIGHTS[:n + 1])
                       for n in range(len(LIGHTS)))


def _packed(v: Any) -> Tuple[Optional[float], float]:
    """A device-report temperature: the target in the top 16 bits, the
    temperature now in the bottom 16 (0x00DC00DC: 220, aiming for 220)."""
    try:
        t = int(v)
    except (TypeError, ValueError):
        return None, 0.
    return float(t & 0xFFFF), float((t >> 16) & 0xFFFF)


def nozzles(r: Dict[str, Any]) -> List[Tuple[str, float, float]]:
    """(extruder object, temperature, target) for each nozzle in the
    device report (device.extruder.info); [] on a model without one.
    Only for two or more: one nozzle is the plain nozzle_temper."""
    info = (((r.get("device") or {}).get("extruder") or {}).get("info")
            if isinstance(r.get("device"), dict) else None)
    if not isinstance(info, list) or len(info) < 2:
        return []
    out = []
    for e in info:
        if not isinstance(e, dict):
            continue
        try:
            n = int(e.get("id"))
        except (TypeError, ValueError):
            continue
        temp, target = _packed(e.get("temp"))
        if temp is None:
            continue
        out.append(("extruder" if n == 0 else f"extruder{n}", temp, target))
    return out


def active_nozzle(r: Dict[str, Any]) -> str:
    """The nozzle printing (device.extruder.state, bits 4-7: 0 right, 1
    left; checked against prints on each nozzle), as its extruder object;
    "" on a model with one nozzle, and while they switch (15: neither is
    in use, ha-bambulab)."""
    ex = (r.get("device") or {}).get("extruder") \
        if isinstance(r.get("device"), dict) else None
    if not isinstance(ex, dict) or len(ex.get("info") or []) < 2:
        return ""
    try:
        n = (int(ex.get("state")) >> 4) & 0xF
    except (TypeError, ValueError):
        return ""
    if str(n) not in [str(e.get("id")) for e in ex["info"]
                      if isinstance(e, dict)]:
        return ""
    return "extruder" if n == 0 else f"extruder{n}"


def chamber_temp(r: Dict[str, Any]) -> Optional[float]:
    """The chamber temperature the printer reports: device.ctc.info.temp
    (the newer models), else chamber_temper (the older ones); None when
    it reports neither."""
    ctc = (r.get("device") or {}).get("ctc") \
        if isinstance(r.get("device"), dict) else None
    if isinstance(ctc, dict) and isinstance(ctc.get("info"), dict) and \
            "temp" in ctc["info"]:
        return _packed(ctc["info"]["temp"])[0]
    try:
        return float(r["chamber_temper"]) if "chamber_temper" in r \
            else None
    except (TypeError, ValueError):
        return None


# The model by the code the printer gives in get_version (its modules'
# project_name: the A1 mini says N1), more certain than a serial prefix.
# From ha-bambulab and Bambuddy; N1 checked on an A1 mini
PROJECTS: Dict[str, Tuple[str, str]] = {
    "N1": ("a1_mini", "Bambu Lab A1 mini"),
    "N2S": ("a1", "Bambu Lab A1"),
    "N9": ("a2l", "Bambu Lab A2L"),
    "C11": ("p1p", "Bambu Lab P1P"),
    "C12": ("p1s", "Bambu Lab P1S"),
    "N10": ("h3c", "Bambu Lab H3C"),
    "N11": ("p3c", "Bambu Lab P3C"),
    # (as a tester's X2D, P2S and H2D announce themselves: DevModel)
    "N6": ("x2d", "Bambu Lab X2D"),
    "N7": ("p2s", "Bambu Lab P2S"),
    "O1D": ("h2d", "Bambu Lab H2D"),
    # (from Bambu Studio's resources/printers and Bambuddy)
    "BL-P001": ("x1c", "Bambu Lab X1 Carbon"),
    "BL-P002": ("x1", "Bambu Lab X1"),
    "C13": ("x1e", "Bambu Lab X1E"),
    "O1S": ("h2s", "Bambu Lab H2S"),
    "O1C": ("h2c", "Bambu Lab H2C"),
    "O1C2": ("h2c", "Bambu Lab H2C"),
    "O1E": ("h2d_pro", "Bambu Lab H2D Pro"),
}
# Or the name some firmware gives (product_name of the ota module)
PRODUCTS: Dict[str, Tuple[str, str]] = {
    "Bambu Lab " + n: (k, "Bambu Lab " + n) for k, n in (
        ("a1", "A1"), ("a1_mini", "A1 mini"), ("a2l", "A2L"),
        ("p1p", "P1P"), ("p1s", "P1S"), ("p2s", "P2S"), ("p3c", "P3C"),
        ("h2c", "H2C"), ("h3c", "H3C"), ("h2d", "H2D"),
        ("h2d_pro", "H2D Pro"), ("h2s", "H2S"), ("x2d", "X2D"),
        ("x1e", "X1E"), ("x1c", "X1 Carbon"), ("x1", "X1"))}


def model(serial: str) -> Tuple[str, str]:
    """(family key, name) from a serial number; ("", "Bambu Lab printer")
    when the prefix isn't known."""
    return MODELS.get(serial[:3].upper(), ("", "Bambu Lab printer"))


def model_from_modules(modules: Any) -> Optional[Tuple[str, str]]:
    """(family key, name) from get_version's modules, or None."""
    for m in modules or []:
        if not isinstance(m, dict):
            continue
        name = str(m.get("product_name") or "").strip()
        if name in PRODUCTS:
            return PRODUCTS[name]
    for m in modules or []:
        if isinstance(m, dict) and m.get("name") in ("ota", "esp32"):
            code = str(m.get("project_name") or "").strip()
            if code in PROJECTS:
                return PROJECTS[code]
    return None


def tls() -> ssl.SSLContext:
    """The printer's own certificate (Bambu's CA, CN = its serial) isn't
    checked: on the LAN, the access code is the protection. TLS 1.2: its
    first message fits in one packet (a TLS 1.3 hello with a post-quantum
    key share gets dropped by some VPN tunnels)."""
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    c.maximum_version = ssl.TLSVersion.TLSv1_2
    return c


# ---- error texts ----------------------------------------------------------

_TEXTS: Optional[Dict[str, Dict[str, Any]]] = None


def _texts() -> Dict[str, Dict[str, Any]]:
    global _TEXTS
    if _TEXTS is None:
        try:
            with gzip.open(os.path.join(os.path.dirname(__file__),
                                        "hms_en.json.gz")) as f:
                _TEXTS = json.load(f)
        except Exception:
            _TEXTS = {}
    return _TEXTS


def _text(kind: str, code: str, family: str = "") -> str:
    """family: the printer's model (MODELS)."""
    v = (_texts().get(kind) or {}).get(code.upper())
    if isinstance(v, dict):
        # {text: [the models it is for]}, none: for all the others. This
        # model's own, else the general one, else another model's
        model = family.replace("_", "").upper()
        for t, models in v.items():
            if model and model in models:
                return str(t).strip()
        for t, models in v.items():
            if not models:
                return str(t).strip()
        for t in v:
            return str(t).strip()
    if isinstance(v, str):
        return v.strip()
    return ""


def hms_code(attr: int, code: int) -> str:
    """HMS_0300_0100_0001_0007, as Bambu writes it."""
    full = "%08X%08X" % (attr & 0xFFFFFFFF, code & 0xFFFFFFFF)
    return "HMS_" + "_".join(full[i:i + 4] for i in range(0, 16, 4))


def hms_text(attr: int, code: int, family: str = "") -> str:
    return _text("device_hms", "%08X%08X" % (attr & 0xFFFFFFFF,
                                             code & 0xFFFFFFFF), family)


def error_code(err: int) -> str:
    """0300_400C, as the printer's screen writes a print_error."""
    h = "%08X" % (err & 0xFFFFFFFF)
    return h[:4] + "_" + h[4:]


def error_text(err: int, family: str = "") -> str:
    return _text("device_error", "%08X" % (err & 0xFFFFFFFF), family)


def wiki_url(code: str) -> str:
    """Bambu's wiki page for an HMS code (HMS_0300_...)."""
    return "https://wiki.bambulab.com/en/x1/troubleshooting/hmscode/" + \
        code.replace("HMS_", "").lower()


# ---- camera ---------------------------------------------------------------

def _read(s: ssl.SSLSocket, n: int, until: float) -> bytes:
    """n bytes, by `until` (the socket's own limit is for each read)."""
    buf = bytearray()
    while len(buf) < n:
        if time.monotonic() > until:
            raise TimeoutError("timed out")
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise ConnectionError(T("bambu.camera.closed",
                                    "the camera closed the connection"))
        buf += chunk
    return bytes(buf)


def _not_a_stream(size: int) -> str:
    return T("bambu.camera.not_stream", "not a camera stream (frame of "
             "{size} bytes)", size=size)


class CameraOff(RuntimeError):
    """No picture until the user does what it says (LAN Mode Liveview,
    the FFmpeg plugin): shown as it is, not as a camera that failed."""


def snapshot(host: str, code: str, timeout: float = 15.,
             after: Optional[float] = None, wait: float = 0.) -> bytes:
    """One JPEG from the A1/P1 camera stream (port 6000). Raises with the
    reason when there's none. `after`: not the first, which can be from
    before the light went on, but the next that comes after this moment
    (time.monotonic); waited for `wait` seconds at most, then the newest
    there is."""
    last = b""
    login = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + \
        USER.encode().ljust(32, b"\0") + code.encode().ljust(32, b"\0")
    with socket.create_connection((host, CAMERA_PORT), timeout=timeout) as raw:
        with tls().wrap_socket(raw, server_hostname=host) as s:
            s.sendall(login)
            end = time.monotonic() + wait
            until = end + 2 * timeout
            for _ in range(5 if after is None else 100):
                try:
                    size = struct.unpack("<I", _read(s, 16, until)[:4])[0]
                    if not 0 < size < 16 * 1024 * 1024:
                        raise ValueError(_not_a_stream(size))
                    jpg = _read(s, size, until)
                except Exception:
                    if last:
                        return last
                    raise
                if jpg[:2] == b"\xff\xd8" and jpg[-2:] == b"\xff\xd9":
                    now = time.monotonic()
                    if after is None or last and now >= after or now >= end:
                        return jpg
                    last = jpg
                    s.settimeout(max(.05, end - now))
    raise ValueError(T("bambu.camera.incomplete",
                       "no complete picture from the camera"))


RTSP_PORT = 322


def liveview_off() -> str:
    return T("bambu.camera.liveview_off", "LAN Mode Liveview is off on the "
             "printer: turn it on (the printer's Settings) for pictures")


def rtsp_state(r: Dict[str, Any]) -> str:
    """The X1/H2/P2 camera (RTSP on 322), as the printer reports it
    (ipcam.rtsp_url): "off" when LAN Mode Liveview is off, "on" when it
    gives an address, "" when it says nothing (the A1/P1)."""
    ip = r.get("ipcam") if isinstance(r.get("ipcam"), dict) else {}
    url = str(ip.get("rtsp_url") or "")
    if url == "disable":
        return "off"
    return "on" if url.startswith("rtsp") else ""


def no_ffmpeg() -> str:
    return T("bambu.camera.no_ffmpeg", "pictures from this camera need the "
             "FFmpeg plugin (Pushraker › Plugins and harnesses)")


def rtsp_snapshot(host: str, code: str, timeout: float = 20.) -> bytes:
    """One JPEG from the X1/H2/P2 camera (RTSPS on 322), through the
    FFmpeg plugin. Raises with the reason when there's none (the plugin
    not installed, among them)."""
    from pushraker import extensions
    reg = extensions.REGISTRY
    mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if mod is None or not mod.program():
        raise CameraOff(no_ffmpeg())
    url = f"rtsps://{USER}:{code}@{host}:{RTSP_PORT}/streaming/live/1"
    return mod.snapshot(url, timeout, secret=code)


def rtsp_frames(host: str, code: str, stop: Any,
                timeout: float = 20.) -> Any:
    """The X1/H2/P2 camera's pictures as they come (RTSPS on 322, through
    the FFmpeg plugin: about one a second), until stop() is true.
    Blocking: in a thread. Raises with the reason when there are none
    (the plugin not installed, or one from before it had a live view)."""
    from pushraker import extensions
    reg = extensions.REGISTRY
    mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if mod is None or not mod.program():
        raise CameraOff(no_ffmpeg())
    if not hasattr(mod, "frames"):
        raise RuntimeError(T(
            "bambu.camera.old_ffmpeg.live", "the live view needs a newer "
            "FFmpeg plugin: update it (Pushraker › Plugins and harnesses)"))
    url = f"rtsps://{USER}:{code}@{host}:{RTSP_PORT}/streaming/live/1"
    yield from mod.frames(url, stop, timeout, secret=code)


def rtsp_video(host: str, code: str, stop: Any,
               timeout: float = 20.) -> Any:
    """The X1/H2/P2 camera's video as the camera sends it (RTSPS on 322,
    repacked by the FFmpeg plugin for a browser, nothing decoded here):
    ("start", mime, header), then ("part", bytes), until stop() is true.
    Blocking: in a thread. Raises with the reason when there's none (the
    plugin not installed, or one from before it had video)."""
    from pushraker import extensions
    reg = extensions.REGISTRY
    mod = reg.module("ffmpeg") if reg.installed("ffmpeg") else None
    if mod is None or not mod.program():
        raise CameraOff(no_ffmpeg())
    if not hasattr(mod, "video"):
        raise RuntimeError(T(
            "bambu.camera.old_ffmpeg.video", "video needs a newer FFmpeg "
            "plugin: update it (Pushraker › Plugins and harnesses)"))
    url = f"rtsps://{USER}:{code}@{host}:{RTSP_PORT}/streaming/live/1"
    yield from mod.video(url, stop, timeout, secret=code)


def frames(host: str, code: str, stop: Any, timeout: float = 15.) -> Any:
    """The camera's pictures as they come (port 6000: a JPEG at a time,
    about one a second on an A1 mini), until stop() is true. Blocking: in
    a thread. Raises with the reason when the camera can't be read."""
    login = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + \
        USER.encode().ljust(32, b"\0") + code.encode().ljust(32, b"\0")
    with socket.create_connection((host, CAMERA_PORT), timeout=timeout) as raw:
        with tls().wrap_socket(raw, server_hostname=host) as s:
            s.sendall(login)
            while not stop():
                until = time.monotonic() + 2 * timeout
                size = struct.unpack("<I", _read(s, 16, until)[:4])[0]
                if not 0 < size < 16 * 1024 * 1024:
                    raise ValueError(_not_a_stream(size))
                jpg = _read(s, size, until)
                if jpg[:2] == b"\xff\xd8" and jpg[-2:] == b"\xff\xd9":
                    yield jpg


# ---- SD card (implicit FTPS) ------------------------------------------------

# Seconds for everything but a file's bytes, and the fewest of those a second
FTPS_WITHIN = 120.
FTPS_SLOWEST = 10 * 1024


class _FTPS(ftplib.FTP_TLS):
    """Implicit FTPS: TLS from the first byte, and on the data connections
    reusing the control connection's session (the printer requires it)."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self._sock: Any = None
        # The socket's limit is for each read; this one for all of it. The
        # connections' own handles, to end them from another thread
        self.until = time.monotonic() + FTPS_WITHIN
        self._lines: List[socket.socket] = []
        self._over = threading.Event()
        threading.Thread(target=self._watch, daemon=True,
                         name="pushraker-bambu-files").start()

    def _watch(self) -> None:
        while not self._over.wait(max(.05, self.until - time.monotonic())):
            if time.monotonic() >= self.until:
                for line in list(self._lines):
                    try:
                        line.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return

    def close(self) -> None:
        self._over.set()
        while self._lines:
            self._lines.pop().close()
        super().close()

    @property
    def sock(self) -> Any:
        return self._sock

    @sock.setter
    def sock(self, value: Any) -> None:
        if value is not None and not isinstance(value, ssl.SSLSocket):
            self._lines.append(value.dup())
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd: str, rest: Any = None) -> Any:
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        self._lines.append(conn.dup())
        conn = self.context.wrap_socket(conn, session=self.sock.session)
        return conn, size


def ftps(host: str, code: str, timeout: float = 30.) -> _FTPS:
    f = _FTPS(context=tls(), timeout=timeout)
    try:
        f.connect(host, FTPS_PORT)
        f.login(USER, code)
        f.prot_p()
    except BaseException:
        f.close()
        raise
    return f


def find_file(f: _FTPS, name: str) -> Optional[str]:
    """Where a job's file is on the SD card: as given, at the top, in
    /cache or /model."""
    if not name:
        return None
    base = name.rsplit("/", 1)[-1]
    tries = [name if name.startswith("/") else "/" + name]
    tries += [f"{d}/{base}" for d in ("", "/cache", "/model")]
    for path in dict.fromkeys(tries):
        try:
            f.size(path)
            return path
        except Exception:
            continue
    return None


def download(host: str, code: str, name: str, dest: str,
             limit: int) -> Optional[str]:
    """A job's file from the SD card to `dest` (at most `limit` bytes);
    the path it had there, or None when it isn't there."""
    f = ftps(host, code)
    try:
        path = find_file(f, name)
        if path is None:
            return None
        part = dest + ".part"
        got = [0]
        began = time.monotonic()
        with open(part, "wb") as out:
            def write(b: bytes) -> None:
                got[0] += len(b)
                if got[0] > limit:
                    raise ValueError("file too large")
                out.write(b)
                # (as long as it takes, while it really comes)
                f.until = began + FTPS_WITHIN + got[0] / FTPS_SLOWEST
            f.retrbinary("RETR " + path, write)
        os.replace(part, dest)
        return path
    finally:
        try:
            f.quit()
        except Exception:
            pass
        f.close()


# ---- a sliced .gcode.3mf -------------------------------------------------

# The slice information is read tag by tag, each cut to this length: a
# search over the whole of it, for an end that isn't there, goes over it
# again from every beginning (a file of 600 bytes took hours)
TAG_MAX = 4096
RX_ATTR = re.compile(r'\s{0,99}([\w:.-]{1,60})="([^"]*)"')


def _tags(xml: str, tag: str) -> List[Dict[str, str]]:
    """The attributes of each <tag ...> in it."""
    out = []
    for piece in xml.split(f"<{tag} ")[1:]:
        found: Dict[str, str] = {}
        at = 0
        while True:         # (one after the other: a value may have a >)
            m = RX_ATTR.match(piece, at, TAG_MAX)
            if m is None:
                break
            found[m.group(1)] = m.group(2)
            at = m.end()
        out.append(found)
    return out


def _meta_values(xml: str, tag: str) -> Dict[str, str]:
    return {a["key"]: a["value"] for a in _tags(xml, tag)
            if a.get("key") and "value" in a}


# The most of a 3MF's small parts read into memory (its thumbnail, its
# slice information); a bigger one is left out
PART_MAX = 8 * 1024 * 1024
INFO_MAX = 1024 * 1024


def _open(z: zipfile.ZipFile, name: str) -> Any:
    """A part of a 3MF. Stored or deflated, as every slicer writes them:
    the other kinds unpack without a limit for each read."""
    if z.getinfo(name).compress_type not in (zipfile.ZIP_STORED,
                                             zipfile.ZIP_DEFLATED):
        raise ValueError("a part packed in an unknown way")
    return z.open(name)


def _part(z: zipfile.ZipFile, name: str,
          most: int = PART_MAX) -> Optional[bytes]:
    if z.getinfo(name).file_size > most:
        return None
    with _open(z, name) as f:
        return f.read()


def extract(path: str, part: str, dest: str, limit: int) -> bool:
    """One part of a 3MF (its plate's G-code: easily 100 MB) to `dest`, in
    small pieces; False, and nothing kept, when it's over `limit` bytes."""
    tmp = dest + ".part"
    got = 0
    try:
        with zipfile.ZipFile(path) as z:
            if z.getinfo(part).file_size > limit:
                return False
            with _open(z, part) as src, open(tmp, "wb") as out:
                while True:
                    piece = src.read(65536)
                    if not piece:
                        break
                    got += len(piece)
                    if got > limit:
                        return False
                    out.write(piece)
        os.replace(tmp, dest)
        return True
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def plate_in(name: str) -> int:
    """The plate in a job's gcode_file when that is the plate's G-code
    itself (/data/Metadata/plate_2.gcode: 2), else 0."""
    m = re.search(r"(?i)(?:^|/)metadata/plate_(\d{1,4})\.gcode$", name)
    return int(m.group(1)) if m else 0


def on_disk(project: str) -> str:
    """A project's name as the printer spells it in a file's name (what a
    file name can't have as hex: ha-bambulab)."""
    return "".join(format(ord(c), "02x") if c in '/\\:*?"<>|' else c
                   for c in project)


def plates(path: str) -> Dict[int, int]:
    """The plates a sliced 3MF has G-code for, each with its number of
    layers (0: it doesn't say)."""
    out: Dict[int, int] = {}
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            m = re.fullmatch(r"Metadata/plate_(\d{1,4})\.gcode", n)
            if not m:
                continue
            with _open(z, n) as start:
                head = start.read(4096).decode("utf-8", "replace")
            layers = re.search(r"total layer number: (\d{1,7})", head)
            out[int(m.group(1))] = int(layers.group(1)) if layers else 0
    return out


def read_3mf(path: str, plate: int = 0) -> Dict[str, Any]:
    """What pushraker needs from a sliced 3MF: its plate's thumbnail (PNG
    bytes), Moonraker-style metadata and object names, and which part of
    it is the plate's G-code (`gcode`: extract() copies it out; it's never
    held in memory). `plate`: 1-based; 0 = the first plate that has
    G-code."""
    out: Dict[str, Any] = {"gcode": None, "thumbnail": None, "meta": {},
                           "objects": [], "plate": plate}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if not plate:
            gc = sorted(n for n in names
                        if re.fullmatch(r"Metadata/plate_\d{1,4}\.gcode", n))
            plate = int(re.search(r"\d+", gc[0]).group()) if gc else 1
        out["plate"] = plate
        g = f"Metadata/plate_{plate}.gcode"
        head = ""
        if g in names:
            out["gcode"] = g
            with _open(z, g) as start:
                head = start.read(4096).decode("utf-8", "replace")
        for t in (f"Metadata/plate_{plate}.png",
                  f"Metadata/plate_no_light_{plate}.png"):
            if t in names:
                out["thumbnail"] = _part(z, t)
                break
        meta: Dict[str, Any] = {}
        if "Metadata/slice_info.config" in names:
            xml = (_part(z, "Metadata/slice_info.config", INFO_MAX) or b"").decode(
                "utf-8", "replace")
            # The plate's own block
            blocks = [b.partition("</plate>")[0]
                      for b in xml.split("<plate>")[1:]]
            blk = ""
            for b in blocks:
                if _meta_values(b, "metadata").get("index") == str(plate):
                    blk = b
                    break
            blk = blk or (blocks[0] if blocks else xml)
            v = _meta_values(blk, "metadata")
            try:
                meta["estimated_time"] = float(v.get("prediction") or 0) or None
            except ValueError:
                pass
            try:
                meta["filament_weight_total"] = float(v.get("weight") or 0) or None
            except ValueError:
                pass
            used_m = 0.
            grams: Dict[int, float] = {}
            fils = []
            for a in _tags(blk, "filament"):
                try:
                    used_m += float(a.get("used_m") or 0)
                except ValueError:
                    pass
                try:
                    # (a filament on both nozzles is listed for each)
                    n = int(a.get("id") or 0) - 1
                    if 0 <= n < 256:
                        grams[n] = grams.get(n, 0.) + float(
                            a.get("used_g") or 0)
                except ValueError:
                    pass
                fils.append(a)
            if used_m:
                meta["filament_total"] = round(used_m * 1000., 1)
            if any(grams.values()):
                # By the slicer's filament, as Moonraker has them: 0 for
                # one this plate doesn't use
                meta["filament_weights"] = [
                    round(grams.get(i, 0.), 2)
                    for i in range(max(grams) + 1)]
            if fils:
                meta["filament_type"] = ";".join(a.get("type", "")
                                                 for a in fils)
                meta["filament_colors"] = [a.get("color", "") for a in fils]
            out["objects"] = [
                a["name"] for a in _tags(blk, "object") if "name" in a]
            out["filaments"] = fils
        m = re.search(r"generated by (\S{1,80}) (\S{1,80})", head)
        if m:
            meta["slicer"], meta["slicer_version"] = m.group(1), m.group(2)
        m = re.search(r"total layer number: (\d{1,7})", head)
        if m:
            meta["layer_count"] = int(m.group(1))
        m = re.search(r"max_z_height: (\d{1,6}(?:\.\d{0,9})?)", head)
        if m:
            meta["object_height"] = float(m.group(1))
        out["meta"] = meta
    return out


def png_size(png: bytes) -> Tuple[int, int]:
    if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) >= 24:
        return struct.unpack(">II", png[16:24])
    return 0, 0



