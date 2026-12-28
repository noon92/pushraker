#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# pushraker on the FLSUN T1 Pro: keeps pushraker (the copy in the plugin's
# python/) wired into Moonraker and Klipper.
#
# Runs as root: from install.sh, at boot, and when Moonraker restarts the
# pushraker service after updating the plugin. Safe to run any time; it
# only restarts what changed, and only when nothing is printing.
#
#   --restart-moonraker   restart Moonraker even if nothing here changed
#                         (install.sh: Moonraker has a new update entry)

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
USER_NAME="pi"
HOME_DIR="/home/${USER_NAME}"
VENV="${HOME_DIR}/moonraker-env"
PY="${VENV}/bin/python"
PKG="${REPO_DIR}/python"
MOONRAKER_URL="http://127.0.0.1:7125"
NAME="FLSUN T1 Pro"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARNING:\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }
as_user() { runuser -u "$USER_NAME" -- "$@"; }

[ "$(id -u)" -eq 0 ] || die "run as root (install.sh does this for you)"
[ -x "$PY" ] || die "Moonraker's Python not found at $PY"
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' \
    || die "pushraker needs Python 3.9 or newer; FLSun's Moonraker has 3.7. Install deltakit-moonraker first."

# Moonraker's JSON API, read with the system Python.
query() {
    curl -s -m 5 "${MOONRAKER_URL}$1" | python3 -c "$2" 2> /dev/null || true
}
# Whether the printer is idle: "yes", what it is doing (printing, paused,
# busy: homing, a mesh, heating), or "" when Moonraker or Klipper doesn't
# say, after asking for 30 seconds. "" is never taken for idle.
is_idle() {
    for _ in $(seq 15); do
        idle=$(idle_now)
        [ -z "$idle" ] || break
        sleep 2
    done
    echo "$idle"
}
idle_now() {
    # A Klipper that stopped with an error prints nothing (and answers no
    # question about its print)
    case "$(query "/server/info" \
        'import sys, json; print(json.load(sys.stdin)["result"]["klippy_state"])')" in
        error|shutdown) echo yes; return ;;
    esac
    query "/printer/objects/query?print_stats=state&idle_timeout=state" '
import sys, json
st = json.load(sys.stdin)["result"]["status"]
state = st["print_stats"]["state"]
if state in ("printing", "paused"):
    print(state)
elif state in ("standby", "complete", "cancelled", "error"):
    print("busy" if st["idle_timeout"]["state"] == "Printing" else "yes")'
}
# "yes" when a restart of Klipper loses nothing, as Pushraker itself asks
# (macros.nothing_to_lose): no heater is on, nothing printed
# since it started (its history says it too, as Klipper forgets a print whose
# file was cleared), no calibration waiting to be saved, the bed not being
# leveled by hand. "" otherwise, or when Klipper doesn't say
nothing_to_lose() {
    case "$(query "/server/info" \
        'import sys, json; print(json.load(sys.stdin)["result"]["klippy_state"])')" in
        error|shutdown) echo yes; return ;;
    esac
    # none: nothing printed; running: a print not ended; lose: no history
    # or it didn't answer (counts as a print that may have ended)
    ended=$(query "/server/history/list?limit=1&order=desc" '
import sys, json
try:
    jobs = json.load(sys.stdin)["result"]["jobs"]
except Exception:
    print("lose"); sys.exit()
if not jobs:
    print("none")
elif jobs[0].get("end_time") is None:
    print("running")
else:
    print(jobs[0]["end_time"])')
    heaters=$(query "/printer/objects/query?print_stats=state&heaters=available_heaters&toolhead=estimated_print_time&configfile=save_config_pending&manual_probe=is_active&bed_screws=is_active" '
import sys, json, time, urllib.parse
st = json.load(sys.stdin)["result"]["status"]
th = st.get("toolhead") or {}
up = float(th.get("estimated_print_time") or 0.)
ended = '"\"${ended}\""'
if ended in ("", "lose", "running") or up == 0.:
    printed = True              # (what cannot be read: something to lose)
elif ended == "none":
    printed = False
else:
    try:
        e, now = float(ended), time.time()
        printed = e > now or e < 1577836800. or e > now - min(up, 86400.)
    except ValueError:
        printed = True
names = st["heaters"]["available_heaters"]
if st["print_stats"]["state"] == "standby" \
        and st["configfile"]["save_config_pending"] is False \
        and not (st.get("manual_probe") or {}).get("is_active") \
        and not (st.get("bed_screws") or {}).get("is_active") \
        and not printed:
    print("&".join(urllib.parse.quote(n) + "=target" for n in names) or "none")')
    case "$heaters" in
        "") ;;
        none) echo yes ;;
        *) query "/printer/objects/query?${heaters}" '
import sys, json
st = json.load(sys.stdin)["result"]["status"]
if st and all(h["target"] == 0 for h in st.values()):
    print("yes")' ;;
    esac
}
# After an update, Moonraker restarts this service and then finishes its
# own bookkeeping; restarting Moonraker before then would cut it off.
wait_update_manager() {
    for _ in $(seq 60); do
        busy=$(query "/machine/update/status" \
            'import sys, json; print(json.load(sys.stdin)["result"].get("busy", False))')
        [ "$busy" = "True" ] || return 0
        sleep 2
    done
}

