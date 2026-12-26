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
    pn._ERRORS_SEEN.clear()
    print("ok")

asyncio.run(main())
