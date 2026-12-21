"""Temporary memory test: each picture runs FFmpeg several ways and logs
each run's peak memory (the child's maxrss). Removed after the test."""
import logging, os, subprocess, time
HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(HERE, "bin", "ffmpeg")
ROWS = ()
try:
    os.chmod(PROGRAM, 0o755)
except OSError:
    pass
VARIANTS = [("default", []), ("threads1", ["-threads", "1"]),
            ("threads1+keyframes", ["-threads", "1", "-skip_frame", "nokey"])]
OUT_EXTRA = {"threads1+keyframes+noconv": ["-threads", "1", "-strict",
                                            "unofficial", "-pix_fmt",
                                            "yuv420p"]}

def program():
    return PROGRAM if os.access(PROGRAM, os.X_OK) else None

def _avail():
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable"):
                return int(ln.split()[1]) // 1024
    except OSError:
        return -1

def _one(url, extra, timeout, out_extra=()):
    """One run: (jpeg, stderr tail, seconds, peak MB of that FFmpeg alone)."""
    import tempfile, threading
    t = time.time()
    with tempfile.TemporaryFile() as o, tempfile.TemporaryFile() as e:
        p = subprocess.Popen([PROGRAM, "-hide_banner", "-loglevel", "error",
                              "-rtsp_transport", "tcp"] + extra +
                             ["-i", url, "-frames:v", "1"] + list(out_extra) + ["-f", "image2",
                              "-c:v", "mjpeg", "-"], stdout=o, stderr=e)
        timer = threading.Timer(timeout, p.kill)
        timer.start()
        # FFmpeg's own high-water mark (VmHWM starts again at exec)
        hwm = 0
        while p.poll() is None:
            try:
                with open(f"/proc/{p.pid}/status") as f:
                    for ln in f:
                        if ln.startswith("VmHWM"):
                            hwm = max(hwm, int(ln.split()[1]))
            except (OSError, ValueError):
                pass
            time.sleep(0.005)
        timer.cancel()
        o.seek(0); e.seek(0)
        return o.read(), e.read()[-120:], time.time() - t, hwm // 1024


def snapshot(url, timeout=20., secret=""):
    log = logging.getLogger("pushraker.ffmpegtest")
    best = None
    log.warning("[pushraker] FFMPEGTEST cpus=%s available=%s MB",
                os.cpu_count(), _avail())
    runs = [(n, e, ()) for n, e in VARIANTS] + [
        ("threads1+keyframes+noconv", ["-threads", "1", "-skip_frame",
                                       "nokey"], OUT_EXTRA["threads1+keyframes+noconv"])]
    for name, extra, oe in runs:
        out, err, dt, peak = _one(url, extra, timeout, oe)
        log.warning("[pushraker] FFMPEGTEST %s: peak %d MB, %.1f s, %d bytes %s",
                    name, peak, dt, len(out), err.decode("utf-8", "replace").replace(chr(10), " "))
        if best is None and out[:2] == b"\xff\xd8":
            best = out
    if best is None:
        raise RuntimeError("no picture")
    return best
