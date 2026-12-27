[Pushraker](../README.md) › [Guide](guide.md) › Do not disturb and muting

# Do not disturb and muting

This page explains how to make Pushraker quieter without turning a
notification off for good: at certain times, for one print, for one fault,
or for the repeats of one notification.

- [Do not disturb](#do-not-disturb): every night, or whenever you turn it on
  - [Set it up](#set-it-up)
  - [Good to know](#good-to-know)
- [Mute this print](#mute-this-print): nothing more about the print that is
  running, except faults
- [Stop reminding](#stop-reminding): no more repeats of one notification
- [Mute error codes](#mute-error-codes): never hear about one fault again

## Do not disturb

Do not disturb makes Pushraker quieter: on a schedule, for example every
night, or whenever you turn it on, for example for a film. It is on the
**Do not disturb** tab under **Pushraker** in the settings page's menu,
and can apply to every notification, or only to some destinations or
printers.

### Set it up

A new install has one already, **Do not disturb for 8 hours**, turned off.
While it is on, only faults and errors are sent, and after 8 hours it turns
itself off. You can change it or delete it.

To add your own, press **➕ Add new**. A **name** is optional. Under **Starts**, choose:

- **When I turn it on.** Do not disturb begins when you turn its switch
  on. It lasts for the number of hours that you set, or **Until I turn it
  off**. While it is on, the line under its name shows until when and how
  much time is left. When the time is over, the switch goes off, and
  everything you set stays for the next time.
- **On a schedule.** Do not disturb begins by itself on the days and at
  the time that you choose. Turning its switch off stops the schedule
  without deleting it.

**The switch works immediately**, without **Save & Apply**. Pushraker
remembers it, so you can close the page or restart Pushraker. Everything
else on the tab needs **Save & Apply**. If you use the switch while its
settings have unsaved changes, those are saved with it.

Press a name to open or close its settings. For a schedule:

- **The days of the week.** A blue day is chosen.
- **The time of day**, from one time to another, or **All day**. When
  the second time is earlier than the first, for example from 22:00 to
  07:00, the times run into the next day, and the days chosen are the
  days on which they start: with Friday chosen, Do not disturb lasts
  from Friday 22:00 to Saturday 07:00.

For both:

- **What it does:**
  - **Lower the priority by 1** sends each notification one priority
    lower, for example Default instead of High. With a larger number, up
    to 4, it is that many priorities lower. A notification's
    template can set its own priority; that priority is then the one
    lowered. A notification at the lowest priority stays there and is
    still sent. Each service has its own priorities, so one step is the
    next priority that arrives differently on that service. On Pushover,
    High and Max both become normal priority. On Telegram, a
    notification with a sound arrives without one. On Discord, a
    notification with a mention arrives without the mention, and one
    with a sound arrives silently. Email, webhooks and
    Signal have no priority and aren't changed.
  - **Only faults and errors** sends only the notifications that report
    a problem: **Error**, **Warning**, **Klipper shutdown**, **Power
    loss recovery**, **Driver running hot**, **Disk almost full**,
    **Possible print failure**, **Chamber heating faults**,
    **Dryer faults**, connection lost and **Pushraker errors**. A custom
    notification or an incoming notification is sent only when its
    priority is Max.
  - **Dark mode** disables
    [Turn on light for pictures](printer-settings.md#turn-on-light-for-pictures),
    for example at night in a bedroom. A picture taken in the dark is then
    black. A light that is already on stays on. The box is greyed out while
    no printer has **Turn on light for pictures** set to **Yes**; with
    several printers, one is enough. After a power cut, the light stays off
    until the printer knows the time. Dark mode goes by the printers that you choose below, whatever
    the destinations are.
  - **Send nothing** sends nothing at all, and doesn't turn on the light
    when it applies to every destination that the printer sends to. The other boxes can be ticked
    together; this box replaces them.
- **What it applies to:**
  - Under **Destinations**, **All destinations** includes every
    destination, also one that you add later. Clear it to choose the
    destinations yourself.
  - Under **Printers**, **All printers** includes the notifications of
    every printer, and Pushraker's own: Pushraker errors, updates, new
    hardware and diagnostics. Clear it to choose the printers yourself;
    **Pushraker** in the list stands for Pushraker's own notifications.
    With a single printer, the list is one checkbox, **Pushraker's own
    notifications**.

Then press **Save & Apply**. Do not disturb applies to a notification when
both its destination and its printer are included. Red text under a name
says when it does nothing, for example because its only destination
was removed.

You can add up to 8, for example one that lowers the priority every night
and one that sends nothing for the next two hours. The ones that you turn
on yourself are listed first. The order changes nothing: where two
overlap, both apply; if both lower the priority, the larger number
counts.

### Good to know

- A notification that isn't sent because of Do not disturb is never
  sent later, with a few exceptions: one repeat of
  [Repeat until dealt with](notifications.md#repeat-until-dealt-with),
  **Maintenance due**, **Pushraker updates**, which are sent when Do not
  disturb is over, and **Software updates**, which are sent at the next check
  for updates. [Notification history](troubleshooting.md#notification-history)
  shows it with **Not sent: Do not disturb** beside the destination.
- A schedule's times are in the time zone of the printer that the notification is
  about, which is **Time zone** on the printer's **General** tab, and
  follow the clock when it changes for summer time.
- While Do not disturb is on, a crescent moon stands beside the name of
  each printer and each destination that it applies to in the settings
  page's menu. Hovering over the moon shows until when. Pressing the moon
  opens the **Do not disturb** tab.
- A destination's tab shows the schedules that apply to it, and what is on now, with a link to
  the **Do not disturb** tab.
- A [backup](backup.md#backup) that includes the destinations includes Do
  not disturb. Restoring the destinations replaces it, and **Reset** of
  the destinations removes it. One that you turn on yourself is off after
  a restore.
- **Send Test** is always sent. When Do not disturb applies at that
  moment, the test's window says so.
- When a notification's template chooses its destinations, Do not
  disturb still applies to each of them.

## Mute this print

**Mute this print** stops the notifications about the print that is
running. Faults still arrive: errors, warnings, shutdowns, **Disk almost
full**, **Power loss recovery**, **Possible print failure**, a hot stepper driver, a chamber
or dryer heating fault, and a lost connection.
Pushraker's own notifications (its errors and updates) and notifications
from an [incoming webhook](incoming.md#incoming-webhooks) also still
arrive. The print's own end (Print complete or Print cancelled, and Bed
cooled) is the last thing that isn't sent. The next print is not muted.

There are two places to mute a print:

- On the printer's **General** tab, while the printer prints, a line
  under **Enable notifications** names the print. Press **Mute this
  print**. The same line then reads "This print is muted", and its
  button is **Unmute**.
- The notifications about a running print have a **Mute this print**
  button, the third one, unless you chose another button there. It opens
  a small Pushraker page, and nothing is muted yet: press **Mute this
  print** on the page to mute, and **Unmute** on the same page to undo
  it. You can also choose it for another of the three buttons, on the
  printer's [Buttons/links](buttons-links.md#choosing-the-buttons) tab
  or in the notification's editor. The link works only for the print the
  notification was about, and it works without logging in (standalone
  with a password).

A muted print stays muted when Pushraker or the printer restarts.
[Notification history](troubleshooting.md#notification-history) marks the first
notification of each kind that a muted print held back as **Muted**.

Home Assistant, a phone shortcut or another program can mute a print too.
See [Mute a print from another program](incoming.md#mute-a-print-from-another-program).

## Stop reminding

**Print paused**, **Error** and **Klipper shutdown** can be
[repeated until dealt with](notifications.md#repeat-until-dealt-with),
and **Maintenance due** can be
[repeated](notifications.md#maintenance-due) until the job is done. A
**Stop reminding** button on these notifications ends the repeats once
you know about it.

While **Print paused** is set to be repeated, its third button is **Stop
reminding** in place of **Mute this print**, unless you chose another
button there. An error keeps its **Error page** button, and
**Maintenance due** its list of jobs, so for these open the
notification's editor and choose **Stop reminding (when repeated)** for
one of the three buttons. The button is on a notification only while the
notification is set to be repeated. It opens a small Pushraker page. Press **Stop reminding** there, and **Remind me
again** on the same page to undo it.

- Only the repeats of that one pause, error or maintenance job stop. The
  next one is sent and repeated as before, and so is another error that
  comes during the same pause.
- The printer isn't touched: a paused print stays paused.
- The link works until the pause, error or job is dealt with.

As with **Mute this print**, opening the link changes nothing by itself,
and the page works without logging in.

## Mute error codes

Some printers give faults a code: Anycubic Kobra printers, Bambu Lab
printers, Elegoo's Centauri Carbon 2 and Centauri 2, and the Snapmaker U1.
On these printers the **General** tab has **Mute error codes**. Enter the
codes of the faults you don't want to hear about, separated by commas, then
press **Save & Apply**.

- A fault with a muted code sends no Error or Warning notification.
- A print that pauses, fails or is cancelled because of that fault is
  still reported, and the notification names the code.
- To find a code, open the fault's notification in
  [Notification history](troubleshooting.md#notification-history): **Error code** shows
  the code, and **Copy** copies it.

Write a code the way you see it. Something that isn't a code is refused when
you save, and the page says which entry it was.

| Printer | What a code looks like, for example |
|---|---|
| Anycubic Kobra | `11518` (five digits) |
| Bambu Lab | `HMS_0300_0100_0001_0007` or `0300-0100-0001-0007`; the short codes on the printer's screen: `0300_400C` |
| Elegoo Centauri Carbon 2 and Centauri 2 | `1243` (three or four digits) |
| Snapmaker U1 | `0002-0532-0000-0002` |
