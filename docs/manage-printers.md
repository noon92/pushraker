[Pushraker](../README.md) › [Guide](guide.md) › Add, change or remove a printer

# Add, change or remove a printer

When Pushraker runs standalone (on another computer, watching your
printers over the network), you add each printer in Pushraker. This page
explains how, and what to do when something about a printer changes. The
last two sections also cover Pushraker installed on a printer.

- [Add a printer](#adding-a-printer)
  - [What each make needs](#what-each-make-needs)
- Something changed:
  - [The printer has a new IP address](#new-address)
  - [Its access code, key or password changed](#access-code)
  - ["Another printer answers at…"](#another-printer-answers)
  - [You replaced the printer](#replacing-a-printer)
- [Remove a printer](#removing-a-printer) from Pushraker
- [Remove what Pushraker added to a printer, by hand](#removing-by-hand)
- [Uninstall Pushraker from a printer](#uninstalling-pushraker)

<a id="adding-a-printer"></a>

## Add a printer

Open `http://<address of the computer Pushraker runs on>:4665/` in a
browser and go to **Pushraker › Printers**. A new install opens there by
itself.

1. Press **Scan**. Pushraker looks for printers on your network and
   lists them under **Found printers…**. Choose your printer. If it
   isn't found, choose **Manually enter IP address**, type the printer's
   IP address and press **Test**. **Scan** only works when you opened
   Pushraker at its computer's IP address, not at `localhost`.
2. Leave **Printer harness** on **Detect automatically**, unless
   Pushraker picks the wrong model. A harness is the part of Pushraker
   that knows one printer model.
3. Give Pushraker access to the printer, if the printer asks for it. See
   [What each make needs](#what-each-make-needs).
4. Press **Add printer**, then **Save & Apply**. For a Klipper printer,
   Pushraker asks whether to add the
   [print-end macros](print-end-macros.md). With them, the picture of a
   completed print is taken before the print head parks.
5. Each printer now has tabs of its own, under **Printers** in the menu.
   All printers share the destinations. Continue with
   [Setup](guide.md#setup) to add a destination and choose your
   notifications.

The choices of **Printer harness** that start with **None** use no
harness: Pushraker then sends only the notifications that work on any
printer of that kind. A harness marked [experimental] was written for that
model but hasn't been tested on one yet. You can change **Printer harness**
later, on the printer's **General** tab.

### What each make needs

| Printer | What to do |
|---|---|
| Anycubic Kobra | Turn on the printer's LAN mode. Read [LAN mode](printers/anycubic-kobra.md#lan-mode) first: it removes the printer from your Anycubic account |
| Bambu Lab | Enter the printer's **Access code**. [Bambu Lab](printers/bambu-lab.md) says where to find it. **Scan** or **Test** fills in the **Serial number**; if it is empty, enter it too |
| Elegoo Centauri Carbon and Centauri | Nothing |
| Elegoo Centauri Carbon 2 and Centauri 2 | Turn on LAN Only mode on the printer and enter its **Access code**. See [Elegoo Centauri](printers/elegoo-centauri.md) |
| Klipper printers | Usually nothing. Only if the printer's Moonraker (the program that lets other software talk to Klipper) requires a login, open **Authentication** and enter the API key, or the user name and password |
| Printers that run Marlin | Enter an API key of OctoPrint, the program that runs the printer. [Marlin](printers/marlin.md) says how to make one |
| Prusa | Enter the printer's **PrusaLink password**. [Prusa](printers/prusa.md) says where to find it |

<a id="new-address"></a>

## The printer has a new IP address

A router can give a printer another address, for example after a restart.
Pushraker then can't reach the printer, and its **General** tab says
**Printer offline** in red.

1. Find the new address on the printer's screen, in its network settings,
   or in your router's list of devices.
2. Open the printer's **General** tab in Pushraker and type it in **IP
   address**. If the old address ended in a colon and a port, add those
   too.
3. Press **Save & Apply**. If no printer answers there, the page says so
   and keeps the old address.

The printer keeps all its settings. The buttons on its notifications open
the new address, if **Remote access IP or hostname** was the old one. If it
is a Tailscale name, that name has changed too: see
[When a printer's address changes](tailscale.md#when-a-printers-address-changes).

To keep this from happening again, give each printer a fixed address in
your router's settings.

<a id="access-code"></a>

## The printer's access code, key or password changed

When one of these changes, Pushraker can't connect to the printer any more:

| Printer | What it has |
|---|---|
| Bambu Lab, Elegoo Centauri Carbon 2 and Centauri 2 | An access code |
| Klipper printers that require a login | An API key, or a user name and password |
| Printers that run Marlin | OctoPrint's API key |
| Prusa | The PrusaLink password |

To connect again:

1. Open the printer's **General** tab in Pushraker.
2. Type the new access code, key or password in its box. The box is
   empty even though one is saved, because Pushraker never shows it.
3. Press **Save & Apply**. If the printer refuses what you typed, or can't
   be reached, the window says so in red and why. A refused one isn't saved.

The printer keeps all its settings.

<a id="another-printer-answers"></a>

## "Another printer answers at…"

A router can also give a printer's address to another printer. When
Pushraker is certain that another printer answers, it doesn't connect to
that printer and sends one notification. The printer's **General** tab
then says "Another printer answers at" and the address, with two buttons:

- **Change address:** the printer has moved to another address. Enter it,
  as in [The printer has a new IP address](#new-address).
- **It's the same printer:** it is the same printer with a new part, for
  example a new mainboard. Pushraker connects to it again.

<a id="replacing-a-printer"></a>

## Replace a printer

You sold a printer or it broke, and the new one should get the old one's
settings.

**A Klipper printer replaced by another one of the same model:** open the
old printer's **General** tab, type the new printer's **IP address** and
press **Save & Apply**. Change **Printer name** if you like. The settings
stay.

**Any other printer, or another model:** move the settings with a backup.
Most printers without Klipper are known to Pushraker by their serial
number, so it doesn't accept another printer in their place.

1. Under **Pushraker › General**, press **Backup ▾** and download a
   [backup](backup.md).
2. [Remove](#removing-a-printer) the old printer.
3. [Add](#adding-a-printer) the new one.
4. Under **Pushraker › General**, press **Restore / Import…** and choose
   the backup. Beside the old printer's name, choose **Onto** and the new
   printer. For every other printer, choose **Don't restore**.

If the new printer is another model, the window shows a warning. You can
still restore.

Afterwards:

- Add the [print-end macros](print-end-macros.md) to the new printer, if it
  is a Klipper printer.
- Press **Done** beside each
  [maintenance reminder](printer-settings.md#maintenance-reminders), so
  that its hours start at 0.

<a id="removing-a-printer"></a>

## Remove a printer

1. Turn the printer on, so that Pushraker can take away what it added to
   it.
2. Under **Pushraker › Printers**, press **Remove** beside the printer.
3. Press **Save & Apply** and confirm.

The printer's settings and history in Pushraker are deleted. To keep the
settings, make a [backup](backup.md) first.

Pushraker also removes its macros, its link in Mainsail and its page on
HelixScreen from the printer. If the printer doesn't answer, **Remove
anyway** removes it from Pushraker only, and those things stay on the
printer. They do no harm; the next section says how to remove them.

<a id="removing-by-hand"></a>

## Remove what Pushraker added to a printer, by hand

This is for Klipper printers. Pushraker adds nothing to other printers.
The files that Pushraker puts on a printer say at their top how to remove
them, and the same steps are below. Do them while nothing is printing.
Mainsail and Fluidd, the printer's web pages, show the files in steps 1 to
4.

1. If Pushraker runs on another computer, remove the printer there first.
   A Pushraker that is still connected can put its files back.
2. In your own macros and in your slicer's G-code, delete every line that
   starts with `_PUSHRAKER_`. Lines that you added with an older version
   of Pushraker are named `_PRINT_END_NTFY`, `_CANCEL_PRINT_NTFY` and
   `_NTFY_PAUSE_REASON`. Do this before the next steps: a macro that calls
   a command that no longer exists may stop there.
3. In `printer.cfg`, delete the line `[include pushraker.cf?]` (or
   `[include pushraker.cfg]`), the line `[include pushraker_wrap.con?]` (or
   `[include pushraker_wrap.conf]`), and the comments right above them.
4. Delete the files `pushraker.cfg` and `pushraker_wrap.conf`, and the
   copies of `printer.cfg` from before each change, whose names begin with
   `printer.cfg.pushraker-`. On some printers Klipper doesn't start when a
   file is missing that `printer.cfg` still includes, so do step 3 first.
5. Restart Klipper.
6. For the link in Mainsail's sidebar, open the file `.theme/navi.json` and
   delete the entry titled "Push notifications".
7. For the page on HelixScreen, delete the folder
   `helixscreen/plugins/pushraker` and restart HelixScreen.

<a id="uninstalling-pushraker"></a>

## Uninstall Pushraker from a printer

This is for Pushraker installed on the printer itself. If it came with the
printer's firmware or with a plugin for it (Bespok3d, Kiln OS, Zmod), turn
it off or uninstall it there first. Then delete `pushraker.conf`,
`pushraker.secrets` and the folder `pushraker` as in the steps below.

The simplest way is to run the command that installed it again, with
`--uninstall --purge` after it. With pip, run
`python -m pushraker uninstall --purge` with Moonraker's Python, then
`pip uninstall pushraker`.

To do it by hand, first
[remove what Pushraker added to the printer](#removing-by-hand). Then:

1. In `moonraker.conf`, delete the section `[pushraker]`, up to the next
   line in square brackets.
2. Delete the file `pushraker.py` in the folder `components` of Moonraker,
   the program that Pushraker runs in.
3. Restart Moonraker. Do this before the next steps, because Pushraker
   still writes a file when Moonraker stops.
4. Beside `moonraker.conf`, and in the folder `config` of `printer_data`,
   delete every file whose name begins with `pushraker` or ends in
   `.bak-pushraker`, and each copy named `moonraker.conf.pushraker-` with a
   date after it.
5. In the folder `printer_data`, delete every file and folder whose name
   begins with `pushraker`. Do the same in its folder `logs`.
6. Delete the folder `pushraker-install`. If you used pip, run
   `pip uninstall pushraker` instead, and delete the folder
   `pushraker.before` in the folder `site-packages`, if there is one.
7. If there is a file `pushraker-page.conf` in one of the folders of
   `/etc/nginx`, delete it and restart nginx, the printer's web server.

If another printer on the same computer has Pushraker too, leave out steps
2 and 6: both printers can use those files.
