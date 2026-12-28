[Pushraker](../README.md) › [Guide](guide.md) › Backup, moving to another computer, and reset

# Backup, moving to another computer, and reset

A backup is a file that holds Pushraker's settings, so you can restore
them later or move them to another install.

- [Make a backup](#backup)
  - [What isn't in a backup](#what-isnt-in-a-backup)
- [Restore a backup](#restoring-a-backup)
  - [What happens to your settings](#what-happens-to-your-settings)
- [Move to another computer](#moving-to-another-computer)
- [Reset](#reset): put settings back to the way they were at first

<a id="backup"></a>

## Make a backup

1. Under **Pushraker › General**, press **Backup ▾** and choose
   **Download**, **Send by push** or **Send by email**.
2. Tick what the backup should hold.
3. Press **Download** or **Send**.

A backup can hold:

- **General:** the notification history size, debug logging, update
  checks, and the system notifications.
- **Address and port** and **Tailscale** (standalone only): where
  Pushraker is reached, the Tailscale site number, and the printers
  chosen for remote access.
- **Destinations:** every destination, without tokens and passwords.
- **Plugins and harnesses:** which are installed, their versions, and
  the printers each plugin was added to. A plugin that was uploaded as a
  file isn't in the backup; the backup window names it.
- For each printer: **General settings** (including the names of its
  incoming webhooks), **Buttons/links**, **Stock notifications**,
  **Custom notifications**, and where the printer is (its address and
  harness).

If you leave **Destinations** out, the backup holds nothing about
destinations at all: not which destinations each notification goes to,
and not the topics or recipients.

### What isn't in a backup

- The tokens, passwords and webhook addresses of your destinations. You
  enter these again on a new install.
- Your printers' access codes, API keys and passwords, and the keys of
  incoming webhooks.
- The password of Pushraker's own page.
- The notification history, and the macros on a printer.

⚠️ Treat a backup with care all the same. The addresses of
your own buttons are included as typed, with any password in them. A topic
on the public ntfy.sh server is included too, and on that server the topic
is all anyone needs to read your notifications.

<a id="restoring-a-backup"></a>

## Restore a backup

1. If the page has unsaved changes, save or discard them.
2. Under **Pushraker › General**, press **Restore / Import…** and choose a
   backup file. Standalone, before any printer is added, the button is
   called **Restore…**.
3. Choose which printer each printer in the backup should be restored
   onto. **Don't restore** leaves a printer as it is. **Create new
   printer** (standalone only) adds the printer again at the address in
   the backup. If the printer needs an access code, key or password, the
   window asks for it.
4. Press **Restore**, which works after a short countdown. A window shows
   each step and what couldn't be restored.

**Restore / Import…** also opens a single
[notification file](notification-files.md).

### What happens to your settings

- **Tokens and passwords** stay as they are in this install.
- **Destinations** in the backup are matched to the destinations in this
  install by type and name. A backup from another install is therefore
  restored onto the right destinations: each notification goes where it
  went before, with its topics and recipients.
- **A destination with no match** is added, but isn't sent to until you
  enter its token or password.
- **A backup without destinations** leaves each notification going where
  it goes now.
- **A backup from another printer model** can be restored. The window
  shows a warning first.
- **Settings the backup doesn't mention:** a backup holds only what
  differs from Pushraker's defaults. A setting that was at its default when
  the backup was made goes back to its default. A setting that didn't exist
  in the version of Pushraker that made the backup stays as it is.
- **A new printer** gets a number after its name when a printer with the
  same name exists.
- **Incoming webhooks** that don't exist in this install are created
  again with new addresses, because their keys aren't in a backup. Give
  the new addresses to the programs that use them.
- **Plugins and harnesses** are installed again at their newest
  versions. One that the backup holds at an earlier version
  ([Going back to an earlier version](plugins.md#going-back-to-an-earlier-version))
  is restored at that version. Third-party plugins are downloaded from
  their own addresses again, at your own risk as when you first added
  them. A plugin that was uploaded as a file has to be uploaded again.
  The HelixScreen plugin is installed in Pushraker again; add it to each
  printer's screen from the plugin's **Settings**.
- **Tailscale:** the site number and the chosen printers are restored.
  The window asks separately whether to **Advertise the routes**,
  because that changes what this computer advertises to your Tailscale
  network. Where Pushraker can't reach this computer's Tailscale (in
  Docker on a Mac, for example), the option is greyed out. See
  [Tailscale](tailscale.md).
- **Address and port** is ticked only when the address in the backup is
  this install's address.

<a id="moving-to-another-computer"></a>

## Move to another computer

This is for Pushraker running standalone. Your printers stay as they are:
only the computer changes.

1. On the old computer, download a [backup](#backup) with
   **Everything** ticked.
2. Install Pushraker on the new computer, as in
   [Installing on another computer](install-standalone.md), and open it.
3. Go to **Pushraker › General**, press **Restore…** and choose the backup
   file. Every printer is set to **Create new printer**. Fill in the access
   codes, keys and passwords that the window asks for, then press
   **Restore**. Pushraker adds the printers and restores the rest. The
   printers must be switched on: one that doesn't answer isn't added, and
   you can restore the same backup again for it later.
4. Open each destination, enter its token or password, and press **Send
   Test**.
5. If you use them: enter the
   [address and password](tailscale.md#address-port-and-password) of
   Pushraker's own page again, give the new addresses of your
   [incoming webhooks](incoming.md#incoming-webhooks) to the programs that
   use them, and [set up Tailscale](tailscale.md#before-you-start) on the
   new computer.
6. Stop Pushraker on the old computer, and keep it from starting again.
   While both run, every notification arrives twice. With Docker, run
   `docker rm -f pushraker`. With pip as a service, run
   `sudo systemctl disable --now pushraker`.

⚠️ Don't press **Remove** or **Reset…** in the old Pushraker once the new one
is set up. That also takes Pushraker's macros off your printers, and the new
Pushraker needs them.

### Or copy the data folder

If both computers are of the same kind and Pushraker was installed with pip
on both, you can copy its data folder instead. Then nothing has to be typed
again: tokens, passwords, incoming webhooks and the notification history
come along.

1. Install Pushraker on the new computer, then stop it.
2. Stop Pushraker on the old computer.
3. Copy the whole folder `~/pushraker-data` from the old computer to the
   same place on the new one, in place of the folder that is there. It
   holds your passwords, so don't leave copies of it elsewhere.
4. Start Pushraker on the new computer.

Between two different kinds of computers, such as a Raspberry Pi and a PC,
use a backup. The folder can hold plugins made for one kind only.

<a id="reset"></a>

## Reset

**Reset…**, under **Pushraker › General**, puts the parts you tick back
to the way they were when Pushraker was first installed. **Everything**
ticks every part. The reset happens at once, after a short countdown,
and can't be undone, so consider making a [backup](#backup) first.

The parts under **Pushraker**:

- **General:** the notification history size, debug logging, update
  checks and the system notifications. The no-warranty notice is
  shown again. Standalone, the address, port and password are reset too.
  The system notifications are turned back on, for every
  destination, with the topics and recipients of the first printer
  added.
- **Plugins and harnesses:** every plugin is uninstalled, and harnesses
  go back to the versions released with Pushraker.
- **Tailscale** (standalone only): the site number and the remote access
  addresses.
- **Notification history:** all of it, for every printer, with its
  pictures.
- **Log files:** Pushraker's log files are deleted.
- **Destinations:** every destination, with its tokens and passwords.

The parts under **Printers**:

- **Remove all printers** (standalone only) removes every printer from
  Pushraker, together with the macros Pushraker added to them.
- Each printer's **General** settings, **Buttons/links**, **Stock
  notifications**, **Custom notifications**, and the macros Pushraker
  added. Resetting a printer's General settings also removes its
  incoming webhooks and its remote access address. Each destination's
  topic or recipients for the printer are kept as long as the
  destinations are.
- With more than one printer, the parts are shown as a grid. Tick one
  cell, a whole row for one printer, or a whole column for every
  printer.

When the reset is done, **Reset complete** lists what was reset. Anything
that couldn't be reset is marked ⚠️; for example, a printer that isn't
connected keeps its macros. Standalone, if resetting **General** moves
Pushraker back to port 4665, red text in the window says so before you
confirm, and **Reset complete** gives the new address.
