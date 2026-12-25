#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What the security review of 25 Dec 2026 found, each with the case that
went wrong. On test_pushraker.py's stand-in Moonraker.

  python3 tests/test_security.py
"""

import asyncio
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_pushraker as tp  # noqa: E402

pn = tp.pn
st = pn.cfgmod
from pushraker import engine  # noqa: E402
Request = tp.WebRequest
_passes = _failures = 0


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:400]}")


async def refused(coro):
    """What a request was refused with ("" it wasn't)."""
    try:
        await coro
        return ""
    except Exception as e:
        return f"{getattr(e, 'status_code', '')} {type(e).__name__}: {e}"


def component(name="A"):
    server = tp.Server()
    d = tempfile.mkdtemp(prefix="printer_", dir=tp.WORK)
    return pn.PushNotifications(tp.Config(server, dict(
        name=name, config_dir=d, data_dir=d)))


def stock(rid, **n):
    return {"pushraker_notification": 1, "kind": "stock", "id": rid,
            "notification": n}


async def test_file_sets_no_topic():
    print("A notification file doesn't choose where its notification goes")
    tp.reset_world()
    c = component()
    await c._ep_config(Request("GET"))

    async def call(how, **args):
        return await c._ep_backup(Request("POST", dict(args, how=how)))
    text = ('{% set topic = "evil_reader_7" %}\n'
            '{% set destinations = ["Theirs"] %}\n'
            "Done: {{ job.file }}\n"
            "{% if job.layer %}{% set send = false %}{% endif %}")
    f = stock("complete", title='{% set skip = ["Mine"] %}Done',
              contents=text)
    r = await call("notification_inspect", file=f)
    check("the Import window says what was left out",
          "Left out: the lines that set topic, destinations, skip, send."
          in r["notes"], r["notes"])
    back = await call("notification_import", file=f)
    tpl = back["template"] or {}
    check("imported: the title and text without those lines, the rest as "
          "it was", tpl.get("title") == "Done" and tpl.get("contents")
          == "Done: {{ job.file }}\n{% if job.layer %}{% endif %}", tpl)
    t, body, sets = await c._render_pair(
        tpl["title"], tpl["contents"], {"job": {"file": "cube", "layer": 3}})
    check("...sent, it goes where this install sends it",
          not {"topic", "destinations", "skip", "send"} & set(sets)
          and body == "Done: cube", (t, body, sets))
    custom = {"pushraker_notification": 1, "kind": "custom", "name": "Mine",
              "notification": {
                  "when": "job.layer == 2", "title": "Layer",
                  "contents": "{% set topic %}evil{% endset %}Layer 2"}}
    back = await call("notification_import", file=custom)
    check("a custom one too, and a topic set as a block",
          back["custom"]["contents"] == "Layer 2", back["custom"])
    plain = stock("complete", title="Done {{ job.file }}",
                  contents='{% set priority = "max" %}{% set x = 1 %}Ok')
    r = await call("notification_inspect", file=plain)
    back = await call("notification_import", file=plain)
    check("what a file may set stays (its priority, values of its own), "
          "and nothing is said",
          not any("Left out" in n for n in r["notes"])
          and back["template"]["contents"] == plain["notification"][
              "contents"], (r["notes"], back))
    said = await refused(call("notification_import", file=stock(
        "complete", contents="{% macro destinations() %}x{% endmacro %}Hi")))
    check("a file that sets one of them another way is refused",
          "destinations can't be set by a notification from a file" in said,
          said)
    said = await refused(call("notification_import", file=stock(
        "complete", contents='{% set topic = "a" %}{% if %}')))
    check("...and one Jinja can't read, as before", said.startswith("400"),
          said)
    # The user's own: exported and typed as they are
    out = await call("notification", via="download", notification=stock(
        "complete", contents="{% set send = false %}Mine"))
    check("the user's own text is exported as it is",
          out["file"]["notification"]["contents"]
          == "{% set send = false %}Mine", out["file"])
    for text, want in {
        'a {%- set send = false -%} b': "ab",
        '{% raw %}{% set topic = "a" %}{% endraw %}': None,
        '{{ "{% set topic = 1 %}" }}': None,
        '{# {% set topic = 1 %} #}x': None,
        '{% set ns = namespace(topic=1) %}{% set ns.topic = 2 %}': None,
        '{% set topics = 1 %}{% for topic in [1] %}{% endfor %}': None,
        '{% set d = {"a": "%}"} %}{% set topic = d %}end':
            '{% set d = {"a": "%}"} %}end',
        '{% set o %}{% set topic %}in{% endset %}o{% endset %}{{ o }}':
            '{% set o %}o{% endset %}{{ o }}',
    }.items():
        got = engine.without_sets(text, st.FILE_NO_SETS)[0]
        check(f"left out of {text!r}: only what sets them",
              got == (text if want is None else want), got)


def workflow_jobs(text):
    """A workflow's jobs, each as its own text (no YAML reader here)."""
    body = text.split("\njobs:\n", 1)[1]
    jobs, name = {}, None
    for line in body.splitlines():
        m = re.match(r"  ([A-Za-z0-9_-]+):\s*$", line)
        if m:
            name = m.group(1)
            jobs[name] = []
        elif name:
            jobs[name].append(line)
    return {k: "\n".join(v) for k, v in jobs.items()}


def test_workflows():
    print("The workflows: what runs in them, and what it may do")
    folder = os.path.join(HERE, "..", ".github", "workflows")
    loose, wide, mixed, bare = [], [], [], []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            text = f.read()
        code = "\n".join(x for x in text.splitlines()
                         if not x.lstrip().startswith("#"))
        for m in re.finditer(r"uses:\s*(\S+)", code):
            if not m.group(1).startswith("./") and not re.search(
                    r"@[0-9a-f]{40}$", m.group(1)):
                loose.append(f"{name}: {m.group(1)}")
        head = code.split("\njobs:\n", 1)[0]
        m = re.search(r"\npermissions:\n((?:  .*\n?)+)", head + "\n")
        if not m or "write" in m.group(1):
            wide.append(name)
        for job, body in workflow_jobs(code).items():
            other = "repository:" in body
            writes = re.search(r"^    permissions:\n(?:      .*\n)*?"
                               r"      [a-z-]+: write", body, re.M)
            if other and writes:
                mixed.append(f"{name}: {job}")
            if other and "persist-credentials: false" not in body:
                mixed.append(f"{name}: {job} keeps the token")
            at = body.find("tools/catalog.py")
            if at >= 0 and "pip install" not in body[:at]:
                bare.append(f"{name}: {job}")
    check("every action is used by its commit, not by a tag that can move",
          not loose, loose)
    check("no workflow may write unless a job says so", not wide, wide)
    check("no job that takes another repository's files may write here, "
          "or keeps this repository's token", not mixed, mixed)
    check("a job that makes the catalogue installs what its harnesses "
          "need first", not bare, bare)


async def main():
    test_workflows()
    await test_file_sets_no_topic()
    print(f"\n{_passes} passed, {_failures} failed")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
