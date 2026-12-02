"""Generate the supplier side of the sample data (Step 1.3).

Reads
    data/pricelists/source/supplier_items.csv   hand-written: what each supplier sells
    data/catalogue/products.csv                 the shop catalogue

Writes, below the output folder (default: data/)
    suppliers/suppliers.csv
    assumptions.csv
    pricelists/pricelists.csv
    pricelists/raw/S<n>_2026-03.csv and S<n>_2026-09.csv   (eight files)
    mapping/offer_product.csv

Run from the repository root:

    python scripts/generate_price_lists.py
    python scripts/generate_price_lists.py --out some/other/folder

The inputs are always read from data/. Output is deterministic: the price
changes between the two lists use a fixed seed, so two runs give byte-identical
files. Standard library only.

All values are invented for a demo. Exchange rates, freight and duty are fixed
demo assumptions, not real or current rates.
"""

from __future__ import annotations

import argparse
import csv
import random
import sys
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SOURCE = DATA / "pricelists" / "source" / "supplier_items.csv"
CATALOGUE = DATA / "catalogue" / "products.csv"

SEED = 2026

# (label used in ids and file names, valid_from)
PREVIOUS = ("2026-03", "2026-03-01")
CURRENT = ("2026-09", "2026-09-01")

# Share of the items that stay on the list whose price changes, and by how much.
UP_SHARE, UP_MIN_PCT, UP_MAX_PCT = 0.25, 3.0, 15.0
DOWN_SHARE, DOWN_MIN_PCT, DOWN_MAX_PCT = 0.10, 2.0, 8.0

# Names, cities, currencies and delivery terms are fixed in
# docs/prompts/00-conventions.md. freight_pct is a flat demo percentage added
# to the price; it is 0 for S4, whose CIF prices already include freight.
SUPPLIERS = [
    # id, name, city, country, currency, incoterm, freight_pct, default_lead_time_days
    ("S1", "Demo Factory Foshan Tile & Stone", "Foshan", "China", "USD", "FOB", 15, 30),
    ("S2", "Demo Factory Yiwu General Hardware", "Yiwu", "China", "CNY", "EXW", 20, 45),
    ("S3", "Demo Factory Ningbo Paint & Sealants", "Ningbo", "China", "USD", "FOB", 15, 25),
    ("S4", "Demo Factory Linyi Boards & Flooring", "Linyi", "China", "USD", "CIF", 0, 35),
]

DEMO = "Fixed demo assumption and not a real or current rate"
ASSUMPTIONS = [
    ("usd_to_eur", "0.90", f"{DEMO}: EUR per 1 USD"),
    ("cny_to_eur", "0.13", f"{DEMO}: EUR per 1 CNY"),
    ("duty_pct", "5", f"{DEMO}: import duty in percent on price plus freight"),
    ("vat_pct", "21", f"{DEMO}: Latvian VAT in percent included in retail prices"),
]

# How S2 names the shop's unit inside a carton, e.g. "20 packs/ctn".
S2_PACKING_WORD = {"iepak": "packs", "gab": "pcs", "kg": "kg", "m": "m", "m2": "m2", "l": "l"}

# How S4 abbreviates the selling unit in its UOM column.
S4_UOM = {
    "pc": "PC", "carton": "CTN", "bag": "BAG", "pail": "PAIL", "roll": "ROLL",
    "bundle": "BDL", "sheet": "SHT", "pallet": "PLT", "pack": "PACK",
}

CENT = Decimal("0.01")

# Rules from the Step 1.3 prompt, checked before anything is written.
MIN_FOUR_SUPPLIERS = 8
MIN_ONE_SUPPLIER = 10
MIN_NO_SUPPLIER = 3
MAX_LANDED_SHARE = Decimal("0.70")
MIN_CHEAPEST_HAS_TOP_MOQ = 5


@dataclass(frozen=True)
class Item:
    supplier_id: str
    item_code: str
    product_id: str
    description: str
    supplier_unit: str
    units: str  # product_units_per_supplier_unit, kept as written in the source
    base_price: Decimal
    moq: int
    lead_time_days: int
    on_previous: bool
    on_current: bool


def read_bool(text: str, where: str) -> bool:
    if text not in ("true", "false"):
        raise SystemExit(f"{where}: expected true or false, got {text!r}")
    return text == "true"


