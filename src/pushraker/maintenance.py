# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Maintenance reminders (a printer's General tab): the user's own list,
"Grease the rails, every 300 hours". The list is a setting (settings.py,
"maintenance"); what is counted for it is here, in one small file a
printer (maintenance.json).

One counter of print time that only ever goes up. Each reminder keeps
where the counter stood when its job was last done, so the count of one
says nothing about another, and Done or Undo only moves that mark.

What feeds the counter:
- the print job in progress: print_stats.print_duration, which stands
  still while a print is paused, however the job ends (Counter.live);
- Klipper printers: Moonraker's job history, for what was printed while
  Pushraker wasn't running or couldn't reach the printer (Counter.past).
  Only jobs newer than the last one dealt with, never the history's
  totals: clearing the history, or a printer installed again, takes
  nothing away and adds nothing twice.
Nothing raises it by more than the time that has passed on the clock, so
a wrong value from a printer can't make it jump."""
from __future__ import annotations
import json
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional

HOUR = 3600.
DAY = 86400.
MAX = 50                    # reminders a printer
NAME_MAX = 60
UNITS = ("hours", "days")
EVERY_MAX = {"hours": 100000, "days": 3650}
AGAIN = 7 * DAY             # reminded of the same one at most this often
CLOCK_SET = 1.76e9          # a clock before then (2025) hasn't been set yet
RX_ID = re.compile(r"[a-z0-9]{4,16}")
SAVE_EVERY = 600.           # s, the count written during a print
SLACK = 5.                  # s, two readings of the same moment
JOBS_KEPT = 20
MARKS_KEPT = 100


def new_id() -> str:
    return secrets.token_hex(4)


def number(v: Any) -> float:
    """A number that can be counted with (0 for anything else)."""
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.
    return n if 0. <= n < 1e11 else 0.


