#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# Removes pushraker from the FLSun T1 Pro. Your notification settings
# (pushraker.conf and pushraker.secrets) are kept, so reinstalling picks
# them up again; delete them yourself if you don't need them.

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CONFIG_DIR="${HOME}/printer_data/config"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
VENV="${HOME}/moonraker-env"
SERVICE="pushraker"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }

[ "$(id -u)" -ne 0 ] || { echo "run as the pi user, not root" >&2; exit 1; }

msg "Removing the service"
sudo systemctl disable --now "${SERVICE}.service" > /dev/null 2>&1 || true
sudo rm -f "/etc/systemd/system/${SERVICE}.service"
sudo systemctl daemon-reload
ASVC="${HOME}/printer_data/moonraker.asvc"
[ -f "$ASVC" ] && sed -i "/^${SERVICE}\$/d" "$ASVC"

msg "Removing pushraker (component shim, [pushraker], Klipper macros)"
if [ -x "${VENV}/bin/python" ]; then
    (cd "$HOME" && PYTHONPATH="${REPO_DIR}/python" "${VENV}/bin/python" -m pushraker uninstall) || true
fi
rm -f "${HOME}/printer_data/.pushraker_plugin_code"

msg "Removing the update manager entry"
sed -i '/^\[include pushraker-plugin\.conf\]/d' "$MOONRAKER_CONF"
rm -f "${CONFIG_DIR}/pushraker-plugin.conf"

# What the printer does: "idle", "printing", "paused", "busy" (homing, a
# mesh, heating), or "" when it doesn't say, after asking for 30 seconds
doing() {
    for _ in $(seq 15); do
        answer=$(curl -s -m 5 "http://127.0.0.1:7125/printer/objects/query?print_stats=state&idle_timeout=state" \
            | python3 -c '
import sys, json
st = json.load(sys.stdin)["result"]["status"]
state = st["print_stats"]["state"]
if state in ("printing", "paused"):
    print(state)
elif state in ("standby", "complete", "cancelled", "error"):
    print("busy" if st["idle_timeout"]["state"] == "Printing" else "idle")' 2> /dev/null) || answer=""
        [ -z "$answer" ] || break
        sleep 2
    done
    echo "$answer"
}
# No answer is never taken for "idle"
state=$(doing)
case "$state" in
    idle|busy)
        msg "Restarting Moonraker"
        sudo systemctl restart moonraker
        # (asked again: a print may have started)
        state=$(doing) ;;
    *) echo "Moonraker wasn't restarted (the printer: ${state:-no answer}): Pushraker runs until its next restart. Restart the printer when nothing is printing, before you delete ~/pushraker." ;;
esac
case "$state" in
    idle)
        msg "Restarting Klipper"
        sudo systemctl restart klipper ;;
    *) echo "Klipper wasn't restarted (the printer: ${state:-no answer}); it drops the pushraker macros at its next restart." ;;
esac

msg "Done. Delete ~/pushraker to finish."
