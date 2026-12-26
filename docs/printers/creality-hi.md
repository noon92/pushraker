[Pushraker](../../README.md) › [Installation](../installation.md) › Creality Hi

# Creality Hi

This page explains how to install Pushraker on a Creality Hi and what
works on it. Pushraker runs on the Hi's stock firmware.

## Install

1. On the printer's screen, open **Settings › Network** and write down the
   printer's IP address, for example `192.168.1.20`.
2. On the printer's screen, open **Settings › Root account information**
   and turn on root access. Write down the password shown there. Root
   access lets you log in to the printer over SSH, which is a way to type
   commands on the printer from your computer.
3. On your computer, open Terminal (Mac or Linux) or PowerShell (Windows).
   Type `ssh root@` followed by the printer's IP address, for example
   `ssh root@192.168.1.20`, and press Enter. If you are asked whether to
   continue connecting, type `yes`. Then type the password. Nothing is
   shown while you type it.
4. Copy this command, paste it and press Enter:

   ```sh
   python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
   ```

The command installs Pushraker and restarts Moonraker (the program
Pushraker runs in). It never restarts Moonraker during a print. When it
is done, it prints the address of Pushraker's settings page:
`http://<printer>:7125/server/pushraker/page`.

To run Pushraker on another computer instead, with nothing installed on
the printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

### What it changes

The command changes these things on the printer:

- It adds `/usr/share/moonraker/components/pushraker.py`, one small
  file that loads Pushraker.
- It adds a `[pushraker]` section to
  `/usr/share/moonraker/moonraker.conf`. The original file is kept as
  `moonraker.conf.bak-pushraker`.
- It puts Pushraker itself in `/mnt/UDISK/pushraker-install/`.
- Your settings are kept in
  `/mnt/UDISK/printer_data/config/pushraker.conf`.

Klipper's configuration, Creality's macros and the printer's own Python
packages aren't changed.

### Updating and removing

- **To update Pushraker,** run the same command again. Your settings
  are kept.
- **After a firmware update,** run the same command again to put
  Pushraker back.
- **To remove Pushraker,** add `--uninstall` after the command. Add
  `--purge` as well to remove your settings too. If you added the
  [print-end macros](../guide.md#print-end-macros), the files
  `pushraker.cfg` and `pushraker_wrap.conf` stay, with macros that do
  nothing.
- Add `--help` after the command to list its other options.

## What works

The print job, progress, layers, pre-print calibrations, bed cooled,
errors, camera pictures, the model preview and the time left all work.
[Features by printer](../printers.md) has the full list.

These aren't available on the Hi: filament loaded and unloaded, error
codes, manual calibrations, drivers running hot and chamber
temperature.

**Power loss recovery** is experimental on the Hi: it hasn't been seen on a
real power cut yet. It needs the Hi's own power loss recovery, which is
turned on or off on the printer's screen.

## Good to know

- **Camera:** Pushraker uses the Hi's own camera unless you choose
  another, and notifications link to its live view.
- **Turn on light for pictures** (experimental) turns on the Hi's own
  light while the camera takes a picture. The light is weak and points
  away from the nozzle, so in a dark room the print still can't be seen
  well. See
  [Turn on light for pictures](../guide.md#turn-on-light-for-pictures).
- **Restarting Klipper by hand:** use **Firmware restart**, not
  **Restart**, in Fluidd. After a plain Restart, the Hi can't find its
  front-to-back position, and the next print stops with "No trigger on
  y after full movement". A firmware restart, or turning the printer off
  and on, puts that right. Pushraker uses the firmware restart itself.
- **If the camera fails,** Pushraker sends the last picture the Hi took
  for its per-layer timelapse instead, and the notification says how
  old the picture is.
- **Standalone,** reading the Hi's camera needs an extra library of
  about 50 MB. Pushraker downloads it when you add your first Hi.
- **The Web UI button** on notifications opens Fluidd, at
  `http://<the Hi's IP address>:4408/`.
- **Layers** come from the Hi's own layer count.
- **The model preview and the time left** are read from the print's
  file. This works for files from Creality Print, OrcaSlicer and
  Snapmaker Orca.
