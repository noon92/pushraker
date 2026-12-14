[pushraker](../../README.md) › [Installation](../installation.md) › Bambu Lab A1 and A1 mini

# Bambu Lab A1 and A1 mini

*Preliminary: tested on one A1 mini (firmware 01.03.30), over a VPN.*

Experimental, untested: the A2L (the A1 harness), the P1P and P1S (their
own harness, the same protocol and camera).

## Install

Nothing goes on the printer. Pushraker runs on another computer on the
same network: [standalone](../install-standalone.md) (Docker or pip).

Then, on pushraker's page, **Add printer**:

1. **Scan**, and pick the printer from **Found printers…**. Or type its
   **IP address** and choose the model under **Printer harness**. In Docker, run
   with `--network host` (instead of `-p`) for the scan to also hear
   printers announce themselves (their own names, printers on other
   subnets).
2. **Access code:** on the printer's screen, **Settings › Network**. The
   serial number fills in by itself.
3. **Add printer**, then **Save & Apply**.

LAN Only mode isn't needed: pushraker only reads the printer.

Next: [set it up](../guide.md).

## Picture before the park

For the Print complete picture while the print is still on the bed: in
the slicer (Bambu Studio, Orca), **Printer settings › Machine G-code ›
Machine end G-code**, add this as the first line:

```
M1002 gcode_claim_action : 199 ; pushraker: print done
```

Without it, the picture is taken after the printer parks.

## What works

- The print job: started, paused (and why), resumed, complete, cancelled,
  progress, layers, time left (the printer's own estimate)
- Errors and warnings, with Bambu's own text (HMS codes and print
  errors)
- Camera pictures
- The model preview and the slicer's estimate, from the job's file on the
  SD card
- Upcoming pauses the slicer added
- The AMS Lite (or a BMCU) in templates: `mmu.ams`, slots 1 to 4, and
  the external spool, `mmu.ams.external`
- AMS runout, and the automatic switch to a spool of the same filament
  (naming both slots)
- **UI link:** **Bambu Handy** (the default) gives notifications a
  **Handy app** button that opens Bambu Handy on Android and iPhone. On an
  iPhone, Handy may show an "unsupported link" error: a limitation of
  Bambu's app, and harmless. Or
  **Custom URL**, your own page for the printer: a **Web UI** button.
- **Live Camera link:** **Pushraker's live view** (standalone: the
  printer's camera, served by pushraker, about one picture a second; it
  needs pushraker's address set under **Pushraker › General**, and to be
  reachable there), a **Custom URL**, or **None**.

Not on Bambu printers: macros, the Klipper console, notifications from
G-code and macros (incoming webhooks work), the Mainsail link,
HelixScreen, power loss recovery. Not yet: pre-print calibration
complete.

A calibration started from the printer's menu (**Settings ›
Calibration**) is a calibration, not a print: **Manual calibrations**
says when each part is done (bed levelling, vibration compensation, motor
noise).

## Other Bambu Lab printers

The X1 and H2 series talk the same way. There's no harness for them yet,
so they get what every Bambu printer has (the print job, errors,
the AMS, why it paused), untested. If you have one, send
**Pushraker › About › Download diagnostics** from it (see
[porting guide](../porting-guide.md#bambu-lab)).
