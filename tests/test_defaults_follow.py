#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""A setting that was never changed follows the default of a later version;
one that was chosen stays (docs/design.md). For every setting there is:
its default is changed here, as a later version would, and a file from
before is read, saved and read again. A new setting that breaks the rule,
or that this test has no way to judge, fails it.

  python3 tests/test_defaults_follow.py
"""

import copy
import json
import logging
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from pushraker import debuglog, history, i18n  # noqa: E402
from pushraker import settings as st  # noqa: E402

_passes = _failures = 0
# Not settings with a default of their own: facts of an install, and what
# is made of parts that are tested on their own below
FACTS = {"enabled", "name", "timezone", "browser_timezone", "printer_url",
         "live_camera", "remote_host", "format", "camera_none",
         "destinations", "do_not_disturb", "dest_channels",
         "system_channels", "plugin_links",
         "hooks", "custom_kept", "reminders"}
PARTS = {"rows", "buttons", "templates", "custom"}
# Another default, and a value somebody chose, where any text won't do
TEXTS = {
    "disk_limit": ("5%", "800"),"first_layer_objects": ("once", "each"),
         "complete_objects": ("once", "each"),
         "console": ("failures", "none"), "mainsail_link": ("shown", "hidden"),
         "filament_change_events": ("loaded", "unloaded"),
         "progress_marks": ("25", "50"),
         "progress_values": ("20,40,60", "10,20,30"),
         "update_times": ("10:00", "11:00"),
         "update_days": ("weekdays", "weekends"),
         "update_notify": ("always", "changes")}


def check(name, ok, detail=""):
    global _passes, _failures
    if ok:
        _passes += 1
        print(f"  ok    {name}")
    else:
        _failures += 1
        print(f"  FAIL  {name}  {str(detail)[:600]}")


class changed:
    """Something of a module as a later version has it."""

    def __init__(self, where, name, value):
        self.where, self.name, self.value = where, name, value

    def __enter__(self):
        self.was = getattr(self.where, self.name)
        setattr(self.where, self.name, self.value)

    def __exit__(self, *_):
        setattr(self.where, self.name, self.was)


def default_of(key, value):
    real = st._defaults

    def later(name):
        return dict(real(name), **{key: copy.deepcopy(value)})
    return changed(st, "_defaults", later)


def old_file(text, version_format="1"):
    """The same settings as a version before format 3 wrote them: every
    one, its default too, and nothing about which was which."""
    out = []
    for line in text.split("\n"):
        line = re.sub(r", unchanged=\S+", "", line)
        if re.match(r"# [a-z_]+:( |$)", line):
            line = line[2:]
        if line.startswith("format:"):
            line = f"format: {version_format}"
        out.append(line)
    return "\n".join(out)


class Files:
    """A printer's settings saved by this version."""

    def __init__(self, s=None, old=False):
        self.dir = tempfile.mkdtemp(prefix="follow_")
        self.store = st.Store(self.dir, self.dir, "U1")
        self.store.save(copy.deepcopy(s or st.defaults("U1")))
        if old:
            with open(self.store.settings_path) as f:
                text = f.read()
            with open(self.store.settings_path, "w") as f:
                f.write(old_file(text))

    def later(self, env=None):
        """Read by a later version, saved by it, and read again."""
        one = st.usable(self.store.load(), env)[0]
        self.store.save(copy.deepcopy(one))
        two = st.usable(self.store.load(), env)[0]
        return one, two


def other(key, value):
    """A later default for a setting, and a value somebody chose."""
    if key in TEXTS:
        return TEXTS[key]
    if key == "layers_complete":
        return 3, 1             # (1 to 3)
    if isinstance(value, bool):
        return not value, value
    if isinstance(value, int):
        return value + 1, value + 2
    if isinstance(value, str):
        return "later", "chosen"
    return None


def test_every_setting():
    print("Every setting: its default changes in a later version")
    now = st.defaults("U1")
    unknown = [k for k, v in now.items() if k not in FACTS | PARTS
               and other(k, v) is None]
    check("this test knows how to judge every setting there is",
          not unknown and FACTS >= set(st.FACTS), unknown)
    # (each is written by section_lines, and nothing else is)
    listed = set(st.BOOL_FIELDS + st.STRING_FIELDS + st.INT_FIELDS)
    check("every one of them is in the settings file",
          set(now) - FACTS - PARTS == listed - FACTS,
          (set(now) - FACTS - PARTS) ^ (listed - FACTS))
    for key in now:
        if key in FACTS | PARTS or key in unknown:
            continue
        after, chosen = other(key, now[key])
        for old in (False, True):
            if old and key not in st.old_defaults.PLAIN:
                continue        # (newer than those files)
            left = Files(old=old)
            picked = dict(st.defaults("U1"), **{key: chosen})
            took = Files(picked, old=old) if chosen != now[key] else None
            with default_of(key, after):
                a, b = left.later()
                c, d = took.later() if took else (picked, picked)
            check(f"{key}{', a file from before' if old else ''}: left "
                  "alone it follows, chosen it stays",
                  a[key] == b[key] == after and c[key] == d[key] == chosen,
                  (a[key], b[key], after, c[key], d[key], chosen))


