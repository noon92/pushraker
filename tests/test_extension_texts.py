#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""The harnesses' and plugins' own texts in other languages: their locales
folders, on this Pushraker and on one from before them.

    python3 tests/test_extension_texts.py
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from pushraker import dryers, extensions, i18n  # noqa: E402
import catalog  # noqa: E402
import locales  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail!r}"[:900])


# A made-up language: every text backwards, its {names} kept
HEADER = ('msgid ""\nmsgstr ""\n"Language: zxx\\n"\n'
          '"X-Language-Name: Mirror\\n"\n"X-Language-Name-English: Mirror\\n"\n'
          '"X-Text-Direction: rtl\\n"\n'
          '"X-Plural-Rule: other\\n"\n"Plural-Forms: nplurals=1; plural=0;\\n"\n')


def mirror(text):
    return "".join(p if p.startswith("{") else p[::-1] for p in reversed(
        re.split(r"(\{[a-z_0-9]+\})", text)))


def mirrored(folder, ext_id):
    """A zxx.po for a harness or plugin, from its source file."""
    here = os.path.join(folder, "locales")
    _h, entries = locales.read(os.path.join(here, ext_id + ".pot"))
    header, _none = i18n.parse_po(HEADER)
    for e in entries:
        e.text = [mirror(e.source)]
    locales.write(os.path.join(here, "zxx.po"), header, entries)


PLUGIN = '''import re
try:
    from pushraker.i18n import extension
    T = extension("dry_box")
except ImportError:
    def T(_key, _english, _many="", **values):
        return re.sub(r"\\{(\\w+)\\}", lambda m: str(values.get(
            m.group(1), m.group(0))),
            _many if _many and str(values.get("n")) != "1" else _english)


def hello(name, n):
    return T("dry_box.hello", "Hello {name}", name=name) + "|" + T(
        "dry_box.tries", "{n} try", "{n} tries", n=n)
'''
MANIFEST = {"id": "dry_box", "name": "Dry box", "version": "1.0",
            "description": "A dry box.", "installed_note": "Plug it in",
            "match": {"objects_all": ["dry_box"]},
            "options": [{"id": "fast", "label": "Fast", "info": "Faster.",
                         "default": True}]}
PO = HEADER + '''
msgctxt "dry_box.hello"
msgid "Hello {name}"
msgstr "olleH {name}"

msgctxt "dry_box.tries"
msgid "{n} try"
msgid_plural "{n} tries"
msgstr[0] "yrt {n}"

msgctxt "dry_box.manifest.description"
msgid "A dry box."
msgstr ".xob yrd A"

msgctxt "dry_box.manifest.options.fast.label"
msgid "Fast"
msgstr "tsaF"
'''


def third_party(base, po=PO):
    folder = os.path.join(base, "third_party", "dry_box")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(os.path.join(folder, "locales"))
    with open(os.path.join(folder, "__init__.py"), "w") as f:
        f.write(PLUGIN)
    with open(os.path.join(folder, "plugin.json"), "w") as f:
        json.dump(MANIFEST, f)
    if po is not None:
        with open(os.path.join(folder, "locales", "zxx.po"), "wb") as f:
            f.write(po if isinstance(po, bytes) else po.encode())
    return folder


def test_files():
    print("The files that ship")
    wrong = locales.check_extensions()
    check("every harness's and plugin's texts match its source file",
          wrong == [], wrong[:6])
    ids = [i for i, _f in locales.extension_folders()]
    check("every built-in one has a source file, its description in it",
          len(ids) >= 21 and all(
              f"{i}.manifest.description" in {
                  e.key for e in locales.read(os.path.join(
                      f, "locales", i + ".pot"))[1]}
              for i, f in locales.extension_folders()), ids)


