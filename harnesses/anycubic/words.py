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
    T = extension("anycubic")
except ImportError:
    # A Pushraker from before languages: in English
    in_english = str

    def T(_key: str, _english: str, _many: str = "", **values: Any) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)


class Words:
    """An attribute whose texts are looked up each time it's read: in the
    language Pushraker is in then."""

    def __init__(self, read: Any) -> None:
        self.read = read

    def __get__(self, obj: Any, owner: Any = None) -> Any:
        return self.read()


def words(e: BaseException) -> str:
    """What an error says, as it was given (its English with it)."""
    return e.args[0] if len(e.args) == 1 and isinstance(
        e.args[0], str) else str(e)


__all__ = ["T", "Words", "in_english", "words"]
