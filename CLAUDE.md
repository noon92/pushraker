# For AI agents working on pushraker

Before changing anything a user sees (settings pages, notification text,
docs) or how pushraker behaves on a printer, read
[docs/design.md](docs/design.md): the project's design rules. Read it again
after any context compaction; work from it, not from a summary.

Also: [CONTRIBUTING.md](CONTRIBUTING.md) (upgrades never break) and
[docs/architecture.md](docs/architecture.md) (core, harnesses, plugins,
standalone). Run the full test suite (`python3 tests/test_pushraker.py`,
`python3 tests/test_standalone.py`, the other `tests/test_*.py`) before any
merge.

While the `architecture` branch is a test build: regenerate the catalogue
with `python3 tools/catalog.py --ref architecture` (plain `catalog.py`
drops the ref, and test builds then download harnesses from main, where
they don't match). Before merging to main: regenerate without `--ref`,
set the version back (no `+arch1`), and set the U1 fault texts
workflow's default base (`.github/workflows/u1-fault-texts.yml`) to main.