def rows_with(rid, **kw):
    names = ("enabled", "priority", "email")
    at = {"enabled": 3, "priority": 4, "email": 7}
    out = []
    for r in st.ROWS:
        r = list(r)
        if r[0] == rid:
            for k in names:
                if k in kw:
                    r[at[k]] = kw[k]
        out.append(tuple(r))
    return out


class row_default_of:
    def __init__(self, rid, **kw):
        rows = rows_with(rid, **kw)
        self.both = (changed(st, "ROWS", rows),
                     changed(st, "ROW", {r[0]: r for r in rows}))

    def __enter__(self):
        for x in self.both:
            x.__enter__()

    def __exit__(self, *_):
        for x in self.both:
            x.__exit__()


def test_groups():
    print("The defaults of 26 Dec: push, email, and everything")
    dest = [st.new_destination(t, t) for t in (
        "ntfy", "homeassistant", "email", "webhook", "mqtt")]

    def goes(s, rid):
        return st.row_to(s, s["rows"][rid], rid)
    push, data = ["ntfy", "homeassistant"], ["webhook", "mqtt"]
    s = st.defaults("U1")
    s["destinations"] = copy.deepcopy(dest)
    want = {"bed_cooled": data, "progress": data, "printer_on": push + data,
            "macro": push + data,
            "complete": push + ["email"] + data}
    got = {r: goes(s, r) for r in want}
    check("each group gets its own", got == want, got)

    def upgraded(old, kw):
        """A file whose notifications have the lists their defaults gave
        then, read now."""
        s = st.defaults("U1")
        s["destinations"] = copy.deepcopy(dest)
        for rid, r in s["rows"].items():
            on, prio, mail = st.old_defaults.ROWS.get(
                rid, (r["enabled"], r["priority"], r["email"]))
            r.update(enabled=on, priority=prio, email=mail, to=None)
            r["to"] = [d["id"] for d in dest if (
                on if d["id"] in push + ["mqtt"] else mail
                if d["id"] == "email" else True)]
            # (as those versions' page sent it: on with a destination)
            r["enabled"] = bool(r["to"])
        for rid, to in kw.items():
            s["rows"][rid].update(to=to, enabled=bool(to))
        return Files(s, old=old).later()
    # (MQTT is newer than those files)
    dest = [d for d in dest if d["id"] != "mqtt"]
    want = {r: [x for x in v if x != "mqtt"] for r, v in want.items()}
    for s in upgraded(True, {"printer_on": ["email"],
                             "maintenance": ["ntfy"]}):
        got = {r: goes(s, r) for r in want}
        left = dict(want, printer_on=["email"])
        check("0.5.0b2's file: what was never chosen follows, email too",
              got == left, {r: v for r, v in got.items() if v != left[r]})
        check("...a choice stays", goes(s, "maintenance") == ["ntfy"],
              goes(s, "maintenance"))


def test_email_of_0_4():
    print("0.4's push at its default, and email chosen")
    bad = []
    for rid in st.ROW_IDS:
        base = st.row_default(rid)
        for mail in (True, False):
            r = {"enabled": not base["enabled"], "priority": base["priority"],
                 "email": mail, "to": None}
            # (its push was the default then, its email wasn't)
            st.follow_row(r, ["on" if r["enabled"] else "off"], base)
            if r["email"] is not mail or r["enabled"] != base["enabled"]:
                bad.append((rid, mail, r))
    check("push follows its default, email stays as chosen", not bad, bad)


