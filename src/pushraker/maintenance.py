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
import datetime
import hmac
import json
import logging
import os
import re
import secrets
import time
from typing import Any, Dict, List, Optional, Set

HOUR = 3600.
DAY = 86400.
MAX = 50                    # reminders a printer
NAME_MAX = 60
EVERY_MAX = 100000          # hours
REPEAT_DAYS_MAX = 365       # Maintenance due repeated: every so many days
REPEAT_TIMES_MAX = 100      # ...and so many times
RX_ID = re.compile(r"[a-z0-9]{4,16}")
SAVE_EVERY = 600.           # s, the count written during a print
SLACK = 5.                  # s, two readings of the same moment
LAST = ".last"              # the file as it was some time ago, beside it
UNREAD = ".unread"          # one that couldn't be read, kept
LAST_EVERY = 600.           # s, how often .last is brought up at most
JOBS_KEPT = 20
MARKS_KEPT = 100

STOPS_KEPT = 10             # links of Stop reminding that still work

# stopped: its repeats, by Stop reminding (until it is done, or due anew)
NOT_TOLD: Dict[str, Any] = {"told": 0., "first": 0., "times": 0,
                            "stopped": False}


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
        # Each reminder: from (the counter when it was done), told (when
        # last notified, 0: not yet), first (when the first time), times
        # (how often), done (when Done was pressed), undo (those from
        # before that). A version from before the repeats leaves first and
        # times out: told once then (_mark)
        self.marks: Dict[str, Dict[str, Any]] = {}
        # Stop reminding: each notification's key, and what it was about
        # (each reminder with its last Done: once that is another, the
        # key is good for nothing more), the newest last
        self.stops: Dict[str, Dict[str, float]] = {}
        # Held back by a destination's Do not disturb: the reminders each
        # one wasn't told of yet, by its name (kept over a restart)
        self.owed: Dict[str, Set[str]] = {}
        # Told while the clock was known to be behind; and since when one
        # is dated in the future (told while the clock was ahead)
        self._unsure: Set[str] = set()
        self._ahead: Dict[str, float] = {}
        self._mono: Optional[float] = None
        self._saved = 0.
        self._stored = ""
        self._last: Optional[float] = None      # when .last was made
        # The file is there and couldn't be read (too many open files,
        # say): nothing is counted or written until it can be (again)
        self.unread = False
        self._load()

    # ---- the file --------------------------------------------------------

    @staticmethod
    def _read(path: str) -> Optional[Dict[str, Any]]:
        """The counts in a file; None without one, or one that is damaged.
        OSError: it can't be read now."""
        try:
            with open(path, "rb") as f:
                d = json.loads(f.read().decode("utf-8"))
        except FileNotFoundError:
            return None
        except (ValueError, RecursionError):
            return None
        return d if isinstance(d, dict) else None

    def _load(self) -> None:
        try:
            d = self._read(self.path)
            if d is None:
                # (none, empty or cut short by a power cut: the one from
                # some time before, and the prints since from the job
                # history)
                d = self._read(self.path + LAST)
                if os.path.exists(self.path):
                    os.replace(self.path, self.path + UNREAD)
                    logging.warning(
                        "[pushraker] %s was damaged (kept as %s): %s",
                        self.path, self.path + UNREAD,
                        "the counts from before are used" if d
                        else "the counts start over")
        except OSError as e:
            if not self.unread:
                logging.warning("[pushraker] can't read %s: %s (tried "
                                "again)", self.path, e)
            self.unread = True
            return
        self.unread = False
        if d is None:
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
        stops = d.get("stops")
        for k, about in (stops if isinstance(stops, dict) else {}).items():
            if isinstance(about, dict):
                self.stops[str(k)] = {str(i): number(v)
                                      for i, v in about.items()}
        owed = d.get("owed")
        for n, ids in (owed if isinstance(owed, dict) else {}).items():
            if isinstance(ids, list):
                self.owed[str(n)] = {str(i) for i in ids}

    @staticmethod
    def _mark(m: Dict[str, Any]) -> Dict[str, Any]:
        def one(x: Dict[str, Any]) -> Dict[str, Any]:
            try:
                start = float(x.get("from") or 0.)   # (may be under 0)
            except (TypeError, ValueError):
                start = 0.
            told = number(x.get("told"))
            return {"from": start, "told": told,
                    "first": told and (number(x.get("first")) or told),
                    "times": told and (int(number(x.get("times"))) or 1),
                    "done": number(x.get("done")),
                    "stopped": bool(told) and x.get("stopped") is True}
        undo = m.get("undo")
        return dict(one(m), undo=one(undo) if isinstance(undo, dict)
                    else None)

    def again(self) -> bool:
        """Read again after it couldn't be. True: now it was."""
        if not self.unread:
            return False
        self._load()
        return not self.unread

    def save(self) -> None:
        """Written whole beside the old one, then put in its place. Not
        forced to the disk (that can take long, on Moonraker's event loop
        in the middle of a print), so a power cut can leave it empty: the
        one from before stays beside it (.last). OSError: not written."""
        if self.unread:
            return
        text = json.dumps({
            "on": self.on, "total": round(self.total, 1),
            "floor": self.floor, "looked": round(self.looked),
            "seen": round(self.seen), "jobs": self.jobs,
            "marks": self.marks, "stops": self.stops,
            "owed": {n: sorted(x) for n, x in self.owed.items() if x}})
        self._saved = time.monotonic()
        if text == self._stored:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        if os.path.exists(self.path) and (
                self._last is None or self._saved - self._last >= LAST_EVERY):
            # (never one written just now, which may not be on the disk
            # either)
            os.replace(self.path, self.path + LAST)
            self._last = self._saved
        elif self._last is None:
            self._last = self._saved
        os.replace(tmp, self.path)
        self._stored = text

    def save_due(self) -> bool:
        return time.monotonic() - self._saved >= SAVE_EVERY

    # ---- the count -------------------------------------------------------

    def clock_behind(self) -> bool:
        """The clock says a time well before the newest print and the last
        look at the history (a printer without a battery clock, before the
        network has set it): what is new in the history can't be told now."""
        return min(self.floor or 0., self.looked) > time.time() + DAY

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
             active: bool) -> bool:
        """The printer's job history since `floor` (any order), and the
        print job as it is now: what isn't counted yet is. False: the
        clock is, or was, wrong and nothing was counted: to be asked
        again."""
        now = time.time()
        if self.clock_behind() or self.floor is None and any(
                number(j.get("start_time")) > now + DAY
                for j in jobs if isinstance(j, dict)):
            # (taken as the first look at this time, every print there is
            # would be new once the clock is right)
            return False
        # (a job from when the printer's clock was wrong, years ahead,
        # would have every later one taken for an old one: from the last
        # look on, instead)
        if self.floor is not None and self.floor > now + DAY:
            self.floor = self.looked or None
            return False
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
        return True

    # ---- the reminders ---------------------------------------------------

    def follow(self, items: List[Dict[str, Any]], file: str = "",
               pd: Any = 0., active: bool = False) -> None:
        """The list as it is saved now: a mark for each new one. The first
        one starts the counting. A mark whose reminder is gone is kept: the
        list may be back (a mistake in the file, a backup restored)."""
        if self.unread:
            return              # (its marks aren't known: none is made)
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
                self.marks[i["id"]] = {
                    "from": self.total - (i.get("used") or 0) * HOUR,
                    **NOT_TOLD, "done": 0., "undo": None}
            elif not self.due(i):
                # (told of, then given more hours: told again at those)
                self.marks[i["id"]].update(NOT_TOLD)
        keep = {i["id"] for i in items}
        for k in [k for k in self.marks if k not in keep][:-MARKS_KEPT]:
            del self.marks[k]

    def count(self, item: Dict[str, Any]) -> int:
        """Whole print hours since its job was last done."""
        m = self.marks.get(item["id"])
        if m is None:
            return int(item.get("used") or 0)
        return int(max(0., self.total - m["from"]) // HOUR)

    def due(self, item: Dict[str, Any]) -> bool:
        return self.count(item) >= item["every"]

    def to_tell(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """The ones due that weren't told of yet (again: to_repeat)."""
        return [i for i in items if i["id"] in self.marks and self.due(i)
                and not self.marks[i["id"]]["told"]]

    def told(self, items: List[Dict[str, Any]]) -> None:
        now = time.time()
        for i in items:
            m = self.marks.get(i["id"])
            if m is None:
                continue
            if not m["told"]:
                # (stopped: pressed while this first one was being sent)
                m.update(NOT_TOLD, first=now, stopped=m["stopped"])
            m.update(told=now, times=m["times"] + 1)
            if self.clock_behind():
                self._unsure.add(i["id"])

    def _next(self, m: Dict[str, Any], days: int,
              tz: Optional[datetime.tzinfo]) -> float:
        """When one that was told is told again: `days` after the last
        time, at the time of day of the first. (One told late, at night
        say, not again within half a day.)"""
        last = m["told"]
        try:
            at = datetime.datetime.fromtimestamp(m["first"], tz).time()
            day = datetime.datetime.fromtimestamp(last, tz).date()
            for more in (0, 1):
                got = datetime.datetime.combine(
                    day + datetime.timedelta(days=days + more), at,
                    tzinfo=tz).timestamp()
                if got >= last + (days - .5) * DAY:
                    return got
        except (OverflowError, ValueError, OSError):
            pass
        return last + days * DAY

    def to_repeat(self, items: List[Dict[str, Any]], days: int, times: int,
                  tz: Optional[datetime.tzinfo] = None,
                  joining: bool = False) -> List[Dict[str, Any]]:
        """The ones told of and still due whose turn it is again: every
        `days` (0: never), at most `times` more (0: until Done). A day that
        passed (a long print, everything off) isn't made up for: the next
        is counted from when it was told. joining: for a notification that
        goes out now, also those whose turn is within half a day, so that
        two jobs don't make two notifications a day."""
        if not days:
            return []
        now = time.time()
        self._dates_right(now)
        out = []
        for i in items:
            m = self.marks.get(i["id"])
            if m is None or not m["told"] or m["stopped"] or \
                    not self.due(i) or \
                    times and m["times"] > times:
                continue
            if self._next(m, days, tz) <= now or joining and \
                    self._next(m, days, tz) <= now + DAY / 2 and \
                    now - m["told"] >= (days - .5) * DAY:
                out.append(i)
        return out

    def _dates_right(self, now: float) -> None:
        """Told by a wrong clock: the days count from now. Behind: as soon
        as the clock is right. Ahead (it would wait for that date): after
        an hour, as the clock may only not be set yet."""
        if self._unsure and not self.clock_behind():
            for k in self._unsure & set(self.marks):
                if self.marks[k]["told"]:
                    self.marks[k].update(told=now, first=now)
            self._unsure.clear()
        ahead = {k for k, m in self.marks.items() if m["told"] > now + DAY}
        mono = time.monotonic()
        self._ahead = {k: self._ahead.get(k, mono) for k in ahead}
        for k, since in self._ahead.items():
            if mono - since >= HOUR:
                self.marks[k].update(told=now, first=now)

    def done(self, ident: str) -> bool:
        """The job was done: its count starts over. Pressed twice, Undo
        still goes back to the count from before."""
        m = self.marks.get(ident)
        if m is None:
            return False
        now = time.time()
        old = {k: m[k] for k in ("from", "told", "first", "times",
                                 "done", "stopped")}
        if m["undo"] and self.total - m["from"] < 60. and \
                0 <= now - m["done"] < 60.:
            old = m["undo"]
        self.marks[ident] = dict(NOT_TOLD, **{
            "from": self.total, "done": now, "undo": old})
        return True

    # ---- Stop reminding --------------------------------------------------

    def stop_key(self, items: List[Dict[str, Any]]) -> str:
        """The key of a notification about these: the one they had
        together before, or a new one."""
        about = {i["id"]: self.marks[i["id"]]["done"] for i in items
                 if i["id"] in self.marks}
        key = next((k for k, x in self.stops.items() if x == about),
                   None) or secrets.token_hex(16)
        self.stops.pop(key, None)
        self.stops[key] = about
        for k in list(self.stops)[:-STOPS_KEPT]:
            del self.stops[k]
        return key

    def stop_for(self, key: str, items: List[Dict[str, Any]]
                 ) -> List[Dict[str, Any]]:
        """What of a key's notification is still due (none: it is over)."""
        about = next((x for k, x in self.stops.items()
                      if hmac.compare_digest(k.encode(), key.encode())), {})
        return [i for i in items if i["id"] in about and i["id"] in self.marks
                and self.due(i)
                and self.marks[i["id"]]["done"] == about[i["id"]]]

    def stop(self, items: List[Dict[str, Any]], on: bool) -> None:
        for i in items:
            self.marks[i["id"]]["stopped"] = on

    def stopped(self, items: List[Dict[str, Any]]) -> bool:
        return all(self.marks[i["id"]]["stopped"] for i in items)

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
