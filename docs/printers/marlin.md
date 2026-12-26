[Pushraker](../../README.md) › [Installation](../installation.md) › Marlin printers

# Marlin printers

Marlin is the firmware (the program inside the printer) of many 3D printers,
for example most of Creality's Ender 3 models. These printers have no network
connection of their own, so Pushraker reaches them through
[OctoPrint ↗](https://octoprint.org/), a free program that runs the printer
over its USB cable. OctoPrint can run on the same computer as Pushraker. A
printer that only has a Wi-Fi module (ESP3D, ESP-Link) isn't supported.

**Support for Marlin is experimental.** It was tried on Marlin itself, with
simulated motors and heaters, but not on a printer yet. If you have one, please
[send us a diagnostics file](#send-us-a-diagnostics-file).

## Install

Pushraker and OctoPrint run on a computer, or on two computers on the same
network. Nothing is installed on the printer.

1. [Install OctoPrint ↗](https://octoprint.org/download/) and connect your
   printer to it, as OctoPrint's own pages explain.
2. [Install Pushraker on another computer](../install-standalone.md). It
   can be the computer that OctoPrint runs on.
3. In OctoPrint, open **Settings › Application Keys**, enter `pushraker`, and
   press **Generate**. Copy the key.
4. [Add the printer to Pushraker](../manage-printers.md#adding-a-printer). Choose
   **OctoPrint** under **Found printers…**, or enter OctoPrint's address with
   its port, for example `http://192.168.1.50:5000`. Paste the key into
   **OctoPrint API key**.

Pushraker only reads: it never sends the printer a command through OctoPrint.

Next, [get your first notification](../guide.md#setup).

## What works

| | |
|---|---|
| Started, resumed, complete, cancelled | ✅ |
| Paused, with the reason | ✅ |
| Progress, time left | ✅ |
| Layers, first layer, upcoming pause | ✅ ¹ |
| Errors, for example thermal runaway | ✅ |
| Bed cooled, temperatures | ✅ |
| Camera picture | ✅ ² |
| Model preview | ✅ ¹ |

¹ Not for a print from the printer's own SD card.  
² The webcam that is set up in OctoPrint. If no picture arrives, check the
webcam's address in OctoPrint's settings, then choose the camera under
**Default camera** on the printer's **General** tab, and press
**Save & Apply**.

- If OctoPrint stops during a print, the print has ended, and Pushraker sends
  an error.
- If a print from the SD card ends while Pushraker isn't connected, Pushraker
  sends an error that says that how the print ended isn't known.

## Send us a diagnostics file

1. In Pushraker, open **Pushraker › About** and turn on **Debug logging**.
2. While the printer isn't printing, press **Disconnect** and then **Connect**
   in OctoPrint. The printer then says which firmware it has.
3. Print something small, with at least 8 layers. Pause it once and resume it.
   If your printer can change filament during a print, do that too.
4. Start the same print again and cancel it after the first layer.
5. In Pushraker, open **Pushraker › About** and press **Download
   diagnostics**. Press **Send to Pushraker team**, then **Send**.
6. Press **Open a GitHub issue** and write which printer you have and what
   didn't work. Then turn **Debug logging** off.

The API key, passwords, and the settings and messages of your OctoPrint
plugins are never in the file. User names, addresses, tokens and Wi-Fi names
are removed. The names of the files you printed stay in it. **The file may
still contain identifying information.** Use caution when sharing.
