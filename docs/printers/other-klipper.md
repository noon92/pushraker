[Pushraker](../../README.md) › [Installation](../installation.md) › Other Klipper printers

# Other Klipper printers

Any printer with Klipper and Moonraker.

## Install

**With pip**, into the Python Moonraker runs with:

```sh
pip install pushraker
python -m pushraker install      # ~/moonraker and ~/printer_data by default
```

Then restart Moonraker and Klipper.

⚠️ `python -m pushraker install` is what puts Pushraker on the printer;
`pip install` alone sets nothing up.

**Without pip** (Moonraker came with the printer's firmware), one command
over SSH. It downloads Pushraker, then runs the same `install`:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

**Settings page:** `/server/pushraker/page` on Moonraker's port (usually
7125).

**On another computer:** [standalone](../install-standalone.md).

Next: [set up Pushraker](../guide.md).

### What `install` does

- Puts one small file into Moonraker's `components/` folder.
- Adds `[pushraker]` to `moonraker.conf`.
- Includes the macro file from `printer.cfg` (`--no-klipper` skips it).
  The one-command installer doesn't, unless given `--klipper`; or use
  **Add macros** on the page.

### Updating and removing

| | pip | One command |
|---|---|---|
| Update | `pip install -U pushraker`, then restart Moonraker | Run it again |
| Remove | `python -m pushraker uninstall` | Add `--uninstall` after it |
| Remove settings too | `--purge` | `--purge` |
| Options | `python -m pushraker install --help` | `--help` |

## What works

The print job, progress, errors, model preview, time left. The rest
depends on the hardware: [Features by printer](../printers.md).

## Good to know

**Pictures before the printer parks:** call `_PRINT_END_NTFY` at the start
of your `PRINT_END` macro and `_CANCEL_PRINT_NTFY` at the start of
`CANCEL_PRINT`.

**The page on your web UI's address:** to open it at
`http://<printer>/notifications/`, let `install` write the nginx
configuration (uninstall removes it):

- `--page-include-dir <folder>`: into a folder your Fluidd or Mainsail
  server includes.
- `--page-port 81`: a server of its own, for a web UI that can't reach
  Moonraker.

Or by hand:

```nginx
location /notifications/ {
    alias /path/to/site-packages/pushraker/web/;
    index index.html;
}
```

More: [porting guide](../porting-guide.md#461-where-the-settings-page-is-served).

**No internet on the printer:** install the printer's harness ahead of
time:

```
python -m pushraker extensions install snapmaker_u1
python -m pushraker extensions list
```
