# pushraker on Kiln OS, Zmod and the FLSUN T1

These printers install plugins as git repos and keep them up to date from
Mainsail's or Fluidd's Software Updates. pushraker is published for them as
the **printer plugin**, [pushraker-plugin](https://github.com/noon92/pushraker-plugin):
each release of pushraker, with the Python packages it needs (Kiln OS has no
pip) and each platform's files. Its `vX.Y.Z` tags are pushraker's releases.

After installing, set up notifications on the settings page:
`http://<printer>/server/pushraker/page`. The settings are in
`pushraker.conf` in the config folder, the passwords and tokens in
`pushraker.secrets` beside it, as everywhere else.

## Kiln OS (Flashforge AD5X)

1. Over SSH, as the `klipper` user (Moonraker runs as `klipper`; a clone
   made as root shows as invalid in Software Updates):
   `su -s /bin/sh klipper -c "git clone https://github.com/noon92/pushraker-plugin.git /data/ad5x/plugins/pushraker"`
2. `ENABLE_PLUGIN NAME=pushraker`
3. Restart Moonraker (or reboot), so it loads the component.

What it adds: `plugin.cfg` (pushraker's macros, and `[pushraker_print_hooks]`,
which makes Kiln's `PRINT_END` and `CANCEL_PRINT` run pushraker's hooks
first, so the snapshot shows the part before the printer parks; Kiln's own
files stay as they are), `moonraker.conf` (`[pushraker]` and the update
entry `pushraker`) and the component in `moonraker/components`.

**Updates:** Software Updates, entry `pushraker`. Kiln's Moonraker can't
restart services, so after an update: `RESTART` (new macros) and restart
Moonraker or reboot (new pushraker code).

## Zmod (Flashforge AD5X, Adventurer 5M, Creator 5)

1. Over SSH:
   `git clone https://github.com/noon92/pushraker-plugin.git /opt/config/mod_data/plugins/pushraker`
2. In the console: `ENABLE_PLUGIN name=pushraker`. Zmod runs the plugin's
   `install.sh` and reboots.
3. The update entry, in `mod_data/user.moonraker.conf` (unless Zmod's
   plugin list has pushraker):

   ```ini
   [update_manager pushraker]
   type: git_repo
   channel: stable
   path: /opt/config/mod_data/plugins/pushraker
   origin: https://github.com/noon92/pushraker-plugin.git
   primary_branch: main
   is_system_service: False
   ```

What it adds: `pushraker.cfg` (pushraker's macros; Zmod's `END_PRINT` hook
`_NOTIFY TYPE=end` runs pushraker's print-end hook, so pushraker and Zmod's
own notify plugin can't be on together; `[pushraker_wrap]` runs the cancel
hook at the start of `CANCEL_PRINT`, once per cancel), the component linked
into Zmod's Moonraker, and `pushraker.moonraker.conf` included from
`mod_data/plugins.moonraker.conf`.

**Updates:** Software Updates, then `REBOOT` (Klipper's `RESTART` doesn't
reload Python code on Zmod).

## FLSUN T1 Pro (with deltakit-moonraker)

pushraker needs Python 3.9 or newer; FLSun's own Moonraker has 3.7, so
deltakit-moonraker comes first.

- With deltakit-updater: turn on `pushraker` in `flsun_plugins.cfg` (its
  registry entry: `origin` the plugin repo, `path: ~/pushraker`,
  `flsun_install: platform/flsun/install.sh`,
  `flsun_uninstall: platform/flsun/uninstall.sh`).
- By hand, as `pi`:
  `git clone https://github.com/noon92/pushraker-plugin.git ~/pushraker && ~/pushraker/install.sh`

What it adds: the `pushraker` service, which runs `platform/flsun/sync.sh`
at boot and after each update (pushraker's own installer from the plugin's
copy: the component, `[pushraker]` in moonraker.conf, the macros included
from printer.cfg; then Moonraker and, when idle, Klipper restart where
something changed), and `pushraker-plugin.conf` (the update entry
`pushraker`, included from moonraker.conf).

**Updates:** Software Updates; the service does the rest.

## Moving from diehard-pushraker

diehard-pushraker was the same pushraker with its own add-ons, which
became pushraker's own (Printer on, Klipper restarted, power loss recovery
on Zmod, Kiln OS and the T1, AFC notifications, the Klipper console
setting, the Discord status card, software update notices): move once the
pushraker release you install has the ones you use. The settings carry over:
pushraker.conf, pushraker.secrets and pushraker's state file are the same
files in the same places, and neither plugin's uninstaller deletes them.

The two can't be on together (both load the `pushraker` component), so:

1. Turn diehard-pushraker off:
   - Kiln OS: `DISABLE_PLUGIN NAME=diehard-pushraker`
   - Zmod: `DISABLE_PLUGIN name=diehard-pushraker`
   - FLSUN T1: `diehard-pushraker: no` in `flsun_plugins.cfg`, or
     `~/diehard-pushraker/uninstall.sh`
2. Install pushraker as above.
3. Delete the old clone (`/data/ad5x/plugins/diehard-pushraker`,
   `/opt/config/mod_data/plugins/diehard-pushraker`, `~/diehard-pushraker`)
   and its update entry if you added one by hand.

The settings page moves from port 81/82 (`/notifications/`) to
`/server/pushraker/page` on the printer's usual address.

Kiln OS's plugin catalog lists diehard-pushraker; until it lists
pushraker, install pushraker by hand as above.
