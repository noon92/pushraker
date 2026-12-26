[Pushraker](../../README.md) › [Installation](../installation.md) › Other Klipper printers

# Other Klipper printers

Pushraker works on any printer that runs Klipper (the open-source
printer firmware) together with Moonraker (the program that lets other
software, such as Mainsail and Fluidd, talk to Klipper). This page
explains how to install Pushraker on such a printer, and how to update
and remove it. The pages for the Qidi Q2, Flashforge, FLSUN and Elegoo
printers refer to this page for those steps.

## Install

There are two ways to install Pushraker on the printer. Both need SSH
access to the printer, which is a way to type commands on the printer
from your computer.

**With pip.** pip is the program that installs Python software. Use
this way on a Raspberry Pi or another computer on which you installed
Moonraker yourself, or with MainsailOS or KIAUH. Moonraker then has a
Python environment of its own in the folder `~/moonraker-env`, and
Pushraker is installed in the same one. Log in over SSH as the user that
Moonraker runs as, copy this whole command and run it:

```sh
~/moonraker-env/bin/pip install pushraker && \
~/moonraker-env/bin/python -m pushraker install && \
sudo systemctl restart moonraker klipper
```

- The first line downloads Pushraker, the second sets Pushraker up on the
  printer, and the third restarts Moonraker and Klipper. Don't run it
  during a print.
- If the first line answers "No such file or directory", Moonraker is
  installed somewhere else. Use the way without pip.
- Plain `pip install pushraker`, without the folder in front, doesn't
  work: Raspberry Pi OS refuses it ("externally managed environment"), and
  Moonraker wouldn't find Pushraker.

**Without pip.** Use this way if Moonraker came with the printer's
firmware. One command downloads Pushraker and then runs the same
`install` step:

```sh
python3 -c "import urllib.request as u; exec(u.urlopen('https://raw.githubusercontent.com/noon92/pushraker/main/install/install.py').read())"
```

After installing, Pushraker's settings page is at
`/server/pushraker/page` on Moonraker's port, which is usually 7125:
`http://<printer>:7125/server/pushraker/page`.

To run Pushraker on another computer instead, with nothing installed on
the printer, see [standalone](../install-standalone.md).

Next, [set up Pushraker](../guide.md).

### What `install` does

The `install` step changes these things on the printer:

- It puts one small file, which loads Pushraker, into Moonraker's
  `components/` folder.
- It adds a `[pushraker]` section to `moonraker.conf`.
- With pip, it also adds the
  [print-end macros](../guide.md#print-end-macros): a macro file, and a
  line in `printer.cfg` that includes it. Add `--no-klipper` to skip
  this. The one-command installer doesn't add the macros unless you add
  `--klipper` after the command. You can also add them later with **Add
  macros** on Pushraker's settings page.

### Updating and removing

| To | With pip | With the one command |
|---|---|---|
| Update Pushraker | Run `~/moonraker-env/bin/pip install -U pushraker`, then `sudo systemctl restart moonraker` | Run the command again |
| Remove Pushraker | Run `~/moonraker-env/bin/python -m pushraker uninstall` | Add `--uninstall` after the command |
| Remove Pushraker's settings too | Add `--purge` | Add `--purge` |
| See every option | Run `~/moonraker-env/bin/python -m pushraker install --help` | Add `--help` after the command |

Updating keeps your settings. You can also press **Update** on
Pushraker's settings page, under **Pushraker › About**. If the new version
doesn't work, Pushraker then goes back to the version you had by itself;
`pip install -U pushraker` can't do that.

If you added the print-end macros, removing Pushraker leaves the files
`pushraker.cfg` and `pushraker_wrap.conf` with macros that do nothing,
so that your own `PRINT_END` and `CANCEL_PRINT` macros keep working. To
delete the files too, see [Removing by hand](../guide.md#removing-by-hand).

## What works

On any Klipper printer, Pushraker sends notifications about the print
job (started, paused, complete and so on), progress and errors, with
the model preview and the time left. Other features depend on the
printer's hardware and software, such as a camera, a chamber heater or
a multi-material unit. [Features by printer](../printers.md) lists them
under "Other Klipper".

## Good to know

### Pictures before the printer parks

To get the **Print complete** and **Print cancelled** pictures before
the print head parks, add the
[print-end macros](../guide.md#print-end-macros). Pushraker then makes
your own `PRINT_END` (or `END_PRINT`) and `CANCEL_PRINT` macros start
with them, without editing those macros. A printer whose slicer parks
the print head in its end G-code, with no such macro, needs
`_PUSHRAKER_PRINT_END` as the first line of that end G-code.

### The settings page at your web interface's address

Pushraker's settings page is served by Moonraker, on Moonraker's port.
It can also be opened at the address of Mainsail or Fluidd, as
`http://<printer>/notifications/`. For that, the web server on the
printer (nginx) needs a few lines of configuration.
`python -m pushraker install` can write them, and uninstalling removes
them again. The one-command installer has no options for this.

- Run `python -m pushraker install --page-include-dir <folder>` to write
  the lines into a folder whose files your Fluidd or Mainsail server
  already includes.
- Run `python -m pushraker install --page-port 81` to give the page a
  server of its own, on port 81 in this example. Use this when the web
  interface's server can't reach Moonraker.

You can also add the lines by hand, to the server in nginx's
configuration that serves Mainsail or Fluidd. That server must also pass
`/server/` to Moonraker, as Mainsail's and Fluidd's usual configuration
does.

```nginx
location = /notifications { return 301 /notifications/; }
location = /notifications/ {
    proxy_pass http://127.0.0.1:7125/server/pushraker/page;
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Scheme $scheme;
    add_header Cache-Control "no-store";
}
```

The [porting guide](../porting-guide.md#461-where-the-settings-page-is-served)
has the details.

### A printer without internet access

When a printer is first set up, Pushraker downloads the harness for the
printer's model. On a printer that can't reach the internet, install
the harness ahead of time, while the printer still has a connection.
For example, for the Snapmaker U1:

```
python -m pushraker extensions install snapmaker_u1
python -m pushraker extensions list
```

The second command lists the harnesses and plugins that are installed.