class Counter:
    """A printer's print time, and each reminder's mark on it."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.on = False             # there is a reminder: counting
        self.total = 0.             # s of print time counted
        # The start of the newest job in the printer's history that is in
        # the count (the printer's clock); None: not looked yet
        self.floor: Optional[float] = None
        self.looked = 0.            # when the history was last read
        self.seen = 0.              # when the job was last looked at
        # The jobs counted live since the history was last read, the
        # newest last: file, pd (its print time already dealt with), key
        # (its start in the history, once known)
        self.jobs: List[Dict[str, Any]] = []
        # Each reminder: from (the counter when it was done), since (the
        # time), told (when last notified), done (when Done was pressed),
        # undo (the four from before that)
        self.marks: Dict[str, Dict[str, Any]] = {}
        self._mono: Optional[float] = None
        self._saved = 0.
        self._stored = ""
        self._load()

    # ---- the file --------------------------------------------------------

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(d, dict):
            return
        self.on = bool(d.get("on"))
        self.total = number(d.get("total"))
        self.floor = None if d.get("floor") is None else number(d["floor"])
        self.looked, self.seen = number(d.get("looked")), number(d.get("seen"))
        for j in d.get("jobs") if isinstance(d.get("jobs"), list) else []:
            if isinstance(j, dict):
                self.jobs.append({"file": str(j.get("file") or ""),
                                  "pd": number(j.get("pd")),
                                  "key": None if j.get("key") is None
                                  else number(j["key"])})
        marks = d.get("marks")
        for i, m in (marks if isinstance(marks, dict) else {}).items():
            if isinstance(m, dict):
                self.marks[str(i)] = self._mark(m)

    @staticmethod
    def _mark(m: Dict[str, Any]) -> Dict[str, Any]:
        def one(x: Dict[str, Any]) -> Dict[str, Any]:
            try:
                start = float(x.get("from") or 0.)   # (may be under 0)
            except (TypeError, ValueError):
                start = 0.
            return {"from": start, "since": number(x.get("since")),
                    "told": number(x.get("told")), "done": number(x.get("done"))}
        undo = m.get("undo")
        return dict(one(m), undo=one(undo) if isinstance(undo, dict)
                    else None)

    def save(self) -> None:
        """Written whole beside the old one, then put in its place: a
        power cut leaves one or the other. OSError: not written."""
        text = json.dumps({
            "on": self.on, "total": round(self.total, 1),
            "floor": self.floor, "looked": round(self.looked),
            "seen": round(self.seen), "jobs": self.jobs,
            "marks": self.marks})
        self._saved = time.monotonic()
        if text == self._stored:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, self.path)
        self._stored = text

    def save_due(self) -> bool:
        return time.monotonic() - self._saved >= SAVE_EVERY

    # ---- the count -------------------------------------------------------

    def _passed(self, now: float) -> float:
        """Seconds since the job was last looked at: the most a job can
        have printed since. (Both clocks: one stands still while a
        computer sleeps, the other can be set.)"""
        mono = time.monotonic()
        by = [now - self.seen] if self.seen else []
        if self._mono is not None:
            by.append(mono - self._mono)
        self.seen, self._mono = now, mono
        return max(0., max(by, default=0.)) + SLACK

    def live(self, file: str, pd: Any, active: bool,
             left: Optional[float] = None) -> None:
        """The print job as the printer has it now. active: printing or
        paused; else what it says about the last one. left: at most this
        much more counted (a printer whose print time is worked out here:
        the time the print had left when it was last seen)."""
        pd = number(pd)
        room = self._passed(time.time())
        if left is not None:
            room = min(room, left)
        job = self.jobs[-1] if self.jobs else None
        if job is None or job["file"] != file or pd < job["pd"] - SLACK:
            if not active:
                return              # (nothing of this one was seen)
            job = {"file": file, "pd": 0., "key": None}
            self.jobs = self.jobs[-(JOBS_KEPT - 1):] + [job]
        self.total += min(max(0., pd - job["pd"]), room)
        job["pd"] = max(pd, job["pd"])

    def begin(self, file: str, pd: Any) -> None:
        """A print job started just now. What it says it has printed (one
        resumed after a power cut can say hours) isn't new."""
        self._passed(time.time())
        self.jobs = self.jobs[-(JOBS_KEPT - 1):] + [
            {"file": file, "pd": number(pd), "key": None}]

    def past(self, jobs: List[Dict[str, Any]], file: str, pd: Any,
             active: bool) -> None:
        """The printer's job history since `floor` (any order), and the
        print job as it is now: what isn't counted yet is."""
        now = time.time()
        # (a job from when the printer's clock was wrong, years ahead,
        # would have every later one taken for an old one)
        if self.floor is not None and self.floor > now + DAY:
            self.floor = None
        jobs = sorted((j for j in jobs if isinstance(j, dict)
                       and 0. < number(j.get("start_time")) <= now + DAY),
                      key=lambda j: number(j["start_time"]))
        pd = number(pd)
        running = jobs[-1] if active and jobs and \
            jobs[-1].get("status") == "in_progress" else None
        if self.floor is None:
            # The first look: what was printed before isn't counted
            done = [j for j in jobs if j is not running]
            self.floor = number(done[-1]["start_time"]) if done else 0.
        # The job counted live that is still running
        mine = None
        if active and self.jobs:
            last = self.jobs[-1]
            key = number(running["start_time"]) if running else None
            if last["file"] == file and last["pd"] <= pd + SLACK and \
                    None in (last["key"], key) or \
                    key is not None and last["key"] == key:
                mine = last
        if mine is not None and mine["key"] is None and running is None \
                and jobs and str(jobs[-1].get("filename") or "") == file:
            # (Moonraker restarted under the print: its history has the
            # job as interrupted, though it goes on)
            mine["key"] = number(jobs[-1]["start_time"])
        waiting = [j for j in self.jobs if j is not mine]
        gained = 0.
        for j in jobs:
            start = number(j["start_time"])
            if j is running or start <= self.floor:
                continue
            self.floor = start
            if j.get("status") == "in_progress" or (
                    mine is not None and mine["key"] == start):
                continue            # (never ended there; or goes on)
            took = number(j.get("print_duration"))
            end = number(j.get("end_time"))
            had = next((x for x in waiting if x["key"] == start), None) or \
                next((x for x in waiting if x["key"] is None
                      and x["file"] == str(j.get("filename") or "")
                      and x["pd"] <= took + SLACK), None)
            if had is not None:
                waiting = waiting[waiting.index(had) + 1:]
                gained += max(0., took - had["pd"])
            else:
                gained += min(took, max(0., end - start)) if end else took
        if self.looked:
            gained = min(gained, max(0., now - self.looked))
        self.total += gained
        self.looked = now
        self.jobs = [] if mine is None else [mine]
        if active:
            if mine is None:
                mine = {"file": file, "pd": 0., "key": None}
                self.jobs = [mine]
            if running is not None:
                mine["key"] = number(running["start_time"])

    # ---- the reminders ---------------------------------------------------

    def follow(self, items: List[Dict[str, Any]], file: str = "",
               pd: Any = 0., active: bool = False) -> None:
        """The list as it is saved now: a mark for each new one. The first
        one starts the counting. A mark whose reminder is gone is kept: the
        list may be back (a mistake in the file, a backup restored)."""
        now = time.time()
        if items and not self.on:
            self.on = True
            self.floor, self.looked, self.jobs = None, 0., []
            self._passed(now)
            if active:
                self.begin(file, pd)
        elif not items:
            self.on = False
        for i in items:
            if i["id"] not in self.marks:
                used = i.get("used") or 0
                self.marks[i["id"]] = {
                    "from": self.total - (used * HOUR if i["unit"] == "hours"
                                          else 0.),
                    "since": now - (used * DAY if i["unit"] == "days"
                                    else 0.),
                    "told": 0., "done": 0., "undo": None}
        keep = {i["id"] for i in items}
        for k in [k for k in self.marks if k not in keep][:-MARKS_KEPT]:
            del self.marks[k]

    def count(self, item: Dict[str, Any]) -> int:
        """Whole print hours, or days, since its job was last done."""
        m = self.marks.get(item["id"])
        if m is None:
            return int(item.get("used") or 0)
        if item["unit"] == "days":
            return int(max(0., time.time() - m["since"]) // DAY)
        return int(max(0., self.total - m["from"]) // HOUR)

    def due(self, item: Dict[str, Any]) -> bool:
        return self.count(item) >= item["every"]

    def to_tell(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The ones due that weren't told of in the last week."""
        now = time.time()
        if now < CLOCK_SET:
            return []           # (a printer just switched on, no network yet)
        # (told a little ahead of now: this clock was put back since)
        return [i for i in items if i["id"] in self.marks and self.due(i)
                and abs(now - self.marks[i["id"]]["told"]) >= AGAIN]

    def told(self, items: List[Dict[str, Any]]) -> None:
        for i in items:
            if i["id"] in self.marks:
                self.marks[i["id"]]["told"] = time.time()

    def done(self, ident: str) -> bool:
        """The job was done: its count starts over. Pressed twice, Undo
        still goes back to the count from before."""
        m = self.marks.get(ident)
        if m is None:
            return False
        now = time.time()
        old = {k: m[k] for k in ("from", "since", "told", "done")}
        if m["undo"] and self.total - m["from"] < 60. and \
                0 <= now - m["done"] < 60.:
            old = m["undo"]
        self.marks[ident] = {"from": self.total, "since": now, "told": 0.,
                             "done": now, "undo": old}
        return True

    def undo(self, ident: str) -> bool:
        """The last Done taken back: what was counted since then counts
        on top of what there was."""
        m = self.marks.get(ident)
        if m is None or not m["undo"]:
            return False
        self.marks[ident] = dict(m["undo"], undo=None)
        return True

    def view(self, items: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """For the page: each one's count, whether it's due, and its last
        Done (with Undo while that can be taken back)."""
        out = {}
        for i in items:
            m = self.marks.get(i["id"]) or {}
            out[i["id"]] = {"count": self.count(i), "due": self.due(i),
                            "done": int(m.get("done") or 0),
                            "undo": bool(m.get("undo"))}
        return out
