# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The Moonraker connector, which this one builds on: its Shim (the
Moonraker server API the component calls) runs unchanged over
AnycubicClient. Downloaded first when it isn't here yet (blocking)."""

from __future__ import annotations

from types import ModuleType
from typing import List, Optional

from .words import T

_mod: Optional[ModuleType] = None


def moonraker() -> ModuleType:
    global _mod
    if _mod is None:
        from pushraker import extensions
        reg = extensions.REGISTRY
        if not reg.installed("moonraker"):
            lines: List[str] = []
            reg.install("moonraker", lines)
        _mod = reg.module("moonraker")
        if _mod is None:
            raise RuntimeError(T(
                "anycubic.needs_moonraker", "The Anycubic connector needs the "
                "Moonraker connector, which didn't load"))
    return _mod
