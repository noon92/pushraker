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

Reach each printer's web page and camera from anywhere on your
[tailnet ↗](https://tailscale.com/), through the computer Pushraker runs
on: no Tailscale on the printer, no router settings, no proxy. Each
printer gets a Tailscale name, like `192-168-0-215-via-7`, that never
mixes it up with another network's `192.168.0.215` (a friend's Wi-Fi).
(Tailscale's [4via6 routes ↗](https://tailscale.com/kb/1201/4via6-subnets).)

Once, on that computer:

1. Install [Tailscale ↗](https://tailscale.com/download), 1.102.3 or
   newer, and sign in. Turn **MagicDNS** on (Tailscale's admin page, DNS).
2. Linux only: allow forwarding:
   `echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-tailscale.conf && echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf && sudo sysctl -p /etc/sysctl.d/99-tailscale.conf`
3. Docker on Linux: add `-v /var/run/tailscale:/var/run/tailscale` to
   `docker run`, so Pushraker can reach Tailscale. (Without it, or on a
   Mac or Windows computer, Pushraker shows the command to run instead.)

Then **Pushraker › General › Away from home (Tailscale)**:

- **Advertise routes:** this computer becomes each printer's route on the
  tailnet. Approve them in Tailscale's admin page (Machines › this
  computer › Subnets), or have them approved by themselves with an
  `autoApprovers` rule in the tailnet's policy:
  `"autoApprovers": {"routes": {"fd7a:115c:a1e0:b1a::/64": ["you@example.com"]}}`.
- **Use as UI links:** each printer's UI link becomes its Tailscale name
  (its port kept). Its Live Camera, Spoolman and Custom URL links on the
  old address follow.
- **Site number:** part of every name (`…-via-7`). Each home network on
  your tailnet with its own Pushraker needs a different one.

The phone needs Tailscale on, and routes accepted (on by default on
phones; Linux: `tailscale set --accept-routes`).

## Settings set by hand

Pushraker's own settings, for every printer, are in
`<data>/pushraker.conf` (the same name as each printer's settings file;
those are in `<data>/printers/<id>/config/`). Pushraker reads it when a
setting is used: no restart.

```ini
[pushraker]
countdown: 5          # seconds before a confirmation's red button works (Reset, Remove, Restore); 0: none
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
