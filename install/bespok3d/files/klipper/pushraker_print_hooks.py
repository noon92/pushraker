# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Print hooks for printers on their stock firmware.

When Klipper is ready, this takes over PRINT_END and CANCEL_PRINT: each
first runs Pushraker's hook (_PRINT_END_PUSHRAKER, _CANCEL_PRINT_PUSHRAKER;
_PRINT_END_NTFY and _CANCEL_PRINT_NTFY with macros from before version 8),
then the printer's own PRINT_END (CANCEL_PRINT), unchanged. Only those two: another
macro whose name starts the same (a _PRINT_END_PARK) is its owner's, and
running it here would move the printer at the wrong moment.
Those two run pushraker's _PUSHRAKER_PRINT_END and
_PUSHRAKER_CANCEL_PRINT: they lift the toolhead
and report the event there, so the snapshot is taken before the printer
parks.

No file the printer maker ships is changed: the original commands are
taken over in memory, the way Klipper's own rename_existing does. A hook
that fails is logged and skipped, and the G-code state (absolute or
relative moves, speed) is put back as it was before it, so the printer's
own print-end routine (heaters and motors off) always runs as usual.

Klipper config:

    [pushraker_print_hooks]
"""

import logging
import re

# Command, the macro run before it (the first of these that is there), and
# the prefix by which a firmware that runs such hooks itself finds them
HOOKED = (
    ("PRINT_END", ("_PRINT_END_PUSHRAKER", "_PRINT_END_NTFY"),
     "_PRINT_END_"),
    ("CANCEL_PRINT", ("_CANCEL_PRINT_PUSHRAKER", "_CANCEL_PRINT_NTFY"),
     "_CANCEL_PRINT_"))
MACRO = "gcode_macro "
STATE = "pushraker_print_hooks"


class PushrakerPrintHooks:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.taken_over = []
        # At ready, every macro's own rename_existing (done at connect)
        # has happened: what we take over is the final command
        self.printer.register_event_handler("klippy:ready", self.take_over)

    def take_over(self):
        for command, hook, prefix in HOOKED:
            self.take_over_command(command, hook, prefix)

    def take_over_command(self, command, hook, prefix):
        if self.already_hooked(command, prefix):
            logging.info("pushraker_print_hooks: %s already runs %s* "
                         "macros; left alone", command, prefix)
            return
        original = self.gcode.register_command(command, None)
        if original is None:
            logging.info("pushraker_print_hooks: no %s on this printer",
                         command)
            return
        help_text = self.gcode_help(command)
        # Hooks its own macro calls by name already run there: not twice
        called = self.called_hooks(command, prefix)

        def with_hooks(gcmd):
            self.run_hooks(hook, skip=called)
            original(gcmd)
        self.gcode.register_command(command, with_hooks, desc=help_text)
        self.taken_over.append(command)
        logging.info("pushraker_print_hooks: %s runs %s first",
                     command, " or ".join(hook))

    def gcode_help(self, command):
        return getattr(self.gcode, "gcode_help", {}).get(command)

    def already_hooked(self, command, prefix):
        """A firmware that already calls the hooks from its own macro (the
        Snapmaker U1 extended firmware) would run each one twice."""
        configfile = self.printer.lookup_object("configfile", None)
        if configfile is None:
            return False
        sections = configfile.get_status(0.).get("config", {})
        template = (sections.get(MACRO + command) or {}).get("gcode", "")
        return (MACRO + prefix) in template

    def called_hooks(self, command, prefix):
        """The prefix's macros the command's own macro calls by name
        (upper case), e.g. a PRINT_END that runs _PRINT_END_PUSHRAKER. One
        that runs _PUSHRAKER_PRINT_END needs nothing here: pushraker's
        macros report an end once, whichever names are called."""
        configfile = self.printer.lookup_object("configfile", None)
        if configfile is None:
            return set()
        sections = configfile.get_status(0.).get("config", {})
        template = (sections.get(MACRO + command) or {}).get("gcode", "")
        return {m.upper() for m in re.findall(
            r"(?<![\w])" + re.escape(prefix) + r"\w+", template, re.I)}

    def hook_names(self, hook):
        """The hook as the config spells it; none when it isn't there."""
        names = [section[len(MACRO):] for section, _macro
                 in self.printer.lookup_objects("gcode_macro")]
        for wanted in hook:
            found = [name for name in names if name.upper() == wanted]
            if found:
                return found
        return []

    def run_hooks(self, hook, skip=()):
        for name in self.hook_names(hook):
            if name.upper() not in skip:
                self.run_hook(name)

    def run_hook(self, name):
        run = self.gcode.run_script_from_command
        try:
            run("SAVE_GCODE_STATE NAME=%s" % STATE)
            run(name)
        except Exception as e:
            logging.exception("pushraker_print_hooks: %s failed", name)
            self.gcode.respond_info(
                "pushraker print hooks: %s failed (%s); carrying on"
                % (name, e))
            self.restore_state()

    def restore_state(self):
        """A hook that failed part-way may have left relative moves on
        (G91); the printer's own macro must start from what it expects."""
        try:
            self.gcode.run_script_from_command(
                "RESTORE_GCODE_STATE NAME=%s" % STATE)
        except Exception:
            logging.exception("pushraker_print_hooks: state not restored")

    def get_status(self, eventtime):
        return {"taken_over": list(self.taken_over)}


def load_config(config):
    return PushrakerPrintHooks(config)
