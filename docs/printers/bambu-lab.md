[Pushraker](../../README.md) › [Installation](../installation.md) › Bambu Lab A1 and A1 mini

# Bambu Lab A1 and A1 mini

*Preliminary: tested on one A1 mini (firmware 01.03.30), over a VPN.*

Experimental, untested: the A2L (the A1 harness), the P1P and P1S (their
own harness, the same protocol and camera).

## Install

Nothing goes on the printer. Pushraker runs on another computer on the
same network: [standalone](../install-standalone.md) (Docker or pip).

Then, on Pushraker's page, **Add a printer**:

1. **Scan**, and pick the printer from **Found printers…**. Or type its
   **IP address** and choose the model under **Printer harness**.
2. **Access code:** on the printer's screen, **Settings › Network**. The
   serial number fills in by itself.
3. **Add printer**, then **Save & Apply**.

LAN Only mode isn't needed: Pushraker only reads the printer.

Next: [set up Pushraker](../guide.md).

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
- **Buttons:** a **Handy app** button opens Bambu Handy on Android and
  iPhone. On an iPhone, Handy may show an "unsupported link" error: a
  limitation of Bambu's app, and harmless. Faults with an HMS code link
  that code's page on Bambu's wiki. See
  [Buttons/links](../buttons-links.md).
- **Live Camera:** the [camera bridge](#camera-bridge) (standalone), a
  **Custom URL** button, or none.

Not on Bambu printers: macros, the Klipper console, notifications from
G-code and macros (incoming webhooks work), the Mainsail link,
HelixScreen, power loss recovery, pre-print calibrations finished.

A calibration started from the printer's menu (**Settings ›
Calibration**) is a calibration, not a print: **Manual calibrations**
says when each part is done (bed levelling, vibration compensation, motor
noise).

## Camera bridge

Standalone only. Bambu printers have no web page for their camera, so
Pushraker shows it: about one picture a second, at Pushraker's own
address. Choose **Live Camera (bridge)** for a button in **Buttons/links**
to switch it on; with no such button it's off and its page isn't served.
It needs Pushraker's address set under **Pushraker › General**, reachable
from where you open it.

## Other Bambu Lab printers

The X1 and H2 series talk the same way. There's no harness for them yet,
so they get what every Bambu printer has (the print job, errors,
the AMS, why it paused), untested. If you have one, send
**Pushraker › About › Download diagnostics** from it (see
[porting guide](../porting-guide.md#bambu-lab)).
