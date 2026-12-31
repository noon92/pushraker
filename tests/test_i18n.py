#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""Pushraker in other languages (i18n.py, tools/locales.py, locales/).

    python3 tests/test_i18n.py
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import gettext
import html
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
from pushraker import i18n, lowprio  # noqa: E402
import locales  # noqa: E402

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail!r}"[:900])


SOURCE = '''msgid ""
msgstr ""
"X-Language-Name: English\\n"
"X-Language-Name-English: English\\n"
"Language: en\\n"

#. A button.
msgctxt "a.save"
msgid "Save"
msgstr ""

#. Off, for a printer.
msgctxt "printer.off"
msgid "Off"
msgstr ""

#. Off, for a notification.
msgctxt "note.off"
msgid "Off"
msgstr ""

#. {name} is the printer's name.
msgctxt "a.hello"
msgid "Hello {name}, <b>bold</b> & <i>not</i>"
msgstr ""

#. {n} is a number.
msgctxt "a.files"
msgid "{n} file"
msgid_plural "{n} files"
msgstr[0] ""
msgstr[1] ""
'''

POLISH = '''msgid ""
msgstr ""
"Language: pl\\n"
"Plural-Forms: nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2);\\n"
"X-Language-Name: Polski\\n"
"X-Language-Name-English: Polish\\n"
"X-Text-Direction: ltr\\n"
"X-Plural-Rule: polish\\n"

# Machine translated.
#, fuzzy
msgctxt "a.save"
msgid "Save"
msgstr "Zapisz"

msgctxt "printer.off"
msgid "Off"
msgstr "Wyłączona"

msgctxt "note.off"
msgid "Off"
msgstr "Wyłączone"

msgctxt "a.hello"
msgid "Hello {name}, <b>bold</b> & <i>not</i>"
msgstr ""

msgctxt "a.files"
msgid "{n} file"
msgid_plural "{n} files"
msgstr[0] "{n} plik"
msgstr[1] "{n} pliki"
msgstr[2] "{n} plików"
'''

# A made-up right-to-left language: what the page's right-to-left support
# is built and tested against (no real language's file is needed for it)
MIRROR = '''msgid ""
msgstr ""
"Language: zxx\\n"
"X-Language-Name: Mirror\\n"
"X-Language-Name-English: Mirror\\n"
"X-Text-Direction: rtl\\n"
"Plural-Forms: nplurals=1; plural=0;\\n"
"X-Plural-Rule: other\\n"

msgctxt "a.save"
msgid "Save"
msgstr "evaS"
'''


# What the settings page's markup may hold in English: names, addresses,
# code, symbols. Every other text has a key
NOT_TEXT = {
    "Pushraker", "GitHub", "Gotify", "ntfy", "Pushover", "Telegram",
    "Gmail", "Brevo", "@BotFather", "pushover.net",
    "pushover.net/apps/build", "codemirror.net", "192.168.1.50",
    "http://u1.home", "https://gotify.example.com", "123456789:ABC...",
    "https://discord.com/api/webhooks/...", "https://ntfy.example.com",
    "https://example.com/hook", "smtp.example.com", "printer@example.com",
    "you@example.com", "https://github.com/someone/their-plugin",
    # (values in what a webhook is sent; a topic's and a name's example)
    "title", "message", "type", "(info, success, warning, failure),",
    "event", "printer", "attachments", "(base64).", "pushraker.",
    "benchy_detected", "MIT (",
    # (a template's own words)
    "if", "elif", "else", "for each", "set", "{# comment #}", "not", "and",
    "or", "in", "is defined", '"string"'}


def untranslated(page):
    """The markup's texts (tooltips, placeholders and labels too) that
    aren't keys and aren't in NOT_TEXT."""
    page = page[page.index("<body>"):page.index("<!--onboard-->")]
    page = re.sub(r"<!--.*?-->|<svg.*?</svg>", "", page, flags=re.S)
    tag = r"<[a-zA-Z/](?:[^>\"']|\"[^\"]*\"|'[^']*')*>"
    found = re.split(tag, page)
    for m in re.finditer(tag, page):
        found += [a or b for a, b in re.findall(
            r"\s(?:data-info|title|placeholder|aria-label|alt)="
            r"(?:\"([^\"]*)\"|'([^']*)')", m.group(0))]
    out = []
    for text in found:
        text = " ".join(html.unescape(i18n.RX_TOKEN.sub("", text)).split())
        if re.search(r"[A-Za-z]", text) and text not in NOT_TEXT:
            out.append(text)
    return out


