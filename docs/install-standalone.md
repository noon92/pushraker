[Pushraker](../README.md) › [Installation](installation.md) › On another computer

# Installing on another computer (standalone)

Standalone means that Pushraker runs on a computer of yours instead of on
a printer, and watches your printers over your network. One install can
watch several printers, of any mix of models, and nothing is installed on
the printers.

- [What you need](#what-you-need)
- **Install,** in one of these two ways
  - [With Docker](#with-docker): on Linux, a Raspberry Pi, a NAS, a Mac or
    Windows
  - [With pip](#with-pip): on Linux, a Raspberry Pi or a Mac, without
    Docker
- **Then**
  - [Open Pushraker](#open-pushraker)
  - [Add your printers](#add-your-printers)
- **Afterwards**
  - [Starting Pushraker with the computer](#starting-pushraker-with-the-computer)
    (pip)
  - [Updating](#updating)
  - [Another port or folder](#another-port-or-folder)

To install Pushraker on a Klipper printer itself instead, see
[Installing on a Klipper printer](install-klipper.md).

## What you need

- **A computer that is on whenever you want notifications.** A Raspberry
  Pi, a NAS, a home server or a Mac or PC that is always on will do.
- **The computer and the printers on the same network.** The computer must
  be able to reach each printer. For a Klipper printer, that means the
  printer's Moonraker (the program that lets other software talk to
  Klipper), usually on port 7125.

You don't need to log in to the printers. Pushraker downloads the part that
knows your printer's model, its harness, when you add the first printer
that needs it.

## With Docker

Docker is a program that runs software in self-contained packages.

**On Linux, a Raspberry Pi or a NAS,** run this command in a terminal on that
computer. It downloads Pushraker and starts it:

```sh
docker run -d --name pushraker --network host -v pushraker-data:/data \
    --restart unless-stopped ghcr.io/noon92/pushraker
```

A Raspberry Pi needs the 64-bit version of its system. On a 32-bit system,
download and build Pushraker first, with
`docker build -t pushraker https://github.com/noon92/pushraker.git`, and write
`pushraker` in place of `ghcr.io/noon92/pushraker` at the end of the command.

<a id="docker-compose"></a>**With Docker Compose,** or an app that takes a
compose file (Portainer, for example), use this file instead:

```yaml
services:
  pushraker:
    image: ghcr.io/noon92/pushraker
    container_name: pushraker
    network_mode: host
    volumes:
      - pushraker-data:/data
    restart: unless-stopped
volumes:
  pushraker-data:
    name: pushraker-data
```

**On Windows or a Mac:**

1. Install
   [Docker Desktop for Windows ↗](https://docs.docker.com/desktop/setup/install/windows-install/)
   or
   [Docker Desktop for Mac ↗](https://docs.docker.com/desktop/setup/install/mac-install/),
   start Docker Desktop and accept its terms.
2. Open PowerShell on Windows, or Terminal on a Mac.
3. Copy this command and run it. It downloads Pushraker and starts it:

   ```sh
   docker run -d --name pushraker -p 4665:4665 -v pushraker-data:/data --restart unless-stopped ghcr.io/noon92/pushraker
   ```

4. In Docker Desktop, open **Settings › General** and tick **Start Docker
   Desktop when you sign in to your computer**. Pushraker only runs while
   Docker Desktop is running.

Your settings are kept in the Docker volume `pushraker-data`, so they
survive updates.

This installs the newest finished version. To install a beta version, write
`ghcr.io/noon92/pushraker:beta` in place of `ghcr.io/noon92/pushraker`.

**Next:** [open Pushraker](#open-pushraker).

## With pip

pip is the program that installs Python software. On a Raspberry Pi, or
another computer with Debian or Ubuntu, copy this whole command and run
it. The computer needs Python 3.9 or newer. On a Mac or another kind of
Linux, leave out the first line. On Windows, use Docker.

```sh
sudo apt install -y python3-venv && \
python3 -m venv ~/pushraker-env && \
~/pushraker-env/bin/pip install "pushraker[standalone]" && \
~/pushraker-env/bin/python -m pushraker standalone
```

- The last line starts Pushraker. To start Pushraker later, run only that
  line. (`python -m pushraker install` is a different command: it installs
  Pushraker [on a printer](install-klipper.md).)
- Started this way, Pushraker stops when you log out of the computer or the
  computer restarts. To keep Pushraker running, do the steps in
  [Starting Pushraker with the computer](#starting-pushraker-with-the-computer).
- Your settings are kept in the folder `~/pushraker-data`.
- pip also installs the newest finished version of Tornado, the library that
  Pushraker's web page runs on.
- pip installs the newest finished version. To install a beta version, add
  `--pre` after `pip install`. If the last line answers "invalid choice:
  'standalone'", the newest finished version is older than version 0.5, the
  first one that can run standalone: run the command again with `--pre`.
- The command installs Pushraker in a folder of its own,
  `~/pushraker-env`, together with a copy of Python. Debian, Ubuntu and
  Raspberry Pi OS don't allow pip to install software outside such a folder
  ("externally managed environment").

## Open Pushraker

Pushraker's settings page is at `http://<computer>:4665/`, with the IP
address of the computer that Pushraker runs on in place of `<computer>`,
for example `http://192.168.1.30:4665/`. Open it in a browser on any device
in your network.

To find the computer's IP address:

- **Windows:** run `ipconfig` in PowerShell. It is the number after **IPv4
  Address**.
- **Mac:** open **System Settings › Network**, choose your connection and
  press **Details**.
- **Linux or a Raspberry Pi:** run `hostname -I`. It is the first number.
- **A NAS:** it is the number in the address you open the NAS with.

<a id="adding-your-printers"></a>

## Add your printers

Know two things first:

- Open Pushraker at the computer's IP address, also on that computer
  itself. At `localhost`, Pushraker can't look for printers on your network
  (**Scan**).
- With Docker Desktop (Windows or a Mac), **Scan** doesn't find Bambu Lab
  printers. Add them by their IP address.

**Next:** [add a printer](manage-printers.md#adding-a-printer), then
[get your first notification](guide.md#setup).

## Starting Pushraker with the computer

With Docker, Pushraker starts by itself. With pip, on a Raspberry Pi or
another computer with Debian or Ubuntu, Pushraker can run as a service: a
program that the computer starts by itself and keeps running when nobody is
logged in.

1. If Pushraker is running in the terminal, stop it with Ctrl+C.
2. Copy this whole command and run it, logged in as the user who installed
   Pushraker. It writes the service's file, then starts Pushraker now and
   at every start of the computer.

   ```sh
   sudo tee /etc/systemd/system/pushraker.service > /dev/null <<EOF && \
   sudo systemctl daemon-reload && \
   sudo systemctl enable --now pushraker
   [Unit]
   Description=Pushraker
   Wants=network-online.target
   After=network-online.target

   [Service]
   User=$USER
   ExecStart=$HOME/pushraker-env/bin/python -m pushraker standalone
   Restart=on-failure
   RestartSec=10

   [Install]
   WantedBy=multi-user.target
   EOF
   ```

3. Run `systemctl status pushraker`. It says "active (running)". Press Q
   to leave it.

If you start Pushraker with `--port` or `--data`, add them after
`standalone` in the line that starts with `ExecStart`. To take the service
away again, run `sudo systemctl disable --now pushraker`.

## Updating

Your settings are kept when you update. [Updates](updates.md) says how
Pushraker tells you about a new version.

**With Docker:**

1. Run `docker pull ghcr.io/noon92/pushraker`, which downloads the new version.
   Write the name as it is at the end of your install command, for example
   `ghcr.io/noon92/pushraker:beta`. On a 32-bit system, run the `docker build`
   command again instead. A new finished version of Tornado, the library that
   Pushraker's web page runs on, is in the downloaded image usually within a
   day.
2. Run `docker rm -f pushraker`, which stops the old version and removes it.
   Your settings are kept.
3. Run the same command as when you installed Pushraker, with any options you
   added.

If you installed version 0.5.0b3 or earlier with `docker build`, use the
[install command](#with-docker) from now on; your settings are kept.

**With Docker Compose,** run `docker compose pull`, then
`docker compose up -d`, in the folder of the compose file.

**With pip,** press **Update to** followed by the version number, under
**Pushraker › About**. If the new version can't start, Pushraker goes back
to the version you had. The update also installs the newest finished version
of Tornado, the library that Pushraker's web page runs on. You can also run
`~/pushraker-env/bin/pip install --upgrade "pushraker[standalone]" tornado`, then
restart Pushraker (as a service: `sudo systemctl restart pushraker`).

**If the power went out during an update with pip and Pushraker no longer
starts,** copy this whole command and run it. It puts back the version you
had, which Pushraker keeps in the folder `pushraker.before` until the new
version works. Then start Pushraker again.

```sh
cd ~/pushraker-env/lib/python3*/site-packages && \
ls pushraker.before/pushraker/__main__.py && \
(cd pushraker.before && ls -d *) | while read -r x; do
    case "$x" in
        *-*.dist-info)
            find . -maxdepth 1 -name "${x%%-*}-*.dist-info" -exec rm -rf {} +;;
        *) rm -rf "$x";;
    esac
done && \
mv pushraker.before/* . && \
rm -rf pushraker.before
```

If the command answers "No such file or directory", there is no version to
put back. Run `python3 -m venv --clear ~/pushraker-env`, then the install
command under [With pip](#with-pip). Your settings are kept.

## Another port or folder

- **Another port, with Docker:** on Linux, add
  `python -m pushraker standalone --port 8080` at the end of the
  `docker run` command (8080 is an example). On Windows or a Mac, change
  `-p 4665:4665` to `-p 8080:4665` instead. In Docker, the **Port** field on
  Pushraker's settings page can't be changed.
- **Another port, with pip:** add `--port` and a number after `standalone`.
- **Another folder for the settings, with pip:** add `--data` and a folder
  after `standalone`.

**Pushraker's log:** with Docker, run `docker logs pushraker`. With pip, it
is the file `pushraker.log` in the folder `~/pushraker-data`.

In a new install, Pushraker runs inside Docker as a user of its own and not
as root (the administrator). An install made with an earlier version keeps
running as root, because its settings belong to root.

## Sections on other pages

- <a id="settings-set-by-hand"></a>[Settings set by hand](configuration-file.md)
  (`countdown`, `allowed_hosts` and `trusted_proxies`)
- <a id="away-from-home-with-tailscale"></a>[Away from home with Tailscale](tailscale.md)
