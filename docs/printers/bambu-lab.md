[Pushraker](../../README.md) › [Installation](../installation.md) › Bambu Lab printers

# Bambu Lab printers

Pushraker sends notifications for Bambu Lab printers over your own
network, without Bambu Lab's cloud. This page explains how to add a
Bambu Lab printer and what works on it.

Pushraker was tested on an A1 mini (firmware 01.03.30), a P1S, an H2D,
an X2D and a P2S. Support for the A2L and for the X1, X1 Carbon and X1E
is experimental: it was written for those models but hasn't been tested
on one yet. For models other than the A1 and P1, see
[Other Bambu Lab printers](#other-bambu-lab-printers).

## Install

Nothing is installed on the printer. Pushraker runs standalone, on
another computer on the same network as the printer. First
[install Pushraker standalone](../install-standalone.md), with Docker
or pip.

Then add the printer, under **Add a printer** on Pushraker's
**Printers** tab:

1. Press **Scan** and choose the printer under **Found printers…**. If
   it isn't found, choose **Manually enter IP address**, type the
   printer's IP address and press **Test**. Pushraker reads the model
   and the serial number from the printer.
2. Enter the printer's **Access code**. Pushraker needs the code to
   read the printer over your network. On the printer's screen, the
   code is under **Settings › Network** (on the X1, under **Settings ›
   LAN Only**). The **Serial number** is filled in by itself. If it is
   empty, enter it: the number is on the printer's screen under
   **Settings › Device**, on the printer's label, and in Bambu Studio's
   device list.
3. Press **Add printer**, then **Save & Apply**.

You don't need to turn on the printer's LAN Only mode. Pushraker only
reads the printer's state. The one exception is the printer's light, which
Pushraker switches on and off for pictures if you choose that (see
[Light for pictures](#light-for-pictures)).

Next, [set up Pushraker](../guide.md).

## Light for pictures

Pushraker can turn on the printer's light while the camera takes a picture
for a notification, and then turn it off again. To use this, set **Turn on
light for pictures**, on the printer's **General** tab, to **Yes**. It is
set to **No** until you change it. The guide says more about
[Turn on light for pictures](../guide.md#turn-on-light-for-pictures).

This is experimental: it hasn't been tested on a Bambu Lab printer yet.

Bambu Lab's newer firmware refuses most commands from other programs. Some
owners report that the light still works, without the printer's Developer
Mode. If your printer refuses the command, its pictures are taken without
the light, and Pushraker's log says why. A diagnostics file includes the log:
see
[Adding support for your printer](../adding-support.md).

## Picture before the park

When a print finishes, the printer moves the print head away and parks
it. Pushraker can take the **Print complete** picture just before that,
while the camera still sees the print as it was printed, but the
printer has to say when. One line in the slicer does that.

In your slicer (Bambu Studio or OrcaSlicer), open **Printer settings ›
Machine G-code › Machine end G-code** and add this as the first line:

```
M1002 gcode_claim_action : 199 ; pushraker: print done
```

The line is optional. Without it, the picture is taken after the
printer has parked. Files that were sliced before you added the line
don't have it.

## What works

- **The print job:** started, paused (with the reason), resumed,
  complete and cancelled; progress, layers, and the time left, which is
  the printer's own estimate.
- **Errors and warnings,** with Bambu Lab's own text for each code (HMS
  codes, from the printer's Health Management System, and print
  errors).
- **Camera pictures,** with the printer's light turned on for them if you
  choose that (experimental, see [Light for pictures](#light-for-pictures)).
- **The model preview and the slicer's time estimate,** read from the
  print's file on the printer's SD card.
- **Upcoming pauses** that the slicer added to the file.
- **The AMS Lite,** Bambu Lab's four-spool unit, or a BMCU (an
  open-source unit that works like one). Templates can show its four
  slots as `mmu.ams`, and the external spool as
  `printer.external_spool`.
- **Not enough filament and Spool running low,** for Bambu Lab's own
  spools in an AMS, from the amounts that the AMS reports. **Not enough
  filament** needs an AMS that reports accurate amounts. See
  [Bambu Lab AMS](../notifications.md#bambu-lab-ams).
- **AMS humidity high,** for an AMS that measures humidity (not the AMS
  Lite). See
  [AMS humidity high](../notifications.md#ams-humidity-high).
- **Drying done,** for an AMS 2 Pro or AMS HT that dried its filament.
  See [Dryer](../notifications.md#dryer).
- **AMS runout,** and the automatic switch to another spool of the same
  filament. The notification names both slots.
- **Manual calibrations.** A calibration started from the printer's
  menu (**Settings › Calibration**) isn't a print job. The **Manual
  calibrations** notification says when each part is done: bed
  levelling, vibration compensation and motor noise.
- **Buttons:** Bambu Lab printers have no web page, so the first button
  on a notification is **Handy app**, which opens Bambu Lab's phone
  app, Bambu Handy, on Android and iPhone. Fault notifications with an
  HMS code link to that code's page on Bambu Lab's wiki. See
  [Buttons/links](../buttons-links.md).
- **Live Camera:** the button can open Pushraker's
  [camera bridge](#camera-bridge), or an address of your own (**Custom
  URL**), or be left out.

These don't work on Bambu Lab printers, because they depend on Klipper:
macros, the Klipper console, notifications sent from G-code and macros
(use an [incoming webhook](../incoming.md#incoming-webhooks) instead),
the Mainsail sidebar link, and HelixScreen. **Power loss recovery** and
**Pre-print calibrations finished** aren't available either.

## Camera bridge

Bambu Lab printers have no web page that shows their camera, so a
**Live Camera** button would have nothing to open. The camera bridge
fills the gap: Pushraker shows the printer's camera on a page of its
own. On the A1 and P1, the page shows about one picture a second. On the
X1, H2, X2D and P2S, the page plays the camera's own video, and falls
back to about one picture a second in a browser that can't play it.

- The camera bridge is on when you add the printer: the second button
  of its notifications is **Live Camera**. To turn the camera bridge
  off, choose something else for that button on the printer's
  **Buttons/links** tab, or set **Live Camera** to **Custom URL** under
  [Button/link URLs](../buttons-links.md#buttonlink-urls) and enter
  another camera page's address. While no button uses the camera
  bridge, its page doesn't exist.
- On the X1, H2, X2D and P2S, the camera bridge needs the
  [FFmpeg plugin](../plugins.md#ffmpeg) and the printer's **LAN Mode
  Liveview** setting turned on, as camera pictures do. When no picture
  comes, the camera bridge's page says why.
- The camera bridge needs **Address** to be set under **Pushraker ›
  General**, to an address that your phone can reach from where you
  open the notification.

## Other Bambu Lab printers

Pushraker also has harnesses for these Bambu Lab printers.

- **X1, X1 Carbon and X1E.** The chamber temperature is reported.
  Support for these three is experimental: it hasn't been tested on
  one yet.
- **H2D, H2D Pro, H2S and H2C.** On the H2D and H2D Pro, the two
  nozzles are named **Right nozzle** and **Left nozzle**, as Bambu Lab
  names them. The chamber temperature is reported.
- **X2D.** The two nozzles are named **Right nozzle** and **Left
  nozzle**. The chamber temperature is reported.
- **P2S.** The chamber temperature is reported.

Everything under [What works](#what-works) applies to them too, with one
exception. On the H2D and the P2S, owners report that a print sent from
Bambu Studio is kept in the printer's internal storage, where other
programs can't read it. Such a print has no model preview, slicer's time
estimate or **Upcoming pause**, and **Not enough filament** isn't sent
for it. A print started from a USB stick has all of these.

The cameras on these printers send a video stream (RTSP) instead of
single pictures. For camera pictures in notifications and for the
[camera bridge](#camera-bridge), install the
[FFmpeg plugin](../plugins.md#ffmpeg) and turn on **LAN Mode Liveview**
in the printer's settings: without it, the printer doesn't send its
camera stream to other programs on your network. Pushraker asks about
the FFmpeg plugin when you add one of these printers, or restore one
from a backup.

If you have one of these printers, a diagnostics file from it helps us
complete its support. Make one with **Pushraker › About › Download
diagnostics** and send it as described in
[Adding support for your printer](../adding-support.md). (For
developers, the [porting guide](../porting-guide.md#11-bambu-lab) has the
details.)

## Good to know

- Pushraker runs standalone for Bambu Lab printers, on another computer
  on the same network. Nothing is installed on the printer.
- On an iPhone, Bambu Handy may show an "unsupported link" error when a
  notification's **Handy app** button opens it. This is a limitation of
  Bambu Lab's app and does no harm.
- On the X1, H2, X2D and P2S, camera pictures need the
  [FFmpeg plugin](../plugins.md#ffmpeg) and the printer's **LAN Mode
  Liveview** setting turned on (see
  [Other Bambu Lab printers](#other-bambu-lab-printers)).
