# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# pushraker for printers without pip (Kiln OS, Zmod): Moonraker's pushraker
# component. Kiln OS loads it from the plugin's moonraker/components; on
# Zmod the installer links it into Moonraker's components. It puts the
# plugin's python/ (pushraker and the pure-Python packages it needs) at the
# END of sys.path, so what Moonraker's own Python already has (Apprise,
# Pillow, Jinja2) wins, and hands over to the package.
import os
import sys

_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))), "python")
if _PY not in sys.path:
    sys.path.append(_PY)

from pushraker.component import load_component  # noqa: E402,F401
