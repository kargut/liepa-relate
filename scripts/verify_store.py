"""Verify the store and the queries (Step 2.4).

Run from the repository root:

    python scripts/verify_store.py

Prints one line per check with PASS or FAIL. A failed check lists what is
wrong, at most ten lines of it. The exit status is 1 if any check failed.

Every check compares the store with the CSV files under data/:

- Structure: the counts, the keys and the shape of the graph.
- Values: property values against the files.
- Answers: each query in queries/ is run on the store through
  liepa_relate.queries, and the same answer is calculated in plain Python
  from the files. The two must be equal, column for column.
- Freshness: the loader builds a new store from data/ in a temporary folder,
  and the committed store must hold the same graph and give the same answers.

What a check expects always comes from the files. Nothing expected is read
from the store. The raw price lists are read with liepa_relate.pricelists and
landed cost is calculated with liepa_relate.costs, the one copy of each.

The script opens every store read-only and writes nothing into the
repository.
"""

from __future__ import annotations

import csv
import math
import random
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
STORE = ROOT / "store" / "liepa-relate.rl"

# The script is run as a file, so Python looks for modules in scripts/ and
# does not find the liepa_relate package beside it.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import relate  # noqa: E402

from liepa_relate import queries, schema  # noqa: E402
from liepa_relate.costs import (  # noqa: E402
    DUTY_KEY, assumption_values, landed_cost_eur, landed_cost_factor, rate_key)
from liepa_relate.pricelists import parse_raw_price_list  # noqa: E402
from liepa_relate.schema import Label, Rel  # noqa: E402
from liepa_relate.text import fold  # noqa: E402

MAX_SHOWN = 10          # problems printed for one failed check
SEED = 20261202         # for the offers whose landed cost is compared
SAMPLED_OFFERS = 20

# The queries the step asks for, with the parameters each one takes.
QUERIES = {
    "compare_offers": ("product_id", "quantity"),
    "single_source_products": (),
    "price_changes": (),
    "landed_cost_assumptions": (),
    "materials_for_job": ("job_id", "size"),
    "alternatives": ("product_id",),
    "goes_with": ("product_id",),
    "search_products": ("text", "limit"),
    "get_product": ("product_id",),
    "list_jobs": (),
}
CUSTOMER_QUERIES = ("materials_for_job", "alternatives", "goes_with", "search_products",
                    "get_product", "list_jobs")

# What is typed into the search, and the largest number of products wanted.
# The text is folded before it reaches the query.
SEARCHES = (
    ("flīz", 50),           # a stem: flīze, flīzes, flīžu
    ("skrūv", 50),          # also inside a compound: kokskrūve
    ("ģipškarton", 50),
    ("karton", 50),         # only inside a word
    ("deli", 50),           # no diacritics, inside rīvdēlis
    ("flīž līm", 50),       # two words, both must match
    ("tile", 5),            # English, and more matches than the limit
    ("zzz", 50),            # nothing
)
# The same search typed with and without diacritics.
DIACRITIC_PAIRS = (("flīz", "fliz"), ("skrūv", "skruv"), ("ģipškarton", "gipskarton"),
                   ("flīž līm", "fliz lim"))
DELIS = "dēlis"            # `deli` must find a product named with this word

JOB_SIZE = 6               # the bathroom of docs/project.md
FRACTIONAL_SIZE = 7.5
SIZES_TRIED = range(1, 201)         # to find a size at which floats round wrongly
QUANTITIES_TRIED = range(1, 3001)   # to find a quantity at which they do


class CannotCheck(Exception):
    """A check cannot give an answer. The message says why."""


# --------------------------------------------------------------------------
# The files
# --------------------------------------------------------------------------

def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@dataclass(frozen=True)
class FileOffer:
    """One line of a raw price list, joined to its product through the mapping."""
    id: str
    pricelist_id: str
    supplier_id: str
    item_code: str
    product_id: str
    unit_price: Decimal        # per supplier unit, in the supplier's currency
    currency: str
    supplier_unit: str
    moq_product_units: Decimal
    lead_time_days: int
    landed: Decimal            # landed cost of one product unit in EUR
    is_current: bool


