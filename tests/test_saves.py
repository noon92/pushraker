#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Two saves at once, the second at every place where the first waits
(cameras, a lookup, the printer): nothing one of them adds is lost, and
nothing one of them removes comes back. Every kind of write against every
other, on a printer, and standalone with the same printer and with two
that share their destinations. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_saves.py [--all]
"""

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts  # noqa: E402
import test_core_fixes as F  # noqa: E402

pn, st, tp, patched, Request = F.pn, F.st, F.tp, F.patched, F.Request
WAITS = ("_env", "_push_hooks", "_mainsail_link", "_history_own")
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:900]}")


class Service:
    """A destination's service, never sent to here: made for each
    notification at each save, and a quarter of all the work."""

    def add(self, _url):
        return True

    def __iter__(self):
        return iter(())


def ntfy(i, name, **kw):
    return dict(st.new_destination("ntfy", i), name=name, enabled=True,
                server="https://ntfy.example.com", **kw)


def custom(name, **kw):
    return dict(st.CUSTOM_DEFAULT, name=name, when="1", title=name, **kw)


def base():
    s = st.defaults("U1")
    s.update(enabled=True, destinations=[
        ntfy("d1", "Phone", auth="token", secret="tk_1",
             secret_for="ntfy|ntfy.example.com"),
        ntfy("d2", "Tablet", auth="token", secret="tk_2",
             secret_for="ntfy|ntfy.example.com"),
        dict(st.new_destination("telegram", "tg"), name="Chat", enabled=True,
             secret="123456:" + "a" * 35, secret_for="telegram")],
        dest_channels={"d1": "one", "d2": "two"},
        custom=[custom("z", to=["d1"]), custom("y", to=["d2"])],
        hooks=[{"name": "base", "key": "k" * 40}])
    for r in s["rows"].values():
        r["to"] = ["d1", "tg"]
    s["templates"] = {"complete": {"title": "Mine"}}
    return s


def page(c):
    """What a page opened now would send."""
    v = st.public_view(c.settings, c.env, False, "1")
    p = {"enabled": True, "driver_temp": v["driver_temp"],
            "destinations": [{k: d[k] for k in (
                "id", "type", "name", "enabled", "server", "auth")}
                for d in v["destinations"]],
            "dest_channels": dict(v["dest_channels"]),
            "rows": {k: {"to": list(r["to"])} for k, r in v["rows"].items()},
            "custom": v["custom"]}
    v.pop("meta")
    return dict(json.loads(json.dumps(p)), page={"was": p, "loaded": v})


# Each kind of write: (the change, made from the page opened before both;
# n: whose it is), what must be there after it, what must not
async def add(c, p, n, _o):
    p["destinations"].append(ntfy("n" + n, "New" + n, auth="token",
                                  secret="tk_n" + n))
    p["dest_channels"]["n" + n] = "topic" + n
    p["rows"]["started"]["to"].append("n" + n)
    p["custom"].append(custom("c" + n, to=["n" + n]))
    await c._ep_config(Request("POST", p))


async def remove(c, p, _n, other):
    p["destinations"] = [d for d in p["destinations"] if d["id"] != "d2"]
    p["custom"] = [x for x in p["custom"] if x["name"] != "y"]
    await c._ep_config(Request("POST", p))
    if c.store.shared is not None and other is not c:
        other.store.forget_destinations({"d2"})     # (as the host does)


async def off(c, _p, _n, _o):
    await c._ep_config(Request("POST", {"enabled": False,
                                        "driver_temp": 77}))


async def reset(c, _p, _n, _o):
    await c._ep_backup(Request("POST", {"how": "reset_now",
                                        "sections": ["stock"]}))


async def restore(c, _p, n, _o):
    b = st.defaults("U1")
    b["hooks"] = []
    await c._ep_backup(Request("POST", {
        "how": "apply", "parts": ["general"],
        "destinations": [{k: v for k, v in ntfy("r" + n, "Back" + n).items()
                          if k not in st.SECRET_FIELDS}],
        "printer": dict(st.backup_printer(b, "1", "U1", ["general"]),
                        hooks=["again" + n])}))


async def hook(c, _p, n, _o):
    await c._ep_hooks(Request("POST", {"add": "h" + n}))


async def link(c, _p, n, _o):
    await c.set_plugin_link("p" + n, "http://192.168.1.9/")


async def lookup(c, _p, _n, _o):
    await c._retry_lookups()


async def system(c, _p, _n, _o):
    await c._ep_universal(Request("POST", {
        "rows": {"pushraker_error": {"to": ["d1"]}}, "templates": {}}))

OPS = [add, remove, off, reset, restore, hook, link, lookup, system]


def faults(op, n, s, removed, other=None):
    """What of this write isn't in its printer's settings after both."""
    ids = {d["id"]: d for d in s["destinations"]}
    names = [x["name"] for x in s["custom"]]
    out = []

    def want(what, ok):
        if not ok:
            out.append(f"{op.__name__}{n}: {what}")
    if op is add:
        want("its destination and token", (ids.get("n" + n) or {}).get(
            "secret") == "tk_n" + n)
        want("its topic", s["dest_channels"].get("n" + n) == "topic" + n)
        want("its custom notification", "c" + n in names)
    if op is restore:
        want("its destination", "r" + n in ids)
        want("its webhook", "again" + n in [h["name"] for h in s["hooks"]])
    if op is hook:
        want("its webhook", "h" + n in [h["name"] for h in s["hooks"]])
    if op is off and other is not reset:
        want("its setting", s["driver_temp"] == 77)
    if op is link:
        want("its link", "p" + n in s["plugin_links"])
    want("d1 with its token", (ids.get("d1") or {}).get("secret") == "tk_1")
    want("d1's topic", s["dest_channels"].get("d1") == "one")
    want("z and its destination", [x["to"] for x in s["custom"]
                                   if x["name"] == "z"] == [["d1"]])
    want("the webhook there was", "base" in [h["name"] for h in s["hooks"]])
    if not removed:
        want("d2 with its token", (ids.get("d2") or {}).get("secret")
             == "tk_2" and s["dest_channels"].get("d2") == "two")
    else:
        want("d2 stays removed", "d2" not in ids)
    return out


async def pair(first, second, where, at):
    """`first`, with `second` whole at its at-th wait: the faults.
    Without a second: how often `first` waits."""
    root = tempfile.mkdtemp(prefix="pair_", dir=tp.WORK)
    a = F.printer("A", os.path.join(root, "all"))
    b = F.printer("B", os.path.join(root, "all")) if where == "two" else a
    if where == "printer":
        a.store.shared = None
    # (one of them running, as it is once Klipper is ready)
    a._ready_once = True
    for c in {a, b}:
        c.store.save(base())
        c.env = await c._env()
        await c._refresh()
    pages = page(a), page(b)
    count, busy = [0], [False]

    async def wait():
        if busy[0]:
            return
        count[0] += 1
        if count[0] == at:
            busy[0] = True
            await second(b, pages[1], "2", a)
            busy[0] = False

    def slow(cls, name):
        real = getattr(cls, name)

        async def run(self, *args):
            await wait()
            return await real(self, *args)
        return run

    def found(s):
        for d in s["destinations"]:
            if d["type"] == "telegram":
                d.update(telegram_chat="42", lookup_failed="")
        return []
    cls = type(a)
    with patched(cls, **{w: slow(cls, w) for w in WAITS}), patched(
            pn.lowprio.Loop, run_in_thread=slow(
                pn.lowprio.Loop, "run_in_thread")), patched(
            st, dest_lookups=found):
        await first(a, pages[0], "1", b)
    if second is None:
        shutil.rmtree(root, ignore_errors=True)
        return count[0]
    out = [] if count[0] >= at else ["it didn't wait that often"]
    for c, op, n, other in ((a, first, "1", second), (b, second, "2", first)):
        s = c.store.now()
        out += faults(op, n, s, (first is remove or second is remove),
                      other)
        await c._refresh()
        used = {d["id"]: d["secret"] for d in c.settings["destinations"]}
        if used != {d["id"]: d["secret"] for d in s["destinations"]}:
            out.append(f"in use by {c.name}: {sorted(used)}")
    # (custom notification y: only its own printer's page removed it)
    for c, gone in ((a, first is remove or (b is a and second is remove)),
                    (b, second is remove or (b is a and first is remove))):
        if ("y" in [x["name"] for x in c.store.now()["custom"]]) == gone:
            out.append("y " + ("came back" if gone else "lost"))
    shutil.rmtree(root, ignore_errors=True)
    return out


async def test_pairs():
    print("Two writes at once")
    tp.reset_world()
    logging.disable(logging.CRITICAL)
    for where, what in (("printer", "on a printer"),
                        ("one", "standalone, one printer"),
                        ("two", "standalone, two printers")):
        if where == "one" and "--all" not in sys.argv:
            continue        # (the same code as the other two)
        if not parts.wanted(where):
            continue
        bad, runs = [], 0
        for first in OPS:
            # (how often it waits by itself: every place for the second)
            waits = await pair(first, None, where, 0)
            for second in OPS:
                for at in range(1, waits + 1):
                    try:
                        got = await pair(first, second, where, at)
                    except Exception as e:
                        got = [repr(e)]
                    runs += 1
                    if got:
                        bad.append((first.__name__, second.__name__, at, got))
        check(f"{what}: {runs} ways, nothing lost, nothing back",
              runs > 150 and not bad, (len(bad), bad[:6]))
    logging.disable(logging.NOTSET)


def test_typed_token():
    """A token typed on a page opened before another page changed the
    destination's server goes to the server that page shows."""
    print("A token typed on an older page")
    s = base()
    loaded = st.shown(s)
    was = {"destinations": [dict({k: d[k] for k in (
        "id", "type", "name", "enabled") + st.DEST_STRING_FIELDS}, secret="")
        for d in loaded["destinations"]]}
    s["destinations"][0].update(server="https://other.example.com",
                                username="else")
    s["destinations"][0]["name"] = "Renamed"
    new = json.loads(json.dumps(was))
    new["destinations"][0]["secret"] = "tk_typed"
    got = st.merge_page(dict(new, page={"was": was, "loaded": loaded}), s)
    d = got["destinations"][0]
    check("the server it was typed for", (d["server"], d["secret"]) == (
        "https://ntfy.example.com", "tk_typed"), d)
    check("...what else was changed elsewhere stays", d["name"] == "Renamed")
    got = st.merge_page(dict(json.loads(json.dumps(was)), page={
        "was": was, "loaded": loaded}), s)
    check("nothing typed: the server changed elsewhere", got["destinations"]
          [0]["server"] == "https://other.example.com")


async def main():
    # (what is saved is the test's, nothing is sent: these destinations'
    # servers aren't this computer)
    sent = []

    async def no_send(self, rid, *a, **k):
        sent.append((rid,) + a[:2])
        return True
    test_typed_token()
    with patched(pn.PushNotifications, _send=no_send), patched(
            pn.sending, Services=Service):
        await test_pairs()
        # What the printers still do in the background ends before their
        # folders go: a save into a folder that's gone is an error of its
        # own
        while True:
            left = asyncio.all_tasks() - {asyncio.current_task()}
            if not left:
                break
            for t in left:
                t.cancel()
            await asyncio.gather(*left, return_exceptions=True)
    check("nothing went wrong in the background", not [
        x for x in sent if x[0] == pn.ERROR_ROW], sent)
    shutil.rmtree(tp.WORK, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
