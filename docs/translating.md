[Pushraker](../README.md) › Translating

# Translating Pushraker

This page explains how to translate Pushraker into another language. You
don't need to know programming. You need a computer, a free program called
Poedit, and a good knowledge of English and of your own language.

[Getting the files](#getting-the-files) ·
[Translating with Poedit](#translating-with-poedit) ·
[What stays as it is](#what-stays-as-it-is) ·
[Texts with a number](#texts-with-a-number) ·
[What to translate first](#what-to-translate-first) ·
[Seeing your translation](#seeing-your-translation) ·
[Sending it back](#sending-it-back) ·
[Later changes](#later-changes) ·
[Making the files yourself](#making-the-files-yourself) ·
[For people changing Pushraker](#for-people-changing-pushraker)

You can translate a part and send it. Every text without a translation is
shown in English, so an unfinished translation never breaks anything.

## Getting the files

Ask for the files of your language in the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on Discord ([join the server ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)
first), or in a [new issue on GitHub ↗](https://github.com/noon92/pushraker/issues/new).
Say which language you want to translate into. If the language differs
between countries, say which country's you write, for example Portuguese as
it is written in Brazil.

You receive a folder of files, ready to translate:

- `src/pushraker/locales/` has the main file. It holds most of the texts.
- `harnesses/` and `plugins/` have a small file for each printer model and
  each add-on. A harness is the part of Pushraker that knows one printer
  model. A plugin adds support for extra hardware, such as a filament dryer.

Each file is named for the language's code. For example, `pl.po` is Polish
and `it.po` is Italian. All of your files have the same name, so keep each
one in the folder it came in.

You can also [make the files yourself](#making-the-files-yourself), if you
are used to typing commands.

## Translating with Poedit

[Poedit ↗](https://poedit.com) is a program for translating files of this
kind, and a free download. It needs Windows 10 or newer, macOS 11 or newer,
or Linux (as a snap package).

1. Install Poedit and open it.
2. Choose **File › Open…** and open the main file, in the folder
   `src/pushraker/locales`. Don't create a new translation in Poedit: the
   file you received is already set up for your language.
3. Click the first line of the list. Its English text appears under
   **Source text**.
4. Read the note under **Notes for translators**, on the right. It says
   where the text appears in Pushraker and what it does.
5. Type your translation in the box under **Translation**.
6. Press Ctrl+Enter (⌘+Enter on a Mac) to go to the next text.
7. Choose **File › Save** from time to time. The line at the bottom of the
   window shows how much is translated.

<img width="700" alt="Poedit with one text selected: the English in the middle, the translation under it, the note on the right" src="screenshots/poedit.png" /><br>
<sub>Poedit, with a text that contains a number</sub>

- **The coloured word before each text**, such as `hist.js2.count.size`, is
  the text's key: its name inside Pushraker. It isn't translated. Its first
  part tells you which part of Pushraker the text belongs to; see
  [What to translate first](#what-to-translate-first).
- **The same English can appear several times**, with different keys. For
  example, "Off" is used for a printer and for a notification, and many
  languages need two different words. Translate each one for its own place.
- **If you aren't sure of a translation**, press **Needs Work**. The
  translation is still used, and the mark reminds you and us to look at it
  again.
- **If you use a machine translation** (Google Translate, DeepL, an AI
  assistant), read and correct each text yourself. Press **Needs Work** on
  every text you haven't checked.
- **A ⚠️ beside a line after saving** means Poedit found something to check,
  and these lines move to the top of the list. Click the line to see what it
  is. A missing name in braces has to be corrected. A remark about capital
  letters, punctuation or length is only a suggestion.
- **To find a text you saw in Pushraker**, choose **Edit › Find…** and type
  its English.

Poedit also makes a file whose name ends in `.mo` when you save. Pushraker
doesn't use it, and you can delete it.

## What stays as it is

| In the English | What to do | Example |
|---|---|---|
| A name in braces | Copy it exactly, and don't translate the word inside. Pushraker puts a value in its place. You can move it to where your language needs it | In `Today {time}`, `{time}` becomes the time, such as 14:05 |
| `<b>` and `</b>` | Put them around the same words in your translation. They make the words between them bold | `<b>Logs:</b> the last 3 days` |
| Product and program names | Leave them in English: Pushraker, Klipper, Moonraker, Mainsail, HelixScreen, Tailscale, GitHub | `HelixScreen detected` |
| Emoji and symbols | Keep them: ⚠️, ✓, ›, … | `⚠️ not sent` |
| A line break | Keep it, by pressing Enter at the same place | |
| `#` in "Toolhead #" | Keep it. It stands for the toolhead's number | |

When a text mentions a button or a tab of Pushraker, use the same words that
you chose for the button or the tab itself.

Keep buttons and labels short. Long words are fine where the English is a
whole sentence.

## Texts with a number

Some texts change with a number: English writes "1 notification" and "2
notifications". For these texts, Poedit shows the English twice, as
**Singular** and **Plural**, and shows one tab above your translation for
each form your language has. The tab's name says which numbers it is for.
Fill in every tab: a text with an empty tab is shown in English.

- **A language with two forms** has two tabs. For `{n} notification` and
  `{n} notifications`, write the form for one in the first tab and the form
  for several in the second.
- **A language with three forms**, such as Polish, has three tabs: **One**,
  a tab for 2, 3, 4 and the numbers that follow the same rule, and a tab for
  0, 5, 6, 7 and the rest. Write `{n}` and the word in the form that belongs
  to those numbers. For "file", Polish would have `{n} plik`, `{n} pliki`
  and `{n} plików`.
- **A language with one form** has a single box. Write the one form.

Pushraker puts the number in place of `{n}`. Two kinds of text need care:

- **The number isn't in the English.** The heading "Remove printer" and
  "Remove printers" has no `{n}`, because the printers' names are listed
  below it. Write the heading in the form for that many printers, without a
  number.
- **The singular has a word instead of the number.** "Print job contains a
  pause" is used for one pause, and "Print job contains {n} pauses" for
  more. You can write a word for the number too, but only in a form that is
  used for one single number. In Russian, for example, the first form is
  used for 1, 21 and 31, so it needs `{n}`.

## What to translate first

The main file has about 3,000 texts, some 15,000 words. Begin with what
people see most. The file is nearly in this order already.

| Order | Keys that start with | What they are |
|---|---|---|
| 1 | Anything but `srv.` (`general.`, `stock.`, `dest.`, `gen.`, `home.` and others) | The settings pages: more than half of the words. The first texts of the file are among them, and so are the last few |
| 2 | `srv.row.` and `srv.tpl.` | The notifications' names, and the texts of the notifications Pushraker sends to people's phones. About 1,400 words |
| 3 | The rest of `srv.` | Messages and errors, and explanations in the notification editor |
| 4 | The small files in `harnesses/` and `plugins/` | Descriptions, and the errors of each printer model and add-on. Begin with the ones you use |

After part 1 or part 2, send what you have. It can be used while you
continue with the rest.

### Notification texts

The keys that start with `srv.tpl.` are the texts of the notifications
themselves. They have two rules of their own:

- **Use every name in braces that the English has, and no other braces.**
- **Translate all the texts of a notification.** When one is missing or
  can't be used, the whole notification is sent in English, so that it is
  never half translated. The second part of the key names the notification:
  the keys that start with `srv.tpl.complete.` belong to "Print complete".

A user can still change the text of a notification. A text the user changed
isn't translated.

## Seeing your translation

You don't have to do this. You can send the files at any time and ask for
pictures of Pushraker in your language.

### In Pushraker on your computer

This works if you run Pushraker [standalone](install-standalone.md), which
means on a computer and not on a printer. Your translation then appears in
the settings pages and in the notifications. It needs one command, typed in
the computer's terminal. In the commands, `pl.po` is an example: write your
own file's name.

1. Open a terminal in the folder that has the main file
   (`src/pushraker/locales`).
2. Copy the file into Pushraker.
   - **With Docker:**

     ```sh
     docker exec pushraker python -c "import pushraker; print(pushraker.__path__[0])"
     ```

     This shows the folder Pushraker is in. Put it in the next command, in
     front of `/locales/`:

     ```sh
     docker cp pl.po pushraker:/usr/local/lib/python3.12/site-packages/pushraker/locales/
     ```

   - **With pip:** this command shows the folder. Copy your file into it:

     ```sh
     python -c "import pushraker; print(pushraker.__path__[0] + '/locales')"
     ```

3. Reload Pushraker's page in the browser and open **Pushraker › General**.
   **Language** is at the top of the page. Choose your language.

After you save a change in Poedit, copy the file again and reload the page.
Updating Pushraker removes the file, so keep your own copy. To go back,
choose **English** in the same list.

### Without a printer

This shows the settings pages with a made-up printer, and sends nothing. It
needs a Mac or a Linux computer with Python 3.9 or newer.

1. On [Pushraker's page on GitHub ↗](https://github.com/noon92/pushraker),
   press **Code**, then **Download ZIP**, and unpack the file.
2. Copy your main file into the folder `src/pushraker/locales` of the
   unpacked folder. Copy the file itself, not the folder around it.
3. Open a terminal in the unpacked folder and type these commands. The first
   three prepare Python and are needed only once.

   ```sh
   python3 -m venv venv
   venv/bin/pip install ".[standalone]"
   venv/bin/pip uninstall -y pushraker
   venv/bin/python tests/serve_page.py
   ```

4. The last command shows an address, `http://127.0.0.1:7813/`. Open it in
   a browser on the same computer, press **Agree**, and choose your language
   under **Pushraker › General**.

After you save a change in Poedit, copy the file again and reload the page.
To stop, press Ctrl+C in the terminal.

## Sending it back

1. Save the files in Poedit and close it.
2. Compress the folder you received into one ZIP file, with its folders
   inside. (On Windows, right-click the folder and choose to compress it to
   a ZIP file. On a Mac, right-click it and choose **Compress**.)
3. Send the ZIP file where you asked for the files: in the Discord channel,
   or as an attachment to the issue on GitHub.
4. Say what you have finished, and which texts you were unsure about.

We check the files and tell you if something has to be corrected. The
language is offered to users from the next version of Pushraker that has it.

Your translation becomes part of Pushraker, under the same free license
(GPL-3.0-or-later), and the files are public. Poedit writes the name and
email address from its own settings into each file it saves. If you don't
want them to be public, leave them empty in Poedit's settings
(**Preferences** on Linux).

## Later changes

When Pushraker gets new texts, you can ask for new files. They hold
everything you translated, and the new texts are empty.

Poedit shows a text as **Needs Work** in three cases:

- The English changed after you translated it. Correct the translation if
  needed.
- You marked it yourself.
- A machine translated it, and no speaker of the language has checked it
  yet. Such a text also has the comment "Machine translated.".

When the translation is right, press **Needs Work** to take the mark off. If
the text has the comment "Machine translated.", choose **Edit › Edit
comment** and delete the comment too.

## Making the files yourself

This needs Python 3.9 or newer and a copy of Pushraker's
[repository ↗](https://github.com/noon92/pushraker) (its folder of source
files). In that folder, type this command, with your language's code and its
name in the language itself:

```sh
python3 tools/locales.py new pl "Polski"
```

- The command makes the language's file for Pushraker and for each harness
  and plugin, with every text in it and nothing translated. It shows where
  each file is.
- The code is the language's two-letter code (three letters for a language
  that has no two-letter one). Add the country only where it matters:
  `pt-BR`.
- The command knows how most languages count and which are written right to
  left. For a language it doesn't know, it asks you to add `--plural` with
  one of the rules it lists, and `--rtl` if the language is written right to
  left. If no rule fits your language,
  [ask for a new one ↗](https://github.com/noon92/pushraker/issues/new).
- A file that is already there is left as it is.

This command says what is wrong in the files, or that nothing is wrong:

```sh
python3 tools/locales.py check
```

## The files in detail

The files are in gettext's format, which Poedit, Weblate and other
translation tools read. `pushraker.pot` is the English source file, with
every key, its English text and its note. Each language is a `.po` file
beside it. A text looks like this:

```
#. About tab: a button. It starts making the diagnostics file.
msgctxt "about.diag.download"
msgid "Download diagnostics"
msgstr ""
```

The translation is in `msgstr`. A text with a number has `msgstr[0]`,
`msgstr[1]` and so on, one for each form.

A translation that needs work has the flag `fuzzy`. One made by a machine
also has a comment; `tools/locales.py check` requires the two together:

```
# Machine translated.
#, fuzzy
msgctxt "send.copy"
```

A language file starts with a header, which the `new` command writes:

- `Language`: the language's code, with `_` before a country (`pt_BR`). The
  file's name has `-` instead: `pt-BR.po`.
- `Plural-Forms`: how the language counts, for translation tools.
- `X-Plural-Rule`: the same, for Pushraker: `other` (one form for every
  number), `one-other` (1 file, 2 files), or a rule named for a language
  that uses it, such as `polish`.
- `X-Language-Name`: the language's name in the language itself. The
  language list shows this.
- `X-Text-Direction`: `ltr`, or `rtl` for a language written right to left.
- `X-Url-Argument`, only in the test language, Klingon: a language with this
  isn't in the language list. A page opened with the argument in its address
  (`?klingon`) is shown in it. Two languages can't have the same one.

In a language written right to left, the whole page turns round by itself.
Addresses, templates and console text stay left to right, and a value in
braces keeps its own order inside your sentence. A unit you write yourself
after a number, such as `°C` or `MB`, can end up on the wrong side of the
number: put Unicode's left-to-right mark (U+200E) before the unit.

A harness or plugin without a file for a language is shown in English. The
language is offered to users only when it has a file in
`src/pushraker/locales/`.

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
- To send a translator the files: run the `new` command for the language (or
  `sync`, if the language is there), then
  `zip pushraker-pl.zip $(find src harnesses plugins -name pl.po)` (`pl` is
  an example). The folders have to stay in the ZIP file, because every file
  in it has the same name.
- A translation that comes back goes into the same folders. Run `sync`,
  then `check`. Leave out the
  `.mo` files Poedit makes, and a harness's or plugin's file in which
  nothing is translated.
- A new rule for counting goes in both tables in `src/pushraker/i18n.py`
  (`PLURALS` and `PLURAL_FORMS`), and its languages in `tools/locales.py`
  (`COUNTS`).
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