def read_items() -> list[Item]:
    with SOURCE.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    items = []
    for n, row in enumerate(rows, start=2):
        where = f"{SOURCE.name} line {n}"
        items.append(Item(
            supplier_id=row["supplier_id"],
            item_code=row["item_code"],
            product_id=row["product_id"],
            description=row["description"],
            supplier_unit=row["supplier_unit"],
            units=row["product_units_per_supplier_unit"],
            base_price=Decimal(row["base_price"]),
            moq=int(row["moq"]),
            lead_time_days=int(row["lead_time_days"]),
            on_previous=read_bool(row["on_previous"], where),
            on_current=read_bool(row["on_current"], where),
        ))
    return items


def read_products() -> dict[str, dict[str, str]]:
    with CATALOGUE.open(encoding="utf-8", newline="") as f:
        return {row["id"]: row for row in csv.DictReader(f)}


# --------------------------------------------------------------------------
# Prices
# --------------------------------------------------------------------------

def round_half_up(n: float) -> int:
    return int(n + 0.5)


def current_prices(items: list[Item]) -> tuple[dict[tuple[str, str], Decimal], dict[tuple[str, str], str]]:
    """Return the current-list price of every item on it, and what changed.

    Only random.Random.random() is used, because that is the one method whose
    sequence Python guarantees to stay the same across versions for a seed.
    """
    rng = random.Random(SEED)
    prices: dict[tuple[str, str], Decimal] = {}
    change: dict[tuple[str, str], str] = {}

    for supplier_id, *_ in SUPPLIERS:
        mine = [i for i in items if i.supplier_id == supplier_id]
        kept = [i for i in mine if i.on_previous and i.on_current]

        # Pick who goes up and who goes down: a random order, then the first
        # 25% go up and the next 10% go down.
        draw = sorted((rng.random(), n) for n in range(len(kept)))
        n_up = round_half_up(len(kept) * UP_SHARE)
        n_down = round_half_up(len(kept) * DOWN_SHARE)
        up = {kept[n].item_code for _, n in draw[:n_up]}
        down = {kept[n].item_code for _, n in draw[n_up:n_up + n_down]}

        for item in mine:
            key = (item.supplier_id, item.item_code)
            if not item.on_current:
                change[key] = "dropped"
                continue
            if not item.on_previous:
                change[key] = "added"
                prices[key] = item.base_price
                continue
            price = item.base_price
            if item.item_code in up:
                pct = round(UP_MIN_PCT + (UP_MAX_PCT - UP_MIN_PCT) * rng.random(), 1)
                price = (price * (100 + Decimal(str(pct))) / 100).quantize(CENT, ROUND_HALF_UP)
                price = max(price, item.base_price + CENT)  # a rise is at least one cent
                change[key] = "up"
            elif item.item_code in down:
                pct = round(DOWN_MIN_PCT + (DOWN_MAX_PCT - DOWN_MIN_PCT) * rng.random(), 1)
                price = (price * (100 - Decimal(str(pct))) / 100).quantize(CENT, ROUND_HALF_UP)
                price = min(price, item.base_price - CENT)  # a cut is at least one cent
                change[key] = "down"
            else:
                change[key] = "same"
            prices[key] = price
    return prices, change


def landed_eur(item: Item, price: Decimal) -> Decimal:
    """Landed cost in EUR per shop unit: price, plus freight, plus duty. No VAT."""
    supplier = {s[0]: s for s in SUPPLIERS}[item.supplier_id]
    rates = {key: Decimal(value) for key, value, _ in ASSUMPTIONS}
    fx = rates["usd_to_eur"] if supplier[4] == "USD" else rates["cny_to_eur"]
    freight = 1 + Decimal(supplier[6]) / 100
    duty = 1 + rates["duty_pct"] / 100
    return price / Decimal(item.units) * fx * freight * duty


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------

