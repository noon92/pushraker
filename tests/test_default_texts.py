#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The default notification texts in other languages (defaults.py,
default_texts.py), and that a user's own text survives a change of
Pushraker's language (settings.py).

    python3 tests/test_default_texts.py
"""

from __future__ import annotations

import os
import random
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
from pushraker import default_texts, defaults, engine, history  # noqa: E402
from pushraker import i18n, updates  # noqa: E402
from pushraker import settings as st  # noqa: E402
import locales  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail!r}"[:1200])


def values(texts, rnd):
    """Made-up values for everything the templates read: now and then
    nothing, the words they compare with, numbers."""
    words = sorted({w for t in texts for w in re.findall(
        r'[!=]= "([^"]*)"', t)}) + ["Some words", "extruder1"]
    out = {}

    def one():
        return rnd.choice([None, 0, 1, 2, 3, 42.6, rnd.choice(words)])

    def put(at, path):
        for p in path[:-1]:
            if not isinstance(at.get(p), dict):
                at[p] = {}
            at = at[p]
        if not isinstance(at.get(path[-1]), dict):
            # (what is counted is a whole number)
            at[path[-1]] = rnd.choice([0, 1, 2, 5]) if path[-1] in (
                "count", "excluded", "remaining", "layers_left",
                "minutes_left") else one()
    for t in texts:
        for root, path in engine.chains(t):
            if path:
                put(out.setdefault(root, {}), path)
    ev = out.setdefault("event", {})

    def spool():
        return {"label": "Slot A", "name": "PLA", "ace": one(),
                "grams_left": rnd.choice([0, 1, 55.2]), "exact": one(),
                "also_needed": one(), "extruder": "extruder1",
                "reason": "another nozzle"}
    ev["issues"] = [{
        "label": "Toolhead 1", "grams_left": rnd.choice([0, 12.4]),
        "grams_full": one(), "grams_needed": 33.3, "enough": one(),
        "status": rnd.choice(["red", "orange", "unknown"]),
        "refill": one(), "refill_exact": one(),
        "backups": [spool() for _ in range(rnd.choice([0, 1, 2]))],
        "blockers": [spool() for _ in range(rnd.choice([0, 1]))],
        "quad_replenish": rnd.choice([
            None, {"on": True, "where": "ACE 1"}, {"on": False}]),
        "together": {"grams": 70, "unknown": one(), "status": rnd.choice(
            ["green", "orange", "red"])}} for _ in range(rnd.choice([1, 2]))]
    for name in ("grams_full", "grams_needed"):
        for i in ev["issues"]:
            if isinstance(i[name], str):
                i[name] = None
    ev["next"] = [spool() for _ in range(rnd.choice([0, 1]))]
    ev["plugins"] = ["A", "B", "C"][:rnd.choice([1, 2, 3])]
    ev["drivers"] = [{"name": "X", "temperature": 80, "hot": one()}]
    ev["updates"] = [{"name": "a", "text": "b"}]
    ev["problems"] = [{"name": "a", "text": "b", "why": "c"}]
    return out


def say(pair, ctx):
    try:
        return [engine.render(t, engine.prune(ctx)) for t in pair]
    except engine.TemplateError as e:
        # (a made-up value of a wrong kind: the same mistake either way)
        return "error: " + re.sub(r"line \d+: ", "", str(e))


def made_up(code, turn):
    """A language of ours: every default notification text through
    `turn`."""
    _h, source = locales.read(os.path.join(REAL, i18n.SOURCE))
    out = []
    for e in source:
        if e.key.startswith("srv."):
            e.text = [turn(e.source, e.key, 0), turn(
                e.source_plural, e.key, 1), turn(e.source_plural, e.key, 2)
                ] if e.source_plural else [turn(e.source, e.key, 0)]
            out.append(e)
    locales.write(os.path.join(i18n.LOCALES_DIR, code + ".po"), {
        "Language": code, "X-Language-Name": code.upper(),
        "X-Text-Direction": "ltr", "X-Plural-Rule": "polish"}, out)
    i18n._cache.clear()
    defaults.forget()


def backwards(text, key, form):
    """The words marked, the {names} in the other order."""
    names = re.findall(r"\{[a-z_]+\}", text)
    left = list(reversed(names))
    out = re.sub(r"\{[a-z_]+\}", lambda m: left.pop(0), text)
    return f"«{form}\"\\ {out}»"


REAL = i18n.LOCALES_DIR


def test_pieces():
    print("Default texts: which pieces of them are words")
    source = i18n.load("en")
    keys = {f[:-3] for f in os.listdir(defaults.HERE)
            if f.endswith(".j2") and not f.endswith(".title.j2")}
    check("every default notification has its pieces, and nothing else",
          keys == set(default_texts.TEXTS) == set(st.TEMPLATE_KEYS),
          keys ^ set(default_texts.TEXTS))
    wrong, left = [], []
    for key, parts in default_texts.TEXTS.items():
        for template, some in zip(defaults.english(key), parts):
            try:
                at = defaults.words(template, some, source)
            except ValueError as e:
                wrong.append((key, str(e)))
                continue
            for a, b, _t, _n in reversed(at):
                template = template[:a] + template[b:]
            rest = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", "", template,
                          flags=re.S).replace("°C", "")
            if re.search(r"[^\W\d_]", rest):
                left.append((key, rest))
    check("each piece is in its template, none over another", not wrong,
          wrong)
    check("no word of a default text is left out", not left, left)
    rnd, differ, same = random.Random(24), [], 0
    for key in sorted(keys):
        plain, again = defaults.english(key), defaults.translated(key, "en")
        for _ in range(150):
            ctx = values(plain, rnd)
            a, b = say(plain, ctx), say(again, ctx)
            same += not isinstance(a, str)
            if a != b:
                differ.append((key, a, b))
                break
    check("put together from its pieces, English reads exactly the same "
          "(150 made-up states of each notification)", not differ and
          same > 150 * len(keys) * 0.6, (same, differ[:3]))
    check("English is the template as it is in its file",
          all(defaults.default(k, "en") is defaults.english(k)
              for k in keys))


def test_language():
    print("Default texts: another language")
    made_up("zxx", backwards)
    keys = list(default_texts.TEXTS)
    bad = [k for k in keys if k != "macro"
           and defaults.default(k, "zxx") == defaults.english(k)]
    check("every notification has its text in the language", not bad, bad)
    bad = [(k, engine.check(t)) for k in keys
           for t in defaults.default(k, "zxx") if engine.check(t)]
    check("...each one a template that can be read", not bad, bad)
    rnd, bad = random.Random(7), []
    for key in keys:
        plain, theirs = defaults.english(key), defaults.default(key, "zxx")
        for _ in range(60):
            ctx = values(plain, rnd)
            a, b = say(plain, ctx), say(theirs, ctx)
            if isinstance(b, str) and not isinstance(a, str):
                bad.append((key, b))
                break
    check("...and none fails where the English doesn't", not bad, bad)
    title, body = defaults.default("bed_cooled", "zxx")
    out = say((title, body), {
        "machine": {"name": "U1"}, "event": {
            "limit": 40, "temperature": 38.7, "cooled_in": "12m",
            "file": "a", "kind": "error"}})
    check("the {names} go where the translation has them",
          out == ['«0"\\ 🛏️ 40 bed cooled to U1 °C»',
                  'a\n«0"\\ Bed 12m °C, 39 after the print failed»'], out)
    counts = [say(("{{ n|plural(\"{n} plik\", \"{n} pliki\", "
                   "\"{n} plików\", rule=\"polish\") }}",), {"n": n})[0]
              for n in (1, 3, 5, 22)]
    check("a text that counts has each of the language's forms", counts ==
          ["1 plik", "3 pliki", "5 plików", "22 pliki"], counts)
    check("...and with two texts and no rule it's as it always was",
          say(('{{ 1|plural("a pause", "pauses") }} '
               '{{ 3|plural("a pause", "pauses") }}',), {})[0]
          == "a pause 3 pauses"
          and engine.TemplateError and isinstance(
              say(('{{ 3|plural("a pause") }}',), {}), str))

    def broken(text, key, form):
        return {"srv.tpl.paused.title": "no name",
                "srv.tpl.complete.time": "{time} {% endif %}",
                "srv.tpl.started.title": "{name} {{ job",
                "srv.tpl.error.ended": "",
                "srv.tpl.slot_empty.toolhead": "Head",
                "srv.tpl.resumed.left": "{left} {right}"}.get(
                    key, backwards(text, key, form))
    made_up("zxx", broken)
    english = sorted(k for k in keys if k != "macro" and
                     defaults.default(k, "zxx") == defaults.english(k))
    check("a text missing, a {name} missing or unknown, Jinja in a text: "
          "that notification is in English, title and contents, the "
          "others aren't", english == ["complete", "error", "paused",
                                       "resumed", "slot_empty", "started"],
          english)
    said = locales.check(i18n.LOCALES_DIR)
    for key, why in (("paused.title", "is missing"),
                     ("complete.time", "a { or }"),
                     ("slot_empty.toolhead", "# (the toolhead"),
                     ("resumed.left", "a {name} the English doesn't have")):
        check(f"tools/locales.py check says so ({key})", any(
            w.startswith(f"zxx.po: srv.tpl.{key}:") and why in w
            for w in said), [w for w in said if key in w])
    os.remove(os.path.join(i18n.LOCALES_DIR, "zxx.po"))
    i18n._cache.clear()
    defaults.forget()
    check("a language that's gone: English",
          defaults.default("paused", "zxx") == defaults.english("paused"))


def test_cost():
    made_up("zxx", backwards)
    i18n.set_language("zxx")
    for k in default_texts.TEXTS:
        defaults.default(k)
    t = time.perf_counter()
    for _ in range(200):
        for k in default_texts.TEXTS:
            defaults.default(k)
    each = (time.perf_counter() - t) / 200 / len(default_texts.TEXTS)
    check("a default text is put together once, then only looked up "
          "(under 20 µs)", each < 20e-6 and defaults.default("paused")
          is defaults.default("paused"), each)
    i18n.set_language("en")


class Page:
    """The settings page: what it was given, and what it sends."""

    def __init__(self, store):
        self.store = store
        self.s = store.load()
        self.view = st.public_view(self.s, st.Env(), False, "1")
        self.meta = {t["key"]: t for t in self.view["meta"]["templates"]}
        self.edits = self.view["templates"]

    def edit(self, key, **fields):
        """The editor's Save: what differs from the default shown."""
        d = self.meta[key]["default"]
        now = {k: v for k, v in dict(d, **dict(
            self.edits.get(key) or {}, **fields)).items() if k in d}
        self.edits[key] = {k: v for k, v in now.items() if v != d[k]}
        if not self.edits[key]:
            del self.edits[key]

    def save(self, **more):
        d = {k: dict(t["default"], **self.edits[k]) if self.edits.get(k)
             else None for k, t in self.meta.items()}
        s = st.validate(dict({
            "templates": d,
            "texts_language": self.view["meta"]["texts_language"]}, **more),
            self.store.load(), None)
        self.store.save(s)
        return Page(self.store)


