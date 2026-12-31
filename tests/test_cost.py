#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What a print cost, in Print complete and Print cancelled (cost.py).

  python3 tests/test_cost.py [test_name ...]
"""

import asyncio
import contextlib
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_pushraker as tp  # noqa: E402
import test_review_core as rc  # noqa: E402
from pushraker import cost, gmeta  # noqa: E402
from pushraker import settings as st  # noqa: E402

JobEvent = tp.JobEvent
_passes = _failures = 0
E = "extruder"


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


class Http:
    """Spoolman: its spools and its currency."""

    def __init__(self, spools, currency=None, fails=0):
        self.spools, self.currency, self.fails = spools, currency, fails
        self.asked = []

    async def get(self, url, enable_cache=False):
        self.asked.append(url.split("/api/v1/")[1])
        if self.fails:
            self.fails -= 1
            raise OSError("connection refused")
        if url.endswith("/setting/currency"):
            return tp.Resp(200, {"value": f'"{self.currency or "EUR"}"',
                                 "is_set": bool(self.currency),
                                 "type": "string"})
        spool = self.spools.get(int(url.rsplit("/", 1)[1]))
        return tp.Resp(200, spool) if spool else tp.Resp(404, None)


async def printed(steps, end="complete", grams=(30.,), mm=(10000.,),
                  one_head=True, settings=None, meta=None, spoolman=None,
                  ids=(), active=0, kinds=("PLA", "PETG", "TPU", "ABS"),
                  took=3600., wait=0.):
    """What the last notification of a print says, and its event."""
    server, c, log = rc.mk(["complete", "cancelled"])
    if one_head:
        for k in ("extruder1", "extruder2", "extruder3",
                  "print_task_config"):
            tp.STATE.pop(k, None)
    else:
        tp.STATE["print_task_config"] = {
            "filament_spool_id": list(ids),
            "extruder_map_table": [0, 1, 2, 3]}
    tp.META.update(filament_weight=list(grams), filament_total=sum(mm),
                   filament_type=";".join(kinds[:len(grams)]), **(meta or {}))
    tp.STATE["toolhead"] = {"extruder": E}
    tp.STATE["exclude_object"] = {"excluded_objects": []}
    s = tp.ps("printing", filament_used=0.)
    tp.STATE["print_stats"] = s
    tp.STATE["virtual_sdcard"] = {"file_position": 1000, "progress": 0}
    c.settings = dict(c.settings or st.defaults("U1"), **(settings or {}))
    await server.handlers["server:klippy_ready"]()
    c.env.spoolman_url = "http://spools.test" if spoolman else ""
    if spoolman:
        real = server.lookup_component

        def lookup(name, *default):
            if name == "http_client":
                return spoolman
            if name == "spoolman":
                return type("S", (), {"spool_id": active})()
            return real(name, *default)
        server.lookup_component = lookup
    await server.handlers["job_state:state_changed"](JobEvent.STARTED, {}, s)
    await tp.came(lambda: c._job_active)
    await asyncio.sleep(.1 + wait)
    c._job_slicer = {
        "filament used [mm]": ",".join(map(str, mm)),
        "filament used [g]": ",".join(map(str, grams)),
        "filament_type": ";".join(kinds[:len(grams)])}
    events = []
    real_event = c._cost_event

    def event(*a):
        events.append(real_event(*a))
        return dict(events[-1])
    c._cost_event = event
    used = 0.
    for what, used in steps:
        data = {"print_stats": {"filament_used": used}}
        if what:
            data["toolhead"] = {"extruder": what}
        await rc.status(c, **data)
    asked = len(spoolman.asked) if spoolman else 0
    await rc.job(server, JobEvent.COMPLETE if end == "complete"
                 else JobEvent.CANCELLED, end, filament_used=used,
                 print_duration=took)
    await tp.came(lambda: any(e["ok"] for e in log), 5.)
    if spoolman:
        check("...Spoolman isn't asked at the end",
              len(spoolman.asked) == asked, spoolman.asked)
    for t in list(c._tasks):
        t.cancel()
    body = log[-1]["body"] if log else ""
    return next((x for x in body.split("\n") if x.startswith("Cost")), ""), \
        events[-1] if events else {}, body


# Print complete and cancelled, changed to say it
SAID = "Cost: {{ event.cost_text }} / {{ job.cost }}"
ON = {"templates": {k: {"contents": SAID} for k in ("complete", "cancelled")}}


async def test_numbers():
    print("What is typed, and what is shown")
    check("a comma or a point", cost.amount("24,5") == cost.amount("24.5")
          == 24.5)
    check("not a price", [cost.amount(x) for x in (
        "", "-1", "1e9", "nan", "1.2.3", "abc", None)] == [None] * 7)
    got, bad = cost.parse_prices("PLA=20, PETG CF = 31.5, x=, =4, pla=3")
    check("prices, and what isn't one", got == {"PLA": 20, "PETG CF": 31.5}
          and bad == ["x=", "=4", "pla=3"], (got, bad))
    p = {"PLA": 20., "other": 40.}
    check("by the exact material, else any other's",
          (cost.typed(p, "pla"), cost.typed(p, "PLA-CF")) == (.02, .04))
    check("...or not at all", cost.typed({"PLA": 20.}, "PLA-CF") is None)
    check("the currency", [cost.shown(4.2, c) for c in (
        "", "€", "$", "US$", "USD", "₽", "£", "₱", "₡", "kr")] == [
            "4.20", "4.20 €", "$4.20", "US$4.20", "4.20 USD", "4.20 ₽",
            "£4.20", "₱4.20", "₡4.20", "4.20 kr"])
    check("...one with nothing smaller", cost.shown(4.2, "JPY") == "4 JPY")
    check("...¥ is the yuan's too: 0.48 isn't ¥0",
          cost.shown(.48, "¥") == "¥0.48")
    check("a kWh for 0.28765, as it is written back",
          cost.plain_amount(cost.amount("0,28765")) == "0.28765")
    check("120 W for 2 hours at 0.50",
          abs(cost.electricity("120", "0.5", 7200) - .12) < 1e-9)
    check("only one of the two", cost.electricity("120", "", 7200) is None)


async def test_spoolman_price():
    print("A spool's price in Spoolman")
    fil = {"price": 20., "weight": 1000.}
    for name, spool, want in (
            ("the filament's", {"filament": fil}, .02),
            ("the spool's own first", {
                "price": 9., "initial_weight": 500., "filament": fil}, .018),
            ("...by the filament's weight", {
                "price": 9., "filament": {"weight": 750.}}, .012),
            ("free", {"price": 0., "filament": fil}, 0.),
            ("no price", {"filament": {"weight": 1000.}}, None),
            ("no weight", {"price": 9., "filament": {}}, None),
            ("not a spool", None, None)):
        check(name, cost.of_spool(spool) == want, cost.of_spool(spool))


async def test_files():
    print("The price in the file, by slicer")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.gcode")

        def of(text, grams, tool=0):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            got = cost.of_file(gmeta.from_file(path), tool, grams)
            return None if got is None else round(got, 5)
        orca = ("; filament used [g] = 10.00, 5.00\n; filament cost = 0.25, "
                "0.20\n; total filament cost = 0.45\n"
                "; filament_cost = 25,40\n")
        check("OrcaSlicer, Creality Print, PrusaSlicer: each filament's",
              (of(orca, {0: 10, 1: 5}), of(orca, {0: 10, 1: 5}, 1))
              == (.025, .04))
        check("Bambu Studio: only the price per kilogram",
              of("; filament_cost = 24.99\n", {0: 10}) == .02499)
        check("without the settings: from what it costs",
              of("; filament cost = 0.30\n", {0: 10}) == .03)
        check("only the total",
              of("; total filament cost = 0.30\n", {0: 10}) == .03)
        check("Cura, where its start G-code writes it",
              of("; Filament cost = [0.3]\nG28\n", {0: 10}) == .03)
        check("no price entered: 0 isn't free", of(
            "; filament_cost = 0,0\n; total filament cost = 0.00\n",
            {0: 10}) is None)
        check("...for one of two", of("; filament_cost = 25,0\n",
                                      {0: 10, 1: 5}, 1) is None)


async def test_line():
    print("The values, in a text that has them")
    price = {"cost_per_kg": "PLA=20, PETG=40", "cost_currency": "€"}
    got, ev, body = await printed([(None, 5000.), (None, 8000.)],
                                  settings={**ON, **price})
    check("what was really used, not what was planned: 24 g; job.cost too",
          got == "Cost: 0.48 € / 0.48" and ev["cost"] == .48, body)
    got, _e, body = await printed([(None, 5000.)], "cancelled",
                                  settings={**ON, **price})
    check("cancelled: as far as it came", got == "Cost: 0.30 € / 0.3", body)
    got, _e, body = await printed([(None, 8000.)], settings=price)
    check("the default text never says it", "ost" not in body
          and "24 g" in body, body)
    _g, ev, body = await printed([(None, 8000.)], settings={
        "cost_watts": "100", "cost_kwh": "1"})
    check("only electricity known: not said to be the cost",
          ev["cost"] is None and ev["cost_electricity"] == .1, ev)
    _g, ev, body = await printed([(None, 8000.)], settings={
        **price, "cost_watts": "100", "cost_kwh": "1"})
    check("with electricity", ev["cost_text"] == "0.58 €"
          and ev["cost_filament"] == .48, ev)
    _g, ev, body = await printed([(None, 8000.)], settings=price,
                                 meta={"filament_price": [50.]})
    check("the typed price before the file's", ev["cost"] == .48, ev)
    _g, ev, body = await printed([(None, 8000.)], settings={
        "cost_per_kg": "PETG=40"}, meta={"filament_price": [50.]})
    check("...the file's, for a material that isn't in the list",
          ev["cost"] == 1.2, ev)
    _g, ev, body = await printed([(None, 8000.)], settings={
        "cost_per_kg": "PETG=40, other=10"}, meta={"filament_price": [50.]})
    check("...but not where Any other is filled in", ev["cost"] == .24, ev)
    _g, ev, body = await printed([(None, 8000.)], settings={
        "cost_per_kg": "PLA=0"}, meta={"filament_price": [50.]})
    check("...a typed 0 is a price", ev["cost_text"] == "0.00", ev)
    _g, ev, body = await printed([(None, 8000.)], settings={
        "cost_per_kg": "nonsense"})
    check("a mistake typed into the settings file: still sent",
          ev["cost"] is None and "24 g" in body, body)


async def test_plate_materials():
    print("A Bambu plate names only the filaments it uses")
    server, c, log = rc.mk(["complete"])
    c._meta = lambda f, fm=None: {
        "filament_type": "PETG;PLA", "filament_weights": [0., 10., 20.]}
    c._job_filename, c._job_slicer = "a.3mf", {}
    c.settings = dict(st.defaults("U1"), cost_per_kg="PLA=20, PETG=40")
    got = c._cost_per_gram("a.3mf", [1, 2], {1: 10., 2: 20.})
    check("each its own material", got == {1: .04, 2: .02}, got)


async def test_restarted():
    print("Pushraker restarted: a condition with job.cost")
    server, c, log = rc.mk(["complete"])
    c._custom_before = {"dear": ("job.cost > 10", c._print_id())}
    c._job_active, c._marks_due = True, False
    one = {"name": "dear", "when": "job.cost > 10"}
    text = st.when_template("job.cost > 10")
    c._cost_coming = True
    check("the spool's price not here yet: not news when it comes",
          c._custom_unknown(one, text))
    c._cost_coming = False
    check("...here, and false: false", not c._custom_unknown(one, text))
    http = Http({3: {"price": 30., "initial_weight": 1000.}})
    real = server.lookup_component
    server.lookup_component = lambda n, *a: http if n == "http_client" \
        else type("S", (), {"spool_id": 3})() if n == "spoolman" \
        else real(n, *a)
    c.env.spoolman_url, c.settings = "http://spools.test", dict(
        st.defaults("U1"), **ON)
    c._cost_coming = True
    ids = tp.STATE.get("print_task_config")
    c._status["print_task_config"] = {"filament_spool_id": [3, 0, 0, 0]}
    task = asyncio.ensure_future(c._cost_watch(c._filament_job))
    await tp.came(lambda: not c._cost_coming)
    check("...known once Spoolman has said it", c._cost_prices.get(3) == .03
          and not c._cost_coming, (c._cost_prices, http.asked, ids))
    task.cancel()


async def test_several():
    print("Several filaments")
    two = dict(grams=(30., 12.), mm=(10000., 4000.), one_head=False)
    steps = [(None, 6000.), ("extruder1", 6000.), (None, 10000.)]
    # 18 g PLA, 12 g PETG
    _g, ev, _b = await printed(steps, settings={
        "cost_per_kg": "PLA=20, PETG=50"}, **two)
    check("each at its own price", (ev["cost_text"], ev[0], ev[1])
          == ("0.96", .36, .6), ev)
    _g, ev, _b = await printed(steps, settings={"cost_per_kg": "PLA=20"},
                               **two)
    check("one without a price: no sum that leaves it out",
          ev[0] == .36 and ev[1] is None and ev["cost"] is None, ev)
    _g, ev, _b = await printed(steps, settings={
        "cost_per_kg": "PLA=20, other=100"}, **two)
    check("...any other's", ev["cost"] == 1.56, ev)
    # Which spool is on which toolhead: Spoolman's price for one of them
    http = Http({7: {"filament": {"price": 100., "weight": 1000.}}}, "USD")
    _g, ev, _b = await printed(steps, settings={
        **ON, "cost_per_kg": "PLA=20, PETG=50"}, spoolman=http,
        ids=(0, 7, 0, 0), **two)
    check("one from Spoolman, one typed; Spoolman's currency",
          ev["cost_text"] == "1.56 USD", (ev, http.asked))


async def test_spoolman():
    print("Spoolman, the printer's one spool")
    spools = {3: {"price": 30., "initial_weight": 1000., "filament": {}}}
    price = {"cost_per_kg": "PLA=20", "cost_currency": "$"}
    s = {**ON, **price}

    async def cost_of(http, settings=s, **kw):
        return (await printed([(None, 8000.)], settings=settings, active=3,
                              spoolman=http, **kw))[1]["cost_text"]
    http = Http(spools)
    check("before the file and the typed price",
          await cost_of(http) == "$0.72", http.asked)
    check("...its currency isn't asked for when one is typed",
          http.asked == ["spool/3"], http.asked)
    http = Http(spools)
    await cost_of(http, price)
    check("no text that has the cost: never asked", not http.asked,
          http.asked)
    http = Http(spools)
    await cost_of(http, dict(price, custom=[dict(
        st.CUSTOM_DEFAULT, name="dear", when="job.cost > 10")]))
    check("...a custom notification's condition has it: asked",
          http.asked == ["spool/3"], http.asked)
    http = Http(spools, fails=99)
    check("Spoolman is off: the typed price",
          await cost_of(http) == "$0.48", http.asked)
    http = Http(spools, fails=1)
    poll, tp.pn.FILAMENT_POLL = tp.pn.FILAMENT_POLL, .05
    try:
        got = await cost_of(http, wait=.3)
    finally:
        tp.pn.FILAMENT_POLL = poll
    check("...back during the print: asked again", got == "$0.72",
          http.asked)


async def test_settings():
    print("The settings")
    env = st.Env(name="U1")
    now = st.defaults("U1")

    def refused(**kw):
        try:
            st.validate(kw, now, env)
        except st.ConfigError as e:
            return e.field
        return None
    s = st.validate({"cost_currency": " $ ",
                     "cost_per_kg": "PLA = 20.0,PETG=24.50",
                     "cost_watts": "120", "cost_kwh": "0,64"}, now, env)
    check("written one way", [s[k] for k in (
        "cost_currency", "cost_per_kg", "cost_watts", "cost_kwh")] == [
            "$", "PLA=20, PETG=24.5", "120", "0.64"], s)
    check("what can't be used is refused, by its field", [
        refused(cost_per_kg="PLA=x"), refused(cost_per_kg="=20"),
        refused(cost_watts="much"), refused(cost_kwh="-1"),
        refused(cost_currency="1 €")] == [
            "cost_per_kg", "cost_per_kg", "cost_watts", "cost_kwh",
            "cost_currency"])


async def test_week_late():
    """The week's cost, due while Pushraker was off."""
    print("What the week cost, late")
    from pushraker import examples
    when = 1798362000.                  # Sunday 27 Dec 2026, 9:00 UTC
    note = next(x for x in examples.examples() if x["id"] == "week_cost")
    cust = tp.pn.cfgmod.clean_custom([note["set"]])
    rid = tp.pn.cfgmod.custom_rid(cust[0]["name"])
    real, clock = time.time, [0.]
    path = os.path.join(tp.WORK, "data", "pushraker", "custom.json")

    async def start(at, c=None, notes=cust, zone="UTC"):
        """Pushraker (or the one that runs, c) looks at `at`: what it sends."""
        clock[0] = at
        if c is not None:
            c._custom_sent.clear()      # (its gap goes by another clock)
        if c is None:
            tp.reset_world()
            _server, c = tp.make({"timezone": zone}, {
                rid: [("ntfy", tp.FakeService(log, "ntfy"), False)]})
            c._custom_path = path
            c.settings = dict(c.settings or tp.pn.cfgmod.defaults("U1"),
                              custom=notes)
        log.clear()
        await c._custom_check(True)
        await parts.pause(.3)
        return c, [e["title"] for e in log]
    log = []
    time.time = lambda: clock[0]

    def fresh():
        with contextlib.suppress(OSError):
            os.remove(path)
    try:
        fresh()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        c, got = await start(when - 2 * 86400)
        check("written on a Friday: nothing yet", not got, got)
        _c, got = await start(when + 5 * 3600)
        check("off on Sunday at 9:00, on at 14:00: sent then", len(got) == 1,
              got)
        _c, got = await start(when + 6 * 3600)
        check("...once", not got, got)
        c, got = await start(when + 7 * 86400 - 60)
        check("the next Sunday, a minute early: not yet", not got, got)
        _c, got = await start(when + 7 * 86400 + 5, c)
        check("...on time", len(got) == 1, got)
        _c, got = await start(when + 7 * 86400 + 3600)
        check("...and not again after a restart", not got, got)
        c, got = await start(when + 16 * 86400)
        check("off until Tuesday: sent on Tuesday", len(got) == 1, got)
        _c, got = await start(when + 23 * 86400, c)
        check("asleep for a week, and the same Pushraker goes on: sent",
              len(got) == 1, got)
        fresh()
        _c, got = await start(when + 28 * 86400 + 4 * 3600)
        check("written on a Sunday afternoon: not that Sunday's", not got, got)
        # A printer whose clock begins at an old date at each start
        for old in (60., 1770000000.):
            fresh()
            await start(when - 86400)
            c, _got = await start(when - 60)
            _c, got = await start(when + 5, c)
            check("(told on Sunday)", len(got) == 1, got)
            c, got = await start(old)
            check("switched on, its clock not set: nothing", not got, got)
            _c, got = await start(when + 2 * 86400, c)
            check("...set to Tuesday: not told again", not got, got)
        # Its time isn't on a half hour of UTC
        for zone, off, text in (("Asia/Kathmandu", -(5 * 3600 + 2700), ""),
                                ("UTC", 900, " and event.time.minute >= 15")):
            part = [dict(cust[0], when=cust[0]["when"].replace(
                ">= 9", "== 9") + text)] if text else cust
            fresh()
            c, got = await start(when + off - 60, notes=part, zone=zone)
            _c, got = await start(when + off + 3, c)
            check(f"{zone}{text}: on time", len(got) == 1, got)
            for later in (3600, 2 * 3600, 3 * 3600, 5 * 3600):
                _c, got = await start(when + off + later, notes=part,
                                      zone=zone)
                check(f"...{later // 3600} h later, restarted: not again",
                      not got, got)
        # Switched off that Sunday, Pushraker running
        fresh()
        c, _got = await start(when - 86400)
        rows, c.rows = c.rows, {}
        await start(when + 60, c)
        c.rows = rows
        _c, got = await start(when + 3 * 86400, c)
        check("switched off on Sunday, on again on Wednesday: not sent late",
              not got, got)
        _c, got = await start(when + 7 * 86400 + 5, c)
        check("...the next Sunday's is", len(got) == 1, got)
        fresh()
        c, _got = await start(when, notes=[dict(cust[0], when="")])
        c._custom_save(True)        # (one without a When: no error)
        other = [dict(cust[0], title="Lights off", contents="")]
        fresh()
        await start(when - 86400, notes=other)
        _c, got = await start(when + 5 * 3600, notes=other)
        check("another notification at a time: never late", not got, got)
    finally:
        time.time = real


async def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")
             and asyncio.iscoroutinefunction(v)]
    want = sys.argv[1:]
    for t in tests:
        if not want or t.__name__ in want:
            await t()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