def check(items, products, lists) -> list[str]:
    """Return the rules of the Step 1.3 prompt that the data breaks."""
    problems: list[str] = []
    supplier_ids = [s[0] for s in SUPPLIERS]

    seen = set()
    for item in items:
        key = (item.supplier_id, item.item_code)
        if key in seen:
            problems.append(f"duplicate item {key}")
        seen.add(key)
        if item.supplier_id not in supplier_ids:
            problems.append(f"unknown supplier {item.supplier_id} on {item.item_code}")
        if item.product_id not in products:
            problems.append(f"unknown product {item.product_id} on {item.item_code}")
        if not (item.on_previous or item.on_current):
            problems.append(f"{item.item_code} is on neither list")
        if item.supplier_id == "S2" and item.supplier_unit != "carton":
            problems.append(f"{item.item_code}: S2 prices are per carton")
        if item.supplier_id == "S3" and ", " not in item.description:
            problems.append(f"{item.item_code}: S3 description must end with ', <size>'")
        if item.supplier_id == "S4" and item.supplier_unit not in S4_UOM:
            problems.append(f"{item.item_code}: no S4 UOM for {item.supplier_unit!r}")
    if problems:
        return problems

    for supplier_id in supplier_ids:
        mine = [i for i in items if i.supplier_id == supplier_id]
        dropped = sum(1 for i in mine if not i.on_current)
        added = sum(1 for i in mine if not i.on_previous)
        if not (1 <= dropped <= 2 and 1 <= added <= 2):
            problems.append(f"{supplier_id}: {dropped} dropped and {added} added, expected 1 or 2 of each")

    for label, offers in lists.items():
        # Coverage
        suppliers_of = {pid: set() for pid in products}
        for item, _ in offers:
            suppliers_of[item.product_id].add(item.supplier_id)
        by_count = [sum(1 for s in suppliers_of.values() if len(s) == n) for n in range(5)]
        if by_count[4] < MIN_FOUR_SUPPLIERS:
            problems.append(f"{label}: only {by_count[4]} products offered by all four suppliers")
        if by_count[1] < MIN_ONE_SUPPLIER:
            problems.append(f"{label}: only {by_count[1]} products offered by exactly one supplier")
        if by_count[0] < MIN_NO_SUPPLIER:
            problems.append(f"{label}: only {by_count[0]} products offered by no supplier")

        # Landed cost against the retail price
        for item, price in offers:
            retail = Decimal(products[item.product_id]["retail_price_eur"])
            cost = landed_eur(item, price)
            if cost > MAX_LANDED_SHARE * retail:
                problems.append(
                    f"{label}: {item.supplier_id} {item.item_code} lands at {cost:.2f} EUR, "
                    f"over 70% of retail {retail} ({item.product_id})")

        # Cheapest supplier also has the highest minimum order (in shop units)
        if label != "either list":
            if len(cheapest_with_top_moq(offers)) < MIN_CHEAPEST_HAS_TOP_MOQ:
                problems.append(f"{label}: fewer than {MIN_CHEAPEST_HAS_TOP_MOQ} products where "
                                "the cheapest offer has the highest MOQ")
    return problems


