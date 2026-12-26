[Pushraker](../README.md) › [Installation](installation.md) › Standalone

# Installing Pushraker standalone

Standalone means that Pushraker runs on a computer of yours instead of
on a printer, and watches your printers over your network. One install
can watch several printers, of any mix of models. This page explains
how to install Pushraker this way, with Docker or with pip, and how to
add your printers.

- Nothing is installed on the printers, and you don't need SSH access
  to them.
- The computer must be on whenever you want notifications. A Raspberry
  Pi, a NAS, a home server or a Mac or PC that is always on will do.
- The computer must be able to reach each printer over the network. For
  a Klipper printer, that means the printer's Moonraker (the program
  that lets other software talk to Klipper), usually on port 7125.
- Pushraker downloads only what your printers need. The harness for each
  printer model is downloaded when you add the first printer that needs
  it. The part that talks to Klipper printers comes with Pushraker.

To install Pushraker on the printer itself instead, see
[Installation](installation.md).

## With Docker

Docker is a program that runs software in self-contained packages. It
runs on Linux, a Raspberry Pi, most NAS devices, and on a Mac or PC
(with Docker Desktop or OrbStack). Run these two commands:

```sh
docker build -t pushraker https://github.com/noon92/pushraker.git
docker run -d --name pushraker --network host -v pushraker-data:/data \
    --restart unless-stopped pushraker
```

- Your settings and Pushraker's log (`pushraker.log`) are kept in the
  Docker volume `pushraker-data`, so they survive updates.
- In a new install, Pushraker runs inside Docker as a user of its own
  and not as root (the administrator). An install made with an earlier
  version keeps running as root, because its settings belong to root.
- **On Docker Desktop (Mac and Windows),** replace `--network host`
  with `-p 4665:4665`. Bambu Lab printers then have to be added by
  their IP address.
- **To use another port,** add
  `python -m pushraker standalone --port 8080` at the end of the
  `docker run` command (8080 is an example). If you use `-p`, change it
  to `-p 8080:4665` instead. In Docker, the **Port** field on
  Pushraker's settings page can't be changed.
- **To update,** run `docker rm -f pushraker`, then the same two
  commands again, with any options you added.

## With pip

pip is the program that installs Python software. On a Raspberry Pi, or
another computer with Debian or Ubuntu, copy this whole command and run
it. The computer needs Python 3.9 or newer.

```sh
sudo apt install -y python3-venv && \
python3 -m venv ~/pushraker-env && \
~/pushraker-env/bin/pip install "pushraker[standalone]" && \
~/pushraker-env/bin/python -m pushraker standalone
```

- On a Mac or another kind of Linux, leave out the first line. On
  Windows, use Docker.
- The command installs Pushraker in a folder of its own,
  `~/pushraker-env`, together with a copy of Python. Debian, Ubuntu and
  Raspberry Pi OS don't allow pip to install software outside such a
  folder ("externally managed environment").
- The last line starts Pushraker with its own web server. To start
  Pushraker later, run only that line.
  (`python -m pushraker install` is a different command: it installs
  Pushraker on a printer. See [Installation](installation.md).)
- Your settings and Pushraker's log (`pushraker.log`) are kept in the
  folder `~/pushraker-data`. Add `--data` and a folder to keep them
  somewhere else.
- Pushraker uses port 4665. Add `--port` and a number to use another
  port.
- Pushraker stops when you log out of the computer. To keep it running,
  run it as a service, the way you would any other program (with
  systemd on Linux, for example).
- **To update,** press **Update** in Pushraker under **Pushraker ›
  About**. You can also run
  `~/pushraker-env/bin/pip install --upgrade "pushraker[standalone]"`,
  then restart Pushraker. If you press **Update** and the new version
  can't start, Pushraker goes back to the version you had.
- **If the power went out during an update and Pushraker no longer
  starts,** copy this whole command and run it. It puts back the version
  you had, which **Update** keeps in the folder `pushraker.before` until
  the new version works. Then start Pushraker again.

  ```sh
  cd ~/pushraker-env/lib/python3*/site-packages && \
  ls pushraker.before/pushraker/__main__.py && \
  find . -maxdepth 1 \( -name pushraker -o -name 'pushraker-*.dist-info' \) \
      -exec rm -rf {} + && \
  mv pushraker.before/pushraker* . && \
  rm -rf pushraker.before
  ```

  If the command answers "No such file or directory", there is no version
  to put back. Run `python3 -m venv --clear ~/pushraker-env`, then the
  install command at the top of this section. Your settings are kept.

## Adding your printers

Open `http://<address of that computer>:4665/` in a browser. Pushraker
opens on **Pushraker › Printers**.

1. Press **Scan**. Pushraker looks for printers on your network and
   lists them under **Found printers…**. Choose your printer. If it
   isn't found, choose **Manually enter IP address**, type the printer's
   IP address and press **Test**. **Scan** only works when you opened
   Pushraker at its computer's IP address, not at `localhost`.
