"""Status report: an interval made shorter during a print counts from then,
not from the old, longer one. Run: python3 tests/test_report_interval.py"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_pushraker as t  # noqa: E402


async def main() -> int:
    t.reset_world()
    log = []
    ntfy = t.FakeService(log, "ntfy")
    server, c = t.make({}, {"status_report": [("ntfy", ntfy, False)]})
    c.report_interval = 720.
    await t.start_job(server)
    t.META["gcode_start_byte"], t.META["gcode_end_byte"] = 0, 10000
    c._gcode_bytes = (0, 10000)

    async def at(duration, position):
        t.STATE["print_stats"]["print_duration"] = duration
        await c._on_status_update(
            {"print_stats": {"print_duration": duration, "info": {}},
             "virtual_sdcard": {"file_position": position,
                                "progress": position / 10000}}, 0)
        await asyncio.sleep(0.3)
    await at(10, 100)
    await at(20, 200)
    ok = c._report_next == 43200. and not log
    c.report_interval = 30.   # as a save of the settings applies it
    await at(600, 1000)
    ok = ok and c._report_next == 2400. and not log
    await at(2500, 5000)
    ok = ok and len(log) == 1
    print(("ok   " if ok else "FAIL ")
          + "a shorter interval set during a print is used from then on",
          len(log), c._report_next)
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
