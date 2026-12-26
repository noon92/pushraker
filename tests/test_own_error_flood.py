"""Pushraker errors: an error whose cause reads differently every time
is not a notification every time (ERROR_MOST in one ERROR_EVERY)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import component as pn  # noqa: E402


class Stub:
    rows = {pn.ERROR_ROW: 1}
    name = ""

    def __init__(self):
        self.sent = []

    def _title(self, row):
        return "Pushraker error"

    async def _send(self, row, title, body, **kw):
        self.sent.append(body)


async def main():
    pn._ERRORS_SEEN.clear()
    stub = Stub()
    for i in range(500):
        pn.PushNotifications._pushraker_error(
            stub, "can't save", f"OSError: at 0x{i:x}", key="log:x.py:1")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(stub.sent) == pn.ERROR_MOST, len(stub.sent)
    assert len(pn._ERRORS_SEEN) == pn.ERROR_MOST
    # An hour on: reported again, and the old ones forgotten
    for v in pn._ERRORS_SEEN.values():
        v[0] -= pn.ERROR_EVERY + 1
    pn.PushNotifications._pushraker_error(stub, "can't save", "new",
                                          key="log:x.py:1")
    await asyncio.sleep(0)
    assert len(stub.sent) == pn.ERROR_MOST + 1
    assert len(pn._ERRORS_SEEN) == 1
    # Errors that come back after their hour count among the new ones: no
    # more than ERROR_MOST in one hour, and none of their times is lost
    pn._ERRORS_SEEN.clear()
    stub.sent.clear()

    async def say(*causes):
        for cause in causes:
            pn.PushNotifications._pushraker_error(stub, "can't send", cause,
                                                  key="log:x.py:2")
        await asyncio.sleep(0)
    old = [f"old {i}" for i in range(pn.ERROR_MOST)]
    await say(*old, *old)
    for v in pn._ERRORS_SEEN.values():
        v[0] -= pn.ERROR_EVERY + 1
    stub.sent.clear()
    await say(*(f"new {i}" for i in range(pn.ERROR_MOST)), *old)
    assert len(stub.sent) == pn.ERROR_MOST, stub.sent
    for v in pn._ERRORS_SEEN.values():
        v[0] -= pn.ERROR_EVERY + 1
    stub.sent.clear()
    await say(old[0])
    assert len(stub.sent) == 1 and "3 times since" in stub.sent[0], stub.sent
    pn._ERRORS_SEEN.clear()
    print("ok")

asyncio.run(main())
