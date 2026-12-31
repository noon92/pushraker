# Changelog

## 0.5.0b4

The fourth beta of 0.5.0.

New: notifications by SMS, through a provider of your choice, and Dark mode
in Do not disturb, which keeps the printer's light off when Pushraker takes
pictures. A mail server of your own can be used with a certificate you made
yourself.

**Progress** is now sent only for prints over 30 minutes. You can change the
number of minutes. With 0, it is sent for every print.

Pushraker uses less of the printer's memory. A service that answers slowly
no longer gets the same notification several times, and a flood of
notifications or incoming webhooks can't fill the memory.

⚠️ **Other (Apprise address):** this type of destination, new in beta 3, is
gone. If you used it, add a destination of another type.

## 0.5.0b3 (security)

The third beta of 0.5.0, and a security update.

Another website could change Pushraker's settings through the browser, on
printers with an older Moonraker. An imported notification file could send
its notifications to somebody else's topic. A mistyped server's address
could send a token or password to another server. Diagnostics files held a
few more private details.

New: the MQTT destination, the Obico plugin, Do not disturb, Mute this
print, maintenance reminders, ready-made custom notifications, Preview
conditions, each notification's own buttons, and Disk almost full. The
print-end macros need no line in your own macros any more.

⚠️ **Webhooks:** Progress's three marks are now `progress_a`, `progress_b`
and `progress_c` in `event`. The address is used exactly as entered: a
plain `+` in it may need to be `%2B`.

## 0.5.0b2

The second beta of 0.5.0.

⚠️ **Breaking:** a notification sent from G-code or a macro is plain text.
A value named in it is still filled in (`{{ job.layer }}`); filters, sums,
`{% if %}` and `{% set %}` are sent as written, and G-code no longer sets
a notification's priority, topic or camera from inside the message (the
priority stays the message's last part: `|| high`). Put anything more in
a custom notification on Pushraker's page and send it by its name.

Also: the FFmpeg plugin (pictures from RTSP cameras), Bambu Lab X1, H2,
X2D and P2S harnesses (experimental), a New supported hardware detected
notification, diagnostics made in the background and kept 24 hours, less
memory used, restore before the first printer is added, and many fixes
from testing and code review.

## 0.5.0b1

The beta of 0.5.0.

⚠️ **Breaking:** multiACE and AFC support are now plugins, and plugins are
never downloaded without asking. After upgrading, their notifications stop
until you install the plugin: the printer's page shows "🧩 multiACE found:
add its plugin" (or AFC), and **Plugins** installs it.

Pushraker 0.5.0 runs on the printer or standalone (another computer,
several printers), always through Moonraker's API. Also: Software updates
notifications, the macros' own version (older or newer on a printer is
said, never replaced unasked), Happy Hare and dryer plugins, HelixScreen,
diagnostics on the About tab.

The print-end macros (version 2) report through a console line,
`pushraker_hook complete`, which every Pushraker on the printer reads. A
Pushraker 0.4 installed on a printer doesn't read it: update it before
replacing its macros with these.

## 0.4.4.1

Pushraker 0.4.4.1: the settings page in tabs, with guides for setting it up; incoming webhooks for
other programs; a status card on Discord and email; why a print paused; Printer on and Klipper
restarted notifications.

## 0.4.3

Pushraker 0.4.3: Filament loaded / unloaded is sent only for a load into the extruder and an
unload, not for filament going into or out of the feeder. Spool running low is sent at the start
of every print job that uses a low spool.

## 0.4.2

First Bespok3d package, with Pushraker 0.4.2. The print-end and cancel pictures are taken before
the printer parks, through a small Klipper extra that runs Pushraker's macros at the start of
`PRINT_END` and `CANCEL_PRINT`. Tested on a Snapmaker U1 on its stock firmware.
