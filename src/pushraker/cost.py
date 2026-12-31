# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

"""What a print cost: event.cost in Print complete and Print cancelled.

The grams are what the print really used (component._filament_used). What
a gram costs is, for each filament, the first of these that is known:

  1. the spool's price in Spoolman, else its filament's
  2. the price per kilogram typed on the printer's General tab
  3. the price in the file, from the slicer's filament settings (last:
     slicers' own profiles come with prices nobody checked)

Prices are kept per gram here. Nothing here reads a file or the network."""

from __future__ import annotations
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

# The typed prices' name for any material that isn't in the list
OTHER = "other"
MATERIALS_MAX = 30
AMOUNT_MAX = 1e6
RX_MATERIAL = re.compile(r"[^\s,;=#<>\"][^,;=#<>\"\x00-\x1f]{0,23}")
RX_CURRENCY = re.compile(r"[^\s\d,;=#<>\"\x00-\x1f]{1,8}")
# (a kWh can have a price like 0.28765)
RX_AMOUNT = re.compile(r"\d{1,7}(?:[.,]\d{1,6})?")
# The signs written after the amount, as every word and code is; any other
# currency's sign goes before it
AFTER = "€₽₴₫₸₾֏৳₮₭¢"


def goes_before(cur: str) -> bool:
    """"$4.20", "US$4.20", but "4.20 €", "4.20 USD"."""
    return bool(cur) and unicodedata.category(cur[-1]) == "Sc" \
        and cur[-1] not in AFTER


# No smaller unit in use (¥ isn't one: it is the yuan's sign too, and a
# print of 0.48 would be "¥0")
WHOLE = ("₩", "JPY", "KRW", "HUF", "FT", "VND", "₫", "IDR", "RP", "CLP")


def amount(text: Any) -> Optional[float]:
    """"24.50" or "24,50" as a number; None when it isn't one."""
    t = str(text if text is not None else "").strip()
    if not RX_AMOUNT.fullmatch(t):
        return None
    value = float(t.replace(",", "."))
    return value if value <= AMOUNT_MAX else None


def plain_amount(value: float) -> str:
    """A number as the settings file has it: 20, 24.5."""
    return f"{value:.6f}".rstrip("0").rstrip(".")


def parse_prices(text: Any) -> Tuple[Dict[str, float], List[str]]:
    """"PLA=20, PETG=24.5, other=30": the price per kilogram by material as
    typed, and the entries that aren't one."""
    out: Dict[str, float] = {}
    bad: List[str] = []
    for part in str(text or "").split(","):
        if not part.strip():
            continue
        name, _, price = part.partition("=")
        name, value = " ".join(name.split()), amount(price)
        if value is None or not RX_MATERIAL.fullmatch(name) or \
                name.casefold() in (x.casefold() for x in out):
            bad.append(part.strip())
        else:
            out[name] = value
    return out, bad


def prices_text(prices: Dict[str, float]) -> str:
    return ", ".join(f"{k}={plain_amount(v)}" for k, v in prices.items())


def typed(prices: Dict[str, float], material: Any) -> Optional[float]:
    """Per gram, by the material's exact name (PLA-CF isn't priced as PLA),
    else the price of any other."""
    by = {k.casefold(): v for k, v in prices.items()}
    name = " ".join(str(material or "").split()).casefold()
    price = by.get(name, by.get(OTHER))
    return None if price is None else price / 1000.


def _number(v: Any, least: float = 0.) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(
        v, bool) and least <= v < float("inf") else None


def of_spool(spool: Any) -> Optional[float]:
    """Per gram, from a spool of Spoolman's: its own price, else its
    filament's, each for the weight of a full spool."""
    sp = spool if isinstance(spool, dict) else {}
    fil = sp.get("filament") if isinstance(sp.get("filament"), dict) else {}
    weights = [_number(sp.get("initial_weight")), _number(fil.get("weight"))]
    for price, order in ((_number(sp.get("price")), weights),
                         (_number(fil.get("price")), weights[::-1])):
        full = next((w for w in order if w), None)
        if price is not None and full:
            return price / full
    return None


def of_file(meta: Dict[str, Any], tool: int, grams: Dict[int, float]
            ) -> Optional[float]:
    """Per gram, from what the slicer wrote (gmeta.py) for its filament
    `tool`. grams: what it planned for each. A slicer writes 0 where no
    price was entered, so 0 is no price."""
    per_kg = meta.get("filament_price") or []
    if per_kg:
        v = per_kg[tool] if tool < len(per_kg) else \
            per_kg[0] if len(per_kg) == 1 else 0.
        return v / 1000. if v > 0 else None
    each = meta.get("filament_costs") or []
    if tool < len(each) and each[tool] > 0 and grams.get(tool):
        return each[tool] / grams[tool]
    total, weight = meta.get("filament_cost_total"), sum(grams.values())
    # (one that has no price of its own among others that do)
    if total and weight and not any(each):
        return total / weight
    return None


def electricity(watts: Any, price: Any, seconds: float) -> Optional[float]:
    """For a print that took so long; None unless both are typed."""
    w, p = amount(watts), amount(price)
    if not w or not p or seconds <= 0:
        return None
    return w / 1000. * seconds / 3600. * p


def shown(value: float, currency: str = "") -> str:
    """"$4.20", "4.20 €", "4.20" with no currency."""
    cur = str(currency or "").strip()
    number = f"{value:.0f}" if cur.upper() in WHOLE else f"{value:.2f}"
    if not cur:
        return number
    return f"{cur}{number}" if goes_before(cur) else f"{number} {cur}"


def currency_of(answer: Any) -> str:
    """The currency chosen in Spoolman (its setting "currency", JSON in
    JSON); "" when none was."""
    if not isinstance(answer, dict) or not answer.get("is_set"):
        return ""
    cur = str(answer.get("value") or "").strip().strip('"')
    return cur if RX_CURRENCY.fullmatch(cur) else ""
