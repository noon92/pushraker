#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# pushraker on Zmod - run by Zmod's ENABLE_PLUGIN name=pushraker through the
# plugin's install.sh (and, rerun by hand, to repair Moonraker's link after a
# Zmod update). Klipper's side is only the plugin's pushraker.cfg.
#
# In Zmod's chroot (Moonraker): links moonraker/components/pushraker.py
#                          into Moonraker's components, includes
#                          pushraker.moonraker.conf, compiles the package.
# Then asks Zmod for a reboot, so Klipper and Moonraker load it all.

[ -f /opt/config/mod/.shell/0.sh ] && . /opt/config/mod/.shell/0.sh
[ -f /usr/data/zmod/zmod/.shell/0.sh ] && . /usr/data/zmod/zmod/.shell/0.sh

set -eu

NAME=pushraker
# /opt/config is the config folder both on the host and in the chroot.
CHROOT_PLUGIN_DIR="/opt/config/mod_data/plugins/$NAME"
# This script is platform/zmod/install.sh in the plugin
PLUGIN_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
CONFIG_DIR=$(CDPATH= cd -- "$PLUGIN_DIR/../../.." && pwd -P)

# ---- host: Klipper ---------------------------------------------------------
if [ ! -f /ZMOD ] && [ -z "${ZMOD_PUSHRAKER_CHROOT:-}" ]; then
    # Up to 0.5.0b2 a Klipper module was linked here for the cancel
    # picture. A Zmod update that replaced Klipper's folder took the link
    # away, and Klipper didn't start without it: no longer used
    for EXTRAS_DIR in \
        /usr/prog/klipper/klippy/extras \
        /usr/data/zmod/klipper/klippy/extras \
        ${KLIPPER_DIR:+"$KLIPPER_DIR/klippy/extras"}
    do
        TARGET="$EXTRAS_DIR/pushraker_wrap.py"
        [ -L "$TARGET" ] || continue
        case "$(readlink "$TARGET")" in
            "$PLUGIN_DIR"/*|*/plugins/$NAME/*) rm -f "$TARGET" || true ;;
        esac
    done

    # Moonraker runs in Zmod's chroot (unless /ZMOD says there is none)
    if [ -n "${MOD:-}" ] && [ -d "$MOD" ]; then
        unset LD_LIBRARY_PATH LD_PRELOAD
        exec chroot "$MOD" /bin/sh -c \
            "ZMOD_PUSHRAKER_CHROOT=1 $CHROOT_PLUGIN_DIR/platform/zmod/install.sh"
    fi
fi

# ---- chroot: Moonraker -----------------------------------------------------
# Zmod 1.7+ keeps Moonraker in $DATA/zmod/moonraker, older ones in
# config/base/moonraker.
MOON_DIR=
for dir in ${DATA:+"$DATA/zmod/moonraker"} /usr/data/zmod/moonraker \
    /data/zmod/moonraker /root/printer_data/config/base/moonraker \
    "$CONFIG_DIR/base/moonraker"; do
    if [ -d "$dir/components" ]; then
        MOON_DIR=$dir
        break
    fi
done
if [ -z "$MOON_DIR" ]; then
    echo "$NAME: Zmod's Moonraker not found" >&2
    exit 1
fi

TARGET="$MOON_DIR/components/$NAME.py"
if [ -e "$TARGET" ] && [ ! -L "$TARGET" ]; then
    echo "$NAME: refusing to replace $TARGET (pip-installed pushraker?" \
        "run 'python -m pushraker uninstall' first)" >&2
    exit 1
fi
if [ -L "$TARGET" ]; then
    case "$(readlink "$TARGET")" in
        "$CHROOT_PLUGIN_DIR"/*) ;;
        *) echo "$NAME: $TARGET links to another plugin ($(readlink "$TARGET"));" \
               "turn that one off first (DISABLE_PLUGIN name=diehard-pushraker)" >&2
           exit 1 ;;
    esac
fi
ln -sfn "$CHROOT_PLUGIN_DIR/moonraker/components/$NAME.py" "$TARGET"
# Keep Moonraker's update manager from reporting the link as an untracked
# file in the moonraker repo
if [ -d "$MOON_DIR/.git" ]; then
    EXCLUDE="$MOON_DIR/.git/info/exclude"
    mkdir -p "$MOON_DIR/.git/info"
    touch "$EXCLUDE"
    grep -qxF "/components/$NAME.py" "$EXCLUDE" ||
        echo "/components/$NAME.py" >>"$EXCLUDE"
fi

INC="[include plugins/$NAME/$NAME.moonraker.conf]"
FILE="$CONFIG_DIR/mod_data/plugins.moonraker.conf"
touch "$FILE"
if ! grep -qF "$INC" "$FILE"; then
    # Beside it, then renamed: a full disk never leaves half a line in it
    if cp -p "$FILE" "$FILE.new" &&
            { [ -z "$(tail -c 1 "$FILE")" ] || echo >>"$FILE.new"; } &&
            echo "$INC" >>"$FILE.new" &&
            grep -qxF "$INC" "$FILE.new"; then
        mv "$FILE.new" "$FILE"
    else
        rm -f "$FILE.new"
        echo "$NAME: $FILE couldn't be written, so it was left as it was." \
            "Is the disk full?"
        exit 1
    fi
fi

# Compile now: the printer takes ~25 s to compile pushraker at Moonraker's
# first start otherwise
PY=/root/moonraker-env/bin/python3
[ -x "$PY" ] || PY=python3
"$PY" -m compileall -q "$CHROOT_PLUGIN_DIR/python" "$CHROOT_PLUGIN_DIR/moonraker" \
    >/dev/null 2>&1 || true

if grep -q "plugins/notify/" "$FILE" 2>/dev/null; then
    echo "$NAME: Zmod's notify plugin is on too: DISABLE_PLUGIN name=notify" \
        "(both would send, and both define _NOTIFY)"
fi

# The HelixScreen part, where HelixScreen is installed: added with the
# package's screen plugin (src/pushraker/helixscreen), when it has one.

echo "$NAME installed; settings page: http://<printer>/server/pushraker/page"
# Not while printing: a reboot would end the print. Moonraker is asked (it
# only reads, and gives up after 5 seconds). No answer (a busy printer
# answers late) counts as printing. idle_timeout isn't asked: this runs
# from a console command, so it can say busy because of this command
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