def test_check(tmp):
    print("tools/locales.py on a harness or plugin")
    folder = third_party(tmp)
    os.rename(folder, os.path.join(tmp, "dry_box"))
    folder = os.path.join(tmp, "dry_box")
    check("texts without a source file are reported", locales.check_extension(
        "dry_box", folder) == ["dry_box: no locales/dry_box.pot"])
    said, wrong = locales.extension_said("dry_box", folder)
    check("found: the code's texts, a counting one's two, the manifest's",
          wrong == [] and said["dry_box.tries"] == ("{n} try", "{n} tries")
          and said["dry_box.manifest.options.fast.info"] == ("Faster.", "")
          and "dry_box.manifest.name" not in said and len(said) == 6, said)
    entries = []
    for key, (one, many) in said.items():
        e = i18n.Entry()
        e.key, e.source, e.source_plural, e.note = key, one, many, ["A note."]
        entries.append(e)
    pot = os.path.join(folder, "locales", "dry_box.pot")
    locales.write(pot, dict.fromkeys(locales.NAMES, "English"), entries,
                  source=True)
    wrong = locales.check_extension("dry_box", folder)
    check("a language file lacking keys is reported (run sync)",
          len(wrong) == 2 and all("is missing (run sync)" in w
                                  for w in wrong), wrong)
    locales.sync(os.path.join(folder, "locales"), "dry_box.pot")
    check("...sync adds them, and all is well", locales.check_extension(
        "dry_box", folder) == [], locales.check_extension("dry_box", folder))
    with open(os.path.join(folder, "__init__.py"), "a") as f:
        f.write('\n\ndef more(k):\n    T("dry_box.hello", "Hi {name}")\n'
                '    T(k, "x")\n    T("other.key", "x")\n')
    wrong = locales.check_extension("dry_box", folder)
    check("reported: one key with two texts, a key not written out, another's "
          "key, a key the source lacks", all(any(p in w for w in wrong)
                                             for p in (
              "dry_box.hello has two different texts", "written out",
              "other.key: not a key starting with dry_box.",
              "other.key: used by dry_box, not in")), wrong)


def test_third_party(tmp):
    print("A third-party plugin's own languages")
    reg = extensions.Registry(install_dir=tmp, catalog={}, dev=False)
    third_party(tmp)
    mod = reg.module("dry_box")
    i18n.set_language("en")
    check("in English", mod.hello("Ann", 1) == "Hello Ann|1 try"
          and mod.hello("Ann", 3) == "Hello Ann|3 tries"
          and type(mod.hello("Ann", 1)) is str, mod.hello("Ann", 3))
    i18n.set_language("zxx")
    got = mod.hello("Ann", 3)
    check("another language chosen: at once, without loading it again",
          got == "olleH Ann|yrt 3", got)
    row = reg.overview([])[0]
    check("its description and settings too; what has no translation is "
          "in English, its name as it is",
          row["description"] == ".xob yrd A" and row["name"] == "Dry box"
          and row["note"] == "Plug it in"
          and row["options"][0]["label"] == "tsaF"
          and row["options"][0]["info"] == "Faster."
          and row["options"][0]["id"] == "fast"
          and row["options"][0]["value"] is True, row)
    text = mod.T("dry_box.hello", "Hello {name}", name="Ann")
    check("a translated text, and an error raised with one, give their "
          "English for the log", i18n.in_english(text) == "Hello Ann"
          and i18n.in_english(RuntimeError(text)) == "Hello Ann"
          and str(RuntimeError(text)) == "olleH Ann"
          and json.dumps(text) == '"olleH Ann"'
          and i18n.in_english(ValueError("x", 1)) == "('x', 1)")
    check("one language is kept, not every one",
          i18n._extension_cache["dry_box"][0] == "zxx")
    reg.remove("dry_box")
    check("removed: its texts are let go", "dry_box" not in i18n._folders
          and "dry_box" not in i18n._extension_cache)
    for name, po in (
            ("not gettext's", "nonsense\n"), ("not text", b"\xff\xfe\0\x80"),
            ("a form number past counting",
             PO + '\nmsgctxt "dry_box.x"\nmsgid "a"\nmsgid_plural "b"\n'
                  'msgstr[999999999999] "c"\n'),
            ("far too large", PO + "# x\n" * 200000),
            ("none", None)):
        third_party(tmp, po)
        reg.forget("dry_box")
        mod = reg.module("dry_box")
        check(f"a language file that can't be used ({name}): the plugin "
              "loads, in English", mod is not None
              and mod.hello("Ann", 3) == "Hello Ann|3 tries"
              and reg.overview([])[0]["description"] == "A dry box.",
              reg._failed)
    reg.remove("dry_box")
    i18n.set_language("en")