class Files:
    """The files of one data folder, read into memory."""

    def __init__(self, root: Path) -> None:
        self.assumptions = read_csv(root / "assumptions.csv")
        self.categories = read_csv(root / "catalogue" / "categories.csv")
        self.products = read_csv(root / "catalogue" / "products.csv")
        self.links = read_csv(root / "catalogue" / "product_links.csv")
        self.jobs = read_csv(root / "catalogue" / "jobs.csv")
        self.needs = read_csv(root / "catalogue" / "job_needs.csv")
        self.suppliers = read_csv(root / "suppliers" / "suppliers.csv")
        self.mapping = read_csv(root / "mapping" / "offer_product.csv")
        self.pricelists = read_csv(root / "pricelists" / "pricelists.csv")

        self.product = {row["id"]: row for row in self.products}
        self.supplier = {row["id"]: row for row in self.suppliers}
        replaced = {row["replaces_id"] for row in self.pricelists if row["replaces_id"]}
        mapping = {(row["supplier_id"], row["item_code"]): row for row in self.mapping}
        rates = assumption_values(self.assumptions)

        self.offers: list[FileOffer] = []
        for pricelist in self.pricelists:
            supplier = self.supplier[pricelist["supplier_id"]]
            raw = parse_raw_price_list(
                supplier["id"], root / "pricelists" / "raw" / pricelist["file"])
            factor = landed_cost_factor(rates, supplier["currency"], supplier["freight_pct"])
            for line in raw.offers:
                mapped = mapping[(supplier["id"], line.item_code)]
                units = Decimal(mapped["product_units_per_supplier_unit"])
                lead_time = line.lead_time_days
                if lead_time is None:      # S3 writes none when it is its default
                    lead_time = int(supplier["default_lead_time_days"])
                self.offers.append(FileOffer(
                    id=f"{pricelist['id']}/{line.item_code}",
                    pricelist_id=pricelist["id"],
                    supplier_id=supplier["id"],
                    item_code=line.item_code,
                    product_id=mapped["product_id"],
                    unit_price=line.price,
                    currency=supplier["currency"],
                    supplier_unit=line.unit,
                    moq_product_units=line.moq * units,
                    lead_time_days=lead_time,
                    landed=landed_cost_eur(line.price, units, factor),
                    is_current=pricelist["id"] not in replaced))

    def current_offers(self, product_id: str | None = None) -> list[FileOffer]:
        return [offer for offer in self.offers if offer.is_current
                and product_id in (None, offer.product_id)]

    def superseded(self) -> list[tuple[FileOffer, FileOffer]]:
        """(offer, the offer it supersedes): the same item code on a list and
        on the list it replaces."""
        by_id = {offer.id: offer for offer in self.offers}
        replaces = {row["id"]: row["replaces_id"] for row in self.pricelists
                    if row["replaces_id"]}
        pairs = []
        for offer in self.offers:
            older = by_id.get(f"{replaces.get(offer.pricelist_id)}/{offer.item_code}")
            if older is not None:
                pairs.append((offer, older))
        return pairs

    def node_counts(self) -> dict[str, int]:
        return {
            Label.SUPPLIER: len(self.suppliers),
            Label.PRICE_LIST: len(self.pricelists),
            Label.OFFER: len(self.offers),
            Label.PRODUCT: len(self.products),
            Label.CATEGORY: len(self.categories),
            Label.JOB: len(self.jobs),
            Label.ASSUMPTION: len(self.assumptions),
        }

    def relationship_counts(self) -> dict[str, int]:
        link_types = Counter(row["type"] for row in self.links)
        return {
            Rel.PUBLISHES: len(self.pricelists),
            Rel.REPLACES: sum(1 for row in self.pricelists if row["replaces_id"]),
            Rel.CONTAINS: len(self.offers),
            Rel.SUPERSEDES: len(self.superseded()),
            Rel.IS_FOR: len(self.offers),
            Rel.IN: len(self.products),
            Rel.PART_OF: sum(1 for row in self.categories if row["parent_id"]),
            Rel.ALTERNATIVE_TO: link_types[Rel.ALTERNATIVE_TO],
            Rel.USED_WITH: link_types[Rel.USED_WITH],
            Rel.NEEDS: len(self.needs),
        }


# --------------------------------------------------------------------------
# The answers, calculated from the files
# --------------------------------------------------------------------------

def half_up(value: Decimal, places: int) -> float:
    """Round a half away from zero, as Relate's round(x, places) does, and
    give the float that Relate returns. Python's round() rounds a half to the
    even digit and would give other answers."""
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def product_columns(row: dict) -> dict:
    """The columns that the customer queries return for a product."""
    return {
        "product_id": row["id"],
        "name_lv": row["name_lv"],
        "name_en": row["name_en"],
        "unit": row["unit"],
        "pack_size": row["pack_size"] or None,
        "retail_price_eur": float(Decimal(row["retail_price_eur"])),
        "in_stock": row["in_stock"] == "true",
    }


def expected_compare_offers(f: Files, product_id: str, quantity) -> list[dict]:
    wanted = Decimal(str(quantity))
    offers = sorted(f.current_offers(product_id),
                    key=lambda o: (o.landed, o.supplier_id, o.item_code))
    return [{
        "supplier_id": o.supplier_id,
        "supplier_name": f.supplier[o.supplier_id]["name"],
        "item_code": o.item_code,
        "unit_price": float(o.unit_price),
        "currency": o.currency,
        "supplier_unit": o.supplier_unit,
        "moq_product_units": float(o.moq_product_units),
        "lead_time_days": o.lead_time_days,
        "landed_cost_eur": float(o.landed),
        "total_landed_cost_eur": half_up(wanted * o.landed, 2),
        "orderable": o.moq_product_units <= wanted,
    } for o in offers]


def expected_single_source_products(f: Files) -> list[dict]:
    suppliers_of: dict[str, set[str]] = {}
    for offer in f.current_offers():
        suppliers_of.setdefault(offer.product_id, set()).add(offer.supplier_id)
    rows = []
    for product_id in sorted(suppliers_of):
        if len(suppliers_of[product_id]) == 1:
            supplier_id, = suppliers_of[product_id]
            rows.append({
                "product_id": product_id,
                "name_lv": f.product[product_id]["name_lv"],
                "name_en": f.product[product_id]["name_en"],
                "supplier_id": supplier_id,
                "supplier_name": f.supplier[supplier_id]["name"],
            })
    return rows


def expected_price_changes(f: Files) -> list[dict]:
    valid_from = {row["id"]: row["valid_from"] for row in f.pricelists}
    replaces = {row["id"]: row["replaces_id"] for row in f.pricelists}
    rows = []
    for offer, older in f.superseded():
        if not offer.is_current or offer.unit_price == older.unit_price:
            continue
        change = (offer.unit_price - older.unit_price) / older.unit_price * 100
        rows.append({
            "supplier_id": offer.supplier_id,
            "supplier_name": f.supplier[offer.supplier_id]["name"],
            "item_code": offer.item_code,
            "product_id": offer.product_id,
            "name_en": f.product[offer.product_id]["name_en"],
            "previous_unit_price": float(older.unit_price),
            "unit_price": float(offer.unit_price),
            "currency": offer.currency,
            "change_pct": half_up(change, 2),
            "previous_valid_from": valid_from[replaces[offer.pricelist_id]],
            "valid_from": valid_from[offer.pricelist_id],
        })
    rows.sort(key=lambda row: (-row["change_pct"], row["supplier_id"], row["item_code"]))
    return rows


