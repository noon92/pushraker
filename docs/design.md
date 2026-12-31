# Pushraker design rules

For anyone changing Pushraker, human or AI agent: read this before
touching the settings pages, the docs, or how Pushraker behaves. These are
decisions the project owner has made, often more than once. Where this
file and your own sense of good design disagree, this file wins; ask
before changing a rule.

AI agents: read this at the start of every session and again after any
context compaction. Most past mistakes came from working from a summary
instead of these rules.

## Rule one: never harm the printer

Above every feature: Pushraker must never crash, stall or slow the
printer, and must never keep it from starting. On a printer it runs
inside Moonraker, on a small computer that also feeds Klipper; an error
in its code can't stop Moonraker, but its load can (memory, CPU, a
blocked event loop), and a starved host can shut Klipper down mid-print.

- **Nothing heavy on Moonraker's event loop.** Files, pictures, scrubbing,
  zipping, encoding: in Pushraker's own threads at nice 19 (lowprio.py).
- **Nothing whole in memory that could be large.** Downloads stream to
  disk in small pieces; anything gathered has a size limit, a much
  smaller one on a printer than standalone.
- **As little memory as possible, and what was used is handed back**
  (decided 29 Dec): it belongs to the printer. Python never lets go of a
  library, so pictures are drawn, converted and turned by a program of
  their own (images.py starts drawing.py) that ends with them; Pillow is
  never loaded where Pushraker runs, by a harness or plugin either.
- **Heavy jobs on a printer** (diagnostics) are refused while printing or
  when memory is short, and stop if Moonraker's memory grows past a
  budget (bootguard.py).
- **Plugin changes are refused while printing** (decided 24 Dec): on a
  printer, and on standalone while any of its printers prints. What a
  plugin touches can't be judged plugin by plugin.
- **Starting and running are protected** (bootguard.py): each start is
  counted before anything heavy is imported (start.py). If Moonraker
  goes down within 90 seconds of Pushraker starting, 3 times in a row,
  Pushraker loads paused: the printer starts as if it weren't there, and
  its page offers to turn it back on. A Moonraker that crashes later in a
  run isn't counted: that corrects itself. No SSH. Nothing
  at start may wait on the network for long.
- **An update has a way back** (25 Dec), on a printer too: the version
  before is kept until the new one has run for 3 minutes or was stopped
  on purpose. One that can't be loaded, ends Moonraker or hangs it, or
  was cut off by a power cut, is taken back without the network, by
  Moonraker's file for Pushraker (pip: putback.py; install.py: its
  LOADER), never by the new version's own code. A Pushraker error says so.
- **What's left on the printer never breaks it.** The macros are
  included by a pattern (`[include pushraker.cf?]`) that Klipper skips
  when the file is missing; removing them (the button or uninstall)
  leaves do-nothing stand-ins, so a PRINT_END that still calls them runs
  to the end. The wrappers (below, Consent and the printer) are written
  only for macros the printer has; a wrapped macro that its owner
  deletes keeps Klipper from starting, so Pushraker takes that wrapper
  out and restarts Klipper as soon as it sees Klipper's error, and the
  line above their include in printer.cfg says what to delete by hand.
- **A disk that is almost full is left alone** (decided 26 Dec;
  diskroom.py is the one place that knows the room and the limit).
  Nothing is written that can wait: history, pictures, logs, diagnostics,
  downloads, updates, macros, copies. Notifications go out from memory.
  On a printer Pushraker first deletes what is its own, the notification
  history last and oldest first, never a file of the user's. **Disk almost
  full** says it once (a fault, Max, on by default), and so does the page.
  Anything new that writes asks `diskroom.low()` or `need()` first;
  settings that can't be saved say so, and nothing is half written.
- **Errors say what happened**, on the printer as standalone (Moonraker's
  own error kind, never "Internal Server Error").
- Anything new that reads files, the network or the printer in bulk is
  tested on the smallest printer (the Creality Hi) before it ships.

## Who it's for

- The settings pages are for an **average user who doesn't read code**:
  someone who owns a printer, not someone who built its firmware.
- Plain words. No jargon a user wouldn't know ("Moonraker", "macros",
  "harness", "objects", "Klipper") unless the sentence also says what it
  does for them. Prefer what the user gets ("a picture of completed or
  canceled prints") over how it works.
- Say what something does, not what it doesn't do. Lines like "nothing
  is changed unless…" or "we don't…" read like a cover-up.
- Never invent facts in UI text (e.g. "nobody has checked it"). If you
  can't know it, don't say it.

## Words: as few as carry the meaning

- **Concise beats complete.** A 3-word label that gets the idea across
  beats a 15-word accurate one. Cut words, never information that matters.
- **No help text on the page.** Explanations go in a **?** tooltip next
  to the label, with their links (`data-from`). A label plus a field is the
  default.
  One exception (decided 30 Dec): under the time-left methods, one line
  says which was the most accurate on this printer model, where enough
  prints were measured. The default stays the printer's own screen's
  method, even if another is more accurate (porting-guide.md §4.4.1).
- **No redundancy.** Don't repeat the heading in the hint ("pushraker
  password: a password for these pages, not a printer's" → just the
  heading).
