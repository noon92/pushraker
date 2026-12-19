[Pushraker](../../README.md) › [Installation](../installation.md) › FLSUN T1, T1 Pro

# FLSUN T1, T1 Pro

## Install

The plugin and pip need Python 3.9 or newer, so for those the T1 needs
deltakit-moonraker first (FLSun's own Moonraker has 3.7). The one
command (**Without pip**) works with 3.7.

**As a plugin**, updated from Software Updates:

- With deltakit-updater: turn on `pushraker` in `flsun_plugins.cfg`.
- Or by hand, as `pi`:
  `git clone https://github.com/noon92/pushraker-install-plugins.git ~/pushraker && ~/pushraker/install.sh`
- To test a beta: `channel: beta` in the `[update_manager pushraker]`
  section of `pushraker-plugin.conf`.

Then set up Pushraker on its page: `http://<printer>/server/pushraker/page`.

**With pip**, into the Python Moonraker runs with:

```sh
pip install pushraker
python -m pushraker install
```

Then restart Moonraker and Klipper.

**Without pip**, one command over SSH:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

**On another computer:** [standalone](../install-standalone.md).

Updating, removing and the options:
[Other Klipper printers](other-klipper.md).

Next: [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
power loss recovery, drivers running hot, model preview, time left:
[Features by printer](../printers.md).

Not on the T1: error codes, manual calibrations, chamber temperature,
filament loaded and unloaded.

## Good to know

- Layers need layer information from the slicer.
- Camera pictures need a camera Moonraker lists.
- From diehard-pushraker: its add-ons are now part of Pushraker. The
  settings carry over (same files, same places).
