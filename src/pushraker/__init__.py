# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Push notifications for Klipper printers, as a Moonraker component."""

__version__ = "0.5.0b4+architecture.1"

# Moonraker is loading its file for Pushraker (its components folder; it
# imports pushraker.component): the start is counted before anything heavy
# is imported (start.py). Never a reason not to load
try:
    import sys as _sys

    def _loading():
        """By that file's place, whatever name a firmware's Moonraker
        gives its module."""
        f = _sys._getframe(1)
        while f is not None:
            if f.f_code.co_filename.replace("\\", "/").split("/")[-2:] in (
                    ["components", "pushraker.py"],
                    ["components", "push_notifications.py"]):
                return True
            f = f.f_back
        return any(n.split(".")[-2:] in (["components", "pushraker"],
                                         ["components", "push_notifications"])
                   for n in list(_sys.modules))
    if _loading():
        from . import start as _start
        _start.stand_in()
except Exception:
    pass
