[Pushraker](../../README.md) › [Installation](../installation.md) › Prusa printers

# Prusa printers

This page explains how to add a Prusa CORE One, CORE One L, MK4, MK4S, MK3.9,
MK3.5, XL or MINI to Pushraker, and what works on it.

**Support for these printers is experimental.** It was written from the
published source of Prusa's firmware, and hasn't been tested on a real printer
yet. If you have one, a [diagnostics file](#send-us-a-diagnostics-file) from it
helps a lot.

Pushraker reads the printer through PrusaLink, the web page that is built into
the printer, over your own network. Prusa Connect, Prusa's cloud service, isn't
needed, and you can go on using it. Pushraker only reads: it never sends the
printer a command.

An MK3, MK3S or MK3S+ with PrusaLink on a Raspberry Pi isn't supported.

## Install

Nothing is installed on the printer. Pushraker runs standalone, on another
computer on the same network as the printer. First
[install Pushraker standalone](../install-standalone.md), with Docker or pip.

On the printer's screen, open **Settings › Network › PrusaLink**. Check that
PrusaLink is enabled, and write down the **Password** shown there.

Then add the printer, under **Add a printer** on Pushraker's **Printers** tab:

1. Press **Scan** and choose the printer under **Found printers…**. If it
   isn't found, choose **Manually enter IP address**, type the printer's IP
   address and press **Test**.
2. Enter the password under **PrusaLink password**.
3. With firmware older than 6.5, the printer doesn't say which model it is.
   Choose it under **Printer harness**.
4. Press **Add printer**, then **Save & Apply**.

Next, [set up Pushraker](../guide.md).

## What works

- **The print job:** started, paused, resumed, complete and cancelled;
  progress, and the time left, which is the printer's own estimate.
- **When the printer needs attention:** a question on its screen, a filament
  change, filament that ran out, an open door, a fan that fails. The printer
  tells other programs only that it needs attention, not why, so the **Warning**
  notification can't say why either. The printer's screen does.
- **Upcoming pause:** 5 minutes before a pause or filament change that is in
  the print's file. This needs firmware 6.1.3 or newer.
- **A power cut during a print:** when the printer is back, Pushraker says that
  it was restarted, and whether it is paused, printing on, or lost the print.
- **Error:** when the printer reports an error, when a print was lost in a power
  cut, and when a print is over and how it ended isn't known. It can't say which
  error it is.
- **Bed cooled.**
- **The picture of the model.**

## What doesn't work

- **Layers.** The printer doesn't tell other programs which layer it prints, so
  there is no **First layer started** and no **Layer complete**.
- **Error codes and their texts.** They are only on the printer's screen.
- **Chamber temperature, the MMU3's slots, and which toolhead of an XL is in
  use.** The nozzle temperature of an XL is that of the toolhead in use.
- **Camera pictures.** The printer has no camera that Pushraker can read.
- **Manual calibrations, Filament loaded and Power loss recovery.** The printer
  only says that it is busy.
- Everything that depends on Klipper: macros, the Klipper console,
  notifications from G-code (use an
  [incoming webhook](../incoming.md#incoming-webhooks) instead), and
  HelixScreen.

## Good to know

- **After a fatal error,** for example a heater fault, the printer shows the
  error on its screen and stops answering on the network. Pushraker then only
  sees that the connection is lost. Turn on **Connection lost / restored** to
  hear about it.
- If somebody leaves the **finished** or **stopped** screen on the printer
  within a few seconds, Pushraker can miss how the print ended. It then sends an
  **Error** that says that this isn't known.
- If you make a new password on the printer, Pushraker can't connect any more
  until you type the new password on the printer's **General** tab, under
  **PrusaLink password**, and press **Save & Apply**.

## Send us a diagnostics file

1. In Pushraker, go to **Pushraker › About** and turn on **Debug logging**.
2. Print something small. During the print, pause it from the printer's screen,
   wait a minute, and resume it. Let it finish.
3. Start the same print again, and cancel it after the first layer.
4. In **Pushraker › About**, press **Download diagnostics**, and send the file
   as described in
   [Adding support for your printer](../adding-support.md#next-steps).

The password, the serial number and network addresses are taken out of the
file. The names of the files you printed stay in it. **It may still contain
identifying information.** Use caution when sharing.
