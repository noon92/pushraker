[Pushraker](../../README.md) › [Installation](../installation.md) › Flashforge AD5X, Adventurer 5M, Creator 5

# Flashforge AD5X, Adventurer 5M, Creator 5

## Install

On Zmod and Kiln OS, Pushraker installs as a plugin, like their own, and
updates from Software Updates in Mainsail or Fluidd. Then set up Pushraker on its
page: `http://<printer>/server/pushraker/page`.

**Zmod** (AD5X, Adventurer 5M, Creator 5)

1. Over SSH:
   `git clone https://github.com/noon92/pushraker-install-plugins.git /opt/config/mod_data/plugins/pushraker`
2. In the console: `ENABLE_PLUGIN name=pushraker`. Zmod runs the plugin's
   installer and reboots.
3. For updates, add to `mod_data/user.moonraker.conf`:

   ```ini
   [update_manager pushraker]
   type: git_repo
   channel: stable
   path: /opt/config/mod_data/plugins/pushraker
   origin: https://github.com/noon92/pushraker-install-plugins.git
   primary_branch: main
   is_system_service: False
   ```

To test a beta: `channel: beta` instead of `channel: stable`.

After an update: `REBOOT` (`RESTART` doesn't reload Pushraker on Zmod).
Zmod's own notify plugin and Pushraker can't be on together.

**Kiln OS** (AD5X)

1. Over SSH, as the `klipper` user (a clone made as root shows as invalid
   in Software Updates):
   `su -s /bin/sh klipper -c "git clone https://github.com/noon92/pushraker-install-plugins.git /data/ad5x/plugins/pushraker"`
2. In the console: `ENABLE_PLUGIN NAME=pushraker`
3. Restart Moonraker or reboot.

After an update: `RESTART`, then restart Moonraker or reboot.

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

For the AD5X, the Creator 5 and the Adventurer 5M on
[Zmod ↗](https://github.com/ghzserg/zmod) or Kiln OS.

The print job, progress, pre-print calibrations, bed cooled, errors,
power loss recovery, model preview, time left:
[Features by printer](../printers.md).

- **Chamber temperature:** Creator 5.
- **Plugins:** AFC (filament loaded and unloaded, backup spool, slots in
  templates), VDS (dryer).
- Layers need layer information from the slicer.
- Camera pictures need a camera Moonraker lists.

Not on these: error codes, manual calibrations, drivers running hot.

## Good to know

- On Zmod, power loss recovery only works with Pushraker on the printer,
  not standalone.
- **From diehard-pushraker:** its add-ons are now part of Pushraker. The
  settings carry over (same files, same places).
