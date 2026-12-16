# Review of 0.5 (branch `review-0.5`)

Everything here is on `review-0.5`, made from `architecture`. Nothing was
merged, and `architecture` and `main` weren't touched. Section 5 has one thing
to do after merging.

## 1. Bugs fixed

Each has a test that failed before the fix, except the two page fixes (see
there).

Rule one

- `d6b6533` Boot guard: Pushraker failing to load (a bad setting, a missing connector) was counted as Moonraker crashing, and paused Pushraker after three.
- `53a53f6` Boot guard: a crash dated ahead of the clock (the clock set back) counted as "within a day" for ever.
- `c5a185a` Diagnostics: a search through a large log, or scrubbing a file that is one long line, held Moonraker's loop for 170 ms at a time (now about 10 ms).
- `e9d8faf` Diagnostics: a compressed log was unpacked whole into memory; now up to the size limit.
- `397f454` A download refused for its size kept transferring in the background (187 MB in the test); it now stops.
- `3185c6e` Diagnostics on a printer: two downloads could run at once, and one kept going when a print job started. One at a time now, and stopped when a print job starts.
- `be0402d` A picture of too many pixels (a small file that opens to hundreds of MB) is refused before it's opened.
- `d52b677` Print start: a large G-code file was read whole to look for M73 (158 MB: 0.6 s stall, +200 MB). Read in pieces now.
- `f3b0ea3` Install and uninstall: one byte that isn't UTF-8 in `printer.cfg` or `moonraker.conf` made the installer write the file back with only its own section. A section header with a comment after it (`[authorization]  # x`) wasn't seen as a header, so the wrong section could be removed or `[pushraker]` added twice.
- `a0d78ea` FLSUN T1 plugin: `sync.sh` and `uninstall.sh` restarted Klipper when it didn't answer (Moonraker just restarted), which can be mid-print.
- `f7e9d2f` Endpoints: any unexpected exception now reaches the page as Moonraker's own kind of error with its text, not "Internal Server Error".
- `cee810a` No false **Power loss** notification when Moonraker restarts during a print job within ten minutes of a boot (Zmod's record is there during every print job).

Security

- `3bdf894` Standalone: a page on another site could post to Pushraker through a hidden frame (`Origin: null` was accepted). The same commit fixes the login limit: many tries sent at once all got through before any was counted.
- `2a34adc` Standalone: an incoming webhook's key was written to the log with every request.
- `93745bb` Standalone: Apprise's debug lines (a Telegram bot token, a Discord webhook's address) went into `pushraker.log`, which Download diagnostics packs.
- `fbabe1e` Templates: the size and time limits could be got around (`~` and `+`, `%*d`, `pct` decimals, long filter chains, a format string of colons: 9 to 16 s on the loop's thread before, under 0.4 s now).
- `94a260c` Third-party harnesses and plugins: a limit of 5000 files (thousands of empty ones passed the 20 MB limit); all or none installed (one refused used to leave the ones before it installed); a .zip made on a Mac (`__MACOSX`) is accepted.

Diagnostics anonymization

- `4bdfec2` Got through before: IPv6 ending in an IPv4 address, a Telegram address with `bot<token>`, an ntfy.sh topic, a Pushover user key in an address, single-quoted Python dicts, Wi-Fi names (`ssid`), user names with a space.
- `07e3c06`, `ee39673` A Discord webhook in a log's request line (no host).

Everywhere else

- `2b005bd` Settings: a `pushraker.conf` with a byte-order mark, a byte that isn't UTF-8 or a line before `[pushraker]` loaded as a new install, and the next Save & Apply wrote the defaults over the real settings. A stored template over the size limit stopped the settings loading at all.
- `935f98f` Discord status card: with two Discord destinations, only the first got one.
- `182f8c5` Print complete and Print cancelled ignored the notification's own camera.
- `4f1a797` Time left (blend): an error at exactly 30 % with no slicer estimate.
- `416070f` A notification with `send = false`, or over its limit, was counted as sent, and its picture's temporary folder was left behind.
- `84a9ce4` Page: **Loaded** showed ticked (and was saved) when only **Unloaded** was chosen. Checked in a browser; the repository has no tests for the pages' JavaScript.
- `5a8d2e7` Page: **Discard** didn't discard Send to ticks, priorities or an editor's Reset; a later Save & Apply saved them. Checked in a browser, no test (as above).

Also: `harnesses/moonraker/harness.json` 1.6.0 → 1.6.1, and the catalogue is
regenerated for `review-0.5` (`6e1766d`).

## 2. For the owner's decision

Bugs found and not fixed (no time, or the fix is a choice):

- Reset **Stock notifications** / **Everything** leaves edited templates; Restore keeps templates edited since the backup (`settings.py` `reset()`, `component.py` restore). Suggest: reset every template key.
- Klipper ready again during a print job (FIRMWARE_RESTART of an MCU, a reconnect) runs `_start_job` again: the job number, layer-1 time and pause count reset, time left jumps. Suggest: skip when the same file is already tracked.
- A print job that ends while standalone has lost the printer: no Print complete or Print error afterwards. Suggest: compare on reconnect.
- Standalone: `notify_klippy_ready` is always taken as a restart, so a Moonraker restart reads as "Klipper restarted".
- Standalone: the first print of a file is scanned before its download finishes: no pauses, M73 or by-object data for that print.
- Remove macros, then Add macros before Klipper restarts (standalone): says the firmware has its own macros and refuses. A test expects this; firmware macros and not-yet-dropped ones can't be told apart. Suggest: remember that Pushraker removed them.
- Page: importing a stock notification file drops the destinations' "has a token" marks, so the page asks for the access token again (`index.html` import, `merged.destinations`).
- Page: standalone, an unsaved Address or Harness is lost on switching printer; a failed job's row loses later edits; a host 401 reads "Moonraker needs an API key"; a removed, unsaved destination's id is reused with its ticks; a failed value-tree load is kept as empty; several fetch errors are swallowed (the job poll runs for ever on a 401).
- Old-shape settings: a hand-edited row `off` with `to=` is ignored; a request or backup with `{"enabled": false}` and no `to` is ignored (upgrades, CONTRIBUTING.md).
- A stored `time_left` the harness doesn't know raises at start.
- `debug=false` as text (a hand-made request) turns debug logging on.
- `close()`: on a printer the shim's listener isn't forgotten and the connection-lost timer isn't cancelled; a dryer's "lost" timer survives a re-ready; `_ext_retrying` can stay set so retries stop.
- Bambu scan: a `Location` that isn't an IP fails the scan; any device answering 401 counts as a printer.
- Bambu diagnostics: the G-code excerpt is read on the event loop (standalone).
- Bespok3d print hooks: a `PRINT_END` that calls `_PRINT_END_NTFY` directly is hooked a second time.
- `install.py` rollback: a failed uninstall isn't taken out by hand.

Choices

- Start-up: `load_component` waits up to 20 s for a connector's download; `_on_klippy_ready` waits on extensions (15 s a file with no network) and on the macros' G-code before subscribing. Suggest: never wait at load; download after.
- Boot guard: three power-ons under 5 minutes each pause Pushraker (a power cut counts as an unfinished start). "Within a day" uses the clock, so a printer with no clock sees every boot as the same day.
- The scrubber keeps a host name with no dot in an address (`http://paulas-voron/`, kept for nginx upstream names) unless it is the machine's own; host names outside addresses (SMTP host, `Host:`) and the zip's README (printer name) are kept. Suggest: remove dotless hosts too, except a short known list (`localhost`, upstream names from the same file).
- Backups and the settings in diagnostics keep topics, chat ids, e-mail addresses and the UI link (removed by name in diagnostics only).
- Standalone: no password by default; changing the password doesn't ask for the current one; logging out doesn't end other sessions; scan and Add a printer probe any address (and an address change sends the API key there); the agent relay opens every `/server/pushraker/*` endpoint to anyone who can reach a printer's Moonraker, past standalone's password.
- Incoming webhook: no rate limit; title and message are rendered as templates.
- Camera addresses are logged whole (a token in the query).
- Update by pip restarts Moonraker in-process, so the old code stays loaded; the installer script from GitHub runs with no checksum.
- On Moonraker's loop, small but not free: Save & Apply builds every Apprise object (0.3 s on a desktop; validation up to 1.2 s), queue files and thumbnails are read at print start, a 5 MB preview image is decoded, the settings file is written (no fsync).
- Third-party install runs in a plain thread (not nice 19) and isn't refused while printing. The Printer change endpoint isn't either.
- `[include pushraker.cf[g]]` on a Python 2 Klipper is read as another name and never included, silently. The macros' `RESPOND` needs `[respond]`. Zmod and Kiln use a plain include and a linked extras module, which could stop Klipper after a firmware update removes them.
- Bambu: a 3MF's G-code is held whole in memory per job; faults during an MQTT drop are never reported.
- A third-party manifest's `url` is used as a link whatever its scheme.
- Pages: destination Remove and CodeMirror Remove have no countdown; the editor's Reset/Delete/Rename count 3 s, not 5; restore/import titles lack ⚠️; leaving the page uses the browser's own "Leave site?".
- The HelixScreen plugin turns destinations on and off; design.md says a destination has no on/off box.
- Preferences only: `_send_parts` ignores `send = false` and limits; Print complete takes its place in the queue after the picture (can be overtaken); Discord text is cut before escaping; a low spool is re-notified at each job start; every `heater_generic` counts as a chamber heater.

## 3. Rule one: what was checked

Checked, and fine or fixed above:

- Load: `load_component`, `component_init`, Paused mode (loads nothing: only the page that says so and its resume endpoint, no listeners), the boot guard's file and boot-id logic (a crash is told from a power cut by the boot id; daily power-offs, Moonraker restarts and updates don't pause).
- `_on_klippy_ready`: detection, extensions, subscriptions, webcams and web pages (in the pool), power-loss checks (2 s polls, at most 60 s).
- Print start and end: `_start_job`, `_scan_m73` (now in pieces), `_scan_pauses` (streamed), `_sliced_at` (16 KB), by-object and slicer settings (256 KB tail, in the pool), snapshots (thread, 5 MB, 10 s), pictures (threads, pixel limit), thumbnails (cache of 30).
- While printing: status handlers are dictionary look-ups; watches end with the job; every deque, cache and log is capped; tasks go through `_spawn` and are cancelled at close; the settings file is watched by one `stat` every 20 s.
- Diagnostics: entry guards (not while printing, one at a time, stops when a print job starts), every file through the scrubber in `lowprio` threads in 64 KB steps, size limits (smaller on a printer), streamed download.
- Templates: rendered in a `lowprio` thread with size and time limits.
- Self-update, pip and installs: threads at nice 19, argument lists (no shell), checksums before any file is used, `.part` then replace.
- Macros: `pushraker.cfg` only lifts when homed and under the ceiling, saves and restores state, and its wrappers always run the user's original; the include is a pattern and is written before `SAVE_CONFIG`'s block; removal leaves the stand-ins.
- Installer: refused while printing, config files backed up, written by temp file and replace.
- Standalone's shim (not on a printer): reconnect back-off, streamed downloads.

