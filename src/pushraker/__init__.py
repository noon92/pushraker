# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Push notifications for Klipper printers, as a Moonraker component."""

__version__ = "0.5.0b2"

# Moonraker is loading its file for Pushraker (its components folder; it
# imports pushraker.component): the start is counted before anything heavy
# is imported (start.py). Never a reason not to load
try:
    import sys as _sys
    if any(_n.split(".")[-2:] in (["components", "pushraker"],
                                  ["components", "push_notifications"])
           for _n in list(_sys.modules)):
        from . import start as _start
        _start.stand_in()
except Exception:
    pass
