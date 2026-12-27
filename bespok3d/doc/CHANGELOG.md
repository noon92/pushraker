# Changelog

## 0.4.10

Security: a notification file from somebody else, made to do harm, could fill
the printer's memory when its notification was sent or previewed. It is
refused now, and says why.

A G-code file with a comment that makes no sense (a print of a million years,
an endless weight), or with a name in another encoding (from an old .zip),
now gets all its notifications. Before, that print had none, not even when it
failed.

## 0.4.9

pushraker 0.4.9: starting a print of a large G-code file (hundreds of MB)
no longer takes as much memory as the file is large, which could restart a
printer with 1 GB during the print. With every notification off, the file
isn't searched at all. A print started again while the file of the one
before was still being read gets all its notifications.

Security: with a typing mistake in the address of an ntfy server of your own
(192.168.1.300, for example), notifications went to the public ntfy.sh, with
the access token. They now only ever go to the server you entered.

More security fixes:

- On a printer with an older Moonraker, a page of another website could
  change pushraker's settings from your browser. It can't any more.
- The settings page can't be shown inside a page of another website. There
  it shows a link that opens it.
- A notification file whose text chooses its own topic can't be imported.
- A small picture with a very large number of pixels, sent by another
  program or a camera, isn't opened: it could fill the printer's memory.

## 0.4.8

pushraker 0.4.8: email alone (push notifications off) can be saved again;
the page no longer asks for the push service's server or token while push
is off.

## 0.4.7

pushraker 0.4.7: every settings tab is at least as tall as the Email tab
with its fields showing (Custom notifications was cramped when email was
off), and the page no longer shifts sideways between short and long tabs.

## 0.4.6

pushraker 0.4.6: the print-end and cancel hooks report through a console
line (`pushraker_hook complete`), so pushraker running on another computer
gets them too, and the Creality Hi's print-end pictures are taken before it
parks. Run with another pushraker on the printer, neither turns off what
the other asked for.

## 0.4.5

pushraker 0.4.5: 0.4.4.1 renumbered for the firmware (three-part versions), and the settings
page is titled pushraker.

## 0.4.4.1

pushraker 0.4.4.1: the settings page in tabs, with guides for setting it up; incoming webhooks for
other programs; a status card on Discord and email; why a print paused; Printer on and Klipper
restarted notifications.

## 0.4.3

pushraker 0.4.3: Filament loaded / unloaded is sent only for a load into the extruder and an
unload, not for filament going into or out of the feeder. Spool running low is sent at the start
of every print job that uses a low spool.

## 0.4.2

First Bespok3d package, with pushraker 0.4.2. The print-end and cancel pictures are taken before
the printer parks, through a small Klipper extra that runs pushraker's macros at the start of
`PRINT_END` and `CANCEL_PRINT`. Tested on a Snapmaker U1 on its stock firmware.