Can't be verified without a printer (to test on the Creality Hi):

- Download diagnostics during idle with a large `klippy.log` and `moonraker.log`: CPU, memory peak (text with emoji takes 4 bytes a character), Klipper's MCU staying up. Then start a print job during a download: the download stops.
- Whether nice-19 threads still hold up Moonraker's loop on the Hi's ARM cores (the GIL): the 64 KB steps were measured on x86 only.
- Print start with a file of 100 MB or more: no stall (M73 scan, thumbnails, queue files on the Hi's storage).
- Save & Apply with many destinations: how long Moonraker's loop is held.
- Start-up with no network: Moonraker's start isn't delayed past the 20 s wait; import time of Pushraker and Apprise.
- That the Hi's Moonraker calls `component_init` and `close` on restart and on SIGTERM, and what the boot guard records then; three quick power-ons in a row.
- The macros during a long G-code command; `PRINT_END` and `CANCEL_PRINT` with Pushraker removed and Klipper not yet restarted.
- Zmod, Kiln and FLSUN: their recovery records during a normal print job (the false power loss fix), the FLSUN plugin's update during a print job, and their Klipper includes after a firmware update.
- U1: `pl_env_valid` after a boot. Bambu Lab: message order after a reconnect. Each destination's formatting on the live service.

## 4. Docs issues (not fixed)

All relative links, anchors and screenshots resolve; the generated values pages are linked correctly.

**docs/guide.md**
- :15-17 — step 4 says choose "Push and/or Email"; the page has no such columns (a "Send to" column: **Destinations ▾**, or one checkbox under the destination's name) — "tick where each one goes (**Destinations ▾**)".
- :195 — "Docker: the commands shown on the page": those (selfupdate.py) use `-p 4665:4665`, install-standalone.md uses `--network host`; updating from the page drops host networking — make the two match.
- :28-33 — "Further down" omits the Mainsail sidebar link and On the printer screen (HelixScreen) — add them.
- :44 — "pushraker's values" — "Pushraker's values".
- :7, 9-10, 12-13, 172, 176, 210, 216, 242 — vague or trailing "it" ("until you set it up", "checks it", "Turn it off", "never sends it anywhere", "Its page says which") — name the thing.
- :183-184 — "**Everything** ticks it all. At once, after a 5-second countdown." is a fragment — "Reset happens at once, after a 5-second countdown."
- whole — no screenshots, though design.md asks for some spread through the guide.

**docs/destinations.md**
- :226 — "It gets every notification": only true for settings from before destinations; now a webhook gets the notifications that list it (settings.py row `to`) — "It gets the notifications ticked for it".
- :246 — "*Software updates* only when push or email is on for it": the same old rule — drop, or "must be ticked".
- :170-174, :188, :116 — "Leave **Chat ID** empty", "**Send to (user ID)** can stay empty", "Topic `u1`" on the destination's tab: those fields are hidden there; they are the printer's **Channel** under General › Destinations — point there.
- :61 — "host your own" — "a self-hosted server".
- :8, 30, 32 — "service" / column "Service" — "destination".
- :248 — "into pushraker" — "Pushraker".
- :13 — "Its tooltip says which is which" — "The line's tooltip…".

**docs/install-standalone.md**
- :34 — "Another port: Pushraker › General › Port" sits under Docker, where the Port field is disabled and the server refuses (host.py); with `--network host`, `-p` does nothing either — say how to change the port in Docker (guide.md:150 has it right).
- :83-85 — "Set up its push service there" — "Add a destination under **Destinations**".
- :47-50 — the aside "(`python -m pushraker install` would instead put it…" — one plain sentence, no vague "it".

**docs/configuration-file.md**
- :29-36 — the `[pushraker]` example still shows `email_enabled`, `email_host`… `webhook_enabled`: old keys, read once and migrated, no longer written — remove.
- :41, 79 — row format `on|off, <priority>, email|no_email`: the code writes a fourth part, `to=<destination ids joined by +>` — add.
- :64, 76 — `topic:` and `email_to:` shown as the destination's; per printer they are `dest_channels: {…}` in `[pushraker]`; `dest_channels` and `buttons:` are missing from the example — add.
- :80-82 — template suffixes lack `_remaining` and `_limit` — add.
- whole — only the on-printer path; standalone uses `<data>/printers/<id>/config/pushraker.conf` plus shared `destinations.conf` / `destinations.secrets` — add a "(standalone only)" line.
- :102 — "Other services (Slack, Matrix…)" — say they aren't Pushraker destinations.

**docs/notification-files.md**
- :65-100 — the `id` table lacks `mmu_change`, `reconnected` (with `reconnect_minutes`) and `pushraker_error`, which the code accepts — add.
- :52-63, 106-115 — `limit` (0, 1, 2, 3, 5, 10, 20, 30, 60) and custom `card` are exported/imported but not listed — add.
- :231 — the prompt opens "pushraker sends…" — "Pushraker".

**docs/plugins.md, notifications.md, printers.md**
- plugins.md:32-36, notifications.md:130 — Happy Hare is said to give **Filament loaded / unloaded**; the code keeps that row unavailable unless AFC is active (printers/__init__.py), and printers.md agrees with the code — fix the two docs (or the code).
- plugins.md:48-49 — HelixScreen "each destination on or off": design.md says a destination has no on/off box; the screen plugin still toggles `d.enabled` (main.lua:163-170) — owner to say which is right.
- printers.md:57 "² In progress.", bambu-lab.md:65 "Not yet: …" — plans in public docs — "Not on Bambu Lab printers".
- notifications.md:277 — "split to fit the service" — "destination".
- notifications.md:273-274 — "Live Camera" vs "Live camera" (buttons-links.md:14, the page) — one spelling.

**docs/templates.md**
- :128-132 — "**Every 5 seconds**" / "**At an event**" bolded like labels; the page has one drop-down, "When" — describe that.
- :143 — "Send:" omits the fourth choice, "once per print job, resets after a pause" — add.
- :26-27 — "The **Jinja** buttons insert if, elif, else, for each and a comment": there is also `set`, and no "Jinja" label on the page.
- :69 — "Set under **Image** in the editor": Priority, Topic and Status card are fields of their own — "Set in the editor, or by the template".
- :13, 65 — "pushraker's values" — "Pushraker's".

**docs/buttons-links.md**
- :1 — breadcrumb lacks the root — `[Pushraker](../README.md) › [Guide](guide.md) › Notification buttons/links`.
- :26, 28 — "What each service shows", column "Service" — "destination".

**docs/incoming.md**
- :49, 75 — the hook URL only as `http://<printer>/server/pushraker/hook?key=`; standalone it is on Pushraker's own address and port — add "(standalone: Pushraker's address and port; **Copy** gives the right one)".
- :5 — "outside pushraker" — "Pushraker".

**docs/adding-support.md**
- :26-28 — "using scissors, cut the filament… Let it keep printing": design.md names "cut the filament" as what not to write — "Let the printer keep printing until the filament runs out".
- :40 — "It may still contain identifying information." — "The package may still…".

**docs/installation.md, docs/printers/*.md**
- other-klipper.md:21-22, 39, 57-59 — says the one-command install includes the macro file; install.py passes `--no-klipper` unless given `--klipper`, so the macros aren't added that way and "Good to know" assumes they are — say to use `--klipper` or **Add macros**.
- flsun-t1.md:7-8 — "needs Python 3.9 or newer" contradicts installation.md:25 (3.7; 3.9 for pip) and the page's own "Without pip" route (install.py MIN_PYTHON 3.7) — scope the sentence to the plugin installer and pip.
- qidi-q2.md, README.md:42 — Q2 listed as "Tested", but harnesses/qidi/harness.json marks it experimental ("a stock Q2… is untested") — add the caveat or change the harness.
- installation.md:10, README.md:29, 42 — "Flashforge AD5X, Creator 5" omits the Adventurer 5M the harness and flashforge.md include — add.
- flsun-t1.md — harness and installer say "T1 and T1 Pro", the docs only "T1" — align.
- bambu-lab.md:15 — "**Add printer**:" as the section; the page says "Add a printer" — match.
- elegoo-neptune-4.md, qidi-q2.md, flsun-t1.md — no "Good to know" section — add (flsun-t1.md:49-50's loose notes belong there).
- creality-hi.md:36 — "to update pushraker" — "Pushraker".
- installation.md:17 and every printer page — "Then/Next: [set it up]" — "Next: [set up Pushraker]".

**README.md**
- :25-31, 40-43 — the Elegoo Neptune 4 (harness, page, tested on a Neptune 4 Pro) is missing from the Install and Tested lists — add.
- :60 — "setting up each service" — "each destination".
- :47 — "Want yours supported?" is colloquial — "To get your printer supported: …".

**install/bespok3d**
- doc/README.md:11, 24-25 — "Services:", "set up a service" — "Sent to:" / "add a destination".
- manifest.json:2-6 — store title and description read "pushraker" — capitalize.

**docs/porting-guide.md**
- :548 — "as in `snapmaker_u1.py`": no such file — `harnesses/snapmaker_u1/__init__.py`.
- :498-499 — the `rows_unavailable` example lacks `"preprint_done"`, which the generic default has — add.
- §9 checklist — "Docs: the guide's printer chapter" is stale: now `docs/printers/<printer>.md`, installation.md and printers.md.
- §1.1 — the `install/` line omits `plugin/`.
- :277 — "(what worked on the Qidi Q2, Dec 2026)" — drop the date.
- :62 — "Adding your harness to pushraker" in the contents — "Pushraker".

**tests/gen_values.py**
- :184, 234 — breadcrumbs start `[pushraker](../README.md)`, so values.md and values-by-printer.md do too — "Pushraker".

**Page text: src/pushraker/web/index.html**
- :932 — webhook hint "It gets every notification, whatever the Push and Email columns say": no such columns, and a webhook only gets the notifications that list it — remove, or a correct line in a tooltip.
- :2116, 2121, 2500 — "a standalone pushraker", "pushraker's settings…" — "Pushraker" (also plugins/helixscreen/plugin.json's description, shown in the plugin list).
- :846, 856, 3555 — "then Save or Send Test", "Save shows a link" — "Save & Apply".
- :3968 — "fault notifications link to the Error Index" — the button is "Error page".
- :2181, home.html:1153 — "canceled" where the notification is "Print cancelled" — one spelling.
- :812-886, 1009, 1017, 1020, 1084 — help text under fields (Gotify, Pushover, Telegram, Discord, ntfy hints, "0 turns this off.", "Download printer diagnostics and logs.") — into **?** tooltips.
- :713 — "Local IP detected - may not work when not on same network as printer." is a fragment — "This is a local address: the link works only on the printer's network."
- :2126, 2268, 2868, 2962, 3004, 3021, 3190, 3788, 4663, 5239, 6192 — vague or trailing "it" ("✓ Added. Turn it on in HelixScreen", "This printer uses it", "A template can set it", "check it, then Save & Apply") — name the thing.
- :1082 — Debug logging tooltip "Turn it off when you're done" — "Turn debug logging off…" (also guide.md:210).

**Page text: src/pushraker/standalone/home.html**
- :602-604 — the Port tooltip is the same in Docker, where the field is disabled — "Set by the docker run command's -p."
- :1261 — "this page moves there when you close this" — "…close this window".
- :1079, 699 — "It's deleted from this computer.", "no other printer uses it" — name the plugin / harness.

## 5. Test results

At the last commit: every `tests/test_*.py`, `sh install/bespok3d/tests/run.sh`
and `python3 tools/catalog.py --check` pass (2020 checks in the Python test files, 0 failed).

After merging into `architecture`, run `python3 tools/catalog.py --ref
architecture` and commit: the catalogue on this branch names `review-0.5`.