def asked_tests():
    """?lang=: a request of a page opened as ?klingon (the shipped files)."""
    def said():
        return i18n.t("send.send")
    english = i18n.t("send.send", "en")
    klingon = i18n.t("send.send", "tlh")

    async def run():
        out = {}
        for code in ("", None, "en", "pl", "../tlh", "tlh"):
            out[code] = await i18n.prepare(code)
        check("asked(): only a language with an argument can be asked for",
              out == {"": "", None: "", "en": "", "pl": "", "../tlh": "",
                      "tlh": "tlh"}, out)
        late, gate = [], asyncio.Event()

        async def background():
            late.append(said())
            await gate.wait()
            late.append(said())
        with i18n.asked("tlh"):
            loop = asyncio.get_running_loop()
            task = asyncio.ensure_future(background())
            loop.call_soon(lambda: late.append(said()))
            here = said()
            thread = await loop.run_in_executor(None, i18n.carried(said))
            carried = await lowprio.run(said)
            other = await loop.run_in_executor(None, said)
            with i18n.own():
                inside = said()
            again = (said(), i18n.saying(), i18n.language())
        after = said()
        gate.set()
        await task
        check("a request's texts in its language, in the threads it takes "
              "along too", (here, thread) == (klingon, klingon),
              (here, thread))
        check("...lowprio's own ways into a thread take it along",
              carried == klingon, carried)
        check("...not in own(), and Pushraker's language is what it was",
              inside == english and again == (klingon, "tlh", "en"),
              (inside, again))
        check("...nor in what the request starts or leaves behind: tasks, "
              "timers, other threads, anything after it",
              late == [english] * 3 and other == after == english,
              (late, other, after))
        with i18n.asked("tlh", False):
            work = said()
            with i18n.answer():
                answer = said()
            end = said()
        check("a request that changes something does it in Pushraker's own "
              "language; only its answer is in the other",
              (work, answer, end) == (english, klingon, english),
              (work, answer, end))
        with i18n.answer():
            check("...answer() without a request's language: as always",
                  said() == english)
        T = i18n.extension("dry_box")
        tmp = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(tmp, "locales"))
            with open(os.path.join(tmp, "locales", "tlh.po"), "w",
                      encoding="utf-8") as f:
                f.write('msgctxt "dry_box.a"\nmsgid "Dry"\nmsgstr "QaD"\n')
            i18n.register("dry_box", tmp)
            with i18n.asked("tlh"):
                got = T("dry_box.a", "Dry")
            check("...a plugin's texts too", (got, T("dry_box.a", "Dry"))
                  == ("QaD", "Dry"), got)
        finally:
            i18n.release("dry_box")
            shutil.rmtree(tmp)
    asyncio.run(run())


def file_tests():
    """Reading a language's file (LOCALES_DIR is a folder of the test's)."""
    def one(quoted):
        _h, got = i18n.parse_po(
            f'msgctxt "a"\nmsgid "b"\nmsgstr "{quoted}"\n')
        return got[0].text[0]
    got = one(r'a\tb\"c\\d\a\v\303\251\x41\u0430\ud83d\ude00' + "\t.")
    check("gettext's escapes, a tab as it is, and a character from two "
          "halves", got == 'a\tb"c\\d\a\vé' "Aа😀\t.", got)
    for bad in (r"\ud800", r"\q", 'a"b', r"\377"):
        try:
            one(bad)
            said = ""
        except ValueError as e:
            said = str(e)
        check(f"...not a text ({bad}): refused, with its line",
              said.startswith("line 3"), said)
    check("...what quote() writes reads back", all(
        one(i18n.quote(x)[1:-1]) == x for x in (
            'q"\\ \x1b\x7f\n', "é😀", "\u2028")))
    folder = i18n.LOCALES_DIR
    with open(os.path.join(folder, "yyy.po"), "w", encoding="utf-8") as f:
        f.write('msgid ""\nmsgstr "X-Language-Name: Why\\n"\n\n'
                'msgctxt "a.save"\nmsgid "Save"\nmsgstr "evaS"\n')
    i18n._cache.clear()
    check("known(): by the file's header, its texts not read",
          i18n.known("yyy") == "yyy" and "yyy" not in i18n._cache)
    reads, real = [], i18n._read

    def slow(code, path):
        reads.append(code)
        time.sleep(0.2)
        return real(code, path)
    i18n._read = slow
    try:
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(lambda _n: i18n.t("a.save", "yyy"),
                                range(4)))
    finally:
        i18n._read = real
    check("four threads that need a language at once: read once",
          got == ["evaS"] * 4 and sorted(reads) == ["en", "yyy"],
          (got, reads))
    with open(os.path.join(folder, "yyy.po"), "a", encoding="utf-8") as f:
        f.write('\nmsgctxt "a"\nnonsense\n')
    records = []
    handler = logging.Handler()
    handler.emit = records.append
    logging.getLogger().addHandler(handler)
    try:
        got = [i18n.t("a.save", "yyy") for _ in range(3)]
    finally:
        logging.getLogger().removeHandler(handler)
    check("a file that can't be read further down: English, said once in "
          "the log with its line", got == [i18n.t("a.save", "en")] * 3
          and len(records) == 1 and "line 9" in records[0].getMessage()
          and i18n.known("yyy") == "en", [r.getMessage() for r in records])
    os.remove(os.path.join(folder, "yyy.po"))
    with open(os.path.join(folder, i18n.FILE), "wb") as f:
        f.write(b"\xff\xfe\x00garbage")
    check("the language kept on a printer, damaged: English, never an "
          "error (Pushraker didn't load)", i18n.read_file(folder) == "en")


