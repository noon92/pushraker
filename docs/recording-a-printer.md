[pushraker](../README.md) › [Porting guide](porting-guide.md) › Recording a printer

# Recording a printer

Want pushraker on your printer? Record it doing a few everyday things.

Do the parts that fit your printer. Skip anything you can't do: just say
so. Nothing here changes your printer.

## Start

1. Start the recorder you were sent.
2. Write down the time of each step below.
3. Have a small print ready: at least 5 layers, with **bed levelling
   on** and a **pause at layer 3** (your slicer's "pause at layer").

## Every printer

- [ ] From the screen, run each calibration it has (bed levelling, Z
  offset, input shaping…).
- [ ] Load filament, then unload it.
- [ ] Print the small file. Resume after its pause.
- [ ] Pause it yourself from the screen, then resume.
- [ ] Let it finish. Leave the printer alone until the bed is cold.
- [ ] Print it again. Cancel it after a few layers.
- [ ] During a print, cut the filament above the toolhead. Reload and
  resume.

**Klipper printers only:**

- [ ] In the web page, restart the firmware.
- [ ] While idle, press emergency stop, then restart the firmware.

## More than one toolhead

- [ ] Print a file that uses two toolheads.
- [ ] Load and unload the second toolhead.
- [ ] If it can refill from another toolhead: turn that on, put the same
  filament in both, cut the one printing.

## MMU or AMS

- [ ] Load a slot, then unload it. Then another slot.
- [ ] Print something with at least 3 colour changes.
- [ ] Put the same filament in two slots, turn on auto refill, and cut
  the one printing.

## Heated chamber

- [ ] Print with a chamber temperature set.

## Filament dryer

- [ ] Run a drying cycle to the end (any length).
- [ ] Start another, stop it early.

## Errors

Only if it's safe and easy on your printer:

- [ ] Start a print with the build plate off.
- [ ] Open the door during a print.

## Power (do last)

- [ ] **Klipper:** stop and send the recorder first.
- [ ] Switch the printer off, wait a minute, switch it on.
- [ ] During a print, switch it off at the wall. Wait a minute, switch it
  on, and resume if it offers.

## Send it

1. Send the recording (the recorder's send command).
2. If pushraker is on your printer or reaches it: Pushraker › About ›
   **Download diagnostics**.
3. Send both, with your list of times.

⚠️ Passwords, keys, IP addresses and Wi-Fi names are removed. File names,
printer names and anything you typed in your printer's settings may
stay. Look it over before sending, and don't post it publicly.
