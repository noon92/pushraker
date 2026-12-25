#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# pushraker on Zmod - run by Zmod's DISABLE_PLUGIN name=pushraker through
# the plugin's uninstall.sh. Removes install.sh's links and include. The
# notification settings (printer_data/config/pushraker.conf and
# printer_data/pushraker.secrets) stay, for a later reinstall.

[ -f /opt/config/mod/.shell/0.sh ] && . /opt/config/mod/.shell/0.sh
[ -f /usr/data/zmod/zmod/.shell/0.sh ] && . /usr/data/zmod/zmod/.shell/0.sh

set -u

NAME=pushraker
CHROOT_PLUGIN_DIR="/opt/config/mod_data/plugins/$NAME"
# This script is platform/zmod/uninstall.sh in the plugin
PLUGIN_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
CONFIG_DIR=$(CDPATH= cd -- "$PLUGIN_DIR/../../.." && pwd -P)

# ---- host: Klipper ---------------------------------------------------------
if [ ! -f /ZMOD ] && [ -z "${ZMOD_PUSHRAKER_CHROOT:-}" ]; then
    for EXTRAS_DIR in \
        /usr/prog/klipper/klippy/extras \
        /usr/data/zmod/klipper/klippy/extras \
        ${KLIPPER_DIR:+"$KLIPPER_DIR/klippy/extras"}
    do
        TARGET="$EXTRAS_DIR/pushraker_wrap.py"
        [ -L "$TARGET" ] || continue
        case "$(readlink "$TARGET")" in
            "$PLUGIN_DIR"/*|*/plugins/$NAME/*) rm -f "$TARGET" ;;
        esac
    done
    if [ -n "${MOD:-}" ] && [ -d "$MOD" ]; then
        unset LD_LIBRARY_PATH LD_PRELOAD
        exec chroot "$MOD" /bin/sh -c \
            "ZMOD_PUSHRAKER_CHROOT=1 $CHROOT_PLUGIN_DIR/platform/zmod/uninstall.sh"
    fi
fi

# ---- chroot: Moonraker -----------------------------------------------------
FILE="$CONFIG_DIR/mod_data/plugins.moonraker.conf"
[ -f "$FILE" ] && sed -i "\|plugins/$NAME/$NAME\.moonraker\.conf|d" "$FILE"

MOON_DIR=
for dir in ${DATA:+"$DATA/zmod/moonraker"} /usr/data/zmod/moonraker \
    /data/zmod/moonraker /root/printer_data/config/base/moonraker \
    "$CONFIG_DIR/base/moonraker"; do
    if [ -d "$dir/components" ]; then
        MOON_DIR=$dir
        break
    fi
done
if [ -n "$MOON_DIR" ]; then
    TARGET="$MOON_DIR/components/$NAME.py"
    if [ -L "$TARGET" ]; then
        case "$(readlink "$TARGET")" in
            "$CHROOT_PLUGIN_DIR"/*) rm "$TARGET" ;;
        esac
    fi
    EXCLUDE="$MOON_DIR/.git/info/exclude"
    [ -f "$EXCLUDE" ] && sed -i "\|^/components/$NAME\.py\$|d" "$EXCLUDE"
fi

echo "$NAME uninstalled"
# Not while printing: a reboot would end the print. Moonraker is asked (it
# only reads, and gives up after 5 seconds). No answer (a busy printer
# answers late) counts as printing. idle_timeout isn't asked: this runs
# from a console command, so it can say busy because of this command
PY=/root/moonraker-env/bin/python3
[ -x "$PY" ] || PY=python3
STATE=$("$PY" -c '
import json, urllib.request as u
print(json.load(u.urlopen("http://127.0.0.1:7125/printer/objects/query"
    "?print_stats=state", timeout=5))["result"]["status"]["print_stats"]["state"])
' 2>/dev/null) || STATE=
case "$STATE" in
    printing|paused)
        echo "$NAME: the printer is $STATE: reboot it when the print is over" ;;
    standby|complete|cancelled|error) echo "REBOOT" >/tmp/printer ;;
    *)
        echo "$NAME: couldn't tell whether the printer is printing: reboot" \
            "it yourself when nothing is printing" ;;
esac