def test_every_notification():
    print("Every notification: on or off, and its priority")
    dest = [dict(st.new_destination("ntfy", "d1"), server="https://n.lan")]
    bad = []
    for rid in st.ROW_IDS:
        base = st.row_default(rid)
        on, prio = base["enabled"], base["priority"]
        new = "min" if prio != "min" else "low"
        # (one made since: no file from before it has it)
        # (one whose default is another by now: test_groups)
        for old in (False, True) if st.old_defaults.ROWS.get(
                rid, ("",))[0] == on else (False,):
            for listed in (False, True):
                def made(**kw):
                    s = st.defaults("U1")
                    s["destinations"] = copy.deepcopy(dest)
                    r = s["rows"][rid]
                    if listed:
                        r.update(to=["d1"] if on else [], email=False)
                    r.update(kw)
                    return Files(s, old=old)

                def got(files):
                    a, b = files.later()
                    return [(r["enabled"], r["priority"], st.row_to(
                        s, r, rid)) for s in (a, b)
                        for r in [s["rows"][rid]]]
                same, picked = made(), made(priority="max" if prio != "max"
                                            else "high")
                flip = made(enabled=not on, **(
                    {"to": [] if on else ["d1"]} if listed else {}))
                with row_default_of(rid, priority=new):
                    x, y, z = got(same), got(picked), got(flip)
                want = (on, new, ["d1"] if on else [])
                if x != [want] * 2:
                    bad.append((rid, old, listed, "priority left", x, want))
                if any(v[1] == new or v[0] != on for v in y):
                    bad.append((rid, old, listed, "priority chosen", y))
                if any(v[0] == on or v[1] != new for v in z):
                    bad.append((rid, old, listed, "on/off chosen", z))
                same, picked = made(), made(priority="max" if prio != "max"
                                            else "high")
                flip = made(enabled=not on, **(
                    {"to": [] if on else ["d1"]} if listed else {}))
                with row_default_of(rid, enabled=not on):
                    x, y, z = got(same), got(picked), got(flip)
                if any(v[0] == on or bool(v[2]) == on or v[1] != prio
                       for v in x):
                    bad.append((rid, old, listed, "on/off left", x))
                if any(v[0] == on or v[1] == prio for v in y):
                    bad.append((rid, old, listed, "only priority chosen", y))
                if any(v[0] == on for v in z):
                    bad.append((rid, old, listed, "now its default", z))
    check(f"{len(st.ROW_IDS)} of them: each part follows on its own, or "
          "stays where it was chosen", not bad, (len(bad), bad[:3]))
    s = st.defaults("Hi", ("calibration",))
    store = Files(s).store
    store.unavailable = ("calibration",)
    check("one this printer can't have stays off", not store.load()["rows"][
        "calibration"]["enabled"])
    hand = Files()
    with open(hand.store.settings_path) as f:
        text = f.read()
    line = next(x for x in text.split("\n") if x.startswith("started:"))
    with open(hand.store.settings_path, "w") as f:
        f.write(text.replace(line, line.replace("on, default", "off, high",
                                                1)))
    with row_default_of("started", priority="min"):
        a, _ = hand.later()
    r = a["rows"]["started"]
    check("a line changed by hand, its unchanged= left as it was: what was "
          "typed", (r["enabled"], r["priority"]) == (False, "high"), r)


def test_where_it_goes():
    """On or off with a list of destinations: the list is what was chosen
    or not."""
    print("Which destinations a notification goes to, its default changed")
    dests = [st.new_destination(t, i) for t, i in (
        ("ntfy", "a"), ("ntfy", "b"), ("email", "e"), ("webhook", "w"))]

    def after(rid, to, old, **new):
        """The list, as saved from the page, read with another default."""
        s = st.defaults("U1")
        s["destinations"] = copy.deepcopy(dests)
        # (as the page sends every one: shown, then validate)
        rows = st.shown(s)["rows"]
        if to is not None:
            rows[rid] = dict(rows[rid], to=to, enabled=bool(to))
        s = st.validate({"rows": rows}, s)
        files = Files(s, old=old)
        file = st.backup_file([st.backup_printer(
            files.store.load(), "1", "", list(st.BACKUP_PARTS))],
            st.backup_destinations(s), "1", "", {"system": {"rows": rows}})
        same = [files.store.load()["rows"][rid]["to"]]
        with row_default_of(rid, **new):
            x, y = files.later()
            p = st.backup_read(json.loads(json.dumps(file)))["printers"][0]
            return same + [st.row_to(dict(s, rows=r), r[rid], rid) for r in (
                x["rows"], y["rows"], p["settings"]["rows"])]
    for old in (False, True):
        when = ", a file from before" if old else ""
        # (Print started: on. Resumed: off, so only the webhook gets it)
        got = after("started", ["a"], old, enabled=False)
        check(f"one of three chosen, off by default since{when}: stays",
              got == [["a"]] * 4, got)
        got = after("started", None, old, enabled=False)
        check(f"none chosen{when}: follows", got[1:] == [["w"]] * 3, got)
        got = after("resumed", None, old, enabled=True)
        check(f"off by default, with a webhook; on since{when}: follows",
              got[0] == ["w"] and got[1:] == [["a", "b", "w"]] * 3, got)
        got = after("resumed", ["a", "w"], old, enabled=True)
        check(f"...one chosen for it{when}: stays",
              got == [["a", "w"]] * 4, got)
        got = after("resumed", None, old, priority="min")
        check(f"...its on or off not changed{when}: the list stays",
              got == [["w"]] * 4, got)
    # Pushraker's own, in a backup and standalone's file
    rows = {"pushraker_error": {"enabled": True, "priority": "high",
                                "email": True, "to": ["a", "b", "e", "w"]},
            "pushraker_update": {"enabled": True, "priority": "default",
                                 "email": False, "to": ["b"]}}
    file = st.backup_file([], dests, "1", "", {"system": {"rows": rows}})
    kept = st.mark_rows(rows, dests)
    with row_default_of("pushraker_error", enabled=False), \
            row_default_of("pushraker_update", enabled=False):
        own = st.backup_read(file)["pushraker"]["system"]["rows"]
        back = st.follow_rows(json.loads(json.dumps(kept)), dests)
        got = [own["pushraker_error"]["to"], own["pushraker_update"]["to"],
               back["pushraker_error"]["to"], back["pushraker_update"]["to"]]
    check("the System notifications: one left alone follows, with a list "
          "for the page; one with a destination chosen stays",
          got[1] == got[3] == ["b"] and got[0] == ["e", "w"]
          and got[2] is None, got)


