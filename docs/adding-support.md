[Pushraker](../README.md) › Adding support for your printer

# Adding support for your printer

Pushraker works on your printer, but some notifications don't? Do the
steps below, then send us a diagnostics file.

**Skip any step that doesn't apply to your printer.**

1. In Pushraker, go to Pushraker › About and turn on **Debug logging**.
2. From the printer's screen, run each calibration it has (bed levelling,
   Z offset, input shaping…).
3. Load filament, then unload it. If your printer has more than one
   toolhead, or an MMU or AMS, do it on two of them.
4. If your printer has auto refill (another toolhead or slot takes over
   when filament runs out): turn it on. Load a short length of filament
   (about 1 metre) into one toolhead or slot, and the rest of the spool
   into a second. Make sure the printer recognises them as the same
   filament.
5. Print an object of at least 8 layers. Enable every pre-print
   calibration your printer offers (bed levelling, flow calibration,
   input shaping, vibration compensation…): Pushraker learns how long
   each takes.
   - More than one toolhead, or an MMU or AMS: the object should have at
     least 2 colours. Make the short length from step 4 its main
     filament.
   - Heated chamber: set a chamber temperature.
6. After layer 1, pause the print from the screen, then resume.
7. Only one toolhead and no MMU or AMS: using scissors, cut the filament
   above the toolhead. Let it keep printing until the filament runs out
   and the printer stops. Reload, and resume.
8. Once the printer is laying down filament again, unplug it. Wait 30
   seconds, plug it back in, and wait another 30 seconds. Press Resume if
   the printer offers it. If it doesn't, start the print again from the
   beginning.
9. Let the print finish, and clear it from the build plate.
10. Start the print again with every pre-print calibration turned off,
    and cancel it after layer 1.
11. If your printer has a filament dryer: run a drying cycle of any
    length until it's complete.
12. In Pushraker, go to Pushraker › About › **Download diagnostics**.

Passwords, keys, IP addresses and Wi-Fi names are removed from the
diagnostics package. **It may still contain identifying information.**
Use caution when sharing.

## Next steps

**Send us the diagnostics file:** open a
[printer support issue](https://github.com/noon92/pushraker/issues/new?template=printer-support.yml)
and attach it. Issues are public.

### Rather not share your diagnostics?

Understandable. Add support for your printer yourself, on your own or
with an AI assistant: the **[porting guide](porting-guide.md)** walks
you, or the AI, through it.
