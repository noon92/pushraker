[Pushraker](../README.md) › [Guide](guide.md) › Tailscale

# Tailscale

Open your printers' web pages and cameras from anywhere, through the
computer Pushraker runs on. No Tailscale on the printers, no router
settings. Standalone only.

Each printer gets a Tailscale name, like `192-168-0-215-via-72`. The
number at the end is your **site number**: it keeps your printers apart
from the same addresses on another network, like a friend's Wi-Fi.

## Before you start

On the computer Pushraker runs on:

1. Install [Tailscale ↗](https://tailscale.com/download), version
   1.102.3 or newer, and sign in.
2. In Tailscale's [admin console ↗](https://login.tailscale.com/admin/dns),
   **DNS** tab: turn **MagicDNS** on.
3. Linux only: allow forwarding. Run:
   ```
   echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/99-tailscale.conf
   echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
   sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
   ```

## Set it up

**Pushraker › Tailscale** walks you through it:

1. Install Tailscale (Before you start).
2. Tick the printers to reach from outside. Then:
   - **A command is shown** (Pushraker can't reach Tailscale, as in Docker
     on a Mac): press **Copy**, paste it in Terminal on this computer, press
     Enter. On Linux, put `sudo` before each `tailscale`. It adds the
     printers to what the computer already advertises (nothing else
     changes) and lists what's advertised now.
   - **No command:** Save & Apply. Pushraker advertises them.
3. Open Tailscale's [Machines ↗](https://console.tailscale.com/admin/machines)
   page, click this computer's name, then **Subnets › Review**. Approve the
   routes the tab lists.
4. Press **Test**: Pushraker checks each ticked printer answers on its
   Tailscale address. **Not reached?** The computer advertising the routes
   doesn't always reach them itself: tap **Check from phone** on a phone
   with Tailscale. The printer's page opening there means it works.
5. Optional: **Use as remote access IP**. The notifications' buttons then
   open the printers from anywhere.

Ticked or unticked a printer, or a printer's address changed? Do steps 2
and 3 again. An unticked printer's route leaves the list in the admin
console.

## Not reached from the phone either

- The routes aren't approved yet (step 3).
- MagicDNS is off.
- Linux: forwarding isn't on (Before you start, step 3).
- The printer is on another network than this computer (another site,
  reached through another Tailscale router): set this up on a computer on
  the printer's own network instead, with its own site number.

## See what this computer advertises

```
tailscale debug prefs | awk '/"AdvertiseRoutes": *null/{exit} /"AdvertiseRoutes"/{f=1} f{print} f&&/\]/{exit}' | grep -oE '[0-9a-f:.]+/[0-9]+' | grep -vxE '0\.0\.0\.0/0|::/0' || echo none
```

The printers' routes start with `fd7a:115c:a1e0:b1a:`.

## Approve them without the admin console

In the admin console's **Access controls**, add this inside the outer
`{ }`, with your Tailscale login:

```
"autoApprovers": {
  "routes": {
    "fd7a:115c:a1e0:b1a::/64": ["you@example.com"]
  }
},
```

## Docker

On Linux, add `-v /var/run/tailscale:/var/run/tailscale` to the `docker
run` command: Pushraker then reaches Tailscale and shows **Advertise
routes**. On a Mac or Windows computer, Docker can't reach Tailscale: use
the command.

## The site number

Pushraker picks one at random (100 to 65535) when it first starts, and
keeps it. It's saved with Save & Apply, like the ticks.
Change it only if another Pushraker on your tailnet uses the same one:
every printer's name changes with it.

(How it works: Tailscale's [4via6 routes ↗](https://tailscale.com/kb/1201/4via6-subnets).)
