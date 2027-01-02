[Pushraker](../README.md) › [Guide](guide.md) › Updates

# Updates

This page explains how to update Pushraker, and what to do when a new
version doesn't work.

- [How to update](#how-to-update), by the way Pushraker was installed
- [How Pushraker tells you about a new version](#new-versions)
- [Upgrade from 0.4](#from-0-4)
- [When an update fails](#when-an-update-fails)
  - [The power went out during an update](#power-out) (standalone with pip)
- [Go back to an older version](#going-back-to-an-older-version)

Plugins and harnesses are updated separately; see
[Updating plugins and harnesses](plugins.md#updating-plugins-and-harnesses).

## How to update

Open **Pushraker › About**. **Updates** shows whether a newer version of
Pushraker is available. How you update depends on how Pushraker was
installed:

| Installed with | How to update |
|---|---|
| A plugin of Zmod, Kiln OS or the FLSUN T1 | Update Pushraker under **Software Updates** in Mainsail or Fluidd. |
| Bespok3d | Update Pushraker in the Bespok3d app. |
| Docker | Follow the [steps for Docker](install-standalone.md#updating). The commands shown under **Pushraker › About** are the ones for Linux, without any options you added. |
| pip, or the one-command installer | Press **Update to** followed by the version number. Updating isn't possible while the printer is printing. |
| The Snapmaker U1's extended firmware | Pushraker is updated with the firmware. Pushraker doesn't check for updates. |

Updating restarts Pushraker. When Pushraker is installed on a printer,
the printer's web interface reconnects after about a minute. Your
settings are kept.

Standalone with pip, you can also update in a terminal: run
`~/pushraker-env/bin/pip install --upgrade "pushraker[standalone]" tornado`, then
restart Pushraker (as a service: `sudo systemctl restart pushraker`). Tornado
is the library that Pushraker's web page runs on: this command, and the button
in Pushraker, bring its newest finished version too.

<a id="new-versions"></a>

## How Pushraker tells you about a new version

- With **Check for updates automatically** ticked (it is ticked unless
  you clear it), Pushraker checks once a day. You can also press **Check
  for updates**. Pushraker doesn't check for its own updates where the
  printer's firmware or **Software Updates** updates it; the table above
  shows which those are.
- If you have a beta version, Pushraker also tells you about newer betas.
  If you have a finished version, it tells you only about finished ones.
  Versions 0.5.0b1 and 0.5.0b2 don't find newer betas. Update them by hand
  once: with pip, run the command that installed Pushraker again with
  `--upgrade --pre` after `pip install`; with the one-command installer, add
  `--version` and the number of the new version after the command. Then
  restart Pushraker.
- When a newer version is found, a banner appears at the top of the
  settings page and the
  [Pushraker updates](notifications.md#pushraker) notification is sent.
- An arrow stands left of **About** in the menu for as long as an update is
  available, also after the banner is closed.
- Closing the banner skips that version. The banner returns for the next
  version, or when you press **Check for updates**.

<a id="from-0-4"></a>

## Upgrade from 0.4

Your settings are kept: the push service, email account and webhook you had
become [destinations](destinations.md).

A few minutes after the first start, Pushraker sends one notification to all
of them: **Pushraker upgraded to**, followed by the version. It is sent once.

In 0.4, support for multi-filament units was built in. It now comes as
[plugins](plugins.md). If your printer has a multiACE or AFC, its notifications
stop until you install its plugin:

1. Press **Open Pushraker** in that notification, or open the settings page.
2. Open **Pushraker › Plugins and harnesses**.
3. Press **Install** beside the plugin that the notification names, then
   **Save & Apply**.

## When an update fails

If the new version doesn't work after you press **Update to**, Pushraker
goes back to the version you had and sends a **Pushraker errors**
notification that says why. On a printer, leave the printer switched on
for 3 minutes after an update: if it is switched off at the wall earlier,
Pushraker also goes back to the version you had. You can then update
again.

<a id="power-out"></a>

### The power went out during an update

This is for standalone with pip, when Pushraker no longer starts. Copy this
whole command and run it. It puts back the version you had, which Pushraker
keeps in the folder `pushraker.before` until the new version works. Then
start Pushraker again.

```sh
cd ~/pushraker-env/lib/python3*/site-packages && \
ls pushraker.before/pushraker/__main__.py && \
(cd pushraker.before && ls -d *) | while read -r x; do
    case "$x" in
        *-*.dist-info)
            find . -maxdepth 1 -name "${x%%-*}-*.dist-info" -exec rm -rf {} +;;
        *) rm -rf "$x";;
    esac
done && \
mv pushraker.before/* . && \
rm -rf pushraker.before
```

If the command answers "No such file or directory", there is no version
to put back. Run `python3 -m venv --clear ~/pushraker-env`, then the
install command in [With pip](install-standalone.md#with-pip). Your settings
are kept.

<a id="going-back-to-an-older-version"></a>

## Go back to an older version

An older version of Pushraker can't read everything in a newer version's
settings files. Pushraker therefore keeps a copy of each file as it was, the
first time a newer version saves an older version's settings. The copies are
in the same folders as the files:

- `pushraker.conf.before-upgrade`, beside `pushraker.conf`
- `pushraker.secrets.before-upgrade`, beside `pushraker.secrets`. It holds
  your tokens and passwords. A printer without any of its own has no such
  copy.

To go back to the older version:

1. Install the older version. With the one-command installer on a printer,
   add `--version` and its number after the command. The installer restarts
   Moonraker itself.
2. Stop Pushraker if it runs standalone.
3. Delete `pushraker.conf`, and `pushraker.secrets` if it has a copy.
4. Rename the copies to `pushraker.conf` and `pushraker.secrets`.
5. Restart Moonraker, or start Pushraker again.
6. If the older version's **General** tab offers **Replace macros**, press
   it: an older Pushraker can't use the
   [macros](print-end-macros.md#keep-them-up-to-date) of a newer one.

Changes you made after the upgrade aren't in the copies.

Standalone, each printer has its own copies. The destinations, which all
printers share, have two more in Pushraker's data folder:
`destinations.conf.before-upgrade` and
`destinations.secrets.before-upgrade`. Do steps 3 and 4 for every file that
has a copy.

When an update that you install on a printer doesn't work, Pushraker goes
back to the version before by itself, and puts the copies that the update
made back too.