def test_system_texts():
    print("A System notification with one edit, in a backup")
    whole = dict(st.template_default("pushraker_update"), limit=30)
    for name, sent in (("only the edit sent", {
            f: 30 if f == "limit" else None for f in st.TEMPLATE_FIELDS}),
                       ("the whole of it sent", whole)):
        file = st.backup_file([], None, "1", "", {"system": {
            "rows": {}, "texts_language": "en",
            "templates": {"pushraker_update": sent}}})
        file = json.loads(json.dumps(file))
        check(f"{name}: the file has the edit alone", file["pushraker"][
            "system"]["templates"] == {"pushraker_update": {"limit": 30}},
            file["pushraker"]["system"]["templates"])
        here = st.defaults("U1")
        here["templates"] = {"pushraker_update": {"title": "Since"}}
        got = st.validate({"templates": st.backup_read(file)["pushraker"][
            "system"]["templates"]}, here)["templates"]
        check("...restored over another edit: the backup's, whole",
              got == {"pushraker_update": {"limit": 30}}, got)
    # In Klingon: the default there isn't an edit, an edit keeps its language
    tlh = st.template_default("pushraker_update", "tlh")
    for title, want in ((tlh["title"], {"limit": 5}),
                        ("Mine", {"title": "Mine", "title_language": "tlh",
                                  "limit": 5})):
        file = st.backup_file([], None, "1", "", {"system": {
            "rows": {}, "texts_language": "tlh", "templates": {
                "pushraker_update": dict(tlh, title=title, limit=5)}}})
        got = st.validate({"templates": st.backup_read(file)["pushraker"][
            "system"]["templates"]}, st.defaults("U1"))["templates"]
        check(f"another language's page, title {title[:12]!r}",
              got == {"pushraker_update": want}, got)


def test_parts():
    print("Buttons, texts, custom notifications, destinations")
    slots = {"slots": [{"kind": "camera"}, {"kind": "ui"},
                       {"kind": "none"}], "fault": {"kind": "none"}}
    for old in (False, True):
        when = ", a file from before" if old else ""
        left = Files(old=old)
        s = st.defaults("U1")
        s["buttons"]["slots"][1] = {"kind": "none"}
        took = Files(s, old=old)
        with changed(st, "DEFAULT_BUTTONS", slots):
            a, b = left.later()
            c, d = took.later()
        want = dict(slots, slots=[slots["slots"][0], {"kind": "none"},
                                  slots["slots"][2]])
        check(f"the buttons{when}: each place left alone follows, one "
              "chosen stays", all(x["buttons"] == slots for x in (a, b))
              and all(x["buttons"] == want for x in (c, d)),
              (a["buttons"], c["buttons"]))
        # A custom notification
        s = st.defaults("U1")
        s["custom"] = [dict(st.CUSTOM_DEFAULT, name="left", when="1")]
        files = Files(s, old=old)
        later = dict(st.CUSTOM_DEFAULT, priority="low", image="none",
                     title="Later", contents="Later", limit=5,
                     evaluate="layer", repeat="job", card=False,
                     buttons=",,none", camera="Other", topic="later")
        check("...every setting of a custom notification is tried here",
              {k for k in later if later[k] != st.CUSTOM_DEFAULT[k]}
              == set(st.CUSTOM_FOLLOW) | {"priority"}
              and set(later) == set(st.CUSTOM_FOLLOW) | {
                  "enabled", "priority", "email", "to", "when",
                  # (nothing set is the only default they can have)
                  "repeat_minutes", "conditions"})
        mine = {"priority": "max", "image": "render", "title": "Mine",
                "contents": "Mine", "limit": 10, "evaluate": "tool",
                "repeat": "minutes", "repeat_minutes": 10, "card": True,
                "buttons": "none,,", "camera": "Bed", "topic": "mine"}
        s["custom"] = [dict(st.CUSTOM_DEFAULT, name="took", when="1", **mine)]
        took = Files(s, old=old)
        with changed(st, "CUSTOM_DEFAULT", later):
            a, b = left_c = files.later()
            c, d = took.later()
        check(f"a custom notification{when}: the same",
              all(x["custom"][0] == dict(later, name="left", when="1")
                  for x in left_c)
              and all({k: x["custom"][0][k] for k in mine if k != "card"}
                      == {k: v for k, v in mine.items() if k != "card"}
                      for x in (c, d)), (a["custom"], c["custom"]))
        # A destination
        s = st.defaults("U1")
        s["destinations"] = [st.new_destination("ntfy", "n"),
                             st.new_destination("email", "e"),
                             dict(st.new_destination("ntfy", "n2"),
                                  auth="basic"),
                             dict(st.new_destination("email", "e2"),
                                  email_port=465, email_security="ssl")]
        files = Files(s, old=old)
        shared = st.DestinationStore(tempfile.mkdtemp(prefix="follow_"))
        shared.save(copy.deepcopy(s["destinations"]))
        if old:
            with open(shared.settings_path) as f:
                text = old_file(f.read()).replace("format: 1\n", "")
            with open(shared.settings_path, "w") as f:
                f.write(text)
        later = dict(st.DEST_DEFAULTS, auth="token", email_port=2525,
                     email_security="none")

        def of(dests):
            by = {x["id"]: x for x in dests}
            return (by["n"]["auth"], by["e"]["email_port"],
                    by["e"]["email_security"], by["n2"]["auth"],
                    by["e2"]["email_port"], by["e2"]["email_security"])
        with changed(st, "DEST_DEFAULTS", later):
            a, b = files.later()
            one = shared.load()
            shared.save(copy.deepcopy(one))
            got = [of(a["destinations"]), of(b["destinations"]), of(one),
                   of(shared.load())]
        check(f"a destination{when}: the same, on a printer and standalone",
              got == [("token", 2525, "none", "basic", 465, "ssl")] * 4, got)
    known = {"id", "type", "name", "enabled"} | set(st.DEST_FOLLOW)
    facts = {k for k, v in st.DEST_DEFAULTS.items() if v == ""}
    check("every setting of a destination is a fact of its own, or follows",
          set(st.DEST_DEFAULTS) - known - facts == set(),
          set(st.DEST_DEFAULTS) - known - facts)
    # The texts: only edited ones are in the file
    s = st.defaults("U1")
    s["templates"] = {"complete": {"title": "Mine"}}
    files = Files(s)
    real = st.template_default

    def words(key, language=None):
        return dict(real(key, language), title="Later title",
                    contents="Later", image="none", limit=5, card=False)
    with changed(st, "template_default", words):
        a, b = files.later()
        got = [st.template(x, "complete") for x in (a, b)]
        other_one = st.template(b, "started")
    check("a notification's texts, image and options: an edited one stays, "
          "the rest follow", all(
              (t["title"], t["contents"], t["image"], t["limit"], t["card"])
              == ("Mine", "Later", "none", 5, False) for t in got)
          and other_one["title"] == "Later title", got)


