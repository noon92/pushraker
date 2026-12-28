#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
"""Is a version as new as another, or newer? The exit code says so
(.github/workflows/docker.yml).

    python3 tools/newer_version.py 0.5.0 0.5.0b3      # 0: yes
    python3 tools/newer_version.py 0.4.9 0.5.0        # 1: no
    python3 tools/newer_version.py 0.5.0 ""           # 0: there is no other
"""
import re
import sys
from typing import Any, Tuple


def key(version: str) -> Tuple[Any, ...]:
    m = re.fullmatch(r"(\d+(?:\.\d+)*)(?:(a|b|rc)(\d+))?", version)
    if not m:
        raise ValueError(f"{version!r} isn't a version")
    numbers = [int(n) for n in m[1].split(".")]
    # (a finished version is newer than its betas: "z" after "rc")
    return (*(numbers + [0] * 4)[:4], m[2] or "z", int(m[3] or 0))


def as_new(version: str, other: str) -> bool:
    return not other or key(version) >= key(other)


if __name__ == "__main__":
    sys.exit(0 if as_new(sys.argv[1], sys.argv[2]) else 1)