def cheapest_with_top_moq(offers) -> list[str]:
    """Products with several offers whose cheapest offer has the strictly highest MOQ."""
    by_product: dict[str, list] = {}
    for item, price in offers:
        by_product.setdefault(item.product_id, []).append(
            (landed_eur(item, price), item.moq * Decimal(item.units)))
    found = []
    for product_id, rows in sorted(by_product.items()):
        if len(rows) < 2:
            continue
        rows.sort()
        cheapest_cost, cheapest_moq = rows[0]
        if rows[1][0] > cheapest_cost and all(moq < cheapest_moq for _, moq in rows[1:]):
            found.append(product_id)
    return found


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def write_rows(path: Path, rows, delimiter: str = ",") -> None:
    """UTF-8 without BOM, LF line endings, quotes only where needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=delimiter, lineterminator="\n").writerows(rows)


def money(price: Decimal) -> str:
    return f"{price:.2f}"


def raw_rows(supplier, valid_from: str, offers, products) -> tuple[list[list], str]:
    """One supplier's price list in that supplier's own format."""
    supplier_id, name, *_, default_lead = supplier

    if supplier_id == "S1":
        rows = [["Item No", "Description", "Unit", "Unit Price (USD)", "MOQ", "Lead Time (days)"]]
        for item, price in offers:
            rows.append([item.item_code, item.description, item.supplier_unit,
                         money(price), item.moq, item.lead_time_days])
        return rows, ","

    if supplier_id == "S2":
        rows = [["Code", "Product", "Packing", "Price/CTN (RMB)", "Min. Order (CTN)", "Delivery"]]
        for item, price in offers:
            word = S2_PACKING_WORD[products[item.product_id]["unit"]]
            rows.append([item.item_code, item.description, f"{item.units} {word}/ctn",
                         money(price), item.moq, f"{item.lead_time_days} days"])
        return rows, ";"

    if supplier_id == "S3":
        rows = [[name], [f"Price list valid from {valid_from}"],
                ["SKU", "Item", "Size", "FOB Price USD", "MOQ (pcs)", "Remarks"]]
        for item, price in offers:
            # The source description is "<item>, <size>".
            text, size = item.description.rsplit(", ", 1)
            remark = "" if item.lead_time_days == default_lead else f"Lead time {item.lead_time_days} days"
            rows.append([item.item_code, text, size, money(price), item.moq, remark])
        return rows, ","

    if supplier_id == "S4":
        rows = [["Ref", "Goods Description", "UOM", "CIF Riga USD", "Min Qty", "ETD days"]]
        for item, price in offers:
            rows.append([item.item_code, item.description, S4_UOM[item.supplier_unit],
                         f"${money(price)}", item.moq, item.lead_time_days])
        return rows, ","

    raise ValueError(supplier_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DATA,
                        help="folder to write into (default: data/)")
    out: Path = parser.parse_args().out

    items = read_items()
    products = read_products()
    new_price, change = current_prices(items)

    previous = [(i, i.base_price) for i in items if i.on_previous]
    current = [(i, new_price[(i.supplier_id, i.item_code)]) for i in items if i.on_current]
    lists = {"previous list": previous, "current list": current, "either list": previous + current}

    problems = check(items, products, lists)
    if problems:
        print("Nothing written. The source table breaks these rules:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    write_rows(out / "suppliers" / "suppliers.csv", [
        ["id", "name", "city", "country", "currency", "incoterm", "freight_pct",
         "default_lead_time_days"], *SUPPLIERS])
    write_rows(out / "assumptions.csv", [["key", "value", "note"], *ASSUMPTIONS])

    pricelists = [["id", "supplier_id", "valid_from", "file", "replaces_id"]]
    for supplier in SUPPLIERS:
        supplier_id = supplier[0]
        previous_id = f"PL-{supplier_id}-{PREVIOUS[0]}"
        for (label, valid_from), offers, replaces in (
                (PREVIOUS, previous, ""), (CURRENT, current, previous_id)):
            file_name = f"{supplier_id}_{label}.csv"
            pricelists.append([f"PL-{supplier_id}-{label}", supplier_id, valid_from, file_name, replaces])
            mine = [(i, p) for i, p in offers if i.supplier_id == supplier_id]
            rows, delimiter = raw_rows(supplier, valid_from, mine, products)
            write_rows(out / "pricelists" / "raw" / file_name, rows, delimiter)
    write_rows(out / "pricelists" / "pricelists.csv", pricelists)

    write_rows(out / "mapping" / "offer_product.csv", [
        ["supplier_id", "item_code", "product_id", "product_units_per_supplier_unit"],
        *([i.supplier_id, i.item_code, i.product_id, i.units] for i in items)])

    # Report
    print(f"Written to {out}")
    print()
    print("supplier  previous  current  up  down  dropped  added")
    for supplier_id, *_ in SUPPLIERS:
        mine = [i for i in items if i.supplier_id == supplier_id]
        tally = {kind: sum(1 for i in mine if change[(i.supplier_id, i.item_code)] == kind)
                 for kind in ("up", "down", "dropped", "added")}
        print(f"{supplier_id:<9} {sum(i.on_previous for i in mine):>8} "
              f"{sum(i.on_current for i in mine):>8} {tally['up']:>3} {tally['down']:>5} "
              f"{tally['dropped']:>8} {tally['added']:>6}")
    print()
    for label, offers in lists.items():
        suppliers_of = {pid: set() for pid in products}
        for item, _ in offers:
            suppliers_of[item.product_id].add(item.supplier_id)
        counts = [sum(1 for s in suppliers_of.values() if len(s) == n) for n in range(5)]
        print(f"Products by number of suppliers, {label}: "
              + ", ".join(f"{n}: {c}" for n, c in enumerate(counts)))
    for label in ("previous list", "current list"):
        found = cheapest_with_top_moq(lists[label])
        print(f"Cheapest offer has the highest MOQ, {label}: {len(found)} products ({' '.join(found)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
