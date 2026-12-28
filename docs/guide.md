[Pushraker](../README.md) › Guide

# Beginner's guide

This guide explains how to set up Pushraker after
[installing](installation.md) it, and where to find everything else.

 **This is easier than it looks, I swear.**

## In this guide

- **Start here**
  - [Setup](#setup): the first notification, in five steps
  - [The settings page](#the-settings-page): what is where
- **Printers**
  - [Add, change or remove a printer](manage-printers.md): a new IP
    address, another access code, a replaced printer
  - [A printer's settings](printer-settings.md): the camera and upside-down
    pictures, time left, maintenance reminders, print cost
  - [Print-end macros](print-end-macros.md): a picture of the finished
    print before the print head parks
  - [Compare printers](printers.md): what works on which printer
- **Notifications**
  - [Destinations](destinations.md): compare and set up the services that
    notifications go to
  - [Notifications](notifications.md): what is sent and when
  - [Buttons on notifications](buttons-links.md)
  - [Do not disturb and muting](quiet.md)
  - [Edit a notification](templates.md): its text and picture
  - [Write your own notification](custom-notifications.md)
  - [Send from a macro, script or another program](incoming.md)
  - [Share a notification](notification-files.md), or have an AI write one
- **Looking after Pushraker**
  - [Open Pushraker and your printers away from home](tailscale.md), and
    Pushraker's address and password
  - [Backup, moving to another computer, and reset](backup.md)
  - [Updates](updates.md)
  - [Plugins and harnesses](plugins.md): add-ons for multi-material units,
    dryers, touchscreens and cameras
- **When something goes wrong**
  - [Troubleshooting](troubleshooting.md): notifications stopped, no
    pictures
  - [See what was sent](troubleshooting.md#notification-history)
  - [Send a file to the developers](troubleshooting.md#diagnostics)
- **For the curious**
  - [Values for templates](values.md): what a notification's text can show
  - [Configuration file](configuration-file.md): settings by hand
  - [Third-party software](third-party.md): what Pushraker uses, and its
    licenses

## Setup

Pushraker sends nothing until you have told it where notifications go
and turned notifications on.

1. Open Pushraker's settings page. Its address depends on how you
   installed Pushraker; the [installation](installation.md) page for
   your printer gives it.

   Standalone, [add your printers](manage-printers.md#adding-a-printer)
   first.

   When Pushraker is installed on the printer, it may first ask which
   printer it is on, and show only the **Printer** tab. Check **Printer
   harness** (the part of Pushraker that knows your printer model) and
   **Name**, then press **Save & Apply**. Pushraker then offers the
   [print-end macros](print-end-macros.md) and the plugins for the
   printer's hardware, and shows the rest of the menu.
2. Add a destination. A destination is a place notifications go: a push
   service on your phone, an email account or a webhook. Under
   **Destinations** in the menu, press **+ Add destination**, choose its
   **Type** and fill in its settings. [Destinations](destinations.md)
   explains each type. Press **Send Test** on the destination's tab to
   check that a notification arrives. The new destination starts with
   the notifications that are on by default.
3. On the printer's **General** tab, tick **Enable notifications**.
4. On the printer's **Stock notifications** tab, choose which
   notifications you want. Tick them in the column that has
   your destination's name. With more than one destination, the column is
   called **Send to**, and you choose the destinations each notification
   goes to. When notifications are
   enabled and no notification goes to any destination, red text above
   **Save & Apply** says **No notifications chosen**; its **Choose**
   link opens this tab. Press **Edit** next to a
   notification to change its priority, its picture or its text.
   [Notifications](notifications.md) describes each notification.
5. Press **Save & Apply**. The changes take effect at once, even during
   a print.

To keep notifications quiet at night or on some days, add times on the
**Do not disturb** tab: [Do not disturb](quiet.md#do-not-disturb).

## The settings page

The menu of the settings page has three parts.

- **Pushraker** holds the settings that apply to every printer:
  **General** (backup, notification history, Pushraker's own
  notifications, reset), **Plugins and harnesses**,
  [**Do not disturb**](quiet.md#do-not-disturb),
  [**History**](troubleshooting.md#notification-history) and **About**
  (updates, logging and diagnostics). When Pushraker runs standalone, this part also has
  **Printers**, where you add printers, and
  [**Tailscale**](tailscale.md). When Pushraker is installed on the
  printer, a new install also has **Printer**, where you check which
  printer it is on.
- **Destinations** has one tab for each destination.
- **Printers** lists each printer, with the printer's own tabs:
  **General**, [**Buttons/links**](buttons-links.md), **Stock
  notifications** (the notifications that come with Pushraker) and
  **Custom notifications** (the ones you write). A custom notification
  can wait until something
  [has lasted for a while](custom-notifications.md#something-that-lasts-for-3-minutes),
  for example a pause of 10 minutes. To try out a notification before you
  rely on it, [set the conditions for its
  preview](templates.md#set-preview-conditions).

<a id="self-hosting-a-push-server"></a>

## Sections on other pages

Earlier versions of Pushraker link to these sections of the guide. Each one
now has a place on another page.

- <a id="removing-by-hand"></a>[Remove what Pushraker added to a printer, by hand](manage-printers.md#removing-by-hand)
- <a id="standalone-off-the-printer"></a>[Standalone](install-standalone.md)
- <a id="adding-printers"></a>[Add a printer](manage-printers.md#adding-a-printer)
- <a id="removing-a-printer"></a>[Remove a printer](manage-printers.md#removing-a-printer)
- <a id="camera"></a>[Camera](printer-settings.md#camera)
- <a id="turn-on-light-for-pictures"></a>[Turn on light for pictures](printer-settings.md#turn-on-light-for-pictures)
- <a id="time-left-and-eta"></a>[Time left and ETA](printer-settings.md#time-left-and-eta)
- <a id="maintenance-reminders"></a>[Maintenance reminders](printer-settings.md#maintenance-reminders)
- <a id="print-cost"></a>[Print cost](printer-settings.md#print-cost)
- <a id="mainsail-sidebar-link"></a>[Mainsail sidebar link](printer-settings.md#mainsail-sidebar-link)
- <a id="print-end-macros"></a>[Print-end macros](print-end-macros.md)
- <a id="do-not-disturb"></a>[Do not disturb](quiet.md#do-not-disturb)
- <a id="mute-this-print"></a>[Mute this print](quiet.md#mute-this-print)
- <a id="stop-reminding"></a>[Stop reminding](quiet.md#stop-reminding)
- <a id="mute-error-codes"></a>[Mute error codes](quiet.md#mute-error-codes)
- <a id="address-port-and-password"></a>[Pushraker's address, port and password](tailscale.md#address-port-and-password)
- <a id="opening-pushraker-by-a-name-of-your-own"></a>[Open Pushraker by a name of your own](tailscale.md#opening-pushraker-by-a-name-of-your-own)
- <a id="plugins"></a>[Plugins and harnesses](plugins.md)
- <a id="on-the-printer-screen-helixscreen"></a>[HelixScreen](plugins.md#helixscreen)
- <a id="notification-history"></a><a id="the-history-tab"></a>[Notification history](troubleshooting.md#notification-history)
- <a id="how-much-is-kept"></a>[How much history is kept](troubleshooting.md#how-much-is-kept)
- <a id="when-the-disk-is-almost-full"></a>[The disk is almost full](troubleshooting.md#disk-almost-full)
- <a id="backup"></a>[Backup](backup.md#backup)
- <a id="restoring-a-backup"></a>[Restore a backup](backup.md#restoring-a-backup)
- <a id="reset"></a>[Reset](backup.md#reset)
- <a id="updates"></a>[Updates](updates.md)
- <a id="troubleshooting"></a>[Troubleshooting](troubleshooting.md)
- <a id="diagnostics"></a>[Diagnostics](troubleshooting.md#diagnostics)
- <a id="sending-the-file-to-the-pushraker-team"></a>[Send the file to the Pushraker team](troubleshooting.md#sending-the-file-to-the-pushraker-team)
- <a id="what-is-removed"></a>[What is removed from diagnostics](troubleshooting.md#what-is-removed)
- <a id="debug-logging"></a>[Debug logging](troubleshooting.md#debug-logging)
- <a id="other-pages"></a>[All pages](#in-this-guide)
- <a id="choosing-a-service"></a>[Choosing a service](destinations.md#choosing-a-destination)
- <a id="ntfy-server"></a>[ntfy server](destinations.md#ntfy-server)
- <a id="gotify"></a>[Gotify](destinations.md#gotify)
- <a id="gotify-server"></a>[Gotify server](destinations.md#gotify-server)
- <a id="telegram"></a>[Telegram](destinations.md#telegram)
- <a id="discord"></a>[Discord](destinations.md#discord)
- <a id="email"></a>[Email](destinations.md#email)
- <a id="webhook"></a>[Webhook](destinations.md#webhook)
- <a id="status-card"></a>[Status card](destinations.md#status-card)
- <a id="security"></a>[Security](destinations.md#keeping-it-safe)
- <a id="templates"></a><a id="adding-data"></a>[Templates](templates.md)
- <a id="priority"></a><a id="topic"></a>[Priority and topic](templates.md#priority-topic-image)
- <a id="images"></a>[Images](templates.md#image)
- <a id="filters"></a><a id="formats"></a>[Filters](templates.md#filters)
- <a id="custom-notifications"></a>[Custom notifications](custom-notifications.md)
- <a id="pushraker-values"></a><a id="names"></a>[Pushraker's values](values.md)
- <a id="print-job-values"></a>[Print job values](values.md#print-job-values)
- <a id="toolheads"></a>[Toolheads](values.md#toolheads)
- <a id="event"></a><a id="eventtime"></a>[event](values.md#event)
- <a id="machine"></a>[machine](values.md#machine)
- <a id="incoming-external-notifications"></a>[Incoming notifications](incoming.md)
- <a id="from-g-code-and-macros"></a><a id="notifications-from-macros-and-g-code"></a>[From G-code and macros](incoming.md#from-g-code-and-macros)
- <a id="incoming-webhooks"></a>[Incoming webhooks](incoming.md#incoming-webhooks)
- <a id="what-it-provides"></a>[What Pushraker sends](notifications.md)
- <a id="why-a-print-paused"></a>[Why a print paused](notifications.md#why-a-print-paused)
- <a id="requirements"></a>[Requirements](installation.md#requirements)
- <a id="features-by-printer"></a>[Features by printer](printers.md)
- <a id="creality-hi"></a><a id="what-works-on-the-hi"></a>[Creality Hi](printers/creality-hi.md)
- <a id="adding-support"></a>[Adding support for your printer](adding-support.md)
- <a id="configuration-file"></a>[Configuration file](configuration-file.md)
