[pushraker](../../README.md) › [Installation](../installation.md) › Creality Hi

# Creality Hi

## Install

On the Hi's stock firmware. Turn on root access in the printer's
settings, log in over SSH as `root`, and run:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

It installs pushraker, restarts Moonraker (never while printing) and
prints the settings page's address:
`http://<printer>:7125/server/pushraker/page`.

**On another computer:** [standalone](../install-standalone.md).

Next: [set it up](../guide.md).

### What it changes

- `/usr/share/moonraker/components/pushraker.py`: one small file that
  loads pushraker.
- `/usr/share/moonraker/moonraker.conf`: a `[pushraker]` section. The
  original is kept as `moonraker.conf.bak-pushraker`.
- `/mnt/UDISK/pushraker-install/`: pushraker itself.
- `/mnt/UDISK/printer_data/config/pushraker.conf`: your settings.

Klipper's configuration, Creality's macros and the printer's own Python
packages are left alone.

### Updating and removing

- **After a firmware update, or to update pushraker:** run the same
  command again. Settings are kept.
- **Remove:** add `--uninstall` after the command. `--purge` also removes
  the settings.
- `--help` lists the other options.

## What works

The print job, progress, layers, pre-print calibrations, bed cooled,
errors, camera pictures, model preview, time left:
[Features by printer](../printers.md).

Not on the Hi: filament loaded and unloaded, error codes, manual
calibrations, power loss recovery, drivers running hot, chamber
temperature.

## Good to know

- **Camera:** the Hi's own, chosen by default. With a UI link set,
  notifications link to its live view.
- **UI link:** Fluidd's address, `http://<the Hi's IP>:4408/`, filled
  in for you.
- **Layers** come from Creality's own count.
- **Model preview and time left** are read from the file, for Creality
  Print, OrcaSlicer and Snapmaker Orca.
- If the camera fails, the Hi's last per-layer timelapse picture is sent,
  and the text says how old it is.
- Standalone, the camera needs a library (about 50 MB), downloaded with
  the first Hi you add.
