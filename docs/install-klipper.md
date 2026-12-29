[Pushraker](../README.md) › [Installation](installation.md) › On a Klipper printer

# Installing on a Klipper printer

This page explains how to install Pushraker on a printer that runs
Klipper (the open-source printer firmware) together with Moonraker (the
program that lets other software, such as Mainsail and Fluidd, talk to
Klipper). Look at your printer's own part first: some printers have
another way, or need something done before.

- **[Your printer](#your-printer)**
  - [Creality Hi](#creality-hi): turn on root access, then use the one
    command
  - [Elegoo Neptune 4](#elegoo-neptune-4): log in as `mks`
  - [Flashforge AD5X, Adventurer 5M, Creator 5](#flashforge): a plugin of
    the Zmod or Kiln OS firmware
  - [FLSUN T1, T1 Pro](#flsun-t1): a plugin, or the one command
  - [Qidi Q2](#qidi-q2): the one command, or pip
  - [Snapmaker U1](#snapmaker-u1): built into the extended firmware, or an
    app
  - [Voron and other Klipper printers](#other-klipper-printers): usually
    pip
- **The steps**
  - [1. Log in to the printer](#1-log-in-to-the-printer)
  - [2. Install Pushraker](#2-install-pushraker):
    [with one command](#with-one-command) or [with pip](#with-pip)
  - [3. Open the settings page](#3-open-the-settings-page)
- **Afterwards**
  - [Updating](#updating)
  - [Removing](#removing)
- **Good to know**
  - [Requirements](#requirements)
  - [What is changed on the printer](#what-is-changed-on-the-printer)
  - [Where things live](#where-things-live)
  - [The settings page at your web interface's address](#the-settings-page-at-your-web-interfaces-address)
  - [A printer without internet access](#a-printer-without-internet-access)

To run Pushraker on another computer, with nothing installed on the
printer, see
[Installing on another computer](install-standalone.md).

## Your printer

### Creality Hi

Pushraker runs on the Hi's stock firmware.

1. On the printer's screen, open **Settings › Network** and write down the
   printer's IP address, for example `192.168.1.20`.
2. On the printer's screen, open **Settings › Root account information**
   and turn on root access. Root access lets you log in to the printer
   from your computer. Write down the password shown there.
3. [Log in to the printer](#1-log-in-to-the-printer) with the user name
   `root` and that password.
4. Install Pushraker [with one command](#with-one-command).

After an update of the printer's firmware, run the command again to put
Pushraker back.

### Elegoo Neptune 4

This is for the Neptune 4 Pro, Plus and Max, with Elegoo's own firmware or
with
[OpenNept4une ↗](https://github.com/OpenNeptune3D/OpenNept4une), a
community firmware.

[Log in to the printer](#1-log-in-to-the-printer) with the user name
`mks`. Then install Pushraker [with one command](#with-one-command) or
[with pip](#with-pip).

<a id="flashforge"></a>

### Flashforge AD5X, Adventurer 5M, Creator 5

Pushraker needs Klipper with Moonraker, which these printers get from
[Zmod ↗](https://github.com/ghzserg/zmod) or Kiln OS, two alternative
firmwares for Flashforge printers. Zmod runs on all three models; Kiln OS
runs on the AD5X. On both, Pushraker is installed as a plugin of the
firmware.

The steps use the console in Mainsail or Fluidd, and commands that you
type after you [log in to the printer](#1-log-in-to-the-printer).

**On Zmod** (AD5X, Adventurer 5M, Creator 5):

1. Log in to the printer and run this command:

   ```sh
   git clone https://github.com/noon92/pushraker-install-plugins.git /opt/config/mod_data/plugins/pushraker
   ```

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
   `primary_branch: beta` instead, log in to the printer and run
   `git -C /opt/config/mod_data/plugins/pushraker checkout beta`.

Zmod has a notification plugin of its own. Zmod's plugin and Pushraker
can't be turned on at the same time.

**On Kiln OS** (AD5X):

1. Log in to the printer and run this command. It downloads the plugin as
   the user `klipper`; a download made as `root` is shown as invalid in
   **Software Updates**.

   ```sh
   su -s /bin/sh klipper -c "git clone https://github.com/noon92/pushraker-install-plugins.git /data/ad5x/plugins/pushraker"
   ```

2. In the console, enter `ENABLE_PLUGIN NAME=pushraker`.
3. Restart Moonraker, or restart the printer.

**On both:**

- Pushraker's settings page is at
  `http://<printer>/server/pushraker/page`, with the printer's IP address
  in place of `<printer>`.
- To update Pushraker, use **Software Updates** in Mainsail or Fluidd.
  Afterwards, on Zmod, enter `REBOOT` in the console: `RESTART` doesn't
  load the new version there. On Kiln OS, enter `RESTART`, then restart
  Moonraker or the printer.
- You can also install Pushraker [with one command](#with-one-command)
  instead of as a plugin. On Zmod, pip works too, with the pip and Python
  of the Python environment that Moonraker runs in. Kiln OS has no pip.

<a id="flsun-t1"></a>

### FLSUN T1, T1 Pro

There are three ways to install Pushraker on the printer: as a plugin,
with one command, or with pip. The one command works with the printer as it
is. The plugin and pip need Python 3.9 or newer, and the Moonraker that
FLSUN ships runs on Python 3.7. For those two ways, first install
deltakit-moonraker (a replacement Moonraker with a newer Python) on the
printer.

**[With one command](#with-one-command)** or **[with pip](#with-pip):**
follow the steps below.

**As a plugin.** Pushraker is then updated from **Software Updates** in the
printer's web interface.

- With deltakit-updater, turn on `pushraker` in the file
  `flsun_plugins.cfg`.
- Without it, [log in to the printer](#1-log-in-to-the-printer) with the
  user name `pi` and run this command:

  ```sh
  git clone https://github.com/noon92/pushraker-install-plugins.git ~/pushraker && ~/pushraker/install.sh
  ```

- To try beta versions of Pushraker, set `channel: beta` and
  `primary_branch: beta` in the `[update_manager pushraker]` section of the
  file `pushraker-plugin.conf`. Then run
  `git -C ~/pushraker checkout beta` and restart Moonraker.

With the plugin, Pushraker's settings page is at
`http://<printer>/server/pushraker/page`, with the printer's IP address in
place of `<printer>`.

### Qidi Q2

[Log in to the printer](#1-log-in-to-the-printer), then install Pushraker
[with one command](#with-one-command) or [with pip](#with-pip).

Pushraker was tested on a Q2 that runs mainline Klipper (the standard
version of Klipper, not Qidi's own). It hasn't been tested with Qidi's own
firmware.

### Snapmaker U1

How you get Pushraker depends on the firmware your U1 runs. You don't need
the steps below for either.

**On the extended firmware, there is nothing to install.** The
[Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware)
is a community firmware that adds features to Snapmaker's own, and
Pushraker is part of it.

- To open Pushraker's settings page, choose **Push Notifications** in the
  Links list of the firmware's
  [Firmware Config ↗](https://snapmakeru1-extended-firmware.pages.dev/firmware_config)
  page, or go to `http://<printer>/notifications/`, with the printer's IP
  address in place of `<printer>`.
- Pushraker is updated together with the firmware.

**On the stock firmware,** Pushraker is installed with
[Bespok3d ↗](https://bespok3d.app/), an app that adds plugins to a printer
on stock firmware. The firmware itself isn't replaced.

1. Set up the Bespok3d app with your printer. This needs **Advanced Mode**
   to be on, on the printer's screen: **Settings > Maintenance > Advanced
   Mode**.
2. With the printer idle, install **Pushraker** from the app's store.
3. To open Pushraker's settings page, choose **Notifications** among the
   printer's links in the app, or go to
   `http://<printer>/server/pushraker/page`.

- Pushraker is updated in the app.
- After an update of the printer's firmware, press **Recover** in the app.
- Uninstalling Pushraker from the app keeps your settings.
- To install without the store, download the file
  `pushraker-bespok3d-<version>.b3` from the
  [latest release ↗](https://github.com/noon92/pushraker/releases/latest)
  and drop it on the app's window. The app shows its publisher as "unknown
  publisher".

### Other Klipper printers

This is for every other printer with Klipper and Moonraker, for example a
Voron, a printer on which you installed Klipper yourself, or an Elegoo
Centauri Carbon with COSMOS, OpenCentauri's firmware.

- **You installed Moonraker yourself,** for example with KIAUH, or you use
  MainsailOS: install Pushraker [with pip](#with-pip).
- **Moonraker came with the printer's firmware:** install Pushraker
  [with one command](#with-one-command).

## 1. Log in to the printer

You type the install command on the printer itself, from your computer.
The way to do that is called SSH.

1. Find the printer's IP address, for example `192.168.1.20`. Most printers
   show it on their screen, in the network settings. Your router lists it
   too.
2. On your computer, open Terminal (Mac or Linux) or PowerShell (Windows).
3. Type `ssh`, a space, the user name, `@` and the printer's IP address,
   and press Enter. For example, for the user name `root`:

   ```sh
   ssh root@192.168.1.20
   ```

   The user name depends on the printer. It is under
   [Your printer](#your-printer) for some; otherwise look in the
   instructions of your printer or its firmware. On a Raspberry Pi, it is
   the name you chose when you set up the Pi.
4. If you are asked whether to continue connecting, type `yes`.
5. Type the password and press Enter. Nothing is shown while you type it.

## 2. Install Pushraker

Use one of these two ways.

### With one command

This way is meant for a printer whose Moonraker came with its firmware. Copy
this command, paste it and press Enter:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

The command installs Pushraker and restarts Moonraker. It doesn't restart
Moonraker during a print. When it is done, it prints the address of
Pushraker's settings page.

### With pip

pip is the program that installs Python software. Use this way on a
Raspberry Pi or another computer on which you installed Moonraker
yourself. Moonraker then has a Python environment of its own in the folder
`~/moonraker-env`, and Pushraker is installed in the same one.

Log in as the user that Moonraker runs as, copy this whole command and run
it. Don't run it during a print.

```sh
~/moonraker-env/bin/pip install pushraker && \
~/moonraker-env/bin/python -m pushraker install && \
sudo systemctl restart moonraker klipper
```

- The first line downloads Pushraker, the second sets Pushraker up on the
  printer, and the third restarts Moonraker and Klipper.
- If the first line answers "No such file or directory", Moonraker is
  installed somewhere else. Use the [one command](#with-one-command)
  instead.
- Plain `pip install pushraker`, without the folder in front, doesn't work:
  Raspberry Pi OS refuses it ("externally managed environment"), and
  Moonraker wouldn't find Pushraker.

## 3. Open the settings page

In a browser, open `http://<printer>:7125/pushraker`, with the
printer's IP address in place of `<printer>`, for example
`http://192.168.1.20:7125/pushraker`. 7125 is the port that
Moonraker usually uses.

If that page doesn't open, use the longer address of the same page,
`http://<printer>:7125/server/pushraker/page`.

**Next:** [get your first notification](guide.md#setup).

## Updating

Your settings are kept when you update.

If you installed Pushraker with one command or with pip, press **Update to**
followed by the version number, under **Pushraker › About**. If the new
version doesn't work, Pushraker goes back to the version you had by itself.
[Updates](updates.md) says more, also for the other ways to install.

You can also update by hand:

- **With one command:** run the command again.
- **With pip:** run `~/moonraker-env/bin/pip install -U pushraker`, then
  `sudo systemctl restart moonraker`. Pushraker can't go back by itself
  after an update made this way.

## Removing

| To | With one command | With pip |
|---|---|---|
| Remove Pushraker | Add `--uninstall` after the command | Run `~/moonraker-env/bin/python -m pushraker uninstall` |
| Remove Pushraker's settings, notification history, plugins and logs too | Add `--uninstall --purge` | Add `--purge` |
| See every option | Add `--help` | Run `~/moonraker-env/bin/python -m pushraker install --help` |

If you added the [print-end macros](print-end-macros.md), removing
Pushraker leaves the files `pushraker.cfg` and `pushraker_wrap.conf` with
macros that do nothing, so that your own `PRINT_END` and `CANCEL_PRINT`
macros keep working. To delete the files too, see
[Removing by hand](manage-printers.md#removing-by-hand).

## Requirements

The one command checks these, and says what is missing. It never adds or
changes a package of Moonraker's Python.

- **Moonraker** from November 2021 or newer.
- **Python** 3.7 or newer (3.9 or newer to install with pip or as the
  FLSUN T1's plugin), with the Python package Jinja2 3.0 or newer.
- **Pillow** 8.2 or newer, a Python package for pictures. Pushraker uses it
  to draw the spool pictures and to prepare model previews.
- **A list of certificates**, the printer's own or the Python package
  certifi. Pushraker checks by it that a server is the one it says it is.
  Without one, nothing can be sent to an address with `https://`, which most
  services have.

## What is changed on the printer

Installing with one command or with pip changes these things:

- It puts one small file, `pushraker.py`, into Moonraker's `components/`
  folder. The file loads Pushraker.
- It adds a `[pushraker]` section to `moonraker.conf`. The one command
  keeps the original file as `moonraker.conf.bak-pushraker`.
- With one command, Pushraker itself is in the folder
  `pushraker-install/`, beside `printer_data`.
- With pip, it also adds the [print-end macros](print-end-macros.md): a
  macro file, and a line in `printer.cfg` that includes it. Put
  `--no-klipper` after `install` to skip this. The one command doesn't add
  the macros unless you add `--klipper` after it. You can also add them
  later with **Add macros** on Pushraker's settings page.

On the Creality Hi, `components/` and `moonraker.conf` are in
`/usr/share/moonraker/`, and Pushraker itself is in
`/mnt/UDISK/pushraker-install/`. Klipper's configuration, Creality's macros
and the printer's own Python packages aren't changed.

## Where things live

Pushraker keeps its files in the printer's `printer_data` folder (on the
Creality Hi, `/mnt/UDISK/printer_data`):

- `printer_data/config/pushraker.conf` holds your settings. See
  [Configuration file](configuration-file.md) for its format.
- `printer_data/pushraker.secrets` holds tokens and passwords. A plugin's
  own token is in `printer_data/pushraker/extensions/_plugins.secrets`.
- `printer_data/pushraker/extensions/` holds the printer's harness (the
  part of Pushraker that knows one printer model) and your plugins.
- `printer_data/pushraker/history/` holds the
  [notification history](troubleshooting.md#notification-history).

## The settings page at your web interface's address

Pushraker's settings page is served by Moonraker, on Moonraker's port. It
can also be opened at the address of Mainsail or Fluidd, as
`http://<printer>/notifications/`. For that, the web server on the printer
(nginx) needs a few lines of configuration.
With Pushraker installed with pip, its `install` command can write them. The
web server's configuration belongs to the system, so the command needs `sudo`,
and then also needs to be told where Moonraker's folders are:

```sh
sudo ~/moonraker-env/bin/python -m pushraker install --data-dir ~/printer_data --moonraker-dir ~/moonraker --page-port 81
```

- `--page-port 81` gives the page a server of its own, on port 81 in this
  example. Use this when the web interface's server can't reach Moonraker.
- `--page-include-dir <folder>`, in place of `--page-port 81`, writes the lines
  into a folder whose files your Fluidd or Mainsail server already includes.
- `--no-klipper` belongs in this command too if you skipped the print-end
  macros when you installed Pushraker. Without it, the command adds them.

To remove the lines again, uninstall Pushraker with `sudo` and the same two
folders:

```sh
sudo ~/moonraker-env/bin/python -m pushraker uninstall --data-dir ~/printer_data --moonraker-dir ~/moonraker
```

The one-command installer has no options for this.

You can also add the lines by hand, to the server in nginx's configuration
that serves Mainsail or Fluidd. That server must also pass `/server/` to
Moonraker, as Mainsail's and Fluidd's usual configuration does.

```nginx
location = /notifications { return 301 /notifications/; }
location = /notifications/ {
    proxy_pass http://127.0.0.1:7125/server/pushraker/page;
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Scheme $scheme;
    add_header Cache-Control "no-store";
}
```

The
[porting guide](porting-guide.md#461-where-the-settings-page-is-served)
has the details.

## A printer without internet access

When a printer is first set up, Pushraker downloads the harness for the
printer's model. On a printer that can't reach the internet, install the
harness ahead of time, while the printer still has a connection. For
example, for the Snapmaker U1, with Pushraker installed with pip:

```sh
~/moonraker-env/bin/python -m pushraker extensions install snapmaker_u1
~/moonraker-env/bin/python -m pushraker extensions list
```

The second command lists the harnesses and plugins that are installed.
