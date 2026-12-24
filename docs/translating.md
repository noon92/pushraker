# Translating Pushraker

This page is for people who translate Pushraker into another language, and
for anyone adding or changing text in Pushraker.

## The files

Every text a user sees has a key, such as `about.diag.download`. The files
are in `src/pushraker/locales/`:

- `pushraker.pot` is the English source file: every key with its English
  text and a note on where the text appears.
- One file for each language, named for the language's code: for example,
  `pl.po` for Polish or `it.po` for Italian.

Each printer harness and each plugin has its own files, because it is
downloaded on its own. They are in its `locales` folder: for the BMCU
plugin, `plugins/bmcu/locales/bmcu.pot` is the English source file, and
`plugins/bmcu/locales/pl.po` would be its Polish translation. They follow the same rules. A
harness or plugin without a file for a language is shown in English.

The files are in gettext's format, so Poedit, Weblate and other
translation tools open them as they are. A text looks like this:

```
#. About tab: a button. It starts making the diagnostics file.
msgctxt "about.diag.download"
msgid "Download diagnostics"
msgstr "..."
```

Write the translation in `msgstr`. Leave `msgctxt` (the key) and `msgid`
(the English) as they are.

## Rules for a translation

- Keep everything in braces exactly as written: `{percent}`, `{seconds}`,
  `{name}`. Pushraker puts a value there.
- Keep `<b>` and `</b>` around the words that are bold in English. No other
  HTML works: it is shown as text.
- Don't translate product names: Pushraker, Klipper, Moonraker, GitHub.
- The same English word in two places is two keys on purpose ("Off" for a
  printer, "Off" for a notification). Translate each for its own place.
- A text you leave empty is shown in English.
- A text that counts has one line for each form the language needs
  (`msgstr[0]`, `msgstr[1]`, …).

### Notification texts

The keys that start with `srv.tpl.` are the default texts of the
notifications. Pushraker puts your translation into the notification's
template, where the printer's values take the place of the names in braces.
A user can still change the text of any notification, and a text a user
changed is never translated.

- A translation has to have every name in braces that the English has, and
  no other braces. In "Toolhead #", keep the `#`: it stands for the number.
- When one text of a notification is missing, or can't be used, the whole
  notification is in English, so that it is never half translated.

## Machine translations

A translation made by a machine that no speaker of the language has
reviewed carries gettext's `fuzzy` flag and a comment:

```
# Machine translated.
#, fuzzy
msgctxt "send.copy"
msgid "Copy"
msgstr "..."
```

When you have read a flagged translation and corrected it, delete both
lines. Translation tools call this "needs review" or "needs editing", and
clear the flag when you approve the text.

The same flag appears when the English changed after a text was
translated. The line starting `#|` shows the English the translation was
made from.

## A new language

Copy another language's file to `<code>.po`, empty its translations, and
set its header:

- `Language`: the language's code (`pl`, `pt-BR`).
- `X-Language-Name`: the language's name in the language itself
  ("Polski"). The language list shows this.
- `X-Text-Direction`: `ltr`, or `rtl` for a language written right to left.
- `X-Url-Argument` (optional): a language with this isn't in the language
  list. A page opened with the argument in its address (`?klingon`) is
  shown in it. Klingon is the one such language.
- `X-Plural-Rule`: how the language counts: `one-other` (1 file, 2 files),
  `polish`, or `other` (one form for every number). Ask for a new rule if
  your language needs one.

In a language written right to left, the whole page turns round by itself.
Addresses, templates and console text stay left to right, and a value in
braces keeps its own order inside your sentence. A unit you write yourself
after a number, such as `°C` or `MB`, can end up on the wrong side of the
number: put Unicode's left-to-right mark (U+200E) before the unit.

A harness's or plugin's language file has the same header, without
`X-Url-Argument`. The language is offered to users only when it has a file
in `src/pushraker/locales/`.

## For people changing Pushraker

- New text gets a key in `pushraker.pot`, with a note for the translator
  saying where the text is and what it does.
- In a page, write the text as `[[t:key]]`. In the page's script use
  `T('key', {name: value})`, or `TH(...)` for text put into HTML. In Python
  use `i18n.t("key", name=value)`. Write the key itself in the call, not a
  variable: the checker reads the code for keys.
- In a harness or plugin, write `T("bmcu.offline", "The BMCU went
  offline.")`: the key and its English, both written out. The English is in
  the code as well as in the `.pot` file, because the harness or plugin may
  run on a Pushraker that doesn't have languages yet. See
  [Writing a plugin](writing-plugins.md#other-languages).
- In a page's styles, write start and end instead of left and right
  (`margin-inline-start`, `text-align: start`, `inset-inline-end`), so
  that the page turns round in a language written right to left. The few
  rules that need more than that are together near the end of the styles in
  `web/index.html`. A name or an address shown outside `T()` goes through
  `T.apart()`.
- Words in another language can be much longer than in English. A line of
  text and buttons must be able to continue on the next line on a phone.
  `tests/test_page_languages.py` opens the pages in made-up languages, one
  right to left and one with longer words, and finds both kinds of mistake.
- After changing a harness's or plugin's `.po` file, raise its version: the
  file is part of what is downloaded.
- The default notification texts are in English in
  `src/pushraker/templates/`. Which pieces of them are words, and their
  keys, is in `src/pushraker/default_texts.py`: after changing a template,
  change its pieces there too. `tests/test_default_texts.py` says what
  doesn't match.
- Text that is stored or compared stays in English and is translated where
  it is shown. `i18n.in_english(...)` gives the English of a translated
  message, for a log.
- `python3 tools/locales.py sync` brings every language file up to the
  source file: it adds new keys, removes dropped ones, and flags a
  translation whose English changed.
- `python3 tools/locales.py check` says what is wrong; the tests run it.