def test_own_text(folder):
    print("A user's own text, and Pushraker's language")
    made_up("zxx", backwards)
    made_up("zxy", lambda text, key, form: "~" + text)
    english = {k: st.template_default(k, "en") for k in st.TEMPLATE_KEYS}
    theirs = {k: st.template_default(k, "zxx") for k in st.TEMPLATE_KEYS}

    def new():
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        i18n.set_language("en")
        return st.Store(folder, folder)

    def kept(store):
        return store.load()["templates"]

    def file():
        with open(os.path.join(folder, st.CONF_NAME),
                  encoding="utf-8") as f:
            return f.read()
    store = new()
    p = Page(store)
    p.edit("paused", title="Mine")
    p.save()
    check("in English: only the edited title is kept, and nothing of a "
          "language", kept(store) == {"paused": {"title": "Mine"}}
          and "_language:" not in file(), kept(store))
    i18n.set_language("zxx")
    now = st.template(store.load(), "paused")
    check("in another language: the title stays the user's, the contents "
          "(never edited) are the language's",
          (now["title"], now["contents"]) == (
              "Mine", theirs["paused"]["contents"]), now)
    p = Page(store).save(name="Other")
    check("...saved in between: still so",
          kept(store) == {"paused": {"title": "Mine"}}, kept(store))
    i18n.set_language("en")
    now = st.template(Page(store).save().s, "paused")
    check("...and back in English, saved again: the title is the user's, "
          "the contents English",
          kept(store) == {"paused": {"title": "Mine"}}
          and now["contents"] == english["paused"]["contents"], kept(store))

    i18n.set_language("zxx")
    p = Page(store)
    p.edit("paused", contents="My contents")
    p.save()
    want = {"title": "Mine", "contents": "My contents",
            "contents_language": "zxx"}
    check("edited in both languages: both kept, each with its own",
          kept(store) == {"paused": want}, kept(store))
    for code in ("en", "zxy", "zxx"):
        i18n.set_language(code)
        Page(store).save()
        check(f"...whatever the language is after ({code})",
              kept(store) == {"paused": want}, kept(store))

    # The same words as a default's: of the language it was written in,
    # it follows the default; of another one, it's the user's choice
    store = new()
    i18n.set_language("zxx")
    p = Page(store)
    p.edit("complete", title=english["complete"]["title"])
    p.save()
    want = {"complete": {"title": english["complete"]["title"],
                         "title_language": "zxx"}}
    check("the English title chosen in another language is an edit",
          kept(store) == want, kept(store))
    i18n.set_language("en")
    Page(store).save()
    i18n.set_language("zxx")
    Page(store).save()
    check("...not lost by a save in English", kept(store) == want,
          kept(store))
    p = Page(store)
    p.edit("complete", title=theirs["complete"]["title"])
    p.save()
    check("...and typed back to the language's default, it follows the "
          "language again", kept(store) == {}, kept(store))

    store = new()
    p = Page(store)
    p.edit("complete", title=theirs["complete"]["title"])
    p.save()
    want = {"complete": {"title": theirs["complete"]["title"]}}
    i18n.set_language("zxx")
    check("a title written in English that is the other language's "
          "default is still the user's there", kept(store) == want,
          kept(store))
    Page(store).save()
    i18n.set_language("en")
    check("...also after a save", kept(store) == want, kept(store))

    # A page opened before the language changed
    store = new()
    p = Page(store)
    i18n.set_language("zxx")
    p.edit("paused", title="Late")
    p.save()
    check("a page from before the language changed: its default texts "
          "aren't kept as the user's",
          kept(store) == {"paused": {"title": "Late"}}, kept(store))

    with open(os.path.join(HERE, "..", "src", "pushraker", "web",
                           "index.html"), encoding="utf-8") as f:
        page = f.read()
    check("...the page says which language its texts are in, for a "
          "printer's and for Pushraker's own notifications",
          page.count("texts_language: state.meta.texts_language") == 2)

    # A default that later becomes what the user wrote: follows it again
    with open(os.path.join(folder, st.CONF_NAME), "a",
              encoding="utf-8") as f:
        f.write("[pushraker]\nresumed_title: "
                + english["resumed"]["title"] + "\n")
    check("a stored text the same as its own default is dropped, as "
          "before", "resumed" not in kept(store), kept(store))

    # Backup, and one notification's file
    i18n.set_language("zxx")
    s = store.load()
    s = st.validate({"templates": {"paused": {"contents": "Own"}},
                     "texts_language": "zxx"}, s, None)
    back = st.backup(s, "1", "now")["settings"]
    i18n.set_language("en")
    got = st.validate(back, st.defaults("X"), None)["templates"]
    check("a backup restored in another language: the edits, nothing else",
          got == s["templates"] == {"paused": {
              "title": "Late", "contents": "Own",
              "contents_language": "zxx"}}, got)
    i18n.set_language("zxx")
    vals = st.notification_values(st.defaults("X"), "stock", "started",
                                  {"enabled": True, "title": "T"})
    data = st.notification_export(vals, "stock", "started", "1", "M")
    i18n.set_language("en")
    kind, ident, n, unused = st.notification_read(data)
    got = st.notification_values(st.defaults("X"), kind, ident, n)
    check("a notification's file from another language: its edited title; "
          "its default contents follow the language here",
          got["template"] == {"title": "T"} and not unused,
          (got["template"], unused))