STAMP="${HOME_DIR}/printer_data/.pushraker_plugin_code"
restart_moonraker=0
restart_klipper=0
# The macros' file deleted since Pushraker was set up here (as the file
# that Remove macros leaves says to): it stays away, until install.sh runs
klipper=()
if [ $# -eq 0 ] && [ -e "$STAMP" ] &&
        [ ! -e "${HOME_DIR}/printer_data/config/pushraker.cfg" ]; then
    klipper=(--no-klipper)
fi
for arg in "$@"; do
    case "$arg" in
        --restart-moonraker) restart_moonraker=1 ;;
        *) die "unknown option: $arg" ;;
    esac
done

# A pip-installed pushraker would load instead of the plugin's copy
if as_user "$PY" -c 'import importlib.metadata as m; m.version("pushraker")' 2> /dev/null; then
    msg "Removing the pip-installed pushraker (the plugin brings its own)"
    as_user "${VENV}/bin/pip" uninstall --disable-pip-version-check -y -q pushraker
    restart_moonraker=1
fi
# What such an uninstall can leave behind: files pip didn't install keep a
# site-packages/pushraker folder, which Python then takes as an empty
# namespace package ahead of the plugin's copy ("No module named
# 'pushraker.component'")
SITE=$(as_user "$PY" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2> /dev/null)
if [ -n "$SITE" ] && [ -d "${SITE}/pushraker" ] && [ ! -f "${SITE}/pushraker/__init__.py" ]; then
    msg "Removing a leftover pushraker folder (${SITE}/pushraker)"
    rm -rf "${SITE}/pushraker"
    restart_moonraker=1
fi

msg "Setting up pushraker"
# pushraker's own installer, from the plugin's copy: the component shim
# (which finds python/), [pushraker] in moonraker.conf, and the Klipper
# macros (pushraker.cfg, included from printer.cfg). Only writes what
# differs.
out=$(cd "$HOME_DIR" && as_user env PYTHONPATH="$PKG" "$PY" -m pushraker install \
    --name "$NAME" --site-packages "$PKG" "${klipper[@]}")
echo "$out"
if echo "$out" | grep -q '^Updated: .*\(components/\|moonraker\.conf\|\[pushraker\]\|push_notifications\)'; then
    restart_moonraker=1
fi
if echo "$out" | grep -q '^Updated: .*\.cfg$'; then
    restart_klipper=1
fi
# Keep Moonraker's update manager from reporting pushraker's component as
# an untracked file in its repo
EXCLUDE="${HOME_DIR}/moonraker/.git/info/exclude"
if [ -d "${HOME_DIR}/moonraker/.git" ]; then
    as_user mkdir -p "$(dirname "$EXCLUDE")"
    as_user touch "$EXCLUDE"
    grep -qxF "/moonraker/components/pushraker.py" "$EXCLUDE" ||
        echo "/moonraker/components/pushraker.py" >> "$EXCLUDE"
fi
# An update changes the code, but Moonraker only restarts this service; it
# loads the new code when restarted.
sum=$( (ls "$PKG"; find "${PKG}/pushraker" -type f -name '*.py' | sort | xargs cat) \
    | sha256sum | cut -d' ' -f1)
if [ "$(cat "$STAMP" 2> /dev/null)" != "$sum" ]; then
    restart_moonraker=1
fi

if [ "$restart_moonraker" = 1 ]; then
    wait_update_manager
    # Not during a print: its notifications and its place in the print
    # history would be lost. (With either of them not running, there is
    # none)
    if systemctl is-active --quiet moonraker &&
            systemctl is-active --quiet klipper; then
        idle=$(is_idle)
        case "$idle" in
            yes|busy) ;;
            *)
                restart_moonraker=0
                # (so that the next run restarts it)
                sum=""
                warn "Moonraker wasn't restarted (the printer: ${idle:-no answer}). Restart the printer when nothing is printing to load this Pushraker" ;;
        esac
    fi
fi
if [ "$restart_moonraker" = 1 ]; then
    msg "Restarting Moonraker"
    systemctl restart moonraker
    # Klipper's state comes from Moonraker; give it time to connect.
    for _ in $(seq 30); do
        curl -sf -m 2 "${MOONRAKER_URL}/server/info" > /dev/null && break
        sleep 2
    done
    sleep 5
fi
# Moonraker runs this version of the code now (empty: not yet)
printf '%s\n' "$sum" > "$STAMP"
if [ "$restart_klipper" = 1 ]; then
    # Only when the printer says it does nothing
    idle=$(is_idle)
    if [ "$idle" = yes ] && [ "$(nothing_to_lose)" != yes ]; then
        idle="heated, printed since it started or with a calibration to save"
    fi
    case "$idle" in
        yes)
            msg "Restarting Klipper"
            # A service restart, not RESTART: deltakit-klipper copies
            # printer.cfg's includes for upstream Klipper when the service
            # starts.
            systemctl restart klipper ;;
        *)
            warn "Klipper wasn't restarted (the printer: ${idle:-no answer}); the pushraker macros load at its next restart" ;;
    esac
fi
msg "pushraker $(PYTHONPATH="$PKG" "$PY" -c 'import pushraker; print(pushraker.__version__)') is ready: http://<printer-ip>/server/pushraker/page"
