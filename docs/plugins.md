[Pushraker](../README.md) › [Guide](guide.md) › Plugins

# Plugins and harnesses

Plugins add support for hardware (MMUs, dryers) or software
(HelixScreen, FFmpeg). Install them under **Pushraker › Plugins and harnesses**.

- **Detected** under a plugin's button: Pushraker sees its hardware.
- **Not detected:** it doesn't. You can install it anyway.
- Nothing is installed unless you choose it.
- The banner at the top says when a printer has hardware a plugin
  supports and the plugin isn't installed, or (standalone) is installed
  but not added to that printer, or an update is available; its link
  opens Plugins with the button to use glowing. Closed, it stays closed
  until Check for updates.
- A plugin is **installed** in Pushraker, and **added** to (or
  **removed** from) each printer it's for.
- A plugin with a web page of its own (BMCU, multiACE): under each
  printer it's added to, Settings shows **Web UI:** its link there, the
  one button 3's **Automatic** opens. The default is the plugin's own
  place at that printer's **General › Remote access IP or hostname**.
  **Edit** types another (a Tailscale name, say); **Back to default**
  undoes it. Saved at Save & Apply.
- **Settings** beside an installed plugin: its printers (on a printer:
  that printer), each with **Add** or **Remove** (HelixScreen: **Install**
  or **Uninstall** on the printer's screen, and **Update** when that copy
  is older); it takes effect at Save & Apply. A plugin Pushraker offered
  for hardware it found (when you added a printer, or on a printer's
  first visit after you agree to the notice) is on that printer from the
  start; an installed one is offered too when you add a printer that has
  its hardware. The button glows after the plugin is installed: a new
  plugin is on no printer until you add it to one there. **Remove** (the
  plugin from Pushraker) is in there too. A printer where the plugin's
  hardware (or HelixScreen) isn't detected says so, and the plugin can't
  be added to that printer.
- Plugins and harnesses can't be installed, updated or removed while a
  printer that uses them is printing.
- The size of each download is shown beside the version offered:
  "v1.2.5, 6.6 MB". A plugin built for each kind of computer (FFmpeg)
  names its build too: "v1.0.0 64-bit ARM, 1.5 MB", "Installed 1.0.0
  32-bit ARM v7".

## Updates

A plugin or harness can be updated without updating Pushraker.

- **Check for updates**, at the top, looks now. Pushraker also looks
  once a day (not during a print), when **Check for updates
  automatically** is on in **Pushraker › General**. Each plugin's
  Settings has its own switch.
- **Update available: 1.2.0** beside a plugin: press **Update**, then
  Save & Apply. An update that needs a newer Pushraker says so instead.
- **Pushraker updates** notifies you once for each plugin update.
- Updating a plugin never changes what's on a printer. HelixScreen's
  screen plugin is on the printer: "Snapmaker U1 has 1.4.6" means that
  printer's copy is older. Its **Update** in Settings updates it.

## Another version

To go back to an earlier version (a newer one has a bug, say):
**Settings › Install another version** for a plugin, or a harness's
**Settings**. Every version there has been is listed; choose one, then
Save & Apply.

- It's kept at that version ("Held") until you choose **Back to the
  newest** (or the newest version in the list), even when Pushraker is
  updated. Removing it forgets the choice. No update notifications for
  it meanwhile.
- A version that needs a newer Pushraker can't be chosen. One released with
  an older Pushraker says so; it may not work with yours.
- **Someone else's version** (a fork, a fix not released yet): add it
  under **Third-party plugins**, from its repository or a .zip. If it has
  the same id as one of Pushraker's, you're asked first; it then takes
  that one's place, marked **Custom**, and Pushraker doesn't check or
  update it. Removing it brings Pushraker's own back.

## Harnesses

The harnesses installed here, under the plugins, with the printers each
is for (experimental ones marked). A harness is installed by adding a
printer that uses it and removed with its last printer; from here it can
only be updated, or set to another version, the same way as a plugin. Connectors (the
part that talks to Klipper or to a Bambu Lab printer) change only with
Pushraker itself.

**Other harnesses**, folded under the list: every other harness and the
printers it's for, Stock Klipper (any printer with Klipper and
Moonraker, no harness needed) and the other Bambu Lab printers (X1, H2,
X2D, P2S: the Bambu Lab connector alone, experimental): what's supported
out of the box. Shown only; a harness comes with its printer.
- A printer with hardware a plugin is for, without the plugin: a banner
  at the top of the settings page says so, with a link to Plugins.

