# Installing on other Klipper printers

Two ways. Both end the same.

**With pip** (a printer where you installed Moonraker yourself):

```sh
pip install pushraker            # into the Python Moonraker runs with
python -m pushraker install      # ~/moonraker and ~/printer_data by default
```

Then restart Moonraker and Klipper.

**Without pip** (Moonraker came with the printer's firmware): the
[one command](install-creality-hi.md) the Creality Hi uses, over SSH. It
finds Moonraker by itself and asks which printer it is.

⚠️ `install` is what puts pushraker on the printer. `pip install` alone
sets nothing up, and `python -m pushraker standalone` runs it
[standalone](install-standalone.md) instead.

**Settings page:** `/server/pushraker/page` on Moonraker's port (usually
7125).

Next: [set it up](guide.md#setup).

## What `install` does

- Puts one small file into Moonraker's `components/` folder.
- Adds `[pushraker]` to `moonraker.conf`.
- Includes the macro file from `printer.cfg` (`--no-klipper` skips it).

## Pictures before the printer parks

Call `_PRINT_END_NTFY` at the start of your `PRINT_END` macro and
`_CANCEL_PRINT_NTFY` at the start of `CANCEL_PRINT`.

## Updating and removing

- **Update:** `pip install -U pushraker`, then restart Moonraker.
- **Remove:** `python -m pushraker uninstall`. `--purge` also removes the
  settings.
- `python -m pushraker install --help` lists every option.

## The page on your web UI's address

To open the page at `http://<printer>/notifications/`, let `install`
write the nginx configuration (uninstall removes it):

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

More: [porting guide](porting-guide.md#461-where-the-settings-page-is-served).

## No internet on the printer

Install the printer's harness ahead of time:

```
python -m pushraker extensions install snapmaker_u1
python -m pushraker extensions list
```