def translator_tests():
    """docs/translating.md: a new language's files, and what check says of
    a translator's mistakes (in a folder of the test's)."""
    for name, (count, rule) in i18n.PLURAL_FORMS.items():
        gettexts = gettext.c2py(rule)
        got = [i18n.PLURALS[name](n) for n in range(1200)]
        check(f"counting ({name}): Pushraker's rule is the one in the "
              "file's Plural-Forms, and every form is used",
              got == [gettexts(n) for n in range(1200)]
              and set(got) == set(range(count)), got[:30])
    check("...the page's script has the same rules", all(
        f"'{name}': function (n) {{ return Number({rule}); }}"
        in i18n.SCRIPT for name, (_n, rule) in i18n.PLURAL_FORMS.items())
        and set(i18n.PLURALS) == set(i18n.PLURAL_FORMS)
        == set(locales.COUNTS))
    codes = " ".join(locales.COUNTS.values()).split()
    check("...no language counts two ways", len(codes) == len(set(codes))
          and [locales.counts_as(x) for x in ("pt-BR", "pt-PT", "qq")]
          == ["french", "one-other", ""])
    root = tempfile.mkdtemp()
    try:
        main_dir = os.path.join(root, "src", "pushraker", "locales")
        dryer = os.path.join(root, "plugins", "dry_box")
        os.makedirs(main_dir)
        os.makedirs(os.path.join(dryer, "locales"))
        with open(os.path.join(dryer, "plugin.json"), "w") as f:
            f.write("{}")
        for path, text in (
                (os.path.join(main_dir, i18n.SOURCE), SOURCE),
                (os.path.join(dryer, "locales", "dry_box.pot"),
                 SOURCE.replace('msgctxt "', 'msgctxt "dry_box.'))):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        said = locales.new("qq", "Qish", "Quish", "polish", True, root)
        path = os.path.join(main_dir, "qq.po")
        header, entries = locales.read(path)
        check("new: a file for Pushraker and one for each plugin, every "
              "text in it, none translated or flagged",
              len(said) == 2 and [e.key for e in entries] == [
                  "a.save", "printer.off", "note.off", "a.hello", "a.files"]
              and not any(any(e.text) or e.fuzzy or e.comment
                          for e in entries)
              and all(e.note for e in entries)
              and len(entries[-1].text) == 3
              and os.path.isfile(os.path.join(dryer, "locales", "qq.po")),
              said)
        check("...its header: its two names first, the direction, how it counts, no "
              "argument", list(header.items())[:2] == [
                  ("X-Language-Name", "Qish"),
                  ("X-Language-Name-English", "Quish")]
              and header["X-Text-Direction"] == "rtl"
              and header["X-Plural-Rule"] == "polish"
              and header["Plural-Forms"].startswith("nplurals=3; plural=(n==1")
              and header["Language"] == "qq"
              and "X-Url-Argument" not in header, header)
        by_key = {e.key: e for e in locales.read(
            os.path.join(main_dir, i18n.SOURCE))[1]}

        def wrong():
            return locales._check_languages(main_dir, by_key, i18n.SOURCE)
        check("...and nothing is wrong with it", wrong() == [], wrong())
        by = {e.key: e for e in entries}
        by["a.files"].text = ["{n} a", "{n} b", ""]
        locales.write(path, header, entries)
        check("check: a form left empty is said", wrong() == [
            "qq.po: a.files: 2 of its 3 forms are translated"], wrong())
        by["a.files"].text = ["{n} a", "{n} b", "{n} c", "{n} d"]
        locales.write(path, header, entries)
        check("...a form too many too", wrong() == [
            "qq.po: a.files: 4 forms, the language has 3"], wrong())
        by["a.files"].text = ["{n} a", "{n} b", "{n} c"]
        locales.write(path, header, entries)
        check("new again: what is there is left as it is",
              "already there" in locales.new(
                  "qq", "Other", "Other", "other", False, root)[0]
              and locales.read(path)[1][-1].text == by["a.files"].text)
        locales.write(path, dict(header, **{
            "Plural-Forms": "nplurals=2; plural=(n != 1);"}), entries)
        check("check: a Plural-Forms with other forms than the rule",
              wrong() == ["qq.po: its Plural-Forms has 2 forms, its "
                          "X-Plural-Rule 3"], wrong())
        # What Poedit makes of a file: long texts over more lines, the
        # English it was made from too
        with open(path, "w", encoding="utf-8") as f:
            f.write('msgid ""\nmsgstr ""\n"X-Plural-Rule: polish\\n"\n\n'
                    '#. A button.\n#, fuzzy\n#| msgctxt "x"\n#| msgid ""\n'
                    '#| "Save "\n#| "it"\nmsgctxt "a.save"\nmsgid "Save"\n'
                    'msgstr ""\n"evaS "\n"ti"\n')
        locales.sync(main_dir)
        header, entries = locales.read(path)
        check("sync: a language with three forms gets three, its "
              "Plural-Forms, and keeps a long English it was made from",
              len(entries[-1].text) == 3 and header["Plural-Forms"]
              == locales.plural_forms("polish")
              and entries[0].previous == "Save it"
              and entries[0].text == ["evaS ti"],
              (header, entries[0].previous))
        shutil.rmtree(main_dir)
        os.makedirs(main_dir)
        for code in ("aa", "bb"):
            locales.write(os.path.join(main_dir, code + ".po"), dict(
                locales.new_header(code, code, code, "other", False, "x"),
                **{"X-Url-Argument": "same"}), list(by_key.values()))
        check("check: an address argument two languages share",
              wrong() == ["bb.po: its X-Url-Argument, same, is aa.po's"],
              wrong())
    finally:
        shutil.rmtree(root)
    with open(os.path.join(HERE, "serve_page.py"), encoding="utf-8") as f:
        check("the page served for a look is in the language chosen on it",
              "asked or i18n.language()" in f.read())


