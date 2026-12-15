[pushraker](../README.md) › [Porting guide](porting-guide.md) › Helping support your printer

# Helping support your printer

pushraker works on your printer, but some notifications don't? Do the
steps below, then send us a diagnostics file. Skip any step that doesn't
apply to your printer.

1. From the printer's screen, run each calibration it has (bed levelling,
   Z offset, input shaping…).
2. Load filament, then unload it. More than one toolhead, MMU or AMS:
   do it on two of them.
3. Slice an object of at least 8 layers, with bed levelling on. If you
   can, add a pause at layer 3. More than one toolhead, MMU or AMS: use
   two colours. Heated chamber: set a chamber temperature.
4. Start the print. After layer 1, pause it from the screen, then resume.
   If you added the pause, it pauses again at layer 3: resume.
5. Cut the filament above the toolhead with scissors. Let it keep
   printing until the filament runs out and the printer stops. Reload,
   and resume.
   - If your printer has "auto refill" (another toolhead or slot takes
     over when the filament runs out): turn it on and load the same
     filament in two first. The printer should switch by itself.
6. Unplug the printer. Wait 30 seconds, plug it back in. Resume the print
   if it offers.
7. Let the print finish, and let the bed cool down.
8. Start the print again, and cancel it after a minute.
9. Filament dryer: run a drying cycle to the end (any length).
10. **Pushraker › About › Download diagnostics.** Send us the file.

⚠️ Passwords, keys, IP addresses and Wi-Fi names are removed from it.
Look it over before sending, and don't post it publicly.
