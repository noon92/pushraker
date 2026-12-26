# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Whether the print a printer has now is the one that was followed before
Pushraker restarted, the connection was lost or the power went: the one rule
for it (same). Mute this print, the Progress message that updates itself, the
repeats and the catch-up after a lost connection all go by the record of
the print (component._print) and its "id", never by a rule of their own.

The record, kept in print.json:
  id      Pushraker's own for this print; it stays when the print goes on
  file    the G-code file
  ids     the printer's own ids for this print, by their name: "job" is the
          job history's; a Bambu Lab printer's come from printer.print_ids;
          "_job" the connector's own count, good until Pushraker restarts
          (not written to the file)
  start   when it began (epoch s) by the printer; None: not said
  total   its total_duration when last seen; None: not a clock to go by
  pct     how far it was, by the printer
  over    its end was seen: nothing goes on with it any more
  told    what was last told about it (TOLD), written once its notification
          is out: "printing", "paused", how it ended, or "gone" (the
          printer has no print any more, and its end was never seen). What
          a restart of Pushraker compares the printer with (before), as a
          lost connection does. None: a record of a version that kept none
  sent    the custom notifications sent in this print, by name: True, or
          False once a pause since then was over ("once per print job,
          again after a pause")
  report  the print time (seconds) the next status report is due at; None:
          not worked out yet
  chamber "Waiting for chamber temperature" was told in this print
"""

from __future__ import annotations
import json
import os
import secrets
from typing import Any, Dict, Optional

# Two looks at the same print's start differ by less than this (seconds:
# it is worked out from the clock and the print's time)
START_SLACK = 180.
KEYS = ("id", "file", "ids", "start", "total", "pct", "over", "told",
        "sent", "report", "chamber")
# In every record this version writes. One without it is of a version that
# never told of a print that went straight to standby (component._gone_job),
# and left it as "printing", whenever that was
LOOKS = "standby"
ENDS = ("complete", "cancelled", "error")
TOLD = ("printing", "paused", "gone") + ENDS


def same(kept: Optional[Dict[str, Any]],
         now: Dict[str, Any]) -> Optional[bool]:
    """Whether `now` (as the record, with "running") is the print that was
    kept. None: it is the same file and nothing speaks against it, but
    nothing proves it either."""
    if not kept or not now["file"] or kept["file"] != now["file"]:
        return False
    if kept.get("over") and now["running"]:
        return False
    ids = [(v, now["ids"][k]) for k, v in (kept.get("ids") or {}).items()
           if k in now["ids"]]
    if any(a != b for a, b in ids):
        return False
    if any(k in kept["ids"] and k in now["ids"] for k in ("job", "_job")):
        return True             # (the job history has one id for each print)
    # Within a print neither its time nor its progress goes back. (Bambu's
    # ids can be the same for two prints: some programs send constant ones)
    for key, slack in (("total", 1.), ("pct", 1.)):
        a, b = kept.get(key), now[key]
        if a is not None and b is not None and b + slack < a:
            return False
    a, b = kept.get("start"), now["start"]
    if a and b and b - a >= START_SLACK:
        return False            # (begun later. Earlier: a clock was set)
    return True if ids else None


def new(now: Dict[str, Any], told: str = "printing") -> Dict[str, Any]:
    """The record of a print that begins (`told`: as it is found)."""
    return dict({k: now.get(k) for k in KEYS}, id=secrets.token_hex(8),
                over=False, **{LOOKS: True},
                told=told if told in TOLD else "printing",
                sent={}, report=None, chamber=False)


def settled(kept: Dict[str, Any]) -> bool:
    """Nothing more to tell about the kept print: its end was told, or it
    was gone from the printer."""
    return kept.get("told") in ENDS + ("gone",)


def before(kept: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The kept print as the printer's print_stats when it was last told
    of, for Pushraker's first look at the printer after it started. None:
    nothing to compare with (never a print, or a record of a version that
    kept none), so nothing is told."""
    if not kept or kept.get("told") not in TOLD:
        return None
    return {"state": kept["told"], "filename": kept["file"],
            "total_duration": kept.get("total")}


def load(path: str) -> Optional[Dict[str, Any]]:
    """The record from before a restart, None without a usable one."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        num = {k: None if data.get(k) is None else float(data[k])
               for k in ("start", "total", "pct")}
        if not (isinstance(data["id"], str) and data["id"]):
            return None
        # (these two: missing from an earlier version's record, and never a
        # reason to give the print up)
        sent, due = data.get("sent"), data.get("report")
        return dict(num, sent={
                        str(k): v is True for k, v in sent.items()}
                    if isinstance(sent, dict) else {},
                    report=float(due) if isinstance(due, (int, float))
                    and not isinstance(due, bool) else None,
                    id=data["id"], file=str(data["file"]),
                    ids={str(k): str(v) for k, v in data["ids"].items()},
                    over=data.get("over") is True,
                    chamber=data.get("chamber") is True,
                    **({LOOKS: True} if data.get(LOOKS) is True else {}),
                    told=data["told"] if data.get("told") in TOLD else None)
    except (OSError, ValueError, TypeError, KeyError, AttributeError,
            OverflowError, RecursionError):
        return None     # (a number too long for a float, brackets too deep)


def save(path: str, rec: Optional[Dict[str, Any]]) -> None:
    """Kept (None: forgotten). A few bytes; its folder made if needed."""
    try:
        if rec is None:
            if os.path.exists(path):
                os.remove(path)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict({k: rec.get(k) for k in KEYS}, ids={
                k: v for k, v in rec["ids"].items()
                if not k.startswith("_")}, **(
                    {LOOKS: True} if rec.get(LOOKS) else {})), f)
        os.replace(tmp, path)
    except OSError:
        pass
