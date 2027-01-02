# Contributing to Pushraker

Read [docs/design.md](docs/design.md) first: the design rules for the
settings pages, wording, docs and how Pushraker treats a printer.

## Upgrades never break

An upgrade must keep working with what users already have. Pushraker runs
on printers that upgrade it from a button, often unattended, so:

- **Settings**: `pushraker.conf` and `pushraker.secrets` from any earlier
  release load as they are. New settings get defaults; a renamed or
  removed setting keeps being read under its old name (see how
  `provider: none` and the old camera names are still understood).
- **Notifications from G-code**: `RESPOND PREFIX=notify MSG="title ||
  message || priority"` keeps its meaning. Today: the title is everything
  before the first ` || `, the priority is the last field when it is one
  of min, low, default, high, max, and the message is everything in
  between. A new field goes after the priority, and `*` in the priority
  place will mean "the default", so `title || message || * || new` stays
  readable by older and newer releases alike.
- **Moonraker endpoints** (`/server/pushraker/*`, and the 0.1 names
  under `/server/push_notifications/*`), the webhook's
  JSON fields and its `event` names, and the Klipper macros
  (`_PUSHRAKER_PRINT_END`, `_PUSHRAKER_CANCEL_PRINT`,
  `_PUSHRAKER_PAUSE_REASON`, `_PRINT_END_PUSHRAKER`,
  `_CANCEL_PRINT_PUSHRAKER`, `_PUSHRAKER_HOOKS`, `_PUSHRAKER_HOOKS_SET`)
  only gain things; nothing is renamed or removed. (Once, in version 8 of
  the macros, their names with NTFY in them went. Pushraker still works with
  older macros on a printer, by those names.)
- Upgrades restart Klipper and Moonraker, so a harness never upgrades
  while a print job runs.

If a change can't be made without breaking one of these, it isn't made in
a release on its own: it needs a plan agreed first (a deprecation period
in which both forms work), and harnesses that pin releases (the Snapmaker
U1 extended firmware builds one release in) are told before it ships.

## Commit messages are the release notes

The publish workflow writes each GitHub release's notes from the commits
since the previous release: the subject becomes a bullet, the body goes
under it. Write the subject as what changed for the user, and the body as
the details they'd want; attribution lines (`Co-Authored-By:`) are left
out of the notes.

## Translations

[docs/translating.md](docs/translating.md) is the guide for translators.
Its last section is for anyone who adds or changes a text.

## Releasing

Create a GitHub release with a `vX.Y.Z` tag (and the same version in
`pyproject.toml` and `src/pushraker/__init__.py`). The workflow builds the
package, publishes it to PyPI and fills in the release notes.

## Tests

`python3 tests/run.py` runs every test file side by side and prints only
what failed. While working:

- `python3 tests/run.py --changed main`: only the files that matter for
  what changed since `main` (without a name: since the last commit).
- `python3 tests/run.py --quick`: a selection of the cheap ones.
- `python3 tests/run.py restarts bambu`: these files. Each is still a
  script of its own too (`python3 tests/test_restarts.py`).

They need Pillow; those of the settings page also need
Playwright, and say so when it isn't there. New behaviour comes with a test.
Wait for what is to happen, not for a fixed time (`tests/pages.py` for a
page, `tests/parts.py` for the rest), and use no fixed port: other tests run
beside yours.