def test_web_ui():
    print("The Web UI button's port and path")
    env = st.Env(ui_path=":4408/")
    later = st.Env(ui_path=":5000/")

    def path(s):
        return ((s["buttons"].get("urls") or {}).get("ui"), s["printer_url"])

    def saved(old, **kw):
        s = st.defaults("U1")
        s.update(remote_host="u1.lan", **kw)
        return Files(s, old=old)

    def urls(ui):
        return dict(copy.deepcopy(st.DEFAULT_BUTTONS), urls={"ui": ui})
    for name, files, want in (
            ("written by an older version as an address",
             saved(True, printer_url="http://u1.lan:4408/",
                   buttons=urls(":4408/")), (None, "http://u1.lan:5000/")),
            ("written by an older version in the link only",
             saved(True, printer_url="https://u1.lan:4408/"),
             (None, "https://u1.lan:5000/")),
            ("left alone in this one",
             saved(False, printer_url="http://u1.lan:4408/"),
             (None, "http://u1.lan:5000/")),
            ("typed, an older version's",
             saved(True, printer_url="http://u1.lan:8123/x",
                   buttons=urls(":8123/x")),
             (":8123/x", "http://u1.lan:8123/x")),
            ("typed in the link only, an older version's",
             saved(True, printer_url="http://u1.lan:8123/"),
             (":8123/", "http://u1.lan:8123/")),
            ("typed in this one",
             saved(False, printer_url="http://u1.lan:8123/",
                   buttons=urls(":8123/")),
             (":8123/", "http://u1.lan:8123/"))):
        one = path(files.later(env)[1])
        two = path(files.later(later)[1])
        was = (want[0], want[1].replace(":5000", ":4408"))
        check(name, one == was and two == want, (one, two, want))
    s = saved(False, printer_url="http://u1.lan:4408/").later(env)[1]
    got = st.validate({"printer_url": "http://u1.lan:4408/", "buttons": urls(
        ":4408/")}, s, env)
    check("the default sent by the page: not kept as chosen",
          path(got) == (None, "http://u1.lan:4408/"), path(got))
    got = st.validate({"printer_url": "http://u1.lan:81/"}, s, env)
    check("another link sent by a program: chosen",
          path(got) == (":81/", "http://u1.lan:81/"), path(got))
    got = st.usable(saved(True, printer_url="http://u1.lan:4408/").later()[
        1], None)[0]
    check("a printer whose page isn't known: the link as it was",
          got["printer_url"] == "http://u1.lan:4408/")


