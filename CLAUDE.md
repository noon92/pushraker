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
