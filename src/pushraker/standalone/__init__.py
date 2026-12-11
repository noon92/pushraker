# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""pushraker standalone: off the printer (Docker, an SBC, an old laptop),
for one printer or several.

pushraker's component (component.py) is written against Moonraker's
server API. Standalone, each printer gets a stand-in for that API
(shim.py) that does the same over Moonraker's own websocket API (client.py):
the printer's objects, its status updates, the console, Klipper's ready
and shutdown, the remote method the macros call. The component runs
unchanged on top of it, one per printer, each with its own settings.

host.py is the web server (port 4665, "HONK" on a phone keypad): the
printers' settings pages, their incoming webhooks, adding and removing
printers, and an optional password.

Needs aiohttp: pip install "pushraker[standalone]".
"""