[multiACE](#multiace) · [AFC](#afc) · [Happy Hare](#happy-hare) · [BMCU-Klipper](#bmcu-klipper) ·
[Flashforge VDS](#flashforge-vds) · [HelixScreen](#helixscreen) ·
[Third-party plugins](#third-party-plugins) · [Updates](#updates) ·
[Another version](#another-version) · [Harnesses](#harnesses)

## multiACE

Anycubic ACE units on the Snapmaker U1's extended firmware
([multiACE ↗](https://github.com/decay71/multiACE)). Each ACE's slots
appear in notifications and templates (`mmu.ace.*`), and a slot running
out says which one. When multiACE pauses a print (feed assist stopped,
the ACE disconnected, a backup spool that didn't load), the notification
says so in plain words, with what to do.

## AFC

Box Turtle and other units run by
[Automated Filament Control (AFC Klipper Add-on) ↗](https://github.com/AFCProject/AFC-Klipper-Add-On). Lanes
loaded and unloaded, and a backup lane taking over, in notifications.
Lanes are named as in your AFC config (`mmu.afc.*`). AFC's failures (a
load that didn't reach the hub or the toolhead, a hub that won't clear,
a lane that ran out with no backup) are sent as **Error** in plain words,
in a print or out of one; once when AFC also pauses the print.

## Happy Hare

MMUs run by [Happy Hare ↗](https://github.com/moggieuk/Happy-Hare):
the Qidi Box, ERCF, Tradrack and others. Their slots (`mmu.happy_hare.*`),
the dryer in units that have one (drying done, humidity high), filament
changes during a print (**Filament change started / complete**), and
loads and unloads outside one (**Filament loaded / unloaded**). When
Happy Hare pauses a print, the notification gives its reason and what to
do; a problem outside a print is sent as **Error**.

## BMCU-Klipper

**[experimental]**: built from one U1's data so far.

BMCUs run from Klipper by
[BMCU-Klipper ↗](https://github.com/jarczakpawel/BMCU-Klipper). A BMCU on
a Bambu Lab printer runs as an AMS: no plugin.
Each BMCU's channels in notifications' texts (`mmu.bmcu.*`): material,
colour, the tool each stands for (T4 and up on a Snapmaker U1), and
whether it's loaded or empty. A new BMCU-Klipper error (a channel's
encoder failing, the BMCU disconnecting or restarting, an unload that
didn't clear) is sent as **Error**, once, in plain words with what to do.
When the printer also shows it as a fault, that's one notification, in
the BMCU's words.

## Flashforge VDS

The Flashforge VDS filament dryer through
[ff-vds ↗](https://github.com/DIEHARDave/ff-vds): drying done, faults,
not responding, humidity high. Both chambers, A and B.

## FFmpeg

Pictures from cameras that only offer RTSP: the Bambu Lab X1, H2 and P2
families, and any printer whose only camera is an `rtsp://` stream. One
install serves every printer.

- Offered when a printer's only camera is RTSP. Install it by hand for
  any other: a camera with an RTSP stream as well as another way to a
  picture lists it as a source of its own, "Main camera (RTSP)". Without
  the plugin, RTSP pictures say it's missing.
- Pushraker downloads the build for the computer it runs on: x86-64,
  64-bit ARM, 32-bit ARM v7 or v6 (Pi Zero), RISC-V 64 or MIPS. Its size
  is shown beside the version (about 2 MB).
- A small FFmpeg that only reads RTSP and RTSPS (H.264, H.265, MJPEG)
  and writes one JPEG. Built by `tools/ffmpeg/build.sh` from
  [FFmpeg ↗](https://ffmpeg.org) (LGPL 3) and
  [Mbed TLS ↗](https://www.trustedfirmware.org/projects/mbed-tls/)
  (Apache 2.0); each release's SOURCES.md links the exact sources.
- Bambu Lab printers: turn on **LAN Mode Liveview** on the printer.
- Restoring a backup made on another kind of computer installs this
  computer's build, and says so.

## HelixScreen

Pushraker's settings on the printer's touchscreen, with
[HelixScreen ↗](https://github.com/prestonbrown/helixscreen) 1.1.0 or
newer: which notifications are on, their priority, each destination on
or off, and a test.

1. Install the plugin.
2. In the plugin's Settings, **Install** beside the printer.
3. On the printer: **Settings › Plugins › Pushraker**.

First written by [DIEHARDave ↗](https://projects.die-hard.net).

## Third-party plugins

Paste a plugin's GitHub address under **Third-party plugins** and click
**Add**, or click **Upload** and choose the plugin's file. Harnesses
are added the same way. Connectors are only Pushraker's own.

⚠️ A plugin runs inside Pushraker and can read everything Pushraker can,
including your destinations' passwords and tokens. Only add plugins you
trust.

Writing one: [Writing a plugin](writing-plugins.md).
