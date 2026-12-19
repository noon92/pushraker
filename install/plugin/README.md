# Printer plugin packaging

Kiln OS, Zmod and the FLSUN T1 install plugins by cloning a git repo
whole, with the plugin's files at the repo's top, and Kiln OS has no pip.
So for them Pushraker is also published as a plugin repo (default
`<owner>/pushraker-install-plugins`): the release's Pushraker, the pure-Python
packages it needs, and each platform's files, one commit and one `vX.Y.Z`
tag per release, betas included (`v0.5.0b1`). The printers' update
entries follow the release tags (`channel: stable`); a tester who sets
`channel: beta` gets the betas too.

- `build.py` builds the plugin from the release's wheel
  (`python install/plugin/build.py --wheel X.whl --out DIR`).
- `kiln/`, `zmod/`, `flsun/`, `common/`: the platforms' files.
  `@VERSION@` and `@ORIGIN@` are filled in by build.py.
- `.github/workflows/platforms.yml` builds it at each release (publish.yml
  calls it after PyPI) and pushes it to the plugin repo.

Why a repo of its own and not branches here: Moonraker's update manager
(channel stable) only follows `vX.Y.Z` tags that are on the followed
branch's history. A branch here can't carry tags named like this repo's
own release tags, and tags named otherwise (`kiln-v0.4.3`) aren't
versions to Moonraker.

## Setting it up (once)

1. Create the plugin repo, empty (e.g. `noon92/pushraker-install-plugins`).
2. A fine-grained token with Contents: read and write on that repo only,
   saved here as the Actions secret `PLUGIN_REPO_TOKEN`.
3. The Actions variable `PLUGIN_REPO` = `noon92/pushraker-install-plugins`. Without
   it the platforms job is skipped, so releases work as before.
4. Run Actions > platforms > Run workflow with the latest tag, or wait for
   the next release.

Tests: `python tests/test_packaging.py` (builds the plugin from this
source tree without the dependencies and checks every platform's files).