def test_web_ui_unknown():
    print("The Web UI's address while the printer's default isn't known")
    parts = list(st.BACKUP_PARTS)

    def look(s):
        return ((s["buttons"].get("urls") or {}).get("ui"), s["printer_url"])

    def store(url, text="", shared=None):
        d = tempfile.mkdtemp(prefix="ui_")
        x = st.Store(d, d, "U1", shared)
        with open(x.settings_path, "w") as f:
            f.write(text or "[pushraker]\nformat: 2\nenabled: false\n"
                    f"remote_host: u1.lan\nprinter_url: {url}\n"
                    'dest_channels: {"gone": "topic"}\n')
        return x

    def text(x):
        with open(x.settings_path) as f:
            return f.read()

    def unknown(x, env=None):
        for n in range(3):
            now = st.usable(x.now(), env or st.Env())[0]
            x.save(st.validate({"driver_temp": 90 + n}, now,
                               env or st.Env()))

    def forget(x):
        assert x.forget_destinations({"gone"})

    def both(x):
        forget(x)
        unknown(x)
        x.forget_destinations({"gone"})

    def restored(x):
        # A backup of it, restored on a printer not known either
        p = st.backup_printer(st.usable(x.now(), st.Env())[0], "1", "U1",
                              parts, env=st.Env())
        assert "printer_url" not in p["at_default"], p["at_default"]
        p = st.backup_read(json.loads(json.dumps(st.backup_file(
            [p], None, "1", ""))))["printers"][0]["settings"]
        # ("/", or the same address, which was the default's there)
        for here in ("http://u1.lan/", x.now()["printer_url"]):
            y = store("", "[pushraker]\nformat: 3\nenabled: false\n"
                      f"remote_host: u1.lan\nprinter_url: {here}\n")
            y.save(st.validate(st.whole_buttons(p), st.usable(
                y.now(), st.Env())[0], st.Env()))
            x.save(y.now())
            assert look(x.now())[1] == look(y.now())[1]
    for url, ui, default in (
            ("http://u1.lan:8080/", ":8080/", "/"),
            ("https://u1.lan/u1/", "/u1/", "/"),
            ("http://u1.lan/", "/", ":4408/")):
        for name, do in (("a destination removed on another printer's page",
                          forget), ("saves and restarts", unknown),
                         ("both", both), ("a restore", restored)):
            x = store(url)
            do(x)
            env = st.Env(ui_path=default)
            got = st.usable(x.now(), env)[0]
            x.save(got)
            again = st.usable(x.now(), env)[0]
            check(f"{url}, {name}: the user's own, and no mark once known",
                  look(got) == look(again) == (ui, url)
                  and st.UI_UNKNOWN not in text(x), (look(got), look(again)))
    # The default, from before: it follows still
    x = store("http://u1.lan:4408/")
    both(x)
    check("the mark is in the file while it isn't known",
          f"{st.UI_UNKNOWN}: unknown\n" in text(x))
    x.save(st.usable(x.now(), st.Env(ui_path=":4408/"))[0])
    check("the default, after the same: follows a later one", look(st.usable(
        x.now(), st.Env(ui_path=":5000/"))[0])
        == (None, "http://u1.lan:5000/"))
    x = store("http://u1.lan/", "[pushraker]\nformat: 3\nenabled: false\n"
              "remote_host: u1.lan\nprinter_url: http://u1.lan/\n")
    x.save(st.validate({"printer_url": "http://u1.lan:81/"}, st.usable(
        x.now(), st.Env())[0], st.Env()))
    check("typed by a program while it isn't known: the user's", look(
        st.usable(x.now(), st.Env(ui_path="/"))[0])
        == (":81/", "http://u1.lan:81/"))
    # Resets while it isn't known
    for section, want in (("stock", (":8080/", "http://u1.lan:8080/")),
                          ("buttons", (None, "http://u1.lan:4408/"))):
        x = store("http://u1.lan:8080/")
        now = st.usable(x.now(), st.Env())[0]
        out = st.reset(now, st.defaults("U1"), [section])[0]
        x.save(st.validate(st.whole_buttons(out), now, st.Env()))
        got = look(st.usable(x.now(), st.Env(ui_path=":4408/"))[0])
        check(f"Reset {section}: the address "
              + ("stays" if want[0] else "goes to the default"),
              got == want, got)
    x = store("", "[pushraker]\nformat: 3\nenabled: false\n"
              "remote_host: u1.lan\nprinter_url: http://u1.lan/\n")
    now = st.usable(x.now(), st.Env())[0]
    out = st.reset(now, st.defaults("U1"), ["stock"])[0]
    x.save(st.validate(st.whole_buttons(out), now, st.Env()))
    got = look(st.usable(x.now(), st.Env(ui_path=":4408/"))[0])
    check("...one never chosen isn't taken for chosen by a Reset",
          got == (None, "http://u1.lan:4408/"), got)
    # The settings moved over from the U1 firmware's own form
    x = store("http://u1.lan:8080/")
    y = store("")
    y.save(st.import_ini(x.settings_path, "pushraker"))
    got = look(st.usable(y.now(), st.Env(ui_path="/"))[0])
    check("moved over from an older setup: the user's own",
          got == (":8080/", "http://u1.lan:8080/"), got)
    # What a backup says
    s = dict(st.defaults("U1"), remote_host="u1.lan",
             printer_url="http://u1.lan:4408/")
    said = [("printer_url" in st.backup(s, "1", "", env=e)["at_default"])
            for e in (None, st.Env(), st.Env(ui_path="/"),
                      st.Env(ui_path=":4408/"))]
    check("a backup says \"at default\" only where that is known and so",
          said == [False, False, False, True], said)
    # ...restored where the default is known, over the same address
    here = dict(st.defaults("U1"), enabled=False, remote_host="u1.lan",
                printer_url="http://u1.lan:8080/", buttons=dict(
                    copy.deepcopy(st.DEFAULT_BUTTONS), urls={"ui": ":8080/"}))
    x = store("http://u1.lan:8080/")
    b = st.backup(st.usable(x.now(), st.Env())[0], "1", "", env=st.Env())
    got = look(st.validate(st.whole_buttons(st.backup_settings(b)), here,
                           st.Env(ui_path="/")))
    check("a backup from where it wasn't known, over the same address: kept",
          got == (":8080/", "http://u1.lan:8080/"), got)
    # Buttons/links alone take "at default" along; General alone doesn't
    b = st.backup_settings(st.backup(s, "1", "", env=st.Env(ui_path=":4408/")))
    check("the parts of a backup: it goes with Buttons/links",
          st.UI_DEFAULT in st.part_keys(b, "buttons")
          and st.UI_DEFAULT not in st.part_keys(b, "general"))


