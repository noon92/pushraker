# For AI agents working on pushraker

Before changing anything a user sees (settings pages, notification text,
docs) or how pushraker behaves on a printer, read
[docs/design.md](docs/design.md): the project's design rules. Read it again
after any context compaction; work from it, not from a summary.

Also: [CONTRIBUTING.md](CONTRIBUTING.md) (upgrades never break) and
[docs/porting-guide.md](docs/porting-guide.md) §1 (core, harnesses,
plugins, standalone). Run the full test suite (`python3 tests/run.py`) before any merge. While you
work, run only the tests your changes concern (`python3 tests/run.py --changed main`).

On a branch that isn't main, regenerate the catalogue with
`python3 tools/catalog.py --ref <branch>` (plain `catalog.py` drops the
ref, and builds from the branch then download harnesses from main, where
they don't match). Before merging to main: regenerate without `--ref`,
set the version to the release's (no `+` suffix), and set the U1 fault
texts workflow's default base (`.github/workflows/u1-fault-texts.yml`)
to main.