def expected_landed_cost_assumptions(f: Files) -> list[dict]:
    """The values liepa_relate.costs takes for each supplier: the rate of its
    currency, its own freight percentage and the duty."""
    rates = assumption_values(f.assumptions)
    return [{
        "supplier_id": supplier["id"],
        "supplier_name": supplier["name"],
        "currency": supplier["currency"],
        "eur_per_currency_unit": float(rates[rate_key(supplier["currency"])]),
        "freight_pct": float(Decimal(supplier["freight_pct"])),
        "duty_pct": float(rates[DUTY_KEY]),
    } for supplier in sorted(f.suppliers, key=lambda row: row["id"])]


def quantity_needed(need: dict, size) -> Decimal:
    """What a job uses of one product at a size, calculated exactly."""
    return (Decimal(need["quantity_fixed"])
            + Decimal(need["quantity_per_size_unit"]) * Decimal(str(size)))


def expected_materials_for_job(f: Files, job_id: str, size) -> list[dict]:
    rows = []
    for need in sorted(f.needs, key=lambda row: row["product_id"]):
        if need["job_id"] != job_id:
            continue
        product = f.product[need["product_id"]]
        needed = quantity_needed(need, size)
        quantity = math.ceil(needed)
        rows.append({
            "product_id": product["id"],
            "name_lv": product["name_lv"],
            "name_en": product["name_en"],
            "quantity_needed": float(needed),
            "quantity": quantity,
            "unit": product["unit"],
            "pack_size": product["pack_size"] or None,
            "retail_price_eur": float(Decimal(product["retail_price_eur"])),
            "line_cost_eur": half_up(quantity * Decimal(product["retail_price_eur"]), 2),
            "in_stock": product["in_stock"] == "true",
            "note": need["note"],
        })
    return rows


def expected_alternatives(f: Files, product_id: str) -> list[dict]:
    rows = []
    for link in f.links:
        if link["type"] != Rel.ALTERNATIVE_TO or product_id not in (link["from_id"], link["to_id"]):
            continue
        other = link["to_id"] if link["from_id"] == product_id else link["from_id"]
        rows.append({**product_columns(f.product[other]), "note": link["note"]})
    rows.sort(key=lambda row: (not row["in_stock"], row["product_id"]))
    return rows


def expected_goes_with(f: Files, product_id: str) -> list[dict]:
    rows = [{**product_columns(f.product[link["to_id"]]), "note": link["note"]}
            for link in f.links
            if link["type"] == Rel.USED_WITH and link["from_id"] == product_id]
    rows.sort(key=lambda row: row["product_id"])
    return rows


def expected_search_products(f: Files, text: str, limit: int) -> list[dict]:
    """A product matches when its folded names contain every word. A word
    starts a word of the names when no letter or digit stands before it."""
    words = [word for word in text.split(" ") if word]
    rows = []
    for product in f.products:
        names = fold(f"{product['name_lv']} {product['name_en']}")
        if all(word in names for word in words):
            starts_word = all(re.search(r"(?<![0-9a-z])" + re.escape(word), names)
                              for word in words)
            rows.append({**product_columns(product), "starts_word": starts_word})
    rows.sort(key=lambda row: (not row["starts_word"], row["product_id"]))
    return rows[:limit]


def expected_get_product(f: Files, product_id: str) -> list[dict]:
    """One row, or none for an unknown id. The category path is walked from
    the product's own category up to the one without a parent, and returned
    from the top down."""
    product = f.product.get(product_id)
    if product is None:
        return []
    category = {row["id"]: row for row in f.categories}
    path = []
    at = product["category_id"]
    while at:
        path.append({"category_id": at, "name_lv": category[at]["name_lv"],
                     "name_en": category[at]["name_en"]})
        at = category[at]["parent_id"]
    return [{**product_columns(product), "category_path": path[::-1]}]


def expected_list_jobs(f: Files) -> list[dict]:
    return [{
        "job_id": job["id"],
        "name_lv": job["name_lv"],
        "name_en": job["name_en"],
        "size_unit": job["size_unit"] or None,
        "description_en": job["description_en"],
    } for job in sorted(f.jobs, key=lambda row: row["id"])]


EXPECTED = {
    "compare_offers": expected_compare_offers,
    "single_source_products": expected_single_source_products,
    "price_changes": expected_price_changes,
    "landed_cost_assumptions": expected_landed_cost_assumptions,
    "materials_for_job": expected_materials_for_job,
    "alternatives": expected_alternatives,
    "goes_with": expected_goes_with,
    "search_products": expected_search_products,
    "get_product": expected_get_product,
    "list_jobs": expected_list_jobs,
}


# --------------------------------------------------------------------------
# The parameter sets, chosen from the files
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Case:
    """One query with one set of parameters."""
    query: str
    what: str                  # why these parameters, in a few words
    parameters: dict = field(default_factory=dict)

    def title(self) -> str:
        shown = ", ".join(f"{name} {value!r}" for name, value in self.parameters.items())
        return f"{self.query}, {self.what}" + (f": {shown}" if shown else "")


def plain(value: Decimal):
    """A quantity as a query parameter: an int when it is whole."""
    return int(value) if value == value.to_integral_value() else float(value)


def first(rows, what: str):
    for row in rows:
        return row
    raise CannotCheck(f"the files have no {what}")


def cheapest_not_orderable(f: Files) -> tuple[str, Decimal]:
    """A product and a quantity at which its cheapest current offer cannot be
    ordered but another one can: the smallest minimum order of the product."""
    for product in f.products:
        offers = sorted(f.current_offers(product["id"]), key=lambda o: o.landed)
        if len(offers) > 1:
            smallest = min(o.moq_product_units for o in offers)
            if offers[0].moq_product_units > smallest and offers[0].landed < offers[1].landed:
                return product["id"], smallest
    raise CannotCheck("the files have no product whose cheapest current offer has a "
                      "higher minimum order than another offer")