2. **Printer harness** chooses the harness, which is the part of
   Pushraker that knows one printer model. Leave it on **Detect
   automatically** unless Pushraker picks the wrong model. The choices
   that start with **None** use no harness: Pushraker then sends only
   the notifications that work on any printer of that kind. A harness
   marked [experimental] was written for that model but hasn't been
   tested on one yet.
3. Give Pushraker access to the printer, if the printer asks for it.
   - **Klipper printers:** open **Authentication** only if the printer's
     Moonraker requires a login, and enter the API key, or the user name
     and password.
   - **Elegoo Centauri Carbon 2 and Centauri 2:** turn on LAN Only mode
     on the printer, and enter its **Access code**. See
     [Elegoo Centauri](printers/elegoo-centauri.md).
   - **Bambu Lab printers:** enter the printer's **Access code**. See
     [Bambu Lab](printers/bambu-lab.md) for where to find it. The
     **Serial number** is filled in by itself, by **Scan** or **Test**.
     If it is empty, enter it too.
   - **Anycubic Kobra printers:** the printer's LAN mode has to be on.
     Read [LAN mode](printers/anycubic-kobra.md#lan-mode) before you turn
     it on: it removes the printer from your Anycubic account.
   - **Prusa printers:** enter the printer's **PrusaLink password**. See
     [Prusa](printers/prusa.md) for where to find it.
   - **Printers that run Marlin:** enter an API key of OctoPrint, the
     program that runs the printer. See [Marlin](printers/marlin.md) for
     how to make one.
4. Press **Add printer**, then **Save & Apply**. For each new Klipper
   printer, Pushraker asks whether to add the
   [print-end macros](guide.md#print-end-macros), which let Pushraker
   take the Print complete picture before the print head parks.
   Pushraker makes the printer's own `PRINT_END` and `CANCEL_PRINT`
   macros start with them, without editing those macros;
   [Print-end macros](guide.md#print-end-macros) explains how. Without
   the macros, the picture is taken after the print head has parked.
   For a
   Bambu Lab printer, one line in the slicer does the same; see
   [Picture before the park](printers/bambu-lab.md#picture-before-the-park).
5. Each printer now has its own settings, under **Printers** in the
   menu. Continue with [Setup](guide.md#setup) in the guide to add a
   destination and choose your notifications.

A printer's **Printer harness** can be changed later on the printer's
**General** tab.

A router can give a printer's address to another printer, for example after
the router restarts. When Pushraker is certain that another printer answers,
it doesn't connect to that printer and sends one notification. The printer's
**General** tab then says "Another printer answers at" and the address, with
two buttons. Press **Change address** to enter the printer's new address, then
press **Save & Apply**. If the printer is the same one, for example with a new
mainboard, press **It's the same printer**. To keep this from happening, give
each printer a fixed address in the router's settings.

The guide has more about standalone: see
[Standalone](guide.md#standalone-off-the-printer).

## Away from home with Tailscale

Tailscale is a private network between your own devices. With it,
Pushraker can make your printers' web pages and cameras reachable from
anywhere, through the computer Pushraker runs on. See
[Tailscale](tailscale.md).

## Settings set by hand

Three of Pushraker's settings aren't on the settings page. They are set
in a file, `pushraker.conf`, in Pushraker's data folder (written
`<data>` on this page; `~/pushraker-data` with pip, the
`pushraker-data` volume with Docker). Pushraker reads the file whenever
a setting is used, so no restart is needed.

```ini
[pushraker]
# countdown: 3        # seconds before a confirmation's red button works (Reset, Remove, Restore); 0: none
allowed_hosts: pushraker.example.com   # names besides the local ones that may open Pushraker (a reverse proxy's), comma-separated
trusted_proxies: 192.168.1.5            # a reverse proxy's IP address, comma-separated
```

- `countdown` is the number of seconds you must wait before the red
  button in a confirmation window (Reset, Remove, Restore) can be
  pressed. The default is 3. To change it, delete the `#` and the space
  after it, and write another number (0 to 60). With 0 there is no wait.
- `allowed_hosts` lists more names under which Pushraker's settings page
  may be opened. You need it only when you open Pushraker by several
  names of your own: for one name, enter it under **Pushraker › General ›
  Address** (see
  [Opening Pushraker by a name of your own](guide.md#opening-pushraker-by-a-name-of-your-own)).
- `trusted_proxies` is for a reverse proxy, a web server through which you
  open Pushraker. Write the proxy's IP address, or its network (for
  example `172.17.0.0/16`), as Pushraker sees it. Pushraker holds logins
  back after 5 wrong passwords from one address. Without this setting,
  everyone who comes through the proxy counts as one address, so somebody
  else's wrong passwords can keep you from logging in. With it, each
  visitor is counted separately. The proxy must send the
  `X-Forwarded-For` header, which most do.

Each printer's own settings file has the same name, `pushraker.conf`,
but is in the folder `<data>/printers/<id>/config/`. See
[Configuration file](configuration-file.md).

The file `standalone.json` in the data folder is Pushraker's own record
of the printers and the password. Don't edit it.