def by_hand_tests():
    """docs/translating.md: a file made without tools/locales.py, by
    copying the English file or in Poedit. In a folder of the test's."""
    tmp, real_dir = tempfile.mkdtemp(), i18n.LOCALES_DIR
    i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = tmp
    try:
        with open(os.path.join(tmp, i18n.SOURCE), "w",
                  encoding="utf-8") as f:
            f.write(SOURCE)
        by_key = {e.key: e for e in locales.read(
            os.path.join(tmp, i18n.SOURCE))[1]}

        def put(name, text):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
            i18n._cache.clear()
            i18n._heads.clear()
            i18n._merged.clear()

        def wrong(folder=tmp):
            return locales._check_languages(folder, by_key, i18n.SOURCE)
        named = SOURCE.replace("Name: English", "Name: Qish", 1).replace(
            "Name-English: English", "Name-English: Quish")
        put("pl.po", SOURCE)
        check("a copy of the English file, its names not changed: said",
              len(wrong()) == 2 and all("is still English" in w
                                        for w in wrong()), wrong())
        put("pl.po", named)
        check("...its two names changed: nothing is wrong with it",
              wrong() == [], wrong())
        locales.sync(tmp)
        header, entries = locales.read(os.path.join(tmp, "pl.po"))
        check("...sync writes the rest: the code, the direction, how it "
              "counts, a place for each form", header["Language"] == "pl"
              and header["X-Text-Direction"] == "ltr"
              and header["X-Plural-Rule"] == "polish"
              and header["Plural-Forms"] == locales.plural_forms("polish")
              and tuple(header)[:2] == locales.NAMES
              and len(entries[-1].text) == 3 and wrong() == [], header)
        # As Poedit makes it: the names further down, its own Plural-Forms.
        # For some languages its forms are the other way round
        # (n==0 || n==1 is 1 for one: the second form)
        poedit = (
            'msgid ""\nmsgstr ""\n"Language: fa\\n"\n"Plural-Forms: '
            'nplurals=2; plural=(n==0 || n==1);\\n"\n"X-Language-Name: فارسی'
            '\\n"\n"X-Language-Name-English: Q\\n"\n"X-Generator: Poedit'
            '\\n"\n' + SOURCE[SOURCE.index("\n#. A button."):]).replace(
                'msgstr[0] ""\nmsgstr[1] ""',
                'msgstr[0] "{n} many"\nmsgstr[1] "{n} one"')
        put("pl.po", named)
        put("fa.po", poedit)

        def said():
            return [i18n.t("a.files", "fa", n=n) for n in (0, 1, 2)]
        right = ["0 one", "1 one", "2 many"]
        check("a file as Poedit makes it: right before anybody synced it, "
              "its forms and its direction", said() == right
              and i18n.load("fa").direction == "rtl" and wrong() == [],
              (said(), wrong()))
        locales.sync(tmp)
        put("x", "")
        header, _e = locales.read(os.path.join(tmp, "fa.po"))
        check("...and after", said() == right and wrong() == []
              and header["X-Plural-Rule"] == "french"
              and header["X-Text-Direction"] == "rtl", (said(), header))
        for bad in ("nplurals=2; plural=n/0;", "nplurals=2; plural=(((;",
                    "nplurals=3; plural=n%3;", "x"):
            put("fa.po", poedit.replace(
                "nplurals=2; plural=(n==0 || n==1);", bad))
            check(f"a Plural-Forms nobody has ({bad}): said, and never an "
                  "error", len(said()) == 3 and any(
                      "way of counting" in w for w in wrong()), wrong())
        os.remove(os.path.join(tmp, "fa.po"))
        put("pt_BR.po", named)
        check("pt_BR.po: said", any("named for its language's code" in w
                                    for w in wrong()), wrong())
        locales.sync(tmp)
        small_bold, twice = (os.path.join(tmp, x) for x in ("bold", "twice"))
        os.makedirs(small_bold)
        os.makedirs(twice)
        check("...and sync names it pt-BR.po", wrong() == []
              and os.path.isfile(os.path.join(tmp, "pt-BR.po")), wrong())
        # A text editor's byte order mark; a comment above the header
        put("pt-BR.po", "\ufeff" + named)
        i18n._heads.clear()
        check("a file with a byte order mark: read as any other",
              wrong() == [] and i18n._head("pt-BR").name == "Qish"
              and i18n.load("pt-BR") is not None, wrong())
        put("pt-BR.po", "# Translators: x\n\n" + named)
        i18n._heads.clear()
        check("a comment and an empty line above the header: its name is "
              "still found", i18n._head("pt-BR").name == "Qish",
              i18n._head("pt-BR").name)
        locales.sync(tmp)
        for text, ok in (("<b>A</b> b", True), ("<b>A b", False),
                         ("A</b> <b>b", False), ("A b", False),
                         ("<b>A</b> <b>b</b>", False)):
            e = i18n.Entry()
            e.key, e.source, e.text = "z.bold", "<b>One</b> two", [text]
            header, entries = locales.read(os.path.join(tmp, "pl.po"))
            locales.write(os.path.join(small_bold, "pl.po"), header, [e])
            said_b = locales._check_languages(small_bold, {"z.bold": e}, "x")
            check(f"<b> in a translation, {text!r}: "
                  + ("nothing to say" if ok else "said"),
                  (said_b == []) == ok and all("<b>" in w for w in said_b),
                  said_b)
        # The English changed twice before the translator is back
        path = os.path.join(twice, "pl.po")
        shutil.copy(os.path.join(tmp, i18n.SOURCE), twice)
        shutil.copy(os.path.join(tmp, "pl.po"), path)
        header, entries = locales.read(path)
        at = next(n for n, e in enumerate(entries) if not e.source_plural)
        first = entries[at].source
        entries[at].text, entries[at].fuzzy = ["Q"], False
        locales.write(path, header, entries)
        for now in ("Second", "Third"):
            pot = os.path.join(twice, i18n.SOURCE)
            head, src = locales.read(pot)
            src[at].source = now
            locales.write(pot, head, src, source=True)
            locales.sync(twice)
        e = locales.read(path)[1][at]
        check("the English changed twice: the file says what the translation "
              "was made from", (e.previous, e.source, e.text, e.fuzzy)
              == (first, "Third", ["Q"], True), (e.previous, e.source))
        put("it.po", "nonsense\n")
        locales.sync(tmp)
        check("sync passes over a file that can't be read; check says it",
              wrong() == ["it.po: line 1: not understood"], wrong())
        os.remove(os.path.join(tmp, "it.po"))
        small = os.path.join(tmp, "small")
        os.makedirs(small)
        shutil.copy(os.path.join(tmp, i18n.SOURCE), small)
        shutil.copy(os.path.join(tmp, i18n.SOURCE),
                    os.path.join(small, "pl.po"))
        check("a harness's file takes its names from Pushraker's own",
              wrong(small) == [], wrong(small))
        put("zxx.po", poedit)
        shutil.copy(os.path.join(tmp, i18n.SOURCE),
                    os.path.join(small, "zxx.po"))
        check("...and how a language this tool doesn't know counts",
              wrong(small) == [], wrong(small))
        os.remove(os.path.join(tmp, "zxx.po"))
        locales.sync(small)
        header, _e = locales.read(os.path.join(small, "pl.po"))
        check("...and sync writes them", list(header.values())[:2]
              == ["Qish", "Quish"], header)
        put("pl.po", named.replace('"X-Language-Name-English: Quish\\n"\n',
                                   ""))
        check("a file without its name in English: loads, and check says so",
              i18n.load("pl").english_name == "Qish" and wrong() == [
                  "pl.po: its header has no X-Language-Name-English"],
              wrong())
    finally:
        i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = real_dir
        i18n._cache.clear()
        i18n._heads.clear()
        i18n._merged.clear()
        shutil.rmtree(tmp)