def total_off_in_floats(f: Files) -> tuple[str, int]:
    """A product and a quantity at which float arithmetic alone gives a total
    that is a cent off: 2000 * 7.4877075 is 14975.414999999999 in floats,
    which rounds to 14975.41, and the exact 14975.415 rounds to 14975.42.

    Relate's round() takes the shortest decimal form of the float and rounds
    a half away from zero. That is copied here only to choose the parameters;
    the expected answer is calculated exactly.
    """
    for offer in f.current_offers():
        for quantity in QUANTITIES_TRIED:
            in_floats = Decimal(repr(quantity * float(offer.landed)))
            if half_up(in_floats, 2) != half_up(quantity * offer.landed, 2):
                return offer.product_id, quantity
    raise CannotCheck("the files have no offer and quantity at which floats give "
                      "another total")


def rounds_wrongly_in_floats(f: Files) -> tuple[str, int]:
    """A job and a size at which float arithmetic alone gives one unit too
    many: 1.1 * 50 is 55.00000000000001, and rounded up that is 56."""
    for job in f.jobs:
        if not job["size_unit"]:
            continue
        for size in SIZES_TRIED:
            for need in f.needs:
                if need["job_id"] == job["id"]:
                    in_floats = (float(need["quantity_fixed"])
                                 + float(need["quantity_per_size_unit"]) * size)
                    if math.ceil(in_floats) != math.ceil(quantity_needed(need, size)):
                        return job["id"], size
    raise CannotCheck("the files have no job and size at which floats round wrongly")


def build_cases(f: Files) -> list[Case]:
    offers_of = Counter(offer.product_id for offer in f.current_offers())
    four = first((p["id"] for p in f.products if offers_of[p["id"]] == 4),
                 "product with four current offers")
    one = first((p["id"] for p in f.products if offers_of[p["id"]] == 1),
                "product with one current offer")
    none = first((p["id"] for p in f.products if offers_of[p["id"]] == 0),
                 "product without a current offer")
    out_of_stock = first((p["id"] for p in f.products
                          if p["in_stock"] == "false" and p["id"] not in (four, one, none)),
                         "out-of-stock product")
    kinds = (("a product with four offers", four), ("a product with one offer", one),
             ("a product with no offer", none), ("an out-of-stock product", out_of_stock))

    cases = []

    def moqs(product_id):
        return [offer.moq_product_units for offer in f.current_offers(product_id)]

    scarce, smallest = cheapest_not_orderable(f)
    cent_product, cent_quantity = total_off_in_floats(f)
    cases += [
        Case("compare_offers", "a product with four offers, at the largest minimum order",
             {"product_id": four, "quantity": plain(max(moqs(four)))}),
        Case("compare_offers", "a product with one offer, at exactly its minimum order",
             {"product_id": one, "quantity": plain(moqs(one)[0])}),
        Case("compare_offers", "a product with no offer",
             {"product_id": none, "quantity": 100}),
        Case("compare_offers", "an out-of-stock product, one unit",
             {"product_id": out_of_stock, "quantity": 1}),
        Case("compare_offers", "the cheapest offer has the higher minimum order",
             {"product_id": scarce, "quantity": plain(smallest)}),
        Case("compare_offers", "a quantity at which floats alone give a total a cent off",
             {"product_id": cent_product, "quantity": cent_quantity}),
        Case("single_source_products", "every product"),
        Case("price_changes", "every current offer"),
        Case("landed_cost_assumptions", "every supplier"),
    ]

    sized = [job["id"] for job in f.jobs if job["size_unit"]]
    if len(sized) < 2:
        raise CannotCheck("the files have fewer than two jobs with a size")
    unsized = first((job["id"] for job in f.jobs if not job["size_unit"]), "job without a size")
    known = {job["id"] for job in f.jobs}
    unknown = first((f"J{n:02d}" for n in range(99, 0, -1) if f"J{n:02d}" not in known),
                    "unused job id")
    float_job, float_size = rounds_wrongly_in_floats(f)
    cases += [
        Case("materials_for_job", "a job with a size",
             {"job_id": sized[0], "size": JOB_SIZE}),
        Case("materials_for_job", "a size at which floats alone round one unit too high",
             {"job_id": float_job, "size": float_size}),
        Case("materials_for_job", "a size that is not a whole number",
             {"job_id": sized[-1], "size": FRACTIONAL_SIZE}),
        Case("materials_for_job", "a job without a size",
             {"job_id": unsized, "size": 1}),
        Case("materials_for_job", "a job that does not exist",
             {"job_id": unknown, "size": JOB_SIZE}),
    ]

    alternative_rows = [row for row in f.links if row["type"] == Rel.ALTERNATIVE_TO]
    listed_first = {row["from_id"] for row in alternative_rows}
    used = {product_id for _, product_id in kinds}
    second_only = first((row["to_id"] for row in alternative_rows
                         if row["to_id"] not in listed_first and row["to_id"] not in used),
                        "product that is only the second of an ALTERNATIVE_TO pair")
    cases += [Case("alternatives", what, {"product_id": product_id})
              for what, product_id in kinds]
    cases.append(Case("alternatives", "a product stored only at the end of the relationship",
                      {"product_id": second_only}))

    used_with_rows = [row for row in f.links if row["type"] == Rel.USED_WITH]
    starts = {row["from_id"] for row in used_with_rows}
    end_only = first((row["to_id"] for row in used_with_rows
                      if row["to_id"] not in starts and row["to_id"] not in used),
                     "product that is only the end of USED_WITH")
    cases += [Case("goes_with", what, {"product_id": product_id})
              for what, product_id in kinds]
    cases.append(Case("goes_with", "a product that others are used with, but not the reverse",
                      {"product_id": end_only}))

    cases += [Case("search_products", f"typed as {typed!r}",
                   {"text": fold(typed), "limit": limit})
              for typed, limit in SEARCHES]

    packed = first((p["id"] for p in f.products if p["pack_size"] and p["id"] not in used),
                   "product with a pack size")
    unknown_product = first((f"P{n:03d}" for n in range(999, 0, -1)
                             if f"P{n:03d}" not in f.product), "unused product id")
    cases += [Case("get_product", what, {"product_id": product_id})
              for what, product_id in kinds]
    cases += [
        Case("get_product", "a product sold by the pack", {"product_id": packed}),
        Case("get_product", "a product that does not exist", {"product_id": unknown_product}),
        Case("list_jobs", "every job"),
    ]
    return cases


