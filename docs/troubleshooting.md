[Pushraker](../README.md) › [Guide](guide.md) › Troubleshooting, history and diagnostics

# Troubleshooting, history and diagnostics

This page helps you find out why a notification didn't arrive, and how to
send the developers what they need to help you.

- [Notifications stopped coming](#no-notifications-arrive)
- [Another problem](#troubleshooting): pictures, emails, one service, the page
- [See what was sent](#notification-history): Pushraker's history
  - [How much is kept](#how-much-is-kept)
- [The disk is almost full](#disk-almost-full)
- [The printer is low on memory](#low-ram-mode): low RAM mode
- [Send a file to the developers](#diagnostics): diagnostics
  - [Send it to the Pushraker team](#sending-the-file-to-the-pushraker-team)
  - [What is removed from it](#what-is-removed)
  - [Debug logging](#debug-logging)
- [Ask a question](#ask-a-question)

<a id="no-notifications-arrive"></a>

## Notifications stopped coming

Go through these in order:

1. **Is the printer connected?** Open the printer's **General** tab. If it
   says **Printer offline** or "Another printer answers at" in red, see
   [The printer has a new IP address](manage-printers.md#new-address) or
   [Its access code, key or password changed](manage-printers.md#access-code).
2. **Are notifications on?** On the same tab, **Enable notifications** has
   to be ticked. If the line under it says "This print is muted", press
   **Unmute**.
3. **Was it sent?** Open [**Pushraker › History**](#notification-history)
   and click the notification.
   - **Not sent: Do not disturb:** see
     [Do not disturb](quiet.md#do-not-disturb).
   - **Muted** or **Code muted:** see
     [Mute this print](quiet.md#mute-this-print) or
     [Mute error codes](quiet.md#mute-error-codes).
   - ⚠️: the destination didn't receive it. The reason is under **Sent
     to**.
   - It isn't in the list: on the printer's **Stock notifications** tab,
     check that the notification is on and that a destination is ticked
     for it.
4. **Does the destination work?** Press **Send Test** on the destination's
   tab. If the test arrives, your phone and the service are fine.
5. **Still nothing?** Look for lines that start with `[pushraker]` in the
   file `printer_data/logs/moonraker.log`. Standalone, look in
   `pushraker.log` in Pushraker's data folder; with Docker, run
   `docker logs pushraker`.

The console in Fluidd and Mainsail also shows each notification as it is
sent, and each failure with its reason. **Reports to Klipper console**, on
the printer's **General** tab, sets how much is written to the console.

<a id="troubleshooting"></a>

## Another problem

**Notifications arrive without a picture.** The last line of the
notification says why. On a self-hosted ntfy server, attachments must be
turned on; see [ntfy server](destinations.md#ntfy-server).

**A self-hosted ntfy server sends no alert to an iPhone.** See step 7 of
[ntfy server](destinations.md#ntfy-server).

**No emails arrive.** Check the spam folder. The error `535` means a
wrong user name or password: Gmail needs an app password, and Brevo
needs an SMTP key. For the error `525` from Brevo, see
[Email](destinations.md#email).

**Telegram answers "press Start".** Open your bot in Telegram, send it
any message, and try again.

**Discord answers "the bot can't message you".** See
[Discord](destinations.md#discord).

**Slack doesn't alert your phone.** Slack only alerts you when a message
mentions you, unless you change the channel's notification settings. See
[Slack](destinations.md#slack).

**Pictures don't reach Slack or Home Assistant, but the text does.** The
Slack app needs the permission `files:write`, and Home Assistant needs the
token of an administrator. See [Slack](destinations.md#slack) and [Home
Assistant](destinations.md#home-assistant).

**A destination's tab says that the Apprise installed there has no such
service.** Apprise is the software Pushraker sends with, and the version on
some printers is an older one. See [Other (Apprise
address)](destinations.md#other-apprise-address).

**No layer notifications arrive.** Pushraker needs layer information
from the slicer. Turn on layer information in your slicer's settings.

**The page says "Pushraker paused itself"** (Pushraker installed on a
printer). Pushraker protects your printer from itself. If Moonraker
stops within 90 seconds of starting, 3 times in a row, Pushraker stops
loading, so that the printer starts as it would without Pushraker. A
power cut within those 90 seconds counts too. While Pushraker is paused,
no notifications are sent. To start it again, press **Turn Pushraker
back on** on Pushraker's page. Then please
[download diagnostics](#diagnostics) and
[report the problem](https://github.com/noon92/pushraker/issues).

**The page says "Unknown name".** See
[Open Pushraker by a name of your own](tailscale.md#opening-pushraker-by-a-name-of-your-own).

**A picture is upside down.** See
[A picture is upside down or on its side](printer-settings.md#flip-or-rotate-pictures).

<a id="notification-history"></a>

## See what was sent

Pushraker keeps a record of the notifications it sent, so you can check
what was sent, what it looked like, and whether it arrived. The history
is kept on the printer (standalone: on the computer Pushraker runs on)
and is never sent anywhere.

**Pushraker › History** lists the notifications sent, newest first:
every printer's notifications, Pushraker's own (the system
notifications), and test notifications. Each entry names the printer it
belongs to. **Filter** narrows the list to **System notifications** or
to one printer.

- Click a notification to see it as each destination received it. **Sent
  to** lists, for each destination, whether the notification arrived,
  how many attempts it took, and when.
- A notification that came from G-code or from an incoming webhook says
  so at the top, and shows what Pushraker received.
  ([Incoming notifications](incoming.md) explains both.)
- ⚠️ on a notification means that at least one destination didn't
  receive it.
- **Muted** on a notification means that it wasn't sent because its
  print was muted, and **Code muted** that its error code is in
  [Mute error codes](quiet.md#mute-error-codes).
- A fault's notification shows its **Error code**, with a **Copy**
  button.
- **Clear history** deletes notifications from the history. It asks
  whose to delete: all of them, the system notifications, or the
  printers you tick. The notifications are deleted at once, after a
  short countdown.
- **Refresh** loads the list again.

### How much is kept

**Pushraker › General › Notification history** sets how much history
Pushraker keeps.

- **Keep** sets how many notifications are kept for each printer, and
  how many megabytes they may take. Whichever limit is reached first
  applies, and the oldest notifications are deleted first. The space the
  history takes at the moment is shown beside the fields.
- Setting **Keep** to 0 turns the history off.
- When Pushraker is installed on a printer, it keeps 27 notifications
  and 5 MB unless you change that, and at most 500 notifications and
  200 MB. Standalone, it keeps 50 notifications and 5 MB for each
  printer unless you change that, with no upper limit.
- The new numbers are saved with **Save & Apply**. If a smaller number
  would delete notifications already kept, red text says how many.
- With the history off, Pushraker's log still records when each
  notification was sent and to which destination, but not what it said.

To keep no history for one printer, clear **Enable notification
history** on that printer's **General** tab. That printer's
notifications are deleted when you press **Save & Apply**, and no more
are kept. System notifications are kept whatever this setting says.

<a id="disk-almost-full"></a><a id="when-the-disk-is-almost-full"></a>

## The disk is almost full

When little room is left on the disk Pushraker writes to (the printer's
own; standalone, the disk of the computer Pushraker runs on), Pushraker
stops writing what can wait. Notifications are still sent, with their
pictures. Red text above the **Save & Apply** button says how much room is
left, and the notification
[Disk almost full](notifications.md#disk-almost-full) tells you once.

Until there is room again:

- No notifications are added to the history, and Pushraker's log isn't
  written.
- Plugins, updates, Pushraker's macros and diagnostics files have to wait.
  Pressing their button says so.
- On a printer, Pushraker deletes files of its own to make room, and then
  the oldest notifications in its history. The newest five always stay.
  Your G-code files, timelapses and other files are never deleted.
- Settings can still be saved until the disk is completely full. Then
  Pushraker says that nothing was saved. What you typed stays on the page,
  so you can delete some files and press **Save & Apply** again.

<a id="low-ram-mode"></a>

## The printer is low on memory

This section is about Pushraker installed on a printer. When less than 10% of
the printer's memory (RAM) is free during a print, Pushraker goes into low RAM
mode, to leave the memory for the print. A
[Pushraker errors](notifications.md#pushraker-errors) notification tells you.

In low RAM mode:

- Only faults and **Print complete** are sent. Print started, pauses, progress,
  layers and the rest are not sent. A pause because of an error code still is,
  and so is a custom notification with max priority.
- Only **Print complete** has a picture.
- Diagnostics, updates, plugins, live video and the pictures in the notification
  editor have to wait. They also wait when nothing is printing.

When more than 15% is free again, or a minute after the print has ended,
Pushraker sends everything as usual. If it happens often, restart the printer,
and remove programs you added to it and don't need.

<a id="diagnostics"></a>

## Send a file to the developers

A diagnostics file is one .zip file that holds what is needed to look
into a problem or to
[add support for a printer](adding-support.md).

1. Under **Pushraker › About**, press **Download diagnostics**.
2. Choose what to include:
   - **All diagnostics** includes everything listed below.
   - **Pushraker only** includes a summary of Pushraker's settings and
     Pushraker's own lines from the log, and nothing else from the
     printer. Standalone, it includes Pushraker's own log and the list of
     what is installed, and nothing from any printer.
   - Standalone with several printers, you can also choose one printer.
3. Gathering runs in the background, so you can close the page. Press
   **Cancel**, next to the progress bar, to stop it.
4. When the file is ready, download it, or press
   [**Send to Pushraker team**](#sending-the-file-to-the-pushraker-team).

The file holds the printer's logs from the last 3 days, its
configuration files, the last file printed, the printer's state,
Pushraker's settings and Pushraker's memory use.

The notification history and its photos are left out unless you tick
**Include notification history and images** first. They hold the most
that is personal, and they make the file much larger.

- When the file is ready, the **Diagnostics ready** notification sends
  its link. (The notification is set under **Pushraker › General ›
  System notifications**.) **Pushraker › About** shows the same link.
- If **Pushraker › About** is open when the file is ready, the download
  starts by itself. On every tab, a banner at the top says that the file is
  ready.
- The file is kept for 24 hours and then deleted. Press **Delete** to
  delete it sooner. Making a new diagnostics file replaces the old one.
- Pushraker never sends the file anywhere by itself. The notification
  carries only the link to it.
- On a printer, the file is saved in Moonraker's logs folder.
  Standalone, it is saved in Pushraker's data folder.
- On a printer, diagnostics can't be made while the printer is printing
  or when the printer has less than 100 MB of free disk space, and
  gathering stops if a print starts. This keeps Pushraker from slowing
  the printer during a print.

<a id="sending-the-file-to-the-pushraker-team"></a>

### Send it to the Pushraker team

Next to the finished file, **Send to Pushraker team** uploads it to the
Pushraker project, so that you don't have to attach it to a public
GitHub issue. (The button is shown only where this Pushraker has
somewhere to send it.)

- Nothing is sent unless you press the button and then **Send**.
- Diagnostics and logs are anonymized, but may still contain
  identifying information. The file is stored privately, only the
  Pushraker project can read it, and it will never be made public.
- It is deleted 60 days after it was sent. A file that was only partly
  sent, and not sent again, is deleted after 12 hours.
- The upload shows its percent, and **Cancel** stops it. A send that
  was stopped, failed, or cut off by a restart goes on from where it was
  when you send again, and a file that was already sent is found, not
  sent twice.
- Every diagnostics file has an **identifier**: six letters and digits,
  in the file's name and inside the file. At **Upload complete** the
  box shows it. **Open a GitHub issue** opens the issue form with the
  identifier already in its **Diagnostics identifier** field, and with
  this install's details filled in (the version, the printers' models,
  where Pushraker runs, what is installed; no printer names or
  addresses). There you choose what it is
  (add support for a printer, bug report, feature request). That is how the
  file is matched to your issue. The Pushraker team doesn't reply by email.
- A file above 50 MB is sent in parts. One address can send only a few
  files a day.
- On a printer, the file can't be sent while the printer is printing; a
  print that starts during the upload stops it.

<a id="what-is-removed"></a>

### What is removed from it

Before anything is written to the file, Pushraker removes passwords,
keys and tokens; IP, MAC and email addresses; phone and card numbers;
notification and server addresses; and Wi-Fi names, serial numbers and
user names.

⚠️ The file may still contain identifying information. Use caution when
sharing.

### Debug logging

**Debug logging**, under **Pushraker › About**, records everything the
printer reports, and Pushraker's memory use every 30 seconds. It is
meant for [adding support for your printer](adding-support.md) and for
looking into a problem.

- Debug logging turns on or off as soon as you tick or clear the box,
  without **Save & Apply**.
- **Maximum log size** sets how large the debug log may grow: 150 MB
  unless you change it, and never less than 10 MB. The free disk space
  is shown beside the field, and the log never takes more than half of the free space.
- With debug logging on, a diagnostics file made on a printer holds the
  whole debug log.
- Standalone, debug logging can be turned on before any printer is
  added, so that the first printer is recorded from the moment it is
  added.

Turn debug logging off when you are done.

## Ask a question

For other questions, ask in the
[pushraker channel ↗](https://discord.com/channels/1086575708903571536/1561488591228510308)
on the Snapmaker Discord server. You need to
[join the server ↗](https://discord.com/invite/snapmaker-official-1086575708903571536)
before the channel opens.