def main():
    asked_tests()
    translator_tests()
    by_hand_tests()
    real_dir = i18n.LOCALES_DIR
    tmp = tempfile.mkdtemp()
    try:
        wrong = locales.check()
        check("the language files that ship: every key the code uses is "
              "in the English source, every source key is used, every "
              "language file matches the source", wrong == [], wrong[:6])
        with open(os.path.join(locales.SRC, "web", "index.html"),
                  encoding="utf-8") as f:
            page = f.read()
        check("the settings page's markup: every text, tooltip, "
              "placeholder and label is a key", untranslated(page) == []
              and untranslated('<body><b title="Go">Hi</b><!--onboard-->')
              == ["Hi", "Go"], untranslated(page)[:8])
        langs = i18n.languages()
        check("the language list that ships: English first, and Klingon "
              "isn't in it", langs[0] == {
                  "code": "en", "name": "English", "english": "English",
                  "dir": "ltr"}
              and "tlh" not in [x["code"] for x in langs], langs)
        check("Klingon is only for a page opened with ?klingon, and can't "
              "be made Pushraker's language",
              i18n.by_argument({"klingon": ""}) == "tlh"
              and i18n.by_argument(["KLINGON"]) == "tlh"
              and i18n.by_argument({"tab": "x"}) == ""
              and i18n.by_argument(None) == ""
              and i18n.set_language("tlh") == "en")
        _h, tlh = locales.read(os.path.join(real_dir, "tlh.po"))
        klingon = i18n.load("tlh")
        check("a language's names: in itself and in English, first in the "
              "file, the English source's and the harnesses' too",
              (klingon.name, klingon.english_name) == ("tlhIngan Hol",
                                                       "Klingon")
              and i18n.load("en").english_name == "English" and all(
                  tuple(locales.read(os.path.join(d, n))[0])[:2]
                  == locales.NAMES for d in [real_dir] + [
                      os.path.join(f, "locales")
                      for _i, f in locales.extension_folders()]
                  for n in os.listdir(d) if n == "tlh.po" or n.endswith(".pot")))
        check("every Klingon translation is a machine's and says so "
              "(fuzzy, and the comment)", tlh and all(
                  e.fuzzy and locales.MACHINE in e.comment
                  for e in tlh if any(e.text)),
              [e.key for e in tlh if any(e.text) and not e.fuzzy][:5])
        check("a flagged translation is still shown",
              i18n.t("send.send", "tlh") == "yIngeH"
              and "chenmoHwI'" in i18n.t("about.diag.intro", "tlh"))
        check("Klingon, the test language, has every text",
              not [e.key for e in tlh if not any(e.text)],
              [e.key for e in tlh if not any(e.text)][:5])

        i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = tmp
        i18n._cache.clear()
        for name, text in ((i18n.SOURCE, SOURCE), ("pl.po", POLISH),
                           ("zxx.po", MIRROR)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        check("no such language: English", i18n.set_language("xx") == "en"
              and i18n.set_language("../../etc/passwd") == "en"
              and i18n.set_language(None) == "en")
        check("English is the source file's own text",
              i18n.t("a.save") == "Save"
              and i18n.t("a.hello", name="Ann")
              == "Hello Ann, <b>bold</b> & <i>not</i>"
              and i18n.t("a.files", n=1) == "1 file"
              and i18n.t("a.files", n=2) == "2 files")
        check("a key nothing has: the key itself (never an error)",
              i18n.t("no.such.key") == "no.such.key")
        i18n.set_language("pl")
        check("the same English in two places is two keys, each its own "
              "translation", i18n.t("printer.off") == "Wyłączona"
              and i18n.t("note.off") == "Wyłączone")
        check("Polish counts its own way (1 plik, 2 pliki, 5 plików, "
              "12 plików, 22 pliki)",
              [i18n.t("a.files", n=n) for n in (1, 2, 5, 12, 22, 0)]
              == ["1 plik", "2 pliki", "5 plików", "12 plików", "22 pliki",
                  "0 plików"])
        check("...a text with no translation: English, with its names "
              "filled in", i18n.t("a.hello", name="Ann").startswith(
                  "Hello Ann"))
        page = ('<!doctype html>\n<html lang="en">\n<head><title>x</title>'
                '</head><body><p>[[t:a.save]]</p><p>[[t:a.hello]]</p>'
                '<p>[[t:no.such]]</p><script>var x = {t:1};</script>'
                '</body></html>')
        out = i18n.localize(page)
        check("a page as served: its texts filled in, its language set, "
              "everything but <b> escaped, the script's {t:1} left alone",
              '<html lang="pl" dir="ltr">' in out and "<p>Zapisz</p>" in out
              and "<p>Hello {name}, <b>bold</b> &amp; &lt;i&gt;not&lt;/i&gt;"
              "</p>" in out and "<p>no.such</p>" in out
              and "var x = {t:1};" in out and "[[t:" not in out, out[-400:])
        check("...the page's script gets the texts, the languages and T()",
              "window.PUSHRAKER_I18N=" in out and "window.T = " in out
              and '"language": "pl"' in out and '"Zapisz"' in out
              and '"a.files": "polish"' in out
              and out.index("PUSHRAKER_I18N") < out.index("<title>"), "")
        small = i18n.localize(page, only="a.f")
        none = i18n.localize(page, only="")
        check("a small page (the login, the camera's): its script gets "
              "its own texts only and no list of languages, or nothing "
              "at all", '"a.files"' in small and '"a.save"' not in small
              and '"languages": []' in small and "<p>Zapisz</p>" in small
              and "<p>Zapisz</p>" in none and "PUSHRAKER_I18N" not in none
              and '<html lang="pl" dir="ltr">' in none, none[:200])
        before = i18n.state()
        i18n.set_language("en")
        check("what a page was made from: another language is another "
              "page, the same one again isn't", i18n.state() != before
              and i18n.set_language("pl") == "pl"
              and i18n.state() == before, before)
        out = i18n.localize(page, "zxx")
        check("a right-to-left language's page says so (dir=rtl), and "
              "shows English for what it lacks",
              '<html lang="zxx" dir="rtl">' in out and "<p>evaS</p>" in out
              and "Hello {name}" in out, out[:120])
        check("...and is listed with its direction", {
            "code": "zxx", "name": "Mirror", "english": "Mirror",
            "dir": "rtl"}
            in i18n.languages())
        i18n.set_language("en")

        i18n._cache.clear()
        i18n._merged.clear()
        read, where = i18n._read, []

        def slow(code, path):
            time.sleep(.2)
            where.append((threading.get_ident(), lowprio.thread_nice()))
            return read(code, path)
        i18n._read = slow
        try:
            a = time.monotonic()
            i18n.warm()
            took = time.monotonic() - a
            said = i18n.t("a.save")
        finally:
            i18n._read = read
        check("warm() starts reading the texts and is back at once",
              took < .1, took)
        check("...a message meanwhile waits for that one reading, on "
              "another thread, not at nice 19", said == "Save"
              and len(where) == 1 and where[0][0] != threading.get_ident()
              and where[0][1] == lowprio.thread_nice(),
              (said, where, lowprio.thread_nice()))
        done = []

        async def ready():
            done.append(await i18n.ready("pl"))
        asyncio.run(ready())
        check("another language chosen: read before it is Pushraker's",
              done == ["pl"] and i18n.language() == "en"
              and "pl" in i18n._merged and i18n._reading is None, done)
        with open(os.path.join(os.path.dirname(i18n.__file__),
                               "component.py"), encoding="utf-8") as f:
            start = f.read().split("async def component_init", 1)[1]
        check("...and a printer's Pushraker does it as it starts",
              " i18n.warm()" in start.split("async def ", 1)[0])

        # tools/locales.py
        src_root = os.path.join(tmp, "src")
        os.makedirs(src_root)
        with open(os.path.join(src_root, "page.html"), "w") as f:
            f.write("[[t:a.save]] [[t:a.hello]] T('a.files', {n: 1}) "
                    "T('printer.off') TH(\"note.off\") [[t:a.new]]")
        wrong = locales.check(tmp, src_root)
        check("check: a key the code uses that the source lacks; a "
              "language file missing keys; a header missing its rule",
              any(w.startswith("a.new: used in the code") for w in wrong)
              and any(w.startswith("zxx.po: a.hello is missing")
                      for w in wrong), wrong)
        with open(os.path.join(tmp, i18n.SOURCE), "w", encoding="utf-8") as f:
            f.write(SOURCE.replace('msgid "Save"', 'msgid "Save all"')
                    .replace('msgctxt "printer.off"\nmsgid "Off"',
                             'msgctxt "printer.off"\nmsgid "Powered off"')
                    + '\n#. New.\nmsgctxt "a.new"\nmsgid "New"\nmsgstr ""\n')
        i18n._cache.clear()
        wrong = locales.check(tmp, src_root)
        check("check: a translation whose English changed and isn't "
              "flagged is caught", any(
                  "pl.po: printer.off: the English changed" in w
                  for w in wrong), wrong)
        said = locales.sync(tmp)
        _h, pl = locales.read(os.path.join(tmp, "pl.po"))
        by = {e.key: e for e in pl}
        check("sync: a new key added empty; a changed English flags the "
              "translation and keeps what it was made from; the rest "
              "untouched; never a translation written",
              by["a.new"].text in ([], [""]) and by["printer.off"].fuzzy
              and by["printer.off"].previous == "Off"
              and by["printer.off"].text == ["Wyłączona"]
              and by["printer.off"].source == "Powered off"
              and not by["note.off"].fuzzy
              and by["a.files"].text == ["{n} plik", "{n} pliki",
                                         "{n} plików"]
              and by["a.save"].fuzzy and by["a.save"].previous == "Save"
              and locales.MACHINE in by["a.save"].comment, said)
        check("...and the files then pass check", locales.check(
            tmp, src_root) == [], locales.check(tmp, src_root))
        with open(os.path.join(tmp, "pl.po"), encoding="utf-8") as f:
            text = f.read()
        check("...the file is still gettext's: the flag, the comment, the "
              "English it was made from", '# Machine translated.\n#, fuzzy\n'
              '#| msgid "Save"\nmsgctxt "a.save"\nmsgid "Save all"\n'
              'msgstr "Zapisz"' in text, text[:700])
        e = by["note.off"]
        e.text = ["{nmae}"]
        locales.write(os.path.join(tmp, "pl.po"), _h, pl)
        check("check: a {name} the English doesn't have is caught", any(
            "note.off: a {name}" in w for w in locales.check(tmp, src_root)))

        file_tests()
        # A printer keeps its language in a file of its own
        i18n.write_file(tmp, "pl")
        check("the language kept on a printer: read back; one that is "
              "gone reads as English", i18n.read_file(tmp) == "pl"
              and i18n.read_file(os.path.join(tmp, "nowhere")) == "en")
        with open(os.path.join(tmp, i18n.FILE), "w") as f:
            f.write("qq\n")
        check("...a language there no longer is: English",
              i18n.read_file(tmp) == "en")
        try:
            i18n.parse_po('msgctxt "a"\nmsgid "b"\nnonsense\n')
            bad = ""
        except ValueError as e:
            bad = str(e)
        check("a file that isn't gettext's: said with its line",
              bad.startswith("line 3"), bad)
        with open(os.path.join(tmp, "bad.po"), "w") as f:
            f.write("nonsense\n")
        check("...and such a language is simply not offered",
              i18n.load("bad") is None and all(
                  l["code"] != "bad" for l in i18n.languages()))
    finally:
        i18n.LOCALES_DIR = locales.i18n.LOCALES_DIR = real_dir
        i18n._cache.clear()
        i18n.set_language("en")
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