def test_backup():
    print("A backup, restored by a later version")
    s = st.defaults("U1")
    s["destinations"] = [st.new_destination("email", "e")]
    s["custom"] = [dict(st.CUSTOM_DEFAULT, name="a", when="1", priority="max")]
    s["bed_cool_temp"] = 55
    s["rows"]["complete"]["priority"] = "max"
    s.update(remote_host="u1.lan", printer_url="http://u1.lan:4408/")
    parts = list(st.BACKUP_PARTS)
    new = st.backup_file([st.backup_printer(s, "1", "U1", parts, env=st.Env(
                             ui_path=":4408/"))],
                         st.backup_destinations(s), "1", "",
                         {"history": {"keep": history.KEEP_DEFAULT, "mb": 9},
                          "logging": {"debug": True, "mb": 150},
                          "system": {"rows": {"pushraker_error": dict(
                              s["rows"]["pushraker_error"])}}})
    old = json.loads(json.dumps(new))

    def bare(x):
        if isinstance(x, dict):
            return {k: bare(v) for k, v in x.items()
                    if k not in ("unchanged", "at_default")}
        return [bare(v) for v in x] if isinstance(x, list) else x
    old = bare(old)
    one = st.backup(s, "1", "")
    rows = [r[:4] + ("low",) + r[5:] if r[0] in ("complete", "started",
                                                 "pushraker_error") else r
            for r in st.ROWS]
    real = st._defaults

    def later(name):
        return dict(real(name), driver_temp=70, bed_cool_temp=33)
    with changed(st, "ROWS", rows), changed(
            st, "ROW", {r[0]: r for r in rows}), changed(
            st, "_defaults", later), changed(
            st, "DEST_DEFAULTS", dict(st.DEST_DEFAULTS, email_port=2525)), \
            changed(st, "CUSTOM_DEFAULT", dict(st.CUSTOM_DEFAULT,
                                               image="none")), \
            changed(history, "KEEP_DEFAULT", 99), \
            changed(debuglog, "DEBUG_MB", 77):
        for name, file in (("this version's", new), ("one from before", old)):
            rd = st.backup_read(json.loads(json.dumps(file)))
            p = rd["printers"][0]["settings"]
            own = rd["pushraker"]
            got = (p["driver_temp"], p["bed_cool_temp"],
                   p["rows"]["started"]["priority"],
                   p["rows"]["complete"]["priority"],
                   p["custom"][0]["image"], p["custom"][0]["priority"],
                   rd["destinations"][0]["email_port"],
                   own["history"], own["logging"]["mb"],
                   own["system"]["rows"]["pushraker_error"]["priority"])
            check(f"{name}: what was at its default is at today's, the rest "
                  "is the backup's", got == (
                      70, 55, "low", "max", "none", "max", 2525,
                      {"keep": 99, "mb": 9}, 77, "low"), got)
        file = st.backup_settings(json.loads(json.dumps(one)))
        check("...a single printer's file too", file["driver_temp"] == 70
              and file["bed_cool_temp"] == 55
              and file["rows"]["started"]["priority"] == "low")
        typed = json.loads(json.dumps(new))
        typed["printers"][0]["settings"].update(driver_temp=106)
        typed["printers"][0]["settings"]["rows"]["started"]["priority"] = "min"
        p = st.backup_read(typed)["printers"][0]["settings"]
        check("...a value typed into the file since is the file's",
              p["driver_temp"] == 106
              and p["rows"]["started"]["priority"] == "min")
        env = st.Env(ui_path=":5000/")
        here = dict(st.defaults("U1"), remote_host="u1.lan",
                    printer_url="http://u1.lan:5000/")
        p = st.backup_read(json.loads(json.dumps(new)))["printers"][0][
            "settings"]
        got = st.validate(st.whole_buttons(dict(p, enabled=False)), here, env)
        check("...and its Web UI button opens today's default",
              got["printer_url"] == "http://u1.lan:5000/"
              and not (got["buttons"].get("urls") or {}).get("ui"),
              (got["printer_url"], got["buttons"]))