# --------------------------------------------------------------------------
# Comparing
# --------------------------------------------------------------------------

def same(expected, found) -> bool:
    """Equal, and of the same type: 55 is not 55.0 and 1 is not True."""
    return type(expected) is type(found) and expected == found


def differences(expected: list[dict], found: list[dict], what: str = "") -> list[str]:
    """How the rows of a query differ from the rows calculated from the files."""
    prefix = f"{what}: " if what else ""
    if len(expected) != len(found):
        return [f"{prefix}the files give {rows_noun(len(expected))}, "
                f"the store gives {len(found)}"]
    problems = []
    for at, (want, got) in enumerate(zip(expected, found), start=1):
        if list(want) != list(got):
            problems.append(f"{prefix}row {at}: the columns are {', '.join(got)}, "
                            f"expected {', '.join(want)}")
            continue
        for column in want:
            if not same(want[column], got[column]):
                problems.append(f"{prefix}row {at}, {column}: the files give "
                                f"{want[column]!r}, the store gives {got[column]!r}")
    return problems


def rows_noun(count: int) -> str:
    return "1 row" if count == 1 else f"{count} rows"


# --------------------------------------------------------------------------
# What the checks look at
# --------------------------------------------------------------------------

def count_store(conn) -> tuple[dict[str, int], dict[str, int]]:
    """Nodes per label and relationships per type, as a store has them."""
    nodes = {row["label"]: row["n"] for row in conn.execute(
        "MATCH (n) UNWIND labels(n) AS label RETURN label, count(n) AS n").fetchall()}
    links = {row["type"]: row["n"] for row in conn.execute(
        "MATCH ()-[r]->() RETURN type(r) AS type, count(r) AS n").fetchall()}
    return nodes, links


def contents(conn) -> tuple[list, list]:
    """Every node and every relationship of a store with all its properties,
    in an order that does not depend on how the store was built."""
    def properties(found: dict) -> tuple:
        return tuple(sorted(found.items()))

    nodes = sorted(
        (tuple(sorted(row["labels"])), properties(row["properties"]))
        for row in conn.execute(
            "MATCH (n) RETURN labels(n) AS labels, properties(n) AS properties").fetchall())
    links = sorted(
        (row["type"], row["start"], row["end"], properties(row["properties"]))
        for row in conn.execute(
            "MATCH (a)-[r]->(b) RETURN type(r) AS type, coalesce(a.id, a.key) AS start, "
            "coalesce(b.id, b.key) AS end, properties(r) AS properties").fetchall())
    return [repr(node) for node in nodes], [repr(link) for link in links]


