# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker on Zmod: run a hook macro at the start of a printer command.

Zmod's CANCEL_PRINT has no hook for other plugins, and its print-end
macros don't use the PRINT_END name pushraker_print_hooks takes over. Once
Klipper is ready this takes over each command named in `wrap` in memory:
the hook macro runs first, then the original command, unchanged. A hook
that fails is logged and skipped: the printer's own routine always runs.

    [pushraker_wrap]
    wrap: CANCEL_PRINT=_PUSHRAKER_CANCEL
"""

import logging


class PushrakerWrap:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.wrap = []
        for item in config.get("wrap").split(","):
            item = item.strip()
            if not item:
                continue
            cmd, sep, hook = item.partition("=")
            if not sep or not cmd.strip() or not hook.strip():
                raise config.error(
                    "[pushraker_wrap] wrap: expected COMMAND=HOOK, got '%s'"
                    % (item,))
            self.wrap.append((cmd.strip().upper(), hook.strip().upper()))
        self.wrapped = []
        self.printer.register_event_handler("klippy:ready", self._ready)

    def _ready(self):
        gcode = self.printer.lookup_object("gcode")
        for cmd, hook in self.wrap:
            if self.printer.lookup_object("gcode_macro " + hook, None) is None:
                logging.warning("pushraker_wrap: no %s macro; %s left as is",
                                hook, cmd)
                continue
            desc = getattr(gcode, "gcode_help", {}).get(cmd)
            old = gcode.register_command(cmd, None)
            if old is None:
                logging.warning("pushraker_wrap: no %s command to wrap", cmd)
                continue
            gcode.register_command(cmd, self._make(gcode, cmd, hook, old),
                                   desc=desc)
            self.wrapped.append(cmd)
        logging.info("pushraker_wrap: wrapped %s",
                     ", ".join(self.wrapped) or "nothing")

    def _make(self, gcode, cmd, hook, old):
        def handler(gcmd):
            try:
                gcode.run_script_from_command(hook)
            except Exception as e:
                logging.exception("pushraker_wrap: %s before %s", hook, cmd)
                gcmd.respond_info("pushraker: %s failed (%s); %s continues"
                                  % (hook, e, cmd))
            old(gcmd)
        return handler

    def get_status(self, eventtime):
        return {"wrapped": list(self.wrapped)}


def load_config(config):
    return PushrakerWrap(config)
