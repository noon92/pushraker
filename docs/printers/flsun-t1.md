[Pushraker](../../README.md) › [Installation](../installation.md) › FLSUN T1, T1 Pro

# FLSUN T1, T1 Pro

This page explains how to install Pushraker on an FLSUN T1 or T1 Pro
and what works on it.

## Install

There are three ways to install Pushraker on the printer: as a plugin,
with pip, or with one command. All three need SSH access to the
printer, which is a way to type commands on the printer from your
computer.

The plugin and pip need Python 3.9 or newer, and the Moonraker that
FLSUN ships runs on Python 3.7. For those two ways, install
deltakit-moonraker (a replacement Moonraker with a newer Python) on the
printer first. The one-command install works
with Python 3.7.

**As a plugin.** Installed this way, Pushraker is updated from
**Software Updates** in the printer's web interface.

- With deltakit-updater, turn on `pushraker` in the file
  `flsun_plugins.cfg`.
- Without it, log in as the user `pi` and run:
  `git clone https://github.com/noon92/pushraker-install-plugins.git ~/pushraker && ~/pushraker/install.sh`
- To try beta versions of Pushraker, set `channel: beta` and
  `primary_branch: beta` in the `[update_manager pushraker]` section of
  the file `pushraker-plugin.conf`. Then run
  `git -C ~/pushraker checkout beta` and restart Moonraker.

Pushraker's settings page is then at
`http://<printer>/server/pushraker/page`.

**With pip.** pip is the program that installs Python software. Run
these commands. `~/moonraker-env` is the folder of the Python environment
that Moonraker usually runs in:

```sh
~/moonraker-env/bin/pip install pushraker && \
~/moonraker-env/bin/python -m pushraker install
```

Then restart Moonraker and Klipper. If the answer is "No such file or
directory", Moonraker is installed somewhere else: use the way without pip.

**Without pip.** One command over SSH downloads Pushraker and sets it
up:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

To update or remove Pushraker, and for the installer's options, see
[Other Klipper printers](other-klipper.md#updating-and-removing).

To run Pushraker on another computer instead, with nothing installed on
the printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

## What works

The print job, progress, pre-print calibrations, bed cooled, errors,
power loss recovery, drivers running hot, the model preview and the
time left all work. [Features by printer](../printers.md) has the full
list.

These aren't available on the T1: error codes, manual calibrations,
chamber temperature, and filament loaded and unloaded.

## Good to know

- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the printer's
  own light while the camera takes a picture. It hasn't been tested on a
  T1 yet. See
  [Turn on light for pictures](../guide.md#turn-on-light-for-pictures).
- If you used diehard-pushraker before: its add-ons are now part of
  Pushraker. Your settings carry over, because Pushraker uses the same
  files in the same places.