class Context:
    """The files, the committed store, and a store built now from the files."""

    def __init__(self, files: Files, conn) -> None:
        self.files = files
        self.conn = conn
        self.cases: list[Case] = []
        self._fresh = None           # (connection, temporary folder), built when first needed
        self._fresh_error: str | None = None

    def fresh(self):
        """A read-only connection to a store that the loader builds now, from
        the same data folder, in a temporary folder outside the repository."""
        if self._fresh_error:
            raise CannotCheck(self._fresh_error)
        if self._fresh is None:
            folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
            store = Path(folder.name) / STORE.name
            done = subprocess.run(
                [sys.executable, "-m", "liepa_relate.loader",
                 "--data", str(DATA), "--store", str(store)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if done.returncode != 0 or not store.is_file():
                folder.cleanup()
                said = (done.stdout + done.stderr).strip().splitlines()
                self._fresh_error = ("the loader did not build a store: "
                                     + (said[0] if said else f"exit status {done.returncode}"))
                raise CannotCheck(self._fresh_error)
            self._fresh = (relate.connect(str(store), read_only=True), folder)
        return self._fresh[0]

    def close(self) -> None:
        if self._fresh is not None:
            conn, folder = self._fresh
            conn.close()
            folder.cleanup()
        self.conn.close()


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------

def count_problems(expected: dict[str, int], found: dict[str, int], what: str) -> list[str]:
    return [f"{name}: the files give {expected.get(name, 0)} {what}, "
            f"the store has {found.get(name, 0)}"
            for name in sorted(set(expected) | set(found))
            if expected.get(name, 0) != found.get(name, 0)]


def check_node_counts(c: Context):
    expected = c.files.node_counts()
    found, _ = count_store(c.conn)
    problems = count_problems(expected, found, "nodes")
    total = c.conn.execute("MATCH (n) RETURN count(n) AS n").single()["n"]
    if total != sum(expected.values()):
        problems.append(f"the files give {sum(expected.values())} nodes in all, "
                        f"the store has {total}")
    return problems, f"{total} nodes"


def check_relationship_counts(c: Context):
    expected = c.files.relationship_counts()
    _, found = count_store(c.conn)
    return (count_problems(expected, found, "relationships"),
            f"{sum(found.values())} relationships")


def check_keys(c: Context):
    problems = []
    for label in schema.LABELS:
        key = schema.KEY_PROPERTY[label]
        row = c.conn.execute(
            f"MATCH (n:{label}) RETURN count(n) AS nodes, count(n.{key}) AS with_key, "
            f"count(DISTINCT n.{key}) AS different").single()
        if row["with_key"] != row["nodes"]:
            problems.append(f"{label}: {row['nodes'] - row['with_key']} nodes have no {key}")
        if row["different"] != row["with_key"]:
            problems.append(f"{label}: {row['with_key']} nodes share "
                            f"{row['different']} values of {key}")
    return problems


def check_offer_ends(c: Context):
    rows = c.conn.execute(
        "MATCH (o:Offer) "
        "WITH o, COUNT { (o)-[:IS_FOR]->() } AS products, "
        "COUNT { ()-[:CONTAINS]->(o) } AS lists "
        "WHERE products <> 1 OR lists <> 1 "
        "RETURN o.id AS id, products, lists ORDER BY id").fetchall()
    return [f"{row['id']}: {row['products']} IS_FOR, {row['lists']} incoming CONTAINS"
            for row in rows]


def check_product_category(c: Context):
    rows = c.conn.execute(
        "MATCH (p:Product) "
        "WITH p, COUNT { (p)-[:IN]->() } AS categories, "
        "COUNT { (p)-[:IN]->(leaf:Category) WHERE NOT EXISTS { ()-[:PART_OF]->(leaf) } } "
        "AS leaves "
        "WHERE categories <> 1 OR leaves <> 1 "
        "RETURN p.id AS id, categories, leaves ORDER BY id").fetchall()
    return [f"{row['id']}: {row['categories']} IN, {row['leaves']} of them to a leaf category"
            for row in rows]


def check_current_lists(c: Context):
    rows = c.conn.execute(
        "MATCH (s:Supplier) "
        "RETURN s.id AS id, "
        "COUNT { (s)-[:PUBLISHES]->(:PriceList {is_current: true}) } AS lists "
        "ORDER BY id").fetchall()
    problems = [f"{row['id']}: {row['lists']} current price lists"
                for row in rows if row["lists"] != 1]
    current = c.conn.execute(
        "MATCH (l:PriceList {is_current: true}) RETURN count(l) AS n").single()["n"]
    if current != len(rows):
        problems.append(f"{current} price lists are current, for {len(rows)} suppliers")
    return problems, f"{current} current lists"


def check_supersedes(c: Context):
    rows = c.conn.execute(
        "MATCH (cur:Offer)-[:SUPERSEDES]->(prev:Offer) "
        "OPTIONAL MATCH (cs:Supplier)-[:PUBLISHES]->(cl:PriceList)-[:CONTAINS]->(cur) "
        "OPTIONAL MATCH (ps:Supplier)-[:PUBLISHES]->(pl:PriceList)-[:CONTAINS]->(prev) "
        "OPTIONAL MATCH (cl)-[replaces:REPLACES]->(pl) "
        "RETURN cur.id AS cur, prev.id AS prev, cs.id = ps.id AS same_supplier, "
        "cur.item_code = prev.item_code AS same_item_code, cl.is_current AS on_current, "
        "replaces IS NOT NULL AS on_replaced "
        "ORDER BY cur, prev").fetchall()
    rules = (("same_supplier", "the two offers are not of the same supplier"),
             ("same_item_code", "the item codes differ"),
             ("on_current", "the newer offer is not on a current list"),
             ("on_replaced", "the older offer is not on the list that the newer list replaces"))
    problems = [f"{row['cur']} -> {row['prev']}: {message}"
                for row in rows for column, message in rules if row[column] is not True]
    return problems, f"{len(rows)} of them"


def check_sides(c: Context):
    rows = c.conn.execute(
        "MATCH (a)-[r]->(b) RETURN labels(a) AS start, type(r) AS type, labels(b) AS end, "
        "count(r) AS n").fetchall()

    def confidential(labels) -> bool:
        return any(label in schema.CONFIDENTIAL_LABELS for label in labels)

    problems, crossing = [], 0
    for row in rows:
        if confidential(row["start"]) != confidential(row["end"]):
            if row["type"] == Rel.IS_FOR:
                crossing += row["n"]
            else:
                problems.append(f"{row['n']} {row['type']} from {'/'.join(row['start'])} "
                                f"to {'/'.join(row['end'])}")
    return problems, f"{crossing} IS_FOR cross it"


# --------------------------------------------------------------------------
# Values
# --------------------------------------------------------------------------

def check_landed_cost(c: Context):
    by_id = {offer.id: offer for offer in c.files.offers}
    chosen = random.Random(SEED).sample(sorted(by_id), SAMPLED_OFFERS)
    stored = {row["id"]: row["landed_cost_eur"] for row in c.conn.execute(
        "MATCH (o:Offer) WHERE o.id IN $ids RETURN o.id AS id, "
        "o.landed_cost_eur AS landed_cost_eur", {"ids": chosen}).fetchall()}
    problems = []
    for offer_id in chosen:
        expected = float(by_id[offer_id].landed)
        if offer_id not in stored:
            problems.append(f"{offer_id}: not in the store")
        elif not same(expected, stored[offer_id]):
            problems.append(f"{offer_id}: liepa_relate.costs gives {expected!r}, "
                            f"the store has {stored[offer_id]!r}")
    return problems


def check_product_values(c: Context):
    columns = ("name_lv", "name_en", "retail_price_eur")
    stored = {row["id"]: row for row in c.conn.execute(
        "MATCH (p:Product) RETURN p.id AS id, p.name_lv AS name_lv, p.name_en AS name_en, "
        "p.retail_price_eur AS retail_price_eur").fetchall()}
    problems = []
    for product in c.files.products:
        expected = {**product, "retail_price_eur": float(Decimal(product["retail_price_eur"]))}
        found = stored.get(product["id"])
        if found is None:
            problems.append(f"{product['id']}: not in the store")
            continue
        problems += [f"{product['id']} {column}: the file has {expected[column]!r}, "
                     f"the store has {found[column]!r}"
                     for column in columns if not same(expected[column], found[column])]
    return problems, f"{len(c.files.products)} products"


# --------------------------------------------------------------------------
# Answers
# --------------------------------------------------------------------------

def check_query_files(c: Context):
    problems = []
    found = queries.names()
    for name in sorted(set(QUERIES) | set(found)):
        if name not in found:
            problems.append(f"queries/{name}.cypher is missing")
        elif name not in QUERIES:
            problems.append(f"queries/{name}.cypher is not one of the "
                            f"{len(QUERIES)} queries")
        else:
            try:
                query = queries.load(name)
            except queries.QueryError as error:
                problems.append(str(error))
                continue
            if query.parameters != QUERIES[name]:
                problems.append(f"{name} takes {', '.join(query.parameters) or 'no parameters'}, "
                                f"expected {', '.join(QUERIES[name]) or 'no parameters'}")
    return problems, f"{len(found)} files"


def check_parameters_enforced(c: Context):
    product_id = c.files.products[0]["id"]
    attempts = (
        ("a missing parameter", "compare_offers", {"product_id": product_id}),
        ("an extra parameter", "alternatives", {"product_id": product_id, "quantity": 1}),
        ("a parameter for a query that takes none", "price_changes", {"since": "2026-01-01"}),
        ("a query that does not exist", "no_such_query", {}),
    )
    problems = []
    for what, name, parameters in attempts:
        try:
            queries.run(c.conn, name, parameters)
        except queries.QueryError:
            continue
        problems.append(f"{what} was accepted: {name} with {parameters}")
    return problems


def check_customer_queries(c: Context):
    """The text of a customer query, without its comments, names no
    confidential label and no confidential relationship type. A label or a
    type follows a colon or a bar, which tells the relationship type CONTAINS
    from the string operator of the same name."""
    confidential = schema.CONFIDENTIAL_LABELS + schema.CONFIDENTIAL_RELATIONSHIP_TYPES
    problems = []
    for name in CUSTOMER_QUERIES:
        text = queries.load(name).text
        cypher = "\n".join(line for line in text.splitlines() if not line.startswith("//"))
        problems += [f"{name} names {word}" for word in confidential
                     if re.search(rf"[:|]\s*{word}\b", cypher)]
    return problems


class NeverReached:
    """In place of a connection, for a query that must be refused before it
    is sent. It keeps what was sent to it all the same."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def execute(self, text, parameters):
        self.sent.append(text)
        raise CannotCheck("the query was sent to the connection")


def check_sides_enforced(c: Context):
    """Each query file says which side it is, and a caller that may run
    customer queries only gets no owner query as far as the connection."""
    problems = []
    for name in sorted(QUERIES):
        expected = queries.CUSTOMER if name in CUSTOMER_QUERIES else queries.OWNER
        try:
            found = queries.side(name)
        except queries.QueryError as error:
            problems.append(str(error))
            continue
        if found != expected:
            problems.append(f"{name} says it is a {found} query, expected {expected}")
            continue
        parameters = dict.fromkeys(QUERIES[name], 1)
        connection = NeverReached()
        try:
            queries.run(connection, name, parameters, sides=(queries.CUSTOMER,))
            outcome = "ran"
        except queries.SideError:
            outcome = "refused"
        except CannotCheck:
            outcome = "sent"
        wanted = "sent" if expected == queries.CUSTOMER else "refused"
        if outcome != wanted or (wanted == "refused" and connection.sent):
            problems.append(f"{name}, run as a customer: {outcome}, expected {wanted}")
    owner = len(QUERIES) - len(CUSTOMER_QUERIES)
    return problems, f"{len(CUSTOMER_QUERIES)} customer queries, {owner} owner queries"


def answer_check(case: Case):
    def check(c: Context):
        expected = EXPECTED[case.query](c.files, **case.parameters)
        found = queries.run(c.conn, case.query, case.parameters)
        return differences(expected, found), rows_noun(len(found))
    return check


def check_cheapest_not_orderable(c: Context):
    product_id, quantity = cheapest_not_orderable(c.files)
    rows = queries.run(c.conn, "compare_offers",
                       {"product_id": product_id, "quantity": plain(quantity)})
    if not rows:
        return [f"{product_id} has no offers in the store"]
    problems = []
    if rows[0]["orderable"] is not False:
        problems.append(f"{product_id} at {plain(quantity)}: the cheapest offer, from "
                        f"{rows[0]['supplier_id']}, is marked orderable")
    if not any(row["orderable"] is True for row in rows[1:]):
        problems.append(f"{product_id} at {plain(quantity)}: no dearer offer is orderable")
    return problems, (f"{product_id} at {plain(quantity)}: {rows[0]['supplier_id']} is "
                      f"cheapest and needs {plain(Decimal(str(rows[0]['moq_product_units'])))}")


def search(c: Context, text: str) -> list[str]:
    limit = len(c.files.products)
    return [row["product_id"] for row in queries.run(
        c.conn, "search_products", {"text": text, "limit": limit})]


def check_search_delis(c: Context):
    named = [row["id"] for row in c.files.products if DELIS in row["name_lv"].lower()]
    if not named:
        return [], f"the catalogue has no product named with {DELIS}"
    found = search(c, "deli")
    return ([f"deli does not find {product_id}" for product_id in named
             if product_id not in found],
            f"finds {', '.join(named)}")


def check_search_diacritics(c: Context):
    problems = []
    for with_marks, without in DIACRITIC_PAIRS:
        found_with, found_without = search(c, fold(with_marks)), search(c, without)
        if not found_with:
            problems.append(f"{with_marks!r} finds nothing")
        if found_with != found_without:
            problems.append(f"{with_marks!r} finds {' '.join(found_with) or 'nothing'}, "
                            f"{without!r} finds {' '.join(found_without) or 'nothing'}")
    return problems, f"{len(DIACRITIC_PAIRS)} searches"


# --------------------------------------------------------------------------
# Freshness
# --------------------------------------------------------------------------

def check_fresh_counts(c: Context):
    fresh_nodes, fresh_links = count_store(c.fresh())
    nodes, links = count_store(c.conn)
    return (count_problems(fresh_nodes, nodes, "nodes")
            + count_problems(fresh_links, links, "relationships")), "built with the loader"


def check_fresh_contents(c: Context):
    problems = []
    for what, fresh, committed in zip(("node", "relationship"),
                                      contents(c.fresh()), contents(c.conn)):
        only_fresh = sorted(set(fresh) - set(committed))
        only_committed = sorted(set(committed) - set(fresh))
        problems += [f"only in a store built now, {what} {entry[:160]}" for entry in only_fresh]
        problems += [f"only in the committed store, {what} {entry[:160]}"
                     for entry in only_committed]
    return problems


def check_fresh_answers(c: Context):
    problems = []
    for case in c.cases:
        fresh = queries.run(c.fresh(), case.query, case.parameters)
        committed = queries.run(c.conn, case.query, case.parameters)
        if fresh != committed:
            problems.append(f"{case.title()}: the committed store answers differently "
                            "from a store built now")
    return problems, f"{len(c.cases)} parameter sets"


# --------------------------------------------------------------------------
# Running and reporting
# --------------------------------------------------------------------------

STRUCTURE = [
    ("Node counts per label equal the counts from the CSV files", check_node_counts),
    ("Relationship counts per type equal the counts from the CSV files",
     check_relationship_counts),
    ("Every node has its key, and every key is unique", check_keys),
    ("Every Offer has exactly one IS_FOR and exactly one incoming CONTAINS", check_offer_ends),
    ("Every Product has exactly one IN, and it points to a leaf category",
     check_product_category),
    ("Every supplier has exactly one current price list", check_current_lists),
    ("Every SUPERSEDES joins two offers of the same supplier and item code, on a current "
     "list and the list it replaces", check_supersedes),
    ("No relationship joins the public side to the confidential side except IS_FOR",
     check_sides),
]

VALUES = [
    (f"landed_cost_eur of {SAMPLED_OFFERS} offers chosen with seed {SEED} equals "
     "liepa_relate.costs", check_landed_cost),
    ("Names and retail price of every product equal products.csv", check_product_values),
]

FRESHNESS = [
    ("A store built now from data/ has the same counts as the committed store",
     check_fresh_counts),
    ("It holds the same nodes and relationships, property for property", check_fresh_contents),
    ("It gives the same answers to every query above", check_fresh_answers),
]


def answer_checks(c: Context) -> list:
    """The checks of the Answers section. The parameter sets come from the
    files, so the list is built when the files are read."""
    checks = [
        (f"queries/ holds the {len(QUERIES)} queries, each with its question and "
         "parameters", check_query_files),
        ("liepa_relate.queries refuses missing, extra and unknown names",
         check_parameters_enforced),
        ("Each query says whether it is a customer or an owner query, and a run for "
         "customers only refuses every owner query before it reaches Relate",
         check_sides_enforced),
        (f"The {len(CUSTOMER_QUERIES)} customer queries never name Supplier, PriceList, "
         "Offer or their relationships", check_customer_queries),
    ]
    try:
        c.cases = build_cases(c.files)
    except CannotCheck as error:
        message = str(error)

        def no_cases(_: Context):
            raise CannotCheck(message)
        return checks + [("Parameter sets for the queries can be chosen from the files",
                          no_cases)]
    checks += [(case.title(), answer_check(case)) for case in c.cases]
    checks += [
        ("compare_offers marks the cheapest offer as not orderable when its minimum order "
         "is above the quantity", check_cheapest_not_orderable),
        (f"search_products: deli finds the product named with {DELIS}", check_search_delis),
        ("search_products: a search without diacritics finds the same products as with them",
         check_search_diacritics),
    ]
    return checks


def run_check(title: str, function, c: Context) -> bool:
    detail = ""
    try:
        result = function(c)
        problems, detail = result if isinstance(result, tuple) else (result, "")
    except CannotCheck as error:
        problems = [f"could not run: {error}"]
    except (relate.Error, queries.QueryError, KeyError, ValueError, ArithmeticError,
            OSError, subprocess.SubprocessError) as error:
        problems = [f"could not run: {type(error).__name__}: {error}"]
    passed = not problems
    print(f"  {'PASS' if passed else 'FAIL'}  {title}"
          + (f" ({detail})" if passed and detail else ""))
    for problem in problems[:MAX_SHOWN]:
        print(f"          {problem}")
    if len(problems) > MAX_SHOWN:
        print(f"          and {len(problems) - MAX_SHOWN} more")
    return passed


def main() -> int:
    # Latvian names in a message must not stop the script on a console that
    # cannot show them.
    sys.stdout.reconfigure(errors="backslashreplace")

    try:
        files = Files(DATA)
    except (OSError, KeyError, ValueError, ArithmeticError) as error:
        print(f"FAIL  The files under {DATA.relative_to(ROOT).as_posix()}/ cannot be read: "
              f"{type(error).__name__}: {error}")
        print("      Run python scripts/validate_sample_data.py to see what is wrong.")
        return 1
    try:
        conn = relate.connect(str(STORE), read_only=True)
    except relate.Error as error:
        print(f"FAIL  {STORE.relative_to(ROOT).as_posix()} cannot be opened read-only: {error}")
        print("      Build it with python -m liepa_relate.loader, and close whatever "
              "has it open for writing.")
        return 1

    c = Context(files, conn)
    results = []
    try:
        for section, checks in (("Structure", STRUCTURE), ("Values", VALUES),
                                ("Answers", answer_checks(c)), ("Freshness", FRESHNESS)):
            print(section)
            for title, function in checks:
                results.append(run_check(title, function, c))
            print()
    finally:
        c.close()

    failed = results.count(False)
    if failed:
        print(f"Result: {failed} of {len(results)} checks FAILED")
        return 1
    print(f"Result: all {len(results)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
