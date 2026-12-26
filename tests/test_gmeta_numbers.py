# SPDX-License-Identifier: GPL-3.0-or-later
"""A garbled G-code comment must not give an infinite filament weight."""
import math, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import gmeta

f = tempfile.NamedTemporaryFile(delete=False, suffix=".gcode")
f.write(b"; filament used [g] = 1e308, 1e308\n; filament used [mm] = 12.5, 2\n")
f.close()
try:
    got = gmeta.from_file(f.name)
finally:
    os.unlink(f.name)
assert "filament_weight_total" not in got, got
assert got["filament_total"] == 14.5, got
assert all(math.isfinite(v) for v in gmeta.numbers("1e308;1e400;3"))
assert gmeta.numbers("1e308;1e400;3") == [3.0]
print("ok")
