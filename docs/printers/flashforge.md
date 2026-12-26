[Pushraker](../../README.md) › [Installation](../installation.md) › Flashforge AD5X, Adventurer 5M, Creator 5

# Flashforge AD5X, Adventurer 5M, Creator 5

This page explains how to install Pushraker on a Flashforge AD5X,
Adventurer 5M or Creator 5 and what works on it. Pushraker needs
Klipper with Moonraker, which these printers get from
[Zmod ↗](https://github.com/ghzserg/zmod) or Kiln OS, two alternative
firmwares for Flashforge printers. Zmod runs on all three models; Kiln
OS runs on the AD5X.

## Install

On Zmod and Kiln OS, Pushraker is installed as a plugin of the
firmware, in the same way as the firmware's own plugins. Pushraker is
then updated from **Software Updates** in Mainsail or Fluidd. After
installing, Pushraker's settings page is at
`http://<printer>/server/pushraker/page`.

The steps use SSH, which is a way to type commands on the printer from
your computer, and the console in Mainsail or Fluidd.

### Zmod (AD5X, Adventurer 5M, Creator 5)

1. Over SSH, run:
   `git clone https://github.com/noon92/pushraker-install-plugins.git /opt/config/mod_data/plugins/pushraker`
2. In the console, enter `ENABLE_PLUGIN name=pushraker`. Zmod runs the
   plugin's installer and restarts the printer.
3. To get updates, add this to the file `mod_data/user.moonraker.conf`:

   ```ini
   [update_manager pushraker]
   type: git_repo
   channel: stable
   path: /opt/config/mod_data/plugins/pushraker
   origin: https://github.com/noon92/pushraker-install-plugins.git
   primary_branch: main
   is_system_service: False
   ```

   To try beta versions of Pushraker, write `channel: beta` and
   `primary_branch: beta` instead, and over SSH run:
   `git -C /opt/config/mod_data/plugins/pushraker checkout beta`

- After updating Pushraker, enter `REBOOT` in the console. On Zmod,
  `RESTART` doesn't load the new version.
- Zmod has a notification plugin of its own. Zmod's plugin and
  Pushraker can't be turned on at the same time.

### Kiln OS (AD5X)

1. Over SSH, run this command. It downloads the plugin as the user
   `klipper`; a download made as `root` is shown as invalid in
   **Software Updates**.
   `su -s /bin/sh klipper -c "git clone https://github.com/noon92/pushraker-install-plugins.git /data/ad5x/plugins/pushraker"`
2. In the console, enter `ENABLE_PLUGIN NAME=pushraker`.
3. Restart Moonraker, or restart the printer.

After updating Pushraker, enter `RESTART` in the console, then restart
Moonraker or the printer.

### Other ways

Pushraker can also be installed the way it is on other Klipper
printers.

**With pip** (Zmod only, because Kiln OS has no pip). pip is the program
that installs Python software. Run these commands with the pip and Python of the Python environment that
Moonraker runs in. If you don't know where that is, use the way without pip.

```sh
pip install pushraker
python -m pushraker install
```

Then restart Moonraker and Klipper.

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

On the AD5X, the Creator 5 and the Adventurer 5M, the print job,
progress, pre-print calibrations, bed cooled, errors, power loss
recovery, the model preview and the time left all work.
[Features by printer](../printers.md) has the full list.

- **Chamber temperature** notifications work on the Creator 5.
- With the [AFC plugin](../plugins.md#afc), Pushraker reports filament
  loaded and unloaded and the switch to a backup spool, and templates
  can show the unit's slots. AFC is Klipper software that runs
  multi-filament units.
- With the [Flashforge VDS plugin](../plugins.md#flashforge-vds),
  Pushraker reports on the VDS, Flashforge's filament dryer.
- Layer notifications need layer information in the file. Turn on
  layer information in your slicer.
- Camera pictures need a camera that is set up in Moonraker.
- **Turn on light for pictures** (experimental) turns on the printer's
  own light while the camera takes a picture. It hasn't been tested on a
  Flashforge printer yet. See
  [Turn on light for pictures](../guide.md#turn-on-light-for-pictures).

These aren't available on these printers: error codes, manual
calibrations and drivers running hot.

## Good to know

- On Zmod, the picture in the **Print cancelled** notification is taken
  before the printer parks only with Zmod 1.7.8 or newer. With an older
  Zmod, the picture is taken when Pushraker sees that the print was
  cancelled.
- On Zmod, power loss recovery only works when Pushraker is installed
  on the printer, not when it runs standalone.
- If you used diehard-pushraker before: its add-ons are now part of
  Pushraker. Your settings carry over, because Pushraker uses the same
  files in the same places.
