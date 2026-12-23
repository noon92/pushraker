# Translating Pushraker

This page is for people who translate Pushraker into another language, and
for anyone adding or changing text in Pushraker.

## The files

Every text a user sees has a key, such as `about.diag.download`. The files
are in `src/pushraker/locales/`:

- `pushraker.pot` is the English source file: every key with its English
  text and a note on where the text appears.
- One file for each language, named for the language's code: `pl.po` for
  Polish, `it.po` for Italian.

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

## For people changing Pushraker

- New text gets a key in `pushraker.pot`, with a note for the translator
  saying where the text is and what it does.
- In a page, write the text as `[[t:key]]`. In the page's script use
  `T('key', {name: value})`, or `TH(...)` for text put into HTML. In Python
  use `i18n.t("key", name=value)`. Write the key itself in the call, not a
  variable: the checker reads the code for keys.
- `python3 tools/locales.py sync` brings every language file up to the
  source file: it adds new keys, removes dropped ones, and flags a
  translation whose English changed.
- `python3 tools/locales.py check` says what is wrong; the tests run it.
