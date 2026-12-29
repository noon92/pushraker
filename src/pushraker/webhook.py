# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A webhook's address, as it was entered, and the fields that Pushraker
adds to what it is sent (webhooksend.py sends it):

  pjson://webhook?at=<the address, base64>&fields=<Pushraker's, JSON, base64>

This file may be distributed under the terms of the GNU GPLv3 license."""

from __future__ import annotations

import base64
import json
from typing import Dict

SCHEMA = "pjson"


def _pack(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode(
        "ascii").rstrip("=")


def unpack(text: str) -> str:
    return base64.urlsafe_b64decode(
        text + "=" * (-len(text) % 4)).decode("utf-8")


def url(address: str, fields: Dict[str, str]) -> str:
    return (f"{SCHEMA}://webhook?at={_pack(address)}"
            f"&fields={_pack(json.dumps(fields, ensure_ascii=False))}")
