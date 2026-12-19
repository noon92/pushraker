[Pushraker](../README.md) › [Installation](installation.md) › Standalone

# Installing Pushraker standalone

Standalone, Pushraker runs on another computer and watches your printers
over the network, through each printer's Moonraker. One install can watch
several printers, of any mix of models.

- Nothing is installed on the printers, and no SSH access is needed.
- The computer has to be on whenever you want notifications: a Raspberry
  Pi, a NAS, a home server, an always-on Mac or PC.
- It needs to reach each printer's Moonraker (its IP address, usually
  port 7125).
- It downloads only what your printers need: the Moonraker connector
  with the first printer you add, and each printer's harness with it.

On the printer itself instead: [Installation](installation.md).

## With Docker

Docker runs on Linux, a Raspberry Pi, a NAS, or a Mac or PC (Docker
Desktop, OrbStack).

```sh
docker build -t pushraker https://github.com/noon92/pushraker.git
docker run -d --name pushraker --network host -v pushraker-data:/data \
    --restart unless-stopped pushraker
```

- Settings and the log (`pushraker.log`) live in the `pushraker-data`
  volume: they survive updates.
- **Docker Desktop (Mac, Windows):** use `-p 4665:4665` instead of
  `--network host`. Bambu Lab printers are then added by IP address.
- **Another port:** add `python -m pushraker standalone --port 8080` at
  the end of `docker run` (with `-p`: `-p 8080:4665` instead). The page's
  Port field is off in Docker.
- **Update:** run the same two commands again, after
  `docker rm -f pushraker`.

## With pip

On a computer with Python 3.9 or newer:

```sh
pip install "pushraker[standalone]"
python -m pushraker standalone
```

- `standalone` runs Pushraker's own web server, watching printers over
  the network. On the printer itself, `python -m pushraker install` is the
  command instead: [Installation](installation.md).
- Settings and the log (`pushraker.log`) live in `~/pushraker-data`
  (`--data` to change it).
- `--port` sets the port (4665 by default).
- To keep it running after you log out, run it as a service (systemd on
  Linux), the way you would any other program.
- **Update:** `pip install --upgrade "pushraker[standalone]"`, then
  restart it.

## Away from home with Tailscale

To open your printers from anywhere through this computer: [Tailscale](tailscale.md).

## Settings set by hand

Pushraker's own settings, for every printer, are in
`<data>/pushraker.conf` (the same name as each printer's settings file;
those are in `<data>/printers/<id>/config/`). Pushraker reads it when a
setting is used: no restart.

```ini
[pushraker]
countdown: 3          # seconds before a confirmation's red button works (Reset, Remove, Restore); 0: none
allowed_hosts: pushraker.example.com   # names besides the local ones that may open Pushraker (a reverse proxy's), comma-separated
```

Any name that isn't local and isn't listed gets "Unknown host name".
(`standalone.json` is Pushraker's own record of the printers and the
password: not for editing.)

## Adding your printers

Open `http://<that computer>:4665/`.

1. **Scan** lists the printers on your network under **Found printers…**.
   Pick one, or choose **Manually enter IP address**, type it and press
   **Test**.
2. **Printer harness:** **Detect automatically**, or the one found once
   tested. Choose another, or **None** for the generic connector.
   [experimental]: written for that model, not yet tested on one.
3. **Klipper:** **Authentication** only if the printer asks for it (an API
   key, or a user name and password). **Bambu Lab:** its **access code**
   ([Bambu Lab](printers/bambu-lab.md)).
4. **Add printer**, then **Save & Apply**. For each new Klipper printer,
   you're asked whether to add its [macros](guide.md#print-end-macros).
   **Bambu Lab:** in the slicer (Bambu Studio, Orca), **Printer settings ›
   Machine G-code › Machine end G-code**, add this as the first line:

   ```
   M1002 gcode_claim_action : 199 ; pushraker: print done
   ```

   With this line, the Print complete picture is taken before the
   printer parks. Files sliced before the change don't have it.
5. Each printer then has its own settings, in the list on the left. Add
   a destination under **Destinations**, as in the
   [guide](guide.md#setup). A printer's **General** tab can change its
   **Printer harness** later.

More: [Standalone](guide.md#standalone-off-the-printer) in the guide.
