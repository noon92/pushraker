# Installing on the Snapmaker U1

## Extended firmware

pushraker is part of the
[Snapmaker U1 Extended Firmware ↗](https://github.com/paxx12-snapmaker-u1/SnapmakerU1-Extended-Firmware).
Nothing to install.

- Open **Push Notifications** from the Links list in
  [Firmware Config ↗](https://snapmakeru1-extended-firmware.pages.dev/firmware_config),
  or `http://<printer>/notifications/`.
- It updates with the firmware.

## Stock firmware (Bespok3d)

[Bespok3d ↗](https://bespok3d.app/) adds plugins to a printer on stock
firmware. Nothing is flashed.

1. Set up the Bespok3d app with your printer. Turn on **Advanced mode** on
   the printer's screen (Settings > Maintenance > Advanced Mode).
2. Install **pushraker** from the app's store, with the printer idle.
3. Open **Notifications** from the printer's links in the app, or
   `http://<printer>/server/pushraker/page`.

- **Uninstalling** from the app keeps your settings.
- **After a firmware update:** press **Recover** in the app.
- **Without the store:** drop `pushraker-bespok3d-<version>.b3` from the
  [latest release ↗](https://github.com/noon92/pushraker/releases/latest)
  on the app window. It shows as "unknown publisher".

Next: [set it up](guide.md#setup).