def test_stored():
    print("What is stored or compared stays English")
    env = st.Env(name="U1", error_index_url="http://errors/", cameras={
        "case": {"snapshot": "http://c/", "stream": "http://c/s"}})
    s = dict(st.defaults("U1"), enabled=True, camera="case",
             printer_url="http://10.0.0.2")
    s["destinations"] = [dict(st.new_destination("webhook", "w"),
                              webhook_url="https://example.com/hook")]
    vinfo = {"klipper": {"configured_type": "git_repo", "version": "v1",
                         "remote_version": "v2", "commits_behind_count": 3},
             "system": {"package_count": 2},
             "mainsail": {"version": "v1", "remote_version": "v2",
                          "is_dirty": True}}
    entry = {"rid": "complete", "key": "complete",
             "label": "Print complete",
             "received": {"from": "Incoming webhook: Door"}}

    def all_of():
        hook = st.webhook_views(s)[0]
        said = st.ConfigError(i18n.t("srv.set.lookup.telegram_lost",
                                     why="timed out"))
        return {
            "webhook": st.webhook_url(hook, "error", env),
            "signature": updates.signature(
                *updates.pending(vinfo, (), "en")),
            "lookup": i18n.in_english(said),
            "names": [st.new_destination(t, "x")["name"]
                      for t in st.DEST_TYPES],
            "file": "".join(st.section_lines(s))}
    i18n.set_language("en")
    before = all_of()
    texts = (st.row_label("complete"), st.dest_label("email"),
             st.links(s, "error", env)[0][0], history.shown(entry),
             updates.pending(vinfo)[1][0]["why"])
    i18n.set_language("zxy")
    after = all_of()
    check("a webhook's fields, the updates last told of, a lookup's "
          "error, a new destination's name, the settings file: the same "
          "in another language", before == after,
          [(k, before[k], after[k]) for k in before
           if before[k] != after[k]])
    now = (st.row_label("complete"), st.dest_label("email"),
           st.links(s, "error", env)[0][0], history.shown(entry),
           updates.pending(vinfo)[1][0]["why"])
    check("...while what is shown is in it", now == (
        "~" + texts[0], "~" + texts[1], "~" + texts[2],
        dict(entry, label="~Print complete"),
        "~" + texts[4]), now)
    check("a lookup's stored error is said in the language of the moment",
          st.lookup_text("Could not reach Telegram (timed out)")
          == "~Could not reach Telegram (timed out)"
          and st.lookup_text("Something else") == "Something else")
    try:
        st.validate({"layers_complete": 7}, st.defaults("X"), None)
        said = None
    except st.ConfigError as e:
        said = e
    check("a refused setting: said in the language, in English for the "
          "log, its field the same", str(said)
          == "~Layer must be 1, 2 or 3" and i18n.in_english(said)
          == "Layer must be 1, 2 or 3" and said.field == "layers_complete",
          said)
    i18n.set_language("en")


def main():
    tmp = tempfile.mkdtemp()
    try:
        test_pieces()
        shutil.copy(os.path.join(REAL, i18n.SOURCE), tmp)
        i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = tmp
        i18n._cache.clear()
        test_language()
        test_cost()
        test_own_text(os.path.join(tmp, "conf"))
        test_stored()
    finally:
        i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = REAL
        i18n._cache.clear()
        defaults.forget()
        i18n.set_language("en")
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
