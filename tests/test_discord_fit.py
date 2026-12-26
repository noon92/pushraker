#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A long Discord message keeps its links (discord.with_links): escaping
makes a text of file names longer than the embed takes, and the cut took
the links, or left half of one.

  python3 tests/test_discord_fit.py
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "src"))
from pushraker import discord  # noqa: E402

failures = 0


def check(name: str, ok: bool) -> None:
    global failures
    failures += not ok
    print(("ok   " if ok else "FAIL ") + name)


links = " · ".join((discord.link("Open printer", "http://printer.local/"),
                    discord.link("Camera", "http://printer.local/cam")))
# 3500 letters as the component cuts them, a file name a line
raw = "\n".join(["my_cool_part_v2_final_[draft]_#3.gcode"] * 95)[:3500]
text = discord.with_links(discord.escape(raw), links)
shown = discord._payload(text, "Title", "info", {})["embeds"][0]["description"]
check("the embed's text is within Discord's limit",
      len(shown) <= discord.TEXT_MAX)
check("both links are whole at its end", shown.endswith("\n\n" + links))
check("the text is cut at a line's end, and says so",
      shown[:-len(links) - 2].endswith(".gcode…"))

one = discord.with_links("\\_" * 3000, links)
check("no line near: not cut inside an escaped character",
      one.endswith("\\_…\n\n" + links) and len(one) <= discord.TEXT_MAX)
check("a short text is as it was",
      discord.with_links("a\\_b", links) == "a\\_b\n\n" + links
      and discord.with_links("a\\_b", "") == "a\\_b")

print(f"\n{5 - failures} passed, {failures} failed")
sys.exit(1 if failures else 0)
