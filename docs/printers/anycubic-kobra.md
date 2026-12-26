[Pushraker](../../README.md) › [Installation](../installation.md) › Anycubic Kobra printers

# Anycubic Kobra printers

Pushraker sends notifications for Anycubic Kobra printers over your own
network, without Anycubic's cloud. The printer's **LAN mode** has to be
on. **Read [LAN mode](#lan-mode) before you turn LAN mode on:** it
removes the printer from your Anycubic account.

⚠️ **Support for these printers is experimental.** It was written from
public descriptions of how the printers talk, and tested with a program
that imitates a printer. Nobody has tried it on a real printer yet. If
you have one of these printers, you can help: see
[Send us a diagnostics file](#send-us-a-diagnostics-file).

- [Which printers work](#which-printers-work)
- [LAN mode](#lan-mode): read this first
- [Install](#install)
- [What should work](#what-should-work) and
  [what doesn't](#what-doesnt-work)
- [Good to know](#good-to-know)
- [Printers with Rinkhals](#printers-with-rinkhals), a community add-on to
  the firmware
- [Send us a diagnostics file](#send-us-a-diagnostics-file)

## Which printers work

| Printer | Works with Pushraker |
|---|---|
| Kobra 3, Kobra 3 V2, Kobra 3 Max | Experimental, in LAN mode |
| Kobra S1, Kobra S1 Max | Experimental, in LAN mode |
| Kobra 4 | Experimental, in LAN mode |
| Kobra X | Experimental, in LAN mode. [Some may accept only Anycubic's own programs](#good-to-know) |
| Kobra 2 Pro, Plus and Max | No. As far as we know, Anycubic's firmware for these printers has no LAN mode |
| Any Kobra with Rinkhals | As a Klipper printer: see [Printers with Rinkhals](#printers-with-rinkhals) |

## LAN mode

LAN mode is a setting on the printer's screen. It lets programs on your
network, such as Pushraker, talk to the printer directly. Know this
before you turn it on:

- **Turning LAN mode on removes the printer from your Anycubic
  account.** The Anycubic app on your phone no longer shows the printer,
  and you can't watch or control the printer through Anycubic's cloud.
- **Turning LAN mode off again doesn't bring the printer back.**
  Restarting the printer doesn't either. You have to add the printer to
  the Anycubic app again, as if it were new.
- While LAN mode is on, Anycubic Slicer Next can still reach the printer
  over your own network.

An owner of a Kobra S1 (firmware 2.7.2.7) tested this, and others report
the same. We don't know whether every model and every firmware version
does it. Expect that yours does.

If you use the Anycubic app, decide first which of the two you want.
Pushraker never turns LAN mode on or off.

To turn LAN mode on, open **Settings › Network › LAN Mode** on the
printer's screen. The names can differ a little between models.

## Install

Pushraker runs on another computer on the same network as the printer, and
nothing is installed on the printer.

1. [Install Pushraker on another computer](../install-standalone.md).
2. Turn on [LAN mode](#lan-mode) on the printer.
3. [Add the printer to Pushraker](../manage-printers.md#adding-a-printer). You
   don't need a password or a code.

Next, [get your first notification](../guide.md#setup).

## What should work

- **The print job:** started, first layer, paused, resumed, complete and
  cancelled; progress, layers, and the time left, which is the printer's
  own estimate.
- **Why a print paused:** someone paused it, the filament ran out, or an
  error, such as stuck or tangled filament.
- **Errors,** with their code. Common codes are in plain words. For other
  codes you get the words that the printer sends, which can be in
  Chinese.
- **The ACE** (Anycubic's four-spool unit): the material and colour in
  each slot, and which slot is in use. Templates can show the slots as
  `mmu.ace`.
- **ACE humidity high,** if your ACE reports its humidity. Some report 0
  all the time; the notification then isn't offered.
- **The model preview,** as the printer's picture of the file.
- **Camera pictures on the Kobra 4 and Kobra X,** with the
  [FFmpeg plugin](../plugins.md#ffmpeg). The Kobra X turns its camera
  light on when a program opens the camera. The camera shows its picture
  to one program at a time. While you watch it in Anycubic Slicer Next, a
  notification can arrive without a picture, or your view in the slicer
  can stop.

## What doesn't work

- **Camera pictures on the Kobra 3 and Kobra S1.** Their camera has to be
  switched on by a command first. Pushraker doesn't send that command.
- **Live Camera** through Pushraker's own camera page, on any Kobra. An
  address of your own (**Custom URL**) can be used.
- **How a print ended, when the printer doesn't say.** This can happen
  when the power goes out during a print, or on a Kobra X when the
  connection is lost as a print ends. Pushraker then sends Print error,
  which says that whether the print finished isn't known. Pushraker never
  guesses that a print is complete.
- **Not enough filament and Spool running low.** The printers don't
  report how much filament is left in a way that can be relied on.
- **Upcoming pauses, power loss recovery, macros, the Klipper console,
  the Mainsail link and HelixScreen.**

## Good to know

- **Some of these printers accept only one or two connections at a
  time.** Pushraker uses one. If Anycubic Slicer Next can't connect,
  remove the printer from Pushraker or stop Pushraker for a while.
- **The slicer comes first.** When the printer refuses or ends Pushraker's
  connection because another program has the printer, the printer's page
  says so. Pushraker tries again after a minute, and then waits longer
  each time, up to half an hour. Until Pushraker is connected again, no
  notifications arrive. If a print ended meanwhile, Pushraker tells you
  once it is connected again.
- **Some printers may accept only Anycubic's own programs.** The owner of
  a Kobra X with firmware 2.0.2.8 reports this. The printer's page then
  says that the printer asks for a certificate that Pushraker doesn't
  have. Pushraker can't be used with such a printer. Please
  [send us a diagnostics file](#send-us-a-diagnostics-file).
- Pushraker only asks the printer how it is. It never sends a command
  that changes anything, with one exception: the printer's light, if you
  set **Turn on light for pictures** to **Yes**.
- **Turn on light for pictures** (experimental) turns on the printer's
  light while the camera takes a picture: the light at the camera on the
  Kobra 4, Kobra X and Kobra 3, and the light inside the printer on the
  Kobra S1 and S1 Max. It hasn't been tested on a Kobra yet. The Kobra 3 V2
  and Kobra 3 Max don't show the setting, because it isn't known which
  light they have. It has no effect as long as Pushraker can't take camera
  pictures, as on the Kobra 3 and Kobra S1. See
  [Turn on light for pictures](../printer-settings.md#turn-on-light-for-pictures).

## Printers with Rinkhals

[Rinkhals ↗](https://github.com/rinkhals-community/Rinkhals) is a
community add-on to the firmware of the Kobra 2 Pro, Kobra 3, Kobra 3 V2,
Kobra 3 Max, Kobra S1 and Kobra S1 Max. It adds Moonraker, so add such a
printer as a Klipper printer, by its IP address. It doesn't need LAN mode
for Pushraker. This hasn't been tested on a real printer either. From
reading Rinkhals' code, we expect:

- Print started, paused, resumed, complete and cancelled work.
- When you add the printer, Pushraker asks whether to add the print-end
  macros. Say no, and don't press **Add macros** later. The macros need a
  restart that Rinkhals refuses, because it can make the printer hang until
  it is switched off and on.

## Send us a diagnostics file

A diagnostics file from your printer shows us what is right and what
isn't. To make one:

1. In Pushraker, go to **Pushraker › About** and turn on **Debug
   logging**.
2. Start a small print. After the first layer, pause it on the printer's
   screen, wait a minute, and resume it.
3. Let the print finish. Then start it again, and cancel it after the
   first layer.
4. Go to **Pushraker › About** and press **Download diagnostics**. Then
   turn **Debug logging** off.
5. Send us the file in a
   [printer support issue ↗](https://github.com/noon92/pushraker/issues/new?template=issue.yml).
   Say which notifications arrived, and which didn't or were wrong.

If you have more time, [Adding support for your printer](../adding-support.md)
has a longer list of steps.

The printer's login, its serial number, its name and your addresses are
removed from the file. **It may still contain identifying information,**
such as the names of the files you printed. Use caution when sharing.
