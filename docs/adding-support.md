[Pushraker](../README.md) › Adding support for your printer

# Adding support for your printer

Pushraker works with any printer that runs Klipper and Moonraker, but
it knows some printer models better than others. If some notifications
don't arrive on your printer, or arrive with wrong information, a
diagnostics file from your printer lets us add what is missing.

This page explains how to make a diagnostics file that covers
everything Pushraker reports on. The steps make the printer do each
thing once (calibrate, load filament, pause, run out of filament, lose
power) while Pushraker records what the printer reports.

**Skip any step that doesn't apply to your printer.**

1. In Pushraker, go to **Pushraker › About** and turn on **Debug
   logging**.
2. From the printer's screen, run each calibration the printer has (bed
   levelling, Z offset, input shaping and so on).
3. Load filament, then unload it. If your printer has more than one
   toolhead, or a multi-material unit (a unit that feeds several
   filaments to the printer, such as an MMU or an AMS), do this on two
   toolheads or slots.
4. If your printer has auto refill (another toolhead or slot takes over
   when filament runs out), turn it on. Load a short length of filament
   (about 1 metre) into one toolhead or slot, and the rest of the spool
   into a second. Make sure the printer recognises them as the same
   filament.
5. Print an object of at least 8 layers. Enable every pre-print
   calibration your printer offers (bed levelling, flow calibration,
   input shaping, vibration compensation and so on), so that the
   diagnostics file records how long each one takes.
   - If your printer has more than one toolhead, or a multi-material
     unit, the object should have at least 2 colours. Make the short
     length from step 4 its main filament.
   - If your printer has a heated chamber, set a chamber temperature.
6. After layer 1, pause the print from the printer's screen, then
   resume.
7. If your printer has only one toolhead and no multi-material unit,
   cut the filament above the toolhead with scissors. Let the printer
   keep printing until the filament runs out and the printer stops.
   Reload filament, and resume.
8. Once the printer is laying down filament again, unplug it. Wait 30
   seconds, plug it back in, and wait another 30 seconds. Press Resume
   if the printer offers it. If it doesn't, start the print again from
   the beginning.
9. Let the print finish, and clear it from the build plate.
10. Start the print again with every pre-print calibration turned off,
    and cancel it after layer 1.
11. If your printer has a filament dryer, run a drying cycle of any
    length until it is complete.
12. In Pushraker, go to **Pushraker › About** and press **Download
    diagnostics**.

When the diagnostics file is ready, turn **Debug logging** off.

Passwords, keys, IP addresses and Wi-Fi names are removed from the
diagnostics file. **It may still contain identifying information.** Use
caution when sharing. [Diagnostics](guide.md#diagnostics) in the guide
lists what the file holds and what is removed.

## Next steps

**Send us the diagnostics file.** Open a
[printer support issue](https://github.com/noon92/pushraker/issues/new?template=issue.yml&kind=Add+support+for+a+printer)
and attach the file. Issues are public: anyone can read them and
download the file.

### Rather not share your diagnostics?

You can add support for your printer yourself, on your own or with an
AI assistant. The **[porting guide](porting-guide.md)** explains how,
step by step, for you or for the AI assistant.