def test_own_files():
    print("Pushraker's own settings, in files of their own")
    d = tempfile.mkdtemp(prefix="follow_")
    path = os.path.join(d, "history_keep")
    was = history.KEEP, history.MB, history._keep_file

    def keep(text, default=(99, 9)):
        with open(path, "w") as f:
            f.write(text)
        with changed(history, "KEEP_DEFAULT", default[0]), changed(
                history, "MB_DEFAULT", default[1]):
            history.load_keep(d)
            return history.KEEP, history.MB
    history.load_keep(d)
    history.set_keep_all(history.KEEP_DEFAULT, 7)
    with open(path) as f:
        half = f.read()
    history.set_keep_all(12, history.MB_DEFAULT)
    with open(path) as f:
        other_half = f.read()
    got = [keep(x) for x in (half, other_half, "27 5\n", "27\n", "12 5\n",
                             "50 7\n")]
    check("how many notifications are kept, and how many MB: each on its "
          "own, also as older versions wrote them", got == [
              (99, 7), (12, 9), (99, 9), (99, 9), (12, 9), (50, 7)], got)
    history.KEEP, history.MB, history._keep_file = was
    log = os.path.join(d, "debug_log")

    def mb(text):
        if text is not None:
            with open(log + "_mb", "w") as f:
                f.write(text)
        with changed(debuglog, "state_file", ""), changed(
                debuglog, "debug_mb", 77):
            debuglog.load(log)
            return debuglog.debug_mb
    with changed(debuglog, "state_file", log), changed(
            debuglog, "debug_mb", 0):
        debuglog.set_mb(60)
        with open(log + "_mb") as f:
            chosen = f.read()
        debuglog.set_mb(debuglog.DEBUG_MB)
        gone = not os.path.exists(log + "_mb")
    got = [mb(chosen), mb("150"), mb("60"), mb("150\n")]
    check("the debug log's size: the same", gone
          and got == [60, 77, 60, 150], (gone, got))
    try:
        from pushraker.standalone import host as hm
    except ImportError as e:
        print(f"  skip  standalone ({e})")
        return
    d = tempfile.mkdtemp(prefix="follow_")
    h = hm.Host(d)
    rows = {r: dict(st.defaults()["rows"][r], to=["d1"])
            for r in st.UNIVERSAL_ROWS}
    rows["pushraker_update"]["priority"] = "max"
    h.conf["universal"] = {"rows": rows, "templates": {}}
    h.save()
    with row_default_of("pushraker_error", priority="low"), row_default_of(
            "pushraker_update", priority="low"):
        got = hm.Host(d).conf["universal"]["rows"]
    check("standalone's System notifications: the same",
          (got["pushraker_error"]["priority"],
           got["pushraker_update"]["priority"]) == ("low", "max")
          and "unchanged" not in got["pushraker_error"], got)
    with default_of("countdown", 8):
        got = [h.countdown()]
        for text in ("[pushraker]\ncountdown: 3\n", "[pushraker]\nformat: 3\n"
                     "countdown: 3\n", "[pushraker]\ncountdown: 5\n"):
            with open(h.hand_path, "w") as f:
                f.write(text)
            h._hand = (-1., {})
            got.append(h.countdown())
    check("...and its countdown", got == [8, 8, 3, 5], got)


def test_languages():
    print("A page opened in another language")
    s = st.defaults("U1")
    if not i18n._prepare("tlh"):
        print("  skip  no test language here")
        return
    with i18n.asked("tlh"):
        view = st.public_view(s, st.Env(), False, "1")
    own = next(t for t in view["meta"]["templates"] if t["key"] == "complete")
    check("its default texts are in that language, and it says which",
          view["meta"]["texts_language"] == "tlh"
          and own["default"]["title"] == st.template_default(
              "complete", "tlh")["title"] != st.template_default(
              "complete")["title"], own["default"]["title"])
    sent = {"texts_language": "tlh", "driver_temp": 90, "templates": {
        t["key"]: None for t in view["meta"]["templates"]}}
    got = st.validate(sent, s, st.Env())
    check("another setting saved there: no text is stored",
          got["templates"] == {} and got["driver_temp"] == 90)
    sent["templates"]["complete"] = dict(own["default"], title="Mine")
    got = st.validate(sent, s, st.Env())
    check("a title edited there: only that, as typed",
          got["templates"] == {"complete": {
              "title": "Mine", "title_language": "tlh"}}, got["templates"])


def main():
    logging.disable(logging.CRITICAL)
    for t in (test_every_setting, test_groups, test_every_notification, test_parts,
              test_email_of_0_4,
              test_where_it_goes, test_system_texts, test_web_ui, test_web_ui_unknown, test_backup, test_own_files,
              test_languages):
        t()


if __name__ == "__main__":
    main()
    print(f"\n{_passes} passed, {_failures} failed")
    sys.exit(1 if _failures else 0)
