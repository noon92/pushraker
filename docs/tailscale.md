[Pushraker](../README.md) › [Guide](guide.md) › Tailscale

# Tailscale

[Tailscale ↗](https://tailscale.com/) is a service that joins your own
devices (phone, computers) into a private network, called a tailnet, so
that they can reach each other from anywhere as if they were at home.

Normally, every device you want to reach needs Tailscale installed, and
most printers can't run it. Pushraker solves this when it runs
standalone: the computer Pushraker runs on passes your phone's
connections on to the printers. You can then open each printer's web
page and camera from anywhere, and the buttons on your notifications
work away from home. Nothing is installed on the printers, and your
router's settings don't change.

This page explains how to set this up, on the **Pushraker › Tailscale**
tab (standalone only).

Each printer gets a Tailscale name made from its address on your
network and a site number, for example `192-168-0-215-via-72`. In this
example the printer's address is 192.168.0.215 and the **site number**
is 72. The site number tells your printers apart from devices with the
same addresses on another network, such as a friend's Wi-Fi.

## Before you start

Do these steps on the computer Pushraker runs on.

1. Install [Tailscale ↗](https://tailscale.com/download), version
   1.102.3 or newer, and sign in.
2. Turn on **MagicDNS**, the Tailscale feature that makes the printers'
   Tailscale names work. Open the **DNS** tab of Tailscale's
   [admin console ↗](https://login.tailscale.com/admin/dns) and turn
   **MagicDNS** on.
3. On Linux only, allow the computer to pass connections on (this is
   called forwarding, and Linux has it turned off at first). Run:
   ```
   echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-tailscale.conf
   echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
   sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
   ```

## Set it up

Open **Pushraker › Tailscale**. The tab lists your printers and the
steps below.

1. Install Tailscale, as described in
   [Before you start](#before-you-start).
2. Tick the printers you want to reach from outside your network. The
   computer must now tell Tailscale that it can reach those printers;
   Tailscale calls this advertising routes. The tab shows one of two
   things:
   - **If the tab shows a command,** Pushraker can't control Tailscale
     on this computer itself (this is the case in Docker on a Mac, for
     example). Press **Copy**, paste the command into a terminal on this
     computer, and press Enter. On Linux, put `sudo` before each
     `tailscale` in the command. The command adds the printers to the
     routes this computer already advertises, changes nothing else, and
     then lists the routes that are advertised.
   - **If the tab shows no command,** press **Save & Apply**. Pushraker
     advertises the routes itself.
3. Approve the routes. Tailscale doesn't use advertised routes until you
   approve them. Open Tailscale's
   [Machines ↗](https://console.tailscale.com/admin/machines) page,
   click this computer's name, then **Subnets › Review**, and approve
   the routes that the Pushraker tab lists.
4. Press **Test**. Pushraker checks that each ticked printer answers at
   its Tailscale address. The computer that advertises the routes can't
   always reach them itself, so the test can fail although everything
   works. In that case, press **Check from phone** on a phone that has
   Tailscale. If the printer's web page opens on the phone, the setup
   works.
5. Optionally, press **Use as remote access IP**. Pushraker then enters
   each printer's Tailscale name as its **Remote access IP or
   hostname**, so that the buttons on your notifications open the
   printers from anywhere. See
   [Buttons/links](buttons-links.md#away-from-the-printers-network).

Repeat steps 2 and 3 whenever you tick or untick a printer, or a
printer's address on your network changes. When you untick a printer,
its route disappears from the list in Tailscale's admin console.

## Not reached from the phone either

If a printer's page doesn't open on the phone, check these causes:

- The routes aren't approved yet (step 3 above).
- MagicDNS is off.
- On Linux, forwarding isn't on
  ([Before you start](#before-you-start), step 3).
- The printer is on a different network from this computer (another
  home or site, which this computer only reaches through another
  Tailscale device). Run Pushraker on a computer on the printer's own
  network instead, with a site number of its own.

## See what this computer advertises

This command lists the routes this computer advertises, or prints
"none":

```
tailscale debug prefs | awk '/"AdvertiseRoutes": *null/{exit} /"AdvertiseRoutes"/{f=1} f{print} f&&/\]/{exit}' | grep -oE '[0-9a-f:.]+/[0-9]+' | grep -vxE '0\.0\.0\.0/0|::/0' || echo none
```

The routes for your printers start with `fd7a:115c:a1e0:b1a:`.

## Approve them without the admin console

Tailscale can approve the printers' routes automatically, so that you
can skip step 3 each time. In the admin console, open **Access
controls** and add this inside the outermost `{ }`, with your own
Tailscale login in place of `you@example.com`:

```
"autoApprovers": {
  "routes": {
    "fd7a:115c:a1e0:b1a::/64": ["you@example.com"]
  }
},
```

## Docker

When Pushraker runs in Docker, it can only control Tailscale if it is
given access to the computer's Tailscale.

- **On Linux,** add `-v /var/run/tailscale:/var/run/tailscale` to the
  `docker run` command. Pushraker can then advertise the routes itself.
- **On a Mac or a Windows computer,** Docker can't reach the computer's
  Tailscale. Use the command that the tab shows.

## The site number

Pushraker picks a site number at random (between 100 and 65535) the
first time it starts, and keeps it. If you change it, the new number is
saved with **Save & Apply**, like the ticked printers.

Change the site number only if another install of Pushraker on your
tailnet uses the same one. Every printer's Tailscale name changes with
the site number.

For the technical background, see Tailscale's documentation on
[4via6 subnet routers ↗](https://tailscale.com/kb/1201/4via6-subnets),
the feature this is built on.
