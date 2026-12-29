#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
"""Which releases' Docker images have an older Tornado (the library behind
Pushraker's web page), Pillow (pictures) or certifi (who may sign a server's
certificate) than PyPI's newest finished one: they are built again
(.github/workflows/docker.yml, once a day).

    python3 tools/newer_packages.py 3.12 \\
        0.5.0=tornado==6.6.2,pillow==12.0.0,certifi==2026.11.12
    # the image's Python, then each image: Pushraker's version=what it has
    # tags=["v0.5.0"]    the releases' tags, as JSON; [] when none is
    # packages=tornado==6.6.3,pillow==12.0.0,certifi==2026.11.12
    #                    PyPI's newest

An image that doesn't say what it has counts as an older one."""
import json
import re
import sys
import time
import urllib.request
from typing import Any, Dict, List, Tuple

PYPI = "https://pypi.org/pypi/{}/json"
PACKAGES = ("tornado", "pillow", "certifi")
RELEASE = re.compile(r"\d+(?:\.\d+)+(?:(?:a|b|rc)\d+)?")


def key(version: str) -> Tuple[int, ...]:
    """A finished version for comparing; () when it isn't one."""
    if not re.fullmatch(r"\d+(?:\.\d+)*(?:\.post\d+)?", version):
        return ()
    numbers, _, post = version.partition(".post")
    parts = [int(n) for n in numbers.split(".")]
    return (*(parts + [0] * 4)[:4], int(post or -1))


def runs_on(needs: Any, python: Tuple[int, ...]) -> bool:
    """Whether a file's requires_python (">=3.11", "!=3.0.*, >=3.6") takes
    this Python. One that can't be read: no."""
    for part in str(needs or "").replace(" ", "").split(","):
        if not part:
            continue
        m = re.fullmatch(r"(>=|<=|<|>|!=)(\d+(?:\.\d+)*)(\.\*)?", part)
        if not m:
            return False
        there = tuple(int(n) for n in m[2].split("."))
        n = max(len(there), len(python))
        a = python + (0,) * (n - len(python))
        b = there + (0,) * (n - len(there))
        if m[1] == "!=":
            good = python[:len(there)] != there if m[3] else a != b
        else:
            good = {">=": a >= b, "<=": a <= b, "<": a < b, ">": a > b}[m[1]]
        if not good:
            return False
    return True


def newest(data: Dict[str, Any], python: Tuple[int, ...]) -> str:
    """The newest finished version in PyPI's answer that pip would install:
    with a file that wasn't withdrawn and that runs on this Python."""
    good = [v for v, files in data["releases"].items() if key(v) and any(
        not f.get("yanked") and runs_on(f.get("requires_python"), python)
        for f in files)]
    if not good:
        raise ValueError("PyPI names none for this Python")
    return max(good, key=key)


def parts(text: str) -> Dict[str, str]:
    """{package: version} of "tornado==6.6.3,pillow==12.0.0"."""
    return {name: version for name, _, version in (
        x.partition("==") for x in text.split(","))}


def old(images: List[str], latest: str) -> List[str]:
    """The tags of the releases whose images have an older one of these, each
    once."""
    out = []
    for image in images:
        version, _, has = image.partition("=")
        if not RELEASE.fullmatch(version):
            raise ValueError(f"{version!r} isn't a release")
        there = parts(has)
        if "v" + version not in out and any(
                key(there.get(name, "")) < key(new)
                for name, new in parts(latest).items()):
            out.append("v" + version)
    return out


def ask(package: str) -> Dict[str, Any]:
    for wait in (5, 30, 0):
        try:
            with urllib.request.urlopen(
                    PYPI.format(package), timeout=30) as r:
                return dict(json.loads(r.read()))
        except (OSError, ValueError):
            if not wait:
                raise
            time.sleep(wait)
    raise AssertionError


if __name__ == "__main__":
    python_ = tuple(int(n) for n in sys.argv[1].split("."))
    latest_ = ",".join(f"{name}=={newest(ask(name), python_)}"
                       for name in PACKAGES)
    print(f"PyPI's newest: {latest_}; the images: "
          f"{' '.join(sys.argv[2:]) or 'none'}", file=sys.stderr)
    print("tags=" + json.dumps(old(sys.argv[2:], latest_)))
    print("packages=" + latest_)
