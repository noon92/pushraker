# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""This connector's texts in Pushraker's language (its locales folder;
pushraker/i18n.py): T(key, the English, **values), and in_english() for
the log."""

from __future__ import annotations

import re
from typing import Any

try:
    from pushraker.i18n import extension, in_english
    T = extension("moonraker")
except ImportError:
    # A Pushraker from before languages: in English
    in_english = str

    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)

__all__ = ["T", "in_english"]
