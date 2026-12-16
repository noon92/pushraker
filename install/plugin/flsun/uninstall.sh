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

msg "Restarting Moonraker and Klipper"
sudo systemctl restart moonraker
# Klipper is restarted only when it says nothing is printing: no answer
# (Moonraker still starting) is never taken for "idle"
state=""
for _ in $(seq 15); do
    state=$(curl -s -m 5 "http://127.0.0.1:7125/printer/objects/query?print_stats=state" \
        | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p')
    [ -z "$state" ] || break
    sleep 2
done
case "$state" in
    standby|complete|cancelled|error) sudo systemctl restart klipper ;;
    printing|paused) echo "A print is $state; Klipper drops the pushraker macros at its next restart." ;;
    *) echo "Klipper didn't say whether it is printing; it drops the pushraker macros at its next restart." ;;
esac

msg "Done. Delete ~/pushraker to finish."