- **No sentence fragments** standing in for status ("Added: completed
  and canceled prints get a picture"). Prefer a button that says what it
  does.
- **Keep the user's terms** exactly once they're set. Never swap in a
  synonym. Examples:
  - "tool change" = the nozzle/toolhead changes; "filament change" = only
    the material changes (e.g. an MMU slot). Never conflate them.
  - Harnesses are for printers; plugins are for extra hardware (later
    software). A harness is never called a plugin, or the reverse.
  - Toolheads are numbered from 1 in anything a user sees.
  - **Destinations**: where notifications go (a push service, an email
    account, a webhook). Not "services".
  - A plugin is **installed** in (or **uninstalled** from) Pushraker,
    and **added** to (or **removed** from) a printer: never "installed
    on" a printer (decided 20 Dec). HelixScreen's own plugin is the one
    thing installed on a printer: on its screen.
- Notification text: "continuing", not "continues"; drop "is" ("Printer
  still waiting"); file names without the G-code extension.
- **Name the thing; no vague "it".** A pronoun whose antecedent isn't
  in the same sentence (a vague pronoun reference) makes the reader
  guess. "Couldn't reach Snapmaker U1", not "couldn't reach it"; "Look
  over the diagnostics file", not "look it over".
- **Drop a trailing "it" the sentence doesn't need.** "Use caution when
  sharing", not "use caution when sharing it". "It" is fine where it
  reads naturally; a tacked-on object reads awkwardly.
- **Docs: complete sentences, no colloquialisms.** Write "Use caution
  when sharing" rather than casual phrasings ("look it over", "don't
  post it"). Every step is a whole sentence a reader can act on.
- **Docs for owners: keep it simple.** Write for someone who isn't
  technical. Every step says what to do and what they'll see; nothing
  assumes knowledge only the project has ("let it keep printing until
  the filament runs out", not "cut the filament"). No homework the task
  doesn't need (no notes of times, no prepared files). Do everything in
  as few prints as possible, and say when a step applies only to some
  printers.
- **People first, then AI.** A page for owners comes first and links to
  the detail. A prompt for an AI assistant is pasted as is: it asks the
  user for what it needs (the notification-file prompt is the model),
  never a template with blanks for the user to fill.

## Languages (decided 23 and 24 Dec)

- **Every text a user sees has a key**, and its English is in the
  source file (`locales/pushraker.pot`), not in the code. Two places
  never share a key because the English is the same. (A harness or
  plugin has its English in its code too, as it may run on an older
  Pushraker; the check keeps the two the same.)
- **English is the fallback**, key by key: a text a language lacks is
  shown in English.
- **A machine translation no speaker has reviewed is flagged** in the
  language file (gettext's `fuzzy`, and "Machine translated."). Not in
  the UI.
- **The language list is first in Pushraker › General**, each language
  named in itself, and applies at once.
  It isn't shown while English is the only language in it. No
  translation but the test language is shipped until its translator
  delivers it; the test language is never in the list: its page opens
  with an argument in the address (`?klingon`).
- **Right to left is built and tested with a made-up language**, never
  with a real one's file.
- How: [translating.md](translating.md).

## Layout and look

- **One look everywhere.** Every page (the Pushraker tab, each printer's
  tabs, the login page) uses the printer settings page's styles: the same
  container width (900 px), card, tab list, buttons, fonts and modals.
  Switching tabs or pages never changes the page width.
- **Tab list:** on the left on desktop. On phones (decided 13 Dec) a
  menu button, ☰ and where you are ("Martha › General"), opens the same
  list; picking a tab closes it. Only the section holding the open tab
  has a bold heading.
- **Tab list, the same on the printer and standalone** (decided 13 Dec):
  **Pushraker** (an accordion: General, Printers, Plugins and harnesses, Do
  not disturb, Tailscale, History, About), then **Destinations** (an
  accordion: one tab each, + Add destination), then under a "Printers"
  label each printer, alphabetical, an accordion of its own tabs (General,
  Buttons/links, Stock notifications, Custom notifications). The "Printers"
  label is always there. On the printer there's one printer: **Printer**,
  with its harness, is in the place of Printers (where the firmware
  installs Pushraker it isn't shown), and there is no Tailscale. Nothing
  else differs.
- **Pushraker › General:** address, port and password (standalone only;
  labelled just Address, Port, Password), then Backup and Reset. First in
  the list; a new standalone install still opens on Printers.
- Anything that applies to all printers (plugins, destinations, backup
  and reset, port, password) lives at the top, never under a printer.
- **Backup, Restore, Reset** always assume several printers: choose the
  printers and the parts (General settings, Stock notifications, Custom
  notifications) and the destinations. Restoring onto another model is
  allowed, with a red warning.
- **Destinations:** each its own tab and settings; any number of each
  kind. Removing one waits for Save & Apply (struck out, Undo).
- **Destination types, in every list** (decided 25 Dec): the popular
  ones first (Discord, Email, Home Assistant, ntfy, Telegram; Webhook is
  under More, 26 Dec), then the rest, each alphabetical. A type's limit
  ("Text only: Bark can't be sent a picture from a printer.") is directly
  under the Type drop-down, in grey, not red (31 Dec). Rocket.Chat, Mattermost and
  Pushbullet aren't offered (decided 25 Dec), and there is no "Other" for
  any address of Apprise's (it was in 0.5.0b3 only; decided 29 Dec): a
  service somebody asks for gets a type of its own.
- **A destination not fully set up is saved as it is** (decided 20 Dec):
  all its missing and wrong fields outlined red (next rule), each printer's
  topic or recipients too, red text above the buttons
  ("Destination Email disabled, check configuration", the link opening
  its tab; on a phone, more than three become one line, "5 destinations
  disabled, check configuration", opening the first), its menu line red.
  It isn't sent to until it's fixed. Only
  what can't be stored (control characters, a name taken) refuses a
  save.
- **A form says everything that is missing or wrong in it at once**
  (decided 26 Dec), once it is saved, sent or added, never one field after
  the other: each such field is outlined in red and has its own short red text
  right under it (in a table, under the box), and the first one is
  scrolled to and has the focus. An optional field never counts. A field put
  right loses its outline and text at once; the others keep theirs. The
  same everywhere: destinations, each printer's settings, Pushraker's own,
  Add printer, the notification editor, the small windows, a plugin's
  Settings. In the code there is one way to do it (`window.Fields` in
  web/index.html); the server gives a destination's `problems` as a list
  (`problem` and `problem_field` are the first of them).
- **Status lines in the menu** (decided 15 Dec; no dots: a long name left
  no room for the chevron): a thin line on the left of the name, with the
  accordion head's rounded ends, as far from the name as a printer's (so
  a destination's is indented, where an open tab's blue line would be).
  A printer (standalone): green
  connected, yellow connected with its notifications disabled (17 Dec),
  red not connected (its tooltip says why). "<printer>: notifications are
  disabled" above Save & Apply shows only on that printer's own tabs. A destination: red, not set
  up; otherwise one stretch for each printer, in name order from the
  top: green, some notification of it goes there; amber, none does.
- **Which notifications go where** (decided 13 Dec): each notification
  has its own destinations (a drop-down of checkboxes whose button says
  **All ▾**, **None ▾** or **2 of 3 ▾**;
  with one destination, a checkbox headed by its name). A printer's
  General › Destinations and a destination's Printers are the same table
  from both ends: **All / 5 of 18 / None ▾** (Add to all, Remove from all;
  no separate "default") and the channel (ntfy topic, email recipients,
  Telegram chat, Discord user) for that printer. A destination has no
  channel of its own and no on/off box. A new custom notification starts
  with the destinations ticked for most of the stock notifications that
  are on by default for their kind (decided 25 Dec), not one kept for a
  few things. Templates pick by name:
  `{% set destinations = [...] %}`, `{% set skip = [...] %}`.
- **System notifications' channel is their own** (decided 26 Dec): while it
  is empty, it is filled in with the first one entered for a printer, as
  that is typed. Once saved, it follows no printer any more, and what the
  user entered is never overwritten. Removing a printer whose channel they
  use, when no other printer has the same: a box of its own at Save & Apply
  lists those destinations, each with its channel to change.
- **A new destination starts with the stock notifications that are on
  by default** (decided 25 Dec), on every printer (by email: the ones
  email has by default), ticked on the page as soon as its type is
  chosen, so they can be cleared before it is saved. An existing
  destination never changes. A printer with notifications enabled and
  none chosen says so in red above the buttons: "No notifications
  chosen. Choose".
- **Do not disturb** (decided 25 Dec, changed twice the same day): one list
  for the whole of Pushraker, on a tab of its own under Pushraker, right
  below Plugins and harnesses. **➕ Add new** is at the top. At most 8, each
  a line with a switch, its name (or, without one, when it applies) and
  what it does, that opens when it is pressed. Two kinds: **When I turn it
  on**, for so many hours or until it is turned off, and **On a schedule**.
  The first kind is listed first, new ones first; there is no other order
  to choose, since it would change nothing. The switch is stored at once,
  without Save & Apply, and only the switch changes whether one is on: a
  save from a page opened earlier leaves it as it is. The number of hours
  stays as set; what is left is told under the name. One that is over or
  off is grey, and stays. After a restore, the first kind is off. A
  schedule has its days of the week, All day or from
  and to (over midnight: the day it starts on). Both have the checkboxes:
  **Lower the priority by [1]** (1 to 4) and **Only faults and errors**
  (both can be ticked), and **Send nothing**, which unticks and greys the
  other two. **Dark mode** (decided 27 Dec) stands above Send nothing, which
  unticks and greys it too: Pushraker doesn't turn on the printer's light for pictures, a test's
  neither. It goes by the printers, not the destinations, is greyed and unticked while no
  printer has **Turn on light for pictures** at Yes (of several, one is enough,
  whichever printers the times are for), its **?** saying why, and alone it makes
  no moon, since it holds no notification back. It never turns a light off.
  Send nothing for every destination the printer sends to keeps the light off
  as well. While the clock isn't right after a power cut, the light stays off.
  **Applies to** has a list of destinations and one of
  printers, with **All** first in each, ticked for new times: ones added
  later are then included, and the others are ticked and greyed. Under
  Printers, **Pushraker** is its own notifications. With one printer there
  is no list of printers: **Also** has the only box, **Pushraker's own
  notifications**. A set of times whose last destination or printer was
  removed does nothing, and says so in red; it never becomes "all". A
  destination's tab only shows the times that apply to it, as a link.
  All day and From … to … the next day are one line, on a phone too, with
  a 12-hour clock as well;
  All day greys the times, it doesn't hide them. In each printer's time
  zone, by the clock. A template's priority and destinations come first,
  Do not disturb last. Stored, backed up, restored and reset with the
  destinations.
  Nothing held back is ever sent later (but one repeat of Repeat until
  dealt with, and Maintenance due, once the time is over; and Pushraker
  updates, and Software updates at the next check: 25 and 27 Dec);
  Notification history says it was held back. Send Test always goes
  through, and says when Do not disturb applies. While a time applies, a
  drawn crescent moon stands two spaces after the names of the printers and
  destinations it applies to in the menu, wraps with the name's last word
  and never lies over the arrow (its tooltip: "Do not disturb
  until 07:00"); pressing it opens the tab. It goes by what is saved.
- **An update of Pushraker** (decided 26 Dec): while one is available, an
  arrow stands left of **About** in the menu (left of the open tab's line
  too: nothing moves for it), the banner closed or not.
  Opening About then glows the button for it.
- Column headers line up whether or not they have a **?**; on phones the
  channel column's header is centred over its boxes.
- **Links to a setting** (from another tab, a message, later a setup
  wizard) go through `goToSetting(tab, target)` on the printer page: its
  tab opens, the setting scrolls into view and glows three times
  (`pulse`).
- **Guide links:** small "Guide" text next to a section's title (class
  `nt-guide`), linking to the matching guide section. Every section a
  user might not understand gets one. A tab a new user hasn't set up yet
  gets the big getting-started card until it's set up, then just the
  small link.
  A **new destination** has the big card at the top of its tab ("Bark
  configuration guide", a few words on what Bark is, Guide ›) in place of
  the small link, until it is saved with everything it needs; then the small
  link is back (decided 26 Dec). A new type needs its few words
  (`TYPE_STARTS`).
  The notification editor has it right of the notification's name, at the
  top of its window (decided 25 Dec). A link goes to the section about the
  thing it stands beside, not to the top of a page that has one. In the
  code it is always written as main's address (or as a name in the page's
  `GUIDE_AT`); `extensions.docs_address` makes it the build's branch.
  tests/test_doc_links.py checks every page and heading.
- **Tooltips:** the round **?** button, one or two short sentences.
- **Buttons:** the green save button first, a gap, then the rest
  (Save & Apply, a small gap, Discard changes; Send Test lives on each
  destination's tab, not in the bar). Same in modals:
  the action, a gap, then Cancel. **Positive actions on the left, exits
  on the right** (Cancel, Skip for now, Continue without enabling;
  decided 20 Dec).
- **Reset** lists Pushraker's parts in the tab list's order (General,
  Plugins and harnesses, Tailscale, Notification history, Log files,
  Destinations), then Printers (Remove all printers, the grid). Nothing
  ticked to start; every box always clickable; Remove all printers ticks
  every printer's cells, and unticking any cell unticks it. About's
  settings (debug logging, its size, update checks) are General's, in
  Reset and in a backup (decided 20 Dec).
- **Enable notifications off:** a printer's General tab glows it three
  times each time it opens. After Save & Apply changes a destination
  that can be sent to while no printer has notifications on:
  "Notifications disabled" (one printer: "Notifications disabled for
  <name>"), the printers ticked, **Enable now** or **Continue without
  enabling** (decided 20 Dec).
- **Every word on screen earns its place** (confirmations, consoles,
  reports): what happened or what to do, in as few words as carry it.
  "HelixScreen: reinstall on each printer's screen from Plugins and
  harnesses", not two sentences of explanation (decided 20 Dec).
- **Consoles are terse:** what happened, one line each. Nothing a window
  already said, no explanations, no versions spelled "version" ("multiACE
  1.2.3 installed").
- **The action bar** (Save & Apply, Discard changes) sticks to the bottom.
  Red warnings that apply to the whole page ("Notifications are
  disabled") sit above the buttons, not below.
- Loading: a placeholder of the final size with a spinning wheel, never
  a page that appears in pieces.
- Anything that takes more than a few seconds (a scan, gathering
  diagnostics) shows a progress bar and a percentage, never "this can
  take a minute".
- **The diagnostics file is ready** (decided 26 Dec): with About open then,
  whether it stayed open or was opened again, the download starts by itself;
  a banner says so on every tab, until it is closed or used.
- A text box and a drop-down side by side are the same height and level.
- **A password is kept exactly as it was typed** (decided 27 Dec), spaces at
  its ends too: only the server it is for knows whether they belong to it.
  "Password ends with a space" is under the field then. A token or an
  address loses them.
- **A user name and its password belong together** (decided 26 Dec): on a
  line of their own, the user name left, the password right. On a phone the
  password is directly under the user name, with nothing between them. What
  comes before a login (server, port, kind of authentication) is on the
  lines above it. A token or a password alone needs no line of its own.
  tests/test_logins_page.py checks every form that has both; a new one is
  added there.
- What's ready to press next glows three times (decided 13 Dec):
  Enable notifications every time a printer's settings open while it's
  off (they open on General then); Add printer once a found printer is
  picked.
- Many screenshots/mockups (desktop and phone) before anything is
  published; check every page as a user would, clicking through it.

## Defaults (decided 24 Dec)

- **Where a stock notification goes by default is decided for each one, for
  three groups of destinations** (decided on 26 Dec; `ROWS`, `dest_group`).
  *Push*: what shows on a phone, Home Assistant's app too; for everyday
  things at a low priority and for what must be handled now at a high one.
  *Email*: only what must not be missed and still matters hours later.
  *Webhook*, which is webhooks and MQTT: every notification, the program that
  gets it decides. A new notification goes by this too, to every destination
  of its groups, also one that its owner kept for a few things. A security
  update of Pushraker goes to every destination.
- **What is at its default stays at the default after an upgrade.** A
  setting of any kind that nobody changed (a number, a switch, a text, a
  button, a notification's priority) follows a later version's default. A
  value somebody chose never changes.
- So a file holds only what was chosen. A setting at its default is a
  comment with its value (`# driver_temp: 105`); a line that mixes both says
  which parts are the default's (`unchanged=`), and a backup says it too.
  Value for value: one that equals the default counts as the default.
- Not settings with a default, so always written: whether notifications are
  enabled at all, and the facts of an install (its name, time zone,
  addresses, ids).
- A new setting gets this by itself in `settings.py`; one kept anywhere else
  has to do it too. `tests/test_defaults_follow.py` changes the default of
  every setting there is, and fails for one that breaks the rule.
- `old_defaults.py` is what the versions that wrote everything out had as
  defaults. It never changes. A changed default is said in the release notes.
- An exported notification is the exception: its file has every setting
  written out, so that it means the same wherever it is imported.

## Saving and destroying

- **Nothing changes until Save & Apply.** (Exception, decided 20 Dec:
  Debug logging turns on or off at once, so its log can be gathered
  while a problem keeps a save from going through.) Every page with settings has
  Save & Apply and Discard changes. Adding or removing things (printers,
  plugins) is queued and shown as pending ("Added when you save") until
  saved.
- Plugins (install, add, remove) and deleting an incoming webhook wait
  for Save & Apply.
  (Exceptions: onboarding, below: answering its box is the go-ahead; and
  Install or Enable CodeMirror in the notification editor.)
- **Onboarding** (decided 20 Dec): whenever a printer is added, period
  (Add printer, either Restore, a new install on the printer), it goes
  through one routine (`window.Onboard` in web/index.html, one copy;
  the host puts it in the home page too). Its questions all come first,
  in one order: the picture macros, each plugin for hardware it has
  (install, or add one already installed), HelixScreen on its screen.
  Then the printer is added and everything said yes to is done in one
  console run, under its name. A printer that can't be looked at yet
  (off, booting): only the macros are asked; the banner offers the
  rest when its hardware shows up. On a printer: at the Printer
  screen's Save & Apply; with no Printer screen (paxx's firmware), right
  after the no-warranty notice.
- **Plugins are never downloaded unasked**, even official ones that match
  the printer's hardware: they're suggested above the buttons instead.
  Only the harness for the printer the user chose downloads by itself.
- Exceptions, decided 11 Dec: **adding an incoming webhook** and **adding
  macros** happen at once; **removing macros** happens at once after the
  countdown modal.
- **Restore and Reset** (Pushraker › Backup & Reset, decided 12 Dec)
  happen at once after their countdown, for every printer chosen.
- **Restore before the first printer** (standalone, decided 20 Dec):
  Pushraker › General has Restore… while no printer is added. One
  restore window, the same as a printer page's (one copy), every
  printer at Create new printer; Restore adds them and restores the rest
  in the console, nothing asked twice (changed 20 Dec: it was two
  windows). Restore runs in the console on every page.
- While something waits: what's added is marked "Added when you save";
  what's removed stays in place, **struck out**, marked "Removed when you
  save", with a **blue Undo** button. Nothing looks gone before it is.
- With anything unsaved, red **Unsaved changes** text sits above the
  buttons, like "Notifications are disabled".
- Save & Apply runs in one console window. For settings it says what is wrong,
  and "Settings saved and applied." once for each printer, nothing else (decided
  31 Dec): what is good to know about one destination (whose chat was found, a
  type's limit) is on that destination's own tab, the former until a restart. Things that are added or
  removed (printers, plugins) have a line each.
- **One Save & Apply for everything** (decided 12 Dec): on standalone,
  the Pushraker tabs (printers, plugins, port, password) are on every
  printer's page, and another printer opens without leaving the page.
  Every printer's unsaved changes are kept (just "Unsaved changes", no
  names); Save & Apply saves them all, each line of the
  report naming its printer; Discard changes discards them all.
- **Anything destructive** (remove, delete, reset, discard, leaving with
  unsaved changes, overwriting on import):
  - a modal (never the browser's `confirm()`/`alert()`/"Leave site?"
    prompt for anything inside Pushraker),
  - ⚠️ in the title,
  - a red button that only works after a **3-second countdown**
    ("Remove (3)"), and a green **Keep editing**/**Keep** button that has
    the focus.
- **Turning off a security check counts as destructive** (decided 29 Dec):
  email's **Don't check the server's certificate** asks with that modal as
  soon as it is ticked ("Don't Check (3)", green **Keep Checking**), not at
  Save & Apply. Unticking it asks nothing. An SMS destination's is the same.
  While it is ticked, "⚠️ Warning: may compromise security" stands beside it
  in bold red (31 Dec).
- Exception: **Replace macros** is a plain dialog, green Replace macros,
  grey Keep, no countdown.
- **Destructive changes that wait for Save & Apply are confirmed there,
  never when queued** (decided 21 Dec): Remove or Delete just queues it.
  Save & Apply then shows **one box**, "⚠️ Save these changes?": each
  kind (printers removed, plugins uninstalled, a plugin taken off some
  printers, Pushraker taken off HelixScreen, destinations removed,
  incoming webhooks deleted) under its own heading, names
  comma-separated, a short line on what goes with it (an uninstalled
  plugin: its settings, tokens and links); then "This cannot be
  undone."; red **Save & Apply** behind the countdown and **Go back**,
  which saves nothing. Anything that happens as soon as it's clicked
  (Remove macros) keeps its own box.
- **Every modal scrolls**, never the page behind it, down to an iPhone
  SE's screen.
- **A field that can't be saved blocks the save** (decided 24 Dec; all of
  them at once since 26 Dec): on whichever tabs such fields are, nothing is
  saved, all of them are outlined in red with their texts, and the tab of
  the first opens with that field in view. A value is never replaced by its
  default unasked.
  A field's text is right under the field. In a table of printers or
  destinations the boxes are only outlined, and the text is under the whole
  table with the names of the rows it is about (decided 26 Dec).
- **The notification editor** (decided 24 Dec): **Close**, not Cancel;
  with changes it asks "Discard all changes to this notification?" (the
  destructive box above). **Export** downloads at once. Order: contents,
  preview, image, Topic beside Priority, Status card beside At most one
  every, with one even gap between them. Save, Test, Close, Reset and Export
  sit together on one line down to an iPhone SE; Test is blue, between Save
  and Close with a bit more room on either side. On a phone the objects
  (and if / elif / else / for each / set) open in a pop-up from
  **Objects** on the Contents line. The links above the boxes (Objects,
  Install CodeMirror, Preview conditions) all look the same: no buttons
  there.
- **CodeMirror is a plugin** (decided 25 Dec), managed in the list of
  plugins like any other. The editor has one link for it, and only while
  there is something to do: **Install CodeMirror** (a small window: what it
  is, its size, its licence, Install, Cancel) or, turned off, **Enable
  CodeMirror**. Either works at once, with the editor open and what is
  typed kept. Wherever it is described, it says that it is a stripped-down
  version of CodeMirror, made for Pushraker.
- **Set preview conditions and Test** (decided 25 Dec): **Preview
  conditions**, on the Preview's line, opens a window right beside that
  link (on a phone, over the lower half) with every value the notification
  uses, and only those; one that is the same every time (the printer's
  name, its addresses, Pushraker's settings) isn't listed. The preview
  follows what is set there, and the line above it says how many are set.
  On a computer the window never covers the preview; on a phone the end of a
  long one is behind it. **Reset** is the way back; there is
  no Undo. What is set is **saved with that notification**, and goes with
  it into an export and a backup, but never reaches the printer or a real
  notification, and never makes a stock notification count as changed.
  **Test** sends what the preview shows, at one press, to the
  notification's own destinations, as it is in the editor; no window, no
  countdown, nothing to choose, and no "test" in its text.
- **Every value has an explanation** (decided 25 Dec; value_texts.py), the
  same in Objects, in Set preview conditions and in docs/values.md: what
  it is, in one plain sentence; then when it is empty, one cause to a
  sentence, never two joined so that they can be read two ways; an example
  where its form isn't obvious. What is left says "remaining". A time zone
  is mentioned only with what the reader would do about it. Good:
  "Estimated time of the next planned pause. Empty when no more pauses are
  planned." A new value without one fails tests/test_value_texts.py.
- **What a button says appears where the button is** (decided 25 Dec),
  never on a tab the user doesn't see. A notification can be imported
  with unsaved changes on the page; restoring a backup needs them saved
  or discarded.
- **Progress is for longer prints** (decided 31 Dec): **Prints over [30]
  minutes**, with its **?**, stands above the percentages. 0: for every
  print. It goes by the slicer's print time, so that all of a print's
  percentages are sent or none; a print that takes longer than the slicer
  said counts from the moment it is over the number.
- **Progress as one message that updates itself is out** (decided 25 Dec):
  what is updated has scrolled away by then, in every app. The code stays
  (settings.ONE_MESSAGE), nothing shows it.
- **Load example** (decided 25 Dec): a drop-down to the right of Import,
  a little apart from it, at the right edge on a phone: ready-made ones (examples.py) that open the editor
  unsaved, as + Add does. They are there to teach too: short conditions,
  a comment first that says what to change. **Only those for
  the printer at hand** (decided 26 Dec): one for a chamber sensor or a
  plugin isn't shown without it, not even greyed out. Its name says exactly
  what is sent and when. Each is proved by a print that
  sends it and one that doesn't (tests/test_examples.py).
- **Maintenance due comes between prints** (decided by the owner, 25
  Dec): at least 10 minutes after a print ended, whether it completed,
  failed or was cancelled. Another print within those 10 minutes: it waits
  for the next gap of 10 minutes. Due when the printer has been without a
  print for that long: at once. It goes by when the last print really
  ended, so a restart of Pushraker neither sends it during a print nor
  starts the 10 minutes again; while it isn't known whether a print runs,
  it waits. The same on every kind of printer.
  **Repeat** (asked for on 25 Dec), under the notification: never
  (the default), or every so many days, until done or so many times. At the
  time of day of the first one, by the same rule between prints; a missed one
  is sent once, never several; several due jobs in one notification.
- **A notification's own buttons** (decided 24 Dec): directly under the
  preview's black box, one line: **Buttons** and its **?** at the left
  (Image's text size) and one drawn arrow over the middle drop-down;
  then three drop-downs, each exactly under its button inside the box.
  No numbers. The preview shows the buttons the notification will have,
  each opening its address in a new tab. Default: as Buttons/links has
  that button; on an error the third is the maker's error page, neither
  red nor locked; on Maintenance due the second is the maker's page about
  maintenance (from the harness) and the third the list of reminders
  (decided 25 Dec). On a notification about a running print the third is
  **Mute this print**, in place of Spoolman (decided 26 Dec), and on a
  repeated Print paused **Stop reminding**: that ends the repeats, and the
  rest of the print is still told. On what is about the amount of filament
  (not enough, running low, a backup spool, a spool that ran out) it stays
  **Spoolman** when the printer has one (decided 26 Dec). Everywhere else, and where the page
  can't be reached or nothing prints any more, it is Spoolman as before:
  never a button that does nothing. **A template wins over the editor**
  (`{% set button3 = "mmu" %}`), as it does for the priority.
- Removing a printer (its box at Save & Apply): offer to download a backup of its settings;
  say plainly what goes with it (its settings, and its harness when no
  other printer uses it).
- **Add macros / Remove macros** is on a printer's General tab wherever
  the macros can be removed, on the printer and standalone (decided 20
  Dec: not under Pushraker › Printer). Where they're
  part of the firmware (the U1's extended firmware) there's no section.
  Add and Replace say "Printer may restart." first (decided 21 Dec):
  adding them restarts Klipper when it isn't busy.
- **No orphans** (decided 13 Dec): removing a printer also takes off
  what Pushraker added to it (macros, Mainsail link, HelixScreen plugin).
  Reset covers everything: an Everything box, every printer's parts,
  destinations, plugins, and "Remove macros" indented under a printer
  that has Pushraker's.
- Mid-print saves that can't take effect now are refused, not saved for
  later.

## Consent and the printer

- **Nothing changes on a printer without the user's express, informed
  consent.** Say what will change (in plain words, with a Learn more link
  to the exact files and lines) and let them say no ("Skip for now").
  Changes can be undone the same way (Add macros / Remove macros).
- **Macros added: Klipper restarts** so they take effect, unless the
  printer is printing or paused (decided 20 Dec). The question says
  "Printer may restart."
- Pushraker never edits the user's own macros, and never retracts
  filament the slicer didn't ask for.
- **Nothing is left for the user to do by hand after Add macros**
  (decided 25 Dec). Pushraker runs before the printer's own PRINT_END,
  END_PRINT and CANCEL_PRINT through wrappers in a file of its own
  (`pushraker_wrap.conf`: a section of the same name in other case, with
  `rename_existing`), never by editing them. The window before Add or
  Replace names the macros concerned. The page tells the user to add a
  line only where Pushraker can't: a printer with no print-end macro,
  whose slicer parks in its end G-code; it says that this is why.
- On a printer, Pushraker and anything it starts run at the lowest CPU
  and disk priority: it must never be why a print fails.
- Diagnostic scripts say what they gather, what they redact and what they
  change, and ask before any change.

## Architecture (standalone and on the printer)

- The same code runs on the printer and off it (Docker, an SBC, any
  computer). Anything that assumes "this machine is the printer" is a bug
  off the printer: addresses (the page's own address is the machine
  Pushraker runs on, not the printer's), cameras, files, uptime.
- Standalone holds any mix of printers, several of the same model too.
  Each printer has its own settings.
- **Harnesses** (one per printer type) are never added on their own: a
  harness comes with the printer that needs it, and goes when the last
  printer using it is removed (after telling the user).
- **Model support lives in a harness, never in a connector** (decided 21
  Dec). A connector talks to a kind of printer in general (Moonraker,
  Bambu Lab's local API, Marlin); its fallback printer is only the bare minimum
  for a printer that has no harness. What's specific to models (their
  names, nozzles, chamber sensor, camera) goes in a harness for those
  models, even when only one printer has been seen.
- **What Pushraker sends to a printer is written down** (decided 27 Dec):
  every connector that talks to a printer, or to its server, in another way
  than through Moonraker has a `NOTICE.md` with a section **Requests sent**,
  which lists all of them and says when each is sent. A change that sends
  something new adds it there. tests/test_docs.py checks for the section.
- **The light for pictures is the one the harness defines, with the way to
  set it, never one found by its name** (decided 26 Dec). A name can lie:
  the Creality Hi has a pin called LED that isn't its light. A harness
  defines a light only on evidence, named in a comment; a printer without
  one doesn't show **Turn on light for pictures**. It is marked
  experimental in the docs and the release notes until it was seen
  working on a real printer of that kind.
- **The HelixScreen plugin's part on the printer follows the plugin
  once it's there** (decided 21 Dec): installing the plugin doesn't put
  it on any printer; the user adds it to each printer in the plugin's
  Settings. From then on, updating the plugin (or choosing another
  version) updates each printer's copy (versioned), and uninstalling
  the plugin removes it from each printer. Removing it from one printer
  only is in the plugin's Settings.
- **Plugins** (extra hardware) are global: listed and managed under
  Pushraker. Never downloaded unasked: suggested, then installed by the
  user. Every plugin is always listed and can always be installed
  (decided 13 Dec): one whose hardware isn't seen gets "Not detected"
  under its button, nothing more. Installing or removing one takes
  effect at once, without restarting Klipper. A plugin's tag is
  **Installed**, never "In use".
- **Enable plugin** (decided 25 Dec): a switch at the top of every plugin's
  Settings, on by default; not HelixScreen's, which only installs
  something. Off, the plugin isn't loaded or run anywhere, and is as if it
  weren't installed; nothing it had is lost; the list says **Disabled** in
  grey in place of its dot. Saved with Save & Apply, refused during a
  print, in a backup.
- **A plugin's own notifications** (decided 25 Dec) are on the Custom
  notifications tab, below the user's own: **Created by plugins**, then the
  plugin's name, then its rows (`settings.PLUGIN_ROWS`). Gone while it is
  off or uninstalled, but **what the user changed in them is never deleted
  with the plugin**: it is somebody's work. Save & Apply's box has a
  tick box that names them, **never ticked by itself**: only ticked are they
  deleted. Kept, they are back when the plugin is installed again. A stock notification that a plugin
  only feeds (a dryer's, an MMU's) stays where it is.
- **A plugin with a server of its own (Obico) connects in its Settings, in
  one round** (decided 25 Dec): address and token once for all printers,
  **Connect** at once with its result beside it (then **Reconnect**), then
  **Associate printers**, each **Not in Obico** until somebody chooses.
  Never guessed by name. **Same computer as Pushraker** (standalone) shows
  the address that is really used, never "localhost". The dot is green
  when it is connected.
- **Every plugin words its device's errors for people** (decided 18
  Dec). Making a plugin includes gathering every error the device or its
  software can report (its code, its docs, real logs). Where the device
  already writes them for people, use its words (tidied: no diagrams,
  markup or prefixes). Where it doesn't, take the wording from its docs;
  where the docs have none, write it: what happened, where (unit and
  slot in the device's own words), and what to do. Unknown errors still
  come through, in the device's own text. One error is one notification,
  even when the printer also shows it as a fault.
- What only one firmware has (Zmod's, Kiln OS's and the FLSUN T1's
  power-loss records) belongs in that printer's harness, not in a plugin.
- **Third-party plugins** (from a repository) are added under
  Pushraker › Plugins and harnesses, at the user's own risk ("Only add plugins you
  trust."), and then appear in the plugin list marked "Third party", with
  Remove.
- Nothing the user doesn't need is downloaded or installed (printers can
  be short on space): no harness or plugin files in the package
  (the Moonraker connector is in it: every Klipper printer needs it), extra
  libraries only with the harness that needs them.

## Docs

- Nothing about the project's own process in public docs: no branch
  names, plans, dated decisions or who decided what (this file excepted).
- A setting only standalone has says so in brackets: "(standalone only)".
- The term is "self-hosted", not "host it yourself". A printer is
  "tested" whoever tested it.
- Every printer with a harness has one page, `docs/printers/<printer>.md`:
  Install, What works, What doesn't, Good to know. The steps that are the
  same on every Klipper printer are on `docs/install-klipper.md`, with a
  part for each printer; a printer's page only has what is done on that
  printer. `docs/installation.md` lists the printers' pages. The Beginner's
  guide opens with Setup.
- **One subject, one place** (decided 26 Dec). Never two pages or sections
  about the same thing under two names ("Adding printers" and "Adding your
  printers"). The second place gets a link.
- **An index a person can use** (decided 26 Dec): a page longer than about
  two screens has one right after its first sentences, as a bulleted list
  with a line for each group and its sections beside or under it. Never one
  line with twenty links, and never an important link nine paragraphs down.
- **Comparisons are easy to find** (decided 26 Dec): Compare printers is
  linked near the top of the README; the comparison of destinations is at
  the top of the destinations page, above everything else. Printers,
  services and models are in alphabetical order everywhere. A
  comparison covers features (pictures, buttons, custom notifications…), not
  only notifications.
- **What concerns one service goes in that service's section,** not in a
  general list at the end of the page (decided 26 Dec).
- Every doc under docs/ but this one starts with a breadcrumb line above
  its title: `[Pushraker](../README.md) › [Guide](guide.md) › Page`,
  following the guide's tree (a printer's page sits under Installation).
  A new page gets one; the generated values pages get theirs from
  tests/gen_values.py.
- Human docs (README, guide): short, scannable, screenshots spread through
  them (never several in a row; the README has 2–3, the template editor
  one high up). Captions of a few words.
- Docs for AI agents (the porting guide, this file): complete and
  explicit.

### Writing docs for people (decided 21 Dec)

The model is docs/plugins.md. A doc is read by someone who doesn't know
the project, often arriving at one section from a link. Every sentence
must make sense to them on its own.

- **Open with what the page is about** and what the reader can do with
  it. Define the page's own terms (harness, plugin) before using them.
- **Say what a thing is before what it does.** Every product, device,
  program or protocol named for the first time gets a few words saying
  what it is: "The Anycubic ACE is Anycubic's multi-spool unit: it feeds
  filament from several spools to a printer." Then what Pushraker does
  with it. Acronyms are spelled out and explained once: "RTSP (Real Time
  Streaming Protocol, the standard way security cameras and many printer
  cameras send live video)".
- **A sentence says what it's about, what happens, and when or
  where.** Good: "A plugin or harness can be updated without updating
  Pushraker." "The Pushraker updates notification tells you once about
  each new update." Bad: a subject-less fragment ("Update available
  1.2.0 beside a plugin"), or a colon joining two thoughts without
  saying how they relate ("…on the printer: Snapmaker U1 has 1.4.6").
- **No "here", "there", "now" or "this"** pointing at something the
  reader can't see. Name the place: the section, the page, the button.
  "Check for updates, at the top, looks now" fails on every word.
- **Buttons and settings by their names, in bold, as actions:** "Press
  **Update**, then **Save & Apply**." Never a button name standing alone
  as if it were a sentence.
- **Instructions say whether they're needed, what they accomplish and
  why.** Not "Bambu Lab printers: turn on LAN Mode Liveview", but "On a
  Bambu Lab printer, LAN Mode Liveview must be on: Bambu Lab printers
  only send their camera's stream to other programs when it's on. With
  it off, notifications come without a picture." Then where the setting
  is.
- **No unexplained examples.** A number or name used as an example says
  so ("for example"); never drop a version number or a printer name into
  a sentence without saying why it's there.
- **Software doesn't think, learn or speak.** (One exception, decided 26
  Dec: "Pushraker learns from your prints", about preparation times.) No
  "teaches Pushraker", no "an update says so": say what the program or the page shows ("the
  listing says which version").
- **Don't tell the reader what the screen already shows** (the download
  size is shown; it needn't be described) or what any reader would
  assume (a plugin offered for a printer is added to that printer).
- **No lists of bare links.** The index near the top of a page is fine
  (see Docs above); a row of links with no context is not.
- **Name things fully:** "a newer version of Pushraker", not "a newer
  Pushraker".
- **Prefer the short, direct phrasing:** "You can also press **Check
  for updates**" over "To check at any time, press **Check for
  updates**".
- **Nothing untrue by omission.** "Updating a plugin never changes
  anything on a printer" is false when one plugin does: "For most
  plugins, updating changes nothing on the printer itself. The exception
  is the HelixScreen plugin…"
- Release notes come from commit messages: write descriptive ones.
- **Release notes are for somebody who was never part of the conversation**
  (decided 28 Dec). Short, complete sentences. Each line says what the thing
  is and what it does for the reader; a name the reader may not know (Obico,
  MQTT) is explained in a few words. No "by itself", "taken back" or other
  shorthand of ours. Coolest first: new printers, then new destinations. A
  fix is under Fixes, not Features. Compare with the last release's code and
  docs, so that nothing new is left out.

## Process

- **Contributors' pull requests: merge, then modify** (decided 13 Dec).
  Merge their commits as they are, conflicts and all, then fix and adapt
  in our own commits on top. GitHub then shows the PR merged under their
  name. Never re-create their work in our own commits, close their PR, or
  hand them homework on a branch that is changing fast.

- Run the full test suite before any merge.
- Show merge conflicts and their resolution before merging.
- Test builds before releases; the owner checks them on a real printer.
- **A security problem in the released version is fixed there at once**
  (decided 27 Dec), also while a beta is being made: the fix goes to main
  for a small release of its own, never only into the beta.
- **Security and stability fixes are tried on the real thing** (decided 27
  Dec): whatever concerns security, or could keep a print from finishing or
  a printer from starting. What runs on a printer: on a real printer. What
  only runs standalone: on a real standalone install. Tests alone don't
  settle it.
- A question from the owner is not an instruction to change something.
- **Versions are conservative** (decided 17 Dec), for Pushraker,
  connectors, harnesses and plugins: numbers never run out, so a small,
  iterative change raises the last part (1.1.1 → 1.1.2); a significant
  change raises the middle (1.1 → 1.2); a very major change or a total
  or near-total rewrite raises the first (1 → 2). Every change raises
  something.
- **Plugin updates without a new Pushraker** (decided 17 Dec): the list
  of plugins and their checksums ships with Pushraker; Check for updates
  (and the daily check) reads the newest list from the repository. An
  update is taken only when the user presses Update, and only if its
  `requires_pushraker` (the oldest Pushraker it works with, in
  plugin.json) is met. Updating a plugin changes nothing on a printer,
  except the HelixScreen plugin's copy on each printer it was added to,
  which is updated with it (see Architecture). One notification for each
  update, for Pushraker and for plugins (one more when a Pushraker update
  told already turns out to be a security update; 26 Dec).
- **Updating Pushraker updates everything** (24 Dec): every installed
  harness and plugin, those shared by every printer (FFmpeg) too, and the
  macros on the connected printers. What couldn't be brought up yet keeps
  working in the version that's there, and is tried again: an older
  version is never a reason to refuse one. Refused is only a copy whose
  files changed since it was installed.
  Macros: at the first look at each printer after Pushraker starts, with
  **Keep macros up to date** on (each printer's, on by default); never
  under a print (tried again an hour later); Klipper is restarted for them
  only when nothing is lost by it (no heater on, nothing running, nothing
  printed since it started, no unsaved calibration; homed axes don't
  count, decided 28 Dec), else they wait for its next start. Whether a
  print was printed since Klipper started is read from the job history;
  on a Klipper **without the history component**, Pushraker instead waits
  for the heated bed to go cool (decided 28 Dec): after the macros are
  written, it watches the bed and restarts once the bed has held within
  5 degrees over 10 minutes (a print's end G-code is long done by then);
  a printer with no heated bed restarts as soon as it is idle. The
  wrapper sync keeps the no-history case conservative (it waits for the
  next start), and the FLSUN plugin's one-shot sync does the same. The
  old ones come back if Klipper can't start with them; never ones their owner
  edited (`macros.KNOWN`), and not where the firmware brings them. The
  wrappers follow the printer's own macros each time Klipper is ready,
  under the same setting; a wrapper Klipper can't start with is taken out
  whatever the setting. Said by
  Pushraker updates; what is left to the user is said by it once for each
  version, and by the same banner as plugin updates.
- **Another version** (decided 17 Dec): `extensions-history.json` (kept by
  tools/catalog.py, added to and never rewritten) lists every version of
  every harness and plugin with the commit its files are at and the
  Pushraker it was released with. Settings › Install another version installs
  one from its commit, checked against the history's checksums, and holds
  it until Back to the newest. Someone else's version comes through
  Third-party; with an official id it replaces ours only after the user
  is asked, is marked Custom and never updated. Never a connector.
