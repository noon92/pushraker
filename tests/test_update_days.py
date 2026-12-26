# SPDX-License-Identifier: GPL-3.0-or-later
"""Software updates days: "mon-fri" is Monday to Friday, not Monday."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from pushraker import updates  # noqa: E402

assert updates.parse_days("mon-fri") == [0, 1, 2, 3, 4]
assert updates.parse_days("Monday-Friday") == [0, 1, 2, 3, 4]
assert updates.parse_days("sat-mon") == [0, 5, 6]
assert updates.parse_days("mon, wed-thu") == [0, 2, 3]
assert updates.parse_days("tue") == [1]
assert updates.parse_days("mon tue") == [0, 1]
assert updates.days_text(updates.parse_days("mon-fri")) == "weekdays"
for bad in ("mon-", "-fri", "mon-fri-sun", "x-fri"):
    try:
        updates.parse_days(bad)
    except ValueError:
        continue
    raise AssertionError(bad)
print("ok")
