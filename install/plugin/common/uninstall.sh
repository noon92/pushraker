#!/bin/sh
# pushraker (printer plugin): uninstall on the printer this runs on.
#   Zmod (AD5X, Creator 5): Zmod's DISABLE_PLUGIN name=pushraker runs this
#                           -> platform/zmod/uninstall.sh
#   FLSUN T1 Pro:           ~/pushraker/uninstall.sh as pi (deltakit-updater
#                           runs platform/flsun/uninstall.sh itself)
#   Kiln OS:                not used: DISABLE_PLUGIN NAME=pushraker
#                           (plugin.json, plugin.cfg, moonraker.conf)
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
if [ -d /opt/config/mod_data ]; then
    exec /bin/sh "$DIR/platform/zmod/uninstall.sh" "$@"
fi
if [ -d /data/ad5x/plugins ]; then
    echo "pushraker: on Kiln OS, use DISABLE_PLUGIN NAME=pushraker in the console" >&2
    exit 1
fi
if [ -d "$HOME/printer_data" ] && command -v systemctl >/dev/null 2>&1; then
    exec /bin/bash "$DIR/platform/flsun/uninstall.sh" "$@"
fi
echo "pushraker: unknown printer (Zmod, Kiln OS and the FLSUN T1 are supported here;" \
    "elsewhere use install/install.py, see the README)" >&2
exit 1
