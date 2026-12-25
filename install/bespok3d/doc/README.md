# Pushraker

Push and email notifications for your print jobs, with a camera picture or the model preview.

- **Print jobs:** started, first layer, layers, 25 / 50 / 75 %, paused, upcoming pause, resumed,
  complete, cancelled, bed cooled.
- **Faults:** errors and warnings with the same text as the printer's screen, Klipper shutdown,
  power loss recovery.
- **More, where the printer has it:** filament (with Spoolman) and calibration notifications. Only
  the ones your printer can send are shown on the settings page.
- **Sent to:** ntfy, Pushover, Gotify, Telegram, Discord, a webhook, email.

## Customizable

Every notification's title and text are templates you can edit, with a live preview and a list of
every value they can use. Write your own notifications too: sent when a condition you set is true
(checked every few seconds, or at each layer, tool change or console message), once per print or
every time, or straight from a macro with `RESPOND PREFIX=notify_custom MSG=pushraker.<name>`.

## Setting it up

After installing, open **Notifications** from the printer's links in the app, or
`http://<printer>/server/pushraker/page` (if that doesn't open:
`http://<printer>:7125/server/pushraker/page`). Give the printer its name there. Nothing is sent until you turn notifications on and add
a destination. Tokens and passwords stay on the printer.

## Pictures at the end of a print

The printer's own `PRINT_END` and `CANCEL_PRINT` park the toolhead and lower the bed. To take the
picture before that, this plugin runs Pushraker's `_PUSHRAKER_PRINT_END` and
`_PUSHRAKER_CANCEL_PRINT` macros first: they lift the toolhead a little and report the event, then the printer's own macro
carries on. The printer's macros themselves are not changed.

## Good to know

- On the Snapmaker U1, turn on **Advanced mode** on the printer's screen (Settings > Maintenance >
  Advanced Mode). With it off, every reboot drops the lines that load this plugin.
- Your settings are kept in `pushraker.conf`, beside `moonraker.conf`. Uninstalling the plugin
  leaves that file where it is.
- `PRINT_END` and `CANCEL_PRINT` are taken over while the plugin is installed (see above). Another
  plugin or macro that replaces those two commands may run before or after Pushraker's macros.

Full guide: https://github.com/noon92/pushraker/blob/main/docs/guide.md
