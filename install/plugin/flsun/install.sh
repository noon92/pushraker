#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# pushraker installer for the FLSun T1 Pro (with deltakit-moonraker, which
# brings the Python pushraker needs). deltakit-updater runs it
# (flsun_install: platform/flsun/install.sh), or by hand as the pi user:
#   ~/pushraker/install.sh
# Safe to re-run, e.g. after a FLSun firmware update.

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CONFIG_DIR="${HOME}/printer_data/config"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
SERVICE="pushraker"
CONF="pushraker-plugin.conf"

msg() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run as the pi user, not root (sudo is used where needed)"
# The service points at this path.
[ "$REPO_DIR" = "${HOME}/pushraker" ] \
    || die "clone the repo to ${HOME}/pushraker (it is at $REPO_DIR)"
[ -f "$MOONRAKER_CONF" ] || die "$MOONRAKER_CONF not found"
"${HOME}/moonraker-env/bin/python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2> /dev/null \
    || die "pushraker needs Python 3.9 or newer; FLSun's Moonraker has 3.7. Install deltakit-moonraker first."
! systemctl is-enabled --quiet diehard-pushraker 2> /dev/null \
    || die "diehard-pushraker is still installed: remove it first (~/diehard-pushraker/uninstall.sh, or diehard-pushraker: no in flsun_plugins.cfg)"

chmod +x "${REPO_DIR}/platform/flsun/sync.sh"

msg "Adding the update manager entry"
if [ ! -f "${CONFIG_DIR}/${CONF}" ]; then
    cp "${REPO_DIR}/platform/flsun/${CONF}" "${CONFIG_DIR}/${CONF}"
fi
if ! grep -q "^\[include ${CONF//./\\.}\]" "$MOONRAKER_CONF"; then
    cp "$MOONRAKER_CONF" "${MOONRAKER_CONF}.pushraker_plugin.bak"
    # Beside it, then renamed: a full disk never leaves half a line in it
    NEW="${MOONRAKER_CONF}.pushraker-new"
    if cp -p "$MOONRAKER_CONF" "$NEW" &&
            printf '\n[include %s]\n' "$CONF" >> "$NEW" &&
            cmp -s "$NEW" <(cat "$MOONRAKER_CONF"; printf '\n[include %s]\n' "$CONF"); then
        mv "$NEW" "$MOONRAKER_CONF"
    else
        rm -f "$NEW"
        die "$MOONRAKER_CONF couldn't be written, so it was left as it was. Is the disk full?"
    fi
fi
# Moonraker may only restart services listed here.
ASVC="${HOME}/printer_data/moonraker.asvc"
if [ -f "$ASVC" ] && ! grep -qx "$SERVICE" "$ASVC"; then
    [ -z "$(tail -c1 "$ASVC")" ] || echo >> "$ASVC"
    echo "$SERVICE" >> "$ASVC"
fi

msg "Installing the service"
sudo install -m 644 "${REPO_DIR}/platform/flsun/${SERVICE}.service" "/etc/systemd/system/${SERVICE}.service"
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE}.service" > /dev/null 2>&1

# The first sync runs here, so its output shows. Moonraker restarts either
# way (the update manager entry is new to it); Klipper restarts if its
# macros changed and no print is running.
sudo "${REPO_DIR}/platform/flsun/sync.sh" --restart-moonraker

msg "Done. Open http://<printer-ip>/server/pushraker/page to set up notifications."