def test_built_in(tmp):
    print("The built-in ones in another language")
    top = os.path.join(tmp, "repo")
    for kind in ("harnesses", "plugins"):
        shutil.copytree(os.path.join(ROOT, kind), os.path.join(top, kind),
                        ignore=shutil.ignore_patterns("__pycache__"))
    for ext_id, folder in locales.extension_folders(top):
        mirrored(folder, ext_id)
    real = extensions.REGISTRY
    was, catalog.ROOT = catalog.ROOT, top
    try:
        built = {e["id"]: e for e in catalog.build()["extensions"]}
    finally:
        catalog.ROOT = was
    check("the catalogue: a language file is part of the download, the "
          "translators' source isn't", all(
              "locales/zxx.po" in e["files"]
              and not any(f.endswith(".pot") for f in e["files"])
              for e in built.values()), sorted(built["bmcu"]["files"]))
    check("...with the description in each language, and nothing else of "
          "the file's", {
              k: v for k, v in built["bmcu"]["translations"].items()
              if k == "zxx"} == {"zxx": {
                  "bmcu.manifest.description": mirror(
                      built["bmcu"]["description"])}},
          built["bmcu"].get("translations"))
    # Installed as a printer has them: from the catalogue's files
    home = os.path.join(tmp, "home")
    reg = extensions.Registry(install_dir=home, catalog=built, dev=False)
    extensions.REGISTRY = reg
    try:
        i18n.set_language("zxx")
        others = {x["id"]: x for x in reg.harnesses_other()}
        check("what isn't downloaded yet is listed in the language",
              reg.overview([])[0]["description"] == mirror(
                  built[reg.overview([])[0]["id"]]["description"])
              and others["moonraker"]["name"] == "reppilK kcotS"
              and others["creality"]["models"] == ["Creality Hi"], others)
        for ext_id, folder in locales.extension_folders(top):
            entry = built[ext_id]
            entry.pop("builds", None)
            reg.install_files(ext_id, folder)
        mods = {i: reg.module(i) for i in built}
        check("every one installs with its language file and loads",
              all(mods.values()), reg._failed)
        u1 = mods["snapmaker_u1"].PRINTER(["print_task_config"])
        a1 = mods["bambu_a1"].PRINTER(["bambu_model a1"])
        h2 = mods["bambu_h2"].PRINTER(["bambu_model h2d"])
        check("names a class holds follow the language, though the class "
              "is made once", u1.calibrations[3] == "gnillevel deB"
              and a1.calibrations[1] == "gnillevel deB"
              and h2.toolhead_labels == ("elzzon thgiR", "elzzon tfeL")
              and list(u1.preprint_calibrations) == [
                  "auto_bed_leveling", "flow_calibrate"], u1.calibrations)
        said = mods["bmcu"].plain_text("T4 cannot use native U1 Head 2: "
                                       "owner is stock")
        check("a device's error in the language, its values in place",
              said == mirror("T{tool} can't use the U1's own feeder on "
                             "toolhead {head} right now ({owner}).").format(
                  tool=4, head=2, owner="stock")
              and i18n.in_english(said).startswith("T4 can't use"), said)
        i18n.set_language("en")
        check("...and in English again", u1.calibrations[3] == "Bed levelling"
              and h2.toolhead_labels == ("Right nozzle", "Left nozzle"))
        # A dryer's fault that lasts while the language changes
        watch = dryers.DryerWatch(mods["ff_vds"].FFVDS())
        ok = {"connected": True, "chamber_a": {"faults": []}}
        bad = {"connected": True, "chamber_a": {"faults": ["fan"]}}
        watch.update(ok, None)
        first = watch.update(bad, None)
        i18n.set_language("zxx")
        again = watch.update(bad, None)
        watch.update(ok, None)
        third = watch.update(bad, None)
        check("a dryer's fault isn't reported again when the language "
              "changes; the next one is, in the new language",
              [e[2]["fault"] for e in first] == ["fan fault"]
              and again == []
              and [e[2]["fault"] for e in third] == ["tluaf naf"],
              (first, again, third))
        # HelixScreen: written into the copy put on the printer
        out = mods["helixscreen"].files("pushraker-2")
        lua = out["main.lua"].decode("utf-8")
        check("HelixScreen's screen is put on the printer in the language",
              '["helixscreen.screen.saving"] = "...gnivaS"' in lua
              and 'text="hserfeR"' in out[
                  "ui/pushraker__page.xml"].decode()
              and 'local AGENT = "pushraker-2"' in lua
              and json.loads(out["manifest.json"])["settings"][0][
                  "callback"] == "pushraker__open", lua[2500:3300])
        real_t = mods["helixscreen"].T
        mods["helixscreen"].T = lambda k, en, **v: \
            'a"] = 1} os.exit() --\\\n<ż&>'
        out = mods["helixscreen"].files()
        mods["helixscreen"].T = real_t
        line = next(ln for ln in out["main.lua"].decode().splitlines()
                    if ln.startswith("local TEXTS"))
        check("...a translation is only ever text there, whatever it holds",
              line.count('a\\034] = 1} os.exit() --\\092\\010<ż&>') > 50
              and "&lt;ż&amp;&gt;" in out["ui/pushraker__page.xml"].decode(),
              line[:200])
        i18n.set_language("en")
        with open(os.path.join(ROOT, "plugins", "helixscreen", "screen",
                               "main.lua"), "rb") as f:
            check("...in English the files go as they are",
                  mods["helixscreen"].files()["main.lua"] == f.read())
        pr = sys.modules[a1.__class__.__mro__[1].__module__]
        bp = pr.protocol
        check("Bambu Lab: a text for every stage that is a pause, the "
              "stage's own", {k: f() for k, f in pr.PAUSES.items()} == {
                  k: bp.STAGES[k].split(": ", 1)[-1].capitalize()
                  for k in bp.PAUSE_STAGES - bp.RUNOUT_STAGES})
    finally:
        extensions.REGISTRY = real
        i18n.set_language("en")
        for ext_id in built:
            reg.forget(ext_id)


