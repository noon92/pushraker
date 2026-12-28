[Pushraker](../README.md) › [Guide](guide.md) › Open Pushraker and your printers away from home

# Open Pushraker and your printers away from home

Notifications reach your phone wherever you are, but their buttons, your
printers' pages and Pushraker's own page only open at home, until you set
up a way in. This page explains how to do that with
[Tailscale ↗](https://tailscale.com/), and the settings for Pushraker's
own address and password.

- [What Tailscale does](#what-tailscale-does)
- [Before you start](#before-you-start): install Tailscale
- [Open Pushraker away from home](#open-pushraker)
- [Open your printers away from home](#set-it-up)
  - [When a printer's address changes](#when-a-printers-address-changes)
  - [If a printer doesn't open on your phone](#if-a-printer-doesnt-open-on-your-phone)
  - [The site number](#the-site-number)
  - [Approve routes automatically](#approve-routes-automatically)
  - [See what this computer advertises](#see-what-this-computer-advertises)
- [Pushraker's address, port and password](#address-port-and-password)
- ["Unknown name": open Pushraker by a name of your own](#opening-pushraker-by-a-name-of-your-own)

Pushraker installed on a printer has no **Tailscale** tab. There, set
**Remote access IP or hostname** to a name that works from anywhere: see
[Buttons on notifications](buttons-links.md#away-from-the-printers-network).

## What Tailscale does

Tailscale is a service that joins your own devices (phone, computers) into
a private network, called a tailnet, so that they can reach each other from
anywhere as if they were at home. Your router's settings don't change.

Normally, every device you want to reach needs Tailscale installed, and
most printers can't run it. Pushraker solves this when it runs
standalone: the computer Pushraker runs on passes your phone's
connections on to the printers. You can then open each printer's web
page and camera from anywhere, and the buttons on your notifications
work away from home. Nothing is installed on the printers.

## Before you start

1. Install [Tailscale ↗](https://tailscale.com/download), version
   1.102.3 or newer, on the computer Pushraker runs on, and sign in.
2. Install Tailscale on your phone, and sign in with the same account.
3. Turn on **MagicDNS**, the Tailscale feature that makes
   Tailscale's names work. Open the **DNS** tab of Tailscale's
   [admin console ↗](https://login.tailscale.com/admin/dns) and turn
   **MagicDNS** on.
4. On Linux only, allow the computer to pass connections on (this is
   called forwarding, and Linux has it turned off at first). Run:
   ```
   echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-tailscale.conf
   echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
   sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
   ```
5. If Pushraker runs in Docker on Linux, add
   `-v /var/run/tailscale:/var/run/tailscale` to the `docker run` command,
   and run it again as for an [update](updates.md#how-to-update). Pushraker can then control the computer's Tailscale.
   In Docker on a Mac or a Windows computer it can't: use the command that
   the **Tailscale** tab shows.

<a id="open-pushraker"></a>

## Open Pushraker away from home

This is for Pushraker running standalone.

1. On Tailscale's [Machines ↗](https://console.tailscale.com/admin/machines)
   page, find the computer Pushraker runs on. Its full name looks like
   `my-pi.tail1234.ts.net`.
2. On your phone, with Tailscale on, open `http://`, that name and
   `:4665`, for example `http://my-pi.tail1234.ts.net:4665`. If you changed
   Pushraker's port, use yours.
3. In Pushraker, enter the same name under **Pushraker › General ›
   Address**, without `http://` and the port, then press **Save & Apply**.
   The buttons that open Pushraker, such as **Mute this print** and
   **Maintenance**, then work away from home too. From then on, a phone or
   computer needs Tailscale for these buttons at home as well.
4. Anyone on your tailnet or your home network can open Pushraker's page.
   If others use these networks, set a
   [password](#address-port-and-password).

<a id="set-it-up"></a>

## Open your printers away from home

Each printer gets a Tailscale name made from its address on your
network and a site number, for example `192-0-2-215-via-72`. In this
example the printer's address is 192.0.2.215 and the
[site number](#the-site-number) is 72.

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

Repeat steps 2 and 3 whenever you tick or untick a printer. When you untick
a printer, its route disappears from the list in Tailscale's admin console.

### When a printer's address changes

A printer's Tailscale name is made from its address on your network, so a
new address gives it a new name. After you
[enter the new address](manage-printers.md#new-address), repeat steps 2, 3
and 5.

### If a printer doesn't open on your phone

Check these causes:

- The routes aren't approved yet (step 3 above).
- MagicDNS is off.
- On Linux, forwarding isn't on
  ([Before you start](#before-you-start), step 4).
- The printer is on a different network from this computer (another
  home or site, which this computer only reaches through another
  Tailscale device). Run Pushraker on a computer on the printer's own
  network instead, with a site number of its own.

### The site number

The site number tells your printers apart from devices with the same
addresses on another network, such as a friend's Wi-Fi.
Pushraker picks a site number at random (between 100 and 65535) the
first time it starts, and keeps it. If you change it, the new number is
saved with **Save & Apply**, like the ticked printers.

Change the site number only if another install of Pushraker on your
tailnet uses the same one. Every printer's Tailscale name changes with
the site number.

### Approve routes automatically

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

### See what this computer advertises

This command lists the routes this computer advertises, or prints
"none":

```
tailscale debug prefs | awk '/"AdvertiseRoutes": *null/{exit} /"AdvertiseRoutes"/{f=1} f{print} f&&/\]/{exit}' | grep -oE '[0-9a-f:.]+/[0-9]+' | grep -vxE '0\.0\.0\.0/0|::/0' || echo none
```

The routes for your printers start with `fd7a:115c:a1e0:b1a:`.

For the technical background, see Tailscale's documentation on
[4via6 subnet routers ↗](https://tailscale.com/kb/1201/4via6-subnets),
the feature this is built on.

<a id="address-port-and-password"></a>

## Pushraker's address, port and password

These three settings are under **Pushraker › General** (standalone
only).

- **Address** is the address you open Pushraker with, without the port.
  Pushraker uses it for links that lead back to Pushraker, such as the
  Mainsail sidebar link. A name entered as the address can also be used to
  open Pushraker (see
  [Opening Pushraker by a name of your own](#opening-pushraker-by-a-name-of-your-own)).
- **Port** is the port of Pushraker's settings page, 4665 unless you
  change it. When Pushraker runs in Docker, the port is set by the
  `docker run` command instead
  (see [With Docker](install-standalone.md#with-docker)).
- **Password** protects Pushraker's settings page. No password is asked
  for until you tick **Use a password** and enter one. **Log out** signs
  out every browser. After 5 wrong passwords in a row from one network
  address, each further login from that address is held back a little
  longer (5 seconds at most), until the right password is entered. If you
  open Pushraker through a reverse proxy, set
  [`trusted_proxies`](configuration-file.md#settings-set-by-hand):
  otherwise everyone who comes through the proxy counts as one address.

<a id="forgotten-password"></a>

### If you forgot the password

The password is only stored in a form that can't be read back. You can remove
it on the computer that Pushraker runs on, and then set a new one. Everything
else stays as it is.

**With Docker,** run these three commands, one after the other. If your own
`docker run` command has another volume, another name for Pushraker or another
image at its end (for example `ghcr.io/noon92/pushraker:beta`), change them
here too.

```sh
docker stop pushraker
docker run --rm --network host -v pushraker-data:/data ghcr.io/noon92/pushraker python -m pushraker standalone --remove-password
docker start pushraker
```

**With pip,** stop Pushraker, run
`~/pushraker-env/bin/python -m pushraker standalone --remove-password`, then
start Pushraker again. If Pushraker runs as a service, stop it with
`sudo systemctl stop pushraker` and start it with
`sudo systemctl start pushraker`.

Then open Pushraker: it no longer asks for a password. Set a new one under
**Pushraker › General**.

<a id="opening-pushraker-by-a-name-of-your-own"></a>

## "Unknown name": open Pushraker by a name of your own

Pushraker opens by any IP address, by a name on your own network (such as
`printer.local` or `printer`), by a Tailscale name, and by any name over
`https://` in a browser from 2023 or later. A web page that says
**Unknown name** means that you opened Pushraker over `http://` by another
kind of name, for example `printer.example.com`, or over `https://` in an
older browser (an iPhone or iPad before iOS 16.4), which doesn't tell
Pushraker that it used `https://`. Pushraker stays closed under such a
name until you enter it, because a harmful website could otherwise use a
name of its own to reach Pushraker through your browser.

To use the name:

1. Open Pushraker by its IP address. The **Unknown name** page shows the
   address when Pushraker knows it.
2. On a printer, open the printer's **General** tab and enter the name
   under **Remote access IP or hostname**. The Web UI and Live Camera
   buttons of notifications then open this name too. With standalone,
   enter the name under **Pushraker › General › Address**.
3. Press **Save & Apply**.

On a printer, a name listed under `cors_domains` or `allowed_hosts` in
`moonraker.conf` works too. With standalone, more names can be listed in
[`allowed_hosts`](configuration-file.md#settings-set-by-hand).
Notifications, incoming webhooks, the **Mute this print** button and other
programs (Home Assistant, for example) work under every name. The
Shortcuts app on an iPhone or iPad counts as a browser: for anything but
an incoming webhook, use the IP address or a name that Pushraker knows.
