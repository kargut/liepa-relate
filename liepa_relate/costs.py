"""Landed cost: what one product unit costs in euros once it has arrived.

    factor          = rate * (1 + freight_pct / 100) * (1 + duty_pct / 100)
    landed_cost_eur = unit_price / product_units_per_supplier_unit * factor

- rate is the assumption usd_to_eur or cny_to_eur, chosen by the currency of
  the price list.
- freight_pct is the supplier's, from data/suppliers/suppliers.csv.
- duty_pct is the assumption of that name.
- VAT is not part of it.

The rates are fixed demo assumptions kept in data/assumptions.csv. Everything
is calculated in decimal.Decimal, in the order shown. This is the only copy of
the formula: the validation script and the loader both call it.

Standard library only.
"""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

ASSUMPTIONS_FILE = "assumptions.csv"   # below the data folder
DUTY_KEY = "duty_pct"


class CostError(ValueError):
    """A landed cost cannot be calculated from the values given."""


def assumption_values(rows) -> dict[str, Decimal]:
    """The value of each assumption by its key, from the rows of assumptions.csv."""
    return {row["key"]: Decimal(row["value"]) for row in rows}


def read_assumptions(data_dir: Path) -> dict[str, Decimal]:
    """Read assumptions.csv in a data folder: the value of each assumption by key."""
    with (Path(data_dir) / ASSUMPTIONS_FILE).open(encoding="utf-8", newline="") as f:
        return assumption_values(csv.DictReader(f))


def rate_key(currency: str) -> str:
    """The assumption that converts a currency to euros: USD gives usd_to_eur."""
    return f"{currency.lower()}_to_eur"


def landed_cost_factor(assumptions: dict[str, Decimal], currency: str,
                       freight_pct: Decimal | str) -> Decimal:
    """What a price per product unit is multiplied by to give landed cost in EUR.

    The same for every offer on one price list: it depends only on the
    currency of the list and the freight percentage of its supplier.
    """
    key = rate_key(currency)
    if key not in assumptions or DUTY_KEY not in assumptions:
        raise CostError(f"{ASSUMPTIONS_FILE} has no {key} or no {DUTY_KEY}")
    return (assumptions[key]
            * (1 + Decimal(freight_pct) / 100)
            * (1 + assumptions[DUTY_KEY] / 100))


def landed_cost_eur(unit_price: Decimal, product_units_per_supplier_unit: Decimal,
                    factor: Decimal) -> Decimal:
    """Landed cost of one product unit in EUR, without VAT and not rounded."""
    return unit_price / product_units_per_supplier_unit * factor