def test_older():
    print("On a Pushraker from before languages")
    hidden = {k: i18n.__dict__.pop(k) for k in ("extension", "in_english")}
    reg = extensions.Registry(dev=True)
    real, extensions.REGISTRY = extensions.REGISTRY, reg
    try:
        ids = [i for i, _f in locales.extension_folders()]
        mods = {i: reg.module(i) for i in ids}
        check("i18n without extension(): every one loads", all(
            mods.values()), reg._failed)
        ace = mods["ace"]
        check("...and says its English, values and all",
              mods["snapmaker_u1"].PRINTER([]).calibrations[3]
              == "Bed levelling"
              and mods["bmcu"].plain_text("DEVICE_OFFLINE").startswith(
                  "The BMCU went offline")
              and ace.plain_text("MMU 1 comms lost (Head 2)").startswith(
                  "Lost the connection to ACE 1 (toolhead 2).")
              and mods["helixscreen"].files()["manifest.json"])
    finally:
        i18n.__dict__.update(hidden)
        extensions.REGISTRY = real
        for i in ids:
            reg.forget(i)
    # No i18n at all (0.5.0b2): the plugins, loaded by themselves
    kept = sys.modules["pushraker.i18n"]
    import pushraker
    sys.modules["pushraker.i18n"] = None
    del pushraker.i18n
    try:
        for name in ("ace", "afc", "bmcu", "ff_vds", "ffmpeg", "happy_hare",
                     "helixscreen"):
            spec = importlib.util.spec_from_file_location(
                "older_" + name, os.path.join(ROOT, "plugins", name,
                                              "__init__.py"))
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
                got = mod.T("x.y", "{n} try of {what}", "{n} tries of {what}",
                            n="2", what="it")
            except Exception as e:
                got = repr(e)
            check(f"no i18n module: {name} loads, in English",
                  got == "2 tries of it", got)
    finally:
        sys.modules["pushraker.i18n"] = pushraker.i18n = kept


def main():
    logging.disable(logging.CRITICAL)
    real_dir = i18n.LOCALES_DIR
    tmp = tempfile.mkdtemp()
    try:
        test_files()
        core = os.path.join(tmp, "core")
        os.makedirs(core)
        shutil.copy(os.path.join(real_dir, i18n.SOURCE), core)
        with open(os.path.join(core, "zxx.po"), "w") as f:
            f.write(HEADER)
        i18n.LOCALES_DIR = core
        for name, test in (("check", test_check), ("third", test_third_party),
                           ("built", test_built_in)):
            folder = os.path.join(tmp, name)
            os.makedirs(folder)
            test(folder)
        test_older()
    finally:
        i18n.LOCALES_DIR = real_dir
        i18n.set_language("en")
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
