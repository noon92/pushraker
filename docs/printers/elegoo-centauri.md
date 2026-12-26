[Pushraker](../../README.md) › [Installation](../installation.md) › Elegoo Centauri

# Elegoo Centauri printers

This page explains what works on an Elegoo Centauri Carbon, Centauri,
Centauri Carbon 2 or Centauri 2, and what to do before you add it to
Pushraker.

**Support for these printers is experimental.** It was written from
public descriptions of how the printers talk on a network, and hasn't
been tested on a real printer yet. If you have one, a
[diagnostics file](#send-us-a-diagnostics-file) from it helps a lot.

Pushraker reads the printer over your own network, without Elegoo's
cloud. It changes only two things on the printer:

- The light, which Pushraker switches on and off for pictures if you choose
  that (see [Light for pictures](#light-for-pictures)).
- The camera of a Centauri Carbon or Centauri. If the camera is switched off
  when Pushraker wants a picture, Pushraker switches it on, as the printer's
  own web page does. The camera then stays on.

This page is for printers with Elegoo's own firmware. These two go
another way:

- **A Centauri Carbon with COSMOS,** OpenCentauri's firmware, runs
  Klipper and Moonraker. See
  [Other Klipper printers](other-klipper.md).
- **The Neptune 4** runs Klipper too, and has
  [a page of its own](elegoo-neptune-4.md).

Elegoo's resin printers (Mars, Saturn, Jupiter) aren't supported.

- [Install](#install)
- [What works](#what-works) and [what doesn't](#what-doesnt-work)
- [Light for pictures](#light-for-pictures)
- [Good to know](#good-to-know)
- [Send us a diagnostics file](#send-us-a-diagnostics-file)

## Install

Pushraker runs on another computer on the same network as the printer, and
nothing is installed on the printer.

1. [Install Pushraker on another computer](../install-standalone.md).
2. **Centauri Carbon 2 and Centauri 2 only:** on the printer's screen, open
   the network settings and turn on **LAN Only** mode. The printer doesn't
   let other programs read it without that mode. While LAN Only mode is on,
   the printer doesn't use Elegoo's cloud. Write down the **access code**
   shown there. If the printer has no access code, set one.
3. [Add the printer to Pushraker](../manage-printers.md#adding-a-printer). On a
   Centauri Carbon 2 or Centauri 2, enter the **Access code**. The other two
   have none.

Next, [get your first notification](../guide.md#setup).

## What works

- **The print job:** started, paused, resumed, complete, cancelled and
  failed; progress, layers, and the time left, which is the printer's
  own estimate.
- **Why a print paused or failed,** when the printer says why: filament
  ran out, a clog, a temperature problem and so on. On the Centauri
  Carbon 2 and Centauri 2, errors come with the code that Elegoo's wiki
  uses, also while the print goes on.
- **Bed cooled.**
- **Camera pictures,** and the camera live on a page of Pushraker's own
  (the [camera bridge](bambu-lab.md#camera-bridge)).
- **The picture of the model.**
- **The Canvas** on the Centauri Carbon 2 and Centauri 2 (Elegoo's unit
  that feeds four filaments): templates can show its slots as
  `mmu.canvas`.

## What doesn't work

- **Upcoming pause.** The printer doesn't give out the print's file
  while it prints, so Pushraker can't look for pauses in it.
- **Manual calibrations, Filament loaded and Power loss recovery.** What
  the printers report then isn't known yet.
- **The Canvas on a Centauri Carbon.** It isn't known whether asking for
  it is safe on older firmware, so Pushraker doesn't ask.
- Everything that depends on Klipper: macros, the Klipper console,
  notifications from G-code (use an
  [incoming webhook](../incoming.md#incoming-webhooks) instead), and
  HelixScreen.

## Light for pictures

Pushraker can turn on the printer's light while the camera takes a picture
for a notification, and then turn it off again. To use this, set **Turn on
light for pictures**, on the printer's **General** tab, to **Yes**. It is
set to **No** until you change it. See also
[Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).

This is experimental: it hasn't been tested on an Elegoo Centauri printer
yet. The command comes from other people's programs that use it on a
Centauri Carbon and a Centauri Carbon 2. On a Centauri Carbon, a command that
the printer's firmware doesn't know can stop the printer's program, and the
print with it. Nobody has reported that for this command. To be safe,
Pushraker first uses the light of a Centauri Carbon while the printer is idle,
for example for the picture of a completed print. Once the printer has
answered that it switched the light, Pushraker also uses it during prints.
After an update of the printer's firmware, this starts again.

A Centauri Carbon with firmware 1.1.29 refuses to switch its light while it
prints. Pictures are then taken without the light.

A printer that doesn't report a light doesn't show the setting.

## Good to know

- Pushraker sends the access code of a Centauri Carbon 2 or Centauri 2
  only after the printer has said which one it is. It asks over UDP, port
  52700. If the printer is on another network than Pushraker, let that
  port through as well as 1883 and 8080. If Pushraker says that the
  printer didn't say which one it is, that port is blocked.
- After a power cut, the printer may not say how the interrupted print
  ended. Pushraker then sends nothing about its end, rather than
  something that may be wrong.
- The printer accepts only a few programs at a time: about five on the
  Centauri Carbon, about four on the Centauri Carbon 2. Pushraker uses
  one place. "Too many programs are connected to the printer" means that
  none is left: close a slicer's device page or a browser page.
- The camera has even fewer places. If a picture is missing, close other
  programs that show the camera.

## Send us a diagnostics file

1. In Pushraker, go to **Pushraker › About** and turn on **Debug
   logging**.
2. Print something small. During the print, pause it from the printer's
   screen, wait a minute, and resume it. Let it finish.
3. Start the same print again, and cancel it after the first layer.
4. If you can, let the filament run out during a print.
5. Don't restart Pushraker before the next step: what it kept of the
   prints would be lost.
6. In **Pushraker › About**, press **Download diagnostics**, and send the
   file as described in
   [Adding support for your printer](../adding-support.md#next-steps).

The access code, the serial number and network addresses are taken out
of the file. **It may still contain identifying information.** Use
caution when sharing.
